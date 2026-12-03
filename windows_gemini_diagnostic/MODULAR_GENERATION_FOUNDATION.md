# Modular generation foundation and future telephone readiness

## Assignment 11A scope

This assignment adds a **standalone diagnostic foundation**, not the complete
modular mystery generator. The existing
`--multi-stage-mystery-35-flash-lite` three-request experiment remains the
comparison baseline. The new
`--story-foundation-35-flash-lite` mode makes at most two sequential Gemini
text requests: a canonical story bible and a separately confirmed, independent
story-editor report. Each request requires an explicit `y` confirmation.
There are no automatic retries, TTS calls, puzzle generation, dialogue
generation, production case assembly, or telephone operations in this mode.

Run it from this directory in Windows Command Prompt:

```text
py -3 diagnostic.py --story-foundation-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 1
```

The mode is designed for mocked tests. No live Gemini calls were made while
developing or testing this feature. A valid story and an empty editor issue
list still end in `requires_owner_review`; neither structural validation nor
the editor can approve a story on the owner's behalf.

## Canonical story contract

The versioned `schemas/story_bible.v1.json` response schema requires the
narrative fields used by the existing story blueprint and adds:

- A catalog of stable `fact_*` identifiers, statements, and their first
  player-visible stage and moment.
- Exactly five ordered knowledge-ledger entries. Each distinguishes what
  players know when a stage opens, what may be revealed during its
  investigation, and what remains unavailable until after the correct answer.
- A per-character opening knowledge list for every stage.
- A mapping from each approved discovery to facts revealed only after that
  stage's correct answer.

The Architect writes a distinct, non-empty temporary `discovery_id` for each
discovery. After validating the required five ordered stage numbers, the
diagnostic derives the canonical `discovery_1` through `discovery_5` IDs.
Duplicate, missing, case-ambiguous, stage-conflicting IDs and invalid stages
are rejected. This metadata-only normalization changes no narrative text and
does not touch `discovery_fact_ids`; the original response and a separate
normalization map are retained locally, while the strict Story Bible validator
checks the normalized object before the Editor request.

Local validation checks the ledger against the fact catalog, prevents a later
fact from appearing in an earlier stage's player knowledge, verifies every
fact reference, and requires each discovery to be withheld until its answer.
These checks enforce chronology declarations and reference integrity; they
cannot determine whether a story is emotionally compelling or whether a
character would plausibly know a fact.

### Story Architect array-bound isolation and correction

The owner reported that the original full Story Bible schema returned HTTP 400
`INVALID_ARGUMENT`. Removing only the three `maxItems: 50` bounds did not
change that outcome. Later, the owner-controlled isolation returned HTTP 200
for minimal JSON and a minimal formal schema, then HTTP 400 for the full Story
Bible schema with a short prompt. Probe 4 (the exact Story Architect request)
was not attempted at that time.

The Story Architect request uses the documented `generateContent` shape:
`contents` and `generationConfig` with JSON response mode, High thinking, and
`responseJsonSchema`. The three-request baseline uses the same model endpoint,
JSON mode, and High thinking without the response schema. Google's current
documentation lists Gemini 3.5 Flash-Lite as supporting structured output and
thinking, and lists the schema keywords used by the Story Bible contract as
supported. Before correction, the canonical schema was 3,872 bytes, with 64
schema nodes, maximum depth 7, 19 top-level properties, and 11 array-bound
keywords; its three `maxItems` values were 5, 5, and 6. All 52 declared object
properties were required and all 25 enum values matched their schema types.
The local inspection reported no unsupported keywords or malformed shapes.

The owner then removed all 11 `minItems`/`maxItems` keywords from a temporary
copy and retried the same full schema. That request returned HTTP 200 in 3.71
seconds (28 prompt tokens, 153 candidate tokens, 1,347 thinking tokens; 1,528
total). This strongly implicates the combined array-bound constraints or
their interaction with the complete schema, but no individual constraint has
been conclusively identified.

