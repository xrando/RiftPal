"""Behavioral tests for evaluation signals and release blocking."""

import tempfile
import unittest
import json
import os
from collections import deque
from pathlib import Path
from unittest.mock import patch

from eval_core import answer_signals, corpus_report, invalid_evidence_labels, retrieval_score, save_run
from gate import evaluate_gate
from monitor import inspect
from telemetry import record_query
from index import wait_for_budget


class EvaluationTests(unittest.TestCase):
    def test_corpus_detects_missing_extra_and_stale_text(self):
        chunks = [{"id": "a", "text": "new", "source": "core_rules"},
                  {"id": "b", "text": "same", "source": "core_rules"}]
        report = corpus_report(chunks, {"ids": ["a", "c"], "documents": ["old", "extra"]})
        self.assertFalse(report["complete"])
        self.assertEqual(report["missing_ids"], ["b"])
        self.assertEqual(report["extra_ids"], ["c"])
        self.assertEqual(report["stale_text_ids"], ["a"])

    def test_index_budget_waits_for_rolling_token_window(self):
        recent = deque([(0.0, 8000)])
        with patch("index.time.monotonic", side_effect=[10.0, 62.0]), \
             patch("index.time.sleep") as sleep:
            wait_for_budget(recent, 5000)
        sleep.assert_called_once_with(52.0)
        self.assertEqual(list(recent), [(62.0, 5000)])

    def test_retrieval_metrics_use_source_qualified_rules(self):
        case = {"expected_evidence": ["tournament_rules:402"]}
        score = retrieval_score(case, [
            {"source": "core_rules", "rule_number": "402."},
            {"source": "tournament_rules", "rule_number": "402."},
        ])
        self.assertEqual(score["recall_at_5"], 1)
        self.assertEqual(score["reciprocal_rank"], 0.5)

    def test_dataset_evidence_must_exist_in_corpus(self):
        dataset = {"cases": [{"expected_evidence": ["core_rules:999"]}]}
        chunks = [{"source": "core_rules", "rule_number": "001."}]
        self.assertEqual(invalid_evidence_labels(dataset, chunks), ["core_rules:999"])

    def test_answer_signals_reject_fabricated_rule_ids(self):
        case = {"expect_abstention": False}
        signals = answer_signals(case, "The rule says so (Rule 999).",
                                 [{"source": "core_rules", "rule_number": "001."}])
        self.assertFalse(signals["citation_ids_valid"])
        self.assertTrue(signals["abstention_signal_ok"])

    def test_run_artifacts_never_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            first = save_run(Path(directory), {"cases": []})
            second = save_run(Path(directory), {"cases": []})
            self.assertNotEqual(first, second)
            self.assertTrue(first.exists() and second.exists())

    def test_telemetry_excludes_question_and_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "metrics.jsonl"
            with patch.dict(os.environ, {"RIFTPAL_METRICS_PATH": str(path)}):
                record_query({"request_id": "one", "status": "ok", "question": "secret question",
                              "answer": "secret answer", "total_ms": 10})
            event = json.loads(path.read_text())
            self.assertNotIn("question", event)
            self.assertNotIn("answer", event)
            self.assertEqual(event["total_ms"], 10)

    def test_monitor_alerts_on_missing_quality_feedback(self):
        config = {"owner": "maintainer", "limits": {"source_age_days": 30,
                  "error_rate": 0.05, "p95_ms": 15000, "quality_ok_rate": 0.95}}
        report = inspect(config, [{"status": "ok", "total_ms": 100}], [], 1, True)
        self.assertIn("no_reviewed_feedback", report["alerts"])
        self.assertNotIn("index_incomplete", report["alerts"])

    def test_gate_rejects_partial_index_and_unreviewed_labels(self):
        run = {"metadata": {"mode": "full", "is_full_suite": True,
                            "completed": True,
                            "source": {"matches": True}, "corpus": {"complete": False},
                            "dataset_version": "v1"},
               "summary": {"recall_at_5": 1.0}, "cases": [{"id": "one"}]}
        review = {"run_sha256": "abc", "reviewer": "reviewer", "reviewed_at": "2026-12-07",
                  "cases": [{"id": "one", "correct": True, "grounded": True,
                             "citations_supported": True, "abstention_correct": True,
                             "notes": ""}]}
        thresholds = {"status": "draft", "minimum": {key: 1.0 for key in
                      ("recall_at_5", "correct", "grounded", "citations_supported", "abstention_correct")}}
        dataset = {"dataset_version": "v1", "cases": [{"id": "one", "review_status": "draft"}]}
        failures = evaluate_gate(run, review, thresholds, "abc", dataset)
        self.assertTrue(any("incomplete" in failure for failure in failures))
        self.assertTrue(any("unapproved" in failure for failure in failures))
        self.assertTrue(any("thresholds" in failure for failure in failures))
        run["metadata"]["corpus"]["complete"] = True
        dataset["cases"][0]["review_status"] = "approved"
        thresholds["status"] = "approved"
        self.assertEqual(evaluate_gate(run, review, thresholds, "abc", dataset), [])


if __name__ == "__main__":
    unittest.main()
