import ast
import base64
import io
import json
import struct
import tempfile
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine as production_engine
from windows_gemini_diagnostic import diagnostic


class FakeResponse:
    def __init__(self, value):
        self.value = json.dumps(value).encode("utf-8")
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.value


def story_response():
    return {
        "candidates": [{
            "content": {
                "parts": [{"text": '{"title":"The Glass Bell","opening":"A bell rang."}'}]
            }
        }]
    }


def valid_full_mystery():
    stages = []
    styles = (diagnostic.PUZZLE_STYLES[0],) * 5
    operator_text = "The line is clear. Listen closely, and I shall connect the next witness."
    witness_text = " ".join(f"clue{index}" for index in range(70))
    for index, (answer, style) in enumerate(
        zip(("2000", "3000", "4000", "5000", "6000"), styles), start=1
    ):
        stages.append({
            "stage": index,
            "puzzle_style": style,
            "answer": answer,
            "solvability_proof": (
                "The spoken clues identify the ordered digits "
                + ", ".join(answer[:-1])
                + ", and "
                + answer[-1]
                + "."
            ),
            "dialogue_turns": [
                {"speaker": "The Operator", "text": operator_text},
                {"speaker": "Mara Vale", "text": witness_text},
            ],
            "narrative_consequence": (
                f"Discovery {index} establishes a new fact about the lantern."
            ),
            "success_transition": [
                {
                    "speaker": "Mara Vale",
                    "text": f"After discovery {index}, the lantern gives a quiet response.",
                }
            ],
            "recap": "The witness places the lantern beside the east door.",
            "hints": ["Recall the clue.", "Order the details.", "Read the four digits."],
            "wrong_reactions": ["The call grows tense."] * 4,
        })
    return {
        "theme": "BooMyers Manor Mystery",
        "difficulty": 3,
        "case_title": "The Lantern at Low Tide",
        "case_summary": "A storm traps several visitors at a fictional coastal manor.",
        "supporting_characters": ["Mara Vale"],
        "story_arc": {
            "central_mystery": "Who moved the lantern from the east door?",
            "initial_knowledge": "The lantern was found burning after the storm.",
            "stakes": "A trapped visitor may not find the safe passage.",
            "escalation": "Each discovery reveals more about the sealed passage.",
            "resolution": "The group follows the evidence to the safe passage.",
            "character_motivations": [{
                "character": "Mara Vale",
                "motivation": "She wants to guide the visitors safely out.",
            }],
        },
        "antagonist": {
            "name": "Elias Wren",
            "motivation": "He wants to conceal a forged inheritance record.",
            "consequences": "The evidence will be destroyed and an innocent guest blamed.",
        },
        "operator_intro": "Good evening. BooMyers Manor Exchange.",
        "stages": stages,
        "victory_operator": "Well done. The case is closed.",
        "victory_caller": "The evidence is safe and the guests are free.",
        "bad_ending_villain": "Elias escapes as the record burns.",
        "failure_endings": [
            "The record burns in the old stove.",
            "The culprit escapes across the flooded causeway.",
            "The witnesses are locked inside the manor.",
        ],
    }


def full_mystery_response(case, usage=None):
    return {
        "candidates": [{
            "content": {
                "parts": [{"text": json.dumps(case)}]
            }
        }],
        "usageMetadata": usage or {
            "promptTokenCount": 1500,
            "candidatesTokenCount": 8000,
            "totalTokenCount": 9500,
            "thoughtsTokenCount": 2400,
        },
    }