The versioned API-facing Story Bible schema now matches that successful
configuration and contains no array-size keywords. All intended size
requirements remain in deterministic local Python validation: 1-6 characters,
exactly five discoveries, at least three distinct failure endings, 11-50
story facts, and exactly five knowledge-ledger entries. Ledger sets,
character coverage, non-empty stage discoveries, fact references, chronology,
and exact fields are still validated. The Story Foundation stops and
quarantines a response that fails these checks, before requesting the
independent Story Editor. The editor receives the same accepted Story Bible
JSON; its own response schema and review contract are unchanged.

The Story Architect prompt states the same list-size requirements explicitly.
This keeps model guidance aligned with local validation even though the
structured-output schema no longer encodes array bounds.

Narrative depth is theme-appropriate rather than difficulty-driven. A light
Santa-and-cats Christmas mystery may be cute, funny, whimsical, and simple;
neither the Architect nor the Editor should add or demand elaborate villain
psychology or dramatic twists without a theme-based reason. The Editor flags
only concrete issues that affect coherence, meaningful progress, reveal
timing, character consistency, resolution, theme fit, or spoken gameplay.

The confirmed HTTP status does not establish which individual bound or
interaction caused rejection. Keep the bounds out of the API-facing Story
Bible schema and preserve the local validation; do not remove local
requirements or infer which particular bound is responsible.

The existing `--story-schema-constraint-isolation-35-flash-lite` opt-in
acceptance probe and four-probe request-isolation diagnostic remain available.
The one-request probe now uses the checked-in, array-bound-free schema.

Use the opt-in `--story-request-isolation-35-flash-lite` mode documented in
[`README.md`](README.md) to compare a known-shape JSON + High-thinking request,
a minimal formal schema, the full Story Bible schema with a short prompt, and
the exact Story Architect request. Each call needs its own owner confirmation;
the run stops on the first failure and never retries. The local schema
inspection runs before any call. Reports contain only request statuses,
timing/token counts, allowlisted Google error status/reason codes, and
allowlisted schema field paths. They do not retain prompts, bodies, response
text, headers, credentials, or theme/profile text.

