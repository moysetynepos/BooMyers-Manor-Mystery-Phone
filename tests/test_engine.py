import base64
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine


ROOT = Path(__file__).resolve().parents[1]


def valid_case(answers=None, stage_count=5):
    answers = answers or [f"{3000 + index * 10:04d}" for index in range(stage_count)]
    stages = []
    for index, answer in enumerate(answers, start=1):
        stages.append({
            "stage": index,
            "puzzle_style": engine.PUZZLE_STYLES[(index - 1) % len(engine.PUZZLE_STYLES)],
            "answer": answer,
            "solvability_proof": f"The spoken clue derives the four digits {answer}.",
            "caller_speech": " ".join(["The clue reveals a number."] * 16),
            "recap": "Remember the four details in the caller's story.",
            "hints": ["Listen for the numbers.", "Use the numbers in order.", "Write all four digits down."],
            "wrong_reactions": ["The villain grows more impatient."] * 4,
        })
    return {
        "case_title": "The Test Case",
        "case_summary": "A caller reports a troubling disappearance at the manor.",
        "supporting_characters": ["Constable Higgins", "Mrs. Bell"],
        "operator_intro": "Good evening, Vicky and Andy.",
        "stages": stages,
        "victory_operator": "Well done.",
        "victory_caller": "You solved the case.",
        "bad_ending_villain": "The villain escapes.",
        "failure_endings": [
            "The villain escapes by train.",
            "The villain seals the manor gates.",
            "The villain takes over the switchboard.",
        ],
    }


def valid_review(case):
    return {
        "stages": [
            {
                "stage": stage["stage"],
                "answer": stage["answer"],
                "answer_follows": True,
                "sufficient_information": True,
                "unique_solution": True,
                "explanation_matches": True,
                "internally_consistent": True,
                "spoken_only": True,
                "difficulty_appropriate": True,
                "issues": [],
            }
            for stage in case["stages"]
        ]
    }


def active_state(case, theme_code="11", difficulty=1):
    profile = engine.DIFFICULTY_PROFILES[difficulty]
    return {
        "active": True,
        "theme_code": theme_code,
        "theme_name": engine.THEMES[theme_code]["name"],
        "difficulty": difficulty,
        "difficulty_name": profile["name"],
        "stage_count": len(case["stages"]),
        "max_lives": profile["lives"],
        "lives_left": profile["lives"],
        "current_stage": 0,
        "hint_index": 0,
        "villain_name": engine.THEMES[theme_code]["villains"][0]["name"],
        "case": case,
    }


