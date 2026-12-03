# Ordinary gameplay recovery

## Confirmed failure mechanism

The individual rehearsal incident is not reconstructed from logs in this checkout.
The underlying failure path is confirmed in the previous engine behavior: an answer
advanced and saved `current_stage` (or consumed a hint/life) before rendering the
next response; terminal paths cleared `case_state.json` before rendering an ending.
If TTS then timed out, retrying the answer was evaluated against the new stage. The
worker also copied its prerecorded unavailable message to `last_call.wav`, replacing
the only replay copy of the preceding narrative. The regression tests inject these
provider failures offline and assert the committed state and recording remain
recoverable.

The assignment names `DEVELOPMENT_BASELINE.md` as the authoritative rehearsal
record, but that file is not present or tracked in this checkout. This implementation
uses the requirements supplied with Assignment 17; the physical incident details
remain unverified.

## Persistence and recovery

Ordinary progression uses the existing atomic `case_state.json` write rather than a
database, new service, or schema migration. Before an action that changes game
progress, the engine saves a `pending_transition` alongside the still-committed
state. It identifies the action, case and source stage, intended state updates,
prepared-audio recipe, transition ID, phase, and current job ID. Answer and story
data remain private in the existing save and are not written to operational logs.

The engine renders the exact pending action to a transition-ID WAV, validates the
mono 8 kHz PCM recording, and atomically retains it before committing state. Only
then are stage, hint, life, pause, or terminal fields updated. Correct-answer
recordings are retained by solved stage so a repeated accepted answer can replay
its intended transition without being charged as a wrong answer. The engine is
serialized by the existing queue and also protects its state transition path with a
process-local lock.

On restart, a pending transition with a valid retained WAV is committed locally.
This recovery never queues a telephone call or sends a webhook. If no valid WAV
exists, the committed state is left unchanged; the next dial retries the saved
action and its original audio recipe instead of generating another case or choosing
a different ending. While a transition is pending, the first dial request recovers
that transition and defers any different requested action; the caller can dial the
new action again after recovery. A crash during rendering leaves only an incomplete
temporary file, which is discarded on retry. A crash after the WAV rename but
before the state commit reuses the validated recording. Terminal success and failure are
saved as inactive terminal states with their ending audio retained; starting a new
case can replace that save only as an explicit new-game request.

Old valid saves continue to load without conversion. New transaction fields are
optional and are added when the existing game next changes state. There is no
separate migration step or versioned schema requirement.

## Audio replay and delivery

`last_call.wav` remains the latest meaningful recording. `last_notification.wav`
holds the latest generic technical message, and numbered job WAVs continue to hold
the exact audio prepared for a job under the existing retention policy. The
technical fallback does not overwrite the narrative replay. Dial `0202` replays
the meaningful last recording; if it is missing or is the old unavailable
recording, the current stage can be rendered again from the saved case and stage
audio cache. Dial `0505` also remains the explicit current-stage replay.

The persisted transition metadata separates `requested` / `audio_prepared` work,
`state_committed`, job ID, and `notification_status`. The worker records whether
Home Assistant accepted or failed the ready webhook and whether it used a
technical fallback. A webhook 2xx is not evidence that the phone rang or the
recording was heard; the log explicitly reports handset acknowledgement as
unknown. If a committed job has no recorded webhook outcome, its webhook failed,
or it delivered only a technical fallback, the next explicit dial replays the
retained gameplay recording and defers the requested new action. Restart alone
never initiates a call. Correct-answer retries are idempotent after commitment.
An unresolved hint or incorrect-answer notification can replay its retained
response; new, distinct incorrect answers continue to consume lives normally.

Assignment 18 can correlate its handset-aware delivery lifecycle using the
persisted `transition_id`, `notification_job_id` / job ID, `phase`, and
`notification_status`. It should add a separate delivery/acknowledgement state
keyed by both transition and job, treat duplicate callbacks idempotently, and
bound any callback retries. It must not reinterpret webhook acceptance as an
answer acknowledgement. These foundations do not implement AMI event
coordination, handset timing, callback acknowledgement, or automatic call retries.

## Christmas and operational boundaries

Christmas continues to use its separately prepared, validated offline assets and
existing status/claim safeguards. Its game actions do not use the ordinary
transition journal. Shared WAV validation is stricter for newly rendered ordinary
calls; no Christmas schedule, claim, retry, or restart policy is enabled or changed.

The restart hook only recovers locally retained ordinary audio and does not place
calls. This change has not been installed or tested against a live Home Assistant,
Asterisk service, Gemini account, or telephone. Existing unavailable recordings
that already replaced a narrative before this version cannot restore that lost
recording; an active saved case can render its current stage again.
