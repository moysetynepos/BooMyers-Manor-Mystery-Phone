# Assignments 24–25B — Windows acceptance and read-only preflight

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

## Open the Assignment 25B browser preview on Windows

The interactive preview is separate from the automated acceptance runner.
On Windows 11:

1. Use a local checkout of the Assignment 25B source and confirm Python is
   available through the `py` launcher. No FFmpeg installation or API key is
   needed for this prepared fixture.
2. Double-click `Run-Assignment25-MobilePreview.bat`. It starts the temporary
   web application bound only to `127.0.0.1` and opens the printed local URL.
   If the browser does not open automatically, copy that URL from the console.
   Optional command-line flags can set simulated endpoint states:
   `--physical-state` and `--linphone-state` each accept `unknown`, `available`,
   or `unavailable`. For example:
   `Run-Assignment25-MobilePreview.bat --physical-state unavailable --linphone-state available`.
   These flags only affect the isolated preview; no real registration or
   reachability check occurs. To review a precise simulated failure screen,
   add `--delivery-outcome origination_failed` or
   `--delivery-outcome unanswered`; the default `accepted` outcome records only
   a simulated Home Assistant handoff. No option attempts a real call.
3. In BooMyers, open **The Archives → The Production Office**, download the
   deterministic test fixture, choose the downloaded ZIP, and select **Import
   Prepared Adventures**. The browser's normal file picker is used.
4. Open **Adventure Library**, choose the named fixture, then choose
   **Play in Home Assistant**. The custom incoming-call screen is simulated;
   choose **Answer** to open the existing player or **Decline** to leave the
   adventure unstarted. Use **Enter Answer** to test the telephone keypad. The
   fixture answers and expected outcomes are in the separate
   [`ASSIGNMENT25_FIXTURE_ANSWER_SHEET.md`](ASSIGNMENT25_FIXTURE_ANSWER_SHEET.md).
5. On Adventure Information or Random Surprise, inspect all three destination
   cards. Linphone and landline choices are visibly marked as preview-only.
   To verify independent unavailable handling, run separate preview sessions
   with `--physical-state unavailable --linphone-state available` and with
   `--physical-state unavailable --linphone-state unavailable`; Home Assistant
   remains locally playable in both. Selecting a telephone option only displays
   a simulated delivery status; it cannot start Asterisk, register a SIP
   endpoint, or place a call. No Linksys or Linphone registration state is
   shown as real.
6. On a paused adventure, use **Resume Adventure** to review destination
   selection. Use the custom **Answer** and **Decline** buttons, then visit
   Control Room and export a support report.
7. Before starting a game, **The Telephone → Open Direct Dial Keypad** can
   exercise the local-only test dial. The server validates allowed codes and
   the shared engine handles them; this does not place a telephone call.
8. Close the browser. Return to the preview console and press **Ctrl+C**. Wait
   for the clean stop message before closing the console.

The preview creates a new temporary data directory for each run and deletes it
when the process closes normally. It is bound to `127.0.0.1`, has no connection
to the owner's Home Assistant data, audio library, Asterisk service, or phone,
removes provider API-key environment variables, and blocks Python external
HTTP requests. Its `8000` physical and `8002` Linphone values are simulations,
not proposed owner settings. It makes no paid requests, imports no external
audio, sends no notifications, and cannot originate a real call. It does not
replace authenticated Supervisor ingress, Windows owner acceptance, or
Android Companion App acceptance.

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

## Assignment 25B owner installation preflight

This is a checklist for a separately authorized owner installation only. No
owner configuration is available in this repository, and this work has not
verified installation readiness. Do not copy proposed values into the live
system without comparing them with the current installation and obtaining
owner approval.

**Configuration facts and proposals**

- `mystery_phone/config.yaml` keeps `dashboard_telephone_delivery_enabled`
  false by default. Keep it false until the matching add-on, Asterisk dialplan,
  Home Assistant automation/script, and media permissions have all been
  reviewed and backed up.
