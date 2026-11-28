# BooMyers Manor Mystery Phone

This repository contains a Home Assistant OS add-on and Asterisk/automation configuration for the Steepletone STP1960 telephone connected through a Linksys PAP2 adapter.

The original Gemini setup guide is preserved as `ORIGINAL_GEMINI_SETUP_GUIDE.docx`. Its code examples are reference material only; use the corrected files and installation steps in [`INSTALLATION.md`](INSTALLATION.md).

## What is included

- `mystery_phone/`: locally built Home Assistant add-on with the original game engine, serialized background processing, audio generation and bundled prerecorded messages.
- `extensions.conf`: Asterisk dial and ring-back contexts. Merge these into the Asterisk add-on's custom dialplan; do not replace unrelated configuration.
- `mystery_phone_automation.yaml` and `ring_mystery_phone.yaml`: return-call automation and script.
- `configuration_snippet.yaml` and `christmas_eve_2026.yaml`: optional Home Assistant request command and Christmas Eve trigger.
- `tests/`: standard-library unit tests for reserved answers, state persistence and offline demo playback.

The phone can dial `0001` for the first physical test without an internet connection or Gemini key. After that works, add a Gemini API key to the add-on options and start a theme with its existing theme/difficulty code. The game retains its themes, characters, Easter eggs, lives, hints, endings and personal details.

## Important

- Home Assistant shell commands are not used to run the game. The add-on queues requests so Gemini calls do not block an automation or lose progress to a short execution timeout.
- The add-on and TECH7Fox Asterisk add-on both use Home Assistant's shared `/media/asterisk` directory. Audio is written as mono 8 kHz, 16-bit PCM WAV, which Asterisk can play.
- The local HTTP endpoint is protected by a random bearer token. Set the same token in the add-on options and Asterisk dialplan; never commit your actual token or Gemini key.
- No changes are deployed to a Home Assistant installation by this repository.

See [`INSTALLATION.md`](INSTALLATION.md) for a plain-English setup and first-test checklist.
