import re
from pathlib import Path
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
