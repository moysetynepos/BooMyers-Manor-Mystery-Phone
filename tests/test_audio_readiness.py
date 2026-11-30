import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import windows_audio_readiness_test as audio_readiness


class AudioReadinessTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.desktop = Path(self.temporary_directory.name) / "Desktop"
        self.results_root = self.desktop / "BooMyers-Test-Results"
        self.fixture_directory = self.results_root / "production-test-fixture"
        self.fixture_directory.mkdir(parents=True)

    def write_fixture(self, path=None):
        state, _ = audio_readiness._synthetic_state()
        raw_state = {"case": state["case"]}
        fixture_path = path or self.fixture_directory / "case_state.json"
        fixture_path.write_text(json.dumps(raw_state), encoding="utf-8")
        return fixture_path

    def test_synthetic_offline_audio_readiness_completes_without_live_requests(self):
        with patch.object(
            audio_readiness, "_desktop_directory", return_value=self.desktop
        ):
            report = audio_readiness.run_offline_checks()

        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["fixture_kind"], "synthetic")
        self.assertEqual(report["stage_count"], 5)
        self.assertEqual(report["live_gemini_requests"], 0)
        self.assertEqual(report["home_assistant_requests"], 0)
        self.assertEqual(report["asterisk_requests"], 0)
        self.assertTrue(
            report["production_tts_configuration"]["fallback_model_verified"]
        )
        self.assertTrue(report["rendering"]["cache_reuse_verified"])
        self.assertTrue(report["rendering"]["replay_verified"])
        self.assertEqual(
            report["rendering"]["wav_format"],
            {
                "sample_rate_hz": 8000,
                "channels": 1,
                "sample_width_bits": 16,
            },
        )

    def test_saved_case_fixture_is_read_only_and_report_is_sanitized(self):
        fixture_path = self.write_fixture()
        original = fixture_path.read_bytes()
        marker = "PRIVATE_AUDIO_FIXTURE_MARKER_DO_NOT_REPORT"
        raw_state = json.loads(original.decode("utf-8"))
        raw_state["case"]["stages"][0]["dialogue_turns"][0]["text"] = (
            " ".join([marker] * 17)
        )
        fixture_path.write_text(json.dumps(raw_state), encoding="utf-8")
        original = fixture_path.read_bytes()

        with patch.object(
            audio_readiness, "_desktop_directory", return_value=self.desktop
        ):
            report = audio_readiness.run_offline_checks(str(fixture_path))

        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["fixture_kind"], "owner_saved_case_state")
        self.assertTrue(report["saved_fixture_unchanged"])
        self.assertEqual(fixture_path.read_bytes(), original)
        self.assertNotIn(marker, json.dumps(report))

    def test_saved_case_fixture_outside_private_results_root_is_rejected(self):
        outside_path = Path(self.temporary_directory.name) / "case_state.json"
        self.write_fixture(outside_path)
        with patch.object(
            audio_readiness, "_desktop_directory", return_value=self.desktop
        ):
            with self.assertRaises(audio_readiness.AudioReadinessError) as error:
                audio_readiness._load_saved_case(outside_path)

        self.assertEqual(error.exception.category, "fixture_path_not_allowed")

    def test_saved_case_fixture_requires_five_stages(self):
        fixture_path = self.write_fixture()
        raw_state = json.loads(fixture_path.read_text(encoding="utf-8"))
        raw_state["case"]["stages"].pop()
        fixture_path.write_text(json.dumps(raw_state), encoding="utf-8")
        with patch.object(
            audio_readiness, "_desktop_directory", return_value=self.desktop
        ):
            with self.assertRaises(audio_readiness.AudioReadinessError) as error:
                audio_readiness._load_saved_case(fixture_path)

        self.assertEqual(error.exception.category, "fixture_must_have_five_stages")


if __name__ == "__main__":
    unittest.main()
