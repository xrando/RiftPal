"""Run source checks, retrieval evaluation, or full RAG evaluation.

Examples:
    python eval/run_eval.py --mode source
    python eval/run_eval.py --mode retrieval
    python eval/run_eval.py --mode full

Each run writes a new file under eval/runs/. The historical results.json is
preserved. Retrieval/full modes reject an incomplete or stale local index.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from eval_core import (
    ROOT,
    aggregate,
    answer_signals,
    corpus_report,
    extraction_report,
    load_dataset,
    PRICING_PATH,
    invalid_evidence_labels,
    retrieval_score,
    save_run,
    sha256,
    source_report,
)

sys.path.insert(0, str(ROOT / "src"))


def git_revision() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()


def git_dirty() -> bool:
    return bool(
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    )


def run(args: argparse.Namespace) -> tuple[Path, dict]:
    dataset_path = Path(args.dataset).resolve()
    dataset = load_dataset(dataset_path)
    source = source_report(dataset)
    if not source["matches"]:
        raise ValueError("Source files differ from dataset provenance; refresh labels first")

    chunks = json.loads((ROOT / "data/processed/chunks.json").read_text(encoding="utf-8"))
    extraction = extraction_report(dataset, chunks)
    if not extraction["complete"]:
        raise ValueError(f"Processed extraction differs from frozen source version: {extraction}")
    invalid = invalid_evidence_labels(dataset, chunks)
    if invalid:
        raise ValueError(f"Evidence IDs absent from processed corpus: {invalid}")
    cases = [case for case in dataset["cases"] if not args.case or case["id"] in args.case]
    if not cases:
        raise ValueError("No cases selected")
    unknown = set(args.case or []) - {case["id"] for case in dataset["cases"]}
    if unknown:
        raise ValueError(f"Unknown case IDs: {sorted(unknown)}")

    corpus = None
    if args.mode != "source":
        from chromadb import PersistentClient
        from rag_chain import CHROMA_DIR, COLLECTION_NAME, EMBEDDING_MODEL

        collection = PersistentClient(path=str(CHROMA_DIR)).get_collection(COLLECTION_NAME)
        corpus = corpus_report(
            chunks, collection.get(include=["documents", "metadatas"]), EMBEDDING_MODEL
        )
        if not corpus["complete"] and not args.allow_incomplete:
            raise ValueError(
                f"Index incomplete/stale: {corpus['indexed_count']}/{corpus['expected_count']} chunks, "
                f"{len(corpus['stale_text_ids'])} stale; run python src/index.py"
            )

    metadata = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "dataset_file": str(dataset_path.relative_to(ROOT)),
        "dataset_version": dataset["dataset_version"],
        "source_version": dataset["source_version"],
        "dataset_sha256": sha256(dataset_path),
        "git_revision": git_revision(),
        "git_dirty": git_dirty(),
        "code_sha256": {
            name: sha256(ROOT / name)
            for name in (
                "eval/run_eval.py",
                "eval/eval_core.py",
                "src/rag_chain.py",
                "src/index.py",
                "src/parse.py",
                "src/telemetry.py",
            )
        },
        "parser_sha256": sha256(ROOT / "src/parse.py"),
        "pricing_sha256": sha256(PRICING_PATH),
        "source": source,
        "extraction": extraction,
        "corpus": corpus,
        "selected_case_ids": [case["id"] for case in cases],
        "is_full_suite": len(cases) == len(dataset["cases"]),
    }
    if args.mode != "source":
        from rag_chain import EMBEDDING_MODEL, LLM_MODEL, SYSTEM_PROMPT, TOP_K

        metadata.update(
            {
                "embedding_model": EMBEDDING_MODEL,
                "llm_model": LLM_MODEL,
                "top_k": TOP_K,
                "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
            }
        )
    rows = []
    metadata["completed"] = True
    if args.mode == "retrieval":
        from dotenv import load_dotenv
        from langchain_chroma import Chroma
        from langchain_voyageai import VoyageAIEmbeddings
        from voyageai.error import RateLimitError
        from rag_chain import (
            CHROMA_DIR,
            COLLECTION_NAME,
            EMBEDDING_MODEL,
            TOP_K,
            pin_explicit_rules,
            resolve_followup,
            select_context,
            source_filter,
        )

        load_dotenv(ROOT / ".env")
        store = Chroma(
            collection_name=COLLECTION_NAME,
            embedding_function=VoyageAIEmbeddings(model=EMBEDDING_MODEL),
            persist_directory=str(CHROMA_DIR),
        )

        def query(question: str, history: list[dict] | None = None) -> dict:
            question = resolve_followup(question, history)
            kwargs = {"k": TOP_K}
            if source_filter(question):
                kwargs["filter"] = source_filter(question)
            try:
                docs = store.similarity_search(question, **kwargs)
            except RateLimitError:
                time.sleep(65)
                docs = store.similarity_search(question, **kwargs)
            return {"sources": select_context(question, pin_explicit_rules(store, question, docs))}
    elif args.mode == "full":
        from rag_chain import build_chain

        query = build_chain()
    else:
        query = None

    for i, case in enumerate(cases):
        row = {"id": case["id"], "slice": case["slice"], "split": case["split"]}
        if query is not None:
            if i:
                time.sleep(args.spacing)
            start = time.monotonic()
            try:
                result = query(case["question"], history=case.get("history"))
            except Exception as exc:
                row["error_type"] = type(exc).__name__
                row["latency_seconds"] = round(time.monotonic() - start, 3)
                rows.append(row)
                metadata["completed"] = False
                print(
                    f"[{i + 1}/{len(cases)}] {case['id']} failed: {type(exc).__name__}", flush=True
                )
                break
            row["latency_seconds"] = round(time.monotonic() - start, 3)
            metas = [doc.metadata for doc in result["sources"]]
            row["retrieval"] = retrieval_score(case, metas)
            row["sources"] = metas
            if args.mode == "full":
                row["question"] = case["question"]
                row["answer"] = result["answer"]
                row["usage"] = result.get("usage", {})
                row["resolved_models"] = result.get("resolved_models", [])
                row["answer_signals"] = answer_signals(
                    case, result["answer"], metas, [doc.page_content for doc in result["sources"]]
                )
        rows.append(row)
        print(
            f"[{i + 1}/{len(cases)}] {case['id']}"
            + (f" recall@5={row['retrieval']['recall_at_5']}" if row.get("retrieval") else ""),
            flush=True,
        )

    slices = sorted({row["slice"] for row in rows})
    payload = {
        "metadata": metadata,
        "summary": aggregate(rows),
        "by_slice": {
            name: aggregate([row for row in rows if row["slice"] == name]) for name in slices
        },
        "cases": rows,
    }
    if args.mode == "full":
        metadata["resolved_llm_models"] = sorted(
            {model for row in rows for model in row.get("resolved_models", [])}
        )
    path = save_run(ROOT / "eval/runs", payload)
    return path, payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("source", "retrieval", "full"), default="source")
    parser.add_argument("--dataset", default=str(ROOT / "eval/datasets/baseline_v4.yaml"))
    parser.add_argument("--case", action="append", help="Run one case; repeat for several")
    parser.add_argument("--spacing", type=float, default=21, help="Seconds between hosted requests")
    parser.add_argument(
        "--allow-incomplete", action="store_true", help="Smoke test only; gate will reject"
    )
    args = parser.parse_args()
    try:
        path, payload = run(args)
    except (ValueError, FileNotFoundError) as exc:
        parser.exit(2, f"Evaluation blocked: {exc}\n")
    print(f"Saved {path}")
    print(json.dumps(payload["summary"], indent=2))
    if not payload["metadata"]["completed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
