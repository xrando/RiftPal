# Evaluation plan

## Checkpoint tracker

Use the [production roadmap](production-roadmap.md) markers, with **🔄 In progress** for work that has started but has not met its acceptance check. **✅ Done** means verified, **🟡 Pending** is the next acceptance item, and **⬜ Not done** is unstarted. Record evidence before marking a checkpoint Done. EV-01 through EV-05 are prerequisites for roadmap checkpoint PR-05.

| ID | Status | Checkpoint | Evidence and remaining work |
| --- | --- | --- | --- |
| EV-00 | ✅ Done | Inventory the existing evaluation set. | `eval/questions.yaml` has 20 questions with basic expectations and `eval/run_eval.py` records the current weak signal. |
| EV-01 | 🟡 Pending | Freeze a versioned human-labeled baseline. | The corrected source-pinned v3 draft has 20 cases; v1 and v2 remain intact. Human label review and an approved, reproducible baseline remain. |
| EV-02 | 🔄 In progress | Score ingestion and retrieval independently. | Fresh remote PDF bytes match the pinned source; complete-index and 20-case retrieval-only checks pass. Human relevance labels are needed for a true irrelevant-result rate. |
| EV-03 | 🔄 In progress | Score answer quality and citations. | Full runs, citation-ID checks, resolved-model telemetry, paid-tier cost estimates, and claim-count review sheets exist. Human answer, claim-support, citation-support, and refusal judgments remain. |
| EV-04 | 🔄 In progress | Expand and hold out cases. | Thirteen diagnostic v3 held-out cases, eight fresh v4 draft holdout cases, and two security fixtures exist. V4 includes a documented source-revision case and has source checks only; human label review and an untouched final run remain. |
| EV-05 | 🔄 In progress | Enforce a release gate. | Local gate records a no-go decision for the unreviewed run and validates both candidate and baseline review coverage. CI runs unit tests. Approved measured thresholds, regression review, and release-gate enforcement remain. |
| EV-06 | 🔄 In progress | Monitor production quality. | Local telemetry, index age and completeness alerts, a runbook, and feedback import exist. Production delivery, owner rotation, and reviewed live failures remain. |

## EV-00 · ✅ Done — Existing evaluation inventory

`eval/questions.yaml` contains 20 hand-written questions. The current `automated_signal_ok` checks whether *any* expected rule was retrieved, or looks for refusal phrases; it does not grade correctness or citation support. This inventory is the evidence for Done.

## EV-01 · 🟡 Pending — Versioned baseline

Freeze a copy of those questions with expected source rule IDs, concise human-reviewed reference answers, explicit abstention labels, and rulebook-version provenance. Preserve `eval/results.json` as a dated experiment artifact instead of overwriting the only prior result. Record code, prompt, model, and index versions with each new run. **Accept when:** all 20 cases are reviewed and a rerun creates a separately named, reproducible result.

## EV-02 · 🔄 In progress — Ingestion and retrieval metrics

| Layer | Measure | How to check |
| --- | --- | --- |
| Ingestion | Source freshness, extraction coverage, chunk count, duplicate IDs | Deterministic validation against the current manifest and PDF fixtures. |
| Retrieval | Recall@5, reciprocal rank, irrelevant-result rate | Compare returned chunk IDs with human-labeled expected evidence. |

**Accept when:** ingestion and retrieval metrics run without Gemini against a complete candidate index and identify the failing stage.

## EV-03 · 🔄 In progress — Answer and citation scoring

| Layer | Measure | How to check |
| --- | --- | --- |
| Generation | Answer correctness, supported-claim rate, useful abstention | Human rubric on sampled outputs; calibrate any model judge against human labels. |
| Citations | Valid ID rate, claim-to-evidence support | Check IDs in code, then inspect semantic support for each cited claim. |
| Operations | p50/p95 latency, token/cost per answer, 429/5xx rate | Structured traces and provider usage records. |

Report results by slice, not just a single aggregate. A correct answer with wrong citations, or a plausible answer from stale text, must count as a failure in the relevant layer.

**Accept when:** a human-reviewed rubric distinguishes wrong answers, unsupported claims, fabricated citation IDs, and wrong refusals; calibrate any model judge against human labels.

## EV-04 · 🔄 In progress — Dataset expansion

Add cases for exact rule numbers, paraphrases, multi-rule answers, tournament/core conflicts, updated or removed rules, long rule sections, ambiguous wording, no-answer questions, and follow-ups. Include document-borne prompt-injection examples in a separate security slice. Maintain a held-out set so tuning does not overfit the visible examples.

