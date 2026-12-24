import base64
import copy
import io
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import urllib.error
import wave
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mystery_phone import audio_library, creative_resources, engine
from mystery_phone.audio_collections import (
    LYRIA_3_CLIP_MODEL,
    LYRIA_3_PRO_MODEL,
    SHARED_PROCEDURAL_ASSETS,
    collection_manifest,
    operator_phrase_manifest,
)
from mystery_phone.audio_preparation import (
    GoogleLyriaMusicSource,
    WikimediaCommonsSource,
)
import comparative_test
from test_engine import tts_response, valid_case, valid_review
from test_modular_generation import (
    valid_blind_review,
    valid_foundation,
    valid_puzzle_blueprint,
    valid_script,
    valid_story_editor_review,
)
from test_production_live_test import model_response


class MockProviderResponse(io.BytesIO):
    def __init__(self, content, url, status=200):
        super().__init__(content)
        self.url = url
        self.status = status

    def geturl(self):
        return self.url

    def getcode(self):
        return self.status


class MockProviderOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        if not self.responses:
            raise AssertionError("Unexpected provider request.")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return MockProviderResponse(response, request.full_url)


def _wav_bytes(seconds=0.25, sample_rate=24000):
    sample_count = round(seconds * sample_rate)
    samples = (
        int(4000 * math.sin(2 * math.pi * 440 * index / sample_rate))
        for index in range(sample_count)
    )
    audio = io.BytesIO()
    with wave.open(audio, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(sample_rate)
        stream.writeframes(struct.pack(f"<{sample_count}h", *samples))
    return audio.getvalue()


def _commons_search_response(audio_content):
    return json.dumps({
        "query": {
            "pages": [{
                "pageid": 23,
                "title": "File:Snow in a forest.wav",
                "categories": [{"title": "Category:Snow"}],
                "imageinfo": [{
                    "url": "https://upload.wikimedia.org/wikipedia/commons/2/23/snow.wav",
                    "mime": "audio/wav",
                    "size": len(audio_content),
                    "extmetadata": {
                        "LicenseShortName": {"value": "CC0"},
                        "LicenseUrl": {
                            "value": "https://creativecommons.org/publicdomain/zero/1.0/"
                        },
                        "Artist": {"value": "Simulated Commons contributor"},
                        "ImageDescription": {
                            "value": "Snow falling gently in a forest."
                        },
                    },
                }],
            }],
        },
    }).encode("utf-8")


def _isolated_library(results_root, library_id="default"):
    return audio_library.AudioLibrary(
        Path(results_root) / "resources" / "audio-libraries" / library_id,
        seed=False,
        low_space_min_bytes=0,
    )


class ComparativeTestTests(unittest.TestCase):
    def test_previous_usage_summary_separates_known_and_unknown_requests(self):
        budget_state = {
            "attempts": [
                {
                    "response": {
                        "usageMetadata": {
                            "promptTokenCount": 100,
                            "candidatesTokenCount": 40,
                            "thoughtsTokenCount": 10,
                        }
                    }
                },
                {"status": "failed"},
            ]
        }
        with patch.object(
            comparative_test.production_live_test,
            "_token_cost_estimate",
            return_value=0.00025,
        ) as estimate:
            summary = comparative_test._previous_usage_summary(
                budget_state, 2
            )

        estimate.assert_called_once_with({
            "prompt": 100,
            "candidate": 40,
            "thoughts": 10,
        })
        self.assertEqual(summary["previous_usage_status"], "partial")
        self.assertEqual(
            summary["previous_usage_requests_with_token_metadata"], 1
        )
        self.assertEqual(
            summary["previous_usage_requests_without_token_metadata"], 1
        )
        self.assertEqual(
            summary["previous_known_usage_estimated_text_cost_usd"], 0.00025
        )

    def test_previous_usage_summary_rejects_mismatched_request_history(self):
        summary = comparative_test._previous_usage_summary(
            {"attempts": [{"status": "response_received"}]}, 2
        )

        self.assertEqual(summary["previous_usage_status"], "unverifiable")
        self.assertEqual(
            summary["previous_usage_requests_without_token_metadata"], 2
        )
        self.assertIsNone(
            summary["previous_known_usage_estimated_text_cost_usd"]
        )

    def test_continuation_stops_when_request_history_count_is_inconsistent(self):
        manifest = {
            "run_id": "mismatched-budget-history",
            "pipelines": ["modular_experimental"],
            "maximum_authorized_text_requests": 5,
            "offline_assessments": {},
            "continuation_attempts": [],
        }
        budget_state = {
            "pipeline": "modular",
            "maximum_authorized_requests": 5,
            "submitted_request_count": 2,
            "attempts": [{"status": "response_received"}],
            "approved_context": {"theme_code": "11"},
            "accepted_checkpoints": {
                "accepted_stages": {"story_architect": {"status": "accepted"}}
            },
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            run_directory = Path(temporary_directory) / "comparison"
            pipeline_directory = (
                run_directory / "pipelines" / "modular_experimental"
            )
            pipeline_directory.mkdir(parents=True)
            comparative_test._write_json(
                pipeline_directory / "report.json",
                {"generation_path": "modular_experimental"},
            )
            with (
                patch.object(
                    comparative_test,
                    "resume_saved_comparison",
                    return_value=(
                        {"modular_experimental": {"status": "failed"}},
                        manifest,
                    ),
                ),
                patch.object(
                    comparative_test,
                    "_read_generation_budget_state",
                    return_value=budget_state,
                ),
                patch.object(
                    comparative_test,
                    "_resolve_frozen_audio_library",
                    return_value=Path(temporary_directory) / "frozen-audio",
                ),
                patch.object(
                    comparative_test.audio_library,
                    "AudioLibrary",
                    return_value=object(),
                ),
                patch.object(
                    comparative_test.production_live_test,
                    "run_confirmed_live_test",
                ) as assess_checkpoints,
            ):
                assessment, _reports, _manifest = (
                    comparative_test.assess_saved_modular_continuation(
                        run_directory
                    )
                )

        assess_checkpoints.assert_not_called()
        self.assertEqual(
            assessment["provider_requests_previously_submitted"], 2
        )
        self.assertEqual(assessment["additional_requests_permitted"], 0)
        self.assertFalse(assessment["continuation_available"])
        self.assertIn(
            "does not match the cumulative request count",
            assessment["recommended_next_action"],
        )

    @unittest.skipUnless(os.name == "nt", "Windows 8.3 paths require Windows.")
    def test_frozen_catalogue_resolves_real_windows_short_path_alias(self):
        import ctypes

        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = (
                Path(temporary_directory)
                / "Owner Workspace"
                / "Desktop BooMyers-Test-Results"
            )
            run_directory = results_root / "comparisons" / "legacy run"
            snapshot = (
                run_directory
                / "resources"
                / "audio catalogue snapshot"
            )
            snapshot.mkdir(parents=True)
            (snapshot / "catalog.v1.json").write_text(
                "{}", encoding="utf-8"
            )
            buffer = ctypes.create_unicode_buffer(32768)
            get_short_path = ctypes.windll.kernel32.GetShortPathNameW
            get_short_path.argtypes = (
                ctypes.c_wchar_p,
                ctypes.c_wchar_p,
                ctypes.c_uint,
            )
            get_short_path.restype = ctypes.c_uint
            length = get_short_path(
                str(snapshot), buffer, len(buffer)
            )
            if not length or length >= len(buffer):
                self.skipTest("Windows did not provide an 8.3 path alias.")
            short_path = Path(buffer.value)
            if os.path.normcase(str(short_path)) == os.path.normcase(
                str(snapshot)
            ):
                self.skipTest("8.3 name generation is disabled on this volume.")
            self.assertTrue(os.path.samefile(short_path, snapshot))

            resolved = comparative_test._resolve_frozen_audio_library(
                run_directory,
                results_root,
                {"audio_library_relative_path": str(short_path)},
            )

        self.assertEqual(resolved, snapshot.resolve())

    def test_frozen_catalogue_resolves_relocated_windows_manifest_path(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "Desktop BooMyers-Test-Results"
            run_directory = results_root / "comparisons" / "legacy-a23-run"
            snapshot = run_directory / "resources" / "audio-library"
            snapshot.mkdir(parents=True)
            (snapshot / "catalog.v1.json").write_text("{}", encoding="utf-8")
            old_absolute_path = (
                "C:\\Users\\Owner\\Desktop\\BooMyers-Test-Results\\"
                "comparisons\\legacy-a23-run\\resources\\audio-library"
            )

            resolved = comparative_test._resolve_frozen_audio_library(
                run_directory,
                results_root,
                {"audio_library_relative_path": old_absolute_path},
            )

        self.assertEqual(resolved, snapshot.resolve())

    def test_legacy_revision_manifest_is_not_mistaken_for_frozen_audio(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            run_directory = results_root / "comparisons" / "legacy-run"
            run_directory.mkdir(parents=True)
            (run_directory / "audio-catalogue-revisions.json").write_text(
                "{}", encoding="utf-8"
            )

            with self.assertRaisesRegex(
                comparative_test.ComparativeTestError,
                "Revision metadata is not a restorable audio snapshot",
            ):
                comparative_test._resolve_frozen_audio_library(
                    run_directory, results_root, {}
                )

    def test_audio_journal_saves_do_not_count_as_provider_attempts(self):
        usage = {
            "promptTokensDetails": [
                {"modality": "TEXT", "tokenCount": 20}
            ],
            "candidatesTokensDetails": [
                {"modality": "AUDIO", "tokenCount": 30}
            ],
        }
        provider_attempts = [
            {
                "request_number": number,
                "model": engine.TTS_PRIMARY_MODEL,
                "status": "succeeded",
                "usage": usage,
            }
            for number in (1, 2)
        ]
        journal = {
            "schema_version": 1,
            "maximum_authorized_requests": 5,
            "attempts": provider_attempts,
        }

        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "tts-request-journal.json"
            for _ in range(5):
                comparative_test._record_audio_attempt(path, journal)
            saved_journal = comparative_test._read_json(path)
            with patch.object(
                comparative_test, "_pricing_is_current", return_value=True
            ):
                cost = comparative_test._audio_usage_cost(saved_journal)

        self.assertEqual(len(provider_attempts), 2)
        self.assertEqual(len(saved_journal["attempts"]), 2)
        self.assertEqual(cost["priced_attempts"], 2)
        self.assertEqual(cost["unpriced_attempts"], 0)

    def test_completed_offline_assessment_reports_incomplete_adventure(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            report_path = comparative_test._write_diagnostic_report(
                Path(temporary_directory),
                "Resume comparison offline",
                "completed",
                result={
                    "adventure_status": "failed",
                    "pipeline_results": {"modular_experimental": "failed"},
                    "offline_assessments": {
                        "modular_experimental": {
                            "offline_assessment_status": "failed",
                            "processing_stage": "modular_radio_drama_writer",
                            "saved_responses_reused": 4,
                            "provider_requests_previously_submitted": 5,
                            "billing_uncertain_previous_requests": 1,
                        }
                    },
                },
            )
            report = report_path.read_text(encoding="utf-8")

        self.assertIn("Adventure Status: failed", report)
        self.assertIn("modular_experimental: failed", report)
        self.assertIn("The offline assessment completed, but the adventure is failed.", report)
        self.assertNotIn("No recovery action is currently required.", report)

    def test_modular_assessment_uses_latest_continuation_budget_without_provider_requests(self):
        run_id = "offline-checkpoint-assessment"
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
            "submitted_request_count": 1,
            "attempts": [{
                "status": "failed",
                "billing_status_uncertain": True,
            }],
            "approved_context": {"theme_code": "11"},
            "accepted_checkpoints": checkpoint,
        }
        continuation_budget_state = copy.deepcopy(budget_state)
        continuation_budget_state["submitted_request_count"] = 2
        continuation_budget_state["attempts"].append({
            "status": "succeeded",
            "billing_status_uncertain": False,
        })
        manifest = {
            "run_id": run_id,
            "pipelines": ["modular_experimental"],
            "maximum_authorized_text_requests": 5,
            "request_policy": "strict",
            "resolved_theme_code": "11",
            "difficulty": 1,
            "creative_selection": {},
            "continuation_attempts": [],
        }

        with tempfile.TemporaryDirectory() as temporary_directory:
            run_directory = Path(temporary_directory) / "comparison"
            pipeline_directory = (
                run_directory / "pipelines" / "modular_experimental"
            )
            runtime = pipeline_directory / ".runtime"
            recovery = runtime / "generation-recovery"
            recovery.mkdir(parents=True)
            comparative_test._write_json(
                run_directory / "run-manifest.json", manifest
            )
            original_reference = "generation-recovery/" + "a" * 32 + ".json"
            comparative_test._write_json(
                recovery / ("a" * 32 + ".json"), budget_state
            )
            comparative_test._write_json(
                pipeline_directory / "report.json",
                {
                    "generation_recovery_archive_reference": original_reference,
                },
            )
            continuation_directory = (
                pipeline_directory / "CONTINUATIONS" / "prior-attempt"
            )
            continuation_recovery = (
                continuation_directory
                / ".runtime"
                / "generation-recovery"
            )
            continuation_recovery.mkdir(parents=True)
            comparative_test._write_json(
                continuation_recovery / ("c" * 32 + ".json"),
                continuation_budget_state,
            )
            manifest["continuation_attempts"].append({
                "attempt_id": "prior-attempt",
                "pipeline": "modular_experimental",
                "status": "in_progress",
                "artifact_directory": (
                    "pipelines/modular_experimental/CONTINUATIONS/"
                    "prior-attempt"
                ),
                "prior_cumulative_provider_requests": 1,
                "approved_additional_requests": 2,
                "cumulative_provider_requests": 1,
            })
            comparative_test._write_json(
                run_directory / "run-manifest.json", manifest
            )

            def checkpoint_assessment(api_key, **options):
                self.assertEqual(api_key, "")
                self.assertEqual(options["confirmation"], "ASSESS")
                self.assertEqual(options["approved_additional_requests"], 0)
                self.assertEqual(
                    options["continuation_budget_state"]["submitted_request_count"],
                    2,
                )
                attempt_directory = Path(options["artifact_directory"])
                assessment_runtime = (
                    attempt_directory
                    / ".runtime"
                    / "generation-recovery"
                )
                assessment_runtime.mkdir(parents=True)
                assessment_reference = (
                    "generation-recovery/" + "b" * 32 + ".json"
                )
                assessed_budget = copy.deepcopy(continuation_budget_state)
                assessed_budget["checkpoint_assessment_marker"] = (
                    "revalidated_offline"
                )
                comparative_test._write_json(
                    assessment_runtime / ("b" * 32 + ".json"),
                    assessed_budget,
                )
                report = {
                    "status": "assessed",
                    "operation_status": "completed",
                    "adventure_status": "incomplete",
                    "checkpoint_assessment_status": "valid_prefix",
                    "processing_stage": "modular_radio_drama_writer",
                    "actual_request_count": 0,
                    "last_validated_stage": "puzzle_designer",
                    "remaining_mandatory_stages": (
                        checkpoint["remaining_mandatory_stages"]
                    ),
                    "generation_recovery_archive_reference": (
                        assessment_reference
                    ),
                    "next_action": "Review the remaining authorized budget.",
                }
                report_path = attempt_directory / "report.json"
                comparative_test._write_json(report_path, report)
                return report, report_path

            with (
                patch.object(
                    comparative_test,
                    "resume_saved_comparison",
                    return_value=(
                        {
                            "modular_experimental": {
                                "status": "failed",
                            }
                        },
                        manifest,
                    ),
                ),
                patch.object(
                    comparative_test,
                    "_resolve_frozen_audio_library",
                    return_value=Path(temporary_directory) / "frozen-audio",
                ),
                patch.object(
                    comparative_test.audio_library,
                    "AudioLibrary",
                    return_value=object(),
                ),
                patch.object(
                    comparative_test,
                    "creative_context_from_selection",
                    return_value=None,
                ),
                patch.object(
                    comparative_test.production_live_test,
                    "run_confirmed_live_test",
                    side_effect=checkpoint_assessment,
                ) as assess_checkpoints,
            ):
                assessment, _reports, _manifest = (
                    comparative_test.assess_saved_modular_continuation(
                        run_directory
                    )
                )

        assess_checkpoints.assert_called_once()
        self.assertEqual(assessment["offline_provider_requests"], 0)
        self.assertEqual(assessment["checkpoint_assessment_status"], "valid_prefix")
        self.assertEqual(
            assessment["checkpoint_assessment_processing_stage"],
            "modular_radio_drama_writer",
        )
        self.assertEqual(
            assessment["provider_requests_previously_submitted"], 2
        )
        self.assertEqual(
            assessment["billing_uncertain_previous_requests"], 1
        )
        self.assertEqual(assessment["additional_requests_permitted"], 3)
        self.assertEqual(
            assessment["minimum_requests_for_remaining_mandatory_stages"], 3
        )
        self.assertTrue(assessment["continuation_available"])
        self.assertEqual(assessment["adventure_status"], "incomplete")
        self.assertEqual(
            assessment["checkpoint_source"], "interrupted_continuation"
        )

    def test_paid_continuation_requires_distinct_confirmation_before_provider_work(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            run_directory = Path(temporary_directory)
            comparative_test._write_json(
                run_directory / "run-manifest.json",
                {
                    "run_id": "a23-test-continuation",
                    "pipelines": ["modular_experimental"],
                },
            )
            assessment = {
                "run_id": "a23-test-continuation",
                "pipeline": "modular_experimental",
                "offline_provider_requests": 0,
            }
            with patch.object(
                comparative_test.production_live_test,
                "run_confirmed_live_test",
            ) as provider_run:
                with self.assertRaises(PermissionError):
                    comparative_test.continue_saved_modular_comparison(
                        run_directory,
                        assessment,
                        api_key="offline-test-key",
                        approved_additional_requests=1,
                        confirmation="RUN",
                    )

        provider_run.assert_not_called()

    def test_preparation_report_names_successes_and_technical_failure_reasons(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            report_path = comparative_test._write_diagnostic_report(
                Path(temporary_directory),
                "Prepare Commons audio",
                "completed_with_errors",
                result={
                    "successful_recordings": 1,
                    "failed_recordings": 1,
                    "items": [
                        {
                            "asset_id": "test.music.success",
                            "source_kind": "google_lyria",
                            "status": "completed",
                        },
                        {
                            "asset_id": "test.commons.rejected",
                            "processing_stage": "technical_validation",
                            "status": "failed",
                            "error": "No licensed candidate passed technical audio validation.",
                            "source_diagnostics": {
                                "candidates_rejected_for_technical_reasons": 1,
                                "technical_rejection_details": [
                                    "File:broken.ogg: The uploaded file is not decodable audio."
                                ],
                            },
                        },
                    ],
                },
            )
            report = report_path.read_text(encoding="utf-8")

        self.assertIn("Successful recording: test.music.success", report)
        self.assertIn("test.commons.rejected", report)
        self.assertIn("technical_validation", report)
        self.assertIn("The uploaded file is not decodable audio.", report)

    def test_main_menu_option_four_routes_to_free_audio_preparation(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            output = io.StringIO()
            with (
                patch("builtins.input", side_effect=["4", "1", "NO"]),
                redirect_stdout(output),
            ):
                result = comparative_test.main(
                    ["--results-root", str(results_root)]
                )
            report_files = list((results_root / "diagnostics").glob("*.txt"))
            self.assertEqual(len(report_files), 1)
            diagnostic_lines = [
                line.removeprefix("DIAGNOSTIC REPORT: ")
                for line in output.getvalue().splitlines()
                if line.startswith("DIAGNOSTIC REPORT: ")
            ]
            self.assertEqual(len(diagnostic_lines), 1)
            displayed_report = Path(diagnostic_lines[0])
            self.assertTrue(displayed_report.is_file())
            report = displayed_report.read_text(encoding="utf-8")
        self.assertEqual(result, 0)
        self.assertIn("Select a curated audio collection", output.getvalue())
        self.assertIn("No audio preparation was started.", output.getvalue())
        self.assertIn("Operation: Prepare a curated free/procedural or Commons audio collection", report)
        self.assertIn("Status: cancelled", report)

    def test_any_theme_comparison_menu_excludes_retired_murdoch_theme(self):
        output = io.StringIO()
        with (
            patch("builtins.input", side_effect=["4", "1", "1"]),
            redirect_stdout(output),
        ):
            theme_code, difficulty = comparative_test._ask_theme_and_difficulty()

        self.assertNotEqual(theme_code, "32")
        self.assertEqual(difficulty, 1)
        self.assertNotIn("Murdoch Mysteries", output.getvalue())
        self.assertNotIn("dial code 32", output.getvalue())

    def test_default_results_root_uses_desktop_and_reuses_existing_documents_library(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            desktop = root / "Desktop"
            default_root = desktop / "BooMyers-Test-Results" / "Assignment-23"
            legacy_root = root / "Documents" / "BooMyers-Test-Results" / "Assignment-23"
            old_library = audio_library.AudioLibrary(
                legacy_root / "resources" / "audio-libraries" / "default",
                seed=False,
                low_space_min_bytes=0,
            )
            old_asset = old_library.add_recording(
                "test.local.existing",
                _wav_bytes(),
                "existing.wav",
                {
                    "display_name": "Existing recording",
                    "category": "ambience",
                    "description": "Already prepared.",
                    "intended_use": "Keep without copying.",
                    "source": "Original local recording",
                    "attribution": "Local test",
                    "licence": "Original",
                    "suggested_duration_limits": {
                        "minimum_seconds": 0.1,
                        "maximum_seconds": 10,
                    },
                },
            )
            with (
                patch.object(
                    comparative_test.production_live_test,
                    "_desktop_directory",
                    return_value=desktop,
                ),
                patch.object(
                    comparative_test,
                    "_legacy_results_root",
                    return_value=legacy_root,
                ),
            ):
                self.assertEqual(comparative_test.default_results_root(), default_root)
                selected_library = comparative_test.diagnostic_audio_library(
                    default_root
                )
                self.assertEqual(selected_library.root, old_library.root)
                self.assertEqual(
                    selected_library.get_asset(old_asset["id"])["revision"], 1
                )
                self.assertFalse(
                    (
                        default_root
                        / "resources"
                        / "audio-libraries"
                        / "default"
                        / "catalog.v1.json"
                    ).exists()
                )

    def test_paid_music_menu_fetches_asset_details_from_selected_collection(self):
        summary = {
            "id": "christmas_essentials",
            "name": "Christmas Essentials",
            "counts": {"optional_paid_music_clips": 2},
        }
        details = {
            **summary,
            "music_prices_usd_per_generation": {
                LYRIA_3_CLIP_MODEL: 0.04,
                LYRIA_3_PRO_MODEL: 0.08,
            },
            "music_pricing_verified_date": "2026-11-27",
            "assets": [{
                "id": "test.music.lyria.clip",
                "display_name": "Test selected Clip",
                "state": "optional_paid_generation",
                "model": LYRIA_3_CLIP_MODEL,
                "intended_duration_seconds": 8,
                "intended_use": "Validate one selected music attempt.",
                "model_selection_policy": "Use Clip for durations below 20 seconds.",
            }, {
                "id": "test.music.lyria.second",
                "display_name": "Test second selected Clip",
                "state": "optional_paid_generation",
                "model": LYRIA_3_CLIP_MODEL,
                "intended_duration_seconds": 8,
                "intended_use": "Validate a second specifically selected music attempt.",
                "model_selection_policy": "Use Clip for durations below 20 seconds.",
            }, {
                "id": "test.music.already_available",
                "display_name": "Retained valid master",
                "state": "already_present",
            }],
        }
        manager = Mock()
        manager.collection_plans.return_value = [summary]
        manager.collection_plan.return_value = details
        manager.start_collection.return_value = {"id": "test-job"}
        manager.get_job.return_value = {
            "id": "test-job",
            "status": "completed",
            "actual_attempted_paid_requests": 1,
        }
        output = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as temporary_directory,
            patch(
                "builtins.input",
                side_effect=["5", "1", "1,2", "", "PRICES VERIFIED", "RUN MUSIC"],
            ),
            patch.object(
                comparative_test,
                "diagnostic_audio_library",
                return_value=SimpleNamespace(
                    ffmpeg_path="ffmpeg", ffprobe_path="ffprobe"
                ),
            ),
            patch.object(
                comparative_test.audio_preparation,
                "AudioPreparationManager",
                return_value=manager,
            ),
            patch.object(
                comparative_test,
                "_owner_api_key",
                return_value="simulated-key",
            ),
            redirect_stdout(output),
        ):
            result = comparative_test.main([
                "--results-root",
                str(Path(temporary_directory) / "results"),
            ])

        self.assertEqual(result, 0)
        manager.collection_plans.assert_called_once_with()
        manager.collection_plan.assert_called_once_with("christmas_essentials")
        manager.start_collection.assert_called_once_with(
            "christmas_essentials",
            max_approved_music_requests=2,
            confirm_paid_music=True,
            model_overrides={},
            selected_asset_ids=[
                "test.music.lyria.clip",
                "test.music.lyria.second",
            ],
        )
        self.assertIn("Maximum authorized generation requests: 2", output.getvalue())
        self.assertIn("Existing valid recordings: 1", output.getvalue())
        self.assertIn("1 paid provider attempts recorded", output.getvalue())

    def test_paired_comparison_and_scene_audio_run_through_menu_with_mocked_providers(self):
        production_case = valid_case()
        production_review = valid_review(production_case)
        for stage in production_review["stages"]:
            stage["reviewed_difficulty"] = 2
        antagonist = copy.deepcopy(engine.THEMES["31"]["villains"][0])
        foundation = valid_foundation(
            theme=engine.THEMES["31"]["name"],
            difficulty=2,
        )
        foundation["opposing_force"]["name"] = antagonist["name"]
        puzzles = valid_puzzle_blueprint(foundation)
        script = valid_script(foundation, puzzles)
        modular_case = engine.modular_generation._build_case(
            foundation, puzzles, script
        )
        responses = [
            model_response(production_case, (10, 20, 5)),
            model_response(production_review, (8, 12, 3)),
            model_response(foundation, (10, 20, 5)),
            model_response(puzzles, (10, 20, 5)),
            model_response(script, (10, 20, 5)),
            model_response(valid_blind_review(modular_case, difficulty=2), (10, 20, 5)),
            model_response(valid_story_editor_review(), (10, 20, 5)),
        ]
        output = io.StringIO()

        class NoShuffle:
            @staticmethod
            def shuffle(_items):
                return None

            @staticmethod
            def choices(items, weights=None, k=1):
                return [items[0]] * k

        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            with (
                patch(
                    "builtins.input",
                    side_effect=[
                        "1", "2", "", "1", "1", "1", "AUDIO FROZEN", "RUN"
                    ],
                ),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    side_effect=_isolated_library,
                ),
                patch.object(
                    comparative_test,
                    "_pricing_is_current",
                    return_value=True,
                ),
                patch.object(
                    comparative_test,
                    "_owner_api_key",
                    return_value="simulated-key",
                ),
                patch.object(
                    comparative_test.random,
                    "SystemRandom",
                    return_value=NoShuffle(),
                ),
                patch.object(
                    engine,
                    "choose_villain",
                    return_value=antagonist,
                ),
                patch.object(engine, "api_post", side_effect=responses) as text_provider,
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])

            self.assertEqual(result, 0, output.getvalue())
            self.assertEqual(text_provider.call_count, 7)
            run_directories = list((results_root / "comparisons").iterdir())
            self.assertEqual(len(run_directories), 1)
            run_directory = run_directories[0]
            manifest = json.loads(
                (run_directory / "run-manifest.json").read_text(encoding="utf-8")
            )
            modular_report = json.loads(
                (
                    run_directory
                    / "pipelines"
                    / "modular_experimental"
                    / "report.json"
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(
                manifest["status"],
                "completed",
                f"Pipeline results: {manifest['pipeline_results']}; "
                f"modular failures: {modular_report.get('validation_failures')}; "
                f"modular error: {modular_report.get('error_category')}; "
                f"menu output: {output.getvalue()}",
            )
            self.assertEqual(manifest["pipeline_results"], {
                "production": "passed",
                "modular_experimental": "passed",
            })
            self.assertEqual(manifest["maximum_authorized_text_requests"], 7)
            self.assertTrue(
                (
                    run_directory
                    / "pipelines"
                    / "production"
                    / ".runtime"
                    / "case_state.json"
                ).is_file()
            )

            saved_case = json.loads(
                (
                    run_directory
                    / "pipelines"
                    / "production"
                    / ".runtime"
                    / "case_state.json"
                ).read_text(encoding="utf-8")
            )["case"]
            scene = comparative_test.recommended_listening_shortlist(saved_case)[0]
            scene_id = scene["scene_id"]
            stage_index = int(scene_id.partition("-")[2]) - 1
            turns = engine._stage_dialogue_turns(saved_case["stages"][stage_index])
            request_limit = comparative_test._scene_tts_request_limit(
                turns, scene.get("listening_puzzle", False)
            )
            tts_response_body = tts_response(engine.synth_tone_pcm24k(440, 0.12))
            with (
                patch(
                    "builtins.input",
                    side_effect=[
                        "3",
                        str(run_directory),
                        "1",
                        "1",
                        "",
                        str(request_limit),
                        "REVIEWED",
                        "RUN AUDIO",
                    ],
                ),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    side_effect=_isolated_library,
                ),
                patch.object(
                    comparative_test,
                    "_pricing_is_current",
                    return_value=True,
                ),
                patch.object(
                    comparative_test,
                    "_owner_api_key",
                    return_value="simulated-key",
                ),
                patch.object(
                    engine, "api_post", return_value=tts_response_body
                ) as speech_provider,
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])

            self.assertEqual(result, 0)
            audio_report = json.loads(
                (
                    run_directory
                    / "pipelines"
                    / "production"
                    / "AUDIO"
                    / scene_id
                    / "attempt-01"
                    / "audio-report.json"
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(audio_report["status"], "passed")
            self.assertGreater(audio_report["actual_tts_request_count"], 0)
            self.assertLessEqual(
                audio_report["actual_tts_request_count"], request_limit
            )
            self.assertEqual(
                speech_provider.call_count, audio_report["actual_tts_request_count"]
            )
            self.assertEqual(
                len(audio_report["output_files"]),
                3,
            )

            with (
                patch(
                    "builtins.input",
                    side_effect=["8", str(run_directory)],
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])
            self.assertEqual(result, 0)
            packages = list(run_directory.rglob("*.zip"))
            self.assertGreaterEqual(len(packages), 3)
            self.assertIn("Created three separate portable packages", output.getvalue())

    def test_free_audio_menu_and_failed_item_retry_install_mocked_commons_response(self):
        procedural = copy.deepcopy(SHARED_PROCEDURAL_ASSETS[0])
        commons = {
            "id": "test.commons.snow",
            "display_name": "Snow in a forest",
            "category": "ambience",
            "source_kind": "wikimedia_commons",
            "description": "A quiet snowfall.",
            "intended_use": "Validate isolated Commons response installation.",
            "source_query": "snow in a forest",
            "source_relevance": {
                "required_concepts": ["snow"],
                "preferred_concepts": [],
                "incompatible_concepts": [],
                "minimum_score": 0.65,
            },
            "suggested_duration_limits": {
                "minimum_seconds": 0.1,
                "maximum_seconds": 60,
            },
        }
        collection = {
            "id": "assignment23d_free_test",
            "name": "Assignment 23D Free Test",
            "description": "Isolated procedural and Commons integration fixture.",
            "manifest_version": 1,
            "assets": (procedural, commons),
            "existing_asset_ids": (),
            "theme_ids": (),
        }
        provider_errors = [
            urllib.error.HTTPError(
                "https://commons.wikimedia.org/w/api.php",
                429,
                "Too Many Requests",
                {"Retry-After": "0"},
                None,
            )
            for _ in range(4)
        ]
        failed_source = WikimediaCommonsSource(
            opener=MockProviderOpener(provider_errors),
            request_interval=0,
        )
        wav_content = _wav_bytes()
        retry_opener = MockProviderOpener([
            _commons_search_response(wav_content),
            wav_content,
        ])
        retry_source = WikimediaCommonsSource(
            opener=retry_opener,
            request_interval=0,
        )
        output = io.StringIO()

        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            with (
                patch.object(
                    comparative_test.audio_preparation,
                    "collection_manifest",
                    return_value={collection["id"]: collection},
                ),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    side_effect=_isolated_library,
                ),
                patch.object(
                    comparative_test.audio_preparation,
                    "WikimediaCommonsSource",
                    return_value=failed_source,
                ),
                patch(
                    "builtins.input",
                    side_effect=["4", "1", "PREPARE"],
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])

            self.assertEqual(result, 0)
            self.assertIn("installed 1", output.getvalue())
            self.assertIn("failed 1", output.getvalue())
            library = _isolated_library(results_root)
            self.assertIsNotNone(library.get_asset(procedural["id"]))
            self.assertIsNone(library.get_asset(commons["id"]))
            saved_jobs = json.loads(
                (
                    library.root / "preparation" / "jobs.v1.json"
                ).read_text(encoding="utf-8")
            )["jobs"]
            original_job = saved_jobs[0]
            self.assertEqual(original_job["actual_attempted_paid_requests"], 0)
            failed_item = next(
                item for item in original_job["items"]
                if item["asset_id"] == commons["id"]
            )
            self.assertEqual(failed_item["status"], "failed")
            self.assertIn("HTTP 429", failed_item["error"])

            with (
                patch.object(
                    comparative_test.audio_preparation,
                    "WikimediaCommonsSource",
                    return_value=retry_source,
                ),
                patch(
                    "builtins.input",
                    side_effect=["7", "1", "1", "RETRY FREE"],
                ),
                patch.object(
                    comparative_test,
                    "_owner_api_key",
                    side_effect=AssertionError("Free retries must not read credentials."),
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])

            self.assertEqual(result, 0)
            self.assertIn("Retry batch finished: completed", output.getvalue())
            self.assertEqual(len(retry_opener.requests), 2)
            installed = library.get_asset(commons["id"])
            self.assertIsNotNone(installed)
            self.assertEqual(installed["source_relevance"]["status"], "metadata_match")
            self.assertTrue(
                library._safe_path(installed["file_reference"]).is_file()
            )
            saved_jobs = json.loads(
                (
                    library.root / "preparation" / "jobs.v1.json"
                ).read_text(encoding="utf-8")
            )["jobs"]
            retried_job = next(
                job for job in saved_jobs if job["id"] == original_job["id"]
            )
            retried_item = next(
                item for item in retried_job["items"]
                if item["asset_id"] == commons["id"]
            )
            self.assertEqual(retried_item["status"], "completed")
            self.assertEqual(retried_item["attempt_count"], 2)
            self.assertEqual(retried_job["actual_attempted_paid_requests"], 0)

    def test_operator_menu_synthesizes_and_registers_one_mocked_phrase(self):
        phrase = operator_phrase_manifest()[0]
        pcm = engine.synth_tone_pcm24k(440, 0.12)
        provider_calls = []

        def fake_tts(
            text,
            voice,
            style,
            api_key,
            max_attempts=4,
            before_provider_request=None,
        ):
            provider_calls.append((text, voice, style, api_key, max_attempts))
            if before_provider_request is not None:
                before_provider_request()
            return pcm

        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            with (
                patch(
                    "builtins.input",
                    side_effect=["6", "1", "RUN OPERATOR"],
                ),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    side_effect=_isolated_library,
                ),
                patch.object(
                    comparative_test,
                    "_pricing_is_current",
                    return_value=True,
                ),
                patch.object(
                    comparative_test,
                    "_owner_api_key",
                    return_value="simulated-key",
                ),
                patch.object(
                    engine, "gemini_tts_pcm24k", side_effect=fake_tts
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])

            self.assertEqual(result, 0)
            self.assertEqual(len(provider_calls), 1)
            self.assertEqual(provider_calls[0][0], phrase["text"])
            self.assertEqual(provider_calls[0][3:], ("simulated-key", 1))
            library = _isolated_library(results_root)
            asset = library.get_asset(phrase["id"])
            self.assertIsNotNone(asset)
            self.assertEqual(asset["category"], "reusable_speech")
            self.assertEqual(
                asset["speech_text_sha256"],
                audio_library.reusable_speech_text_sha256(phrase["text"]),
            )
            self.assertTrue(
                library._safe_path(asset["file_reference"]).is_file()
            )
            saved_jobs = json.loads(
                (
                    library.root / "preparation" / "jobs.v1.json"
                ).read_text(encoding="utf-8")
            )["jobs"]
            self.assertEqual(saved_jobs[0]["status"], "completed")
            self.assertEqual(saved_jobs[0]["actual_attempted_requests"], 1)
            self.assertIn("1 provider attempts recorded", output.getvalue())

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "The Lyria and derivative menu integration needs FFmpeg and ffprobe.",
    )
    def test_one_clip_menu_preparation_and_audio_bundle_transfer_on_windows_tools(self):
        clip = copy.deepcopy(next(
            asset
            for asset in collection_manifest()["christmas_essentials"]["assets"]
            if asset.get("source_kind") == "google_lyria"
            and asset.get("model") == LYRIA_3_CLIP_MODEL
        ))
        clip["id"] = "test.music.lyria.clip"
        clip["display_name"] = "Simulated Lyria Clip"
        clip["intended_duration_seconds"] = 8
        unrelated_free_asset = {
            "id": "test.commons.unselected",
            "display_name": "Unselected free Commons ambience",
            "category": "ambience",
            "source_kind": "wikimedia_commons",
            "source_query": "winter ambience",
            "description": "A free asset deliberately outside the paid selection.",
            "intended_use": "Verify paid preparation stays isolated.",
        }
        collection = {
            "id": "christmas_essentials",
            "name": "Christmas Essentials",
            "description": "One selected Clip for isolated menu integration.",
            "manifest_version": 1,
            "assets": (clip, unrelated_free_asset),
            "existing_asset_ids": (),
            "theme_ids": (),
        }

        with tempfile.TemporaryDirectory() as temporary_directory:
            fixture_directory = Path(temporary_directory) / "provider-fixture"
            fixture_directory.mkdir()
            wav_path = fixture_directory / "simulated-provider.wav"
            mp3_path = fixture_directory / "simulated-provider.mp3"
            wav_path.write_bytes(_wav_bytes(seconds=10))
            ffmpeg = shutil.which("ffmpeg")
            generated = subprocess.run(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-nostdin",
                    "-y",
                    "-i",
                    str(wav_path),
                    "-map",
                    "0:a:0",
                    "-vn",
                    "-b:a",
                    "128k",
                    str(mp3_path),
                ],
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
            )
            self.assertEqual(generated.returncode, 0, generated.stderr.decode(
                "utf-8", errors="replace"
            ))
            simulated_mp3 = mp3_path.read_bytes()
            provider_payload = json.dumps({
                "output_audio": {
                    "data": base64.b64encode(simulated_mp3).decode("ascii"),
                    "mime_type": "audio/mpeg",
                },
                "usageMetadata": {
                    "promptTokenCount": 8,
                    "candidatesTokensDetails": [
                        {"modality": "AUDIO", "tokenCount": 80}
                    ],
                },
            }).encode("utf-8")
            opener = MockProviderOpener([provider_payload])
            music_source = GoogleLyriaMusicSource(opener=opener, timeout=1)
            commons_opener = MockProviderOpener([])
            commons_source = WikimediaCommonsSource(
                opener=commons_opener, request_interval=0
            )
            results_root = Path(temporary_directory) / "results"
            output = io.StringIO()

            class FailingFreeSource:
                def acquire(self, _asset, _library):
                    raise comparative_test.audio_preparation.AudioPreparationError(
                        "Simulated unrelated Commons outage."
                    )

            with patch.object(
                comparative_test.audio_preparation,
                "collection_manifest",
                return_value={collection["id"]: collection},
            ):
                free_manager = comparative_test.audio_preparation.AudioPreparationManager(
                    _isolated_library(results_root),
                    engine,
                    source=FailingFreeSource(),
                    request_interval=0,
                )
                free_job = free_manager.start_collection(
                    collection["id"],
                    max_approved_music_requests=0,
                    confirm_paid_music=False,
                )
                with redirect_stdout(io.StringIO()):
                    failed_free_result = comparative_test._wait_for_preparation_job(
                        free_manager, free_job["id"]
                    )
            self.assertEqual(failed_free_result["failed_recordings"], 1)
            self.assertEqual(
                failed_free_result["actual_attempted_paid_requests"], 0
            )

            with (
                patch.object(
                    comparative_test.audio_preparation,
                    "collection_manifest",
                    return_value={collection["id"]: collection},
                ),
                patch.object(
                    comparative_test.audio_preparation,
                    "LYRIA_PRICING_VALID_THROUGH_DATE",
                    "9999-12-31",
                ),
                patch.object(
                    comparative_test.audio_preparation,
                    "GoogleLyriaMusicSource",
                    return_value=music_source,
                ),
                patch.object(
                    comparative_test.audio_preparation,
                    "WikimediaCommonsSource",
                    return_value=commons_source,
                ),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    side_effect=_isolated_library,
                ),
                patch.object(
                    comparative_test,
                    "_pricing_is_current",
                    return_value=True,
                ),
                patch.object(
                    comparative_test,
                    "_owner_api_key",
                    return_value="simulated-key",
                ),
                patch(
                    "builtins.input",
                    side_effect=[
                        "5",
                        "1",
                        "1",
                        "",
                        "PRICES VERIFIED",
                        "RUN MUSIC",
                    ],
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])

            self.assertEqual(result, 0)
            self.assertEqual(len(opener.requests), 1)
            self.assertEqual(commons_opener.requests, [])
            request = opener.requests[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(request.get_header("X-goog-api-key"), "simulated-key")
            self.assertEqual(
                json.loads(request.data)["model"],
                LYRIA_3_CLIP_MODEL,
            )
            library = _isolated_library(results_root)
            music_asset = library.get_asset(clip["id"])
            self.assertIsNotNone(music_asset)
            self.assertEqual(music_asset["category"], "music")
            self.assertEqual(
                music_asset["technical_metadata"]["validation_status"],
                "valid",
            )
            self.assertEqual(
                library.read_audio(clip["id"], kind="master"),
                simulated_mp3,
            )
            jobs_path = library.root / "preparation" / "jobs.v1.json"
            jobs = json.loads(jobs_path.read_text(encoding="utf-8"))["jobs"]
            paid_job = next(
                job for job in jobs
                if job["actual_attempted_paid_requests"] == 1
            )
            retained_free_failure = next(
                job for job in jobs
                if any(
                    item["asset_id"] == unrelated_free_asset["id"]
                    for item in job["items"]
                )
            )
            self.assertEqual(paid_job["status"], "completed")
            self.assertEqual(paid_job["approved_paid_music_requests"], 1)
            self.assertEqual(paid_job["actual_attempted_paid_requests"], 1)
            self.assertEqual(len(paid_job["items"]), 1)
            self.assertEqual(paid_job["items"][0]["asset_id"], clip["id"])
            self.assertEqual(retained_free_failure["status"], "completed_with_errors")
            self.assertEqual(
                next(
                    item for item in retained_free_failure["items"]
                    if item["asset_id"] == unrelated_free_asset["id"]
                )["status"],
                "failed",
            )
            self.assertEqual(
                paid_job["items"][0]["paid_request_attempt_count"],
                1,
            )
            self.assertIn(
                "Maximum authorized generation requests: 1",
                output.getvalue(),
            )
            self.assertIn("1 paid provider attempts recorded", output.getvalue())
            self.assertIn(
                "Successfully installed: Simulated Lyria Clip",
                output.getvalue(),
            )
            self.assertIn("Preparation finished: completed;", output.getvalue())
            self.assertIn("failed 0", output.getvalue())
            listening_copies = list(
                (results_root / "listening-copies").iterdir()
            )
            self.assertEqual(len(listening_copies), 2)
            master_copy = next(
                path for path in listening_copies
                if "original-master" in path.name
            )
            telephone_copy = next(
                path for path in listening_copies
                if "telephone-recording" in path.name
            )
            self.assertEqual(master_copy.read_bytes(), simulated_mp3)
            self.assertEqual(
                telephone_copy.read_bytes(),
                library.read_audio(clip["id"], kind="telephone"),
            )
            self.assertNotEqual(
                master_copy.name,
                Path(music_asset["file_reference"]).name,
            )
            report_files = list((results_root / "diagnostics").glob("*.txt"))
            self.assertEqual(len(report_files), 1)
            report = report_files[0].read_text(encoding="utf-8")
            self.assertIn(
                "Successful recording: test.music.lyria.clip",
                report,
            )

            with (
                patch(
                    "builtins.input",
                    side_effect=["9", "1", "1", "0", "opening"],
                ),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    side_effect=_isolated_library,
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])
            self.assertEqual(result, 0)
            derivative_id = f"{clip['id']}.edit.opening"
            derivative = library.get_asset(derivative_id)
            self.assertIsNotNone(derivative)
            self.assertIn(clip["id"], derivative["source_description"])
            self.assertEqual(library.get_asset(clip["id"])["revision"], 1)

            with (
                patch("builtins.input", return_value="10"),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    side_effect=_isolated_library,
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])
            self.assertEqual(result, 0)
            bundle_path = results_root / "transfer" / "audio-library-a23.zip"
            self.assertTrue(bundle_path.is_file())
            with zipfile.ZipFile(bundle_path) as bundle:
                self.assertIsNone(bundle.testzip())

            import_target = audio_library.AudioLibrary(
                Path(temporary_directory) / "isolated-import-target",
                seed=False,
                low_space_min_bytes=0,
            )
            with (
                patch(
                    "builtins.input",
                    side_effect=["11", str(bundle_path), "IMPORT"],
                ),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    return_value=import_target,
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])
            self.assertEqual(result, 0)
            self.assertIsNotNone(import_target.get_asset(clip["id"]))
            self.assertIsNotNone(import_target.get_asset(derivative_id))
            self.assertIn("Imported 2 assets", output.getvalue())

    def test_main_oserror_diagnostic_shows_reason_without_private_path(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            private_path = results_root / "private-user" / "audio-library"
            stderr = io.StringIO()
            stdout = io.StringIO()
            with (
                patch("builtins.input", return_value="1"),
                patch.object(
                    comparative_test,
                    "_run_text_comparison",
                    side_effect=PermissionError(
                        13, "Permission denied", str(private_path)
                    ),
                ),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                result = comparative_test.main(
                    ["--results-root", str(results_root)]
                )
            report_files = list((results_root / "diagnostics").glob("*.txt"))
            self.assertEqual(len(report_files), 1)
            report = report_files[0].read_text(encoding="utf-8")
        self.assertEqual(result, 1)
        self.assertIn("PermissionError", stderr.getvalue())
        self.assertIn("errno 13: Permission denied", stderr.getvalue())
        self.assertNotIn("private-user", stderr.getvalue())
        self.assertNotIn(str(results_root), stderr.getvalue())
        self.assertIn("Status: failed", report)
        self.assertIn("Exception: PermissionError", report)
        self.assertIn("Failure location:", report)
        self.assertNotIn("private-user", report)

    def test_keyboard_cancellation_writes_report_without_traceback(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            output = io.StringIO()
            stderr = io.StringIO()
            with (
                patch("builtins.input", side_effect=KeyboardInterrupt),
                redirect_stdout(output),
                redirect_stderr(stderr),
            ):
                result = comparative_test.main(
                    ["--results-root", str(results_root)]
                )
            report_files = list((results_root / "diagnostics").glob("*.txt"))
            self.assertEqual(len(report_files), 1)
            report = report_files[0].read_text(encoding="utf-8")
        self.assertEqual(result, 130)
        self.assertIn("operation cancelled", output.getvalue())
        self.assertNotIn("Traceback", output.getvalue() + stderr.getvalue())
        self.assertIn(
            "Status: cancelled",
            report,
        )

    @unittest.skipUnless(os.name == "nt", "Windows folder opening is Windows-specific.")
    def test_windows_results_folder_action_uses_shell_file_manager(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory)
            with patch("os.startfile") as startfile:
                comparative_test._open_results_folder(results_root)
        startfile.assert_called_once_with(str(results_root.resolve()))

    def test_free_audio_menu_reports_counts_and_individual_failure_reasons(self):
        plan = {
            "id": "test_collection",
            "name": "Test collection",
            "manifest_version": 1,
            "counts": {
                "missing_recordings": 3,
                "local_offline_preparable": 1,
                "automatically_obtainable_candidates": 1,
            },
        }
        result = {
            "id": "job",
            "status": "completed_with_errors",
            "installed_recordings": 1,
            "already_available_recordings": 0,
            "failed_recordings": 1,
            "skipped_recordings": 0,
            "awaiting_paid_approval_recordings": 1,
            "uncertain_results": 0,
            "items": [{
                "asset_id": "test.commons.wind",
                "status": "failed",
                "error": "The Commons source returned HTTP 503.",
            }],
        }
        manager = Mock()
        manager.collection_plans.return_value = [plan]
        manager.start_collection.return_value = {"id": "job"}
        manager.get_job.return_value = result
        output = io.StringIO()
        with (
            patch("builtins.input", side_effect=["1", "PREPARE"]),
            patch.object(
                comparative_test,
                "diagnostic_audio_library",
                return_value=SimpleNamespace(
                    ffmpeg_path="ffmpeg", ffprobe_path="ffprobe"
                ),
            ),
            patch.object(
                comparative_test.audio_preparation,
                "AudioPreparationManager",
                return_value=manager,
            ),
            redirect_stdout(output),
        ):
            comparative_test._prepare_free_audio(Path("isolated-results"))

        manager.start_collection.assert_called_once_with(
            "test_collection",
            max_approved_music_requests=0,
            confirm_paid_music=False,
        )
        self.assertIn("installed 1", output.getvalue())
        self.assertIn("failed 1", output.getvalue())
        self.assertIn("awaiting separate paid approval 1", output.getvalue())
        self.assertIn("test.commons.wind: failed", output.getvalue())
        self.assertIn(
            "Previous failure: The Commons source returned HTTP 503.",
            output.getvalue(),
        )

    def test_free_audio_retry_needs_no_paid_approval_or_api_key(self):
        manager = Mock()
        manager.list_jobs.return_value = [{
            "id": "failed-job",
            "kind": "collection",
            "collection_id": "test_collection",
            "status": "completed_with_errors",
            "items": [{
                "asset_id": "test.commons.wind",
                "source_kind": "wikimedia_commons",
                "status": "failed",
                "attempt_count": 1,
            }],
        }]
        manager.retry_job_item.return_value = {"id": "retry-job"}
        manager.get_job.return_value = {
            "id": "retry-job",
            "status": "completed",
            "actual_attempted_paid_requests": 0,
        }
        output = io.StringIO()
        with (
            patch("builtins.input", side_effect=["1", "1", "RETRY FREE"]),
            patch.object(
                comparative_test,
                "diagnostic_audio_library",
                return_value=SimpleNamespace(
                    ffmpeg_path=None, ffprobe_path=None
                ),
            ),
            patch.object(
                comparative_test.audio_preparation,
                "AudioPreparationManager",
                return_value=manager,
            ),
            patch.object(
                comparative_test,
                "_owner_api_key",
                side_effect=AssertionError("Free retries must not request an API key."),
            ),
            redirect_stdout(output),
        ):
            comparative_test._retry_audio_preparation_item(Path("isolated-results"))

        manager.retry_job_item.assert_called_once_with(
            "failed-job", "test.commons.wind"
        )
        self.assertIn("makes no paid provider request", output.getvalue())

    def test_paid_retry_keeps_key_available_until_worker_finishes_and_reports_prior_failure(self):
        manager = Mock()
        manager.list_jobs.return_value = [{
            "id": "failed-job",
            "kind": "collection",
            "collection_id": "test_collection",
            "status": "completed_with_errors",
            "items": [{
                "asset_id": "test.music.lyria.clip",
                "source_kind": "google_lyria",
                "model": LYRIA_3_CLIP_MODEL,
                "status": "failed",
                "attempt_count": 1,
                "error": (
                    "Missing gemini_mystery_api_key in [path]; "
                    "no provider request was sent."
                ),
            }],
        }]
        manager.collection_plan.return_value = {
            "music_prices_usd_per_generation": {
                LYRIA_3_CLIP_MODEL: 0.04,
            },
        }
        manager.retry_job_item.return_value = {"id": "retry-job"}
        observed_worker_keys = []

        def finish_job(_job_id):
            observed_worker_keys.append(os.environ.get("GEMINI_API_KEY"))
            return {
                "id": "retry-job",
                "status": "completed",
                "actual_attempted_paid_requests": 1,
                "items": [{
                    "asset_id": "test.music.lyria.clip",
                    "source_kind": "google_lyria",
                    "status": "completed",
                }],
            }

        manager.get_job.side_effect = finish_job
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            with (
                patch(
                    "builtins.input",
                    side_effect=["7", "1", "1", "RUN MUSIC RETRY"],
                ),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    return_value=SimpleNamespace(
                        ffmpeg_path="ffmpeg", ffprobe_path="ffprobe"
                    ),
                ),
                patch.object(
                    comparative_test.audio_preparation,
                    "AudioPreparationManager",
                    return_value=manager,
                ),
                patch.object(
                    comparative_test,
                    "_owner_api_key",
                    return_value="simulated-key",
                ),
                redirect_stdout(output),
            ):
                result = comparative_test.main([
                    "--results-root",
                    str(results_root),
                ])

            reports = list((results_root / "diagnostics").glob("*.txt"))
            self.assertEqual(len(reports), 1)
            report = reports[0].read_text(encoding="utf-8")

        self.assertEqual(result, 0)
        self.assertEqual(observed_worker_keys, ["simulated-key"])
        manager.retry_job_item.assert_called_once_with(
            "failed-job",
            "test.music.lyria.clip",
            additional_max_music_requests=1,
            confirm_paid_music=True,
        )
        self.assertIn(
            "Previous failure: Missing gemini_mystery_api_key in [path]",
            output.getvalue(),
        )
        self.assertIn("Successful recording: test.music.lyria.clip", report)
        self.assertNotIn("simulated-key", output.getvalue() + report)

    def test_initial_matrix_supports_all_themes_and_difficulty_levels(self):
        theme_codes = set(creative_resources.THEME_ID_BY_DIAL_CODE) - {"50"}
        self.assertEqual(len(theme_codes), 25)
        for theme_code in theme_codes:
            for difficulty in range(1, 6):
                pair = comparative_test.comparison_plan(theme_code, difficulty)
                self.assertEqual(pair["maximum_authorized_text_requests"], 7)
                self.assertEqual(pair["telephone_or_home_assistant_actions"], 0)
                self.assertEqual(pair["tts_requests"], 0)

        self.assertEqual(
            comparative_test.comparison_plan("11", 1, ("production",))[
                "maximum_authorized_text_requests"
            ],
            2,
        )
        self.assertEqual(
            comparative_test.comparison_plan(
                "11", 1, ("modular_experimental",)
            )["maximum_authorized_text_requests"],
            5,
        )
        self.assertEqual(
            comparative_test.comparison_plan("50", 1)["theme"],
            "Random Surprise (one theme selected before the pair)",
        )

    def test_text_comparison_passes_the_preview_selection_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            library = audio_library.AudioLibrary(
                results_root / "resources" / "audio-libraries" / "default",
                low_space_min_bytes=0,
                seed=False,
            )
            theme_code, approved_context = comparative_test._creative_context(
                "11", None, None
            )
            output = io.StringIO()
            with (
                patch(
                    "builtins.input",
                    side_effect=["AUDIO FROZEN", "RUN"],
                ),
                patch.object(
                    comparative_test,
                    "_ask_theme_and_difficulty",
                    return_value=("11", 1),
                ),
                patch.object(
                    comparative_test,
                    "_choose_private_profile",
                    return_value=None,
                ),
                patch.object(
                    comparative_test,
                    "_choose_interpretation",
                    return_value=(theme_code, approved_context),
                ),
                patch.object(comparative_test, "_choose", return_value=0),
                patch.object(
                    comparative_test,
                    "diagnostic_audio_library",
                    return_value=library,
                ),
                patch.object(
                    comparative_test,
                    "_confirm_reverified_pricing",
                    return_value=True,
                ),
                patch.object(
                    comparative_test,
                    "_owner_api_key",
                    return_value="offline-test-key",
                ),
                patch.object(
                    comparative_test,
                    "run_comparison",
                    return_value=(
                        results_root / "comparisons" / "preview-context-test",
                        {},
                        {"status": "completed", "pipeline_results": {}},
                    ),
                ) as run_comparison,
                redirect_stdout(output),
            ):
                result = comparative_test._run_text_comparison(results_root)

            self.assertEqual(result["status"], "completed")
            options = run_comparison.call_args.kwargs
            self.assertIs(options["creative_context"], approved_context)
            self.assertEqual(options["theme_code"], theme_code)
            self.assertEqual(
                options["interpretation_id"],
                approved_context["selected_variant"]["interpretation_id"],
            )

    def test_pair_requires_explicit_approval_and_shares_creative_context(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            results_root = root / "results"
            library = audio_library.AudioLibrary(
                results_root / "resources" / "audio-libraries" / "default",
                low_space_min_bytes=0,
                seed=False,
            )
            original_audio = _wav_bytes()
            original_asset = library.add_recording(
                "test.snapshot.original",
                original_audio,
                "original.wav",
                {
                    "display_name": "Frozen original",
                    "category": "ambience",
                    "themes": [],
                    "characters": [],
                    "description": "Original frozen test audio.",
                    "intended_use": "Verify run isolation.",
                    "source": "Offline test",
                    "attribution": "No external source",
                    "licence": "Test fixture",
                    "suggested_duration_limits": {
                        "minimum_seconds": 0.1,
                        "maximum_seconds": 10,
                    },
                },
            )
            approved_theme_code, approved_context = (
                comparative_test._creative_context("11", None, None)
            )
            initial_catalogue = comparative_test._asset_catalogue_revision(library)
            snapshot_libraries = []
            with patch.object(
                comparative_test.production_live_test,
                "run_confirmed_live_test",
            ) as provider_run:
                with self.assertRaises(PermissionError):
                    comparative_test.run_comparison(
                        theme_code="11",
                        difficulty=1,
                        pipelines=("production", "modular_experimental"),
                        api_key="test-key",
                        results_root=results_root,
                        library=library,
                    )
                provider_run.assert_not_called()

                def failed_offline_stub(api_key, **kwargs):
                    frozen_library = kwargs["audio_library"]
                    snapshot_libraries.append(frozen_library)
                    self.assertEqual(
                        comparative_test._asset_catalogue_revision(frozen_library),
                        initial_catalogue,
                    )
                    if len(snapshot_libraries) == 1:
                        library.add_recording(
                            "test.snapshot.later",
                            _wav_bytes(),
                            "later.wav",
                            {
                                "display_name": "Added after freeze",
                                "category": "ambience",
                                "themes": [],
                                "characters": [],
                                "description": "Added after the run snapshot.",
                                "intended_use": "Verify snapshot stability.",
                                "source": "Offline test",
                                "attribution": "No external source",
                                "licence": "Test fixture",
                                "suggested_duration_limits": {
                                    "minimum_seconds": 0.1,
                                    "maximum_seconds": 10,
                                },
                            },
                        )
                    return ({
                        "status": "failed",
                        "actual_request_count": 0,
                        "maximum_request_count": 2,
                        "generation_duration_seconds": 0,
                        "estimated_text_cost_usd": None,
                        "puzzle_review_passed": False,
                        "validation_failures": [],
                    }, None)

                provider_run.side_effect = failed_offline_stub
                with patch.object(
                    comparative_test,
                    "_creative_context",
                    side_effect=AssertionError(
                        "The approved preview selection must not be reselected."
                    ),
                ):
                    run_directory, reports, manifest = (
                        comparative_test.run_comparison(
                            theme_code=approved_theme_code,
                            difficulty=1,
                            pipelines=("production", "modular_experimental"),
                            api_key="test-key",
                            results_root=results_root,
                            library=library,
                            interpretation_id=approved_context[
                                "selected_variant"
                            ]["interpretation_id"],
                            creative_context=approved_context,
                            confirmation="RUN",
                            continue_after_failure=lambda _reports: True,
                            run_id="offline-parity-test",
                        )
                    )

            self.assertEqual(len(reports), 2)
            self.assertEqual(provider_run.call_count, 2)
            calls = provider_run.call_args_list
            contexts = [call.kwargs["creative_context"] for call in calls]
            self.assertEqual(contexts[0], approved_context)
            self.assertEqual(contexts[0], contexts[1])
            self.assertEqual(len(snapshot_libraries), 2)
            self.assertIs(snapshot_libraries[0], snapshot_libraries[1])
            self.assertNotEqual(snapshot_libraries[0].root, library.root)
            self.assertEqual(
                snapshot_libraries[0].read_audio(
                    original_asset["id"],
                    kind="master",
                    revision=original_asset["revision"],
                ),
                original_audio,
            )
            self.assertIsNone(
                snapshot_libraries[0].get_asset("test.snapshot.later")
            )
            self.assertEqual(
                manifest["creative_selection"],
                comparative_test._creative_selection_record(approved_context),
            )
            snapshot_path = (
                results_root / manifest["audio_library_relative_path"]
            ).resolve()
            self.assertEqual(snapshot_libraries[0].root, snapshot_path)
            self.assertEqual(
                comparative_test._asset_catalogue_revision(
                    snapshot_libraries[0]
                )["sha256"],
                manifest["audio_catalogue_sha256"],
            )
            self.assertIn(
                contexts[0]["selected_antagonist"],
                engine.THEMES["11"]["villains"],
            )
            self.assertEqual(
                comparative_test.creative_context_from_selection(
                    comparative_test._creative_selection_record(contexts[0])
                )["selected_antagonist"],
                contexts[0]["selected_antagonist"],
            )
            self.assertEqual(
                {call.kwargs["generation_path"] for call in calls},
                {"production", "modular_experimental"},
            )
            self.assertTrue(run_directory.is_relative_to(results_root.resolve()))
            self.assertEqual(
                manifest["maximum_authorized_text_requests"], 7
            )
            self.assertEqual(manifest["authorization"]["tts_requests"], 0)
            self.assertEqual(manifest["authorization"]["telephone_calls"], 0)
            self.assertEqual(manifest["authorization"]["home_assistant_webhooks"], 0)

            interrupted_pipeline = manifest["execution_order"][0]
            interrupted_directory = run_directory / "pipelines" / interrupted_pipeline
            (interrupted_directory / "SPOILERS").mkdir()
            saved_response = '{"saved":"response"}'
            (
                interrupted_directory
                / "SPOILERS"
                / "model-response-01.txt"
            ).write_text(saved_response, encoding="utf-8")
            comparative_test._write_json(
                interrupted_directory / "request-journal.json",
                {"attempts": [{"request_number": 1, "status": "succeeded"}]},
            )
            previous_report = {
                "status": "failed",
                "processing_stage": "modular_radio_drama_writer",
                "validation_failures": [],
                "error_category": "saved_failure",
            }
            comparative_test._write_json(
                interrupted_directory / "report.json", previous_report
            )
            replay_report = {
                "status": "failed",
                "actual_request_count": 1,
                "maximum_request_count": 2,
                "generation_duration_seconds": 0,
                "reused_saved_response_count": 1,
                "processing_stage": "modular_radio_drama_writer",
                "estimated_text_cost_usd": None,
                "puzzle_review_passed": False,
                "validation_failures": [],
                "generation_path": interrupted_pipeline,
            }
            with patch.object(
                comparative_test.production_live_test,
                "run_confirmed_live_test",
                return_value=(replay_report, None),
            ) as offline_replay:
                _reports, resumed_manifest = (
                    comparative_test.resume_saved_comparison(run_directory)
                )
            replay_options = offline_replay.call_args.kwargs
            self.assertEqual(replay_options["creative_context"], approved_context)
            self.assertEqual(
                replay_options["audio_library"].root, snapshot_path
            )
            self.assertEqual(
                replay_options["saved_responses"][0]["candidates"][0]["content"][
                    "parts"
                ][0]["text"],
                saved_response,
            )
            self.assertNotEqual(
                replay_options["artifact_directory"], interrupted_directory
            )
            self.assertEqual(
                comparative_test._read_json(
                    interrupted_directory / "report.json"
                ),
                previous_report,
            )
            self.assertEqual(
                resumed_manifest["offline_assessments"][
                    interrupted_pipeline
                ]["saved_responses_reused"],
                1,
            )
            self.assertEqual(resumed_manifest["adventure_status"], "failed")
            self.assertEqual(
                resumed_manifest["status"], "resumed_offline_no_paid_requests"
            )

    def test_paired_antagonist_must_be_valid_for_interpretation_and_modular_output(self):
        _, context = comparative_test._creative_context("11", None, None)
        invalid_context = copy.deepcopy(context)
        invalid_context["selected_antagonist"]["name"] = "Unregistered Opposition"
        with self.assertRaisesRegex(ValueError, "paired creative selection"):
            engine._validate_comparison_creative_context("11", invalid_context)

        with self.assertRaises(engine.GeminiGenerationError) as raised:
            engine._validate_comparison_antagonist(
                context, {"name": "A different opposition"}
            )
        self.assertEqual(
            raised.exception.category, "comparison_antagonist_mismatch"
        )
        engine._validate_comparison_antagonist(
            context, {"name": context["selected_antagonist"]["name"]}
        )

    def test_answer_blind_export_includes_scheduled_groups_but_not_solutions(self):
        case = {
            "stages": [{
                "stage": 1,
                "dialogue_turns": [
                    {"speaker": "Detective", "text": "Three bells ring."}
                ],
                "answer": "4826",
                "solvability_proof": "The hidden answer is 4826.",
                "hints": ["Count the bells."],
                "countable_audio_clue": {
                    "asset_id": "save_santa.puzzle.clock",
                    "groups": [3],
                    "spoken_recovery": "Three bells ring once each.",
                },
                "audio_evidence_description": "A sequence of bell sounds.",
            }]
        }
        blind = comparative_test.build_answer_blind_export(
            case, "save_santa", 1, "Case A"
        )
        blind_json = json.dumps(blind)
        self.assertIn("Three bells ring.", blind_json)
        self.assertIn("scheduled", blind_json)
        self.assertIn('"audible_group_counts": [3]', blind_json)
        self.assertIn('"event_count": 3', blind_json)
        self.assertIn("group_gap_seconds", blind_json)
        self.assertIn("text_review_limit", blind_json)
        self.assertNotIn("4826", blind_json)
        self.assertNotIn("solvability_proof", blind_json)
        self.assertNotIn("Count the bells.", blind_json)
        self.assertEqual(
            comparative_test.build_solution_export(case)["stages"][0]["answer"],
            "4826",
        )
        self.assertEqual(
            comparative_test.build_hints_export(case)["stages"][0]["hints"],
            ["Count the bells."],
        )

    def test_later_blind_stage_includes_earned_prior_transition_but_not_future_dialogue(self):
        case = {
            "stages": [
                {
                    "stage": 1,
                    "dialogue_turns": [{"speaker": "Keeper", "text": "The clock strikes seven."}],
                    "success_transition": [
                        {"speaker": "Keeper", "text": "The incident happened in the evening."}
                    ],
                    "answer": "1900",
                    "solvability_proof": "private",
                },
                {
                    "stage": 2,
                    "dialogue_turns": [{"speaker": "Guard", "text": "The system uses 24-hour time."}],
                    "success_transition": [
                        {"speaker": "Guard", "text": "A future revelation."}
                    ],
                    "answer": "1901",
                    "solvability_proof": "private",
                },
            ]
        }
        blind = comparative_test.build_answer_blind_export(
            case, "save_santa", 2, "Case A"
        )
        first_evidence = blind["stages"][0]["player_available_evidence"]
        second_evidence = blind["stages"][1]["player_available_evidence"]
        self.assertEqual(len(first_evidence), 1)
        self.assertNotIn(
            "success_transition_dialogue",
            first_evidence[0]["player_available_evidence"],
        )
        self.assertEqual(len(second_evidence), 2)
        self.assertIn(
            "The incident happened in the evening.",
            json.dumps(second_evidence),
        )
        self.assertIn(
            "The system uses 24-hour time.",
            json.dumps(second_evidence),
        )
        self.assertNotIn("A future revelation.", json.dumps(second_evidence))
        self.assertNotIn("1900", json.dumps(blind))
        self.assertNotIn("1901", json.dumps(blind))

    def test_android_review_packages_are_separate_spoiler_safe_and_blind(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            run_directory = Path(temporary_directory) / "comparison"
            pipeline_directory = run_directory / "pipelines" / "production"
            runtime = pipeline_directory / ".runtime"
            blind_directory = run_directory / "BLIND" / "Case-A"
            spoiler_directory = pipeline_directory / "SPOILERS"
            runtime.mkdir(parents=True)
            blind_directory.mkdir(parents=True)
            spoiler_directory.mkdir(parents=True)
            private_profile = {
                "home": {"name": "Private Home Name"},
                "residents": [{"name": "Private Resident"}],
            }
            case = {
                "case_summary": "Private Resident investigates Private Home Name.",
                "creative_selection": {"theme_id": "save_santa"},
                "stages": [{
                    "stage": 1,
                    "dialogue_turns": [
                        {"speaker": "Detective", "text": "The bells ring three times."}
                    ],
                    "answer": "4826",
                    "solvability_proof": "The hidden answer is 4826.",
                    "hints": ["Count each bell."],
                    "countable_audio_clue": {
                        "asset_id": "save_santa.puzzle.clock",
                        "groups": [3],
                        "spoken_recovery": "Three bells ring.",
                    },
                    "audio_evidence_description": "A clock chime.",
                }],
            }
            selection = comparative_test._creative_selection_record(
                comparative_test._creative_context("11", None, None)[1]
            )
            manifest = {
                "run_id": "android-package-test",
                "blind_labels": {"Case A": "production"},
                "personalisation_selected": True,
                "theme_name": "Save Santa",
                "difficulty": 1,
                "creative_selection": selection,
                "audio_catalogue_sha256": "a" * 64,
            }
            comparative_test._write_json(
                run_directory / "run-manifest.json", manifest
            )
            comparative_test._write_json(
                runtime / "case_state.json", {"case": case}
            )
            comparative_test._write_json(
                pipeline_directory / "report.json",
                {
                    "status": "passed",
                    "generation_path": "production",
                    "case_structure_validated": True,
                    "puzzle_review_passed": True,
                    "story_editor_passed": True,
                },
            )
            comparative_test._write_json(
                blind_directory / "PLAYER-AVAILABLE-PUZZLE-EVIDENCE.json",
                comparative_test.build_answer_blind_export(
                    case, "save_santa", 1, "Case A", private_profile
                ),
            )
            comparative_test._write_json(
                blind_directory / "SCORECARD.json",
                comparative_test.build_review_scorecard("Case A"),
            )
            comparative_test._write_json(
                blind_directory / "OWNER-SPOILER-FREE-SUMMARY.json",
                {
                    "pipeline_label": "Case A",
                    "theme": "save_santa",
                    "difficulty": 1,
                    "spoiler_free_summary": "A mystery at Private Home Name.",
                },
            )
            comparative_test._write_json(
                spoiler_directory / "SPOILERS-answers-and-proofs.json",
                comparative_test.build_solution_export(case),
            )
            comparative_test._write_json(
                spoiler_directory / "HINTS-OPEN-AFTER-FIRST-SOLVE.json",
                comparative_test.build_hints_export(case),
            )
            audio_directory = (
                pipeline_directory / "AUDIO" / "stage-01" / "attempt-01"
            )
            audio_directory.mkdir(parents=True)
            wav_path = audio_directory / "telephone-mixed.wav"
            with wave.open(str(wav_path), "wb") as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(8000)
                stream.writeframes(struct.pack("<h", 500))
            comparative_test._write_json(
                audio_directory / "audio-report.json",
                {
                    "status": "passed",
                    "output_files": {
                        "telephone_mixed": {
                            "filename": "telephone-mixed.wav",
                            "size_bytes": wav_path.stat().st_size,
                        }
                    },
                },
            )

            with self.assertRaisesRegex(
                comparative_test.ComparativeTestError, "same local profile"
            ):
                comparative_test.export_android_review_packages(run_directory)
            packages = comparative_test.export_android_review_packages(
                run_directory, private_profile
            )
            self.assertEqual(len(packages), 3)
            self.assertTrue(all("production" not in path.name.lower() for path in packages))
            contents = {}
            for package in packages:
                with zipfile.ZipFile(package) as archive:
                    contents[package.name] = {
                        name: archive.read(name)
                        for name in archive.namelist()
                    }
            all_package_bytes = b"\n".join(
                data
                for package_files in contents.values()
                for data in package_files.values()
            )
            self.assertNotIn(b"test-key", all_package_bytes)
            self.assertNotIn(b"GEMINI_API_KEY", all_package_bytes)
            self.assertNotIn(b"case_state.json", all_package_bytes)
            answer_package = next(
                value for name, value in contents.items()
                if "ANSWER-BLIND" in name
            )
            answer_text = b"\n".join(answer_package.values()).decode("utf-8")
            self.assertNotIn("4826", answer_text)
            self.assertNotIn("Private Home Name", answer_text)
            self.assertNotIn("Private Resident", answer_text)
            self.assertTrue(any(
                name.endswith("PLAYER-AVAILABLE-PUZZLE-EVIDENCE.md")
                for name in answer_package
            ))
            editorial_package = next(
                value for name, value in contents.items()
                if "EDITORIAL-SPOILERS" in name
            )
            editorial_text = b"\n".join(editorial_package.values()).decode("utf-8")
            self.assertIn("4826", editorial_text)
            self.assertIn("SPOILERS", editorial_text)
            self.assertNotIn("Private Home Name", editorial_text)
            self.assertNotIn("Private Resident", editorial_text)
            listening_package = next(
                value for name, value in contents.items()
                if "OWNER-LISTENING" in name
            )
            self.assertTrue(any(name.endswith("-telephone-mixed.wav") for name in listening_package))
            shortlist_file = next(
                data for name, data in listening_package.items()
                if name.endswith("RECOMMENDED-LISTENING-SHORTLIST.json")
            )
            shortlist = json.loads(shortlist_file)
            self.assertLessEqual(len(shortlist), 3)
            self.assertEqual(shortlist[0]["priority"], "core")
            self.assertTrue(shortlist[0]["listening_puzzle"])
            self.assertTrue(any(
                name.endswith("AUDIO-LISTENING-SCORECARD.md")
                for name in listening_package
            ))
            self.assertFalse(any("case_state" in name or "request-journal" in name for name in listening_package))

    def test_tts_cost_requires_provider_modality_usage(self):
        priced = comparative_test._audio_usage_cost({
            "attempts": [{
                "status": "succeeded",
                "model": engine.TTS_PRIMARY_MODEL,
                "usage": {
                    "promptTokensDetails": [
                        {"modality": "TEXT", "tokenCount": 1000}
                    ],
                    "candidatesTokensDetails": [
                        {"modality": "AUDIO", "tokenCount": 2500}
                    ],
                },
            }]
        })
        self.assertEqual(priced["estimated_usd"], 0.023)
        self.assertEqual(priced["unpriced_attempts"], 0)

        incomplete = comparative_test._audio_usage_cost({
            "attempts": [
                {
                    "status": "succeeded",
                    "model": engine.TTS_PRIMARY_MODEL,
                    "usage": {},
                },
                {
                    "status": "failed",
                    "model": engine.TTS_FALLBACK_MODEL,
                },
            ]
        })
        self.assertIsNone(incomplete["estimated_usd"])
        self.assertEqual(incomplete["unpriced_attempts"], 2)

    def test_private_household_names_are_removed_from_blind_exports(self):
        profile = {
            "home": {"name": "Boo Manor"},
            "residents": [{"name": "Mia"}],
        }
        exported = comparative_test._redact_private_names(
            {"summary": "Boo Manor is surrounded by mystery. Mia found a clue."},
            profile,
        )
        self.assertNotIn("Boo Manor", json.dumps(exported))
        redacted = comparative_test._redact_private_profile_values(
            {"summary": "Mia found a clue."}, profile
        )
        self.assertNotIn("Mia", json.dumps(redacted))
        self.assertIn("[PRIVATE DETAIL]", exported["summary"])

    def test_existing_scene_recordings_reopen_without_synthesis(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            run_directory = Path(temporary_directory) / "comparison"
            pipeline_directory = run_directory / "pipelines" / "production"
            audio_directory = (
                pipeline_directory / "AUDIO" / "stage-01" / "attempt-01"
            )
            audio_directory.mkdir(parents=True)
            run_directory.joinpath("run-manifest.json").write_text(
                json.dumps({
                    "run_id": "saved-audio",
                    "pipelines": ["production"],
                    "blind_labels": {"Case A": "production"},
                }),
                encoding="utf-8",
            )
            pipeline_directory.joinpath("report.json").write_text(
                json.dumps({"status": "passed"}),
                encoding="utf-8",
            )
            runtime = pipeline_directory / ".runtime"
            runtime.mkdir()
            runtime.joinpath("case_state.json").write_text(
                json.dumps({
                    "case": {
                        "stages": [{
                            "dialogue_turns": [
                                {"speaker": "Detective", "text": "A test line."}
                            ]
                        }]
                    }
                }),
                encoding="utf-8",
            )
            file_specs = {
                "dialogue-original-24khz.wav": 24000,
                "telephone-speech-only.wav": 8000,
                "telephone-mixed.wav": 8000,
            }
            output_files = {}
            for name, sample_rate in file_specs.items():
                path = audio_directory / name
                with wave.open(str(path), "wb") as stream:
                    stream.setnchannels(1)
                    stream.setsampwidth(2)
                    stream.setframerate(sample_rate)
                    stream.writeframes(struct.pack("<h", 100))
                output_files[name.replace("-", "_").replace(".wav", "")] = {
                    "filename": name,
                    "size_bytes": path.stat().st_size,
                }
            (audio_directory / "audio-report.json").write_text(
                json.dumps({
                    "status": "passed",
                    "scene_id": "stage-01",
                    "pipeline": "production",
                    "actual_tts_request_count": 1,
                    "output_files": output_files,
                }),
                encoding="utf-8",
            )
            (audio_directory / "tts-request-journal.json").write_text(
                json.dumps({"attempts": []}),
                encoding="utf-8",
            )

            with patch.object(comparative_test.engine, "api_post") as api_post:
                report = comparative_test.synthesize_representative_scene(
                    run_directory=run_directory,
                    pipeline="production",
                    scene_id="stage-01",
                    api_key="",
                    results_root=Path(temporary_directory) / "results",
                )

            api_post.assert_not_called()
            self.assertTrue(report["resumed_from_saved_recordings"])
            self.assertEqual(report["actual_tts_request_count"], 0)
            self.assertTrue(
                (run_directory / "AUDIO-COMPARISON-REPORT.md").is_file()
            )

    def test_saved_scene_speech_remixes_offline_without_mutating_source(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            run_directory = results_root / "comparisons" / "saved-audio"
            pipeline_directory = run_directory / "pipelines" / "production"
            audio_directory = (
                pipeline_directory / "AUDIO" / "stage-02" / "attempt-01"
            )
            audio_directory.mkdir(parents=True)
            library_root = (
                results_root / "resources" / "audio-libraries" / "default"
            )
            library = audio_library.AudioLibrary(
                library_root, seed=False, low_space_min_bytes=0
            )
            catalogue_hash = comparative_test.hashlib.sha256(
                (library_root / "catalog.v1.json").read_bytes()
            ).hexdigest()
            run_directory.joinpath("run-manifest.json").write_text(
                json.dumps({
                    "run_id": "saved-audio",
                    "pipelines": ["production"],
                    "audio_library_relative_path": (
                        "resources/audio-libraries/default"
                    ),
                    "audio_catalogue_sha256": catalogue_hash,
                }),
                encoding="utf-8",
            )
            pipeline_directory.joinpath("report.json").write_text(
                json.dumps({"status": "failed"}),
                encoding="utf-8",
            )
            runtime = pipeline_directory / ".runtime"
            runtime.mkdir()
            runtime.joinpath("case_state.json").write_text(
                json.dumps({
                    "theme_code": "11",
                    "case_id": "saved-case",
                    "case": {
                        "creative_selection": {"theme_id": "save_santa"},
                        "stages": [
                            {"dialogue_turns": []},
                            {"dialogue_turns": [
                                {"speaker": "Detective", "text": "Saved speech."}
                            ]},
                        ],
                    },
                }),
                encoding="utf-8",
            )
            source_audio = _wav_bytes(seconds=0.25, sample_rate=8000)
            speech_path = audio_directory / "telephone-speech-only.wav"
            speech_path.write_bytes(source_audio)

            with (
                patch.object(
                    comparative_test.engine,
                    "_snapshot_stage_audio_cues",
                    return_value=[],
                ),
                patch.object(
                    comparative_test.engine,
                    "api_post",
                    side_effect=AssertionError("A provider request is forbidden."),
                ) as api_post,
                patch.object(
                    comparative_test,
                    "_choose_comparison_directory",
                    return_value=run_directory,
                ),
                patch.object(
                    comparative_test,
                    "_choose",
                    side_effect=[0, 0, 0],
                ),
                redirect_stdout(io.StringIO()),
            ):
                result = comparative_test._offline_remix_saved_audio_action(
                    results_root
                )

            api_post.assert_not_called()
            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["actual_provider_requests"], 0)
            self.assertEqual(speech_path.read_bytes(), source_audio)
            self.assertTrue(Path(result["result_location"]).is_file())
            self.assertTrue(Path(result["report_path"]).is_file())
            saved_report = json.loads(
                Path(result["report_path"])
                .with_suffix(".json")
                .read_text(encoding="utf-8")
            )
            self.assertEqual(saved_report["provider_requests"], 0)
            self.assertFalse(saved_report["speech_regenerated"])
            self.assertTrue(saved_report["source_preserved"])
            self.assertEqual(
                saved_report["source_sha256"],
                comparative_test.hashlib.sha256(source_audio).hexdigest(),
            )

    def test_windows_launcher_checks_supported_python_without_installing_packages(self):
        launcher = (
            Path(__file__).resolve().parents[1]
            / "Run-Assignment23-ComparativeTest.bat"
        ).read_text(encoding="utf-8")
        self.assertIn("sys.version_info < (3, 10)", launcher)
        self.assertIn("comparative_test.py", launcher)
        self.assertNotIn("pip install", launcher.casefold())


if __name__ == "__main__":
    unittest.main()
