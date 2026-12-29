FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.14.4-slim
COPY --from=uv /uv /uvx /usr/local/bin/
WORKDIR /app
ENV UV_LINK_MODE=copy
ENV PATH="/app/.venv/bin:${PATH}"
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
COPY src/ src/
ENV PYTHONPATH="/app/src"
ENV HOME="/tmp"
ENV HF_HOME="/tmp/riftpal-hf"
ENV XDG_CACHE_HOME="/tmp/riftpal-cache"
EXPOSE 8501
CMD ["streamlit", "run", "src/app.py", "--server.address=0.0.0.0", "--server.port=8501"]
