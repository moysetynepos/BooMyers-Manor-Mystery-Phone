# BooMyers Manor Mystery Phone — current architecture

**Status:** Authoritative project specification, Assignments 25–26
**Verified Assignment 24 merge:** `3867b55956e531e6e125adbabb66039ca469991f` (PR #45)
**Assignment 24 development commit:** `ab66810d60b1fb39e03d276b790569f669b0a56d`
**Accepted Assignment 25C baseline:** PR #47, HEAD `d7c57e6`
**Current assignment:** Assignment 26 source implementation; not an owner installation
**Last specification update:** 7 December 2026

This document supersedes earlier requirements that ordinary gameplay generate
stories, puzzles, or speech live. Historical experiment and production notes
remain useful references, but they describe optional tooling or prior
architectures, not the current gameplay contract. No private household data,
credentials, production-adventure answer keys, or Christmas story material
belongs in repository documentation. Synthetic fixture answers are isolated in
the separate Assignment 25 fixture answer sheet.

## 1. Product direction

BooMyers is an interactive audio-adventure platform. Ordinary play starts a
complete, previously authored, independently reviewed, technically validated,
locally prepared adventure. The normal gameplay service must not need a Gemini
key, a provider client, the Internet, live story or puzzle generation, live
speech synthesis, music generation, or external sound acquisition.

ChatGPT, Copilot, Gemini chat, and Google AI Studio may be used as advance
production tools. Creative review and audio preparation happen before
publication. The playable package is self-contained apart from explicitly
versioned, validated local shared assets.

The existing production and modular generators, speech tools, audio library,
and preparation code are retained where practical as opt-in experimental or
advance-production infrastructure. They are disabled by default and cannot be
entered through ordinary gameplay. A missing, disabled, or invalid adventure
returns a clear local unavailable-content response; it never falls back to
generation.

## 2. Verified baseline and implementation status

Assignment 25 starts from the integrated Assignment 24 merge shown above, not
from its development commit. Assignment 25C (PR #47, HEAD `d7c57e6`) is the
accepted source baseline for Assignment 26; repository work does not constitute
an owner installation. The following distinctions apply to that baseline:

| Area | Current status |
| --- | --- |
| Prepared package | Version 1 manifest and source schemas; strict local validation; deterministic fixtures; immutable, pinned revisions. |
| Import and registry | Staged, bounded, hash-checked import; idempotent reimport; conflict rejection; publication, rollback, readiness states, and reports. |
| Ordinary play | Prepared-only playback through the existing transactional engine. Provider generation remains separate experimental/advance-production tooling and is never a gameplay fallback. |
| Progress and delivery | Existing pending-transition recovery, persistence, Asterisk integration, DeliveryJournal, and telephone safeguards are reused. |
| Mobile interface | Authenticated ingress application with responsive seven-area navigation, spoiler-safe library and details, local audio, keypad, hints, replay, pause/resume, completion/abandonment, package import, and support reports. |
| Sound Archive | Assignment 25 links into the existing authenticated local audio library. Its existing preparation features remain distinct from ordinary gameplay and require their established explicit safeguards. |
| Delivery methods | Assignment 25B adds three separately selected transports over the same prepared-adventure engine: Home Assistant visual playback, an independently configured Linphone SIP endpoint, and the existing physical telephone endpoint. The original Assignment 25/25A baseline had no dashboard-originated telephone path. |
| Themes | Existing canonical identities and dial-code assignments remain. Classic Pirates (21), Christmas Murder Mystery (12), The League of Gentlemen / Psychoville (24), Haunted Seaside Pier (26), and Murder on the Midnight Crossing (35) are retired from normal selection and Random Surprise; their codes are not reassigned. |
| Rehearsal media | Deterministic generated WAV tones exercise technical paths only. They are not approved dialogue, acting, music, or production-quality audio. |
| Verification | Offline Python and local fixture-backed browser checks do not prove Home Assistant Supervisor ingress or Android Companion App behavior. |
| Deployment and owner acceptance | No Home Assistant, Asterisk, PAP2, telephone, Android, Z: drive, or Jellyfin installation was changed or accepted by Assignment 25 repository work. |

The owner successfully ran `Run-Assignment24-PreparedAcceptance.bat` on
6 December 2026. Two valid prepared adventures were imported and published;
one deliberately invalid package was rejected without replacing valid
content; success and failure endings, wrong answers and lives, hints, replay,
recap, pause/resume, and Random Surprise passed; external provider requests
were zero. This confirms Windows acceptance within Assignment 24's prepared
gameplay scope only. It does not establish Assignment 25 installation,
Home Assistant ingress, Android playback, or telephone-hardware acceptance.

Passing repository tests establish behavior under their stated fixtures. They
do not establish creative excellence, human listening, live ingress
compatibility, Android playback, or physical telephone acceptance.

## 3. Assignment 24 implementation scope

Assignment 24 establishes the smallest dependable technical foundation:

1. A versioned, externally authored adventure package contract.
2. Safe staging, validation, import, persistence, revision pinning, and
   publication eligibility.
3. Prepared-only ordinary adventure selection and playback through the shared
   existing engine.
4. Isolation of live generation from normal gameplay, with no automatic
   provider fallback.
5. Local actionable diagnostics and a reproducible provider-free rehearsal.
6. Compatibility with the existing physical telephone delivery safeguards.

It does not produce a large adventure catalogue, complete the Home Assistant
or Android user interfaces, deploy the add-on, change owner configuration, or
prepare or activate the Christmas Eve special.

### Package contract, version 1

The normative schemas are
[`schemas/prepared-adventure-manifest-v1.schema.json`](schemas/prepared-adventure-manifest-v1.schema.json)
and
[`schemas/prepared-adventure-v1.schema.json`](schemas/prepared-adventure-v1.schema.json).
A package is a folder or ZIP containing `manifest.json`, `adventure.json`,
and its referenced local recordings. The manifest declares schema version 1
and SHA-256 digests for every package file other than the manifest itself.

The source records a permanent adventure ID, positive revision, ordinary or
special event kind, spoiler-free title and description, canonical theme ID,
fixed difficulty, length and estimated duration, stable characters, complete
case content, playback-event map, and independent editorial and puzzle review
records. A normal playable package must have both review records approved,
valid puzzle structure, all mandatory playback events, and every required
recording.

Playback WAVs must be non-empty mono, 16-bit PCM at 8 kHz. Optional cover art,
original masters, source notes, season/episode metadata, and version-pinned
shared-asset references are retained only when validated. Written-only or
incomplete content is never playable. Special-event packages are not
automatically published or activated.

Package and extraction safeguards include strict path and Windows-name checks,
duplicate-entry rejection (including case/normalization collisions), link and
reparse-point rejection, bounded archive/member/file counts and sizes,
compression-ratio limits, strict JSON parsing, content hashes, and WAV format
validation. Current limits are defined by `prepared_adventures.py`; changing
them requires corresponding tests. Import stages files before publication,
uses atomic replacement and a cross-process registry lock, and never overwrites
an accepted revision in place.

### Registry, revisions, and readiness

The add-on registry is stored under its configured persistent data directory
at `/data/prepared_adventures`; current game state and the DeliveryJournal
remain in the same `/data` root. Telephone WAV delivery continues to use the
existing `/media/asterisk` mount. Persistence and mount behavior must still be
verified on the owner's installed Home Assistant system.

An identical ID/revision reimport is idempotent. Different bytes for the same
ID/revision are a conflict; corrections require a new revision. A failed
import cannot replace the last valid revision. A newer valid ordinary revision
may become the published revision; rollback requires an explicitly selected,
validated, already-published revision. An active game pins its ID and revision
until that game ends, even if a newer revision is imported. Played status
belongs to the permanent adventure identity and survives revision changes;
explicit replay is a separate choice.

Readiness, validation, publication, enablement, and played history are
distinct states. Ordinary selection is limited to enabled, published,
validated, locally playable, non-retired ordinary adventures. A specific ID,
theme, or difficulty that has no eligible match reports unavailable content
without changing the requested preference. Random Surprise chooses only an
eligible unplayed ordinary adventure. Special events, retired themes, disabled
themes, invalid packages, and played adventures are excluded unless a separate
explicit operation permits replay or special-event handling.

### Gameplay and delivery boundaries

The established four-digit controls and reserved-code protections remain.
Puzzle answers preserve leading zeroes; each clue has five lives, silently
restored after a correct answer. Progressive hints, wrong-answer reactions,
replay, recap, pause/resume, give-up, distinct ordinary success/failure
endings, restart recovery, and pending-transition recovery remain supported.
Flexible stage count and narrative-only scenes are represented in the prepared
package rather than imposed by generation-time assumptions.

The engine resolves and validates the required local recording before
committing a progression transition. Missing, changed, or corrupt local audio
does not consume a life or advance a clue. A transport acknowledgement means
only that the transport accepted the operation; it is not proof that a person
heard the recording.

Only one adventure may be active. A new start cannot silently replace an
active adventure; the caller must explicitly resume or end it. Conflicting
concurrent actions are serialized. Future device switching must retain the
same pinned adventure, save, clues, and state and must not consume a life,
advance a puzzle, restart the story, or make an unintended callback.

Reuse the existing Asterisk, originating-call correlation, DeliveryJournal,
single-use authenticated claims, attempt/transition identity, playback
lifecycle reporting, duplicate-call protection, disconnect/handset safety
delay, restart recovery, replay, and callback recovery. Development must not
place live calls or redesign working telephone delivery without a demonstrated
need. Mobile playback is not implemented or verified by the shared engine
alone.

### Deterministic owner acceptance

On Windows, run `Run-Assignment24-PreparedAcceptance.bat` from a checkout
with Python available through the Windows `py` launcher. It creates a
deterministic package, imports it through the real store, rejects a controlled
invalid package, selects and plays through the ordinary shared engine, forces
provider boundaries to fail if called, and writes a spoiler-conscious report
under `Desktop\BooMyers-Test-Results`. It requires no API key or paid request.

The fixture's generated tones are deliberately synthetic test signals. They
do not establish human listening, acceptable character performance, or sound
quality. No answer or Christmas content is required for the acceptance
workflow.

## 4. Permanent engineering and safety requirements

**ANTICIPATE FAILURES. DIAGNOSE FAILURES. RECOVER SAFELY. PRESERVE SUCCESSFUL
WORK. REPORT THE ACTUAL OUTCOME.**

- Every foreseeable failure needs a safe outcome, useful secret-safe evidence,
  and practical next steps. Reports distinguish import, validation,
  publication, playback readiness, and gameplay state.
- File creation, successful import execution, technical validation, CI,
  transport acknowledgement, and owner acceptance are different claims.
- Preserve successful and recoverable work if a later step fails. Never
  automatically repeat a paid or billing-uncertain request.
- Never weaken validation, silently ignore failures, silently default from
  corrupt persistent state, or add unbounded retries.
- Reports must not include credentials, private household information,
  answers, proofs, unpublished story text, or Christmas spoilers.
- Windows is the primary desktop target. Validate path aliases, case and
  normalization collisions, archive traversal, temporary-file cleanup,
  open handles, atomic replacement, subprocess arguments, and cancellation.
- Keep diagnostics usable by a non-programmer. Save concise readable reports
  in the established test-results location after acceptance/preparation
  operations, including failure or cancellation.
- Carry resolved CI failures forward as regression tests. Run Linux and Windows
  CI; local Linux results are not Windows CI or owner-machine acceptance.
- Prefer existing Python, JSON, YAML, the current add-on, engine, and delivery
  architecture. Do not introduce a database, service, framework, or duplicate
  gameplay engine without an approved need.

## 5. Approved future platform requirements

These are authoritative future requirements, not additional Assignment 24
deliverables.

### Adventure library

The initial target is approximately 56–80 standalone adventures, replenished
in production batches of about 10–50. Each has a permanent identity, individual
title, spoiler-free summary, fixed difficulty, estimated playing duration,
bespoke story-integrated puzzles, complete prepared audio, optional unique
cover artwork, and played/unplayed history.

Each adventure is independently solvable. No previous episode's answers,
discoveries, or remembered information may be required. Later adventures
include their own prerecorded recaps and necessary context. Removing an older
adventure must not block a later one. Optional season/episode metadata is
allowed; full season management is deferred.

### Theme catalogue and creative quality

Preserve canonical repository theme identities and existing dial codes. The
selectable catalogue excludes retired Classic Pirates code 21; never reassign
that code. Themes and Random Surprise draw only from eligible prepared
adventures. Theme-navigation artwork is atmospheric; each adventure may have
unique cover art with theme-art fallback. Artwork is never a gameplay
prerequisite.

The product remains an adult interactive radio drama, not a telephone quiz
with incidental storytelling. Puzzles must be bespoke, fair, independently
reviewed, and integrated into a satisfying story. Technical validity is not
creative approval. British Father Christmas remains appropriate for other
stories; the separate Christmas special uses traditional American Santa Claus.

### Assignment 25 — mobile player and seven-area dashboard

The responsive BooMyers interface is served through the existing authenticated
Home Assistant Supervisor ingress. The mobile browser client uses the
prepared-adventure registry, selected pinned revisions, local audio delivery,
and shared transactional engine; it does not introduce another gameplay
engine. It provides named library selection, spoiler-safe details, Random
Surprise, keypad answers, hints, replay, pause/resume, completion/abandonment,
played status, prepared-package import, and owner-readable support reports.

Enter Answer opens a telephone-style keypad with delete, clear, submit, and
back navigation. Editing digits cannot consume a life before submission;
returning from the keypad preserves the adventure. No stage number,
completion percentage, puzzle count, remaining puzzles, remaining duration,
or other ending-proximity indicator is shown. Library selection presents
mobile play and telephone availability separately. This paragraph describes
the Assignment 25/25A baseline before Assignment 25B; the current three-method
design is specified below. Do not put telephone API credentials in browser
JavaScript. Do not assume Android autoplay, background playback, or native
incoming-call behavior; deliberate user-gesture playback is acceptable. All
transports use the same engine and active-session transaction boundary.

The shared antique responsive shell includes Main Dashboard, The Telephone,
Adventure Library, The Sound Archive, The Production Office, Christmas Eve,
and The Control Room. The Sound Archive reuses the existing authenticated
audio-library frontend; the Production Office imports prepared packages; and
the Control Room exports spoiler-safe diagnostics. Unimplemented management
categories are presented as unavailable, not simulated as working.

The local fixture-backed browser review is not an actual Home Assistant
Supervisor ingress or Android Companion App acceptance. No owner installation
was deployed or modified. Consult `INSTALLATION.md` for the provider-free
Windows workflow and the exact boundary of local browser evidence.

### Remaining dashboard and library requirements

The future navigation areas are:

1. Main Dashboard
2. The Telephone
3. Adventure Library
4. The Sound Archive
5. The Production Office
6. Christmas Eve
7. The Control Room

Use black and near-black, dark walnut, antique brass, aged ivory, and muted
green/oxblood for meaningful states; vintage telephone-exchange and antique
radio styling; serif headings where practical; rounded cards; large accessible
controls; consistent navigation; and responsive mobile/desktop layouts.

The implemented Library provides named launch, title search,
theme/difficulty/length filters, played status, and safe replay controls.
Archive/deletion workflows remain deferred; future deletion must protect shared
assets, active revisions, and other adventures while retaining minimal history.

The existing Sound Archive supports local asset browsing, audition, metadata,
revisions, and validated library bundles. Dedicated category shortcuts,
character voice profiles, and adventure-specific authored mixes remain
deferred. Assignment 25's Production Office imports prepared adventures; it
does not implement the authored-script preparation pipeline. The Control Room
reports actual available status and exports diagnostics; preferences,
capacity-management, backup/restore, notifications configuration, and hardware
discovery remain deferred.

### Permanent frontend design requirements

All future dashboard and player work must reuse the existing responsive shell
and custom interaction components. Preserve the antique brass, dark walnut,
aged ivory, muted green/oxblood palette, dark appearance, serif headings,
seven-area navigation, existing artwork fallback, and accepted gameplay and
keypad action order. Do not redesign the application or introduce external
icon dependencies.

- Use one coherent, locally bundled inline SVG icon family with consistent
  strokes. Icons supplement text labels. Use 32–36px icons for dashboard tiles
  and page headings, 28–32px for management navigation, 20–24px for ordinary
  actions, and 16–18px for metadata.
- Navigation tiles use a centred vertical icon/title/description/status
  arrangement, a restrained illuminated circular icon background, near-black
  to walnut surfaces, brass borders, 18px corners, and consistent 14–16px
  padding and spacing. Standard mobile dashboard navigation remains exactly
  two columns and three rows in the established order; equal-width columns
  stretch each row to equal height. Text wraps naturally without truncating
  titles, and unavailable features remain readable without looking actionable.
- Management navigation tiles reuse the same centred icon, typography,
  illumination, border, radii, and interaction states. Keep information rows,
  recording lists, and technical tables left-aligned where readability benefits.
- The player is an entertainment interface, not an administration console.
  Show exactly five consistent SVG heart indicators and a readable lives
  equivalent. Do not expose stage counters, overall completion, or ending
  proximity. Use a dark walnut transmission panel, a clearly labelled local
  recording status, an accessible custom brass play/pause button, and a
  fully themed recording-position control. Seeking must not falsely acknowledge
  completion or advance gameplay.
- Keep the approved answer keypad and gameplay action arrangement. Use local
  SVG icons, equal-size action buttons, generous touch targets, and visible
  keyboard focus.
- Ordinary application-owned confirmation, selection, and notification
  interactions use BooMyers custom themed components. Never use JavaScript
  `alert`, `confirm`, or `prompt`, unstyled native select menus, default grey
  application dialogs, or generic Home Assistant more-info dialogs. Native
  operating-system file pickers and genuine authentication/security prompts
  are permitted.
- Browse themes from the canonical selectable theme registry, not from the
  currently populated adventure list. Show all 19 active ordinary themes,
  including empty themes with actual ready/unplayed counts and an explicit
  “NO ADVENTURES AVAILABLE” state. Use spoiler-safe local cover artwork where
  available and a consistent local fallback otherwise. Keep theme browsing
  distinct from filters, preserve a direct adventure-results view, and never
  generate content or silently change themes for an empty selection. Classic
  Pirates, Murdoch Mysteries, and the League of Gentlemen / Psychoville remain
  retired; Inside No. 9 remains excluded.
- Keep user-facing terminology concise and product-focused. Group unavailable
  future functionality into a small accurate availability notice; omit
  redundant nonfunctional controls and internal assignment/developer labels.
  Never imply that a disabled or informational element performs an action.

Christmas Eve remains unavailable and inactive. No new prepared-architecture
special has been produced or validated. Do not show fictional readiness or
enable start, schedule, rehearsal, or delivery controls. No Christmas story
material is exposed by the mobile interface or its support reports.

### Assignment 25B — independent delivery methods

The three independently selectable destinations are:

1. **Home Assistant visual player** — serves the selected pinned local
   recording through the authenticated ingress application and uses the
   existing keypad, hints, replay, pause, and resume controls. This path does
   not require Linphone, Asterisk registration, or the Linksys/PAP2.
2. **Linphone on Android** — a separate local SIP endpoint identity and
   extension. It must not depend on Linksys registration. Registration and
   reachability are reported as **unknown** unless an independently validated
   observer is added; configured does not mean reachable.
3. **Physical telephone** — the existing PJSIP/PAP2 endpoint. The compatibility
   option defaults to extension `8000`, based on the earlier checked-in
   dialplan; this source default is not evidence that the owner's live endpoint
   uses extension `8000`.

The Linphone extension is intentionally blank until owner preflight. The
proposed initial setting is a distinct 3–5 digit local extension selected by
the owner after reviewing the actual Asterisk configuration; `8001` or any
other value must not be assumed. No SIP username, password, registrar secret,
AMI credential, bearer token, or webhook secret is exposed to browser code or
support reports. Telephone origination is disabled by default until the
coordinated Home Assistant/Asterisk preflight is approved. The local preview
uses simulated endpoint values only and never calls Asterisk.

Each delivery records an explicit initiation type:

- `telephone_originated` and `linphone_originated` require a configured SIP
  origin extension, correlated Asterisk channel, recorded caller disconnect,
  handset safety delay, current gameplay transaction, and expiring one-use
  claim before callback origination.
- `dashboard_originated` is created only after an authenticated,
  same-origin dashboard selection. It has no fabricated origin channel; it
  requires dashboard telephone delivery to be enabled, a configured
  destination allowlist match, a current pinned game transaction, an expiring
  one-use claim, duplicate/replay protection, and explicit cancellation and
  recovery handling. It does not bypass telephone-originated prerequisites.
- `scheduled_authorized` is reserved for future compatibility and is rejected
  unless a separately approved readiness phase provides its own authorization.
  Assignment 25B does not implement or activate scheduling.

The shared DeliveryJournal state machine persists the initiation type,
destination, configured extension, request/attempt/transaction identities,
expiry, acknowledgement, cancellation, recovery state, and ordered outcome
events. Delivery status distinguishes unknown availability, busy, unanswered,
declined, unavailable, unregistered, unreachable, origination failure, playback
failure/interruption, completion, expiry, and cancellation. A Home Assistant
webhook acknowledgement is not ringing evidence; an Asterisk service response
is not proof of answer; playback completion is not proof of human listening. An
uncertain attempt is never automatically repeated, and an unavailable
destination is never silently redirected.

Dashboard-originated calls are claimed through authenticated server-side
Home Assistant/Asterisk integration and an extension allowlist. The browser
cannot choose an arbitrary phone number, SIP URI, endpoint command, Asterisk
management operation, or credential. Asterisk retains the existing callback
correlation, prepared-media validation, event ordering, one-use claim,
restart-expiry, and playback lifecycle safeguards. Local gameplay never calls
story, puzzle, speech, music, or audio-acquisition providers.

Transport switching requires a safe pause before a different destination
receives the same adventure. It preserves adventure identity and revision,
gameplay transaction, puzzle position, lives, and hint state; it does not
advance a clue or create duplicate callbacks. The current transport's
authority is revoked before a new telephone origination claim. A failed
handover leaves the adventure recoverable in the shared player. Conflicting
actions are rejected; retry is a separate user action with a new attempt.

Android browser audio requires a user gesture and may be blocked by browser
policy. Home Assistant's incoming-call presentation uses the existing custom
themed dialog/screen and local browser-generated ringtone; unavailable or
blocked audio must leave visible Answer and Decline controls. No promise is
made that Linphone rings while backgrounded or screen-locked; the owner must
observe and document that behavior on the actual device. The mobile browser
does not become a native Android call application.

Repository tests and the local preview use controlled fixtures only. They do
not prove live SIP registration, Asterisk reachability, physical ringing,
Android Companion App background behavior, or transport switching on owner
hardware. See `INSTALLATION.md` for the owner-only preflight and acceptance
sequence. No endpoint configuration value has been verified on the owner's
Home Assistant/Asterisk installation.

### Assignment 25C — mobile-first refinement and installed-container reliability

The approved priority is the Home Assistant visual player for mobile,
the existing Asterisk/Linksys telephone for traditional calls, optional
Linphone, and optional Tailscale infrastructure. Remote visual play is intended
to use the owner's authenticated Home Assistant Cloud access; it must not
depend on Linphone, the Linksys, a local IP, or a VPN. Keep every transport on
the shared prepared-adventure engine, pinned immutable revisions, and local
recordings. Do not introduce a native mobile app or public SIP exposure.

The Assignment 25C-A source adds an opt-in incoming-call notification handoff
through the owner's configured Companion App notify target and the supplied
Home Assistant automation. The notification is spoiler-free and carries a
random expiring, single-use reference whose digest alone is stored; tapping it
opens the authenticated ingress presentation, and Answer remains an explicit
in-app action. The service defaults off. A Home Assistant webhook response
proves only that the automation handoff was accepted, not device delivery,
opening, answering, or playback. Do not claim those later states without
observable evidence. No notification Answer/Decline actions, full-screen
intent, Do Not Disturb bypass, or native telephone behavior is implemented.
Android notification channels are device-side: Android 8+ creates a channel
when its first notification arrives, and the owner must set channel sound,
importance, and permissions on the device. A Home Assistant audio file does
not automatically become an Android notification sound. When this target is
enabled, the browser ringtone is suppressed so the Companion App notification
is the single audible alert; foreground/background behavior and actual device
delivery still require owner acceptance.

Silent Test Mode is volatile, starts disabled after every add-on startup, and
is restricted to the deterministic non-spoiler fixture at its verified
revision/content hash. It blocks telephone origination and local browser
ringing, sends optional owner-device test notifications through a separate
low-importance channel, and cannot select or activate Christmas content. Set
that Android channel to silent before sending a test notification; do not
assume an add-on payload can override the device's channel settings. Enabling
the mode is refused while any adventure is active or paused, queued telephone
work exists, or Christmas telephone delivery is active. Leaving the mode
explicitly cancels unanswered test deliveries and clears their notification.
This is not a substitute for testing Android permissions or sound settings.

The installed add-on's authenticated fixture download previously failed
because the production top-level import layout differed from the package
imports used by the standalone preview. Production-container ingress tests now
exercise the fixture ZIP and support/import report attachments. This is
development evidence only; owner Home Assistant downloads must be retested
before declaring the cross-platform 502 resolved. Any new downloadable
attachment must use the shared response handling and production-image test.

The Asterisk integration is a separate add-on. Its published documentation
describes copying default configuration into its own `custom` directory and
linking only files directly under that directory; nested custom files are not
linked. It also documents an add-on-owned `startup.sh` hook. BooMyers has no
supported permission or API to inspect, back up, validate, or modify that
sibling add-on's protected configuration, so the installed version and
compatibility remain unknown and there is no safe BooMyers-side managed
updater. Do not silently write to a Samba share, use privileged host access,
or claim automatic compatibility management. A dedicated versioned
BooMyers-owned include plus backup/fingerprint/conflict checks, validation,
rollback, and an Asterisk-side update action is preferable to replacing or
merging `extensions.conf`, but it requires owner approval and a verified
Asterisk-side integration path before implementation. See the [Asterisk
add-on configuration documentation](https://github.com/TECH7Fox/asterisk-hass-addons/blob/main/asterisk/DOCS.md).

Back up the complete Home Assistant installation, not only the shared audio
library: include add-on `/data` (prepared registry and immutable revisions,
published catalogue, dedicated media, game/history state, DeliveryJournal,
checkpoints and special-event protection), Supervisor add-on options, and any
separately mounted `/media/asterisk` files. Verify restore access before an
upgrade. Add-on options contain credentials and must be backed up only through
Home Assistant's protected backup/settings path, never a support report.

### Assignment 26 — authored audio production

Adapt existing preparation and mixing infrastructure for reviewed external
scripts on Windows and Home Assistant, using one preparation engine and package
contract. Requirements include persistent bounded jobs; explicit spending
authorization; reuse of existing audio; stable character identities; Kore
exclusive to the Operator; original masters and telephone derivatives;
selective music/effects; local remixing; targeted correction; safe restart
recovery; independent item processing; resource limits; and optional completion
or failure notifications.

Every add-on version bump must include a concise, plain-English entry for the
same version in `mystery_phone/CHANGELOG.md`.

Batch audio assessment and exception-based owner review are approved; do not
require individual listening approval for every ordinary recording. Technical
validation remains mandatory. Ordinary adventures may publish automatically
only after all required checks pass. No autonomous paid replenishment is
allowed.

### Later Christmas readiness phase

The Christmas Eve adventure will be authored, independently reviewed,
technically validated, and prepared offline after the platform and rehearsal
workflow are proven. Preserve meaningful player participation, magical
atmosphere, personalization safeguards, and satisfying alternative endings;
Christmas is saved in both approved outcome paths. Do not include plot, villain,
answers, or special recordings in repository docs or test fixtures.

Manual start is preferred, with optional scheduled delivery. Manual start must
prevent duplicate scheduled delivery. Future support includes reschedule,
cancel, mobile delivery, and physical telephone delivery. The architectural
audit confirmed that an unreadable Christmas status file can currently be
mistaken for a fresh default with scheduling not started. Do not copy this
fail-open pattern to new state. Until the dedicated Christmas correction and
tests are complete, do not activate special delivery schedules. Assignment 24
does not prepare the special or activate automation.

## 6. Phasing and explicitly deferred work

| Phase | Approved scope |
| --- | --- |
| Assignment 24 | Package/registry foundation, prepared-only ordinary gameplay, provider isolation, diagnostics, fixture, and owner acceptance workflow. |
| Assignment 25 | Authenticated responsive mobile player and seven-area dashboard foundation; owner Home Assistant and Android acceptance remain separate. |
| Assignment 25C-A | Source support for opt-in Companion App notification handoff, one-use ingress references, fixture/hash-bound Silent Test Mode, production-container download regressions, persistent-state coverage, and secret-safe diagnostics; owner notification/device/ingress acceptance and safe Asterisk update management remain incomplete. |
| Assignment 26 | Reviewed authored-script preparation and bounded audio production workflow. |
| Later readiness | Proven end-to-end rehearsal, dedicated fail-closed Christmas state correction, independently reviewed special, then separately approved delivery readiness. |
| Future enhancements | 56–80 adventure catalogue, seasons, archive/deletion UX, ratings/feedback analysis, automated artwork, and additional production conveniences. |

Assignment 25 does not implement a native Android application, authored-script
production, large-scale adventure production, seasons, advanced
deletion/archive UI, ratings/feedback analysis, artwork generation,
autonomous paid replenishment, actual Christmas preparation, Christmas
scheduling activation, or Home Assistant deployment. Do not claim Android,
Supervisor-ingress, Windows, live-provider, or owner acceptance that has not
actually been performed.

Assignment 25C-A's local browser, production-container, and simulated tests do
not constitute owner acceptance. The incoming-call notification path is
disabled until configured and has not been exercised on the owner's device.
Remote Nabu Casa gameplay, actual Home Assistant ingress, installed
Home Assistant downloads, Android channel/permission behavior, and real-device
background behavior remain unverified until separately exercised. Asterisk
integration compatibility remains unknown; the repository cannot update the
separate add-on under current Supervisor boundaries.

## 7. Owner installation preflight — read-only

No owner installation facts beyond the historical repository record are
assumed. Before a later deployment or acceptance, record without changing
configuration:

- Home Assistant OS/Core and add-on versions; whether the add-on has persistent
  `/data` storage and that it is included in the owner's backup/restore policy.
- Whether `/media/asterisk` is mounted and writable/readable by the intended
  add-on and telephone service, and where existing audio is stored.
- Existing Asterisk callback/delivery integration and whether its current
  safeguards are enabled; do not place a test call during preflight.
- On the target Windows 11 machine, installed Python (including 3.15.2) and
  FFmpeg versions, filesystem type, free space, and whether short/long path
  aliases can refer to the same target.
- Any real Z: drive, Jellyfin, Android device, PAP2, handset, or owner-specific
  configuration only if a later task actually requires it.

Do not request credentials, expose household addresses, edit owner
configuration, deploy this branch, or infer acceptance from the historical
rehearsal or CI.
