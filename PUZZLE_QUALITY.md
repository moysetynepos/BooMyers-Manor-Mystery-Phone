# Adult puzzle quality and validation

> **Current use:** These standards inform advance authorship, independent
> review, and technical validation of prepared adventures. Historical
> generation experiments in this document are not ordinary gameplay and do
> not authorize live puzzle generation. See
> [`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md).

This document records the Assignment 19 implementation against the agreed
requirements in [`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md). It covers
adult puzzle design and validation; it does not authorize live generation,
Christmas content creation, deployment, or telephone testing.

## Difficulty standards

All five levels are adult puzzles. The solving times below are creative targets,
not gameplay timers, acceptance thresholds, or guarantees.

| Level | Standard | Typical solving target |
| --- | --- | --- |
| 1 — Easy | Accessible observation, recognition, basic reasoning, or deduction. A short period of thought or simple notes may help. The complete Level 1 adventure is intended to last up to 30 minutes. | 30 seconds–2 minutes |
| 2 — Casual | Straightforward deduction, occasionally two connected operations or a small combination of facts. | 1–3 minutes |
| 3 — Moderate | Several facts, logical relationships, patterns, and more substantial deductions. | 2–5 minutes |
| 4 — Hard | Multi-step reasoning that combines earlier and current information through more complex relationships. | 3–8 minutes |
| 5 — Expert | Challenging interconnected reasoning, fair lateral thinking, and careful attention to multiple clues. | 5–12 minutes |

Difficulty must come from the reasoning, not larger numbers, longer
calculations, obscure trivia, or verbose wording. Arithmetic may support a
puzzle but must not dominate an adventure.

The old Level 1 prompt called puzzles “VERY EASY” and gave examples such as an
explicitly tied year or time, basic arithmetic, and a “super-obvious” keypad
word. The reviewer also received the intended answer and proof and had only a
generic difficulty check. Those choices could reward puzzles that were easy to
approve rather than entertaining to solve. The revised prompt requires a
meaningful adult inference at every level, and the answer-blind review assesses
whether the chosen level is too easy or otherwise inappropriate.

## Difficulty calibration and owner feedback

`mystery_phone/puzzle_calibration.py` keeps a separate synthetic bank of 18
positive references: at least three for each level. Each contains spoken
dialogue, a four-digit solution, complete reasoning, mechanism and
reasoning-pattern labels, level rationale, three progressive hints, and
recoverable earlier facts where needed. Twelve negative contrasts illustrate direct answer leakage,
over-explicit instructions, simplistic arithmetic, ambiguity, missing or
contradictory information, visual-only dependencies, undisclosed keypad
conventions, homophones, and superficial repetition.

Offline solvers exhaustively enumerate permutations, assignments, ordering
constraints, statement truth values, and digit-equation domains. Positive
references no longer use private candidate-filter labels or precomputed truth
rows. Every formal model currently returns exactly one declared answer, and the
test suite checks uniqueness, answer-free review selection, and the earlier-fact
recap invariant.

Assignment 19B audited all 18 references against their player-visible dialogue
and legitimately recoverable earlier facts. The editorial ledger records the
independently derived solution, the source dialogue fragments used, the
reasoning outline, and how the method is discoverable. Offline tests verify
that each cited fact occurs in visible dialogue/recap and that the audited
solution matches the exhaustive model. This checks traceability and catches
model-only assumptions, but it does not parse natural language or prove that
the dialogue semantically entails every formal constraint; that remains a
human editorial judgment. An authored model's uniqueness alone is not evidence
that a player can infer its constraints.

The bank now progresses through distinct reasoning work: Easy references use
physical-feature recognition, spoken-symbol transcription, and word
association/keypad conversion rather than repeatedly matching a candidate to a
register number. Casual examples include chronology, witness consistency,
route conditions, and two-condition cross-scene elimination. Moderate examples
include a numbered assignment, two interleaved sequences, recalled timeline
constraints, badge placement, and linked equations. Hard examples combine
coupled numerical relations, a branching timeline deduction, and dependent
truth claims. Expert references include a person/room/arrival-time grid,
five-person constrained ordering, and a linked checksum system.

The former Level 4 open-route reference was replaced because it duplicated the
Level 2 route-elimination structure. The former Expert badge-placement and
short linked-sequence examples were reclassified to Moderate; the former
two-condition cross-scene example was reclassified to Casual. The Level 1
candidate/register examples were replaced with different recognition and
transcription mechanisms. The new Expert grid and checksum references have
exhaustively unique formal-model solutions; no synthetic Expert example has
been human-playtested, and owner feedback about the Level 5 format is not
evidence that its actual difficulty has been verified.

