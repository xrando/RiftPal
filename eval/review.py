"""Prepare a human-review sheet for a full RAG run.

Usage: python eval/review.py eval/runs/<run>.json
Reviewers fill the null fields after checking answers against source text.
"""

import argparse
import json
from pathlib import Path

import yaml

from eval_core import ROOT, load_dataset, sha256


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, help="Review sheet path; must not already exist")
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    if run["metadata"]["mode"] != "full" or not run["metadata"].get("completed"):
        parser.error("Human review requires a completed full RAG run")
    dataset_path = ROOT / run["metadata"]["dataset_file"]
    if sha256(dataset_path) != run["metadata"].get("dataset_sha256"):
        parser.error("Dataset changed since the run")
    references = {case["id"]: case for case in load_dataset(dataset_path)["cases"]}
    review = {
        "run_file": str(args.run),
        "run_sha256": sha256(args.run),
        "reviewer": "",
        "review_method": "",
        "review_authorization": "",
        "reviewed_at": "",
        "cases": [
            {
                "id": row["id"],
                "question": row["question"],
                "answer": row["answer"],
                "reference_answer": references[row["id"]]["reference_answer"],
                "expected_evidence": references[row["id"]]["expected_evidence"],
                "expect_abstention": references[row["id"]]["expect_abstention"],
                "retrieved_evidence": row["retrieval"]["retrieved"],
                "automated_flags": row.get("answer_signals", {}),
                "retrieved_relevance": [
                    {"evidence_id": evidence, "relevant": None}
                    for evidence in row["retrieval"]["retrieved"]
                ],
                "correct": None,
                "grounded": None,
                "citations_supported": None,
                "abstention_correct": None,
                "claim_count": None,
                "supported_claim_count": None,
                "notes": "",
            }
            for row in run["cases"]
        ],
    }
    output = args.output or args.run.with_suffix(".review.yaml")
    with output.open("x", encoding="utf-8") as file:
        yaml.safe_dump(review, file, sort_keys=False, allow_unicode=True)
    print(output)


if __name__ == "__main__":
    main()
