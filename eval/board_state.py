"""Score opt-in board-state predictions against labeled screenshots.

Usage: python eval/board_state.py labels.yaml predictions.json
Each prediction needs source-backed human review of its ruling and citations.
"""

import argparse
import hashlib
import json
from pathlib import Path

import yaml


def evaluate(dataset: dict, predictions: dict, root: Path) -> dict:
    """Measure state reading, rulings, citations, and ambiguity abstention."""
    cases = dataset.get("cases", [])
    if not cases:
        raise ValueError("A nonempty labeled screenshot set is required")
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)) or set(predictions) != set(ids):
        raise ValueError("Prediction IDs must match unique labeled case IDs")
    rows = []
    for case in cases:
        if case.get("label_method") != "human" or not case.get("labeled_by"):
            raise ValueError(f"Human screenshot label is required: {case['id']}")
        path = root / case["screenshot"]
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != case["sha256"]:
            raise ValueError(f"Screenshot missing or changed: {case['id']}")
        predicted = predictions[case["id"]]
        expected_state = case["state"]
        observed_state = predicted.get("state", {})
        fields = list(expected_state)
        correct_fields = sum(observed_state.get(key) == expected_state[key] for key in fields)
        abstention_correct = predicted.get("abstained") is case["expect_abstention"]
        cited = set(predicted.get("citations", []))
        allowed = set(case.get("expected_rule_numbers", []))
        citations_valid = cited <= allowed and (case["expect_abstention"] or bool(cited))
        review = predicted.get("review", {})
        if (
            review.get("review_method") != "human"
            or not review.get("reviewer")
            or not review.get("reviewed_at")
        ):
            raise ValueError(f"Source-backed review is missing: {case['id']}")
        if (
            type(review.get("ruling_correct")) is not bool
            or type(review.get("citations_supported")) is not bool
        ):
            raise ValueError(f"Ruling and citation reviews are required: {case['id']}")
        rows.append(
            {
                "id": case["id"],
                "state_fields": len(fields),
                "state_fields_correct": correct_fields,
                "state_exact": correct_fields == len(fields),
                "abstention_correct": abstention_correct,
                "citation_ids_valid": citations_valid,
                "ruling_correct": review["ruling_correct"],
                "citations_supported": review["citations_supported"],
            }
        )
    total_fields = sum(row["state_fields"] for row in rows)
    return {
        "cases": len(rows),
        "state_field_accuracy": sum(row["state_fields_correct"] for row in rows) / total_fields
        if total_fields
        else None,
        "state_exact_rate": sum(row["state_exact"] for row in rows) / len(rows),
        "ruling_correct_rate": sum(row["ruling_correct"] for row in rows) / len(rows),
        "citation_id_valid_rate": sum(row["citation_ids_valid"] for row in rows) / len(rows),
        "citation_support_rate": sum(row["citations_supported"] for row in rows) / len(rows),
        "abstention_accuracy": sum(row["abstention_correct"] for row in rows) / len(rows),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("predictions", type=Path)
    args = parser.parse_args()
    dataset = yaml.safe_load(args.labels.read_text(encoding="utf-8"))
    predictions = json.loads(args.predictions.read_text(encoding="utf-8"))
    print(json.dumps(evaluate(dataset, predictions, args.labels.parent), indent=2))


if __name__ == "__main__":
    main()
