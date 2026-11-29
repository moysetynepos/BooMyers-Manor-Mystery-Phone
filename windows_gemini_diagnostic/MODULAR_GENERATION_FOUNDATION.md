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

Local validation checks the ledger against the fact catalog, prevents a later
fact from appearing in an earlier stage's player knowledge, verifies every
fact reference, and requires each discovery to be withheld until its answer.
These checks enforce chronology declarations and reference integrity; they
cannot determine whether a story is emotionally compelling or whether a
character would plausibly know a fact.

### Structured-output HTTP 400 investigation

The first live Story Architect request returned HTTP 400 before producing a
response. Its saved report records only the status and the safe category
`http_error`; the API error body is deliberately not retained, so the exact
server diagnostic is unavailable.

The request uses the documented `generateContent` REST shape:
`contents` plus `generationConfig.responseMimeType` set to
`application/json`, `generationConfig.thinkingConfig.thinkingLevel` set to
`high`, and `generationConfig.responseJsonSchema`. The API key is sent in the
`x-goog-api-key` header, not the URL. The existing diagnostic's successful
High-thinking requests use the same endpoint, JSON mode, and thinking
configuration; the new response schema is the relevant request difference.
Google's current model and structured-output documentation lists Gemini 3.5
Flash-Lite as supporting both structured outputs and thinking.

The strongest evidence points to schema-compilation complexity, not an
unsupported keyword or request-body shape. The original response schema used
three `maxItems: 50` constraints, including bounds inside the five-stage
knowledge ledger. Google documents `maxItems` as supported, but warns that
very large or deeply nested schemas can fail with HTTP 400 and specifically
calls out large array bounds, especially in nested arrays, as a complexity
risk. The diagnostic now omits those three large bounds from the API response
schema. Deterministic local story validation still enforces the original
6-to-50 story-fact range and exact consistency of the knowledge-ledger lists;
no local acceptance rule was relaxed.

This is an evidence-backed diagnosis, not a confirmed reading of Google's
error message. No live retry was made. A subsequent owner-approved Windows
run is needed to verify that this reduced schema is accepted by the actual
project and endpoint. Failures continue to save only fixed error categories
and status metadata; credentials, prompts, and raw response bodies remain
absent from reports.

Retest in Windows Command Prompt from this directory:

```text
py -3 diagnostic.py --story-foundation-35-flash-lite --theme "Save Santa and the Mischief Cats" --difficulty 3
```

Official references:
[Gemini 3.5 Flash-Lite capabilities](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite),
[structured outputs and supported schema subset](https://ai.google.dev/gemini-api/docs/generate-content/structured-output),
and [thinking configuration](https://ai.google.dev/gemini-api/docs/generate-content/thinking).

The independent editor receives the validated story bible and may return only
versioned issues. Each issue has a category, severity, concrete observation,
narrative impact, JSON Pointer source paths, and related fact IDs. Local
validation confirms the paths and IDs exist. The response schema has no
replacement-text or rewrite field, and the editor prompt expressly forbids
rewriting or scoring the story. Its report is saved separately; the
story-bible artifact is not mutated.

## Artifacts and dependency tracking

Generated artifacts are written only under the standalone diagnostic's
Git-ignored `diagnostic_output` folder. Each story or review file uses the
versioned envelope in `schemas/artifact_envelope.v1.json`; the separate local
manifest follows `schemas/artifact_manifest.v1.json`. The manifest records
schema version, run ID, model/thinking metadata, relative artifact filenames,
SHA-256 hashes, dependency hashes, node statuses, and pending owner approval.
It does not contain API keys, prompts, HTTP headers, or generated story text.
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
job runner. The current mode creates a unique run, persists validated
intermediates, and stops for owner review. It does not expose a command for
editing an artifact, recording human approval, resuming a partial run, or
repairing downstream artifacts.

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
Repairs should modify only an explicitly rejected artifact and invalidate
only its dependants.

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
readiness policy and a TTS quota plan. Before moving beyond this foundation,
the next assignment should add mechanism planning, grouped puzzle
construction, and a genuinely answer-blind review with targeted repair,
using the accepted story artifact and dependency manifest while retaining the
three-request baseline for paired tests.
