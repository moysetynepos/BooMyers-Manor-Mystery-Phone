# First telephone test and game setup

These steps install the files in this repository; they do not change your Home Assistant installation automatically. Make a backup of your Asterisk add-on configuration before editing it. The original guide is still available in `ORIGINAL_GEMINI_SETUP_GUIDE.docx`.

## 1. Install the mystery-phone add-on

1. In Home Assistant, open **Settings → Apps** (called **Add-ons** in older versions), open the menu, and choose **Repositories**.
2. Add this repository:

   `https://github.com/moysetynepos/BooMyers-Manor-Mystery-Phone`

3. Find **BooMyers Mystery Phone** in the repository and choose **Install**. This add-on is built locally by Home Assistant the first time, so the first installation may take several minutes.
4. Open its **Configuration** tab. Set **Request token** and **Webhook ID** to two separate random values of 32-128 letters and numbers. Use a password manager to create alphanumeric values; do not use example text from this repository.
5. If you want the full AI-generated game, paste your Google Gemini API key into **Gemini API key**. The first prerecorded demo does not need a key or internet access.
6. Save the settings, then start the add-on. Confirm its log says it is listening on port `8765`.

The add-on stores game progress in its private persistent data directory and shares audio through Home Assistant's `/media/asterisk` folder. Its local request port is protected by the token you just created.

### Optional private story profile

To personalize new stories, create `/data/private_profile.json` in the add-on's persistent data directory. This add-on's configured slug is `boomyers_mystery_phone`, so on the Home Assistant host the matching add-on data directory is `/addon_configs/boomyers_mystery_phone/`; use your existing file-management method to write the file there so the add-on sees it at `/data/private_profile.json`. Copy the structure of [`mystery_phone/private_profile.example.json`](mystery_phone/private_profile.example.json), replacing only the fictional placeholders with details you choose to share. Do not edit the public source code or commit the real file.

The profile is optional and is read when a new story or Easter egg is generated, so edits apply to later calls without converting a saved case. Missing or invalid JSON safely uses generic fictional defaults. The profile is not exposed by the add-on API or written to logs. Gemini receives only the fields selected as relevant to the requested story. Do not include an address, neighbours' identities, credentials, or sensitive personal histories; details are never filled in automatically from outside sources.

For the personalized Christmas opening, put the preferred first addressee first and the second player second in the private `residents` list; put any cat names to use in its private `cats` list. The greeting is built at preparation time and those values are kept out of repository files and status output. Without a profile it uses generic caller/companion and cat wording.

### Update an existing installation

After the owner reviews and merges the assignment PR, refresh the repository in Home Assistant and update **BooMyers Mystery Phone** to version `0.1.4` from **Settings → Apps**. The update preserves the existing `init: false` startup configuration and does not require uninstalling the add-on or resetting its settings and game data. Start it after the update and confirm the log says it is listening on port `8765`. Do not install this draft branch or change the running system during development.

## Software-only rehearsal readiness (Monday 30 November and Tuesday 1 December)

The production case and puzzle-review requests share `gemini-3.8-flash` with `generationConfig.thinkingConfig.thinkingLevel` set to `"medium"`, matching Google's [Gemini 3.8 Flash model](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash) and [thinking configuration](https://ai.google.dev/gemini-api/docs/generate-content/thinking). The default wall-clock request deadline is 120 seconds and can be set in the add-on options as `gemini_request_timeout_seconds` (30–300). If the isolated HTTP request has not exited when its deadline expires, the add-on fails subsequent API requests fast rather than starting overlapping requests; the provider may still finish and bill the original request, which is not retried. The configured TTS models and voices are unchanged. The production readiness tests use mocked responses and make no Gemini or TTS requests.

### Monday: verify the source on Windows

