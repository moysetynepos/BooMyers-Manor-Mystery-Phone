import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine


ROOT = Path(__file__).resolve().parents[1]


def christmas_case():
    stages = []
    for index in range(1, 6):
        answer = f"{3000 + index * 10:04d}"
        stages.append({
            "stage": index,
            "puzzle_style": engine.PUZZLE_STYLES[index - 1],
            "reasoning_pattern": engine.PUZZLE_REASONING_PATTERNS[index - 1],
            "answer": answer,
            "solvability_proof": f"The spoken clues derive the exact answer {answer}.",
            "earlier_clue_dependencies": [],
            "dialogue_turns": [
                {"speaker": "Santa", "text": " ".join(["The clue yields four digits."] * 8)},
                {"speaker": "Elf", "text": " ".join(["Follow each clue and listen."] * 8)},
            ],
            "recap": "The caller has supplied all the details needed to solve the clue.",
            "hints": [
                "Start by writing down the four details in the order they were spoken.",
                "Use the numbers from the caller's message, not outside information.",
                "Read the spoken digits in order.",
            ],
            "wrong_reactions": ["The sleigh bells jingle impatiently."] * 4,
        })
    return {
        "case_title": "A Test at the North Pole",
        "case_summary": "Santa needs help with a festive emergency.",
        "supporting_characters": ["Santa", "Elf"],
        "operator_intro": "Operator here, connecting the North Pole.",
        "stages": stages,
        "victory_operator": "Splendid work. Santa is back on course.",
        "victory_caller": "Santa thanks you for saving Christmas.",
        "bad_ending_villain": "The villain escapes with the sleigh bells.",
        "failure_endings": [
            "The villain escapes with the sleigh bells.",
            "The North Pole switchboard freezes over.",
            "The sleigh is hidden in a snowstorm.",
        ],
    }


