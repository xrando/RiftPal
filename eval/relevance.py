"""Create or score human relevance labels for a retrieval-only run."""

import argparse
import json
from pathlib import Path

import yaml

from eval_core import ROOT, corpus_report, sha256
from gate import review_is_authorized


def make_sheet(run: dict, run_sha256: str, chunks_by_id: dict | None = None) -> dict:
    """Prepare one relevance judgment for each top-five retrieved result."""
    chunks_by_id = chunks_by_id or {}
    return {
        "run_sha256": run_sha256,
        "reviewer": "",
        "review_method": "",
        "review_authorization": "",
        "reviewed_at": "",
        "cases": [
            {
                "id": row["id"],
                "slice": row["slice"],
                "results": [
                    {
                        "rank": i,
                        "chunk_id": meta.get("id"),
                        "rule_number": meta.get("rule_number"),
                        "source": meta.get("source"),
                        "pdf_page": (
                            meta["page"] + 1 if isinstance(meta.get("page"), int) else None
                        ),
                        "source_text": chunks_by_id.get(meta.get("id"), {}).get("text"),
                        "relevant": None,
                    }
                    for i, meta in enumerate(row.get("sources", [])[:5], 1)
                ],
            }
            for row in run["cases"]
        ],
    }


def score_sheet(run: dict, sheet: dict, run_sha256: str) -> dict:
    """Reject incomplete labels and report the true top-five irrelevant rate."""
    if (
        sheet.get("run_sha256") != run_sha256
        or not sheet.get("reviewer")
        or not sheet.get("reviewed_at")
        or not review_is_authorized(sheet)
    ):
        raise ValueError("Sheet needs the exact run hash and a dated authorized review")
    labels = sheet.get("cases", [])
    if len(labels) != len(run["cases"]) or len({row["id"] for row in labels}) != len(labels):
        raise ValueError("Sheet case IDs are missing or duplicated")
    by_id = {row["id"]: row for row in labels}
    by_slice = {}
    total_irrelevant = total_results = 0
    for row in run["cases"]:
        if row["id"] not in by_id:
            raise ValueError(f"Missing case {row['id']}")
        expected = [(i, meta.get("id")) for i, meta in enumerate(row.get("sources", [])[:5], 1)]
        results = by_id[row["id"]].get("results", [])
        got = [(item.get("rank"), item.get("chunk_id")) for item in results]
        if got != expected or any(type(item.get("relevant")) is not bool for item in results):
            raise ValueError(f"{row['id']} has missing or mismatched relevance labels")
        irrelevant = sum(not item["relevant"] for item in results)
        count = len(results)
        total_irrelevant += irrelevant
        total_results += count
        slice_totals = by_slice.setdefault(row["slice"], {"irrelevant": 0, "results": 0})
        slice_totals["irrelevant"] += irrelevant
        slice_totals["results"] += count
    return {
        "reviewer": sheet["reviewer"],
        "reviewed_at": sheet["reviewed_at"],
        "run_sha256": run_sha256,
        "irrelevant_at_5": total_irrelevant / total_results if total_results else None,
        "rated_results": total_results,
        "by_slice": {
            name: {
                "irrelevant_at_5": totals["irrelevant"] / totals["results"]
                if totals["results"]
                else None,
                "rated_results": totals["results"],
            }
            for name, totals in by_slice.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Completed retrieval-only run")
    parser.add_argument("--review", type=Path, help="Completed relevance sheet to score")
    parser.add_argument("--output", type=Path, help="New sheet or report path")
    args = parser.parse_args()
    run = json.loads(args.run.read_text(encoding="utf-8"))
    if run["metadata"].get("mode") != "retrieval" or not run["metadata"].get("completed"):
        parser.error("Requires a completed retrieval-only run")
    digest = sha256(args.run)
    if args.review:
        sheet = yaml.safe_load(args.review.read_text(encoding="utf-8"))
        try:
            report = score_sheet(run, sheet, digest)
        except ValueError as exc:
            parser.error(str(exc))
        output = args.output or args.review.with_suffix(".report.json")
        with output.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2)
            file.write("\n")
    else:
        chunks = json.loads((ROOT / "data/processed/chunks.json").read_text(encoding="utf-8"))
        snapshot = {
            "ids": [chunk["id"] for chunk in chunks],
            "documents": [chunk["text"] for chunk in chunks],
        }
        if corpus_report(chunks, snapshot)["index_sha256"] != run["metadata"].get("corpus", {}).get(
            "index_sha256"
        ):
            parser.error("Processed chunk text changed since the retrieval run")
        output = args.output or args.run.with_suffix(".relevance.yaml")
        with output.open("x", encoding="utf-8") as file:
            yaml.safe_dump(
                make_sheet(run, digest, {chunk["id"]: chunk for chunk in chunks}),
                file,
                sort_keys=False,
                allow_unicode=True,
            )
    print(output)


if __name__ == "__main__":
    main()
