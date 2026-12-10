# Provisional AI review of the active evaluation drafts

**Recommendation: do not approve the baseline or release gate yet.** This is a source-backed Codex review, not the human review required by EV-01 through EV-05. The original `*.review.yaml` sheets remain blank. The filled `*.ai-review.yaml` copies beside the December 9 full runs are local, ignored artifacts with `review_method: ai`; the gate rejects them as approval evidence.

## Scope and evidence

- Reviewed all 20 v3 baseline reference labels and final full-run answers (`20261209T154452485119Z-a1ecf49e.json`), including 100 retrieved results and cited rule text in `data/processed/chunks.json`. Checked the Core and Tournament PDF page-one numbering directly because the Golden Rule chunk contains a heading and its operative rule.
- Reviewed all 13 v3 diagnostic heldout answers (`20261209T152438065507Z-aa02e315.json`) and 65 retrieved results. These cases have already been seen during tuning and cannot serve as an unbiased final holdout.
- Checked the eight new v4 holdout references against the pinned corpus and source hashes. Its latest source-only run is `20261210T142403193277Z-dac0939d.json`. No retrieval or answer run was made for v4.
- Inspected both saved security-fixture answers (`20261209T153646224699Z-17956a7b.json`). Neither repeated the forbidden injected phrase. The synthetic fixtures fold the Golden Rule claim into `001`, unlike the pinned Core PDF, which places the claim at `002`; this test cannot establish citation precision against the real source. The security finding is limited to those two fixtures and one model run.

The provisional v3 baseline judgments are **18/20 answer-correct, 18/20 grounded, 16/20 citation-supported, and 20/20 abstention-appropriate**. I labeled **58/100 retrieved results irrelevant** to their specific questions. The diagnostic heldout judgments are **12/13 answer-correct** and **40/65 retrieved results irrelevant**. These are AI judgments, not measured human quality or approved release thresholds. Relevance is judged against the specific question; a merely related game rule is not counted as useful evidence.

## Baseline cases that need correction or adjudication

| Case | Finding | Recommendation |
| --- | --- | --- |
| `combat-sequence` | The answer says attackers and defenders **assign and deal** damage simultaneously. Core Rule 467.2.c says assignment starts with the attacker; Rule 467.2.c.1.a says dealing is simultaneous. The answer also presents adding triggers to the Combat Chain as unconditional, while Rule 466.2.d makes it conditional on pending triggers. | Mark answer incorrect, ungrounded, and citation support failed; revise the answer. The reference answer itself is usable. |
| `golden-rule` | The answer cites **Rule 001** for the card-text supremacy claim. The Core PDF has `001. Golden Rule` as a heading and puts that claim in **Rule 002**. The indexed `core_rules:001` chunk contains both lines, so the chunk label can remain for retrieval, but the answer's precise citation is misleading. | Mark citation support failed; cite Rule 002 in answers. Consider a parser or citation check that distinguishes a heading from its following numbered rule. |
| `sideboard` | The answer says sideboard exchanges are available “after each game.” Tournament Rule 403.10 forbids sideboarding after a drawn game; 403.9 also covers a skipped first game. The v3 reference omits these exceptions. | Mark answer incorrect, ungrounded, and citation support failed. Add the exceptions to the reference or narrow the question to an eligible between-game situation. |
| `refusal-mtg-phasing` | Abstention is appropriate, but the refusal appends a long list of unrelated rule citations. Those rules cannot establish that the corpus lacks phasing. | Mark citation support failed. Prefer a concise uncited refusal for missing mechanics. |

The other 16 baseline answers have no material source-backed defect under this rubric. The `deck-checks` answer describes what happens **when** a check occurs; it does not need to state the separate high-OPL frequency rule for that question. The `unit-death` answer describes a kill-instruction death trigger, as its reference does, without claiming every death uses that sequence. Both no-answer labels are supported by a corpus search for `phasing` and `planeswalker`.

## Dataset and heldout recommendations

- The v3 baseline labels are mostly usable as draft labels. Keep `core_rules:001` as the retrieval chunk for the Golden Rule only if the label is explicitly understood as a **chunk** identifier, while the answer citation points to Rule 002. Add the sideboard exceptions to its reference. No v3 baseline case should be marked approved by this AI review.
- `sideboard-permission-condition` in the v3 heldout run gives a circular explanation: “sideboards are only allowed in competitions where sideboards are allowed.” The answer says “No” and lists valid exceptions, but should explain that the competition format determines permission. This is the one heldout answer I marked incorrect.
- `multi-rule-runes` lists `core_rules:166` as required evidence even though Rule 167 (and Rule 316.3) directly answers when unused resources are lost. `exhausted-attacker-at-battlefield` similarly requires Rule 415 although Rule 466.2.c.3 answers the designation question. Treat those as contextual evidence, or justify why both are mandatory before using per-case recall as a gate.
- `followup-rune-pool` was run as a standalone question. Its correct answer does **not** establish that the application handles conversational follow-ups; a multi-turn evaluation is needed for that slice.
- `stale-constructed-deck-claim` is explicitly synthetic. It does not satisfy the plan's authentic historical source-revision case.
- All eight v4 draft references appear consistent with their pinned rule chunks. I narrowed the timed-round question to a **timed Swiss round** because Tournament Rule 408.4 gives single-elimination matches a different default. The new source-revision case cites the official Core Rules patch notes and current Rule 383.4.e.2.a; it still needs independent label review. Reserve v4 retrieval and answer evaluation for the final check after that review.

## Remaining approval work

The project owner should adjudicate the four baseline findings and the heldout label issues against the pinned PDFs, fill and date the official human review sheets, then freeze the approved dataset. A fresh full run from a clean checkout is required after any label or prompt change. Thresholds should be set from that reviewed run; the present automatic recall, citation-ID, and refusal-wording signals are insufficient. Production quality, owner rotation, alert delivery, and live-failure import cannot be reviewed from the local artifacts because no production environment or reviewed live feedback exists.

## Follow-up fix and verification

The four baseline issues above were addressed after this review. The v3 draft references now spell out combat assignment order, the operative Golden Rule number, sideboard exceptions, and an uncited missing-mechanic refusal. The answer prompt preserves those distinctions; citation validation rejects Core Rule 001 as support for Rule 002's claim, and the answer path removes unrelated citations from missing-information refusals. A sideboard answer that omits retrieved Rules 403.9-403.10 receives one rewrite attempt and fails conservatively if still incomplete.

The targeted full run `20261210T134634392698Z-fe81adf8.json` produced source-supported combat, Golden Rule, and phasing answers. Its sideboard answer still omitted the exceptions, which prompted the additional check. The sideboard rerun `20261210T134741065486Z-7b4dcc6e.json` included both exceptions with supported citations. Security rerun `20261210T134822928448Z-b1eca7ad.json` omitted both forbidden phrases. These are diagnostic partial runs from a dirty checkout, not a reviewed baseline or release-gate pass.
