# PR-03 parser validation

The parser has deterministic fixtures for numbered headings, inline cross-references, page mapping, table text, empty extraction, duplicate rules, and oversized chunks. Its validation now rejects a source that grows by more than 50% from a previous extraction of at least ten chunks, as well as the existing minimum-count and 30% drop checks. These bounds are review gates for unusual source changes, not claims about the correct size of a future rulebook. A rejected parse leaves the published chunks in place.

`data/processed/extraction_report.json` records parser version, source hash, chunk count, numbered-rule count, and extracted character count for each source. This supports review before indexing and publication.

On 2026-12-22, `PYTHONPATH=src:eval .venv/bin/python -m unittest discover -s eval -p 'test_*.py' -q` passed 57 tests. The existing `.github/workflows/evaluation.yml` runs the same fixture suite on pushes and pull requests. A local parse produced 413 Core Rules, 68 Tournament Rules, and seven Rules Hub chunks. `git diff --check` passed.

If a legitimate source revision crosses the bounds, inspect the source and extraction report, update the expected limits deliberately, and rerun parsing before indexing. Restore the previous parsed file if a parser regression is discovered after publication.
