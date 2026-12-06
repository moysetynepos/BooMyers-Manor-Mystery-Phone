# Historical Assignment 15: Home Assistant deployment readiness

> **Historical only.** This document describes the Assignment 15 source and
> owner-provided environment snapshot; its add-on versions, destination routing,
> and Wednesday rehearsal steps are not current. Do not use it to install or
> test Assignment 25B. The current read-only preflight and owner-only staged
> acceptance instructions are in [`INSTALLATION.md`](INSTALLATION.md). No
> Assignment 25B installation or hardware readiness has been verified.

This checklist is based on the repository's `main` branch at `7df176e` and the
checked-in BooMyers add-on version `0.1.6`. It is not evidence that the owner's
Home Assistant OS, Asterisk add-on, PAP2, or live configuration matches these
files. No live system, credential, Gemini/TTS request, dial endpoint, or
Christmas action was accessed or triggered for this audit.

Target environment supplied by the owner: Home Assistant Core `2026.11.3`,
Supervisor `2026.11.0`, OS `18.4`, Frontend `20261028.8`; currently installed
BooMyers add-on `0.1.2`. The physical rehearsal is Wednesday, 2 December 2026.

## Repository audit

| Area | Confirmed in this checkout | Must be checked on the owner's installation |
| --- | --- | --- |
| Add-on startup and options | `mystery_phone/config.yaml` declares slug `boomyers_mystery_phone`, version `0.1.6`, `amd64` and `aarch64`, `init: false`, service startup, automatic boot, read/write media mapping, and TCP port `8765`. The s6 longrun starts `/app/server.py`; the image is Home Assistant's Python 3.14 Alpine base and installs FFmpeg. Startup checks that `request_token` and `webhook_id` are each 32-128 alphanumeric characters; setup calls for different values, but the code does not enforce that they differ. The Home Assistant URL must be a valid HTTP(S) URL. The Gemini key is only needed for generated content; dial code `0001` uses the bundled demonstration. | Confirm the existing add-on's actual slug, version, options, start state, and that Supervisor can build/start `0.1.6` on the reported OS. The repository does not contain a `0.1.2` manifest or the live options, so exact old-to-new Supervisor schema comparison is unavailable. |
| Upgrade and data | The server uses `/data` for the active save, case history, Christmas state and speech cache. It uses `/media/asterisk/mystery_phone` for call WAVs and prepared audio. Updating the same add-on in place is the intended path; there is no repository migration script or instruction to uninstall/reset. | Verify a backup contains add-on data and configuration before updating. Do not uninstall or reinstall to update. |
| Configuration migration | The `0.1.6` manifest declares `gemini_request_timeout_seconds` (default `120`, allowed `30-300`). The server reads it optionally and falls back to its built-in default if the option is absent. No migration script is present in this checkout. | Confirm the existing key, request token, webhook ID and Home Assistant URL remain unchanged after update. If Supervisor reports an option/schema error, stop and investigate rather than removing or recreating the add-on. |
| Asterisk/SIP | `extensions.conf` expects the Asterisk add-on to reach `127.0.0.1:8765`, sets the same request token, accepts four-digit dial codes in `mystery-dial`, then plays the prepared `/media/asterisk/mystery_phone/<12-digit-job-id>` WAV in `mystery-ring`. `ring_mystery_phone.yaml` originates `PJSIP/8000` through context `mystery-ring`. The return call requires the separate TECH7Fox Asterisk integration and its `asterisk.send_action` service. | Confirm the live Asterisk add-on networking and dialplan, PAP2 endpoint/context and extension, integration connection, service availability, and that the live files have the intended values. The repository cannot prove registration, AMI connectivity, call setup, or handset playback. |
| Webhook/callback | A completed job posts to the configured Home Assistant webhook URL with a 12-digit job ID. The sample automation is a local-only POST webhook and dispatches to the ring script. Requests to add-on POST endpoints require the bearer request token; `GET /health` is intentionally read-only and unauthenticated. | Confirm the actual automation exists, is enabled, uses the matching private webhook ID and has the expected local-only trigger. Do not disclose either secret in screenshots or support messages. |
| Audio and media | The add-on maps `/media` read/write, creates its mystery-phone subdirectory at startup, and validates final audio as non-empty mono, 8 kHz, 16-bit PCM WAV. The image installs FFmpeg and the engine has a Python resampling fallback. Stage PCM cache files live under `/data`; replay copies the last completed recording without a TTS request. Expired numeric job WAVs are cleaned after 24 hours. | The repository sets no explicit `chmod`/`chown`. Confirm the add-on can write and Asterisk can read the shared directory; confirm actual playback only during the attended Wednesday test. |
| State and failures | `case_state.json` and `case_history.json` are under `/data` and JSON saves use a temporary file plus atomic replace. Pause (`0404`) and resume (`0505`) save state. Starting a new theme replaces the current playable save only after the new case passes validation; history is not a restorable full game save. A generation/audio failure attempts the prerecorded unavailable message; no ready callback is sent if that fallback is also invalid. The webhook sender tries three times, then logs failure. Startup rejects invalid token/webhook/URL options; bad requests/authentication and a full queue return errors. | Ensure no call or generation is in progress before an add-on update, which restarts the service. An interrupted normal queued request is not a durable queue item. Keep the backup until the Wednesday rehearsal and state check are complete. |
| Christmas safeguards | The two checked-in 24 December automations have `initial_state: false`. The server also gates the scheduled call by date, hour, ready state and a persistent one-time latch; the retry script is bounded. An add-on restart during Christmas preparation or an in-progress attempt can mark that work failed. | Repository defaults do not prove the owner's live automations are Off. Confirm both in the HA UI and do not install or run Christmas scripts, preparation, rehearsal, or schedule actions as part of this assignment. |
| HA OS compatibility | The manifest declares `amd64` and `aarch64` and uses the Home Assistant base image and s6 service layout. | These declarations do not establish that the exact Core/Supervisor/OS combination can build and run the add-on. The owner's installation is the final compatibility check. |

