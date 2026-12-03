# Adult puzzle quality and validation

This document records the Assignment 19 implementation against the agreed
requirements in [`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md). It covers
ordinary generated cases and preparation-time validation; it does not authorize
live generation, Christmas content creation, deployment, or telephone testing.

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
than twice. The validator applies a minimum of four distinct styles, increasing
to 60% of the stage count for longer cases. The existing `case_history.json`
archive now stores only the recent style identifiers alongside its other
non-solution metadata, allowing the prompt to discourage immediate repetition
without a new database or puzzle library. Historical entries without styles
remain valid.

## Provider-independent puzzle contract

Content sources may provide the same canonical case shape regardless of
whether they are Gemini, an independently authored case, a local library, a
future parameterised template, or a prepared offline adventure. The puzzle
quality module does not call or inspect a Gemini client.

Each stage uses a four-character numeric answer string, a private
`solvability_proof`, one supported `puzzle_style`, speaker-tagged spoken clues,
a recap, exactly three hints, wrong-guess reactions, and
`earlier_clue_dependencies` containing only earlier stage numbers. The proof
and answer are private validation data, never player-facing clues. The
case-level difficulty and Christmas mode are supplied separately to validation.
Existing cases can omit dependency metadata when read for backwards
compatibility; newly generated cases must provide it, and
`cross_stage_deduction` must identify at least one earlier clue.

The independent-review contract is also provider-neutral: an assessment
contains the reviewer's independently derived four-digit `answer`, a concise
`independent_reasoning`, any `alternative_answers`, its assessed difficulty,
and explicit fairness, sufficiency, uniqueness, consistency, audio, reveal,
dependency, and hint checks. A provider adapter only needs to map its response
to this contract.

## Deterministic validation and diagnostics

Machine-verifiable checks reject malformed four-digit strings, duplicate or
reserved codes, invalid stage order/count, malformed clue and hint structure,
unsupported styles, repeated mechanisms, invalid earlier-clue references,
answer-revealing clue/hint sequences, and obvious visual-only instructions.
Leading zeroes remain strings through proof checks, review comparison, and the
telephone interface. The standard telephone letter mapping is `2=ABC`,
`3=DEF`, `4=GHI`, `5=JKL`, `6=MNO`, `7=PQRS`, `8=TUV`, and `9=WXYZ`.
The spoken `0000` directory now states this mapping, including that 0 and 1
have no letters; generation and review prompts use the same mapping. Puzzles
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
`stage_dependency_invalid`, or
`puzzle_review_hints_progressive_failed`. Operational reports do not include
answers, proofs, generated dialogue, hint text, or reviewer issue text.

## Answer-blind independent review

The previous review prompt included each intended answer and proof, so the
model could confirm the supplied solution instead of independently deriving
it. The revised request includes the player-visible current and earlier spoken
clues (including recaps), target difficulty, available telephone conventions,
mechanism label, declared earlier-clue dependencies, and hints. It deliberately
omits the intended answer and proof. The reviewer derives its own four-digit
answer first, records its reasoning and plausible alternatives, and only then
assesses the hints and quality checks. Local validation compares the returned
answer with the private intended answer after the review response arrives.

The reviewer checks answer agreement, uniqueness/alternatives, sufficient
information, logical consistency and fairness, adult difficulty fit and
excessive simplicity, direct answer leakage, spoken-only suitability, whether
dependencies are supported, and progressive, consistent, non-spoiling,
audio-clear hints. The three hint roles are: subtle attention cue; relationship
or mechanism; more direct reasoning breakdown without stating the answer.
Deterministic checks also reject duplicate hints and complete answer sequences
inside hints.

This remains a bounded two-request generation flow: one case-generation
request and one answer-blind review request, with no automatic generation,
review, or repair retries. The Gemini model, thinking level, text/TTS models,
and transaction/recovery semantics are unchanged. The review now includes
earlier clues and hints and returns more assessment fields, so request count
does not increase but prompt/completion tokens and per-case cost may increase.
The exact cost depends on generated content and the owner's billing tier; no
paid Gemini requests were made for this work.

“Independent” here means the reviewer receives a separate, answer-blind
request; it is still the same configured Gemini model and is not an
independent provider or human reviewer.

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

The production safety architecture, dial codes, theme catalog, prepared-audio
workflow, life accounting, and recovery behavior are unchanged.

## Offline benchmark and remaining limits

`tests/fixtures/puzzle_quality_benchmark.json` contains synthetic,
non-production examples for each level and cases for direct leakage,
over-simple arithmetic, wrong/ambiguous answers, missing evidence, malformed
and reserved answers, visual-only clues, and weak hints. The tests also cover
mechanism repetition, proof formatting, leading zeroes, reviewer contracts,
cross-stage dependencies, and the Christmas level cap. The fixture is separate
from production adventures and does not contain generated Christmas material.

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

Assignment 20 can handle rendered-speech listening and audio production.
Comparative pipeline integration, broader human playtesting, and any decision
to replace production generation remain future work; an AI pass alone is not a
release-quality gate.
