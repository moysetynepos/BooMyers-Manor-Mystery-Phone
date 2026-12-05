import copy
import io
import json
import struct
import tempfile
import unittest
import wave
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mystery_phone import audio_library, creative_resources, engine
import comparative_test


class ComparativeTestTests(unittest.TestCase):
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
        self.assertEqual(result, 0)
        self.assertIn("Select a curated audio collection", output.getvalue())
        self.assertIn("No audio preparation was started.", output.getvalue())

    def test_main_oserror_diagnostic_shows_reason_without_private_path(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            results_root = Path(temporary_directory) / "results"
            private_path = results_root / "private-user" / "audio-library"
            stderr = io.StringIO()
            with (
                patch("builtins.input", return_value="1"),
                patch.object(
                    comparative_test,
                    "_run_text_comparison",
                    side_effect=PermissionError(
                        13, "Permission denied", str(private_path)
                    ),
                ),
                redirect_stdout(io.StringIO()),
                redirect_stderr(stderr),
            ):
                result = comparative_test.main(
                    ["--results-root", str(results_root)]
                )
        self.assertEqual(result, 1)
        self.assertIn("PermissionError", stderr.getvalue())
        self.assertIn("errno 13: Permission denied", stderr.getvalue())
        self.assertNotIn("private-user", stderr.getvalue())
        self.assertNotIn(str(results_root), stderr.getvalue())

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
        self.assertIn(
            "test.commons.wind: failed — The Commons source returned HTTP 503.",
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

    def test_pair_requires_explicit_approval_and_shares_creative_context(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            results_root = root / "results"
            library = audio_library.AudioLibrary(
                results_root / "resources" / "audio-libraries" / "default",
                low_space_min_bytes=0,
                seed=False,
            )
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
                run_directory, reports, manifest = comparative_test.run_comparison(
                    theme_code="11",
                    difficulty=1,
                    pipelines=("production", "modular_experimental"),
                    api_key="test-key",
                    results_root=results_root,
                    library=library,
                    confirmation="RUN",
                    continue_after_failure=lambda _reports: True,
                    run_id="offline-parity-test",
                )

            self.assertEqual(len(reports), 2)
            self.assertEqual(provider_run.call_count, 2)
            calls = provider_run.call_args_list
            contexts = [call.kwargs["creative_context"] for call in calls]
            self.assertEqual(contexts[0], contexts[1])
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
            self.assertTrue(run_directory.is_relative_to(results_root))
            self.assertEqual(
                manifest["maximum_authorized_text_requests"], 7
            )
            self.assertEqual(manifest["authorization"]["tts_requests"], 0)
            self.assertEqual(manifest["authorization"]["telephone_calls"], 0)
            self.assertEqual(manifest["authorization"]["home_assistant_webhooks"], 0)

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
