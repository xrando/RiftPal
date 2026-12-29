"""Move a verified local active directory into an initial versioned slot.

Run with the app closed: python eval/migrate_active_index.py
This one-time migration precedes atomic symlink-based promotion.
"""

import argparse
import os
from pathlib import Path

from eval_core import ROOT


def migrate_active(active: Path, verify) -> Path:
    """Create an active symlink to the verified existing index directory."""
    active = active.absolute()
    if active.is_symlink():
        verify(active.resolve(strict=True))
        return active.resolve(strict=True)
    if not active.is_dir():
        raise ValueError("active index directory is missing")
    state = verify(active)
    version = state.get("version")
    if not version:
        raise ValueError("active index has no verified version")
    destination = active.parent / f"chroma_db_version_{version}"
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    os.replace(active, destination)
    try:
        active.symlink_to(destination.name, target_is_directory=True)
    except OSError:
        os.replace(destination, active)
        raise
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--active-index", type=Path, default=ROOT / "chroma_db")
    args = parser.parse_args()
    import sys

    sys.path.insert(0, str(ROOT / "src"))
    from index import COLLECTION_NAME, EMBEDDING_MODEL
    from readiness import assert_ready

    destination = migrate_active(
        args.active_index, lambda path: assert_ready(path, COLLECTION_NAME, EMBEDDING_MODEL)
    )
    print(f"Active index points to {destination}")


if __name__ == "__main__":
    main()
