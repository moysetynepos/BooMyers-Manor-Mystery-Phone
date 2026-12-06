# Assignments 24–25 — Windows acceptance and read-only preflight

These are local, offline acceptance workflows. They do not install or update
Home Assistant, change owner configuration, contact a provider, make a
telephone call, or require an API key. This document does not authorize
deployment or actual Home Assistant/Android acceptance.
Do not treat these instructions as authorization to activate Christmas content
or delivery schedules.

The current architecture and future phases are authoritative in
[`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md).

## Run the prepared-adventure rehearsal

On Windows 11:

1. Use a local checkout of the Assignment 24 branch. Keep it outside any
   synchronized or protected data folder if Windows file scanning could hold
   temporary files open.
2. Confirm Python is available through the Windows `py` launcher. The project
   targets Python 3.15.2 on Windows; the workflow itself uses only the
   standard library.
3. Double-click `Run-Assignment24-PreparedAcceptance.bat`.
4. Read the final `PASSED` or `FAILED` result and the printed report location.
   The report is saved under
   `Desktop\BooMyers-Test-Results\Assignment24-Prepared-<timestamp>`.

The workflow builds a small deterministic adventure, imports it with the same
package store used by ordinary play, checks readiness, rejects an intentionally
incomplete package, and plays through the shared engine. It covers opening,
narrative-only material, puzzle prompts, wrong answers and remaining lives,
progressive hints, replay, recap, pause/resume, success, failure, give-up, and
Random Surprise. Provider functions are replaced with immediate failures and
the Gemini key is empty; any attempted call fails the rehearsal. It produces
one spoiler-conscious, actionable support report.

No paid request or live call is made. The fixture's tiny generated WAV tones
are deterministic test signals, not character performances or approved
production audio. A passing run demonstrates package and local gameplay
behavior, not human listening or creative quality.

If the report says `FAILED`, keep the report and the checkout unchanged. Do not
add an API key or retry generation. The report identifies the failed stage,
expected and actual condition, whether prior content was preserved, and a
safe next action. For a fixture/import/playback failure, contact the project
maintainer with that report.

The owner successfully ran this Assignment 24 workflow on 6 December 2026:
two valid adventures were imported and published, one invalid package was
rejected while preserving valid content, prepared gameplay branches passed,
and provider requests were zero. This confirms Assignment 24's Windows
prepared-adventure foundation only.

## Run the Assignment 25 mobile-service acceptance

On Windows 11:

1. Use a local checkout of the Assignment 25 source.
2. Confirm Python is available through the Windows `py` launcher.
3. Double-click `Run-Assignment25-MobileAcceptance.bat`.
4. Read the final `PASSED` or `FAILED` result and open the printed report under
   `Desktop\BooMyers-Test-Results\Assignment25-Mobile-<timestamp>`.

This provider-free workflow imports two valid and one deliberately invalid
synthetic package, verifies rejection preserves the valid revisions, checks
spoiler-safe library metadata and locally validated audio, and exercises
start, hint, replay, pause/resume, wrong answers, successful completion,
Random Surprise, and deliberate abandonment through the shared transactional
engine. It replaces provider and external HTTP boundaries with immediate
failures; a provider call fails the acceptance. The report excludes fixture
answers, story text, credentials, private profile data, and protected
special-event content. Synthetic fixture answers are in the separate
[`ASSIGNMENT25_FIXTURE_ANSWER_SHEET.md`](ASSIGNMENT25_FIXTURE_ANSWER_SHEET.md).

This script does not launch a Home Assistant instance or exercise Supervisor
ingress, Android Companion App playback, Windows browser layout, or a physical
telephone. Those checks require separately authorized owner acceptance. The
local Playwright preview used during development is simulated ingress, not
proof of actual Home Assistant or Android behavior. No owner deployment,
configuration change, live call, notification, or paid request was made.

## Open the Assignment 25 browser preview on Windows

The interactive preview is separate from the automated acceptance runner.
On Windows 11:

1. Use a local checkout of the Assignment 25 source and confirm Python is
   available through the `py` launcher. No FFmpeg installation or API key is
   needed for this prepared fixture.
2. Double-click `Run-Assignment25-MobilePreview.bat`. It starts the temporary
   web application bound only to `127.0.0.1` and opens the printed local URL.
   If the browser does not open automatically, copy that URL from the console.
3. In BooMyers, open **The Archives → The Production Office**, download the
   deterministic test fixture, choose the downloaded ZIP, and select **Import
   Prepared Adventures**. The browser's normal file picker is used.
4. Open **Adventure Library**, choose the named fixture, and select **Play on
   Mobile**. Use **Enter Answer** to test the telephone keypad. The fixture
   answers and expected outcomes are in the separate
   [`ASSIGNMENT25_FIXTURE_ANSWER_SHEET.md`](ASSIGNMENT25_FIXTURE_ANSWER_SHEET.md).
5. Before starting a game, **The Telephone → Open Direct Dial Keypad** can
   exercise the local-only test dial. The server validates allowed codes and
   the shared engine handles them; this does not place a telephone call.
6. Visit the dashboard areas and custom dialogs, then use **Export Support
   Report** in the Control Room. Reports and downloads are kept in the normal
   browser download location.
7. Close the browser. Return to the preview console and press **Ctrl+C**. Wait
   for the clean stop message before closing the console.

The preview creates a new temporary data directory for each run and deletes it
when the process closes normally. It has no connection to the owner's Home
Assistant data, audio library, Asterisk service, or phone. It removes provider
API-key environment variables and blocks Python external HTTP requests; it
does not make paid requests, import external audio, send notifications, or
originate calls. This local simulator does not replace authenticated
Supervisor ingress, Windows owner acceptance, or Android Companion App
acceptance.

## Read-only owner installation preflight

These are facts to inspect only if a later deployment or device-acceptance
task requires them. Do not alter settings or expose credentials during
preflight.

- Home Assistant OS/Core and installed add-on versions; whether add-on `/data`
  persists across restart and is included in the owner's backup/restore.
- Whether the existing `/media/asterisk` mount is accessible with the required
  read/write permissions and where current telephone audio is stored.
- Whether Asterisk and the existing authenticated delivery/callback path are
  present and healthy. Do not originate a call to check.
- On the target Windows machine, Python and FFmpeg versions, filesystem and
  free space; whether different short/long path names can identify the same
  file; and whether security software keeps temporary files open.
- Z: drive, Jellyfin, Android, PAP2, and handset details only if a later
  assignment specifically requires them.

The repository does not establish that any such owner installation is
available or configured. No deployment, Home Assistant configuration change,
Z: drive or Jellyfin check, Android playback, PAP2 test, or physical telephone
acceptance was performed by Assignment 25 repository work.
