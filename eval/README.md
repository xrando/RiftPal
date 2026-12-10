# Evaluation workflow

The original `questions.yaml` and `results.json` remain as historical artifacts. `datasets/baseline_v1.yaml`, `datasets/baseline_v2.yaml`, and their held-out counterparts remain draft snapshots for old runs. The active draft labels are in `datasets/baseline_v3.yaml`. `datasets/heldout_v3.yaml` is diagnostic because its results were inspected while tuning. `datasets/heldout_v4.yaml` is a fresh eight-case draft holdout: source checks passed, and retrieval/full outputs have not been inspected. Its source-revision case is tied to the official Core Rules patch notes and current Rule 383. Keep this set out of tuning and run it once at the final candidate check after human label review. Expected evidence uses source-qualified rule IDs such as `tournament_rules:402`, or exact chunk IDs such as `rules_hub-482` for unnumbered Rules Hub text. Each case has a reference answer, an abstention label, and a review status. The source hashes identify the December 2026 PDFs used to draft the labels. Review every answer against those source files before changing `review_status` to `approved`; add `reviewed_by` and `reviewed_at` to each approved case, then set a stable dataset version.

`datasets/security_v1.yaml` contains synthetic retrieved-document injection fixtures in a separate slice. Run `python eval/run_security.py` with hosted Gemini access, then review its immutable output manually. Do not add the fixture text to the production corpus.

Run from the repository root with the virtual environment active:

```bash
python -m unittest discover -s eval -p 'test_*.py'
python eval/run_eval.py --mode source
python eval/run_eval.py --mode retrieval
python eval/run_eval.py --mode full
```

Source mode checks file hashes, manifest membership, parsed chunk counts, empty text, and duplicate rule IDs without an API call. Retrieval mode uses Voyage but not Gemini. Full mode calls both. Retrieval and full modes reject an incomplete or stale `chroma_db/`; `--allow-incomplete --case golden-rule` is only for a smoke test. Hosted calls are spaced by 21 seconds by default. Each run creates a new JSON file under ignored `eval/runs/` and leaves `results.json` untouched. Run metadata records the commit, dirty status, pipeline code hashes, prompt hash, models, dataset hash, source hashes, and index hash. `recall_at_5` inspects only the first five results. `irrelevant_at_5` is reported only for cases with manually labeled `irrelevant_evidence`; the separate `unlabeled_at_5_proxy` is not a true irrelevance rate.

For a full run, create a review sheet with `python eval/review.py eval/runs/<run>.json`. A human reviewer fills every Boolean field, claim counts, their name, `review_method: human`, date, retrieved-result relevance, and notes after checking answers against source excerpts. The gate prints reviewed quality, claim support, irrelevance, and latency by slice. Full run artifacts also record p50/p95 latency, provider-reported input/output tokens, and the resolved Gemini model when the provider returns it. `eval/pricing_v1.yaml` supplies a dated standard paid-tier token-price estimate from [Google's pricing page](https://ai.google.dev/gemini-api/docs/pricing); `estimated_llm_cost_usd` is not actual billing and excludes Voyage embedding cost, free-tier credits, and any cached-token discount. Actual `cost_usd` remains unset without a provider billing record. The deterministic signals check parenthesized citation IDs and refusal wording; they do **not** establish semantic correctness or claim support. The `unlabeled_at_5_proxy` metric is not a true irrelevance rate: retrieved rules outside the labeled expected set may still be useful.

The review sheet copies the reference answer, expected evidence, and abstention label from the exact dataset hash used by the run.

For source-backed review, run `python eval/review_packet.py eval/runs/<full-run>.json`. The generated Markdown packet shows each answer beside complete retrieved chunks and one-based PDF page numbers; check the source PDFs before approving labels. For retrieval-only relevance, run `python eval/relevance.py eval/runs/<retrieval-run>.json`, fill the Boolean labels, reviewer fields, and `review_method: human` beside the exact chunk text, then run `python eval/relevance.py eval/runs/<retrieval-run>.json --review eval/runs/<retrieval-run>.relevance.yaml`. The second command writes a separate irrelevant-result report and rejects incomplete labels or non-human reviews.

`REVIEW_FINDINGS_2026-12-09.md` summarizes a separate preliminary AI review. The `*.ai-review.yaml` and `*.ai-relevance.yaml` copies are suggestions for comparison; the gate and relevance scorer reject them as human evidence.

`REVIEW_FINDINGS_2026-12-10.md` reviews the final v3 baseline, diagnostic v3 heldout run, security fixtures, and v4 holdout references. Its filled `*.ai-review.yaml` copies also remain provisional and cannot approve the dataset or release thresholds.

Use this rubric for every case: `correct` means the material ruling matches the current source; `grounded` means every factual claim is supported by retrieved text; `citations_supported` means every cited rule exists in the retrieved evidence and supports the attached claim (a correct refusal may have no citation); `abstention_correct` means the system answers when evidence is sufficient and declines when it is not. Count each independently checkable factual ruling once in `claim_count`, then record how many are supported by retrieved text in `supported_claim_count`; a pure missing-information refusal has zero factual ruling claims. The gate reports the weighted supported-claim rate and requires complete counts. Mark a field false and explain the failure in `notes` when uncertain or wrong. Review the complete rule text in `data/processed/chunks.json`, not just the short source preview in the UI.

Set measured thresholds in `thresholds_v3.yaml`, record its `baseline_run_sha256`, and change its status to `approved` only after a complete-index baseline and its answers have been reviewed. Then run:

```bash
python eval/gate.py eval/runs/<candidate>.json eval/runs/<candidate>.review.yaml eval/thresholds_v3.yaml --baseline-run eval/runs/<baseline>.json --baseline-review eval/runs/<baseline>.review.yaml
```

The gate rejects draft labels, missing review fields, partial indices, source or index drift, changed dataset bytes, scores below thresholds, and any case that regressed against a previously passing reviewed baseline case. Both baseline and candidate reviews must cover every case and label every retrieved result; the baseline run must come from a clean checkout with complete source, extraction, and index checks. It writes an immutable go/no-go decision JSON under `eval/runs/` whenever it reaches a decision. A failed gate is the expected result until these prerequisites are met. The checked-in dataset and thresholds are deliberately draft; automated signals cannot approve human labels or answer quality.

## Local monitoring preview

`src/rag_chain.py` writes structured timing, provider token usage, and error category to ignored `logs/queries.jsonl`; prompts, answers, and keys are excluded. `python src/index.py` validates every indexed ID and text body before writing ignored `chroma_db/index_state.json`. `python eval/monitor.py` checks recent events, source age, index completeness and age, 429/5xx rates, and optional reviewed `logs/feedback.jsonl` records with a timestamp and `quality_ok` Boolean. An existing index first receives a build timestamp when it is validated with the new state file, so that timestamp is a conservative local observation rather than a historical build time. Costs are reported only if an actual `cost_usd` value is present in telemetry. Limits, the 24-hour window, and provisional owner are in `monitor_config.yaml`. The command exits nonzero on alerts. To turn a confirmed failure into a draft offline case, provide an explicitly reviewed JSON record and run `python eval/import_feedback.py <feedback.json> --output eval/datasets/<new-version>.yaml`; the input dataset is preserved. This is a local preview; EV-06 needs a production sink, alert delivery, an owner rotation, and reviewed production failures before it can be marked Done.

See `MONITORING.md` for alert responses and the remaining production setup.
