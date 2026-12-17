import base64
import copy
import csv
import hashlib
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

from mystery_phone import creative_resources
from mystery_phone.audio_collections import (
    CHRISTMAS_PROCEDURAL_ASSETS,
    LYRIA_3_CLIP_MODEL,
    LYRIA_3_PRO_MODEL,
    LYRIA_MODEL_PRICES_USD,
    OPERATOR_SPEECH_MESSAGES,
    SHARED_PROCEDURAL_ASSETS,
    collection_manifest,
    operator_phrase_manifest,
    select_lyria_model,
)
from mystery_phone.audio_library import (
    AudioLibraryError,
    AudioLibrary,
    OFFLINE_FOLEY_VARIANTS,
    export_audio_library_bundle,
    import_audio_library_bundle,
    reusable_speech_text_sha256,
)
from mystery_phone.audio_management import (
    _attribution_csv,
    _technical_failure_audio,
    create_server,
)
from mystery_phone.audio_preparation import (
    AudioPreparationError,
    AudioPreparationManager,
    GoogleLyriaMusicSource,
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


class JobJournalOpener(FakeOpener):
    def __init__(self, responses):
        super().__init__(responses)
        self.jobs_path = None
        self.journal_observations = []

    def open(self, request, timeout):
        if self.jobs_path and self.jobs_path.is_file():
            saved = json.loads(self.jobs_path.read_text(encoding="utf-8"))
            job = next(
                item for item in saved["jobs"]
                if item.get("kind") == "collection"
            )
            item = next(
                item for item in job["items"]
                if item.get("spec", {}).get("source_kind") == "google_lyria"
            )
            self.journal_observations.append(
                (
                    job["actual_attempted_paid_requests"],
                    item["paid_request_state"],
                    item["paid_request_attempt_count"],
                )
            )
        return super().open(request, timeout)


class EngineStub:
    OPERATOR_VOICE = "Kore"
    OPERATOR_STYLE = "An even, courteous 1940s British GPO switchboard operator."
    UNAVAILABLE_AUDIO = "bundled-emergency-recording.wav"

    def __init__(self, api_key="test-key"):
        self.api_key = api_key
        self.synthesis_calls = 0
        self.provider_requests = 0
        self.max_attempts_used = []
        self.fail_text_once = None
        self._failed_text = None
        self.fail_after_request_once = None
        self._failed_after_request_text = None

    @staticmethod
    def clean_spoken(text):
        return text

    def get_api_key(self):
        return self.api_key

    def gemini_tts_pcm24k(
        self,
        text,
        voice,
        style,
        api_key,
        max_attempts=4,
        before_provider_request=None,
    ):
        self.synthesis_calls += 1
        self.max_attempts_used.append(max_attempts)
        if text == self.fail_text_once and self._failed_text != text:
            self._failed_text = text
            raise RuntimeError("Synthetic provider failure.")
        if before_provider_request is not None:
            before_provider_request()
        self.provider_requests += 1
        if (
            text == self.fail_after_request_once
            and self._failed_after_request_text != text
        ):
            self._failed_after_request_text = text
            raise RuntimeError("Synthetic response was lost after the request.")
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
        job = manager.get_job(job_id)
        if job["status"] not in {"queued", "running"}:
            return job
        active_item = next(
            (
                item
                for item in job.get("items", [])
                if item.get("status") == "running"
            ),
            None,
        )
        active_asset_id = active_item.get("asset_id") if active_item else None
        active_stage = active_item.get("processing_stage") if active_item else None
        raise AssertionError(
            "Audio preparation job did not finish within "
            f"{timeout}s: job_status={job.get('status')!r}, "
            f"message={job.get('message')!r}, "
            f"active_asset_id={active_asset_id!r}, "
            f"active_stage={active_stage!r}."
        )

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
    def _single_lyria_collection():
        spec = next(
            asset
            for asset in collection_manifest()["christmas_essentials"]["assets"]
            if asset.get("source_kind") == "google_lyria"
        )
        return {
            "id": "test_lyria",
            "name": "Test Lyria",
            "description": "A test music collection.",
            "manifest_version": 1,
            "assets": (spec,),
            "existing_asset_ids": (),
            "theme_ids": (),
        }

    @staticmethod
    def _api_response(
        license_name="CC BY 4.0",
        file_url=None,
        title="File:Winter wind in forest.wav",
        description="A winter breeze moving through a pine forest.",
        categories=("Winter weather", "Forest ambience"),
    ):
        file_url = file_url or (
            "https://upload.wikimedia.org/wikipedia/commons/1/1c/rain.wav"
        )
        return json.dumps(
            {
                "query": {
                    "pages": [
                        {
                            "pageid": 123,
                            "title": title,
                            "categories": [
                                {"title": f"Category:{category}"}
                                for category in categories
                            ],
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
                                        "ImageDescription": {
                                            "value": description
                                        },
                                    },
                                }
                            ],
                        }
                    ]
                }
            }
        ).encode("utf-8")

    @staticmethod
    def _wind_asset():
        return {
            "id": "test.winter.wind",
            "display_name": "Winter wind through a forest",
            "category": "ambience",
            "source_kind": "wikimedia_commons",
            "source_query": "winter wind field recording",
            "description": "A brief curated winter wind texture.",
            "intended_use": "A quiet exterior transition.",
            "source_relevance": {
                "required_concepts": [
                    ["wind", "breeze"],
                    ["winter", "snow"],
                ],
                "preferred_concepts": [["forest", "pine"]],
                "incompatible_concepts": ["rain", "song"],
                "minimum_score": 0.65,
            },
            "suggested_duration_limits": {
                "minimum_seconds": 0.05,
                "maximum_seconds": 20,
            },
        }

    @classmethod
    def _commons_page(
        cls,
        page_id,
        title,
        description,
        file_url,
        categories=(),
        license_name="CC BY 4.0",
    ):
        page = json.loads(
            cls._api_response(
                license_name=license_name,
                file_url=file_url,
                title=title,
                description=description,
                categories=categories,
            ).decode("utf-8")
        )["query"]["pages"][0]
        page["pageid"] = page_id
        return page

    @staticmethod
    def _search_results(pages):
        return json.dumps({"query": {"pages": pages}}).encode("utf-8")

    @staticmethod
    def _lyria_response():
        return json.dumps(
            {
                "steps": [{
                    "type": "model_output",
                    "content": [{
                        "type": "audio",
                        "data": base64.b64encode(
                            make_wav(seconds=2.0)
                        ).decode("ascii"),
                    }],
                }],
                "usageMetadata": {
                    "promptTokenCount": 17,
                    "candidatesTokenCount": 50,
                    "totalTokenCount": 67,
                    "promptTokensDetails": [
                        {"modality": "TEXT", "tokenCount": 17}
                    ],
                    "candidatesTokensDetails": [
                        {"modality": "AUDIO", "tokenCount": 50}
                    ],
                },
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
        self.assertTrue(all(phrase["voice"] == "Kore" for phrase in phrases))
        self.assertTrue(
            all(
                not any(
                    claim in text.casefold()
                    for claim in (
                        "automatically reconnect",
                        "i'll call you back",
                        "the line will reconnect",
                    )
                )
                for text in OPERATOR_SPEECH_MESSAGES["connection_failure"]
            )
        )
        self.assertTrue(
            all(
                not any(
                    claim in text.casefold()
                    for claim in (
                        "progress has been saved",
                        "recorded your progress",
                        "safely noted",
                        "ready when you call again",
                    )
                )
                for text in OPERATOR_SPEECH_MESSAGES["progress_saved"]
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

    def test_audio_creation_collections_exclude_retired_themes(self):
        retired_theme_ids = creative_resources.RETIRED_THEME_IDS
        collections = collection_manifest()

        for theme_id in retired_theme_ids:
            self.assertNotIn(f"theme.{theme_id}", collections)
        for collection in collections.values():
            with self.subTest(collection=collection["id"]):
                self.assertFalse(
                    retired_theme_ids & set(collection.get("theme_ids", ()))
                )
                self.assertFalse(
                    any(
                        retired_theme_ids & set(asset.get("themes", ()))
                        for asset in collection.get("assets", ())
                    )
                )

    def test_preview_reports_existing_missing_and_unresolved_rights_without_network(self):
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        with patch(
            "mystery_phone.audio_preparation.time.strftime",
            return_value="2026-12-05",
        ):
            plan = manager.collection_plan("christmas_essentials")
        self.assertGreater(plan["counts"]["procedural_ready"], 0)
        self.assertGreater(plan["counts"]["awaiting_source_verification"], 0)
        self.assertGreater(plan["counts"]["rights_review_required"], 0)
        self.assertEqual(plan["counts"]["procedural_ready"], 8)
        self.assertEqual(plan["counts"]["automatically_obtainable_candidates"], 18)
        self.assertEqual(plan["counts"]["optional_paid_music_clips"], 8)
        self.assertEqual(plan["counts"]["rights_review_required"], 2)
        self.assertEqual(plan["counts"]["external_recordings_obtained"], 0)
        self.assertEqual(plan["counts"]["estimated_optional_music_cost_usd"], 0.36)
        self.assertEqual(plan["music_price_per_clip_usd"], 0.04)
        music = next(
            asset for asset in plan["assets"]
            if asset["id"] == "save_santa.music.original"
        )
        self.assertEqual(music["state"], "rights_review_required")
        self.assertFalse(music["source_query"])
        self.assertEqual(self.library.list_assets(), [])

    def test_lyria_models_follow_duration_policy_and_have_separate_estimates(self):
        self.assertEqual(select_lyria_model(19.99), LYRIA_3_CLIP_MODEL)
        self.assertEqual(select_lyria_model(20), LYRIA_3_PRO_MODEL)
        self.assertEqual(
            select_lyria_model(30, model_override=LYRIA_3_CLIP_MODEL),
            LYRIA_3_CLIP_MODEL,
        )
        self.assertEqual(
            select_lyria_model(8, model_override=LYRIA_3_PRO_MODEL),
            LYRIA_3_PRO_MODEL,
        )
        with self.assertRaises(ValueError):
            select_lyria_model(True)
        with self.assertRaises(ValueError):
            select_lyria_model(10, model_override="lyria-3.5")

        music = [
            item
            for item in collection_manifest()["christmas_essentials"]["assets"]
            if item.get("source_kind") == "google_lyria"
        ]
        long_form = next(
            item for item in music if item["model"] == LYRIA_3_PRO_MODEL
        )
        self.assertEqual(long_form["id"], "save_santa.music.lyria.north_pole_wonder")
        self.assertEqual(long_form["intended_duration_seconds"], 30)
        self.assertEqual(LYRIA_MODEL_PRICES_USD[LYRIA_3_CLIP_MODEL], 0.04)
        self.assertEqual(LYRIA_MODEL_PRICES_USD[LYRIA_3_PRO_MODEL], 0.08)

        manager = AudioPreparationManager(
            self.library, self.engine, source=FakeOpener([]), request_interval=0
        )
        with patch(
            "mystery_phone.audio_preparation.time.strftime",
            return_value="2026-12-05",
        ):
            plan = manager.collection_plan("christmas_essentials")
        self.assertEqual(
            plan["counts"]["optional_paid_music_by_model"],
            {LYRIA_3_CLIP_MODEL: 7, LYRIA_3_PRO_MODEL: 1},
        )
        self.assertEqual(
            plan["counts"]["estimated_optional_music_cost_by_model_usd"],
            {LYRIA_3_CLIP_MODEL: 0.28, LYRIA_3_PRO_MODEL: 0.08},
        )

    def test_expired_lyria_price_is_not_presented_as_a_current_estimate(self):
        manager = AudioPreparationManager(
            self.library, self.engine, source=FakeOpener([]), request_interval=0
        )
        with patch(
            "mystery_phone.audio_preparation.time.strftime",
            return_value="2026-12-06",
        ):
            plan = manager.collection_plan("christmas_essentials")
        self.assertIsNone(plan["counts"]["estimated_optional_music_cost_usd"])
        self.assertIsNone(plan["music_price_per_clip_usd"])
        self.assertIn("expired", plan["music_cost_note"].lower())

    def test_lyria_pro_request_uses_selected_model_and_interaction_audio_response(self):
        response_audio = b"synthetic Pro audio"
        opener = FakeOpener([
            json.dumps({
                "output_audio": {
                    "data": base64.b64encode(response_audio).decode("ascii"),
                    "mime_type": "audio/mpeg",
                },
                "usageMetadata": {"totalTokenCount": 17},
            }).encode("utf-8")
        ])
        source = GoogleLyriaMusicSource(opener=opener, timeout=1)
        spec = {
            "id": "test.music.pro",
            "source_kind": "google_lyria",
            "model": LYRIA_3_PRO_MODEL,
            "prompt": "An original extended instrumental passage.",
            "display_name": "Test Pro music",
        }
        response_events = []
        result = source.generate(
            spec,
            self.engine,
            before_request=lambda: response_events.append("requested"),
            after_response=lambda usage, audio: response_events.append(
                (usage, audio)
            ),
        )
        self.assertEqual(json.loads(opener.requests[0].data)["model"], LYRIA_3_PRO_MODEL)
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(response_events[0], "requested")
        self.assertEqual(response_events[1][0]["totalTokenCount"], 17)
        self.assertEqual(response_events[1][1], response_audio)
        self.assertEqual(result["content"], response_audio)
        self.assertIn("lyria-3-pro-preview", result["source_url"])
        self.assertIn("Lyria 3 Pro Preview", result["source"])

    def test_paid_model_override_needs_approval_and_is_not_silently_substituted(self):
        collection = self._single_lyria_collection()
        spec = collection["assets"][0]
        opener = FakeOpener([])
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=GoogleLyriaMusicSource(opener=opener, timeout=1),
            request_interval=0,
        )
        manager._launch = lambda _job_id: None
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            with self.assertRaises(AudioPreparationError):
                manager.start_collection(
                    collection["id"],
                    max_approved_music_requests=1,
                    confirm_paid_music=False,
                    model_overrides={spec["id"]: LYRIA_3_PRO_MODEL},
                )
            job = manager.start_collection(
                collection["id"],
                max_approved_music_requests=1,
                confirm_paid_music=True,
                model_overrides={spec["id"]: LYRIA_3_PRO_MODEL},
                selected_asset_ids=[spec["id"]],
            )
        item = job["items"][0]
        self.assertEqual(item["model"], LYRIA_3_PRO_MODEL)
        self.assertEqual(item["estimated_cost_usd_per_request"], 0.08)
        self.assertEqual(item["status"], "pending")
        self.assertEqual(opener.requests, [])

    def test_local_music_derivative_preserves_master_and_records_edit_provenance(self):
        source = self.library.add_recording(
            "test.music.master",
            make_wav(seconds=1.0),
            "master.wav",
            {
                "display_name": "Test music master",
                "category": "music",
                "description": "Original master.",
                "intended_use": "Optional short story music.",
                "source": "Google Gemini API — Lyria 3 Pro Preview",
                "source_url": "https://ai.google.dev/gemini-api/docs/models/lyria-3-pro-preview",
                "source_creator": "Generated using Google Lyria 3 Pro Preview",
                "attribution": "Generated music.",
                "licence": "Review provider terms.",
                "owner_supplied": False,
                "suggested_duration_limits": {
                    "minimum_seconds": 0.1,
                    "maximum_seconds": 120,
                },
            },
        )
        self.library.ffmpeg_path = "ffmpeg"
        manager = AudioPreparationManager(
            self.library, self.engine, source=FakeOpener([]), request_interval=0
        )
        added = {}

        def fake_ffmpeg(command, **_kwargs):
            Path(command[-1]).write_bytes(b"synthetic mp3 derivative")
            return type("Result", (), {"returncode": 0})()

        def capture_add(asset_id, content, filename, metadata):
            added.update(metadata)
            self.assertEqual(asset_id, "test.music.master.edit.opening")
            self.assertEqual(filename, "test.music.master.edit.opening.mp3")
            self.assertEqual(content, b"synthetic mp3 derivative")
            return {"id": asset_id, "revision": 1}

        with (
            patch("mystery_phone.audio_preparation.subprocess.run", side_effect=fake_ffmpeg) as ffmpeg,
            patch.object(
                self.library,
                "validate_audio_candidate",
                return_value={
                    "duration_seconds": 0.5,
                    "quality": {"status": "valid"},
                },
            ) as validate,
            patch.object(self.library, "add_recording", side_effect=capture_add),
        ):
            result = manager.create_music_derivative(
                source["id"],
                "test.music.master.edit.opening",
                "Test opening",
                start_seconds=0.1,
                duration_seconds=0.5,
                fade_in_seconds=0.05,
                fade_out_seconds=0.1,
                gain_db=-6,
                expected_source_revision=1,
            )
        self.assertEqual(result["id"], "test.music.master.edit.opening")
        ffmpeg_command = ffmpeg.call_args.args[0]
        filter_chain = ffmpeg_command[ffmpeg_command.index("-af") + 1]
        self.assertIn("alimiter=limit=0.95", filter_chain)
        self.assertIn("afade=t=in", filter_chain)
        self.assertIn("afade=t=out", filter_chain)
        self.assertIn("volume=-6.00dB", filter_chain)
        validate.assert_called_once()
        self.assertIn(source["content_sha256"], added["source_description"])
        self.assertIn("revision 1", added["source_description"])
        self.assertEqual(self.library.get_asset(source["id"])["revision"], 1)


    def test_collection_plan_reports_seeded_recordings_separately_from_unverified_candidates(self):
        seeded_library = AudioLibrary(
            Path(self.temporary_directory.name) / "seeded-library",
            seed=True,
            low_space_min_bytes=0,
        )
        manager = AudioPreparationManager(
            seeded_library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )

        plan = manager.collection_plan("christmas_essentials")

        self.assertEqual(plan["counts"]["manifest_assets"], 36)
        self.assertEqual(plan["counts"]["existing_valid_assets"], 0)
        self.assertEqual(
            plan["counts"]["eligible_existing_recordings"],
            15 + len(OFFLINE_FOLEY_VARIANTS),
        )
        self.assertEqual(
            plan["counts"]["installed_procedural_recordings"],
            15 + len(OFFLINE_FOLEY_VARIANTS),
        )
        self.assertNotIn(
            "shared.ringtone.rotary_twin_bell",
            {item["id"] for item in plan["eligible_existing_recordings"]},
        )
        self.assertEqual(plan["counts"]["external_recordings_obtained"], 0)
        self.assertEqual(plan["counts"]["optional_paid_music_installed"], 0)
        self.assertEqual(plan["counts"]["automatically_obtainable_candidates"], 18)
        self.assertEqual(plan["counts"]["optional_paid_music_clips"], 8)

    def test_commons_music_transition_is_blocked_before_provider_attempt(self):
        collection = {
            "id": "test_transition",
            "name": "Test Transition",
            "description": "A test collection.",
            "manifest_version": 1,
            "assets": (
                {
                    "id": "test.magical.chimes",
                    "display_name": "Magical chimes",
                    "category": "musical_transition",
                    "source_kind": "wikimedia_commons",
                },
            ),
            "existing_asset_ids": (),
            "theme_ids": (),
        }
        source = FakeOpener([])
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=source,
            request_interval=0,
        )
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            job = manager.start_collection(collection["id"])

        self.assertEqual(job["items"][0]["status"], "blocked")
        self.assertIn("rights", job["items"][0]["error"].lower())
        self.assertEqual(source.requests, [])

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

    def test_christmas_procedural_collection_installs_persists_and_previews(self):
        collection = copy.deepcopy(
            collection_manifest()["christmas_essentials"]
        )
        procedural_assets = tuple(
            asset
            for asset in collection["assets"]
            if asset.get("source_kind") == "local_procedural"
        )
        self.assertEqual(
            {asset["id"] for asset in procedural_assets},
            {asset["id"] for asset in CHRISTMAS_PROCEDURAL_ASSETS},
        )
        collection_id = collection["id"]
        collections = {collection_id: collection}

        class OfflineCommonsSource:
            def __init__(self):
                self.requested_asset_ids = []

            def acquire(self, asset, _library):
                self.requested_asset_ids.append(asset["id"])
                raise SourceAcquisitionError(
                    "Commons is intentionally disabled in this local-rendering test."
                )

        source = OfflineCommonsSource()

        manager = AudioPreparationManager(
            self.library, self.engine, source=source, request_interval=0
        )
        server = create_server(
            ("127.0.0.1", 0),
            self.library,
            self.engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
            preparation_manager=manager,
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with patch(
                "mystery_phone.audio_preparation.collection_manifest",
                return_value=collections,
            ):
                request = urllib.request.Request(
                    f"http://127.0.0.1:{server.server_port}"
                    f"/api/preparations/collections/{collection_id}",
                    data=json.dumps(
                        {
                            "max_approved_music_requests": 0,
                            "confirm_paid_music": False,
                        }
                    ).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "X-Ingress-Path": (
                            "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
                        ),
                    },
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=15) as response:
                    self.assertEqual(response.status, 202)
                    started = json.loads(response.read())
                completed = self._wait_for_job(
                    manager,
                    started["id"],
                    timeout=30,
                )
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

        self.assertEqual(completed["status"], "completed_with_errors")
        self.assertEqual(completed["installed_recordings"], 8)
        self.assertEqual(completed["failed_recordings"], 18)
        self.assertEqual(completed["awaiting_paid_approval_recordings"], 8)
        self.assertEqual(completed["approved_paid_music_requests"], 0)
        self.assertEqual(completed["actual_attempted_paid_requests"], 0)
        self.assertEqual(len(source.requested_asset_ids), 18)

        original_masters = {}
        reopened = AudioLibrary(
            self.library.root,
            seed=False,
            low_space_min_bytes=0,
        )
        for spec in procedural_assets:
            asset = reopened.get_asset(spec["id"])
            self.assertIsNotNone(asset)
            self.assertEqual(asset["source"], "Original local procedural recording")
            self.assertEqual(asset["revision"], 1)
            self.assertEqual(
                asset["technical_metadata"]["telephone_conversion_status"],
                "valid",
            )
            master = reopened.read_audio(spec["id"], kind="master")
            original_masters[spec["id"]] = master
            with wave.open(io.BytesIO(master), "rb") as master_file:
                self.assertEqual(master_file.getframerate(), 24000)
                self.assertGreater(master_file.getnframes(), 0)
            telephone = reopened.read_audio(spec["id"], kind="telephone")
            with wave.open(io.BytesIO(telephone), "rb") as telephone_file:
                self.assertEqual(telephone_file.getnchannels(), 1)
                self.assertEqual(telephone_file.getsampwidth(), 2)
                self.assertEqual(telephone_file.getframerate(), 8000)
                self.assertGreater(telephone_file.getnframes(), 0)

        server = create_server(
            ("127.0.0.1", 0),
            reopened,
            self.engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            preview_id = procedural_assets[0]["id"]
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}"
                f"/api/assets/{preview_id}/telephone",
                headers={
                    "X-Ingress-Path": (
                        "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
                    )
                },
            )
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Content-Type"], "audio/wav")
                self.assertEqual(
                    response.read(),
                    reopened.read_audio(preview_id, kind="telephone"),
                )
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value=collections,
        ):
            reopened_manager = AudioPreparationManager(
                reopened, self.engine, source=source, request_interval=0
            )
            repeated = reopened_manager.start_collection(
                collection_id,
                max_approved_music_requests=0,
                confirm_paid_music=False,
            )
            repeated = self._wait_for_job(reopened_manager, repeated["id"], timeout=30)
        self.assertEqual(repeated["status"], "completed_with_errors")
        self.assertEqual(repeated["installed_recordings"], 0)
        self.assertEqual(repeated["already_available_recordings"], 8)
        for asset_id, master in original_masters.items():
            self.assertEqual(reopened.read_audio(asset_id, kind="master"), master)
            self.assertEqual(reopened.get_asset(asset_id)["revision"], 1)

    def test_mixed_collection_prepares_free_items_without_paid_approval_and_retries_only_failures(self):
        procedural = copy.deepcopy(SHARED_PROCEDURAL_ASSETS[0])
        commons = self._wind_asset()
        paid = copy.deepcopy(next(
            asset
            for asset in collection_manifest()["christmas_essentials"]["assets"]
            if asset.get("source_kind") == "google_lyria"
        ))
        existing = {
            "id": "test.already.available",
            "display_name": "Already available recording",
            "category": "ambience",
            "source_kind": "local_procedural",
            "themes": [],
            "characters": [],
            "description": "An existing synthetic recording.",
            "intended_use": "Validate preservation of an existing asset.",
        }
        blocked = {
            "id": "test.rights.review",
            "display_name": "Rights review recording",
            "category": "music",
            "source_kind": "manual_rights_review",
        }
        collection = {
            "id": "test_mixed_free_paid",
            "name": "Mixed Free and Paid",
            "description": "A test collection.",
            "manifest_version": 1,
            "assets": (procedural, commons, paid, existing, blocked),
            "existing_asset_ids": (),
            "theme_ids": (),
        }
        original_existing = self.library.add_recording(
            existing["id"],
            make_wav(),
            "already-available.wav",
            {
                "display_name": existing["display_name"],
                "category": existing["category"],
                "themes": [],
                "characters": [],
                "description": existing["description"],
                "intended_use": existing["intended_use"],
                "source": "Existing test recording",
                "attribution": "Synthetic test fixture",
            },
        )
        commons_source = WikimediaCommonsSource(
            opener=FakeOpener([
                urllib.error.URLError("temporary Commons outage"),
                self._api_response(),
                make_wav(),
            ]),
            request_interval=0,
        )
        paid_source = GoogleLyriaMusicSource(
            opener=FakeOpener([]),
            timeout=1,
        )
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=commons_source,
            music_source=paid_source,
            request_interval=0,
        )
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            started = manager.start_collection(
                collection["id"],
                max_approved_music_requests=0,
                confirm_paid_music=False,
            )
        failed = self._wait_for_job(manager, started["id"])
        persisted_job = AudioPreparationManager(
            self.library,
            self.engine,
            source=commons_source,
            music_source=paid_source,
            request_interval=0,
        ).get_job(failed["id"])
        self.assertEqual(
            persisted_job["items"][1]["source_diagnostics"],
            failed["items"][1]["source_diagnostics"],
        )
        items = {item["asset_id"]: item for item in failed["items"]}

        self.assertEqual(failed["status"], "completed_with_errors")
        self.assertIn("awaiting separate paid approval", failed["message"])
        self.assertEqual(failed["approved_paid_music_requests"], 0)
        self.assertEqual(failed["installed_recordings"], 1)
        self.assertEqual(failed["already_available_recordings"], 1)
        self.assertEqual(failed["failed_recordings"], 1)
        self.assertEqual(failed["skipped_recordings"], 1)
        self.assertEqual(failed["awaiting_paid_approval_recordings"], 1)
        self.assertEqual(items[procedural["id"]]["status"], "completed")
        self.assertEqual(items[commons["id"]]["status"], "failed")
        self.assertIn("temporary Commons outage", items[commons["id"]]["error"])
        self.assertEqual(
            items[commons["id"]]["source_diagnostics"][
                "network_or_api_failures"
            ],
            1,
        )
        self.assertEqual(items[paid["id"]]["status"], "awaiting_approval")
        self.assertEqual(items[existing["id"]]["status"], "existing")
        self.assertEqual(items[blocked["id"]]["status"], "blocked")
        self.assertEqual(
            self.library.get_asset(existing["id"])["content_sha256"],
            original_existing["content_sha256"],
        )
        self.assertEqual(paid_source.opener.requests, [])

        retried = manager.retry_job_item(failed["id"], commons["id"])
        completed = self._wait_for_job(manager, retried["id"])
        items = {item["asset_id"]: item for item in completed["items"]}
        self.assertEqual(completed["status"], "awaiting_approval")
        self.assertEqual(completed["installed_recordings"], 2)
        self.assertEqual(completed["already_available_recordings"], 1)
        self.assertEqual(completed["failed_recordings"], 0)
        self.assertEqual(completed["skipped_recordings"], 1)
        self.assertEqual(completed["awaiting_paid_approval_recordings"], 1)
        self.assertEqual(items[commons["id"]]["status"], "completed")
        self.assertEqual(items[commons["id"]]["attempt_count"], 2)
        self.assertEqual(
            items[commons["id"]]["source_diagnostics"][
                "search_results_returned"
            ],
            1,
        )
        self.assertEqual(items[procedural["id"]]["attempt_count"], 1)
        self.assertEqual(items[existing["id"]]["attempt_count"], 0)
        self.assertEqual(
            self.library.get_asset(existing["id"])["content_sha256"],
            original_existing["content_sha256"],
        )
        self.assertEqual(paid_source.opener.requests, [])

    def test_free_collection_preserves_unrelated_saved_paid_response(self):
        procedural = copy.deepcopy(SHARED_PROCEDURAL_ASSETS[0])
        paid = copy.deepcopy(self._single_lyria_collection()["assets"][0])
        collection = {
            "id": "test_free_with_unrelated_saved_paid_response",
            "name": "Free recovery isolation",
            "description": "A test collection.",
            "manifest_version": 1,
            "assets": [procedural],
            "existing_asset_ids": (),
            "theme_ids": (),
        }
        paid_source = GoogleLyriaMusicSource(
            opener=FakeOpener([]),
            timeout=1,
        )
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=paid_source,
            request_interval=0,
        )
        previous_job_id = "f" * 32
        previous_item = {
            "asset_id": paid["id"],
            "status": "failed",
            "paid_request_attempt_count": 1,
            "spec": paid,
        }
        manager._jobs[previous_job_id] = {
            "id": previous_job_id,
            "status": "completed_with_errors",
            "updated_at": manager._now(),
            "items": [previous_item],
        }
        manager._save_paid_response(
            previous_job_id,
            0,
            {"totalTokenCount": 17},
            b"saved paid response fixture",
        )
        response_path = manager._response_path(previous_item)
        self.assertIsNotNone(response_path)

        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            started = manager.start_collection(
                collection["id"],
                max_approved_music_requests=0,
                confirm_paid_music=False,
            )
        completed = self._wait_for_job(manager, started["id"])

        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["installed_recordings"], 1)
        self.assertEqual(completed["actual_attempted_paid_requests"], 0)
        self.assertEqual(self.engine.provider_requests, 0)
        self.assertEqual(paid_source.opener.requests, [])
        self.assertTrue(response_path.is_file())
        self.assertEqual(
            manager._response_path(
                manager._jobs[previous_job_id]["items"][0]
            ),
            response_path,
        )

    def test_collection_progress_reports_the_current_recording(self):
        collection = self._single_knock_collection()
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        processing = threading.Event()
        continue_processing = threading.Event()
        process_item = manager._process_item

        def pause_before_processing(job_id, item_index):
            processing.set()
            continue_processing.wait()
            return process_item(job_id, item_index)

        manager._process_item = pause_before_processing
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            started = manager.start_collection(collection["id"])
        try:
            self.assertTrue(processing.wait(10), manager.get_job(started["id"]))
            active = manager.get_job(started["id"])
            self.assertEqual(active["status"], "running")
            self.assertIn("Preparing recording 1 of 1:", active["message"])
        finally:
            continue_processing.set()
        completed = self._wait_for_job(manager, started["id"])
        self.assertEqual(completed["status"], "completed")

    def test_home_assistant_collection_api_exposes_unpaid_mixed_job_results(self):
        procedural = copy.deepcopy(SHARED_PROCEDURAL_ASSETS[0])
        paid = copy.deepcopy(next(
            asset
            for asset in collection_manifest()["christmas_essentials"]["assets"]
            if asset.get("source_kind") == "google_lyria"
        ))
        collection = {
            "id": "test_hass_mixed",
            "name": "Home Assistant Mixed Collection",
            "description": "A test collection.",
            "manifest_version": 1,
            "assets": (procedural, paid),
            "existing_asset_ids": (),
            "theme_ids": (),
        }
        paid_source = GoogleLyriaMusicSource(opener=FakeOpener([]), timeout=1)
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=paid_source,
            request_interval=0,
        )
        server = create_server(
            ("127.0.0.1", 0),
            self.library,
            self.engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
            preparation_manager=manager,
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}"
        headers = {
            "X-Ingress-Path": "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        }
        try:
            with patch(
                "mystery_phone.audio_preparation.collection_manifest",
                return_value={collection["id"]: collection},
            ):
                request = urllib.request.Request(
                    base_url + f"/api/preparations/collections/{collection['id']}",
                    data=json.dumps({
                        "max_approved_music_requests": 0,
                        "confirm_paid_music": False,
                    }).encode("utf-8"),
                    headers={
                        **headers,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=3) as response:
                    self.assertEqual(response.status, 202)
                    started = json.loads(response.read())
            completed = self._wait_for_job(manager, started["id"])
            request = urllib.request.Request(
                base_url + "/api/preparations/jobs",
                headers=headers,
            )
            with urllib.request.urlopen(request, timeout=3) as response:
                api_jobs = json.loads(response.read())
            job = next(item for item in api_jobs if item["id"] == completed["id"])
            self.assertEqual(job["approved_paid_music_requests"], 0)
            self.assertEqual(job["actual_attempted_paid_requests"], 0)
            self.assertEqual(job["installed_recordings"], 1)
            self.assertEqual(job["awaiting_paid_approval_recordings"], 1)
            self.assertEqual(job["items"][0]["status"], "completed")
            self.assertEqual(paid_source.opener.requests, [])
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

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
        self.assertIn("remains resumable", recovered["items"][0]["error"])
        resumed = restarted.resume_job(job["id"])
        completed = self._wait_for_job(restarted, resumed["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["items"][0]["attempt_count"], 1)

    def test_interrupted_paid_speech_attempt_is_uncertain_until_explicit_retry(self):
        phrase = operator_phrase_manifest()[0]
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        manager._launch = lambda job_id: None
        job = manager.start_speech_batch(
            1, confirm_paid_synthesis=True
        )
        with manager._lock:
            interrupted = manager._jobs[job["id"]]
            interrupted["status"] = "running"
            interrupted["actual_attempted_requests"] = 1
            interrupted["reserved_request_upper_bound"] = 1
            interrupted["items"][0].update(
                {
                    "status": "running",
                    "attempt_count": 1,
                    "provider_attempt_count": 1,
                    "provider_request_state": "reserved_before_request",
                }
            )
            manager._save_jobs()

        restarted = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        recovered = restarted.get_job(job["id"])
        self.assertEqual(recovered["status"], "paused")
        self.assertEqual(recovered["items"][0]["status"], "uncertain")
        self.assertEqual(recovered["actual_attempted_requests"], 1)
        self.assertEqual(recovered["uncertain_results"], 1)
        self.assertEqual(self.engine.provider_requests, 0)

        resumed = restarted.resume_job(job["id"])
        still_paused = self._wait_for_job(restarted, resumed["id"])
        self.assertEqual(still_paused["items"][0]["status"], "uncertain")
        self.assertEqual(self.engine.provider_requests, 0)

        retried = restarted.retry_job_item(
            job["id"],
            phrase["id"],
            additional_max_requests=1,
            confirm_paid_synthesis=True,
        )
        completed = self._wait_for_job(restarted, retried["id"])
        self.assertEqual(completed["items"][0]["status"], "completed")
        self.assertEqual(completed["approved_request_budget"], 2)
        self.assertEqual(completed["actual_attempted_requests"], 2)
        self.assertEqual(completed["reserved_retry_requests"], 0)
        self.assertEqual(self.engine.provider_requests, 1)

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
        result = source.acquire(self._wind_asset(), self.library)
        self.assertIn("Wikimedia Commons", result["source"])
        self.assertIn("A. Listener", result["attribution"])
        self.assertIn("CC BY 4.0", result["licence"])
        self.assertEqual(result["source_title"], "File:Winter wind in forest.wav")
        self.assertEqual(
            result["source_description"],
            "A winter breeze moving through a pine forest.",
        )
        self.assertEqual(result["source_categories"], [
            "Category:Winter weather",
            "Category:Forest ambience",
        ])
        self.assertEqual(result["source_relevance"]["status"], "metadata_match")
        self.assertIn("does not verify the audible contents", result["source_relevance"]["uncertainty"])
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(
            urllib.parse.urlparse(opener.requests[0].full_url).hostname,
            "commons.wikimedia.org",
        )
        self.assertEqual(
            urllib.parse.urlparse(opener.requests[1].full_url).hostname,
            "upload.wikimedia.org",
        )

    def test_commons_tries_curated_alternatives_and_separates_rejection_counts(self):
        asset = self._wind_asset()
        asset["source_query_alternatives"] = [
            "winter wind outdoors",
            "winter breeze outdoors",
        ]
        unlicensed = self._commons_page(
            10,
            "File:Winter wind in a field.wav",
            "Winter wind outside.",
            "https://upload.wikimedia.org/wikipedia/commons/1/1c/unlicensed.wav",
            license_name="All rights reserved",
        )
        irrelevant = self._commons_page(
            11,
            "File:Winter snowstorm.wav",
            "Heavy winter snowfall with no movement.",
            "https://upload.wikimedia.org/wikipedia/commons/2/2c/irrelevant.wav",
        )
        relevant = self._commons_page(
            12,
            "File:Winter breeze outdoors in a pine forest.wav",
            "A winter breeze outdoors through pine trees.",
            "https://upload.wikimedia.org/wikipedia/commons/3/3c/relevant.wav",
        )
        opener = FakeOpener([
            self._search_results([unlicensed]),
            self._search_results([irrelevant]),
            self._search_results([relevant]),
            make_wav(),
        ])
        source = WikimediaCommonsSource(opener=opener, request_interval=0)

        result = source.acquire(asset, self.library)
        diagnostics = result["acquisition_diagnostics"]
        self.assertEqual(diagnostics["search_queries_attempted"], 3)
        self.assertEqual(diagnostics["search_results_returned"], 3)
        self.assertEqual(diagnostics["audio_candidates_found"], 3)
        self.assertEqual(diagnostics["candidates_rejected_for_licensing"], 1)
        self.assertEqual(diagnostics["candidates_rejected_for_relevance"], 1)
        self.assertEqual(
            diagnostics["candidates_rejected_for_technical_reasons"], 0
        )
        self.assertEqual(diagnostics["network_or_api_failures"], 0)
        self.assertEqual(result["source_title"], relevant["title"])
        search_queries = [
            urllib.parse.parse_qs(
                urllib.parse.urlparse(request.full_url).query
            )["gsrsearch"][0]
            for request in opener.requests[:3]
        ]
        self.assertEqual(
            search_queries,
            [
                "winter wind field recording",
                "winter wind outdoors",
                "winter breeze outdoors",
            ],
        )
        self.assertEqual(
            urllib.parse.parse_qs(
                urllib.parse.urlparse(opener.requests[0].full_url).query
            )["gsrlimit"],
            ["20"],
        )
        self.assertEqual(
            urllib.parse.parse_qs(
                urllib.parse.urlparse(opener.requests[0].full_url).query
            )["gsrnamespace"],
            ["6"],
        )
        self.assertIn(
            "mediatype",
            urllib.parse.parse_qs(
                urllib.parse.urlparse(opener.requests[0].full_url).query
            )["iiprop"][0],
        )

    def test_commons_audio_discovery_accepts_audio_mediatype_and_ogg_mime(self):
        candidate = self._commons_page(
            13,
            "File:Winter wind in a pine forest.oga",
            "A winter breeze moving through a pine forest.",
            "https://upload.wikimedia.org/wikipedia/commons/3/3c/wind.oga",
        )
        candidate["imageinfo"][0]["mime"] = "application/ogg; codecs=opus"
        candidate["imageinfo"][0]["mediatype"] = "AUDIO"
        opener = FakeOpener([
            self._search_results([candidate]),
            make_wav(),
        ])
        source = WikimediaCommonsSource(opener=opener, request_interval=0)

        result = source.acquire(self._wind_asset(), self.library)

        self.assertEqual(result["filename"], "wind.ogg")
        self.assertEqual(
            result["acquisition_diagnostics"]["audio_candidates_found"], 1
        )
        self.assertEqual(
            result["acquisition_diagnostics"][
                "candidates_rejected_for_technical_reasons"
            ],
            0,
        )
        self.assertEqual(len(opener.requests), 2)

    def test_commons_counts_results_without_audio_metadata_separately(self):
        image = self._commons_page(
            14,
            "File:Winter wind artwork.jpg",
            "A winter wind illustration.",
            "https://upload.wikimedia.org/wikipedia/commons/3/3c/wind.jpg",
        )
        image["imageinfo"][0]["mime"] = "image/jpeg"
        image["imageinfo"][0]["mediatype"] = "BITMAP"
        unlicensed_audio = self._commons_page(
            15,
            "File:Winter wind through a forest.wav",
            "A winter wind moving through a pine forest.",
            "https://upload.wikimedia.org/wikipedia/commons/4/4c/wind.wav",
            license_name="All rights reserved",
        )
        source = WikimediaCommonsSource(
            opener=FakeOpener([
                self._search_results([image, unlicensed_audio]),
            ]),
            request_interval=0,
        )

        with self.assertRaises(SourceAcquisitionError) as raised:
            source.acquire(self._wind_asset(), self.library)

        diagnostics = raised.exception.diagnostics
        self.assertEqual(diagnostics["search_results_returned"], 2)
        self.assertEqual(
            diagnostics["search_results_without_audio_metadata"], 1
        )
        self.assertEqual(diagnostics["audio_candidates_found"], 1)
        self.assertEqual(diagnostics["candidates_rejected_for_licensing"], 1)
        self.assertEqual(diagnostics["file_download_attempts"], 0)

    def test_commons_retries_rate_limits_honors_retry_after_and_caches_searches(self):
        limited = urllib.error.HTTPError(
            "https://commons.wikimedia.org/w/api.php",
            429,
            "Too Many Requests",
            {"Retry-After": "2"},
            None,
        )
        opener = FakeOpener([limited, self._search_results([])])
        source = WikimediaCommonsSource(opener=opener, request_interval=0)

        with patch("mystery_phone.audio_preparation.time.sleep") as sleep:
            self.assertEqual(source._search_candidates("snow forest"), [])
            self.assertEqual(source._search_candidates("  snow   forest "), [])

        self.assertEqual(len(opener.requests), 2)
        sleep.assert_called_once_with(2.0)
        self.assertEqual(source._metrics["rate_limit_retries"], 1)
        self.assertEqual(source._metrics["search_cache_hits"], 1)
        request_query = urllib.parse.parse_qs(
            urllib.parse.urlparse(opener.requests[1].full_url).query
        )
        self.assertEqual(request_query["gsrsearch"], ["snow forest"])
        self.assertEqual(request_query["gsrnamespace"], ["6"])

    def test_commons_reports_technical_rejections_separately(self):
        relevant = self._commons_page(
            20,
            "File:Winter wind in a forest.wav",
            "A winter wind moving through a pine forest.",
            "https://upload.wikimedia.org/wikipedia/commons/4/4c/broken.wav",
        )
        source = WikimediaCommonsSource(
            opener=FakeOpener([self._search_results([relevant]), b"not a WAV"]),
            request_interval=0,
        )
        with self.assertRaises(SourceAcquisitionError) as raised:
            source.acquire(self._wind_asset(), self.library)
        diagnostics = raised.exception.diagnostics
        self.assertEqual(diagnostics["search_results_returned"], 1)
        self.assertEqual(diagnostics["audio_candidates_found"], 1)
        self.assertEqual(
            diagnostics["candidates_rejected_for_technical_reasons"], 1
        )
        self.assertEqual(diagnostics["candidates_rejected_for_licensing"], 0)
        self.assertEqual(diagnostics["candidates_rejected_for_relevance"], 0)
        self.assertIn("technical rejections: 1", str(raised.exception))
        rejection_details = diagnostics["technical_rejection_details"]
        self.assertEqual(len(rejection_details), 1)
        self.assertIn("Winter wind in a forest.wav", rejection_details[0])
        self.assertTrue(
            "not decodable audio" in rejection_details[0]
            or "bundled FFmpeg decoder" in rejection_details[0]
        )

    def test_lyria_prompt_puts_signature_early_and_allows_longer_music_to_develop(self):
        assets = {
            asset["id"]: asset
            for asset in collection_manifest()["christmas_essentials"]["assets"]
            if asset.get("source_kind") == "google_lyria"
        }
        opening_prompt = assets["save_santa.music.lyria.magical_opening"][
            "prompt"
        ].casefold()
        atmosphere_prompt = assets["save_santa.music.lyria.north_pole_wonder"][
            "prompt"
        ].casefold()

        self.assertIn("opening seconds", opening_prompt)
        self.assertIn("first eight seconds a self-contained musical phrase", opening_prompt)
        self.assertIn("short, resolved signature", opening_prompt)
        self.assertIn("opening seconds", atmosphere_prompt)
        self.assertIn("gradual development", atmosphere_prompt)

    def test_missing_local_lyria_credential_is_not_recorded_as_a_provider_attempt(self):
        collection = self._single_lyria_collection()
        spec = collection["assets"][0]
        opener = FakeOpener([])
        unavailable_engine = EngineStub(api_key="")
        manager = AudioPreparationManager(
            self.library,
            unavailable_engine,
            source=FakeOpener([]),
            music_source=GoogleLyriaMusicSource(opener=opener, timeout=1),
            request_interval=0,
        )
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            with self.assertRaisesRegex(
                AudioPreparationError, "explicit Lyria asset selection"
            ):
                manager.start_collection(
                    collection["id"],
                    max_approved_music_requests=1,
                    confirm_paid_music=True,
                )
            with self.assertRaisesRegex(
                AudioPreparationError, "no paid request was sent"
            ):
                manager.start_collection(
                    collection["id"],
                    max_approved_music_requests=1,
                    confirm_paid_music=True,
                    selected_asset_ids=[spec["id"]],
                )
        self.assertEqual(manager.list_jobs(), [])
        self.assertEqual(opener.requests, [])

    def test_collection_resume_requires_explicit_selection_of_waiting_music(self):
        collection = self._single_lyria_collection()
        first_spec = collection["assets"][0]
        second_spec = dict(first_spec, id="test.music.lyria.second")
        collection["assets"] = [*collection["assets"], second_spec]
        unavailable_engine = EngineStub(api_key="")
        provider_error = urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            400,
            "Bad Request",
            {},
            None,
        )
        opener = FakeOpener([provider_error])
        manager = AudioPreparationManager(
            self.library,
            unavailable_engine,
            source=FakeOpener([]),
            music_source=GoogleLyriaMusicSource(opener=opener, timeout=1),
            request_interval=0,
        )
        manager._launch = lambda _job_id: None
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            job = manager.start_collection(collection["id"])
            with self.assertRaisesRegex(
                AudioPreparationError, "explicitly selected Lyria clips"
            ):
                manager.resume_job(
                    job["id"],
                    additional_max_music_requests=1,
                    confirm_paid_music=True,
                )
            with self.assertRaisesRegex(
                AudioPreparationError, "no paid request was sent"
            ):
                manager.resume_job(
                    job["id"],
                    additional_max_music_requests=1,
                    confirm_paid_music=True,
                    selected_asset_ids=[first_spec["id"]],
                )
            self.assertEqual(
                manager.get_job(job["id"])["approved_paid_music_requests"], 0
            )
            unavailable_engine.api_key = "test-key"
            resumed = manager.resume_job(
                job["id"],
                additional_max_music_requests=1,
                confirm_paid_music=True,
                selected_asset_ids=[first_spec["id"]],
            )

        statuses = {
            item["asset_id"]: item["status"] for item in resumed["items"]
        }
        self.assertEqual(statuses[first_spec["id"]], "pending")
        self.assertEqual(statuses[second_spec["id"]], "awaiting_approval")
        self.assertEqual(resumed["approved_paid_music_requests"], 1)
        self.assertEqual(resumed["actual_attempted_paid_requests"], 0)
        self.assertEqual(manager.engine.provider_requests, 0)
        manager._run_job(job["id"])
        completed = manager.get_job(job["id"])
        completed_statuses = {
            item["asset_id"]: item["status"] for item in completed["items"]
        }
        self.assertEqual(completed_statuses[second_spec["id"]], "awaiting_approval")
        self.assertLessEqual(completed["actual_attempted_paid_requests"], 1)
        self.assertEqual(
            len(opener.requests), completed["actual_attempted_paid_requests"]
        )

    def test_paid_retry_requires_local_credentials_before_adding_retry_authorization(self):
        collection = self._single_lyria_collection()
        spec = collection["assets"][0]
        self.library.ffmpeg_path = "ffmpeg"
        self.library.ffprobe_path = "ffprobe"
        provider_error = urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            400,
            "Bad Request",
            {},
            None,
        )
        opener = FakeOpener([provider_error])
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=GoogleLyriaMusicSource(opener=opener, timeout=1),
            request_interval=0,
        )
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            started = manager.start_collection(
                collection["id"],
                max_approved_music_requests=1,
                confirm_paid_music=True,
                selected_asset_ids=[spec["id"]],
            )
        failed = self._wait_for_job(manager, started["id"])
        self.assertEqual(failed["items"][0]["status"], "failed")
        self.assertEqual(failed["actual_attempted_paid_requests"], 1, failed)

        self.engine.api_key = ""
        with self.assertRaisesRegex(
            AudioPreparationError, "no paid request was sent"
        ):
            manager.retry_job_item(
                started["id"],
                spec["id"],
                additional_max_music_requests=1,
                confirm_paid_music=True,
            )

        unchanged = manager.get_job(started["id"])
        self.assertEqual(unchanged["approved_paid_music_requests"], 1)
        self.assertEqual(unchanged["reserved_paid_music_retries"], 0)
        self.assertEqual(
            unchanged["items"][0]["retry_paid_request_budget"], 0
        )
        self.assertEqual(unchanged["actual_attempted_paid_requests"], 1)
        self.assertEqual(len(opener.requests), 1)

    def test_commons_caps_file_download_attempts_across_candidates(self):
        pages = [
            self._commons_page(
                page_id,
                f"File:Winter wind through forest {page_id}.wav",
                "A winter wind moving through a pine forest.",
                (
                    "https://upload.wikimedia.org/wikipedia/commons/"
                    f"{page_id}/{page_id}c/broken-{page_id}.wav"
                ),
            )
            for page_id in range(30, 36)
        ]
        opener = FakeOpener(
            [self._search_results(pages), *[b"not a WAV" for _ in range(5)]]
        )
        source = WikimediaCommonsSource(opener=opener, request_interval=0)

        with self.assertRaises(SourceAcquisitionError) as raised:
            source.acquire(self._wind_asset(), self.library)
        diagnostics = raised.exception.diagnostics
        self.assertEqual(diagnostics["search_results_returned"], 6)
        self.assertEqual(diagnostics["audio_candidates_found"], 6)
        self.assertEqual(diagnostics["file_download_attempts"], 5)
        self.assertEqual(
            diagnostics["candidates_rejected_for_technical_reasons"], 5
        )
        self.assertEqual(len(opener.requests), 6)

    def test_commons_reports_network_failures_and_empty_search_results_separately(self):
        asset = self._wind_asset()
        asset["source_query_alternatives"] = ["winter wind outdoors"]
        source = WikimediaCommonsSource(
            opener=FakeOpener([
                urllib.error.URLError("temporary Commons outage"),
                self._search_results([]),
            ]),
            request_interval=0,
        )
        with self.assertRaises(SourceAcquisitionError) as raised:
            source.acquire(asset, self.library)
        diagnostics = raised.exception.diagnostics
        self.assertEqual(diagnostics["search_queries_attempted"], 2)
        self.assertEqual(diagnostics["search_results_returned"], 0)
        self.assertEqual(diagnostics["audio_candidates_found"], 0)
        self.assertEqual(diagnostics["network_or_api_failures"], 1)
        self.assertIn("temporary Commons outage", str(raised.exception))
        self.assertIn("network/API failures: 1", str(raised.exception))

    def test_commons_relevance_ranks_metadata_and_preserves_intended_description(self):
        lower = self._commons_page(
            1,
            "File:Winter wind in open fields.wav",
            "Cold winter wind over open fields.",
            "https://upload.wikimedia.org/wikipedia/commons/1/1c/field.wav",
            categories=("Winter weather",),
            license_name="CC0",
        )
        higher = self._commons_page(
            2,
            "File:Pine forest winter breeze.wav",
            "A winter breeze through a pine forest, with no speech.",
            "https://upload.wikimedia.org/wikipedia/commons/2/2c/forest.wav",
            categories=("Winter weather", "Pine forest"),
        )
        opener = FakeOpener([
            self._search_results([lower, higher]),
            make_wav(),
        ])
        source = WikimediaCommonsSource(opener=opener, request_interval=0)
        manager = AudioPreparationManager(
            self.library, self.engine, source=source, request_interval=0
        )

        asset = manager._build_asset(self._wind_asset())

        self.assertEqual(asset["description"], self._wind_asset()["description"])
        self.assertEqual(asset["intended_use"], self._wind_asset()["intended_use"])
        self.assertEqual(asset["source_title"], "File:Pine forest winter breeze.wav")
        self.assertEqual(
            asset["source_description"],
            "A winter breeze through a pine forest, with no speech.",
        )
        self.assertEqual(
            asset["source_url"],
            "https://commons.wikimedia.org/wiki/File:Pine_forest_winter_breeze.wav",
        )
        self.assertIn("A. Listener", asset["source_creator"])
        self.assertIn("CC BY 4.0", asset["source_licence"])
        self.assertEqual(asset["source_relevance"]["status"], "metadata_match")
        self.assertGreaterEqual(
            asset["source_relevance"]["matched_preferred_concept_count"], 1
        )
        self.assertEqual(
            urllib.parse.urlparse(opener.requests[1].full_url).path,
            "/wikipedia/commons/2/2c/forest.wav",
        )
        self.assertEqual(len(opener.requests), 2)

    def test_commons_skips_uncertain_reindeer_and_animal_footstep_candidates(self):
        reindeer = {
            "category": "creature_sounds",
            "source_query": "reindeer vocalization animal sound recording",
            "source_relevance": {
                "required_concepts": [
                    ["reindeer", "rangifer", "caribou"],
                    ["vocalization", "vocalisation", "call", "grunt"],
                ],
                "incompatible_concepts": ["horse", "goat", "sheep", "elk"],
            },
        }
        generic_animal = self._commons_page(
            1,
            "File:Animal call.wav",
            "A quiet animal call.",
            "https://upload.wikimedia.org/wikipedia/commons/1/1c/animal.wav",
            categories=("Animal sounds",),
        )
        source = WikimediaCommonsSource(
            opener=FakeOpener([self._search_results([generic_animal])]),
            request_interval=0,
        )
        with self.assertRaisesRegex(SourceAcquisitionError, "No candidate matched"):
            source.acquire(reindeer, self.library)
        self.assertEqual(len(source.opener.requests), 1)

        resident_evil = {
            asset["id"]: asset
            for asset in collection_manifest()["theme.resident_evil"]["assets"]
        }
        human_steps = resident_evil["resident_evil.human.footsteps"]
        animal_steps = self._commons_page(
            2,
            "File:Human horse walking footsteps.wav",
            "Human and horse walking over gravel with hooves.",
            "https://upload.wikimedia.org/wikipedia/commons/2/2c/horse.wav",
            categories=("Human walking", "Horse movement"),
        )
        source = WikimediaCommonsSource(
            opener=FakeOpener([self._search_results([animal_steps])]),
            request_interval=0,
        )
        with self.assertRaisesRegex(SourceAcquisitionError, "No candidate matched"):
            source.acquire(human_steps, self.library)
        self.assertEqual(len(source.opener.requests), 1)

    def test_commons_rejects_modern_telephone_metadata_for_rotary_asset(self):
        rotary = next(
            asset
            for asset in collection_manifest()["shared_audio_essentials"]["assets"]
            if asset["id"] == "shared.telephone.rotary"
        )
        modern_phone = self._commons_page(
            1,
            "File:Modern mobile phone rotary dial ringtone.wav",
            "A smartphone app playing a digital touch-tone telephone effect.",
            "https://upload.wikimedia.org/wikipedia/commons/1/1c/phone.wav",
            categories=("Mobile phone sounds",),
        )
        source = WikimediaCommonsSource(
            opener=FakeOpener([self._search_results([modern_phone])]),
            request_interval=0,
        )
        with self.assertRaisesRegex(SourceAcquisitionError, "No candidate matched"):
            source.acquire(rotary, self.library)
        self.assertEqual(len(source.opener.requests), 1)

    def test_attribution_survives_metadata_edits_replacement_and_exports_by_revision(self):
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=WikimediaCommonsSource(
                opener=FakeOpener([self._api_response(), make_wav()]),
                request_interval=0,
            ),
            request_interval=0,
        )
        asset = manager._build_asset(self._wind_asset())
        snapshot = self.library.snapshot_asset(asset["id"], "save_santa")
        original_audio = self.library.read_snapshot(snapshot)
        provenance = snapshot["attribution_manifest"]
        self.assertEqual(provenance["source_title"], "File:Winter wind in forest.wav")
        self.assertEqual(provenance["source_creator"], "A. Listener")
        self.assertIn("CC BY 4.0", provenance["source_licence"])

        self.library.update_metadata(
            asset["id"],
            {"description": "Owner wording; the original source remains recorded."},
        )
        replacement = self.library.replace_recording(
            asset["id"],
            make_wav(frequency=660),
            "owner-replacement.wav",
        )
        self.assertEqual(
            replacement["source"],
            "Owner replacement; provenance pending verification",
        )
        self.assertEqual(self.library.read_snapshot(snapshot), original_audio)
        self.assertEqual(
            snapshot["attribution_manifest"]["source_title"],
            "File:Winter wind in forest.wav",
        )

        rows = list(
            csv.DictReader(
                io.StringIO(
                    _attribution_csv(self.library).decode("utf-8-sig")
                )
            )
        )
        by_revision = {row["revision"]: row for row in rows}
        self.assertEqual(
            by_revision["1"]["source_title"],
            "File:Winter wind in forest.wav",
        )
        self.assertEqual(by_revision["1"]["attribution"], "A. Listener")
        self.assertEqual(by_revision["1"]["is_current_revision"], "False")
        self.assertTrue(by_revision["1"]["content_sha256"])
        self.assertEqual(
            by_revision["2"]["source"],
            "Owner replacement; provenance pending verification",
        )
        self.assertEqual(by_revision["2"]["is_current_revision"], "True")

    def test_audio_library_bundle_preserves_revisions_and_does_not_replace_ids(self):
        self.library.add_recording(
            "custom.sfx.transferable_test_audio",
            make_wav(),
            "transferable.wav",
            {
                "display_name": "Transferable test recording",
                "category": "sound_effect",
                "themes": ["save_santa"],
                "characters": [],
                "description": "A synthetic test sound.",
                "intended_use": "Validate diagnostic bundle transfer.",
                "source": "Synthetic test fixture",
                "attribution": "Synthetic test fixture",
            },
        )
        bundle_path = Path(self.temporary_directory.name) / "bundle.zip"
        export_audio_library_bundle(self.library, bundle_path)

        destination = AudioLibrary(
            Path(self.temporary_directory.name) / "destination",
            seed=False,
            low_space_min_bytes=0,
        )
        imported = import_audio_library_bundle(destination, bundle_path)
        self.assertEqual(imported["imported_asset_count"], 1)
        self.assertEqual(imported["imported_revision_count"], 1)
        self.assertEqual(
            destination.get_asset("custom.sfx.transferable_test_audio")[
                "revision"
            ],
            1,
        )
        duplicate = import_audio_library_bundle(destination, bundle_path)
        self.assertEqual(duplicate["imported_asset_count"], 0)
        self.assertEqual(duplicate["already_present_asset_count"], 1)

    def test_generated_music_prompt_is_preserved_in_revision_attribution_export(self):
        prompt = "An original instrumental Christmas transition."
        prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        asset = self.library.add_recording(
            "custom.music.generated_christmas_transition",
            make_wav(),
            "generated-music.wav",
            {
                "display_name": "Generated Christmas transition",
                "category": "music",
                "description": "Original, owner-approved generated music.",
                "source": "Google Gemini API - Lyria 3 Clip Preview",
                "source_url": "https://ai.google.dev/gemini-api/docs/music-generation",
                "source_title": "Original generated music",
                "source_description": "Generated from an approved prompt.",
                "source_creator": "Generated using Google Lyria",
                "source_licence": "Gemini API Additional Terms of Service.",
                "source_prompt": prompt,
                "source_prompt_sha256": prompt_hash,
            },
        )
        self.library.replace_recording(
            asset["id"],
            make_wav(frequency=660),
            "owner-replacement.wav",
        )

        rows = list(
            csv.DictReader(
                io.StringIO(
                    _attribution_csv(self.library).decode("utf-8-sig")
                )
            )
        )
        revisions = {row["revision"]: row for row in rows}

        self.assertEqual(revisions["1"]["source_prompt"], prompt)
        self.assertEqual(revisions["1"]["source_prompt_sha256"], prompt_hash)
        self.assertEqual(revisions["2"]["source_prompt"], "")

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
                self._wind_asset(),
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
                self._wind_asset(),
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

    def test_lyria_paid_attempt_is_journalled_and_retry_requires_one_new_approval(self):
        collection = self._single_lyria_collection()
        spec = collection["assets"][0]
        self.library.ffmpeg_path = "ffmpeg"
        self.library.ffprobe_path = "ffprobe"
        opener = JobJournalOpener([
            urllib.error.URLError("connection lost"),
            self._lyria_response(),
        ])
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=GoogleLyriaMusicSource(opener=opener, timeout=1),
            request_interval=0,
        )
        opener.jobs_path = manager.jobs_path
        technical = {
            "duration_seconds": 2.0,
            "quality": {"status": "valid"},
        }
        with (
            patch(
                "mystery_phone.audio_preparation.collection_manifest",
                return_value={collection["id"]: collection},
            ),
            patch.object(
                self.library, "validate_audio_candidate", return_value=technical
            ),
            patch.object(
                self.library,
                "add_recording",
                return_value={"id": spec["id"]},
            ),
            patch("mystery_phone.audio_preparation._audio_is_usable", return_value=True),
        ):
            job = manager.start_collection(
                collection["id"],
                max_approved_music_requests=1,
                confirm_paid_music=True,
                model_overrides={spec["id"]: LYRIA_3_PRO_MODEL},
                selected_asset_ids=[spec["id"]],
            )
            uncertain = self._wait_for_job(manager, job["id"])
            self.assertEqual(uncertain["items"][0]["status"], "uncertain")
            self.assertEqual(uncertain["expected_paid_music_requests"], 1)
            self.assertEqual(uncertain["approved_paid_music_requests"], 1)
            self.assertEqual(uncertain["actual_attempted_paid_requests"], 1)
            self.assertEqual(uncertain["uncertain_results"], 1)
            self.assertEqual(
                uncertain["remaining_paid_music_authorization"], 0
            )
            with self.assertRaises(AudioPreparationError):
                manager.retry_job_item(
                    job["id"],
                    spec["id"],
                    additional_max_music_requests=2,
                    confirm_paid_music=True,
                )
            retried = manager.retry_job_item(
                job["id"],
                spec["id"],
                additional_max_music_requests=1,
                confirm_paid_music=True,
            )
            completed = self._wait_for_job(manager, retried["id"])

        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["items"][0]["status"], "completed")
        self.assertEqual(completed["expected_paid_music_requests"], 1)
        self.assertEqual(completed["approved_paid_music_requests"], 2)
        self.assertEqual(completed["actual_attempted_paid_requests"], 2)
        self.assertEqual(completed["items"][0]["paid_request_attempt_count"], 2)
        self.assertEqual(completed["items"][0]["model"], LYRIA_3_PRO_MODEL)
        self.assertEqual(
            [json.loads(request.data)["model"] for request in opener.requests],
            [LYRIA_3_PRO_MODEL, LYRIA_3_PRO_MODEL],
        )
        self.assertEqual(
            completed["items"][0]["estimated_cost_usd_per_request"], 0.08
        )
        self.assertEqual(
            completed["items"][0]["provider_usage"]["promptTokenCount"], 17
        )
        self.assertEqual(
            completed["items"][0]["provider_usage"]["candidatesTokensDetails"],
            [{"modality": "AUDIO", "tokenCount": 50}],
        )
        self.assertEqual(completed["reserved_paid_music_retries"], 0)
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(
            opener.journal_observations,
            [
                (1, "reserved_before_request", 1),
                (2, "reserved_before_request", 2),
            ],
        )
        self.assertEqual(
            opener.requests[0].get_header("X-goog-api-key"),
            "test-key",
        )
        self.assertEqual(self.engine.synthesis_calls, 0)

    def test_saved_lyria_master_recovers_after_local_validation_failure_without_new_paid_request(self):
        collection = self._single_lyria_collection()
        spec = collection["assets"][0]
        self.library.ffmpeg_path = "ffmpeg"
        self.library.ffprobe_path = "ffprobe"
        response_audio = make_wav(seconds=35.0)
        provider_response = json.dumps({
            "output_audio": {
                "data": base64.b64encode(response_audio).decode("ascii"),
                "mime_type": "audio/mpeg",
            },
            "usageMetadata": {"totalTokenCount": 17},
        }).encode("utf-8")
        opener = FakeOpener([provider_response])
        music_source = GoogleLyriaMusicSource(opener=opener, timeout=1)
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=music_source,
            request_interval=0,
        )
        technical = {
            "duration_seconds": 35.0,
            "quality": {"status": "valid"},
        }
        validation_calls = 0

        def validate_audio(_content, _filename):
            nonlocal validation_calls
            validation_calls += 1
            if validation_calls == 1:
                raise AudioLibraryError("Synthetic local conversion failure.")
            return technical

        saved_asset = {
            "id": spec["id"],
            "technical_metadata": {
                "validation_status": "valid",
                "telephone_conversion_status": "valid",
            },
            "telephone_file_reference": "telephone/recovered.wav",
        }
        with (
            patch(
                "mystery_phone.audio_preparation.collection_manifest",
                return_value={collection["id"]: collection},
            ),
            patch.object(
                self.library, "validate_audio_candidate", side_effect=validate_audio
            ),
            patch.object(
                self.library, "add_recording", return_value=saved_asset
            ) as add_recording,
            patch(
                "mystery_phone.audio_preparation._audio_is_usable",
                return_value=True,
            ),
        ):
            job = manager.start_collection(
                collection["id"],
                max_approved_music_requests=1,
                confirm_paid_music=True,
                selected_asset_ids=[spec["id"]],
            )
            failed = self._wait_for_job(manager, job["id"])
            self.assertEqual(failed["items"][0]["status"], "failed")
            self.assertTrue(failed["items"][0]["recovery_available"])
            self.assertEqual(failed["actual_attempted_paid_requests"], 1)
            response_path = (
                manager.root / manager._jobs[job["id"]]["items"][0]["paid_response_file"]
            )
            self.assertEqual(response_path.read_bytes(), response_audio)

            restarted = AudioPreparationManager(
                self.library,
                self.engine,
                source=FakeOpener([]),
                music_source=music_source,
                request_interval=0,
            )
            recovered = restarted.get_job(job["id"])
            self.assertTrue(recovered["items"][0]["recovery_available"])
            retried = restarted.retry_job_item(job["id"], spec["id"])
            completed = self._wait_for_job(restarted, retried["id"])

        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["items"][0]["status"], "completed")
        self.assertFalse(completed["items"][0]["recovery_available"])
        self.assertEqual(completed["actual_attempted_paid_requests"], 1)
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(validation_calls, 2)
        self.assertEqual(
            completed["items"][0]["duration_diagnostics"],
            {
                "actual_master_duration_seconds": 35.0,
                "curated_minimum_seconds": 1.0,
                "curated_maximum_seconds": 30.0,
                "intended_playback_duration_seconds": 8,
            },
        )
        metadata = add_recording.call_args.args[3]
        self.assertEqual(
            metadata["suggested_duration_limits"]["maximum_seconds"], 35.0
        )
        self.assertEqual(metadata["default_playback_duration_seconds"], 8)

    def test_unrepaired_telephone_quality_failure_keeps_measurements_and_master_reference(self):
        collection = self._single_lyria_collection()
        spec = collection["assets"][0]
        response_audio = make_wav(seconds=2.0)
        # This test mocks validation, so satisfy the capability preflight without
        # depending on FFmpeg being installed on the test host.
        self.library.ffmpeg_path = "test-ffmpeg"
        self.library.ffprobe_path = "test-ffprobe"

        class FixedMusicSource:
            def generate(self, _asset, _engine, before_request, after_response):
                before_request()
                after_response({}, response_audio)
                return {
                    "content": response_audio,
                    "filename": "retained-master.wav",
                    "source": "Controlled offline fixture",
                }

        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=FixedMusicSource(),
            request_interval=0,
        )
        initial_technical = {
            "duration_seconds": 2.0,
            "quality": {
                "status": "high_level_review",
                "peak_dbfs": -2.0,
                "rms_dbfs": -10.0,
                "clipped_fraction": 0.0,
                "sample_count": 48000,
            },
        }
        recovered_technical = {
            "duration_seconds": 2.0,
            "quality": {
                "status": "clipping",
                "peak_dbfs": -2.0,
                "rms_dbfs": -10.0,
                "clipped_fraction": 0.002,
                "sample_count": 48000,
            },
        }
        with (
            patch(
                "mystery_phone.audio_preparation.collection_manifest",
                return_value={collection["id"]: collection},
            ),
            patch.object(
                self.library,
                "validate_audio_candidate",
                side_effect=[initial_technical, recovered_technical],
            ) as validate_audio,
        ):
            job = manager.start_collection(
                collection["id"],
                max_approved_music_requests=1,
                confirm_paid_music=True,
                selected_asset_ids=[spec["id"]],
            )
            failed = self._wait_for_job(manager, job["id"])

        item = failed["items"][0]
        diagnostic = item["source_diagnostics"]
        self.assertEqual(item["status"], "needs_review")
        self.assertEqual(item["processing_stage"], "telephone_quality_validation")
        self.assertEqual(diagnostic["failed_quality_check"], "clipping")
        self.assertEqual(diagnostic["measured"]["clipped_fraction"], 0.002)
        self.assertEqual(
            diagnostic["expected"]["clipped_fraction"], "at most 0.001"
        )
        self.assertTrue(diagnostic["local_gain_recovery_attempted"])
        self.assertFalse(diagnostic["deterministic_local_recovery_possible"])
        self.assertTrue(diagnostic["human_listening_review_required"])
        self.assertFalse(diagnostic["provider_request_made_for_recovery"])
        self.assertTrue(
            (manager.root / diagnostic["master_reference"]).is_file()
        )
        self.assertEqual(validate_audio.call_count, 2)
        self.assertEqual(failed["actual_attempted_paid_requests"], 1)

    def test_interrupted_lyria_request_is_not_replayed_after_restart(self):
        collection = self._single_lyria_collection()
        spec = collection["assets"][0]
        self.library.ffmpeg_path = "ffmpeg"
        self.library.ffprobe_path = "ffprobe"
        opener = JobJournalOpener([self._lyria_response()])
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=GoogleLyriaMusicSource(opener=opener, timeout=1),
            request_interval=0,
        )
        opener.jobs_path = manager.jobs_path
        manager._launch = lambda job_id: None
        with patch(
            "mystery_phone.audio_preparation.collection_manifest",
            return_value={collection["id"]: collection},
        ):
            job = manager.start_collection(
                collection["id"],
                max_approved_music_requests=1,
                confirm_paid_music=True,
                selected_asset_ids=[spec["id"]],
            )
        with manager._lock:
            interrupted = manager._jobs[job["id"]]
            interrupted["status"] = "running"
            interrupted["actual_attempted_paid_requests"] = 1
            interrupted["items"][0].update(
                {
                    "status": "running",
                    "attempt_count": 1,
                    "paid_request_attempt_count": 1,
                    "paid_request_state": "reserved_before_request",
                }
            )
            manager._save_jobs()

        restarted = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            music_source=GoogleLyriaMusicSource(opener=opener, timeout=1),
            request_interval=0,
        )
        recovered = restarted.get_job(job["id"])
        self.assertEqual(recovered["status"], "paused")
        self.assertEqual(recovered["items"][0]["status"], "uncertain")
        self.assertEqual(recovered["expected_paid_music_requests"], 1)
        self.assertEqual(recovered["actual_attempted_paid_requests"], 1)
        self.assertEqual(opener.requests, [])

        technical = {
            "duration_seconds": 2.0,
            "quality": {"status": "valid"},
        }
        with (
            patch.object(
                self.library, "validate_audio_candidate", return_value=technical
            ),
            patch.object(
                self.library,
                "add_recording",
                return_value={"id": spec["id"]},
            ),
            patch("mystery_phone.audio_preparation._audio_is_usable", return_value=True),
        ):
            retried = restarted.retry_job_item(
                job["id"],
                spec["id"],
                additional_max_music_requests=1,
                confirm_paid_music=True,
            )
            completed = self._wait_for_job(restarted, retried["id"])

        self.assertEqual(completed["items"][0]["status"], "completed")
        self.assertEqual(completed["actual_attempted_paid_requests"], 2)
        self.assertEqual(completed["items"][0]["paid_request_attempt_count"], 2)
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(opener.journal_observations, [
            (2, "reserved_before_request", 2),
        ])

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

    def test_speech_batch_makes_one_initial_request_per_phrase_and_keeps_successes(self):
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        plan = manager.speech_batch_plan()
        job = manager.start_speech_batch(
            3, confirm_paid_synthesis=True
        )
        completed = self._wait_for_job(manager, job["id"])
        self.assertEqual(completed["status"], "awaiting_approval")
        self.assertEqual(completed["expected_provider_requests"], plan["missing"])
        self.assertEqual(completed["approved_request_budget"], 3)
        self.assertEqual(completed["actual_attempted_requests"], 3)
        self.assertEqual(completed["successful_recordings"], 3)
        self.assertEqual(completed["failed_recordings"], 0)
        self.assertEqual(completed["remaining_authorization"], 0)
        self.assertEqual(self.engine.provider_requests, 3)
        self.assertEqual(self.engine.max_attempts_used, [1, 1, 1])
        self.assertEqual(
            [item["status"] for item in completed["items"][:3]],
            ["completed"] * 3,
        )
        self.assertTrue(
            all(item["status"] == "pending" for item in completed["items"][3:])
        )

    def test_speech_batch_can_select_a_small_operator_phrase_subset(self):
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        plan = manager.speech_batch_plan()
        selected_ids = [plan["items"][1]["id"], plan["items"][3]["id"]]
        job = manager.start_speech_batch(
            2,
            confirm_paid_synthesis=True,
            phrase_ids=selected_ids,
        )
        completed = self._wait_for_job(manager, job["id"])
        self.assertEqual(completed["actual_attempted_requests"], 2)
        self.assertEqual(
            [item["asset_id"] for item in completed["items"]],
            selected_ids,
        )
        self.assertTrue(
            all(item["status"] == "completed" for item in completed["items"])
        )
        self.assertEqual(self.engine.provider_requests, 2)

    def test_speech_batch_retries_only_an_authorised_failed_phrase(self):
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
        self.assertEqual(paused["actual_attempted_requests"], 4)
        self.assertEqual(paused["successful_recordings"], 4)
        self.assertEqual(self.engine.provider_requests, 4)
        self.assertEqual(paused["items"][0]["provider_attempt_count"], 0)

        retried = manager.retry_job_item(
            job["id"],
            phrase["id"],
            additional_max_requests=1,
            confirm_paid_synthesis=True,
        )
        resumed = self._wait_for_job(manager, retried["id"])
        self.assertEqual(resumed["status"], "awaiting_approval")
        self.assertEqual(resumed["items"][0]["status"], "completed")
        self.assertEqual(resumed["approved_request_budget"], 5)
        self.assertEqual(resumed["actual_attempted_requests"], 5)
        self.assertEqual(resumed["reserved_retry_requests"], 0)
        self.assertEqual(resumed["successful_recordings"], 5)
        self.assertEqual(self.engine.provider_requests, 5)
        self.assertEqual(resumed["items"][0]["provider_attempt_count"], 1)
        self.assertEqual(self.engine.max_attempts_used, [1] * 6)

    def test_lost_speech_result_is_uncertain_and_never_retried_automatically(self):
        phrase = operator_phrase_manifest()[0]
        self.engine.fail_after_request_once = phrase["text"]
        manager = AudioPreparationManager(
            self.library,
            self.engine,
            source=FakeOpener([]),
            request_interval=0,
        )
        job = manager.start_speech_batch(
            1, confirm_paid_synthesis=True
        )
        uncertain = self._wait_for_job(manager, job["id"])
        self.assertEqual(uncertain["items"][0]["status"], "uncertain")
        self.assertEqual(uncertain["actual_attempted_requests"], 1)
        self.assertEqual(uncertain["uncertain_results"], 1)
        self.assertEqual(self.engine.provider_requests, 1)
        self.assertEqual(self.engine.synthesis_calls, 1)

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
        self.assertEqual(self.engine.provider_requests, 4)
        self.assertEqual(paused["actual_attempted_requests"], 4)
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
        self.assertEqual(final["approved_request_budget"], 8)
        self.assertEqual(final["actual_attempted_requests"], 8)
        self.assertEqual(final["remaining_authorization"], 0)
        self.assertEqual(self.engine.provider_requests, 8)
        self.assertEqual(self.engine.max_attempts_used, [1] * 8)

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

            collection_options = {
                "max_approved_music_requests": 1,
                "confirm_paid_music": True,
                "selected_asset_ids": ["test.music.lyria"],
            }
            with patch.object(
                server.preparation,
                "start_collection",
                return_value={"id": "paid-job"},
            ) as start_collection:
                request = urllib.request.Request(
                    base_url + "/api/preparations/collections/test_collection",
                    data=json.dumps(collection_options).encode("utf-8"),
                    headers={
                        **headers,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=3) as response:
                    self.assertEqual(response.status, 202)
                    self.assertEqual(json.loads(response.read()), {"id": "paid-job"})
                start_collection.assert_called_once_with(
                    "test_collection",
                    max_approved_music_requests=1,
                    confirm_paid_music=True,
                    selected_asset_ids=["test.music.lyria"],
                )

            resume_options = {
                "additional_max_music_requests": 1,
                "confirm_paid_music": True,
                "selected_asset_ids": ["test.music.lyria"],
            }
            with patch.object(
                server.preparation,
                "resume_job",
                return_value={"id": "resumed-job"},
            ) as resume_job:
                request = urllib.request.Request(
                    base_url + f"/api/preparations/jobs/{'a' * 32}/resume",
                    data=json.dumps(resume_options).encode("utf-8"),
                    headers={
                        **headers,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=3) as response:
                    self.assertEqual(response.status, 202)
                    self.assertEqual(
                        json.loads(response.read()), {"id": "resumed-job"}
                    )
                resume_job.assert_called_once_with(
                    "a" * 32,
                    additional_max_requests=0,
                    confirm_paid_synthesis=False,
                    additional_max_music_requests=1,
                    confirm_paid_music=True,
                    selected_asset_ids=["test.music.lyria"],
                )

            attribution_request = urllib.request.Request(
                base_url + "/api/attributions.csv",
                headers=headers,
            )
            with urllib.request.urlopen(attribution_request, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertTrue(
                    response.headers["Content-Type"].startswith("text/csv")
                )
                self.assertIn(b"source_title", response.read())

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
