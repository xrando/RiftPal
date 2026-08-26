"""Run the hand-written eval set through the RAG chain for manual grading.

For each question in questions.yaml: retrieve + generate, print the answer
and sources, and flag a couple of cheap automated signals (whether an
expected rule number showed up in retrieval; whether a refusal-expected
question actually got declined) as a hint -- not a substitute for reading
the answers. Results are also saved to eval/results.json for later review.

Throttled the same way as index.py/rag_chain.py: Voyage's free tier is
3 RPM, and gemini-flash-lite-latest has its own daily quota, so this can't
just fire off 20 questions back to back.
"""

import json
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from rag_chain import build_chain  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
SECONDS_BETWEEN_REQUESTS = 21

REFUSAL_MARKERS = [
    "does not contain", "do not contain", "not covered", "cannot answer",
    "can't answer", "no information", "not mentioned", "not enough information",
    "doesn't cover", "does not cover", "not specified in",
]


def console_safe(text: str) -> str:
    return text.encode("ascii", "replace").decode("ascii")


def load_questions() -> list[dict]:
    return yaml.safe_load((EVAL_DIR / "questions.yaml").read_text(encoding="utf-8"))


def looks_like_refusal(answer: str) -> bool:
    lowered = answer.lower()
    return any(marker in lowered for marker in REFUSAL_MARKERS)


def check_rule_numbers(expected: list[str], sources) -> bool:
    if not expected:
        return True
    retrieved = {(d.metadata.get("rule_number") or "").rstrip(".") for d in sources}
    return bool(retrieved & set(expected))


def main() -> None:
    questions = load_questions()
    run = build_chain()

    results = []
    for i, q in enumerate(questions):
        if i > 0:
            time.sleep(SECONDS_BETWEEN_REQUESTS)

        result = run(q["question"])
        sources = result["sources"]
        answer = result["answer"]

        expect_refusal = q.get("expect_refusal", False)
        signal_ok = (
            looks_like_refusal(answer) if expect_refusal
            else check_rule_numbers(q.get("expect_rule_numbers", []), sources)
        )

        source_labels = [d.metadata.get("rule_number") or d.metadata.get("section_title") or d.metadata["source"] for d in sources]

        print(console_safe(f"\n[{i + 1}/{len(questions)}] {q['id']}"))
        print(console_safe(f"Q: {q['question']}"))
        print(console_safe(f"A: {answer}"))
        print(console_safe(f"Sources: {', '.join(source_labels)}"))
        print(console_safe(f"Expected: {q.get('expect_note', '')}"))
        print(f"Automated signal: {'OK' if signal_ok else 'CHECK THIS'}")

        results.append({
            "id": q["id"],
            "question": q["question"],
            "answer": answer,
            "sources": source_labels,
            "expect_note": q.get("expect_note", ""),
            "expect_refusal": expect_refusal,
            "automated_signal_ok": signal_ok,
        })

    out_path = EVAL_DIR / "results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    flagged = [r["id"] for r in results if not r["automated_signal_ok"]]
    print(f"\n{len(results)} questions run, results saved to {out_path}")
    if flagged:
        print(f"Flagged for manual review: {', '.join(flagged)}")
    else:
        print("No automated flags -- still worth reading through manually.")


if __name__ == "__main__":
    main()
