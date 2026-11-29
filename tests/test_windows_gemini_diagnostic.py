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

from windows_gemini_diagnostic import diagnostic


class FakeResponse:
    def __init__(self, value):
        self.value = json.dumps(value).encode("utf-8")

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

        self.assertEqual(clock.sleeps, [diagnostic.MIN_TTS_INTERVAL_SECONDS])
        self.assertGreaterEqual(client._last_tts_request - first_request_time, 20)
        self.assertEqual(client.request_count, 2)

    def test_error_classification_is_sanitised(self):
        cases = (
            (429, b'{"message":"quota exceeded"}', "rate_limit"),
            (402, b'{"message":"billing account required"}', "billing"),
            (401, b'{"message":"invalid key"}', "authentication"),
            (404, b'{"message":"model not found"}', "model_availability"),
            (503, b'{"message":"temporary"}', "service"),
            (400, b'{"message":"bad input"}', "request_rejected"),
            (None, b"", "other"),
        )
        for status, body, expected in cases:
            with self.subTest(status=status):
                self.assertEqual(diagnostic.classify_error(status, body), expected)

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
        self.assertEqual(report["tests"][0]["error_category"], "rate_limit")
        self.assertEqual(len(report["tests"]), 1)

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
            ):
                diagnostic.main()

            self.assertIn("hidden", hidden_input.call_args.args[0])
            self.assertNotIn(secret, captured.getvalue())
            report_text = (output_path / "test_report.json").read_text(encoding="utf-8")
            self.assertNotIn(secret, report_text)


if __name__ == "__main__":
    unittest.main()
