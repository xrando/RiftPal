"""Inspect local query metrics, corpus health, and reviewed quality feedback.

Usage: python eval/monitor.py
This is a local preview of monitoring; production needs a deployed sink and alerts.
"""

import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml
from chromadb.errors import NotFoundError

from eval_core import ROOT, corpus_report

sys.path.insert(0, str(ROOT / "src"))
from telemetry import DEFAULT_PATH  # noqa: E402


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def record_alerts(report: dict, path: Path) -> None:
    """Persist actionable alert names without query or answer text."""
    if not report["alerts"]:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "alerts": report["alerts"],
        "queries": report["queries"],
        "index_complete": report["index_complete"],
    }
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event, separators=(",", ":")) + "\n")


def index_report(
    client, collection_name: str, chunks: list[dict], embedding_model: str | None = None
) -> dict | None:
    """Return index content health, or None when the collection is absent."""
    try:
        stored = client.get_collection(collection_name).get(include=["documents", "metadatas"])
    except NotFoundError:
        return None
    return corpus_report(chunks, stored, embedding_model)


def index_is_complete(client, collection_name: str, chunks: list[dict]) -> bool:
    """Treat an absent Chroma collection as an incomplete index alert."""
    report = index_report(client, collection_name, chunks)
    return bool(report and report["complete"])


def inspect(
    config: dict,
    events: list[dict],
    feedback: list[dict],
    source_age_days: float,
    complete: bool,
    index_age_days: float | None = None,
    index_state_valid: bool = True,
) -> dict:
    owner = config["owner"]
    limits = config["limits"]
    alerts = []
    if not complete:
        alerts.append("index_incomplete")
    if not index_state_valid:
        alerts.append("index_state_missing_or_mismatched")
    if index_age_days is not None and index_age_days > limits.get("index_age_days", float("inf")):
        alerts.append("index_stale")
    if source_age_days > limits["source_age_days"]:
        alerts.append("source_stale")
    if not events:
        alerts.append("no_query_metrics")
    failures = [event for event in events if event.get("status") != "ok"]
    error_rate = len(failures) / len(events) if events else None
    rate_limits = [
        event
        for event in events
        if event.get("rate_limit_retries", 0)
        or event.get("error_type") in ("RateLimitError", "TooManyRequests")
    ]
    server_errors = [
        event
        for event in events
        if event.get("server_error_retries", 0)
        or event.get("error_type") in ("ServerError", "InternalServerError")
    ]
    rate_limit_rate = len(rate_limits) / len(events) if events else None
    server_error_rate = len(server_errors) / len(events) if events else None
    if error_rate is not None and error_rate > limits["error_rate"]:
        alerts.append("high_error_rate")
    if rate_limit_rate is not None and rate_limit_rate > limits.get("rate_limit_rate", 1):
        alerts.append("high_429_rate")
    if server_error_rate is not None and server_error_rate > limits.get("server_error_rate", 1):
        alerts.append("high_5xx_rate")
    latencies = [
        event["total_ms"]
        for event in events
        if event.get("status") == "ok" and isinstance(event.get("total_ms"), (int, float))
    ]
    p95 = percentile(latencies, 0.95)
    if p95 is not None and p95 > limits["p95_ms"]:
        alerts.append("high_p95_latency")
    reviewed = [row for row in feedback if type(row.get("quality_ok")) is bool]
    quality = sum(row["quality_ok"] for row in reviewed) / len(reviewed) if reviewed else None
    if not reviewed:
        alerts.append("no_reviewed_feedback")
    elif quality < limits["quality_ok_rate"]:
        alerts.append("quality_regression")
    return {
        "owner": owner,
        "escalation_owner": config.get("escalation_owner"),
        "queries": len(events),
        "errors": len(failures),
        "error_rate": error_rate,
        "rate_limit_rate": rate_limit_rate,
        "server_error_rate": server_error_rate,
        "rate_limit_retries": sum(e.get("rate_limit_retries") or 0 for e in events),
        "server_error_retries": sum(e.get("server_error_retries") or 0 for e in events),
        "p50_ms": percentile(latencies, 0.5),
        "p95_ms": p95,
        "input_tokens": sum(e.get("input_tokens") or 0 for e in events),
        "output_tokens": sum(e.get("output_tokens") or 0 for e in events),
        "cost_usd": round(sum(e.get("cost_usd") or 0 for e in events), 6)
        if any(e.get("cost_usd") is not None for e in events)
        else None,
        "reviewed_feedback": len(reviewed),
        "quality_ok_rate": quality,
        "source_age_days": round(source_age_days, 2),
        "index_complete": complete,
        "index_age_days": round(index_age_days, 2) if index_age_days is not None else None,
        "alerts": alerts,
    }


def main() -> None:
    from chromadb import HttpClient, PersistentClient
    from rag_chain import CHROMA_DIR, COLLECTION_NAME
    from index import EMBEDDING_MODEL, INDEX_STATE_PATH

    config = yaml.safe_load((ROOT / "eval/monitor_config.yaml").read_text())
    manifest = json.loads((ROOT / "data/raw/manifest.json").read_text())
    oldest = min(datetime.fromisoformat(row["fetched_at"]) for row in manifest.values())
    source_age = (datetime.now(timezone.utc) - oldest).total_seconds() / 86400
    chunks = json.loads((ROOT / "data/processed/chunks.json").read_text())
    host = os.environ.get("RIFTPAL_CHROMA_HOST")
    client = (
        HttpClient(host=host, port=int(os.environ.get("RIFTPAL_CHROMA_PORT", "8000")))
        if host
        else PersistentClient(path=str(CHROMA_DIR))
    )
    current_index = index_report(client, COLLECTION_NAME, chunks, EMBEDDING_MODEL)
    complete = bool(current_index and current_index["complete"])
    state = json.loads(INDEX_STATE_PATH.read_text()) if INDEX_STATE_PATH.exists() else {}
    state_valid = bool(
        current_index
        and state.get("index_sha256") == current_index["index_sha256"]
        and state.get("metadata_sha256") == current_index.get("metadata_sha256")
        and state.get("collection") == COLLECTION_NAME
        and state.get("embedding_model") == EMBEDDING_MODEL
        and state.get("built_at")
    )
    index_age = (
        (datetime.now(timezone.utc) - datetime.fromisoformat(state["built_at"])).total_seconds()
        / 86400
        if state_valid
        else None
    )
    cutoff = datetime.now(timezone.utc).timestamp() - config["window_hours"] * 3600

    def recent(rows: list[dict]) -> list[dict]:
        return [
            row
            for row in rows
            if row.get("timestamp")
            and datetime.fromisoformat(row["timestamp"]).timestamp() >= cutoff
        ]

    metrics_path = Path(os.environ.get("RIFTPAL_METRICS_PATH", str(DEFAULT_PATH)))
    report = inspect(
        config,
        recent(read_jsonl(metrics_path)),
        recent(read_jsonl(ROOT / "logs/feedback.jsonl")),
        source_age,
        complete,
        index_age,
        state_valid,
    )
    report["window_hours"] = config["window_hours"]
    report["metrics_path"] = str(metrics_path)
    print(json.dumps(report, indent=2))
    record_alerts(
        report, Path(os.environ.get("RIFTPAL_ALERTS_PATH", str(ROOT / "logs/alerts.jsonl")))
    )
    if report["alerts"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
