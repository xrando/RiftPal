"""Deterministic corpus, retrieval, and answer checks for RiftPal evaluations."""

import hashlib
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
REFUSAL_MARKERS = (
    "does not contain", "do not contain", "not covered", "cannot answer",
    "can't answer", "no information", "not mentioned", "not enough information",
    "doesn't cover", "does not cover", "not specified", "not defined",
)
CITATION_RE = re.compile(r"\bRules?\s+(\d{3})(?:\.\d+[a-z]?(?:\.\d+)*)?\b", re.I)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_dataset(path: Path) -> dict:
    dataset = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(dataset, dict) or not isinstance(dataset.get("cases"), list):
        raise ValueError("Dataset must contain a cases list")
    ids = [case["id"] for case in dataset["cases"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Dataset has duplicate case IDs")
    for case in dataset["cases"]:
        required = {"id", "question", "expected_evidence", "reference_answer", "expect_abstention", "slice", "split"}
        if required - case.keys():
            raise ValueError(f"{case['id']} missing {sorted(required - case.keys())}")
        if not isinstance(case["expected_evidence"], list):
            raise ValueError(f"{case['id']} expected_evidence must be a list")
    return dataset


def evidence_id(metadata: dict) -> str | None:
    rule = metadata.get("rule_number")
    return f"{metadata['source']}:{rule.rstrip('.')}" if rule else None


def source_report(dataset: dict, root: Path = ROOT) -> dict:
    files = {name: root / "data" / "raw" / name for name in dataset["source_sha256"]}
    actual = {name: sha256(path) if path.exists() else None for name, path in files.items()}
    return {"expected_sha256": dataset["source_sha256"], "actual_sha256": actual,
            "matches": actual == dataset["source_sha256"]}


def corpus_report(chunks: list[dict], stored: dict) -> dict:
    """Check indexed IDs and text against the processed corpus, without an LLM."""
    expected = {chunk["id"]: chunk["text"] for chunk in chunks}
    got = dict(zip(stored["ids"], stored["documents"]))
    duplicate_chunk_ids = len(chunks) - len(expected)
    missing = sorted(expected.keys() - got.keys())
    extra = sorted(got.keys() - expected.keys())
    changed = sorted(key for key in expected.keys() & got.keys() if expected[key] != got[key])
    digest = hashlib.sha256()
    for key in sorted(got):
        digest.update(key.encode("utf-8"))
        digest.update(b"\0")
        digest.update(got[key].encode("utf-8"))
        digest.update(b"\0")
    by_source = {}
    for chunk in chunks:
        by_source[chunk["source"]] = by_source.get(chunk["source"], 0) + 1
    return {"expected_count": len(chunks), "indexed_count": len(got),
            "index_sha256": digest.hexdigest(),
            "duplicate_chunk_ids": duplicate_chunk_ids, "missing_ids": missing,
            "extra_ids": extra, "stale_text_ids": changed, "by_source": by_source,
            "complete": not (duplicate_chunk_ids or missing or extra or changed)}


def invalid_evidence_labels(dataset: dict, chunks: list[dict]) -> list[str]:
    available = {evidence_id(chunk) for chunk in chunks}
    return sorted({label for case in dataset["cases"]
                   for label in case["expected_evidence"] if label not in available})


def retrieval_score(case: dict, metadatas: list[dict]) -> dict:
    expected = set(case["expected_evidence"])
    ranked = [evidence_id(meta) for meta in metadatas]
    positions = [i + 1 for i, label in enumerate(ranked) if label in expected]
    found = expected & set(ranked)
    return {"expected": sorted(expected), "retrieved": ranked,
            "recall_at_5": len(found) / len(expected) if expected else None,
            "reciprocal_rank": 1 / positions[0] if positions else (0.0 if expected else None),
            "unlabeled_at_5": sum(label not in expected for label in ranked) / len(ranked) if expected and ranked else None}


def answer_signals(case: dict, answer: str, metadatas: list[dict]) -> dict:
    cited = set(CITATION_RE.findall(answer))
    retrieved = {meta.get("rule_number", "").rstrip(".") for meta in metadatas}
    refusal = any(marker in answer.lower() for marker in REFUSAL_MARKERS)
    return {"cited_rules": sorted(cited), "citation_ids_valid": bool(cited) and cited <= retrieved,
            "refusal_detected": refusal, "abstention_signal_ok": refusal == case["expect_abstention"]}


def aggregate(rows: list[dict]) -> dict:
    def mean(values):
        return round(sum(values) / len(values), 4) if values else None
    retrieval = [row["retrieval"] for row in rows if row.get("retrieval")]
    answers = [row["answer_signals"] for row in rows if row.get("answer_signals")]
    return {"cases": len(rows),
            "recall_at_5": mean([r["recall_at_5"] for r in retrieval if r["recall_at_5"] is not None]),
            "mean_reciprocal_rank": mean([r["reciprocal_rank"] for r in retrieval if r["reciprocal_rank"] is not None]),
            "unlabeled_at_5_proxy": mean([r["unlabeled_at_5"] for r in retrieval if r["unlabeled_at_5"] is not None]),
            "citation_id_valid_rate": mean([float(a["citation_ids_valid"]) for a in answers]),
            "abstention_signal_rate": mean([float(a["abstention_signal_ok"]) for a in answers])}


def save_run(output_dir: Path, payload: dict) -> Path:
    """Write a unique immutable run artifact; never replace historical results."""
    from datetime import datetime, timezone
    from uuid import uuid4

    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = output_dir / f"{stamp}-{uuid4().hex[:8]}.json"
    with path.open("x", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, ensure_ascii=False)
        file.write("\n")
    return path
