"""Block a release unless the index, dataset, review, and quality meet a gate.

Usage: python eval/gate.py eval/runs/<full-run>.json <review.yaml> <thresholds.yaml>
"""

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import yaml

from eval_core import (
    PRICING_PATH,
    ROOT,
    corpus_report,
    extraction_report,
    load_dataset,
    save_run,
    sha256,
    source_report,
)


def review_report(run: dict, review: dict) -> dict:
    """Summarize human labels and latency by named dataset slice."""
    reviewed = {case["id"]: case for case in review.get("cases", [])}
    fields = ("correct", "grounded", "citations_supported", "abstention_correct")
    result = {}
    for slice_name in sorted({row["slice"] for row in run["cases"]}):
        rows = [row for row in run["cases"] if row["slice"] == slice_name]
        labels = [reviewed.get(row["id"], {}) for row in rows]
        rates = {
            field: (
                sum(label[field] for label in labels) / len(labels)
                if labels and all(type(label.get(field)) is bool for label in labels)
                else None
            )
            for field in fields
        }
        relevance = [
            item["relevant"]
            for label in labels
            for item in label.get("retrieved_relevance", [])
            if type(item.get("relevant")) is bool
        ]
        claim_counts = [
            (label.get("claim_count"), label.get("supported_claim_count")) for label in labels
        ]
        claims_valid = all(
            type(total) is int and type(supported) is int and 0 <= supported <= total
            for total, supported in claim_counts
        )
        total_claims = sum(total for total, _ in claim_counts) if claims_valid else 0
        latencies = sorted(
            row["latency_seconds"]
            for row in rows
            if isinstance(row.get("latency_seconds"), (int, float))
        )
        result[slice_name] = {
            "cases": len(rows),
            **rates,
            "supported_claim_rate": sum(supported for _, supported in claim_counts) / total_claims
            if claims_valid and total_claims
            else None,
            "reviewed_irrelevant_rate": sum(not value for value in relevance) / len(relevance)
            if relevance
            else None,
            "p50_latency_seconds": latencies[math.ceil(len(latencies) * 0.5) - 1]
            if latencies
            else None,
            "p95_latency_seconds": latencies[math.ceil(len(latencies) * 0.95) - 1]
            if latencies
            else None,
        }
    return result


def review_is_authorized(review: dict) -> bool:
    """Accept a human review or an explicitly user-delegated AI review."""
    return review.get("review_method") == "human" or (
        review.get("review_method") == "delegated_ai"
        and review.get("review_authorization") == "user_delegated"
    )


def review_failures(run: dict, review: dict, run_hash: str, label: str) -> list[str]:
    """Require a complete, dated authorized review tied to exact results."""
    failures = []
    fields = ("correct", "grounded", "citations_supported", "abstention_correct")
    rows = run.get("cases", [])
    cases = review.get("cases", [])
    reviewed = {case["id"]: case for case in cases}
    if review.get("run_sha256") != run_hash:
        failures.append(f"{label} review is for a different run")
    if (
        not review.get("reviewer")
        or not review.get("reviewed_at")
        or not review_is_authorized(review)
    ):
        failures.append(f"{label} needs a dated authorized review")
    if len(reviewed) != len(cases) or set(reviewed) != {row["id"] for row in rows}:
        failures.append(f"{label} review case IDs are incomplete, duplicated, or mismatched")
    for row in rows:
        case = reviewed.get(row["id"])
        if case is None:
            continue
        if any(type(case.get(field)) is not bool for field in fields):
            failures.append(f"{label} {row['id']} has missing or non-boolean quality reviews")
        total = case.get("claim_count")
        supported = case.get("supported_claim_count")
        if type(total) is not int or type(supported) is not int or not 0 <= supported <= total:
            failures.append(f"{label} {row['id']} has missing or invalid claim counts")
        elif case.get("grounded") is True and supported != total:
            failures.append(f"{label} {row['id']} is grounded but has unsupported claims")
        elif case.get("grounded") is False and total and supported == total:
            failures.append(
                f"{label} {row['id']} is ungrounded but all claims are marked supported"
            )
        if (
            any(case.get(field) is False for field in fields)
            and not str(case.get("notes") or "").strip()
        ):
            failures.append(f"{label} {row['id']} has a failed review field without notes")
        expected = (row.get("retrieval") or {}).get("retrieved")
        labels = case.get("retrieved_relevance", [])
        if (
            expected is None
            or [item.get("evidence_id") for item in labels] != expected
            or any(type(item.get("relevant")) is not bool for item in labels)
        ):
            failures.append(
                f"{label} {row['id']} has missing or mismatched retrieval relevance reviews"
            )
    return failures


