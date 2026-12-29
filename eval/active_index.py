"""Atomically switch an active index symlink between verified version directories."""

import os
from datetime import datetime, timezone
from pathlib import Path


def switch_active_link(active: Path, target: Path, backup_prefix: str) -> Path:
    """Replace only the active symlink, preserving its previous target."""
    active = active.absolute()
    target = target.resolve()
    if not active.is_symlink():
        raise ValueError("active index must be a symlink for atomic promotion")
    previous = active.resolve(strict=True)
    if (
        not target.is_dir()
        or target == previous
        or target.parent != active.parent
        or previous.parent != active.parent
    ):
        raise ValueError("index versions must be distinct sibling directories")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = active.parent / f"{backup_prefix}{stamp}"
    temporary = active.parent / f".{active.name}.next-{stamp}"
    if backup.exists() or backup.is_symlink() or temporary.exists() or temporary.is_symlink():
        raise FileExistsError("index switch path already exists")
    backup.symlink_to(previous.name, target_is_directory=True)
    try:
        temporary.symlink_to(target.name, target_is_directory=True)
        os.replace(temporary, active)
    except OSError:
        temporary.unlink(missing_ok=True)
        backup.unlink(missing_ok=True)
        raise
    return backup