- The code uses `physical_telephone_extension: "8000"` as its compatibility
  default because the existing checked-in dialplan called `PJSIP/8000`. This is
  not verified owner configuration; confirm the actual existing PAP2/PJSIP
  endpoint and preserve its extension.
- `linphone_extension` is intentionally blank. Propose a separate local
  3–5 digit PJSIP extension only after inspecting the owner's `pjsip.conf`,
  endpoint naming, registration policy, codec policy, and existing dialplan.
  Do not assume `8001` or use the physical endpoint identity for Linphone.
  Choose a separate SIP username and strong password locally; never place
  credentials in this repository or frontend.
- The current source expects the existing `/media/asterisk/mystery_phone`
  playback path and an authenticated add-on delivery endpoint on local port
  `8765`; Supervisor ingress remains internal port `8766`. Do not expose
  Asterisk management, SIP, or add-on services publicly as a workaround.

**Before any approved installation, back up and verify restore access for:**

- Current BooMyers add-on options and version.
- Home Assistant `configuration.yaml`, `secrets.yaml`, the ordinary delivery
  automation, and the `Ring Mystery Phone` script.
- The complete Asterisk `extensions.conf` and PJSIP endpoint/registration
  configuration, including the existing physical telephone endpoint.
- The existing request-token/webhook relationships, stored locally without
  copying credential values into the repository or support reports.
- `/data` delivery/game state and `/media/asterisk/mystery_phone` prepared
  recordings according to the owner's existing backup policy.

**Owner checks (read-only until approval):**

- Confirm the installed BooMyers add-on version and whether it needs the
  Assignment 25B update; retain `/data` persistence and internal Supervisor
  ingress authentication.
- Confirm Asterisk and Home Assistant can reach the existing local add-on
  endpoints, and that Asterisk can read the validated prepared WAVs from
  `/media/asterisk/mystery_phone`. Do not change unrelated dashboards,
  Jellyfin, network storage, or Christmas automations.
- Confirm the existing physical endpoint remains the same and receives no
  calls when Linphone is selected. Confirm the new Linphone endpoint has its
  own extension and registration credentials and works with the Linksys
  unplugged.
- Confirm delivery requests use the same bearer authentication and selected
  endpoint allowlist, with no public AMI/ARI/SIP management port.
- Record endpoint reachability as unknown until an actual owner test observes
  it; repository configuration and simulated preview states are not hardware
  observations.

**Rollback:** disable `dashboard_telephone_delivery_enabled` first; stop the
ordinary delivery automation while restoring the backed-up add-on options,
Home Assistant automation/script, Asterisk dialplan, and PJSIP configuration.
Preserve the delivery journal, current gameplay state, and prepared media for
diagnosis. Do not remove a SIP identity or overwrite existing endpoint
configuration until the owner confirms the backup is restorable. Re-enable the
previous physical callback only after verifying its original settings. No
rollback or owner-system operation is run automatically.

## Assignment 25B owner acceptance (manual; never run automatically)

Each stage is an owner hardware acceptance task, not a development test.
Controlled tests and screenshots cannot substitute for these observations.

**Stage A — Windows preview:** run
`Run-Assignment25-MobilePreview.bat`; inspect the three destination cards,
custom Home Assistant incoming-call screen, local ringtone behavior, Answer,
Decline, existing player, unavailable/unknown states, and delivery report.
Confirm the prominent preview label and that no real call occurs.

**Stage B — Home Assistant visual player:** only after separately authorized
installation, test the actual Android Companion App with the Linksys unplugged.
Check incoming presentation, local audio, keypad, hints, replay, pause, and
resume.

**Stage C — Linphone with Linksys unplugged:** configure the independently
approved Linphone endpoint and verify actual registration. From Home Assistant,
select a prepared adventure and **Call My Mobile**. Verify real SIP ringing,
answer, prepared audio, DTMF, callbacks, and continuation. Record device and
network conditions; do not infer background or screen-locked reliability.

