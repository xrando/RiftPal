"""Prepare a human-review sheet for a full RAG run.

Usage: python eval/review.py eval/runs/<run>.json
Reviewers fill the null fields after checking answers against source text.
"""

import argparse
import json
from pathlib import Path

import yaml

from eval_core import sha256


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    if run["metadata"]["mode"] != "full":
        parser.error("Human review requires a full RAG run")
    review = {
        "run_file": str(args.run), "run_sha256": sha256(args.run),
        "reviewer": "", "reviewed_at": "", "cases": [
            {"id": row["id"], "question": row["question"], "answer": row["answer"],
             "retrieved_evidence": row["retrieval"]["retrieved"],
             "correct": None, "grounded": None,
             "citations_supported": None, "abstention_correct": None, "notes": ""}
            for row in run["cases"]
        ],
    }
    output = args.run.with_suffix(".review.yaml")
    with output.open("x", encoding="utf-8") as file:
        yaml.safe_dump(review, file, sort_keys=False, allow_unicode=True)
    print(output)


if __name__ == "__main__":
    main()
