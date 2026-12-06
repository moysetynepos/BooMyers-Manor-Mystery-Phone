# BooMyers Manor Mystery Phone — current architecture

**Status:** Authoritative project specification, Assignment 24
**Verified starting point:** `04725d55f35d0452f341794a516b9127d689a626`
**Starting branch:** `main`; Assignment 23H / PR #44 was merged
**Current implementation:** Assignment 24 code in this revision; not an owner installation
**Last specification update:** 6 December 2026

This document supersedes earlier requirements that ordinary gameplay generate
stories, puzzles, or speech live. Historical experiment and production notes
remain useful references, but they describe optional tooling or prior
architectures, not the current gameplay contract. No private household data,
credentials, answer keys, or Christmas story material belongs in repository
documentation.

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

The verified starting commit is the Assignment 23H merge listed above. The
following distinctions apply to the Assignment 24 working branch:

| Area | Assignment 24 status |
| --- | --- |
| Prepared package | Version 1 manifest and source schemas; directory/ZIP reading; strict local validation; deterministic fixture. |
| Import and registry | Staged, bounded, hash-checked import; immutable revisions; persistent registry; idempotent reimport, conflict rejection, publication, rollback, and reports. |
| Ordinary play | `engine.handle_dial` selects and plays ready local packages; provider generation remains a separate disabled experimental route. |
| Progress and delivery | Existing transactional engine, pending-transition recovery, serialized server work, Asterisk integration, and DeliveryJournal are reused. |
| Themes | Existing canonical identities and dial-code assignments remain. Classic Pirates (21) is retired from normal selection and Random Surprise, not reassigned. |
| Rehearsal media | Deterministic generated WAV tones exercise the technical paths only. They are not approved dialogue, acting, music, or production-quality audio. |
| User interfaces | No complete Android player, named library dashboard, or seven-area dashboard is implemented by Assignment 24. |
| Deployment | No Home Assistant, Asterisk, PAP2, telephone, Android, Z: drive, or Jellyfin installation was changed or accepted by this repository work. |

Passing tests establish software behavior under the stated fixtures. They do
not establish creative excellence, human listening, actual Home Assistant
installation compatibility, mobile playback, or physical telephone acceptance.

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

### Assignment 25 — mobile player and device switching

The dedicated Android adventure player will be accessed through Home Assistant
and use authenticated ingress with locally delivered audio. The player
provides local playback, remaining lives, Enter Answer, Request Hint, Replay
Scene, Pause, Resume, and End Adventure with confirmation. It does not display
stage number, completion percentage, puzzle count, remaining puzzles,
remaining duration, or other ending-proximity indicators.

Enter Answer opens a telephone-style keypad with delete, clear, submit, and
back navigation. Editing digits cannot consume a life before submission;
returning from the keypad preserves the adventure. Direct keypad access remains
available for dial-code testing. Library selection offers **Play on Mobile**
and **Ring the Physical Telephone**. Do not put telephone API credentials in
browser JavaScript. Do not assume Android autoplay, background playback, or
native incoming-call behavior; deliberate user-gesture playback is acceptable.
Both transports use the same engine and active-session transaction boundary.

### Future seven-area dashboard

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

The Library will provide named launch, title search, theme/difficulty/length
filters, played status, resume, replay, archive, and deletion. Played status is
automatic with manual override. Future deletion protects shared assets, active
revisions, and other adventures while retaining minimal history.

The Sound Archive will manage reusable music, effects, atmospheres, Operator
recordings, and character audition profiles. Adventure-specific speech and
mixes remain attached to their adventure. The Production Office will manage
bulk import, preparation, validation, publication, and exception reports. The
Control Room will manage telephone preferences, storage, backups, notifications,
provider configuration, and support-report export.

### Assignment 26 — authored audio production

Adapt existing preparation and mixing infrastructure for reviewed external
scripts on Windows and Home Assistant, using one preparation engine and package
contract. Requirements include persistent bounded jobs; explicit spending
authorization; reuse of existing audio; stable character identities; Kore
exclusive to the Operator; original masters and telephone derivatives;
selective music/effects; local remixing; targeted correction; safe restart
recovery; independent item processing; resource limits; and optional completion
or failure notifications.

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
| Assignment 25 | Authenticated Android player, named library launch, and safe mobile/telephone session switching. |
| Assignment 26 | Reviewed authored-script preparation and bounded audio production workflow. |
| Later readiness | Proven end-to-end rehearsal, dedicated fail-closed Christmas state correction, independently reviewed special, then separately approved delivery readiness. |
| Future enhancements | Full seven-area dashboards, 56–80 adventure catalogue, seasons, archive/deletion UX, ratings/feedback analysis, automated artwork, and additional production conveniences. |

Assignment 24 does not implement the complete Android player, full dashboards,
full authored-script production, large-scale adventure production, seasons,
advanced deletion/archive UI, ratings/feedback analysis, artwork generation,
autonomous paid replenishment, actual Christmas preparation, Christmas
scheduling activation, or Home Assistant deployment.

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
