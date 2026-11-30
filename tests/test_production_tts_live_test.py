import contextlib
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import production_tts_live_test as live_tts
from mystery_phone import engine


class ProductionTtsLiveTestTests(unittest.TestCase):
    def test_explicit_run_confirmation_is_required_before_creating_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(PermissionError):
                live_tts.run_confirmed_live_test(
                    "test-key",
                    confirmation="NO",
                    artifact_directory=directory,
                )
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_operator_smoke_test_uses_one_primary_request_and_saves_valid_wav(self):
        with tempfile.TemporaryDirectory() as directory:
            pcm = engine.synth_tone_pcm24k(440, 0.12)
            calls = []

            def fake_api_post(model, payload, api_key, timeout=55):
                calls.append((model, payload, api_key, timeout))
                return audio_response(pcm)

            with (
                patch.object(engine, "api_post", side_effect=fake_api_post),
                patch.object(engine.shutil, "which", return_value=None),
            ):
                report, report_path = live_tts.run_confirmed_live_test(
                    "test-key",
                    confirmation="RUN",
                    artifact_directory=directory,
                )

            output_path = Path(directory) / "operator.wav"
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["actual_request_count"], 1)
            self.assertEqual(report["maximum_request_count"], 1)
            self.assertTrue(engine._validate_asterisk_wav(str(output_path)))
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], engine.TTS_PRIMARY_MODEL)
            self.assertEqual(calls[0][3], live_tts.REQUEST_TIMEOUT_SECONDS)
            self.assertEqual(report_path.name, "report.json")
            self.assertNotIn(
                live_tts.TEST_LINES["operator"][0],
                report_path.read_text(encoding="utf-8"),
            )

    def test_quota_failure_is_reported_without_retry_or_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            quota_error = engine.GeminiRequestError(
                "quota_limit", status_code=429
            )
            with patch.object(engine, "api_post", side_effect=quota_error) as post:
                report, _ = live_tts.run_confirmed_live_test(
                    "test-key",
                    confirmation="RUN",
                    artifact_directory=directory,
                )

        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["actual_request_count"], 1)
        self.assertEqual(report["error"]["category"], "quota_limit")
        self.assertTrue(report["automatic_retries"] is False)
        self.assertTrue(report["model_fallback"] is False)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], engine.TTS_PRIMARY_MODEL)

    def test_confirmation_screen_contains_exact_model_limit_and_billing_before_cancel(self):
        output = io.StringIO()
        confirmation_prompt = {}

        def cancel(prompt):
            confirmation_prompt["text"] = prompt
            confirmation_prompt["screen"] = output.getvalue()
            return "CANCEL"

        with (
            patch("builtins.input", side_effect=cancel),
            patch.object(
                live_tts.getpass,
                "getpass",
                side_effect=AssertionError("credentials must not be read"),
            ),
            contextlib.redirect_stdout(output),
        ):
            result = live_tts.main([])

        self.assertEqual(result, 0)
        text = output.getvalue()
        screen_before_confirmation = confirmation_prompt["screen"]
        self.assertIn(f"Model: {engine.TTS_PRIMARY_MODEL}", screen_before_confirmation)
        self.assertIn("Maximum requests: 1", screen_before_confirmation)
        self.assertIn("$0.00225 per 10 seconds", screen_before_confirmation)
        self.assertIn("Type RUN", confirmation_prompt["text"])
        self.assertIn("Cancelled", text)

    def test_pricing_summary_tracks_published_effective_date(self):
        before_change = live_tts._pricing_summary(date(2026, 12, 2))
        after_change = live_tts._pricing_summary(date(2027, 1, 1))

        self.assertIn("$9 per million audio-output tokens", before_change)
        self.assertIn("$18 per million audio-output tokens", after_change)


def audio_response(pcm_frames):
    import base64
    import wave
    import io as io_module

    audio = io_module.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(pcm_frames)
    return {
        "candidates": [{
            "content": {
                "parts": [{
                    "inlineData": {
                        "data": base64.b64encode(audio.getvalue()).decode("ascii")
                    }
                }]
            }
        }]
    }


if __name__ == "__main__":
    unittest.main()
