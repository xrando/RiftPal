"""Inspect local query metrics, corpus health, and reviewed quality feedback.

Usage: python eval/monitor.py
This is a local preview of monitoring; production needs a deployed sink and alerts.
"""

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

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


def inspect(config: dict, events: list[dict], feedback: list[dict], source_age_days: float,
            complete: bool) -> dict:
    owner = config["owner"]
    limits = config["limits"]
    alerts = []
    if not complete:
        alerts.append("index_incomplete")
    if source_age_days > limits["source_age_days"]:
        alerts.append("source_stale")
    if not events:
        alerts.append("no_query_metrics")
    failures = [event for event in events if event.get("status") != "ok"]
    error_rate = len(failures) / len(events) if events else None
    if error_rate is not None and error_rate > limits["error_rate"]:
        alerts.append("high_error_rate")
    latencies = [event["total_ms"] for event in events if event.get("status") == "ok" and isinstance(event.get("total_ms"), (int, float))]
    p95 = percentile(latencies, 0.95)
    if p95 is not None and p95 > limits["p95_ms"]:
        alerts.append("high_p95_latency")
    reviewed = [row for row in feedback if type(row.get("quality_ok")) is bool]
    quality = sum(row["quality_ok"] for row in reviewed) / len(reviewed) if reviewed else None
    if not reviewed:
        alerts.append("no_reviewed_feedback")
    elif quality < limits["quality_ok_rate"]:
        alerts.append("quality_regression")
    return {"owner": owner, "queries": len(events), "errors": len(failures),
            "error_rate": error_rate, "p50_ms": percentile(latencies, 0.5),
            "p95_ms": p95, "input_tokens": sum(e.get("input_tokens") or 0 for e in events),
            "output_tokens": sum(e.get("output_tokens") or 0 for e in events),
            "reviewed_feedback": len(reviewed), "quality_ok_rate": quality,
            "source_age_days": round(source_age_days, 2), "index_complete": complete,
            "alerts": alerts}


def main() -> None:
    from chromadb import PersistentClient
    from rag_chain import CHROMA_DIR, COLLECTION_NAME

    config = yaml.safe_load((ROOT / "eval/monitor_config.yaml").read_text())
    manifest = json.loads((ROOT / "data/raw/manifest.json").read_text())
    oldest = min(datetime.fromisoformat(row["fetched_at"]) for row in manifest.values())
    source_age = (datetime.now(timezone.utc) - oldest).total_seconds() / 86400
    chunks = json.loads((ROOT / "data/processed/chunks.json").read_text())
    stored = PersistentClient(path=str(CHROMA_DIR)).get_collection(COLLECTION_NAME).get(include=["documents"])
    complete = corpus_report(chunks, stored)["complete"]
    cutoff = datetime.now(timezone.utc).timestamp() - config["window_hours"] * 3600
    def recent(rows: list[dict]) -> list[dict]:
        return [row for row in rows if row.get("timestamp") and
                datetime.fromisoformat(row["timestamp"]).timestamp() >= cutoff]
    report = inspect(config, recent(read_jsonl(DEFAULT_PATH)),
                     recent(read_jsonl(ROOT / "logs/feedback.jsonl")), source_age, complete)
    report["window_hours"] = config["window_hours"]
    print(json.dumps(report, indent=2))
    if report["alerts"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
