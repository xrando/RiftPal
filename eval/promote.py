"""Promote a locally validated candidate index after a go decision.

Usage: python eval/promote.py <decision.json> <candidate-run.json>
"""

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from chromadb import PersistentClient

from eval_core import ROOT, corpus_report, extraction_report, load_dataset, sha256, source_report
from active_index import switch_active_link


def validate_promotion(
    decision: dict, run: dict, run_hash: str, chunks: list[dict], stored: dict
) -> None:
    """Reject a decision or candidate index that no longer matches the run."""
    if decision.get("decision") != "go" or decision.get("failures"):
        raise ValueError("a go decision with no failures is required")
    if decision.get("candidate_run_sha256") != run_hash:
        raise ValueError("decision is for a different candidate run")
    if decision.get("gate_sha256") != sha256(ROOT / "eval/gate.py"):
        raise ValueError("release gate code changed since the go decision")
    expected = (run.get("metadata", {}).get("corpus") or {}).get("index_sha256")
    current = corpus_report(chunks, stored, run.get("metadata", {}).get("embedding_model"))
    if (
        not current["complete"]
        or current["index_sha256"] != expected
        or current.get("metadata_sha256") != run["metadata"]["corpus"].get("metadata_sha256")
    ):
        raise ValueError("candidate index is incomplete or changed since the go decision")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("decision", type=Path)
    parser.add_argument("candidate_run", type=Path)
    parser.add_argument("--candidate-index", type=Path, default=ROOT / "chroma_db_candidate")
    parser.add_argument("--active-index", type=Path, default=ROOT / "chroma_db")
    args = parser.parse_args()
    decision = json.loads(args.decision.read_text(encoding="utf-8"))
    run = json.loads(args.candidate_run.read_text(encoding="utf-8"))
    chunks = json.loads((ROOT / "data/processed/chunks.json").read_text(encoding="utf-8"))
    dataset_path = ROOT / run["metadata"]["dataset_file"]
    dataset = load_dataset(dataset_path)
    if (
        sha256(dataset_path) != run["metadata"].get("dataset_sha256")
        or not source_report(dataset)["matches"]
        or not extraction_report(dataset, chunks)["complete"]
    ):
        raise ValueError("dataset, source, or extraction changed since the candidate run")
    from sys import path

    path.insert(0, str(ROOT / "src"))
    from rag_chain import COLLECTION_NAME, EMBEDDING_MODEL
    from readiness import assert_ready

    collection = PersistentClient(path=str(args.candidate_index)).get_collection(COLLECTION_NAME)
    stored = collection.get(include=["documents", "metadatas"])
    validate_promotion(decision, run, sha256(args.candidate_run), chunks, stored)
    assert_ready(args.candidate_index, COLLECTION_NAME, EMBEDDING_MODEL)
    active = args.active_index.resolve()
    candidate = args.candidate_index.resolve()
    if active == candidate or active.parent != candidate.parent:
        raise ValueError("active and candidate index directories must be distinct siblings")
    if args.active_index.is_symlink():
        backup = switch_active_link(args.active_index, candidate, "chroma_db_backup_")
        print(f"Promoted {candidate}; prior index saved at {backup}")
        return
    backup = active.parent / (
        "chroma_db_backup_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    if backup.exists():
        raise FileExistsError(f"backup already exists: {backup}")
    if active.exists():
        os.replace(active, backup)
    try:
        os.replace(candidate, active)
    except OSError:
        if backup.exists():
            os.replace(backup, active)
        raise
    print(f"Promoted {active}; prior index saved at {backup if backup.exists() else 'none'}")


if __name__ == "__main__":
    main()