## Before updating the installed add-on

1. In **Settings → System → About**, record the four target versions above.
   In **Settings → Apps → BooMyers Mystery Phone**, verify the installed
   version is `0.1.2` and note the add-on slug. Take private screenshots of
   the version and options page if useful, but redact the Gemini key, request
   token, webhook ID, and any private profile information.
2. Confirm no phone call, generation, or other BooMyers work is in progress.
   Confirm the Christmas Eve preparation and call automations are **Off**.
   If a Christmas status sensor is already installed, inspect it without
   running any script or service; do not add configuration just for this check.
3. Create and download a full Home Assistant backup before updating. Ensure
   the backup includes Home Assistant configuration and the BooMyers and
   Asterisk add-on data/options. Check whether this HA release includes the
   shared media folder; if not, make a separate secure copy of
   `/media/asterisk/`. Keep the backup private and encrypted because it
   contains credentials.
4. Preserve, at minimum, the entire BooMyers add-on data directory
   (`/addon_configs/boomyers_mystery_phone/` for the slug in this checkout),
   the shared Asterisk media directory, the Asterisk custom configuration,
   and Home Assistant configuration/secrets. These contain the active
   `case_state.json`, history, audio cache, optional private profile, prepared
   Christmas state/audio, add-on options and matching dialplan settings.
   Verify the actual paths and backup contents using the owner's file/backup
   tools; do not expose their contents in the PR. Do not clear files, reset
   state, or rotate credentials.
5. After the reviewed change is merged, refresh the existing repository in
   Home Assistant and choose **Update** for the already installed add-on.
   Update in place to `0.1.6`; do not uninstall, reinstall, or install a draft
   branch. Preserve all existing option values. The timeout option may appear
   with its default of `120`; the server also supports it being absent.
6. Start the add-on if it did not start automatically. Watch its log until it
   reports that it is listening on port `8765`. If it fails startup, retain
   the backup and logs and stop here; do not reset options or run a dial test.

## Safe post-update verification (read-only)

Do these checks before Wednesday. None should queue work or ring the telephone.

1. **Add-on and health endpoint.** Confirm the add-on is Running and its log
   reports port `8765`. From a Windows computer on the trusted Home Assistant
   LAN, run:

   ```powershell
   (Invoke-RestMethod -Uri "http://<HA-LAN-IP>:8765/health" -Method Get).status
   ```

   Expected output: `ok`. This only proves the HTTP process responds; it does
   not prove Gemini, Asterisk, the webhook, or audio playback is ready. Do not
   send a POST request or visit `/dial`.
