# Local audio production and library guide

> **Scope:** This document describes retained advance-production and audio
> library capabilities. Its historical generated-dialogue examples do not
> describe normal gameplay. Ordinary play uses complete local prepared
> adventures and makes no provider request or external sound acquisition.

## Assignment 26 authored-script batch production

The batch tool is advance-production-only. It reuses the prepared-adventure
engine, package validator, and local audio library; ordinary gameplay remains
prepared-only, offline, and provider-free.

Create a network-free plan:

```console
python produce_adventure_audio.py reviewed-adventure.json --mode plan
```

Run a deterministic rehearsal or use only approved local recordings with
`--mode mock` or `--mode offline-assets`. An optional authored event-script
JSON can be supplied with `--audio-script script.json`; it is validated and
preserved inside the package as `sources/audio_script.json`, but is never
copied into spoiler-free reports.

Paid production is disabled unless both the installation and the invocation
explicitly enable it. In the add-on options, `batch_audio_execution_enabled`
is the explicit paid-production opt-in (default `false`); production also
requires `audio_production_enabled`, a non-empty `gemini_api_key`, and Silent
Test Mode to be off. After reviewing the exact plan hash and request count,
the required arguments are:

```console
python produce_adventure_audio.py reviewed-adventure.json --mode execute \
  --enable-provider-execution --approve-paid-spend \
  --plan-hash <exact-plan-sha256> --max-requests <approved-request-ceiling>
```

`--enable-provider-execution` is an additional local installation gate for the
CLI; the three approval arguments are still required. Compatibility aliases are
`--confirm-spend`, `--approved-plan-hash`, and `--hard-request-limit`.
Requests are individually checkpointed, capped by the client, and never
automatically retried after a billing-uncertain outcome. The authenticated
Home Assistant ingress Production Office exposes the same planning, approval,
progress, pause/resume, package, human-readable report, and packaged
`sources/production-review-report.json` download using relative API paths.

With `--data-root` pointing at the installation data directory (normally
`/data` in the add-on), active job checkpoints are stored at
`<data-root>/preparation-progress/<job_id>.json` and uncertain-generation
records at `<data-root>/generation-recovery/<job_id>.json`. Existing checkpoints
in the prior `batch_production/jobs` and `batch_production/generation-recovery`
locations are migrated when possible; plans, cache entries, packages, and
human-readable reports remain under `<data-root>/batch_production`.

The Gemini request timeout defaults to 180 seconds and is bounded to 30–300
seconds. The add-on passes `gemini_request_timeout_seconds` to TTS, Lyria, and
ElevenLabs Sound Effects v3 HTTP requests. Successfully generated speech is
retained in `batch_production/speech_cache`, keyed by a SHA-256 digest of voice,
model, performance direction, and spoken text. The cache retains the normalized
24 kHz source master and its 8 kHz mono 16-bit PCM telephone derivative; later
plans reuse the original-quality master only when both hashes verify and the
telephone WAV passes the existing quality checks. Reuse is counted as
non-billable. The cache is verified again before rendering; an invalid entry
is ignored and shown as billable in the plan. A
billing-uncertain request remains non-retryable without fresh explicit owner
approval.

Timed music uses `cue_type`: `opening_signature` (3–8 seconds),
`transition`/`motif`/`sting` (1–4 seconds), `success_closing` (5–12 seconds),
`failure_closing` (3–10 seconds), or `underscore` (1–360 seconds). Scene
mixing supports up to 360 seconds; underscore generation is capped at 180
seconds and can be looped locally for longer coverage. Music cues fade in over
0.15 seconds and fade out over 0.65 seconds by default; `fade_in_seconds` and
`fade_out_seconds` can override those envelopes, except that a bed continued
through the final music-only tail uses its required 1.8-second fade. An
underscore can use `loop: true` or `cover_scene: true` with a 400 ms
equal-power crossfade.
The seven
SFX anchors are `scene_opening`, `before_dialogue`, `between_segments`,
`character_arrival`, `after_dialogue`, `scene_ending`, and
`dramatic_interruption`. Dialogue pauses default to 300 ms and are
configurable. Keep object-based `sfx_anchors` for the existing seven slots;
`production.sfx_cues` can add multiple timed cues using
`{event_id, asset_id, revision, start_seconds, gain_db, essential}` and optional
`duration_seconds` and `loop` settings. A looped cue uses a 150 ms
equal-power crossfade and is bounded by the scene dialogue end or its explicit
duration; it still obeys its configured dialogue-overlap safety behavior. Each
cue is pinned to its library revision.
Authored event turn lists may also place `{type: "sfx", asset_id, revision}`
between speech turns. `overlap_mode: "insert_beat"` (the default) inserts a
non-overlapping effect with optional `pause_before_ms` and `pause_after_ms`;
`"under_next_turn"` layers it under the following speech at `duck_db` (default
-8 dB). These references are checked against the pinned Sound Archive before
production and become adventure `shared_assets` on import.
Default sound-effect gain is -10 dB. Conventional music defaults to -16 dB
with a -2 dB speech duck; an `underscore` defaults to -14 dB with a -4 dB
duck, for an effective -18 dB under dialogue. Looped ambience uses an
equal-power 150 ms crossfade and supports either ducked under-dialogue
playback or between-dialogue-only playback in gaps longer than 600 ms.
`sources/production-review-report.json` records per-event mixed cue status,
asset revision, placement, and gain, plus each rendered speaker's ID and
applied voice effect, before the prepared package is imported.

Every authored event ends with an unclipped speech ending: dialogue itself is
not faded out. An underscore or `cover_scene` bed that reaches the end of
dialogue, with no later closing-music cue, continues into a 1.8-second
music-only fade-out tail. Finite early and sequential underscore cues keep
their own durations. Events without an eligible music bed receive 0.65 seconds
of clean silence after their final sound, and ambience fades smoothly through
the tail. The tail counts toward the 360-second event limit.

