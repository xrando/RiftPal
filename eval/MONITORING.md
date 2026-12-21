# Local quality alert runbook

RiftPal is a local open source app. Each installation's operator owns its local alerts; the project maintainer owns reproduced project defects. Run `python eval/monitor.py` on a regular local schedule (for example, cron or Task Scheduler) and inspect its JSON report and exit code. Set `RIFTPAL_METRICS_PATH` to the same path used by the app when overriding the default `logs/queries.jsonl`. For hosted evaluation runs, set `RIFTPAL_METRICS_PATH=logs/eval_queries.jsonl` so evaluation traffic does not appear as local usage. A central on-call rotation or outbound alert channel is not part of this deployment model.

| Alert | Response |
| --- | --- |
| `index_incomplete` | Stop promotion, compare the active index with `data/processed/chunks.json`, then rebuild a complete candidate. |
| `index_state_missing_or_mismatched` | Run `python src/index.py` to validate the active collection and write its index state; investigate a changed hash or embedding model before serving it. |
| `index_stale` | Recheck the source revision, rebuild or reverify the index, and review sampled answers before continuing to serve it. |
| `source_stale` | Check the Rules Hub and rerun ingestion; review any changed source before publishing an index. |
| `no_query_metrics` | Check the query telemetry sink and application traffic. |
| `high_error_rate`, `high_429_rate`, `high_5xx_rate` | Inspect provider status and rate limits, slow requests if needed, and retain the last healthy configuration. |
| `high_p95_latency` | Inspect retrieval and generation timings separately before changing the model or index. |
| `no_reviewed_feedback` | Sample recent responses for human review; this alert does not itself indicate bad answers. |
| `quality_regression` | Review flagged cases against the source PDFs, stop promotion, and create an offline regression case for each confirmed failure. |

Telemetry contains timings, counts, error types, and provider usage. It excludes raw questions, answers, and secrets. Reviewed feedback must be supplied explicitly; use `eval/import_feedback.py` to create a new draft dataset version. The local operator or an explicitly delegated reviewer must verify the new label against current sources before it can enter a future frozen dataset or release gate. No live user failure is claimed by the evaluation artifacts.