Official references:
[GenerateContent API reference](https://ai.google.dev/api/generate-content),
[Gemini 3.5 Flash-Lite capabilities](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite),
[structured outputs and supported schema subset](https://ai.google.dev/gemini-api/docs/generate-content/structured-output),
[thinking configuration](https://ai.google.dev/gemini-api/docs/generate-content/thinking),
and [Google's GenerateContentConfig schema fields](https://docs.cloud.google.com/nodejs/docs/reference/generativelanguage/latest/generativelanguage/protos.google.ai.generativelanguage.v1beta.generationconfig-class).

The independent editor receives the validated story bible and may return only
versioned issues. Each issue has a category, severity, concrete observation,
narrative impact, JSON Pointer source paths, and related fact IDs. Local
validation confirms the paths and IDs exist. The response schema has no
replacement-text or rewrite field, and the editor prompt expressly forbids
rewriting or scoring the story. Its report is saved separately; the
story-bible artifact is not mutated.

## Assignment 11B targeted corrections

The correction mode reuses an existing current Story Bible, independent Editor
review, and manifest. Run it from Windows Command Prompt in
`windows_gemini_diagnostic`, substituting the original manifest's actual run
identifier:

```text
py -3 diagnostic.py --story-correction-35-flash-lite --story-bible-manifest "artifact_manifest_<run-id>.json"
```

It does not regenerate the adventure. The source manifest, Story Bible, and
Editor review are validated locally and copied byte-for-byte into a new,
versioned correction run. Their hashes are recorded as dependencies; the new
manifest, revised Story Bible, fresh Editor review, and correction history are
separate artifacts. The original source files are never overwritten.

The knowledge-ledger repairs are deterministic: player knowledge and
investigation/after-answer availability are rebuilt from each fact's recorded
first-reveal stage and moment. For each character, facts already recorded as
known at an earlier stage are carried forward, without adding newly learned
facts. Narrative continuity notes and character knowledge not already
recorded are not guessed or synthesized.

A character-availability contradiction is not mechanically inferable. For
blocker/major chronology, continuity, or character-knowledge issues that cite
a discovery string, a separately
confirmed Gemini request may return only a patch for that exact cited
discovery field. The response must cite existing fact IDs, and local
validation rejects any other path, unknown fact ID, incomplete patch set, or
unchanged text. The model is instructed not to add facts, characters, clues,
motives, outcomes, or other story text. The output is then structurally
validated and sent to a separately confirmed, read-only independent Editor.
That review sees the revised Story Bible, not the original Editor's
conclusions.

The technical report contains only statuses, counts, filenames, hashes, and
sanitized failure categories; it does not contain theme-specific narrative,
issue observations, or replacement text. Approval is never automatic and
remains pending after a successful review. A new blocker/major finding leaves
the correction in `requires_further_correction`; minor notes do not prevent
owner review. Every correction attempt—including cancellation and failed
patches—gets a separate history/manifest and preserves source artifacts.
Development and tests use mocked responses only; no live Gemini request is
made.

## Artifacts and dependency tracking

Generated artifacts are written only under the selected output folder printed
at startup. It is normally the standalone diagnostic's Git-ignored
`diagnostic_output` folder; on Windows, if the source path approaches the
legacy path-length limit, output is redirected to `%TEMP%\BooMyersDiagnostic`.
Each story or review file uses the
versioned envelope in `schemas/artifact_envelope.v1.json`; the separate local
manifest follows `schemas/artifact_manifest.v1.json`. The manifest records
schema version, run ID, model/thinking metadata, relative artifact filenames,
SHA-256 hashes, dependency hashes, node statuses, and pending owner approval.
It does not contain API keys, prompts, HTTP headers, or generated story text.
The original successful Architect response and any discovery-ID normalization
map are separate local development files, not substituted for the validated
Story Bible. They and the detailed Editor review may contain spoilers; the
technical run report contains filenames and fixed status metadata only.
The per-run report contains fixed statuses, issue counts, request timing,
token usage where returned, and artifact filenames—not the story or raw error
details. Rejected response text is quarantined as a separate local text file,
never represented as an accepted artifact.

The manifest declares dependencies for the future stages as well as the
implemented story artifacts. If an artifact's hash changes, only its
transitive dependants are marked `stale`; their files are retained for
inspection and are not silently deleted. For example, changing puzzle 1
invalidates its blind review, puzzle gate, radio scene 1, whole-dialogue
review, and final case, but leaves puzzle 2 and radio scene 2 intact. Changing
the story bible invalidates its editor report, owner approval, and every
downstream puzzle and dialogue artifact. A changed story must be reviewed and
approved again before downstream work can proceed.

This is a dependency and invalidation contract, not a resumable production
job runner. The correction mode creates a unique run, persists versioned
intermediates, and stops for owner review. Changing a corrected Story Bible
invalidates its Editor review and correction history through dependency
hashes. It does not expose a command for recording human approval, resuming a
partial run, or repairing downstream puzzle/dialogue artifacts.

## Quality and acceptance contract

Structural validation is deterministic and independent from model-authored
quality judgments. A successful foundation run means only that:

1. The story bible matches the response schema and requested theme/difficulty.
2. Its five discoveries, fact catalog, and knowledge ledger are internally
   consistent under the local reference and reveal-order checks.
3. Each editor issue cites existing story content and uses the permitted
   report shape.
4. Both accepted artifacts and the manifest were written locally.

It does **not** mean the story is good, fair, logically sound, or approved.
An empty issue list means “the editor reported no concrete issue,” not “the
story passed.” The editor is fallible and is not independent human review.
Later assignments should use the owner-approved story bible as immutable input
to mechanism planning, puzzle construction, blind solving, and scene writing.
Corrections create a new revision from an explicitly reviewed source and keep
the original artifacts unchanged; downstream dependants are invalidated by
hash when their inputs change.

The three-request baseline remains unchanged for paired evaluation. The
approved target architecture is approximately **11 text requests for a normal
five-stage case**: story architecture, story edit, mechanism planning, grouped
puzzle construction, grouped answer-blind puzzle review, five separate
investigation-scene requests, and a whole-drama continuity review. Selective
per-puzzle construction and blind review raises the five-stage plan to about
**19 requests** (`4 + 3N` for `N` stages, before repairs). This foundation
implements only the first two story requests; it does not claim to implement
or validate either full-pipeline request budget.

## Quotas, TTS, and readiness costs

The owner's AI Studio screenshots are the source of the project-specific
limits quoted here: **Gemini 3.5 Flash-Lite: 15 RPM, 250K input TPM, 500 RPD;
each displayed TTS model: 10 RPD**. These values are owner-reported, not read
from credentials or verified against a live project. Google documents
project-scoped RPM/TPM/RPD limits and publishes model-specific pricing and
structured-output support; the current references are
[Gemini 3.5 Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite),
[rate limits](https://ai.google.dev/gemini-api/docs/rate-limits),
[structured output](https://ai.google.dev/gemini-api/docs/generate-content/structured-output),
and [thinking configuration](https://ai.google.dev/gemini-api/docs/generate-content/thinking).
Confirm live project limits and billing eligibility in AI Studio before any
future live test or production release.

Text generation and speech synthesis use different models and quota pools.
The current production engine selects `gemini-3.8-flash-tts` and
`gemini-3.8-flash-lite-tts` as its fallback
(`mystery_phone/engine.py`). The 500 story-model RPD therefore does not imply
500 speech requests per day, nor does increasing text-model allowance make
pre-rendering viable. The foundation mode makes no TTS requests.

The current ordinary stage renderer synthesizes the Operator line separately
from the stage dialogue. On a successful primary-model path that is at least
two TTS requests per stage; a five-stage case therefore consumes at least ten
primary TTS requests just for its investigation recordings, before hints,
recaps, wrong-answer reactions, endings, callbacks, retries, or fallback
requests. One two-speaker dialogue may use the multi-speaker endpoint in one
request; larger casts may require one request per turn. The actual count
depends on cache hits, speaker count, fallback behavior, and which assets are
rendered.

The separate Christmas preparation path currently validates and stores 38
audio files. Inspection of its renderer shows a **minimum of 49 primary-model
TTS requests** on an all-success path: ten for five Operator-plus-dialogue
stage recordings, fifteen hints, five recaps, ten failure recordings, seven
reusable wrong-answer/control recordings, and two victory recordings. This is
a code-path estimate, not a live usage measurement. It exceeds the
owner-reported 10-RPD limit for one TTS model, and even the two configured
TTS models' combined displayed allowances would be insufficient for that
minimum in one day if the quotas apply as shown. This assignment does not
change Christmas preparation or assert that it will succeed under those
limits. TTS quota and the existing Christmas preparation path require explicit
owner investigation before an operational change.

Before deciding to pre-render every ordinary case, measure on the actual
project:

- TTS request count per case and per audio asset, split by primary model and
  fallback model, including failures and retry attempts.
- Cache hit/miss rates, successful asset-validation rates, and the number of
  regenerated assets after a targeted repair.
- End-to-end preparation duration and p50/p95 latency for both story and audio
  calls, including the configured inter-request delays.
- Required audio by playback state, peak daily number of simultaneous
  preparations, and actual per-model quota consumption and billing.

Do not silently exceed quotas, switch models, or start generation without an
approved request budget. Until measured and approved, full ordinary-case
pre-rendering is **not selected**.

## Proposed telephone acknowledgement and callback state machine

This is documentation only. No telephone, server, Home Assistant, Asterisk,
audio, or Christmas code is changed by Assignment 11A.

The player first hears a short acknowledgement from a **locally stored,
theme-appropriate Operator recording** after selecting an adventure. A small
library of reusable theme variants plus a general Operator fallback should be
prepared in advance. Selecting a game must not invoke live Gemini or TTS.
Accept the request only if a valid acknowledgement recording can be played;
otherwise use the validated general fallback. The acknowledgement confirms
the selection and explains that the player may hang up while preparation
continues.

| State | Required condition and transition |
| --- | --- |
| `IDLE` | No generation job is active. A valid selection and a playable local acknowledgement move to `ACKNOWLEDGING`. |
| `ACKNOWLEDGING` | Play the chosen local recording, without a Gemini request. After playback, persist the unique job ID and move to `QUEUED`. |
| `QUEUED` | The receiver may be replaced. A bounded background generation worker claims the job and moves it to `GENERATING`; it must not block the telephone audio worker. |
| `GENERATING` | Save each accepted, versioned artifact and manifest update. Stop on quota/auth/billing failure, cancellation, deadline, or exhausted bounded retries. |
| `VALIDATING` | Require local case-format checks and the approved independent-review policy. Any blocker prevents audio preparation and callback. |
| `PREPARING_AUDIO` | Render only the assets required by the owner-approved readiness policy. Verify manifest hashes, file format, duration, and readability; reuse valid cached assets. |
| `READY` | The complete case passes validation and every asset required by that policy is verified. Only this state may enqueue the game-ready callback. |
| `CALLBACK_PENDING` | Claim callback work atomically by job ID. A duplicate request or stale job cannot start another call. |
| `CALLING` | Use the existing authenticated one-time claim and positive handset-answer acknowledgement pattern. Do not play the adventure unless the current job's answer is confirmed. |
| `ACTIVE` / `PAUSED` | Store the approved case in the existing save envelope and preserve stage, lives, hint index, replay, and pause/resume behavior. Audio cache keys must include the approved content and voice-profile hashes. |
| `FAILED`, `CANCELLED`, `EXPIRED` | Terminal non-ready states. Do not place a game-ready callback. Report the safe status through the existing authorized status path; use only pre-recorded generic failure wording if a separately approved notification is later designed. |

The **audio-readiness policy is still a decision gate**. The most quota-cautious
candidate is to require all case/story/puzzle validation plus the first
playable stage and the necessary generic control/failure recordings before
callback, with later stage and optional response audio generated or retrieved
when needed. Full pre-rendering would instead require every asset promised by
the case to be complete before callback. Do not advertise one policy while
implementing the other. The 10-RPD TTS allowance makes full pre-rendering
unacceptable without measured quota increases, a budgeted alternative, or an
explicit owner-approved staged schedule.

Operational safeguards for a future implementation:

- Persist state transitions and artifact/asset hashes before advancing. Recheck
  cancellation and the job deadline between requests and asset renders.
- A cancellation invalidates the job ID so queued/stale work cannot call back.
  Stop before the next request, preserve approved artifacts for diagnosis, and
  clean only that run's temporary assets.
- On restart, verify the manifest and files before resuming from the last
  completed stage. Do not blindly replay a request whose network outcome is
  unknown; it may already have consumed quota. Mark it for bounded,
  owner-approved retry or reconciliation.
- A restart during `CALLBACK_PENDING` may requeue through the one-time claim.
  A restart during `CALLING` with unknown answer status must reconcile before
  another attempt; never risk a duplicate answered call.
- Enforce per-request timeout, whole-job deadline, retry cap, quota stop
  conditions, and an overall queue limit. Do not call back with a partial,
  stale, invalid, or audio-incomplete case.
- Keep ordinary generation/callback job state separate from Christmas
  scheduled-call status. Preserve existing Christmas preparation, answer
  acknowledgement, one-time call latch, cancellation, rehearsal, and schedule
  behavior; any adaptation needs its own review and tests.
- Keep current telephone controls and save semantics. Do not advance to a new
  stage until the existing game transition succeeds; replay must use a valid
  cache or current approved recording, and pause/resume must retain the exact
  case and progress.

Before building the telephone state machine, the owner must approve the audio
readiness policy and a TTS quota plan. Assignment 16 revised the next-phase
priority: the authoritative rehearsal findings, technical and creative
requirements, proposed assignments, and traceability now live in
[`DEVELOPMENT_BASELINE.md`](../DEVELOPMENT_BASELINE.md). Use that baseline for
sequencing. The existing experimental three-role pipeline is documented in
[`README.md`](README.md); this two-request story foundation is complementary
work, not the same pipeline or a production replacement. The five-role
pipeline must extend the existing experiments' artifacts and review gates,
and production-generator replacement remains blocked on comparative quality
testing and integration acceptance.
