# Assignment 18: ordinary call delivery reliability

This document describes ordinary-game call delivery in add-on version `0.1.7`.
It does not change or enable the separate Christmas calling workflow.
Assignment 25B adds dashboard-originated destinations; for its current
owner-only installation and acceptance instructions, use `INSTALLATION.md`.

## Root cause and physical handset limits

The previous `mystery-dial` flow submitted a game request and then let Asterisk
hang up the originating SIP call. Its one-second post-audio delay was not tied
to the player ending the call, so the callback could ring while the caller was
still holding the receiver. An Asterisk Hangup/AMI event reports a channel
ending; it does not, by itself, prove that a person replaced a handset.

The PAP2-NA and STP1960 combination has no independent hook-state signal
available to this add-on through the supported SIP/Asterisk configuration.
Linphone likewise reports that its SIP call ended, not why a person ended it.
The implementation therefore keeps the incoming SIP call open while audio is
prepared and correlates the disconnect by Asterisk channel unique ID, attaching
it to the job once that request is recorded. The add-on excludes its own marked
180-second timeout from callback eligibility. This is the safest practical
signal available without PAP2-specific interfaces, firmware changes, new
hardware, or an external service. It is not proof of physical receiver state
or attentive listening. Unexpected server-side termination outside the
explicit timeout path cannot be distinguished reliably from a caller-side
disconnect; this remains a limitation.

The originating call has a bounded 180-second wait. If it remains connected,
Asterisk reports it as expired and no callback is scheduled. The add-on also
expires an unconfirmed origin after 180 seconds, so a lost timeout webhook
cannot leave gameplay waiting indefinitely. Audio preparation and the
five-second safety timer run independently. The timer begins only after a
correlated caller disconnect, so a callback is eligible only after both the
validated recording and the full configurable delay (default five seconds)
are ready. If audio takes longer than five seconds to prepare, no additional
five-second wait is added.

## Delivery journal and event meanings

Each ordinary delivery is persisted in `/data/delivery_attempts.json`. The
random 12-digit job ID identifies the recording; a separate random attempt ID
prevents replaying an old request; and a gameplay transition ID links gameplay
audio to the exact saved transition. The journal also stores the originating
channel, recording category, current case/stage snapshot, timestamps, fallback
flag, and ordered event history. It contains no answer text or credentials.
The dialplan's own `NoOp` does not print entered digits. Asterisk's standard
verbose dialplan output may still show the matched extension; avoid enabling
verbose/debug SIP logging during private playtests if dial-code secrecy matters.

The supported lifecycle is:

| State/event | Meaning |
| --- | --- |
| `queued` | The authenticated dial request has a job and originating channel. |
| `audio_prepared` | A valid Asterisk WAV is retained and delivery metadata is recorded. |
| `ready_webhook_dispatching` | The add-on is asking Home Assistant to start its ready automation. |
| `ready_webhook_accepted` / `ready_webhook_failed` | Home Assistant's webhook returned success / did not return success. Neither proves a call occurred. |
| `origination_claimed` | Home Assistant atomically claimed the one allowed origination for this attempt. |
| `origination_requested` | Home Assistant asked the Asterisk integration to Originate. Its service response does not confirm that Asterisk accepted the request. |
| `ringing` | Supported for authenticated reports, but not emitted by this Home Assistant integration because it does not expose a per-call ringing event here. |
| `answered` | Asterisk entered the called-party playback handler. |
| `playback_started` | Asterisk began the prepared recording. |
| `playback_completed` | Asterisk reported `PLAYBACKSTATUS=SUCCESS` for that recording. This is not evidence that a person listened or understood it. |
| `playback_failed`, `playback_interrupted` | Asterisk reported failed playback, or the call ended after playback started but before successful completion. |
| `busy`, `unanswered`, `unavailable`, `unregistered`, `unreachable`, `origination_failed` | Asterisk's dial result or callback path reported a busy endpoint, no answer, an unregistered endpoint, an unreachable endpoint, or failed/stale origination. |
| `cancelled`, `expired`, `audio_preparation_failed` | The attempt was explicitly stopped, exceeded a bounded window, or could not produce valid audio. |

Authenticated delivery claims, validation requests, and delivery-outcome
events require the configured bearer request token, job ID, attempt ID, and
matching transition ID (empty only for non-game audio). Origin-call events use
the same token and the exact Asterisk channel unique ID captured at dial time.
The caller-hangup event is correlated by channel ID, not by parsing the `/dial`
response; if it arrives before the job exists, a bounded journal entry is
attached when that request creates the job. The dialplan retries a missing
event acknowledgement at most three times, while the add-on's 180-second
origin timeout is the fail-closed fallback. The response body preserves the
12-digit job ID as text, so leading zeroes are not lost. Identifiers and event
order are validated; unknown and superseded attempts are rejected. Duplicate
events are idempotent and terminal outcomes cannot regress. Gameplay state is
updated only if the transition and attempt are still current. The Christmas
claim and answer endpoints retain their separate existing single-use
safeguards.

