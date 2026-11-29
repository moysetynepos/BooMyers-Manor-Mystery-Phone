# BooMyers Manor Gemini diagnostic for Windows

This is a temporary, standalone diagnostic utility. It does not import the game
engine, access Home Assistant or Asterisk files, or change the installed system.
It uses only Python's standard library; Docker, FFmpeg and administrator access
are not required.

## Run it

1. Download or copy only this `windows_gemini_diagnostic` folder to a Windows
   computer. You may put it on the Desktop.
2. Install Python 3 if it is not already installed:
   <https://www.python.org/downloads/windows/>. In the installer, select **Add
   python.exe to PATH**. A per-user installation is sufficient.
3. Double-click `Run-BooMyers-Diagnostic.bat`.
4. Paste the existing **BooMyers Mysteries** Gemini API key when prompted. The
   entry is hidden. The utility does not save it, print it, or put it in a URL
   or command-line argument. Do not send the key to anyone.
5. Confirm each requested test by typing `y`; press Enter to skip it. The story
   check is one small fictional JSON request. Each voice test is separately
   confirmed. TTS requests are spaced at least 22 seconds apart to respect the
   displayed 3 RPM limit. There are no automatic retries or older-model
   fallbacks. Authentication, billing, quota, and model-availability errors
   stop further tests.
6. Listen to the WAV files using Windows Media Player or another audio player.
   When finished, delete the copied folder to remove the utility and its local
   output. This does not affect the repository or Home Assistant.

To make one additional, owner-confirmed story-only check after the first
diagnostic, open Command Prompt in this folder and run
`py -3 diagnostic.py --story-only` (or `python diagnostic.py --story-only`).
Enter the existing key at the hidden prompt and confirm the single story
request. This mode skips every voice test, never retries, and makes no request
if you decline confirmation. Its single request uses a 120-second timeout and
Gemini's documented low thinking level for a simple response. The same test
report is updated locally.

To compare Gemini 3.1 Flash Lite separately, open Command Prompt in this folder
and run `py -3 diagnostic.py --flash-lite-story-only` (or
`python diagnostic.py --flash-lite-story-only`). This separate mode uses the
documented `gemini-3.1-flash-lite` model with the same small fictional JSON
prompt and low thinking level, a 60-second timeout, and exactly one
owner-confirmed request. It makes no TTS calls or retries and does nothing if
confirmation is declined. The existing diagnostic and `--story-only` mode
remain on Gemini 3.8 Flash. The request uses Google's documented
[Gemini 3.1 Flash-Lite model identifier and JSON output configuration](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite)
and [thinking configuration](https://ai.google.dev/gemini-api/docs/generate-content/thinking).

The script asks for Python 3. No extra packages are installed. If the launcher
reports that Python is missing, install it as above and run the launcher again.

## What it tests

- One small JSON response from `gemini-3.8-flash`, with JSON MIME output and
  low thinking level. The story-only mode uses a 120-second timeout; the
  default full diagnostic retains its 60-second timeout.
- The separately selected Gemini 3.1 Flash Lite comparison uses the same JSON
  request shape and low thinking level, with a 60-second timeout.
- An original Operator sample using the engine's Kore voice and exact Operator
  style profile.
- Samples using the engine's existing Algenib (Brackenreid) and Leda (Ogden)
  profiles, when each is confirmed.
- One explicit two-speaker TTS request using the engine's `multiSpeakerVoiceConfig`
  and per-turn `speechMetadata` structure. A failed multi-speaker request is
  reported as a failure; the utility never claims a single-speaker fallback
  succeeded.

At most five API requests are made in the default full sequence: one story
request and four TTS requests. Skipping tests reduces that count. Every report
records the model per test and the total requests attempted. The displayed AI
Studio limits do not guarantee that a model is available to this API key.
Story-only mode is limited to one story request and makes no TTS requests.

## Recordings and report

Files are written only under `diagnostic_output` inside this folder. Each
successful speech test saves:

- An original recording as 24 kHz, mono, 16-bit PCM WAV.
- A telephone-format comparison as 8 kHz, mono, 16-bit PCM WAV. Conversion
  uses the production engine's same FFmpeg filtering, compression, volume and
  8 kHz conversion when FFmpeg is available. Without FFmpeg, it uses the
  engine's standard-library 3:1 average-downsample fallback. FFmpeg and other
  Python packages are not required to run the Windows utility.

`diagnostic_output/test_report.json` records local test date/time, model,
success/failure, HTTP response status, sanitised error category, request/audio
durations, actual audio format, request count, and telephone conversion result.
It contains no key, prompts, generated story text, full request/response bodies,
or HTTP error details. Network timeouts, connection failures, general HTTP
errors, quota exhaustion, rate limits, authentication errors, unavailable
models, and invalid responses receive distinct sanitized categories. The report
is safe to share for review.

## Automated tests and limits

The repository's unit tests mock Gemini responses. They check hidden/API-key
handling, URL/header placement, sequential request pacing and counting, error
classification and quota stopping, audio-format validation and telephone WAV
conversion, plus isolation from Home Assistant paths. Tests and compilation do
not make real Gemini requests.

Actual account authentication, current model availability, rate/quota behavior,
the produced character performances, multi-speaker turn order, and listening
quality remain unverified until the owner runs the tool. No billing is enabled
or changed by this utility.
