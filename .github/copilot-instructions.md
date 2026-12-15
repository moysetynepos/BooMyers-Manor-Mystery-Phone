# Repository development standards

## Current product architecture

[`DEVELOPMENT_BASELINE.md`](../DEVELOPMENT_BASELINE.md) is the authoritative
project specification. Normal gameplay is prepared-adventure-only: use
reviewed, validated local packages through the existing transactional engine.
Never route ordinary play, hints, wrong-answer reactions, transitions,
recaps, endings, pause/resume, or missing-content paths to a provider. Live
generation and synthesis are retained only as disabled-by-default experimental
or advance-production tooling.

Keep package schemas, import validation, registry revisions, and readiness
states explicit and fail closed. Never replace a valid revision after a failed
import; pin active games to their selected revision; keep special events
inactive unless a separately approved readiness phase explicitly activates
them. Preserve existing Asterisk/DeliveryJournal safeguards and do not make
live calls, paid requests, Home Assistant changes, deployments, or Christmas
automation changes during development. Assignment 25's authenticated responsive
interface uses the existing registry, pinned revisions, transactional engine,
and ingress; do not introduce a second game engine, native Android application,
or browser-visible service credentials.
Reuse the permanent responsive frontend and interaction requirements in
`DEVELOPMENT_BASELINE.md` for all dashboard and player changes.

Assignment 25B supports three separately selected transports over that same
engine: Home Assistant visual playback, an independent Linphone SIP endpoint,
and the existing physical telephone. Mobile gameplay must remain functional
with the Linksys/PAP2 unplugged. Keep Linphone and physical SIP identities and
extensions distinct; the Linphone extension stays unset until owner preflight.
Never equate configured with reachable: unknown endpoint status must remain
unknown. Keep telephone origination disabled by default, enforce server-side
destination allowlists, and preserve destination-aware callbacks and the
existing physical-call channel/hangup/safety-delay safeguards. Dashboard
origination has a separate authenticated initiation type and must not invent
an originating channel or bypass telephone-originated prerequisites.

Use the common durable delivery state and diagnostics for every transport.
Only explicitly selected, prepared local content may be delivered; ordinary
play, hints, reactions, transitions, recaps, endings, and transport changes
must remain provider-free. Require a safe pause before switching transports,
preserve the pinned revision and complete puzzle state, revoke prior transport
authority, and reject concurrent or replayed actions. Never automatically
redial an uncertain attempt or silently redirect to another destination.
Keep the Home Assistant incoming-call presentation custom and accessible, with
local ringtone start/stop and visible controls if browser audio is blocked.
Do not claim Android background or lock-screen reliability without owner device
acceptance. The Windows preview must be loopback-only, visibly simulated, and
incapable of real telephone calls. Scheduled delivery remains disabled future
compatibility only.

The current theme profile and historical dial assignments remain stable.
Theme 24 (`league_of_gentlemen_psychoville`) covers *The League of Gentlemen*
and *Psychoville* only; *Inside No. 9* is permanently excluded, with no
crossover. Theme 24 is retired and reserved, as are themes 12, 21, 26, and 35;
none may be normally selectable, included in Random Surprise, or have its dial
reassigned. Historical profiles and archived recordings remain available for
owner review and cleanup.
Assignment 25C is complete and accepted. Assignment 26 is now the active scope:
implement reviewed authored-script batch audio production and deterministic
five-layer mixing for Windows 11 and Home Assistant, reusing the existing
prepared-adventure engine, package validation, and local audio library. Keep
the large adventure library, advanced archive/deletion workflows, and
Christmas story content deferred.

Whenever completing an assignment, ensure `mystery_phone/config.yaml` receives
a patch version bump for its release. The main-branch add-on version workflow
may perform the bump automatically; verify whether the assignment commit
already changed the version before making a manual bump, and never double-bump.
Every add-on version bump must also add a concise, plain-English release entry
for that version to `mystery_phone/CHANGELOG.md`.

Ordinary gameplay in `mystery_phone/engine.py` remains 100% prepared-only and
offline, with zero runtime AI/TTS or provider calls. Assignment 26 provider use
is advance-production tooling only and requires explicit, bounded spend
authorization; never make paid requests or live calls during development, alter
the owner's Home Assistant installation, or activate Christmas schedules.
Christmas Eve 2026 content remains secret and its special must stay
`awaiting_explicit_publication` with `initial_state: false` until separately
rehearsed and owner-approved. Keep Kore exclusive to characters with
`role == "operator"`. Never automatically retry a billing-uncertain request
(including HTTP 408/504, socket timeouts, resets after send, or incomplete
streams), and never expose secrets or puzzle answers in logs, UI payloads, or
reports.