1. After reviewing the draft PR, use the exact approved commit on a Windows checkout. From the repository root, run:

   ```powershell
   py -3 -m unittest discover -s tests -v
   py -3 -m compileall -q .
   git diff --check origin/main...HEAD
   ```

   The test suite exercises complete mocked case generation and puzzle review, structural validation, saved game-state transitions and endings, plus mocked audio generation and caching. It does not contain a generated case in its normal output and does not call Gemini, TTS, Home Assistant, Asterisk, or the telephone.
2. Optional, only if the owner chooses to spend up to two Gemini text requests, run `py -3 production_live_test.py`. It displays `gemini-3.8-flash`, Medium thinking, the 120-second default timeout and the maximum request count before asking for the exact confirmation `RUN`; any other answer exits without reading credentials or making requests. To test a different bounded timeout, pass `--timeout-seconds 180` (30–300); the selected value is shown before confirmation. It uses `GEMINI_API_KEY` or the existing local credential source, falling back to hidden console input without displaying or saving the key. It allows one generation and one review request, never switches models or retries, and makes no TTS, Home Assistant, Asterisk or telephone calls.
3. Each run creates a timestamped folder under the current Windows user's `Desktop\BooMyers-Test-Results`. Only a spoiler-free report is printed and saved; it contains per-request duration, token usage and sanitized structural/review failure categories, never generated story text or API keys. The private generated responses and isolated save remain in that test folder for local troubleshooting. Before considering another paid request, first check the existing saved response with `py -3 production_live_test.py --validate-response "<path-to-model-response-01.txt>"`; this uses the production structural validator, applies the ordinary 50–200-word dialogue hard limit, and makes no API requests. The generation prompt recommends 70–130 words, but a valid scene outside that preferred range is accepted. Christmas preparation retains its separate 50–80-word rule. A proof error means the private proof did not contain the exact ordered answer digits in an accepted format; it does not by itself establish an unsolvable puzzle, which remains subject to the separate independent review. Do not share or commit the private files.

### Tuesday: verify the installed software

1. Only after owner review and merge, refresh the add-on repository and update the installed add-on. In **Settings → Apps → BooMyers Mystery Phone → Info**, verify the installed version is `0.1.4`; this version bump distinguishes the reviewed build from the previous `0.1.3`. Confirm the existing add-on options remain intact, `init: false` is preserved, and the startup log reports port `8765`.
2. Keep both Christmas automations Off. Do not change their YAML, schedule, or state for this rehearsal. The repository copies remain disabled by default.
3. Do not dial a game code or initiate a telephone action. The isolated Windows live test can verify the configured production model and real case/puzzle-review validation without the installed Home Assistant, Asterisk, or PAP2. Do not repeat it unless needed and explicitly approved.

### Remaining Wednesday blockers

- The PAP2 cannot be installed until Wednesday. Its registration, dialplan routing, return-call path, handset audio and physical dialing remain unverified and require the planned hardware rehearsal.
- No live TTS requests were made. The existing primary/fallback TTS model access, quota, audio generation, local WAV preparation and Asterisk playback still need owner verification. TTS generation can make multiple requests and uses the existing quota; the two-request live story test does not warm or prepare audio.
- No live Gemini request was made during development. Model access, account-specific quota, actual response quality and the target installation's network/configuration compatibility remain unverified. The optional live test validates one temporary five-stage case and editorial review only; it is not proof that every puzzle is fair or that the full phone path works.

## 2. Add the Asterisk dialplan

The TECH7Fox Asterisk add-on uses the shared media folder and host networking. The dialplan therefore sends requests to `127.0.0.1:8765` and plays the prepared WAV from `/media/asterisk`.

