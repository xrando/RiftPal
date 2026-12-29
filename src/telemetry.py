"""Small local JSONL metric sink. Events never contain prompts, answers, or keys."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "logs" / "queries.jsonl"
PRICING_PATH = Path(__file__).with_name("pricing_v1.yaml")


def estimate_llm_cost(event: dict) -> float | None:
    """Estimate paid text-token cost only when the resolved model has pinned rates."""
    models = event.get("resolved_models") or []
    input_tokens = event.get("input_tokens")
    output_tokens = event.get("output_tokens")
    if len(models) != 1 or type(input_tokens) is not int or type(output_tokens) is not int:
        return None
    try:
        pricing = yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8"))["models"]
    except (OSError, TypeError, KeyError, yaml.YAMLError):
        return None
    rates = pricing.get(models[0])
    if not rates:
        return None
    return round(
        (
            input_tokens * rates["input_usd_per_million"]
            + output_tokens * rates["output_usd_per_million"]
        )
        / 1_000_000,
        6,
    )


def record_query(event: dict) -> None:
    path = Path(os.environ.get("RIFTPAL_METRICS_PATH", str(DEFAULT_PATH)))
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_fields = (
        "request_id",
        "status",
        "error_type",
        "retrieval_ms",
        "generation_ms",
        "total_ms",
        "source_count",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "resolved_models",
        "rate_limit_retries",
        "server_error_retries",
    )
    safe_event = {key: event[key] for key in safe_fields if key in event}
    if safe_event.get("cost_usd") is None:
        safe_event["cost_usd"] = estimate_llm_cost(safe_event)
    safe_event["timestamp"] = datetime.now(timezone.utc).isoformat()
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(safe_event, separators=(",", ":")) + "\n")
