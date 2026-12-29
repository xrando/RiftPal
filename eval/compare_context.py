"""Compare a local rerank/context cap against a reviewed frozen retrieval run."""

import argparse
import json
from pathlib import Path

import yaml
from langchain_core.documents import Document

from eval_core import ROOT, evidence_id, load_dataset, sha256


def measure(run: dict, relevance: dict, chunks: dict, selector) -> dict:
    """Score a context selector against exact reviewed chunk labels."""
    labels = {
        case["id"]: {row["chunk_id"]: row["relevant"] for row in case["results"]}
        for case in relevance["cases"]
    }
    recall = []
    reciprocal = []
    selected_count = 0
    irrelevant = 0
    lengths = []
    for case in run["cases"]:
        docs = [
            Document(page_content=chunks[source["id"]]["text"], metadata=source)
            for source in case["sources"]
        ]
        selected = selector(case["question"], docs)
        if not selected or any(doc.metadata["id"] not in labels[case["id"]] for doc in selected):
            raise ValueError(f"Unreviewed or empty selection for {case['id']}")
        expected = set(case["retrieval"]["expected"])
        ranked = [evidence_id(doc.metadata) for doc in selected]
        if expected:
            recall.append(len(expected & set(ranked)) / len(expected))
            reciprocal.append(
                next((1 / (i + 1) for i, label in enumerate(ranked) if label in expected), 0.0)
            )
        selected_count += len(selected)
        irrelevant += sum(not labels[case["id"]][doc.metadata["id"]] for doc in selected)
        lengths.append(sum(len(doc.page_content) for doc in selected))
    lengths.sort()
    return {
        "recall_at_5": round(sum(recall) / len(recall), 4),
        "mean_reciprocal_rank": round(sum(reciprocal) / len(reciprocal), 4),
        "irrelevant_rate": round(irrelevant / selected_count, 4),
        "selected_results": selected_count,
        "p95_context_chars": lengths[int(len(lengths) * 0.95) - 1],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("relevance", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    relevance = yaml.safe_load(args.relevance.read_text(encoding="utf-8"))
    if relevance["run_sha256"] != sha256(args.run):
        parser.error("Relevance sheet is for a different run")
    dataset_path = ROOT / run["metadata"]["dataset_file"]
    if sha256(dataset_path) != run["metadata"]["dataset_sha256"]:
        parser.error("Dataset changed since the retrieval run")
    questions = {case["id"]: case["question"] for case in load_dataset(dataset_path)["cases"]}
    for case in run["cases"]:
        case["question"] = questions[case["id"]]
    chunks = {
        chunk["id"]: chunk
        for chunk in json.loads((ROOT / "data/processed/chunks.json").read_text(encoding="utf-8"))
    }
    from sys import path

    path.insert(0, str(ROOT / "src"))
    from rag_chain import MAX_CONTEXT_CHARS, select_context

    result = {
        "run_sha256": sha256(args.run),
        "max_context_chars": MAX_CONTEXT_CHARS,
        "baseline": measure(run, relevance, chunks, lambda _, docs: docs),
        "candidate": measure(run, relevance, chunks, select_context),
    }
    output = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    main()
