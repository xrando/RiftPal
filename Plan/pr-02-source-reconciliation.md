# PR-02 source reconciliation decision

## Problem and decision

An unchanged PDF URL can serve new bytes, and positional chunk IDs can refer to new text after rules are inserted or removed. Ingestion now compares downloaded bytes, records their SHA-256 and source URL, and tracks when each version was fetched and last checked. Parsing records normalized text hashes, a content-version ID, source provenance, and parser version. The index stores that provenance plus the embedding model, upserts changed text, updates metadata without re-embedding unchanged text, and deletes obsolete entries through Chroma's public collection API. Readiness and evaluation compare the complete indexed text and metadata with the parsed corpus.

The alternatives were a URL-only freshness check and an append-only index. Both can leave stale searchable rules, so the reconciled index is the local baseline. PR-04 will build and validate a separate versioned collection before promotion; PR-02 still updates the local active collection during reconciliation.

## Verification, 2026-12-22

- `PYTHONPATH=src:eval .venv/bin/python -m unittest discover -s eval -p 'test_*.py'`: 55 tests passed. Fixtures cover same-URL PDF byte changes, content-version IDs, and added, changed, and deleted rules in a real local Chroma collection.
- `.venv/bin/python src/parse.py`: 488 chunks (413 Core, 68 Tournament, 7 Rules Hub).
- `.venv/bin/python src/index.py`: 488 already indexed, zero new or changed texts, zero embedding batches, and 488 metadata updates.
- `assert_ready(...)` passed. `corpus_report(..., EMBEDDING_MODEL)` reported 488 expected and indexed chunks, with no missing, extra, stale-text, or stale-metadata IDs.
- `git diff --check` and `compileall` passed.

No hosted retrieval or generation was run because indexed text and vectors did not change. The previous evaluation release decision remains evidence for its recorded candidate; a new promotion needs a gate run tied to this metadata version.

## Rollback

For a bad source or parser change, restore the prior raw manifest and source bytes, regenerate chunks, and reconcile the index. The previous local index backup remains available for an index-level rollback. PR-04 will make failed builds unable to change the active index.