Spoken turns in `production.audio_script.events` may set `voice_effect` to
`"none"`, `"tannoy"`, `"intercom"`, or `"radio"`; omitted values default to
`"none"`. A character in `adventure.json` may set the same field as its
default, and `case.character_voice_directions` can set it as a production
default; a per-turn value overrides either default. Effects are applied locally
to the normalized master during mixing, after cache lookup, so the raw speech
cache remains reusable across plans and effects do not add provider requests.
Unsupported values are rejected during plan validation.

Wrong-answer recording IDs are attempt-numbered across all packages:
`wrong:1` is the first incorrect answer and `wrong:4` is the fourth. Existing
authored packages use the same event IDs directly; no package marker or
compatibility remapping is required.

### Reusable voice phrases

The Production Office can create reusable speech assets from an authored JSON
batch containing a `phrases` array. Each entry supplies `slug`, Title Case
`title`, `phrase_slot`, `theme_scope` (`generic` or an active canonical theme
ID), `role`, `character_id`, `voice_id`, and `spoken_text`; optional
`performance_direction` and `tts_model` override the safe defaults. Operator
entries use `character_id: "operator"` and `voice_id: "Kore"` exclusively.
The stable IDs are `operator.<slot>.<scope>.<slug>` or
`character.<character_id>.<slot>.<scope>.<slug>`. Supported slots are
`opening`, `directory`, `stage_transition`, `wrong_answer`, `hint_lead_in`,
`recap_lead_in`, `pause`, `resume`, `give_up`, `ending_success_outro`, and
`ending_failure_outro`.

The network-free plan endpoint is
`POST api/batch-production/phrase-batches/plan`; batches are limited to 40
entries and enabled Sound Archive duplicates are marked to skip. The default
model is `gemini-3.8-flash-tts`; the Production Office offers Flash-Lite as an
explicit segmented-button option. Operator recordings receive a default
1930s/1940s British GPO switchboard Received Pronunciation direction. Validated
telephone recordings are saved to the Sound Archive immediately after each
request. Paid jobs use `POST api/batch-production/phrase-batches/jobs`, require
the add-on execution gates, explicit approval for that exact plan, and a hard
ceiling no greater than 40 requests; requests follow
`tts_request_interval_seconds`. Status, cancellation, report download, and
local recovery use the corresponding `phrase-batches/jobs/{job_id}` routes.
An HTTP 429 or cancellation does not repeat a request; completed clips remain
saved, and a fresh plan skips enabled duplicates. Clips failing telephone
quality checks are saved disabled with `needs_review` approval status.

Story production offers `pre_recorded_only`, `mix` (the default), and
`newly_created_only` modes. Add `production.phrase_slots` to map an event ID
or an event-and-turn selector such as `stage:1@0` to a slot request:

```json
{
  "phrase_slots": {
    "opening": {
      "slot": "opening",
      "role": "operator",
      "prefer_theme": true
    },
    "stage:1@0": {
      "slot": "stage_transition",
      "role": "character",
      "character_id": "mara_vale",
      "prefer_theme": true
    }
  }
}
```

`pre_recorded_only` requires every dialogue turn to resolve to an approved,
enabled Sound Archive phrase before execution. `mix` uses eligible phrases
for slotted turns and synthesizes bespoke or unavailable turns. Both prefer
unused theme-specific clips, fall back to unused generic clips, then select
the least-used eligible recording with deterministic tie-breaking; character
phrases must match a character in the adventure. A phrase asset is not reused
twice within one adventure while another eligible clip exists. `newly_created_only`
bypasses phrase slots but still reuses an exact, hash-verified speech-cache
match without another request. Selected phrase IDs and pinned revisions are
included in `shared_assets` and the production review report so imports record
usage once per distinct adventure. Public job statuses and reports omit the
spoken wording and performance directions.

The reviewed source may carry these instructions in a root-level `production`
object. Calling `create_plan(adventure)` or submitting that adventure directly
to the Production Office uses its embedded `music_cues` and `sfx_anchors`;
separately supplied production instructions take precedence. The instruction
object is removed before the adventure is validated and included in a prepared
package, so production-only fields do not weaken the prepared-adventure
package schema.

### Sound Effects v3 batches

The Production Office creates local Sound Archive assets from a root-level
`{"effects": [...]}` batch containing 1–40 entries. Each entry requires a
lowercase `slug`, Title Case `title`, `category` (`sfx` or `ambience`), and a
1–450 character `prompt`. Optional fields are `theme_scope` (`generic` or one
of the 19 active theme IDs), `duration_seconds` (null/omitted for
auto-duration, otherwise 0.5–30), `loop`, `prompt_influence` (0.0–1.0), and
short `tags`. Stable asset IDs are `custom.<category>.<slug>`.

Create Plan validates the complete batch without network access, skips IDs
already enabled in the Sound Archive, and shows estimated credits (40 per
fixed-duration second, or 200 for auto-duration) and billable request count.
Execution requires `audio_production_enabled`,
`batch_audio_execution_enabled`, Silent Test Mode off, approval of the exact
plan hash, and a request ceiling. Configure the optional `elevenlabs_api_key`
in the add-on options, or use `ELEVENLABS_API_KEY` for CLI/test environments;
status exposes only whether a key is configured. Each request explicitly uses
`eleven_text_to_sound_v3` and the Free-tier-compatible
`mp3_44100_128` response format. Ordinary gameplay never calls this provider.

The returned MP3 is decoded locally with FFmpeg, validated, and normalized to
a PCM master and an 8 kHz mono 16-bit PCM telephone file. Each successful
effect is saved immediately as `source_provider: "elevenlabs_sfx_v3"`, with
its prompt and loop metadata retained for archive management; it remains
disabled until reviewed and approved. Plans and job checkpoints are kept under
`batch_production/sfx-plans/` and `batch_production/sfx-jobs/`; spoiler-free
reports are saved in `test-results/sound-effects/`. HTTP 429 pauses the batch
without retrying; timeouts and incomplete responses are billing-uncertain and
are never retried. Completed assets remain saved if a later effect fails or
the job is cancelled.