## Asterisk and Home Assistant integration verification

The add-on writes each numbered recording to
`engine.MEDIA_DIR/<job_id>.wav`; with the production media mapping this is
`/media/asterisk/mystery_phone/<12-digit-job-id>.wav`. Asterisk's ordinary
playback path must therefore be
`Playback(/media/asterisk/mystery_phone/${MYSTERY_JOB})`. Asterisk adds the
audio format extension when resolving `Playback`; the existing Christmas path
remains `Playback(/media/asterisk/mystery_phone/${EXTEN})`.

The Home Assistant AMI `Originate` action first creates
`Local/<job_id>@mystery-callback/n`. The `Local` channel executes the single
ordinary callback route, which validates the attempt and calls the allowlisted
`PJSIP/${MYSTERY_SAFE_DESTINATION}` extension supplied in the delivery IDs.
AMI's `Context`/`Exten`/`Priority` is its separate post-answer dialplan target;
pointing it back to `mystery-callback` could enter the callback route again.
It now targets `mystery-callback-post-answer`, which only keeps the Local leg
waiting (bounded to 600 seconds) for the callback route to finish, then hangs
up. It cannot run another `Dial` or initiate another call. The `/n` modifier
prevents Local-channel optimization; it does not itself prevent repeat routing.

The `Dial` `U()` handler runs on the called channel after answer but before
bridging. In Asterisk 20, `U(context^arg1^arg2^arg3)` starts the subroutine at
the context's `s,1`; its implementation passes the remaining caret-separated
values to Gosub as arguments, which Gosub exposes in order as `ARG1`, `ARG2`,
and `ARG3`. The dialplan therefore uses
`U(mystery-callback-play^${EXTEN}^${MYSTERY_ATTEMPT_ID}^${MYSTERY_TRANSITION_ID})`
to supply the job, attempt, and transition IDs without relying on inherited
variable scope. Successful playback is reported only when
`PLAYBACKSTATUS=SUCCESS`. `GOSUB_RESULT=ABORT` then hangs up both legs before
they can bridge; the called-channel hangup handler reports
interruption/failure only while no terminal playback outcome has been set.
Busy, unanswered, unavailable, and other failed dial results remain mapped
separately. If an HTTP outcome acknowledgement fails, the attempt remains
non-successful and expires into player-requested recovery; an AMI service
error after `origination_requested` is likewise bounded by the 12-minute
active-call expiry. One claimed attempt can issue only one AMI Originate.

The exact `extensions.conf` was loaded by `pbx_config` in an isolated Asterisk
20.21.0 process, and `dialplan show` confirmed the callback and post-answer
contexts parsed. The image reported no loaded `chan_local` module, so it could
not exercise an AMI Local-channel call end to end. Deployment-specific AMI
integration, dial results, audio access, and actual handset behavior remain
unverified; no live Home Assistant or Asterisk system was accessed.

## Duplicate prevention, retries, and recovery

- Audio is never regenerated solely because a prepared callback fails. The
  transaction commits only after its intended recording is retained; narrative
  and ending recordings remain available for recovery.
- A ready-webhook retry or duplicate Home Assistant automation can claim an
  attempt only once. The journal rejects concurrent callback claims.
- A ready callback expires if it is not claimed within 12 minutes of dispatch.
  An uncompleted callback expires no later than 12 minutes after origination is
  requested. An unclaimed origination claim expires after 30 seconds.
- The ordinary flow makes **no automatic telephone retries**. Busy, unanswered,
  unavailable, interrupted, and failed playback outcomes leave the recording
  available for player-requested recovery; they do not consume another life or
  hint. Repeated unsolicited ringing is therefore avoided.
- `0202` creates a separately tracked explicit replay attempt for the retained
  meaningful recording. `0505` creates a separately tracked current-stage
  recovery attempt. Neither regenerates a story or changes a life/hint count
  merely to retry a delivery.
- A newly current gameplay transition or new case makes an older callback
  ineligible. A stale event cannot update a newer transition. Existing
  Assignment 17 answer retries, safe give-up (`9999`), and new-case escape
  remain available. When an unresolved transition blocks a different action,
  the engine returns specific recovery guidance rather than claiming Gemini is
  unavailable.
