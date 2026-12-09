import hashlib
import io
import json
import math
import struct
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from mystery_phone import audio_library, audio_management, audio_collections
from mystery_phone import prepared_adventures, prepared_fixture


FIXTURE_ID = prepared_fixture.FIXTURE_ID
RINGTONE_ID = "shared.ringtone.rotary_twin_bell"


def _wav(sample_rate, duration_seconds, amplitude=3000, frequency=440):
    frame_count = round(sample_rate * duration_seconds)
    pcm = struct.pack(
        f"<{frame_count}h",
        *(
            int(amplitude * math.sin(2 * math.pi * frequency * index / sample_rate))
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
    source = prepared_fixture.build_fixture_package(
        destination.with_name("source-fixture.zip")
    )
    import zipfile

    with zipfile.ZipFile(source) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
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


class OfflineFoleyTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.used_asset_id = audio_library.OFFLINE_FOLEY_VARIANTS[0]["id"]
        self.library = audio_library.AudioLibrary(
            self.root / "audio_library",
            seed=False,
        )
        self.library.ffmpeg_path = None
        self.library.ffprobe_path = None
        variant = audio_library.OFFLINE_FOLEY_BY_ID[self.used_asset_id]
        self.library.add_recording(
            self.used_asset_id,
            audio_library.generate_offline_foley_wav(self.used_asset_id),
            f"{self.used_asset_id}.wav",
            audio_library._offline_foley_metadata(variant),
        )
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures",
            shared_asset_resolver=lambda asset_id, revision: (
                asset_id == self.used_asset_id and revision == 1
            ),
        )
        self.store.import_packages([
            _package_with_sfx_references(
                self.root / "fixture-with-sfx.zip",
                self.used_asset_id,
            )
        ])
        self.pipeline = SimpleNamespace(
            store=self.store,
            ffmpeg_path=None,
        )
        options = {"audio_library_management_enabled": True}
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
            target=self.server.serve_forever,
            daemon=True,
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
                return response.status, response.read(), response.headers
        except HTTPError as error:
            return error.code, error.read(), error.headers

    @staticmethod
    def _read_wav(content):
        with wave.open(io.BytesIO(content), "rb") as recording:
            parameters = recording.getparams()
            samples = [
                value[0]
                for value in struct.iter_unpack("<h", recording.readframes(-1))
            ]
        return parameters, samples

    @staticmethod
    def _rms(samples):
        if not samples:
            return 0.0
        return math.sqrt(sum(sample * sample for sample in samples) / len(samples))

    def test_ringtone_endpoint_serves_unclipped_physical_model_wav_without_library_lookup(self):
        with patch.object(self.library, "get_asset") as get_asset:
            status, content, headers = self._request(
                "GET",
                "/api/boomyers/ringtone.wav",
            )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "audio/wav")
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        get_asset.assert_not_called()
        parameters, samples = self._read_wav(content)
        self.assertEqual(parameters.nchannels, 1)
        self.assertEqual(parameters.sampwidth, 2)
        self.assertEqual(parameters.framerate, 8000)
        self.assertEqual(parameters.comptype, "NONE")
        self.assertEqual(parameters.nframes, 24000)
        self.assertNotEqual(content, _wav(8000, 3.0))
        self.assertEqual(samples[0], 0)
        self.assertEqual(samples[-1], 0)
        self.assertLess(max(abs(sample) for sample in samples), 32767)
        self.assertGreater(
            self._rms(samples[:3200]),
            self._rms(samples[3200:4800]),
        )
        self.assertGreater(
            self._rms(samples[4800:8000]),
            self._rms(samples[8000:]),
        )

    def test_all_32_offline_foley_variants_are_valid_and_fade_cleanly(self):
        variants = audio_library.OFFLINE_FOLEY_VARIANTS
        self.assertEqual(len(variants), 32)
        self.assertEqual(
            {
                category: sum(item["category"] == category for item in variants)
                for category in (
                    "footsteps",
                    "doors",
                    "bells_clocks",
                    "weather_outdoors",
                    "atmosphere_props",
                )
            },
            {
                "footsteps": 5,
                "doors": 5,
                "bells_clocks": 6,
                "weather_outdoors": 6,
                "atmosphere_props": 10,
            },
        )
        self.assertEqual(
            len({item["id"] for item in variants}),
            32,
        )
        content_hashes = set()
        with tempfile.TemporaryDirectory() as directory:
            for variant in variants:
                with self.subTest(asset_id=variant["id"]):
                    content = audio_library.generate_offline_foley_wav(
                        variant["id"]
                    )
                    content_hashes.add(hashlib.sha256(content).hexdigest())
                    parameters, samples = self._read_wav(content)
                    self.assertEqual(parameters.nchannels, 1)
                    self.assertEqual(parameters.sampwidth, 2)
                    self.assertEqual(parameters.framerate, 8000)
                    self.assertEqual(parameters.comptype, "NONE")
                    self.assertEqual(
                        parameters.nframes,
                        round(variant["duration_seconds"] * 8000),
                    )
                    self.assertEqual(samples[0], 0)
                    self.assertEqual(samples[-1], 0)
                    self.assertGreater(len(set(samples)), 100)
                    self.assertGreater(max(abs(sample) for sample in samples), 64)
                    self.assertLess(max(abs(sample) for sample in samples), 32760)
                    self.assertLess(
                        self._rms(samples[:240]),
                        self._rms(samples[240:480]),
                    )
                    self.assertLess(
                        self._rms(samples[-640:]),
                        self._rms(samples[-1280:-640]),
                    )
                    candidate = Path(directory) / "candidate.wav"
                    candidate.write_bytes(content)
                    self.assertEqual(
                        audio_library.AudioLibrary._inspect_telephone(candidate)[
                            "status"
                        ],
                        "valid",
                    )
        self.assertEqual(len(content_hashes), 32)

    def test_countable_bell_and_clock_starters_remain_single_clean_impacts(self):
        self.assertEqual(
            audio_library.OFFLINE_FOLEY_BY_ID[
                "core_foley.sfx.grandfather_clock_chime"
            ]["event_count"],
            1,
        )
        for asset_id in (
            "shared.knocks",
            "shared.bell.clear",
            "shared.clock.chime",
            "shared.puzzle.knock.single",
            "shared.puzzle.bell.single",
            "shared.puzzle.clock.single",
        ):
            with self.subTest(asset_id=asset_id):
                samples = audio_library._procedural_samples(asset_id)
                self.assertEqual(samples[0], 0)
                self.assertEqual(samples[-1], 0)
                self.assertGreater(len(set(samples)), 100)
                self.assertLess(max(abs(sample) for sample in samples), 32768)

    def test_existing_unedited_system_assets_upgrade_and_owner_uploads_are_preserved(self):
        root = self.root / "upgrade_library"
        library = audio_library.AudioLibrary(root, seed=False)
        library.ffmpeg_path = None
        library.ffprobe_path = None
        sleigh_id = "christmas.sfx.sleigh_bells"
        sleigh_variant = audio_library.OFFLINE_FOLEY_BY_ID[sleigh_id]
        library.add_recording(
            sleigh_id,
            _wav(8000, 4.0),
            "old-sleigh.wav",
            audio_library._offline_foley_metadata(sleigh_variant),
        )
        library.add_recording(
            RINGTONE_ID,
            _wav(8000, 3.0),
            "old-ringtone.wav",
            audio_library._offline_ringtone_metadata(),
        )
        starter_id = "shared.bell.clear"
        starter_metadata = dict(
            next(
                seed
                for seed in audio_library._STARTER_ASSETS
                if seed["id"] == starter_id
            )
        )
        starter_metadata.update({
            "source": "Bundled original procedural recording",
            "attribution": "Generated by the original starter renderer.",
            "licence": "Original procedural sound.",
            "owner_supplied": False,
        })
        library.add_recording(
            starter_id,
            _wav(8000, 1.1),
            "old-clear-bell.wav",
            starter_metadata,
        )
        protected_starter_id = "shared.clock.chime"
        protected_metadata = dict(
            next(
                seed
                for seed in audio_library._STARTER_ASSETS
                if seed["id"] == protected_starter_id
            )
        )
        protected_metadata.update({
            "source": "Owner upload",
            "attribution": "Owner supplied.",
            "licence": "Owner supplied; verify distribution rights.",
            "owner_supplied": True,
        })
        library.add_recording(
            protected_starter_id,
            _wav(8000, 1.1, amplitude=2800, frequency=615),
            "owner-clock.wav",
            protected_metadata,
        )
        custom_id = "core_foley.sfx.heavy_oak_door"
        custom_metadata = audio_library._offline_foley_metadata(
            audio_library.OFFLINE_FOLEY_BY_ID[custom_id]
        )
        custom_metadata.update({
            "owner_supplied": True,
            "source": "Owner upload",
            "licence": "Owner supplied; verify distribution rights.",
        })
        library.add_recording(
            custom_id,
            _wav(8000, 2.0, amplitude=2500, frequency=710),
            "owner-custom.wav",
            custom_metadata,
        )
        old_sleigh_hash = library.get_asset(sleigh_id)["content_sha256"]
        old_ring_hash = library.get_asset(RINGTONE_ID)["content_sha256"]
        old_starter_hash = library.get_asset(starter_id)["content_sha256"]
        protected_starter_hash = library.get_asset(
            protected_starter_id
        )["content_sha256"]
        custom_hash = library.get_asset(custom_id)["content_sha256"]

        with patch("mystery_phone.audio_library.shutil.which", return_value=None):
            upgraded = audio_library.AudioLibrary(root, seed=True)

        self.assertEqual(len(upgraded.list_assets()), len(upgraded._catalog()["assets"]))
        self.assertEqual(
            upgraded.get_asset(sleigh_id)["revision"],
            2,
        )
        self.assertNotEqual(
            upgraded.get_asset(sleigh_id)["content_sha256"],
            old_sleigh_hash,
        )
        self.assertEqual(upgraded.get_asset(starter_id)["revision"], 2)
        self.assertNotEqual(
            upgraded.get_asset(starter_id)["content_sha256"],
            old_starter_hash,
        )
        self.assertEqual(
            upgraded.get_asset(starter_id)["fade_preferences"],
            {"in_seconds": 0.03, "out_seconds": 0.08},
        )
        self.assertEqual(
            upgraded.get_asset(starter_id)["source"],
            "BooMyers offline procedural acoustic Foley generator",
        )
        self.assertEqual(
            upgraded.get_asset(protected_starter_id)["content_sha256"],
            protected_starter_hash,
        )
        self.assertIs(
            upgraded.get_asset(protected_starter_id)["owner_supplied"],
            True,
        )
        self.assertIs(
            upgraded.get_asset(sleigh_id)["owner_supplied"],
            False,
        )
        self.assertEqual(
            upgraded.get_asset(RINGTONE_ID)["revision"],
            2,
        )
        self.assertNotEqual(
            upgraded.get_asset(RINGTONE_ID)["content_sha256"],
            old_ring_hash,
        )
        self.assertEqual(
            upgraded.get_asset(custom_id)["content_sha256"],
            custom_hash,
        )
        self.assertIs(upgraded.get_asset(custom_id)["owner_supplied"], True)
        self.assertTrue(
            all(
                upgraded.get_asset(variant["id"]) is not None
                for variant in audio_library.OFFLINE_FOLEY_VARIANTS
            )
        )

        owner_ring_root = self.root / "owner_ring_library"
        owner_ring_library = audio_library.AudioLibrary(
            owner_ring_root,
            seed=False,
        )
        owner_ring_metadata = audio_library._offline_ringtone_metadata()
        owner_ring_metadata.update({
            "owner_supplied": True,
            "source": "Owner upload",
            "licence": "Owner supplied; verify distribution rights.",
        })
        owner_ring_content = _wav(8000, 3.0, amplitude=2800, frequency=690)
        owner_ring_library.add_recording(
            RINGTONE_ID,
            owner_ring_content,
            "owner-ringtone.wav",
            owner_ring_metadata,
        )
        owner_ring_hash = owner_ring_library.get_asset(RINGTONE_ID)[
            "content_sha256"
        ]
        with patch("mystery_phone.audio_library.shutil.which", return_value=None):
            owner_ring_upgraded = audio_library.AudioLibrary(
                owner_ring_root,
                seed=True,
            )
        self.assertEqual(
            owner_ring_upgraded.get_asset(RINGTONE_ID)["content_sha256"],
            owner_ring_hash,
        )
        self.assertIs(
            owner_ring_upgraded.get_asset(RINGTONE_ID)["owner_supplied"],
            True,
        )

    def test_system_ringtone_is_removed_from_archive_and_paid_foley_api_is_disabled(self):
        self.library.add_recording(
            RINGTONE_ID,
            _wav(8000, 3.0),
            "legacy-ringtone.wav",
            audio_library._offline_ringtone_metadata(),
        )
        status, content, _ = self._request(
            "GET",
            "/api/audio-library/recordings",
        )
        self.assertEqual(status, 200)
        self.assertNotIn(
            RINGTONE_ID,
            {asset["id"] for asset in json.loads(content)},
        )
        status, _, _ = self._request(
            "GET",
            f"/api/assets/{RINGTONE_ID}",
        )
        self.assertEqual(status, 404)

        with patch.object(
            audio_management.GeminiAudioProvider,
            "generate_music",
            side_effect=AssertionError("Lyria Foley generation must not run"),
        ) as provider:
            status, content, _ = self._request(
                "POST",
                "/api/audio-library/generate-presets",
                {
                    "preset_id": RINGTONE_ID,
                    "approve_paid_spend": True,
                    "max_requests": 1,
                },
            )
        self.assertEqual(status, 410)
        self.assertEqual(
            json.loads(content)["code"],
            "paid_foley_generation_removed",
        )
        provider.assert_not_called()
        status, _, _ = self._request("GET", "/api/audio-library/lyria-presets")
        self.assertEqual(status, 404)
        self.assertEqual(audio_collections.LYRIA_FOLEY_PRESETS, ())
        self.assertEqual(audio_collections.LYRIA_3_CLIP_MODEL, "lyria-3-clip-preview")

    def test_owner_supplied_ringtone_remains_visible_in_archive(self):
        owner_library = audio_library.AudioLibrary(
            self.root / "owner_archive_library",
            seed=False,
        )
        owner_library.ffmpeg_path = None
        owner_library.ffprobe_path = None
        owner_metadata = audio_library._offline_ringtone_metadata()
        owner_metadata.update({
            "owner_supplied": True,
            "source": "Owner upload",
            "licence": "Owner supplied; verify distribution rights.",
        })
        owner_library.add_recording(
            RINGTONE_ID,
            _wav(8000, 3.0, amplitude=2800, frequency=690),
            "owner-ringtone.wav",
            owner_metadata,
        )
        old_library = self.server.library
        old_manager_library = self.server.lyria_presets.library
        self.server.library = owner_library
        self.server.lyria_presets.library = owner_library
        try:
            status, content, _ = self._request(
                "GET",
                "/api/audio-library/recordings",
            )
        finally:
            self.server.library = old_library
            self.server.lyria_presets.library = old_manager_library
        self.assertEqual(status, 200)
        self.assertIn(
            RINGTONE_ID,
            {asset["id"] for asset in json.loads(content)},
        )

    def test_archive_usage_counters_and_usage_sorting_remain_available(self):
        status, content, _ = self._request(
            "GET",
            "/api/audio-library/recordings",
        )
        self.assertEqual(status, 200)
        recording = next(
            item
            for item in json.loads(content)
            if item["id"] == self.used_asset_id
        )
        usage = self.store.asset_usage_counts()[self.used_asset_id]
        self.assertEqual(recording["usage_count"], usage["usage_count"])
        self.assertEqual(recording["used_in_adventures"], [FIXTURE_ID])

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


if __name__ == "__main__":
    unittest.main()
