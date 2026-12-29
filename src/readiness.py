"""Fail closed when the active local index no longer matches parsed sources."""

import hashlib
import json
from pathlib import Path

from chromadb import PersistentClient

ROOT = Path(__file__).resolve().parent.parent
METADATA_KEYS = (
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
    "embedding_model",
)


def index_digests(
    chunks: list[dict], stored: dict, embedding_model: str | None = None
) -> tuple[str, str]:
    """Return checked text and metadata digests, raising on any drift."""
    expected = {c["id"]: c for c in chunks}
    actual = {
        identifier: (text, metadata)
        for identifier, text, metadata in zip(
            stored["ids"], stored["documents"], stored["metadatas"]
        )
    }
    if (
        len(expected) != len(chunks)
        or len(actual) != len(stored["ids"])
        or expected.keys() != actual.keys()
    ):
        raise ValueError("Active rules index is missing, duplicated, or has extra chunks")
    text_digest = hashlib.sha256()
    for identifier in sorted(expected):
        chunk = expected[identifier]
        text, metadata = actual[identifier]
        wanted_metadata = {key: chunk[key] for key in METADATA_KEYS if chunk.get(key) is not None}
        if embedding_model is not None:
            wanted_metadata["embedding_model"] = embedding_model
        if text != chunk["text"] or metadata != wanted_metadata:
            raise ValueError(f"Active rules index has stale text or metadata: {identifier}")
        text_digest.update(identifier.encode())
        text_digest.update(b"\0")
        text_digest.update(text.encode())
        text_digest.update(b"\0")
    metadata_digest = hashlib.sha256(
        json.dumps(
            {identifier: actual[identifier][1] for identifier in sorted(actual)}, sort_keys=True
        ).encode()
    ).hexdigest()
    return text_digest.hexdigest(), metadata_digest


def assert_ready(
    index_dir: Path, collection_name: str, embedding_model: str, root: Path = ROOT
) -> dict:
    """Validate active source bytes, collection content, and index state."""
    chunks = validated_chunks(root)
    state_path = index_dir / "index_state.json"
    if not state_path.exists():
        raise ValueError("Active rules index lacks a verified state file")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    stored = (
        PersistentClient(path=str(index_dir))
        .get_collection(collection_name)
        .get(include=["documents", "metadatas"])
    )
    text_sha, metadata_sha = index_digests(chunks, stored, embedding_model)
    if (
        state.get("collection") != collection_name
        or state.get("embedding_model") != embedding_model
        or state.get("index_sha256") != text_sha
        or state.get("metadata_sha256") != metadata_sha
        or state.get("chunk_count") != len(chunks)
    ):
        raise ValueError("Active rules index state does not match its content or model")
    return state


def validated_chunks(root: Path = ROOT) -> list[dict]:
    """Load chunks only when the local raw source and manifest match."""
    manifest = json.loads((root / "data/raw/manifest.json").read_text(encoding="utf-8"))
    for record in manifest.values():
        path = root / "data/raw" / record["filename"]
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(f"Source file changed or is missing: {record['filename']}")
    chunks = json.loads((root / "data/processed/chunks.json").read_text(encoding="utf-8"))
    for chunk in chunks:
        source = manifest.get(chunk["source"])
        if (
            not source
            or chunk.get("source_sha256") != source.get("sha256")
            or chunk.get("source_url") != source.get("url")
            or (
                chunk.get("source_fetched_at") is not None
                and chunk["source_fetched_at"] != source.get("fetched_at")
            )
        ):
            raise ValueError(f"Parsed chunk source is stale: {chunk['id']}")
    return chunks


def assert_ready_client(
    client, collection_name: str, embedding_model: str, root: Path = ROOT
) -> dict:
    """Verify a shared Chroma server against the local source snapshot."""
    chunks = validated_chunks(root)
    stored = client.get_collection(collection_name).get(include=["documents", "metadatas"])
    text_sha, metadata_sha = index_digests(chunks, stored, embedding_model)
    return {
        "collection": collection_name,
        "embedding_model": embedding_model,
        "index_sha256": text_sha,
        "metadata_sha256": metadata_sha,
        "chunk_count": len(chunks),
    }
