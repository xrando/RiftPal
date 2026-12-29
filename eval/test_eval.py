"""Behavioral tests for evaluation signals and release blocking."""

import tempfile
import unittest
import json
import os
from collections import deque
from pathlib import Path
from unittest.mock import Mock, patch
from chromadb.errors import NotFoundError

from eval_core import (
    aggregate,
    answer_signals,
    corpus_report,
    extraction_report,
    invalid_evidence_labels,
    retrieval_score,
    save_run,
    sha256,
    ROOT,
)
from gate import evaluate_gate, review_failures, review_report
from monitor import index_is_complete, inspect
from telemetry import record_query
from index import build_index, wait_for_budget
from import_feedback import import_case
from relevance import make_sheet, score_sheet
from promote import validate_promotion
from review_packet import render_packet
from rag_chain import (
    invalid_citation_refs,
    missing_answer_citation,
    missing_combat_trigger_condition,
    missing_death_trigger_order,
    missing_deck_check_extension,
    missing_sideboard_conditions,
    pin_explicit_rules,
    select_context,
    remove_refusal_citations,
    source_filter,
)
from rag_chain import resolve_followup, validate_question


class EvaluationTests(unittest.TestCase):
    def test_question_bounds_block_empty_and_oversized_input(self):
        self.assertEqual(validate_question("  What is a Rune?  "), "What is a Rune?")
        with self.assertRaises(ValueError):
            validate_question(" ")
        with self.assertRaises(ValueError):
            validate_question("x" * 501)

    def test_followup_uses_only_latest_user_question(self):
        history = [
            {"role": "user", "content": "What is a Domain?"},
            {"role": "assistant", "content": "A Domain is ..."},
            {"role": "user", "content": "Can I Recycle 1 from my trash?"},
            {"role": "assistant", "content": "Old answer and sources"},
        ]
        resolved = resolve_followup("What if it is empty?", history)
        self.assertIn("Can I Recycle 1 from my trash?", resolved)
        self.assertNotIn("Domain", resolved)
        self.assertNotIn("Old answer", resolved)
        self.assertEqual(resolve_followup("What is a Domain?", history), "What is a Domain?")

    def test_index_promotion_requires_matching_go_and_complete_candidate(self):
        from eval_core import corpus_report

        chunks = [{"id": "a", "text": "current", "source": "core_rules"}]
        stored = {"ids": ["a"], "documents": ["current"]}
        digest = corpus_report(chunks, stored)["index_sha256"]
        run = {"metadata": {"corpus": {"index_sha256": digest}}}
        decision = {
            "decision": "go",
            "failures": [],
            "candidate_run_sha256": "hash",
            "gate_sha256": sha256(ROOT / "eval/gate.py"),
        }
        validate_promotion(decision, run, "hash", chunks, stored)
        with self.assertRaises(ValueError):
            validate_promotion({**decision, "decision": "no-go"}, run, "hash", chunks, stored)
        with self.assertRaises(ValueError):
            validate_promotion(decision, run, "other", chunks, stored)
        with self.assertRaises(ValueError):
            validate_promotion({**decision, "gate_sha256": "other"}, run, "hash", chunks, stored)
        with self.assertRaises(ValueError):
            validate_promotion(
                decision, run, "hash", chunks, {"ids": ["a"], "documents": ["stale"]}
            )

    def test_citation_check_rejects_rules_absent_from_excerpts(self):
        from langchain_core.documents import Document

        docs = [
            Document(
                page_content="466.1. Combat opens now. 466.2. Continue.",
                metadata={"rule_number": "466."},
            )
        ]
        self.assertEqual(
            invalid_citation_refs("Combat opens (Rule 466.1, Rule 317.7.a).", docs), ["317.7.a"]
        )

    def test_golden_rule_citation_points_to_operating_rule(self):
        from langchain_core.documents import Document

        text = "001. Golden Rule 002. Card text supersedes rules text."
        docs = [
            Document(page_content=text, metadata={"source": "core_rules", "rule_number": "001."})
        ]
        self.assertEqual(invalid_citation_refs("Card text wins (Rule 001).", docs), ["001"])
        self.assertEqual(invalid_citation_refs("Card text wins (Rule 002).", docs), [])
        wrong = answer_signals(
            {"expect_abstention": False}, "Card text wins (Rule 001).", [docs[0].metadata], [text]
        )
        right = answer_signals(
            {"expect_abstention": False}, "Card text wins (Rule 002).", [docs[0].metadata], [text]
        )
        self.assertFalse(wrong["citation_ids_valid"])
        self.assertTrue(right["citation_ids_valid"])

    def test_missing_mechanic_refusal_drops_unrelated_citations(self):
        self.assertEqual(
            remove_refusal_citations("The rules do not contain phasing (Rule 124, Rule 306)."),
            "The rules do not contain phasing.",
        )
        self.assertEqual(
            remove_refusal_citations("This is prohibited (Rule 415.4)."),
            "This is prohibited (Rule 415.4).",
        )

    def test_sideboard_answer_requires_retrieved_exceptions(self):
        from langchain_core.documents import Document

        docs = [
            Document(
                page_content="403.1. Some competitions permit a sideboard. "
                "403.9. No sideboarding after a skipped first game. "
                "403.10. No sideboarding after a drawn game."
            )
        ]
        question = "Can I use a sideboard between games in a match?"
        self.assertTrue(
            missing_sideboard_conditions(question, "Yes, after each game (Rule 403.4).", docs)
        )
        self.assertTrue(
            missing_sideboard_conditions(
                question, "Yes, except after a drawn game or a skipped first game (Rule 403).", docs
            )
        )
        self.assertFalse(
            missing_sideboard_conditions(
                question,
                "Only in competitions where allowed; not after a drawn game or a skipped first "
                "game due to a penalty (Rules 403.9, 403.10).",
                docs,
            )
        )

    def test_combat_answer_requires_conditional_trigger_placement(self):
        from langchain_core.documents import Document

        docs = [
            Document(
                page_content="466.2.d. Add items if establishing designations "
                "caused triggered abilities to become pending."
            )
        ]
        question = "How does combat work?"
        self.assertTrue(
            missing_combat_trigger_condition(
                question, "Triggered abilities are placed on the Combat Chain (Rule 466.2.d).", docs
            )
        )
        self.assertFalse(
            missing_combat_trigger_condition(
                question,
                "Triggered abilities are placed on the Combat Chain if they become "
                "pending (Rule 466.2.d).",
                docs,
            )
        )

    def test_death_answer_requires_kill_instruction_order(self):
        from langchain_core.documents import Document

        docs = [
            Document(
                page_content="429.1.a.1.b. A death trigger goes on the chain before "
                "the unit enters the trash."
            )
        ]
        question = "What happens when a unit dies?"
        self.assertTrue(missing_death_trigger_order(question, "It enters the trash.", docs))
        self.assertFalse(
            missing_death_trigger_order(
                question,
                "Kill moves a unit from board to trash. For a Kill Instruction, its death "
                "trigger goes on the chain before that move (Rule 429.1.a.1.b).",
                docs,
            )
        )

    def test_deck_check_answer_requires_match_extension(self):
        from langchain_core.documents import Document

        docs = [
            Document(
                page_content="411.3.b. A check in a match grants a time extension.",
                metadata={"source": "tournament_rules"},
            )
        ]
        question = "What happens during a deck check at a tournament?"
        self.assertTrue(missing_deck_check_extension(question, "Judges inspect the deck.", docs))
        self.assertFalse(
            missing_deck_check_extension(
                question,
                "If the check occurs in a match, judges grant a time extension (Rule 411.3.b).",
                docs,
            )
        )

    def test_named_rule_is_pinned_ahead_of_semantic_results(self):
        from langchain_core.documents import Document

        store = Mock()
        store.get.return_value = {
            "ids": ["core_rules-26"],
            "documents": ["117.2. Draw cards."],
            "metadatas": [{"id": "core_rules-26", "source": "core_rules", "rule_number": "117."}],
        }
        semantic = [Document(page_content="other", metadata={"id": "other"})]
        results = pin_explicit_rules(store, "What does rule 117.2 say?", semantic)
        self.assertEqual(results[0].metadata["id"], "core_rules-26")
        store.get.assert_called_once_with(
            where={"rule_number": "117."}, include=["documents", "metadatas"]
        )

    def test_context_budget_preserves_named_rule_and_skips_long_noise(self):
        from langchain_core.documents import Document

        docs = [
            Document(
                page_content="Unrelated " * 1000, metadata={"id": "noise", "rule_number": "999."}
            ),
            Document(
                page_content="117. Mulligan: draw and recycle.",
                metadata={"id": "rule", "rule_number": "117.", "section_title": "Mulligan"},
            ),
        ]
        selected = select_context("What does Rule 117 say about mulligan?", docs, max_chars=100)
        self.assertEqual([doc.metadata["id"] for doc in selected], ["rule"])

    def test_definition_question_pins_exact_section(self):
        from langchain_core.documents import Document

        store = Mock()
        store.get.return_value = {
            "ids": ["core_rules-43", "other"],
            "documents": ["134. Domain 134.1. Six identities.", "Other text"],
            "metadatas": [
                {
                    "id": "core_rules-43",
                    "source": "core_rules",
                    "section_title": "Domain 134.1",
                    "rule_number": "134.",
                },
                {
                    "id": "other",
                    "source": "core_rules",
                    "section_title": "Domain Identity 101.1",
                    "rule_number": "101.",
                },
            ],
        }
        result = pin_explicit_rules(
            store,
            "What is a Domain?",
            [Document(page_content="Other text", metadata={"id": "other"})],
        )
        self.assertEqual(result[0].metadata["id"], "core_rules-43")

    def test_substantive_answer_requires_parenthesized_citation(self):
        from langchain_core.documents import Document

        docs = [Document(page_content="601. Banned list", metadata={"rule_number": "601."})]
        self.assertTrue(missing_answer_citation("See the list under Rule 601.", docs))
        self.assertFalse(missing_answer_citation("See the list (Rule 601).", docs))
        self.assertFalse(missing_answer_citation("The rules do not contain that card.", docs))

    def test_explicit_rulebook_question_filters_source(self):
        self.assertEqual(
            source_filter("According to the Core Rules, what is the Golden Rule?"),
            {"source": "core_rules"},
        )
        self.assertEqual(
            source_filter("According to the Tournament Rules, what is a deck check?"),
            {"source": "tournament_rules"},
        )
        self.assertIsNone(source_filter("How do core and tournament rules differ?"))

    def test_corpus_detects_missing_extra_and_stale_text(self):
        chunks = [
            {"id": "a", "text": "new", "source": "core_rules"},
            {"id": "b", "text": "same", "source": "core_rules"},
        ]
        report = corpus_report(chunks, {"ids": ["a", "c"], "documents": ["old", "extra"]})
        self.assertFalse(report["complete"])
        self.assertEqual(report["missing_ids"], ["b"])
        self.assertEqual(report["extra_ids"], ["c"])
        self.assertEqual(report["stale_text_ids"], ["a"])

    def test_extraction_detects_missing_source_chunks(self):
        dataset = {"expected_chunk_counts": {"core_rules": 2}}
        chunks = [{"id": "a", "source": "core_rules", "rule_number": "001.", "text": "rule"}]
        self.assertFalse(extraction_report(dataset, chunks)["complete"])

    def test_index_budget_waits_for_rolling_token_window(self):
        recent = deque([(0.0, 8000)])
        with (
            patch("index.time.monotonic", side_effect=[10.0, 62.0]),
            patch("index.time.sleep") as sleep,
        ):
            wait_for_budget(recent, 5000)
        sleep.assert_called_once_with(52.0)
        self.assertEqual(list(recent), [(62.0, 5000)])

    def test_index_records_only_complete_verified_content(self):
        from langchain_core.documents import Document

        docs = [Document(page_content="current", metadata={"id": "a", "source": "core_rules"})]
        collection = Mock()
        collection.get.side_effect = [
            {"ids": ["a"], "documents": ["stale"], "metadatas": [docs[0].metadata]},
            {"ids": ["a"], "documents": ["stale"], "metadatas": [docs[0].metadata]},
        ]
        client = Mock()
        client.get_or_create_collection.return_value = collection
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("index.PersistentClient", return_value=client),
            patch("index.Chroma"),
            patch("index.VoyageAIEmbeddings"),
            patch("index.INDEX_STATE_PATH", Path(directory) / "index_state.json"),
        ):
            with self.assertRaisesRegex(ValueError, "Index validation failed"):
                build_index(docs)
            self.assertFalse((Path(directory) / "index_state.json").exists())
            collection.get.side_effect = [
                {"ids": ["a"], "documents": ["current"], "metadatas": [docs[0].metadata]},
                {"ids": ["a"], "documents": ["current"], "metadatas": [docs[0].metadata]},
            ]
            build_index(docs)
            state = json.loads((Path(directory) / "index_state.json").read_text())
            self.assertEqual(state["chunk_count"], 1)
            self.assertEqual(state["embedding_model"], "voyage-3.5")

    def test_index_replaces_stale_and_deletes_removed_chunks(self):
        from langchain_core.documents import Document

        docs = [Document(page_content="new", metadata={"id": "a", "source": "core_rules"})]
        collection = Mock()
        collection.get.side_effect = [
            {
                "ids": ["a", "old"],
                "documents": ["stale", "removed"],
                "metadatas": [docs[0].metadata, {"id": "old", "source": "core_rules"}],
            },
            {"ids": ["a"], "documents": ["new"], "metadatas": [docs[0].metadata]},
        ]
        client = Mock()
        client.get_or_create_collection.return_value = collection
        embeddings = Mock()
        embeddings.embed_documents.return_value = [[0.1, 0.2]]
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("index.PersistentClient", return_value=client),
            patch("index.Chroma"),
            patch("index.VoyageAIEmbeddings", return_value=embeddings),
            patch("index.INDEX_STATE_PATH", Path(directory) / "index_state.json"),
        ):
            build_index(docs)
        collection.upsert.assert_called_once()
        collection.delete.assert_called_once_with(ids=["old"])

    def test_retrieval_metrics_use_source_qualified_rules(self):
        case = {"expected_evidence": ["tournament_rules:402"]}
        score = retrieval_score(
            case,
            [
                {"source": "core_rules", "rule_number": "402."},
                {"source": "tournament_rules", "rule_number": "402."},
            ],
        )
        self.assertEqual(score["recall_at_5"], 1)
        self.assertEqual(score["reciprocal_rank"], 0.5)

    def test_retrieval_supports_rules_hub_chunk_ids(self):
        case = {"expected_evidence": ["rules_hub-482"]}
        score = retrieval_score(
            case, [{"source": "rules_hub", "id": "rules_hub-482", "rule_number": None}]
        )
        self.assertEqual(score["recall_at_5"], 1)

    def test_retrieval_recall_is_limited_to_five(self):
        case = {"expected_evidence": ["core_rules:117"], "irrelevant_evidence": ["core_rules:001"]}
        metas = [{"source": "core_rules", "rule_number": "001."}] * 5 + [
            {"source": "core_rules", "rule_number": "117."}
        ]
        score = retrieval_score(case, metas)
        self.assertEqual(score["recall_at_5"], 0)
        self.assertEqual(score["irrelevant_at_5"], 1)

    def test_dataset_evidence_must_exist_in_corpus(self):
        dataset = {"cases": [{"expected_evidence": ["core_rules:999"]}]}
        chunks = [{"source": "core_rules", "rule_number": "001."}]
        self.assertEqual(invalid_evidence_labels(dataset, chunks), ["core_rules:999"])

    def test_answer_signals_reject_fabricated_rule_ids(self):
        case = {"expect_abstention": False}
        signals = answer_signals(
            case, "The rule says so (Rule 999).", [{"source": "core_rules", "rule_number": "001."}]
        )
        self.assertFalse(signals["citation_ids_valid"])
        self.assertTrue(signals["abstention_signal_ok"])

    def test_answer_signals_ignore_headings_and_check_all_grouped_citations(self):
        signals = answer_signals(
            {"expect_abstention": False},
            "Golden Rule 002 applies (Rule 001). See (Rules 117.1, 999.2).",
            [
                {"source": "core_rules", "rule_number": "001."},
                {"source": "core_rules", "rule_number": "117."},
            ],
        )
        self.assertEqual(signals["cited_rules"], ["001", "117", "999"])
        self.assertFalse(signals["citation_ids_valid"])
        valid = answer_signals(
            {"expect_abstention": False},
            "Golden Rule 002 applies (Rule 001).",
            [{"source": "core_rules", "rule_number": "001."}],
        )
        self.assertEqual(valid["cited_rules"], ["001"])
        self.assertTrue(valid["citation_ids_valid"])

    def test_answer_signals_reject_wrong_subrule_in_retrieved_chunk(self):
        case = {"expect_abstention": False}
        metas = [{"source": "core_rules", "rule_number": "316."}]
        text = ["316. Main Phase 316.7. Combat 316.7.a. Opposing units may contest."]
        wrong = answer_signals(case, "Combat occurs (Rule 316.7.b).", metas, text)
        self.assertFalse(wrong["citation_ids_valid"])
        self.assertEqual(wrong["invalid_citation_refs"], ["316.7.b"])
        right = answer_signals(case, "Combat occurs (Rule 316.7.a).", metas, text)
        self.assertTrue(right["citation_ids_valid"])

    def test_supported_refusal_does_not_need_a_citation(self):
        signals = answer_signals(
            {"expect_abstention": True}, "The rules do not contain that mechanic.", []
        )
        self.assertTrue(signals["citation_ids_valid"])

    def test_wrong_refusal_is_flagged_for_answerable_question(self):
        signals = answer_signals(
            {"expect_abstention": False}, "I cannot answer from the supplied rules.", [], []
        )
        self.assertFalse(signals["abstention_signal_ok"])

    def test_run_artifacts_never_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            first = save_run(Path(directory), {"cases": []})
            second = save_run(Path(directory), {"cases": []})
            self.assertNotEqual(first, second)
            self.assertTrue(first.exists() and second.exists())

    def test_retrieval_relevance_requires_human_labels(self):
        run = {
            "cases": [
                {
                    "id": "one",
                    "slice": "core",
                    "sources": [
                        {"id": "a", "source": "core_rules"},
                        {"id": "b", "source": "core_rules"},
                    ],
                }
            ]
        }
        sheet = make_sheet(run, "hash")
        with self.assertRaises(ValueError):
            score_sheet(run, sheet, "hash")
        sheet["reviewer"] = "reviewer"
        sheet["review_method"] = "human"
        sheet["reviewed_at"] = "2026-12-09"
        sheet["cases"][0]["results"][0]["relevant"] = True
        sheet["cases"][0]["results"][1]["relevant"] = False
        self.assertEqual(score_sheet(run, sheet, "hash")["irrelevant_at_5"], 0.5)
        sheet["cases"][0]["results"][1]["chunk_id"] = "other"
        with self.assertRaises(ValueError):
            score_sheet(run, sheet, "hash")
        sheet["cases"][0]["results"][1]["chunk_id"] = "b"
        sheet["review_method"] = "ai"
        with self.assertRaises(ValueError):
            score_sheet(run, sheet, "hash")
        sheet["review_method"] = "delegated_ai"
        with self.assertRaises(ValueError):
            score_sheet(run, sheet, "hash")
        sheet["review_authorization"] = "user_delegated"
        self.assertEqual(score_sheet(run, sheet, "hash")["irrelevant_at_5"], 0.5)

    def test_review_packet_uses_one_based_pdf_pages(self):
        run = {
            "metadata": {
                "created_at": "now",
                "dataset_version": "v1",
                "source_version": "source-v1",
            },
            "cases": [{"id": "one", "answer": "Answer", "sources": [{"id": "chunk-1"}]}],
        }
        dataset = {
            "cases": [
                {
                    "id": "one",
                    "slice": "core",
                    "question": "Question",
                    "reference_answer": "Reference",
                    "expected_evidence": ["core_rules:001"],
                    "expect_abstention": False,
                }
            ]
        }
        chunks = [
            {
                "id": "chunk-1",
                "source": "core_rules",
                "rule_number": "001.",
                "page": 0,
                "text": "Rule text",
            }
        ]
        packet = render_packet(run, dataset, chunks)
        self.assertIn("PDF page 1", packet)
        self.assertIn("Rule text", packet)

    def test_aggregate_reports_latency_and_provider_usage(self):
        rows = [
            {"latency_seconds": 1, "usage": {"input_tokens": 20, "output_tokens": 5}},
            {"latency_seconds": 3, "usage": {"input_tokens": 30, "output_tokens": 7}},
        ]
        summary = aggregate(rows)
        self.assertEqual(summary["p50_latency_seconds"], 1)
        self.assertEqual(summary["p95_latency_seconds"], 3)
        self.assertEqual(summary["input_tokens"], 50)
        self.assertEqual(summary["output_tokens"], 12)

    def test_aggregate_labels_paid_tier_cost_as_estimate(self):
        row = {
            "resolved_models": ["gemini-3.5-flash-lite"],
            "usage": {"input_tokens": 1000, "output_tokens": 100},
        }
        summary = aggregate([row])
        self.assertEqual(summary["estimated_llm_cost_usd"], 0.00055)
        self.assertEqual(summary["estimated_llm_cost_per_answer_usd"], 0.00055)
        row["resolved_models"] = ["unknown-model"]
        self.assertIsNone(aggregate([row])["estimated_llm_cost_usd"])

    def test_telemetry_excludes_question_and_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "metrics.jsonl"
            with patch.dict(os.environ, {"RIFTPAL_METRICS_PATH": str(path)}):
                record_query(
                    {
                        "request_id": "one",
                        "status": "ok",
                        "question": "secret question",
                        "answer": "secret answer",
                        "total_ms": 10,
                    }
                )
            event = json.loads(path.read_text())
            self.assertNotIn("question", event)
            self.assertNotIn("answer", event)
            self.assertEqual(event["total_ms"], 10)

    def test_monitor_alerts_on_missing_quality_feedback(self):
        config = {
            "owner": "maintainer",
            "limits": {
                "source_age_days": 30,
                "error_rate": 0.05,
                "p95_ms": 15000,
                "quality_ok_rate": 0.95,
            },
        }
        report = inspect(config, [{"status": "ok", "total_ms": 100}], [], 1, True)
        self.assertIn("no_reviewed_feedback", report["alerts"])
        self.assertNotIn("index_incomplete", report["alerts"])

    def test_monitor_reports_missing_collection_as_incomplete(self):
        client = Mock()
        client.get_collection.side_effect = NotFoundError("missing")
        self.assertFalse(index_is_complete(client, "rules", []))

    def test_monitor_alerts_on_stale_or_unverified_index(self):
        config = {
            "owner": "maintainer",
            "limits": {
                "source_age_days": 30,
                "index_age_days": 7,
                "error_rate": 1,
                "p95_ms": 15000,
                "quality_ok_rate": 0.9,
            },
        }
        report = inspect(
            config, [{"status": "ok", "total_ms": 100}], [{"quality_ok": True}], 1, True, 8, False
        )
        self.assertIn("index_stale", report["alerts"])
        self.assertIn("index_state_missing_or_mismatched", report["alerts"])

    def test_monitor_distinguishes_provider_error_rates(self):
        config = {
            "owner": "maintainer",
            "limits": {
                "source_age_days": 30,
                "error_rate": 1,
                "rate_limit_rate": 0.1,
                "server_error_rate": 0.1,
                "p95_ms": 15000,
                "quality_ok_rate": 0.9,
            },
        }
        events = [
            {"status": "error", "error_type": "RateLimitError"},
            {"status": "error", "error_type": "ServerError"},
        ]
        report = inspect(config, events, [{"quality_ok": True}], 1, True)
        self.assertIn("high_429_rate", report["alerts"])
        self.assertIn("high_5xx_rate", report["alerts"])

    def test_monitor_counts_retried_provider_errors(self):
        config = {
            "owner": "maintainer",
            "limits": {
                "source_age_days": 30,
                "error_rate": 1,
                "rate_limit_rate": 0.1,
                "server_error_rate": 0.1,
                "p95_ms": 15000,
                "quality_ok_rate": 0.9,
            },
        }
        report = inspect(
            config,
            [{"status": "ok", "total_ms": 100, "rate_limit_retries": 1, "server_error_retries": 1}],
            [{"quality_ok": True}],
            1,
            True,
        )
        self.assertEqual(report["rate_limit_retries"], 1)
        self.assertIn("high_429_rate", report["alerts"])
        self.assertIn("high_5xx_rate", report["alerts"])

    def test_reviewed_feedback_creates_draft_case(self):
        dataset = {"dataset_version": "v1", "cases": []}
        feedback = {
            "id": "production-1",
            "question": "A rules question",
            "reference_answer": "A reviewed answer",
            "expected_evidence": ["core_rules:117"],
            "expect_abstention": False,
            "slice": "production_failure",
            "reviewed_by": "reviewer",
            "reviewed_at": "2026-12-08",
        }
        updated = import_case(dataset, feedback)
        self.assertEqual(updated["cases"][0]["review_status"], "draft")
        self.assertEqual(updated["cases"][0]["origin"], "reviewed_production_failure")
        feedback.update({"id": "production-2", "expect_abstention": True, "expected_evidence": []})
        self.assertEqual(import_case(updated, feedback)["cases"][-1]["expected_evidence"], [])

    def test_gate_rejects_partial_index_and_unreviewed_labels(self):
        run = {
            "metadata": {
                "mode": "full",
                "is_full_suite": True,
                "completed": True,
                "source": {"matches": True},
                "corpus": {"complete": False},
                "extraction": {"complete": True},
                "dataset_version": "v1",
                "selected_case_ids": ["one"],
            },
            "summary": {"recall_at_5": 1.0},
            "cases": [{"id": "one", "retrieval": {"retrieved": []}}],
        }
        review = {
            "run_sha256": "abc",
            "reviewer": "reviewer",
            "review_method": "human",
            "reviewed_at": "2026-12-07",
            "cases": [
                {
                    "id": "one",
                    "correct": True,
                    "grounded": True,
                    "citations_supported": True,
                    "abstention_correct": True,
                    "claim_count": 1,
                    "supported_claim_count": 1,
                    "notes": "",
                    "retrieved_relevance": [],
                }
            ],
        }
        thresholds = {
            "status": "draft",
            "baseline_run_sha256": "baseline",
            "minimum": {
                key: 1.0
                for key in (
                    "recall_at_5",
                    "correct",
                    "grounded",
                    "citations_supported",
                    "abstention_correct",
                    "supported_claim_rate",
                )
            },
        }
        dataset = {"dataset_version": "v1", "cases": [{"id": "one", "review_status": "draft"}]}
        failures = evaluate_gate(run, review, thresholds, "abc", dataset)
        self.assertTrue(any("incomplete" in failure for failure in failures))
        self.assertTrue(any("unapproved" in failure for failure in failures))
        self.assertTrue(any("thresholds" in failure for failure in failures))
        run["metadata"]["corpus"]["complete"] = True
        dataset["cases"][0]["review_status"] = "approved"
        self.assertIn(
            "approved reference labels need reviewer and date",
            evaluate_gate(run, review, thresholds, "abc", dataset),
        )
        dataset["cases"][0]["reviewed_by"] = "reviewer"
        dataset["cases"][0]["reviewed_at"] = "2026-12-09"
        thresholds["status"] = "approved"
        self.assertEqual(evaluate_gate(run, review, thresholds, "abc", dataset), [])
        review["review_method"] = "ai"
        self.assertIn(
            "candidate needs a dated authorized review",
            evaluate_gate(run, review, thresholds, "abc", dataset),
        )
        review["review_method"] = "delegated_ai"
        self.assertIn(
            "candidate needs a dated authorized review",
            evaluate_gate(run, review, thresholds, "abc", dataset),
        )
        review["review_authorization"] = "user_delegated"
        self.assertEqual(evaluate_gate(run, review, thresholds, "abc", dataset), [])
        review["cases"][0]["retrieved_relevance"] = [
            {"evidence_id": "core_rules:001", "relevant": False}
        ]
        run["cases"][0]["retrieval"]["retrieved"] = ["core_rules:001"]
        thresholds["maximum"] = {"irrelevant_at_5": 0.0}
        self.assertTrue(
            any(
                "irrelevant@5" in item
                for item in evaluate_gate(run, review, thresholds, "abc", dataset)
            )
        )
        thresholds.pop("maximum")
        review["cases"][0]["retrieved_relevance"] = []
        run["cases"][0]["retrieval"]["retrieved"] = []
        review["review_method"] = "human"
        review["cases"].append(review["cases"][0].copy())
        self.assertIn(
            "candidate review case IDs are incomplete, duplicated, or mismatched",
            evaluate_gate(run, review, thresholds, "abc", dataset),
        )

    def test_gate_validates_baseline_review_completeness(self):
        run = {"cases": [{"id": "one", "retrieval": {"retrieved": ["core_rules:001"]}}]}
        review = {
            "run_sha256": "hash",
            "reviewer": "reviewer",
            "review_method": "human",
            "reviewed_at": "2026-12-10",
            "cases": [
                {
                    "id": "one",
                    "correct": True,
                    "grounded": True,
                    "citations_supported": True,
                    "abstention_correct": True,
                    "claim_count": 1,
                    "supported_claim_count": 1,
                    "retrieved_relevance": [{"evidence_id": "core_rules:001", "relevant": None}],
                }
            ],
        }
        self.assertTrue(
            any(
                "retrieval relevance" in failure
                for failure in review_failures(run, review, "hash", "baseline")
            )
        )
        review["cases"][0]["retrieved_relevance"][0]["relevant"] = True
        self.assertEqual(review_failures(run, review, "hash", "baseline"), [])
        review["cases"][0]["supported_claim_count"] = 0
        self.assertTrue(
            any(
                "unsupported claims" in failure
                for failure in review_failures(run, review, "hash", "baseline")
            )
        )

    def test_gate_rejects_per_case_retrieval_regression(self):
        run = {
            "metadata": {
                "mode": "full",
                "is_full_suite": True,
                "completed": True,
                "source": {"matches": True},
                "corpus": {"complete": True},
                "extraction": {"complete": True},
                "dataset_version": "v1",
                "selected_case_ids": ["one"],
            },
            "summary": {"recall_at_5": 0.5},
            "cases": [{"id": "one", "retrieval": {"recall_at_5": 0.5}}],
        }
        previous = {"cases": [{"id": "one", "retrieval": {"recall_at_5": 1.0}}]}
        review_case = {
            "id": "one",
            "correct": True,
            "grounded": True,
            "citations_supported": True,
            "abstention_correct": True,
        }
        review = {
            "run_sha256": "abc",
            "reviewer": "reviewer",
            "review_method": "human",
            "reviewed_at": "2026-12-08",
            "cases": [review_case],
        }
        thresholds = {
            "status": "approved",
            "baseline_run_sha256": "baseline",
            "minimum": {
                key: 0.0
                for key in (
                    "recall_at_5",
                    "correct",
                    "grounded",
                    "citations_supported",
                    "abstention_correct",
                )
            },
        }
        dataset = {
            "dataset_version": "v1",
            "cases": [
                {
                    "id": "one",
                    "review_status": "approved",
                    "reviewed_by": "reviewer",
                    "reviewed_at": "2026-12-09",
                }
            ],
        }
        failures = evaluate_gate(run, review, thresholds, "abc", dataset, baseline_run=previous)
        self.assertIn("one retrieval recall regressed", failures)

    def test_gate_rejects_changed_dataset_and_current_index(self):
        run = {
            "metadata": {
                "mode": "full",
                "is_full_suite": True,
                "completed": True,
                "source": {"matches": True, "actual_sha256": {"a": "old"}},
                "corpus": {"complete": True, "index_sha256": "old"},
                "extraction": {"complete": True},
                "dataset_version": "v1",
                "dataset_sha256": "old",
                "selected_case_ids": ["one"],
            },
            "summary": {"recall_at_5": 1.0},
            "cases": [{"id": "one"}],
        }
        review = {
            "run_sha256": "abc",
            "reviewer": "reviewer",
            "review_method": "human",
            "reviewed_at": "2026-12-08",
            "cases": [
                {
                    "id": "one",
                    "correct": True,
                    "grounded": True,
                    "citations_supported": True,
                    "abstention_correct": True,
                }
            ],
        }
        thresholds = {
            "status": "approved",
            "baseline_run_sha256": "baseline",
            "minimum": {
                key: 0
                for key in (
                    "recall_at_5",
                    "correct",
                    "grounded",
                    "citations_supported",
                    "abstention_correct",
                )
            },
        }
        dataset = {
            "dataset_version": "v1",
            "cases": [
                {
                    "id": "one",
                    "review_status": "approved",
                    "reviewed_by": "reviewer",
                    "reviewed_at": "2026-12-09",
                }
            ],
        }
        failures = evaluate_gate(
            run,
            review,
            thresholds,
            "abc",
            dataset,
            dataset_sha256="new",
            current_source={"matches": True, "actual_sha256": {"a": "new"}},
            current_corpus={"complete": True, "index_sha256": "new"},
        )
        self.assertTrue(any("dataset changed" in item for item in failures))
        self.assertTrue(any("source changed" in item for item in failures))
        self.assertTrue(any("index changed" in item for item in failures))

    def test_review_report_separates_quality_from_irrelevant_results(self):
        run = {"cases": [{"id": "one", "slice": "core", "latency_seconds": 2}]}
        review = {
            "cases": [
                {
                    "id": "one",
                    "correct": True,
                    "grounded": False,
                    "citations_supported": True,
                    "abstention_correct": True,
                    "claim_count": 2,
                    "supported_claim_count": 1,
                    "retrieved_relevance": [{"evidence_id": "core_rules:001", "relevant": False}],
                }
            ]
        }
        report = review_report(run, review)["core"]
        self.assertEqual(report["correct"], 1)
        self.assertEqual(report["grounded"], 0)
        self.assertEqual(report["reviewed_irrelevant_rate"], 1)
        self.assertEqual(report["supported_claim_rate"], 0.5)

    def test_gate_requires_review_of_every_retrieved_result(self):
        run = {
            "metadata": {
                "mode": "full",
                "is_full_suite": True,
                "completed": True,
                "source": {"matches": True},
                "corpus": {"complete": True},
                "extraction": {"complete": True},
                "dataset_version": "v1",
                "selected_case_ids": ["one"],
            },
            "summary": {"recall_at_5": 1.0},
            "cases": [{"id": "one", "retrieval": {"retrieved": ["core_rules:001"]}}],
        }
        review = {
            "run_sha256": "abc",
            "reviewer": "reviewer",
            "review_method": "human",
            "reviewed_at": "2026-12-09",
            "cases": [
                {
                    "id": "one",
                    "correct": True,
                    "grounded": True,
                    "citations_supported": True,
                    "abstention_correct": True,
                    "retrieved_relevance": [{"evidence_id": "core_rules:001", "relevant": None}],
                }
            ],
        }
        thresholds = {
            "status": "approved",
            "baseline_run_sha256": "baseline",
            "minimum": {
                key: 0
                for key in (
                    "recall_at_5",
                    "correct",
                    "grounded",
                    "citations_supported",
                    "abstention_correct",
                )
            },
        }
        dataset = {
            "dataset_version": "v1",
            "cases": [
                {
                    "id": "one",
                    "review_status": "approved",
                    "reviewed_by": "reviewer",
                    "reviewed_at": "2026-12-09",
                }
            ],
        }
        failures = evaluate_gate(run, review, thresholds, "abc", dataset)
        self.assertTrue(any("retrieval relevance" in item for item in failures))

    def test_gate_rejects_answer_regression_even_above_threshold(self):
        run = {
            "metadata": {
                "mode": "full",
                "is_full_suite": True,
                "completed": True,
                "source": {"matches": True},
                "corpus": {"complete": True},
                "extraction": {"complete": True},
                "dataset_version": "v1",
                "selected_case_ids": ["one"],
            },
            "summary": {"recall_at_5": 1.0},
            "cases": [{"id": "one"}],
        }
        review = {
            "run_sha256": "abc",
            "reviewer": "reviewer",
            "review_method": "human",
            "reviewed_at": "2026-12-08",
            "cases": [
                {
                    "id": "one",
                    "correct": False,
                    "grounded": True,
                    "citations_supported": True,
                    "abstention_correct": True,
                    "notes": "Wrong ruling",
                }
            ],
        }
        previous = {
            "cases": [
                {
                    "id": "one",
                    "correct": True,
                    "grounded": True,
                    "citations_supported": True,
                    "abstention_correct": True,
                }
            ]
        }
        thresholds = {
            "status": "approved",
            "baseline_run_sha256": "baseline",
            "minimum": {
                key: 0
                for key in (
                    "recall_at_5",
                    "correct",
                    "grounded",
                    "citations_supported",
                    "abstention_correct",
                )
            },
        }
        dataset = {
            "dataset_version": "v1",
            "cases": [
                {
                    "id": "one",
                    "review_status": "approved",
                    "reviewed_by": "reviewer",
                    "reviewed_at": "2026-12-09",
                }
            ],
        }
        failures = evaluate_gate(run, review, thresholds, "abc", dataset, baseline_review=previous)
        self.assertIn("one regressed from the reviewed baseline", failures)


if __name__ == "__main__":
    unittest.main()