class ChristmasPreparationTests(unittest.TestCase):
    def setUp(self):
        experimental_patcher = patch.dict(
            "os.environ",
            {"MYSTERY_EXPERIMENTAL_GENERATION_ENABLED": "true"},
        )
        experimental_patcher.start()
        self.addCleanup(experimental_patcher.stop)
        route_patcher = patch.object(
            engine, "handle_dial", engine.handle_dial_experimental
        )
        route_patcher.start()
        self.addCleanup(route_patcher.stop)
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        directory = Path(self.temporary_directory.name)
        self.paths = {
            "BASE_DIR": str(directory),
            "MEDIA_DIR": str(directory / "media"),
            "CHRISTMAS_PREPARED_FILE": str(directory / "christmas_prepared.json"),
            "CHRISTMAS_STATUS_FILE": str(directory / "christmas_status.json"),
            "STATE_FILE": str(directory / "case_state.json"),
            "HISTORY_FILE": str(directory / "case_history.json"),
            "OUTPUT_WAV": str(directory / "last_call.wav"),
            "FALLBACK_TXT": str(directory / "last_fallback.txt"),
        }
        for attribute, value in self.paths.items():
            patcher = patch.object(engine, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_wav(self, path, sample=0):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as audio_file:
            audio_file.setnchannels(1)
            audio_file.setsampwidth(2)
            audio_file.setframerate(8000)
            audio_file.writeframes(bytes((sample, 0)) * 800)

    def generated_state(self):
        case = christmas_case()
        return {
            "active": True,
            "theme_code": "11",
            "theme_name": engine.THEMES["11"]["name"],
            "difficulty": 1,
            "difficulty_name": engine.DIFFICULTY_PROFILES[1]["name"],
            "stage_count": 5,
            "case_id": "c" * 32,
            "started_at": "2026-12-24T19:40:00+00:00",
            "max_lives": engine.DIFFICULTY_PROFILES[1]["lives"],
            "lives_left": engine.DIFFICULTY_PROFILES[1]["lives"],
            "current_stage": 0,
            "hint_index": 0,
            "villain_name": "Krampus",
            "case": case,
        }

    def prepare_with_mocks(self):
        stage_render = patch.object(
            engine, "_render_case_stage",
            side_effect=lambda state, api_key, op_text, theme, path, **kwargs: self.write_wav(
                path, state["current_stage"] + 1
            ),
        )
        response_render = patch.object(
            engine, "render_call",
            side_effect=lambda *args, **kwargs: self.write_wav(kwargs["output_wav"]),
        )
        generator = patch.object(
            engine, "generate_full_case", return_value=self.generated_state()
        )
        stage_mock = stage_render.start()
        response_mock = response_render.start()
        mocked_generator = generator.start()
        self.addCleanup(stage_render.stop)
        self.addCleanup(response_render.stop)
        self.addCleanup(generator.stop)
        return mocked_generator

    def test_preparation_forces_five_stages_and_publishes_all_valid_audio(self):
        self.write_wav(self.paths["OUTPUT_WAV"])
        original_latest = Path(self.paths["OUTPUT_WAV"]).read_bytes()
        generator = self.prepare_with_mocks()

        prepared = engine.prepare_christmas_case("test-key")
        loaded = engine.load_christmas_prepared()

        generator.assert_called_once_with(
            "11", 1, "test-key", stage_count=5, persist_active=False, christmas=True
        )
        self.assertEqual(prepared["state"]["stage_count"], 5)
        self.assertEqual(len(prepared["state"]["case"]["stages"]), 5)
        self.assertEqual(engine.load_christmas_status()["status"], "ready")
        self.assertEqual(Path(self.paths["OUTPUT_WAV"]).read_bytes(), original_latest)
        self.assertFalse(Path(self.paths["STATE_FILE"]).exists())
        self.assertEqual(len(loaded["assets"]), 38)
        self.assertTrue(
            all(f"wrong_{lives}" in loaded["assets"] for lives in range(1, 5))
        )
        self.assertTrue(
            all(
                key in loaded["assets"]
                for key in ("pause", "directory", "holiday_egg")
            )
        )
        self.assertTrue(all(engine._validate_asterisk_wav(path) for path in loaded["assets"].values()))

    def test_valid_preparation_is_reused_and_failed_forced_regeneration_preserves_it(self):
        generator = self.prepare_with_mocks()

        first = engine.prepare_christmas_case("test-key")
        first_manifest = Path(self.paths["CHRISTMAS_PREPARED_FILE"]).read_bytes()
        with patch.object(
            engine, "get_api_key", side_effect=AssertionError("cached preparation needs no API key")
        ):
            reused = engine.prepare_christmas_case()
        self.assertEqual(first["id"], reused["id"])
        generator.assert_called_once()

        with patch.object(engine, "generate_full_case", side_effect=RuntimeError("provider unavailable")):
            with self.assertRaisesRegex(RuntimeError, "provider unavailable"):
                engine.prepare_christmas_case("test-key", force=True)
        self.assertEqual(Path(self.paths["CHRISTMAS_PREPARED_FILE"]).read_bytes(), first_manifest)
        self.assertEqual(engine.load_christmas_prepared()["id"], first["id"])
        self.assertEqual(engine.load_christmas_status()["status"], "failed")

    def test_failed_preparation_does_not_publish_audio_or_ring_fallback(self):
        stage_render = patch.object(engine, "_render_case_stage")
        response_render = patch.object(engine, "render_call")
        generator = patch.object(
            engine, "generate_full_case", side_effect=RuntimeError("generation rejected")
        )
        stage_mock = stage_render.start()
        response_mock = response_render.start()
        generator.start()
        self.addCleanup(stage_render.stop)
        self.addCleanup(response_render.stop)
        self.addCleanup(generator.stop)

        with self.assertRaisesRegex(RuntimeError, "generation rejected"):
            engine.prepare_christmas_case("test-key")
        self.assertFalse(Path(self.paths["CHRISTMAS_PREPARED_FILE"]).exists())
        self.assertEqual(engine.load_christmas_status()["status"], "failed")
        stage_mock.assert_not_called()
        response_mock.assert_not_called()

    def test_preparation_attempts_are_bounded(self):
        with patch.object(
            engine, "generate_full_case", side_effect=RuntimeError("generation rejected")
        ) as generator:
            for _ in range(engine.MAX_CHRISTMAS_PREPARATION_ATTEMPTS):
                with self.assertRaisesRegex(RuntimeError, "generation rejected"):
                    engine.prepare_christmas_case("test-key")
            with self.assertRaisesRegex(RuntimeError, "attempt limit"):
                engine.prepare_christmas_case("test-key")
        self.assertEqual(generator.call_count, engine.MAX_CHRISTMAS_PREPARATION_ATTEMPTS)
        self.assertEqual(
            engine.load_christmas_status()["attempts"],
            engine.MAX_CHRISTMAS_PREPARATION_ATTEMPTS,
        )

    def test_scheduled_start_uses_the_normal_active_save_without_gemini(self):
        self.prepare_with_mocks()
        prepared = engine.prepare_christmas_case("test-key")
        normal_save = {"active": False, "case": {"case_title": "Existing paused case"}}
        Path(self.paths["STATE_FILE"]).write_text(json.dumps(normal_save), encoding="utf-8")
        output = str(Path(self.temporary_directory.name) / "ring.wav")

        with patch.object(engine, "get_api_key", side_effect=AssertionError("must not call Gemini")):
            engine.handle_dial("SURPRISE_CHRISTMAS", output)

        self.assertEqual(Path(output).read_bytes(), Path(prepared["assets"]["stage_1"]).read_bytes())
        self.assertEqual(engine.load_state()["game_mode"], "christmas")
        self.assertTrue(engine.load_state()["active"])
        self.assertFalse((Path(self.temporary_directory.name) / "christmas_state.json").exists())
        self.assertNotEqual(
            json.loads(Path(self.paths["STATE_FILE"]).read_text(encoding="utf-8")),
            normal_save,
        )

    def test_christmas_pause_resume_progress_and_replay_survive_state_reload(self):
        self.prepare_with_mocks()
        prepared = engine.prepare_christmas_case("test-key")
        output = str(Path(self.temporary_directory.name) / "ring.wav")
        engine.handle_dial("SURPRISE_CHRISTMAS", output)
        original = engine.load_state()
        original_answer = original["case"]["stages"][0]["answer"]

        with patch.object(
            engine, "get_api_key", side_effect=AssertionError("Christmas play must be offline")
        ), patch.object(
            engine, "render_call", side_effect=AssertionError("prepared audio must be reused")
        ):
            engine.handle_dial("9998", output)
            self.assertEqual(engine.load_state()["lives_left"], 4)
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["wrong_4"]).read_bytes(),
            )
            engine.handle_dial("0101", output)
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["hint_1_1"]).read_bytes(),
            )
            engine.handle_dial("0303", output)
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["recap_1"]).read_bytes(),
            )
            self.assertEqual(engine.load_state()["hint_index"], 1)

            engine.handle_dial("0404", output)
            paused = engine.load_state()
            self.assertFalse(paused["active"])
            self.assertEqual(paused["current_stage"], 0)
            self.assertEqual(paused["lives_left"], 4)
            self.assertEqual(paused["hint_index"], 1)
            self.assertTrue(Path(self.paths["STATE_FILE"]).exists())

            Path(self.paths["OUTPUT_WAV"]).unlink()
            engine.handle_dial("0202", output)
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["stage_1"]).read_bytes(),
            )
            self.assertEqual(engine.load_state()["current_stage"], 0)

            engine.handle_dial("0505", output)
            resumed = engine.load_state()
            self.assertTrue(resumed["active"])
            self.assertEqual(resumed["case_id"], original["case_id"])
            self.assertEqual(resumed["case"]["stages"][0]["answer"], original_answer)
            self.assertEqual(resumed["lives_left"], 4)
            self.assertEqual(resumed["hint_index"], 1)
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["stage_1"]).read_bytes(),
            )

            engine.handle_dial(original_answer, output)
            advanced = engine.load_state()
            self.assertEqual(advanced["current_stage"], 1)
            self.assertEqual(advanced["lives_left"], advanced["max_lives"])
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["stage_2"]).read_bytes(),
            )

            engine.handle_dial("0404", output)
            engine.load_state()
            engine.handle_dial("0505", output)
            resumed_again = engine.load_state()
            self.assertEqual(resumed_again["current_stage"], 1)
            self.assertEqual(
                resumed_again["case"]["stages"][1]["answer"],
                original["case"]["stages"][1]["answer"],
            )
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["stage_2"]).read_bytes(),
            )

    def test_christmas_menu_and_easter_egg_interlude_do_not_change_lives_or_call_gemini(self):
        self.prepare_with_mocks()
        prepared = engine.prepare_christmas_case("test-key")
        output = str(Path(self.temporary_directory.name) / "ring.wav")
        engine.handle_dial("SURPRISE_CHRISTMAS", output)
        before = engine.load_state()

        with patch.object(
            engine, "get_api_key", side_effect=AssertionError("Christmas play must be offline")
        ), patch.object(
            engine, "render_call", side_effect=AssertionError("prepared audio must be reused")
        ), patch.object(
            engine, "gemini_text_plain", side_effect=AssertionError("Easter egg must be offline")
        ):
            engine.handle_dial("0000", output)
            self.assertFalse(engine.load_state()["active"])
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["directory"]).read_bytes(),
            )
            engine.handle_dial("1940", output)
            state = engine.load_state()
            self.assertFalse(state["active"])
            self.assertEqual(state["lives_left"], before["lives_left"])
            self.assertEqual(state["current_stage"], before["current_stage"])
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["holiday_egg"]).read_bytes(),
            )
            engine.handle_dial("0505", output)
            engine.handle_dial("0404", output)
            self.assertEqual(engine.load_state()["current_stage"], 0)

    def test_christmas_terminal_success_and_failure_use_prepared_endings_offline(self):
        self.prepare_with_mocks()
        prepared = engine.prepare_christmas_case("test-key")
        output = str(Path(self.temporary_directory.name) / "ring.wav")
        engine.handle_dial("SURPRISE_CHRISTMAS", output)
        state = engine.load_state()

        with patch.object(
            engine, "get_api_key", side_effect=AssertionError("Christmas play must be offline")
        ), patch.object(
            engine, "render_call", side_effect=AssertionError("prepared audio must be reused")
        ):
            state["current_stage"] = 4
            state["lives_left"] = 1
            engine.save_state(state)
            engine.handle_dial("9998", output)
            self.assertFalse(Path(self.paths["STATE_FILE"]).exists())
            self.assertEqual(engine.load_christmas_status()["status"], "completed")
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["failure_5"]).read_bytes(),
            )

            engine.handle_dial("SURPRISE_CHRISTMAS", output)
            engine.handle_dial("9999", output)
            self.assertFalse(Path(self.paths["STATE_FILE"]).exists())
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["failure_1"]).read_bytes(),
            )

            engine.handle_dial("SURPRISE_CHRISTMAS", output)
            state = engine.load_state()
            state["current_stage"] = 4
            state["hint_index"] = 2
            engine.save_state(state)
            final_answer = state["case"]["stages"][4]["answer"]
            engine.handle_dial(final_answer, output)
            self.assertFalse(Path(self.paths["STATE_FILE"]).exists())
            self.assertEqual(
                Path(output).read_bytes(),
                Path(prepared["assets"]["success"]).read_bytes(),
            )

    def test_christmas_hint_uses_prepared_audio_and_persists_active_save(self):
        self.prepare_with_mocks()
        prepared = engine.prepare_christmas_case("test-key")
        state = self.generated_state()
        state["game_mode"] = "christmas"
        engine.save_state(state)
        output = str(Path(self.temporary_directory.name) / "hint.wav")

        with patch.object(
            engine, "get_api_key", side_effect=AssertionError("Christmas play must be offline")
        ), patch.object(
            engine, "render_call", side_effect=AssertionError("prepared hints must be reused")
        ):
            engine.handle_dial("0101", output)

        self.assertEqual(
            Path(output).read_bytes(),
            Path(prepared["assets"]["hint_1_1"]).read_bytes(),
        )
        self.assertEqual(engine.load_state()["hint_index"], 1)
        self.assertTrue(Path(self.paths["STATE_FILE"]).exists())

    def test_christmas_case_validation_rejects_every_theme_dial_code_as_an_answer(self):
        dial_codes = {
            f"{theme_code}0{difficulty}"
            for theme_code in (*engine.THEMES, "50")
            for difficulty in range(1, 6)
        }
        self.assertEqual(len(dial_codes), 130)
        for answer in dial_codes:
            with self.subTest(answer=answer):
                case = christmas_case()
                case["stages"][0]["answer"] = answer
                with self.assertRaisesRegex(
                    ValueError, "stage 1 answer uses a reserved telephone code"
                ):
                    engine.validate_case_data(
                        case,
                        max_lives=engine.DIFFICULTY_PROFILES[1]["lives"],
                        expected_stage_count=5,
                        require_speaker_dialogue=True,
                        min_dialogue_words=50,
                        max_dialogue_words=80,
                        minimum_distinct_styles=4,
                        difficulty=1,
                        christmas=True,
                    )


