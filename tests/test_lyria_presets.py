import hashlib
import io
import json
import math
import struct
import tempfile
import threading
import time
import unittest
import wave
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from mystery_phone import audio_library, audio_management, prepared_adventures
from mystery_phone.audio_collections import LYRIA_3_CLIP_MODEL, LYRIA_FOLEY_PRESETS
from mystery_phone.prepared_fixture import FIXTURE_ID, build_fixture_package
from mystery_phone.provider_audio import BillingUncertainTimeoutError


def _wav(sample_rate, duration_seconds, amplitude=3000):
    frame_count = round(sample_rate * duration_seconds)
    pcm = struct.pack(
        f"<{frame_count}h",
        *(
            int(amplitude * math.sin(2 * math.pi * 440 * index / sample_rate))
            for index in range(frame_count)
        ),
    )
    output = io.BytesIO()
    with wave.open(output, "wb") as recording:
        recording.setnchannels(1)
        recording.setsampwidth(2)
        recording.setframerate(sample_rate)
        recording.writeframes(pcm)
    return output.getvalue()


def _package_with_sfx_references(destination, asset_id):
    source = build_fixture_package(destination.with_name("source-fixture.zip"))
    with zipfile.ZipFile(source) as archive:
        files = {
            name: archive.read(name)
            for name in archive.namelist()
        }
    adventure = json.loads(files["adventure.json"])
    adventure["shared_assets"] = [{
        "asset_id": asset_id,
        "revision": 1,
        "purpose": "Prepared Foley anchor",
    }]
    files["adventure.json"] = json.dumps(
        adventure, ensure_ascii=False, sort_keys=True, indent=2
    ).encode("utf-8")
    files["sources/sfx-anchors.json"] = json.dumps({
        "production": {
            "sfx_anchors": [
                {"asset_id": asset_id, "anchor_id": "entry"},
                {"asset_id": asset_id, "anchor_id": "reveal"},
            ]
        }
    }, sort_keys=True).encode("utf-8")
    manifest = json.loads(files["manifest.json"])
    manifest["files"] = {
        name: hashlib.sha256(content).hexdigest()
        for name, content in sorted(files.items())
        if name != "manifest.json"
    }
    files["manifest.json"] = json.dumps(
        manifest, sort_keys=True, indent=2
    ).encode("utf-8")
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, content in sorted(files.items()):
            archive.writestr(name, content)
    return destination