Assignment 25C prioritizes the Home Assistant visual player for mobile,
the existing Asterisk/Linksys telephone for traditional calls, optional
Linphone, and optional Tailscale. Remote gameplay must use authenticated Home
Assistant Cloud/ingress access and remain independent of Linphone, Linksys, and
VPN connectivity. Do not hard-code local addresses or ingress session tokens.
Assignment 25C-A source supports an opt-in Companion App notification handoff
using the explicitly configured `notify.mobile_app_*` target and
`mystery_phone_automation.yaml`. The spoiler-free tap link uses the fixed
relative ingress path and a random, expiring, single-use reference; only its
digest is persisted, and opening it never starts gameplay. Answer remains an
explicit in-app action. The option defaults off. A webhook acknowledgement is
not evidence of device delivery, opening, answering, or playback. Android
channel sounds and notification permission are owner/device configuration; a
Home Assistant audio file does not automatically become a notification sound.
When Companion App notifications are enabled, suppress browser ringtone to
avoid double ringing. Do not claim background or locked-screen reliability
until actual owner-device acceptance.

Silent Test Mode is volatile and resets off at startup. Restrict its delivery
to the deterministic non-spoiler fixture at its verified revision/content
hash, block all telephone origination and browser ringtone while enabled, and
cancel unanswered test deliveries when it is explicitly disabled. Its optional
owner-targeted notification uses a separate low-importance test channel; the
owner must set that Android channel to silent before testing. Reject mode
activation while any adventure is active or paused, telephone work is queued,
or Christmas telephone delivery is active. Never use it to test or activate
Christmas content.

The Asterisk integration is isolated in a separate add-on. Do not bypass
Supervisor boundaries, edit sibling add-on files, or claim managed updates
without a supported Asterisk-side include and backup/conflict/validation/
rollback workflow. The published add-on docs describe root-level-only custom
file linking and an Asterisk-owned `startup.sh`; BooMyers currently has no
supported cross-add-on API or write permission. Treat installed compatibility
as unknown until verified. Production
download regressions must run inside the built add-on image through an
ingress-compatible request; Windows preview success is not evidence that
installed Home Assistant downloads work.

These standards apply to every change in this repository:

- **ANTICIPATE FAILURES. DIAGNOSE FAILURES. RECOVER FROM FAILURES. REPORT THE
  FINAL OUTCOME.** Design for unattended operation: identify foreseeable
  failure modes, retain useful secret-safe evidence, recover deterministically
  where safe, bound provider expenditure and elapsed time, and leave a clear
  final success, recoverable, or permanent-failure outcome with an actionable
  next step.
- Anticipate foreseeable failures while implementing each feature; make useful
  diagnostics and recovery part of the feature rather than a later add-on.
- When something fails, report what failed, where it failed, why it failed when
  known, relevant expected and actual values, provider errors, processing stage,
  exception details, and a recommended next action.
- Preserve enough technical evidence to diagnose problems without requiring an
  owner to reproduce them unnecessarily. Automatically save a concise,
  human-readable report in the established local test-results location after
  each test or preparation operation, including failures and cancellations.
- Never include credentials, tokens, or other secrets in diagnostic output.
- Preserve successful work if later processing fails. Never automatically
  repeat a paid provider request; require appropriate, explicit authorization.
- Never infer success from output-file existence. Validate the output content,
  required metadata, and the underlying operation outcome.
- Never discard accepted or recoverable paid work, reset a cumulative request
  ceiling, or increase spending authority implicitly.
- Do not weaken validation to obtain a passing test, and do not introduce
  unbounded retry loops. A billing-uncertain request is not safe to repeat.
- Test failure handling and recovery alongside successful operation, including
  relevant platform-specific behavior.
- Keep owner-facing recovery usable without programming knowledge, manual JSON
  inspection, or lengthy command-line investigations.
- Treat Windows as the primary target from the start. Account for filesystem
  paths (including equivalent short and long names), temporary-file cleanup and
  open handles, subprocess arguments, console input, and cancellation; test
  filesystem behavior rather than assuming path strings are identical.
- Carry resolved CI failures forward as regression cases. Fix compatibility
  assumptions instead of weakening tests to make checks pass.
- Report offline tests, simulated-provider tests, Linux/Windows CI, live-provider
  verification, and owner acceptance as separate evidence; never claim an
  unperformed check.
- Run relevant automated checks before completion. When Windows is unavailable
  locally, use the Windows GitHub check and distinguish CI coverage from owner
  machine testing.
