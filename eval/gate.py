"""Block a release unless the index, dataset, review, and quality meet a gate.

Usage: python eval/gate.py eval/runs/<full-run>.json <review.yaml> <thresholds.yaml>
"""

import argparse
import json
from pathlib import Path

import yaml

from eval_core import load_dataset, sha256


def evaluate_gate(run: dict, review: dict, thresholds: dict, run_sha256: str,
                  dataset: dict) -> list[str]:
    failures = []
    meta = run["metadata"]
    if meta["mode"] != "full" or not meta["is_full_suite"] or not meta.get("completed"):
        failures.append("run is not a full-suite answer evaluation")
    if not (meta.get("source") or {}).get("matches") or not (meta.get("corpus") or {}).get("complete"):
        failures.append("source or index is incomplete/stale")
    if meta["dataset_version"] != dataset["dataset_version"]:
        failures.append("dataset version mismatch")
    if any(case.get("review_status") != "approved" for case in dataset["cases"]):
        failures.append("dataset contains unapproved reference labels")
    if review.get("run_sha256") != run_sha256:
        failures.append("review is for a different run")
    if not review.get("reviewer") or not review.get("reviewed_at"):
        failures.append("reviewer and review date are required")
    if thresholds.get("status") != "approved":
        failures.append("thresholds are not approved")
    reviews = {case["id"]: case for case in review.get("cases", [])}
    if set(reviews) != {case["id"] for case in run["cases"]}:
        failures.append("review case IDs do not match run")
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
    retrieval_min = thresholds.get("minimum", {}).get("recall_at_5")
    recall = run["summary"].get("recall_at_5")
    if not isinstance(retrieval_min, (int, float)) or recall is None or recall < retrieval_min:
        failures.append(f"recall@5 {recall} below or missing threshold {retrieval_min}")
    if len(run["cases"]) != len(dataset["cases"]):
        failures.append("run does not cover every dataset case")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("thresholds", type=Path)
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    review = yaml.safe_load(args.review.read_text(encoding="utf-8"))
    thresholds = yaml.safe_load(args.thresholds.read_text(encoding="utf-8"))
    dataset = load_dataset(Path(__file__).resolve().parent.parent / run["metadata"]["dataset_file"])
    failures = evaluate_gate(run, review, thresholds, sha256(args.run), dataset)
    if failures:
        for failure in failures:
            print("FAIL:", failure)
        raise SystemExit(1)
    print("PASS: release quality gate")


if __name__ == "__main__":
    main()
