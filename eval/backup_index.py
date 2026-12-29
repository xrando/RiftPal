"""Create or restore a verified offline Chroma index backup.

Stop the Chroma server and app before running this command.
Usage: python eval/backup_index.py create <backup-directory>
       python eval/backup_index.py restore <backup-directory>
"""

import argparse
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from active_index import switch_active_link
from eval_core import ROOT

sys.path.insert(0, str(ROOT / "src"))
from index import CHROMA_DIR, COLLECTION_NAME, EMBEDDING_MODEL
from readiness import assert_ready


def create_backup(active: Path, backup: Path) -> dict:
    """Copy a verified index to a new directory and verify the copy."""
    active = active.resolve(strict=True)
    backup = backup.absolute()
    if backup.exists() or backup.is_symlink() or backup == active:
        raise FileExistsError(backup)
    state = assert_ready(active, COLLECTION_NAME, EMBEDDING_MODEL)
    shutil.copytree(active, backup)
    assert_ready(backup, COLLECTION_NAME, EMBEDDING_MODEL)
    return state


def restore_backup(active: Path, backup: Path) -> Path:
    """Verify a backup, copy it to a new version slot, then switch active."""
    active = active.absolute()
    backup = backup.resolve(strict=True)
    if not active.is_symlink() or backup.parent != active.parent:
        raise ValueError("restore requires an active symlink and sibling backup")
    state = assert_ready(backup, COLLECTION_NAME, EMBEDDING_MODEL)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    restored = active.parent / f"chroma_db_restored_{state['version']}_{stamp}"
    if restored.exists():
        raise FileExistsError(restored)
    shutil.copytree(backup, restored)
    assert_ready(restored, COLLECTION_NAME, EMBEDDING_MODEL)
    switch_active_link(active, restored, "chroma_db_displaced_")
    return restored


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "restore"))
    parser.add_argument("backup", type=Path)
    parser.add_argument("--active-index", type=Path, default=CHROMA_DIR)
    args = parser.parse_args()
    if args.action == "create":
        state = create_backup(args.active_index, args.backup)
        print(f"Verified backup {args.backup}: {state['chunk_count']} chunks")
    else:
        restored = restore_backup(args.active_index, args.backup)
        print(f"Restored verified index at {restored}")


if __name__ == "__main__":
    main()