1. Open the Asterisk add-on's configuration files. Its custom files are under `/addon_configs/<your-asterisk-addon-id>/asterisk/custom/`; the add-on's **Documentation** tab shows the exact folder for your installation.
2. Back up your existing `extensions.conf`. If you do not already have a custom one, copy the default `extensions.conf` from the Asterisk add-on's `default` folder into its `custom` folder first.
3. Merge the contexts in this repository's `extensions.conf` into that custom file. Keep all existing settings and dialplan entries. If it already has a `[globals]` context, add the `MYSTERY_PHONE_TOKEN` line there instead of creating a second `[globals]` section.
4. Replace the example value for `MYSTERY_PHONE_TOKEN` with the exact request token from the mystery-phone add-on.
5. Make sure the PAP2 phone's Asterisk endpoint uses the `mystery-dial` context. Keep the existing endpoint and registration details; only change its context if it is safe for this phone.
6. Make sure the TECH7Fox Asterisk integration is installed and connected to the Asterisk add-on. In HACS, add `https://github.com/TECH7Fox/Asterisk-integration` as an **Integration** custom repository, install it, and restart Home Assistant. Then go to **Settings → Devices & Services → Add Integration → Asterisk** and connect with host `localhost`, port `5038`, username `admin`, and the AMI password configured in the Asterisk add-on. This integration is required for the return-call script's `asterisk.send_action` service; installing the Asterisk add-on alone does not provide that service.
7. In `mystery_phone_automation.yaml`, replace `REPLACE_WITH_YOUR_RANDOM_WEBHOOK_ID` with the exact Webhook ID from the add-on configuration. Add this automation and the `ring_mystery_phone.yaml` script in Home Assistant using their YAML editors. Do not replace unrelated scripts or automations.
8. Restart the Asterisk add-on so it loads the new dialplan.

The return-call script targets `PJSIP/8000`, matching the original project. If your PAP2 extension is not `8000`, change the `Channel` value in `ring_mystery_phone.yaml` to the extension registered by your adapter.

## 3. Make the first physical test

1. Confirm the PAP2 is registered to Asterisk and that you can use the telephone to dial a four-digit extension.
2. Pick up the handset, dial `0001`, and hang up.
3. Wait for the return call, answer it, and listen to the bundled prerecorded demonstration message.

This demo deliberately avoids Gemini and the internet. It verifies the path from the telephone, through Asterisk and the background add-on, to a ready WAV file and the ring-back automation before you try the full game. If the code does not reach Asterisk, check that the PAP2 can convert rotary pulses to digits and that its endpoint uses `mystery-dial`. If the add-on does not ring, check its log, the Asterisk add-on log, the shared media folder, the token in both places, and the Home Assistant automation. The add-on calls Home Assistant at `http://homeassistant:8123` by default; if that name is not reachable in your setup, change **Home Assistant URL** in the add-on configuration to an address it can reach.

If a return call is unanswered, its audio remains available: dial `0202` to request the most recent recording again.

## 4. Start and play a mystery

1. Add your Gemini API key in the mystery-phone add-on's **Configuration** tab, then restart that add-on.
2. Pick up the phone and dial a theme/difficulty code. For example, `1101` starts the original Santa theme at its easiest level. The original game engine contains the full theme, voice, difficulty, Easter-egg and ending catalog.
3. The add-on generates the case and audio in its background worker. It asks Home Assistant to ring only after the WAV is ready. Stay off the handset until it rings back.
4. Dial `0101` for the next hint, `0303` for a recap, `0404` to pause, and `0505` to resume. A correct answer advances the case; limited lives and the existing endings remain in effect. `0202` repeats the latest recording, and `9999` gives up.
5. Dial `0000` for the directory. Starting another theme replaces the current case; the directory pauses it rather than deleting it.

Theme generation and speech require internet access and a working Gemini API key. If Gemini or the internet is unavailable, the add-on prepares the bundled switchboard-unavailable message and still attempts the return call. The game state is stored on the Home Assistant device so it survives restarts.

## 5. Prepare and rehearse the Christmas Eve surprise

These are instructions for the owner's stated Home Assistant OS `18.4`, Core `2026.11.3`, Supervisor `2026.11.0`, Frontend `20261028.8`, and current add-on `0.1.2`. The PR raises the repository add-on version to `0.1.4`; it has not been installed or validated on the owner's Supervisor. Do this only after the owner reviews and approves the PR. No automation in this repository is enabled automatically.

