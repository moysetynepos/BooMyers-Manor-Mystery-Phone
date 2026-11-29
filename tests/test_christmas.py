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
            "answer": answer,
            "solvability_proof": f"The spoken clues derive the exact answer {answer}.",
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
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        directory = Path(self.temporary_directory.name)
        self.paths = {
            "BASE_DIR": str(directory),
            "MEDIA_DIR": str(directory / "media"),
            "CHRISTMAS_PREPARED_FILE": str(directory / "christmas_prepared.json"),
            "CHRISTMAS_STATUS_FILE": str(directory / "christmas_status.json"),
            "CHRISTMAS_STATE_FILE": str(directory / "christmas_state.json"),
            "STATE_FILE": str(directory / "case_state.json"),
            "HISTORY_FILE": str(directory / "case_history.json"),
            "OUTPUT_WAV": str(directory / "last_call.wav"),
            "FALLBACK_TXT": str(directory / "last_fallback.txt"),
        }
        for attribute, value in self.paths.items():
            patcher = patch.object(engine, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_wav(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as audio_file:
            audio_file.setnchannels(1)
            audio_file.setsampwidth(2)
            audio_file.setframerate(8000)
            audio_file.writeframes(b"\x00\x00" * 800)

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
            side_effect=lambda state, api_key, op_text, theme, path, **kwargs: self.write_wav(path),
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
        self.assertEqual(len(loaded["assets"]), 31)
        self.assertTrue(all(engine._validate_asterisk_wav(path) for path in loaded["assets"].values()))

    def test_valid_preparation_is_reused_and_failed_forced_regeneration_preserves_it(self):
        generator = self.prepare_with_mocks()
        first = engine.prepare_christmas_case("test-key")
        first_manifest = Path(self.paths["CHRISTMAS_PREPARED_FILE"]).read_bytes()
        reused = engine.prepare_christmas_case("test-key")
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

    def test_scheduled_start_uses_prepared_audio_without_replacing_normal_save(self):
        self.prepare_with_mocks()
        prepared = engine.prepare_christmas_case("test-key")
        normal_save = {"active": False, "case": {"case_title": "Existing paused case"}}
        Path(self.paths["STATE_FILE"]).write_text(json.dumps(normal_save), encoding="utf-8")
        output = str(Path(self.temporary_directory.name) / "ring.wav")

        with patch.object(engine, "get_api_key", side_effect=AssertionError("must not call Gemini")):
            engine.handle_dial("SURPRISE_CHRISTMAS", output)

        self.assertEqual(Path(output).read_bytes(), Path(prepared["assets"]["stage_1"]).read_bytes())
        self.assertEqual(engine.load_state()["game_mode"], "christmas")
        self.assertEqual(
            json.loads(Path(self.paths["STATE_FILE"]).read_text(encoding="utf-8")),
            normal_save,
        )

    def test_christmas_hint_uses_prepared_audio_and_legacy_normal_saves_remain_separate(self):
        self.prepare_with_mocks()
        prepared = engine.prepare_christmas_case("test-key")
        state = self.generated_state()
        state["game_mode"] = "christmas"
        engine.save_state(state)
        output = str(Path(self.temporary_directory.name) / "hint.wav")

        with patch.object(engine, "get_api_key", return_value="test-key"), patch.object(
            engine, "render_call", side_effect=AssertionError("prepared hints must be reused")
        ):
            engine.handle_dial("0101", output)

        self.assertEqual(
            Path(output).read_bytes(),
            Path(prepared["assets"]["hint_1_1"]).read_bytes(),
        )
        self.assertEqual(engine.load_state()["hint_index"], 1)


class ChristmasConfigurationTests(unittest.TestCase):
    def test_scheduled_automations_are_disabled_and_date_guarded(self):
        preparation = (ROOT / "christmas_eve_2026.yaml").read_text(encoding="utf-8")
        call = (ROOT / "christmas_eve_call_2026.yaml").read_text(encoding="utf-8")
        self.assertIn("initial_state: false", preparation)
        self.assertIn('at: "19:40:00"', preparation)
        self.assertIn("mystery_phone_prepare", preparation)
        self.assertIn("initial_state: false", call)
        self.assertIn('at: "20:00:00"', call)
        self.assertIn("now().year == 2026", call)
        self.assertIn("state: ready", call)

    def test_ring_window_is_serial_bounded_and_uses_answer_state(self):
        retry = (ROOT / "christmas_call_window.yaml").read_text(encoding="utf-8")
        ring = (ROOT / "ring_christmas_phone.yaml").read_text(encoding="utf-8")
        self.assertIn("mode: single", retry)
        self.assertIn("repeat.index <= 6", retry)
        self.assertIn('timeout: "00:01:25"', retry)
        self.assertIn("answered", retry)
        self.assertIn("Timeout: 75000", ring)
        self.assertIn("CHRISTMAS_MODE=", ring)

    def test_rehearsal_and_manual_cancellation_are_separate_from_schedule(self):
        rehearsal = (ROOT / "christmas_rehearsal_window.yaml").read_text(encoding="utf-8")
        cancel = (ROOT / "christmas_cancel.yaml").read_text(encoding="utf-8")
        self.assertIn("repeat.index <= 2", rehearsal)
        self.assertIn("rehearsal_status", rehearsal)
        self.assertIn("script.christmas_rehearsal_window", cancel)
        self.assertIn("script.christmas_call_window", cancel)


if __name__ == "__main__":
    unittest.main()