- On add-on restart, unresolved delivery attempts are cancelled or expired and
  timers are not reconstructed. Retained audio and journal metadata remain
  available for a player-requested recovery; startup never originates a call.
  An attempt interrupted after Originate may have reached the phone before the
  restart, so it is recorded as expired and is not automatically repeated.
- The existing ready webhook uses a bounded HTTP retry for transport/response
  failures. A 2xx response only means Home Assistant accepted the webhook; it
  is not a delivery acknowledgement.

## Assignment 25B dashboard-originated delivery

The browser selects one of three explicit destinations: Home Assistant visual
playback, Linphone, or the physical telephone. The visual player is served by
the existing local authenticated ingress and uses the same prepared game
engine; it does not depend on either SIP endpoint or the Linksys/PAP2. The
incoming Home Assistant screen reserves a 90-second one-use visual claim;
Answer claims it before starting/resuming the game, while Decline, cancel,
expiry, and duplicate Answer are persisted and idempotent. Local browser
ringtone generation is best-effort; visible controls remain usable if browser
audio is blocked.

Telephone choices create `dashboard_originated` attempts only through the
authenticated same-origin dashboard API. They have no originating Asterisk
channel and are not permitted to fabricate one. The server requires the
dashboard-delivery option, a current pinned game transaction, destination
identity and extension matching the configured allowlist, and the same
expiring one-use origination claim. This path does not skip any prerequisite
for `telephone_originated` or `linphone_originated`: those continue to require
their correlated SIP origin channel, recorded disconnect, and handset safety
delay. Scheduled-authorized delivery remains disabled.

`physical_telephone_extension` defaults to `8000` for compatibility with the
previous checked-in dialplan, but this is not proof of the owner's live PJSIP
extension. `linphone_extension` is blank by default; the owner must select a
distinct local extension after reviewing the actual Asterisk endpoint
configuration. No Linphone identity, SIP secret, AMI credential, bearer token,
or webhook ID is stored in browser code. Reachability is reported as unknown
until an endpoint outcome is observed. Acknowledged webhook/Originate requests
do not prove ringing; playback completion does not prove listening.

The caller explicitly chooses the destination; busy, unanswered, declined,
unreachable, origination failure, interrupted playback, expiry, and
cancellation remain distinct. An uncertain attempt is not automatically
repeated and failure never silently redirects to another endpoint. Paused
transport changes keep the same adventure revision, transaction, puzzle,
lives, and hints; prior transport authority is revoked before a new telephone
claim. Failure leaves the shared game save recoverable, with diagnostics and
explicit owner recovery controls.

The local Windows preview uses dummy extension values and a controlled
dispatcher. It cannot reach Asterisk and labels telephone statuses as
simulated. No actual Home Assistant installation, SIP registration, live call,
Android Companion App background behavior, or owner hardware handover is
verified by this repository test path. See `INSTALLATION.md` for preflight and
manual stages.

## Optional owner-facing failure handoff

`owner_failure_notifications_enabled` defaults to `false`. When an owner
explicitly enables it after installing the matching Home Assistant automation,
the existing local-only webhook can also create one persistent Home Assistant
notification when adventure/audio preparation needs the offline fallback or
cannot produce a callback, and when Asterisk reports a failed, busy,
unanswered, unavailable, or timed-out callback. The notice contains only a safe
processing-stage identifier, a normalized failure category, whether the
callback is pending or failed, and a manual next action; it contains no answer,
story text, profile data, credential, or provider response. A stable
notification ID updates the same notice on duplicate/repeated handoffs. A
failure-only handoff sets `callback_requested: false`, so it cannot start a
telephone call. Successful preparation and playback send no failure notice,
and no paid request or callback is retried by this feature. Failure handoffs
include whether generation recovery was attempted and a local progress-report
reference; the message does not include story content, answers, or provider
response bodies.

An optional Home Assistant Companion App route is also available and defaults
off. The owner must first identify the actual `notify.mobile_app_*` service
created by their Companion App device and enter that exact service in the
add-on's `owner_mobile_notification_service` option; an optional owner-chosen
target can be entered in `owner_mobile_notification_target`. Do not guess or
copy a service name from another Home Assistant installation. Enabling
`owner_mobile_notifications_enabled` also requires the persistent failure
handoff to be enabled. The automation sends the same spoiler-free outcome,
uses a stable notification tag for deduplication, and marks notification
actions `continue_on_error` so a mobile-service failure cannot block the
callback action or alter gameplay. Both routes remain disabled until the owner
reviews and approves the deployment configuration.

If Home Assistant is unavailable, the handoff itself can fail; the delivery
journal retains the audio-preparation or webhook-failure outcome, but a
Home-Assistant notification cannot be guaranteed while that service is
unreachable. Keep the option disabled unless the matching automation has been
reviewed and the owner has approved deployment. This feature was tested only
with a mocked webhook and was not enabled or exercised against Home Assistant.