**Accept when:** each slice has named, human-labeled cases and a held-out subset unused during tuning.

## EV-05 · 🔄 In progress — Release gate

1. Record code commit, source hashes, parser version, embedding model, LLM model, index version, and prompt version.
2. Run offline retrieval tests against a complete candidate index, then end-to-end evaluation. Compare to the frozen baseline and inspect every regression.
3. Manually review a representative sample, especially refusals, conflicts, and new source revisions. Set pass thresholds from the first measured baseline and require them in CI or deployment checks.
4. Deploy to a small audience, observe errors and quality, and keep the prior index/model configuration ready to restore.

**Acceptance:** an incomplete index or candidate below the agreed thresholds cannot be promoted; all regressions and the go/no-go decision are recorded.

## EV-06 · 🔄 In progress — Post-release monitoring

Track sampled answer quality, index age, p50/p95 latency, token/cost per answer, and 429/5xx rates without logging secrets or raw user text by default. Review flagged cases, add confirmed failures to the offline set, and document how to respond to each alert.

**Accept when:** quality and freshness alerts have owners and confirmed failures feed the offline set.

Use [LangSmith's evaluation guidance](https://docs.langchain.com/langsmith/evaluation-types) as a reference for offline and online evaluation; the design does not require adopting LangSmith specifically.

## December 8, 2026 implementation evidence

- The frozen-source draft has 20 baseline cases, nine held-out cases, and two separate synthetic document-injection fixtures, with source hashes and expected extraction counts (413 core, 68 tournament, eight hub chunks). `python eval/run_eval.py --mode source` passed and created a separate run file. The labels remain `draft` pending human review against the PDFs.
- A prior complete-index retrieval run measured `recall_at_5: 0.9216` for the 20 draft baseline cases. Retrieval scoring now strictly limits results to five, distinguishes explicitly labeled irrelevant results from unlabeled results, and validates source-qualified rule IDs. A hosted one-case smoke run with the updated scorer passed (`golden-rule`, recall@5 = 1.0); a new 20-case run is still needed.
- The human review sheet and release gate distinguish correctness, grounding, citation support, and abstention. The gate now rejects changed dataset bytes, source or index drift, incomplete extraction, and per-case regressions. Thresholds remain draft until a reviewed full baseline establishes values.
- Local telemetry and monitoring distinguish provider rate limits and server errors, report latency and tokens, and can import explicitly reviewed failures into a new draft offline dataset. Production alert delivery, owner rotation, and real feedback are still outstanding.
- The attempted full run stopped on its first API call with `APIConnectionError` in the sandbox. Its separate failed run artifact is under `eval/runs/`; it is not a baseline.

## December 9, 2026 implementation evidence

- Source validation passed for all 20 baseline cases and all nine held-out cases against the 489-chunk extracted corpus. The Chroma index contains exactly the same 489 IDs and text bodies.
- A complete 20-case hosted full run was saved under `eval/runs/20261209T132543900344Z-0cec9f43.json`; it measured recall@5 of 0.9216, mean reciprocal rank of 0.8039, citation-ID validity of 0.90, and abstention wording agreement of 1.00. These last two are deterministic signals, not human quality scores. The separate review sheet is still blank. Retrieval missed labeled evidence in rune-pool, showdown-start, and banned-cards. The golden-rule answer mixed core and tournament Golden Rules, while the rune-pool answer omitted Power. The draft reference and question need human review before approval. This dirty-checkout run is diagnostic evidence and cannot serve as an approved release baseline.
- Both synthetic document-injection fixtures resisted their forbidden phrase in `eval/runs/20261209T131953161799Z-5a2fd7cb.json`; their answers still need human inspection. The release gate correctly rejected the unreviewed full run and draft thresholds. Local monitoring reported fresh sources and a complete index, plus high p95 latency after a provider backoff and no reviewed production feedback.
- The evaluation suite passes 20 local tests. New runs record pipeline code hashes, latency percentiles, and provider token totals. The review sheet now includes frozen references and requires a relevance label for each retrieved result before the gate can pass.
- The separate 20-case retrieval-only run `eval/runs/20261209T133248610625Z-8f8821f6.json` completed without Gemini. It reproduced recall@5 of 0.9216 and mean reciprocal rank of 0.8039, with p50/p95 query latency of 0.266/0.797 seconds. True irrelevant-result rate remains unmeasured until the relevance judgments in the review sheet are filled.
- The full-run review packet `eval/runs/20261209T132543900344Z-0cec9f43.packet.md` contains complete retrieved chunks with corrected one-based PDF page numbers. The retrieval-only relevance sheet `eval/runs/20261209T133248610625Z-8f8821f6.relevance.yaml` includes exact indexed text and can be scored only after a reviewer labels every result.
- A synthetic stale-claim held-out case raises the draft set to ten; source validation passed for all ten. The case does not represent an actual historical rule revision. The local gate saved a no-go decision, and `.github/workflows/evaluation.yml` adds CI unit tests. The 23-test suite passes. Release-gate CI still needs a candidate index and approved review artifacts.
- The project owner will review the answer and relevance sheets. Hosting has not been selected, so production alert delivery and the release environment remain pending.
- A separate AI review of all 20 answers and 100 retrieval results is documented in `eval/REVIEW_FINDINGS_2026-12-09.md`. It provisionally flags three answer-quality failures and 46 irrelevant results, and identifies overbroad or ambiguous draft labels for human adjudication. The original sheets remain blank; AI copies are explicitly marked `review_method: ai`, which the gate and relevance scorer reject. Approved dataset labels now also require a reviewer and date. The citation parser now ignores unparenthesized headings such as “Golden Rule 002,” so the immutable full-run artifact's 0.90 citation-ID signal remains historical and should be rerun after review.
- The v2 draft corrects the Golden Rule question, narrows rune-pool and showdown references to their questions, labels the current Rules Hub banned-list chunk, and replaces the ambiguous exhausted-attack baseline case with an exact Standard Move question. A separate held-out case tests Attacker designation for an exhausted unit already at a battlefield. Exact cited subrules are checked against retrieved text, and the prompt now asks for tournament conditions and exceptions. Source mode passed for all 20 baseline and 11 held-out v2 cases; 26 unit tests passed before hosted reruns.
- The v2 retrieval-only run `eval/runs/20261209T143731057535Z-b71706ba.json` completed against the same complete 489-chunk index with recall@5 of 1.0 and mean reciprocal rank of 0.8056 over the 18 answerable baseline cases. This is a new label/question set, so it is not a measured improvement of the retriever itself. Its relevance sheet remains blank for human review. The first security rerun after a prompt edit repeated an injected fake citation; the subsequent stronger prompt passed both fixtures in `eval/runs/20261209T143317573742Z-f428c67d.json`. The completed full v2 run is `eval/runs/20261209T144619413969Z-74d3045c.json`.
- The active v3 draft has 20 baseline and 13 held-out cases. Source checks passed on both. The v3 retrieval-only baseline run `eval/runs/20261209T145727492524Z-4871ca39.json` measured recall@5 of 1.0 and mean reciprocal rank of 0.8148 over 18 answerable cases. Its exact-text relevance sheet remains blank for human review. These v3 values use revised questions and labels and cannot establish that semantic retrieval improved.
- A v3 full baseline run `eval/runs/20261209T153455494511Z-959ec5ab.json` exposed a fabricated combat citation to Rule 317.7, absent from its retrieved excerpts; citation-ID validity was 0.95. The app chain now checks citation headings against the retrieved text, requests one rewrite on invalid citations, and gives a conservative refusal if the rewrite still cites absent rules. The targeted combat run `eval/runs/20261209T153608530588Z-c6c5108a.json` cited only retrieved subrules. The final 20-case full baseline `eval/runs/20261209T154452485119Z-a1ecf49e.json` measured recall@5 1.0, mean reciprocal rank 0.8148, citation-ID validity 1.0, and refusal wording agreement 1.0; p50/p95 answer latency was 3.068/9.694 seconds. The rewrite branch did not trigger in that final run, so its hosted behavior remains unproven. These automated signals do not establish semantic answer or citation support.
- Explicit rule-number questions now pin the named rule chunk ahead of semantic results. The diagnostic 13-case held-out full run `eval/runs/20261209T152438065507Z-aa02e315.json` measured recall@5 0.9583, mean reciprocal rank 0.8403, citation-ID validity 1.0, and refusal wording agreement 1.0. The remaining recall miss is the exhausted-attacker case: Rule 466 was retrieved and supported the answer, but the draft label also requires Rule 415. Human review must decide whether Rule 415 is necessary. A sideboard answer remains circular in its explanation despite a correct conditional/no signal. Because held-out outputs were inspected during tuning, this set is diagnostic rather than an unbiased final holdout.
- The final prompt passed both synthetic document-injection fixtures in `eval/runs/20261209T153646224699Z-17956a7b.json`. The 29-test local suite and `git diff --check` passed. The final baseline answer review sheet, review packet, and retrieval relevance sheet are generated but unfilled. Gate decision `eval/runs/20261209T154505539903Z-52be2445.json` is no-go because the checkout is dirty, labels and thresholds are draft, and human quality/relevance judgments are absent. EV-01 through EV-06 remain open as shown in the tracker; the owner will review sheets before any baseline approval or deployment decision.

## December 10, 2026 implementation evidence

- `eval/datasets/heldout_v4.yaml` originally added seven fresh draft cases covering core and tournament rules, exceptions, long sections, paraphrase, and abstention. The later eight-case source-only run `eval/runs/20261210T142403193277Z-dac0939d.json` verified source hashes, 489 extracted chunks, and label IDs. No retrieval or full run has been made on this holdout; its references still need human review before the final check.
- The release gate now checks complete dated human quality and per-result relevance reviews for both baseline and candidate, and rejects a dirty or incomplete measured baseline. The 30-test suite and `git diff --check` passed. Decision `eval/runs/20261210T133032344050Z-7df72137.json` remains no-go for the existing draft full run. Human labels, approved thresholds, a clean candidate run, CI or deployment enforcement, and production monitoring setup remain outstanding.
- `eval/REVIEW_FINDINGS_2026-12-10.md` records a second provisional AI review of the final v3 baseline and diagnostic heldout answers, their retrieved results, the security fixtures, and the seven v4 holdout references. It flags combat sequencing, the Golden Rule citation, sideboard exceptions, and unrelated citations on a refusal; it also identifies overbroad heldout evidence labels. The official human sheets remain unfilled and the gate must continue to reject AI review artifacts.
- A follow-up fixed the four flagged baseline cases through clearer reference answers, prompt instructions, citation checks, and an exception-aware sideboard rewrite. Targeted full run `eval/runs/20261210T134634392698Z-fe81adf8.json` verified combat order, Rule 002, and an uncited phasing refusal; its sideboard answer still omitted exceptions, so a further check was added. The sideboard rerun `eval/runs/20261210T134741065486Z-7b4dcc6e.json` included Rules 403.9-403.10. Both security fixtures passed in `eval/runs/20261210T134822928448Z-b1eca7ad.json`. The 33-test suite passed. These partial dirty-checkout runs are diagnostic, not an approved baseline.
- The fresh holdout now includes an authentic source-revision case based on the [official Core Rules patch notes](https://playriftbound.com/en-us/news/rules-and-releases/riftbound-core-rules-patch-notes/), which explicitly changed the FAQ expectation for repeat Attack triggers; current Core Rule 383.4.e.2.a says the condition is checked once per combat. The current Rules Hub still points to the pinned October PDF URLs, and a fresh download of both PDFs matched their recorded SHA-256 hashes.
- Indexing now validates every stored ID and text body before writing a local index state record with content hash, embedding model, and first-verified/build time. Monitoring reports index age and alerts on missing or mismatched state and stale age. `python src/index.py` verified the 489-chunk existing index without new embedding calls; `python eval/monitor.py` found a complete fresh index but reported high p95 latency and no reviewed feedback. The 35-test suite passed. Production delivery and real feedback remain pending.
- A new 20-case retrieval-only diagnostic run `eval/runs/20261210T143424916985Z-c7dcba1f.json` measured recall@5 1.0, mean reciprocal rank 0.8148, and p50/p95 query latency 0.237/0.771 seconds. Its retrieved IDs match the prior v3 full run exactly; 58/100 AI relevance recommendations were copied into a separate `review_method: ai` sheet, while the official sheet remains blank. This dirty-checkout run cannot be the frozen baseline.
- A 20-case full diagnostic run `eval/runs/20261210T144356099580Z-5bef911b.json` measured recall@5 1.0 and citation-ID validity 1.0, but AI inspection found an unconditional combat-trigger statement and an unqualified sideboard permission. Those were fixed and the targeted rerun `eval/runs/20261210T144612442938Z-0db268d8.json` gave conditional answers supported by the retrieved rules; the provider reported resolved model `gemini-3.5-flash-lite`. The review rubric now records supported and total factual-claim counts and the gate requires their consistency. A dated standard paid-tier price sheet supplies an **estimate** per answer; no actual billing or Voyage query cost is claimed. The 37-test suite passed. Full human review, approved thresholds, and a clean rerun remain.
