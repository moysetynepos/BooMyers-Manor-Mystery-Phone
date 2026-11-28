import base64
import io
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine


ROOT = Path(__file__).resolve().parents[1]


def valid_case(answers=None):
    answers = answers or ["1206", "3157", "4289", "5468", "7286"]
    stages = []
    for index, answer in enumerate(answers, start=1):
        stages.append({
            "stage": index,
            "answer": answer,
            "solvability_proof": "The spoken clue directly identifies these four digits.",
            "caller_speech": " ".join(["The clue reveals a number."] * 16),
            "recap": "Remember the four details in the caller's story.",
            "hints": ["Listen for the numbers.", "Use the numbers in order.", "Write all four digits down."],
            "wrong_reactions": ["The villain grows more impatient."] * 4,
        })
    return {
        "case_title": "The Test Case",
        "operator_intro": "Good evening, Vicky and Andy.",
        "stages": stages,
        "victory_operator": "Well done.",
        "victory_caller": "You solved the case.",
        "bad_ending_villain": "The villain escapes.",
    }


class MysteryEngineTests(unittest.TestCase):
    def test_existing_creative_catalogues_are_preserved(self):
        self.assertEqual(len(engine.THEMES), 16)
        self.assertEqual(len(engine.EASTER_EGGS), 6)
        self.assertEqual(len(engine.DIFFICULTY_PROFILES), 5)

    def test_random_theme_selection_uses_the_existing_theme_catalogue(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine.random, "choice", side_effect=["11", engine.THEMES["11"]["villains"][0]]),
                patch.object(engine, "gemini_text_json", return_value=valid_case()),
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(Path(directory) / "case_state.json")),
            ):
                state = engine.generate_full_case("50", 1, "test-key")
            self.assertEqual(state["theme_code"], "11")

    def test_valid_five_stage_case_passes_validation(self):
        case = valid_case()
        self.assertIs(engine.validate_case_data(case, max_lives=5), case)

    def test_case_rejects_reserved_codes_duplicate_answers_and_bad_stage_counts(self):
        for answers in (
            ["1101", "3157", "4289", "5468", "7286"],
            ["1206", "1206", "4289", "5468", "7286"],
        ):
            with self.subTest(answers=answers):
                with self.assertRaises(ValueError):
                    engine.validate_case_data(valid_case(answers), max_lives=5)

        with self.assertRaisesRegex(ValueError, "exactly five"):
            engine.validate_case_data({**valid_case(), "stages": []}, max_lives=5)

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
