# Evaluation workflow

The original `questions.yaml` and `results.json` remain as historical artifacts. The active draft labels are in `datasets/baseline_v1.yaml`; `datasets/heldout_v1.yaml` is reserved for validation, not tuning. Every case has a source-qualified evidence ID such as `tournament_rules:402`, a reference answer, an abstention label, and a review status. The source hashes identify the December 2026 PDFs used to draft the labels. Review every answer against those source files before changing `review_status` to `approved` and setting a stable dataset version.

Run from the repository root with the virtual environment active:

```bash
python -m unittest discover -s eval -p 'test_*.py'
python eval/run_eval.py --mode source
python eval/run_eval.py --mode retrieval
python eval/run_eval.py --mode full
```

Source mode checks file provenance without an API call. Retrieval mode uses Voyage but not Gemini. Full mode calls both. Retrieval and full modes reject an incomplete or stale `chroma_db/`; `--allow-incomplete --case golden-rule` is only for a smoke test. Hosted calls are spaced by 21 seconds by default. Each run creates a new JSON file under ignored `eval/runs/` and leaves `results.json` untouched.

For a full run, create a review sheet with `python eval/review.py eval/runs/<run>.json`. A reviewer fills every Boolean field, their name, date, and notes after checking answers against source excerpts. The deterministic signals check citation IDs and refusal wording; they do **not** establish semantic correctness or claim support. The `unlabeled_at_5_proxy` metric is not a true irrelevance rate: retrieved rules outside the labeled expected set may still be useful.

Use this rubric for every case: `correct` means the material ruling matches the current source; `grounded` means every factual claim is supported by retrieved text; `citations_supported` means every cited rule exists in the retrieved evidence and supports the attached claim (a correct refusal may have no citation); `abstention_correct` means the system answers when evidence is sufficient and declines when it is not. Mark a field false and explain the failure in `notes` when uncertain or wrong. Review the complete rule text in `data/processed/chunks.json`, not just the short source preview in the UI.

Set measured thresholds in `thresholds_v1.yaml` and change its status to `approved` only after a complete-index baseline has been reviewed. Then run:

```bash
python eval/gate.py eval/runs/<run>.json eval/runs/<run>.review.yaml eval/thresholds_v1.yaml
```

The gate rejects draft labels, missing review fields, partial indices, mismatched source hashes, and scores below thresholds. A failed gate is the expected result until these prerequisites are met.

## Local monitoring preview

`src/rag_chain.py` writes structured timing, provider token usage, and error category to ignored `logs/queries.jsonl`; prompts, answers, and keys are excluded. `python eval/monitor.py` checks recent events, source age, index completeness, and optional reviewed `logs/feedback.jsonl` records with a timestamp and `quality_ok` Boolean. Limits, the 24-hour window, and provisional owner are in `monitor_config.yaml`. The command exits nonzero on alerts. This is a local preview; EV-06 needs a production sink, alert delivery, an owner rotation, and reviewed production failures before it can be marked Done.
