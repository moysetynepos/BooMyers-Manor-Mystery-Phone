# Assignment 24 — Windows owner acceptance and read-only preflight

This is a local, offline acceptance workflow. It does not install or update
Home Assistant, change owner configuration, contact Gemini, make a telephone
call, or require an API key. Do not treat these instructions as authorization
to deploy the Assignment 24 branch.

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
acceptance was performed for Assignment 24.