Production generation receives one shuffled example from each level plus a
second example at the selected level. Christmas preparation receives only Level
1 and Level 2 examples, consistent with its separate cap. Review receives the
same kind of small subset with calibration answers, proofs, and solver models
removed; references whose visible text could disclose a candidate answer are
excluded. The full bank is not copied into every request and is not playable
content.

Preliminary owner feedback informs the prompts but is not comprehensive
playtesting: Level 1 animal-leg counting was accessible but repetitive; the
Level 2 badge-ordering concept felt appropriate when the final answer-building
step was indirect in the clue and clearer in a later hint; the Level 3 shelf
deduction worked after clarifying that comparisons concerned printed labels,
not physical height. The owner successfully solved an illustrative Level 4
interconnected-number puzzle and was happy with its difficulty and solving
experience. For Level 5, the owner thought a multi-variable character, room, and
arrival-time deduction could be enjoyable if correctly constructed; however,
the reviewed illustration contained contradictory constraints and was not
successfully solved. This is positive feedback on the format, not approval of
that puzzle or evidence of Level 5's actual difficulty, which remains unverified
through successful human solving. Every constraint and unique solution must be
independently verified; complexity must never come at the expense of correctness.
These observations remain preliminary and do not guarantee intended solving
times or enjoyment.

Difficulty should rise through meaningful reasoning steps, relationships,
evidence integration, deduction, and fair method discovery—not larger numbers,
long calculations, obscure knowledge, or difficult wording. The same mechanism
can suit different levels when clue subtlety, available assistance, and the
number of deductions differ. A future adventure may pace puzzles below its
selected level before building to it; this is an Assignment 20 consideration,
not a change to ordinary difficulty caps.

## Audio-compatible mechanism taxonomy

The production schema retains its existing `puzzle_style` identifiers so
existing saved cases and theme selection remain compatible. The identifiers now
have documented meanings:

| Style | Suitable reasoning |
| --- | --- |
| `witness_contradiction` | Compare character statements and resolve a contradiction from stated facts. |
| `alibi_timeline` | Order spoken events or reconstruct a timeline from stated conditions. |
| `telephone_message` | Interpret a spoken message, word association, or audio-compatible wordplay. |
| `coded_telegram` | Apply a simple cipher whose key is available to the player. |
| `sound_or_earlier_detail` | Recognize an audio detail or recall a fact already heard. |
| `cross_stage_deduction` | Use a necessary earlier-stage clue with current evidence. |
| `logical_elimination` | Eliminate alternatives using explicit constraints or character evidence. |
| `number_conversion` | Recognize a pattern or convert information, including a disclosed telephone-letter mapping. |
| `investigative_discovery` | Infer a meaningful relationship between objects, people, or events. |

These styles cover ordering and timeline reconstruction, deduction and
elimination, contradictions, patterns and sequences, telephone keypad letters,
word association and spoken wordplay, simple ciphers, meaningful arithmetic,
information from different characters, recalling earlier details, object/event
relationships, and multi-stage reasoning. A style label describes the primary
mechanism; it is not evidence that the puzzle is fair or correctly labelled.

Generated adventures must use at least four distinct styles and no style more
than twice. A separate controlled `reasoning_pattern` taxonomy distinguishes
reasoning structures from broad mechanisms; generated cases must use at least
four distinct patterns and no pattern more than twice. Both labels are checked
for supported values and within-adventure variety, then the independent review
checks whether the labels fit the actual puzzle. Pattern accuracy is subjective.

The existing `case_history.json` archive stores recent style and reasoning
pattern identifiers alongside non-solution metadata. The generation prompt
uses the most recent eight cases to discourage immediate repetition where
possible, without a new database or substantial history subsystem. Older
history remains valid without pattern fields, and the history is neither
complete for all older cases nor a hard ban on reuse. It records only broad
labels, not full puzzle structures, so superficial and deeper cross-adventure
repetition can still escape detection.

## Provider-independent puzzle contract

Content sources may provide the same canonical case shape regardless of
whether they are Gemini, an independently authored case, a local library, a
future parameterised template, or a prepared offline adventure. The puzzle
quality module does not call or inspect a Gemini client.

Each stage uses a four-character numeric answer string, a private
`solvability_proof`, one supported `puzzle_style` and `reasoning_pattern`,
speaker-tagged spoken clues, a recap, exactly three hints, wrong-guess reactions, and
`earlier_clue_dependencies` containing only earlier stage numbers. The proof
and answer are private validation data, never player-facing clues. The
case-level difficulty and Christmas mode are supplied separately to validation.
Existing cases can omit dependency metadata when read for backwards
compatibility; newly generated cases must provide it, and
`cross_stage_deduction` must identify at least one earlier clue. New cases also
repeat every necessary earlier fact in the current stage's player-visible clue
or recap. Dial `0303` plays that current-stage recap; `0202` replays the latest
recording, and `0505` replays the current stage, not the entire adventure.
Neither replay command provides arbitrary navigation to every earlier scene.
Until Assignment 20 provides a broader recap/replay model, the current clue,
recap, or hint must make a required earlier fact recoverable.

