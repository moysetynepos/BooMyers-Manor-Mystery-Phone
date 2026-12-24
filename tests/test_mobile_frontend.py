import json
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
JAVASCRIPT = (ROOT / "mystery_phone" / "boomyers.js").read_text(
    encoding="utf-8"
)
MAIN_HTML = (ROOT / "mystery_phone" / "boomyers.html").read_text(
    encoding="utf-8"
)
STYLESHEET = (ROOT / "mystery_phone" / "boomyers.css").read_text(
    encoding="utf-8"
)
ARCHIVE_HTML = (ROOT / "mystery_phone" / "audio_library.html").read_text(
    encoding="utf-8"
)
ARCHIVE_JAVASCRIPT = (ROOT / "mystery_phone" / "audio_library.js").read_text(
    encoding="utf-8"
)
GUEST_HTML = (ROOT / "mystery_phone" / "special-guest.html").read_text(
    encoding="utf-8"
)
GUEST_JAVASCRIPT = (ROOT / "mystery_phone" / "special-guest.js").read_text(
    encoding="utf-8"
)
GUEST_STYLESHEET = (ROOT / "mystery_phone" / "special-guest.css").read_text(
    encoding="utf-8"
)


def _function_source(name):
    start = re.search(
        rf"(?m)^  (?:async )?function {re.escape(name)}\(",
        JAVASCRIPT,
    )
    if not start:
        raise AssertionError(f"Could not find JavaScript function {name}.")
    following = re.search(
        r"(?m)^  (?:async )?function [A-Za-z_$][\w$]*\(",
        JAVASCRIPT[start.end():],
    )
    end = start.end() + following.start() if following else len(JAVASCRIPT)
    return JAVASCRIPT[start.start():end]


def _archive_function_source(name):
    start = re.search(
        rf"(?m)^(?:async )?function {re.escape(name)}\(",
        ARCHIVE_JAVASCRIPT,
    )
    if not start:
        raise AssertionError(f"Could not find Sound Archive function {name}.")
    following = re.search(
        r"(?m)^(?:async )?function [A-Za-z_$][\w$]*\(",
        ARCHIVE_JAVASCRIPT[start.end():],
    )
    end = start.end() + following.start() if following else len(ARCHIVE_JAVASCRIPT)
    return ARCHIVE_JAVASCRIPT[start.start():end]


def _guest_function_source(name):
    start = re.search(
        rf"(?m)^  (?:async )?function {re.escape(name)}\(",
        GUEST_JAVASCRIPT,
    )
    if not start:
        raise AssertionError(f"Could not find private-call function {name}.")
    following = re.search(
        r"(?m)^  (?:async )?function [A-Za-z_$][\w$]*\(",
        GUEST_JAVASCRIPT[start.end():],
    )
    end = start.end() + following.start() if following else len(GUEST_JAVASCRIPT)
    return GUEST_JAVASCRIPT[start.start():end]


class MobileFrontendTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required for path tests.")
    def test_fixed_panel_paths_detect_and_normalize_without_session_tokens(self):
        detect_match = re.search(
            r"(?ms)^  function detectIngressBase\(\) \{\n(.*?)^  \}",
            JAVASCRIPT,
        )
        self.assertIsNotNone(detect_match)
        functions = "\n".join(
            (
                _function_source("normalizeIngressBase"),
                "function detectIngressBase() {\n"
                + detect_match.group(1)
                + "\n}",
            )
        )
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const functionSource = __FUNCTION_SOURCE__;
function detect(parentPath, innerPath = "/") {
  const window = {
    parent: { location: { pathname: parentPath } },
    location: { pathname: innerPath },
  };
  const context = { window };
  vm.createContext(context);
  vm.runInContext(functionSource, context);
  return vm.runInContext("detectIngressBase()", context);
}
function normalize(path) {
  const context = {};
  vm.createContext(context);
  vm.runInContext(functionSource, context);
  return context.normalizeIngressBase(path);
}
assert.equal(detect("/7a3f9c1b_boomyers_mystery_phone/"), "/7a3f9c1b_boomyers_mystery_phone");
assert.equal(detect("/app/boomyers/"), "/app/boomyers");
assert.equal(detect("/", "/hassio/ingress/boomyers/"), "/hassio/ingress/boomyers/");
assert.equal(normalize("/addon/"), "/addon");
assert.equal(normalize("/app/addon/"), "/app/addon");
assert.equal(normalize("/hassio/ingress/addon"), "/hassio/ingress/addon/");
assert.equal(normalize("/hassio/ingress/addon/"), "/hassio/ingress/addon/");
for (const path of [
  "https://example.test/",
  "http://example.test/",
  "/api/hassio_ingress/session-token/",
  "/addon?token=x",
  "/addon#incoming",
  "/addon/../other",
  "/addon with-space",
]) {
  assert.equal(normalize(path), null);
}
"""
        source = source.replace("__FUNCTION_SOURCE__", json.dumps(functions))
        with tempfile.TemporaryDirectory(prefix="boomyers-node-test-") as directory:
            script_path = Path(directory) / "panel-path-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for startup tests.")
    def test_initial_pending_visual_delivery_routes_to_incoming_only_from_dashboard(self):
        render = _function_source("render")
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
async function check(initialHash, status, expectedPage, expectedHash) {
  const calls = [];
  const window = {
    location: { hash: initialHash },
    history: {
      replaceState(_state, _title, url) {
        const index = url.indexOf("#");
        window.location.hash = index < 0 ? "" : url.slice(index);
      },
    },
  };
  const context = {
    app: { replaceChildren() {} },
    window,
    state: null,
    currentPage: "dashboard",
    lastRenderedPage: null,
    pendingDelivery: null,
    busy: false,
    christmasTransport: "home_assistant",
    christmasPackageChoice: null,
    currentPageFromHash() {
      return { page: window.location.hash.slice(1) || "dashboard" };
    },
    stopRingtone() {},
    stopDeliveryPolling() {},
    showErrorPage(error) { throw error; },
  };
  context.loadState = async () => {
    context.state = {
      current_delivery: status ? { status } : null,
      christmas_readiness_transport: "home_assistant",
    };
    context.pendingDelivery = context.state.current_delivery;
  };
  for (const name of [
    "renderAdventureDetail", "renderDashboard", "renderTelephone",
    "renderDirectDialKeypad", "renderLibrary", "renderTheme", "renderSoundArchive",
    "renderProduction", "renderChristmas", "renderControlRoom", "renderArchives",
    "renderPlayer", "renderAnswerKeypad", "renderIncoming", "renderDelivery",
  ]) {
    context[name] = () => calls.push(name);
  }
  vm.createContext(context);
  vm.runInContext(`(${__RENDER__})()`, context);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(context.currentPage, expectedPage);
  assert.equal(window.location.hash, expectedHash);
  assert.deepEqual(calls, [expectedPage === "incoming" ? "renderIncoming" : `render${expectedPage[0].toUpperCase()}${expectedPage.slice(1)}`]);
}
(async () => {
  await check("", "visual_pending", "incoming", "#incoming");
  await check("#dashboard", "visual_pending", "incoming", "#incoming");
  await check("#telephone", "visual_pending", "telephone", "#telephone");
  await check("", null, "dashboard", "");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace("__RENDER__", render)
        with tempfile.TemporaryDirectory(prefix="boomyers-node-test-") as directory:
            script_path = Path(directory) / "startup-routing-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_ring_test_has_no_story_audio_and_guest_screen_has_no_catalogue(self):
        answer = _function_source("answerIncomingDelivery")
        self.assertIn("isRingOnlyTest(pendingDelivery)", answer)
        ring_branch = answer.split("if (isRingOnlyTest(pendingDelivery))", 1)[1]
        self.assertIn("setAudioSource(null)", ring_branch.split("return;", 1)[0])
        render = _function_source("render")
        self.assertIn('state?.current_delivery?.status === "visual_pending"', render)
        self.assertIn('"special_ring_test"', _function_source("isRingOnlyTest"))
        self.assertIn('if (!audio.paused) audio.pause()', _function_source("setAudioSource"))
        self.assertIn("Ring & call screen test succeeded", _function_source("renderIncoming"))
        self.assertIn("No story audio was played.", _function_source("renderIncoming"))
        self.assertIn("/<addon_slug>", JAVASCRIPT)
        self.assertIn("Modern Home Assistant uses /<addon_slug>", JAVASCRIPT)
        self.assertRegex(
            JAVASCRIPT,
            r'reportActionRow\(\s*button\(\s*"Download Ring Test Report"',
        )

        self.assertNotRegex(GUEST_HTML, r"<\s*select\b")
        self.assertNotRegex(GUEST_JAVASCRIPT, r"\b(?:window\.)?(?:alert|confirm|prompt)\s*\(")
        self.assertIn("dialog:not([open]) { display: none; }", GUEST_STYLESHEET)
        self.assertRegex(GUEST_STYLESHEET, r"\.application-dialog\[open\]\s*\{\s*display:\s*flex")
        for forbidden in ("adventure", "catalogue", "archive"):
            self.assertNotIn(forbidden, GUEST_HTML.lower())

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for private-call player tests.")
    def test_private_call_player_preserves_playback_and_lock_expiry(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
(async () => {
const audio = {
  paused: false, ended: false, currentTime: 9, src: "old-audio",
  loads: 0, plays: 0,
  load() { this.loads += 1; },
  play() { this.plays += 1; return Promise.resolve(); },
};
const callAudioElement = audio;
const audioPanel = { hidden: false };
const title = { textContent: "" };
const status = { textContent: "" };
const nextStep = { textContent: "" };
const progress = { textContent: "" };
const previewEnd = { hidden: false };
const completionMessage = { hidden: true };
const panels = {
  "#waiting-view": { hidden: false },
  "#incoming-view": { hidden: false },
  "#active-view": { hidden: false },
  "#completion-view": { hidden: false },
};
const controls = new Map();
const keypadButtons = [{ disabled: false }, { disabled: false }];
const keypad = { querySelectorAll: () => keypadButtons };
const timers = [];
let reloads = 0;
let playbackEvents = 0;
const context = {
  audio, audioPanel, title, status, nextStep, progress, previewEnd,
  completionMessage, keypad, busy: false, audioSource: "old-audio",
  completionAudioComplete: false, playbackCompletionPending: false,
  chainedHandoffPending: false, reloadAfterAudio: false,
  ringRestartTimer: null, ringStartPending: false, ringSource: "",
  call: { status: "active" },
  waitingView: panels["#waiting-view"],
  incomingView: panels["#incoming-view"],
  activeView: panels["#active-view"],
  completionView: panels["#completion-view"],
  window: {
    location: { reload() { reloads += 1; } },
    setTimeout(callback, delay) {
      timers.push({ callback, delay });
      return timers.length;
    },
    clearTimeout() {},
  },
  document: {
    querySelector(selector) {
      if (panels[selector]) return panels[selector];
      if (!controls.has(selector)) controls.set(selector, { hidden: false, disabled: false });
      return controls.get(selector);
    },
  },
  show(view) {
    panels["#waiting-view"].hidden = view !== "waiting";
    panels["#incoming-view"].hidden = view !== "incoming";
    panels["#active-view"].hidden = view !== "active";
    panels["#completion-view"].hidden = view !== "completion";
  },
  showNotice(text) { context.notice = text; },
  startRingtone() { context.ringtoneStarts = (context.ringtoneStarts || 0) + 1; },
  stopRingtone() {},
  recordPlayback() { playbackEvents += 1; },
  fetch: async () => ({ status: 409 }),
};
vm.createContext(context);
vm.runInContext(
  __FUNCTIONS__,
  context,
  { timeout: 1000 },
);
context.render({
  status: "active",
  call: { audio_url: "new-audio", stage_number: 1, stage_count: 2, lives_left: 3 },
});
assert.equal(audio.src, "old-audio");
assert.equal(audio.loads, 0);
assert.equal(context.audioPanel.hidden, false);

audio.paused = true;
context.render({
  status: "paused",
  call: { audio_url: "new-audio", stage_number: 1, stage_count: 2, lives_left: 3 },
});
assert.equal(audio.src, "new-audio");
assert.equal(audio.loads, 1);
assert.equal(controls.get("#clear-answer").disabled, true);
assert.equal(controls.get("#submit-answer").disabled, true);
assert.equal(controls.get("#replay-call").disabled, true);
assert.equal(controls.get("#hint-call").disabled, true);
assert.equal(controls.get("#recap-call").disabled, true);
assert.ok(keypadButtons.every((button) => button.disabled));
assert.equal(controls.get("#resume-call").disabled, false);

audio.currentTime = 14;
context.setCallAudio("new-audio", true);
assert.equal(audio.currentTime, 0);
assert.equal(audio.plays, 1);

context.render({ status: "completion", call: { audio_url: "ending-audio" } });
assert.equal(context.completionMessage.hidden, true);
assert.equal(context.audioPanel.hidden, false);
audio.ended = true;
context.completionAudioComplete = true;
context.render({ status: "completion", call: { audio_url: "ending-audio" } });
assert.equal(context.completionMessage.hidden, false);
audio.paused = false;
audio.ended = false;
context.playbackCompletionPending = true;
context.chainedHandoffPending = true;
context.render({ status: "completion", call: { audio_url: "ending-audio" } });
assert.equal(nextStep.textContent, "What to do next: Keep listening until the call finishes.");
context.playbackCompletionPending = false;
context.chainedHandoffPending = false;

context.notice = "Keep this warning";
context.render({ status: "incoming", call: {} });
assert.equal(context.notice, "Keep this warning");
audio.paused = false;
audio.ended = false;
await context.refresh();
assert.equal(context.reloadAfterAudio, true);
assert.equal(reloads, 0);
context.handleCallAudioEnded();
assert.equal(reloads, 1);
assert.equal(playbackEvents, 0);

context.call = { status: "incoming" };
context.handleRingtoneEnded();
context.handleRingtoneEnded();
assert.equal(timers.length, 1);
assert.equal(timers[0].delay, 1700);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        functions = "\n".join(
            _guest_function_source(name)
            for name in (
                "setCallAudio",
                "setPuzzleControlsEnabled",
                "render",
                "refresh",
                "handleCallAudioEnded",
                "handleRingtoneEnded",
            )
        )
        source = source.replace("__FUNCTIONS__", json.dumps(functions))
        with tempfile.TemporaryDirectory(prefix="boomyers-private-player-") as directory:
            script_path = Path(directory) / "private-player-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for private-call player tests.")
    def test_paused_guest_call_allows_resume_only(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
(async () => {
const requests = [];
const context = {
  busy: false,
  call: { status: "paused", call: { state_version: "paused-state" } },
  request: async (path, body) => {
    requests.push({ path, body });
    return { audio_url: "api/boomyers/audio/0123456789abcdef0123456789abcdef" };
  },
  actionId: () => "abcdef0123456789abcdef0123456789",
  setCallAudio() {},
  refresh: async () => {},
  render() {},
  showNotice() {},
};
vm.createContext(context);
vm.runInContext(__FUNCTION__, context, { timeout: 1000 });
await context.performAction("hint");
await context.performAction("answer", { answer: "1234" });
assert.equal(requests.length, 0);
await context.performAction("resume");
assert.equal(requests.length, 1);
assert.equal(requests[0].path, "api/boomyers/guest-action");
assert.equal(requests[0].body.action, "resume");
assert.equal(requests[0].body.state_version, "paused-state");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__FUNCTION__", json.dumps(_guest_function_source("performAction"))
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-paused-actions-") as directory:
            script_path = Path(directory) / "paused-actions-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for private-call player tests.")
    def test_private_call_notices_persist_and_completed_playback_can_retry(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const { URL } = require("node:url");
(async () => {
const token = "0123456789abcdef0123456789abcdef";
const notice = { hidden: true, textContent: "" };
const timers = [];
let requestCount = 0;
const context = {
  callNotice: notice,
  noticeTimer: null,
  completedPlaybackTokens: new Set(),
  URL,
  audioSource: `api/boomyers/audio/${token}`,
  call: { status: "completion" },
  playbackCompletionPending: false,
  chainedHandoffPending: false,
  reloadAfterAudio: false,
  window: {
    location: { href: "https://example.test/hassio/ingress/addon/" },
    setTimeout(callback, delay) {
      timers.push({ callback, delay });
      return timers.length;
    },
    clearTimeout() {},
  },
  request: async () => {
    requestCount += 1;
    if (requestCount === 1) throw new Error("temporary network issue");
    return { chained_handoff: false };
  },
  refresh: async () => {},
  showNotice(text) { context.lastNotice = text; },
  setCallAudio() {},
};
vm.createContext(context);
vm.runInContext(__FUNCTIONS__, context, { timeout: 1000 });
context.showNotice("Tap Play above to listen.", true);
assert.equal(notice.hidden, false);
assert.equal(context.noticeTimer, null);
assert.equal(timers.length, 0);
context.clearNotice();
assert.equal(notice.hidden, true);

await context.recordPlayback("completed");
assert.equal(context.completedPlaybackTokens.has(token), false);
await context.recordPlayback("completed");
assert.equal(context.completedPlaybackTokens.has(token), true);
assert.equal(requestCount, 2);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        record_playback = _guest_function_source("recordPlayback").split(
            '\n  document.querySelector("#answer-call")', 1
        )[0]
        functions = "\n".join((
            _guest_function_source("showNotice"),
            _guest_function_source("clearNotice"),
            record_playback,
        ))
        source = source.replace("__FUNCTIONS__", json.dumps(functions))
        with tempfile.TemporaryDirectory(prefix="boomyers-playback-retry-") as directory:
            script_path = Path(directory) / "playback-retry-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_private_call_audio_is_outside_active_view_and_ring_gap_is_not_looped(self):
        audio_panel = re.search(
            r'<section id="audio-panel".*?</section>',
            GUEST_HTML,
            re.DOTALL,
        )
        active_view = GUEST_HTML.index('<section id="active-view"')
        self.assertIsNotNone(audio_panel)
        self.assertLess(audio_panel.start(), active_view)
        self.assertNotRegex(GUEST_HTML, r'<audio[^>]*id="ringtone"[^>]*\bloop\b')
        self.assertIn('audio.addEventListener("ended", handleCallAudioEnded)', GUEST_JAVASCRIPT)
        self.assertIn("window.setTimeout(() => {", _guest_function_source("handleRingtoneEnded"))
        self.assertIn("}, 1700);", _guest_function_source("handleRingtoneEnded"))

    def test_special_dispatch_choices_and_owner_copy_are_fresh_and_safe(self):
        choose_package = _function_source("chooseSpecialPackage")
        self.assertIn(
            'await api("api/boomyers/special-dispatch/adventures")',
            choose_package,
        )
        self.assertIn("item.status || \"Active special\"", _function_source("specialPackageLabel"))
        dispatch = _function_source("sendSpecialRingTest")
        self.assertIn("Number.isFinite(unlockDate.getTime())", dispatch)
        self.assertIn(
            "Choose a different package for the lead-in tutorial and the main call.",
            dispatch,
        )
        self.assertIn(
            'specialLiveLockTitle.trim()\n            || "BooMyers Manor Exchange"',
            dispatch,
        )
        self.assertIn(
            'return "No lead-in (optional)"',
            _function_source("specialPackageLabel"),
        )
        guest_lock_controls = _function_source("renderGuestLockControls")
        self.assertIn(
            'titleInput.value.trim() || "BooMyers Manor Exchange"',
            guest_lock_controls,
        )
        self.assertIn("Number.isFinite(unlockDate.getTime())", guest_lock_controls)
        self.assertIn('card("Special call mobile dispatch", null)', JAVASCRIPT)
        self.assertIn(
            "The special call was declined. What to do next:",
            _function_source("declineIncomingDelivery"),
        )
        self.assertRegex(
            JAVASCRIPT,
            r'reportActionRow\(\s*button\(\s*"Download Ring Test Report"',
        )
        answer_actions = GUEST_HTML.split(
            '<div class="answer-actions">', 1
        )[1].split("</div>", 1)[0]
        self.assertLess(
            answer_actions.index('id="clear-answer"'),
            answer_actions.index('id="submit-answer"'),
        )
        self.assertIn('audio.addEventListener("play", () => {\n    clearNotice();', GUEST_JAVASCRIPT)

    def test_mobile_control_room_shortcuts_downloads_and_waiting_prompt(self):
        load_state = _function_source("loadState")
        control_room = _function_source("renderControlRoom")
        guest_lock_controls = _function_source("renderGuestLockControls")

        self.assertIn(
            "if (!specialRingService && state.owner_mobile_notification_service)",
            load_state,
        )
        self.assertIn('["owner_mobile_notification_service", "Use Owner Phone"]', control_room)
        self.assertIn('["partner_mobile_notification_service", "Use Partner Phone"]', control_room)
        self.assertIn("specialRingService = service", control_room)
        self.assertIn("render();", control_room)
        self.assertRegex(
            control_room,
            r'button\(\s*"Download Mobile Ringtone",\s*"button-secondary button-wide",\s*\(\) => downloadFile\(\s*"api/boomyers/mobile-ringtone\.wav",\s*"boomyers-mobile-ringtone\.wav"',
        )
        self.assertRegex(
            control_room,
            r'button\(\s*"Download Call Emblem \(PNG\)",\s*"button-secondary button-wide",\s*\(\) => downloadFile\(\s*"api/boomyers/mobile-call-emblem\.png",\s*"boomyers-emblem\.png"',
        )
        self.assertIn(
            'downloadFile("api/boomyers/mobile-ringtone/report", "boomyers-ringtone-report.txt")',
            control_room,
        )
        self.assertIn(
            "Notification and Ring volumes are turned up and Do Not Disturb is off",
            control_room,
        )
        self.assertIn(
            "If the Home Assistant app saves the downloaded file ending in .bin, rename it to .wav (or .png for the emblem), or download it in Chrome.",
            control_room,
        )
        self.assertIn("Owner controls are unavailable. What to do next:", guest_lock_controls)
        self.assertNotIn(
            '} What to do next: Add this Home Assistant username',
            guest_lock_controls,
        )
        self.assertIn('node("div", "guest-lock-actions")', guest_lock_controls)
        self.assertIn("overflow-wrap: normal", STYLESHEET)
        self.assertIn("word-break: normal", STYLESHEET)
        self.assertEqual(
            GUEST_HTML.count("What to do next: Keep this screen open while you wait."),
            1,
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for mobile state tests.")
    def test_load_state_prefills_configured_owner_service_without_overwriting_input(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const serverState = {
  current_delivery: null,
  owner_mobile_notification_service: "",
  owner_mobile_notification_image_url: "",
};
const context = {
  state: null,
  ownerControlsAvailable: false,
  pendingDelivery: null,
  specialRingService: "",
  specialCallImageLoaded: false,
  specialCallImageUrl: "",
  async api() { return serverState; },
};
vm.createContext(context);
vm.runInContext(__LOAD_STATE__, context);
(async () => {
  await context.loadState();
  assert.equal(context.specialRingService, "");
  serverState.owner_mobile_notification_service = "notify.mobile_app_pixel_10_pro";
  await context.loadState();
  assert.equal(context.specialRingService, "notify.mobile_app_pixel_10_pro");
  context.specialRingService = "notify.mobile_app_manually_selected";
  await context.loadState();
  assert.equal(context.specialRingService, "notify.mobile_app_manually_selected");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__LOAD_STATE__",
            json.dumps(_function_source("loadState")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-mobile-state-") as directory:
            script_path = Path(directory) / "mobile-state-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for application state tests.")
    def test_notification_boot_state_prefills_owner_services_without_overwriting_user_values(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const context = {
  state: null,
  ownerControlsAvailable: false,
  specialRingService: "",
  specialCallImageLoaded: false,
  specialCallImageUrl: "",
};
vm.createContext(context);
vm.runInContext(__UPDATE_APPLICATION_STATE__, context);
context.updateApplicationState({
  owner_controls_available: true,
  owner_mobile_notification_service: "notify.mobile_app_pixel_10_pro",
  owner_mobile_notification_image_url: "/local/boomyers-emblem.png",
});
assert.equal(context.ownerControlsAvailable, true);
assert.equal(context.specialRingService, "notify.mobile_app_pixel_10_pro");
assert.equal(context.specialCallImageUrl, "/local/boomyers-emblem.png");
assert.equal(context.specialCallImageLoaded, true);

context.specialRingService = "notify.mobile_app_manually_selected";
context.specialCallImageUrl = "/local/manually-selected.png";
context.updateApplicationState({
  owner_controls_available: false,
  owner_mobile_notification_service: "notify.mobile_app_new_owner_phone",
  owner_mobile_notification_image_url: "/local/new-emblem.png",
});
assert.equal(context.ownerControlsAvailable, false);
assert.equal(context.specialRingService, "notify.mobile_app_manually_selected");
assert.equal(context.specialCallImageUrl, "/local/manually-selected.png");
"""
        source = source.replace(
            "__UPDATE_APPLICATION_STATE__",
            json.dumps(_function_source("updateApplicationState")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-notification-state-") as directory:
            script_path = Path(directory) / "notification-state-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for notification action tests.")
    def test_notification_decline_action_redeems_then_declines_without_answering(self):
        open_reference = _function_source("openNotificationReference").split(
            "\n  currentPage = currentPageFromHash().page;", 1
        )[0]
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const calls = [];
const notices = [];
const context = {
  busy: false,
  currentPage: "incoming",
  pendingDelivery: null,
  incomingNotificationError: "",
  window: { history: { replaceState() {} } },
  async api(path) {
    calls.push(path);
    if (path === "api/boomyers/notifications/open") {
      return {
        state: { active_adventure: null },
        delivery: {
          delivery_id: "delivery-1",
          attempt_id: "attempt-1",
          status: "visual_pending",
          purpose: "special_ring_test",
          special_call_mode: "test_ring_only",
        },
      };
    }
    if (path === "api/boomyers/deliveries/decline") {
      return {
        state: { active_adventure: null },
        delivery: {
          delivery_id: "delivery-1",
          attempt_id: "attempt-1",
          status: "cancelled",
          purpose: "special_ring_test",
          special_call_mode: "test_ring_only",
        },
      };
    }
    throw new Error(`Unexpected API path: ${path}`);
  },
  updateApplicationState() {},
  formatErrorForDisplay(error) { return error.message; },
  isRingOnlyTest(delivery) { return delivery?.purpose === "special_ring_test"; },
  setAudioSource() {},
  stopRingtone() {},
  notify(message, type) { notices.push({ message, type }); },
  render() {},
};
vm.createContext(context);
vm.runInContext(__FUNCTIONS__, context);
(async () => {
  await context.openNotificationReference("a".repeat(43), true);
  assert.deepEqual(calls, [
    "api/boomyers/notifications/open",
    "api/boomyers/deliveries/decline",
  ]);
  assert.equal(context.pendingDelivery.status, "cancelled");
  assert.equal(context.currentPage, "control-room");
  assert.match(notices.at(-1).message, /The test was declined/);
  assert.equal(context.busy, false);

  calls.length = 0;
  notices.length = 0;
  context.api = async (path) => {
    calls.push(path);
    throw new Error("This notification is no longer available.");
  };
  await context.openNotificationReference("b".repeat(43), true);
  assert.deepEqual(calls, ["api/boomyers/notifications/open"]);
  assert.equal(context.pendingDelivery, null);
  assert.match(context.incomingNotificationError, /No adventure was started/);
  assert.equal(notices.at(-1).type, "warning");

  calls.length = 0;
  notices.length = 0;
  context.api = async (path) => {
    calls.push(path);
    if (path !== "api/boomyers/notifications/open") {
      throw new Error(`Unexpected API path: ${path}`);
    }
    return {
      state: { active_adventure: null },
      delivery: {
        delivery_id: "delivery-2",
        attempt_id: "attempt-2",
        status: "ring_test_completed",
        purpose: "special_ring_test",
        special_call_mode: "test_ring_only",
      },
    };
  };
  await context.openNotificationReference("c".repeat(43), true);
  assert.deepEqual(calls, ["api/boomyers/notifications/open"]);
  assert.equal(context.pendingDelivery.status, "ring_test_completed");
  assert.equal(notices.at(-1).type, "warning");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__FUNCTIONS__",
            json.dumps("\n".join((
                open_reference,
                _function_source("declineIncomingDelivery"),
            ))),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-notification-decline-") as directory:
            script_path = Path(directory) / "notification-decline-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            'notificationLink?.url.searchParams.get("action")',
            JAVASCRIPT,
        )
        self.assertIn(
            "notificationAction === \"decline\"",
            JAVASCRIPT,
        )
        self.assertIn(
            "if (declineAfterOpen && pendingDelivery?.status === \"visual_pending\")",
            open_reference,
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for guest notification tests.")
    def test_guest_decline_notification_is_redeemed_before_initial_refresh(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor() {
    this.listeners = {};
    this.children = [];
    this.hidden = false;
    this.paused = true;
    this.ended = false;
    this.currentTime = 0;
    this.textContent = "";
    this.playCount = 0;
  }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  append(...items) { this.children.push(...items); }
  setAttribute() {}
  pause() { this.paused = true; }
  load() {}
  play() {
    this.playCount += 1;
    this.paused = false;
    return Promise.resolve();
  }
}
const selectors = [
  ".crest", "#call-title", "#call-status", "#call-next-step",
  "#waiting-view", "#incoming-view", "#active-view", "#completion-view",
  "#completion-message", "#call-progress", "#answer-code",
  "#telephone-keypad", "#audio-panel", "#call-audio", "#call-notice",
  "#ringtone", "#owner-dialog", "#owner-form", "#owner-pin",
  "#owner-message", "#preview-end", "#answer-call", "#submit-answer",
  "#clear-answer", "#replay-call", "#hint-call", "#recap-call",
  "#pause-call", "#resume-call", "#owner-cancel",
];
const elements = new Map(selectors.map((selector) => [selector, new Element()]));
const events = [];
const timeoutDelays = [];
const token = "a".repeat(43);
const parentWindow = {
  location: {
    href: `https://ha.example/boomyers_mystery_phone?external_auth=1&notification_ref=${token}&action=decline#panel`,
    pathname: "/boomyers_mystery_phone",
  },
  history: {
    state: { panel: "sidebar" },
    replaceState(state, title, url) {
      events.push({ type: "parent-replace", state, title, url });
    },
  },
};
const window = {
  location: {
    href: "https://ha.example/api/hassio_ingress/session-token/",
    pathname: "/api/hassio_ingress/session-token/",
    reload() { events.push("reload"); },
  },
  parent: parentWindow,
  history: {
    replaceState(state, title, url) {
      events.push({ type: "replace", state, title, url });
    },
  },
  setTimeout(callback, delay) {
    timeoutDelays.push(delay);
    return timeoutDelays.length;
  },
  clearTimeout() {},
  setInterval(callback) { return 1; },
};
let ringtone = elements.get("#ringtone");
const context = {
  window,
  URL,
  document: {
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, new Element());
      return elements.get(selector);
    },
    createElement() { return new Element(); },
  },
  async fetch(path, options = {}) {
    const body = options.body ? JSON.parse(options.body) : null;
    events.push({ type: "fetch", path, method: options.method || "GET", body });
    if (path === "api/boomyers/guest-decline") {
      events.push({ type: "decline-response" });
      return {
        ok: true, status: 200,
        async json() {
          return {
            status: "declined",
            message: "The incoming call was declined.",
            next_action: "Keep this screen open while you wait for the next call.",
          };
        },
      };
    }
    if (path === "api/boomyers/guest-state") {
      return {
        ok: true, status: 200,
        async json() {
          return { status: "waiting", title: "BooMyers Manor", call: { status: "waiting" } };
        },
      };
    }
    throw new Error(`Unexpected request: ${path}`);
  },
};
vm.createContext(context);
vm.runInContext(__SCRIPT__, context);
(async () => {
  for (let attempt = 0; attempt < 8; attempt += 1) await Promise.resolve();
  const replacement = events.find((event) => event.type === "replace");
  assert.equal(replacement, undefined, "the inner ingress URL should not be rewritten");
  const parentReplacement = events.find((event) => event.type === "parent-replace");
  assert.equal(parentReplacement.type, "parent-replace");
  assert.deepEqual(parentReplacement.state, { panel: "sidebar" });
  assert.equal(parentReplacement.title, "");
  assert.equal(parentReplacement.url, "/boomyers_mystery_phone?external_auth=1#panel");
  const requests = events.filter((event) => event.type === "fetch");
  assert.deepEqual(requests.map((event) => event.path), [
    "api/boomyers/guest-decline",
    "api/boomyers/guest-state",
  ]);
  assert.equal(requests[0].body.reference, token);
  assert.ok(
    events.findIndex((event) => event.type === "decline-response")
      < events.findIndex((event) => event.path === "api/boomyers/guest-state"),
  );
  assert.equal(elements.get("#call-notice").textContent, "The incoming call was declined.");
  assert.equal(elements.get("#call-notice").hidden, false);
  assert.ok(timeoutDelays.includes(6000));
  assert.equal(ringtone.playCount, 0);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace("__SCRIPT__", json.dumps(GUEST_JAVASCRIPT))
        with tempfile.TemporaryDirectory(prefix="boomyers-guest-decline-") as directory:
            script_path = Path(directory) / "guest-decline-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for notification boot tests.")
    def test_notification_startup_does_not_render_before_reference_open_finishes(self):
        startup = JAVASCRIPT.split(
            "  function findNotificationLink() {",
            1,
        )[1].split("\n})();", 1)[0]
        startup = "  function findNotificationLink() {" + startup
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const events = [];
let resolveOpen;
const token = "a".repeat(43);
const parentWindow = {
  location: {
    href: `https://ha.example/0ad961d6_boomyers_mystery_phone?external_auth=1&notification_ref=${token}&action=decline#panel`,
    pathname: "/0ad961d6_boomyers_mystery_phone",
  },
  history: {
    state: { panel: "sidebar" },
    replaceState(state, title, url) {
      events.push({ type: "parent-replace", state, title, url });
    },
  },
};
const context = {
  URL,
  window: {
    location: {
      href: "https://ha.example/api/hassio_ingress/session-token/",
      pathname: "/api/hassio_ingress/session-token/",
    },
    parent: parentWindow,
    history: {
      replaceState(state, title, url) {
        events.push({ type: "inner-replace", state, title, url });
      },
    },
  },
  currentPageFromHash() { return { page: "dashboard" }; },
  async openNotificationReference(reference, decline) {
    events.push({ type: "open", reference, decline });
    await new Promise((resolve) => { resolveOpen = resolve; });
    events.push("open-complete");
  },
  render() { events.push("render"); },
  loadState() { events.push("loadState"); },
};
vm.createContext(context);
vm.runInContext(__STARTUP__, context);
assert.deepEqual(JSON.parse(JSON.stringify(events.slice(0, 3))), [
  {
    type: "parent-replace",
    state: { panel: "sidebar" },
    title: "",
    url: `/0ad961d6_boomyers_mystery_phone?external_auth=1#panel`,
  },
  {
    type: "inner-replace",
    state: { page: "incoming" },
    title: "",
    url: "/api/hassio_ingress/session-token/#incoming",
  },
  { type: "open", reference: token, decline: true },
]);
assert.equal(events.includes("render"), false);
assert.equal(events.includes("loadState"), false);
resolveOpen();
setImmediate(() => {
  assert.equal(events.at(-1), "open-complete");
  assert.equal(events.includes("render"), false);
  assert.equal(events.includes("loadState"), false);
});
"""
        source = source.replace(
            "__STARTUP__",
            json.dumps("  currentPage = currentPageFromHash().page;" + startup),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-notification-boot-") as directory:
            script_path = Path(directory) / "notification-boot-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_owner_non_christmas_special_management_uses_confirmation_dialog(self):
        controls = _function_source("renderManagedSpecialEvents")
        activate = _function_source("confirmActivateManagedSpecial")
        deactivate = _function_source("confirmDeactivateManagedSpecial")
        self.assertIn("if (!ownerControlsAvailable) return null", controls)
        self.assertLess(
            controls.index("if (drawer.open === managedSpecialEventsOpen) return;"),
            controls.index("void refreshManagedSpecialEvents();"),
        )
        self.assertIn(
            "ownerControlsAvailable = state?.owner_controls_available === true",
            _function_source("loadState"),
        )
        self.assertIn(
            "state.owner_controls_available = ownerControlsAvailable",
            _function_source("updateApplicationState"),
        )
        self.assertIn('api("api/boomyers/special-events")', JAVASCRIPT)
        self.assertIn(
            'api("api/boomyers/special-events/activate"',
            activate,
        )
        self.assertIn(
            'api("api/boomyers/special-events/deactivate"',
            deactivate,
        )
        self.assertIn('"Activate for Special Calls"', activate)
        self.assertIn('"Deactivate"', deactivate)
        self.assertIn("confirmAction({", activate)
        self.assertIn("confirmAction({", deactivate)
        self.assertIn("active_for_dispatch", controls)
        self.assertNotIn("if (!drawer.open) return drawer", controls)
        self.assertIn("Loading validated local specials…", controls)
        self.assertIn("button button-primary button-wide", controls)
        self.assertIn("button button-danger button-wide", controls)
        self.assertIn("specialTutorialId === item.adventure_id", deactivate)
        self.assertIn("specialTutorialId = \"\"", deactivate)
        self.assertIn("specialMainId === item.adventure_id", deactivate)
        self.assertIn("specialMainId = \"\"", deactivate)
        self.assertNotRegex(JAVASCRIPT, r"\b(?:window\.)?confirm\s*\(")
        self.assertNotRegex(
            JAVASCRIPT,
            r"document\.createElement\(\s*['\"]select['\"]\s*\)",
        )

    def test_published_christmas_direct_launch_is_owner_gated_and_navigates_to_player(self):
        packages = _function_source("publishedChristmasPackages")
        starts = _function_source("renderPublishedChristmasDirectStarts")
        direct_start = _function_source("startChristmasDirect")
        library = _function_source("drawLibrary")
        christmas = _function_source("renderChristmas")
        self.assertIn("if (!ownerControlsAvailable) return []", packages)
        self.assertIn('item.publication_status === "published"', packages)
        self.assertIn("item.enabled === true", packages)
        self.assertIn("renderPublishedChristmasDirectStarts()", library)
        self.assertIn('"Start Adventure"', starts)
        self.assertIn('"Play Now in The Telephone"', christmas)
        self.assertIn(
            'api("api/boomyers/christmas/start-direct"',
            direct_start,
        )
        self.assertIn('currentPage = "player"', direct_start)
        self.assertIn('window.history.pushState({ page: "player" }', direct_start)
        self.assertIn('control.textContent = "Starting…"', direct_start)
        self.assertIn('control.removeAttribute("aria-busy")', direct_start)
        self.assertIn("formatErrorForDisplay(error)", direct_start)
        self.assertNotRegex(direct_start, r"\b(?:alert|confirm|prompt)\s*\(")

    def test_christmas_readiness_tracks_selected_mobile_transport(self):
        choose_package = _function_source("chooseChristmasPackage")
        confirm_arm = _function_source("confirmArmChristmas")
        render_christmas = _function_source("renderChristmas")
        update_state = _function_source("updateApplicationState")
        self.assertIn("transport: christmasTransport", choose_package)
        self.assertIn("transport: christmasTransport", confirm_arm)
        self.assertIn("owner_controls_available", update_state)
        self.assertIn("does not require enabling physical telephone origination", render_christmas)
        self.assertIn(
            'christmasTransport === "home_assistant"',
            render_christmas,
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for UI tests.")
    def test_christmas_screen_inspects_auto_discovered_unpublished_package(self):
        render_christmas = _function_source("renderChristmas")
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const buttons = [];
function element(label = "") {
  return {
    label,
    children: [],
    append(...items) { this.children.push(...items); },
    setAttribute() {},
  };
}
const context = {
  app: element(),
  busy: false,
  ownerControlsAvailable: false,
  christmasPackageChoice: null,
  christmasSoundcheck: null,
  christmasTransport: "home_assistant",
  renderChristmasSource: __FUNCTION_SOURCE__,
  state: {
    christmas_readiness: {
      adventure_id: "christmas-eve-save-santa",
      revision: 1,
      checks: {
        package_present: true,
        integrity_valid: true,
        audio_ready: true,
        reviews_approved: true,
        published_enabled: false,
        transport_safety_ready: true,
        rehearsal_complete: false,
      },
      packages: [{
        adventure_id: "christmas-eve-save-santa",
        revision: 1,
        publication_status: "awaiting_explicit_publication",
        enabled: false,
      }],
      ready: false,
      armed: false,
    },
    active_adventure: null,
    current_delivery: null,
    silent_test_mode: false,
    delivery_destinations: {
      home_assistant: { available: true, enabled: true },
      linphone: { enabled: false },
      physical_telephone: { enabled: false },
    },
  },
  publishedChristmasPackages() { return []; },
  sectionHeading(_icon, title) { return element(title); },
  card(title) { return element(title); },
  node(_tag, _className, text) { return element(text); },
  svgIcon(name) { return element(name); },
  button(label, _className, _action, options = {}) {
    const result = element(label);
    result.disabled = options.disabled === true;
    buttons.push(result);
    return result;
  },
};
vm.createContext(context);
vm.runInContext(`(${context.renderChristmasSource})()`, context);
function textOf(item) {
  return [item.label, ...item.children.flatMap(textOf)].join(" ");
}
const rendered = textOf(context.app);
assert.ok(rendered.includes("Selected package revision 1."));
assert.ok(!rendered.includes("No Christmas special package is available to inspect."));
assert.ok(buttons.some((item) => item.label === "Publish Special Package" && !item.disabled));
assert.ok(buttons.some((item) => item.label === "Run Spoiler-Free Soundcheck" && item.disabled));
"""
        source = source.replace(
            "__FUNCTION_SOURCE__",
            json.dumps(render_christmas),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-node-test-") as directory:
            script_path = Path(directory) / "christmas-readiness-ui-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_sound_archive_is_compact_and_uses_safe_custom_controls(self):
        self.assertIn("Browse recordings", ARCHIVE_HTML)
        self.assertIn("More filters", ARCHIVE_HTML)
        self.assertIn("Import &amp; Transfer Tools", ARCHIVE_HTML)
        self.assertIn("Delete Unused Disabled (0)", ARCHIVE_HTML)
        self.assertIn("Approve & Enable", ARCHIVE_JAVASCRIPT)
        self.assertIn("Delete Permanently", ARCHIVE_JAVASCRIPT)
        self.assertIn("Telephone-quality preview", ARCHIVE_HTML)
        self.assertIn("Edit name, tags &amp; mixing settings", ARCHIVE_HTML)
        self.assertIn("Technical details, original master &amp; licence", ARCHIVE_HTML)
        technical_drawer = ARCHIVE_HTML.split(
            '<summary>Technical details, original master &amp; licence</summary>',
            1,
        )[1].split("</details>", 1)[0]
        self.assertIn(">Save Changes</button>", technical_drawer)
        preparation_drawer = ARCHIVE_HTML.split(
            "Audio Preparation &amp; Voice Tools",
            1,
        )[1].split('<details class="archive-tools-drawer">', 1)[0]
        self.assertIn("Prepare audio collections", preparation_drawer)
        self.assertIn("Prepare reusable Operator speech", preparation_drawer)
        self.assertIn("eligible_recordings", ARCHIVE_JAVASCRIPT)
        self.assertIn("Waiting for review", ARCHIVE_JAVASCRIPT)
        self.assertIn("not used by any saved adventure", ARCHIVE_JAVASCRIPT)
        self.assertIn(".deletion-preview-list", STYLESHEET)
        self.assertIn(".deletion-preview-id", STYLESHEET)
        self.assertIn("#b69a61", STYLESHEET)
        self.assertIn("#100e0c", STYLESHEET)
        self.assertIn("#e9dfc9", STYLESHEET)
        bulk_delete_handler = ARCHIVE_JAVASCRIPT.split(
            'byId("delete-unused-button").addEventListener("click",',
            1,
        )[1].split("function renderCollectionPlan", 1)[0]
        self.assertNotIn(
            "await Promise.all([refreshAssets(), refreshDeletionSummary()]);",
            bulk_delete_handler,
        )
        self.assertLess(
            ARCHIVE_HTML.index("Export Sound Archive Catalogue (JSON)"),
            ARCHIVE_HTML.index("Browse recordings"),
        )
        self.assertIn(
            'id="download-catalogue-button" class="button button-secondary" href="../api/audio-library/catalogue.json" download="boomyers-sound-archive-catalogue.json" rel="noopener"',
            ARCHIVE_HTML,
        )
        self.assertIn('id="view-catalogue-button"', ARCHIVE_HTML)
        self.assertIn('id="view-attributions-button"', ARCHIVE_HTML)
        self.assertIn(
            'id="download-attributions-button" class="button button-secondary" href="../api/attributions.csv" download="audio-library-attributions.csv" rel="noopener"',
            ARCHIVE_HTML,
        )
        self.assertIn('class="application-dialog"', ARCHIVE_HTML)
        self.assertIn('byId("view-catalogue-button").addEventListener', ARCHIVE_JAVASCRIPT)
        self.assertIn('byId("view-attributions-button").addEventListener', ARCHIVE_JAVASCRIPT)
        self.assertIn('"api/audio-library/catalogue.json"', ARCHIVE_JAVASCRIPT)
        self.assertIn('"api/attributions.csv"', ARCHIVE_JAVASCRIPT)
        self.assertIn("function downloadServerFile(path, filename)", ARCHIVE_JAVASCRIPT)
        archive_download = _archive_function_source("downloadServerFile")
        self.assertIn("fetch(ingressUrl(path)", archive_download)
        self.assertIn('credentials: "same-origin"', archive_download)
        self.assertIn("if (!response.ok)", archive_download)
        self.assertIn("await response.blob()", archive_download)
        self.assertIn("new Blob([responseBlob], { type: contentType })", archive_download)
        self.assertIn("URL.createObjectURL(blob)", archive_download)
        self.assertIn(
            "window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000)",
            archive_download,
        )
        self.assertIn("HTTP ${response.status}", archive_download)
        self.assertIn('link.rel = "noopener"', ARCHIVE_JAVASCRIPT)
        self.assertIn('link.hidden = true', ARCHIVE_JAVASCRIPT)
        self.assertIn("link.click()", ARCHIVE_JAVASCRIPT)
        self.assertIn('link.remove()', ARCHIVE_JAVASCRIPT)
        self.assertIn("textarea.readOnly = true", ARCHIVE_JAVASCRIPT)
        self.assertIn('makeAction("Copy"', ARCHIVE_JAVASCRIPT)
        self.assertIn('makeAction("Select All"', ARCHIVE_JAVASCRIPT)
        self.assertLess(
            ARCHIVE_HTML.index("Import &amp; Transfer Tools"),
            ARCHIVE_HTML.index("Bulk transfer from Windows"),
        )
        self.assertNotRegex(
            ARCHIVE_JAVASCRIPT,
            r"\b(?:window\.)?(?:alert|confirm|prompt)\s*\(",
        )
        self.assertNotRegex(ARCHIVE_HTML, r"<\s*select\b")
        self.assertIn('data-archive-picker', ARCHIVE_HTML)
        self.assertIn('querySelectorAll("[data-archive-picker]")', ARCHIVE_JAVASCRIPT)
        self.assertIn('archiveIcon(icon, 22)', ARCHIVE_JAVASCRIPT)
        self.assertIn('dialog-current-badge', ARCHIVE_JAVASCRIPT)
        section_order = [
            '["dashboard", "Main Dashboard", "home"]',
            '["telephone", "The Telephone", "phone"]',
            '["library", "Adventure Library", "library"]',
            '["sound-archive", "The Sound Archive", "waveform"]',
            '["production", "The Production Office", "package"]',
            '["christmas", "Christmas Eve", "gift"]',
            '["control-room", "The Control Room", "settings"]',
        ]
        positions = [ARCHIVE_JAVASCRIPT.index(item) for item in section_order]
        self.assertEqual(positions, sorted(positions))
        self.assertRegex(STYLESHEET, r"\.dialog-option\s*\{[^}]*text-decoration:\s*none")
        self.assertNotRegex(
            ARCHIVE_JAVASCRIPT,
            r"(?<!\.)\.\s*options\b|\.selectedOptions\b|\bnew\s+Option\b",
        )
        load_collections = ARCHIVE_JAVASCRIPT.split(
            "async function loadCollections()",
            1,
        )[1].split("\nfunction ", 1)[0]
        self.assertIn('fillOptions(picker, collections)', load_collections)
        self.assertIn(
            'setCustomSelectValue(picker, [String(collections[0].id)])',
            load_collections,
        )
        self.assertIn("if (picker.value) await refreshCollectionPlan()", load_collections)
        self.assertNotRegex(
            "\n".join((JAVASCRIPT, ARCHIVE_JAVASCRIPT)),
            r"\b(?:alert|confirm|prompt)\s*\(",
        )
        self.assertIn("dialog:not([open])", STYLESHEET)
        self.assertRegex(STYLESHEET, r"\.application-dialog\[open\]\s*\{[^}]*display:\s*flex")
        self.assertNotRegex(
            STYLESHEET,
            r"\.application-dialog:not\(\[open\]\)\s*\{",
        )
        self.assertIn("position: sticky", STYLESHEET)
        self.assertIn("overflow-wrap: anywhere", STYLESHEET)
        self.assertIn("word-break: break-word", STYLESHEET)
        self.assertIn("phrase-asset-id", JAVASCRIPT)
        self.assertRegex(
            STYLESHEET,
            r"\.phrase-review-list\s*\{[^}]*padding-bottom:\s*20px[^}]*overflow:\s*visible",
        )
        self.assertRegex(
            STYLESHEET,
            r"\.phrase-review-list \.availability-note\s*\{"
            r"[^}]*margin-bottom:\s*10px[^}]*padding-bottom:\s*16px",
        )

    def test_frontend_downloads_use_authenticated_blob_exports_and_safe_controls(self):
        frontend = "\n".join((
            JAVASCRIPT,
            ARCHIVE_JAVASCRIPT,
            MAIN_HTML,
            ARCHIVE_HTML,
        ))
        for download_source in (
            _function_source("downloadFile"),
            _archive_function_source("downloadServerFile"),
        ):
            self.assertIn("fetch(", download_source)
            self.assertIn("if (!response.ok)", download_source)
            self.assertIn("await response.blob()", download_source)
            self.assertIn("new Blob([responseBlob], { type: contentType })", download_source)
            self.assertIn("URL.createObjectURL(blob)", download_source)
            self.assertRegex(
                download_source,
                r"window\.setTimeout\(\(\) => URL\.revokeObjectURL\(objectUrl\),\s*60_000\)",
            )
            self.assertNotRegex(
                download_source,
                r"finally\s*\{[^}]*URL\.revokeObjectURL",
            )
            self.assertRegex(download_source, r"HTTP \$\{response\.status\}")
        self.assertRegex(
            _function_source("downloadLink"),
            r"if \(!filename\.toLowerCase\(\)\.endsWith\(\"\.zip\"\)\)",
        )
        self.assertNotRegex(
            frontend,
            r"<\s*select\b|document\.createElement\(\s*['\"]select['\"]\s*\)",
        )
        self.assertNotRegex(
            frontend,
            r"\b(?:window\.)?(?:alert|confirm|prompt)\s*\(",
        )
        self.assertIn("dialog:not([open]) { display: none; }", STYLESHEET)
        self.assertIn("#b69a61", STYLESHEET)
        self.assertRegex(
            STYLESHEET,
            r"\.review-bulk-message\s*\{[^}]*overflow-wrap:\s*anywhere",
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_sound_archive_exports_render_copyable_dialog_controls_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.attributes = {};
    this.handlers = {};
    this.className = "";
    this.textContent = "";
    this.value = "";
    this.open = false;
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  click() { this.clicked = true; }
  remove() {
    this.removed = true;
    body.children = body.children.filter((child) => child !== this);
  }
  focus() { this.focused = true; }
  select() { this.selected = true; }
  setSelectionRange(start, end) { this.selectionRange = [start, end]; }
  showModal() { this.open = true; }
  close() { this.open = false; }
}
const elements = new Map();
const archiveDialog = new Element("dialog");
const downloads = [];
const body = new Element("body");
const appendToBody = body.append.bind(body);
body.append = (...items) => {
  downloads.push(...items);
  appendToBody(...items);
};
const requests = [];
const fetchCalls = [];
const objectUrls = [];
const revokedUrls = [];
const timers = [];
let copied = "";
let blockClipboard = true;
let copyCommandSucceeds = true;
let copyCommands = 0;
let clipboardCalls = 0;
let downloadHttpStatus = 200;
let downloadMimeType = "application/json";
class TestBlob {
  constructor(parts, options = {}) {
    this.parts = parts;
    this.type = options.type || "";
  }
}
const urlApi = URL;
urlApi.createObjectURL = (blob) => {
  objectUrls.push(blob);
  return `blob:archive-${objectUrls.length}`;
};
urlApi.revokeObjectURL = (url) => revokedUrls.push(url);
const context = {
  document: {
    body,
    createElement: (tagName) => new Element(tagName),
    execCommand(command) {
      copyCommands += 1;
      const textarea = elements.get("archive-dialog-content")?.children[0];
      assert.equal(textarea.focused, true);
      assert.equal(textarea.selected, true);
      assert.deepEqual(textarea.selectionRange, [0, textarea.value.length]);
      if (command === "copy" && copyCommandSucceeds && textarea) {
        copied = textarea.value;
      }
      return command === "copy" && copyCommandSucceeds;
    },
  },
  Blob: TestBlob,
  URL: urlApi,
  window: {
    location: {
      href: "https://home.example/api/hassio_ingress/abcdefghijklmnopqrstuvwx/sound-archive/",
    },
    setTimeout(callback, delay) {
      timers.push({ callback, delay });
      return timers.length;
    },
  },
  navigator: {
    clipboard: {
      async writeText(text) {
        clipboardCalls += 1;
        if (blockClipboard) throw new Error("Clipboard permission denied.");
        copied = text;
      },
    },
  },
  archiveDialog,
  byId(id) {
    if (!elements.has(id)) elements.set(id, new Element("div"));
    return elements.get(id);
  },
  setArchiveDialogIcon() {},
  async fetch(url, options) {
    fetchCalls.push({ url, options });
    return {
      ok: downloadHttpStatus >= 200 && downloadHttpStatus < 300,
      status: downloadHttpStatus,
      headers: { get: () => downloadMimeType },
      async blob() {
        return { type: downloadMimeType, payload: "archive export" };
      },
    };
  },
  async request(path) {
    requests.push(path);
    if (path === "api/audio-library/catalogue.json") {
      return { schema_version: 1, recordings: [{ asset_id: "shared.clock.chime" }] };
    }
    return "asset_id,title\nshared.clock.chime,Clock Chime\n";
  },
  showStatus(message, isError) {
    context.status = { message, isError };
  },
};
vm.createContext(context);
for (const source of [
  __ARCHIVE_DIALOG__,
  __INGRESS_URL__,
  __DOWNLOAD_SERVER_FILE__,
  __BIND_SERVER_DOWNLOAD__,
  __VIEW_TEXT_EXPORT__,
  __VIEW_CATALOGUE__,
  __VIEW_ATTRIBUTIONS__,
]) {
  vm.runInContext(source, context);
}
(async () => {
  context.bindServerDownload(
    "download-catalogue-button",
    "api/audio-library/catalogue.json",
    "boomyers-sound-archive-catalogue.json",
  );
  let defaultPrevented = false;
  await context.byId("download-catalogue-button").handlers.click({
    preventDefault() { defaultPrevented = true; },
  });
  assert.equal(defaultPrevented, true);
  assert.equal(downloads.length, 1);
  assert.equal(downloads[0].href, "blob:archive-1");
  assert.equal(downloads[0].download, "boomyers-sound-archive-catalogue.json");
  assert.equal(downloads[0].rel, "noopener");
  assert.equal(downloads[0].hidden, true);
  assert.equal(downloads[0].clicked, true);
  assert.equal(downloads[0].removed, true);
  assert.equal(body.children.length, 0);
  assert.match(fetchCalls[0].url, /\/api\/hassio_ingress\/abcdefghijklmnopqrstuvwx\/api\/audio-library\/catalogue\.json$/);
  assert.equal(fetchCalls[0].options.credentials, "same-origin");
  assert.equal(fetchCalls[0].options.cache, "no-store");
  assert.equal(objectUrls[0].type, "application/json");
  assert.deepEqual(timers.map((timer) => timer.delay), [60_000]);
  assert.deepEqual(revokedUrls, []);
  timers[0].callback();
  assert.deepEqual(revokedUrls, ["blob:archive-1"]);

  downloadMimeType = "text/csv";
  context.bindServerDownload(
    "download-attributions-button",
    "api/attributions.csv",
    "audio-library-attributions.csv",
  );
  await context.byId("download-attributions-button").handlers.click({
    preventDefault() {},
  });
  assert.equal(downloads[1].href, "blob:archive-2");
  assert.equal(downloads[1].download, "audio-library-attributions.csv");
  assert.equal(objectUrls[1].type, "text/csv");

  downloadHttpStatus = 503;
  await context.byId("download-attributions-button").handlers.click({
    preventDefault() {},
  });
  assert.equal(context.status.isError, true);
  assert.match(context.status.message, /HTTP 503/);
  assert.equal(downloads.length, 2);

  await context.viewCatalogueExport();
  assert.equal(requests[0], "api/audio-library/catalogue.json");
  assert.equal(context.byId("archive-dialog-title").textContent, "Sound Archive Catalogue");
  const content = context.byId("archive-dialog-content");
  const textarea = content.children.find((child) => child.tagName === "textarea");
  assert.equal(textarea.readOnly, true);
  assert.match(textarea.value, /"asset_id": "shared\.clock\.chime"/);
  const actions = context.byId("archive-dialog-actions").children;
  assert.deepEqual(actions.map((button) => button.textContent), ["Copy", "Select All", "Close"]);
  const archiveCopy = actions[0].handlers.click();
  assert.equal(copyCommands, 1);
  assert.equal(clipboardCalls, 0);
  await archiveCopy;
  assert.equal(copied, textarea.value);
  assert.equal(textarea.focused, true);
  assert.equal(textarea.selected, true);
  assert.deepEqual(textarea.selectionRange, [0, textarea.value.length]);
  assert.equal(
    context.byId("archive-dialog-content").children[1].textContent,
    "Sound Archive catalogue JSON copied to the clipboard.",
  );
  actions[1].handlers.click();
  assert.equal(textarea.selected, true);

  actions[2].handlers.click();
  await context.viewAttributionExport();
  assert.equal(requests[1], "api/attributions.csv");
  assert.equal(context.byId("archive-dialog-title").textContent, "Sound Archive Attribution Report");
  const csv = context.byId("archive-dialog-content").children
    .find((child) => child.tagName === "textarea");
  assert.equal(csv.readOnly, true);
  assert.match(csv.value, /^asset_id,title/m);
  copyCommandSucceeds = false;
  blockClipboard = true;
  const copyButton = context.byId("archive-dialog-actions").children[0];
  await copyButton.handlers.click();
  assert.equal(csv.selected, true);
  assert.equal(copyCommands, 2);
  assert.equal(clipboardCalls, 1);
  assert.match(
    context.byId("archive-dialog-content").children[1].textContent,
    /Automatic copying is unavailable/,
  );
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__ARCHIVE_DIALOG__",
            json.dumps(_archive_function_source("openTextExportDialog")),
        )
        source = source.replace(
            "__INGRESS_URL__",
            json.dumps(_archive_function_source("ingressUrl")),
        )
        source = source.replace(
            "__DOWNLOAD_SERVER_FILE__",
            json.dumps(_archive_function_source("downloadServerFile")),
        )
        source = source.replace(
            "__BIND_SERVER_DOWNLOAD__",
            json.dumps(_archive_function_source("bindServerDownload")),
        )
        source = source.replace(
            "__VIEW_TEXT_EXPORT__",
            json.dumps(_archive_function_source("viewTextExport")),
        )
        source = source.replace(
            "__VIEW_CATALOGUE__",
            json.dumps(_archive_function_source("viewCatalogueExport")),
        )
        source = source.replace(
            "__VIEW_ATTRIBUTIONS__",
            json.dumps(_archive_function_source("viewAttributionExport")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-archive-export-") as directory:
            script_path = Path(directory) / "archive-export-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_direct_dial_screen_renders_themed_keypad_and_uses_local_action(self):
        render = _function_source("renderDirectDialKeypad")
        submit = _function_source("submitDirectDialCode")
        self.assertIn(
            'for (const key of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"])',
            render,
        )
        self.assertIn('directDialDraft || "----"', render)
        self.assertIn('"aria-live", "polite"', render)
        self.assertIn('button("Backspace"', render)
        self.assertIn('button("Clear"', render)
        self.assertIn('"Dial Code"', render)
        self.assertIn('"dial-keypad": renderDirectDialKeypad', JAVASCRIPT)
        self.assertIn('if (["active", "paused"].includes(active?.status))', render)
        self.assertIn('"Return to Mobile Player"', render)
        self.assertNotIn('state?.transport === "physical_in_flight"', render)
        self.assertIn('api("api/boomyers/test-dial"', submit)
        self.assertIn('currentPage = "player"', submit)
        self.assertNotIn("api/boomyers/deliveries", submit)
        self.assertIn(".telephone-keypad", STYLESHEET)
        self.assertIn(".telephone-grid .keypad-key", STYLESHEET)
        self.assertIn("border-radius: 18px", STYLESHEET)
        self.assertNotRegex(
            JAVASCRIPT,
            r"<\s*select\b|document\.createElement\(\s*['\"]select['\"]\s*\)",
        )
        self.assertNotRegex(
            JAVASCRIPT,
            r"\bwindow\.(?:alert|confirm|prompt)\s*\(",
        )

    def test_phrase_workflows_default_to_flash_and_use_no_native_selects(self):
        self.assertIn('card("Record Voice Phrases"', JAVASCRIPT)
        self.assertIn('"Pre-recorded only"', JAVASCRIPT)
        self.assertIn('"Mix (recommended)"', JAVASCRIPT)
        self.assertIn('"New recordings only"', JAVASCRIPT)
        self.assertIn('tts_model: "gemini-3.8-flash-tts"', JAVASCRIPT)
        self.assertNotIn("Flash-Lite", JAVASCRIPT)
        self.assertIn("api/batch-production/phrase-batches/plan", JAVASCRIPT)
        self.assertIn("api/batch-production/phrase-batches/jobs", JAVASCRIPT)
        self.assertNotRegex(
            JAVASCRIPT,
            r"<\s*select\b|document\.createElement\(\s*['\"]select['\"]\s*\)",
        )

    def test_production_office_is_compact_and_plain_english(self):
        production = _function_source("renderProduction")
        story = _function_source("renderBatchProduction")
        phrases = _function_source("renderReusableVoicePhraseCard")
        self.assertIn('card("Produce a Story"', story)
        self.assertIn('card("Record Voice Phrases"', phrases)
        self.assertLess(production.index("renderBatchProduction()"), production.index("renderReusableVoicePhraseCard()"))
        self.assertLess(production.index("renderReusableVoicePhraseCard()"), production.index("More Tools & Exports"))
        self.assertLess(
            production.index("renderReusableVoicePhraseCard()"),
            production.index("renderSoundEffectsCard()"),
        )
        self.assertLess(
            production.index("renderSoundEffectsCard()"),
            production.index("More Tools & Exports"),
        )
        for retired in (
            "Audition Operator Voice",
            "Mock Run",
            "Offline mock rehearsal",
            "Download Deterministic Test Fixture",
            'card("Prepared library"',
            "3.8 Flash-Lite",
            "Authored-Script Audio Production",
            "Create Network-Free Phrase Plan",
            "Create Network-Free Plan",
            "Hard request ceiling",
            "Start Approved Phrase Batch",
            "The operating-system file picker is used only to select files.",
        ):
            self.assertNotIn(retired, JAVASCRIPT)
        self.assertIn('"Voice quality: 3.8 Flash"', story)
        self.assertIn('"Voice quality: 3.8 Flash"', phrases)
        self.assertIn('production.character_tts_model ||= "gemini-3.8-flash-tts"', JAVASCRIPT)
        self.assertIn('production.operator_tts_model ||= "gemini-3.8-flash-tts"', JAVASCRIPT)
        self.assertIn("batch.phrases", _function_source("createVoicePhrasePlan"))
        self.assertIn("Start Story Production", story)
        self.assertIn("Recent Story Jobs", story)
        self.assertIn("Recent story job", story)
        self.assertIn("View Review Report", story)
        self.assertIn("viewJsonReport", story)
        self.assertIn("Remaining work", story)
        self.assertIn("Completed / cached", story)
        self.assertIn("Requests used", story)
        self.assertIn("Import Saved Package", story)
        self.assertIn("More Tools & Exports", production)
        self.assertIn("Export Adventure & Puzzle History (JSON)", production)
        self.assertIn("Import Story Package", production)
        self.assertIn("512 MiB", production)
        self.assertNotIn("64 MiB", production)
        self.assertIn("View planned phrases", phrases)
        self.assertIn("buildPhraseReviewDrawer(job)", phrases)
        review_drawer = _function_source("buildReviewDrawer")
        self.assertIn('"Select all visible"', review_drawer)
        self.assertIn('"Clear selection"', review_drawer)
        self.assertIn('"Delete Selected"', review_drawer)
        self.assertIn("Show reviewed items", review_drawer)
        self.assertIn("`Review ${label} (${active.length} left)`", review_drawer)
        refresh_review_drawer = _function_source("refreshReviewDrawerInPlace")
        self.assertIn("const wasOpen = existing.open", refresh_review_drawer)
        self.assertIn("existing.open = wasOpen", refresh_review_drawer)
        self.assertIn("window.scrollTo(previousScrollX, previousScrollY)", refresh_review_drawer)
        self.assertIn("existing.replaceChildren", refresh_review_drawer)
        deletion_dialog = _function_source("confirmReviewDeletion")
        self.assertIn("setDialog", deletion_dialog)
        self.assertIn("Delete permanently", deletion_dialog)
        self.assertIn("item.asset_id", deletion_dialog)
        self.assertNotRegex(deletion_dialog, r"\bconfirm\s*\(")
        delete_review_assets = _function_source("deleteReviewAssets")
        self.assertIn('method: "DELETE"', delete_review_assets)
        self.assertIn('action: "dismiss_deleted"', delete_review_assets)
        self.assertIn("successful.map((item) => item.asset_id)", delete_review_assets)
        self.assertLess(
            phrases.index("Approve up to ${voicePhraseBatchPlan.request_count}"),
            phrases.index("View planned phrases"),
        )
        self.assertLess(
            phrases.index("Request limit"),
            phrases.index("Start Recording Batch"),
        )
        self.assertLess(
            phrases.index("Start Recording Batch"),
            phrases.index("View planned phrases"),
        )
        self.assertIn("buildPhraseReviewDrawer(job)", phrases)
        self.assertIn(
            'return runBatchReviewAction("phrases", "accept", [item]);',
            _function_source("approveVoicePhrase"),
        )
        self.assertIn(
            "expected_metadata_revisions",
            _function_source("runBatchReviewAction"),
        )
        self.assertIn('overflow-wrap: anywhere', STYLESHEET)
        self.assertIn('word-break: break-word', STYLESHEET)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_sound_effect_card_renders_plan_approval_and_report_controls_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
  }
  append(...items) { this.children.push(...items); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener() {}
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
const app = new Element("main");
const apiCalls = [];
const context = {
  app,
  state: {
    production_office: {
      elevenlabs_api_key_configured: true,
      sfx_provider_execution_enabled: true,
    },
  },
  sfxBatchFile: { name: "effects.json" },
  sfxBatchPlan: {
    effect_count: 1,
    request_count: 1,
    billable_request_count: 1,
    skipped_count: 0,
    invalid_count: 0,
    estimated_elevenlabs_credits: 200,
    plan_hash: "abcdef0123456789".repeat(4),
    items: [{
      effect_index: 0,
      title: "Sleigh Bells",
      asset_id: "custom.sfx.sleigh_bells",
      status: "pending",
    }],
    validation_errors: [],
  },
  sfxBatchJob: null,
  sfxBatchError: "",
  sfxBatchRestoreError: "",
  sfxBatchBusy: false,
  sfxBatchJobsLoaded: true,
  createSfxBatchPlan: () => {},
  startSfxBatch: () => {},
  refreshSfxBatchJob: () => {},
  approveSfxAsset: () => {},
  disableSfxAsset: () => {},
  cancelSfxBatch: () => {},
  recoverSfxBatch: () => {},
  buildSfxReviewDrawer: (job) => {
    const drawer = new Element("details", "review-queue-drawer");
    for (const item of job.items || []) {
      const quality = item.quality?.status
        ? ` · quality: ${item.quality.status}`
        : "";
      if (item.approval_status) {
        drawer.append(new Element(
          "p",
          "muted-copy",
          `Archive approval: ${item.approval_status}${quality}`,
        ));
      } else if (quality) {
        drawer.append(new Element("p", "muted-copy", `Telephone quality${quality}`));
      }
      if (item.audio_endpoint) {
        drawer.append(new Element("audio", "operator-audition-player"));
      }
      if (item.enabled !== true && item.status === "disabled" && item.enable_endpoint) {
        const enable = new Element("button", "", "Enable");
        enable.action = () => context.enableSfxAsset(item);
        drawer.append(enable);
      }
      const hardFailure = [
        "clipping",
        "clipping_review",
        "silent_or_near_silent",
        "silent_or_near_silent_review",
        "failed",
        "failed_review",
        "invalid",
        "invalid_review",
        "unplayable",
        "unplayable_review",
      ].includes(item.quality?.status);
      if (item.can_approve && !hardFailure) {
        drawer.append(new Element("button", "", "Approve & Clear"));
      } else if (
        item.approval_status === "needs_review"
        || item.status === "needs_review"
        || hardFailure
      ) {
        drawer.append(new Element(
          "p",
          "availability-note",
          "This recording has not passed the required approval checks. It stays in the list for deletion or retry.",
        ));
      }
    }
    return drawer;
  },
  api: async (path, options = {}) => {
    apiCalls.push({ path, options });
    if (path.endsWith("/enable")) return { enabled: true };
    return { job_id: "a".repeat(32), status: "completed", items: [] };
  },
  rememberSfxBatchJob: (job) => { context.sfxBatchJob = job; },
  renderProduction: () => {},
  formatErrorForDisplay: (_error, fallback) => fallback,
  card: (title) => new Element("section", "surface-card", title),
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  jsonFilePicker: (title) => new Element("div", "file-picker", title),
  button: (label, className, action, options = {}) => {
    const element = new Element("button", className, label);
    element.disabled = Boolean(options.disabled);
    element.action = action;
    return element;
  },
  statusRow: (label, value) => new Element("div", "status-row", `${label}: ${value}`),
  downloadLink: (label, path, filename) => new Element("a", "download", label),
  reportActionRow: (download, path, title) => {
    const row = new Element("div", "report-actions");
    row.append(download, new Element("button", "button-secondary", "View Report"));
    return row;
  },
};
vm.runInNewContext(__SFX_RENDER__, context);
vm.runInNewContext(__SFX_ENABLE__, context);
vm.runInNewContext("renderSoundEffectsCard()", context);
const labels = walk(app).map((element) => element.textContent);
assert(labels.includes("Create Sound Effects"));
assert(labels.includes("Check Sound Effects (Free)"));
assert(labels.some((label) => label.includes("Free-tier-compatible MP3 format")));
assert(labels.includes("Approve up to 1 ElevenLabs sound-effect requests."));
assert(labels.includes("Estimated ElevenLabs credits: 200"));
assert(labels.includes("Request limit"));
assert(labels.includes("View planned effects (1)"));
assert(labels.includes("Download Sound Effects Plan Report"));
assert(labels.includes("View Report"));
assert(!walk(app).some((element) => element.tagName === "select"));

context.sfxBatchPlan = {
  effect_count: 1,
  request_count: 0,
  billable_request_count: 0,
  skipped_count: 0,
  invalid_count: 1,
  estimated_elevenlabs_credits: 0,
  plan_hash: "abcdef0123456789".repeat(4),
  items: [{
    effect_index: 0,
    title: "Bad Effect",
    status: "invalid",
    errors: ["Invalid title."],
  }],
  validation_errors: ["Invalid title."],
};
context.app = new Element("main");
vm.runInNewContext("renderSoundEffectsCard()", context);
assert(!walk(context.app).some((element) => (
  element.textContent.includes("No new requests are needed")
)));

context.sfxBatchPlan = null;
context.state.production_office.elevenlabs_api_key_configured = false;
context.state.production_office.sfx_provider_execution_enabled = false;
context.app = new Element("main");
vm.runInNewContext("renderSoundEffectsCard()", context);
const noKeyLabels = walk(context.app).map((element) => element.textContent);
assert(noKeyLabels.some((label) => (
  label.includes("BooMyers Mystery Phone → Configuration")
)));
assert(!noKeyLabels.some((label) => (
  label.includes("BooMyers Manor Mystery Phone")
)));

context.state.production_office.elevenlabs_api_key_configured = true;
context.state.production_office.sfx_provider_execution_enabled = true;
context.sfxBatchJob = {
  job_id: "a".repeat(32),
  status: "needs_review",
  total_items: 1,
  requests_counted: 1,
  hard_request_limit: 1,
  estimated_elevenlabs_credits: 200,
  report_available: false,
  items: [{
    effect_index: 0,
    title: "Quiet Ambience",
    asset_id: "custom.ambience.quiet_ambience",
    status: "needs_review",
    enabled: false,
    can_approve: true,
    metadata_revision: 1,
    revision: 1,
    approval_status: "needs_review",
    quality: { status: "ambience_review" },
    audio_endpoint: "api/assets/custom.ambience.quiet_ambience/telephone",
  }],
};
context.app = new Element("main");
vm.runInNewContext("renderSoundEffectsCard()", context);
const softReviewElements = walk(context.app);
const softReviewLabels = softReviewElements.map((element) => element.textContent);
assert(softReviewLabels.includes("Status: needs_review"));
assert(softReviewLabels.some((label) => (
  label.includes("Archive approval: needs_review · quality: ambience_review")
)));
assert(softReviewLabels.includes("Approve & Clear"));
assert(softReviewElements.some((element) => element.tagName === "audio"));

context.sfxBatchJob.items = [
  {
    effect_index: 0,
    title: "Pending Gust",
    asset_id: "custom.ambience.pending_gust",
    status: "pending",
    can_approve: false,
  },
  {
    effect_index: 1,
    title: "Rate Limited Rain",
    asset_id: "custom.ambience.rate_limited_rain",
    status: "rate_limited",
    can_approve: false,
  },
];
context.app = new Element("main");
vm.runInNewContext("renderSoundEffectsCard()", context);
const unsavedLabels = walk(context.app).map((element) => element.textContent);
assert(!unsavedLabels.some((label) => (
  label.includes("has not passed the required approval checks")
)));

context.sfxBatchJob.items = [{
  effect_index: 0,
  title: "Approved Bell",
  asset_id: "custom.sfx.approved_bell",
  status: "disabled",
  enabled: false,
  can_approve: false,
  approval_status: "approved",
  revision: 1,
  metadata_revision: 7,
  enable_endpoint: "api/assets/custom.sfx.approved_bell/enable",
}];
context.app = new Element("main");
vm.runInNewContext("renderSoundEffectsCard()", context);
const disabledElements = walk(context.app);
const disabledLabels = disabledElements.map((element) => element.textContent);
assert(disabledLabels.includes("Enable"));
assert(!disabledLabels.some((label) => (
  label.includes("has not passed the required approval checks")
)));
const enableButton = disabledElements.find((element) => (
  element.tagName === "button" && element.textContent === "Enable"
));
assert(enableButton);

context.sfxBatchJob.items[0].can_approve = false;
context.sfxBatchJob.items[0].quality = { status: "silent_or_near_silent" };
context.sfxBatchJob.items[0].status = "needs_review";
context.sfxBatchJob.items[0].approval_status = "needs_review";
context.sfxBatchJob.items[0].revision = 1;
context.app = new Element("main");
vm.runInNewContext("renderSoundEffectsCard()", context);
const failedQualityLabels = walk(context.app).map((element) => element.textContent);
assert(failedQualityLabels.some((label) => (
  label.includes("has not passed the required approval checks")
  && label.includes("deletion or retry")
)));
Promise.resolve(enableButton.action()).then(() => {
  assert.deepEqual(
    apiCalls.map((call) => call.path),
    [
      "api/assets/custom.sfx.approved_bell/enable",
      `api/batch-production/sfx-batches/jobs/${"a".repeat(32)}`,
    ],
  );
  assert.equal(apiCalls[0].options.headers["If-Match"], '"7"');
}).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__SFX_RENDER__",
            json.dumps(_function_source("renderSoundEffectsCard")),
        )
        source = source.replace(
            "__SFX_ENABLE__",
            json.dumps(_function_source("enableSfxAsset")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-sfx-render-") as directory:
            script_path = Path(directory) / "sfx-render-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotRegex(
            JAVASCRIPT,
            r"\b(?:alert|confirm|prompt)\s*\(|<\s*select\b",
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_start_sfx_batch_clears_plan_after_success_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const calls = [];
let renders = 0;
const context = {
  sfxBatchPlan: {
    plan_hash: "abcdef0123456789".repeat(4),
    request_count: 1,
    invalid_count: 0,
  },
  sfxBatchBusy: false,
  sfxBatchError: "",
  sfxBatchJob: null,
  document: {
    getElementById(id) {
      return id === "sfx-paid-approval"
        ? { checked: true }
        : { value: "1" };
    },
  },
  api: async (path, options) => {
    calls.push({ path, options });
    return { job_id: "b".repeat(32), status: "queued" };
  },
  rememberSfxBatchJob(job) { context.sfxBatchJob = job; },
  renderProduction() { renders += 1; },
  formatErrorForDisplay: (_error, fallback) => fallback,
};
vm.runInNewContext(__SFX_START__, context);
vm.runInNewContext("startSfxBatch()", context).then(() => {
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "api/batch-production/sfx-batches/jobs");
  assert.equal(context.sfxBatchPlan, null);
  assert.equal(context.sfxBatchJob.job_id, "b".repeat(32));
  assert.equal(renders, 2);
}).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__SFX_START__",
            json.dumps(_function_source("startSfxBatch")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-sfx-start-") as directory:
            script_path = Path(directory) / "sfx-start-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_reusable_phrase_card_renders_and_loads_latest_job_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.open = false;
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener() {}
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
const app = new Element("main");
const apiCalls = [];
const downloadLinks = [];
let productionRenders = 0;
const context = {
  app,
  state: {
    production_office: {
      operator_tts_model: "gemini-3.8-flash-tts",
      tts_request_interval_seconds: 6.5,
      provider_execution_enabled: true,
    },
  },
  voicePhraseBatchFile: { name: "phrases.json" },
  voicePhraseBatchPlan: {
    phrase_count: 2,
    request_count: 1,
    skipped_count: 0,
    selected_tts_model: "gemini-3.8-flash-tts",
    plan_hash: "abcdef0123456789".repeat(4),
    items: [{ title: "Opening greeting", status: "new", asset_id: "voice.greeting" }],
  },
  voicePhraseBatchError: "",
  voicePhraseBatchRestoreError: "",
  voicePhraseBatchBusy: false,
  voicePhraseBatchJobsLoaded: false,
  phraseReviewSelection: new Set(),
  sfxReviewSelection: new Set(),
  showReviewedPhraseItems: false,
  showReviewedSfxItems: false,
  phraseReviewActionBusy: false,
  sfxReviewActionBusy: false,
  phraseReviewActionMessage: "",
  sfxReviewActionMessage: "",
  voicePhraseBatchJob: {
    job_id: "11111111111111111111111111111111",
    status: "completed",
    completed_items: 1,
    total_items: 1,
    requests_counted: 1,
    hard_request_limit: 1,
    items: [{
      title: "Opening greeting",
      status: "needs_review",
      asset_id: "voice.greeting",
      approval_status: "needs_review",
      enabled: false,
      can_approve: true,
      metadata_revision: 4,
      revision: 1,
      audio_endpoint: "api/assets/voice.greeting/telephone",
    }, {
      title: "Follow-up phrase",
      status: "needs_review",
      asset_id: "voice.second",
      approval_status: "needs_review",
      enabled: false,
      can_approve: true,
      metadata_revision: 2,
      revision: 1,
    }, {
      title: "Deleted phrase",
      status: "deleted",
      asset_id: "voice.removed",
      approval_status: "deleted",
      enabled: false,
      metadata_revision: null,
    }],
  },
  voicePhraseBatchRecentJobs: [],
  window: { localStorage: { getItem: () => null } },
  api: async (path, options) => {
    apiCalls.push(path);
    if (path.endsWith("/review")) {
      assert.equal(options.method, "POST");
      const payload = JSON.parse(options.body);
      assert.deepEqual(payload, {
        action: "accept",
        asset_ids: ["voice.greeting"],
        expected_metadata_revisions: { "voice.greeting": 4 },
      });
      return {
        completed: 1,
        skipped: 0,
        summary: "Accepted 1 recording and removed it from the review list.",
        results: [{ asset_id: "voice.greeting", status: "completed" }],
        job: {
          ...context.voicePhraseBatchJob,
          dismissed_review_asset_ids: ["voice.greeting"],
          items: context.voicePhraseBatchJob.items.map((item) => (
            item.asset_id === "voice.greeting"
              ? {
                ...item,
                status: "completed",
                enabled: true,
                approval_status: "approved",
                metadata_revision: 5,
              }
              : item
          )),
        },
      };
    }
    if (path === "api/assets/voice.greeting/approve") {
      assert.equal(options.method, "POST");
      assert.equal(options.headers["If-Match"], '"4"');
      return {
        id: "voice.greeting",
        enabled: true,
        metadata_revision: 5,
        technical_metadata: {
          approval_status: "approved",
          quality: { status: "valid" },
        },
      };
    }
    return [];
  },
  card: (title) => new Element("section", "surface-card", title),
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  button: (label, className, action, options = {}) => {
    const element = new Element("button", className, label);
    element.action = action;
    element.disabled = Boolean(options.disabled);
    return element;
  },
  statusRow: (label, value) => new Element("div", "status-row", `${label} ${value}`),
  jsonFilePicker: (title) => new Element("div", "production-file-picker", title),
  downloadLink: (label, path, filename) => {
    const link = new Element("a", "download-link", label);
    link.href = path;
    link.download = filename;
    downloadLinks.push(link);
    return link;
  },
  createVoicePhrasePlan: () => {},
  startVoicePhraseBatch: () => {},
  formatErrorForDisplay: (error) => String(error),
  reviewRoute: (kind, jobId) => (
    `api/batch-production/${kind === "phrases" ? "phrase-batches" : "sfx-batches"}/jobs/${jobId}/review`
  ),
  setReviewActionState: (kind, updates) => {
    const prefix = kind === "phrases" ? "phrase" : "sfx";
    if (Object.hasOwn(updates, "busy")) {
      context[`${prefix}ReviewActionBusy`] = updates.busy;
    }
    if (Object.hasOwn(updates, "message")) {
      context[`${prefix}ReviewActionMessage`] = updates.message;
    }
  },
  rememberReviewedBatch: (kind, job) => {
    context[kind === "phrases" ? "voicePhraseBatchJob" : "sfxBatchJob"] = job;
  },
  reviewActionFeedback: (_action, response) => response.summary,
  refreshReviewDrawerInPlace: () => {},
  renderProduction: () => {
    productionRenders += 1;
    app.replaceChildren();
    vm.runInContext("renderReusableVoicePhraseCard();", context, { timeout: 1000 });
  },
};
vm.createContext(context);
const renderCard = __RENDER_CARD__;
const loadLatestJob = __LOAD_LATEST_JOB__;
const reportActionRow = __REPORT_ACTION_ROW__;
const approveVoicePhrase = __APPROVE_VOICE_PHRASE__;
const reviewState = __REVIEW_STATE__;
const isReviewDismissed = __IS_REVIEW_DISMISSED__;
const reviewItems = __REVIEW_ITEMS__;
const reviewItemLabel = __REVIEW_ITEM_LABEL__;
const hardReviewFailure = __HARD_REVIEW_FAILURE__;
const reviewDrawerSource = __REVIEW_DRAWER__;
const phraseReviewDrawer = __PHRASE_REVIEW_DRAWER__;
const runReviewAction = __RUN_REVIEW_ACTION__;
(async () => {
  vm.runInContext(
    `${reportActionRow}\n${reviewState}\n${isReviewDismissed}\n${reviewItems}\n${reviewItemLabel}\n${hardReviewFailure}\n${reviewDrawerSource}\n${phraseReviewDrawer}\n${runReviewAction}\n${renderCard}\n${loadLatestJob}\n${approveVoicePhrase}\nrenderReusableVoicePhraseCard();`,
    context,
    { timeout: 1000 },
  );
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(apiCalls, ["api/batch-production/phrase-batches/jobs"]);
  assert.equal(context.voicePhraseBatchJobsLoaded, true);
  assert.equal(productionRenders, 1);
  const tree = walk(app);
  const drawers = tree.filter((element) => element.tagName === "details");
  assert.deepEqual(drawers.map((element) => element.open), [false, false]);
  const plannedDrawer = drawers.find((element) =>
    element.children.some((child) =>
      child.textContent === "View planned phrases (2)"
    )
  );
  const reviewDrawerElement = drawers.find((element) =>
    element.children.some((child) =>
      child.textContent === "Review recorded phrases (2 left)"
    )
  );
  assert.ok(plannedDrawer);
  assert.ok(reviewDrawerElement);
  assert.ok(tree.some((element) =>
    element.tagName === "button" && element.textContent === "Approve & Clear"
  ));
  assert.ok(tree.some((element) =>
    element.className === "status-row"
    && element.textContent === "Waiting for review 2"
  ));
  assert.ok(tree.some((element) =>
    element.className === "status-row"
    && element.textContent === "Ready in Sound Archive 0"
  ));
  const approveIndex = tree.findIndex((element) =>
    element.textContent === "Approve up to 1 paid voice recordings."
  );
  const requestLimitIndex = tree.findIndex((element) =>
    element.textContent === "Request limit"
  );
  const startIndex = tree.findIndex((element) =>
    element.textContent === "Start Recording Batch"
  );
  const plannedIndex = tree.indexOf(plannedDrawer);
  assert.ok(approveIndex >= 0 && approveIndex < requestLimitIndex);
  assert.ok(requestLimitIndex < startIndex && startIndex < plannedIndex);
  assert.ok(downloadLinks.some((link) =>
    link.textContent === "Download Phrase Plan Report"
    && link.href === `api/batch-production/phrase-batches/plans/${context.voicePhraseBatchPlan.plan_hash}/report`
    && link.download === "voice-phrase-plan-abcdef012345.txt"
  ));
  const phraseItem = context.voicePhraseBatchJob.items[0];
  const approveButton = tree.find((element) =>
    element.tagName === "button" && element.textContent === "Approve & Clear"
  );
  context.phraseReviewSelection.add(phraseItem.asset_id);
  context.phraseReviewSelection.add("voice.second");
  await approveButton.action();
  assert.deepEqual(apiCalls, [
    "api/batch-production/phrase-batches/jobs",
    `api/batch-production/phrase-batches/jobs/${"1".repeat(32)}/review`,
  ]);
  assert.equal(context.voicePhraseBatchJob.dismissed_review_asset_ids[0], "voice.greeting");
  assert.equal(context.phraseReviewSelection.has("voice.greeting"), false);
  assert.equal(
    context.reviewItemsFor("phrases", context.voicePhraseBatchJob).active.length,
    1,
  );
  assert.equal(context.phraseReviewActionMessage, "Accepted 1 recording and removed it from the review list.");
  context.renderProduction();
  const updatedTree = walk(app);
  assert.ok(updatedTree.some((element) =>
    element.className === "status-row"
    && element.textContent === "Waiting for review 1"
  ));
  assert.ok(updatedTree.some((element) =>
    element.className === "status-row"
    && element.textContent === "Ready in Sound Archive 1"
  ));
  assert.equal(updatedTree.some((element) =>
    element.tagName === "button" && element.textContent === "Approve & Clear"
  ), true);
  assert.ok(updatedTree.some((element) =>
    element.textContent === "Review recorded phrases (1 left)"
  ));
  const showReviewedButton = updatedTree.find((element) => (
    element.tagName === "button"
    && element.textContent === "Show reviewed items (1)"
  ));
  assert.ok(showReviewedButton);
  assert.equal(context.phraseReviewSelection.has("voice.second"), true);
  showReviewedButton.action();
  context.renderProduction();
  const reviewedTree = walk(app);
  const secondPhraseCheckbox = reviewedTree.find((element) => (
    element.tagName === "input"
    && element.attributes["aria-label"] === "Select Follow-up phrase"
  ));
  assert.ok(secondPhraseCheckbox);
  assert.equal(secondPhraseCheckbox.checked, true);
  assert.ok(reviewedTree.some((element) => (
    element.textContent === "Opening greeting · completed"
  )));
  assert.ok(reviewedTree.some((element) => element.textContent === "Reviewed"));
  assert.ok(reviewedTree.some((element) => (
    element.tagName === "button" && element.textContent === "Hide reviewed items"
  )));
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__RENDER_CARD__",
            json.dumps(_function_source("renderReusableVoicePhraseCard")),
        ).replace(
            "__LOAD_LATEST_JOB__",
            json.dumps(_function_source("loadLatestVoicePhraseBatchJob")),
        ).replace(
            "__REPORT_ACTION_ROW__",
            json.dumps(_function_source("reportActionRow")),
        ).replace(
            "__APPROVE_VOICE_PHRASE__",
            json.dumps(_function_source("approveVoicePhrase")),
        ).replace(
            "__REVIEW_STATE__",
            json.dumps(_function_source("reviewStateFor")),
        ).replace(
            "__IS_REVIEW_DISMISSED__",
            json.dumps(_function_source("isReviewDismissed")),
        ).replace(
            "__REVIEW_ITEMS__",
            json.dumps(_function_source("reviewItemsFor")),
        ).replace(
            "__REVIEW_ITEM_LABEL__",
            json.dumps(_function_source("reviewItemLabel")),
        ).replace(
            "__HARD_REVIEW_FAILURE__",
            json.dumps(_function_source("hasHardReviewQualityFailure")),
        ).replace(
            "__REVIEW_DRAWER__",
            json.dumps(_function_source("buildReviewDrawer")),
        ).replace(
            "__PHRASE_REVIEW_DRAWER__",
            json.dumps(_function_source("buildPhraseReviewDrawer")),
        ).replace(
            "__RUN_REVIEW_ACTION__",
            json.dumps(_function_source("runBatchReviewAction")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-phrase-render-test-") as directory:
            script_path = Path(directory) / "phrase-render-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_sfx_review_queue_supports_selection_and_reviewed_toggle_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
  }
  append(...items) { this.children.push(...items); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) {
    this.listeners ||= {};
    this.listeners[name] = callback;
  }
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
const context = {
  sfxBatchJob: {
    job_id: "a".repeat(32),
    dismissed_review_asset_ids: [],
    items: [{
      effect_index: 0,
      title: "Wind Loop",
      asset_id: "custom.ambience.wind_loop",
      status: "needs_review",
      enabled: false,
      can_approve: true,
      approval_status: "needs_review",
      metadata_revision: 3,
      revision: 1,
      quality: { status: "high_level_review" },
      audio_endpoint: "api/assets/custom.ambience.wind_loop/telephone",
    }],
  },
  sfxReviewSelection: new Set(),
  showReviewedSfxItems: false,
  sfxReviewActionBusy: false,
  sfxReviewActionMessage: "",
  sfxBatchBusy: false,
  voicePhraseBatchJob: null,
  phraseReviewSelection: new Set(),
  showReviewedPhraseItems: false,
  phraseReviewActionBusy: false,
  phraseReviewActionMessage: "",
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  button: (label, className, action, options = {}) => {
    const element = new Element("button", className, label);
    element.action = action;
    element.disabled = Boolean(options.disabled);
    return element;
  },
  refreshReviewDrawerInPlace: () => {},
};
vm.createContext(context);
vm.runInContext([
  __REVIEW_STATE__,
  __IS_REVIEW_DISMISSED__,
  __REVIEW_ITEMS__,
  __REVIEW_ITEM_LABEL__,
  __HARD_REVIEW_FAILURE__,
  __REVIEW_DRAWER__,
  __SFX_REVIEW_DRAWER__,
].join("\n"), context);
function render() {
  return walk(vm.runInContext(
    "buildSfxReviewDrawer(sfxBatchJob)",
    context,
  ));
}
let tree = render();
assert(tree.some((element) => (
  element.textContent === "Review saved effects (1 left)"
)));
assert(tree.some((element) => element.textContent === "Approve & Clear"));
assert(tree.some((element) => (
  element.tagName === "button" && element.textContent === "Disable"
)));
assert(tree.some((element) => element.textContent === "Accept / Approve Selected"));
assert(tree.some((element) => element.textContent === "Disable Selected"));
assert(tree.some((element) => element.textContent === "Delete Selected"));
const selectAll = tree.find((element) => (
  element.tagName === "button" && element.textContent === "Select all visible"
));
selectAll.action();
assert(context.sfxReviewSelection.has("custom.ambience.wind_loop"));
tree = render();
assert(tree.some((element) => element.textContent === "Selected: 1"));
const clear = tree.find((element) => (
  element.tagName === "button" && element.textContent === "Clear selection"
));
clear.action();
assert.equal(context.sfxReviewSelection.size, 0);

context.sfxBatchJob.items[0].quality.status = "clipping_review";
context.sfxBatchJob.items[0].can_approve = false;
tree = render();
assert(!tree.some((element) => element.textContent === "Approve & Clear"));
assert(tree.some((element) => (
  element.textContent.includes("has not passed the required approval checks")
)));

context.sfxBatchJob.items[0].quality.status = "high_level_review";
context.sfxBatchJob.items[0].can_approve = true;
context.sfxBatchJob.items[0].status = "completed";
context.sfxBatchJob.items[0].enabled = true;
context.sfxBatchJob.items[0].approval_status = "approved";
context.sfxBatchJob.dismissed_review_asset_ids = [
  "custom.ambience.wind_loop",
];
tree = render();
assert(tree.some((element) => (
  element.textContent === "Review saved effects (All reviewed)"
)));
const showReviewed = tree.find((element) => (
  element.tagName === "button"
  && element.textContent === "Show reviewed items (1)"
));
assert(showReviewed);
showReviewed.action();
tree = render();
assert(tree.some((element) => element.textContent === "Reviewed"));
assert(tree.some((element) => element.textContent === "Keep & Clear"));
assert(tree.some((element) => element.textContent === "Hide reviewed items"));
context.sfxBatchJob.items[0].enabled = false;
context.sfxBatchJob.items[0].status = "disabled";
context.sfxBatchJob.items[0].enable_endpoint =
  "api/assets/custom.ambience.wind_loop";
context.sfxReviewActionMessage =
  "Disabled 1 recording. It remains safely disabled in The Sound Archive.";
tree = render();
assert(tree.some((element) => element.textContent === "Enable"));
assert(!tree.some((element) => element.textContent === "Disable"));
const bulkBar = tree.find((element) => (
  element.dataset.reviewBulkBar === "sfx"
));
assert(bulkBar);
assert(walk(bulkBar).some((element) => (
  element.className.includes("review-bulk-message")
  && element.textContent === context.sfxReviewActionMessage
)));
"""
        replacements = {
            "__REVIEW_STATE__": "reviewStateFor",
            "__IS_REVIEW_DISMISSED__": "isReviewDismissed",
            "__REVIEW_ITEMS__": "reviewItemsFor",
            "__REVIEW_ITEM_LABEL__": "reviewItemLabel",
            "__HARD_REVIEW_FAILURE__": "hasHardReviewQualityFailure",
            "__REVIEW_DRAWER__": "buildReviewDrawer",
            "__SFX_REVIEW_DRAWER__": "buildSfxReviewDrawer",
        }
        for placeholder, name in replacements.items():
            source = source.replace(
                placeholder,
                json.dumps(_function_source(name)),
            )
        with tempfile.TemporaryDirectory(prefix="boomyers-sfx-review-") as directory:
            script_path = Path(directory) / "sfx-review-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_review_bulk_actions_use_live_checkbox_selection_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
  }
  append(...items) { this.children.push(...items); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) {
    this.listeners ||= {};
    this.listeners[name] = callback;
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
  querySelectorAll(selector) {
    return walk(this).slice(1).filter((element) => matches(element, selector));
  }
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
function matches(element, selector) {
  if (selector === "button") return element.tagName === "button";
  if (selector.startsWith(".")) {
    return element.className.split(/\s+/).includes(selector.slice(1));
  }
  const dataSelector = selector.match(/^\[data-([a-z-]+)="([^"]+)"\]$/);
  if (dataSelector) {
    const key = dataSelector[1].replace(/-([a-z])/g, (_match, letter) =>
      letter.toUpperCase(),
    );
    return element.dataset[key] === dataSelector[2];
  }
  return false;
}
const firstAsset = {
  effect_index: 0,
  title: "Wind Loop",
  asset_id: "custom.ambience.wind_loop",
  status: "needs_review",
  enabled: false,
  can_approve: true,
  approval_status: "needs_review",
  metadata_revision: 3,
  revision: 1,
  quality: { status: "high_level_review" },
};
const secondAsset = {
  effect_index: 1,
  title: "Door Creak",
  asset_id: "custom.foley.door_creak",
  status: "needs_review",
  enabled: false,
  can_approve: true,
  approval_status: "needs_review",
  metadata_revision: 5,
  revision: 2,
  quality: { status: "high_level_review" },
};
const reviewCalls = [];
const deletionCalls = [];
const context = {
  sfxBatchJob: {
    job_id: "a".repeat(32),
    dismissed_review_asset_ids: [],
    items: [firstAsset, secondAsset],
  },
  sfxReviewSelection: new Set(),
  showReviewedSfxItems: false,
  sfxReviewActionBusy: false,
  sfxReviewActionMessage: "",
  sfxBatchBusy: false,
  voicePhraseBatchJob: null,
  phraseReviewSelection: new Set(),
  showReviewedPhraseItems: false,
  phraseReviewActionBusy: false,
  phraseReviewActionMessage: "",
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  button: (label, className, action, options = {}) => {
    const element = new Element("button", className, label);
    element.action = action;
    element.disabled = Boolean(options.disabled);
    return element;
  },
  refreshReviewDrawerInPlace: () => {},
  runBatchReviewAction: (kind, action, items) => {
    reviewCalls.push({
      kind,
      action,
      assetIds: Array.from(items, (item) => item.asset_id),
    });
  },
  confirmReviewDeletion: (kind, items) => {
    deletionCalls.push({
      kind,
      assetIds: Array.from(items, (item) => item.asset_id),
    });
  },
};
vm.createContext(context);
vm.runInContext([
  __REVIEW_STATE__,
  __IS_REVIEW_DISMISSED__,
  __REVIEW_ITEMS__,
  __REVIEW_ITEM_LABEL__,
  __HARD_REVIEW_FAILURE__,
  __UPDATE_REVIEW_BULK_BAR__,
  __REVIEW_DRAWER__,
  __SFX_REVIEW_DRAWER__,
].join("\n"), context);
function render() {
  return walk(vm.runInContext(
    "buildSfxReviewDrawer(sfxBatchJob)",
    context,
  ));
}
function checkboxes(tree) {
  return tree.filter((element) => (
    element.tagName === "input" && element.type === "checkbox"
  ));
}
function changeCheckbox(checkbox, checked) {
  checkbox.checked = checked;
  checkbox.listeners.change();
}
function clickBulkButton(tree, label) {
  const control = tree.find((element) => (
    element.tagName === "button" && element.textContent === label
  ));
  assert(control, `Missing bulk button: ${label}`);
  assert.equal(control.disabled, false, `${label} should be enabled`);
  control.action();
}
let tree = render();
assert.equal(context.sfxReviewSelection.size, 0);
const singleCheckboxes = checkboxes(tree);
changeCheckbox(singleCheckboxes[0], true);
assert.deepEqual(Array.from(context.sfxReviewSelection), [firstAsset.asset_id]);
clickBulkButton(tree, "Accept / Approve Selected");
clickBulkButton(tree, "Disable Selected");
clickBulkButton(tree, "Delete Selected");
assert.deepEqual(
  reviewCalls.map(({ kind, action, assetIds }) => [kind, action, assetIds]),
  [
    ["sfx", "accept", [firstAsset.asset_id]],
    ["sfx", "disable", [firstAsset.asset_id]],
  ],
);
assert.deepEqual(deletionCalls, [{
  kind: "sfx",
  assetIds: [firstAsset.asset_id],
}]);

reviewCalls.length = 0;
deletionCalls.length = 0;
context.sfxReviewSelection.clear();
tree = render();
const multipleCheckboxes = checkboxes(tree);
changeCheckbox(multipleCheckboxes[0], true);
changeCheckbox(multipleCheckboxes[1], true);
changeCheckbox(multipleCheckboxes[0], false);
assert.deepEqual(Array.from(context.sfxReviewSelection), [secondAsset.asset_id]);
clickBulkButton(tree, "Delete Selected");
clickBulkButton(tree, "Disable Selected");
assert.deepEqual(deletionCalls, [{
  kind: "sfx",
  assetIds: [secondAsset.asset_id],
}]);
assert.deepEqual(
  reviewCalls.map(({ kind, action, assetIds }) => [kind, action, assetIds]),
  [["sfx", "disable", [secondAsset.asset_id]]],
);
"""
        replacements = {
            "__REVIEW_STATE__": "reviewStateFor",
            "__IS_REVIEW_DISMISSED__": "isReviewDismissed",
            "__REVIEW_ITEMS__": "reviewItemsFor",
            "__REVIEW_ITEM_LABEL__": "reviewItemLabel",
            "__HARD_REVIEW_FAILURE__": "hasHardReviewQualityFailure",
            "__UPDATE_REVIEW_BULK_BAR__": "updateReviewBulkBar",
            "__REVIEW_DRAWER__": "buildReviewDrawer",
            "__SFX_REVIEW_DRAWER__": "buildSfxReviewDrawer",
        }
        for placeholder, name in replacements.items():
            source = source.replace(
                placeholder,
                json.dumps(_function_source(name)),
            )
        with tempfile.TemporaryDirectory(
            prefix="boomyers-review-bulk-live-selection-"
        ) as directory:
            script_path = Path(directory) / "review-bulk-live-selection.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_review_drawer_refresh_preserves_open_state_and_scroll_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const drawers = {
  phrases: {
    open: true,
    children: ["old phrase list"],
    replaceChildren(...items) { this.children = items; },
  },
  sfx: {
    open: false,
    children: ["old effect list"],
    replaceChildren(...items) { this.children = items; },
  },
};
const scrolls = [];
const updates = [];
const context = {
  app: {
    querySelector(selector) {
      const match = selector.match(/data-review-drawer="(phrases|sfx)"/);
      return match ? drawers[match[1]] : null;
    },
  },
  window: {
    scrollX: 12,
    scrollY: 345,
    requestAnimationFrame(callback) { callback(); },
    scrollTo(x, y) { scrolls.push([x, y]); },
  },
  reviewStateFor: (kind) => ({ job: { job_id: kind } }),
  buildPhraseReviewDrawer: (job) => ({
    childNodes: [`phrase:${job.job_id}`],
  }),
  buildSfxReviewDrawer: (job) => ({
    childNodes: [`sfx:${job.job_id}`],
  }),
  updateReviewStatusRows: (kind) => updates.push(kind),
};
vm.createContext(context);
vm.runInContext(__REVIEW_REFRESH__, context);
vm.runInContext(
  'refreshReviewDrawerInPlace("phrases"); refreshReviewDrawerInPlace("sfx");',
  context,
);
assert.equal(drawers.phrases.open, true);
assert.equal(drawers.sfx.open, false);
assert.deepEqual(drawers.phrases.children, ["phrase:phrases"]);
assert.deepEqual(drawers.sfx.children, ["sfx:sfx"]);
assert.deepEqual(scrolls, [[12, 345], [12, 345]]);
assert.deepEqual(updates, ["phrases", "sfx"]);
"""
        source = source.replace(
            "__REVIEW_REFRESH__",
            json.dumps(_function_source("refreshReviewDrawerInPlace")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-review-refresh-") as directory:
            script_path = Path(directory) / "review-refresh-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_direct_dial_and_telephone_render_with_mock_dom_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.isConnected = true;
  }
  append(...items) { this.children.push(...items); }
  prepend(item) { this.children.unshift(item); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) { this.listeners ||= {}; this.listeners[name] = callback; }
}
const icons = new Set(["keypad", "chevronLeft", "delete", "close", "phone"]);
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
function makeContext(state) {
  const app = new Element("main");
  const context = {
    app,
    state,
    directDialDraft: "",
    directDialActionId: "",
    directDialRecoveryRequired: false,
    busy: false,
    document: {
      createElement: (tag) => new Element(tag),
      getElementById: (id) => walk(app).find((element) => element.id === id) || null,
    },
    node: (tag, className = "", text = "") => new Element(tag, className, text),
    sectionHeading: (icon, title, subtitle) => {
      if (!icons.has(icon)) throw new Error(`Unknown icon: ${icon}`);
      return new Element("header", "page-title-card", `${title} ${subtitle}`);
    },
    button: (label, className, action, options = {}) => {
      const element = new Element("button", `button ${className}`, label);
      element.disabled = Boolean(options.disabled);
      element.id = options.id || "";
      element.action = action;
      return element;
    },
    prependIcon: (element, icon) => {
      if (!element) throw new Error("Cannot prepend an icon to a missing element");
      if (!icons.has(icon)) throw new Error(`Unknown icon: ${icon}`);
      element.prepend(new Element("svg", `icon-${icon}`));
    },
    submitDirectDialCode: () => {},
    goto: () => {},
    card: (title) => new Element("section", "surface-card", title),
    statusRow: (label, value) => new Element("div", "status-row", `${label} ${value}`),
    playerStatusLabel: (value) => value,
    destinationStatus: () => "Available",
  };
  vm.createContext(context);
  return { app, context };
}
const labelTelephoneKeys = __LABEL_KEYS__;
const renderKeypad = __RENDER_KEYPAD__;
const renderTelephone = __RENDER_TELEPHONE__;
for (const state of [{}, { active_adventure: { status: "completed" } }]) {
  const { app, context } = makeContext(state);
  vm.runInContext(`${labelTelephoneKeys}\n${renderKeypad}\n${renderTelephone}\nrenderDirectDialKeypad();`, context, { timeout: 1000 });
  const elements = walk(app);
  const keypadIndex = elements.findIndex((item) => item.className.includes("telephone-keypad"));
  assert.notEqual(keypadIndex, -1, "the keypad panel must mount");
  assert.equal(app.children[0].className, "page-title-card");
  assert.ok(elements[keypadIndex].children.some((item) => item.className.includes("answer-display")));
  const keys = elements
    .filter((item) => item.className.includes("keypad-key"))
    .map((item) => item.textContent);
  assert.deepEqual(keys, ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"]);
  for (const label of ["Backspace", "Clear", "Dial Code"]) {
    assert.ok(elements.some((item) => item.textContent === label), `${label} must render`);
  }
}
for (const status of [null, "active", "paused"]) {
  const state = {
    active_adventure: status
      ? { status, title: "Test", lives_left: 5, maximum_lives: 5 }
      : null,
    transport: "physical_in_flight",
    delivery_simulation: false,
    delivery_destinations: {},
  };
  const { app, context } = makeContext(state);
  vm.runInContext(`${renderTelephone}\nrenderTelephone();`, context, { timeout: 1000 });
  assert.ok(
    walk(app).some((item) => item.textContent === "Open Direct Dial Keypad"),
    `The Telephone must keep the keypad button visible in ${status || "idle"} state`,
  );
}
"""
        source = source.replace(
            "__RENDER_KEYPAD__",
            json.dumps(_function_source("renderDirectDialKeypad")),
        ).replace(
            "__LABEL_KEYS__",
            json.dumps(_function_source("appendTelephoneLetters")),
        ).replace(
            "__RENDER_TELEPHONE__",
            json.dumps(_function_source("renderTelephone")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-node-test-") as directory:
            script_path = Path(directory) / "frontend-render-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_paid_lyria_foley_generator_is_removed_from_the_frontend(self):
        for retired_symbol in (
            "renderLyriaPresetGenerator",
            "startLyriaPresetGeneration",
            "pollLyriaPresetJob",
            "lyriaPresetSpendApproved",
            "api/audio-library/generate-presets",
            "api/audio-library/lyria-presets",
        ):
            self.assertNotIn(retired_symbol, JAVASCRIPT)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_production_downloads_use_authenticated_blobs_and_stream_zip_packages(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tagName, className = "", textContent = "") {
    this.tagName = tagName;
    this.className = className;
    this.textContent = textContent;
    this.handlers = {};
    this.children = [];
  }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  click() { this.clicked = true; }
  remove() {
    this.removed = true;
    body.children = body.children.filter((child) => child !== this);
  }
}
class TestBlob {
  constructor(parts, options = {}) {
    this.parts = parts;
    this.type = options.type || "";
  }
}
const fetchCalls = [];
const downloads = [];
const objectUrls = [];
const revokedUrls = [];
const timers = [];
const notifications = [];
const body = {
  children: [],
  append(element) {
    this.children.push(element);
    downloads.push(element);
  },
};
let responseStatus = 200;
let responseMimeType = "text/plain";
const urlApi = URL;
urlApi.createObjectURL = (blob) => {
  objectUrls.push(blob);
  return `blob:production-${objectUrls.length}`;
};
urlApi.revokeObjectURL = (url) => revokedUrls.push(url);
const context = {
  Blob: TestBlob,
  URL: urlApi,
  window: {
    setTimeout(callback, delay) {
      timers.push({ callback, delay });
      return timers.length;
    },
  },
  document: {
    body,
    createElement: (tagName) => new Element(tagName),
  },
  async fetch(path, options) {
    fetchCalls.push({ path, options });
    return {
      ok: responseStatus >= 200 && responseStatus < 300,
      status: responseStatus,
      headers: { get: () => responseMimeType },
      async blob() {
        return { type: responseMimeType, payload: "report bytes" };
      },
    };
  },
  node: (tagName, className, text) => new Element(tagName, className, text),
  notify: (...args) => notifications.push(args),
};
vm.createContext(context);
vm.runInContext(__DOWNLOAD_FILE__, context);
vm.runInContext(__DOWNLOAD_LINK__, context);
(async () => {
  await context.downloadFile("api/boomyers/support-report", "boomyers-support-report.txt");
  assert.equal(fetchCalls[0].path, "api/boomyers/support-report");
  assert.equal(fetchCalls[0].options.credentials, "same-origin");
  assert.equal(fetchCalls[0].options.cache, "no-store");
  assert.equal(objectUrls[0].type, "text/plain");
  assert.equal(downloads[0].href, "blob:production-1");
  assert.equal(downloads[0].download, "boomyers-support-report.txt");
  assert.equal(downloads[0].clicked, true);
  assert.equal(downloads[0].removed, true);
  assert.equal(body.children.length, 0);
  assert.deepEqual(timers.map((timer) => timer.delay), [60_000]);
  assert.deepEqual(revokedUrls, []);
  timers[0].callback();
  assert.deepEqual(revokedUrls, ["blob:production-1"]);

  const reportLink = context.downloadLink(
    "Download Report",
    "api/report",
    "production-report.txt",
  );
  let defaultPrevented = false;
  await reportLink.handlers.click({
    preventDefault() { defaultPrevented = true; },
  });
  assert.equal(defaultPrevented, true);
  assert.equal(fetchCalls[1].path, "api/report");
  assert.equal(downloads[1].href, "blob:production-2");

  const packageLink = context.downloadLink(
    "Download Prepared Package",
    "api/package",
    "prepared-adventure-example.zip",
  );
  assert.equal(packageLink.href, "api/package");
  assert.equal(packageLink.download, "prepared-adventure-example.zip");
  assert.equal(packageLink.handlers.click, undefined);
  assert.equal(fetchCalls.length, 2);

  for (const [label, path, filename] of [
    ["Download Mobile Ringtone", "api/boomyers/mobile-ringtone.wav", "boomyers-mobile-ringtone.wav"],
    ["Download Call Emblem (PNG)", "api/boomyers/mobile-call-emblem.png", "boomyers-emblem.png"],
  ]) {
    const mediaLink = context.downloadLink(label, path, filename);
    let mediaDefaultPrevented = false;
    await mediaLink.handlers.click({
      preventDefault() { mediaDefaultPrevented = true; },
    });
    assert.equal(mediaDefaultPrevented, true);
    assert.equal(fetchCalls.at(-1).path, path);
    assert.equal(fetchCalls.at(-1).options.credentials, "same-origin");
    assert.equal(downloads.at(-1).download, filename);
  }

  responseStatus = 403;
  await context.downloadFile("api/boomyers/support-report", "boomyers-support-report.txt");
  assert.match(notifications.at(-1)[0], /HTTP 403/);
  assert.match(notifications.at(-1)[0], /Refresh the page and try again/);
  assert.equal(notifications.at(-1)[1], "error");
  assert.equal(downloads.length, 4);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        download_file_source = _function_source("downloadFile").split(
            '\n  document.querySelector(".notification-dismiss")',
            1,
        )[0]
        source = source.replace(
            "__DOWNLOAD_FILE__",
            json.dumps(download_file_source),
        ).replace(
            "__DOWNLOAD_LINK__",
            json.dumps(_function_source("downloadLink")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-download-node-") as directory:
            script_path = Path(directory) / "production-download-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_production_office_restores_latest_job_and_streams_packages(self):
        render_batch = _function_source("renderBatchProduction")
        load_latest = _function_source("loadLatestBatchJob")
        download_link = _function_source("downloadLink")
        download_file = _function_source("downloadFile")
        self.assertIn("function viewPlainTextReport", JAVASCRIPT)
        self.assertIn("navigator.clipboard.writeText(text)", JAVASCRIPT)
        self.assertIn('"Copy Report"', JAVASCRIPT)
        self.assertIn('"Select All"', JAVASCRIPT)
        self.assertIn('"View Review Report"', render_batch)
        self.assertIn("function viewJsonReport", JAVASCRIPT)
        self.assertIn("function reportActionRow", JAVASCRIPT)
        self.assertIn("dialog.append(temporary)", JAVASCRIPT)
        self.assertNotIn("document.body.append(temporary)", JAVASCRIPT)
        self.assertIn('document.execCommand("copy") === true', JAVASCRIPT)
        self.assertIn("temporary.setSelectionRange(0, temporary.value.length)", JAVASCRIPT)
        self.assertIn(
            "Your phone app blocked automatic copying. Tap Select All below, then tap Copy.",
            JAVASCRIPT,
        )
        self.assertIn("batchJob.failure_summary", render_batch)
        self.assertIn('"Remaining work"', render_batch)
        self.assertIn("job.adventure_title || job.adventure_id || job.package_id", render_batch)
        self.assertNotRegex(
            JAVASCRIPT,
            r"\bwindow\.(?:alert|confirm|prompt)\s*\(",
        )
        self.assertIn(
            "if (!batchJobsLoaded && !batchJob) loadLatestBatchJob()",
            render_batch,
        )
        self.assertIn('api("api/batch-production/latest")', load_latest)
        self.assertIn("batchRecentJobs = Array.isArray(response.recent_jobs)", load_latest)
        self.assertIn("rememberBatchJob(response.job)", load_latest)
        self.assertIn("batchRecentJobs.length > 1", render_batch)
        self.assertIn('themedSelector(\n          "Recent story job"', render_batch)
        self.assertIn('chooseOne(\n            "Recent story job"', render_batch)
        self.assertIn("job.adventure_title || job.adventure_id || job.package_id", render_batch)
        self.assertIn('["queued", "running", "pause_requested"]', render_batch)
        self.assertIn("batchJob.import_summary", render_batch)
        self.assertIn("Download Package Import Report", render_batch)
        self.assertIn("batchJob.import_status !== \"ready\"", render_batch)
        self.assertIn('"Import Saved Package"', render_batch)
        import_saved = _function_source("importSavedPackage")
        self.assertIn(
            "api/batch-production/jobs/${batchJob.job_id}/import",
            import_saved,
        )
        self.assertIn("rememberBatchJob(response.job)", import_saved)

        package_label = render_batch.index('"Download Prepared Package"')
        package_download = render_batch[
            render_batch.rfind("if (batchJob.package_available)", 0, package_label):
        ]
        self.assertIn("downloadLink(", package_download)
        self.assertIn('"Download Prepared Package"', package_download)
        self.assertIn("batchJob.package_endpoint", package_download)
        self.assertNotIn("downloadFile(", package_download)
        self.assertRegex(download_link, r'node\(\s*"a"')
        self.assertIn("element.href = path", download_link)
        self.assertIn("element.download = filename", download_link)
        self.assertNotIn(
            "options.direct",
            download_link,
        )
        self.assertIn("fetch(path", download_file)
        self.assertIn("await response.blob()", download_file)
        self.assertIn("URL.createObjectURL(blob)", download_file)
        self.assertIn("window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000)", download_file)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_network_free_plan_validation_reason_is_shown_on_screen(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
const app = new Element("main");
const context = {
  app,
  state: { production_office: {} },
  batchAdventureFile: { name: "adventure.json" },
  batchProductionFile: null,
  batchAudioScriptFile: null,
  voiceReuseMode: "mix",
  batchPlan: null,
  batchJob: null,
  batchRecentJobs: [],
  batchBusy: false,
  batchError: "",
  batchRestoreError: "",
  batchJobsLoaded: true,
  batchMode: "offline-assets",
  Headers,
  fetch: async (path, options) => {
    assert.equal(path, "api/batch-production/plan");
    assert.equal(options.method, "POST");
    return {
      ok: false,
      status: 400,
      headers: { get: () => "application/json" },
      json: async () => ({
        error: "The canonical gameplay case failed local audio-suitability validation: stage 2 audio suitability failed in case.stages[1].caller_speech: The dialogue directs the player to inspect visual material instead of supplying the relevant clue aloud.",
        code: "stage_audio_suitability_failed",
        stage: "case_validation",
        details: {
          stage_number: 2,
          field: "case.stages[1].caller_speech",
          expected: "all required puzzle information is available through spoken dialogue or audio cues",
          actual: "direct instruction to inspect a picture, image, diagram, screen, map, or chart",
        },
        next_action: "Rewrite stage 2 so every required clue is available in spoken dialogue or audio cues, then create a fresh network-free plan. No plan or report exists yet.",
      }),
    };
  },
  readBatchJson: async (file) => file ? { adventure_id: "bad-fixture" } : null,
  card: (title) => new Element("section", "surface-card", title),
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  button: (label, className, action, options = {}) => {
    const element = new Element("button", className, label);
    element.action = action;
    element.disabled = Boolean(options.disabled);
    return element;
  },
  voiceReuseModePicker: () => new Element("div", "segmented-control"),
  batchJsonPicker: () => new Element("label", "file-picker"),
  prependIcon: () => {},
  renderProduction: () => {
    app.replaceChildren();
    context.renderBatchProduction();
  },
};
vm.createContext(context);
const functions = [
  __API_FAILURE__,
  __INFERRED_NEXT__,
  __FORMAT_ERROR__,
  __API__,
  __CREATE_PLAN__,
  __RENDER_BATCH__,
];
vm.runInContext(functions.join("\n"), context, { timeout: 1000 });
(async () => {
  context.renderBatchProduction();
  const planButton = walk(app).find((element) =>
    element.textContent === "Check Story (Free)"
  );
  assert.ok(planButton);
  await planButton.action();
  const error = walk(app).find((element) => element.className === "error-message");
  assert.ok(error);
  assert.match(error.textContent, /Adventure stage: stage 2/);
  assert.match(error.textContent, /case\.stages\[1\]\.caller_speech/);
  assert.match(error.textContent, /inspect visual material/);
  assert.match(error.textContent, /spoken dialogue or audio cues/);
  assert.match(error.textContent, /What to do next:/);
  assert.doesNotMatch(error.textContent, /download.*report/i);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        replacements = {
            "__API_FAILURE__": _function_source("apiFailureMessage"),
            "__INFERRED_NEXT__": _function_source("inferredNextAction"),
            "__FORMAT_ERROR__": _function_source("formatErrorForDisplay"),
            "__API__": _function_source("api"),
            "__CREATE_PLAN__": _function_source("createBatchPlan"),
            "__RENDER_BATCH__": _function_source("renderBatchProduction"),
        }
        for marker, function in replacements.items():
            source = source.replace(marker, json.dumps(function))
        with tempfile.TemporaryDirectory(prefix="boomyers-plan-error-") as directory:
            script_path = Path(directory) / "plan-validation-error.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_package_validation_results_show_reason_and_recovery_guidance(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
  }
  append(...items) { this.children.push(...items); }
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
let dialog;
const context = {
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  setDialog: (value) => { dialog = value; },
  dialog: { close() {} },
  downloadFile: () => {},
};
vm.createContext(context);
vm.runInContext(__SHOW_IMPORT_RESULTS__, context, { timeout: 1000 });
context.showImportResults({
  summary: { rejected: 1 },
  results: [{
    package_index: 1,
    package_id: "example@1",
    import_operation_status: "failed",
    validation_status: "failed",
    publication_status: "not_published",
    playback_readiness: "not_ready",
    failed_condition: {
      code: "invalid_puzzle_structure",
      stage: "case_validation",
      field: "case.stages[0].caller_speech",
      expected: "at most 16000 characters",
      actual: "16001 characters",
      reason: "Stage 1 dialogue has 16001 characters; case.stages[0].caller_speech exceeds the 16000-character limit.",
    },
    next_action: "Correct the named field and retry.",
  }],
});
const visible = walk(dialog.content).map((element) => element.textContent).join(" ");
assert.match(visible, /16001 characters/);
assert.match(visible, /case\.stages\[0\]\.caller_speech/);
assert.match(visible, /What to do next:/);
assert.doesNotMatch(visible, /Next action:/);
"""
        source = source.replace(
            "__SHOW_IMPORT_RESULTS__",
            json.dumps(_function_source("showImportResults")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-package-error-") as directory:
            script_path = Path(directory) / "package-validation-error.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_production_office_switches_to_a_saved_package_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
const failed = {
  job_id: "11111111111111111111111111111111",
  status: "billing_uncertain",
  adventure_id: "re_arklay_quarantine_line",
  failure_summary: "The provider request timed out before its result could be confirmed. It may have been billed. Do not repeat it; check provider billing before starting a new plan.",
  completed_items: 87,
  total_items: 98,
  remaining_items: 11,
  remaining_speech_items: 1,
  remaining_music_items: 10,
  cached_items: 0,
  import_status: "unknown",
};
const review = {
  job_id: "22222222222222222222222222222222",
  status: "paused",
  adventure_title: "The Arklay Quarantine Line",
  completed_items: 87,
  total_items: 98,
  remaining_items: 11,
  remaining_speech_items: 1,
  remaining_music_items: 10,
  cached_items: 3,
  import_status: "needs_review",
  import_summary: "Package import needs review.",
  mode: "execute",
  requests_counted: 62,
  requests_started: 62,
  max_provider_requests: 73,
  remaining_items: 11,
  remaining_speech_items: 1,
  remaining_music_items: 10,
  report_available: true,
  import_report_endpoint: `api/batch-production/jobs/${"22222222222222222222222222222222"}/import-report`,
  report_endpoint: `api/batch-production/jobs/${"22222222222222222222222222222222"}/report`,
  package_endpoint: `api/batch-production/jobs/${"22222222222222222222222222222222"}/package`,
  package_available: true,
};
const app = new Element("main");
const selectors = [];
const links = [];
let openedChoices = null;
const context = {
  app,
  state: { production_office: { provider_execution_enabled: true } },
  batchAdventureFile: null,
  batchProductionFile: null,
  batchAudioScriptFile: null,
  batchPlan: null,
  batchJob: failed,
  batchRecentJobs: [failed, review],
  batchMode: "offline-assets",
  voiceReuseMode: "mix",
  batchError: "",
  batchRestoreError: "",
  batchBusy: false,
  batchJobsLoaded: true,
  batchPollingTimer: null,
  currentPage: "production",
  importSavedPackage: () => {},
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  card: (title) => new Element("section", "surface-card", title),
  batchJsonPicker: (title) => new Element("label", "file-picker", title),
  button: (label, className, action, options = {}) => {
    const element = new Element("button", className, label);
    element.action = action;
    element.disabled = Boolean(options.disabled);
    return element;
  },
  statusRow: (label, value) => new Element("div", "status-row", `${label} ${value}`),
  themedSelector: (label, value, open) => {
    const selector = new Element("button", "filter-trigger", value);
    selector.label = label;
    selector.open = open;
    selectors.push(selector);
    return selector;
  },
  chooseOne: (title, choices, selectedValue, onChoose) => {
    openedChoices = { title, choices, selectedValue };
    onChoose(review.job_id);
  },
  downloadLink: (label, path) => {
    const link = new Element("a", "", label);
    link.href = path;
    links.push(link);
    return link;
  },
  resumeBatchJob: () => {},
  createBatchPlan: () => {},
  clearTimeout: () => {},
};
context.renderProduction = () => {
  app.replaceChildren();
  vm.runInContext("renderBatchProduction();", context, { timeout: 1000 });
};
vm.createContext(context);
const voiceReuseModePicker = __VOICE_REUSE_MODE_PICKER__;
const reportActionRow = __REPORT_ACTION_ROW__;
const batchRemainingWorkText = __BATCH_REMAINING_WORK_TEXT__;
const batchResumeRequestBudget = __BATCH_RESUME_REQUEST_BUDGET__;
const batchCompletedWorkText = __BATCH_COMPLETED_WORK_TEXT__;
const selectedBatchMode = __SELECTED_BATCH_MODE__;
const renderBatch = __RENDER_BATCH__;
const viewJsonReport = __VIEW_JSON_REPORT__;
vm.runInContext(`${voiceReuseModePicker}\n${reportActionRow}\n${batchRemainingWorkText}\n${batchResumeRequestBudget}\n${batchCompletedWorkText}\n${selectedBatchMode}\n${viewJsonReport}\n${renderBatch}\nrenderBatchProduction();`, context, { timeout: 1000 });
assert.ok(walk(app).some((element) =>
  element.textContent === failed.failure_summary
));
assert.equal(selectors[0].label, "Recent story job");
selectors[0].open();
assert.equal(openedChoices.title, "Recent story job");
const choices = JSON.parse(JSON.stringify(openedChoices.choices));
assert.deepEqual(choices.map((choice) => choice.label), [
  "re_arklay_quarantine_line",
  "The Arklay Quarantine Line",
]);
assert.deepEqual(choices.map((choice) => choice.meta), [
  "billing_uncertain · 87 / 98",
  "paused · 87 / 98",
]);
assert.equal(context.batchJob.job_id, review.job_id);
const elements = walk(app);
assert.ok(elements.some((element) =>
  element.textContent === "Remaining work 11 remaining (1 speech · 10 music)"
));
assert.ok(elements.some((element) =>
  element.textContent === "Completed / cached 87 completed · 3 cached"
));
assert.ok(elements.some((element) => element.textContent === review.import_summary));
assert.ok(elements.some((element) =>
  element.tagName === "button" && element.textContent === "View Report"
));
assert.ok(elements.some((element) =>
  element.tagName === "button" && element.textContent === "View Review Report"
));
assert.ok(elements.some((element) =>
  element.tagName === "button"
  && element.textContent === "Import Saved Package"
));
assert.ok(links.some((link) =>
  link.textContent === "Download Package Import Report"
  && link.href === review.import_report_endpoint
));
assert.ok(links.some((link) =>
  link.textContent === "Download Prepared Package"
  && link.href === review.package_endpoint
));
let visible = elements;
assert.ok(visible.some((element) =>
  element.textContent === "Reusable Operator phrases are locked for this saved job. Check a new story to change this choice."
));
assert.equal(visible.some((element) =>
  element.className === "segmented-control tts-model-choices"
), false);
assert.equal(visible.some((element) => element.textContent === "Mock Run"), false);
assert.ok(visible.some((element) =>
  element.textContent === "Cumulative job limit: 62 already used + 11 remaining = set at least 73 to finish."
));
const maxRequests = visible.find((element) => element.id === "batch-max-requests");
const resumeLimitError = visible.find((element) =>
  element.className === "resume-limit-error"
);
const approval = visible.find((element) => element.id === "batch-paid-approval");
const resumeButton = visible.find((element) =>
  element.tagName === "button" && element.textContent === "Resume Story Production"
);
assert.equal(maxRequests.value, "73");
assert.equal(maxRequests.min, "73");
approval.checked = true;
approval.listeners.change();
maxRequests.value = "11";
maxRequests.listeners.input();
assert.equal(resumeLimitError.hidden, false);
assert.match(resumeLimitError.textContent, /62 are already used and 11 remain/);
assert.equal(resumeButton.disabled, true);
maxRequests.value = "73";
maxRequests.listeners.input();
assert.equal(resumeLimitError.hidden, true);
assert.equal(resumeButton.disabled, false);
"""
        source = source.replace(
            "__VOICE_REUSE_MODE_PICKER__",
            json.dumps(_function_source("voiceReuseModePicker")),
        )
        source = source.replace(
            "__REPORT_ACTION_ROW__",
            json.dumps(_function_source("reportActionRow")),
        )
        source = source.replace(
            "__BATCH_REMAINING_WORK_TEXT__",
            json.dumps(_function_source("batchRemainingWorkText")),
        )
        source = source.replace(
            "__BATCH_RESUME_REQUEST_BUDGET__",
            json.dumps(_function_source("batchResumeRequestBudget")),
        )
        source = source.replace(
            "__BATCH_COMPLETED_WORK_TEXT__",
            json.dumps(_function_source("batchCompletedWorkText")),
        )
        source = source.replace(
            "__SELECTED_BATCH_MODE__",
            json.dumps(_function_source("selectedBatchMode")),
        )
        source = source.replace(
            "__VIEW_JSON_REPORT__",
            json.dumps(_function_source("viewJsonReport")),
        )
        source = source.replace(
            "__RENDER_BATCH__",
            json.dumps(_function_source("renderBatchProduction")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-node-test-") as directory:
            script_path = Path(directory) / "production-render-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_plain_text_report_viewer_displays_and_copies_without_browser_dialogs(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
    this.style = {};
    this.dataset = {};
    this.open = false;
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener() {}
  showModal() { this.open = true; }
  select() { this.selected = true; }
  focus() { this.focused = true; }
  setSelectionRange(start, end) { this.selectionRange = [start, end]; }
  remove() { this.removed = true; }
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
const report = "Production stopped after a provider timeout.\\nCompleted work is preserved.";
let copiedText = "";
let fallbackText = "";
let copyTargetWasDialog = false;
let copyCommandResult = true;
let clipboardBlocked = true;
let copyCommandCalls = 0;
let clipboardCalls = 0;
let lastTemporary = null;
const selection = {
  range: null,
  removeAllRanges() { this.range = null; },
  addRange(range) { this.range = range; },
};
const dialogIcon = new Element("span");
const dialogTitle = new Element("h2");
const dialogContent = new Element("div");
const dialogActions = new Element("div");
const dialog = new Element("dialog");
dialog.close = () => { dialog.open = false; };
const body = {
  children: [],
  append(element) { this.children.push(element); },
};
const context = {
  api: async (path) => {
    assert.equal(path, "api/batch-production/jobs/example/report");
    return report;
  },
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  button: (label, className, action, options = {}) => {
    const control = new Element("button", className, label);
    control.action = action;
    control.disabled = Boolean(options.disabled);
    if (options.id) control.id = options.id;
    return control;
  },
  svgIcon: (icon) => new Element("svg", "", icon),
  dialogIcon,
  dialogTitle,
  dialogContent,
  dialogActions,
  dialog,
  navigator: {
    clipboard: {
      writeText: async (text) => {
        clipboardCalls += 1;
        if (clipboardBlocked) throw new Error("clipboard permission denied");
        copiedText = text;
      },
    },
  },
  window: {
    isSecureContext: true,
    getSelection: () => selection,
  },
  document: {
    createElement: (tag) => new Element(tag),
    body,
    execCommand: (command) => {
      const temporary = dialog.children.at(-1);
      lastTemporary = temporary;
      copyCommandCalls += 1;
      fallbackText = temporary?.value || "";
      copyTargetWasDialog = Boolean(temporary && dialog.children.includes(temporary));
      if (command === "copy" && copyCommandResult) copiedText = temporary?.value || "";
      return command === "copy" && copyCommandResult;
    },
    createRange: () => ({
      node: null,
      selectNodeContents(node) { this.node = node; },
    }),
  },
  notify: () => {},
  formatErrorForDisplay: (error) => String(error),
};
vm.createContext(context);
const setDialog = __SET_DIALOG__;
const copyReportText = __COPY_REPORT_TEXT__;
const selectReportText = __SELECT_REPORT_TEXT__;
const showReportDialog = __SHOW_REPORT_DIALOG__;
const viewPlainTextReport = __VIEW_PLAIN_TEXT_REPORT__;
(async () => {
  vm.runInContext(
    `${setDialog}\n${copyReportText}\n${selectReportText}\n${showReportDialog}\n${viewPlainTextReport}\nviewPlainTextReport("api/batch-production/jobs/example/report", "Spoiler-Free Production Report");`,
    context,
    { timeout: 1000 },
  );
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(dialog.open, true);
  assert.equal(dialogTitle.textContent, "Spoiler-Free Production Report");
  assert.equal(
    dialogActions.children.map((action) => action.textContent).join("|"),
    "Copy Report|Close",
  );
  const visible = walk(dialogContent);
  const reportText = visible.find((element) => element.tagName === "pre");
  const selectAll = visible.find((element) =>
    element.tagName === "button" && element.textContent === "Select All"
  );
  assert.ok(selectAll);
  assert.ok(visible.some((element) =>
    element.tagName === "pre" && element.textContent === report
  ));
  assert.ok(visible.some((element) =>
    element.attributes.role === "status"
    && element.attributes["aria-live"] === "polite"
  ));
  const firstCopy = dialogActions.children[0].action();
  assert.equal(copyCommandCalls, 1);
  assert.equal(clipboardCalls, 0);
  await firstCopy;
  assert.equal(copiedText, report);
  assert.equal(lastTemporary.readOnly, true);
  assert.equal(lastTemporary.focused, true);
  assert.equal(lastTemporary.selected, true);
  assert.deepEqual(lastTemporary.selectionRange, [0, report.length]);
  assert.equal(
    visible.find((element) => element.className.includes("report-copy-status")).textContent,
    "Report copied to the clipboard.",
  );
  assert.equal(body.children.length, 0);
  copyCommandResult = false;
  clipboardBlocked = false;
  await dialogActions.children[0].action();
  assert.equal(fallbackText, report);
  assert.equal(copyTargetWasDialog, true);
  assert.equal(clipboardCalls, 1);
  assert.equal(
    visible.find((element) => element.className.includes("report-copy-status")).textContent,
    "Report copied to the clipboard.",
  );
  assert.ok(lastTemporary.removed);
  assert.equal(body.children.length, 0);
  clipboardBlocked = true;
  await dialogActions.children[0].action();
  const feedback = visible.find((element) => element.className.includes("report-copy-status"));
  assert.equal(copyCommandCalls, 3);
  assert.equal(clipboardCalls, 2);
  assert.equal(
    feedback.textContent,
    "Your phone app blocked automatic copying. Tap Select All below, then tap Copy.",
  );
  selectAll.action();
  assert.equal(selection.range.node, reportText);
  assert.equal(reportText.focused, true);
  assert.match(feedback.textContent, /Report selected/);
  dialogActions.children[1].action();
  assert.equal(dialog.open, false);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__SET_DIALOG__",
            json.dumps(_function_source("setDialog")),
        ).replace(
            "__COPY_REPORT_TEXT__",
            json.dumps(_function_source("copyReportText")),
        ).replace(
            "__SELECT_REPORT_TEXT__",
            json.dumps(_function_source("selectReportText")),
        ).replace(
            "__SHOW_REPORT_DIALOG__",
            json.dumps(_function_source("showReportDialog")),
        ).replace(
            "__VIEW_PLAIN_TEXT_REPORT__",
            json.dumps(_function_source("viewPlainTextReport")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-report-viewer-") as directory:
            script_path = Path(directory) / "report-viewer-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        base_dialog_rule = re.search(
            r"\.application-dialog\s*\{([^}]*)\}",
            STYLESHEET,
        )
        self.assertIsNotNone(base_dialog_rule)
        self.assertNotRegex(
            base_dialog_rule.group(1),
            r"\bdisplay\s*:\s*flex\b",
        )
        self.assertNotRegex(
            base_dialog_rule.group(1),
            r"\bflex-direction\s*:\s*column\b",
        )
        open_dialog_rule = re.search(
            r"\.application-dialog\[open\]\s*\{([^}]*)\}",
            STYLESHEET,
        )
        self.assertIsNotNone(open_dialog_rule)
        self.assertRegex(open_dialog_rule.group(1), r"\bdisplay\s*:\s*flex\b")
        self.assertRegex(
            open_dialog_rule.group(1),
            r"\bflex-direction\s*:\s*column\b",
        )
        self.assertRegex(
            STYLESHEET,
            r"dialog:not\(\[open\]\)\s*\{\s*display:\s*none;",
        )
        self.assertRegex(
            STYLESHEET,
            r"\.application-dialog\s*\{[^}]*overflow:\s*hidden",
        )
        self.assertRegex(
            STYLESHEET,
            r"\.dialog-content\s*\{[^}]*overflow-y:\s*auto",
        )
        self.assertRegex(
            STYLESHEET,
            r"\.dialog-actions\s*\{[^}]*flex:\s*0 0 auto",
        )
        self.assertRegex(
            STYLESHEET,
            r"\.report-viewer-text\s*\{[^}]*overflow:\s*auto",
        )

    def test_production_office_has_no_model_switchers_or_native_selects(self):
        self.assertNotRegex(
            JAVASCRIPT,
            r"(?:node|document\.createElement)\(\s*['\"]select['\"]",
        )
        self.assertNotRegex(JAVASCRIPT, r"<select\b|\bnew Option\s*\(")
        self.assertNotIn("ttsModelPicker", JAVASCRIPT)
        self.assertNotIn("3.8 Flash-Lite", JAVASCRIPT)
        self.assertIn('production.character_tts_model ||= "gemini-3.8-flash-tts"', JAVASCRIPT)
        self.assertIn('production.operator_tts_model ||= "gemini-3.8-flash-tts"', JAVASCRIPT)

    def test_mechanical_ringtone_is_offline_and_keeps_classic_cadence(self):
        bell = _function_source("playRingtoneBell")
        cycle = _function_source("playRingtoneCycle")
        for frequency in ("820", "1240", "1690", "2480"):
            self.assertRegex(bell, rf"\[\s*{frequency}\s*,")
        self.assertIn("1 / 25", bell)
        self.assertIn("0.4", bell)
        self.assertIn("createOscillator()", bell)
        self.assertIn("createGain()", bell)
        self.assertNotRegex(bell, r"\bfetch\s*\(|\bnew Audio\s*\(")
        self.assertIn("playRingtoneBell(now + 0.6)", cycle)
        self.assertIn("window.setInterval(playRingtoneCycle, 2700)", JAVASCRIPT)
        self.assertNotRegex(_function_source("playBufferedRingtone"), r"2000")
        self.assertIn("state?.silent_test_mode", _function_source("startRingtone"))
        self.assertIn("silent_test_mode", _function_source("testRingtone"))
        self.assertIn(
            "playRecordedRingtone(ringtonePlaybackGeneration, false)",
            _function_source("testRingtone"),
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for audio playback tests.")
    def test_incoming_ringtone_waits_for_decode_and_never_switches_mid_ring(self):
        names = (
            "prepareRingtone",
            "loadRingtoneBuffer",
            "playOfflineRingtone",
            "playBufferedRingtone",
            "playRecordedRingtone",
            "startRingtone",
            "stopRingtone",
        )
        functions = "\n".join(_function_source(name) for name in names)
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
const decodedBuffer = { duration: 3 };
const calls = { fetches: 0, decodes: 0, sources: [], oscillators: 0 };
const timers = [];
let resolveFetch;
let failNextSource = false;
class TestAudioContext {
  constructor() {
    this.state = "running";
    this.currentTime = 0;
    this.destination = {};
  }
  resume() { return Promise.resolve(); }
  decodeAudioData() {
    calls.decodes += 1;
    return Promise.resolve(decodedBuffer);
  }
  createBufferSource() {
    if (failNextSource) throw new Error("simulated source restart failure");
    const listeners = {};
    const source = {
      buffer: null,
      started: 0,
      addEventListener(name, callback) { listeners[name] = callback; },
      connect() {},
      disconnect() {},
      start() { this.started += 1; },
      stop() {},
      listeners,
    };
    calls.sources.push(source);
    return source;
  }
  createOscillator() {
    calls.oscillators += 1;
    throw new Error("synthetic ringing must not start mid-call");
  }
}
const window = {
  AudioContext: TestAudioContext,
  setTimeout(callback, delay) {
    timers.push({ callback, delay });
    return timers.length;
  },
  clearTimeout() {},
  clearInterval() {},
  setInterval() { throw new Error("the buffered recording owns ring cadence"); },
};
function fetch(url, options) {
  calls.fetches += 1;
  assert.equal(url, "api/boomyers/ringtone.wav");
  assert.equal(options.credentials, "same-origin");
  return new Promise((resolve) => { resolveFetch = resolve; });
}
let state = {
  silent_test_mode: false,
  current_delivery: {
    destination: "home_assistant",
    notification_target: "this_screen",
    screen_owner_id: "screen-owner",
  },
};
let pendingDelivery = null;
let screenOwnerId = "screen-owner";
let currentPage = "incoming";
let ringtoneContext = null;
let ringtoneTimer = null;
let ringtoneOscillators = [];
let ringtoneSources = [];
let ringtoneMessage = "";
let ringtoneBuffer = null;
let ringtoneBufferPromise = null;
let ringtonePlaybackMode = null;
let ringtoneStartingGeneration = null;
let ringtonePlaybackGeneration = 0;
function render() {}
__FUNCTIONS__
async function flushMicrotasks() {
  for (let index = 0; index < 12; index += 1) await Promise.resolve();
}
async function test() {
  startRingtone();
  await flushMicrotasks();
  assert.equal(calls.fetches, 1, "ring playback must fetch the recording before starting");
  assert.equal(calls.sources.length, 0, "no partial recording may play while loading");
  resolveFetch({
    ok: true,
    arrayBuffer: () => Promise.resolve(new ArrayBuffer(8)),
  });
  await flushMicrotasks();
  assert.equal(calls.decodes, 1);
  assert.equal(calls.sources.length, 1);
  assert.strictEqual(calls.sources[0].buffer, decodedBuffer);
  assert.equal(calls.sources[0].started, 1);
  assert.equal(ringtonePlaybackMode, "recorded");
  calls.sources[0].listeners.ended();
  assert.equal(timers.length, 1);
  assert.equal(timers[0].delay, 2700);
  failNextSource = true;
  timers[0].callback();
  assert.equal(calls.sources.length, 1);
  assert.equal(calls.fetches, 1, "ring repeats must reuse the decoded buffer");
  assert.equal(calls.oscillators, 0, "a failed repeat must not switch to synthetic ringing");
  assert.equal(ringtonePlaybackMode, "recorded");
  assert.match(ringtoneMessage, /buffered ringtone stopped/);
}
test().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace("__FUNCTIONS__", functions)
        with tempfile.TemporaryDirectory(prefix="boomyers-node-test-") as directory:
            script_path = Path(directory) / "ringtone-playback-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for DOM execution.")
    def test_answer_keypad_letters_render_with_accessible_labels_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
class Element {
  constructor(tag, className = "", text = "") {
    this.tagName = tag;
    this.className = className;
    this.textContent = text;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
}
function walk(element) {
  return [element, ...element.children.flatMap((child) => walk(child))];
}
const app = new Element("main");
const appendLetters = __LABEL_KEYS__;
const renderKeypad = __RENDER_KEYPAD__;
const context = {
  app,
  state: {
    active_adventure: { status: "active", title: "Test adventure" },
    transport: "home_assistant",
  },
  keypadDraft: "",
  busy: false,
  node: (tag, className = "", text = "") => new Element(tag, className, text),
  sectionHeading: () => new Element("header"),
  button: (label, className, action, options = {}) => {
    const element = new Element("button", className, label);
    element.disabled = Boolean(options.disabled);
    element.action = action;
    return element;
  },
  prependIcon: () => {},
  goto: () => {},
  performAction: () => Promise.resolve(),
};
vm.createContext(context);
vm.runInContext(`${appendLetters}\n${renderKeypad}\nrenderAnswerKeypad();`, context);
const keys = walk(app).filter((element) => element.className === "keypad-key");
const labels = Object.fromEntries(keys.map((key) => [
  key.children[0].textContent,
  { letters: key.children[1].textContent.trim(), aria: key.attributes["aria-label"] },
]));
assert.deepEqual(
  Object.fromEntries(Object.entries(labels).filter(([key]) => /^[2-9]$/.test(key))
    .map(([key, value]) => [key, value.letters])),
  { "2": "ABC", "3": "DEF", "4": "GHI", "5": "JKL", "6": "MNO", "7": "PQRS", "8": "TUV", "9": "WXYZ" },
);
assert.equal(labels["1"].letters, "");
assert.match(labels["2"].aria, /ABC/);
"""
        source = source.replace(
            "__LABEL_KEYS__",
            json.dumps(_function_source("appendTelephoneLetters")),
        ).replace(
            "__RENDER_KEYPAD__",
            json.dumps(_function_source("renderAnswerKeypad")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-keypad-test-") as directory:
            script_path = Path(directory) / "keypad-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for wake-lock tests.")
    def test_story_wake_lock_acquisition_release_and_media_session_in_node(self):
        source = r"""
const vm = require("node:vm");
const assert = require("node:assert/strict");
let releaseCount = 0;
const handlers = {};
const lock = {
  released: false,
  addEventListener(name, callback) { handlers[name] = callback; },
  release() {
    releaseCount += 1;
    this.released = true;
    handlers.release?.();
    return Promise.resolve();
  },
};
const mediaSession = {
  setActionHandler(name, callback) { handlers[`media:${name}`] = callback; },
};
const audio = {
  paused: false,
  ended: false,
  play: () => Promise.resolve(),
  pause() { this.paused = true; },
};
const navigator = {
  wakeLock: { request: async (kind) => {
    assert.equal(kind, "screen");
    return lock;
  } },
  mediaSession,
};
class MediaMetadata {
  constructor(value) { Object.assign(this, value); }
}
const context = {
  audio, navigator, MediaMetadata, Promise,
  storyWakeLock: null,
  storyWakeLockRequest: null,
  storyWakeLockGeneration: 0,
};
vm.createContext(context);
const releaseFunction = __RELEASE__;
const requestFunction = __REQUEST__;
const mediaFunction = __MEDIA__;
vm.runInContext(`${releaseFunction}\n${requestFunction}\n${mediaFunction}`, context);
(async () => {
  await context.requestStoryWakeLock();
  assert.strictEqual(context.storyWakeLock, lock);
  context.updateStoryMediaSession();
  assert.equal(mediaSession.metadata.title, "BooMyers Mystery Phone");
  assert.equal(mediaSession.metadata.artist, "Active Telephone Call");
  assert.equal(typeof handlers["media:play"], "function");
  assert.equal(typeof handlers["media:pause"], "function");
  context.releaseStoryWakeLock();
  await Promise.resolve();
  assert.equal(releaseCount, 1);
  assert.equal(context.storyWakeLock, null);
  audio.paused = true;
  await context.requestStoryWakeLock();
  assert.equal(releaseCount, 1, "paused playback must not reacquire the lock");
  let requestCount = 0;
  const resumedLock = {
    released: false,
    addEventListener(name, callback) { handlers.resumedRelease = callback; },
    release() {
      this.released = true;
      return Promise.resolve();
    },
  };
  navigator.wakeLock.request = async () => {
    requestCount += 1;
    return requestCount === 1 ? lock : resumedLock;
  };
  audio.paused = false;
  const staleRequest = context.requestStoryWakeLock();
  audio.paused = true;
  context.releaseStoryWakeLock();
  audio.paused = false;
  const resumedRequest = context.requestStoryWakeLock();
  assert.equal(requestCount, 2, "resume must not reuse a pending stale request");
  await Promise.all([staleRequest, resumedRequest]);
  assert.strictEqual(context.storyWakeLock, resumedLock);
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
"""
        source = source.replace(
            "__RELEASE__",
            json.dumps(_function_source("releaseStoryWakeLock")),
        ).replace(
            "__REQUEST__",
            json.dumps(_function_source("requestStoryWakeLock")),
        ).replace(
            "__MEDIA__",
            json.dumps(_function_source("updateStoryMediaSession")),
        )
        with tempfile.TemporaryDirectory(prefix="boomyers-wake-lock-test-") as directory:
            script_path = Path(directory) / "wake-lock-test.js"
            script_path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                ["node", str(script_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("document.addEventListener(\"visibilitychange\"", JAVASCRIPT)
        self.assertIn("window.addEventListener(\"pagehide\", releaseStoryWakeLock)", JAVASCRIPT)

    def test_production_office_exposes_spoiler_free_puzzle_history_download(self):
        production = _function_source("renderProduction")
        self.assertIn("Export Adventure & Puzzle History (JSON)", production)
        self.assertIn("api/prepared-adventures/history-export.json", production)
        self.assertIn("boomyers-adventure-puzzle-history.json", production)
        self.assertIn("Answers, hints, proofs, and story text are never included", production)
        self.assertIn('"View / Copy History"', production)
        self.assertIn("viewHistoryLedger", production)
        history_view = _function_source("viewHistoryLedger")
        self.assertIn("api/prepared-adventures/history-ledger", history_view)
        self.assertIn("setDialog", history_view)
        self.assertIn("confirmAction", history_view)
        self.assertIn("copyReportText", history_view)
        self.assertNotIn("codes_used", history_view)
        self.assertIn("Voices: ${voiceSummary}", history_view)
        self.assertIn("Puzzle families: ${familySummary}", history_view)
        self.assertIn("Full History Data (JSON)", history_view)
        self.assertNotIn("JSON.stringify({\n              story_dna:", history_view)
        self.assertIn("invalidateShowrunnerBriefCache()", history_view)
        self.assertIn("catch (error)", history_view)
        history_export_view = _function_source("viewJsonExport")
        self.assertIn("JSON.stringify(report, null, 2)", history_export_view)
        self.assertNotIn("Array.isArray(report)", history_export_view)
        self.assertIn('["Variety Advisories", batchPlan.variety_advisories || []]', JAVASCRIPT)
        self.assertIn('"Production JSON Preflight Warnings"', JAVASCRIPT)
        self.assertIn("batchPlan.production_preflight_warnings || []", JAVASCRIPT)
        production = _function_source("renderProduction")
        self.assertIn("preloadShowrunnerBrief()", production)
        self.assertIn("copyTextSynchronously(showrunnerBriefCache)", production)
        self.assertIn("showShowrunnerBrief(true)", production)
        self.assertIn("showCopySuccessToast", production)
        self.assertIn("window.setTimeout", _function_source("showCopySuccessToast"))
        brief_loader = _function_source("loadShowrunnerBrief")
        self.assertIn("showrunnerBriefRequest", brief_loader)
        self.assertIn("api/prepared-adventures/showrunner-brief", brief_loader)
        self.assertIn("document.execCommand(\"copy\")", _function_source("copyTextSynchronously"))
        self.assertIn("invalidateShowrunnerBriefCache()", _function_source("confirmPlayedOverride"))
        self.assertIn("invalidateShowrunnerBriefCache()", _function_source("importSelectedPackages"))

    def test_answer_and_audio_url_changes_stop_previous_playback(self):
        perform_action = _function_source("performAction")
        self.assertLess(
            perform_action.index('if (action === "answer" && !audio.paused) audio.pause();'),
            perform_action.index('await api("api/boomyers/actions"'),
        )
        set_source = _function_source("setAudioSource")
        self.assertLess(set_source.index("audio.pause()"), set_source.index("audio.src = url"))
        self.assertNotRegex(JAVASCRIPT, r"\bnew Audio\s*\(")

    def test_gameplay_success_toasts_are_suppressed_without_hiding_failures(self):
        for name in (
            "performAction",
            "requestDelivery",
            "answerIncomingDelivery",
            "submitDirectDialCode",
        ):
            with self.subTest(action=name):
                source = _function_source(name)
                self.assertNotRegex(source, r'notify\([^;]*["\']success["\']')
                self.assertIn("clearProcessingToast()", source)
        perform_action = _function_source("performAction")
        for action in (
            "start",
            "random",
            "answer",
            "hint",
            "replay",
            "replay_hint",
            "recap",
            "pause",
            "resume",
        ):
            self.assertIn(f'"{action}"', perform_action)
        notify = _function_source("notify")
        toast_filter = 'if (!["warning", "error"].includes(type)) return;'
        self.assertIn(toast_filter, notify)
        self.assertLess(notify.index(toast_filter), notify.index("notification.hidden = false"))
        self.assertIn('notification.className = `notification ${type}`', notify)
        self.assertIn("notification.hidden = false", notify)
        self.assertIn('notify(reason, "error", true)', perform_action)
        self.assertIn("notification.classList.contains(\"processing\")", _function_source("clearProcessingToast"))
        self.assertIn("Adventure deleted.", JAVASCRIPT)
        self.assertIn("Owner arming is saved.", JAVASCRIPT)


if __name__ == "__main__":
    unittest.main()