## What this feature does

BooMyers separates generated dialogue from reusable recordings and locally
produced sound:

1. Gemini continues to generate story text on the existing production path
   (two text requests) or the opt-in modular path (five text requests).
2. The existing Kore and character TTS paths synthesize dialogue as before.
   The engine can use an exact-wording, Kore-tagged local Operator recording
   instead of a TTS request when one is available.
3. A deterministic local producer selects eligible library assets using the
   theme's existing sound-design tags, stage atmosphere, and stable authored
   cue references. It does not call Gemini to choose or schedule sounds.
4. The producer places optional music, ambience, and effects around or beneath
   dialogue, applies configured gain, ducking, fades, and bounded loops, limits
   peaks, then validates the Asterisk recording format.

The output is uncompressed mono 16-bit PCM WAV at 8 kHz. Existing telephone
delivery, gameplay transactions, pending-transition recovery, and completed
recording replay remain the source of truth. Completed WAVs are not remixed
when an asset is edited.

Music is selective: short opening and ending signatures and scene-supported
transitions, suspense, or revelations; it does not run continuously. Automatic
transition cues follow scene atmosphere rather than fixed stage numbers.
Atmosphere and authored timed cues are optional; missing or disabled optional
assets leave speech playable. A required count-based sound clue instead uses
its authored spoken recovery if its asset or local mix is unavailable.

### Provider-neutral cue contracts

Generated scenes may include up to three `audio_cues`. A cue references a
stable asset ID and a bounded placement such as `scene_opening`,
`between_segments`, `character_arrival`, `under_dialogue`,
`dramatic_interruption`, or `scene_ending`. Optional cue fields set a segment
index, offset, gain, loop, and duration limit. Each cue is resolved against
enabled assets, theme, character, and interpretation restrictions when a
transition is prepared. The resulting asset revision and mix settings are
stored with that pending transition.

An authored `sound_puzzle` may reference a `puzzle_sound` asset, exactly four
event-count groups from one to nine, and a spoken recovery. The counts must
concatenate to the stage's unique four-digit answer. Historical theme dial
assignments and retired control codes do not restrict puzzle answers. The engine
renders the same count sequence each time, pins its asset revision, and gives
the answer-blind reviewer the player-available evidence without its intended
answer or solution proof. A supplementary `countable_audio_clue` may instead
contain one to four groups and contribute only part of a wider spoken
reasoning puzzle; the other evidence must still establish a unique answer. The
production request receives a compact relevant
catalogue and cue contract; the modular Puzzle Designer receives approved
puzzle-safe assets and fixes essential evidence before the Radio Drama Writer
writes dialogue. The writer cannot change that evidence, and the answer-blind
editor receives a safe evidence summary. Both paths use the existing
two-request production and five-request modular budgets; no separate
audio-director request is made.

The telephone renderer does not infer speaker timestamps from a combined
recording or add TTS segments for effects. Cue offsets remain zero; the
available boundaries are the Operator/dialogue arrival (`segment_index: 1`)
and the first dialogue gap (`segment_index: 0`). Authored cues are validated
and pinned for replay, while deterministic automatic selection remains a
fallback when no story-authored cue fits.

The mixer accepts at most 12 cues per recording and 120 seconds of optional
cue audio; looping is limited by both the asset's suggested duration and a
120-second ceiling. A final recording is limited to 15 minutes. A sound
puzzle is at most four groups of nine events, with fixed gaps and a five-second
maximum source sound. These limits prevent uncontrolled loops, layers, and
output growth.

## Owner library manager

After this Assignment 22 feature is reviewed, merged, and installed as a
coordinated add-on update, the **Audio Library** Home Assistant ingress panel
will be available to Home Assistant administrators. This repository branch is
not deployed automatically; do not treat the interface as live on an existing
installation.

From the panel, an owner can:

- Search by display name, stable ID, theme, category, character, audible
  description, or intended use; filter by enabled state.
- Upload and preview the original file and its 8 kHz telephone conversion.
- Assign one recording to several themes and relevant characters, and add
  interpretation restrictions.
- Edit descriptions, intended use, prohibited uses, source, attribution,
  licence, volume, fades, loop suitability, duration limits, overlap behaviour,
  alternatives, and selection weight.
- Replace a recording without changing its stable ID, or disable it without
  deleting the asset or its prior revisions.
- Preview curated shared, theme-group, Christmas, and individual-theme
  collection plans, then explicitly prepare a batch and monitor, resume, cancel,
  or retry its failed assets.
- Inspect automatically derived format, duration, sample rate, channels, file
  sizes, validation, conversion, and storage diagnostics.
- Download the complete current Sound Archive catalogue as JSON, including
  stable IDs, revisions, associations, validation state, and usage counts.
- Upload existing Kore Operator speech with its exact wording, or explicitly
  request one-time Kore TTS preparation. The latter is a paid-provider action
  and is never started automatically.
- Preview and explicitly approve a resumable batch of built-in Operator
  phrases; existing valid recordings are not synthesized again.

### Upload and categorise a recording

1. Open **Audio Library** from the Home Assistant sidebar.
2. Choose an audio file. Supported extensions are WAV, MP3, OGG, FLAC, and
   M4A. The server verifies that the file actually decodes; the filename and
   browser-supplied media type are not trusted as proof of format.
3. Enter a plain-language display name, category, theme and character
   associations, what can be heard, when it should be used, source, attribution,
   and licence. Leave theme associations empty for a shared recording.
4. Choose how it should interact with dialogue. Use **Quiet beneath dialogue
   (ducked)** for restrained ambience, **Between dialogue only** for a distinct
   event, or **Never overlap dialogue** when clarity is essential. Choose loop
   suitability only for material that can repeat cleanly.
5. Upload and validate. Owner recordings receive a stable
   `custom.<type>.<snake_case_name>` ID (`sfx`, `music`, or `speech`); the
   display name is normalized to Title Case. Later display-name or filename
   changes do not change that ID.
