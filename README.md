# BooMyers Manor Mystery Phone

This repository contains a Home Assistant OS add-on and Asterisk/automation configuration for the Steepletone STP1960 telephone connected through a Linksys PAP2 adapter.

The original Gemini setup guide is preserved as `ORIGINAL_GEMINI_SETUP_GUIDE.docx`. Its code examples are reference material only; use the corrected files and installation steps in [`INSTALLATION.md`](INSTALLATION.md).

## What is included

- `mystery_phone/`: locally built Home Assistant add-on with the original game engine, serialized background processing, audio generation and bundled prerecorded messages.
- `extensions.conf`: Asterisk dial and ring-back contexts. Merge these into the Asterisk add-on's custom dialplan; do not replace unrelated configuration.
- `mystery_phone_automation.yaml` and `ring_mystery_phone.yaml`: return-call automation and script.
- `configuration_snippet.yaml` and the `christmas_*.yaml` files: optional Home Assistant request commands, private status sensor, disabled Christmas Eve schedule, rehearsal and retry/cancel scripts.
- `tests/`: standard-library unit tests for puzzle validation, variable-length cases, game state, audio playback and add-on startup.

The phone can dial `0001` for the first physical test without an internet connection or Gemini key. After that works, add a Gemini API key to the add-on options and start a theme with its existing theme/difficulty code. The game retains its themes, characters, Easter eggs, lives, hints and endings; household-specific details are optional and private.

New cases contain 5–10 stages, with stage length weighted by difficulty and saved when the case is created. The engine validates the case structure and asks Gemini for a separate editorial review of each puzzle before play; review checks answer derivation, uniqueness, spoken-only clues, consistency and difficulty. This is a fallible AI review, not a proof of correctness. Generation is bounded to two attempts and reports failure rather than serving a case that did not pass. An existing active or paused case is only replaced after the new case passes validation. This adds a Gemini review request per generation attempt and can consume additional quota on the existing API plan. The separate `case_history.json` archive keeps recent non-solution case metadata while `case_state.json` remains the active save; unfinished cases omit their antagonist from the archive, and history errors are logged without blocking game-state saves. Existing five-stage saves remain playable.

The change preserves the current add-on startup configuration, including `init: false`. Automated tests do not establish compatibility with a particular Home Assistant OS/Supervisor installation or telephone hardware; validate there before upgrading.

The Christmas Eve exception prepares a fresh Save Santa case at difficulty 1 with exactly five stages, validates the puzzle review, and writes the opening, five stage recordings, hints, recaps and endings as persistent 8 kHz mono WAV files before the call window. Preparation is queued without ringing, is cached when already valid, and is limited to three attempts. The opening must be valid in `/media/asterisk/mystery_phone` before the scheduled request can be accepted. A private Home Assistant REST sensor reports readiness and call state without exposing the case or answers.

The Christmas date and retry workflows are disabled by default. The scheduled call is accepted only during the 20:00–20:59 UK-local window on 24 December 2026; retries stop on an authenticated Asterisk answer acknowledgement, manual cancellation, six attempts, or 21:00. Each attempt rings for 75 seconds, then waits 85 seconds before a five-minute retry interval. TECH7Fox's `asterisk.send_action` does not report whether an Originate was answered, and its current sensors do not provide a reliable per-call completion result. The Christmas-only dialplan callback therefore positively acknowledges the handset answer before playing audio; unanswered/failure is treated as no acknowledgement after Asterisk's 75-second ring timeout, followed by a longer wait to prevent overlap. A failed acknowledgement withholds the opening.

The add-on version is `0.1.3`. See [`INSTALLATION.md`](INSTALLATION.md) for installing and rehearsing these changes on the target Home Assistant versions. They have not been tested against the owner's running Supervisor, Gemini project, Asterisk service, or physical telephone.

Speech uses the documented Gemini 3.8 Flash TTS models. The Gemini API documentation supports one-request multi-speaker speech for up to two speakers with prebuilt voices; larger stage casts are synthesized one turn at a time and assembled before the existing 8 kHz mono WAV conversion. If multi-speaker synthesis fails, turns are synthesized separately; if that also fails, the dialogue falls back to one voice before the add-on's offline message. Stage dialogue PCM is cached separately from the Operator's action-specific line in `/data`, so resuming reuses character dialogue without replaying an outdated introduction. Dialling `0202` continues to copy the latest complete recording. See the [Gemini speech-generation documentation](https://ai.google.dev/gemini-api/docs/generate-content/speech-generation). Model availability, account quota and current pricing still depend on the owner's Gemini project.

## Optional private personalisation

The add-on can read an optional `private_profile.json` from its persistent `/data` directory. Use the fictional template in [`mystery_phone/private_profile.example.json`](mystery_phone/private_profile.example.json) as a schema guide; create the real file directly in the add-on's persistent data directory, never in the repository. The template contains only invented placeholder details.

The profile is validated and bounded before use. If it is missing or malformed, the game continues with generic fictional defaults. Only story-relevant fields are sent in a Gemini prompt; profile contents are not logged or returned by the HTTP API. Do not put addresses, neighbours' identities, credentials, or sensitive personal histories in the profile. It is not populated from external sources.

Existing saved cases remain playable without conversion. New cases use speaker-tagged dialogue and store their selected voice assignments in the private case save. Stage cache keys include the case, stage, dialogue, voice profiles, and (for the Operator) the exact current line.

## Important

- Home Assistant shell commands are not used to run the game. The add-on queues requests so Gemini calls do not block an automation or lose progress to a short execution timeout.
- The add-on and TECH7Fox Asterisk add-on both use Home Assistant's shared `/media/asterisk` directory. Audio is written as mono 8 kHz, 16-bit PCM WAV, which Asterisk can play.
- The local HTTP endpoint is protected by a random bearer token. Set the same token in the add-on options and Asterisk dialplan; never commit your actual token or Gemini key.
- No changes are deployed to a Home Assistant installation by this repository.

See [`INSTALLATION.md`](INSTALLATION.md) for a plain-English setup and first-test checklist.
