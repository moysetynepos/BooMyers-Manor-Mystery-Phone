import io
import json
import math
import struct
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from unittest.mock import patch

from mystery_phone.audio_collections import (
    OPERATOR_SPEECH_MESSAGES,
    SHARED_PROCEDURAL_ASSETS,
    collection_manifest,
    operator_phrase_manifest,
)
from mystery_phone.audio_library import AudioLibrary, reusable_speech_text_sha256
from mystery_phone.audio_management import (
    _technical_failure_audio,
    create_server,
)
from mystery_phone.audio_preparation import (
    AudioPreparationError,
    AudioPreparationManager,
    SourceAcquisitionError,
    WikimediaCommonsSource,
    _license_kind,
    prepare_operator_phrase,
)


def make_wav(rate=24000, seconds=0.25, amplitude=6000, frequency=440):
    samples = [
        int(amplitude * math.sin(2 * math.pi * frequency * index / rate))
        for index in range(round(rate * seconds))
    ]
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(rate)
        wav_file.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return output.getvalue()


class FakeResponse(io.BytesIO):
    def __init__(self, content, url, status=200):
        super().__init__(content)
        self.url = url
        self.status = status

    def geturl(self):
        return self.url

    def getcode(self):
        return self.status


class FakeOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return FakeResponse(response, request.full_url)


class EngineStub:
    OPERATOR_VOICE = "Kore"
    OPERATOR_STYLE = "An even, courteous 1940s British GPO switchboard operator."
    UNAVAILABLE_AUDIO = "bundled-emergency-recording.wav"

    def __init__(self, api_key="test-key"):
        self.api_key = api_key
        self.synthesis_calls = 0
        self.fail_text_once = None
        self._failed_text = None

    @staticmethod
    def clean_spoken(text):
        return text

    def get_api_key(self):
        return self.api_key

    def gemini_tts_pcm24k(self, text, voice, style, api_key, max_attempts=4):
        self.synthesis_calls += 1
        if text == self.fail_text_once and self._failed_text != text:
            self._failed_text = text
            raise RuntimeError("Synthetic provider failure.")
        samples = [
            int(5000 * math.sin(2 * math.pi * 440 * index / 24000))
            for index in range(6000)
        ]
        return struct.pack(f"<{len(samples)}h", *samples)


class AudioPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.library = AudioLibrary(
            Path(self.temporary_directory.name) / "library",
            seed=False,
            low_space_min_bytes=0,
        )
        self.engine = EngineStub()

    def tearDown(self):
        self.temporary_directory.cleanup()

    @staticmethod
    def _wait_for_job(manager, job_id, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = manager.get_job(job_id)
            if job["status"] not in {"queued", "running"}:
                return job
            time.sleep(0.02)
        raise AssertionError("Audio preparation job did not finish in time.")

    @staticmethod
    def _single_knock_collection():
        return {
            "id": "test_procedural",
            "name": "Test Procedural",
            "description": "A test collection.",
            "manifest_version": 1,
            "assets": SHARED_PROCEDURAL_ASSETS[:1],
            "existing_asset_ids": (),
            "theme_ids": (),
        }

    @staticmethod
    def _api_response(license_name="CC BY 4.0", file_url=None):
        file_url = file_url or (
            "https://upload.wikimedia.org/wikipedia/commons/1/1c/rain.wav"
        )
        return json.dumps(
            {
                "query": {
                    "pages": [
                        {
                            "pageid": 123,
                            "title": "File:rain.wav",
                            "imageinfo": [
                                {
                                    "url": file_url,
                                    "mime": "audio/wav",
                                    "extmetadata": {
                                        "LicenseShortName": {"value": license_name},
                                        "LicenseUrl": {
                                            "value": "https://creativecommons.org/licenses/by/4.0/"
                                        },
                                        "Artist": {
                                            "value": "<a href='https://example.test'>A. Listener</a>"
                                        },
                                    },
                                }
                            ],
                        }
                    ]
                }
            }
        ).encode("utf-8")

    def test_operator_manifest_is_complete_stable_and_life_counts_are_exact(self):
        phrases = operator_phrase_manifest()
        self.assertEqual(len(phrases), 52)
        self.assertEqual(len({phrase["id"] for phrase in phrases}), len(phrases))
        self.assertEqual(len({phrase["text"] for phrase in phrases}), len(phrases))
        words = {4: "four", 3: "three", 2: "two"}
        for life_count, word in words.items():
            texts = OPERATOR_SPEECH_MESSAGES[f"incorrect_answer_{life_count}"]
            self.assertTrue(texts)
            self.assertTrue(
                all(word in text.casefold() for text in texts),
                f"Incorrect life count in {life_count}-life phrase",
            )
        self.assertTrue(
            all(
                "one life" in text.casefold() or "last life" in text.casefold()
                for text in OPERATOR_SPEECH_MESSAGES["final_life_warning"]
            )
        )

    def test_emergency_recording_remains_until_an_approved_kore_phrase_is_ready(self):
        def add_phrase(asset_id, phrase):
            return self.library.add_recording(
                asset_id,
                make_wav(),
                f"{asset_id}.wav",
                {
                    "display_name": "Technical fallback phrase",
                    "category": "reusable_speech",
                    "themes": [],
                    "characters": [],
                    "description": "A spoken technical fallback.",
                    "intended_use": "A short operator response to a failed call.",
                    "speech_key": "technical_failure",
                    "speech_text": phrase,
                    "speech_text_sha256": reusable_speech_text_sha256(phrase),
                    "speech_voice": "Kore",
                },
            )

        add_phrase(
            "operator.unapproved-technical",
            "This is not one of the approved emergency phrases.",
        )
        self.assertEqual(
            _technical_failure_audio(self.library, self.engine),
            ("bundled-emergency-recording.wav", False),
        )

        approved_phrase = OPERATOR_SPEECH_MESSAGES["technical_failure"][0]
        approved = add_phrase("operator.approved-technical", approved_phrase)
        content, used_local_phrase = _technical_failure_audio(
            self.library, self.engine
        )
        self.assertTrue(used_local_phrase)
        self.assertEqual(
            content,
            self.library.read_audio(approved["id"], kind="telephone"),
        )

    def test_resident_evil_manifest_separates_footstep_and_alarm_uses(self):
        assets = {
            asset["id"]: asset
            for asset in collection_manifest()["theme.resident_evil"]["assets"]
        }
        expected_ids = {
            "resident_evil.human.footsteps",
            "resident_evil.military.boots",
            "resident_evil.zombie.shuffle",
            "resident_evil.mrx.footsteps",
            "resident_evil.nemesis.footsteps",
            "resident_evil.lab.alarm",
        }
        self.assertTrue(expected_ids.issubset(assets))
        self.assertEqual(
            assets["resident_evil.mrx.footsteps"]["characters"], ["mr_x_game"]
        )
        self.assertEqual(
            assets["resident_evil.mrx.footsteps"]["interpretations"],
            ["resident_evil_2"],
        )
        self.assertEqual(
            assets["resident_evil.nemesis.footsteps"]["interpretations"],
            ["resident_evil_3"],
        )
        self.assertIn(
            "ordinary human movement",
            assets["resident_evil.zombie.shuffle"]["intended_use"],
        )

    def test_preview_reports_existing_missing_and_unresolved_rights_without_network(self):
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        plan = manager.collection_plan("christmas_essentials")
        self.assertGreater(plan["counts"]["procedural_ready"], 0)
        self.assertGreater(plan["counts"]["awaiting_source_verification"], 0)
        self.assertGreater(plan["counts"]["rights_review_required"], 0)
        music = next(
            asset for asset in plan["assets"]
            if asset["id"] == "save_santa.music.original"
        )
        self.assertEqual(music["state"], "rights_review_required")
        self.assertFalse(music["source_query"])
        self.assertEqual(self.library.list_assets(), [])

    def test_procedural_single_event_preparation_is_resumable_and_never_overwrites(self):
        collection = self._single_knock_collection()
        spec = collection["assets"][0]
        source = FakeOpener([])
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={"test_procedural": collection},
        ):
            manager = AudioPreparationManager(
                self.library, self.engine, source=source, request_interval=0
            )
            job = manager.start_collection("test_procedural")
            completed = self._wait_for_job(manager, job["id"])
            self.assertEqual(completed["status"], "completed")
            asset = self.library.get_asset(spec["id"])
            self.assertEqual(
                asset["puzzle_safety"], "procedural_single_event"
            )
            self.assertEqual(asset["technical_metadata"]["sample_rate_hz"], 24000)
            self.assertEqual(source.requests, [])

            edited = self.library.update_metadata(
                spec["id"], {"description": "Owner-approved wording."}
            )
            second_job = manager.start_collection("test_procedural")
            self.assertEqual(second_job["status"], "completed")
            unchanged = self.library.get_asset(spec["id"])
            self.assertEqual(unchanged["description"], "Owner-approved wording.")
            self.assertEqual(
                unchanged["metadata_revision"], edited["metadata_revision"]
            )

            reopened = AudioPreparationManager(
                self.library, self.engine, source=source, request_interval=0
            )
            self.assertEqual(len(reopened.list_jobs()), 2)

    def test_interrupted_collection_item_is_paused_and_resumes_after_restart(self):
        collection = self._single_knock_collection()
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            manager._launch = lambda job_id: None
            job = manager.start_collection(collection["id"])
        with manager._lock:
            interrupted = manager._jobs[job["id"]]
            interrupted["status"] = "running"
            interrupted["items"][0]["status"] = "running"
            manager._save_jobs()

        restarted = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        recovered = restarted.get_job(job["id"])
        self.assertEqual(recovered["status"], "paused")
        self.assertEqual(recovered["items"][0]["status"], "pending")
        self.assertIn("interrupted by a restart", recovered["items"][0]["error"])
        resumed = restarted.resume_job(job["id"])
        completed = self._wait_for_job(restarted, resumed["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["items"][0]["attempt_count"], 1)

    def test_corrupt_saved_job_items_fail_explicitly(self):
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        manager.jobs_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "jobs": [{"id": "a" * 32, "items": [None]}],
                }
            ),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(
            AudioPreparationError, "job items are invalid"
        ):
            AudioPreparationManager(
                self.library,
                self.engine,
                source=FakeOpener([]),
                request_interval=0,
            )

    def test_commons_adapter_accepts_individually_licensed_audio_and_records_attribution(self):
        opener = FakeOpener([self._api_response(), make_wav()])
        source = WikimediaCommonsSource(opener=opener, request_interval=0)
        result = source.acquire(
            {
                "category": "ambience",
                "source_query": "winter wind field recording",
                "suggested_duration_limits": {
                    "minimum_seconds": 0.05,
                    "maximum_seconds": 20,
                },
            },
            self.library,
        )
        self.assertIn("Wikimedia Commons", result["source"])
        self.assertIn("A. Listener", result["attribution"])
        self.assertIn("CC BY 4.0", result["licence"])
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(
            urllib.parse.urlparse(opener.requests[0].full_url).hostname,
            "commons.wikimedia.org",
        )
        self.assertEqual(
            urllib.parse.urlparse(opener.requests[1].full_url).hostname,
            "upload.wikimedia.org",
        )

    def test_commons_rejects_restrictive_licences_and_untrusted_redirects(self):
        self.assertIsNone(_license_kind("CC BY-SA 4.0"))
        self.assertIsNone(_license_kind("CC BY-NC 4.0"))
        self.assertIsNone(_license_kind("CC BY-ND 4.0"))
        self.assertIsNotNone(_license_kind("CC BY 4.0"))
        self.assertIsNotNone(_license_kind("Public domain"))

        rejected_license = WikimediaCommonsSource(
            opener=FakeOpener([self._api_response("CC BY-SA 4.0")]),
            request_interval=0,
        )
        with self.assertRaises(SourceAcquisitionError):
            rejected_license.acquire(
                {
                    "category": "ambience",
                    "source_query": "winter wind",
                    "suggested_duration_limits": {
                        "minimum_seconds": 0,
                        "maximum_seconds": 30,
                    },
                },
                self.library,
            )
        self.assertEqual(len(rejected_license.opener.requests), 1)

        redirect = urllib.error.HTTPError(
            "https://upload.wikimedia.org/wikipedia/commons/1/1c/rain.wav",
            302,
            "Found",
            {"Location": "https://outside.example/audio.wav"},
            None,
        )
        untrusted_redirect = WikimediaCommonsSource(
            opener=FakeOpener([self._api_response(), redirect]),
            request_interval=0,
        )
        with self.assertRaises(SourceAcquisitionError):
            untrusted_redirect.acquire(
                {
                    "category": "ambience",
                    "source_query": "winter wind",
                    "suggested_duration_limits": {
                        "minimum_seconds": 0,
                        "maximum_seconds": 30,
                    },
                },
                self.library,
            )
        self.assertEqual(len(untrusted_redirect.opener.requests), 2)
        self.assertFalse(
            any("outside.example" in request.full_url for request in untrusted_redirect.opener.requests)
        )

    def test_music_adapter_refuses_recording_only_rights_and_speech_preview_is_unpaid(self):
        opener = FakeOpener([])
        source = WikimediaCommonsSource(opener=opener, request_interval=0)
        with self.assertRaises(SourceAcquisitionError):
            source.acquire(
                {"category": "music", "source_query": "public domain music"},
                self.library,
            )
        self.assertEqual(opener.requests, [])

        manager = AudioPreparationManager(
            self.library, self.engine, source=source, request_interval=0
        )
        plan = manager.speech_batch_plan()
        self.assertEqual(plan["total_phrases"], len(operator_phrase_manifest()))
        self.assertGreaterEqual(plan["total_phrases"], 40)
        self.assertLessEqual(plan["total_phrases"], 60)
        self.assertEqual(plan["missing"], plan["total_phrases"])
        self.assertEqual(plan["expected_provider_requests"], plan["missing"])
        self.assertEqual(
            plan["maximum_provider_requests"],
            plan["missing"] * plan["maximum_attempts_per_phrase"],
        )
        self.assertIsNone(plan["cost_estimate"])
        self.assertEqual(self.engine.synthesis_calls, 0)
        with self.assertRaises(AudioPreparationError):
            manager.start_speech_batch(
                plan["maximum_attempts_per_phrase"],
                confirm_paid_synthesis=False,
            )
        self.assertEqual(self.engine.synthesis_calls, 0)

    def test_exact_operator_recording_is_cached_without_a_second_synthesis(self):
        phrase = operator_phrase_manifest()[0]
        first = prepare_operator_phrase(self.library, self.engine, phrase)
        second = prepare_operator_phrase(self.library, self.engine, phrase)
        self.assertEqual(first["id"], phrase["id"])
        self.assertEqual(second["id"], phrase["id"])
        self.assertEqual(self.engine.synthesis_calls, 1)
        self.assertEqual(second["speech_text"], phrase["text"])
        plan = AudioPreparationManager(
            self.library, self.engine, source=FakeOpener([]), request_interval=0
        ).speech_batch_plan()
        self.assertEqual(plan["existing_valid"], 1)
        self.assertEqual(plan["missing"], plan["total_phrases"] - 1)

    def test_speech_batch_preview_flags_missing_recording_for_review(self):
        phrase = operator_phrase_manifest()[0]
        asset = prepare_operator_phrase(self.library, self.engine, phrase)
        self.library._safe_path(asset["telephone_file_reference"]).unlink()

        plan = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        ).speech_batch_plan()

        first_phrase = plan["items"][0]
        self.assertEqual(first_phrase["state"], "existing_needs_review")
        self.assertEqual(first_phrase["existing_asset_id"], asset["id"])
        self.assertEqual(plan["existing_needs_review"], 1)
        self.assertEqual(plan["existing_valid"], 0)
        self.assertEqual(plan["missing"], plan["total_phrases"] - 1)

    def test_speech_batch_resumes_with_a_new_cap_and_retries_only_the_failed_phrase(self):
        phrase = operator_phrase_manifest()[0]
        self.engine.fail_text_once = phrase["text"]
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        job = manager.start_speech_batch(
            4, confirm_paid_synthesis=True
        )
        paused = self._wait_for_job(manager, job["id"])
        self.assertEqual(paused["status"], "awaiting_approval")
        self.assertEqual(paused["items"][0]["status"], "failed")
        self.assertEqual(paused["reserved_request_upper_bound"], 4)
        self.assertEqual(self.engine.synthesis_calls, 1)

        retried = manager.retry_job_item(
            job["id"],
            phrase["id"],
            additional_max_requests=4,
            confirm_paid_synthesis=True,
        )
        resumed = self._wait_for_job(manager, retried["id"])
        self.assertEqual(resumed["status"], "awaiting_approval")
        self.assertEqual(resumed["items"][0]["status"], "completed")
        self.assertEqual(resumed["reserved_request_upper_bound"], 8)
        self.assertEqual(self.engine.synthesis_calls, 2)

    def test_speech_batch_resume_requires_explicit_additional_budget(self):
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        job = manager.start_speech_batch(
            4, confirm_paid_synthesis=True
        )
        paused = self._wait_for_job(manager, job["id"])
        self.assertEqual(paused["status"], "awaiting_approval")
        self.assertEqual(self.engine.synthesis_calls, 1)
        with self.assertRaises(AudioPreparationError):
            manager.resume_job(
                job["id"],
                additional_max_requests=4,
                confirm_paid_synthesis=False,
            )
        resumed = manager.resume_job(
            job["id"],
            additional_max_requests=4,
            confirm_paid_synthesis=True,
        )
        final = self._wait_for_job(manager, resumed["id"])
        self.assertEqual(final["status"], "awaiting_approval")
        self.assertEqual(final["reserved_request_upper_bound"], 8)
        self.assertEqual(self.engine.synthesis_calls, 2)

    def test_authenticated_management_api_exposes_previews_and_requires_paid_approval(self):
        server = create_server(
            ("127.0.0.1", 0),
            self.library,
            self.engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}"
        headers = {
            "X-Ingress-Path": "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        }
        try:
            for path in (
                "/api/preparations/collections",
                "/api/speech/batch-plan",
            ):
                request = urllib.request.Request(
                    base_url + path, headers=headers
                )
                with urllib.request.urlopen(request, timeout=3) as response:
                    self.assertEqual(response.status, 200)
                    json.loads(response.read())

            request = urllib.request.Request(
                base_url + "/api/speech/batches",
                data=json.dumps(
                    {
                        "max_approved_requests": 4,
                        "confirm_paid_synthesis": False,
                    }
                ).encode("utf-8"),
                headers={
                    **headers,
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=3)
            self.assertEqual(error.exception.code, 400)
            self.assertEqual(self.engine.synthesis_calls, 0)
        finally:
            server.shutdown()
            thread.join()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