1. Update the add-on to `0.1.4` after merge. Keep its existing Gemini key, request token, webhook ID, and other configuration. Keep the matching Asterisk `MYSTERY_PHONE_TOKEN`; do not rotate credentials for this change.
2. Merge the `rest_command` and `rest` sections from `configuration_snippet.yaml` into `configuration.yaml`. Replace `<HOME_ASSISTANT_LAN_IP>` with the existing Home Assistant LAN IP, and merge rather than replace any existing `rest_command:` or `rest:` configuration. The single REST sensor is `sensor.mystery_phone_christmas_status`; its status and diagnostic attributes contain no case, answer, personal profile, or credentials.
3. Keep the `mystery_phone_authorization` secret already used for dialling. The sensor and the new add-on endpoints, including the one-time per-originate claim, reuse that bearer token; Asterisk's callback uses the existing matching request token. Keep the webhook ID already configured in `mystery_phone_automation.yaml`.
4. Merge the added Christmas-only lines from `extensions.conf` into the existing Asterisk custom dialplan. Do not replace contexts, credentials, or unrelated settings. The callback uses Asterisk's existing `CURL()` dialplan function. Restarting Asterisk applies the edited dialplan; do not make this change until the rehearsal is planned.
5. Add the updated `mystery_phone_automation.yaml` and the scripts `ring_christmas_phone.yaml`, `christmas_call_window.yaml`, `christmas_rehearsal_window.yaml`, `christmas_prepare.yaml`, `christmas_rehearse.yaml`, and `christmas_cancel.yaml` using the Home Assistant YAML editors. Add both Christmas automations, `christmas_eve_2026.yaml` (19:40 preparation) and `christmas_eve_call_2026.yaml` (20:00 one-time call). Both intentionally contain `initial_state: false`, so a new installation starts with them off.
6. Prepare the adventure manually as early as you like, including several days before Christmas; the 9 December rehearsal is a good opportunity. Run **Prepare Christmas Mystery Now** with `force: false`. Preparation runs in the add-on's serialized background queue and never rings. It generates/validates one five-stage case, checks every stage review, writes all stage prompts, hints, recaps, reusable wrong-answer responses, success/failure endings and short control-command responses into persistent `/data` and shared `/media/asterisk`, then verifies each file is mono 8 kHz PCM before publishing the prepared manifest. Once the sensor is `ready`, the 19:40 automation will reuse the valid adventure without regenerating the case or making paid API calls. Failed attempts preserve the previous manifest and are capped at three. Leave `force` false unless you intentionally want to pay for a fresh replacement case.
7. Check the sensor privately before the event. `ready` means the prepared case and all required audio passed checks; `preparing` and `failed` are distinct, and `diagnostic` contains only a short error category. If preparation is still incomplete or audio is invalid at 20:00, the call request is rejected and the telephone does not ring. Do not enable the 20:00 automation unless the sensor is `ready`.

### Rehearsal on Wednesday 9 December 2026

1. With the owner alone, confirm the PAP2 is registered as PJSIP extension `8000`, Asterisk is connected to the TECH7Fox integration, and the status sensor is `ready`. If it is not, run the preparation script manually; repeated requests reuse a valid case and are capped at three actual preparation attempts.
2. Run **Rehearse Prepared Christmas Call**. It queues a copy of the prepared opening, not a new game, and does not overwrite the prepared case or normal saved game. It makes at most two controlled calls and stops as soon as the authenticated answer callback updates `rehearsal_status`.
3. Answer once to confirm that the correct Christmas opening plays. On a separate rehearsal, leave the phone unanswered to test the 75-second timeout and one bounded retry. Run **Cancel Christmas Surprise or Rehearsal** with `rehearsal: true` to stop further attempts; the current Asterisk ring is allowed to expire within its 75-second limit.
4. Confirm the main status remains `ready`, and that `rehearsal_status` reports `answered`, `no_answer`, or `cancelled` as appropriate. Do not dial `SURPRISE_CHRISTMAS`, trigger the scheduled automations, or use the real 20:00 path during rehearsal.
5. Only after the rehearsal succeeds and the owner explicitly approves arming, edit both automation definitions and remove their `initial_state: false` lines. Reload automations, confirm both still show **Off**, then explicitly turn both on in **Settings → Automations & Scenes**. With `initial_state` omitted, Home Assistant Core 2026.11.3 restores each automation's last state across restarts and automation reloads ([official YAML behavior](https://www.home-assistant.io/docs/automation/yaml/)); the one-time off state from installation is retained until the owner turns it on. Check that both show **On** and the private status sensor shows `ready`. If either comes on during the edit/reload before the owner explicitly enables it, turn it off and investigate before continuing. At 19:40 on 24 December the preparation automation reuses or creates the prepared case. At 20:00, the call automation asks the add-on for the already prepared opening; it is rejected outside 20:00–20:59 UK time or unless status is ready.

