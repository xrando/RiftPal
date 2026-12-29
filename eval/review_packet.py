"""Render an immutable run as a source-backed Markdown packet for human review."""

import argparse
import json
from pathlib import Path

from eval_core import ROOT, corpus_report, load_dataset, sha256, source_report


def render_packet(run: dict, dataset: dict, chunks: list[dict]) -> str:
    """Show each answer beside its reference and complete retrieved chunks."""
    cases = {case["id"]: case for case in dataset["cases"]}
    by_id = {chunk["id"]: chunk for chunk in chunks}
    lines = [
        "# Evaluation review packet",
        "",
        f"Run: `{run['metadata']['created_at']}`",
        f"Dataset: `{run['metadata']['dataset_version']}`",
        f"Source version: `{run['metadata']['source_version']}`",
        "",
        "Review the source PDFs as the authority. The excerpts below come from the parsed corpus.",
        "",
    ]
    for row in run["cases"]:
        case = cases[row["id"]]
        lines.extend(
            [
                f"## {case['id']} — {case['slice']}",
                "",
                f"**Question:** {case['question']}",
                "",
                f"**Reference:** {case['reference_answer']}",
                "",
                f"**Expected evidence:** {', '.join(case['expected_evidence']) or 'none'}",
                "",
                f"**Expected abstention:** {case['expect_abstention']}",
                "",
                "**Model answer:**",
                "",
                row.get("answer", "[no answer]"),
                "",
                "**Retrieved source text:**",
                "",
            ]
        )
        for rank, source in enumerate(row.get("sources", []), 1):
            chunk = by_id.get(source.get("id"))
            if chunk is None:
                raise ValueError(f"Retrieved chunk {source.get('id')} is absent from the corpus")
            rule = chunk.get("rule_number") or chunk.get("section_title") or chunk["id"]
            location = (
                f"PDF page {chunk['page'] + 1}"
                if isinstance(chunk.get("page"), int)
                else "Rules Hub page"
            )
            lines.extend(
                [
                    f"{rank}. `{chunk['source']}` {rule}, {location}",
                    "",
                    "```text",
                    chunk["text"],
                    "```",
                    "",
                ]
            )
        lines.extend(["**Reviewer notes:**", "", "", ""])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, help="Output Markdown path; must not already exist")
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    if run["metadata"].get("mode") != "full" or not run["metadata"].get("completed"):
        parser.error("Packet requires a completed full run")
    dataset_path = ROOT / run["metadata"]["dataset_file"]
    if sha256(dataset_path) != run["metadata"].get("dataset_sha256"):
        parser.error("Dataset changed since the run")
    dataset = load_dataset(dataset_path)
    chunks = json.loads((ROOT / "data/processed/chunks.json").read_text(encoding="utf-8"))
    if not run["metadata"].get("extraction", {}).get("complete"):
        parser.error("Run extraction was incomplete")
    if source_report(dataset) != run["metadata"].get("source"):
        parser.error("Source files changed since the run")
    snapshot = {
        "ids": [chunk["id"] for chunk in chunks],
        "documents": [chunk["text"] for chunk in chunks],
    }
    if corpus_report(chunks, snapshot)["index_sha256"] != run["metadata"].get("corpus", {}).get(
        "index_sha256"
    ):
        parser.error("Processed chunk text changed since the run")
    output = args.output or args.run.with_suffix(".packet.md")
    with output.open("x", encoding="utf-8") as file:
        file.write(render_packet(run, dataset, chunks))
    print(output)


if __name__ == "__main__":
    main()
