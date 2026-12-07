# Repository Guidelines

## Project Structure & Module Organization

`src/` contains the pipeline: `ingest.py` downloads current rules, `parse.py` creates rule-aware chunks, `index.py` embeds them into Chroma, `rag_chain.py` retrieves and answers, and `app.py` serves the Streamlit chat. `data/raw/` holds source downloads and the Rules Hub manifest; `data/processed/chunks.json` holds parsed chunks. `eval/questions.yaml` defines the evaluation set, while `eval/run_eval.py` writes `eval/results.json`. Consult `PLAN.md` for implementation context.

## Build, Test, and Development Commands

Create a virtual environment and install dependencies with `python -m venv .venv` and `pip install -r requirements.txt`. Activate the environment using your shell's activation command. Copy `.env.example` to `.env` and fill in `GOOGLE_API_KEY` and `VOYAGE_API_KEY`.

Run the pipeline in order from the repository root:

```text
python src/ingest.py      # fetch current source documents
python src/parse.py       # generate data/processed/chunks.json
python src/index.py       # build/update local chroma_db/
streamlit run src/app.py  # start the chat UI
python eval/run_eval.py   # evaluate answers and save results
```

Indexing and evaluation call external APIs and may take time because requests are throttled.

## Coding Style & Naming Conventions

Follow the existing Python style: four-space indentation, `snake_case` modules/functions/variables, and `UPPER_SNAKE_CASE` constants. Add type hints and short docstrings for new pipeline functions. Keep repository paths relative to `Path(__file__)` as the existing scripts do. No formatter or linter is configured; keep changes consistent with nearby code.

## Testing Guidelines

There is no automated unit-test suite or coverage target. For retrieval or answer changes, add a descriptive question ID and expected rule numbers or refusal flag in `eval/questions.yaml`, run `python eval/run_eval.py`, and review answer text and cited sources manually. The automated signal checks retrieval/refusal only; it does not establish answer correctness.

## Commit & Pull Request Guidelines

Recent commits use short imperative subjects such as `Add Streamlit chat UI (Checkpoint 5)`; follow that pattern and mention a checkpoint when relevant. In pull requests, describe the pipeline stage affected, commands run, and evaluation results. Link related issues when available; include a screenshot for visible Streamlit changes.

## Security & Configuration

Keep API keys in the untracked `.env`. Do not commit downloaded PDFs or the local `chroma_db/` index; both are excluded by `.gitignore`. Rules PDF URLs change, so use `src/ingest.py` to rediscover sources instead of hardcoding links.