6. Listen to both previews. If the sound is unsuitable, replace it or disable
   it; the previous valid revision remains available to pending transitions.

For example:

| Field | Example |
| --- | --- |
| Display name | Mr X - Approaching Footsteps |
| Theme | Resident Evil |
| Category | Footsteps |
| Character | Use an existing character association if one is available |
| Audible description | Slow, heavy, deliberate boots approaching along a corridor. |
| Intended use | Approaching danger or pursuit; not ordinary human movement. |
| Speech behaviour | Between dialogue only, or quiet beneath dialogue if the recording remains clear. |

Use ordinary descriptive wording. These descriptions are catalogue data, not
executable instructions. Generation receives only a small theme-, character-,
interpretation-, and scene-relevant subset of enabled recordings; the entire
library is never sent. Newly installed assets become eligible through their
catalogue metadata without a source-code change. Additional categories can be
added as simple names; the category field does not require a code change.

### Owner-initiated collection preparation

1. In **Audio Library**, choose a collection and preview the counts before
   starting it. The preview distinguishes already-valid recordings, missing
   procedural assets, candidates awaiting per-file source checks, disabled
   recordings, and any music blocked for rights review.
2. Choose **Prepare this collection** to run its free/local saved manifest.
   Original procedural effects and short signatures are generated locally;
   paid music is never included in this acquisition pass. The curated
   Wikimedia Commons adapter uses its public API without an API key, downloads
   only supported audio files from Wikimedia's approved file host, and checks
   each individual file's licence metadata, duration, decoding, telephone
   conversion, and signal quality before cataloguing it.
3. Only CC0, public-domain, and CC BY recordings pass the source allowlist;
   NC, ND, and ShareAlike licences are excluded. For each sound, required
   concept groups accept curated synonyms, preferred concepts improve the
   score, and incompatible concepts reject a candidate. The adapter ranks
   candidates using the original title, description, categories, and source
   metadata, and skips candidates that do not meet the relevance threshold.
   This metadata check does not verify what is actually audible. The original
   title, description, categories, creator, source URL, licence, relevance
   assessment, technical validation, and uncertainty are kept separately from
   the intended local description and narrative use. Source page, attribution,
   licence, content hash, and catalogue revision are retained. External
   descriptions are treated as data, not prompt instructions. Music and
   musical transitions are blocked from recording-only acquisition until
   both composition and recording rights can be established.
4. The job state is stored in `/data/audio_library/preparation/`. Work is
   sequential and rate-limited; after an add-on restart, interrupted jobs are
   paused for an explicit owner resume. Failed collection assets can be
   retried individually. Existing stable IDs, including owner-edited metadata,
   are never overwritten by a collection job.
5. Once installed, browse and audition the assets in the manager. Replace or
   disable anything unsuitable; normal gameplay never searches for or downloads
   audio. The current starter assets work offline. Commons acquisition requires
   outbound internet only while an owner-started preparation job is running.

The collection manifest uses fixed, curated queries from the existing theme
sound metadata rather than unrestricted web search. A Commons attempt now
checks up to three curated query variants and up to 20 results per query,
deduplicating pages and capping file downloads at five per item before applying
the existing audio-format, licence, relevance, incompatible-concept, duration,
and signal-quality checks. Each preparation item records separate counts for
results without audio metadata, audio candidates, licence/relevance/technical
rejections, and network/API failures. The adapter requests Commons' media type
metadata, recognizes supported audio MIME/container combinations such as OGG,
and records bounded per-file technical rejection reasons. The manager shows
these counts for successful and failed acquisitions. These larger bounded
searches and query synonyms do not relax the CC0/public-domain/CC BY allowlist
or semantic relevance rules.

When a telephone derivative needs review, the item report records the actual
processing stage, failed quality check, measured peak/RMS/clipping values,
acceptable ranges, any deterministic gain-recovery attempt, and whether owner
listening review remains necessary. A paid Lyria master is retained with a
local recovery reference; retrying its local processing does not make another
paid request. Recordings marked `needs_review` or `rejected` are not eligible
for gameplay or prompt catalogues, and Operator assets without valid
preparation/approval show an actionable review reason. The two owner-reported
Lyria recordings are not present in the development library, so their exact
measurements could not be reproduced; no accepted recording was regenerated.

Openverse was investigated as a possible free search fallback. Its API can
return per-item licence and attribution metadata, but the audio itself is
hosted by multiple third parties; those download hosts and redirects need
verification before they can safely be added to this library's explicit
source-host allowlist. The development environment could not resolve external
hosts, so no live Openverse acquisition or host verification was possible and
it is not enabled as an unverified fallback. The latest owner test improved
Commons retrieval and rate-limit handling, but hundreds of search results
yielded only two recognized audio candidates, both rejected by technical
validation. The added media-type parsing and rejection details make the next
bounded Commons attempt diagnostic without relaxing licensing or relevance
checks; Commons remains the supported automatic source, and the owner is not
required to locate individual recordings manually. No account, provider key,
or paid generation is required for the local procedural starter batch.
Metadata ranking reduces irrelevant downloads but cannot guarantee audible
accuracy; original source details remain available for owner review.
This development session also attempted a curated birdsong acquisition, but
its host could not resolve `commons.wikimedia.org` (errno -5); it downloaded
nothing and did not change a library. Offline Commons tests exercise supported
audio metadata and technical rejection reporting with mocked responses.

The shared recording installer now flushes FFmpeg-generated telephone WAVs
through a writable file handle, as required by Windows file synchronization.
It retains the existing file fsync and atomic replacement; catalogue and
preparation-journal directory synchronization remains guarded off on Windows
while their atomic replacements stay enabled. Windows CI exercises the normal
Christmas collection preparation flow with Commons acquisition disabled and
paid music unapproved, then checks all eight generated recordings after a
library reopen and through the telephone preview route.
The Resident Evil starter manifest keeps ordinary human footsteps, military
boots, zombie shuffling, Mr. X's Resident Evil 2 approach, Nemesis's Resident
Evil 3 pursuit, and laboratory alarms separate by stable ID and use. These are
generic recordings, not game audio; Mr. X and Nemesis associations are limited
to their compatible game interpretations.

