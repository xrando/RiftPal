# RiftPal

A RAG (Retrieval-Augmented Generation) Q&A assistant over the official Riftbound TCG rules — built as a learning project.

**Stack:** LangChain + Gemini (Google AI Studio, free tier) + Voyage AI embeddings + Chroma (local vector store) + Streamlit.

**Sources:** Core Rules PDF and Tournament Rules PDF, resolved dynamically from the [Rules Hub](https://playriftbound.com/en-us/rules-hub/) (these are re-discovered at ingest time since the rules PDFs get patched and their URLs change over time — see `src/ingest.py`).

See [PLAN.md](PLAN.md) for the full checkpointed implementation plan and current progress.

## Setup

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # then fill in GOOGLE_API_KEY (aistudio.google.com) and VOYAGE_API_KEY (dash.voyageai.com)
```
