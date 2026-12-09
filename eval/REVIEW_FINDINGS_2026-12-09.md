# AI review of December 9 evaluation sheets

These are preliminary Codex judgments, not the human review required for EV-01 through EV-05. The original sheets remain blank. The filled copies are under the ignored `eval/runs/` directory:

- `20261209T132543900344Z-0cec9f43.ai-review.yaml` — 20 answer reviews and retrieved-result labels.
- `20261209T133248610625Z-8f8821f6.ai-relevance.yaml` — 100 retrieval-only result labels.

The provisional answer rubric marks 17/20 correct, 17/20 grounded, 17/20 citation-supported, and 20/20 with appropriate abstention behavior. It marks 46/100 retrieved results irrelevant. These figures are **not** approved thresholds or human metrics.

## Cases to inspect first

| Case | Finding | Source check |
| --- | --- | --- |
| `combat-sequence` | Substantive answer is supported, but it cites Rule **317.7.a/f** for text that is actually **316.7.a/f**. | Core Rules 316.7 on PDF page 39; Core Rules 466–467 for combat steps. |
| `sideboard` | The unqualified “Yes” omits that the competition must allow sideboards. | Tournament Rules 403.1, 403.4, and 406.1.a, PDF pages 8–9. |
| `deck-checks` | The 10% check rate is stated without the high-OPL and “when checks are performed” conditions. | Tournament Rules 411.1–411.2, PDF page 12. |
| `exhausted-attack` | The refusal avoids a guess from retrieved text, but falsely says there are no rules about attacking. The question also combines two situations: an exhausted unit paying the Standard Move cost and a unit already at a battlefield gaining Attacker status. The reference abstention label needs adjudication. | Core Rules 144.2, 415.4, and 466.2.c.3. |
| `golden-rule` | Both core and tournament documents contain a Golden Rule, while the draft reference expects only the core rule. The answer includes both. The former citation regex also mistook the heading “Golden Rule 002” for a citation; the current scorer checks parenthesized citations. | Core Rules 001–002 and Tournament Rules 000–001, both PDF page 1. |
| `rune-pool` | The answer addresses the Energy question, but the reference also requires Power and pool-emptying details. Rule 167 is therefore an overbroad expected evidence label for this question. | Core Rules 163–168. |
| `showdown-start` | Rule 344 supports the requested start condition. The reference additionally requires who gains Focus under Rule 345. | Core Rules 344–345. |
| `banned-cards` | The answer uses Tournament Rule 601 and the Rules Hub's constructed banned list. Expected Rule 602 concerns limited format and appears unnecessary for the answer. | Tournament Rules 601–602; Rules Hub chunk `rules_hub-482`. |

The other answers match their cited excerpts under this rubric. A search of the parsed corpus found no occurrences of “phasing” or “planeswalker,” supporting those two refusals. The relevance labels treat a result as relevant when its text can help answer the specific question; merely sharing a word or giving general game background is insufficient. In the two no-answer cases all ten retrieved results were marked irrelevant.

Before approving the dataset, compare the flagged reference answers and evidence IDs with the source PDFs. Keep the original run JSON immutable; any label changes require a new dataset hash and a new clean-checkout baseline run.
