import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import production_live_test
from test_engine import valid_case, valid_review


def model_response(value, tokens):
    return {
        "candidates": [{
            "content": {"parts": [{"text": json.dumps(value)}]}
        }],
        "usageMetadata": {
            "promptTokenCount": tokens[0],
            "candidatesTokenCount": tokens[1],
            "thoughtsTokenCount": tokens[2],
            "totalTokenCount": sum(tokens),
        },
    }


class ProductionLiveTestControls(unittest.TestCase):
    def test_programmatic_live_run_requires_explicit_confirmation(self):
        with patch.object(
            production_live_test.engine, "api_post"
        ) as post:
            with self.assertRaisesRegex(PermissionError, "RUN confirmation"):
                production_live_test.run_confirmed_live_test("private-test-key")

        post.assert_not_called()

    def test_cancelled_confirmation_never_reads_credentials_or_calls_engine(self):
        output = io.StringIO()
        with (
            patch("builtins.input", return_value="no"),
            patch.object(
                production_live_test.engine,
                "get_api_key",
                side_effect=AssertionError("credentials must not be read"),
            ),
            patch.object(
                production_live_test,
                "run_confirmed_live_test",
                side_effect=AssertionError("live test must not start"),
            ) as run_test,
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(production_live_test.main(), 0)

        self.assertIn("Maximum requests: 2", output.getvalue())
        self.assertIn("no API requests were made", output.getvalue())
        run_test.assert_not_called()

    def test_confirmed_cli_passes_confirmation_after_showing_request_cap(self):
        output = io.StringIO()
        report = {"status": "passed"}
        with (
            patch("builtins.input", return_value="RUN"),
            patch.object(
                production_live_test.engine, "get_api_key", return_value="test-key"
            ) as get_key,
            patch.object(
                production_live_test,
                "run_confirmed_live_test",
                return_value=(report, Path("private-report.json")),
            ) as run_test,
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(production_live_test.main(), 0)

        self.assertIn("Maximum requests: 2", output.getvalue())
        get_key.assert_called_once_with()
        run_test.assert_called_once_with("test-key", confirmation="RUN")

    def test_confirmed_generation_is_capped_and_report_is_spoiler_free(self):
        case = valid_case()
        review = valid_review(case)
        responses = [
            model_response(case, (10, 20, 5)),
            model_response(review, (8, 12, 3)),
        ]
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    production_live_test.tempfile,
                    "mkdtemp",
                    return_value=directory,
                ),
                patch.object(
                    production_live_test.engine,
                    "api_post",
                    side_effect=responses,
                ) as post,
            ):
                report, report_path = production_live_test.run_confirmed_live_test(
                    "private-test-key", confirmation="RUN"
                )

            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["maximum_request_count"], 2)
            self.assertEqual(report["actual_request_count"], 2)
            self.assertEqual(report["token_usage"], {
                "prompt": 18,
                "candidate": 32,
                "thoughts": 8,
                "total": 58,
            })
            self.assertEqual(report["stage_count"], 5)
            self.assertEqual(report["tts_request_count"], 0)
            self.assertEqual(post.call_count, 2)
            self.assertTrue((Path(directory) / "case_state.json").exists())
            self.assertTrue((Path(directory) / "model-response-01.txt").exists())
            self.assertTrue((Path(directory) / "model-response-02.txt").exists())
            saved_report = report_path.read_text(encoding="utf-8")
            self.assertNotIn("The Test Case", saved_report)
            self.assertNotIn("3000", saved_report)
            self.assertNotIn("private-test-key", saved_report)

    def test_failed_live_generation_does_not_retry_or_expose_model_text(self):
        response = model_response({"invalid": "private generated text"}, (4, 3, 1))
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    production_live_test.tempfile,
                    "mkdtemp",
                    return_value=directory,
                ),
                patch.object(
                    production_live_test.engine,
                    "api_post",
                    return_value=response,
                ) as post,
            ):
                report, report_path = production_live_test.run_confirmed_live_test(
                    "private-test-key", confirmation="RUN"
                )

            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["actual_request_count"], 1)
            self.assertEqual(report["errors"], [{"category": "generation_failed"}])
            self.assertEqual(post.call_count, 1)
            self.assertTrue((Path(directory) / "model-response-01.txt").exists())
            saved_report = report_path.read_text(encoding="utf-8")
            self.assertNotIn("private generated text", saved_report)
            self.assertNotIn("private-test-key", saved_report)


if __name__ == "__main__":
    unittest.main()
