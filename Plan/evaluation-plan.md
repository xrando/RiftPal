# Evaluation plan

## Checkpoint tracker

Use the same markers as the [production roadmap](production-roadmap.md): **✅ Done** means verified, **🟡 Pending** is the next work item, and **⬜ Not done** is planned but not started. Record evidence before marking a checkpoint Done. EV-01 through EV-05 are prerequisites for roadmap checkpoint PR-05.

| ID | Status | Checkpoint | Completion evidence |
| --- | --- | --- | --- |
| EV-00 | ✅ Done | Inventory the existing evaluation set. | `eval/questions.yaml` has 20 questions with basic expectations and `eval/run_eval.py` records the current weak signal. |
| EV-01 | 🟡 Pending | Freeze a versioned human-labeled baseline. | All 20 cases have reviewed reference answers, expected evidence, abstention labels, and source version; reruns do not overwrite prior results. |
| EV-02 | ⬜ Not done | Score ingestion and retrieval independently. | Reproducible source checks, recall@5, reciprocal rank, and irrelevant-result reports run without Gemini. |
| EV-03 | ⬜ Not done | Score answer quality and citations. | Human-reviewed rubric catches unsupported claims, fabricated citations, and incorrect refusals as separate failures. |
| EV-04 | ⬜ Not done | Expand and hold out cases. | Named slices have human labels and a held-out subset unused during tuning. |
| EV-05 | ⬜ Not done | Enforce a release gate. | Thresholds are set from a measured baseline; CI blocks incomplete indices or failing candidates and records regressions. |
| EV-06 | ⬜ Not done | Monitor production quality. | Quality/freshness alerts have owners and reviewed failures feed the offline set. |

## EV-00 · ✅ Done — Existing evaluation inventory

`eval/questions.yaml` contains 20 hand-written questions. The current `automated_signal_ok` checks whether *any* expected rule was retrieved, or looks for refusal phrases; it does not grade correctness or citation support. This inventory is the evidence for Done.

## EV-01 · 🟡 Pending — Versioned baseline

Freeze a copy of those questions with expected source rule IDs, concise human-reviewed reference answers, explicit abstention labels, and rulebook-version provenance. Preserve `eval/results.json` as a dated experiment artifact instead of overwriting the only prior result. Record code, prompt, model, and index versions with each new run. **Accept when:** all 20 cases are reviewed and a rerun creates a separately named, reproducible result.

## EV-02 · ⬜ Not done — Ingestion and retrieval metrics

| Layer | Measure | How to check |
| --- | --- | --- |
| Ingestion | Source freshness, extraction coverage, chunk count, duplicate IDs | Deterministic validation against the current manifest and PDF fixtures. |
| Retrieval | Recall@5, reciprocal rank, irrelevant-result rate | Compare returned chunk IDs with human-labeled expected evidence. |

**Accept when:** ingestion and retrieval metrics run without Gemini against a complete candidate index and identify the failing stage.

## EV-03 · ⬜ Not done — Answer and citation scoring

| Layer | Measure | How to check |
| --- | --- | --- |
| Generation | Answer correctness, supported-claim rate, useful abstention | Human rubric on sampled outputs; calibrate any model judge against human labels. |
| Citations | Valid ID rate, claim-to-evidence support | Check IDs in code, then inspect semantic support for each cited claim. |
| Operations | p50/p95 latency, token/cost per answer, 429/5xx rate | Structured traces and provider usage records. |

Report results by slice, not just a single aggregate. A correct answer with wrong citations, or a plausible answer from stale text, must count as a failure in the relevant layer.

**Accept when:** a human-reviewed rubric distinguishes wrong answers, unsupported claims, fabricated citation IDs, and wrong refusals; calibrate any model judge against human labels.

## EV-04 · ⬜ Not done — Dataset expansion

Add cases for exact rule numbers, paraphrases, multi-rule answers, tournament/core conflicts, updated or removed rules, long rule sections, ambiguous wording, no-answer questions, and follow-ups. Include document-borne prompt-injection examples in a separate security slice. Maintain a held-out set so tuning does not overfit the visible examples.

**Accept when:** each slice has named, human-labeled cases and a held-out subset unused during tuning.

## EV-05 · ⬜ Not done — Release gate

1. Record code commit, source hashes, parser version, embedding model, LLM model, index version, and prompt version.
2. Run offline retrieval tests against a complete candidate index, then end-to-end evaluation. Compare to the frozen baseline and inspect every regression.
3. Manually review a representative sample, especially refusals, conflicts, and new source revisions. Set pass thresholds from the first measured baseline and require them in CI or deployment checks.
4. Deploy to a small audience, observe errors and quality, and keep the prior index/model configuration ready to restore.

**Acceptance:** an incomplete index or candidate below the agreed thresholds cannot be promoted; all regressions and the go/no-go decision are recorded.

## EV-06 · ⬜ Not done — Post-release monitoring

Track sampled answer quality, index age, p50/p95 latency, token/cost per answer, and 429/5xx rates without logging secrets or raw user text by default. Review flagged cases, add confirmed failures to the offline set, and document how to respond to each alert.

**Accept when:** quality and freshness alerts have owners and confirmed failures feed the offline set.

Use [LangSmith's evaluation guidance](https://docs.langchain.com/langsmith/evaluation-types) as a reference for offline and online evaluation; the design does not require adopting LangSmith specifically.
