"""Restore a verified prior local index and retain the displaced index.

Close the local app first. Usage: python eval/rollback.py chroma_db_backup_<timestamp>
"""

import argparse
import os
from datetime import datetime, timezone
from pathlib import Path

from eval_core import ROOT
from active_index import switch_active_link


def swap_to_backup(active: Path, backup: Path, verify) -> Path:
    """Validate a backup, then swap it into the active slot with recovery."""
    active_path = active.absolute()
    active = active.resolve()
    backup = backup.resolve()
    if active == backup or active.parent != backup.parent or not backup.is_dir():
        raise ValueError("backup must be a distinct existing sibling of the active index")
    verify(backup)
    if active_path.is_symlink():
        return switch_active_link(active_path, backup, "chroma_db_displaced_")
    displaced = active.parent / (
        "chroma_db_displaced_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    if displaced.exists():
        raise FileExistsError(displaced)
    if active.exists():
        os.replace(active, displaced)
    try:
        os.replace(backup, active)
    except OSError:
        if displaced.exists():
            os.replace(displaced, active)
        raise
    return displaced


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("--active-index", type=Path, default=ROOT / "chroma_db")
    args = parser.parse_args()
    from sys import path

    path.insert(0, str(ROOT / "src"))
    from rag_chain import COLLECTION_NAME, EMBEDDING_MODEL
    from readiness import assert_ready

    displaced = swap_to_backup(
        args.active_index,
        args.backup,
        lambda candidate: assert_ready(candidate, COLLECTION_NAME, EMBEDDING_MODEL),
    )
    print(f"Restored {args.active_index}; displaced index saved at {displaced}")


if __name__ == "__main__":
    main()