class ChristmasConfigurationTests(unittest.TestCase):
    def test_scheduled_automations_are_disabled_and_date_guarded(self):
        preparation = (ROOT / "christmas_eve_2026.yaml").read_text(encoding="utf-8")
        call = (ROOT / "christmas_eve_call_2026.yaml").read_text(encoding="utf-8")
        self.assertIn("initial_state: false", preparation)
        self.assertIn('at: "19:40:00"', preparation)
        self.assertIn("mystery_phone_prepare", preparation)
        self.assertNotIn("force:", preparation)
        self.assertIn("initial_state: false", call)
        self.assertIn('at: "20:00:00"', call)
        self.assertIn("now().year == 2026", call)
        self.assertIn("state: ready", call)

    def test_installation_documentation_does_not_authorize_christmas_activation(self):
        installation = (ROOT / "INSTALLATION.md").read_text(encoding="utf-8")
        baseline = (ROOT / "DEVELOPMENT_BASELINE.md").read_text(encoding="utf-8")
        self.assertIn("Do not treat these instructions as authorization", installation)
        self.assertIn("do not activate special delivery schedules", baseline)
        self.assertNotIn("explicitly turn both on", installation)

    def test_ring_window_is_serial_bounded_and_uses_answer_state(self):
        retry = (ROOT / "christmas_call_window.yaml").read_text(encoding="utf-8")
        ring = (ROOT / "ring_christmas_phone.yaml").read_text(encoding="utf-8")
        dialplan = (ROOT / "extensions.conf").read_text(encoding="utf-8")
        self.assertIn("mode: single", retry)
        self.assertIn("repeat.index <= 6", retry)
        self.assertIn('timeout: "00:01:25"', retry)
        self.assertIn('timeout: "00:00:30"', retry)
        self.assertIn("answered", retry)
        self.assertIn("Timeout: 75000", ring)
        self.assertIn("CHRISTMAS_MODE=", ring)
        self.assertIn("mystery_phone_christmas_claim", ring)
        self.assertIn("christmas_call_claim['status'] == 200", ring)
        self.assertIn("mystery_phone_christmas_claim:", (ROOT / "configuration_snippet.yaml").read_text(encoding="utf-8"))
        self.assertIn('GotoIf($["${CHRISTMAS_MODE}" = ""]?play)', dialplan)
        self.assertIn("GotoIf($[\"${MYSTERY_ACK}\" != \"ok\"]?answer-unconfirmed,1)", dialplan)
        self.assertIn("Playback(/media/asterisk/mystery_phone/${EXTEN})", dialplan)

    def test_rehearsal_and_manual_cancellation_are_separate_from_schedule(self):
        rehearsal = (ROOT / "christmas_rehearsal_window.yaml").read_text(encoding="utf-8")
        cancel = (ROOT / "christmas_cancel.yaml").read_text(encoding="utf-8")
        self.assertIn("repeat.index <= 2", rehearsal)
        self.assertIn("rehearsal_status", rehearsal)
        self.assertIn("script.christmas_rehearsal_window", cancel)
        self.assertIn("script.christmas_call_window", cancel)


if __name__ == "__main__":
    unittest.main()
