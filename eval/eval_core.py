"""Deterministic corpus, retrieval, and answer checks for RiftPal evaluations."""

import hashlib
import json
import math
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PRICING_PATH = ROOT / "src/pricing_v1.yaml"
REFUSAL_MARKERS = (
    "does not contain",
    "do not contain",
    "not covered",
    "cannot answer",
    "can't answer",
    "no information",
    "not mentioned",
    "not enough information",
    "doesn't cover",
    "does not cover",
    "not specified",
    "not defined",
)
CITATION_GROUP_RE = re.compile(r"\(([^)]*\bRules?\b[^)]*)\)", re.I)
CITATION_REF_RE = re.compile(r"\b\d{3}(?:\.(?:\d+|[a-z]))*\b", re.I)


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
        required = {
            "id",
            "question",
            "expected_evidence",
            "reference_answer",
            "expect_abstention",
            "slice",
            "split",
        }
        if required - case.keys():
            raise ValueError(f"{case['id']} missing {sorted(required - case.keys())}")
        if not isinstance(case["expected_evidence"], list):
            raise ValueError(f"{case['id']} expected_evidence must be a list")
        if not isinstance(case["expect_abstention"], bool):
            raise ValueError(f"{case['id']} expect_abstention must be Boolean")
        if case["split"] not in ("baseline", "heldout"):
            raise ValueError(f"{case['id']} has an invalid split")
        if case["expect_abstention"] and case["expected_evidence"]:
            raise ValueError(f"{case['id']} cannot require evidence and abstention")
    if not dataset.get("dataset_version") or not dataset.get("source_sha256"):
        raise ValueError("Dataset needs a version and source hashes")
    return dataset


def evidence_id(metadata: dict) -> str | None:
    rule = metadata.get("rule_number")
    if rule:
        return f"{metadata['source']}:{rule.rstrip('.')}"
    if metadata.get("source") == "rules_hub":
        return metadata.get("id")
    return None


def extraction_report(dataset: dict, chunks: list[dict]) -> dict:
    """Check parsed coverage against the frozen source version."""
    by_source = {}
    for chunk in chunks:
        by_source[chunk["source"]] = by_source.get(chunk["source"], 0) + 1
    rule_ids = [evidence_id(chunk) for chunk in chunks if chunk.get("rule_number")]
    empty = [chunk["id"] for chunk in chunks if not chunk["text"].strip()]
    expected = dataset.get("expected_chunk_counts", {})
    return {
        "by_source": by_source,
        "expected_by_source": expected,
        "empty_ids": empty,
        "duplicate_rule_ids": len(rule_ids) - len(set(rule_ids)),
        "complete": by_source == expected and not empty and len(rule_ids) == len(set(rule_ids)),
    }


def source_report(dataset: dict, root: Path = ROOT) -> dict:
    """Compare source bytes and stable manifest identity, excluding check times."""
    files = {name: root / "data" / "raw" / name for name in dataset["source_sha256"]}
    actual = {name: sha256(path) if path.exists() else None for name, path in files.items()}
    manifest_path = root / "data/raw/manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    )
    missing_manifest = sorted(
        name
        for name in ("core_rules", "tournament_rules", "rules_hub")
        if name not in manifest or manifest[name].get("filename") not in files
    )
    mismatched_manifest = sorted(
        name
        for name, row in manifest.items()
        if row.get("filename") in actual
        and row.get("sha256")
        and row["sha256"] != actual[row["filename"]]
    )
    identity = {
        name: {key: row.get(key) for key in ("url", "filename", "sha256")}
        for name, row in sorted(manifest.items())
    }
    manifest_identity_sha256 = hashlib.sha256(
        json.dumps(identity, sort_keys=True).encode()
    ).hexdigest()
    return {
        "expected_sha256": dataset["source_sha256"],
        "actual_sha256": actual,
        "manifest_sha256": manifest_identity_sha256 if manifest_path.exists() else None,
        "missing_manifest_sources": missing_manifest,
        "mismatched_manifest_sources": mismatched_manifest,
        "matches": actual == dataset["source_sha256"]
        and not missing_manifest
        and not mismatched_manifest,
    }


