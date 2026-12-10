# Local quality alert runbook

The provisional owner for every alert is the project maintainer, as configured in `monitor_config.yaml`. Run `python eval/monitor.py` on a regular schedule in the deployed environment and route its nonzero exit and JSON report to the on-call channel. This repository does not yet configure a production schedule, delivery channel, or rotation.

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

Telemetry contains timings, counts, error types, and provider usage. It excludes raw questions, answers, and secrets. Reviewed feedback must be supplied explicitly; use `eval/import_feedback.py` to create a new draft dataset version. A reviewer must approve the new label before it can enter the frozen baseline or a release gate.
