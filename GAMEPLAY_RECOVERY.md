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

`DEVELOPMENT_BASELINE.md` is now present on `main` following Assignment 16 PR #30
and is the authoritative owner-reported rehearsal record and requirements
baseline. It distinguishes confirmed observations from the unverified
reconstruction of the individual 4260 timeout incident. This recovery work
addresses the confirmed state-before-audio weakness without claiming to prove
the exact cause of that call.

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
exists, the committed state is left unchanged; a caller's repeat of the same
action retries the saved transition ID and original audio recipe rather than
generating another case or choosing a different ending. A transition that has
already failed audio preparation can be superseded by an explicit give-up or
new-case request, or by a safe control/replay action; its metadata and any
prepared recording are archived before the new action is applied. If the
transition's recording is already prepared, it is committed before another
action is handled, so a ready ending or clue is not discarded. New-case
generation does not replace the previous save until generation succeeds, and
any unresolved recording archive is carried into the new save.

Assignment 22 extends the pending audio recipe with deterministic local cue
snapshots and the mix settings in effect when the transition was requested.
Asset IDs, revisions, content hashes, and telephone derivatives are pinned
before rendering; prior asset revisions remain available so restart recovery
does not silently select a replacement. Optional missing cues are skipped and
the dialogue remains usable. A required count-based sound clue instead uses
its authored spoken recovery if its asset or mix fails. This layer makes no
additional text request and leaves the existing dialogue cache and transaction
ordering intact. See [`AUDIO_PRODUCTION.md`](AUDIO_PRODUCTION.md) for asset
management, mixing, bounds, and storage.

A repeat of the exact pending action retries the same transition ID and recipe.
For a pending correct answer, a different numeric guess is deferred without a
life deduction; it cannot turn that already accepted answer into a wrong guess.
If a safe action archived the pending answer, entering that answer again in the
same case and stage restores the original pending transition and retained audio.
After a prior preparation failure, non-answer actions can escape the pending
transition without regenerating it; genuinely incorrect guesses against a
committed stage still use the existing life rules. A crash during rendering
leaves only an incomplete temporary file, which is discarded on retry. A crash
after the WAV rename but before the state commit reuses the validated recording.
Terminal success and failure are saved as inactive terminal states with their
ending audio retained; starting a new case can replace that save only as an
explicit new-game request.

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
audio cache. Dial `0505` remains the explicit current-stage recovery command,
including when the latest committed transition has an unresolved notification.

The persisted transition metadata separates `requested` / `audio_prepared` work,
`state_committed`, job ID, notification outcome, and a bounded recovery replay
count. Automatic notification recovery applies only to transitions associated
with a valid job ID (or a known technical fallback); direct local operations
without a telephone job are not treated as an unresolved call. The worker
records whether Home Assistant accepted or failed the ready webhook and whether
it used a technical fallback. A webhook 2xx is not evidence that the phone rang
or the recording was heard; handset acknowledgement remains unknown.

For each committed transition with an unresolved notification, at most one
automatic replay can defer a subsequent ordinary action. Later actions proceed
instead of being replayed forever. Explicit `0202`, current-stage `0505`,
give-up `9999`, and new-case requests bypass that automatic deferral. A
committed unresolved transition's narrative WAV is retained in the recovery
archive rather than deleted when a later transition commits or a new case is
started. A same-code retry of the immediately preceding unresolved correct
answer, hint, or incorrect-answer response replays that exact response without
duplicate progression or life loss. Older accepted answers are not searched
during ordinary input handling, so an obsolete answer is evaluated against the
current stage. Restart alone never initiates a call.

Notification updates are serialized with gameplay state writes. Only the exact
currently pending or committed transition/job pair can update status; superseded
job IDs are ignored, identical updates are no-ops, and `webhook_accepted` cannot
be regressed by a later failure for the same job. A later successful webhook
result may resolve an earlier failed result for the same current job.

Assignment 18 adds a separate persisted delivery-attempt journal in
`/data/delivery_attempts.json`, keyed by job ID and random attempt ID and linked
to the source `transition_id` when the recording is gameplay-related. It records
audio preparation, Home Assistant webhook acceptance, one-time origination
claim/request, and observable Asterisk answer and playback outcomes. Explicit
`0202`, `0505`, and technical-notification deliveries receive their own attempt
records even when they do not create a gameplay transition. Duplicate events
are idempotent, event order is checked, and an event can update gameplay state
only while its job and transition remain current.

The webhook remains only a notification boundary. Asterisk playback completion
is reported only when `PLAYBACKSTATUS=SUCCESS`; it proves that Asterisk finished
the file, not that a person listened attentively or understood it. The regular
call stays open while audio is prepared; a channel-correlated disconnect and a
configurable minimum five-second delay are required before the callback is
eligible. The physical receiver hook state is unavailable through the PAP2-NA
or SIP/Linphone interface, so this is a conservative caller-disconnect signal,
not physical handset confirmation.

No automatic ordinary telephone retries are added. Failed or missed delivery
retains the recording and recovery controls, while duplicate ready webhooks
cannot claim a second Originate. Explicit replay and current-stage recovery
create new attempts for retained audio. A new transition or case invalidates
stale callback work. On restart, unresolved delivery is cancelled or expired
without recreating timers or initiating calls. Deployment, authentication,
bounded waits, legacy fail-closed behavior, and rollback are documented in
[`DELIVERY_RELIABILITY.md`](DELIVERY_RELIABILITY.md) and
[`INSTALLATION.md`](INSTALLATION.md).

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
