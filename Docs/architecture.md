# Architecture and design decisions

## Purpose and boundaries

RiftPal answers questions about the official Riftbound Core Rules, Tournament Rules, and Rules Hub. It is a retrieval-augmented generation (RAG) application: the model is given retrieved source text at question time rather than being trained on the rulebooks. The implementation is a single-user learning project with local storage and hosted embedding/generation APIs, not a deployed multi-user service.

## Data flow

```mermaid
flowchart LR
    A[Official Rules Hub] --> B[src/ingest.py]
    B --> C[data/raw: PDFs, hub text, manifest]
    C --> D[src/parse.py]
    D --> E[data/processed/chunks.json]
    E --> F[src/index.py + Voyage embeddings]
    F --> G[local Chroma: riftbound_rules]
    H[Question in Streamlit] --> I[src/rag_chain.py]
    G --> I
    I --> J[Top 5 chunks + prompt]
    J --> K[Gemini answer]
    K --> L[Answer and source excerpts in UI]
```

### Offline path: source to index

1. `src/ingest.py` fetches the Rules Hub, finds PDF links under the Core Rules and Tournament Rules headings, and stores the PDFs plus `rules_hub.txt`. `manifest.json` records each PDF URL and fetch time. It skips a download when the URL is unchanged and the local file exists.
2. `src/parse.py` extracts PDF text with `pypdf`, normalizes whitespace, and splits at top-level three-digit rule numbers such as `107.`. It filters likely inline cross-references so a reference to another rule does not become a false heading. The hub page uses an 800-character splitter with 100-character overlap. Each chunk has `id`, `source`, `rule_number`, `section_title`, `page`, and `text`; the page index is zero-based in the current implementation.
3. `src/index.py` maps chunks to LangChain `Document`s, embeds text with Voyage `voyage-3.5` (1024 dimensions), and persists vectors in `chroma_db/`, collection `riftbound_rules`. It batches requests, omits `None` metadata, and skips IDs already present. It calls Chroma's private `_collection.add` method to supply precomputed vectors.

### Online path: question to answer

`src/rag_chain.py` embeds the question with the same Voyage model, retrieves the five nearest chunks by vector similarity, and formats their labels and text into a system prompt. Gemini `gemini-flash-lite-latest` generates at temperature zero. The prompt asks for rule citations and a plain refusal when evidence is insufficient. `src/app.py` caches the chain and displays the answer plus retrieved excerpts in a Sources expander. Streamlit retains visible chat messages, but `run(question)` sends only the current question to the chain; earlier turns do not affect retrieval or generation.

## Key decisions and tradeoffs

| Decision | Why it fits this project | Cost or limitation |
| --- | --- | --- |
| Rediscover PDF URLs from the Rules Hub | Rulebook URLs change after updates. | HTML heading assumptions can break; URL equality misses changed content at the same URL. |
| Split PDFs by top-level rule | Keeps a rule and its subclauses together for coherent citations. | Some chunks are long; flattened text and regex boundaries can mishandle layout or cross-references. |
| Use Voyage for both document and query embeddings | Same vector space supports semantic retrieval. | Every query needs a hosted API call; model changes require re-embedding the corpus. |
| Persist Chroma locally | Simple setup for a small corpus and one machine. | No shared deployment, backup, or atomic index rollout. |
| Retrieve top five by similarity | Easy baseline with bounded result count. | No lexical exact-match, score threshold, reranker, or explicit context-token budget. |
| Prompt Gemini to cite rules | Makes answers inspectable and encourages abstention. | Citations are free text; code does not verify that cited rules were retrieved or support each claim. |
| Use Streamlit | Quick interactive prototype with little UI code. | No application API, user controls, or operational monitoring. |

## Reliability and evaluation today

`eval/questions.yaml` contains 20 hand-written questions and expected rule numbers or refusal flags. `eval/run_eval.py` saves generated answers and a simple signal to `eval/results.json`; humans must judge correctness and grounding. The 20/20 result in the original `PLAN.md` is a historical checkpoint, not a current release gate. There are no unit tests, CI checks, latency or cost metrics, or automated citation verification.

During the December 2026 smoke run, both APIs, ingestion, parsing, Streamlit startup, and a Golden Rule answer worked. The refreshed corpus had **489 chunks**, while the local index contained only **83** when bulk indexing was stopped after repeated Voyage 429s. Counts vary with source updates. The current 8,000-token batch target plus 21-second spacing controls requests per minute but can exceed a 10,000-token-per-minute account limit. A query against that partial index does not establish full-corpus quality.

## How to explain the request path in an interview

Start with the user's question. Voyage converts it to a vector in the same space as the indexed rule chunks. Chroma returns the five closest chunks. The chain places their text in a constrained prompt, and Gemini writes an answer. The UI shows both the answer and the retrieved evidence. Then explain where correctness can fail: stale source, bad parsing, missing or stale vectors, poor retrieval, unsupported generation, or a citation that only looks valid.

## Local commands

From the repository root, activate `.venv` and run `python src/ingest.py`, `python src/parse.py`, `python src/index.py`, then `streamlit run src/app.py`. Run `python eval/run_eval.py` only after a complete index is available; it makes hosted API calls and overwrites `eval/results.json`. Keep `GOOGLE_API_KEY` and `VOYAGE_API_KEY` in the ignored `.env`.
