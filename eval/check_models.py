"""Verify that the configured Gemini alias is available before a release.

Usage: python eval/check_models.py
Requires GOOGLE_API_KEY in the environment or local .env.
"""

import os
import sys

from dotenv import load_dotenv
from google import genai

from eval_core import ROOT

sys.path.insert(0, str(ROOT / "src"))
from rag_chain import LLM_MODEL


def main() -> None:
    load_dotenv(ROOT / ".env")
    key = os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise ValueError("GOOGLE_API_KEY is required")
    with genai.Client(api_key=key, http_options={"api_version": "v1beta"}) as client:
        model = client.models.get(model=LLM_MODEL)
    print(f"Available: {model.name} ({model.display_name})")


if __name__ == "__main__":
    main()