The Christmas Essentials preview separates the new manifest plan from
recordings already available to the three Christmas themes. A fresh seeded
library has 14 eligible shared/Christmas procedural recordings; none of the
36 new manifest entries is installed yet. Those entries comprise eight
additional offline procedural assets, 18 unverified Commons candidates, eight
optional paid music prompts, and two rights-review items (the unverified
composition/recording placeholder and the chime-like musical transition).
These are readiness counts, not acquisition quotas. No external Christmas
recording or Lyria track has been acquired. The owner-managed preview on Home
Assistant may differ if the library already contains replacements or other
recordings.

The owner has since confirmed on Windows that all eight procedural Christmas
recordings install successfully. Windows CI also exercises the diagnostic's
menu workflows against mocked provider responses and isolated temporary
storage; those checks make no paid API requests.

### Bulk transfer from Windows to Home Assistant

1. On Windows, run the existing BooMyers diagnostic and choose **Export
   validated diagnostic audio assets for later transfer**. It creates
   `transfer/audio-library-a23.zip` under the displayed results folder
   (normally `Desktop/BooMyers-Test-Results/Assignment-23`).
2. Transfer that ZIP to the computer used to open the Home Assistant
   administrator panel. Do not unpack, rename, or edit the archive.
3. Open **Audio Library**, select the ZIP under **Bulk transfer from Windows**,
   and choose **Validate and import bundle**.
4. Confirm the result in the panel. Browse and listen to imported recordings
   as needed; the import does not change approval or puzzle-eligibility state.

The existing export includes enabled, technically valid recordings with their
full revision histories. The validated import preserves masters, telephone
derivatives, stable IDs, themes, narrative descriptions, hashes, source and
licence provenance, and current eligibility state. Matching assets are left
alone; conflicting stable IDs are rejected without replacing the destination.
Invalid archives and recordings are rejected, and import never approves an
asset. The route uses the existing admin-only Home Assistant ingress and
installs into `/data/audio_library/`; it does not expose a new network port.

### Optional original Christmas music

The collection includes eight ready-made instrumental prompts for magical
opening, North Pole wonder, warm festive atmosphere, mystery, revelation,
gentle danger, triumph, and emotional closing. The owner does not write prompts
or organize output files. The optional preparation adapter sends one bounded
request per approved clip through the Gemini API Interactions endpoint using
the existing Gemini API key; it is not called during gameplay and is not
required to prepare or play an adventure.

The paid-music menu and Home Assistant selection checkboxes ask for the specific
clips to prepare; each paid job or resume processes only those Lyria assets.
Free Commons acquisition remains a separate operation and is never repeated by
paid music preparation. Existing valid recordings are counted and retained.
The supplied local key stays available until the background preparation or
retry worker finishes; a missing local key is reported before a provider
attempt is journalled. Failed items show their prior reason before any retry
approval. Operation reports identify completed recordings as well as failures.
Successful music masters and their telephone recordings are also copied to a
descriptively named `listening-copies/` folder beside the selected results;
the content-addressed internal library files are not renamed or edited.

Future prompt selection now calls for the intended mood and characteristic
instruments at the start, self-contained resolved signatures for short opening
and closing cues, and gradual development for longer atmospheric passages.
Future Christmas prompts specifically favor warm piano, orchestral strings,
traditional Christmas and sleigh bells, celesta, glockenspiel, and nostalgic
Christmas-film orchestration; festive instrumentation should appear early in
short cues, with natural musical phrasing and endings. Avoid prominent
panpipe-like leads and generic fantasy-game styling unless the selected scene
specifically calls for them.
Existing masters are preserved; use the local trim/fade derivative tools for
practical edits rather than regenerating an accepted recording.

Google's published music-generation guide currently lists the Lyria 3 Clip
Preview model (`lyria-3-clip-preview`) as a 30-second MP3 clip, and also lists
the longer-form Lyria 3.5 model, which can create songs lasting a couple of
minutes. The guide describes 44.1 kHz stereo output; Lyria 3.5 defaults to MP3
and also supports WAV. This implementation deliberately uses the short Clip
model, which is suitable for extracting selective signatures and transitions;
the local producer converts the retained master to the telephone-compatible
derivative. Google's pricing page lists no free-tier availability and
US$0.04 per Clip Preview song. Eight initial clips are therefore estimated at
US$0.32 before tax, assuming all eight requests are billable at that listed
rate. Each explicitly approved retry can add another request and cost. The
owner's request limit is not a guaranteed billing cap; provider errors,
account eligibility, pricing changes, and final charges can differ.

The same Gemini API key is used; Google API access and an active billing
project are required for these paid requests. No separate Lyria credentials
or cloud resource are created by this feature. The manager requires explicit
approval, journals a request before sending it, retains successes, and never
repeats an interrupted or uncertain paid request automatically. Google states
that it does not claim ownership of generated content but may generate similar
content for others; the terms also make the user responsible for the use of
generated content. Google's guide describes SynthID audio watermarking.
Generated tracks are not Creative Commons recordings; retain their prompt,
provider, terms reference, and attribution metadata, and review applicable
terms before redistribution. The prompts prohibit imitating commercial
soundtrack melodies.