The independent-review contract is also provider-neutral: an assessment
contains the reviewer's independently derived four-digit `answer`, a concise
`independent_reasoning`, any `alternative_answers`, its assessed difficulty,
and explicit fairness, sufficiency, uniqueness, method discoverability,
wording clarity, consistency, audio, reveal, dependency recovery, mechanism
and pattern accuracy, and hint checks. A provider adapter only needs to map its
response to this contract.

## Deterministic validation and diagnostics

Machine-verifiable checks reject malformed four-digit strings, duplicate
answers, invalid stage order/count, malformed clue and hint structure,
unsupported styles or patterns, repeated mechanisms or reasoning patterns,
invalid earlier-clue references, answer-revealing clue/hint sequences, and
obvious visual-only instructions.
Leading zeroes remain strings through proof checks, review comparison, and the
telephone interface. The standard telephone letter mapping is `2=ABC`,
`3=DEF`, `4=GHI`, `5=JKL`, `6=MNO`, `7=PQRS`, `8=TUV`, and `9=WXYZ`.
Generation and review prompts share this mapping; zero and one have no
letters. Retired control codes and historical theme dial assignments do not
restrict four-digit puzzle answers. Puzzles
must not assume a mobile-keypad variant or any convention not supplied to the
player.

The proof check is an exact-answer format check, not a proof of reasoning. It
accepts the four digits contiguously, in order with common separators, or as
spoken digit words, and still rejects missing, reordered, boundary-crossing, or
wrong sequences. This addresses known formatting false negatives such as
`1, 2, 3, and 4` without weakening the exact-answer requirement. The earlier
reported `stage_solvability_proof_invalid` category cannot by itself establish
whether a particular failure was a formatting false negative or a genuinely
inconsistent/missing derivation: the corresponding saved model response is not
in the repository. The documented historical `1, 2, 3, and 4` case was a
formatting false negative in the old literal-substring check; current code
already accepted that form before this assignment. The new normalizer extends
format tolerance while preserving exact order and boundaries.

The answer-blind reviewer cannot semantically inspect the generated proof
because that proof contains the canonical solution. Instead, deterministic
validation confirms the proof's exact digit result matches the case answer,
and the blind reviewer independently derives and returns an answer that must
match it. The reviewer's concise reasoning is a separate editorial check; the
natural-language proof explanation is not independently machine-proved.

Answer-leak detection does not reject dialogue just because it contains one
answer digit or ordinary numbers. It looks for the complete code or all four
digits in order when they are presented as an answer/dial instruction; a
candidate number used in a clue remains subject to independent review rather
than a naive substring rule. Obvious picture, screen, map, formatting, and
layout dependencies are deterministic failures. Semantic fairness,
unsupported assumptions, spelling/pronunciation ambiguity, misleading clues,
story consistency, and whether a listed candidate actually gives away the
solution remain editorial questions.

Failures are reported as safe categories such as
`stage_answer_revealed`, `case_mechanism_repeated`,
`case_reasoning_pattern_repeated`, `stage_dependency_invalid`, or
`puzzle_review_hints_progressive_failed`. Operational reports do not include
answers, proofs, generated dialogue, hint text, or reviewer issue text.

## Answer-blind independent review

The previous review prompt included each intended answer and proof, so the
model could confirm the supplied solution instead of independently deriving
it. The revised request first presents player-visible current and earlier
spoken clues (including recaps), target difficulty, and available telephone
conventions. Mechanism/pattern labels, declared dependencies, and hints are
separately labelled as post-solve audit material. Candidate answers, proofs,
success dialogue, and ending summaries are omitted. The reviewer is instructed
to derive its own four-digit answer and list plausible alternatives before
assessing the audit material; local validation compares the returned answer
with the private intended answer after the response arrives.

The reviewer checks answer agreement, uniqueness/alternatives, sufficient
information, logical consistency and fairness, discoverability of the intended
method, unambiguous wording, adult difficulty fit and excessive simplicity,
direct answer leakage, spoken-only suitability, whether dependencies are
supported and recoverable from the current clue/recap, whether reasoning and
mechanism labels are accurate and varied, and progressive, consistent,
non-spoiling, audio-clear hints. The three hint roles are: subtle attention
cue; relationship or mechanism; more direct reasoning breakdown without
stating the answer. Deterministic checks also reject duplicate hints and
complete answer sequences inside hints.

