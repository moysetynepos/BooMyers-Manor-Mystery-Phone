# First telephone test and game setup

These steps install the files in this repository; they do not change your Home Assistant installation automatically. Make a backup of your Asterisk add-on configuration before editing it. The original guide is still available in `ORIGINAL_GEMINI_SETUP_GUIDE.docx`.

The owner-reported physical rehearsal and next-phase requirements are recorded
in [`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md). The PAP2 setup below
reflects that rehearsal; it does not authorize a live configuration change or
another call.

## Verified PAP2 installation and rehearsal — Wednesday 2 December 2026

The following non-secret configuration was confirmed during the successful
physical rehearsal:

| Item | Verified value or result |
| --- | --- |
| Adapter | Linksys PAP2-NA; firmware `3.1.9(LSc)`; hardware `0.03.4`. |
| Web interface | Advanced administrator interface accessible without provider unlocking; no factory reset required. |
| LAN addresses | PAP2 `192.168.1.252`; Home Assistant `192.168.1.133`. |
| Proxy | Old proxy configuration replaced with the Home Assistant LAN IP. |
| Telephone | Steepletone STP1960 reproduction rotary telephone on `PHONE 1`. |
| SIP | Extension `8000` registered successfully. |
| Voice and dialling | G711a preferred codec; AVT DTMF transmission; four-digit dial plan `(xxxxS0)`; rotary dialling confirmed. |
| Provisioning | Automatic provisioning and firmware upgrade disabled. |
| Results | Mechanical bell rang and telephone audio played clearly. |

A `5V 1.5A` adapter was used for the rehearsal. It is below the documented
`5V 2A` rating and is not the recommended permanent power supply; use a supply
that meets the documented PAP2 rating.

The telephone and PAP2 were disconnected after testing to preserve the
Christmas surprise. Future private playtests should initially use Linphone
with the existing SIP infrastructure. Do not reconnect the STP1960/PAP2 for
routine playtests.

## 1. Install the mystery-phone add-on

1. In Home Assistant, open **Settings → Apps** (called **Add-ons** in older versions), open the menu, and choose **Repositories**.
2. Add this repository:

   `https://github.com/moysetynepos/BooMyers-Manor-Mystery-Phone`

3. Find **BooMyers Mystery Phone** in the repository and choose **Install**. This add-on is built locally by Home Assistant the first time, so the first installation may take several minutes.
4. Open its **Configuration** tab. Set **Request token** and **Webhook ID** to two separate random values of 32-128 letters and numbers. Use a password manager to create alphanumeric values; do not use example text from this repository.
5. If you want the full AI-generated game, paste your Google Gemini API key into **Gemini API key**. The first prerecorded demo does not need a key or internet access.
6. Save the settings, then start the add-on. Confirm its log says it is listening on port `8765`.

The add-on stores game progress in its private persistent data directory and shares audio through Home Assistant's `/media/asterisk` folder. Its local request port is protected by the token you just created.

The Assignment 22 audio library architecture and owner-manager instructions are
in [`AUDIO_PRODUCTION.md`](AUDIO_PRODUCTION.md). The manager is delivered as an
admin-only Home Assistant ingress panel on internal port `8766`; that port must
not be added to the published `ports` mapping. The Assignment 22 branch is not
deployed automatically, so do not expect the panel on an existing installation
until the reviewed change is merged and the owner performs a coordinated
update.

After that update, use **Audio Library → Prepare audio collections** to preview
and start a curated batch. Local procedural assets are generated offline.
Commons candidates are acquired only during an owner-started batch with
outbound internet; the manager checks source relevance, licence, and technical
quality, while making clear that source metadata does not prove audible
contents. The 10 GiB library allocation is a configurable soft warning, not a
hard limit. Ordinary gameplay does not search for or download recordings.

The eight optional Christmas music prompts can be prepared with the existing
Gemini API key after explicit paid approval. Google's published Lyria 3 Clip
Preview price is US$0.04 per clip; eight initial clips are estimated at
US$0.32 before tax, subject to current price, account access, and billing.
Additional retries require separate approval. Review the current
[music-generation guide](https://ai.google.dev/gemini-api/docs/music-generation),
[pricing](https://ai.google.dev/gemini-api/docs/pricing), and
[Gemini API terms](https://ai.google.dev/gemini-api/terms) before enabling paid
preparation; no Lyria request is needed for gameplay.

The built-in Kore Operator batch contains 52 fixed phrases and makes one
initial TTS request per missing phrase within the owner-approved maximum.
Actual provider attempts are journalled; successful recordings are retained,
and failed phrases can be retried only through a separately approved batch.
The configured Gemini TTS project/model price is not estimated by the manager.
An interrupted paid request with an uncertain result is not automatically
repeated. The library manager also provides an attribution CSV for recorded
sources and prior revisions.

### Optional private story profile

To personalize new stories, create `/data/private_profile.json` in the add-on's persistent data directory. This add-on's configured slug is `boomyers_mystery_phone`, so on the Home Assistant host the matching add-on data directory is `/addon_configs/boomyers_mystery_phone/`; use your existing file-management method to write the file there so the add-on sees it at `/data/private_profile.json`. Copy the structure of [`mystery_phone/private_profile.example.json`](mystery_phone/private_profile.example.json), replacing only the fictional placeholders with details you choose to share. Do not edit the public source code or commit the real file.

The profile is optional and is read when a new story or Easter egg is generated, so edits apply to later calls without converting a saved case. Missing or invalid JSON safely uses generic fictional defaults. The profile is not exposed by the add-on API or written to logs. Gemini receives only the fields selected as relevant to the requested story. Do not include an address, neighbours' identities, credentials, or sensitive personal histories; details are never filled in automatically from outside sources.

For the personalized Christmas opening, put the preferred first addressee first and the second player second in the private `residents` list; put any cat names to use in its private `cats` list. The greeting is built at preparation time and those values are kept out of repository files and status output. Without a profile it uses generic caller/companion and cat wording.

### Update an existing installation

Assignment 18 requires a coordinated update to the add-on, Asterisk dialplan,
Home Assistant REST commands, script, and ready-webhook automation. Do not
update the add-on by itself. After owner approval and merge, follow the
step-by-step checklist in [`DELIVERY_RELIABILITY.md`](DELIVERY_RELIABILITY.md).
The add-on version is `0.1.7`; preserve `init: false`, existing credentials,
and game data. Do not install this draft branch or change the running system
during development.

## Offline checks for future development changes

The commands in this section are offline checks; they do not contact Gemini,
Home Assistant, Asterisk, or the telephone. Do not test `/dial` on the
installed add-on as part of an offline check: its ready webhook starts the
return-call automation and can originate a real call. The live results already
reported for the 2 December rehearsal are documented above and in
[`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md).

### Windows offline checks

1. On a Windows checkout of the reviewed commit, from the repository root, run:

   ```powershell
   py -3 -m unittest discover -s tests -v
   py -3 -m compileall -q .
   git diff --check origin/main...HEAD
   py -3 windows_audio_readiness_test.py
   ```

   The offline audio command creates a new timestamped folder under `Desktop\BooMyers-Test-Results` and writes only a sanitized report there. It uses synthetic PCM, verifies the production TTS payload configuration without sending it, renders five dialogue stages in a temporary directory, and checks voice assignment, caching, replay, conversion, missing/invalid WAVs, and terminal quota/timeout behavior.
2. To use the owner's successful saved case, pass its private `case_state.json` explicitly:

   ```powershell
   py -3 windows_audio_readiness_test.py --case-state "<path-to-case_state.json>"
   ```

   The adapter accepts only a five-stage `case_state.json` under `Desktop\BooMyers-Test-Results`. It reads and hashes the source but never writes to the original case, history, or model responses. Only dialogue and saved voice profiles are copied into an in-memory audio-only fixture; answers, proofs, and story text never appear in the report. WAVs use synthetic speech and are deleted with the temporary test directory. Without `--case-state`, the harness uses a generic synthetic dialogue fixture.

The production case and puzzle-review requests remain on `gemini-3.8-flash` with Medium thinking and a 120-second bounded timeout. TTS uses `gemini-3.8-flash-tts`, with `gemini-3.8-flash-lite-tts` as the production fallback. A two-speaker dialogue normally needs one multi-speaker request plus one Operator request; larger casts are segmented by turn. Single-speaker paths allow up to four attempts and multi-speaker paths may try both configured models. HTTP 429 quota responses, authorization/invalid-request responses, and timeouts now stop additional attempts; other failures keep the existing fallback behavior. A scene's worst-case request count can be higher than its successful path (up to 20 with six turns and non-terminal errors), so monitor project quota and billing. Google lists standard output-audio prices through 31 December 2026 of about $0.00225 per 10 seconds for Flash TTS and $0.0015 per 10 seconds for Flash-Lite TTS; listed 2027 rates double those amounts. Text input is billed separately. Project-specific quotas and current rates are authoritative: see Google's [pricing](https://ai.google.dev/gemini-api/docs/pricing), [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), and [TTS model details](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash-tts).

### Optional owner-confirmed live TTS sample

This optional utility is not needed to reproduce the successful 2 December
rehearsal. It can incur Gemini usage and is outside Assignment 16; do not run
it without separate owner approval.

1. Start with one Operator line:

   ```powershell
   py -3 production_tts_live_test.py
   ```

   Before prompting, it displays `gemini-3.8-flash-tts`, the Kore voice, a one-request limit, a 45-second timeout, and the current expected billing implications. It requires the exact input `RUN`; otherwise it exits before reading credentials. It never retries, switches models, or generates extra lines. The one short WAV and sanitized report are saved to a new timestamped results folder. Listen to the WAV in Windows before proceeding.
2. Only if a character sample is still needed after listening, run the separate one-request test:

   ```powershell
   py -3 production_tts_live_test.py --character
   ```

   It has its own `RUN` confirmation and results folder. Neither command contacts Home Assistant or Asterisk, or synthesizes the five-stage case.

### Home Assistant OS read-only checks

1. After the separately approved coordinated deployment, confirm the add-on log reports that it is listening on port `8765`. From Windows on the Home Assistant LAN, the read-only health check is:

   ```powershell
   Invoke-RestMethod -Uri "http://<HA-LAN-IP>:8765/health" -Method Get
   ```

   A successful response is `status: ok`. This `GET` does not queue work or trigger the ready webhook.
3. Using existing read-only tools, confirm `/media/asterisk/mystery_phone` is visible to the mystery-phone add-on and the TECH7Fox Asterisk add-on uses the shared `/media/asterisk` folder. Confirm the ordinary callback contexts and the Home Assistant ready-webhook automation are present, without sending `/dial` or Originate.
4. Confirm the `asterisk.send_action` service is available without calling it. Keep both Christmas automations Off and retain their `initial_state: false` repository defaults. Do not run a Christmas prepare/rehearsal or the scheduled call.

### Verification boundaries

- The Windows harness verifies the application audio code, not the actual Supervisor build, running add-on configuration, shared mount, Asterisk dialplan, webhook integration, or provider account. A successful GitHub test is not proof that the installed add-on works.
- The owner reports successful Gemini generation, independent puzzle review, natural generated speech, and physical telephone playback during the 2 December rehearsal. Those observations apply to the reported session and do not guarantee every future request, game, or call.
- The observed approximately £0.08 AI Studio usage was for that test session only; it is not a guaranteed cost per game. Current project quotas and charges remain account-specific.
- The rehearsal confirms the listed PAP2 and Home Assistant LAN setup, not arbitrary adapters, deployments, or future repository changes. Use Linphone for initial private playtests and keep the surprise telephone disconnected.

## 2. Assignment 18 ordinary-delivery deployment

This is a manual, coordinated migration; the repository does not update live
Home Assistant or Asterisk configuration when the add-on is upgraded. Do not
start a live test or place a telephone call as part of these deployment steps.
The full architecture and state definitions are in
[`DELIVERY_RELIABILITY.md`](DELIVERY_RELIABILITY.md).

1. Back up the add-on options, Home Assistant `configuration.yaml`,
   `secrets.yaml`, ordinary webhook automation and ring script, and the complete
   Asterisk custom dialplan. Keep the existing `request_token`,
   `mystery_phone_authorization` secret, Asterisk `MYSTERY_PHONE_TOKEN`, and
   separate webhook ID. Do not put their values in repository files. Disable
   the ordinary ready-webhook automation while changing configuration and
   ensure no call is in progress.
2. In Home Assistant's existing `rest_command:` section, merge
   `mystery_phone_delivery_claim` and `mystery_phone_delivery_event` from
   `configuration_snippet.yaml`. Use the current HA LAN address and
   `!secret mystery_phone_authorization`; do not replace unrelated commands or
   Christmas entries. The existing dial REST command accepts an
   `origin_channel_id`; callers must provide the real Asterisk channel unique
   ID. An empty value is rejected by the add-on.
3. Update the ordinary `mystery_phone_automation.yaml` and
   `ring_mystery_phone.yaml` in Home Assistant's YAML editors. Keep the
   configured webhook ID and `local_only: true`. The ordinary automation must
   pass `job_id`, `attempt_id`, and `transition_id`; the script must receive a
   successful authenticated claim before recording `origination_requested`
   and calling `asterisk.send_action`. Keep the script's
   `Context: mystery-callback-post-answer`; do not point AMI's post-answer
   destination back to `mystery-callback`.
4. Open the Asterisk custom files under
   `/addon_configs/<your-asterisk-addon-id>/asterisk/custom/` (the add-on
   Documentation tab identifies the actual directory). Merge the
   `[mystery-dial]`, `[mystery-callback]`,
   `[mystery-callback-post-answer]`, `[mystery-callback-play]`, and
   `[mystery-callback-hangup]` contexts from this repository's
   `extensions.conf`. Preserve every unrelated and Christmas context. Keep one
   `[globals]` section and retain the existing request token as
   `MYSTERY_PHONE_TOKEN`. Set the intended phone endpoint's context to
   `mystery-dial`; the callback targets the existing `PJSIP/8000`.
5. Confirm the TECH7Fox Asterisk integration and `asterisk.send_action` service
   are installed and connected; do not invoke the service during verification.
   The integration is required for Originate. No additional HA automation,
   Asterisk AMI account, or external service is introduced by this change.
6. Run Home Assistant's configuration check. Reload or restart Home Assistant
   as required for `rest_command:` changes and reload the edited scripts and
   automation. Reload or restart Asterisk so the custom dialplan is active.
   Then update the add-on to `0.1.7`, preserving its data, `init: false`, Gemini
   key, request token, webhook ID, and Home Assistant URL. Add
   `handset_safety_delay_seconds: 5` (the default; allowed range 5–120) if the
   option is not already present, and restart the add-on.
7. Check `/health` with a read-only GET and confirm the add-on log reports port
   `8765`. Verify configuration and automation state without submitting
   `/dial`, clicking an Originate action, or making a call. Re-enable the
   ordinary webhook automation only after the add-on, Home Assistant, and
   Asterisk updates are all in place. Keep both Christmas schedules disabled.

The ordinary caller remains connected while audio is prepared. End the SIP call
from the handset or Linphone application; the return call becomes eligible
after audio is ready and at least five seconds have elapsed after the correlated
disconnect. The callback delay is configurable in add-on options. This signal
confirms a SIP disconnect, not physical handset hook state.

### Rollback

Disable the ordinary ready-webhook automation first and wait for any active
call to end. Restore the backed-up Asterisk dialplan and endpoint context,
Home Assistant REST commands/scripts/automation, and previously approved
add-on version as a coordinated set, then reload/restart the affected services.
Preserve the add-on data directory and `/media/asterisk` recordings; do not
uninstall the add-on or delete game saves. Keep Christmas schedules disabled.
The old add-on and old Asterisk/HA configuration must be restored together
because the webhook payload and originating-call tracking requirements differ.

## 3. Physical test record and private playtests

The physical test was completed during the 2 December 2026 rehearsal:
`0001` played the prerecorded demonstration and `0202` replayed audio
successfully. Rotary dialling, extension `8000`, mechanical ringing, and clear
audio playback were also confirmed. See
[`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md) for all recorded results
and known problems.

Do not repeat a physical test on the current STP1960/PAP2; that hardware
remains disconnected to preserve the Christmas surprise. For future private
playtests, use Linphone as the initial endpoint on the existing SIP
infrastructure. Register only one device as extension `8000` at a time; the
switching steps are in [`DELIVERY_RELIABILITY.md`](DELIVERY_RELIABILITY.md).
Confirm the playtest endpoint and return-call route before any separately
approved call; do not copy credentials into documentation.

## 4. Start and play a mystery

1. Add your Gemini API key in the mystery-phone add-on's **Configuration** tab, then restart that add-on.
2. Pick up the phone and dial a theme/difficulty code. For example, `1101` starts Save Santa at Level 1, `2801` starts Silent Hill at Level 1, and `5003` selects a Level 3 Random Surprise. The catalogue has 25 selectable adventure themes plus Random Surprise; see [`CREATIVE_FRAMEWORK.md`](CREATIVE_FRAMEWORK.md) for all dial codes and theme restrictions. The owner-held printable Switchboard Directory/card must be updated separately before using the newly added codes on a physical handset.
3. The add-on generates the case and audio in its background worker. It asks Home Assistant to ring only after the WAV is ready. Stay off the handset until it rings back.
4. Dial `0101` for the next hint, `0303` for a recap, `0404` to pause, and `0505` to resume. A correct answer advances the case; limited lives and the existing endings remain in effect. `0202` repeats the latest recording, and `9999` gives up.
5. Dial `0000` for the directory. Starting another theme replaces the current case; the directory pauses it rather than deleting it.

Theme generation and speech require internet access and a working Gemini API key. If Gemini or the internet is unavailable, the add-on may prepare the bundled switchboard-unavailable message for that job, but a failed gameplay audio preparation does not commit its answer, hint, life, or ending transition. Retry the same dial action after service recovery; the saved pending action reuses the same case and ending. A prepared transition can be committed locally after restart, but restart recovery never starts a telephone call. Technical notifications are kept separate from `last_call.wav`; dial `0202` to replay the latest meaningful recording or `0505` to replay the current stage. A ready webhook confirms only that Home Assistant accepted the notification, not that the telephone rang or the recording was heard. See [`GAMEPLAY_RECOVERY.md`](GAMEPLAY_RECOVERY.md) for the persistence and delivery boundaries. The game state is stored on the Home Assistant device so it survives restarts.

## 5. Prepare and rehearse the Christmas Eve surprise

These are instructions for the owner's stated Home Assistant OS `18.4`, Core `2026.11.3`, Supervisor `2026.11.0`, Frontend `20261028.8`, and add-on `0.1.7`. It has not been installed or validated on the owner's Supervisor. Do this only after the owner reviews and approves the PR. No automation in this repository is enabled automatically.

Assignment 16 did not update or modify live Home Assistant, Asterisk, model,
or Christmas configuration; it did not prepare the Christmas case, initiate
calls, or arm automations. Keep the existing Christmas safeguards and
disabled-by-default settings. Any future private call rehearsal should
initially use Linphone while the STP1960/PAP2 remain disconnected.

1. Update the add-on to `0.1.7` after merge using the coordinated Assignment 18 procedure above. Keep its existing Gemini key, request token, webhook ID, and other configuration. Keep the matching Asterisk `MYSTERY_PHONE_TOKEN`; do not rotate credentials for this change.
2. Merge the `rest_command` and `rest` sections from `configuration_snippet.yaml` into `configuration.yaml`. Replace `<HOME_ASSISTANT_LAN_IP>` with the existing Home Assistant LAN IP, and merge rather than replace any existing `rest_command:` or `rest:` configuration. The single REST sensor is `sensor.mystery_phone_christmas_status`; its status and diagnostic attributes contain no case, answer, personal profile, or credentials.
3. Keep the `mystery_phone_authorization` secret already used for dialling. The sensor and the new add-on endpoints, including the one-time per-originate claim, reuse that bearer token; Asterisk's callback uses the existing matching request token. Keep the webhook ID already configured in `mystery_phone_automation.yaml`.
4. Merge the added Christmas-only lines from `extensions.conf` into the existing Asterisk custom dialplan. Do not replace contexts, credentials, or unrelated settings. The callback uses Asterisk's existing `CURL()` dialplan function. Restarting Asterisk applies the edited dialplan; do not make this change until the rehearsal is planned.
5. Add the updated `mystery_phone_automation.yaml` and the scripts `ring_christmas_phone.yaml`, `christmas_call_window.yaml`, `christmas_rehearsal_window.yaml`, `christmas_prepare.yaml`, `christmas_rehearse.yaml`, and `christmas_cancel.yaml` using the Home Assistant YAML editors. Add both Christmas automations, `christmas_eve_2026.yaml` (19:40 preparation) and `christmas_eve_call_2026.yaml` (20:00 one-time call). Both intentionally contain `initial_state: false`, so a new installation starts with them off.
6. Prepare the adventure manually as early as the owner separately approves, including several days before Christmas. Run **Prepare Christmas Mystery Now** with `force: false`. Preparation runs in the add-on's serialized background queue and never rings. It generates/validates one five-stage case, checks every stage review, writes all stage prompts, hints, recaps, reusable wrong-answer responses, success/failure endings and short control-command responses into persistent `/data` and shared `/media/asterisk`, then verifies each file is mono 8 kHz PCM before publishing the prepared manifest. Once the sensor is `ready`, the 19:40 automation will reuse the valid adventure without regenerating the case or making paid API calls. Failed attempts preserve the previous manifest and are capped at three. Leave `force` false unless you intentionally want to pay for a fresh replacement case. A private SIP rehearsal, if separately approved, should use Linphone rather than reconnecting the surprise telephone.
7. Check the sensor privately before the event. `ready` means the prepared case and all required audio passed checks; `preparing` and `failed` are distinct, and `diagnostic` contains only a short error category. If preparation is still incomplete or audio is invalid at 20:00, the call request is rejected and the telephone does not ring. Do not enable the 20:00 automation unless the sensor is `ready`.

### Planned private SIP rehearsal on Wednesday 9 December 2026 (only if separately approved)

1. Keep the STP1960/PAP2 disconnected. If the owner separately approves a private call rehearsal, use Linphone on the existing SIP infrastructure and confirm its extension and return-call route before proceeding. Also confirm Asterisk is connected to the TECH7Fox integration and the status sensor is `ready`. If it is not, run the preparation script manually only with separate approval; repeated requests reuse a valid case and are capped at three actual preparation attempts.
2. Run **Rehearse Prepared Christmas Call**. It queues a copy of the prepared opening, not a new game, and does not overwrite the prepared case or normal saved game. It makes at most two controlled calls and stops as soon as the authenticated answer callback updates `rehearsal_status`.
3. Answer once to confirm that the correct Christmas opening plays. On a separate rehearsal, leave the phone unanswered to test the 75-second timeout and one bounded retry. Run **Cancel Christmas Surprise or Rehearsal** with `rehearsal: true` to stop further attempts; the current Asterisk ring is allowed to expire within its 75-second limit.
4. Confirm the main status remains `ready`, and that `rehearsal_status` reports `answered`, `no_answer`, or `cancelled` as appropriate. Do not dial `SURPRISE_CHRISTMAS`, trigger the scheduled automations, or use the real 20:00 path during rehearsal.
5. Only after the rehearsal succeeds and the owner explicitly approves arming, edit both automation definitions and remove their `initial_state: false` lines. Reload automations, confirm both still show **Off**, then explicitly turn both on in **Settings → Automations & Scenes**. With `initial_state` omitted, Home Assistant Core 2026.11.3 restores each automation's last state across restarts and automation reloads ([official YAML behavior](https://www.home-assistant.io/docs/automation/yaml/)); the one-time off state from installation is retained until the owner turns it on. Check that both show **On** and the private status sensor shows `ready`. If either comes on during the edit/reload before the owner explicitly enables it, turn it off and investigate before continuing. At 19:40 on 24 December the preparation automation reuses or creates the prepared case. At 20:00, the call automation asks the add-on for the already prepared opening; it is rejected outside 20:00–20:59 UK time or unless status is ready.

To disarm before the event, turn both automations **Off** in Home Assistant and confirm their states. If the retry window is already running, also run **Cancel Christmas Surprise or Rehearsal** with `rehearsal: false`; an in-progress Asterisk ring may last up to its 75-second timeout. Keep `initial_state` omitted after arming or disarming so Home Assistant can restore the owner's chosen state. The repository copies remain `initial_state: false` as the safe first-install defaults; do not copy those two settings back over the live definitions after arming.

The call window is one Home Assistant script in `single` mode: at most six attempts, each Asterisk ring limited to 75 seconds, an 85-second timeout wait and a five-minute pause before an unanswered retry. Before another attempt, the script waits for Home Assistant to observe the add-on's persistent `ready` status; a missed sensor update stops safely instead of launching a possible overlap. The status check, Asterisk answer acknowledgement, and fixed timeout prevent retries after a confirmed answer. Manual cancellation marks the status cancelled and stops future retries. The active Asterisk ring itself may continue for up to its 75-second timeout because the TECH7Fox `send_action` service does not expose a reliable per-call channel identifier for Hangup. A Home Assistant restart stops the running retry script and does not resume it; the server's one-time latch prevents a duplicate scheduled call. An add-on restart marks interrupted preparation/call work failed; check the status and do not manually start a rehearsal after the scheduled call has begun.

**Answer detection limitation:** the inspected [TECH7Fox integration service implementation](https://github.com/TECH7Fox/asterisk-hass-integration/blob/main/custom_components/asterisk/__init__.py) sends the AMI `Originate` action and logs its AMI response, but its service does not return the `OriginateResponse`/`DialStatus` to Home Assistant. Its current device and connected-line sensors are not a reliable call-specific answer/no-answer result. For this Christmas-only call, Asterisk posts an authenticated callback only after the handset answers; the add-on accepts the matching current job ID and returns `ok`, and the dialplan refuses to play the opening if that acknowledgement fails. If there is no answer callback, the script waits longer than Asterisk's 75-second ring timeout, then retries within the 20:00–21:00 window. Busy, no-answer, and originate failure cannot be distinguished reliably; all are treated as an unanswered bounded attempt.

## What is and is not verified

The repository includes mocked unit tests for Christmas preparation and
call-state behavior alongside compatibility tests. These do not contact
Gemini, Home Assistant, Asterisk, or a physical telephone. They cannot
establish compatibility with the actual Supervisor or prove an AI puzzle
fair. The owner-reported physical and software rehearsal results, including
their limits, are recorded in
[`DEVELOPMENT_BASELINE.md`](DEVELOPMENT_BASELINE.md). The Gemini model IDs
and TTS response format follow the
[Gemini API speech-generation documentation](https://ai.google.dev/gemini-api/docs/generate-content/speech-generation).
