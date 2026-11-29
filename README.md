# BooMyers Manor Mystery Phone

This repository contains a Home Assistant OS add-on and Asterisk/automation configuration for the Steepletone STP1960 telephone connected through a Linksys PAP2 adapter.

The original Gemini setup guide is preserved as `ORIGINAL_GEMINI_SETUP_GUIDE.docx`. Its code examples are reference material only; use the corrected files and installation steps in [`INSTALLATION.md`](INSTALLATION.md).

## What is included

- `mystery_phone/`: locally built Home Assistant add-on with the original game engine, serialized background processing, audio generation and bundled prerecorded messages.
- `extensions.conf`: Asterisk dial and ring-back contexts. Merge these into the Asterisk add-on's custom dialplan; do not replace unrelated configuration.
- `mystery_phone_automation.yaml` and `ring_mystery_phone.yaml`: return-call automation and script.
- `configuration_snippet.yaml` and the `christmas_*.yaml` files: optional Home Assistant request commands, private status sensor, disabled Christmas Eve schedule, rehearsal and retry/cancel scripts.
- `tests/`: standard-library unit tests for puzzle validation, variable-length cases, game state, audio playback and add-on startup.
- `production_live_test.py`: optional, owner-confirmed live validation of the production story generator; it is separate from Home Assistant and never calls TTS.

The phone can dial `0001` for the first physical test without an internet connection or Gemini key. After that works, add a Gemini API key to the add-on options and start a theme with its existing theme/difficulty code. The game retains its themes, characters, Easter eggs, lives, hints and endings; household-specific details are optional and private.

New cases contain 5–10 stages, with stage length weighted by difficulty and saved when the case is created. The engine validates the case structure and asks Gemini for a separate editorial review of each puzzle before play; review checks answer derivation, uniqueness, spoken-only clues, consistency and difficulty. This is a fallible AI review, not a proof of correctness. Generation is bounded to two attempts and reports failure rather than serving a case that did not pass. An existing active or paused case is only replaced after the new case passes validation. This adds a Gemini review request per generation attempt and can consume additional quota on the existing API plan. The separate `case_history.json` archive keeps recent non-solution case metadata while `case_state.json` remains the active save; unfinished cases omit their antagonist from the archive, and history errors are logged without blocking game-state saves. Existing five-stage saves remain playable.

The change preserves the current add-on startup configuration, including `init: false`. Automated tests do not establish compatibility with a particular Home Assistant OS/Supervisor installation or telephone hardware; validate there before upgrading.

The Christmas Eve exception prepares a fresh Save Santa case at difficulty 1 with exactly five stages, validates the puzzle review, and writes all 38 required recordings as persistent 8 kHz mono WAV files before the call window: the opening and stage prompts, hints, recaps, four reusable wrong-answer responses, success/failure endings, and short pause/directory/Easter-egg responses. Once preparation succeeds, correct answers, wrong answers, hints, recap, replay, pause, resume, menu, and endings all use those local recordings; no gameplay interaction contacts Gemini. The Christmas case becomes the ordinary active save in `case_state.json`, so progress and pause/resume survive add-on or Home Assistant restarts with the same answers and prepared audio. Preparation is queued without ringing, is cached when already valid, and is limited to three generation attempts. The owner can run it manually days before Christmas; the 19:40 schedule reuses a valid prepared case and only generates if none is valid. The call request is rejected unless all prepared audio is still valid. A private Home Assistant REST sensor reports readiness and call state without exposing the case or answers.

The Christmas date and retry workflows are disabled by default. The automation YAML keeps `initial_state: false` for first installation; after approval, remove those two overrides, reload, verify both remain off, then explicitly arm or disarm them in Home Assistant. With the override omitted, Core restores the owner's last state across restarts and automation reloads. The scheduled call is accepted only during the 20:00–20:59 UK-local window on 24 December 2026 and only once; each individual Originate also needs an authenticated, single-use server claim for its current job, so manually starting the ring script, a duplicate callback, or a concurrent rehearsal cannot create an overlapping call. Retries stop on an authenticated Asterisk answer acknowledgement, manual cancellation, six attempts, or 21:00. Each attempt rings for 75 seconds, then waits 85 seconds before a five-minute retry interval and confirms Home Assistant has observed the ready state before starting another call. TECH7Fox's `asterisk.send_action` does not report whether an Originate was answered, and its current sensors do not provide a reliable per-call completion result. The Christmas-only dialplan callback therefore positively acknowledges the handset answer before playing audio; unanswered/failure is treated as no acknowledgement after Asterisk's 75-second ring timeout, followed by a longer wait to prevent overlap. A failed acknowledgement withholds the opening. A restart during an attempt stops automatic retries rather than risking a duplicate call; an add-on restart marks interrupted work failed, while the persistent one-time latch blocks another scheduled call.

The add-on version is `0.1.4`. Production case generation and puzzle review use `gemini-3.5-flash-lite` with the documented `thinkingLevel: "high"` setting. The offline suite uses mocked Gemini and TTS responses; from the repository root, run `py -3 -m unittest discover -s tests -v` on Windows. The optional `py -3 production_live_test.py` command requests explicit `RUN` confirmation before making at most two Gemini text requests. Each run saves its spoiler-free report, private generated response and isolated game save in a timestamped folder under `Desktop\BooMyers-Test-Results`; reports include sanitized validation failure categories but never case text or API keys. A saved response can be rechecked against the production validator with `py -3 production_live_test.py --validate-response "<path-to-model-response-01.txt>"` without making API requests. The live test does not validate TTS, Home Assistant, Asterisk, or telephone hardware. See [`INSTALLATION.md`](INSTALLATION.md) for the Monday/Tuesday rehearsal sequence and installation checks. These changes have not been tested against the owner's running Supervisor, Gemini project, Asterisk service, or physical telephone.

Ordinary production investigation dialogue has a hard limit of 50–200 spoken words per scene; the generation prompt recommends 70–130 and permits naturally shorter or longer scenes without padding. Count only whitespace-separated words in each stage's `dialogue_turns[*].text`; speaker labels, transitions, hints and recaps are excluded. The Christmas preparation exception remains separately limited to 50–80 spoken words.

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

For a separate Windows-only Gemini model and character-voice diagnostic, see
[`windows_gemini_diagnostic/README.md`](windows_gemini_diagnostic/README.md).
Its modular-generation foundation and future telephone-readiness design are
documented in
[`windows_gemini_diagnostic/MODULAR_GENERATION_FOUNDATION.md`](windows_gemini_diagnostic/MODULAR_GENERATION_FOUNDATION.md).
The utility is independent of the installed Home Assistant system.