Legacy Asterisk dial requests without `origin_channel_id` now fail closed with
HTTP 409. Do not upgrade the add-on alone while leaving the old dialplan or
Home Assistant script in place: the callback will be withheld, rather than
falling back to the unsafe one-second behavior. Use the coordinated manual
deployment and rollback steps in [`INSTALLATION.md`](INSTALLATION.md).

## Manual deployment checklist

No live Home Assistant, Asterisk, add-on, or telephone configuration was
changed for this assignment. Apply these steps only after reviewing and
approving the pull request:

1. Back up the add-on options, Home Assistant `configuration.yaml`,
   `secrets.yaml`, ordinary webhook automation and ring script, and the full
   Asterisk custom dialplan. Do not include credentials in a backup committed
   to this repository. Disable the ordinary ready-webhook automation during
   the coordinated change and ensure no call is in progress.
2. Keep the existing random `request_token`, `mystery_phone_authorization`
   secret, Asterisk `MYSTERY_PHONE_TOKEN`, and separate webhook ID. They must
   continue to match their current consumers; do not copy real values into the
   repository. Add or retain `handset_safety_delay_seconds: 5` in add-on
   options (valid range: 5–120 seconds). Leave
   `owner_failure_notifications_enabled: false` unless the owner separately
   approves the persistent Home Assistant notification handoff and its matching
   automation. Keep `owner_mobile_notifications_enabled: false` unless the
   owner has also configured and verified their own Companion App service and
   optional target.
3. Merge the `mystery_phone_delivery_claim` and
   `mystery_phone_delivery_event` REST commands from
   `configuration_snippet.yaml` into Home Assistant's existing
   `rest_command:` section, using the existing HA LAN address and
   `!secret mystery_phone_authorization`. Preserve other REST commands and all
   Christmas entries.
4. Update the ordinary `mystery_phone_automation.yaml` and
   `ring_mystery_phone.yaml` using Home Assistant's YAML editors. The ordinary
   branch must pass job, attempt, and transition IDs; claim before Originate;
   record `origination_requested`; and originate only after a successful
   claim. Preserve `Context: mystery-callback-post-answer` so AMI cannot
   re-enter callback routing. Keep the configured webhook ID and `local_only:
   true`. Do not change the Christmas automation or ring scripts.
5. Merge the ordinary contexts from this repository's `extensions.conf`:
   `[mystery-dial]`, `[mystery-callback]`,
   `[mystery-callback-post-answer]`, `[mystery-callback-play]`, and
   `[mystery-callback-hangup]`. Keep unrelated and Christmas contexts. Set
   the existing phone endpoint to context `mystery-dial`, keep its registered
   destination at `PJSIP/8000`, and ensure Asterisk's `CURL()` function is
   available. Leave `MYSTERY_PHONE_TOKEN` equal to the existing add-on request
   token.
6. Use Home Assistant's configuration check, then reload or restart Home
   Assistant as required for `rest_command:` changes and reload the edited
   scripts/automation. Reload or restart Asterisk so the custom dialplan is
   active. Only after the HA and Asterisk changes are ready, update the add-on
   to `0.1.7`, preserving its data, `init: false`, and existing options; then
   restart it. Confirm the add-on's `/health` endpoint and logs without
   submitting `/dial`, running Originate, or placing a test call.
7. Re-enable the ordinary webhook automation only after the coordinated
   configuration is verified. Keep both Christmas schedules disabled. Any
   private live telephone rehearsal is a separate owner-approved activity.

### Rollback

Disable the ordinary ready-webhook automation first and wait for any active
call to end. Restore the backed-up Asterisk dialplan and endpoint context,
Home Assistant REST commands/scripts/automation, and then the previously
approved add-on version as a coordinated set. Restart/reload the services
needed to apply those backups. Preserve the add-on data directory and
`/media/asterisk` recordings; do not uninstall the add-on, delete game saves,
or enable Christmas schedules. The old add-on and old dialplan must be restored
together because their webhook payload and origin-tracking expectations differ.

## Private mobile playtesting

For Linphone, register the existing SIP extension `8000` on the same local SIP
infrastructure and use the existing four-digit dial codes. Disconnect or
unregister the PAP2 before registering Linphone; never register both devices
as extension `8000` simultaneously. To switch back, unregister Linphone first,
then reconnect/register the PAP2 and verify that only it owns `8000`. Do not
change game state, create a second player/session, expose SIP credentials in
repository files, or reconnect the surprise telephone except for a separately
approved rehearsal.

The same callback timing limitation applies to both devices: the signal is
that the SIP call ended, not verified handset-hook state.
