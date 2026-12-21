"""Small local JSONL metric sink. Events never contain prompts, answers, or keys."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "logs" / "queries.jsonl"


def record_query(event: dict) -> None:
    path = Path(os.environ.get("RIFTPAL_METRICS_PATH", str(DEFAULT_PATH)))
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_fields = ("request_id", "status", "error_type", "retrieval_ms", "generation_ms",
                   "total_ms", "source_count", "input_tokens", "output_tokens", "cost_usd",
                   "resolved_models", "rate_limit_retries", "server_error_retries")
    safe_event = {key: event[key] for key in safe_fields if key in event}
    safe_event["timestamp"] = datetime.now(timezone.utc).isoformat()
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(safe_event, separators=(",", ":")) + "\n")
