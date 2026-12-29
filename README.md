# RiftPal

A RAG (Retrieval-Augmented Generation) Q&A assistant over the official Riftbound TCG rules — built as a learning project.

**Stack:** LangChain + Gemini (Google AI Studio, free tier) + Voyage AI embeddings + Chroma (local vector store) + Streamlit.

**Sources:** Core Rules PDF and Tournament Rules PDF, resolved dynamically from the [Rules Hub](https://playriftbound.com/en-us/rules-hub/) (these are re-discovered at ingest time since the rules PDFs get patched and their URLs change over time — see `src/ingest.py`).

See [PLAN.md](PLAN.md) for the full checkpointed implementation plan and current progress.

For a code-based architecture walkthrough and interview study notes, see [Docs/](Docs/README.md). For the production readiness roadmap and evaluation plan, see [Plan/](Plan/README.md).

For repeatable evaluation commands and review requirements, see [eval/README.md](eval/README.md).

## Setup

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # then fill in GOOGLE_API_KEY (aistudio.google.com) and VOYAGE_API_KEY (dash.voyageai.com)
```

For the exact locked environment, install [uv](https://docs.astral.sh/uv/) and run
`uv sync --frozen`. The generated `requirements.txt` includes pinned versions and hashes
for the pip workflow.

# Desktop practice overlay

The optional manual-query overlay uses Qt Widgets. Install its locked dependency group
with `uv sync --frozen --group desktop`, then run `uv run --no-sync python src/overlay.py`.
It stays above other windows, shows cited source excerpts, and has Hide and Close controls.
When a system tray is unavailable, Hide minimizes it so it can be restored from the taskbar.
The overlay does not read or control RiftAtlas. Its first hands-on topmost test still needs
the intended desktop environment.

For the local shared-service smoke, run `docker compose build` and
`docker compose up -d --wait --wait-timeout 120`. The two Streamlit instances listen on
loopback ports 8501 and 8502; the manual-query API listens on loopback port 8787.
Set `RIFTPAL_API_URL=http://127.0.0.1:8787` for an overlay using that API.
Run `docker compose --profile ops run --rm monitor` to inspect quality alerts.
See [Plan/pr-10-shared-index.md](Plan/pr-10-shared-index.md) for recovery steps and
the current deployment limits.
