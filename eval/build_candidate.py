"""Clone the verified local index, reconcile it, and smoke-test a candidate.

Usage: python eval/build_candidate.py [--candidate-index PATH]
Close the local app before copying its Chroma database.
"""

import argparse
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from eval_core import ROOT

sys.path.insert(0, str(ROOT / "src"))
from index import (
    CHROMA_DIR,
    COLLECTION_NAME,
    EMBEDDING_MODEL,
    build_index,
    load_chunks,
    search_with_backoff,
    to_documents,
)
from readiness import assert_ready


def build_candidate(active: Path, candidate: Path, smoke_query: str) -> dict:
    """Build in a separate directory and leave the active index untouched."""
    active = active.resolve()
    candidate = candidate.absolute()
    if candidate.exists() or active == candidate or active.parent != candidate.parent:
        raise ValueError("candidate must be a new sibling directory of the active index")
    assert_ready(active, COLLECTION_NAME, EMBEDDING_MODEL)
    shutil.copytree(active, candidate)
    store = build_index(to_documents(load_chunks()), candidate)
    state = assert_ready(candidate, COLLECTION_NAME, EMBEDDING_MODEL)
    hits = search_with_backoff(store, smoke_query, k=3)
    if not hits or any(not hit.metadata.get("id") for hit in hits):
        raise ValueError("Candidate smoke retrieval returned no usable evidence")
    print(
        f"Candidate verified: {candidate} ({state['chunk_count']} chunks; "
        f"smoke evidence: {[hit.metadata['id'] for hit in hits]})"
    )
    return state


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    parser.add_argument(
        "--candidate-index", type=Path, default=ROOT / f"chroma_db_candidate_{stamp}"
    )
    parser.add_argument("--active-index", type=Path, default=CHROMA_DIR)
    parser.add_argument("--smoke-query", default="What is the Golden Rule?")
    args = parser.parse_args()
    build_candidate(args.active_index, args.candidate_index, args.smoke_query)


if __name__ == "__main__":
    main()