This is answer-blind by prompt structure and instruction, not hard isolation:
the candidate hints and metadata are present in the same bounded request and
could influence the initial solve. Calibration references are separately
identified and have their answer/proof/solver fields removed; visible
references that match any candidate answer sequence are filtered out. This
reduces accidental leakage but cannot prove the model followed the requested
order. There is still one review call, not a separate solve call followed by
another hint-review call.

This remains a bounded two-request generation flow: one case-generation
request and one review request, with no automatic generation, review, or repair
retries. Calibration blocks averaged 11,881 characters for generation
(range 10,794–12,988) and 9,713 characters for review (range 7,968–10,974)
across 100 deterministic offline selections balanced across all five
difficulties. Review measurements excluded five sample candidate answer
sequences. These are additions to each request, not total prompt sizes; a rough
characters/4 estimate is about 2,970 and 2,430 tokens respectively, but the
model tokenizer and actual prompt contents vary. Compared with the previously
recorded 15-reference sample averages, this run's generation block is about
777 characters larger and its review block about 461 characters smaller; the
example mix and excluded candidate answers differ, so this is an approximate
comparison rather than an exact like-for-like prompt diff. The request count, Gemini
model, thinking level, text/TTS models, and transaction/recovery semantics are
unchanged. Input/output tokens and cost per case may increase; actual charges
depend on generated content and billing tier. No paid Gemini requests were
made for this work.

“Independent” here means a separate review request omits the candidate answer
and proof and instructs the same configured Gemini model to solve before
auditing hints. It is not a second model, provider, or human reviewer, and its
within-request answer-blind ordering is not technically isolated.

AI review is fallible and is not a mathematical proof or a guarantee of
enjoyment. It can overlook ambiguity, agree with a weak derivation, or
misestimate difficulty. Mocked review tests verify the contract and deterministic
rejection behavior only; they do not establish real Gemini creative quality.
Text review also cannot establish that rendered TTS is intelligible on the
telephone. Actual audio still needs listening tests.

## Christmas safeguards

Christmas preparation remains offline after preparation, separately prepared,
cached, bounded, and protected by its existing schedule, call, and safety
controls. No Christmas adventure was generated or rewritten here. Preparation
continues to require five stages at base difficulty 1. Its reviewer requires
adult Level 1 throughout, permits the final puzzle to be Level 1 or Level 2,
and rejects any other level above 1 or final level above 2. Hints receive the
same progressive and non-revealing checks. The reviewer also checks that the
final clue is a satisfying, fair challenge for the story's climax. Level 2 is
permitted for that final puzzle, not required.

The production safety architecture, theme metadata, prepared-audio workflow,
life accounting, and recovery behavior remain unchanged.

## Offline benchmark and remaining limits

`tests/fixtures/puzzle_quality_benchmark.json` contains synthetic,
non-production examples for each level and cases for direct leakage,
over-simple arithmetic, wrong/ambiguous answers, missing evidence, malformed
and answers that formerly resembled control codes, visual-only clues, and weak
hints. The separate `tests/test_puzzle_calibration.py` exhaustively checks the
18 curated reference models, the editorial source-fragment ledger, and the
answer-blind calibration subset. Tests also cover mechanism and reasoning-
pattern repetition, proof formatting, leading zeroes, reviewer contracts,
cross-stage dependencies, and the Christmas level cap. These fixtures are
separate from production adventures and contain no generated Christmas
material.

The existing metadata supports lightweight repetition tracking, but style tags
are broad and depend on accurate generation/review classification. No
cross-adventure puzzle database, content packs, template system, or modular
production generator is implemented here.

### Proposed owner-controlled comparative test

In a later assignment, the owner can approve a small, non-Christmas comparison
between the former and revised prompts at matched theme, difficulty, and stage
count. Generate one case per prompt, disclose the expected four text requests
(generation plus review for each case) and estimated provider cost before
starting, and make no TTS, Home Assistant, Asterisk, or telephone calls. Adult
players should solve the cases without being told which prompt produced them;
record solve-time ranges, hint use, fairness, enjoyment, and perceived
difficulty without publishing answers or dialogue. Participation, budget, and
any subsequent iteration remain owner-controlled.

Assignment 20 should define how modular story/content sources satisfy this
provider-independent contract, preserve recappable prior facts across stages,
and decide whether a fuller cross-adventure mechanism-history design is needed.
Current replay controls do not navigate every earlier scene, so dependent facts
must remain in the current-stage recap/clue/hints until that architecture exists.
rendered-speech listening, audio production, a comparative live test, successful
human difficulty assessment for Level 5, and any decision to replace production
generation remain future work; an AI pass alone is not a release-quality gate.