class LyriaPresetTests(unittest.TestCase):
    def test_curated_catalog_has_all_39_distinct_presets_and_expected_packs(self):
        preset_ids = [preset["id"] for preset in LYRIA_FOLEY_PRESETS]
        self.assertEqual(len(preset_ids), 39)
        self.assertEqual(len(set(preset_ids)), 39)
        self.assertEqual(
            {
                pack: sum(preset["pack"] == pack for preset in LYRIA_FOLEY_PRESETS)
                for pack in ("ringtone", "christmas", "core_foley")
            },
            {"ringtone": 1, "christmas": 8, "core_foley": 30},
        )
        self.assertEqual(
            {
                category: sum(
                    preset["category"] == category
                    for preset in LYRIA_FOLEY_PRESETS
                    if preset["pack"] == "core_foley"
                )
                for category in (
                    "footsteps", "doors", "clock", "bells", "weather", "atmosphere"
                )
            },
            {
                "footsteps": 5,
                "doors": 5,
                "clock": 2,
                "bells": 3,
                "weather": 6,
                "atmosphere": 9,
            },
        )
        for preset in LYRIA_FOLEY_PRESETS:
            self.assertEqual(LYRIA_3_CLIP_MODEL, "lyria-3-clip-preview")
            self.assertIn(preset["duration_seconds"], range(3, 7))
            self.assertTrue(preset["prompt"].strip())

    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.library = audio_library.AudioLibrary(
            self.root / "audio_library", seed=False
        )
        self.library.ffmpeg_path = None
        self.library.ffprobe_path = None
        ringtone_id = "shared.ringtone.rotary_twin_bell"
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures",
            shared_asset_resolver=lambda asset_id, revision: (
                asset_id == ringtone_id and revision == 1
            ),
        )
        self.store.import_packages([
            _package_with_sfx_references(
                self.root / "fixture-with-sfx.zip", ringtone_id
            )
        ])
        self.pipeline = SimpleNamespace(
            store=self.store,
            ffmpeg_path="offline-ffmpeg",
            _telephone_derivative=self._validate_telephone_audio,
        )
        options = {
            "audio_library_management_enabled": True,
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": True,
            "gemini_api_key": "offline-test-key",
        }
        self.server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            audio_management.AudioLibraryManagementHandler,
            self.library,
            SimpleNamespace(),
            options,
            trusted_proxy_ip="127.0.0.1",
            batch_producer=self.pipeline,
        )
        self.server_thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.server_thread.start()
        self.addCleanup(self._stop_server)
        host, port = self.server.server_address
        self.base_url = f"http://{host}:{port}"
        self.ingress_path = "/api/hassio_ingress/" + ("a" * 24)

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=3)

    def _validate_telephone_audio(self, content):
        technical = self.library.validate_audio_candidate(
            content,
            "lyria-generated.wav",
            telephone_gain_db=0.0,
        )
        return b"", {
            **technical["quality"],
            "status": "valid",
            "telephone_gain_db": 0.0,
        }

    def _request(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(
            self.base_url + self.ingress_path + path,
            data=data,
            method=method,
            headers={
                "X-Ingress-Path": self.ingress_path,
                **({"Content-Type": "application/json"} if data is not None else {}),
            },
        )
        try:
            with urlopen(request, timeout=3) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def _wait_for_job(self, job_id):
        endpoint = f"/api/audio-library/generate-presets/jobs/{job_id}"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status, content = self._request("GET", endpoint)
            self.assertEqual(status, 200)
            job = json.loads(content)
            if job["status"] not in {"queued", "running"}:
                return job
            time.sleep(0.01)
        self.fail("Lyria preset job did not finish within the offline test limit.")

    def _post_preset(self, preset_id):
        return self._request(
            "POST",
            "/api/audio-library/generate-presets",
            {
                "preset_id": preset_id,
                "approve_paid_spend": True,
                "max_requests": 1,
            },
        )

    def test_uncertain_retry_skips_existing_assets_without_regenerating_them(self):
        manager = self.server.lyria_presets
        existing_id = "shared.ringtone.rotary_twin_bell"
        uncertain_id = "christmas.sfx.festive_chime_swell"
        existing_preset = audio_management.LYRIA_PRESET_BY_ID[existing_id]
        self.library.add_recording(
            existing_id,
            _wav(8000, 3),
            f"{existing_id}.wav",
            manager._asset_metadata(existing_preset),
            approval_status="approved",
        )
        self.server.lyria_presets._save_journal({
            "schema_version": 1,
            "presets": {
                uncertain_id: {
                    "status": "billing_uncertain",
                    "job_id": "3" * 32,
                    "request_count": 1,
                    "max_requests": 1,
                }
            },
        })
        body = {
            "preset_ids": [existing_id, uncertain_id],
            "approve_paid_spend": True,
            "max_requests": 1,
            "regenerate": False,
            "retry_billing_uncertain": True,
        }

        with patch("mystery_phone.audio_management.threading.Thread") as thread:
            job = manager.start(body)

        self.assertEqual(job["status"], "queued")
        self.assertEqual(
            [item["status"] for item in job["items"]],
            ["skipped_existing", "pending"],
        )
        self.assertEqual(job["estimated_cost_usd"], 0.04)
        worker_args = thread.call_args.kwargs["args"]
        self.assertEqual(worker_args[1], [uncertain_id])
        self.assertEqual(worker_args[2], [])
        self.assertFalse(worker_args[3])
        self.assertTrue(worker_args[4])

    def test_generation_requires_explicit_approval_and_request_ceiling(self):
        base = {
            "preset_id": "shared.ringtone.rotary_twin_bell",
            "max_requests": 1,
        }
        status, content = self._request(
            "POST", "/api/audio-library/generate-presets", base
        )
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(content)["code"], "spend_approval_required")

        status, content = self._request(
            "POST",
            "/api/audio-library/generate-presets",
            {
                "pack": "core_foley",
                "approve_paid_spend": True,
                "max_requests": 1,
            },
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(content)["code"], "max_requests_exceeded")

        status, content = self._request(
            "POST",
            "/api/audio-library/generate-presets",
            {
                "pack": [],
                "approve_paid_spend": True,
                "max_requests": 1,
            },
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(content)["code"], "preset_pack_invalid")

        for gate in (
            "audio_production_enabled",
            "batch_audio_execution_enabled",
        ):
            original = self.server.options[gate]
            self.server.options[gate] = False
            try:
                status, content = self._request(
                    "POST",
                    "/api/audio-library/generate-presets",
                    {**base, "approve_paid_spend": True},
                )
                self.assertEqual(status, 409)
                self.assertEqual(
                    json.loads(content)["code"], "provider_execution_disabled"
                )
            finally:
                self.server.options[gate] = original

    def test_generation_converts_and_saves_approved_ringtone_and_usage(self):
        status, _ = self._request("GET", "/api/boomyers/ringtone.wav")
        self.assertEqual(status, 404)

        status, content = self._request(
            "GET", "/api/audio-library/lyria-presets"
        )
        self.assertEqual(status, 200)
        initial_catalog = json.loads(content)
        self.assertEqual(initial_catalog["estimated_request_count"], 39)
        self.assertEqual(initial_catalog["estimated_cost_usd"], 1.56)
        self.assertEqual(
            initial_catalog["packs"]["ringtone"]["estimated_cost_usd"], 0.04
        )
        self.assertEqual(
            initial_catalog["packs"]["christmas"]["estimated_cost_usd"], 0.32
        )
        self.assertEqual(
            initial_catalog["packs"]["core_foley"]["estimated_cost_usd"], 1.2
        )

        original_wav = _wav(24000, 3)
        converter_calls = []

        def fake_ffmpeg(command, **kwargs):
            source = Path(command[command.index("-i") + 1])
            destination = Path(command[-1])
            converter_calls.append(command)
            audio_library.AudioLibrary._wav_to_telephone(
                source, destination, 0.0
            )
            return SimpleNamespace(returncode=0)

        with (
            patch.object(
                audio_management.GeminiAudioProvider,
                "generate_music",
                return_value=original_wav,
            ) as provider,
            patch("mystery_phone.audio_management.subprocess.run", side_effect=fake_ffmpeg),
        ):
            status, content = self._post_preset(
                "shared.ringtone.rotary_twin_bell"
            )
            self.assertIn(status, {200, 202})
            job = self._wait_for_job(json.loads(content)["job_id"])

        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(job["request_count"], 1)
        provider.assert_called_once()
        self.assertEqual(len(converter_calls), 1)

        asset = self.library.get_asset("shared.ringtone.rotary_twin_bell")
        self.assertIsNotNone(asset)
        self.assertEqual(asset["technical_metadata"]["approval_status"], "approved")
        self.assertIs(asset["owner_supplied"], False)
        self.assertEqual(
            asset["licence"],
            "Generated via Google Lyria 3 for private BooMyers Manor playback",
        )
        telephone = self.library.read_audio(
            "shared.ringtone.rotary_twin_bell",
            kind="telephone",
            revision=asset["revision"],
        )
        with wave.open(io.BytesIO(telephone), "rb") as recording:
            self.assertEqual(recording.getnchannels(), 1)
            self.assertEqual(recording.getsampwidth(), 2)
            self.assertEqual(recording.getframerate(), 8000)
            self.assertGreater(recording.getnframes(), 0)

        status, content = self._request("GET", "/api/boomyers/ringtone.wav")
        self.assertEqual(status, 200)
        self.assertEqual(content, telephone)

        usage = self.store.asset_usage_counts()["shared.ringtone.rotary_twin_bell"]
        self.assertEqual(usage["usage_count"], 3)
        self.assertEqual(usage["used_in_adventures"], [FIXTURE_ID])
        status, content = self._request("GET", "/api/audio-library/recordings")
        self.assertEqual(status, 200)
        recording = next(
            item for item in json.loads(content)
            if item["id"] == "shared.ringtone.rotary_twin_bell"
        )
        self.assertEqual(recording["usage_count"], 3)
        self.assertEqual(recording["used_in_adventures"], [FIXTURE_ID])

        status, content = self._request(
            "GET", "/api/audio-library/lyria-presets"
        )
        self.assertEqual(status, 200)
        catalog = json.loads(content)
        self.assertEqual(catalog["model"], LYRIA_3_CLIP_MODEL)
        self.assertEqual(
            {
                pack: len(catalog["packs"][pack]["presets"])
                for pack in ("ringtone", "christmas", "core_foley")
            },
            {"ringtone": 1, "christmas": 8, "core_foley": 30},
        )
        generated = catalog["packs"]["ringtone"]["presets"][0]
        self.assertTrue(generated["generated"])
        self.assertTrue(generated["approved"])
        self.assertEqual(generated["estimated_request_count"], 0)

    def test_rounded_duration_clips_save_normalized_telephone_wav(self):
        preset_ids = [
            "shared.ringtone.rotary_twin_bell",
            "christmas.sfx.festive_chime_swell",
        ]
        output_durations = [2.99, 3.02]
        generated_inputs = []
        saved_assets = {}
        source_wav = _wav(24000, 3)
        manager = self.server.lyria_presets
        original_save_asset = manager._save_asset

        def fake_ffmpeg(command, **kwargs):
            duration = output_durations[len(generated_inputs)]
            destination = Path(command[-1])
            destination.write_bytes(_wav(8000, duration))
            generated_inputs.append(duration)
            return SimpleNamespace(returncode=0)

        def normalize_telephone(content):
            with wave.open(io.BytesIO(content), "rb") as recording:
                duration = recording.getnframes() / recording.getframerate()
            telephone_wav = _wav(8000, duration, amplitude=4500)
            return telephone_wav, {
                "status": "valid",
                "telephone_gain_db": -12.0,
            }

        def capture_save_asset(
            preset_id, content, preset, quality, telephone_gain_db=0.0
        ):
            saved_assets[preset_id] = (content, telephone_gain_db)
            return original_save_asset(
                preset_id,
                content,
                preset,
                quality,
                telephone_gain_db=telephone_gain_db,
            )

        self.pipeline._telephone_derivative = normalize_telephone
        with (
            patch.object(
                audio_management.GeminiAudioProvider,
                "generate_music",
                return_value=source_wav,
            ) as provider,
            patch(
                "mystery_phone.audio_management.subprocess.run",
                side_effect=fake_ffmpeg,
            ),
            patch.object(
                manager, "_save_asset", side_effect=capture_save_asset
            ),
        ):
            status, content = self._request(
                "POST",
                "/api/audio-library/generate-presets",
                {
                    "preset_ids": preset_ids,
                    "approve_paid_spend": True,
                    "max_requests": 2,
                },
            )
            self.assertIn(status, {200, 202})
            job = self._wait_for_job(json.loads(content)["job_id"])

        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(generated_inputs, output_durations)
        self.assertEqual(set(saved_assets), set(preset_ids))
        for preset_id, duration in zip(preset_ids, output_durations):
            self.assertEqual(
                saved_assets[preset_id],
                (_wav(8000, duration, amplitude=4500), 0.0),
            )
            limits = manager._asset_metadata(
                audio_management.LYRIA_PRESET_BY_ID[preset_id]
            )["suggested_duration_limits"]
            self.assertEqual(limits, {
                "minimum_seconds": 2.0,
                "maximum_seconds": 4.0,
            })
        self.assertEqual(provider.call_count, 2)

    def test_saved_provider_audio_recovers_locally_after_ffmpeg_failure(self):
        source_wav = _wav(24000, 3)
        ffmpeg_calls = []

        def fail_then_convert(command, **kwargs):
            ffmpeg_calls.append(command)
            if len(ffmpeg_calls) == 1:
                return SimpleNamespace(returncode=1)
            source = Path(command[command.index("-i") + 1])
            destination = Path(command[-1])
            audio_library.AudioLibrary._wav_to_telephone(
                source, destination, 0.0
            )
            return SimpleNamespace(returncode=0)

        with (
            patch.object(
                audio_management.GeminiAudioProvider,
                "generate_music",
                return_value=source_wav,
            ) as provider,
            patch(
                "mystery_phone.audio_management.subprocess.run",
                side_effect=fail_then_convert,
            ),
        ):
            status, content = self._post_preset("christmas.sfx.sleigh_bells")
            self.assertIn(status, {200, 202})
            first_job = self._wait_for_job(json.loads(content)["job_id"])
            self.assertEqual(first_job["status"], "recoverable")
            self.assertEqual(first_job["request_count"], 1)
            status, report = self._request(
                "GET",
                f"/api/audio-library/generate-presets/jobs/{first_job['job_id']}/report",
            )
            self.assertEqual(status, 200)
            self.assertIn(b"Failure code: ffmpeg_conversion_failed", report)

            status, content = self._post_preset("christmas.sfx.sleigh_bells")
            self.assertIn(status, {200, 202})
            recovered_job = self._wait_for_job(json.loads(content)["job_id"])
            self.assertEqual(recovered_job["status"], "completed")
            self.assertEqual(recovered_job["request_count"], 0)
            provider.assert_called_once()

        self.assertIsNotNone(self.library.get_asset("christmas.sfx.sleigh_bells"))
        self.assertEqual(len(ffmpeg_calls), 2)

    def test_catalog_refresh_does_not_mark_an_active_request_uncertain(self):
        started = threading.Event()
        release = threading.Event()
        source_wav = _wav(24000, 3)

        def wait_for_approval(*args, **kwargs):
            started.set()
            if not release.wait(5):
                raise TimeoutError("offline test release timed out")
            return source_wav

        def fake_ffmpeg(command, **kwargs):
            source = Path(command[command.index("-i") + 1])
            destination = Path(command[-1])
            audio_library.AudioLibrary._wav_to_telephone(
                source, destination, 0.0
            )
            return SimpleNamespace(returncode=0)

        try:
            with (
                patch.object(
                    audio_management.GeminiAudioProvider,
                    "generate_music",
                    side_effect=wait_for_approval,
                ),
                patch(
                    "mystery_phone.audio_management.subprocess.run",
                    side_effect=fake_ffmpeg,
                ),
            ):
                status, content = self._post_preset(
                    "christmas.sfx.sleigh_bells"
                )
                self.assertIn(status, {200, 202})
                job_id = json.loads(content)["job_id"]
                self.assertTrue(started.wait(3))
                status, _ = self._request(
                    "GET", "/api/audio-library/lyria-presets"
                )
                self.assertEqual(status, 200)
                journal = self.server.lyria_presets._load_journal()
                self.assertEqual(
                    journal["presets"]["christmas.sfx.sleigh_bells"]["status"],
                    "in_flight",
                )
                release.set()
                self.assertEqual(
                    self._wait_for_job(job_id)["status"], "completed"
                )
        finally:
            release.set()

    def test_recovery_reports_only_the_journal_entries_it_changes(self):
        first_job = "1" * 32
        untouched_job = "2" * 32
        self.server.lyria_presets._save_journal({
            "schema_version": 1,
            "presets": {
                "christmas.sfx.sleigh_bells": {
                    "status": "in_flight",
                    "job_id": first_job,
                },
                "christmas.sfx.deep_snow_footsteps": {
                    "status": "billing_uncertain",
                    "job_id": untouched_job,
                },
            },
        })

        journal = self.server.lyria_presets._recover_interrupted_requests()

        self.assertEqual(
            journal["presets"]["christmas.sfx.sleigh_bells"]["status"],
            "billing_uncertain",
        )
        self.assertTrue(
            self.server.lyria_presets._job_report_path(first_job).is_file()
        )
        self.assertFalse(
            self.server.lyria_presets._job_report_path(untouched_job).exists()
        )

    def test_sound_archive_displays_usage_and_uses_themed_sort_choices(self):
        repository_root = Path(__file__).resolve().parents[1]
        html = (repository_root / "mystery_phone" / "audio_library.html").read_text(
            encoding="utf-8"
        )
        javascript = (repository_root / "mystery_phone" / "audio_library.js").read_text(
            encoding="utf-8"
        )
        self.assertIn('id="asset-usage"', html)
        self.assertIn('id="usage-sort-trigger"', html)
        self.assertIn("Used ${asset.usage_count || 0} times", javascript)
        self.assertIn("Least used first", javascript)
        self.assertIn("Most used first", javascript)
        self.assertIn('["title", "Title"]', javascript)
        self.assertIn("installCustomSelectors", javascript)
        dashboard = (
            repository_root / "mystery_phone" / "boomyers.js"
        ).read_text(encoding="utf-8")
        for label in (
            "Generate Real Sound Effects (Lyria 3)",
            "Generate Vintage Ringtone + Christmas Pack (9 clips)",
            "Generate 30-Sound Theme Foley Pack (30 clips)",
        ):
            self.assertIn(label, dashboard)
        self.assertIn("generated_count || 0", dashboard)
        self.assertIn("job.total || 0", dashboard)

    def test_billing_uncertainty_is_not_retried_automatically(self):
        with patch.object(
            audio_management.GeminiAudioProvider,
            "generate_music",
            side_effect=BillingUncertainTimeoutError(
                "provider timeout; do not retry"
            ),
        ) as provider:
            status, content = self._post_preset("christmas.sfx.sleigh_bells")
            self.assertIn(status, {200, 202})
            job = self._wait_for_job(json.loads(content)["job_id"])
            self.assertTrue(job["failure"]["billing_uncertain"], job)
            self.assertEqual(job["request_count"], 1)
            provider.assert_called_once()

            status, content = self._post_preset("christmas.sfx.sleigh_bells")
            self.assertEqual(status, 409)
            self.assertEqual(json.loads(content)["code"], "billing_uncertain")
            provider.assert_called_once()
            status, report = self._request(
                "GET",
                f"/api/audio-library/generate-presets/jobs/{job['job_id']}/report",
            )
            self.assertEqual(status, 200)
            self.assertIn(b"Billing uncertain: yes", report)


if __name__ == "__main__":
    unittest.main()
