# RiftPal — Implementation Plan

A RAG Q&A assistant over the official Riftbound TCG rules, built as a learning project. This file is the living plan — check off checkpoints as we complete them and add notes on what we learned/changed.

## Architecture

```
[Rules Hub page] → discover current PDF URLs → [Core Rules PDF, Tournament Rules PDF]
   → Loaders → Structure-aware chunking (by rule section)
   → Voyage embeddings → Chroma (local persistent vector store)
   → LangChain retriever → Gemini (generation w/ citations) → Streamlit chat UI
```

| Component | Choice | Why |
|---|---|---|
| Framework | **LangChain** | First-party Voyage + Google GenAI integrations, huge reference base for learning |
| LLM | **Gemini** via Google AI Studio (`langchain-google-genai`), free tier, model `gemini-flash-lite-latest` | Free tier is Flash/Flash-Lite only (Pro is paid-only). Started on `gemini-flash-latest`, but its free-tier quota turned out to be only 20 requests/day/project — exhausted mid-way through Checkpoint 4's 9 test questions. Switched to `gemini-flash-lite-latest`, which has its own separate quota bucket. Confirmed working with live calls; answer quality remained strong (correct citations, correct refusals on out-of-scope questions). |
| Embeddings | **Voyage AI** (`voyage-3.5`, confirmed working — 1024-dim) | Already verified in Checkpoint 0 |
| Vector store | **Chroma**, local persistent | Zero infra, plenty for this corpus size |
| PDF parsing | `PyPDFLoader` first, fall back to `pdfplumber`/`unstructured` if extraction is poor | Rulebooks can have multi-column layout/tables |
| Chunking | Structure-aware: split on rule section headers (e.g. `1.2.3`), not naive fixed-size | Keeps a rule and its sub-clauses together |
| Retrieval | Top-k similarity search; metadata carries section number/title + source doc | Enables citations in answers |
| Interface | Streamlit chat, sidebar shows retrieved chunks per answer | Makes retrieval visible, not just the final answer |