**Stage D — physical telephone:** reconnect the Linksys and verify its original
dial-code and callback path first. Then select a prepared adventure through
Home Assistant and **Ring the Landline**. Check actual ringing, answer, and
prepared playback without changing the existing endpoint identity.

**Stage E — transport switching:** pause one adventure and resume it on a
different available destination. Verify the same adventure and revision,
puzzle state, lives, and hints, with no story advancement or duplicate call.

**Stage F — unavailable destinations:** disconnect the Linksys, then separately
make Linphone unavailable. Verify precise status, no unintended call or silent
redirect, explicit alternative selection, and uninterrupted Home Assistant
visual gameplay.

**Stage G — optional Android background behavior:** separately observe
Linphone while backgrounded and screen-locked. Record actual results and
limitations; make no reliability claim without this device test.

## Assignment 25C — installed build status and owner checks

The approved priority is Home Assistant visual gameplay on mobile, the
existing Asterisk/Linksys telephone for traditional calls, optional Linphone,
and optional Tailscale. Nabu Casa remains the owner's existing authenticated
remote-access path; visual gameplay must not depend on the Linksys, Linphone,
or a VPN.

### Silent Test Mode (available; fixture-only)

Use the deterministic, non-spoiler fixture only:

1. Open the installed BooMyers panel and go to **Control Room**.
2. Select **Enable Silent Test Mode** and confirm the explicit warning. Verify
   the visible **SILENT TEST MODE IS ON** indicator.
3. Keep the Linksys unplugged. Select the non-spoiler visual test delivery.
   The custom incoming screen should open without audible browser ringing.
   Answer to enter the fixture, or Decline to leave it unstarted.
4. Select **Leave Silent Test Mode**. An unanswered test delivery is cancelled
   and its tagged notification is cleared; verify the visible mode indicator
   is gone. Add-on restart also resets this volatile mode to off.

The mode is bound to the fixture's verified revision and content hash. It
blocks telephone origination and local browser ringing, rejects activation
while an adventure is active or paused, and cannot select or activate
Christmas content. If owner-device notifications are enabled, it sends only
to the configured mobile app target using the separate low-importance
**BooMyers Silent Test** channel. Before the first test delivery, open Android
notification settings for Home Assistant and set that channel to **Silent**,
with sound and vibration off. The notification payload also requests no sound,
but Android channel settings remain authoritative. Do not test before the
channel is configured.

For a silent acceptance sequence requiring no headphones, Linksys, PAP2, or
audible playback: keep the physical telephone disconnected; import the
deterministic fixture; configure and silence the test channel as described
below; enable Silent Test Mode; send **Deliver Non-Spoiler Test Call**; verify
the silent notification or visual incoming screen; tap it if delivered; verify
the themed incoming screen appears without starting gameplay; then Decline and
verify that the fixture remains unplayed with no active adventure. Finally,
select **Leave Silent Test Mode** and confirm the visible mode indicator is
gone. If you choose Answer to test playback controls, end that test adventure
before enabling the mode again. This sequence tests visual routing, not Nabu
Casa delivery or Android background reliability.

### Companion App special calls and Guest Lockdown (implemented; device testing required)

Version 0.1.45 adds owner-only mobile dispatch, a spoiler-free private call
screen, and a downloadable mobile ringtone and emblem. **No real Android
notification, screen wake, image fetch, background delivery, or owner-device
acceptance has been verified.** Home Assistant accepting a request does not
prove that a phone received, opened, answered, or played it.

The add-on keeps `panel_admin: true`. Guest Lockdown does not grant Home
Assistant panel access: every person using the panel must already be authorized
by Home Assistant. Set `owner_ha_usernames` to the exact Home Assistant
usernames that should see owner controls and bypass the locked view. If the
owner list is empty or a device uses another account, the private screen can
still be unlocked with the optional `guest_lock_owner_pin`; leave that setting
empty to disable PIN unlock. Owner usernames and the PIN are local add-on
settings and must not be copied into reports or screenshots.

