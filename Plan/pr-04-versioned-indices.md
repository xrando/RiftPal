# PR-04 versioned local index publication

## Decision

Build a candidate in a separate Chroma directory cloned from the verified active index. Reconcile it against parsed chunks, validate exact text and metadata, and run a hosted smoke retrieval. Cloning keeps unchanged vectors and avoids a full embedding bill. A failed build leaves the active directory untouched. A verified promotion changes one active symlink with `os.replace`, which is atomic on the local filesystem. The prior target remains available through a backup symlink. Rollback verifies the backup and switches the same pointer.

The earlier directory-rename promotion path remains for installations that have not migrated. New local installations should run `python eval/migrate_active_index.py` once with the app closed to enter the atomic symlink path. The migration itself briefly moves the local directory; it should be done during maintenance. A shared multi-instance service is PR-10.

## Verification, 2026-12-22

- `PYTHONPATH=src:eval .venv/bin/python -m unittest discover -s eval -p 'test_*.py' -q`: 60 tests passed, including failed candidate build preserving the active index, atomic switch and rollback, migration, and rejection of stale index text.
- `python eval/build_candidate.py`: cloned the active 488-chunk index, reconciled with zero new embeddings, passed readiness, and retrieved `core_rules-1`, `tournament_rules-414`, and `core_rules-2` for the Golden Rule smoke query.
- `python eval/migrate_active_index.py`: moved the verified local index to `chroma_db_version_bd70574926bd-d44a3f3b5833` and linked `chroma_db` to it. `assert_ready` then passed with 488 chunks.
- `git diff --check` and `compileall` passed.

The smoke-tested candidate remains unpromoted. A future content or code release still requires a current full evaluation, review, and go decision. This checkpoint verifies the publication mechanism, not a new answer-quality approval. If a candidate fails, inspect its directory and delete it after diagnosis. If a promoted index fails, run `python eval/rollback.py <backup-link>` with the app closed; the displaced version is retained.