class MysteryEngineTests(unittest.TestCase):
    def test_existing_creative_catalogues_are_preserved(self):
        self.assertEqual(len(engine.THEMES), 16)
        self.assertEqual(len(engine.EASTER_EGGS), 6)
        self.assertEqual(len(engine.DIFFICULTY_PROFILES), 5)
        self.assertEqual(set(engine.THEMES), {
            "11", "12", "13", "21", "22", "23", "24", "25",
            "31", "32", "33", "34", "41", "42", "43", "44",
        })
        self.assertTrue(all(len(theme["villains"]) >= 5 for theme in engine.THEMES.values()))
        for villains in engine.ADDITIONAL_VILLAINS.values():
            self.assertTrue(all(
                villain["motivation"] and villain["escalation"] and villain["bad_ending"]
                for villain in villains
            ))
            self.assertEqual(len({villain["motivation"] for villain in villains}), len(villains))
        self.assertIn("Black Dog", {v["name"] for v in engine.THEMES["21"]["villains"]})
        self.assertIn("John Clay", {v["name"] for v in engine.THEMES["31"]["villains"]})
        self.assertIn("Leslie Garland", {v["name"] for v in engine.THEMES["32"]["villains"]})
        self.assertIn("Harlan Orgill", {v["name"] for v in engine.THEMES["32"]["villains"]})

    def test_random_theme_selection_uses_the_existing_theme_catalogue(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine.random, "choice", return_value="11"),
                patch.object(engine.random, "choices", return_value=[engine.THEMES["11"]["villains"][0]]),
                patch.object(
                    engine, "gemini_text_json",
                    side_effect=[valid_case(), valid_review(valid_case())],
                ),
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(Path(directory) / "case_state.json")),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
            ):
                state = engine.generate_full_case("50", 1, "test-key", stage_count=5)
            self.assertEqual(state["theme_code"], "11")

    def test_story_generation_prompt_preserves_personalization_formatting(self):
        for theme_code in engine.THEMES:
            with self.subTest(theme_code=theme_code), tempfile.TemporaryDirectory() as directory:
                case = valid_case()
                villain_index = 1 if theme_code == "23" else 0
                with (
                    patch.object(
                        engine.random,
                        "choices",
                        return_value=[engine.THEMES[theme_code]["villains"][villain_index]],
                    ),
                    patch.object(
                        engine,
                        "gemini_text_json",
                        side_effect=[case, valid_review(case)],
                    ) as generator,
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(Path(directory) / "case_state.json")),
                    patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                ):
                    engine.generate_full_case(theme_code, 1, "test-key", stage_count=5)

                prompt = generator.call_args_list[0].args[0]
                self.assertIn(
                    "LIVES PER CLUE: 5\n\nPERSONAL EASTER EGGS: Naturally weave",
                    prompt,
                )
                self.assertNotIn('"  PERSONAL EASTER EGGS:', prompt)
                self.assertNotIn("BooMyers Manor, BooMyers Manor", prompt)
                self.assertNotIn("time is up down at BooMyers Manor", prompt)
                self.assertNotIn("modeled at BooMyers Manor", prompt)
                if theme_code == "23":
                    self.assertIn("time is up at BooMyers Manor—and down here", prompt)
                if theme_code == "25":
                    self.assertIn("modeled on BooMyers Manor", prompt)
                if theme_code == "34":
                    self.assertIn(
                        "right inside BooMyers Manor! Mister Myers",
                        prompt,
                    )
                    self.assertNotIn(
                        "inside BooMyers Manor at BooMyers Manor",
                        prompt,
                    )

    def test_valid_five_stage_case_passes_validation(self):
        case = valid_case()
        self.assertIs(engine.validate_case_data(case, max_lives=5), case)

    def test_all_stage_counts_validate_and_are_persisted_at_case_creation(self):
        for stage_count in range(5, 11):
            with self.subTest(stage_count=stage_count):
                case = valid_case(stage_count=stage_count)
                self.assertEqual(
                    len(engine.validate_case_data(case, max_lives=5)["stages"]),
                    stage_count,
                )
                with self.assertRaisesRegex(ValueError, "exactly"):
                    engine.validate_case_data(
                        case, max_lives=5, expected_stage_count=stage_count + 1
                    )

        with tempfile.TemporaryDirectory() as directory:
            case = valid_case(stage_count=7)
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(Path(directory) / "case_state.json")),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                patch.object(engine.random, "choices", return_value=[engine.THEMES["11"]["villains"][0]]),
                patch.object(
                    engine, "gemini_text_json",
                    side_effect=[case, valid_review(case)],
                ),
            ):
                state = engine.generate_full_case("11", 1, "test-key", stage_count=7)
                reloaded = engine.load_state()
            self.assertEqual(state["stage_count"], 7)
            self.assertEqual(reloaded["stage_count"], 7)
            self.assertEqual(len(reloaded["case"]["stages"]), 7)

    def test_stage_count_weights_favour_the_expected_difficulty_ranges(self):
        for difficulty, weights in engine.STAGE_COUNT_WEIGHTS.items():
            self.assertEqual(set(weights), set(range(5, 11)))
            self.assertTrue(all(weight > 0 for weight in weights.values()))
            with patch.object(engine.random, "choices", return_value=[10]) as chooser:
                self.assertEqual(engine.choose_stage_count(difficulty), 10)
                self.assertEqual(chooser.call_args.kwargs["weights"], tuple(weights.values()))
        self.assertGreater(
            sum(engine.STAGE_COUNT_WEIGHTS[1][stage] for stage in (5, 6)),
            sum(engine.STAGE_COUNT_WEIGHTS[1][stage] for stage in (7, 8, 9, 10)),
        )
        self.assertGreater(
            sum(engine.STAGE_COUNT_WEIGHTS[3][stage] for stage in (6, 7, 8, 9)),
            engine.STAGE_COUNT_WEIGHTS[3][5] + engine.STAGE_COUNT_WEIGHTS[3][10],
        )
        self.assertGreater(
            sum(engine.STAGE_COUNT_WEIGHTS[5][stage] for stage in (8, 9, 10)),
            sum(engine.STAGE_COUNT_WEIGHTS[5][stage] for stage in (5, 6, 7)),
        )

    def test_case_rejects_reserved_codes_duplicate_answers_and_bad_stage_counts(self):
        for answers in (
            ["1101", "3157", "4289", "5468", "7286"],
            ["1206", "1206", "4289", "5468", "7286"],
        ):
            with self.subTest(answers=answers):
                with self.assertRaises(ValueError):
                    engine.validate_case_data(valid_case(answers), max_lives=5)

        with self.assertRaisesRegex(ValueError, "between five and ten"):
            engine.validate_case_data({**valid_case(), "stages": []}, max_lives=5)

    def test_puzzle_validator_keeps_correctness_checks_without_forcing_style_distribution(self):
        case = valid_case()
        case["stages"][0]["solvability_proof"] = "The clue gives a different result."
        with self.assertRaisesRegex(ValueError, "exact derived answer"):
            engine.validate_case_data(case, max_lives=5)

        case = valid_case()
        for stage in case["stages"]:
            stage["puzzle_style"] = "number_conversion"
        self.assertIs(engine.validate_case_data(case, max_lives=5), case)

        case["stages"][0]["puzzle_style"] = "unknown_style"
        with self.assertRaisesRegex(ValueError, "unsupported puzzle style"):
            engine.validate_case_data(case, max_lives=5)

        for failed_check in (
            "answer_follows",
            "sufficient_information",
            "unique_solution",
            "explanation_matches",
            "internally_consistent",
            "spoken_only",
            "difficulty_appropriate",
        ):
            with self.subTest(failed_check=failed_check):
                case = valid_case()
                review = valid_review(case)
                review["stages"][2][failed_check] = False
                review["stages"][2]["issues"] = ["The spoken clues are ambiguous or inconsistent."]
                with self.assertRaisesRegex(ValueError, failed_check):
                    engine.validate_puzzle_review(review, case)

    def test_failed_generation_preserves_active_and_paused_cases_unchanged(self):
        for was_active in (True, False):
            with self.subTest(was_active=was_active), tempfile.TemporaryDirectory() as directory:
                state_path = Path(directory) / "case_state.json"
                history_path = Path(directory) / "case_history.json"
                previous_state = active_state(valid_case(stage_count=7))
                previous_state.update({
                    "active": was_active,
                    "current_stage": 3,
                    "lives_left": 2,
                    "hint_index": 1,
                })
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(history_path)),
                    patch.object(engine, "MAX_CASE_GENERATION_ATTEMPTS", 2),
                    patch.object(engine, "gemini_text_json", return_value={}) as generator,
                ):
                    engine.save_state(previous_state)
                    original_save = engine.load_state()
                    with self.assertRaisesRegex(RuntimeError, "after 2 attempts"):
                        engine.generate_full_case("11", 1, "test-key", stage_count=5)
                    saved_case = engine.load_state()
                self.assertEqual(generator.call_count, 2)
                self.assertEqual(saved_case, original_save)
                self.assertEqual(saved_case["active"], was_active)
                self.assertEqual(
                    (saved_case["current_stage"], saved_case["lives_left"], saved_case["hint_index"]),
                    (3, 2, 1),
                )

    def test_corrupt_history_does_not_prevent_active_state_save_or_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(engine, "render_call"),
            ):
                history_path.write_text("{broken", encoding="utf-8")
                with self.assertLogs(engine.LOGGER, level="WARNING"):
                    engine.save_state(state)
                saved_state = engine.load_state()
                self.assertEqual(saved_state["case_id"], state["case_id"])
                self.assertTrue(saved_state["active"])
                self.assertEqual(saved_state["current_stage"], 0)

                history_path.unlink()
                engine.save_state(saved_state)
                history_path.write_text("{broken", encoding="utf-8")
                with self.assertLogs(engine.LOGGER, level="WARNING"):
                    for stage in saved_state["case"]["stages"]:
                        engine.handle_dial(stage["answer"])
                self.assertIsNone(engine.load_state())

    def test_unwritable_history_does_not_prevent_active_state_save(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            original_atomic_write = engine._atomic_write_json

            def fail_history_write(path, value):
                if path == str(history_path):
                    raise PermissionError("history is read-only")
                return original_atomic_write(path, value)

            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "_atomic_write_json", side_effect=fail_history_write),
                self.assertLogs(engine.LOGGER, level="WARNING"),
            ):
                engine.save_state(state)
                saved_state = engine.load_state()
            self.assertTrue(saved_state["active"])
            self.assertEqual(saved_state["current_stage"], 0)
            self.assertEqual(saved_state["case_id"], state["case_id"])

    def test_recent_history_reduces_but_does_not_remove_a_previously_used_villain(self):
        theme = engine.THEMES["32"]
        recently_used = theme["villains"][0]
        other_villain = theme["villains"][1]
        with patch.object(
            engine.random, "choices", side_effect=[[recently_used], [other_villain]]
        ) as chooser:
            selected_recent = engine.choose_villain(
                theme,
                "32",
                [{"theme_code": "32", "principal_antagonist": recently_used["name"]}],
            )
            selected_other = engine.choose_villain(theme, "32", [])
        self.assertIs(selected_recent, recently_used)
        self.assertIs(selected_other, other_villain)
        used_weights = chooser.call_args_list[0].kwargs["weights"]
        unused_weights = chooser.call_args_list[1].kwargs["weights"]
        self.assertGreater(used_weights[0], 0)
        self.assertLess(used_weights[0], used_weights[1])
        self.assertEqual(unused_weights[0], unused_weights[1])
        self.assertNotEqual(selected_recent["name"], selected_other["name"])

    def test_demo_audio_is_playable_without_gemini_and_replay_uses_last_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            latest = Path(directory) / "latest.wav"
            demo_copy = Path(directory) / "demo-call.wav"
            with (
                patch.object(engine, "OUTPUT_WAV", str(latest)),
                patch.object(engine, "DEMO_AUDIO", str(ROOT / "mystery_phone/assets/demo_message.wav")),
                patch.object(engine, "get_api_key", side_effect=AssertionError("API key must not be read")),
            ):
                engine.handle_dial("0001", str(demo_copy))
                self.assertEqual(demo_copy.read_bytes(), latest.read_bytes())
                with wave.open(str(demo_copy), "rb") as audio_file:
                    self.assertEqual(
                        (audio_file.getnchannels(), audio_file.getsampwidth(), audio_file.getframerate()),
                        (1, 2, 8000),
                    )

                replay = Path(directory) / "replay.wav"
                engine.handle_dial("0202", str(replay))
                self.assertEqual(replay.read_bytes(), latest.read_bytes())

    def test_gemini_wav_response_is_read_as_pcm_frames(self):
        pcm_frames = b"\x01\x00" * 24
        response_audio = io.BytesIO()
        with wave.open(response_audio, "wb") as audio_file:
            audio_file.setnchannels(1)
            audio_file.setsampwidth(2)
            audio_file.setframerate(24000)
            audio_file.writeframes(pcm_frames)
        response = {
            "candidates": [{
                "content": {
                    "parts": [{
                        "inlineData": {"data": base64.b64encode(response_audio.getvalue()).decode("ascii")}
                    }]
                }
            }]
        }
        with patch.object(engine, "api_post", return_value=response):
            self.assertEqual(engine.gemini_tts_pcm24k("Hello", "Kore", "", "test-key"), pcm_frames)

    def test_audio_assembly_writes_asterisk_compatible_wav_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "call.wav"
            with patch.object(engine, "MEDIA_DIR", directory), patch.object(
                engine.shutil, "which", return_value=None
            ):
                engine.build_final_call_wav(
                    [(engine.synth_tone_pcm24k(440, 0.1), False)],
                    output_wav=str(output_path),
                )
            with wave.open(str(output_path), "rb") as audio_file:
                self.assertEqual(
                    (audio_file.getnchannels(), audio_file.getsampwidth(), audio_file.getframerate()),
                    (1, 2, 8000),
                )
                self.assertGreater(audio_file.getnframes(), 0)

    def test_game_state_survives_atomic_save_and_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            state = {"active": False, "current_stage": 2, "lives_left": 3}
            with patch.object(engine, "BASE_DIR", directory), patch.object(
                engine, "STATE_FILE", str(state_path)
            ):
                engine.save_state(state)
                self.assertEqual(engine.load_state(), state)
                self.assertFalse(Path(f"{state_path}.tmp").exists())

    def test_existing_five_stage_save_remains_playable_and_progresses(self):
        with tempfile.TemporaryDirectory() as directory:
            state = active_state(valid_case())
            state.pop("stage_count")
            state_path = Path(directory) / "case_state.json"
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(engine, "render_call"),
            ):
                engine.save_state(state)
                engine.handle_dial(state["case"]["stages"][0]["answer"])
                progress = engine.load_state()
            self.assertEqual(progress["stage_count"], 5)
            self.assertEqual(progress["current_stage"], 1)
            self.assertEqual(len(progress["case"]["stages"]), 5)

    def test_progression_and_completion_support_short_and_long_cases(self):
        for stage_count in (5, 7, 10):
            with self.subTest(stage_count=stage_count), tempfile.TemporaryDirectory() as directory:
                state = active_state(valid_case(stage_count=stage_count))
                state_path = Path(directory) / "case_state.json"
                history_path = Path(directory) / "case_history.json"
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(history_path)),
                    patch.object(engine, "get_api_key", return_value="test-key"),
                    patch.object(engine, "render_call"),
                ):
                    engine.save_state(state)
                    for index, stage in enumerate(state["case"]["stages"]):
                        engine.handle_dial(stage["answer"])
                        current = engine.load_state()
                        if index < stage_count - 1:
                            self.assertEqual(current["current_stage"], index + 1)
                            self.assertEqual(current["stage_count"], stage_count)
                            self.assertEqual(current["lives_left"], current["max_lives"])
                    self.assertIsNone(engine.load_state())
                    history = engine.load_case_history()
                self.assertEqual(history[-1]["stage_count"], stage_count)
                self.assertEqual(history[-1]["outcome"], "success")

    def test_hints_lives_recap_and_pause_resume_keep_variable_stage_context(self):
        with tempfile.TemporaryDirectory() as directory:
            state = active_state(valid_case(stage_count=7))
            state_path = Path(directory) / "case_state.json"
            render = unittest.mock.Mock()
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(engine, "render_call", render),
            ):
                engine.save_state(state)
                engine.handle_dial("0101")
                engine.handle_dial("0101")
                engine.handle_dial("0101")
                self.assertEqual(engine.load_state()["hint_index"], 2)
                engine.handle_dial("1111")
                self.assertEqual(engine.load_state()["lives_left"], 4)
                engine.handle_dial(state["case"]["stages"][0]["answer"])
                progressed = engine.load_state()
                self.assertEqual(progressed["lives_left"], 5)
                self.assertEqual(progressed["hint_index"], 0)

                engine.handle_dial("0303")
                self.assertIn("Stage 2 of 7", render.call_args.kwargs["op_text"])
                engine.handle_dial("0404")
                self.assertEqual(engine.load_case_history()[-1]["outcome"], "paused")
                engine.handle_dial("0505")
                self.assertTrue(engine.load_state()["active"])
                self.assertIn("stage 2 of 7", render.call_args.kwargs["op_text"])

    def test_five_lives_and_three_lives_remain_tied_to_difficulty(self):
        for difficulty in range(1, 6):
            with self.subTest(difficulty=difficulty), tempfile.TemporaryDirectory() as directory:
                state = active_state(valid_case(), difficulty=difficulty)
                state_path = Path(directory) / "case_state.json"
                expected_lives = 5 if difficulty <= 2 else 3
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                    patch.object(engine, "get_api_key", return_value="test-key"),
                    patch.object(engine, "render_call"),
                ):
                    engine.save_state(state)
                    engine.handle_dial("1111")
                    self.assertEqual(engine.load_state()["lives_left"], expected_lives - 1)
                    engine.handle_dial(state["case"]["stages"][0]["answer"])
                    self.assertEqual(engine.load_state()["lives_left"], expected_lives)

    def test_case_history_is_separate_non_spoiler_and_hint_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            state = active_state(valid_case())
            state["case"]["case_title"] = f"A {state['villain_name']} Enigma"
            state["case"]["case_summary"] = (
                f"An intercepted message names {state['villain_name']} and "
                f"mentions {state['case']['stages'][0]['answer']}."
            )
            state["hint_index"] = 2
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(engine, "render_call") as render,
            ):
                engine.save_state(state)
                loaded_state = engine.load_state()
                archived = engine.load_case_history()[-1]
                self.assertEqual(loaded_state["current_stage"], 0)
                self.assertEqual(archived["outcome"], "in_progress")
                self.assertEqual(archived["stage_count"], 5)
                self.assertEqual(archived["supporting_characters"], ["Constable Higgins", "Mrs. Bell"])
                self.assertIsNone(archived["principal_antagonist"])
                self.assertIsNotNone(archived["started_at"])
                self.assertNotIn("stages", archived)
                self.assertTrue(all(stage["answer"] not in json.dumps(archived) for stage in state["case"]["stages"]))
                self.assertNotIn(state["villain_name"], json.dumps(archived))

                engine.handle_dial(state["case"]["stages"][0]["answer"])
                for stage in state["case"]["stages"][1:]:
                    engine.handle_dial(stage["answer"])
                completed = engine.load_case_history()[-1]
                self.assertEqual(completed["outcome"], "success")
                self.assertEqual(completed["principal_antagonist"], state["villain_name"])
                self.assertIsNotNone(completed["completed_at"])
                self.assertEqual(render.call_args.kwargs["caller_text"], state["case"]["victory_caller"])

    def test_failure_outcome_is_not_a_score_tier_and_uses_story_variant(self):
        for failure_mode in ("give_up", "out_of_lives"):
            with self.subTest(failure_mode=failure_mode), tempfile.TemporaryDirectory() as directory:
                state = active_state(valid_case())
                state["hint_index"] = 2
                state_path = Path(directory) / "case_state.json"
                history_path = Path(directory) / "case_history.json"
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(history_path)),
                    patch.object(engine, "get_api_key", return_value="test-key"),
                    patch.object(engine, "render_call") as render,
                    patch.object(
                        engine.random,
                        "choice",
                        return_value="The villain seals the manor gates.",
                    ),
                ):
                    engine.save_state(state)
                    if failure_mode == "give_up":
                        engine.handle_dial("9999")
                    else:
                        for _ in range(state["max_lives"]):
                            engine.handle_dial("1111")
                    history = engine.load_case_history()
                self.assertEqual(history[-1]["outcome"], "failure")
                self.assertEqual(
                    render.call_args.kwargs["caller_text"],
                    "The villain seals the manor gates.",
                )
                self.assertFalse(
                    any(key in history[-1] for key in ("score", "rank", "achievements"))
                )

    def test_pause_and_resume_keep_the_current_stage_and_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            state = {
                "active": True,
                "theme_code": "11",
                "theme_name": engine.THEMES["11"]["name"],
                "difficulty": 1,
                "difficulty_name": engine.DIFFICULTY_PROFILES[1]["name"],
                "max_lives": 5,
                "lives_left": 3,
                "current_stage": 2,
                "hint_index": 1,
                "villain_name": "Krampus",
                "case": valid_case(),
            }
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(engine, "render_call"),
            ):
                engine.save_state(state)
                engine.handle_dial("0404")
                paused_state = engine.load_state()
                self.assertFalse(paused_state["active"])
                self.assertEqual(
                    (paused_state["current_stage"], paused_state["lives_left"], paused_state["hint_index"]),
                    (2, 3, 1),
                )

                engine.handle_dial("0505")
                resumed_state = engine.load_state()
                self.assertTrue(resumed_state["active"])
                self.assertEqual(
                    (resumed_state["current_stage"], resumed_state["lives_left"], resumed_state["hint_index"]),
                    (2, 3, 1),
                )


if __name__ == "__main__":
    unittest.main()
