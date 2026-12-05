# Assignment 23: owner-controlled comparison guide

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

All diagnostic cases, saved responses, reports, audio and audio-library files
are kept under
`%USERPROFILE%\Documents\BooMyers-Test-Results\Assignment-23` by default.
They are separate from Home Assistant's `/data`, live game state, case and
voice history, delivery journals, prepared Christmas recordings and schedules.
Keep this directory private: its `SPOILERS` folder contains answers and may
contain generated personalisation. The ordinary `BLIND` exports redact private
profile names where they can be identified.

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
| 2 | Murdoch Mysteries / `32` | 2 | 2 | 5 | 7 |
| 3 | Silent Hill / `28` | 3 | 2 | 5 | 7 |

The initial matrix therefore plans at most 21 text requests if all three pairs
are run and every pipeline uses its full ceiling. The menu also supports
production-only (at most two) or modular-only (at most five) runs. It includes
all selectable themes, all five puzzle levels, and Random Surprise. Random
Surprise resolves once before generation; the pair then shares that theme,
interpretation, cast, voice compatibility, profile selection, model
configuration and audio-catalogue revision. The two adventures remain
independent. Randomness is not claimed to be reproducible.

Before each paid text comparison, the menu shows the selected actions,
per-pipeline and pair request ceilings, model, thinking level and a maximum
output-token list-price exposure estimate. At the pricing check date shown in
the menu, that output-only exposure is approximately **US$0.2458** for a
production run, **US$0.6144** for a modular run, **US$0.8602** for one paired
comparison, or **US$2.5805** for all three pairs. This assumes every request
uses the full 32,768-token output limit at the listed Gemini 3.8 Flash output
rate; it is deliberately conservative, excludes variable input tokens, and is
not an invoice or an exact monetary cap. Rates are listed in USD and are not
converted to the owner's approximately £4.80 available balance. Actual
eligibility, free-tier use, project billing, tax, other project traffic and
provider billing are account-specific. Do not treat the estimate as a spending
target or assume the available balance covers the full matrix.

Current planning prices are dated and shown in the menu and machine-readable
reports. They are only used through their displayed validity date; recheck the
official [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing)
before any later paid test. Each text run requires you to type `RUN`. There are
no automatic retries. If a provider attempt is interrupted, its billing may be
uncertain; do not start a replacement automatically. A failed pipeline is
recorded and the menu asks separately whether to continue the independent
other pipeline. Saved responses can be reopened or revalidated offline without
regenerating them.

## Review without spoilers

The comparison produces a spoiler-free owner summary, independent blind review
materials, a scorecard, measurements and `OWNER-COMPARISON-REPORT.md`. Begin in
the run's `BLIND` folder. Give a reviewer
`PLAYER-AVAILABLE-PUZZLE-EVIDENCE.json` and the scorecard, not the `SPOILERS`
folder. It includes only stage-by-stage player evidence, telephone conventions
and intended difficulty. Listening evidence describes the scheduled sequence,
not confirmed human audibility. Ask the independent reviewer to derive an
answer and proof before opening the separately labelled hints or solutions.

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
scene. The tool displays the maximum TTS request count and the current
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
subjective judgements. The tool records request and duration metadata and
available token usage, but does not claim subjective audio quality without
owner listening. `AUDIO-COMPARISON-REPORT.md` supplies blind-label rows and
listening-note fields. It is not a final pipeline recommendation.

Successful recordings are reused when reopened. Incomplete attempts and their
journals are preserved and are not automatically retried. A new attempt needs
another separately approved request budget. Optional speech-to-text, dialogue
generation and audio mixing do not originate a call or webhook.

## Audio preparation and transfer

- **Free preparation:** choose **Prepare a curated free/procedural or Commons
  audio collection**. Procedural assets are local. Commons acquisition requires
  internet access and verifies source, licence, attribution and audio format.
  The manifest may include unresolved or rights-review-only items; those are
  not represented as obtained recordings.
- **Optional Lyria music:** choose **Prepare selected optional Lyria music
  clips** only if wanted. The menu displays the checked model/rate, missing
  clips and an estimate before a separate `RUN MUSIC` approval. As of the
  displayed pricing check, the estimate is US$0.04 per 30-second clip before
  tax. Eligibility is account-specific and the preview requires an eligible
  paid project; do not assume an existing balance can be used. This prepares
  generic local music clips only, never a Christmas Eve adventure. Existing
  successful recordings are retained.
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