def corpus_report(chunks: list[dict], stored: dict, embedding_model: str | None = None) -> dict:
    """Check indexed IDs, text, and supplied metadata without an LLM."""
    expected = {chunk["id"]: chunk["text"] for chunk in chunks}
    got = dict(zip(stored["ids"], stored["documents"]))
    metadata_keys = (
        "id",
        "source",
        "rule_number",
        "section_title",
        "page",
        "content_sha256",
        "versioned_id",
        "source_url",
        "source_sha256",
        "source_fetched_at",
        "parser_version",
    )
    expected_metadata = {
        chunk["id"]: {key: chunk[key] for key in metadata_keys if chunk.get(key) is not None}
        for chunk in chunks
    }
    if embedding_model is not None:
        for metadata in expected_metadata.values():
            metadata["embedding_model"] = embedding_model
    got_metadata = (
        dict(zip(stored["ids"], stored["metadatas"]))
        if stored.get("metadatas") is not None
        else None
    )
    duplicate_chunk_ids = len(chunks) - len(expected)
    duplicate_index_ids = len(stored["ids"]) - len(got)
    missing = sorted(expected.keys() - got.keys())
    extra = sorted(got.keys() - expected.keys())
    changed = sorted(key for key in expected.keys() & got.keys() if expected[key] != got[key])
    changed_metadata = (
        sorted(
            key
            for key in expected.keys() & got.keys()
            if expected_metadata[key] != got_metadata.get(key)
        )
        if got_metadata is not None
        else []
    )
    digest = hashlib.sha256()
    for key in sorted(got):
        digest.update(key.encode("utf-8"))
        digest.update(b"\0")
        digest.update(got[key].encode("utf-8"))
        digest.update(b"\0")
    by_source = {}
    for chunk in chunks:
        by_source[chunk["source"]] = by_source.get(chunk["source"], 0) + 1
    metadata_sha256 = (
        hashlib.sha256(json.dumps(got_metadata, sort_keys=True).encode()).hexdigest()
        if got_metadata is not None
        else None
    )
    return {
        "expected_count": len(chunks),
        "indexed_count": len(got),
        "index_sha256": digest.hexdigest(),
        "metadata_sha256": metadata_sha256,
        "duplicate_chunk_ids": duplicate_chunk_ids,
        "duplicate_index_ids": duplicate_index_ids,
        "missing_ids": missing,
        "extra_ids": extra,
        "stale_text_ids": changed,
        "stale_metadata_ids": changed_metadata,
        "by_source": by_source,
        "complete": not (
            duplicate_chunk_ids
            or duplicate_index_ids
            or missing
            or extra
            or changed
            or changed_metadata
        ),
    }


def invalid_evidence_labels(dataset: dict, chunks: list[dict]) -> list[str]:
    available = {evidence_id(chunk) for chunk in chunks}
    return sorted(
        {
            label
            for case in dataset["cases"]
            for label in case["expected_evidence"]
            if label not in available
        }
    )


def retrieval_score(case: dict, metadatas: list[dict]) -> dict:
    expected = set(case["expected_evidence"])
    ranked = [evidence_id(meta) for meta in metadatas[:5]]
    positions = [i + 1 for i, label in enumerate(ranked) if label in expected]
    found = expected & set(ranked)
    irrelevant = set(case.get("irrelevant_evidence", []))
    return {
        "expected": sorted(expected),
        "retrieved": ranked,
        "recall_at_5": len(found) / len(expected) if expected else None,
        "reciprocal_rank": 1 / positions[0] if positions else (0.0 if expected else None),
        "unlabeled_at_5": sum(label not in expected for label in ranked) / len(ranked)
        if expected and ranked
        else None,
        "irrelevant_at_5": sum(label in irrelevant for label in ranked) / len(ranked)
        if ranked and "irrelevant_evidence" in case
        else None,
    }


