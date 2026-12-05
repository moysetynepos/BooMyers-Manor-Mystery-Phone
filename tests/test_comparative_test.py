import copy
import json
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from mystery_phone import audio_library, creative_resources, engine
import comparative_test


class ComparativeTestTests(unittest.TestCase):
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

    def test_answer_blind_listening_export_excludes_solution_metadata(self):
        case = {
            "stages": [{
                "stage": 1,
                "dialogue_turns": [
                    {"speaker": "Detective", "text": "Three bells ring."}
                ],
                "answer": "4826",
                "solvability_proof": "The hidden answer is 4826.",
                "hints": ["Count the bells."],
                "sound_puzzle": {"answer_count": 3},
                "audible_group_counts": [3],
                "audio_evidence_description": "A sequence of bell sounds.",
            }]
        }
        blind = comparative_test.build_answer_blind_export(
            case, "save_santa", 1, "Case A"
        )
        blind_json = json.dumps(blind)
        self.assertIn("Three bells ring.", blind_json)
        self.assertIn("scheduled", blind_json)
        self.assertNotIn("4826", blind_json)
        self.assertNotIn("solvability_proof", blind_json)
        self.assertNotIn("audible_group_counts", blind_json)
        self.assertEqual(
            comparative_test.build_solution_export(case)["stages"][0]["answer"],
            "4826",
        )
        self.assertEqual(
            comparative_test.build_hints_export(case)["stages"][0]["hints"],
            ["Count the bells."],
        )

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
        profile = {"home": {"name": "Boo Manor"}}
        exported = comparative_test._redact_private_names(
            {"summary": "Boo Manor is surrounded by mystery."}, profile
        )
        self.assertNotIn("Boo Manor", json.dumps(exported))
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