2. **Asterisk availability.** In **Settings → Apps**, confirm the Asterisk
   add-on is Running and inspect its existing logs. In
   **Settings → Devices & Services**, confirm the Asterisk integration is
   loaded/connected. In **Developer Tools → Actions**, search for
   `asterisk.send_action` and confirm it is available; do not select
   **Perform action**. If the Asterisk add-on offers its own console, these
   are read-only checks:

   ```text
   asterisk -rx "core show uptime"
   asterisk -rx "pjsip show endpoint 8000"
   asterisk -rx "pjsip show contacts"
   ```

   Do not run `Originate`, `channel originate`, or any call action.
3. **Shared audio directory.** Using the owner's HA file browser or a shell
   that can actually see the shared media mount, confirm
   `/media/asterisk/mystery_phone` exists and is accessible. Confirm the
   Asterisk add-on is configured to use the same `/media/asterisk` share.
   An absent file is not a reason to run `/dial`; the attended demo verifies
   read/write and playback on Wednesday.
4. **Webhook automation and scripts.** In **Settings → Automations & Scenes**,
   find **Mystery Phone - Ring When Audio Is Ready**. Inspect that it is
   enabled, its webhook trigger is POST and local-only, and its private
   webhook ID matches the add-on option. Compare the ID privately; do not
   paste it into a command, screenshot, issue, or PR. Inspect (do not run)
   **Ring Mystery Phone** and verify its `asterisk.send_action` uses
   `PJSIP/8000` and `mystery-ring`.
5. **Christmas remains disabled.** In the same automation list, verify
   **Mystery Phone - Prepare Christmas Eve 2026** and
   **Mystery Phone - Christmas Eve Surprise Call 2026** both show **Off**.
   This live UI check is authoritative; `initial_state: false` in the
   repository alone does not establish their current HA state.

Do not invoke `/dial`, `asterisk.send_action`, any script, any Christmas
service, or a live story/audio generation during these software-only checks.

## Wednesday, 2 December: minimal attended telephone rehearsal

Keep both Christmas automations Off throughout. Have the owner present and
stop after the first unexpected result; do not repeat call attempts to
troubleshoot.

1. Recheck the PAP2 is registered as PJSIP extension `8000` and its endpoint
   uses `mystery-dial`. Use the Asterisk UI/logs or the read-only PJSIP checks
   above. Confirm the add-on, Asterisk integration and health endpoint are up.
2. Pick up the handset, dial `0001` once, and hang up. This is the one
   deliberate physical call test: the bundled prerecorded demo needs no
   Gemini key or internet. Do not make this request through a shell or API.
3. In Home Assistant automation traces, confirm the ready-webhook automation
   ran. Watch the add-on and Asterisk logs, wait for the return call, answer
   it, and confirm the demo recording plays. If it does not, stop and inspect
   logs, token matching, webhook, and shared-media access; do not repeatedly
   dial.
4. Before generating a mystery, check whether a live active or paused case
   must remain playable. The engine has one active save slot:
   `/data/case_state.json`; starting a new theme replaces that playable save
   after generation succeeds. The case-history file is not a complete
   restorable game. If an existing case must be preserved, first confirm a
   tested, private, add-on-data-only backup/restore path. If that path is not
   available, stop after the prerecorded demo rather than overwrite the
   existing save.
5. With that state-preservation gate satisfied, start exactly one ordinary
   non-Christmas mystery from the handset (for example `3101`, if that theme
   is desired). This is the first rehearsal step that requires internet,
   Gemini credentials, and potentially billable story/review/TTS requests.
   Do not use the Christmas preparation or scheduled-call path.
6. Confirm the opening plays, then dial `0404` to pause and `0505` to resume.
   Verify the same case/stage resumes and the expected audio plays. Exercise
   only basic gameplay; do not start another theme or give up (`9999`). Leave
   the case paused if the owner wants its current progress retained.
7. Recheck the saved game and confirm both Christmas automations are still
   Off. If using a pre-rehearsal data backup to restore an older playable
   case, restore only the BooMyers add-on data after verifying the backup and
   ensuring no call is in progress; do not restore the entire HA system just
   to roll back the game slot.

## Evidence boundary

The local test suite can verify repository behavior, not the owner's OS build,
live add-on options, mounted file permissions, SIP registration, webhook
delivery, or telephone audio. The live checks requiring owner evidence are:
the version/about page; the add-on version/options and startup log; the shared
media view; Asterisk add-on/integration status and read-only PJSIP output; the
webhook automation and script definitions; and the Off states of both
Christmas automations. Keep screenshots private and redact all secrets.
