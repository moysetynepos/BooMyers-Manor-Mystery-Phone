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

### Update an existing installation

After this startup fix is merged, refresh the repository in Home Assistant and update **BooMyers Mystery Phone** to version `0.1.2` from **Settings → Apps**. This release disables Docker's extra init wrapper: Home Assistant's base image already runs s6-overlay as PID 1, and nesting the wrapper prevents s6 from starting. The update does not require uninstalling the add-on or resetting its settings and game data. Start it after the update and confirm the log says it is listening on port `8765`.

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

## 5. Optional: Christmas Eve automation

The supplied Christmas automation uses a Home Assistant `rest_command`, because Home Assistant shell commands cannot safely run the long game-generation task. To enable it:

1. Add the `rest_command` entry from `configuration_snippet.yaml` under an existing `rest_command:` section in `configuration.yaml`. Replace `<HOME_ASSISTANT_LAN_IP>` with the IP address you use to open Home Assistant, without port `8123`.
2. Add this line to `secrets.yaml`, using the same token configured in the mystery-phone add-on:

   ```yaml
   mystery_phone_authorization: "Bearer replace-with-your-request-token"
   ```

3. Check and restart Home Assistant. Add `christmas_eve_2026.yaml` as an automation through the Home Assistant automation YAML editor.

Do not replace an existing `rest_command:` section, `secrets.yaml`, or automation configuration; merge only the entries shown. The surprise runs at 20:00 using Home Assistant's local time on 24 December 2026.

## What is and is not verified

The repository includes tests for game-code reservations, case validation, persistent game state, the prerecorded offline demo and Asterisk WAV format. Generated cases are checked for five stages, valid non-reserved answers, dialogue length, hints and wrong-guess reactions. No automated check can prove that a generated clue is semantically fair, so listen to and review early cases. The Gemini model IDs and TTS response format follow the [Gemini API speech-generation documentation](https://ai.google.dev/gemini-api/docs/generate-content/speech-generation).

I cannot test your actual PAP2 dialing, SIP registration, ring voltage, adapter pulse-to-tone conversion, Home Assistant host networking, or the Asterisk add-on's physical audio playback from this repository. Those require the first physical test above. If the phone does not ring back, use the Home Assistant and Asterisk add-on logs to identify which step did not complete.
