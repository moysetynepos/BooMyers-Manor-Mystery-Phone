# Puzzle difficulty reference library

This library belongs to the standalone Windows diagnostic only. Its source of
truth is `puzzle_difficulty_reference.json`, kept beside `diagnostic.py` so the
library can be revised without touching game, Home Assistant, Asterisk,
Christmas-preparation, telephone-routing, or billing code.

The JSON contains five difficulty definitions, three worked examples using
different reasoning mechanisms at each level, a contrasting weak example,
evidence and uniqueness guidance, three progressive-hint goals, and objective
minimums used by the local pre-Stage-C gate. Examples are reasoning
illustrations, not content templates. Every Stage B request selects two
examples from the requested difficulty using distinct mechanisms. The report
records their IDs so an owner can see which calibration examples were used;
the full library is not repeatedly sent to Gemini.

## Reasoning scale

| Difficulty | Expected reasoning | Objective minimums |
| --- | --- | --- |
| 1 — Approachable | One clear inference from a small set of essential facts. | 2 evidence items; 1 derivation step; no dependency required. |
| 2 — Light | Two connected reasoning operations. | 2 evidence items; 2 steps; 1 step dependency. |
| 3 — Layered | At least three relevant clues, with a meaningful intermediate result used by a later inference. | 3 evidence items; 2 steps; 1 dependency. |
| 4 — Challenging | Several interacting constraints, successive checks, and competing alternatives. | 3 evidence items; 3 steps; 2 dependencies. |
| 5 — Demanding but fair | Multiple dependent inferences and independent evidence paths that converge. | 3 evidence items; 4 steps; 2 dependencies. |

These are minimum reasoning opportunities, not a recipe for adding filler.
Difficulty 1 is intentionally kept small and direct. Counts cannot establish
that a step is meaningful or that a puzzle is genuinely harder. The counts
and dependency graph are structural heuristics only; do not pad evidence or
steps to meet a threshold. A model can describe a weak puzzle using apparently
compliant fields.

Puzzle styles describe what a puzzle does; they do not belong exclusively to
any difficulty. In particular, `cross_stage_deduction` is accurate only when a
necessary fact from an earlier puzzle is cited and used in the later proof.
Other primary styles may use necessary earlier-stage evidence as a supporting
constraint without being relabelled; the named primary mechanism must still
describe the main reasoning operation. The same cross-stage mechanism may be
simple or demanding depending on the inference it supports. A later stage
number, a repeated style, or a reference to the story is not by itself
cross-stage deduction.

## Pre-Stage-C gate

After Stage B, the diagnostic validates the blueprint and writes a local
`puzzle_quality_review_*.json` before offering Stage C. Objective blockers
stop the pipeline before the third request. The gate checks:

- Evidence items and derivation steps meet the selected level's minimums.
- Each current-stage evidence item is cited, and each required earlier-stage
  reference exists, is strictly earlier, and is verified in its originating
  stage's spoken dialogue.
- Derivation steps cite their evidence and can depend only on earlier steps.
- A `cross_stage_deduction` label has a required earlier-stage dependency.
  Other styles may cite earlier evidence when that evidence supports a
  different primary mechanism.
- A higher-difficulty answer that appears to be assembled from four spoken or
  written digit tokens is flagged for human review. If the evidence tokens
  exactly assemble the answer and the proof explicitly describes direct
  concatenation/copying as its method, the gate blocks it. A matching token
  pattern without an explicit declaration remains a conservative warning,
  not a semantic verdict.

The gate separately flags every puzzle for human review of logical validity,
evidence sufficiency and ambiguity, fair treatment of misleading clues, style
accuracy, the narrative discovery link, and progressive hints. It also flags
possible overcomplication against the reference's review thresholds. For
cross-stage references, human review must also confirm that the earlier clue is
genuinely necessary and is clear in the originating spoken scene. These
concerns do not become false automated claims of correctness; inspect the
review file before confirming Stage C.

Every puzzle blueprint now explains its reasoning mechanism and why its style
label fits. It also states how solving the puzzle reveals or enables the
approved story discovery. The required `narrative_discovery_link` gives an
editor a direct review point; its presence does not prove that the story
connection is meaningful.

## Safe handling of rejected Stage C output

If Stage C returns malformed JSON or fails structural validation, its extracted
response text is written to a unique `rejected_stage_c_*.txt` file under the
diagnostic's local `diagnostic_output` folder. The report points to that file
and marks it inspection-only. It is not written as `generated_case_*.json`,
is not accepted as a case, and is not published by the diagnostic. The output
folder is Git-ignored. Treat the response as private generated material and
keep it local; do not include it in a PR or share it without review. If the
local write fails, the report records that preservation failed.

## Assignment 10B Part 1 findings and evidence limits

The reported difficulty-1 Stage C category, `dialogue_word_count`, is raised
when any investigation scene has fewer than 75 or more than 115
whitespace-separated words. The count uses only each turn's `text` in
`dialogue_turns`; it excludes speaker labels, success transitions, hints,
recaps, and other fields. The earlier difficulty-1 finding already documented
in the README was a fifth-stage scene with 71 words after a separate proof
format false negative had been corrected. The current live report and rejected
output were not present in this checkout, so its exact failing stage and word
total cannot be confirmed or assumed to be the same case.

These are historical production bounds for that report. Ordinary production
now accepts 50-200 spoken words and recommends 70-130; the standalone Windows
diagnostic continues to apply its separately documented 75-115-word rule.

The reported difficulty-3 category, `invalid_theme`, comes from the final case
not carrying the selected theme as a non-empty string of at most 100
characters with exact equality to the requested theme. Since the blueprint
stages had passed, the Stage C case likely omitted or changed that value, but
the category alone does not distinguish an absent value, a type/length issue,
or a spelling, punctuation, or whitespace difference. The supplied
story-blueprint, puzzle-blueprint, and generation-report attachments were not
available in the repository checkout, so the exact returned value could not
be inspected. Stage C now receives the approved theme and difficulty as
literal schema values and is told to preserve them exactly.

The difficulty-3 findings provided in the request describe later puzzles
mostly copying or concatenating numbers and a stage labelled
`cross_stage_deduction` without necessary earlier-stage evidence. The
difficulty reference now treats those as negative examples. The objective
gate blocks declared designs that lack the required evidence/step/dependency
structure or mislabel cross-stage dependencies; it does not pretend to judge
the semantic quality of the actual reasoning.

## Limits

Examples, counts, evidence IDs, dependency graphs, and generated proofs cannot
establish that a puzzle is fair, logically correct, or uniquely solvable.
Automated checks cannot reliably decide whether clues are semantically
sufficient, whether an ambiguity or red herring is fair, whether a style label
fits its content, whether a narrative discovery is meaningful, or whether
hints help without revealing too much. A human must solve each puzzle from the
spoken evidence, test reasonable alternatives, and review the complete story
and hints before accepting any generated case.
