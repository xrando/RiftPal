"""Embed chunks with Voyage AI and build a persistent Chroma collection.

Reads data/processed/chunks.json (from parse.py) and indexes every chunk's
`text` as a Document, with the rest of the fields (source, rule_number,
section_title, page) carried as metadata for citations later. Chroma's
metadata store rejects None values, so we drop any key whose value is None
per-document rather than writing empty-string placeholders that could be
mistaken for real data.

Without a Voyage billing method on file, the account is capped at 3 RPM /
10K TPM. langchain_voyageai's default batching only caps by *count*
(batch_size=1000) against the model's normal 320K-token limit, so a single
`embed_documents` call over the full corpus blows straight through the free
tier's 10K TPM ceiling in one request. We batch and throttle by hand instead:
small token-bounded batches, written through Chroma's public document API, paced
against both request and token budgets over a rolling window.
"""

import json
import argparse
import hashlib
import os
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from chromadb import PersistentClient
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_voyageai import VoyageAIEmbeddings
from voyageai.error import RateLimitError

load_dotenv()

DATA_PROCESSED = Path(__file__).resolve().parent.parent / "data" / "processed"
CHROMA_DIR = Path(
    os.environ.get("RIFTPAL_CHROMA_DIR", str(Path(__file__).resolve().parent.parent / "chroma_db"))
)
INDEX_STATE_PATH = CHROMA_DIR / "index_state.json"
COLLECTION_NAME = "riftbound_rules"
EMBEDDING_MODEL = "voyage-3.5"

# Free-tier (no billing method) limits: 3 RPM, 10K TPM.
MAX_TOKENS_PER_BATCH = 8_000  # safety margin under the 10K TPM cap
MAX_CHUNKS_PER_BATCH = 50
SECONDS_BETWEEN_REQUESTS = 21  # >20s -> under 3 RPM
CHARS_PER_TOKEN_ESTIMATE = 3.5  # conservative (overestimates token count)
MAX_TOKENS_PER_MINUTE = 10_000
MAX_REQUESTS_PER_MINUTE = 3
RATE_WINDOW_SECONDS = 62

SAMPLE_QUERIES = [
    "how does combat work",
    "what happens when a unit dies",
    "how do I win the game",
    "what is the mulligan rule",
]


def load_chunks() -> list[dict]:
    path = DATA_PROCESSED / "chunks.json"
    return json.loads(path.read_text(encoding="utf-8"))


def to_documents(chunks: list[dict]) -> list[Document]:
    documents = []
    for chunk in chunks:
        metadata = {
            "id": chunk["id"],
            "source": chunk["source"],
        }
        if chunk.get("rule_number") is not None:
            metadata["rule_number"] = chunk["rule_number"]
        if chunk.get("section_title") is not None:
            metadata["section_title"] = chunk["section_title"]
        if chunk.get("page") is not None:
            metadata["page"] = chunk["page"]
        for key in (
            "content_sha256",
            "versioned_id",
            "source_url",
            "source_sha256",
            "source_fetched_at",
            "parser_version",
        ):
            if chunk.get(key) is not None:
                metadata[key] = chunk[key]
        metadata["embedding_model"] = EMBEDDING_MODEL
        documents.append(Document(page_content=chunk["text"], metadata=metadata))
    return documents


def estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / CHARS_PER_TOKEN_ESTIMATE))


def make_batches(documents: list[Document]) -> list[list[Document]]:
    batches: list[list[Document]] = []
    current: list[Document] = []
    current_tokens = 0
    for doc in documents:
        doc_tokens = estimate_tokens(doc.page_content)
        if current and (
            current_tokens + doc_tokens > MAX_TOKENS_PER_BATCH
            or len(current) >= MAX_CHUNKS_PER_BATCH
        ):
            batches.append(current)
            current, current_tokens = [], 0
        current.append(doc)
        current_tokens += doc_tokens
    if current:
        batches.append(current)
    return batches


def embed_with_backoff(embeddings: VoyageAIEmbeddings, texts: list[str]) -> list[list[float]]:
    """Embed a bounded batch with one rate-limit retry."""
    try:
        return embeddings.embed_documents(texts)
    except RateLimitError:
        print("    rate-limited, backing off 65s and retrying once...")
        time.sleep(65)
        return embeddings.embed_documents(texts)


def wait_for_budget(recent: deque[tuple[float, int]], tokens: int) -> None:
    """Reserve room for a request under both rolling account limits."""
    if tokens > MAX_TOKENS_PER_MINUTE:
        raise ValueError(f"Batch estimate {tokens} exceeds the minute token budget")
    while True:
        now = time.monotonic()
        while recent and now - recent[0][0] >= RATE_WINDOW_SECONDS:
            recent.popleft()
        if (
            len(recent) < MAX_REQUESTS_PER_MINUTE
            and sum(used for _, used in recent) + tokens <= MAX_TOKENS_PER_MINUTE
        ):
            recent.append((now, tokens))
            return
        delay = RATE_WINDOW_SECONDS - (now - recent[0][0])
        print(f"    waiting {delay:.0f}s for Voyage request/token budget", flush=True)
        time.sleep(max(delay, 0.1))


