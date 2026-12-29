# Local quality alert runbook

RiftPal is a local open source app. Each installation's operator owns its local alerts; the project maintainer owns reproduced project defects. Run `python eval/monitor.py` on a regular local schedule (for example, cron or Task Scheduler) and inspect its JSON report and exit code. Set `RIFTPAL_METRICS_PATH` to the same path used by the app when overriding the default `logs/queries.jsonl`. For hosted evaluation runs, set `RIFTPAL_METRICS_PATH=logs/eval_queries.jsonl` so evaluation traffic does not appear as local usage. A central on-call rotation or outbound alert channel is not part of this deployment model.

For the local Docker Compose stack, run `docker compose --profile ops run --rm monitor` on the host and inspect its report and exit code. The monitor is a one-shot operations job; its quality alerts do not control container health. A new installation can report `no_query_metrics` and `no_reviewed_feedback` until traffic and reviewed samples exist.

When alerts occur, the monitor appends their names, timestamp, query count, and index status to ignored `logs/alerts.jsonl`. Schedule the one-shot job on the host and inspect this file or connect it to the local operator's notification system. Estimated `cost_usd` covers priced model text tokens only; it is not an invoice and excludes embedding costs.

| Alert | Response |
| --- | --- |
| `index_incomplete` | Stop promotion, compare the active index with `data/processed/chunks.json`, then rebuild a complete candidate. |
| `index_state_missing_or_mismatched` | Stop serving the bad index, inspect the source and metadata hashes, and build a separate candidate with `python eval/build_candidate.py`. Promote only after a new gate decision. |
| `index_stale` | Recheck the source revision, rebuild or reverify the index, and review sampled answers before continuing to serve it. |
| `source_stale` | Check the Rules Hub and rerun ingestion; review any changed source before publishing an index. |
| `no_query_metrics` | Check the query telemetry sink and application traffic. |
| `high_error_rate`, `high_429_rate`, `high_5xx_rate` | Inspect provider status and rate limits, slow requests if needed, and retain the last healthy configuration. |
| `high_p95_latency` | Inspect retrieval and generation timings separately before changing the model or index. |
| `no_reviewed_feedback` | Sample recent responses for human review; this alert does not itself indicate bad answers. |
| `quality_regression` | Review flagged cases against the source PDFs, stop promotion, and create an offline regression case for each confirmed failure. |

For a provider outage, verify the local index first, then check the provider's status and recent 429/5xx metrics. Keep the last verified index, pause new query traffic if failures persist, and retry only after the provider recovers. The app's provider calls have a 30-second model timeout and bounded retries.

For abusive or excessive requests, the manual UI limits question length to 500 characters and permits three submissions per local session per minute. A public deployment would need authenticated, shared limits before exposure. If a bad index is promoted, stop the app and Chroma server, run `python eval/rollback.py <backup-link>`, restart Chroma and the app, and verify readiness and a cited smoke answer. For a lost index directory, use `python eval/backup_index.py restore <backup-directory>` with services stopped.

For multiple trusted local API users, set `RIFTPAL_API_TOKENS` in the untracked `.env` to a JSON object mapping user IDs to unique random secrets of at least 24 characters. Set each overlay's `RIFTPAL_API_TOKEN` to its own secret. The API rejects missing or old tokens after restart and limits each configured user to three requests per minute, with a twelve-request process cap. Use a trusted transport if accessing the API beyond host loopback. Streamlit and the Chroma server are not protected by these API tokens.

Keep `.env` outside images and version control. To rotate a compromised provider key, replace it in the local `.env`, restart app instances, verify `python eval/check_models.py` and a query, then revoke the old key in the provider dashboard. Do not send raw question or answer text to the telemetry sink.

Telemetry contains timings, counts, error types, and provider usage. It excludes raw questions, answers, and secrets. Reviewed feedback must be supplied explicitly; use `eval/import_feedback.py` to create a new draft dataset version. The local operator or an explicitly delegated reviewer must verify the new label against current sources before it can enter a future frozen dataset or release gate. No live user failure is claimed by the evaluation artifacts.