**Source freshness note:** the Core Rules PDF URL changes when Riftbound patches its rules (confirmed one such change already). `src/ingest.py` must scrape the [Rules Hub](https://playriftbound.com/en-us/rules-hub/) to discover current PDF URLs at run time rather than hardcoding a PDF link.

## Project Layout

```
RiftPal/
  data/
    raw/            # downloaded PDF + saved HTML + manifest.json (source URLs + fetch date)
    processed/       # chunked output (JSON), inspectable between pipeline stages
  chroma_db/         # persisted vector store (gitignored)
  src/
    ingest.py         # scrape Rules Hub, download current PDFs + hub page text
    parse.py            # extract text, structure-aware chunk + metadata
    index.py              # embed chunks (Voyage) + build/persist Chroma
    rag_chain.py             # retriever + prompt + Gemini generation chain
    app.py                     # Streamlit chat UI
  eval/
    questions.yaml               # ~15-20 hand-written rules Q&A pairs
    run_eval.py
  .env.example                     # GOOGLE_API_KEY, VOYAGE_API_KEY
  requirements.txt
  PLAN.md                             # this file
  README.md
```

## Checkpoints

- [x] **0 — Environment** ✅ complete
  - Venv created, `requirements.txt` installed (LangChain, `langchain-google-genai`, `langchain-voyageai`, `langchain-chroma`, `chromadb`, `pypdf`, `beautifulsoup4`, `streamlit`, `python-dotenv`, `pyyaml`).
  - Voyage API key verified working (1024-dim embeddings, `voyage-3.5`).
  - Google API key verified working (`gemini-flash-latest` replied to a live `generate_content` call).

- [x] **1 — Ingestion** ✅ complete
  - `src/ingest.py` fetches the Rules Hub, parses it (`bs4`) to discover the current Core Rules PDF and Tournament Rules PDF URLs (matches by nearest preceding `<h1>-<h4>` heading text, e.g. "Core Rules" / "Tournament Rules"), downloads them + saves the hub page's own text into `data/raw/`.
  - Saves discovered URLs + fetch date to `data/raw/manifest.json`.
  - Verified: `core_rules.pdf` (43MB) and `tournament_rules.pdf` (16.7MB) downloaded, URLs match what's live on the hub, `rules_hub.txt` extracted cleanly (102 lines), re-running correctly skips re-download when the URL is unchanged.

- [x] **2 — Parsing & structure-aware chunking** ✅ complete
  - `src/parse.py`: both rules PDFs use a flat, dotted rule-numbering scheme (like MTG's comprehensive rules, e.g. `107.3. Facedown Zones`, sub-clauses `107.3.a.`, `107.3.a.1.`, etc). Chunks are split on *top-level* numbers only (`\d{3}\.`) via `pypdf` text extraction, so a rule and all its sub-clauses stay in one chunk. `rules_hub.txt` (no numbering) falls back to `RecursiveCharacterTextSplitter`.
  - Each chunk gets metadata: `source`, `rule_number`, `section_title`, `page`.
  - Saves to `data/processed/chunks.json` — 483 chunks total (408 core_rules, 68 tournament_rules, 7 rules_hub).
  - **Non-obvious problem solved:** the PDFs cite other rules inline (e.g. "See rule 318. Cleanups for more information.", "...listed in 704. Engaging in..."), which is textually identical to a real header once line breaks are collapsed. Fixed by checking the word(s) immediately before each number match against a lead-in list (`rule`, `see`, `cr`, `section`, and phrases like `listed in`/`described in`) — verified by sampling every match in both PDFs, not just spot-checking, since a naive word-based filter (e.g. excluding the plain word "rules") was found to wrongly swallow real headers like "001. Golden Rule" into the previous chunk.
  - Verified: sampled chunks across both PDFs, checked chunk-size distribution (7 to ~16.5K chars, large ones confirmed to be genuinely deep multi-step rules, not missed boundaries), confirmed the specific cross-reference bugs found during review are fixed.

- [x] **3 — Embedding & indexing** ✅ complete
  - `src/index.py` embeds all 483 chunks with Voyage (`voyage-3.5`) and builds a persistent Chroma collection (`chroma_db/`, collection `riftbound_rules`).
  - The Voyage account has no billing method on file, so it's capped at 3 RPM / 10K TPM — well under `langchain_voyageai`'s default single-request batching (which would blow through 10K TPM in one call for this corpus). Replaced it with hand-rolled token-estimated batches (~8K tokens/batch, ≤50 chunks) written directly to the underlying Chroma collection, throttled to ~1 request/21s, with a 65s-backoff-and-retry on `RateLimitError`. Indexing and querying are both idempotent/resumable (skips chunk IDs already in the collection; the script can just be rerun after a rate-limit failure).
  - Verify: ran 4 raw similarity searches ("how does combat work", "what happens when a unit dies", "how do I win the game", "what is the mulligan rule") — top-3 results for every query were genuinely the correct rule sections, before any LLM involved.

- [x] **4 — RAG chain (script, no UI yet)** ✅ complete
  - `src/rag_chain.py`: retriever (top-5) → prompt (answer only from context, cite rule numbers, say "not covered" if absent) → Gemini via `langchain-google-genai`.
  - Discovered mid-run that `gemini-flash-latest`'s free tier is capped at 20 requests/day/project — a hard daily quota, not a per-minute limit like Voyage's. Switched to `gemini-flash-lite-latest` (separate quota bucket). Also added retry/backoff for Gemini's transient 503s and Voyage's query-embedding rate limit, matching the pattern already used in `index.py`.
  - Tested via 9 hardcoded questions covering combat, death, win conditions, mulligan, the Golden Rule, draw step, simultaneous triggers, plus two deliberately hard cases: "attack with an exhausted unit" (not actually covered by the retrieved context) and "flying units" (a mechanic that doesn't exist in this game, borrowed from MTG).
  - Verify: all 9 answers were grounded with correct rule citations; both hard cases were correctly declined instead of hallucinated — the model didn't reach for outside TCG knowledge.

- [x] **5 — Streamlit UI** ✅ complete
  - `src/app.py`: chat interface over the Checkpoint 4 chain (`build_chain()`, cached via `st.cache_resource` so the retriever/store/LLM are built once per session, not per message). Each answer has an expander showing the retrieved rule excerpts with their source labels. Errors (rate limits/overload after retries are exhausted) are caught and shown as a chat message instead of crashing the app.
  - Verify: ran `streamlit run src/app.py` and tested in an actual browser (via Claude in Chrome) — golden path ("How does the mulligan work?") returned a grounded, cited answer with a working Sources expander; edge case ("What is the ruling on the planeswalker card type?" — an MTG card type that doesn't exist in Riftbound) was correctly declined rather than hallucinated.

- [x] **6 — Evaluation & tuning** ✅ complete
  - `eval/questions.yaml`: 20 hand-written questions spanning core rules (combat, death, win conditions, mulligan, triggered-ability ordering, Golden Rule, draw step, runes, domains, showdown/priority/focus) and tournament rules (deck size, sideboard, banned cards, deck checks, tiebreakers, judge philosophy), plus one genuinely-uncovered question and two deliberate refusal tests (mechanics/card types from other TCGs that don't exist in Riftbound). Each entry carries `expect_rule_numbers` and/or `expect_refusal` for a cheap automated signal, plus a freeform `expect_note` for manual grading.
  - `eval/run_eval.py`: runs all 20 through the chain (throttled like `rag_chain.py`), prints answer + sources + the automated signal per question, and saves everything to `eval/results.json`.
  - Verify: ran the full set — **20/20 automated signals OK**, and a manual read of every answer confirmed correct grounding, correct citations, and correct handling of both refusal cases. No chunking/retrieval tuning was needed this round.

- [ ] **7 — Stretch goals (optional)**
  - Expand corpus: per-set patch notes and errata docs (discoverable the same way from the Rules Hub).
  - Add Voyage's reranking API as a second-stage filter.
  - Multi-turn conversation memory in the Streamlit chat.
  - Compare naive vs. structure-aware chunking side-by-side on the eval set.

## Changelog

- **2026-08-26**: Switched generation LLM from Claude (Anthropic) to Gemini (Google AI Studio) — free tier, no billing needed to get started. Voyage AI embeddings unchanged.
- **2026-08-26**: Checkpoint 0 complete — both API keys verified working. Locked in `gemini-flash-latest` as the model (confirmed available via live `models.list()` call, not just docs/search).
- **2026-08-26**: Checkpoint 1 complete — `src/ingest.py` scrapes the Rules Hub and downloads the current Core Rules + Tournament Rules PDFs. Both PDFs turned out large (43MB / 16.7MB) — likely image-heavy layouts, worth watching in Checkpoint 2 when we extract text.
- **2026-08-26**: Checkpoint 2 complete — 483 structure-aware chunks. Both rulebooks use MTG-style dotted rule numbering; had to specifically filter out inline cross-references (which look identical to real headers as plain text) without over-filtering real headers. Text extraction itself was clean (no need for the pdfplumber/unstructured fallback).
- **2026-08-26**: Checkpoint 3 complete — all 483 chunks embedded (Voyage `voyage-3.5`) and indexed into a persistent local Chroma collection. Discovered the Voyage account is on the unbilled free tier (3 RPM / 10K TPM), which the LangChain wrapper's default batching doesn't respect for a corpus this size — replaced with manual token-aware batching + throttling + backoff. Retrieval sanity-checked with 4 raw similarity searches; results were on-target before any LLM was involved.
- **2026-08-26**: Checkpoint 4 complete — RAG chain built and tested on 9 questions. Gemini's `gemini-flash-latest` free tier turned out to be capped at 20 requests/day (not discovered until mid-testing), so switched to `gemini-flash-lite-latest`. All answers were grounded with correct citations, and the two deliberately tricky refusal-test questions were handled correctly.
- **2026-08-26**: Checkpoint 5 complete — Streamlit chat UI, tested live in a browser. Golden-path and edge-case (nonexistent card type) questions both behaved correctly end-to-end, including the Sources expander.
- **2026-08-26**: Checkpoint 6 complete — 20-question eval set covering both rules documents plus refusal cases, run end-to-end with no rate-limit issues on `gemini-flash-lite-latest`. 20/20 automated signals passed and every answer checked out manually; no tuning needed.