def tts_response(pcm=None):
    pcm = pcm or struct.pack("<h", 500) * 2400
    return {
        "candidates": [{
            "content": {
                "parts": [{
                    "inlineData": {"data": base64.b64encode(pcm).decode("ascii")}
                }]
            }
        }]
    }


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class WindowsGeminiDiagnosticTests(unittest.TestCase):
    def test_api_key_is_only_a_header_and_never_part_of_url_or_payload(self):
        secret = "test-key-not-for-output"
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return FakeResponse(story_response())

        client = diagnostic.GeminiClient(secret, opener=opener)
        client.generate(diagnostic.STORY_MODEL, diagnostic._story_payload())

        request, timeout = requests[0]
        self.assertEqual(timeout, 60)
        self.assertNotIn(secret, request.full_url)
        self.assertEqual(request.get_header("X-goog-api-key"), secret)
        self.assertNotIn(secret, request.data.decode("utf-8"))
        self.assertEqual(client.request_count, 1)
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(
            payload["generationConfig"],
            {
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingLevel": "low"},
            },
        )

    def test_tts_requests_are_paced_and_counted(self):
        clock = FakeClock()
        client = diagnostic.GeminiClient(
            "test-key",
            opener=lambda *_args, **_kwargs: FakeResponse(tts_response()),
            clock=clock.clock,
            sleeper=clock.sleep,
        )
        payload = diagnostic._single_tts_payload("Hello.", diagnostic.OPERATOR)

        client.generate(diagnostic.TTS_MODEL, payload, is_tts=True)
        first_request_time = client._last_tts_request
        client.generate(diagnostic.TTS_MODEL, payload, is_tts=True)

        self.assertEqual(diagnostic.MIN_TTS_INTERVAL_SECONDS, 22)
        self.assertEqual(clock.sleeps, [22])
        self.assertGreaterEqual(client._last_tts_request - first_request_time, 22)
        self.assertEqual(client.request_count, 2)

    def test_error_classification_is_sanitised(self):
        cases = (
            (429, b'{"message":"quota exceeded"}', "quota_exhausted"),
            (429, b'{"message":"too many requests"}', "rate_limit"),
            (402, b'{"message":"billing account required"}', "billing"),
            (401, b'{"message":"invalid key"}', "authentication"),
            (403, b'{"message":"model is not found"}', "model_unavailable"),
            (403, b'{"message":"model is not available"}', "model_unavailable"),
            (404, b'{"message":"not supported for this model"}', "model_unavailable"),
            (503, b'{"message":"temporary"}', "http_error"),
            (400, b'{"message":"bad input"}', "http_error"),
            (None, b"", "other"),
        )
        for status, body, expected in cases:
            with self.subTest(status=status):
                self.assertEqual(diagnostic.classify_error(status, body), expected)

    def test_timeout_and_connection_failures_are_distinguished(self):
        cases = (
            (TimeoutError("secret details"), "timeout"),
            (urllib.error.URLError(TimeoutError("secret details")), "timeout"),
            (urllib.error.URLError("secret connection details"), "connection_failure"),
            (ConnectionError("secret connection details"), "connection_failure"),
        )
        for error, expected in cases:
            with self.subTest(error=type(error).__name__):
                self.assertEqual(diagnostic._network_error_category(error), expected)

    def test_client_reports_timeout_without_exposing_exception_details(self):
        def opener(_request, timeout):
            self.assertEqual(timeout, 60)
            raise TimeoutError("private diagnostic detail")

        client = diagnostic.GeminiClient("test-key", opener=opener)
        with self.assertRaises(diagnostic.DiagnosticError) as raised:
            client.generate(diagnostic.STORY_MODEL, diagnostic._story_payload())

        self.assertEqual(raised.exception.category, "timeout")
        self.assertNotIn("private diagnostic detail", str(raised.exception))

    def test_story_only_uses_120_second_timeout(self):
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return FakeResponse(story_response())

        client = diagnostic.GeminiClient("mock-key", opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda _label: True,
                say=lambda _message: None,
                story_only=True,
            )

        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0][1], 120)
        self.assertIn(f"/models/{diagnostic.STORY_MODEL}:", requests[0][0].full_url)

    def test_flash_lite_story_only_uses_documented_model_once_with_60_second_timeout(self):
        secret = "comparison-key"
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return FakeResponse(story_response())

        client = diagnostic.GeminiClient(secret, opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda _label: True,
                say=lambda _message: None,
                story_only=True,
                story_model=diagnostic.FLASH_LITE_STORY_MODEL,
                story_timeout=60,
            )

        self.assertEqual(len(requests), 1)
        request, timeout = requests[0]
        self.assertEqual(timeout, 60)
        self.assertEqual(
            request.full_url,
            "https://generativelanguage.googleapis.com/v1beta/"
            "models/gemini-3.1-flash-lite:generateContent",
        )
        self.assertEqual(request.get_header("X-goog-api-key"), secret)
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(
            payload["generationConfig"],
            {
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingLevel": "low"},
            },
        )
        self.assertEqual(client.request_count, 1)
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["tests"][0]["model"], "gemini-3.1-flash-lite")
        self.assertEqual(report["tests"][0]["status"], "success")
        self.assertEqual(report["tests"][0]["response_status"], 200)
        self.assertIsNone(report["tests"][0]["error_category"])
        self.assertNotIn(secret, json.dumps(report))

    def test_full_mystery_request_uses_high_thinking_once_and_matches_production_structure(self):
        secret = "private-test-key"
        case = valid_full_mystery()
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return FakeResponse(full_mystery_response(case))

        client = diagnostic.GeminiClient(secret, opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_full_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                600,
                confirm=lambda _label: True,
                say=lambda _message: None,
            )

            generated_case = json.loads(
                (Path(directory) / report["generated_case_file"]).read_text(encoding="utf-8")
            )
            self.assertNotIn("caller_speech", generated_case["stages"][0])
            self.assertNotIn("voice_profiles", generated_case)
            self.assertIn("antagonist", generated_case)
            self.assertIn("success_transition", generated_case["stages"][0])
            transition_text = generated_case["stages"][0]["success_transition"][0]["text"]
            self.assertEqual(
                len({stage["puzzle_style"] for stage in generated_case["stages"]}),
                1,
            )
            production_engine.validate_case_data(
                generated_case,
                max_lives=5,
                expected_stage_count=5,
                require_speaker_dialogue=True,
                min_dialogue_words=75,
                max_dialogue_words=115,
            )
            self.assertIn("caller_speech", generated_case["stages"][0])
            self.assertNotIn(transition_text, generated_case["stages"][0]["caller_speech"])
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(encoding="utf-8")
            )

        self.assertEqual(len(requests), 1)
        request, timeout = requests[0]
        self.assertEqual(timeout, 600)
        self.assertEqual(
            request.full_url,
            "https://generativelanguage.googleapis.com/v1beta/"
            "models/gemini-3.5-flash-lite:generateContent",
        )
        self.assertEqual(request.get_header("X-goog-api-key"), secret)
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(
            payload["generationConfig"],
            {
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingLevel": "high"},
            },
        )
        self.assertIn("fictional", payload["contents"][0]["parts"][0]["text"])
        self.assertEqual(client.request_count, 1)
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["model"], diagnostic.FLASH_LITE_35_STORY_MODEL)
        self.assertEqual(report["thinking_level"], "high")
        self.assertEqual(report["response_status"], 200)
        self.assertEqual(report["token_usage"]["total_token_count"], 9500)
        self.assertEqual(report["structural_validation"], "passed")
        self.assertEqual(
            report["editorial_review"],
            "not_run_requires_separate_owner_confirmation",
        )
        self.assertEqual(report["human_review"], "required")
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["theme"], "BooMyers Manor Mystery")
        self.assertEqual(report["difficulty"], 3)
        self.assertNotIn(secret, json.dumps(saved_report))
        self.assertNotIn("case_title", json.dumps(saved_report))

    def test_full_mystery_decline_makes_no_request_and_saves_review_status(self):
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=lambda *_args, **_kwargs: self.fail("declined test must not call API"),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_full_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                600,
                confirm=lambda _label: False,
                say=lambda _message: None,
            )
            report_path = Path(directory) / report["report_file"]
            report_path_exists = report_path.is_file()

        self.assertEqual(report["status"], "skipped")
        self.assertEqual(report["requests_made"], 0)
        self.assertEqual(report["structural_validation"], "not_run")
        self.assertEqual(report["human_review"], "required")
        self.assertTrue(report_path_exists)

    def test_full_mystery_accepts_repeated_styles_but_rejects_unknown_style(self):
        self.assertEqual(diagnostic.PUZZLE_STYLES, production_engine.PUZZLE_STYLES)
        self.assertTrue(diagnostic.RESERVED_CODES <= production_engine.RESERVED_CODES)
        self.assertTrue(all(
            code in diagnostic.RESERVED_CODES
            or code.endswith(("01", "02", "03", "04", "05"))
            for code in production_engine.RESERVED_CODES
        ))

        case = valid_full_mystery()
        self.assertEqual(
            {stage["puzzle_style"] for stage in case["stages"]},
            {diagnostic.PUZZLE_STYLES[0]},
        )
        self.assertIs(diagnostic.validate_full_mystery(case), case)

        case = valid_full_mystery()
        case["stages"][0]["puzzle_style"] = "made_up_style"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_puzzle_style")

    def test_previous_solvability_proof_format_failure_is_accepted_and_normalized(self):
        case = valid_full_mystery()
        stage = case["stages"][0]
        self.assertNotIn(stage["answer"], stage["solvability_proof"])
        self.assertIn("2, 0, 0, and 0", stage["solvability_proof"])

        self.assertIs(diagnostic.validate_full_mystery(case), case)
        self.assertIn(stage["answer"], stage["solvability_proof"])
        production_engine.validate_case_data(
            case,
            max_lives=5,
            expected_stage_count=5,
            require_speaker_dialogue=True,
            min_dialogue_words=75,
            max_dialogue_words=115,
        )

        case = valid_full_mystery()
        case["stages"][0]["solvability_proof"] = (
            "The spoken clues identify the ordered digits 2, 0, 0, 1."
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_solvability_proof")

    def test_existing_spoken_dialogue_word_limit_remains_enforced(self):
        case = valid_full_mystery()
        case["stages"][4]["dialogue_turns"][1]["text"] = "A short clue."
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "dialogue_word_count")

    def test_success_transitions_allow_different_scene_lengths_and_forms(self):
        case = valid_full_mystery()
        case["stages"][0]["success_transition"] = [
            {"speaker": "Mara Vale", "text": "The lantern flickers twice."},
            {"speaker": "The Operator", "text": "Did you hear that click?"},
            {"speaker": "Mara Vale", "text": "Someone has opened the west passage."},
        ]
        case["stages"][1]["success_transition"] = [
            {"speaker": "Mara Vale", "text": "The line falls quiet."},
        ]

        self.assertIs(diagnostic.validate_full_mystery(case), case)
        self.assertNotIn("transition_type", case["stages"][0]["success_transition"][0])

    def test_success_transition_requires_known_speaker_tagged_dialogue(self):
        case = valid_full_mystery()
        case["stages"][0]["success_transition"] = [
            {"speaker": "Unlisted Caller", "text": "The signal fades."},
        ]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "unknown_dialogue_speaker")

        case = valid_full_mystery()
        case["stages"][0]["success_transition"] = [{"speaker": "Mara Vale"}]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_success_transition")

    def test_hints_are_progressive_and_must_not_reveal_the_answer(self):
        case = valid_full_mystery()
        self.assertIs(diagnostic.validate_full_mystery(case), case)
        prompt = " ".join(diagnostic._full_mystery_prompt("Save Santa", 1).split())
        self.assertIn("Hint 1 draws attention to a relevant detail", prompt)
        self.assertIn("Hint 2 suggests a useful connection", prompt)
        self.assertIn("Hint 3 clearly explains the general method", prompt)
        self.assertIn("Hints never change an ending or impose a performance penalty", prompt)

        case["stages"][0]["hints"][2] = "The digits are 2, 0, 0, 0."
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "hint_reveals_answer")

    def test_theme_and_difficulty_are_prompted_and_validated(self):
        theme = "The Vanishing Village"
        payload = diagnostic._mystery_payload(theme, 5)
        prompt = " ".join(payload["contents"][0]["parts"][0]["text"].split())
        self.assertIn(f'The requested theme is "{theme}"', prompt)
        self.assertIn("do not assume every story is a murder investigation", prompt)
        self.assertIn("future themes", prompt)
        self.assertIn("selected difficulty is 5 of 5", prompt)

        case = valid_full_mystery()
        case["theme"] = theme
        case["difficulty"] = 5
        self.assertIs(
            diagnostic.validate_full_mystery(
                case, expected_theme=theme, expected_difficulty=5
            ),
            case,
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case, expected_theme="Another Theme")
        self.assertEqual(raised.exception.category, "invalid_theme")

    def test_narrative_fields_and_cast_consistency_are_structurally_required(self):
        case = valid_full_mystery()
        case["stages"][1]["narrative_consequence"] = (
            case["stages"][0]["narrative_consequence"]
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_narrative_progression")

        case = valid_full_mystery()
        case["story_arc"]["character_motivations"][0]["character"] = "Unknown"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_character_motivations")

    def test_full_mystery_rejects_reserved_answers(self):
        case = valid_full_mystery()
        case["stages"][0]["answer"] = "1940"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_answer")

    def test_full_mystery_quota_failure_is_reported_without_retry_or_raw_error(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            self.assertEqual(timeout, 600)
            raise urllib.error.HTTPError(
                request.full_url,
                429,
                "Too Many Requests",
                {},
                io.BytesIO(b'{"message":"private quota details"}'),
            )

        client = diagnostic.GeminiClient("secret-key", opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_full_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                600,
                confirm=lambda _label: True,
                say=lambda _message: None,
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["response_status"], 429)
        self.assertEqual(report["error_category"], "quota_exhausted")
        self.assertNotIn("private quota details", json.dumps(report))
        self.assertNotIn("secret-key", json.dumps(report))

    def test_invalid_story_json_and_shape_are_reported_as_invalid_response(self):
        class InvalidResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"title": 4}'

        client = diagnostic.GeminiClient(
            "test-key",
            opener=lambda *_args, **_kwargs: InvalidResponse(),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda label: label.startswith("Small fictional"),
                say=lambda _message: None,
                story_only=True,
            )

        self.assertEqual(report["tests"][0]["status"], "failure")
        self.assertEqual(report["tests"][0]["error_category"], "invalid_response")
        self.assertEqual(client.request_count, 1)

    def test_audio_validation_and_telephone_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "original.wav"
            telephone = Path(directory) / "telephone.wav"
            pcm = struct.pack("<6h", 100, 200, 300, -300, -200, -100)

            diagnostic.write_wav(original, pcm, 24000)
            diagnostic.convert_to_telephone_wav(pcm, telephone)

            self.assertTrue(diagnostic.validate_wav(original, 24000))
            self.assertTrue(diagnostic.validate_wav(telephone, 8000))
            with wave.open(str(telephone), "rb") as audio_file:
                self.assertEqual(
                    (
                        audio_file.getframerate(),
                        audio_file.getnchannels(),
                        audio_file.getsampwidth(),
                    ),
                    (8000, 1, 2),
                )
                self.assertEqual(struct.unpack("<2h", audio_file.readframes(2)), (200, -200))
            self.assertFalse(diagnostic.validate_wav(original, 8000))

    def test_ffmpeg_conversion_uses_the_production_engine_filter_and_format(self):
        pcm = struct.pack("<6h", 100, 200, 300, -300, -200, -100)
        commands = []

        def fake_ffmpeg(command, **_kwargs):
            commands.append(command)
            diagnostic.write_wav(command[-1], b"\x00\x00" * 2, 8000)

        with tempfile.TemporaryDirectory() as directory:
            diagnostic_output = Path(directory) / "diagnostic.wav"
            engine_output = Path(directory) / "engine.wav"
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            with (
                patch("windows_gemini_diagnostic.diagnostic.shutil.which", return_value="ffmpeg"),
                patch("windows_gemini_diagnostic.diagnostic.subprocess.run", side_effect=fake_ffmpeg),
            ):
                diagnostic.convert_to_telephone_wav(pcm, diagnostic_output)
            with (
                patch.object(production_engine, "MEDIA_DIR", str(media_directory)),
                patch.object(production_engine.shutil, "which", return_value="ffmpeg"),
                patch.object(production_engine.subprocess, "run", side_effect=fake_ffmpeg),
            ):
                production_engine.build_final_call_wav([(pcm, False)], output_wav=str(engine_output))

        diagnostic_command, engine_command = commands
        self.assertEqual(
            diagnostic_command[diagnostic_command.index("-af") + 1],
            engine_command[engine_command.index("-af") + 1],
        )
        self.assertEqual(
            diagnostic_command[diagnostic_command.index("-af") + 1],
            diagnostic.TELEPHONE_AUDIO_FILTER,
        )
        for command in (diagnostic_command, engine_command):
            self.assertEqual(command[command.index("-ar") + 1], "8000")
            self.assertEqual(command[command.index("-ac") + 1], "1")
            self.assertEqual(command[command.index("-c:a") + 1], "pcm_s16le")

    def test_standard_library_fallback_matches_the_engine_downsampled_samples(self):
        pcm = struct.pack("<6h", 100, 200, 300, -300, -200, -100)

        with tempfile.TemporaryDirectory() as directory:
            diagnostic_output = Path(directory) / "diagnostic.wav"
            engine_output = Path(directory) / "engine.wav"
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            with patch("windows_gemini_diagnostic.diagnostic.shutil.which", return_value=None):
                diagnostic.convert_to_telephone_wav(pcm, diagnostic_output)
            with (
                patch.object(production_engine, "MEDIA_DIR", str(media_directory)),
                patch.object(production_engine.shutil, "which", return_value=None),
            ):
                production_engine.build_final_call_wav([(pcm, False)], output_wav=str(engine_output))

            with wave.open(str(diagnostic_output), "rb") as audio_file:
                diagnostic_samples = struct.unpack(
                    f"<{audio_file.getnframes()}h", audio_file.readframes(audio_file.getnframes())
                )
            with wave.open(str(engine_output), "rb") as audio_file:
                engine_samples = struct.unpack(
                    f"<{audio_file.getnframes()}h", audio_file.readframes(audio_file.getnframes())
                )

        self.assertEqual(engine_samples[3600:3602], diagnostic_samples)

    def test_quota_error_stops_before_any_tts_request(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            raise urllib.error.HTTPError(
                request.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"quota exceeded")
            )

        client = diagnostic.GeminiClient("test-key", opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client, directory, confirm=lambda _label: True, say=lambda _message: None
            )

        self.assertEqual(client.request_count, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(report["tests"][0]["error_category"], "quota_exhausted")
        self.assertEqual(report["tests"][0]["response_status"], 429)
        self.assertEqual(len(report["tests"]), 1)

    def test_story_only_makes_at_most_one_confirmed_story_request_and_no_tts(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            self.assertEqual(timeout, 120)
            return FakeResponse(story_response())

        client = diagnostic.GeminiClient("mock-key", opener=opener)
        confirmations = []
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                story_only=True,
            )

        self.assertEqual(client.request_count, 1)
        self.assertEqual(len(calls), 1)
        self.assertIn(diagnostic.STORY_MODEL, calls[0].full_url)
        self.assertEqual(len(confirmations), 1)
        self.assertIn("one request; no TTS or retries", confirmations[0])
        self.assertEqual([item["test"] for item in report["tests"]], ["story"])

    def test_story_only_confirmation_decline_makes_no_request(self):
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=lambda *_args, **_kwargs: self.fail("declined story test must not call API"),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda _label: False,
                say=lambda _message: None,
                story_only=True,
            )

        self.assertEqual(client.request_count, 0)
        self.assertEqual(report["requests_made"], 0)
        self.assertEqual([item["test"] for item in report["tests"]], ["story"])

    def test_full_mocked_sequence_uses_five_requests_and_engine_multispeaker_shape(self):
        calls = []

        def opener(request, timeout):
            payload = json.loads(request.data.decode("utf-8"))
            calls.append((request, payload))
            if f"/models/{diagnostic.STORY_MODEL}:" in request.full_url:
                return FakeResponse(story_response())
            return FakeResponse(tts_response())

        client = diagnostic.GeminiClient("mock-key", opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(diagnostic, "MIN_TTS_INTERVAL_SECONDS", 0):
                report = diagnostic.run_diagnostics(
                    client, directory, confirm=lambda _label: True, say=lambda _message: None
                )

            self.assertEqual(report["requests_made"], 5)
            self.assertEqual(len(calls), 5)
            self.assertEqual(
                [entry["status"] for entry in report["tests"]],
                ["success"] * 5,
            )
            for entry in report["tests"][1:]:
                self.assertTrue(entry["telephone_conversion_succeeded"])
                self.assertIn("24000 Hz", entry["audio_format"]["original"])
                self.assertIn("8000 Hz", entry["audio_format"]["telephone"])
                self.assertTrue((Path(directory) / entry["audio_file"]).is_file())
                self.assertTrue((Path(directory) / entry["telephone_audio_file"]).is_file())

            multi_payload = calls[-1][1]
            speech = multi_payload["generationConfig"]["speechConfig"]
            self.assertEqual(
                [speaker["speaker"] for speaker in speech["multiSpeakerVoiceConfig"]["speakerVoiceConfigs"]],
                ["Speaker1", "Speaker2"],
            )
            turns = multi_payload["contents"][0]["parts"]
            self.assertEqual([turn["speechMetadata"]["speaker"] for turn in turns], ["Speaker1", "Speaker2"])
            self.assertEqual([turn["text"] for turn in turns], [
                "Inspector, your connection is ready.",
                "Good. Put me through at once.",
            ])

    def test_all_generated_files_and_report_stay_in_requested_output_folder(self):
        client = diagnostic.GeminiClient(
            "test-key",
            opener=lambda *_args, **_kwargs: FakeResponse(story_response()),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client, directory, confirm=lambda _label: False, say=lambda _message: None
            )
            report_path = Path(directory) / "test_report.json"
            self.assertEqual(report["requests_made"], 0)
            self.assertTrue(report_path.is_file())
            self.assertTrue(all(Path(item).parent == Path(directory) for item in (
                str(path) for path in Path(directory).iterdir()
            )))

    def test_utility_does_not_import_or_reference_home_assistant_storage(self):
        source_path = Path(diagnostic.__file__)
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported_modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.add(node.module)

        self.assertFalse(any(name.startswith("mystery_phone") for name in imported_modules))
        for home_assistant_path in ("/config/", "/media/asterisk", "/data/"):
            self.assertNotIn(home_assistant_path, source)

    def test_main_reads_key_with_hidden_prompt_without_printing_or_saving_it(self):
        secret = "runtime-only-test-key"
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "diagnostic_output"
            captured = io.StringIO()
            with (
                patch.object(diagnostic, "OUTPUT_DIRECTORY", output_path, create=True),
                patch.object(diagnostic.getpass, "getpass", return_value=secret) as hidden_input,
                patch.object(diagnostic, "_confirm_from_console", return_value=False),
                patch("sys.stdout", captured),
                patch("sys.argv", ["diagnostic.py"]),
            ):
                diagnostic.main()

            self.assertIn("hidden", hidden_input.call_args.args[0])
            self.assertNotIn(secret, captured.getvalue())
            report_text = (output_path / "test_report.json").read_text(encoding="utf-8")
            self.assertNotIn(secret, report_text)

    def test_flash_lite_command_selects_only_the_new_story_test(self):
        with (
            patch.object(diagnostic.getpass, "getpass", return_value="hidden-key"),
            patch.object(
                diagnostic,
                "run_diagnostics",
                return_value={"tests": []},
            ) as run_diagnostics,
            patch("sys.stdout", io.StringIO()),
        ):
            diagnostic.main(["--flash-lite-story-only"])

        self.assertTrue(run_diagnostics.call_args.kwargs["story_only"])
        self.assertEqual(
            run_diagnostics.call_args.kwargs["story_model"],
            diagnostic.FLASH_LITE_STORY_MODEL,
        )
        self.assertEqual(run_diagnostics.call_args.kwargs["story_timeout"], 60)

    def test_full_mystery_commands_select_exact_high_thinking_models(self):
        for option, expected_model in (
            ("--mystery-35-flash-lite", diagnostic.FLASH_LITE_35_STORY_MODEL),
            ("--mystery-31-flash-lite", diagnostic.FLASH_LITE_STORY_MODEL),
        ):
            with self.subTest(option=option), tempfile.TemporaryDirectory() as directory:
                with (
                    patch.object(diagnostic, "OUTPUT_DIRECTORY", Path(directory)),
                    patch.object(diagnostic.getpass, "getpass", return_value="hidden-key"),
                    patch.object(
                        diagnostic,
                        "run_full_mystery_test",
                        return_value={"status": "success"},
                    ) as run_mystery,
                    patch("sys.stdout", io.StringIO()),
                ):
                    diagnostic.main([
                        option,
                        "--theme",
                        "Save Santa and the Mischief Cats",
                        "--difficulty",
                        "1",
                    ])

                self.assertEqual(run_mystery.call_args.args[2], expected_model)
                self.assertEqual(run_mystery.call_args.args[3], 600)
                self.assertEqual(
                    run_mystery.call_args.kwargs["theme"],
                    "Save Santa and the Mischief Cats",
                )
                self.assertEqual(run_mystery.call_args.kwargs["difficulty"], 1)


if __name__ == "__main__":
    unittest.main()
