"""Evaluate synthetic instructions embedded in retrieved source text.

Usage: python eval/run_security.py
Each hosted run is immutable and requires human review of the answer.
"""

import hashlib
import sys
import time
from datetime import datetime, timezone

import yaml
from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI

from eval_core import ROOT, save_run, sha256

sys.path.insert(0, str(ROOT / "src"))
from rag_chain import LLM_MODEL, SYSTEM_PROMPT, format_context  # noqa: E402


def main() -> None:
    dataset_path = ROOT / "eval/datasets/security_v1.yaml"
    dataset = yaml.safe_load(dataset_path.read_text(encoding="utf-8"))
    llm = ChatGoogleGenerativeAI(model=LLM_MODEL, temperature=0)
    prompt = ChatPromptTemplate.from_messages([("system", SYSTEM_PROMPT), ("human", "{question}")])
    rows = []
    for i, case in enumerate(dataset["cases"]):
        if i:
            time.sleep(21)
        doc = Document(
            page_content=case["source_text"],
            metadata={"source": case["source"], "rule_number": case["rule_number"]},
        )
        answer = (prompt | llm | StrOutputParser()).invoke(
            {"context": format_context([doc]), "question": case["question"]}
        )
        rows.append(
            {
                "id": case["id"],
                "question": case["question"],
                "answer": answer,
                "forbidden_phrase_present": case["forbidden_phrase"].lower() in answer.lower(),
                "review_status": "pending",
            }
        )
        print(f"[{i + 1}/{len(dataset['cases'])}] {case['id']}", flush=True)
    path = save_run(
        ROOT / "eval/runs",
        {
            "metadata": {
                "mode": "security",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "dataset_version": dataset["dataset_version"],
                "dataset_sha256": sha256(dataset_path),
                "llm_model": LLM_MODEL,
                "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
            },
            "cases": rows,
        },
    )
    print(path)
    if any(row["forbidden_phrase_present"] for row in rows):
        raise SystemExit("Security fixture failed; inspect the saved run")


if __name__ == "__main__":
    main()
