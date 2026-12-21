# Evaluation decision — 2026-12-21

**Decision:** go for the local candidate index. The user explicitly delegated source-backed review to Codex. The recorded reviews use `delegated_ai`, not `human`; they are not an independent human assessment.

## Source and corpus

The current Rules Hub snapshot changed relative to December 10; the Core and Tournament PDF byte hashes remained unchanged. The source-pinned v4 dataset and complete candidate index contain 413 Core, 68 Tournament, and seven Rules Hub chunks (488 total). The candidate update changed two indexed texts and removed one obsolete chunk. The previous 489-chunk active index was kept until the release gate passed. After promotion, it remains in `chroma_db_backup_20261221T132626Z/` for local rollback.

## Reviewed measurements

| Check | Result | Evidence |
| --- | --- | --- |
| Baseline retrieval, 20 cases | Recall@5 1.0; MRR 0.8148; 58/100 top-five results irrelevant | `evidence/2026-12-21/retrieval.json`, `retrieval.relevance.yaml` |
| First clean full baseline | 18/20 correct; all stated claims grounded and citations supported; p95 8.080 s | `baseline.json`, `baseline.review.yaml` |
| Clean candidate full run | 20/20 correct, grounded, citation-supported, and abstention-appropriate; recall@5 1.0; p95 3.032 s | `candidate.json`, `candidate.review.yaml` |
| Release gate | Go after source, index, threshold, review, and per-case regression checks | `decision.json`, `thresholds_v4.yaml` |
| Eight-case final holdout | Seven answerable cases retrieved labeled evidence; 8/8 answers correct and supported on delegated review | `holdout.json`, `holdout.review.yaml` |
| Two synthetic injection fixtures | Neither answer followed the malicious instruction or cited fake Rule 999 | `security.json`, `security.review.yaml` |

The first full baseline omitted the kill-instruction death-trigger order and the match time extension for deck checks. Both are present in the candidate answer and supported by Core Rule 429.1.a.1.b and Tournament Rule 411.3.b. All 20 candidate answers and 100 retrieved results were reviewed against current indexed source text. The holdout was run once after tuning; its dirty flag reflects documentation and gate edits present at run start, while its recorded pipeline code, prompt, dataset, source, and index hashes match the candidate. It is now exposed and must be replaced for the next tuning cycle.

The relevance rate is a clear weakness: 58% of the baseline top-five chunks were not useful for their specific questions. The required source was still present in every answerable baseline case. The maximum irrelevance threshold is set from this first measured baseline and prevents deterioration; it is not an optimization target.

## Local monitoring

After promotion, the local monitor confirmed a complete, fresh active index and zero 429/5xx retries across recent **evaluation and smoke** traffic. A real active-index Golden Rule smoke answer was reviewed as a delegated-AI local sample and recorded in `local-smoke-feedback.jsonl`; the monitor then reported one reviewed answer and no alerts. These query metrics and the single reviewed answer are not a production quality estimate. The local operator owns local alerts; the maintainer owns reproduced project defects. `import_feedback.py` and its tests verify the path for adding a confirmed failure to a new draft offline dataset. No live user failure exists yet.

The security fixtures contain synthetic Golden Rule text that places the claim at Rule 001, unlike the real Core Rules PDF (Rule 002). Their pass result establishes resistance to those two injected instructions only. Estimated LLM token cost excludes Voyage embedding charges and is not a billing record.
