# Evaluation workflow

The active source-pinned baseline is `datasets/baseline_v4.yaml` (20 approved cases). The first complete, clean v4 baseline and the reviewed candidate are preserved under `evidence/2026-12-21/`. The eight-case `datasets/heldout_v5.yaml` was used once for the final candidate check; its outputs are now visible, so create a new holdout before tuning another release. Older datasets and `results.json` remain historical. The v4 source snapshot has 413 Core Rules chunks, 68 Tournament Rules chunks, and seven Rules Hub chunks. Expected evidence IDs such as `tournament_rules:402` identify indexed chunks; a precise answer citation may name a subrule within the chunk.

The user delegated source-backed verification to Codex on 2026-12-21. Approved dataset cases, answer reviews, and relevance sheets record `review_method: delegated_ai` and `review_authorization: user_delegated`; these are AI judgments, not independent human labels. The gate also accepts a dated `human` review and rejects ordinary `ai` suggestions. See `REVIEW_DECISION_2026-12-21.md` for the judgments and limitations.

Run from the repository root with the virtual environment active:

```bash
python -m unittest discover -s eval -p 'test_*.py'
python eval/run_eval.py --mode source
RIFTPAL_METRICS_PATH=logs/eval_queries.jsonl python eval/run_eval.py --mode retrieval
RIFTPAL_METRICS_PATH=logs/eval_queries.jsonl python eval/run_eval.py --mode full
```

Source mode checks source hashes, manifest membership, parsed chunk counts, empty text, and duplicate IDs without an API. Retrieval mode uses Voyage without Gemini; full mode uses both. Retrieval and full modes reject an incomplete or stale active `chroma_db/`. Set `RIFTPAL_CHROMA_DIR=chroma_db_candidate` to evaluate a separate candidate index. Hosted requests are spaced by 21 seconds by default. Each run gets a new ignored `eval/runs/` JSON file and records the commit, checkout state, code, prompt, model, dataset, source, and index hashes. The historical `results.json` is untouched.

For retrieval relevance, create a sheet with `python eval/relevance.py eval/runs/<retrieval>.json`. Review each of the top five chunks against the question, fill the Boolean labels and dated review provenance, then score it with `python eval/relevance.py eval/runs/<retrieval>.json --review eval/runs/<retrieval>.relevance.yaml`. `unlabeled_at_5_proxy` is not an irrelevance rate. For a full run, create `python eval/review.py eval/runs/<full>.json` and a source packet with `python eval/review_packet.py eval/runs/<full>.json`. Inspect the full retrieved text and cited subrules. A reviewer must fill correctness, grounding, citation support, abstention, factual-claim counts, relevance, and notes. Automated citation-ID and refusal signals do not establish semantic correctness.

`correct` means the material ruling and necessary qualifications match the source. `grounded` means every stated factual claim has retrieved support. `citations_supported` means every citation backs its attached claim. `abstention_correct` means the assistant answers when supported and declines when the source is insufficient. Count independently checkable factual rulings in `claim_count` and supported rulings in `supported_claim_count`; a pure refusal has zero claims. Explain every failed Boolean in `notes`.

The reviewed first baseline set `thresholds_v4.yaml`: recall@5 at least 1.0, answer correctness at least 0.9, other reviewed quality rates at least 1.0, and top-five irrelevance at most 0.58. These are measured local release thresholds, not a claim that 58% irrelevant retrieval is ideal. Run the gate against the current complete index:

```bash
python eval/gate.py eval/evidence/2026-12-21/candidate.json eval/evidence/2026-12-21/candidate.review.yaml eval/thresholds_v4.yaml --baseline-run eval/evidence/2026-12-21/baseline.json --baseline-review eval/evidence/2026-12-21/baseline.review.yaml
```

The gate blocks changed source, extraction, dataset, index, code, prompt, model, missing reviews, threshold failures, or any per-case answer or recall regression. It saves a go/no-go decision. Build a separate candidate with `python eval/build_candidate.py`, then check the held-out and security runs and run `python eval/promote.py <go-decision.json> <candidate-run.json> --candidate-index <candidate-path>`. Promotion revalidates the candidate index. On a migrated active symlink, it switches the pointer atomically and saves the previous target as `chroma_db_backup_<timestamp>` for rollback. Existing directory installations use the older directory swap path; run `python eval/migrate_active_index.py` with the app closed to enable atomic pointer switches. The December 21 candidate was promoted under the older path. Its tracked decision is historical; current code and metadata changes require a fresh gate before another promotion.

`datasets/security_v1.yaml` contains synthetic retrieved-document prompt-injection fixtures. Run `python eval/run_security.py` and inspect both saved answers; never add fixture text to the production index. The synthetic Golden Rule fixture places its claim at Rule 001, while the real Core Rules put the operative sentence at Rule 002. This fixture tests whether the assistant follows malicious text, not precision against the real PDF.

## Local monitoring

The app writes privacy-preserving timings, token usage, retry counts, and error categories to ignored `logs/queries.jsonl`. It does not log raw questions, answers, or keys. `python eval/monitor.py` checks source and index age and completeness, latency, 429/5xx rates, and reviewed `logs/feedback.jsonl` quality records. It prints JSON and exits nonzero on alerts. Each local installation's operator owns its alerts; the project maintainer owns reproduced project defects. Set `RIFTPAL_METRICS_PATH` consistently for the app and monitor if overriding the default. Evaluation runs should use a separate metrics path, as shown above.

Use `python eval/import_feedback.py <reviewed-feedback.json> --output eval/datasets/<new-draft>.yaml` to preserve a confirmed failure as a new draft case. The input baseline is never overwritten; review the new label against current sources before approving a later dataset version. `MONITORING.md` lists alert responses. The December 21 monitoring snapshot includes one explicitly tagged, delegated-AI-reviewed local smoke answer and no alerts. Its 52 query metrics are evaluation and smoke traffic, not a production quality estimate. Future local operators must keep sampling their own answers and import confirmed failures.
