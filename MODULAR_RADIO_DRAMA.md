# Historical implementation — modular storytelling and interactive radio drama

**Status:** retained experimental generation implementation; disabled by
default and not a normal gameplay route.

**Architecture supersession:** Assignment 24 makes prepared, locally validated
adventures the only ordinary gameplay content. The historical production
default and comparison workflow described below do not authorize live story,
puzzle, speech, or music generation during gameplay. See
[`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md) for the current
architecture and phased requirements.

This design builds on the adult puzzle-quality contract in
[`PUZZLE_QUALITY.md`](PUZZLE_QUALITY.md) and preserves the gameplay and
telephone-delivery safeguards in [`GAMEPLAY_RECOVERY.md`](GAMEPLAY_RECOVERY.md)
and [`DELIVERY_RELIABILITY.md`](DELIVERY_RELIABILITY.md). It does not create
Christmas content or switch the production default.

## Starting baseline

Before implementation, the main-branch prerequisites were confirmed: the
Assignment 15–19 work was merged, PR #33 contained Assignments 19A and 19B,
the revised 18-reference difficulty bank was present, and all four required
baseline/quality/recovery/reliability documents were available. The offline
suite passed its 290-test starting baseline. The final suite includes
additional Assignment 20 regression tests; synthetic fixtures and mocked
requests do not establish creative quality.

## Existing production path and its limits

The existing production generator makes at most two sequential Gemini text
requests using the configured Gemini 3.8 Flash Medium setup:

1. A whole-case request writes the story, five-to-ten puzzle stages, dialogue,
   hints, and endings together. The engine validates the case against its
   existing game and Assignment 19 puzzle contracts.
2. The existing independent puzzle review receives player-visible clues and
   separately labelled post-solve audit material. It is answer-blind by
   instruction and ordering within one request, not by technical isolation.

This is a low-latency, lower-request-cost baseline that remains fully
available. Its single creative request combines story design, puzzle
construction, and scriptwriting before there is a validated story foundation.
The engine has no intermediate story-knowledge ledger or full-story editorial
gate in this path. These responsibilities therefore compete inside one
large request, and the schema/puzzle checks cannot establish dramatic
progression, natural character relationships, or satisfying resolutions.
The 2 December rehearsal identified these creative shortcomings; this is not
a claim that the existing generator or telephone path is broken.

## Reused experiments and production components

The Windows diagnostic already experiments with a three-request Story
Architect → Puzzle Designer → Radio Drama Writer sequence. Its stage-specific
prompts, validated discoveries, quote-location checks, and explicit
no-repair boundary informed this design. The complementary Story Foundation
experiment defines a canonical story bible, character knowledge and fact
ledgers, review gates, and dependency tracking. Both are documented in
[`windows_gemini_diagnostic/README.md`](windows_gemini_diagnostic/README.md)
and
[`windows_gemini_diagnostic/MODULAR_GENERATION_FOUNDATION.md`](windows_gemini_diagnostic/MODULAR_GENERATION_FOUNDATION.md).

Those standalone Windows experiments use different schemas and workflow
assumptions; their scripts are not imported as a production runtime. The
Assignment 20 path adapts the useful contracts to the existing engine case
format. It reuses `engine.validate_case_data`, the Assignment 19
answer-blind review prompt and validator, existing case voice-profile
assignment, dialogue-to-TTS rendering, saved-case format, and transactional
callback/audio recovery.

## Five bounded responsibilities

The roles describe logical ownership, not five paid requests plus a separate
audio request:

1. **Story Architect — request 1.** Establishes the theme and selected
   difficulty; setting, atmosphere, problem, opening and stakes; principal
   character profiles, motivations, relationships and knowledge; chronology
   and established facts; supported revelations; five distinct progression
   beats; player contribution; puzzle opportunities; and success/failure
   intentions. Puzzle opportunities state a narrative purpose and question,
   not a premature mechanism or combination. An opposition may be a hazard,
   circumstance, group, or character; no surprise villain is required.
2. **Puzzle Designer — request 2.** Designs exactly five puzzles within the
   approved foundation. Story Architect facts, character motivations, major
   events, secrets, twists, and endings are protected canonical content. The
   Puzzle Designer may add stage-bound puzzle evidence such as badge numbers,
   arrival times, room assignments, or observations, provided each item has a
   stable `evidence_*` ID, belongs to that stage's narrative opportunity, names
   its character source, and is disclosed during that same investigation.
   Each puzzle references additional evidence separately from canonical
   `fact_ids`. It must advance the story, satisfy the selected Assignment 19
   difficulty, use varied reasoning, support a unique four-digit answer,
   remain audio-solvable, provide progressive hints, and respect reserved
   codes and earlier-stage dependencies. The fictional meaning of the digits
   need not be a lock.
3. **Radio Drama Writer — request 3.** Writes five complete playable scenes
   from the approved foundation and puzzle cards. It produces speaker-tagged
   spoken turns, stage transitions, recaps, escalating wrong-answer
   reactions, performance directions, atmospheric cues, and distinct
   multi-character success and failure endings. Required additional evidence
   is spoken faithfully by its attributed character in the designated
   investigation. The validated answer and proof fields are merged locally
   later; this writer does not receive them.
4. **Independent Editor — request 5.** Reviews story coherence, continuity,
   characterization, motivations, progression, dialogue, pacing,
   puzzle relevance, clue and recap availability, difficulty, hints,
   endings, audio suitability, repetition, leakage, and exposition. It returns
   only structured checks and spoiler-safe issue categories, field paths, and
   diagnostic codes. Blocker or major findings reject the case; there is no
   automatic repair request.
5. **Audio Producer — existing audio preparation.** Existing engine/TTS code
   turns only `dialogue_turns` into speech using the current voice profiles,
   TTS models, cache, WAV format, and recovery path. Performance direction,
   atmosphere cues, and other production metadata remain separate and are
   never spoken. Music, sound-effect selection, mixing, and reusable assets
   are not part of this assignment.

Assignment 22 subsequently adds a local, deterministic audio library and producer
around this existing boundary; it does not add a Gemini text request or change
either generation pipeline's request budget. Existing atmosphere directions can
guide local selection, and authored content may add validated cue and sound-puzzle
fields. The production prompts remain unchanged and do not request those fields.
See [`AUDIO_PRODUCTION.md`](AUDIO_PRODUCTION.md) for the later implementation and
its content-pack contract.

The fourth request is the existing Assignment 19 answer-blind puzzle review,
run before the full-story editor. It independently derives and checks the
answers from player-visible clues, then assesses the separately labelled
hints and puzzle metadata. The reviewer receives no intended answers or
proofs, but its solve and audit material share one request; instruction and
ordering do not provide technical isolation. The later Story Editor receives
the whole answer-free story, including later scenes and endings, to assess
continuity. It receives no answer/proof fields and is not represented as an
answer-blind solver.

## Structured adventure contract

`mystery_phone/modular_generation.py` validates each model response before
requesting the next stage:

- The versioned **story foundation** contains the central problem, setting,
  stakes, role and contribution of the player, character profiles, opposing
  force, chronology, 5–20 established facts with first disclosure timing and
  source, supported optional revelations, five distinct progression beats,
  puzzle opportunities, and both outcome intentions.
- The versioned **puzzle blueprint** contains exactly five ordered puzzle
  specifications, each linked to established fact IDs, the story purpose,
  player task, reasoning mechanism and pattern, answer, solvability proof,
  earlier-clue dependencies, and   progressive hints. Strict four-digit format, distinct answers, solution,
  and difficulty checks remain in force; retired telephone control and
  historical theme dial codes do not restrict answers.
- Additive puzzle evidence has a separate stable ID namespace and is linked
  to the opportunity stage and the puzzle that uses it. Its disclosure stage
  is fixed to that opportunity stage, and its source must be an established
  character. The deterministic validator rejects malformed/colliding IDs,
  orphaned or mis-referenced evidence, stage mismatches, missing attributions,
  and evidence that exactly duplicates a canonical fact. The Radio Drama
  Writer must include each statement in the right speaker's investigation
  dialogue, with an exact quote map; later-stage leakage is rejected.
- These structural checks cannot prove semantic consistency. They cannot
  reliably infer whether a new badge number, observation, or testimony
  contradicts an event, motivation, secret, twist, or world fact. Prompts
  prohibit such rewrites and the Independent Editor explicitly assesses
  compatibility and continuity, but that model review is not a deterministic
  contradiction proof or a human playtest.
- The versioned **radio script** contains an engaging opening; five stages of
  dialogue, transitions, recaps and wrong-answer reactions; separate
  performance and atmosphere fields; a fact-to-dialogue quote map; and
  differentiated structured success and failure conversations. Known
  speakers, fact/evidence timing, answer leakage, and dialogue/direction
  separation are validated.
- The provider-neutral engine case separates the foundation, character
  profiles, puzzle design metadata, player-visible dialogue, production
  directions, and a narrative fact ledger from runtime state. The ledger
  records each fact's disclosure stage/moment/source, required puzzle stages,
  and recovery route and quote. Facts needed later must be available in the
  current scene or its existing recap; the player is not assumed to replay an
  earlier recording. No new dial codes or recap controls are introduced.
- The final answer-blind puzzle review is given spoken dialogue and recaps,
  including additional evidence actually disclosed to the player. It does
  not receive additional-evidence IDs, hidden evidence metadata, intended
  answers, or proofs. The later Independent Editor receives the evidence
  ledger and complete answer-free script so it can assess continuity.

The engine still consumes its established case-shaped save. Existing valid
saved cases remain playable without conversion. The modular path produces
exactly five stages; production's existing five-to-ten-stage support is
unchanged. This is a provider-neutral content boundary, not a complete
multi-provider registry, offline archive, or storage system.

Future adapters can supply the same validated case shape from the existing
Gemini generator, an independent author, a validated local puzzle library, a
parameterised template, or a prepared offline/Mystery Archives adventure.
The outer game-state envelope and gameplay mechanics stay engine-owned; a
content source must not need to encode provider-specific state transitions.
No archive storage, content packs, external store, or new source adapter is
implemented here.

### Later generalisation of prepared adventures

Ordinary offline adventures could later reuse a source-neutral prepared-case
manifest that binds the validated case contract to its prepared audio,
speaker profiles, asset identifiers, and readiness checks. The current
Christmas preparation remains a separate special case: its schedule, one-time
claim, answer acknowledgement, permitted difficulty, and uplifting outcomes
must remain behind Christmas-specific safeguards rather than becoming
requirements of a generic offline case. This assignment changes none of that
workflow and creates no prepared ordinary adventure.

## Creative calibration and pacing

`mystery_phone/story_calibration.py` holds six synthetic contrasts: flat
exposition/dialogue, disconnected/story-driven puzzles, unprepared/established
twists, repetitive/natural callbacks, superficial/meaningful relationships,
and generic/distinct endings. Each creative prompt receives a proportionate,
role-specific subset and is told not to copy the examples. The examples are
not playable material and are not Christmas content.

The Puzzle Designer also receives the existing recent-case history context:
recent puzzle styles and reasoning patterns, along with non-spoiler case
summaries. The modular path uses the existing case-history mechanism and
current active case; it adds no history database. The prompt asks for
structurally different deductions rather than cosmetic changes to names,
numbers, or settings. History is advisory and does not override the selected
difficulty or story opportunity.

All five ordinary modular puzzles are assessed against the player's selected
Assignment 19 difficulty; the pipeline does not silently start below that
level or go above it. Within-level variation and narrative escalation can
change the experience without changing the formal target. This conservative
rule keeps requested difficulty stable; any future alternative pacing needs
comparative evidence and owner approval. The existing Christmas exception
remains separate: Level 1 throughout, with an optional Level 2 final puzzle.

Scene guidance is purpose-driven rather than a fixed word count: about
30–350 spoken words is indicative, not a required range. The Radio Drama
Writer prompt prioritises natural interaction, clarity, tension, and relevant
information over padding. Investigation scenes have a 500-word hard ceiling,
transitions 250 words, and individual turns 150 words. Each investigation or
transition can use up to 12 turns, without a required turn count. Structured
endings can use up to 12 turns and 500 words each. These output ceilings bound
pathological generations; they do not force scenes to be long. Runtime
diagnostics estimate primary-path spoken minutes at 140 words per minute and
report optional hint/reaction words. Level 1's approximately 30-minute total
play target remains diagnostic guidance, not a guarantee or generation gate.

## Correct answers, recovery, and failure

After a correct answer in a modular case, the next existing callback renders
the prior stage's success-transition dialogue followed by the next stage's
scene. It omits the repetitive Operator success/lives announcement. This uses
the existing transactional transition and recording validation; it does not
add a callback or change the life system. Wrong answers and hints continue to
use existing lives, escalation, progressive assistance, and recovery
behavior. Story dialogue may react naturally but must not change validated
puzzle facts or solutions.

Success resolves the established story and reflects the player's
contribution. Failure uses a distinct coherent outcome and must not claim
that the player solved the problem. The Christmas-specific uplifting outcomes
remain architectural safeguards only; no Christmas story, villain, answer,
or script is generated here. Christmas preparation always selects the
production path.

Modular endings are arrays of speaker-tagged dialogue, with at least two
principal characters in each resolution. For compatibility, the case also
stores the joined legacy `victory_caller` and `failure_endings` text fields.
The existing transaction stores the selected ending turns and voice profiles
in its pending audio recipe, renders them through the current multi-speaker
dialogue/TTS path, and retains/replays the prepared WAV as before. Production
cases without structured fields continue through their existing single-text
path. Christmas remains on prepared success/failure assets and never consumes
the modular ending fields.

## Selection, request budget, and diagnostics

Production remains selected by default. Ordinary callers may select the
experimental path with the add-on's `generation_pipeline` option, the
`generation_path="modular_experimental"` argument to `generate_full_case`, or
the explicit process setting `MYSTERY_GENERATION_PIPELINE=modular_experimental`.
The add-on option and process setting both default to production; unsupported
values are rejected. The modular path rejects any requested stage count other
than five. Christmas uses production regardless of the process setting; an
explicit request to use the modular path for Christmas is rejected.

| Path | Maximum Gemini text requests | Behavior |
| --- | ---: | --- |
| Existing production | 2 | Whole-case generation, then the existing puzzle review. Remains the default and comparison baseline. |
| Modular experimental | 5 | Story Architect → Puzzle Designer → Radio Drama Writer → answer-blind puzzle review → full-story editor. |

The five-request limit is fixed. Each request uses the existing configured
Gemini 3.8 Flash Medium model and bounded request timeout (120 seconds by
default, configurable within the existing 30–300-second range). There are no
automatic retries, repair loops, model fallbacks, or silent switches to
production. Intermediate responses must pass structural/game validation
before the next step. Failures report safe diagnostics and stop. Request
purpose, elapsed time, success/failure, total duration, approximate spoken
duration, and token usage where exposed by the existing client are recorded;
prompts, responses, answers, and story text are not added to operational
logs.

Compared with production, the modular path spends up to three additional
text requests and sequential request latency in exchange for explicit
creative stages, intermediate validation, and a separate story edit. It is
also more complex and can reject a case at an intermediate stage. No
Assignment 20 Gemini or TTS requests were made. Do not treat passing
synthetic fixtures as evidence of literary quality.

## Assignment 23 comparative workflow

Offline regression and interface checks require no credentials or network:

```text
python -m unittest discover -s tests -v
python -m compileall -q .
```

The tests mock all generation requests and verify request order, the five-call
ceiling, validation boundaries, rejected intermediate outputs, review
information boundaries, state/callback integration, saved-case compatibility,
and existing recovery, delivery, and Christmas safeguards.

For later owner-controlled creative comparison, use
`production_live_test.py` twice with the same ordinary theme and difficulty:
the default production baseline and the explicit `--pipeline
modular_experimental` option. Each run displays the selected path, model,
timeout, and maximum request count before requiring the exact `RUN`
confirmation. Output and isolated saves go to separate timestamped private
folders. The production run is capped at two requests; the modular run at
five. No test makes a call automatically, and the modular mode never generates
Christmas content. Compare structure, validation/rejection diagnostics,
request/token/time costs, and blinded human listening for entertainment,
clarity, pacing, character interaction, puzzle fairness, and endings. Record
the results in Assignment 23 before considering any production-default
change. A synthetic pass is not a substitute for this comparison.

## Handoffs and limitations

- **Assignment 21:** detailed character casting, voice distinctions, and any
  approved accurate optional personalisation. This work adds fictional
  personality/motivation/relationship/speaking-style fields only; it invents
  no household or real-world facts.
- **Assignment 22:** detailed Audio Producer design, new reusable Operator
  assets, sound effects, music, mixing, and asset provenance. Current TTS
  models, voice configuration, WAV playback, caching, and recovery stay
  unchanged.
- **Assignment 23:** owner-controlled comparative quality, latency, request,
  token, and listening tests before any production-default decision.
- **Future archive work:** the fact and content contracts can be adapted for
  prepared offline stories and Mystery Archives content, but no database,
  content pack, external store, or archive feature is implemented here.

Deterministic validation can enforce shapes, references, answer formats,
answer uniqueness, fact timing, and engine compatibility. It cannot prove
semantic entailment, emotional credibility, audio intelligibility, or
creative quality. The puzzle review and Story Editor are model assessments;
they are not owner approval or human playtest.
