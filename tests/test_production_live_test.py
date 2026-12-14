import contextlib
import copy
from datetime import datetime
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import production_live_test
from test_engine import valid_case, valid_review
from test_modular_generation import (
    valid_blind_review,
    valid_foundation,
    valid_puzzle_blueprint,
    valid_script,
    valid_story_editor_review,
)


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


def report_spoiler_scan(report):
    sanitized = copy.deepcopy(report)
    for attempt in sanitized["request_attempts"]:
        timestamp = attempt.pop("started_at")
        if not isinstance(timestamp, str) or datetime.fromisoformat(timestamp).utcoffset() is None:
            raise ValueError("A request timestamp must be timezone-aware ISO-8601.")
    return json.dumps(sanitized, sort_keys=True)


class ProductionLiveTestControls(unittest.TestCase):
    def test_quality_diagnostics_are_reported_as_safe_categories(self):
        for category in (
            "case_mechanism_repeated",
            "stage_solvability_proof_invalid",
            "puzzle_review_answer_mismatch",
        ):
            with self.subTest(category=category):
                self.assertEqual(
                    production_live_test._validation_category(ValueError(category)),
                    category,
                )

        for check in (
            "fair_reasoning",
            "method_discoverable",
            "wording_unambiguous",
            "hints_progressive",
            "earlier_clues_recoverable",
        ):
            with self.subTest(check=check):
                self.assertEqual(
                    production_live_test._validation_category(
                        ValueError(
                            f"independent puzzle review rejected stage 1 ({check})"
                        )
                    ),
                    f"puzzle_review_{check}_failed",
                )

        self.assertEqual(
            production_live_test._validation_category(
                ValueError("puzzle_review_answer_mismatch: private answer 4831")
            ),
            "validation_rule_failed",
        )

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

        self.assertIn("gemini-3.8-flash", output.getvalue())
        self.assertIn("Thinking level: medium", output.getvalue())
        self.assertIn("Request timeout: 120 seconds", output.getvalue())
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

        self.assertIn("gemini-3.8-flash", output.getvalue())
        self.assertIn("Thinking level: medium", output.getvalue())
        self.assertIn("Request timeout: 120 seconds", output.getvalue())
        self.assertIn("Maximum requests: 2", output.getvalue())
        get_key.assert_called_once_with()
        run_test.assert_called_once_with(
            "test-key",
            confirmation="RUN",
            request_timeout_seconds=120,
            generation_path="production",
            request_policy="strict",
            progress_callback=production_live_test._print_progress_update,
        )

    def test_modular_cli_shows_five_request_budget_before_owner_confirmation(self):
        output = io.StringIO()
        with (
            patch("builtins.input", return_value="no"),
            patch.object(
                production_live_test.engine,
                "get_api_key",
                side_effect=AssertionError("credentials must not be read"),
            ),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(
                production_live_test.main(["--pipeline", "modular_experimental"]),
                0,
            )

        self.assertIn("Generation pipeline: modular_experimental", output.getvalue())
        self.assertIn("Maximum requests: 5", output.getvalue())
        self.assertIn("Cancelled; no API requests were made", output.getvalue())

    def test_confirmed_modular_cli_passes_explicit_pipeline_to_live_harness(self):
        output = io.StringIO()
        with (
            patch("builtins.input", return_value="RUN"),
            patch.object(
                production_live_test.engine, "get_api_key", return_value="test-key"
            ),
            patch.object(
                production_live_test,
                "run_confirmed_live_test",
                return_value=({"status": "passed"}, Path("private-report.json")),
            ) as run_test,
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(
                production_live_test.main(["--pipeline", "modular_experimental"]),
                0,
            )

        self.assertIn("Generation pipeline: modular_experimental", output.getvalue())
        self.assertIn("Maximum requests: 5", output.getvalue())
        run_test.assert_called_once_with(
            "test-key",
            confirmation="RUN",
            request_timeout_seconds=120,
            generation_path="modular_experimental",
            request_policy="strict",
            progress_callback=production_live_test._print_progress_update,
        )

    def test_confirmed_cli_displays_timeout_override_before_request_confirmation(self):
        output = io.StringIO()
        with (
            patch("builtins.input", return_value="no"),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(
                production_live_test.main(["--timeout-seconds", "180"]), 0
            )

        self.assertIn("Request timeout: 180 seconds", output.getvalue())
        self.assertIn("Maximum requests: 2", output.getvalue())
        self.assertIn("no API requests were made", output.getvalue())

    def test_confirmed_generation_is_capped_and_report_is_spoiler_free(self):
        case = valid_case()
        review = valid_review(case)
        responses = [
            model_response(case, (10, 20, 5)),
            model_response(review, (8, 12, 3)),
        ]
        responses[0]["candidates"][0]["content"]["parts"].insert(
            0, {"text": "private model thought", "thought": True}
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory) / "artifacts"
            directory.mkdir()
            with (
                patch.object(
                    production_live_test,
                    "_create_artifact_directory",
                    return_value=Path(directory),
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
            self.assertEqual(report["generation_path"], "production")
            self.assertEqual(report["model"], "gemini-3.8-flash")
            self.assertEqual(report["thinking_level"], "medium")
            self.assertEqual(report["request_timeout_seconds"], 120)
            self.assertEqual(report["maximum_request_count"], 2)
            self.assertEqual(report["actual_request_count"], 2)
            self.assertEqual(
                report["request_purposes"],
                ["story_generation", "puzzle_review"],
            )
            self.assertEqual(len(report["request_durations_seconds"]), 2)
            self.assertTrue(
                all(isinstance(value, float) for value in report["request_durations_seconds"])
            )
            self.assertEqual(report["token_usage"], {
                "prompt": 18,
                "candidate": 32,
                "thoughts": 8,
                "total": 58,
            })
            self.assertEqual(report["stage_count"], 5)
            self.assertEqual(report["tts_request_count"], 0)
            self.assertEqual(report["processing_stage"], "complete")
            self.assertEqual(report["provider_request_status"], "response_received")
            self.assertEqual(report["progress_file"], "progress.json")
            self.assertIsNone(report["error_category"])
            self.assertEqual(report["validation_failures"], [])
            self.assertEqual(post.call_count, 2)
            self.assertTrue(
                (Path(directory) / ".runtime" / "case_state.json").exists()
            )
            self.assertTrue(
                (Path(directory) / "SPOILERS" / "model-response-01.txt").exists()
            )
            self.assertTrue(
                (Path(directory) / "SPOILERS" / "model-response-02.txt").exists()
            )
            self.assertEqual(
                json.loads(
                    (
                        Path(directory) / "SPOILERS"
                        / "model-response-01.txt"
                    ).read_text(
                        encoding="utf-8"
                    )
                ),
                case,
            )
            self.assertNotIn(
                "private model thought",
                (
                    Path(directory) / "SPOILERS"
                    / "model-response-01.txt"
                ).read_text(
                    encoding="utf-8"
                ),
            )
            saved_report = report_path.read_text(encoding="utf-8")
            self.assertNotIn("The Test Case", saved_report)
            report_data = json.loads(saved_report)
            recovery_reference = report_data.pop(
                "generation_recovery_archive_reference"
            )
            if recovery_reference is not None:
                recovery_reference = recovery_reference.replace("\\", "/")
                self.assertRegex(
                    recovery_reference,
                    r"\Ageneration-recovery/[0-9a-f]{32}\.json\Z",
                )
            spoiler_scan = report_spoiler_scan(report_data)
            for stage in case["stages"]:
                self.assertNotIn(stage["answer"], spoiler_scan)
            self.assertNotIn("private-test-key", saved_report)
            self.assertNotIn(str(directory), saved_report)

    def test_spoiler_scan_distinguishes_timestamps_from_real_answer_leaks(self):
        report = {
            "request_attempts": [{
                "started_at": "2026-12-14T00:26:15.173020+00:00",
            }],
            "next_action": "Keep the local report.",
        }
        self.assertNotIn("3020", report_spoiler_scan(report))
        report["next_action"] = "The answer is 3020."
        self.assertIn("3020", report_spoiler_scan(report))
        report["request_attempts"][0]["started_at"] = "3020"
        with self.assertRaises(ValueError):
            report_spoiler_scan(report)

    def test_delayed_provider_response_reports_active_stage_and_elapsed_time(self):
        case = valid_case()
        review = valid_review(case)
        responses = iter([
            model_response(case, (10, 20, 5)),
            model_response(review, (8, 12, 3)),
        ])
        progress_events = []

        def delayed_response(*_args, **_kwargs):
            time.sleep(0.15)
            return next(responses)

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    production_live_test,
                    "_create_artifact_directory",
                    return_value=Path(directory),
                ),
                patch.object(
                    production_live_test,
                    "PROGRESS_INTERVAL_SECONDS",
                    0.02,
                ),
                patch.object(
                    production_live_test.engine,
                    "api_post",
                    side_effect=delayed_response,
                ) as post,
            ):
                report, _ = production_live_test.run_confirmed_live_test(
                    "private-test-key",
                    confirmation="RUN",
                    progress_callback=progress_events.append,
                )

            active_updates = [
                event
                for event in progress_events
                if event["status"] == "provider_request_in_progress"
            ]
            self.assertEqual(report["status"], "passed")
            self.assertEqual(post.call_count, 2)
            self.assertTrue(active_updates)
            delayed_update = next(
                event
                for event in active_updates
                if event["active_request_elapsed_seconds"] >= 0.1
            )
            self.assertEqual(delayed_update["current_stage"], "story_generation")
            self.assertTrue(delayed_update["provider_request_active"])
            self.assertGreaterEqual(
                delayed_update["active_request_elapsed_seconds"],
                0.1,
            )
            saved_progress = json.loads(
                (Path(directory) / "progress.json").read_text(encoding="utf-8")
            )
            self.assertEqual(saved_progress["status"], "completed")
            self.assertFalse(saved_progress["provider_request_active"])

    def test_interrupted_provider_request_keeps_uncertain_journal_and_report(self):
        progress_events = []
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    production_live_test,
                    "_create_artifact_directory",
                    return_value=Path(directory),
                ),
                patch.object(
                    production_live_test.engine,
                    "api_post",
                    side_effect=KeyboardInterrupt,
                ) as post,
            ):
                report, report_path = production_live_test.run_confirmed_live_test(
                    "private-test-key",
                    confirmation="RUN",
                    progress_callback=progress_events.append,
                )

            journal = json.loads(
                (Path(directory) / "request-journal.json").read_text(
                    encoding="utf-8"
                )
            )
            saved_progress = json.loads(
                (Path(directory) / "progress.json").read_text(encoding="utf-8")
            )
            self.assertEqual(report["status"], "cancelled")
            self.assertEqual(report["error_category"], "cancelled")
            self.assertEqual(report["actual_request_count"], 1)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(journal["attempts"][0]["status"], "in_progress")
            self.assertEqual(
                journal["attempts"][0]["billing_status"],
                "uncertain_until_response",
            )
            self.assertEqual(
                saved_progress["provider_request_status"],
                "uncertain_after_interruption",
            )
            self.assertEqual(
                json.loads(report_path.read_text(encoding="utf-8"))["status"],
                "cancelled",
            )
            self.assertNotIn("private-test-key", json.dumps(saved_progress))
            self.assertTrue(progress_events)

    def test_checkpoint_assessment_is_completed_offline_but_reports_incomplete_case(self):
        checkpoint = {
            "accepted_stages": {
                "story_architect": {"validated": True},
                "puzzle_designer": {"validated": True},
            },
            "last_validated_stage": "puzzle_designer",
            "remaining_mandatory_stages": [
                "modular_radio_drama_writer",
                "independent_puzzle_review",
                "story_editor_review",
            ],
        }
        budget_state = {
            "pipeline": "modular",
            "maximum_authorized_requests": 5,
            "submitted_request_count": 3,
            "attempts": [{
                "status": "failed",
                "billing_status_uncertain": True,
            }],
            "approved_context": {"theme_code": "11"},
            "accepted_checkpoints": checkpoint,
        }
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    production_live_test,
                    "_create_artifact_directory",
                    return_value=Path(directory),
                ),
                patch.object(
                    production_live_test.engine,
                    "generate_full_case",
                    side_effect=production_live_test.engine.GeminiGenerationError(
                        "request_budget_exhausted",
                        processing_stage="modular_radio_drama_writer",
                        request_count=3,
                        request_ceiling=5,
                        report_reference="generation-recovery/" + "a" * 32 + ".json",
                    ),
                ) as generate_case,
                patch.object(production_live_test.engine, "api_post") as post,
            ):
                report, report_path = (
                    production_live_test.run_confirmed_live_test(
                        "",
                        confirmation="ASSESS",
                        generation_path="modular_experimental",
                        continuation_budget_state=budget_state,
                        approved_additional_requests=0,
                    )
                )
                saved_report_status = json.loads(
                    report_path.read_text(encoding="utf-8")
                )["status"]

        self.assertEqual(report["operation_status"], "completed")
        self.assertEqual(report["status"], "assessed")
        self.assertEqual(report["adventure_status"], "incomplete")
        self.assertEqual(
            report["checkpoint_assessment_status"], "valid_prefix"
        )
        self.assertEqual(report["processing_stage"], "modular_radio_drama_writer")
        self.assertEqual(report["actual_request_count"], 0)
        self.assertEqual(report["cumulative_provider_requests"], 3)
        self.assertEqual(report["prior_billing_uncertain_request_count"], 1)
        self.assertEqual(report["last_validated_stage"], "puzzle_designer")
        self.assertEqual(
            report["remaining_mandatory_stages"],
            checkpoint["remaining_mandatory_stages"],
        )
        self.assertIn("adventure remains incomplete", report["next_action"])
        self.assertEqual(
            generate_case.call_args.kwargs["additional_request_limit"], 0
        )
        post.assert_not_called()
        self.assertEqual(saved_report_status, "assessed")

    def test_modular_comparison_harness_runs_five_mocked_requests(self):
        foundation = valid_foundation(
            theme=production_live_test.engine.THEMES["11"]["name"]
        )
        puzzles = valid_puzzle_blueprint(foundation)
        script = valid_script(foundation, puzzles)
        case = production_live_test.engine.modular_generation._build_case(
            foundation, puzzles, script
        )
        responses = [
            model_response(foundation, (10, 20, 5)),
            model_response(puzzles, (10, 20, 5)),
            model_response(script, (10, 20, 5)),
            model_response(valid_blind_review(case), (10, 20, 5)),
            model_response(valid_story_editor_review(), (10, 20, 5)),
        ]
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    production_live_test,
                    "_create_artifact_directory",
                    return_value=Path(directory),
                ),
                patch.object(
                    production_live_test.engine,
                    "api_post",
                    side_effect=responses,
                ) as post,
            ):
                report, _ = production_live_test.run_confirmed_live_test(
                    "private-test-key",
                    confirmation="RUN",
                    generation_path="modular_experimental",
                )

        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["generation_path"], "modular_experimental")
        self.assertEqual(report["maximum_request_count"], 5)
        self.assertEqual(report["actual_request_count"], 5)
        self.assertEqual(
            report["request_purposes"],
            list(production_live_test.engine.modular_generation.REQUEST_SEQUENCE),
        )
        self.assertTrue(report["case_structure_validated"])
        self.assertTrue(report["puzzle_review_passed"])
        self.assertTrue(report["story_editor_passed"])
        self.assertTrue(report["isolated_game_state_saved"])
        self.assertEqual(post.call_count, 5)

    def test_failed_live_generation_does_not_retry_or_expose_model_text(self):
        response = model_response("private generated text", (4, 3, 1))
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    production_live_test,
                    "_create_artifact_directory",
                    return_value=Path(directory),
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
            self.assertEqual(len(report["errors"]), 1)
            self.assertEqual(
                report["errors"][0]["category"], "case_response_not_object"
            )
            self.assertEqual(
                report["errors"][0]["exception_type"], "GeminiGenerationError"
            )
            self.assertEqual(
                report["errors"][0]["processing_stage"],
                "production_validation",
            )
            self.assertEqual(report["errors"][0]["request_count"], 1)
            self.assertEqual(report["errors"][0]["request_ceiling"], 2)
            self.assertEqual(report["error_category"], "case_response_not_object")
            self.assertEqual(
                report["validation_failures"], ["case_response_not_object"]
            )
            self.assertFalse(report["case_structure_validated"])
            self.assertFalse(report["puzzle_review_passed"])
            self.assertEqual(report["processing_stage"], "story_generation")
            self.assertEqual(
                report["provider_request_status"],
                "response_received",
            )
            self.assertEqual(
                report["local_outcome"],
                "provider_succeeded_but_local_processing_rejected_or_failed",
            )
            self.assertEqual(post.call_count, 1)
            self.assertTrue(
                (Path(directory) / "SPOILERS" / "model-response-01.txt").exists()
            )
            saved_report = report_path.read_text(encoding="utf-8")
            self.assertNotIn("private generated text", saved_report)
            self.assertNotIn("private-test-key", saved_report)

    def test_live_request_failures_are_sanitized_and_never_retried(self):
        failures = (
            (
                production_live_test.engine.GeminiRequestError("timeout"),
                "timeout",
                None,
                "uncertain_until_response",
                "uncertain_until_response",
                None,
                "provider_request_failed_or_response_not_observed",
            ),
            (
                production_live_test.engine.GeminiRequestError(
                    "provider_error", status_code=503
                ),
                "provider_error",
                503,
                "provider_error_response_received",
                "provider_error_response_received_unverified",
                False,
                "provider_error_response_received",
            ),
            (
                production_live_test.engine.GeminiRequestError(
                    "provider_error", status_code=401
                ),
                "provider_error",
                401,
                "permanent_rejection",
                "provider_error_response_received_unverified",
                False,
                "provider_permanently_rejected_request",
            ),
            (
                production_live_test.engine.GeminiRequestError(
                    "provider_error", status_code=429
                ),
                "provider_error",
                429,
                "rate_limited_or_quota_rejected",
                "provider_error_response_received_unverified",
                False,
                "provider_returned_rate_limit_or_quota_rejection",
            ),
            (
                production_live_test.engine.GeminiRequestError(
                    "provider_error", status_code=504
                ),
                "provider_error",
                504,
                "timeout_response_billing_uncertain",
                "uncertain_after_timeout_response",
                False,
                "provider_timeout_response_received_billing_uncertain",
            ),
        )
        for (
            error,
            category,
            status_code,
            provider_request_status,
            billing_status,
            provider_request_active,
            outcome,
        ) in failures:
            with self.subTest(category=category), tempfile.TemporaryDirectory() as directory:
                with (
                    patch.object(
                        production_live_test,
                        "_create_artifact_directory",
                        return_value=Path(directory),
                    ),
                    patch.object(
                        production_live_test.engine,
                        "api_post",
                        side_effect=error,
                    ) as post,
                ):
                    report, report_path = (
                        production_live_test.run_confirmed_live_test(
                            "private-test-key", confirmation="RUN"
                        )
                    )

                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["actual_request_count"], 1)
                self.assertEqual(report["error_category"], category)
                expected_error = {
                    "category": category,
                    "exception_type": "GeminiRequestError",
                }
                if status_code is not None:
                    expected_error["status_code"] = status_code
                    expected_error["billing_status_uncertain"] = status_code == 504
                self.assertEqual(len(report["errors"]), 1)
                for field, value in expected_error.items():
                    self.assertEqual(report["errors"][0][field], value)
                self.assertEqual(
                    report["errors"][0]["generation_failure"]["category"],
                    category,
                )
                self.assertEqual(
                    report["errors"][0]["generation_failure"]["exception_type"],
                    "GeminiGenerationError",
                )
                self.assertEqual(post.call_count, 1)
                self.assertEqual(len(report["request_durations_seconds"]), 1)
                self.assertEqual(
                    report["provider_request_active"],
                    provider_request_active,
                )
                self.assertEqual(
                    report["provider_request_status"],
                    provider_request_status,
                )
                self.assertEqual(report["local_outcome"], outcome)
                self.assertTrue(report["next_action"])
                request_journal = json.loads(
                    (Path(directory) / "request-journal.json").read_text(
                        encoding="utf-8"
                    )
                )
                attempt = request_journal["attempts"][0]
                self.assertEqual(attempt["billing_status"], billing_status)
                self.assertEqual(
                    attempt["provider_request_status"],
                    provider_request_status,
                )
                self.assertEqual(attempt["outcome"], outcome)
                saved_report = report_path.read_text(encoding="utf-8")
                self.assertNotIn("private-test-key", saved_report)
                self.assertNotIn("private", saved_report)

    def test_saved_response_can_be_validated_offline_without_exposing_story(self):
        case = valid_case()
        case["stages"][1]["answer"] = case["stages"][0]["answer"]
        private_marker = "private story detail"
        case["case_title"] = private_marker
        with tempfile.TemporaryDirectory() as directory:
            response_path = Path(directory) / "model-response-01.txt"
            response_path.write_text(json.dumps(case), encoding="utf-8")
            with patch.object(
                production_live_test.engine,
                "api_post",
                side_effect=AssertionError("offline validation must not call Gemini"),
            ) as post:
                report = production_live_test._validate_saved_response(response_path)

            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["error_category"], "stage_answer_duplicate")
            self.assertEqual(
                report["validation_failures"], ["stage_answer_duplicate"]
            )
            self.assertNotIn(private_marker, json.dumps(report))
            post.assert_not_called()

    def test_saved_response_validator_uses_hard_dialogue_word_count_boundaries(self):
        for word_count, accepted in (
            (49, False),
            (50, True),
            (70, True),
            (130, True),
            (200, True),
            (201, False),
        ):
            with self.subTest(word_count=word_count):
                case = valid_case()
                case["stages"][0]["dialogue_turns"] = [{
                    "speaker": "William Murdoch",
                    "text": " ".join(["x"] * word_count),
                }]
                with tempfile.TemporaryDirectory() as directory:
                    response_path = Path(directory) / "model-response-01.txt"
                    response_path.write_text(json.dumps(case), encoding="utf-8")
                    with patch.object(
                        production_live_test.engine,
                        "api_post",
                        side_effect=AssertionError(
                            "saved-response validation must not call Gemini"
                        ),
                    ) as post:
                        report = production_live_test._validate_saved_response(
                            response_path
                        )

                expected_status = "passed" if accepted else "failed"
                self.assertEqual(report["status"], expected_status)
                if accepted:
                    self.assertIsNone(report["error_category"])
                else:
                    self.assertEqual(
                        report["error_category"], "stage_dialogue_word_count"
                    )
                post.assert_not_called()

    def test_saved_response_validator_requires_production_puzzle_metadata(self):
        case = valid_case()
        case["stages"][0].pop("reasoning_pattern")
        with tempfile.TemporaryDirectory() as directory:
            response_path = Path(directory) / "model-response-01.txt"
            response_path.write_text(json.dumps(case), encoding="utf-8")
            report = production_live_test._validate_saved_response(response_path)

        self.assertEqual(report["status"], "failed")
        self.assertEqual(
            report["error_category"], "stage_reasoning_pattern_missing"
        )
        self.assertEqual(
            report["validation_failures"], ["stage_reasoning_pattern_missing"]
        )

    def test_failure_categories_cover_independent_production_rules(self):
        cases = (
            (
                "stage_answer_reserved",
                lambda case: case["stages"][0].update(answer="1101"),
            ),
            (
                "stage_answer_duplicate",
                lambda case: case["stages"][1].update(
                    answer=case["stages"][0]["answer"]
                ),
            ),
            (
                "stage_dialogue_word_count",
                lambda case: case["stages"][0]["dialogue_turns"][0].update(
                    text="private dialogue marker"
                ),
            ),
            (
                "stage_solvability_proof_invalid",
                lambda case: case["stages"][0].update(
                    solvability_proof="The clues lead to another result."
                ),
            ),
            (
                "stage_puzzle_style_unsupported",
                lambda case: case["stages"][0].update(puzzle_style="unknown_style"),
            ),
            (
                "stage_wrong_reactions_insufficient",
                lambda case: case["stages"][0].update(wrong_reactions=[]),
            ),
            (
                "case_summary_missing",
                lambda case: case.pop("case_summary"),
            ),
            (
                "case_title_missing",
                lambda case: case.pop("case_title"),
            ),
            (
                "case_failure_endings_not_distinct",
                lambda case: case.update(
                    failure_endings=[
                        "A distinct failure.",
                        "Another distinct failure.",
                        "A distinct failure.",
                    ]
                ),
            ),
        )
        for expected_category, invalidate in cases:
            with self.subTest(category=expected_category):
                case = valid_case()
                invalidate(case)
                response = model_response(case, (4, 3, 1))
                with tempfile.TemporaryDirectory() as directory:
                    with (
                        patch.object(
                            production_live_test,
                            "_create_artifact_directory",
                            return_value=Path(directory),
                        ),
                        patch.object(
                            production_live_test.engine,
                            "api_post",
                            return_value=response,
                        ),
                    ):
                        report, report_path = (
                            production_live_test.run_confirmed_live_test(
                                "private-test-key", confirmation="RUN"
                            )
                        )

                    self.assertEqual(report["error_category"], expected_category)
                    self.assertEqual(
                        report["validation_failures"], [expected_category]
                    )
                    self.assertFalse(report["case_structure_validated"])
                    saved_report = report_path.read_text(encoding="utf-8")
                    self.assertNotIn("private-test-key", saved_report)
                    self.assertNotIn("private dialogue marker", saved_report)

    def test_review_failure_keeps_structure_status_and_only_reports_safe_check(self):
        case = valid_case()
        review = valid_review(case)
        review["stages"][0]["unique_solution"] = False
        review["stages"][0]["issues"] = ["spoiler-only private review text"]
        responses = [
            model_response(case, (4, 3, 1)),
            model_response(review, (4, 3, 1)),
        ]
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    production_live_test,
                    "_create_artifact_directory",
                    return_value=Path(directory),
                ),
                patch.object(
                    production_live_test.engine,
                    "api_post",
                    side_effect=responses,
                ),
            ):
                report, report_path = production_live_test.run_confirmed_live_test(
                    "private-test-key", confirmation="RUN"
                )

            self.assertEqual(report["status"], "failed")
            self.assertTrue(report["case_structure_validated"])
            self.assertFalse(report["puzzle_review_passed"])
            self.assertEqual(
                report["error_category"],
                "puzzle_review_unique_solution_failed",
            )
            self.assertEqual(
                report["validation_failures"],
                ["puzzle_review_unique_solution_failed"],
            )
            saved_report = report_path.read_text(encoding="utf-8")
            self.assertNotIn("spoiler-only private review text", saved_report)
            self.assertNotIn("private-test-key", saved_report)

    def test_artifacts_use_unique_timestamped_desktop_result_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            desktop = Path(directory) / "Desktop"
            with patch.object(
                production_live_test, "_desktop_directory", return_value=desktop
            ):
                first = production_live_test._create_artifact_directory()
                second = production_live_test._create_artifact_directory()

            self.assertEqual(
                first.parent, desktop / "BooMyers-Test-Results"
            )
            self.assertNotEqual(first, second)
            self.assertRegex(first.name, r"^production-test-\d{8}-\d{6}-\d{6}$")
            self.assertTrue(first.is_dir())
            self.assertTrue(second.is_dir())


if __name__ == "__main__":
    unittest.main()
