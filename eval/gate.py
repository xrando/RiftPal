"""Block a release unless the index, dataset, review, and quality meet a gate.

Usage: python eval/gate.py eval/runs/<full-run>.json <review.yaml> <thresholds.yaml>
"""

import argparse
import hashlib
import json
import math
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import yaml

from eval_core import ROOT, corpus_report, extraction_report, load_dataset, save_run, sha256, source_report


def review_report(run: dict, review: dict) -> dict:
    """Summarize human labels and latency by named dataset slice."""
    reviewed = {case["id"]: case for case in review.get("cases", [])}
    fields = ("correct", "grounded", "citations_supported", "abstention_correct")
    result = {}
    for slice_name in sorted({row["slice"] for row in run["cases"]}):
        rows = [row for row in run["cases"] if row["slice"] == slice_name]
        labels = [reviewed.get(row["id"], {}) for row in rows]
        rates = {field: (sum(label[field] for label in labels) / len(labels)
                         if labels and all(type(label.get(field)) is bool for label in labels) else None)
                 for field in fields}
        relevance = [item["relevant"] for label in labels
                     for item in label.get("retrieved_relevance", [])
                     if type(item.get("relevant")) is bool]
        latencies = sorted(row["latency_seconds"] for row in rows
                           if isinstance(row.get("latency_seconds"), (int, float)))
        result[slice_name] = {"cases": len(rows), **rates,
                              "reviewed_irrelevant_rate":
                              sum(not value for value in relevance) / len(relevance) if relevance else None,
                              "p50_latency_seconds": latencies[math.ceil(len(latencies) * .5) - 1] if latencies else None,
                              "p95_latency_seconds": latencies[math.ceil(len(latencies) * .95) - 1] if latencies else None}
    return result


