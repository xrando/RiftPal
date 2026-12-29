# Production roadmap

## Goal and current state

Target a reliable, cited Riftbound rules assistant that can refresh its corpus without serving partial or stale data. The product direction is a desktop overlay that can stay open while the user practices on [RiftAtlas](https://play.riftatlas.com/), with a manual question-and-answer MVP first and optional board-state interpretation as later work. The code works as a local prototype. In the December 2026 smoke run, the refreshed corpus had 489 chunks, but only 83 were indexed when repeated Voyage 429s stopped the bulk test. Do not treat the older 20/20 evaluation result as a current release gate.

## Checkpoint tracker

**✅ Done** means the acceptance check was verified; **🟡 Pending** means work started but acceptance remains open; **⬜ Not done** is planned but not started. Move a checkpoint to Done only after recording its test or evaluation evidence. Work in checkpoint order unless we agree on independent work.

| ID | Status | Checkpoint | Completion evidence |
| --- | --- | --- | --- |
| PR-00 | ✅ Done | Audit the current pipeline. | Architecture notes and the December 2026 smoke test document the partial index and key gaps. |
| PR-01 | ✅ Done | Make indexing rate-safe. | Resumed from 83 chunks and indexed all 489 without an embedding 429; a second run skipped all 489; the corpus check found no gaps or stale text. |
| PR-02 | ✅ Done | Detect and reconcile source changes. | [PR-02 decision and verification](pr-02-source-reconciliation.md): same-URL edits and added/changed/deleted rule fixtures pass; the 488-chunk local index has no stale or extra entries. |
| PR-03 | ✅ Done | Validate parsing and metadata. | [PR-03 verification](pr-03-parser-validation.md): parser fixtures run in CI; count drops/growth, empty text, duplicates, long chunks, and missing pages block publication; per-source counts are recorded. |
| PR-04 | ✅ Done | Publish complete versioned indices. | [PR-04 verification](pr-04-versioned-indices.md): isolated candidate and smoke retrieval pass; failed-build, readiness, atomic link switch, and rollback fixtures pass. Active local index is a verified versioned link. |
| PR-05 | ✅ Done | Establish an evaluation release gate. | EV-01 through EV-05 have source-backed delegated reviews, measured thresholds, a go decision, and a reviewed candidate regression report in `eval/evidence/2026-12-21/`. |
| PR-06 | ✅ Done | Improve retrieval and context selection. | [PR-06 comparison](pr-06-context-selection.md): held-out MRR rose from 0.8857 to 0.9286 at unchanged recall, with fewer context characters and no added provider calls. |
| PR-07 | ✅ Done | Verify citations and abstention. | [PR-07 checks](pr-07-citations-abstention.md): fabricated IDs, unsupported reviewed claims, and wrong refusals are caught by tests and the release gate. |
| PR-08 | ✅ Done | Support grounded follow-ups. | [PR-08 smoke review](pr-08-followups.md): two hosted follow-ups retrieved and cited the intended rules; a unit test excludes older questions and prior answers. |
| PR-09 | ✅ Done | Make builds reproducible. | [PR-09 verification](pr-09-build-readiness.md): clean branch `680a20a` passed 73 tests, the audit baseline gate, Docker build, and [GitHub Actions run 52534479257](https://github.com/xrando/RiftPal/actions/runs/52534479257). |
| PR-10 | ✅ Done | Prepare shared deployment and recovery. | [PR-10 rollout](pr-10-shared-index.md): go-approved 488-chunk candidate promoted on Compose; two replicas, backup, restore drill, and cited smoke answer verified. |
| PR-11 | 🟡 Pending | Add operations and security controls. | [PR-11 progress](pr-11-operations-security.md): local token limits, rotation, outage response, cost metrics, alert log, and reviewed smoke feedback pass; public controls remain. |
| PR-12 | 🟡 Pending | Build a manual-query desktop overlay MVP. | [PR-12 smoke](pr-12-overlay.md): hosted answer flow and Wayland controls pass; an active RiftAtlas practice check remains. |
| PR-13 | 🟡 Pending | Explore opt-in board-state and action analysis. | [PR-13 status](pr-13-board-state.md): scoring harness and draft public screenshots exist; human labels and measured results remain. |

## P0 — Make the corpus correct and publishable

| ID | Implementation direction |
| --- | --- |
| PR-01 | Count actual or conservatively estimated tokens in a rolling one-minute window **and** requests per minute; honor 429 retry guidance with jitter. Share the budget with query embeddings or isolate workloads. |
| PR-02 | Hash downloaded bytes and normalized chunk text; store source URL, fetched time, document hash, parser version, and embedding model. Make chunk IDs content/version aware; update changed chunks and delete removed chunks. Avoid Chroma's private `_collection` API. |
| PR-03 | Add deterministic tests for heading detection, cross-references, page metadata, tables, empty extraction, and unusually long chunks. Record extraction counts per source. |
| PR-04 | Build a separate versioned collection, validate source counts and metadata, run smoke retrieval, then switch the active version atomically. Keep the previous version for rollback. |

**Why first:** a correct model cannot compensate for an incomplete or stale corpus. The current code's URL-only download check and ID-only index skip make this the highest-risk layer.

## P1 — Establish answer quality

- **PR-05:** Implement the [evaluation plan](evaluation-plan.md) and a release gate. Separate retrieval recall from generation correctness and citation support. Keep a frozen baseline before tuning.
- **PR-06:** Add a token budget and source-aware selection so a long rule cannot crowd out other evidence. Compare rule-level and hierarchical chunks; test exact rule-number lookup, hybrid search, and reranking one change at a time.
- **PR-07:** Require citations to reference retrieved chunk IDs. Check each answer claim against cited excerpts; use a deterministic ID check plus human review or a calibrated judge for semantic support. Abstain when evidence is inadequate.
- **PR-08:** Test follow-up questions before introducing conversation memory. Resolve references using bounded prior turns, and keep cited evidence tied to the current answer.

**Gate:** no regression in the frozen set; meet explicit thresholds for retrieval, groundedness, abstention, and citation accuracy before promotion. Thresholds should be chosen from a measured baseline, not guessed in advance.

## P2 — Operate a service

- **PR-09:** Pin and lock dependencies; add unit tests, CI, formatting, dependency scanning, and a repeatable build image. Verify model availability before releases because `gemini-flash-lite-latest` is an alias.
- **PR-10:** Move beyond a process-local Chroma path when serving multiple replicas. Use a server-backed store or managed alternative with backups, restore drills, and versioned collection rollout. Chroma documents [client-server mode](https://docs.trychroma.com/docs/run-chroma/client-server).
- **PR-11:** Add health/readiness checks, structured traces, latency/cost and 429/5xx metrics, per-user limits, input bounds, timeouts, secret rotation, source-refresh monitoring, and an outage runbook. Treat retrieved documents as untrusted and test document-borne prompt injections using [OWASP guidance](https://genai.owasp.org/llm2026/llm012026-prompt-injection/).

## P3 — Build the desktop practice companion

- **PR-12:** Start with a desktop overlay that can remain visible above RiftAtlas during practice. Let the user type a rules question and receive a concise, cited answer from the existing RAG assistant. Include clear show/hide and close controls, and keep the first version independent of game capture, input automation, or automatic opponent-action detection. Choose the desktop framework and integration approach after checking RiftAtlas compatibility and applicable site/game policies.
- **PR-13:** As a separate future phase, evaluate opt-in board-state understanding and action legality assistance. Begin with a human-labeled set of screenshots and scenarios; measure state-reading accuracy, ruling correctness, citation support, and abstention on ambiguous or obscured states before considering live capture. The assistant should explain a potential issue with rule evidence, not play or modify the game.

## Decision records to write as work proceeds

For each major change, record the problem, alternatives, measured quality/latency/cost, decision, and rollback plan. In particular, compare local versus server-backed Chroma, rule-level versus hierarchical chunks, and dense versus hybrid retrieval on the same evaluation set.

## References

- [Voyage rate-limit guidance](https://docs.voyageai.com/docs/rate-limits) covers token and request limits, pacing, and backoff. The account's actual limit should be read from its dashboard rather than assumed from a generic tier.
- [LangSmith evaluation concepts](https://docs.langchain.com/langsmith/evaluation-types) distinguish offline regression tests from online monitoring.
- [Chroma client-server mode](https://docs.trychroma.com/docs/run-chroma/client-server) describes separating the database process from the client.
- [OWASP LLM01:2026](https://genai.owasp.org/llm2026/llm012026-prompt-injection/) covers indirect injection through retrieved documents.