To disarm before the event, turn both automations **Off** in Home Assistant and confirm their states. If the retry window is already running, also run **Cancel Christmas Surprise or Rehearsal** with `rehearsal: false`; an in-progress Asterisk ring may last up to its 75-second timeout. Keep `initial_state` omitted after arming or disarming so Home Assistant can restore the owner's chosen state. The repository copies remain `initial_state: false` as the safe first-install defaults; do not copy those two settings back over the live definitions after arming.

The call window is one Home Assistant script in `single` mode: at most six attempts, each Asterisk ring limited to 75 seconds, an 85-second timeout wait and a five-minute pause before an unanswered retry. Before another attempt, the script waits for Home Assistant to observe the add-on's persistent `ready` status; a missed sensor update stops safely instead of launching a possible overlap. The status check, Asterisk answer acknowledgement, and fixed timeout prevent retries after a confirmed answer. Manual cancellation marks the status cancelled and stops future retries. The active Asterisk ring itself may continue for up to its 75-second timeout because the TECH7Fox `send_action` service does not expose a reliable per-call channel identifier for Hangup. A Home Assistant restart stops the running retry script and does not resume it; the server's one-time latch prevents a duplicate scheduled call. An add-on restart marks interrupted preparation/call work failed; check the status and do not manually start a rehearsal after the scheduled call has begun.

**Answer detection limitation:** the inspected [TECH7Fox integration service implementation](https://github.com/TECH7Fox/asterisk-hass-integration/blob/main/custom_components/asterisk/__init__.py) sends the AMI `Originate` action and logs its AMI response, but its service does not return the `OriginateResponse`/`DialStatus` to Home Assistant. Its current device and connected-line sensors are not a reliable call-specific answer/no-answer result. For this Christmas-only call, Asterisk posts an authenticated callback only after the handset answers; the add-on accepts the matching current job ID and returns `ok`, and the dialplan refuses to play the opening if that acknowledgement fails. If there is no answer callback, the script waits longer than Asterisk's 75-second ring timeout, then retries within the 20:00–21:00 window. Busy, no-answer, and originate failure cannot be distinguished reliably; all are treated as an unanswered bounded attempt.

## What is and is not verified

The repository includes mocked unit tests for Christmas preparation and call-state behavior alongside existing compatibility tests. These do not contact Gemini, Home Assistant, Asterisk, or a physical telephone. They cannot establish compatibility with the actual Supervisor, prove an AI puzzle fair, or confirm that the PAP2 rings and plays audio. Those remain for the 9 December rehearsal. The Gemini model IDs and TTS response format follow the [Gemini API speech-generation documentation](https://ai.google.dev/gemini-api/docs/generate-content/speech-generation).

I cannot test your actual PAP2 dialing, SIP registration, ring voltage, adapter pulse-to-tone conversion, Home Assistant host networking, or the Asterisk add-on's physical audio playback from this repository. Those require the first physical test above. If the phone does not ring back, use the Home Assistant and Asterisk add-on logs to identify which step did not complete.