def evaluate_gate(run: dict, review: dict, thresholds: dict, run_sha256: str,
                  dataset: dict, dataset_sha256: str | None = None,
                  current_source: dict | None = None,
                  baseline_review: dict | None = None,
                  current_corpus: dict | None = None,
                  baseline_run: dict | None = None,
                  current_config: dict | None = None) -> list[str]:
    failures = []
    meta = run["metadata"]
    if meta["mode"] != "full" or not meta["is_full_suite"] or not meta.get("completed"):
        failures.append("run is not a full-suite answer evaluation")
    if meta.get("git_dirty"):
        failures.append("candidate run was made from a dirty checkout")
    if not (meta.get("source") or {}).get("matches") or not (meta.get("corpus") or {}).get("complete"):
        failures.append("source or index is incomplete/stale")
    if not (meta.get("extraction") or {}).get("complete"):
        failures.append("source extraction is incomplete")
    if meta["dataset_version"] != dataset["dataset_version"]:
        failures.append("dataset version mismatch")
    if dataset_sha256 is not None and meta.get("dataset_sha256") != dataset_sha256:
        failures.append("dataset changed since the run")
    if current_source is not None and (not current_source["matches"] or
                                       current_source["actual_sha256"] != meta["source"]["actual_sha256"] or
                                       current_source.get("manifest_sha256") != meta["source"].get("manifest_sha256")):
        failures.append("source changed since the run")
    if current_corpus is not None and (not current_corpus["complete"] or
                                       current_corpus["index_sha256"] != meta["corpus"]["index_sha256"]):
        failures.append("index changed or became incomplete since the run")
    if current_config is not None and any(meta.get(key) != value for key, value in current_config.items()):
        failures.append("code, parser, prompt, or model changed since the run")
    if any(case.get("review_status") != "approved" for case in dataset["cases"]):
        failures.append("dataset contains unapproved reference labels")
    if any(case.get("review_status") == "approved" and
           (not case.get("reviewed_by") or not case.get("reviewed_at"))
           for case in dataset["cases"]):
        failures.append("approved reference labels need reviewer and date")
    if review.get("run_sha256") != run_sha256:
        failures.append("review is for a different run")
    if not review.get("reviewer") or not review.get("reviewed_at"):
        failures.append("reviewer and review date are required")
    if review.get("review_method") != "human":
        failures.append("human review method is required")
    if thresholds.get("status") != "approved":
        failures.append("thresholds are not approved")
    if thresholds.get("dataset_version") and thresholds["dataset_version"] != dataset["dataset_version"]:
        failures.append("thresholds use a different dataset version")
    if not thresholds.get("baseline_run_sha256"):
        failures.append("thresholds lack a measured baseline run")
    reviews = {case["id"]: case for case in review.get("cases", [])}
    if len(reviews) != len(review.get("cases", [])):
        failures.append("review contains duplicate case IDs")
    if set(reviews) != {case["id"] for case in run["cases"]}:
        failures.append("review case IDs do not match run")
    for row in run["cases"]:
        expected_ids = (row.get("retrieval") or {}).get("retrieved")
        if expected_ids is None or row["id"] not in reviews:
            continue
        labels = reviews[row["id"]].get("retrieved_relevance", [])
        if ([item.get("evidence_id") for item in labels] != expected_ids or
                any(type(item.get("relevant")) is not bool for item in labels)):
            failures.append(f"{row['id']} has missing or mismatched retrieval relevance reviews")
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
    for case in reviews.values():
        if any(case.get(field) is False for field in fields) and not case.get("notes", "").strip():
            failures.append(f"{case['id']} has a failed review field without notes")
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
    if not isinstance(retrieval_min, (int, float)) or recall is None or recall < retrieval_min:
        failures.append(f"recall@5 {recall} below or missing threshold {retrieval_min}")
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
    parser.add_argument("--baseline-run", type=Path,
                        help="Measured baseline run used to set thresholds")
    parser.add_argument("--baseline-review", type=Path,
                        help="Reviewed baseline sheet for per-case regression checks")
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    review = yaml.safe_load(args.review.read_text(encoding="utf-8"))
    thresholds = yaml.safe_load(args.thresholds.read_text(encoding="utf-8"))
    dataset_path = ROOT / run["metadata"]["dataset_file"]
    dataset = load_dataset(dataset_path)
    baseline_review = yaml.safe_load(args.baseline_review.read_text(encoding="utf-8")) if args.baseline_review else None
    baseline_run = json.loads(args.baseline_run.read_text(encoding="utf-8")) if args.baseline_run else None
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from chromadb import PersistentClient
    from rag_chain import CHROMA_DIR, COLLECTION_NAME, EMBEDDING_MODEL, LLM_MODEL, SYSTEM_PROMPT
    chunks = json.loads((ROOT / "data/processed/chunks.json").read_text(encoding="utf-8"))
    stored = PersistentClient(path=str(CHROMA_DIR)).get_collection(COLLECTION_NAME).get(include=["documents"])
    current_corpus = corpus_report(chunks, stored)
    current_config = {
        "git_revision": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                       capture_output=True, text=True, check=True).stdout.strip(),
        "git_dirty": bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                                         capture_output=True, text=True, check=True).stdout),
        "parser_sha256": sha256(ROOT / "src/parse.py"),
        "code_sha256": {name: sha256(ROOT / name) for name in
                        ("eval/run_eval.py", "eval/eval_core.py", "src/rag_chain.py",
                         "src/index.py", "src/parse.py")},
        "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        "embedding_model": EMBEDDING_MODEL, "llm_model": LLM_MODEL,
    }
    failures = evaluate_gate(run, review, thresholds, sha256(args.run), dataset,
                             sha256(dataset_path), source_report(dataset), baseline_review,
                             current_corpus, baseline_run, current_config)
    if not extraction_report(dataset, chunks)["complete"]:
        failures.append("current source extraction is incomplete")
    if thresholds.get("baseline_run_sha256") and not args.baseline_review:
        failures.append("reviewed baseline required for regression comparison")
    if thresholds.get("baseline_run_sha256") and not args.baseline_run:
        failures.append("measured baseline run required")
    if args.baseline_run and sha256(args.baseline_run) != thresholds.get("baseline_run_sha256"):
        failures.append("baseline run does not match approved thresholds")
    if baseline_run and baseline_review and baseline_review.get("run_sha256") != sha256(args.baseline_run):
        failures.append("baseline review is for a different run")
    if baseline_review and (baseline_review.get("review_method") != "human" or
                            not baseline_review.get("reviewer") or not baseline_review.get("reviewed_at")):
        failures.append("baseline review must be a dated human review")
    if baseline_run and (baseline_run["metadata"].get("mode") != "full" or
                         not baseline_run["metadata"].get("completed") or
                         not baseline_run["metadata"].get("is_full_suite") or
                         {case["id"] for case in baseline_run["cases"]} !=
                         {case["id"] for case in dataset["cases"]}):
        failures.append("measured baseline is incomplete or covers different cases")
    if baseline_review and (len(baseline_review.get("cases", [])) != len(dataset["cases"]) or
                            {case["id"] for case in baseline_review["cases"]} !=
                            {case["id"] for case in dataset["cases"]}):
        failures.append("baseline review is incomplete or covers different cases")
    if baseline_run and baseline_run["metadata"].get("dataset_sha256") != run["metadata"].get("dataset_sha256"):
        failures.append("baseline and candidate use different datasets")
    report = review_report(run, review)
    decision = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "decision": "no-go" if failures else "go",
        "candidate_run_sha256": sha256(args.run),
        "candidate_review_sha256": sha256(args.review),
        "thresholds_sha256": sha256(args.thresholds),
        "baseline_run_sha256": sha256(args.baseline_run) if args.baseline_run else None,
        "baseline_review_sha256": sha256(args.baseline_review) if args.baseline_review else None,
        "by_slice": report, "failures": failures,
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