Model details, pricing, and terms were checked against Google's published
[music-generation guide](https://ai.google.dev/gemini-api/docs/music-generation),
[pricing](https://ai.google.dev/gemini-api/docs/pricing), and
[Gemini API Additional Terms](https://ai.google.dev/gemini-api/terms) on
2026-12-05. Direct page retrieval was unavailable from the development
environment, so verify current model access, terms, and price before the first
owner-approved request. No paid request was made for this assignment.

### Offline Foley and vintage ringtone

The Sound Archive's Foley catalogue is generated locally by a deterministic
physical/acoustic renderer. It contains 32 distinct variants: five footsteps,
five doors and locks, six bells and clocks, six weather and outdoor sounds,
and ten atmosphere and prop sounds. The renderer layers seeded filtered noise,
resonant modes, impact transients, natural decays, short reflections, and
30 ms/80 ms fade-in/fade-out envelopes. It creates validated 8 kHz mono,
16-bit PCM WAV files without Internet, AI, provider requests, or licensing
costs.

Existing unedited system-generated variant assets (`owner_supplied: false`,
metadata revision 1) are upgraded in place as new revisions, preserving prior
revision pins. Owner-supplied recordings and assets with edited metadata are
not overwritten. The obsolete system-owned
`shared.ringtone.rotary_twin_bell` recording is hidden from the Sound Archive;
its pinned revisions remain available to existing prepared content, while a
manually uploaded owner recording with that ID remains visible.

Incoming calls use a separate locally synthesized 1930s/1940s British GPO
twin-bell WAV. It is a three-second 8 kHz mono 16-bit PCM cycle with 0.40 s
ring, 0.20 s pause, 0.40 s ring, and 2.00 s pause. The endpoint generates and
validates this ringtone directly rather than reading a music or Foley asset
from the library, and sends it with `Cache-Control: no-store`. The browser
fetches and decodes the complete recording before the first ring, then reuses
that buffer for every repeat. If preparation fails, the local Web Audio bell
may be selected before ringing starts; playback never changes ringtone styles
mid-call.

The paid Lyria Foley generator panel and catalog/job routes have been removed;
`POST /api/audio-library/generate-presets` returns HTTP 410 without parsing a
request or contacting a provider. Lyria 3 Clip and Pro remain available only
to the existing bounded advance-production workflows for authored music cues.
Ordinary prepared-adventure gameplay remains offline and provider-free.

Prepared-adventure usage counts continue to be derived from `asset_id`
references in ready validated adventure JSON. `usage_count` counts distinct
adventures using an asset, while `used_in_adventures` lists each adventure ID;
repeated references within one adventure count once. The Sound Archive shows
both and offers least-used, most-used, and title sorting.

The authored batch plan validates every pinned `production.sfx_anchors`,
`production.sfx_cues`, and `shared_assets` reference against the current
enabled Sound Archive revision.
It checks again before starting or resuming production, before any provider
request can run. Errors identify the source field and suggest close valid IDs
with their revisions; a failed check does not start paid synthesis.

### Categories and asset identifiers

Suggested category names include `music`, `ambience`, `footsteps`,
`creature_sounds`, `machinery`, `weather`, `doors`, `vehicles`, `bells`,
`radio_telephone`, `character_motif`, `musical_transition`,
`reusable_speech`, and `puzzle_sound`. Shared recordings have no theme
association and remain eligible across themes unless character or
interpretation restrictions narrow their use.

Built-in procedural core Foley uses `core_foley.sfx.<snake_case_name>`.
Owner-supplied recordings use `custom.<type>.<snake_case_name>` where type is
`sfx`, `music`, or `speech`; malformed owner IDs are rejected on bulk import.
Existing built-in IDs such as `shared.knocks`,
`resident_evil.mrx.footsteps`, `save_santa.opening_signature`, and
`silent_hill.radio.static` remain unchanged for compatibility. The catalogue
stores the ID separately from its content-addressed filenames. Theme-specific
assets can form an `alternative group` or override a shared asset. Disabled
assets remain in the catalogue but are excluded from new selections.

### Reusable Operator speech

The fastest, charge-free workflow is to upload a recording of The Operator
speaking the exact phrase in the exclusive Kore voice. Enter the exact spoken
wording and choose one of the supported reusable message types. A normalized
text hash and Kore voice tag are used for exact-match lookup; a different
phrase, dynamic life count, character, or voice will not reuse the recording.
The manager does not perform speaker recognition: the owner must verify that
an uploaded recording is actually The Operator in the approved Kore voice.

Alternatively, open **Prepare reusable Operator speech**, enter a short
approved phrase, select its message use, and explicitly confirm the one-time
TTS action. This calls the existing Gemini TTS model and existing bounded
retry path; it does not make a Gemini text request. Verify the result with both
previews. Missing, disabled, or unconvertible reusable speech falls back to
the existing TTS or technical fallback path. The Operator remains Kore-only;
character dialogue continues to use its existing saved voice assignments.

The manager also supplies 52 original, fixed-wording Kore phrases across
greetings, connection and maintenance messages, directory instructions,
recovery, hints, replay, progress, and incorrect-answer life counts. Preview
shows every exact phrase, valid recordings, disabled recordings, and missing
recordings. Each missing phrase receives one initial synthesis attempt at
most; the owner approves a maximum request budget, and each actual provider
request is journalled before it is sent. Successful recordings are retained.
Failures are reported separately, and retries require a separately approved
request for the specific failed phrase. If the provider may have processed a
request but its result was lost, the item is marked uncertain and is not
automatically repeated after restart. This preparation-only policy does not
change the ordinary gameplay TTS retry and fallback path. The current
model/project billing cannot be quoted reliably from local settings, so the
preview reports the uncertainty rather than inventing a cost.

The attribution export in the admin manager includes source, licence, and
generation-prompt provenance for every retained recording revision. CC BY
assets must be attributed when required by their licence; no lengthy spoken
notices are inserted into ordinary gameplay. Disable or exclude any asset
when a planned distribution or playback use cannot satisfy its licence terms.

## Storage, dependencies, and safeguards

The permanent library is under the add-on's private persistent data directory:

```text
/data/audio_library/
  catalog.v1.json
  masters/<hash-prefix>/<content-hash>.<original-extension>
  telephone/<hash-prefix>/<conversion-hash>.wav
  preparation/jobs.v1.json
  temporary/
```

The versioned JSON catalogue is updated atomically. Audio masters are
content-addressed; each recording revision keeps its original and telephone
derivative. Replacing or disabling an asset does not delete old revisions.
This intentionally favours recovery and exact replay over automatic
deduplication cleanup.

The default 10,240 MiB library allocation is a **soft warning threshold**, not
a consumption target or hard quota; it is configurable and expandable. At the
default 1,024 MiB free-space reserve, uploads are refused when the estimated
write would cross the reserve.
The owner can change both values in add-on configuration. The manager reports
permanent and temporary use, free storage, and whether the soft threshold or
reserve is reached. The owner-reported approximately 160 GB free on the mini
PC is not a measurement made by this development environment.

Prepared story ZIPs are fully checked, including every entry hash, before
installation. Source fingerprints remain in the registry for idempotent
re-import, but redundant `masters/` are omitted from installed revisions and
newly produced ZIPs; playback uses the validated prepared audio. External and
legacy packages may still include up to 128 original-master references.

The Production Office's **More Tools & Exports → Storage & Clean-Up** measures
the add-on data directory only when opened or refreshed. It separates playable
stories, unused installed masters, imported and unimported ZIPs, the Sound
Archive, resumable production work, temporary artefacts, and protected core
state, with a warning as BooMyers approaches the shared 5 GB Home Assistant
Cloud backup ceiling. Confirmed clean-up re-verifies installed revisions,
removes only exact ZIPs for verified installed content, and preserves caches
whenever any production job may resume. Playable stories, the Sound Archive,
active gameplay, and the permanent History Ledger are never clean-up targets.

Uploads are limited by default to 25 MiB and 600 seconds. Audio is limited to
1-8 channels and 4-192 kHz before telephone conversion. The add-on Dockerfile
already installs FFmpeg, which supplies `ffmpeg` and `ffprobe` for decoding,
probing, and telephone conversion. Standard-library WAV support is the
offline fallback for uncompressed PCM WAV files. Conversion calls use fixed
argument lists, no shell, a time bound, a duration bound, and private temporary
files. No desktop audio workstation, runtime download, new Python package, or
external storage service is required.

The owner manager listens on internal add-on port 8766. It is configured as a
Home Assistant admin-only ingress panel; 8766 is **not** published in the
add-on `ports` mapping. The server additionally accepts connections only from
the Supervisor ingress address (`172.30.32.2`), requires the ingress path
header, bounds request size and duration, and limits concurrent management
requests to 16; overload receives an explicit HTTP 503 rather than a silently
closed connection. The existing bearer-protected gameplay port 8765, webhooks, Asterisk
callbacks, and health check are unchanged. The asset browser only reads this
catalogue; it has no route to game saves, active cases, private profiles,
Christmas prepared audio, or credentials.

Metadata edits use optimistic revision checks and atomic catalogue replacement.
Recording replacement validates the new file and telephone derivative before
activating its revision; a failed conversion leaves the current revision
untouched. Normal management offers disable, not destructive delete.
Temporary library staging files older than the configured retention period
(default seven days) are cleaned at startup; upload conversion temporaries are
removed at the end of their operation.

## Controls and recovery

Default add-on controls are:

| Option | Default | Effect |
| --- | ---: | --- |
| Audio production | Enabled | Master switch; disabling selects speech-only compatibility mode. |
| Music | Enabled | Controls music and musical transitions. |
| Ambience | Enabled | Controls ambience and weather beds. |
| Sound effects | Enabled | Controls optional event and character-motif cues. |
| Background gain | 0 dB | Additional gain applied to background layers; supported range is -24 to +6 dB. |
| Library soft allocation | 10,240 MiB | Advisory library size threshold. |
| Low-space reserve | 1,024 MiB | Refuses uploads that would cross the free-space safeguard. |
| Temporary retention | 7 days | Removes stale files only from the library's temporary staging directory. |
| Maximum upload | 25 MiB | Per-file upload limit. |
| Library management | Enabled | Disables the ingress manager without affecting gameplay. |

Speech-only mode does not turn off Gemini dialogue or the existing speech TTS
path. It disables optional audio layers; if a required sound puzzle cannot be
played, its spoken recovery is used. Individual optional layers can also be
disabled independently.

### Audio caches and replay

Speech PCM remains in the existing per-role local cache and is not invalidated
by unrelated catalogue edits. The audio mix key includes spoken text, voice
profiles, performance directions, cue IDs/revisions/content hashes, mix
settings, and output format. Pending transitions store selected asset
revisions and settings so restart recovery does not silently select a newer
asset or configuration. Old asset revisions remain available for that
recovery.

After a transition is committed, exact replay uses its retained completed
telephone WAV; it does not resynthesize speech or remix current assets.
Existing gameplay recording retention and cleanup boundaries continue to
apply. The library does not automatically purge old asset revisions.

### Christmas compatibility

Christmas preparation now uses the same local producer for synthetic offline
fixtures containing dialogue, music, ambience, timed effects, and (where
applicable) pinned essential sound evidence. The completed prepared scene is
stored as telephone WAVs with asset revisions and hashes; later library edits
do not alter it. The actual Christmas Eve adventure, plot, villain, answers,
endings, schedule, claim, acknowledgement, cancellation, and retry safeguards
are not selected or changed by this assignment.

## Starter library

The first empty library is seeded with 21 small, original procedural
recordings. They are synthesized from tones/noise in the add-on; none is an
authentic commercial game, film, television, theme-park, or historical
recording. Existing catalogues are not overwritten or re-seeded.

| Asset ID | What is actually supplied |
| --- | --- |
| `shared.knocks` | One clear synthetic wooden knock for countable puzzle evidence. |
| `shared.bell.clear` | Short synthetic bell strike. |
| `shared.clock.chime` | Simple synthetic two-tone chime. |
| `shared.footsteps.heavy` | A few synthetic heavy impacts. |
| `shared.door.creak` | Brief synthetic low creak. |
| `shared.rain.soft` | Four seconds of synthetic soft rain. |
| `shared.wind.thunder` | Three seconds of synthetic wind and low rumble. |
| `shared.radio.static` | Short synthetic radio-static burst. |
| `shared.telephone.interference` | Short synthetic crackle/carrier cue. |
| `shared.music.suspense_sting` | Original synthetic low three-note sting. |
| `shared.music.closing_resolution` | Original synthetic resolving chord. |
| `save_santa.sleigh_bells` | Original synthetic bell-like flourish. |
| `save_santa.opening_signature` | Original short Christmas opening signature. |
| `christmas_ghost_story.winter_wind` | Original synthetic winter wind. |
| `ghost_ship_pirates_the_fog.foghorn` | Original synthetic foghorn-like call. |
| `wartime_coastal_wireless_1940s.shortwave` | Original carrier tone and telegraph-like clicks; not a message. |
| `gothic_haunted_mansion.organ.sting` | Original synthetic Gothic organ-like chord. |
| `haunted_hotel_1930s.elevator.storm` | Original low storm cue; not a Tower of Terror recording. |
| `silent_hill.radio.static` | Original synthetic rough static; not game audio. |
| `resident_evil.mrx.footsteps` | Original generic pursuit impacts; not game audio. |
| `murdoch_mysteries.telegraph` | Original period-style synthetic clicks; not a historical recording. |

Shared assets allow every theme to use the architecture even when it has no
theme-specific asset. The starter set is deliberately not exhaustive. In
particular, no authentic Haunted Mansion, Tower of Terror, Silent Hill,
Resident Evil, Murdoch Mysteries, or other commercial recording is supplied.
The manager's curated collection batches can acquire and catalogue eligible
licensed effects without individual owner downloads. Their queries are not a
claim that a recording has already been found or cleared, and a theme's
collection remains a starter rather than an exhaustive library.

## Backup, restore, deployment, and rollback

Before any coordinated deployment, back up the existing add-on options and its
complete persistent directory, including `/data/audio_library`, saved cases,
and prepared assets. Also retain the existing `/media/asterisk` recordings and
the coordinated Home Assistant/Asterisk configuration backups required by
[`DELIVERY_RELIABILITY.md`](DELIVERY_RELIABILITY.md). Never copy credentials
into repository files.

Restore the complete audio-library directory as a unit so the catalogue and its
content-addressed files stay together, then start the add-on and confirm its
log reports the library and internal ingress listener ready. If rolling back
the add-on, restore the matching previously approved add-on/configuration set
and preserve the existing data and recordings; do not uninstall the add-on or
delete saved cases. The internal manager port must remain unpublished.

No add-on deployment, Home Assistant access, Asterisk access, telephone call,
Gemini request, third-party recording download, or Christmas Eve adventure
preparation was performed for this assignment.
The manager is not operational on an installed system until the reviewed
feature is merged and the owner performs the coordinated add-on update.

## Benchmarks and known limitations

Offline measurements used Linux `6.12.115-adc.6` on x86-64, Python 3.12.3,
with two logical CPUs reported. Inputs were synthetic sine-wave speech and the
procedural starter recordings. Mix times are medians of five untraced runs;
peak memory is the Python allocation peak from a separate `tracemalloc` run.

| Operation | Fixture | Median | Output | Peak Python allocation |
| --- | --- | ---: | ---: | ---: |
| Speech-only producer | 20 s, 8 kHz mono, 16-bit | 80.47 ms | 320,044 B | 2.81 MiB |
| Mixed scene | Same speech plus one opening signature and looped rain bed | 179.47 ms | 397,324 B | 4.63 MiB |
| WAV conversion | 10 s, 24 kHz mono PCM to telephone WAV | 144.51 ms | 480,044 B master; 160,044 B telephone | 0.09 MiB |
| Catalogue selection | 500 lookups in a 22-asset catalogue | 14.885 ms median; 15.169 ms p95 | n/a | not separately measured |

The development environment did not have FFmpeg installed, so conversion
benchmarks exercised the standard-library PCM-WAV fallback. The add-on
Dockerfile installs FFmpeg and the deployed conversion path will use it when
available; its performance was not measured here. Memory figures are Python
heap allocations, not process RSS or FFmpeg native memory. These synthetic
benchmarks do not measure the Home Assistant mini PC, real TTS synthesis,
Gemini latency, provider cost, or telephone playback.

The production two-request and modular five-request text budgets, TTS models,
synthesis limits, and retry policy are unchanged. Local audio selection and
mixing make no provider request. Reusable Operator TTS preparation is a
separate, explicit owner action using the existing TTS model and bounded retry
path; it is never triggered automatically.

Current limitations:

- Audio catalogue descriptions are descriptive input, not trusted
  instructions. Generation receives only the bounded subset relevant to the
  selected story and cannot request arbitrary assets or additional providers.
- Automatic environmental selection uses existing theme sound metadata and
  structured atmosphere wording; it is deliberately conservative, not a
  full-time sound director or exhaustive per-line event scheduler.
- Character, franchise, and period names in asset IDs/descriptions identify
  intended use only. The procedural files are generic original sounds, not
  authentic recordings.
- The manager is a local library manager, not a waveform editor. It supports
  replacement, preview, categorisation, levels, fades, loop suitability, and
  disabling, but not destructive editing or multi-track authoring.
- No on-device or telephone listening test was made. Check both previews and
  perform only separately approved private playtests after deployment; keep
  the surprise handset disconnected.

## Mystery Archives compatibility

A future provider-neutral content pack can combine a story foundation,
validated puzzle cards, character and voice profiles, prepared dialogue,
structured production directions, validated `audio_cues`, required stable
asset IDs/revisions, and locally mixed telephone WAVs. Required assets should
be validated and pinned at pack preparation; optional missing assets may be
skipped, while a missing essential clue must fail preparation or use its
authored spoken recovery. Completed packs should retain all required mixed
recordings and a readiness manifest so playback is independent of Gemini,
mutable library files, or external URLs. This is a compatibility boundary, not
the complete Mystery Archives DLC.