def build_index(documents: list[Document], index_dir: Path | None = None) -> Chroma:
    """Reconcile texts and metadata using Chroma's public collection API."""
    index_dir = index_dir or CHROMA_DIR
    state_path = INDEX_STATE_PATH if index_dir == CHROMA_DIR else index_dir / "index_state.json"
    embeddings = VoyageAIEmbeddings(model=EMBEDDING_MODEL)
    collection = PersistentClient(path=str(index_dir)).get_or_create_collection(COLLECTION_NAME)
    existing = collection.get(include=["documents", "metadatas"])
    indexed = dict(zip(existing["ids"], existing["documents"]))
    indexed_meta = dict(zip(existing["ids"], existing["metadatas"]))
    expected_ids = {d.metadata["id"] for d in documents}
    changed = [d for d in documents if indexed.get(d.metadata["id"]) != d.page_content]
    changed_ids = {d.metadata["id"] for d in changed}
    metadata_only = [
        d
        for d in documents
        if d.metadata["id"] in indexed
        and d.metadata["id"] not in changed_ids
        and indexed_meta.get(d.metadata["id"]) != d.metadata
    ]

    def replacement_metadata(doc: Document) -> dict:
        old = indexed_meta.get(doc.metadata["id"]) or {}
        return {**doc.metadata, **{key: None for key in old.keys() - doc.metadata.keys()}}

    obsolete = sorted(set(indexed) - expected_ids)
    batches = make_batches(changed)
    print(
        f"{len(indexed)} chunks already indexed, {sum(len(b) for b in batches)} new/changed "
        f"in {len(batches)} batches"
    )

    recent: deque[tuple[float, int]] = deque()
    for i, batch in enumerate(batches):
        tokens = sum(estimate_tokens(d.page_content) for d in batch)
        print(f"  batch {i + 1}/{len(batches)}: {len(batch)} chunks, ~{tokens} tokens")

        wait_for_budget(recent, tokens)
        vectors = embed_with_backoff(embeddings, [d.page_content for d in batch])
        collection.upsert(
            ids=[d.metadata["id"] for d in batch],
            embeddings=vectors,
            documents=[d.page_content for d in batch],
            metadatas=[replacement_metadata(d) for d in batch],
        )

    if metadata_only:
        collection.update(
            ids=[d.metadata["id"] for d in metadata_only],
            metadatas=[replacement_metadata(d) for d in metadata_only],
        )
        print(f"Updated metadata for {len(metadata_only)} unchanged chunks")

    if obsolete:
        collection.delete(ids=obsolete)
        print(f"Deleted {len(obsolete)} obsolete chunks")

    expected = {doc.metadata["id"]: (doc.page_content, doc.metadata) for doc in documents}
    stored = collection.get(include=["documents", "metadatas"])
    actual = dict(zip(stored["ids"], zip(stored["documents"], stored["metadatas"])))
    if len(expected) != len(documents) or len(actual) != len(stored["ids"]) or actual != expected:
        raise ValueError(
            "Index validation failed: missing, extra, duplicate, or stale chunks or metadata"
        )
    digest = hashlib.sha256()
    for identifier in sorted(actual):
        digest.update(identifier.encode("utf-8"))
        digest.update(b"\0")
        digest.update(actual[identifier][0].encode("utf-8"))
        digest.update(b"\0")
    index_sha256 = digest.hexdigest()
    metadata_sha256 = hashlib.sha256(
        json.dumps(
            {identifier: actual[identifier][1] for identifier in sorted(actual)}, sort_keys=True
        ).encode("utf-8")
    ).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    previous = json.loads(state_path.read_text()) if state_path.exists() else {}
    built_at = (
        previous.get("built_at")
        if previous.get("index_sha256") == index_sha256
        and previous.get("metadata_sha256") == metadata_sha256
        else None
    ) or now
    state = {
        "collection": COLLECTION_NAME,
        "embedding_model": EMBEDDING_MODEL,
        "index_sha256": index_sha256,
        "metadata_sha256": metadata_sha256,
        "version": f"{index_sha256[:12]}-{metadata_sha256[:12]}",
        "chunk_count": len(actual),
        "built_at": built_at,
        "verified_at": now,
    }
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    temporary.replace(state_path)
    return Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(index_dir),
    )


def console_safe(text: str) -> str:
    return text.encode("ascii", "replace").decode("ascii")


def search_with_backoff(store: Chroma, query: str, k: int) -> list[Document]:
    try:
        return store.similarity_search(query, k=k)
    except RateLimitError:
        print("    rate-limited, backing off 65s and retrying once...")
        time.sleep(65)
        return store.similarity_search(query, k=k)


def run_sample_queries(store: Chroma) -> None:
    print("\n--- Sanity-check similarity searches ---")
    for i, query in enumerate(SAMPLE_QUERIES):
        print(f"\nQuery: {query!r}")
        if i > 0:
            time.sleep(SECONDS_BETWEEN_REQUESTS)
        for doc in search_with_backoff(store, query, k=3):
            meta = doc.metadata
            label = meta.get("rule_number") or meta.get("section_title") or meta["source"]
            title = meta.get("section_title", "")
            preview = doc.page_content[:150].replace("\n", " ")
            print(console_safe(f"  [{meta['source']} {label} - {title}] {preview}..."))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sample-queries",
        action="store_true",
        help="Run extra hosted retrieval checks after indexing",
    )
    args = parser.parse_args()
    chunks = load_chunks()
    documents = to_documents(chunks)
    print(
        f"Embedding and indexing {len(documents)} chunks into '{COLLECTION_NAME}' ({CHROMA_DIR})..."
    )
    store = build_index(documents)
    print("Done.")
    if args.sample_queries:
        print("Waiting for the embedding rate window before sample queries...")
        time.sleep(RATE_WINDOW_SECONDS)
        run_sample_queries(store)


if __name__ == "__main__":
    main()
