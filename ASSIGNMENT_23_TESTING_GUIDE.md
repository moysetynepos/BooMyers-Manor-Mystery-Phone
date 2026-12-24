# Assignment 23: owner-controlled comparison guide

> **Historical scope:** This is an optional, owner-controlled diagnostic for
> the retained production and modular generation experiments. It is not
> normal gameplay, is not required for Assignment 24 acceptance, and does not
> override the prepared-only architecture in
> [`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md). No paid action is
> authorized by this document.

This is a local Windows diagnostic for comparing the production and modular
adventure pipelines. It uses the checked-in game engine and modular generator;
it is not a second generator. It does not deploy to Home Assistant, touch live
game saves, send Home Assistant webhooks, connect to Asterisk, or place calls.
The development workflow makes no provider request unless you explicitly
approve a paid action in the menu.

## Windows setup

- Windows 10 or 11.
- Python 3.10 or newer. Install for your Windows user from
  <https://www.python.org/downloads/windows/> and select **Add python.exe to
  PATH**. Do not select an administrator-only installation unless that is
  already your normal setup.
- Keep the repository files together; do not copy only the launcher.
- No `pip` packages, Docker, administrator access, Home Assistant, Asterisk,
  or telephone connection is required. WAV playback, procedural preparation,
  mixing and Operator speech use the local Python implementation. Importing
  some Commons formats and optional Lyria MP3 validation require both
  `ffmpeg.exe` and `ffprobe.exe` on `PATH`; the tool detects missing binaries
  before a paid Lyria request and explains the blocker. Install a trusted
  Windows FFmpeg build for your user, add its `bin` folder to your user `PATH`,
  then restart the diagnostic. Commons acquisition also needs ordinary
  internet access; procedural assets remain offline.

Double-click `Run-Assignment23-ComparativeTest.bat` from the repository folder.
If Python is missing or older than 3.10, the launcher explains what to install
and exits without making a request. The equivalent command from Command Prompt
is `py -3 comparative_test.py`. To change the output location, run
`py -3 comparative_test.py --results-root "D:\BooMyers-Test-Results"`.

New diagnostic cases, saved responses, reports, audio and audio-library files
are kept under
`%USERPROFILE%\Desktop\BooMyers-Test-Results\Assignment-23` by default (using
the Windows Desktop location when it is redirected). Existing audio libraries
under Documents are reused in place when the Desktop library does not yet
exist; no files are copied, deleted, or overwritten. To work directly with the
older Documents results, use
`py -3 comparative_test.py --results-root "%USERPROFILE%\Documents\BooMyers-Test-Results\Assignment-23"`.
The **Open the results folder** menu action opens the active results location.
After each menu operation, the tool displays and saves the exact path to a
concise text diagnostic report, including cancellation and failure details.
These results are separate from Home Assistant's `/data`, live game state,
case and voice history, delivery journals, prepared Christmas recordings and
schedules. Keep this directory private: its `SPOILERS` folder contains answers
and may contain generated personalisation. The ordinary `BLIND` exports redact
private profile names where they can be identified.

The creative selection shown in the preview is the selection used by both
pipelines and saved in the run manifest; it is not selected again after
approval. Each comparison also stores a validated, per-run copy of the enabled
audio catalogue under that run's `resources/audio-library` folder. This keeps
both pipelines and later offline resume on the same asset revisions even if
the reusable source library is edited. The source library is not changed, but
the private results folder uses additional disk space for the snapshot.

During text generation, the current stage and active provider wait are shown
periodically and saved in each pipeline's `progress.json`. A received provider
response is preserved before local validation. If a run is interrupted, first
choose **Resume interrupted text-response validation offline** and select its
comparison folder. This revalidates saved responses against the saved creative
context and audio snapshot; it makes no provider request and does not retry an
attempt whose response or billing status is uncertain.
Provider failures are distinguished as request rejections, rate limits,
received provider-error responses, or failures with no observed response.
Reports include only safe error categories, exception types, HTTP status codes
and a recommended next action; raw exception text is omitted. A returned error
status does not establish whether the provider billed the request.

For an incomplete modular adventure, choose **Assess and continue an incomplete
modular adventure**. The first step revalidates the saved responses and
dependency-aware stage checkpoints offline, with zero provider requests. It
reports the last valid stage, outstanding mandatory stages and reviews,
cumulative submitted request count, existing ceiling, requests still
authorized, billing-uncertain requests, and any known token-usage estimate
separately from usage that is not recorded. A list-price estimate is not a
provider invoice. If the checkpoint or cumulative request history cannot be
verified, the tool stops without falling back to an older budget.

Only after reviewing that assessment can you separately authorize
continuation. Enter `CONTINUE` and a request count that covers the remaining
mandatory stages without exceeding the original per-adventure ceiling. The
ceiling is cumulative across attempts; it is never reset or increased. A
request with uncertain billing is not automatically repeated. If offline
validation finds the adventure already complete, no continuation request is
needed. Use the same local private profile if the original run used one.

To remix accepted stage speech without generating it again, choose **Remix
saved Stage audio offline without regenerating speech**, then select the saved
comparison, pipeline, stage, and speech attempt from the numbered lists. The
operation requires the saved `telephone-speech-only.wav` and the matching
frozen audio catalogue. It makes zero provider requests, preserves the source
recording, and writes a separate `OFFLINE-REMIX` WAV with a readable report.
If either saved input is missing or its catalogue fingerprint does not match,
the operation stops without changing the existing files.

## Offline recovery checks

The focused automated regression checks do not make paid provider requests:

```text
py -3 -m unittest discover -s tests -p test_audio_preparation.py -v
py -3 -m unittest discover -s tests -p test_comparative_test.py -v
py -3 -m unittest discover -s tests -p test_production_live_test.py -v
py -3 -m unittest discover -s tests -p test_modular_generation.py -v
```

They simulate a received Lyria response, a local conversion/validation failure,
recovery from the saved master without a second paid request, a full master
longer than its intended playback excerpt, Commons rate limiting and search
caching. For a Windows owner check, run the launcher, select a free/procedural
collection, and confirm the diagnostic report is displayed and opens from the
results folder. Do not select paid Lyria generation for these checks. Automated
simulations do not establish live-provider behavior or replace testing on the
owner's Windows installation.

## Credentials and private profile

Choose **Run one approved text comparison** and enter the existing Gemini API
key at the hidden prompt only after reviewing the plan. The key is not written
to a report, URL, command line, or saved response. Do not paste it into a file
or share it. The tool does not create a cloud project, enable billing, or check
the account's remaining balance. Confirm that the existing Google AI Studio
project and its billing tier can use the selected model before approving a
paid request.

At the optional profile prompt, press Enter to use no household information.
If explicitly testing personalisation, enter the path to the owner's local
private-profile JSON; the sample at
`mystery_phone/private_profile.example.json` contains fictional data only.
Never put the real profile in the repository. Selecting a profile can add
generated household details to the private spoiler exports. The tool does not
invent missing household details.

## Initial comparison matrix and request controls

Run each paired comparison as a separate menu action, so the owner can stop
after any result:

| Pair | Theme / dial code | Difficulty | Production maximum | Modular maximum | Pair maximum |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Save Santa / `11` | 1 | 2 | 5 | 7 |
| 2 | Victorian Sherlock Holmes / `31` | 2 | 2 | 5 | 7 |
| 3 | Silent Hill / `28` | 3 | 2 | 5 | 7 |

The initial matrix therefore plans at most 21 text requests if all three pairs
are run and every pipeline uses its full ceiling. The menu also supports
production-only (at most two) or modular-only (at most five) runs. It includes
all selectable themes, all five puzzle levels, and Random Surprise. Random
Surprise resolves once before generation; the pair then shares that theme,
interpretation, cast, voice compatibility, profile selection, model
configuration and audio-catalogue revision. The two adventures remain
independent. Randomness is not claimed to be reproducible.

**Assignment 23G retest priority:** start with the existing saved comparison
responses, not new generation or audio preparation. Use **Resume interrupted
text-response validation offline** on run
`a23-20261205-183322-8daaed` to exercise the corrected hint validation and
local modular recovery without another provider request. Keep the saved
responses and frozen 16-asset catalogue unchanged. Run
`a23-20261205-183042-7e3a94` contains a Puzzle Designer request interrupted
while active; its response and billing are uncertain, so do not repeat or count
it as unbilled. Check actual provider usage before considering any new
request.

If the saved responses cannot produce a complete case, reconcile both runs'
usage first. Only with separate owner authorization, run Save Santa / Level 1
as **Production only**, using the existing two-request production ceiling and
the reviewed creative context. Freeze and reuse the available audio catalogue;
do not regenerate accepted recordings or add Commons, Lyria, or TTS requests
for this first case. Review the complete case and its required puzzle/story
reviews, then verify ordinary gameplay only in an owner-approved environment.
After that first case is playable, proceed to a paired comparison. The menu
requires `AUDIO FROZEN` before generation and shares that catalogue across both
pipelines.

Before each paid text comparison, the menu shows the selected actions,
per-pipeline and pair request ceilings, model, thinking level and a maximum
output-token list-price exposure estimate. At the pricing check date shown in
the menu, that output-only exposure is approximately **US$0.2458** for a
production run, **US$0.6144** for a modular run, **US$0.8602** for one paired
comparison, or **US$2.5805** for all three pairs. This assumes every request
uses the full 32,768-token output limit at the listed Gemini 3.8 Flash output
rate; it is deliberately conservative, excludes variable input tokens, and is
not an invoice or an exact monetary cap. Rates are listed in USD and are not
converted to GBP. Actual eligibility, free-tier use, project billing, tax,
other project traffic and provider billing are account-specific. Promotional
credits shown in AI Studio may be consumed before prepaid funds when eligible,
but their application to this account and to each model (especially music
generation) is unverified. Keep the original test allowance until provider
usage and billing confirm otherwise; do not treat credits as unrestricted
cash or the estimate as a spending target.

Current planning prices are dated and shown in the menu and machine-readable
reports. They are only used through their displayed validity date; recheck the
official [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing)
before any later paid test. Each text run requires you to type `RUN`. There are
no automatic repeat of an uncertain or permanently rejected request. One
confirmed transient HTTP 500/502/503 failure may receive one retry when the
selected ceiling has room; that attempt is included in the ceiling.

## Assignment 23G-A recovery and preparation deadline

The comparison menu defaults to **Strict standard ceilings** and separately
offers **Recovery-enabled ceilings**. Before `RUN`, it displays the selected
per-pipeline and combined submitted-request ceilings:

| Policy | Production | Modular | Paired comparison |
| --- | ---: | ---: | ---: |
| Strict standard | 2 | 5 | 7 |
| Recovery-enabled | 4 | 7 | 11 |

Failed, rejected, and billing-uncertain submitted attempts count. Recovery
requests are reserved for a specific correctable defect, not routine
generation. The pipelines preserve valid earlier stages, revalidate corrected
content, and complete both required independent reviews before accepting an
adventure. A review rejection that cannot safely be corrected within the
remaining ceiling is a final failure; the tool does not silently change
pipelines or start another adventure under a fresh budget. Interrupted
billing-uncertain requests are never retried automatically. Existing
comparison manifests and authorizations are not retrospectively expanded.

Home Assistant's default overall preparation deadline is **30 minutes**
(`preparation_deadline_seconds: 1800`; configurable from 15 to 60 minutes).
This bounds generation, mandatory reviews, approved corrections, speech
preparation, local audio processing, and callback readiness as one operation.
Thirty minutes allows the five-stage modular pipeline and speech/audio work to
finish without combining unbounded provider waits. Progress and the final
failure stage are saved locally. If the deadline expires, the operation stops;
a telephone callback can still use the validated offline message only if that
fallback is ready. Mobile or persistent owner notices remain inactive until
the owner configures and approves them during deployment.

If a provider attempt is interrupted, its billing may be uncertain; do not start
a replacement automatically. A failed pipeline is recorded and the menu asks
separately whether to continue the independent other pipeline. Saved responses
can be reopened or revalidated offline without regenerating them.

## Review without spoilers

The comparison produces three separate portable packages for each completed
blind case in `ANDROID-REVIEW-PACKAGES/Case-A` (and `Case-B` for a pair):

- `Case-A-OWNER-LISTENING.zip` has a spoiler-free summary, a short audio
  shortlist, a simple listening scorecard, and only selected 8 kHz telephone
  mixed/speech-only recordings already synthesized by explicit approval.
- `Case-A-ANSWER-BLIND.zip` has the readable Markdown and JSON player-evidence
  exports, earlier recoverable evidence, scheduled sound groups and pauses,
  intended difficulty, blind case label and a written-review scorecard. It has
  no answers, proofs, hints, hidden story facts, or future transitions.
- `Case-A-EDITORIAL-SPOILERS.zip` is clearly labelled as spoilers and includes
  the full written adventure, theme and character references, intended answers
  and proofs, hints, audio direction and validation/comparison information.

The folders beside the ZIPs retain individually readable Markdown, JSON and WAV
files. When a private profile was used, select the same local profile for export
so exact household details can be removed; the profile itself is never included.
Start independent ChatGPT review with
`ANSWER-BLIND/PLAYER-AVAILABLE-PUZZLE-EVIDENCE.md` and `SCORECARD.json`. Do not
send the editorial spoiler package until independent answers and proofs are
recorded. The blind evidence describes scheduled sound counts and grouping;
textual representation establishes logical evidence only, not audibility or
human listening difficulty. Earlier success-transition dialogue is included
only after that earlier stage has been solved. Current-stage transitions and
later revelations are excluded.

To transfer from Windows, use Quick Share for Windows or copy the three ZIPs
from File Explorer to the Android phone by USB. Android's built-in Files app
can extract the ZIPs; no specialist app is required. In ChatGPT on Android,
attach the two answer-blind files above first. If ZIP handling is inconvenient,
transfer or upload those individual Markdown and JSON files from their retained
folders. Bluetooth headphone playback is private, but does not prove the
physical rotary telephone will sound identical.

Answers and proofs are in `SPOILERS/SPOILERS-answers-and-proofs.json`; hints are
in `SPOILERS/HINTS-OPEN-AFTER-FIRST-SOLVE.json`. The complete story, character
references, narrative, success and failure endings, audio cues, fact ledger
and validation outcomes are in the clearly marked owner-private editorial
export. Keep these out of spoiler-free reviews. Deterministic validation and
the pipeline's own review do not count as independent human acceptance.
Puzzle correctness and fair solvability are mandatory regardless of the total
weighted score. Scorecards also explicitly assess the 2 December rehearsal
shortcomings documented in `DEVELOPMENT_BASELINE.md`; suspected historical
causes are not stated as confirmed facts.

## Selective audio

After reading the written adventure, choose **Selectively synthesize a reviewed
representative scene**. Select one successful pipeline and one available
scene. The tool recommends a short shortlist with estimated durations and
marks one core scene; optional samples are only for a missing quality dimension.
The target is approximately five minutes of initial listening per paired
comparison, not a limit on adventure length. Do not synthesize every scene or
audition every established character. Choose one core representative per blind
case first; add an optional listening-puzzle or ending sample only when needed.
The tool displays the maximum TTS request count and the current
per-10-second output-rate estimate before asking for a bounded request count,
`REVIEWED`, and a separate `RUN AUDIO` approval. This is not a monetary cap:
duration and text input vary, project billing eligibility must be checked, and
failed or interrupted attempts may still be billable. Rates are dated in the
report. Each selected scene uses the production TTS and mixer and saves:

- The original 24 kHz dialogue.
- A telephone-quality 8 kHz speech-only mix.
- A telephone-quality 8 kHz mixed recording with available story cues.

Speech is synthesized once; the two telephone versions reuse the same speech.
Listen to both telephone versions, especially puzzle evidence, before recording
subjective judgements. The owner pack defaults to the 8 kHz telephone mixed
recording, with telephone speech-only audio for comparison. The tool reuses
already generated speech and does not synthesize the shortlist automatically.
The scorecard focuses on voice distinction, natural interaction, style,
emotion, music/effects, clue intelligibility and enjoyment. The tool records
request and duration metadata and
available token usage, but does not claim subjective audio quality without
owner listening. `AUDIO-COMPARISON-REPORT.md` supplies blind-label rows and
listening-note fields. It is not a final pipeline recommendation.

Successful recordings are reused when reopened. Incomplete attempts and their
journals are preserved and are not automatically retried. A new attempt needs
another separately approved request budget. Optional speech-to-text, dialogue
generation and audio mixing do not originate a call or webhook.

## Audio preparation and transfer

- **Before text generation:** first prepare relevant free procedural assets,
  then attempt owner-authorized free Commons acquisition. Review the results;
  optionally approve one small music sample, then complete a relevant music
  collection only if useful. Freeze the resulting shared audio catalogue before
  paired generation. No individual external recordings need to be sourced by
  hand. Audio assets and revision SHA are captured for both pipelines.
- **Optional Lyria music:** choose **Prepare selected optional Lyria music**
  only if wanted. The existing preparation manager supports
  `lyria-3-clip-preview` and `lyria-3-pro-preview`, using the existing Gemini
  project, credentials, approvals and attempt journal. The current planning
  rates last checked on 5 December 2026 are US$0.04 per Clip generation and
  US$0.08 per Pro generation before tax; recheck current official
  [pricing](https://ai.google.dev/gemini-api/docs/pricing) and model details
  ([Clip](https://ai.google.dev/gemini-api/docs/models/lyria-3-clip-preview),
  [Pro](https://ai.google.dev/gemini-api/docs/models/lyria-3-pro-preview))
  before every paid request. Clip is selected below 20 seconds of intended
  usable music; Pro is selected at 20 seconds or longer. The owner can
  explicitly override one selected item after seeing its model and estimate.
  Clip produces a 30-second recording; Pro produces a longer full composition
  (up to about three minutes). Official model material identifies MP3; Pro
  specifies 48 kHz stereo. The exact bitrate and identical source fidelity
  claims are not relied upon. Audio is locally edited only when musically
  appropriate, then converted and validated for 8 kHz mono telephone delivery.
  Original masters remain untouched; new derivatives record source ID, revision,
  hash and edit settings. Existing valid recordings are not regenerated.
- **Start small:** after confirming the existing project dashboard and pricing,
  prepare one Clip sample first. Review its telephone-quality result. Approve a
  Pro sample only if a longer structured composition would add value. There is
  no automatic model substitution or automatic paid retry. Promotional-credit
  eligibility, project-level API execution and actual billing remain
  unverified. No new project or billing is enabled. Paid music preparation is
  optional and must happen before the paired generation if it is to be part of
  the shared catalogue.
- **Christmas priority:** `Christmas Essentials` remains first in the
  collection manifest; seven short planned cues use Clip and the extended
  North Pole orchestral passage uses Pro. These are optional reusable recordings
  only. No Christmas Eve adventure, schedule or automation is prepared or
  changed.
- **Operator:** choose **Prepare a small paid Kore Operator sample** and enter
  the number of missing phrases to attempt. It uses the existing 52-phrase
  manifest and Kore voice, reuses successful recordings, and makes at most one
  initial attempt per selected phrase. It displays the selected request count
  before a separate approval. TTS duration and text input prevent a reliable
  total cost estimate before provider usage is returned. Retries require
  separately approved requests. Choose **Separately approve one failed/uncertain
  audio retry** to select an existing failed item; one extra attempt is approved
  only after a separate prompt.
- **Transfer:** choose **Export validated diagnostic audio assets for later
  transfer** for a ZIP that retains stable IDs, revisions and attribution and
  contains no game state. The adjacent import action imports a reviewed bundle
  only into isolated test storage and never overwrites existing IDs. No
  diagnostic assets or game state are automatically copied to Home Assistant.
  After independent review and deployment approval, an operator can transfer
  the bundle and use the audio-library bundle importer in the production
  installation; inspect its manifest and rights first.
- **Local music edits:** choose **Create a local music derivative** to trim a
  prepared master, apply short fades, gain and peak limiting, and create a
  separately identified validated telephone asset. FFmpeg is required. This is
  local-only and never replaces the master.

## Comparative testing after the first playable adventure

1. After the first complete adventure has been reviewed and is playable, freeze
   the existing audio catalogue and choose **Run one approved text comparison**
   → **Save Santa / Level 1** → **Both**. Keep the approved interpretation and
   shared character/cast settings. Authorize the existing per-pipeline ceilings
   only after reviewing earlier provider usage: at most two production and five
   modular text calls. No TTS is automatically generated.
2. Transfer `Case-A-ANSWER-BLIND.zip` and `Case-B-ANSWER-BLIND.zip` to Android.
   Upload each Markdown evidence file and scorecard to ChatGPT before opening
   any editorial package. ChatGPT and Copilot can independently solve and
   assess the written adventures.
3. After written review, selectively synthesize the recommended core scene for
   each case only when speech approval is appropriate. Listen privately to the
   telephone-quality mixes and record the scorecard. Add samples only to cover
   an unassessed dimension.
4. Stop and compare actual provider usage and project billing before approving
   another pair, more TTS, Operator preparation, music generation or retry.

## Resume and reports

If the process stops, reopen the launcher and choose **Resume interrupted
text-response validation offline**, then enter the comparison folder shown
after the run. This reuses saved provider responses and does not make requests.
If interrupted audio has uncertain billing, it is retained for review, not
replayed. Resume only by explicitly authorizing a new attempt when appropriate.
Reports, token usage, validation failures, generation time, stage times,
speaking-character/puzzle/audio counts and audio output sizes are saved beside
the artifacts. Ordinary return-call latency is not measured because no call is
made.

The independent written assessment plus the owner's selected audio listening
and gameplay impressions should inform any future pipeline recommendation.
Assignment 23 does not change the production default, model, request budgets,
telephone safeguards or Christmas workflows. No paid comparative generation
is part of development or automated tests.
