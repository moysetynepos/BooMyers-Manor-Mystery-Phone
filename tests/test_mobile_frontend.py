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
STYLESHEET = (ROOT / "mystery_phone" / "boomyers.css").read_text(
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


class MobileFrontendTests(unittest.TestCase):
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
            r"document\.createElement\(\s*['\"]select['\"]\s*\)",
        )
        self.assertNotRegex(
            JAVASCRIPT,
            r"\bwindow\.(?:alert|confirm|prompt)\s*\(",
        )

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
const renderKeypad = __RENDER_KEYPAD__;
const renderTelephone = __RENDER_TELEPHONE__;
for (const state of [{}, { active_adventure: { status: "completed" } }]) {
  const { app, context } = makeContext(state);
  vm.runInContext(`${renderKeypad}\nrenderDirectDialKeypad();`, context, { timeout: 1000 });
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

    def test_production_office_restores_latest_job_and_uses_native_download_links(self):
        render_batch = _function_source("renderBatchProduction")
        load_latest = _function_source("loadLatestBatchJob")
        download_link = _function_source("downloadLink")
        self.assertIn(
            "if (!batchJobsLoaded && !batchJob) loadLatestBatchJob()",
            render_batch,
        )
        self.assertIn('api("api/batch-production/latest")', load_latest)
        self.assertIn("batchJob = response.job", load_latest)
        self.assertIn('["queued", "running", "pause_requested"]', render_batch)
        self.assertIn("batchJob.import_summary", render_batch)
        self.assertIn("Download Package Import Report", render_batch)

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
        self.assertIn("window.setInterval(playRingtoneCycle, 3000)", JAVASCRIPT)
        self.assertIn("state?.silent_test_mode", _function_source("startRingtone"))
        self.assertIn("silent_test_mode", _function_source("testRingtone"))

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
