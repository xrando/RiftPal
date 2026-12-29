"""Turn an explicitly reviewed production failure into a draft offline case.

Input is a single JSON object with id, question, reference_answer,
expected_evidence, expect_abstention, slice, reviewed_by, and reviewed_at.
Raw user text is never read from the default telemetry stream.
"""

import argparse
import json
from pathlib import Path

import yaml

from eval_core import ROOT, load_dataset


def import_case(dataset: dict, feedback: dict) -> dict:
    """Validate a reviewed failure and append it without approving its label."""
    required = (
        "id",
        "question",
        "reference_answer",
        "expected_evidence",
        "expect_abstention",
        "slice",
        "reviewed_by",
        "reviewed_at",
    )
    missing = [
        key
        for key in required
        if key not in feedback
        or feedback[key] is None
        or isinstance(feedback[key], str)
        and not feedback[key].strip()
    ]
    if missing:
        raise ValueError(f"Feedback is missing {missing}")
    if any(case["id"] == feedback["id"] for case in dataset["cases"]):
        raise ValueError(f"Duplicate case ID: {feedback['id']}")
    if type(feedback["expect_abstention"]) is not bool or not isinstance(
        feedback["expected_evidence"], list
    ):
        raise ValueError("Abstention must be Boolean and evidence must be a list")
    if feedback["expect_abstention"] and feedback["expected_evidence"]:
        raise ValueError("An abstention case cannot require evidence")
    case = {
        key: feedback[key]
        for key in (
            "id",
            "question",
            "reference_answer",
            "expected_evidence",
            "expect_abstention",
            "slice",
        )
    }
    case.update(
        {
            "split": "baseline",
            "review_status": "draft",
            "origin": "reviewed_production_failure",
            "reviewed_by": feedback["reviewed_by"],
            "reviewed_at": feedback["reviewed_at"],
        }
    )
    dataset["cases"].append(case)
    dataset["dataset_version"] = f"{dataset['dataset_version']}-feedback-draft"
    return dataset


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("feedback", type=Path, help="Explicitly reviewed JSON failure record")
    parser.add_argument("--dataset", type=Path, default=ROOT / "eval/datasets/baseline_v4.yaml")
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="New dataset path; the input dataset is never overwritten",
    )
    args = parser.parse_args()
    dataset = load_dataset(args.dataset)
    feedback = json.loads(args.feedback.read_text(encoding="utf-8"))
    updated = import_case(dataset, feedback)
    with args.output.open("x", encoding="utf-8") as file:
        yaml.safe_dump(updated, file, sort_keys=False, allow_unicode=True)
    print(f"Added {feedback['id']} as a draft case in {args.output}")


if __name__ == "__main__":
    main()