Special-call choices are deliberately limited to validated, published, and
explicitly active special revisions. Christmas specials also require their
separate readiness and arming checks. Unpublished, disabled, or
awaiting-publication events stay unavailable until their separate readiness
and activation steps are approved; automatic Christmas delivery stays
disabled. Special packages remain hidden from normal theme menus and Random
Surprise.

Before testing:

1. In the Home Assistant Companion App on the intended phone, grant
   notification permission and confirm that the app is connected to this
   Home Assistant instance. The Control Room can discover available
   `notify.mobile_app_*` services through Supervisor. If discovery is
   unavailable, enter the exact service name manually. Use one device service,
   not a group.
2. Add the owner's exact Home Assistant username to the add-on's
   `owner_ha_usernames` list. Keep `guest_lock_owner_pin` empty unless the owner
   needs the discreet on-device unlock option. The owner unlock is reached by
   tapping the BooMyers crest five times and entering the configured PIN.
3. Keep the existing `mystery_phone_automation.yaml` webhook setup and its
   callback safeguards unchanged. The new special-call path sends its
   notification directly through the explicitly selected Supervisor notify
   service; it does not replace the ordinary gameplay webhook workflow.
4. Save the add-on options and restart BooMyers. Do not enable telephone
   origination or test with the physical telephone.

The Control Room provides three modes:

- **Test Ring & Screen Only** sends the notification and stages an incoming
  screen without starting a game or playing story audio.
- **Test Tutorial Only** stages only the selected active, prepared special
  package for audio and keypad rehearsal; it does not start a main special.
- **Send Live Special Call** stages the selected main special and can include
  an optional lead-in tutorial. When the tutorial's success or failure ending
  finishes playing, the same private player automatically moves to the main
  special with fresh lives and stage numbering.

For an explicitly prepared two-package mobile call, import the reviewed
Operator Welcome & Tutorial as a non-Christmas special, then open **The Control
Room → Manage Non-Christmas Special Calls** and select **Activate for Special
Calls**. This publishes and activates only that validated revision; it remains
hidden from the ordinary library, theme menus, and Random Surprise. In **The
Christmas Eve** control room, publish the reviewed Christmas main package, run
**Run Spoiler-Free Soundcheck** with **Mobile Player**, and explicitly arm the
same revision after readiness passes. Mobile soundcheck and arming use local
Home Assistant playback and do not require enabling physical telephone
origination; keep `dashboard_telephone_delivery_enabled` false. Then choose
**Send Live Special Call**, select the activated tutorial as the lead-in and
the armed Christmas special as the main call, and leave Guest Lockdown enabled
for the private guest screen. The soundcheck plays generic operator test audio
only; it does not open or play Christmas story audio. Scheduled Christmas
delivery remains disabled.

Live dispatch enables Guest Lockdown by default. The owner may turn it off,
set a spoiler-free screen title and local automatic-unlock time, and preview
the guest view. Lock state is stored in `/data/special_event_lock.json`,
survives restarts, and expires at its configured time or when the owner turns
it off. While locked, non-owners see only the waiting, incoming, active-call,
or completion screen; other pages and catalogue/admin APIs are blocked. The
player has the telephone keypad, local recording controls, Hint, Recap,
Replay, and Pause/Resume. The private view does not expose package names,
themes, answers, or other catalogue entries.

The notification contains no adventure details. It uses a high-priority
`boomyers_incoming_call` channel, a fixed ingress link, and an **Answer Call**
action that opens BooMyers; Answer remains an explicit in-app choice. Supervisor
best-effort self-discovery fills in the fixed `/hassio/ingress/<slug>/` path.
If Supervisor is unavailable, enter that fixed path manually from the address
bar; never enter a temporary ingress session URL. A pending call is also shown
when the panel opens without its notification reference. Optional
**Also wake the screen automatically if unlocked** sends a Companion App
`command_webview` command and is off by default. Home Assistant acceptance is
not evidence of device delivery or successful waking. Uncertain sends are not
automatically repeated.