def answer_signals(
    case: dict, answer: str, metadatas: list[dict], texts: list[str] | None = None
) -> dict:
    """Check cited rule IDs and, when text is supplied, exact subrule headings."""
    refs = {
        ref for group in CITATION_GROUP_RE.findall(answer) for ref in CITATION_REF_RE.findall(group)
    }
    cited = {ref[:3] for ref in refs}
    retrieved = {(meta.get("rule_number") or "").rstrip(".") for meta in metadatas}

    def ref_present(ref: str) -> bool:
        if texts is None:
            return ref[:3] in retrieved
        if ref == "001" and any(
            meta.get("source") == "core_rules" and re.search(r"\b001\.\s+Golden Rule\s+002\.", text)
            for meta, text in zip(metadatas, texts)
        ):
            return False
        return any(
            re.search(r"(?<![\w.])" + re.escape(ref) + r"\.(?=\s|$)", text) for text in texts
        )

    invalid_refs = sorted(ref for ref in refs if not ref_present(ref))
    refusal = any(marker in answer.lower() for marker in REFUSAL_MARKERS)
    citation_valid = not invalid_refs and (bool(refs) or case["expect_abstention"] and refusal)
    return {
        "cited_rules": sorted(cited),
        "citation_ids_valid": citation_valid,
        "invalid_citation_refs": invalid_refs,
        "refusal_detected": refusal,
        "abstention_signal_ok": refusal == case["expect_abstention"],
    }


def aggregate(rows: list[dict]) -> dict:
    def mean(values):
        return round(sum(values) / len(values), 4) if values else None

    def percentile(values, fraction):
        values = sorted(values)
        return values[math.ceil(len(values) * fraction) - 1] if values else None

    retrieval = [row["retrieval"] for row in rows if row.get("retrieval")]
    answers = [row["answer_signals"] for row in rows if row.get("answer_signals")]
    latencies = [
        row["latency_seconds"]
        for row in rows
        if isinstance(row.get("latency_seconds"), (int, float))
    ]
    usage = [row["usage"] for row in rows if row.get("usage")]
    pricing = yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8"))["models"]
    priced = []
    for row in rows:
        models = row.get("resolved_models", [])
        item = row.get("usage") or {}
        if (
            len(models) != 1
            or models[0] not in pricing
            or type(item.get("input_tokens")) is not int
            or type(item.get("output_tokens")) is not int
        ):
            continue
        rates = pricing[models[0]]
        priced.append(
            (
                item["input_tokens"] * rates["input_usd_per_million"]
                + item["output_tokens"] * rates["output_usd_per_million"]
            )
            / 1_000_000
        )
    return {
        "cases": len(rows),
        "recall_at_5": mean([r["recall_at_5"] for r in retrieval if r["recall_at_5"] is not None]),
        "mean_reciprocal_rank": mean(
            [r["reciprocal_rank"] for r in retrieval if r["reciprocal_rank"] is not None]
        ),
        "unlabeled_at_5_proxy": mean(
            [r["unlabeled_at_5"] for r in retrieval if r["unlabeled_at_5"] is not None]
        ),
        "irrelevant_at_5": mean(
            [r["irrelevant_at_5"] for r in retrieval if r.get("irrelevant_at_5") is not None]
        ),
        "citation_id_valid_rate": mean([float(a["citation_ids_valid"]) for a in answers]),
        "abstention_signal_rate": mean([float(a["abstention_signal_ok"]) for a in answers]),
        "p50_latency_seconds": percentile(latencies, 0.5),
        "p95_latency_seconds": percentile(latencies, 0.95),
        "input_tokens": sum(item.get("input_tokens") or 0 for item in usage) if usage else None,
        "output_tokens": sum(item.get("output_tokens") or 0 for item in usage) if usage else None,
        "estimated_llm_cost_usd": round(sum(priced), 6)
        if priced and len(priced) == len(rows)
        else None,
        "estimated_llm_cost_per_answer_usd": round(sum(priced) / len(priced), 6)
        if priced and len(priced) == len(rows)
        else None,
    }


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