def evaluate_gate(
    run: dict,
    review: dict,
    thresholds: dict,
    run_sha256: str,
    dataset: dict,
    dataset_sha256: str | None = None,
    current_source: dict | None = None,
    baseline_review: dict | None = None,
    current_corpus: dict | None = None,
    baseline_run: dict | None = None,
    current_config: dict | None = None,
) -> list[str]:
    failures = []
    meta = run["metadata"]
    if meta["mode"] != "full" or not meta["is_full_suite"] or not meta.get("completed"):
        failures.append("run is not a full-suite answer evaluation")
    if meta.get("git_dirty"):
        failures.append("candidate run was made from a dirty checkout")
    if not (meta.get("source") or {}).get("matches") or not (meta.get("corpus") or {}).get(
        "complete"
    ):
        failures.append("source or index is incomplete/stale")
    if not (meta.get("extraction") or {}).get("complete"):
        failures.append("source extraction is incomplete")
    if meta["dataset_version"] != dataset["dataset_version"]:
        failures.append("dataset version mismatch")
    if dataset_sha256 is not None and meta.get("dataset_sha256") != dataset_sha256:
        failures.append("dataset changed since the run")
    if current_source is not None and (
        not current_source["matches"]
        or current_source["actual_sha256"] != meta["source"]["actual_sha256"]
        or current_source.get("manifest_sha256") != meta["source"].get("manifest_sha256")
    ):
        failures.append("source changed since the run")
    if current_corpus is not None and (
        not current_corpus["complete"]
        or current_corpus["index_sha256"] != meta["corpus"]["index_sha256"]
        or current_corpus.get("metadata_sha256") != meta["corpus"].get("metadata_sha256")
    ):
        failures.append("index changed or became incomplete since the run")
    if current_config is not None and any(
        meta.get(key) != value for key, value in current_config.items()
    ):
        failures.append("code, parser, prompt, or model changed since the run")
    if any(case.get("review_status") != "approved" for case in dataset["cases"]):
        failures.append("dataset contains unapproved reference labels")
    if any(
        case.get("review_status") == "approved"
        and (not case.get("reviewed_by") or not case.get("reviewed_at"))
        for case in dataset["cases"]
    ):
        failures.append("approved reference labels need reviewer and date")
    if any(
        case.get("review_method") == "delegated_ai"
        and case.get("review_authorization") != "user_delegated"
        for case in dataset["cases"]
    ):
        failures.append("delegated AI dataset labels need user authorization")
    failures.extend(review_failures(run, review, run_sha256, "candidate"))
    if thresholds.get("status") != "approved":
        failures.append("thresholds are not approved")
    if (
        thresholds.get("dataset_version")
        and thresholds["dataset_version"] != dataset["dataset_version"]
    ):
        failures.append("thresholds use a different dataset version")
    if not thresholds.get("baseline_run_sha256"):
        failures.append("thresholds lack a measured baseline run")
    reviews = {case["id"]: case for case in review.get("cases", [])}
    fields = ("correct", "grounded", "citations_supported", "abstention_correct")
    for field in fields:
        values = [case.get(field) for case in reviews.values()]
        if not values or any(type(value) is not bool for value in values):
            failures.append(f"{field} has missing or non-boolean reviews")
            continue
        rate = sum(values) / len(values)
        minimum = thresholds.get("minimum", {}).get(field)
        if not isinstance(minimum, (int, float)) or not 0 <= minimum <= 1:
            failures.append(f"{field} threshold missing or invalid")
        elif rate < minimum:
            failures.append(f"{field} rate {rate:.3f} below {minimum:.3f}")
    claim_counts = [
        (case.get("claim_count"), case.get("supported_claim_count")) for case in reviews.values()
    ]
    claim_min = thresholds.get("minimum", {}).get("supported_claim_rate")
    if (
        type(claim_min) not in (int, float)
        or not 0 <= claim_min <= 1
        or not claim_counts
        or any(
            type(total) is not int or type(supported) is not int or not 0 <= supported <= total
            for total, supported in claim_counts
        )
        or sum(total for total, _ in claim_counts) == 0
    ):
        failures.append(
            "supported_claim_rate threshold or reviewed claim counts missing or invalid"
        )
    else:
        rate = sum(supported for _, supported in claim_counts) / sum(
            total for total, _ in claim_counts
        )
        if rate < claim_min:
            failures.append(f"supported_claim_rate {rate:.3f} below {claim_min:.3f}")
    if baseline_review is not None:
        previous = {case["id"]: case for case in baseline_review.get("cases", [])}
        for case_id, case in reviews.items():
            old = previous.get(case_id)
            if old is None:
                continue
            if any(old.get(field) is True and case.get(field) is False for field in fields):
                failures.append(f"{case_id} regressed from the reviewed baseline")
    if baseline_run is not None:
        previous = {case["id"]: case for case in baseline_run.get("cases", [])}
        for row in run["cases"]:
            old_recall = (previous.get(row["id"], {}).get("retrieval") or {}).get("recall_at_5")
            new_recall = (row.get("retrieval") or {}).get("recall_at_5")
            if old_recall is not None and (new_recall is None or new_recall < old_recall):
                failures.append(f"{row['id']} retrieval recall regressed")
    retrieval_min = thresholds.get("minimum", {}).get("recall_at_5")
    recall = run["summary"].get("recall_at_5")
    if (
        type(retrieval_min) not in (int, float)
        or not 0 <= retrieval_min <= 1
        or recall is None
        or recall < retrieval_min
    ):
        failures.append(f"recall@5 {recall} below or missing threshold {retrieval_min}")
    irrelevant_max = thresholds.get("maximum", {}).get("irrelevant_at_5")
    if irrelevant_max is not None:
        labels = [
            item.get("relevant")
            for case in review.get("cases", [])
            for item in case.get("retrieved_relevance", [])
        ]
        if (
            type(irrelevant_max) not in (int, float)
            or not 0 <= irrelevant_max <= 1
            or not labels
            or any(type(value) is not bool for value in labels)
        ):
            failures.append("irrelevant@5 threshold or relevance reviews missing or invalid")
        else:
            rate = sum(not value for value in labels) / len(labels)
            if rate > irrelevant_max + 1e-9:
                failures.append(f"irrelevant@5 {rate:.3f} above {irrelevant_max:.3f}")
    if len(run["cases"]) != len(dataset["cases"]):
        failures.append("run does not cover every dataset case")
    if set(meta.get("selected_case_ids", [])) != {case["id"] for case in dataset["cases"]}:
        failures.append("selected case IDs do not match the dataset")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("thresholds", type=Path)
    parser.add_argument(
        "--baseline-run", type=Path, help="Measured baseline run used to set thresholds"
    )
    parser.add_argument(
        "--baseline-review",
        type=Path,
        help="Reviewed baseline sheet for per-case regression checks",
    )
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    review = yaml.safe_load(args.review.read_text(encoding="utf-8"))
    thresholds = yaml.safe_load(args.thresholds.read_text(encoding="utf-8"))
    dataset_path = ROOT / run["metadata"]["dataset_file"]
    dataset = load_dataset(dataset_path)
    baseline_review = (
        yaml.safe_load(args.baseline_review.read_text(encoding="utf-8"))
        if args.baseline_review
        else None
    )
    baseline_run = (
        json.loads(args.baseline_run.read_text(encoding="utf-8")) if args.baseline_run else None
    )
    import sys

    sys.path.insert(0, str(ROOT / "src"))
    from chromadb import PersistentClient
    from rag_chain import CHROMA_DIR, COLLECTION_NAME, EMBEDDING_MODEL, LLM_MODEL, SYSTEM_PROMPT

    chunks = json.loads((ROOT / "data/processed/chunks.json").read_text(encoding="utf-8"))
    stored = (
        PersistentClient(path=str(CHROMA_DIR))
        .get_collection(COLLECTION_NAME)
        .get(include=["documents", "metadatas"])
    )
    current_corpus = corpus_report(chunks, stored, EMBEDDING_MODEL)
    current_config = {
        "parser_sha256": sha256(ROOT / "src/parse.py"),
        "pricing_sha256": sha256(PRICING_PATH),
        "code_sha256": {
            name: sha256(ROOT / name)
            for name in (
                "eval/run_eval.py",
                "eval/eval_core.py",
                "src/rag_chain.py",
                "src/index.py",
                "src/parse.py",
                "src/telemetry.py",
            )
        },
        "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        "embedding_model": EMBEDDING_MODEL,
        "llm_model": LLM_MODEL,
    }
    failures = evaluate_gate(
        run,
        review,
        thresholds,
        sha256(args.run),
        dataset,
        sha256(dataset_path),
        source_report(dataset),
        baseline_review,
        current_corpus,
        baseline_run,
        current_config,
    )
    if not extraction_report(dataset, chunks)["complete"]:
        failures.append("current source extraction is incomplete")
    if thresholds.get("baseline_run_sha256") and not args.baseline_review:
        failures.append("reviewed baseline required for regression comparison")
    if thresholds.get("baseline_run_sha256") and not args.baseline_run:
        failures.append("measured baseline run required")
    if args.baseline_run and sha256(args.baseline_run) != thresholds.get("baseline_run_sha256"):
        failures.append("baseline run does not match approved thresholds")
    if (
        baseline_run
        and baseline_review
        and baseline_review.get("run_sha256") != sha256(args.baseline_run)
    ):
        failures.append("baseline review is for a different run")
    if baseline_run and baseline_review:
        failures.extend(
            review_failures(baseline_run, baseline_review, sha256(args.baseline_run), "baseline")
        )
    if baseline_run and (
        baseline_run["metadata"].get("mode") != "full"
        or not baseline_run["metadata"].get("completed")
        or not baseline_run["metadata"].get("is_full_suite")
        or baseline_run["metadata"].get("git_dirty")
        or not (baseline_run["metadata"].get("source") or {}).get("matches")
        or not (baseline_run["metadata"].get("corpus") or {}).get("complete")
        or not (baseline_run["metadata"].get("extraction") or {}).get("complete")
        or {case["id"] for case in baseline_run["cases"]}
        != {case["id"] for case in dataset["cases"]}
    ):
        failures.append("measured baseline is dirty, incomplete, or covers different cases")
    if baseline_review and (
        len(baseline_review.get("cases", [])) != len(dataset["cases"])
        or {case["id"] for case in baseline_review["cases"]}
        != {case["id"] for case in dataset["cases"]}
    ):
        failures.append("baseline review is incomplete or covers different cases")
    if baseline_run and baseline_run["metadata"].get("dataset_sha256") != run["metadata"].get(
        "dataset_sha256"
    ):
        failures.append("baseline and candidate use different datasets")
    report = review_report(run, review)
    decision = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "decision": "no-go" if failures else "go",
        "gate_sha256": sha256(ROOT / "eval/gate.py"),
        "candidate_run_sha256": sha256(args.run),
        "candidate_review_sha256": sha256(args.review),
        "thresholds_sha256": sha256(args.thresholds),
        "baseline_run_sha256": sha256(args.baseline_run) if args.baseline_run else None,
        "baseline_review_sha256": sha256(args.baseline_review) if args.baseline_review else None,
        "by_slice": report,
        "failures": failures,
    }
    decision_path = save_run(ROOT / "eval/runs", decision)
    print(f"Decision saved {decision_path}")
    if failures:
        print(json.dumps({"by_slice": report}, indent=2))
        for failure in failures:
            print("FAIL:", failure)
        raise SystemExit(1)
    print(json.dumps({"by_slice": report}, indent=2))
    print("PASS: release quality gate")


if __name__ == "__main__":
    main()