For Android sound setup, first set the Home Assistant app's battery use to
**Unrestricted**. Use **Download Mobile Ringtone** to save the looping WAV,
then copy it to the phone's Notifications or Ringtones folder. Send **Test
Ring & Screen Only** once to create the `boomyers_incoming_call` channel. In
Android notification settings for Home Assistant, assign the copied twin-bell
sound and vibration to that channel. Android controls notification permission,
channel sound, vibration, Do Not Disturb, and battery/background behavior.
When Companion App notifications are enabled, BooMyers suppresses its browser
ringtone to avoid double ringing.

Use **Download Call Emblem (PNG)** to save the crest. To show it in Android
notification banners, copy it to `/config/www/boomyers-emblem.png` and set the
optional image path to `/local/boomyers-emblem.png`. The image is omitted from
notifications when no valid `/local/...` path is configured. **Download
Ringtone Report** and **Download Ring Test Report** provide local diagnostics
if preparation or dispatch fails. Android channel setup and actual device
delivery still require owner testing.

### Verify the installed download correction

The root cause of the reported 502 was a package-relative fixture import used
by the standalone preview, while the production add-on loads the fixture as a
top-level module. The correction and production-image ingress smoke test are
in the development branch. They do not prove the owner's installed add-on is
fixed. After an explicitly approved update, retry **Download Deterministic
Test Fixture** from Android Companion App, Android Chrome, and Windows Chrome
against the installed add-on. Confirm the downloaded ZIP opens and passes the
normal import validation. Record each result separately; if any download
fails, export the support report and include the platform, local time, and
visible HTTP error without sharing credentials. A successful Windows preview
download is not a production acceptance result.

### Asterisk integration compatibility (blocked across the add-on boundary)

The [Asterisk add-on documentation](https://github.com/TECH7Fox/asterisk-hass-addons/blob/main/asterisk/DOCS.md)
states that default files are copied to the add-on's own configuration area,
custom files are linked only when directly inside its `custom` directory, and
an add-on-owned `startup.sh` can run before Asterisk starts. BooMyers has no
supported Supervisor API or permission to inspect, back up, validate, or
modify that separate add-on's protected configuration. The owner's installed
version and include support remain **unknown**; BooMyers updates do not update
the Asterisk dialplan, and no file is changed here.

The least disruptive supported direction is an owner-approved,
Asterisk-side updater using the documented `startup.sh` hook and a
versioned, root-level BooMyers include. It would need to preserve the existing
`extensions.conf`, fingerprint and back up the include and insertion point,
detect conflicts, validate before activation, support rollback, and avoid
restarting Asterisk during active calls. This cannot be safely delivered or
triggered from BooMyers under current add-on isolation. Do not replace or
re-merge the complete file; retain the current configuration and backups until
the owner approves an Asterisk-side integration and its installation workflow.

### Complete backup, restore, and token rotation

Before any upgrade, use a full Home Assistant backup and verify that it covers
the BooMyers add-on's protected `/data`, the Supervisor add-on options,
and separately mounted Asterisk media/configuration as appropriate. `/data`
contains prepared adventure revisions and catalogue data, game/history state,
delivery records, checkpoints, and application-managed audio; backing up only
the shared audio library is incomplete. Never reset or recreate valid data
during startup or migration.

Do not rotate the live request token during development. For a separately
approved coordinated rotation, first back up the BooMyers add-on options and
the Asterisk custom dialplan without putting token values in notes, shell
arguments, screenshots, or reports. Generate a replacement in a password
manager, update both BooMyers and the Asterisk-side consumer during one
maintenance window with telephone origination disabled, then verify the
authenticated no-call health path and confirm logs contain no token. If
coordination or verification fails, restore both matching backups; never leave
the two sides on different values. Keep the old value protected until
verification succeeds. The previously observed startup-log token exposure is in the separately
managed Asterisk configuration and cannot be changed from BooMyers. No live
token was rotated. The application does not log configured tokens, and its
support-report and notification failure tests verify that request tokens,
webhook IDs, API keys, and one-use notification references are redacted. A
coordinated rotation remains owner-approved maintenance only.
