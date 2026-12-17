import io
import json
import math
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from types import SimpleNamespace
from unittest.mock import patch

from mystery_phone import audio_library, creative_resources, prepared_adventures
from mystery_phone.audio_management import create_server
from mystery_phone.batch_producer import BatchProductionError, BatchProducer
from mystery_phone.provider_audio import (
    AudioProviderClient,
    BillingUncertainTimeoutError,
    ElevenLabsSfxProvider,
    ProviderAudioError,
    _NoRedirect,
)


TEST_FFMPEG = "sfx-batch-test-ffmpeg"
_ORIGINAL_SUBPROCESS_RUN = subprocess.run


def _master_wav_bytes(amplitude=4200, duration=1.0):
    sample_rate = 48000
    frames = round(sample_rate * duration)
    samples = bytearray(frames * 4)
    for index in range(frames):
        sample = int(
            amplitude * math.sin(2 * math.pi * 440 * index / sample_rate)
        )
        struct.pack_into("<hh", samples, index * 4, sample, sample)
    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(2)
        target.setsampwidth(2)
        target.setframerate(sample_rate)
        target.writeframes(samples)
    return stream.getvalue()


def _clipped_master_wav_bytes(duration=1.0):
    sample_rate = 48000
    frames = round(sample_rate * duration)
    sample = struct.pack("<hh", 32767, 32767)
    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(2)
        target.setsampwidth(2)
        target.setframerate(sample_rate)
        target.writeframes(sample * frames)
    return stream.getvalue()


class FakeResponse:
    def __init__(self, url, body, headers=None, status=200):
        self.url = url
        self.body = body
        self.headers = headers or {"Content-Length": str(len(body))}
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def geturl(self):
        return self.url

    def getcode(self):
        return self.status

    def read(self, maximum):
        return self.body[:maximum]


class FakeOpener:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.timeouts = []

    def open(self, request, timeout):
        self.requests.append(request)
        self.timeouts.append(timeout)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class SoundEffectsBatchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="sfx-batch-test-"
        )
        self.root = Path(self.temporary.name)
        self.library = audio_library.AudioLibrary(
            self.root / "archive",
            low_space_min_bytes=0,
            seed=False,
        )
        self.library.ffmpeg_path = TEST_FFMPEG
        self.library.ffprobe_path = None
        self.ffmpeg_output_duration = None
        self.ffmpeg_master_command = None
        self.options = {
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": True,
            "elevenlabs_api_key": "test-elevenlabs-key",
            "gemini_request_timeout_seconds": 90,
            "silent_test_mode": False,
        }
        self.producer = BatchProducer(
            self.library,
            self.root / "data",
            options=self.options,
            ffmpeg_path=TEST_FFMPEG,
        )
        self.ffmpeg_patch = patch(
            "mystery_phone.batch_producer.subprocess.run",
            side_effect=self._run_test_ffmpeg,
        )
        self.ffmpeg_patch.start()
        self.addCleanup(self.ffmpeg_patch.stop)
        self.addCleanup(self.temporary.cleanup)

    def _run_test_ffmpeg(self, command, **kwargs):
        if not command or command[0] != TEST_FFMPEG:
            return _ORIGINAL_SUBPROCESS_RUN(command, **kwargs)
        destination = Path(command[-1])
        output_rate = command[command.index("-ar") + 1]
        if output_rate == "48000":
            self.ffmpeg_master_command = command
            source = Path(command[command.index("-i") + 1])
            if source.read_bytes() == b"not an MP3":
                return SimpleNamespace(returncode=1)
            duration = (
                1.0
                if self.ffmpeg_output_duration is None
                else self.ffmpeg_output_duration
            )
            destination.write_bytes(_master_wav_bytes(duration=duration))
        else:
            source = Path(command[command.index("-i") + 1])
            gain = 0.0
            if "-af" in command and "volume=" in command[command.index("-af") + 1]:
                gain = float(
                    command[command.index("-af") + 1]
                    .split("volume=", 1)[1]
                    .split("dB", 1)[0]
                )
            audio_library.AudioLibrary._wav_to_telephone(
                source,
                destination,
                gain,
            )
        return SimpleNamespace(returncode=0)

    @staticmethod
    def _effect(**changes):
        effect = {
            "slug": "wind_loop",
            "title": "Wind Loop",
            "category": "ambience",
            "prompt": "A steady wind moving through a quiet forest.",
            "theme_scope": "generic",
            "duration_seconds": None,
            "loop": True,
            "prompt_influence": 0.35,
            "tags": ["wind", "weather"],
        }
        effect.update(changes)
        return effect

    @staticmethod
    def _provider(opener):
        return ElevenLabsSfxProvider(
            opener=opener,
            api_key_provider=lambda: "test-elevenlabs-key",
            options={"gemini_request_timeout_seconds": 90},
        )

    def _wait_for_sfx(self, job_id, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.producer.get_sfx_batch_job(job_id)
            if job and job["status"] not in {"queued", "running"}:
                worker = self.producer._sfx_batch_worker
                if worker is not None:
                    worker.join(timeout=max(0, deadline - time.monotonic()))
                    if worker.is_alive():
                        self.fail(
                            f"Sound-effects job {job_id} did not finish its local cleanup."
                        )
                return self.producer.get_sfx_batch_job(job_id)
            time.sleep(0.01)
        self.fail(f"Sound-effects job {job_id} did not reach a terminal status.")

    def test_documented_sfx_report_location_matches_persisted_test_results(self):
        documentation = (
            Path(__file__).resolve().parents[1] / "AUDIO_PRODUCTION.md"
        ).read_text(encoding="utf-8")
        self.assertEqual(
            self.producer.sfx_reports_root.relative_to(self.producer.root),
            Path("test-results") / "sound-effects",
        )
        self.assertTrue(self.producer.root.samefile(self.root / "data"))
        self.assertIn("`test-results/sound-effects/`", documentation)
        self.assertNotIn("`batch_production/sfx-reports/`", documentation)

    def test_provider_builds_explicit_v3_request_and_omits_auto_duration(self):
        opener = FakeOpener(
            FakeResponse(ElevenLabsSfxProvider.ENDPOINT, b"mp3-data"),
            FakeResponse(ElevenLabsSfxProvider.ENDPOINT, b"fixed-mp3"),
        )
        provider = self._provider(opener)

        self.assertEqual(
            provider.generate_sound_effect("Wind in the trees."),
            b"mp3-data",
        )
        first = opener.requests[0]
        headers = {
            name.lower(): value for name, value in first.header_items()
        }
        first_body = json.loads(first.data)
        self.assertEqual(first.full_url, (
            "https://api.elevenlabs.io/v1/sound-generation"
            "?output_format=mp3_44100_128"
        ))
        self.assertEqual(first.get_method(), "POST")
        self.assertEqual(headers["xi-api-key"], "test-elevenlabs-key")
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(headers["accept"], "audio/mpeg")
        self.assertEqual(first_body["model_id"], "eleven_text_to_sound_v3")
        self.assertEqual(first_body["text"], "Wind in the trees.")
        self.assertFalse(first_body["loop"])
        self.assertEqual(first_body["prompt_influence"], 0.35)
        self.assertNotIn("duration_seconds", first_body)
        self.assertEqual(opener.timeouts, [90.0])

        provider.generate_sound_effect(
            "A single bell.",
            duration_seconds=2.75,
            loop=True,
            prompt_influence=0.8,
        )
        second_body = json.loads(opener.requests[1].data)
        self.assertEqual(second_body["model_id"], "eleven_text_to_sound_v3")
        self.assertEqual(second_body["duration_seconds"], 2.75)
        self.assertTrue(second_body["loop"])
        self.assertEqual(second_body["prompt_influence"], 0.8)
        for invalid_duration in (0.49, 30.01):
            with self.subTest(duration=invalid_duration):
                with self.assertRaises(ProviderAudioError) as raised:
                    provider.generate_sound_effect(
                        "A duration boundary check.",
                        duration_seconds=invalid_duration,
                    )
                self.assertEqual(raised.exception.code, "invalid_duration")
        self.assertEqual(len(opener.requests), 2)

        default_provider = ElevenLabsSfxProvider(
            api_key_provider=lambda: "test-elevenlabs-key",
            options={"gemini_request_timeout_seconds": 90},
        )
        self.assertTrue(any(
            isinstance(handler, _NoRedirect)
            for handler in default_provider.opener.handlers
        ))
        self.assertIsNone(
            _NoRedirect().redirect_request(
                first,
                None,
                302,
                "Found",
                {},
                "https://example.invalid/audio",
            )
        )

    def test_provider_uses_environment_key_fallback(self):
        opener = FakeOpener(FakeResponse(
            ElevenLabsSfxProvider.ENDPOINT,
            b"mp3-data",
        ))
        provider = ElevenLabsSfxProvider(
            opener=opener,
            options={"gemini_request_timeout_seconds": 90},
        )
        with patch.dict(os.environ, {"ELEVENLABS_API_KEY": "env-test-key"}):
            provider.generate_sound_effect("A small bell.")
        headers = {
            name.lower(): value for name, value in opener.requests[0].header_items()
        }
        self.assertEqual(headers["xi-api-key"], "env-test-key")

    def test_provider_classifies_rate_limit_auth_and_incomplete_responses_once(self):
        for status, expected_code, billing_uncertain in (
            (429, "rate_limited", False),
            (401, "api_key_rejected", False),
            (403, "permission_denied", False),
            (408, "provider_rejected", True),
            (504, "provider_rejected", True),
        ):
            with self.subTest(status=status):
                url = ElevenLabsSfxProvider.ENDPOINT
                opener = FakeOpener(urllib.error.HTTPError(
                    url,
                    status,
                    "provider detail must not be surfaced",
                    {},
                    None,
                ))
                client = AudioProviderClient(
                    self._provider(opener),
                    max_requests=1,
                )
                with self.assertRaises(ProviderAudioError) as raised:
                    client.generate_sound_effect("A short bell.")
                self.assertEqual(raised.exception.code, expected_code)
                self.assertEqual(
                    raised.exception.billing_uncertain,
                    billing_uncertain,
                )
                self.assertEqual(len(opener.requests), 1)
                self.assertNotIn(
                    "provider detail",
                    str(raised.exception),
                )
                if status == 429:
                    self.assertEqual(client.request_count, 0)

        truncated = FakeOpener(FakeResponse(
            ElevenLabsSfxProvider.ENDPOINT,
            b"short",
            {"Content-Length": "50"},
        ))
        limited = AudioProviderClient(
            self._provider(truncated),
            max_requests=1,
        )
        with self.assertRaises(BillingUncertainTimeoutError) as raised:
            limited.generate_sound_effect("A short bell.")
        self.assertEqual(raised.exception.code, "incomplete_stream")
        self.assertEqual(len(truncated.requests), 1)
        self.assertEqual(limited.request_count, 1)

        timed_out = FakeOpener(socket.timeout("private timeout detail"))
        with self.assertRaises(BillingUncertainTimeoutError):
            self._provider(timed_out).generate_sound_effect("A short bell.")
        self.assertEqual(len(timed_out.requests), 1)

    def test_network_free_plan_validates_each_item_and_estimates_credits(self):
        prompt = "A prompt that must not appear in the report."
        plan = self.producer.create_sfx_plan([
            self._effect(
                slug="fixed_wind",
                title="Fixed Wind",
                prompt=prompt,
                duration_seconds=3.0,
            ),
            self._effect(
                slug="auto_wind",
                title="Auto Wind",
                duration_seconds=None,
                prompt="A separate wind texture.",
            ),
            self._effect(
                slug="invalid",
                title="invalid title",
                prompt="private invalid prompt",
                duration_seconds=31,
            ),
        ])
        self.assertTrue(plan["network_free"])
        self.assertEqual(plan["provider_calls"], 0)
        self.assertEqual(plan["request_count"], 2)
        self.assertEqual(plan["billable_request_count"], 2)
        self.assertEqual(plan["estimated_elevenlabs_credits"], 320)
        self.assertEqual(plan["invalid_count"], 1)
        self.assertTrue(any("`title`" in error for error in plan["validation_errors"]))
        self.assertTrue(any("`duration_seconds`" in error for error in plan["validation_errors"]))
        report = self.producer.get_sfx_plan_report(plan["plan_hash"]).decode()
        self.assertIn("Network requests made: 0", report)
        self.assertIn("Estimated ElevenLabs credits: 320", report)
        self.assertNotIn(prompt, report)
        self.assertNotIn("private invalid prompt", report)

    def test_plan_skips_enabled_archive_asset_without_spending(self):
        self.library.add_recording(
            "custom.sfx.sleigh_bells",
            _master_wav_bytes(),
            "existing.wav",
            {
                "display_name": "Sleigh Bells",
                "category": "sfx",
                "enabled": True,
                "owner_supplied": False,
            },
        )
        plan = self.producer.create_sfx_plan([
            self._effect(
                slug="sleigh_bells",
                title="Sleigh Bells",
                category="sfx",
            )
        ])
        self.assertEqual(plan["request_count"], 0)
        self.assertEqual(plan["skipped_count"], 1)
        self.assertEqual(plan["estimated_elevenlabs_credits"], 0)
        self.assertEqual(plan["items"][0]["status"], "skip_existing")

    def test_plan_rejects_retired_theme_scope(self):
        active_theme_ids = {
            theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if profile.get("selectable") is True
        }
        self.assertEqual(len(active_theme_ids), 19)
        for theme_id in creative_resources.RETIRED_THEME_IDS:
            with self.subTest(theme_id=theme_id):
                plan = self.producer.create_sfx_plan([
                    self._effect(theme_scope=theme_id),
                ])
                self.assertEqual(plan["invalid_count"], 1)
                self.assertTrue(any(
                    "active canonical theme" in error
                    for error in plan["validation_errors"]
                ))

    def test_hot_silent_and_clipped_generated_effects_are_handled_safely(self):
        def save_effect(slug, title, content):
            plan = self.producer.create_sfx_plan([
                self._effect(
                    slug=slug,
                    title=title,
                    category="sfx",
                )
            ])
            item = self.producer._load_sfx_plan(plan["plan_hash"])["items"][0]
            return self.library.add_generated_sound_effect(
                item["asset_id"],
                content,
                f"{item['asset_id']}.wav",
                item["metadata"],
            )

        hot = save_effect(
            "hot_bell",
            "Hot Bell",
            _master_wav_bytes(amplitude=28000),
        )
        self.assertLess(hot["technical_metadata"]["telephone_gain_db"], 0)
        self.assertEqual(hot["technical_metadata"]["quality"]["status"], "valid")
        self.assertFalse(hot["enabled"])

        silent = save_effect(
            "silent_bell",
            "Silent Bell",
            _master_wav_bytes(amplitude=0),
        )
        self.assertEqual(
            silent["technical_metadata"]["quality"]["status"],
            "silent_or_near_silent",
        )
        self.assertEqual(
            silent["technical_metadata"]["approval_status"],
            "needs_review",
        )
        self.assertFalse(silent["enabled"])

        clipped = save_effect(
            "clipped_bell",
            "Clipped Bell",
            _clipped_master_wav_bytes(),
        )
        self.assertGreater(
            clipped["technical_metadata"]["quality"]["source_clipped_fraction"],
            0.001,
        )
        self.assertNotEqual(
            clipped["technical_metadata"]["quality"]["status"],
            "valid",
        )
        self.assertFalse(clipped["enabled"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is required for MP3 decoding.")
    def test_real_mp3_is_decoded_to_pcm_master_and_corruption_fails(self):
        ffmpeg = shutil.which("ffmpeg")
        source = self.root / "source.wav"
        encoded = self.root / "provider.mp3"
        source.write_bytes(_master_wav_bytes())
        result = _ORIGINAL_SUBPROCESS_RUN(
            [
                ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-i",
                os.fspath(source),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "128k",
                os.fspath(encoded),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.producer.ffmpeg_path = ffmpeg
        master = self.producer._convert_sfx_mp3_to_master_wav(encoded.read_bytes())
        with wave.open(io.BytesIO(master), "rb") as wav:
            self.assertEqual(
                (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()),
                (48000, 2, 2),
            )
            self.assertGreater(wav.getnframes(), 0)

        with self.assertRaises(BatchProductionError) as raised:
            self.producer._convert_sfx_mp3_to_master_wav(b"not an MP3")
        self.assertEqual(raised.exception.code, "sfx_audio_decode_failed")

    def test_decoded_short_hits_and_mp3_padded_loops_pass_duration_validation(self):
        for duration in (0.35, 30.05):
            with self.subTest(duration=duration):
                self.ffmpeg_output_duration = duration
                master = self.producer._convert_sfx_mp3_to_master_wav(
                    b"synthetic encoded MP3"
                )
                with wave.open(io.BytesIO(master), "rb") as wav:
                    actual_duration = wav.getnframes() / wav.getframerate()
                self.assertAlmostEqual(actual_duration, duration, places=4)
                self.assertEqual(
                    self.ffmpeg_master_command[
                        self.ffmpeg_master_command.index("-t") + 1
                    ],
                    "35",
                )

        with self.assertRaises(BatchProductionError) as empty:
            self.producer._convert_sfx_mp3_to_master_wav(b"")
        self.assertEqual(empty.exception.code, "sfx_audio_invalid")
        with self.assertRaises(BatchProductionError) as corrupt:
            self.producer._convert_sfx_mp3_to_master_wav(b"not an MP3")
        self.assertEqual(corrupt.exception.code, "sfx_audio_decode_failed")

    def test_orphaned_sfx_jobs_are_reconciled_on_fresh_producer_startup(self):
        cases = (
            ("a" * 32, None, "failed", "recoverable", "failed"),
            (
                "b" * 32,
                {"effect_index": 0, "started_at": time.time()},
                "billing_uncertain",
                "permanent_failure",
                "billing_uncertain",
            ),
        )
        for job_id, in_flight, status, outcome, item_status in cases:
            self.producer._save_sfx_batch_job({
                "job_id": job_id,
                "plan_hash": "c" * 64,
                "status": "running",
                "stage": "synthesis:1",
                "request_count": 1,
                "estimated_elevenlabs_credits": 200,
                "requests_started": int(in_flight is not None),
                "requests_counted": int(in_flight is not None),
                "hard_request_limit": 1,
                "completed_items": 0,
                "total_items": 1,
                "items": [{
                    "effect_index": 0,
                    "title": "Restart Wind",
                    "asset_id": f"custom.ambience.restart_{job_id[0]}",
                    "category": "ambience",
                    "theme_scope": "generic",
                    "duration_seconds": None,
                    "loop": True,
                    "status": "in_progress",
                }],
                "in_flight": in_flight,
                "failures": [],
                "started_at": time.time(),
                "updated_at": time.time(),
                "next_action": "The original in-process action.",
            })

        fresh = BatchProducer(
            self.library,
            self.root / "data",
            options=self.options,
            ffmpeg_path=TEST_FFMPEG,
        )

        for job_id, _in_flight, status, outcome, item_status in cases:
            with self.subTest(job_id=job_id):
                job = fresh.get_sfx_batch_job(job_id)
                self.assertEqual(job["status"], status)
                self.assertEqual(job["outcome"], outcome)
                self.assertEqual(job["stage"], "restart_recovery")
                self.assertIsNone(
                    fresh._load_sfx_batch_job(job_id)["in_flight"]
                )
                self.assertEqual(job["items"][0]["status"], item_status)
                if status == "billing_uncertain":
                    self.assertIn("Do not retry", job["next_action"])
                else:
                    self.assertIn("Approve & Enable", job["next_action"])
                report = fresh.get_sfx_batch_report(job_id).decode()
                self.assertIn(f"Status: {status}", report)
                self.assertIn("Next action:", report)

    def test_public_job_allows_soft_review_but_blocks_failed_audio(self):
        asset_id = "custom.sfx.review_bell"
        asset = self.library.add_recording(
            asset_id,
            _master_wav_bytes(amplitude=25000),
            "review-bell.wav",
            {
                "display_name": "Review Bell",
                "category": "sfx",
                "enabled": False,
                "owner_supplied": False,
            },
        )
        quality_status = asset["technical_metadata"]["quality"]["status"]
        self.assertEqual(quality_status, "high_level_review")
        item = {
            "effect_index": 0,
            "title": "Review Bell",
            "asset_id": asset_id,
            "status": "needs_review",
            "revision": asset["revision"],
        }
        public = self.producer._public_sfx_batch_job({
            "job_id": "d" * 32,
            "plan_hash": "e" * 64,
            "status": "needs_review",
            "items": [item],
        })
        self.assertTrue(public["items"][0]["can_approve"])
        self.assertEqual(
            public["items"][0]["quality"]["status"],
            "high_level_review",
        )
        approved = self.library.approve_asset(
            asset_id,
            expected_metadata_revision=public["items"][0]["metadata_revision"],
        )
        self.assertTrue(approved["enabled"])

        review_job_id = "f" * 32
        self.producer._save_sfx_batch_job({
            "job_id": review_job_id,
            "plan_hash": "e" * 64,
            "status": "needs_review",
            "items": [item],
            "dismissed_review_asset_ids": [],
        })
        for quality_status in (
            "clipping_review",
            "silent_or_near_silent_review",
            "failed_review",
            "invalid_review",
            "unplayable_review",
        ):
            with self.subTest(quality_status=quality_status):
                failed_asset = {
                    **asset,
                    "technical_metadata": {
                        **asset["technical_metadata"],
                        "approval_status": "needs_review",
                        "validation_status": "valid",
                        "telephone_conversion_status": "valid",
                        "quality": {"status": quality_status},
                    },
                }
                with patch.object(
                    self.library,
                    "get_asset",
                    return_value=failed_asset,
                ):
                    public = self.producer._public_sfx_batch_job({
                        "job_id": "d" * 32,
                        "plan_hash": "e" * 64,
                        "status": "needs_review",
                        "items": [item],
                    })
                self.assertFalse(public["items"][0]["can_approve"])
                with patch.object(
                    self.library,
                    "get_asset",
                    return_value=failed_asset,
                ), patch.object(
                    self.library,
                    "approve_asset",
                ) as approve_asset:
                    reviewed = self.producer.review_sfx_batch_assets(
                        review_job_id,
                        [asset_id],
                        action="accept",
                        expected_metadata_revisions={
                            asset_id: asset["metadata_revision"],
                        },
                    )
                self.assertEqual(reviewed["completed"], 0)
                self.assertEqual(reviewed["skipped"], 1)
                self.assertNotIn(
                    asset_id,
                    reviewed["job"]["dismissed_review_asset_ids"],
                )
                self.assertIn("failed", reviewed["results"][0]["message"])
                approve_asset.assert_not_called()
                self.assertFalse(
                    self.producer._load_sfx_batch_job(review_job_id)[
                        "dismissed_review_asset_ids"
                    ]
                )

    def test_public_job_marks_approved_disabled_assets_and_keeps_unsaved_unrevised(self):
        asset_id = "custom.sfx.disabled_bell"
        asset = self.library.add_recording(
            asset_id,
            _master_wav_bytes(amplitude=25000),
            "disabled-bell.wav",
            {
                "display_name": "Disabled Bell",
                "category": "sfx",
                "enabled": False,
                "owner_supplied": False,
            },
        )
        approved = self.library.approve_asset(
            asset_id,
            expected_metadata_revision=asset["metadata_revision"],
        )
        disabled = self.library.disable_asset(
            asset_id,
            expected_metadata_revision=approved["metadata_revision"],
        )
        self.assertFalse(disabled["enabled"])

        public = self.producer._public_sfx_batch_job({
            "job_id": "d" * 32,
            "plan_hash": "e" * 64,
            "status": "running",
            "items": [
                {
                    "effect_index": 0,
                    "title": "Disabled Bell",
                    "asset_id": asset_id,
                    "status": "needs_review",
                    "revision": asset["revision"],
                },
                {
                    "effect_index": 1,
                    "title": "Pending Wind",
                    "asset_id": "custom.ambience.pending_wind",
                    "status": "pending",
                    "revision": None,
                },
                {
                    "effect_index": 2,
                    "title": "Rate Limited Rain",
                    "asset_id": "custom.ambience.rate_limited_rain",
                    "status": "rate_limited",
                    "revision": None,
                },
            ],
        })

        approved_disabled, pending, rate_limited = public["items"]
        self.assertEqual(approved_disabled["status"], "disabled")
        self.assertEqual(
            approved_disabled["enable_endpoint"],
            f"api/assets/{asset_id}/enable",
        )
        self.assertEqual(approved_disabled["approval_status"], "approved")
        self.assertIs(pending["revision"], None)
        self.assertEqual(pending["status"], "pending")
        self.assertIs(rate_limited["revision"], None)
        self.assertEqual(rate_limited["status"], "rate_limited")

    def test_api_plan_and_execution_save_pcm_archive_assets_with_safe_report(self):
        prompt = "Wind moving through a quiet forest without voices."
        opener = FakeOpener(FakeResponse(
            ElevenLabsSfxProvider.ENDPOINT,
            b"fake-mp3-response",
        ))
        provider = self._provider(opener)
        store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared"
        )

        class EngineStub:
            BASE_DIR = str(self.root)

            @staticmethod
            def _prepared_store(shared_asset_resolver=None):
                return store

        server = create_server(
            ("127.0.0.1", 0),
            self.library,
            EngineStub(),
            self.options,
            trusted_proxy_ip="127.0.0.1",
            batch_producer=self.producer,
        )
        self.producer.sfx_execute_provider_factory = lambda: provider
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        ingress = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        base = f"http://127.0.0.1:{server.server_port}{ingress}"

        def request(path, method="GET", body=None, headers=None):
            request_headers = {"X-Ingress-Path": ingress}
            if body is not None:
                request_headers["Content-Type"] = "application/json"
            request_headers.update(headers or {})
            request_object = urllib.request.Request(
                base + path,
                data=body,
                headers=request_headers,
                method=method,
            )
            try:
                with urllib.request.urlopen(request_object, timeout=5) as response:
                    return response.status, response.read()
            except urllib.error.HTTPError as error:
                try:
                    return error.code, error.read()
                finally:
                    error.close()

        try:
            batch = {"effects": [self._effect(
                slug="wind_loop",
                title="Wind Loop",
                prompt=prompt,
            )]}
            status, plan_body = request(
                "api/batch-production/sfx-batches/plan",
                "POST",
                json.dumps(batch).encode(),
            )
            self.assertEqual(status, 200, plan_body.decode())
            plan = json.loads(plan_body)
            self.assertTrue(plan["network_free"])
            self.assertEqual(plan["request_count"], 1)
            self.assertNotIn("elevenlabs_api_key", plan_body.decode())

            job_request = json.dumps({
                "plan_hash": plan["plan_hash"],
                "approve_paid_spend": True,
                "max_provider_requests": 1,
            }).encode()
            status, job_body = request(
                "api/batch-production/sfx-batches/jobs",
                "POST",
                job_request,
            )
            self.assertEqual(status, 202, job_body.decode())
            queued = json.loads(job_body)
            completed = self._wait_for_sfx(queued["job_id"])
            self.assertEqual(completed["status"], "needs_review")
            self.assertEqual(len(opener.requests), 1)
            self.assertEqual(
                opener.requests[0].full_url,
                ElevenLabsSfxProvider.ENDPOINT,
            )
            saved = self.library.get_asset("custom.ambience.wind_loop")
            self.assertIsNotNone(saved)
            self.assertFalse(saved["enabled"])
            self.assertEqual(saved["category"], "ambience")
            self.assertEqual(saved["source_provider"], "elevenlabs_sfx_v3")
            self.assertEqual(saved["source_prompt"], prompt)
            self.assertEqual(saved["tags"], ["wind", "weather"])
            self.assertTrue(saved["loop_suitable"])
            self.assertTrue(saved["file_reference"].endswith(".wav"))
            master = self.library.read_audio(saved["id"], kind="master")
            telephone = self.library.read_audio(saved["id"], kind="telephone")
            with wave.open(io.BytesIO(master), "rb") as wav:
                self.assertEqual(
                    (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()),
                    (48000, 2, 2),
                )
            with wave.open(io.BytesIO(telephone), "rb") as wav:
                self.assertEqual(
                    (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()),
                    (8000, 1, 2),
                )

            status, job_body = request(
                f"api/batch-production/sfx-batches/jobs/{queued['job_id']}"
            )
            self.assertEqual(status, 200)
            returned_job = json.loads(job_body)
            self.assertTrue(returned_job["items"][0]["audio_endpoint"])
            self.assertTrue(returned_job["items"][0]["can_approve"])
            status, unapproved_enable = request(
                f"api/assets/{saved['id']}/enable",
                "POST",
                headers={"If-Match": f'"{saved["metadata_revision"]}"'},
            )
            self.assertEqual(status, 409, unapproved_enable.decode())
            for _ in range(20):
                status, report = request(returned_job["report_endpoint"])
                if status == 200 and b"Outcome: NEEDS_REVIEW" in report:
                    break
                time.sleep(0.01)
            self.assertEqual(status, 200)
            self.assertIn(b"Outcome: NEEDS_REVIEW", report)
            self.assertNotIn(prompt.encode(), report)
            self.assertNotIn(b"test-elevenlabs-key", report)

            status, accepted_review_body = request(
                f"api/batch-production/sfx-batches/jobs/"
                f"{queued['job_id']}/review",
                "POST",
                json.dumps({
                    "action": "accept",
                    "asset_ids": [saved["id"]],
                    "expected_metadata_revisions": {
                        saved["id"]: saved["metadata_revision"],
                    },
                }).encode(),
            )
            self.assertEqual(
                status,
                200,
                accepted_review_body.decode(),
            )
            accepted_review = json.loads(accepted_review_body)
            self.assertEqual(accepted_review["completed"], 1)
            self.assertIn(
                saved["id"],
                accepted_review["job"]["dismissed_review_asset_ids"],
            )
            approved = self.library.get_asset(saved["id"])
            self.assertTrue(approved["enabled"])
            self.assertEqual(
                approved["technical_metadata"]["approval_status"],
                "approved",
            )

            status, disabled_body = request(
                f"api/assets/{saved['id']}/disable",
                "POST",
                headers={"If-Match": f'"{approved["metadata_revision"]}"'},
            )
            self.assertEqual(status, 200, disabled_body.decode())
            disabled = json.loads(disabled_body)
            self.assertFalse(disabled["enabled"])

            status, job_body = request(
                f"api/batch-production/sfx-batches/jobs/{queued['job_id']}"
            )
            self.assertEqual(status, 200, job_body.decode())
            disabled_item = json.loads(job_body)["items"][0]
            self.assertEqual(disabled_item["status"], "disabled")
            self.assertEqual(
                disabled_item["enable_endpoint"],
                f"api/assets/{saved['id']}/enable",
            )
            status, enabled_body = request(
                disabled_item["enable_endpoint"],
                "POST",
                headers={
                    "If-Match": f'"{disabled_item["metadata_revision"]}"'
                },
            )
            self.assertEqual(status, 200, enabled_body.decode())
            self.assertTrue(json.loads(enabled_body)["enabled"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_api_rejects_unapproved_or_invalid_ceilings_without_provider_requests(self):
        store = prepared_adventures.PreparedAdventureStore(
            self.root / "approval-prepared"
        )

        class EngineStub:
            BASE_DIR = str(self.root)

            @staticmethod
            def _prepared_store(shared_asset_resolver=None):
                return store

        opener = FakeOpener()
        provider = self._provider(opener)
        self.producer.sfx_execute_provider_factory = lambda: provider
        server = create_server(
            ("127.0.0.1", 0),
            self.library,
            EngineStub(),
            self.options,
            trusted_proxy_ip="127.0.0.1",
            batch_producer=self.producer,
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        ingress = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        base = f"http://127.0.0.1:{server.server_port}{ingress}"

        def request(path, method="GET", body=None):
            headers = {"X-Ingress-Path": ingress}
            if body is not None:
                headers["Content-Type"] = "application/json"
            request_object = urllib.request.Request(
                base + path,
                data=body,
                headers=headers,
                method=method,
            )
            try:
                with urllib.request.urlopen(request_object, timeout=5) as response:
                    return response.status, response.read()
            except urllib.error.HTTPError as error:
                try:
                    return error.code, error.read()
                finally:
                    error.close()

        try:
            status, plan_body = request(
                "api/batch-production/sfx-batches/plan",
                "POST",
                json.dumps({
                    "effects": [
                        self._effect(slug="approval_bell", title="Approval Bell")
                    ]
                }).encode(),
            )
            self.assertEqual(status, 200, plan_body.decode())
            plan_hash = json.loads(plan_body)["plan_hash"]
            rejected_payloads = [
                {
                    "plan_hash": plan_hash,
                    "approve_paid_spend": False,
                    "max_provider_requests": 1,
                },
                {
                    "plan_hash": "not-a-plan-hash",
                    "approve_paid_spend": True,
                    "max_provider_requests": 1,
                },
                {
                    "plan_hash": "0" * 64,
                    "approve_paid_spend": True,
                    "max_provider_requests": 1,
                },
                {
                    "plan_hash": plan_hash,
                    "approve_paid_spend": True,
                    "max_provider_requests": 0,
                },
                {
                    "plan_hash": plan_hash,
                    "approve_paid_spend": True,
                    "max_provider_requests": 41,
                },
            ]
            for payload in rejected_payloads:
                with self.subTest(payload=payload):
                    status, body = request(
                        "api/batch-production/sfx-batches/jobs",
                        "POST",
                        json.dumps(payload).encode(),
                    )
                    self.assertIn(status, {400, 409}, body.decode())

            self.options["batch_audio_execution_enabled"] = False
            status, body = request(
                "api/batch-production/sfx-batches/jobs",
                "POST",
                json.dumps({
                    "plan_hash": plan_hash,
                    "approve_paid_spend": True,
                    "max_provider_requests": 1,
                }).encode(),
            )
            self.assertEqual(status, 409, body.decode())
            self.assertEqual(opener.requests, [])
            self.assertEqual(self.producer.list_sfx_batch_jobs(), [])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_rate_limit_stops_batch_without_automatic_retry(self):
        url = ElevenLabsSfxProvider.ENDPOINT
        opener = FakeOpener(urllib.error.HTTPError(
            url,
            429,
            "rate limited",
            {},
            None,
        ))
        provider = self._provider(opener)
        self.producer.sfx_execute_provider_factory = lambda: provider
        plan = self.producer.create_sfx_plan([
            self._effect(slug="first_wind", title="First Wind"),
            self._effect(slug="second_wind", title="Second Wind"),
        ])
        queued = self.producer.start_sfx_batch_job(
            plan["plan_hash"],
            confirm_spend=True,
            approved_plan_hash=plan["plan_hash"],
            hard_request_limit=2,
        )
        job = self._wait_for_sfx(queued["job_id"])
        self.assertEqual(job["status"], "rate_limited")
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(job["requests_started"], 1)
        self.assertEqual(job["items"][0]["status"], "rate_limited")
        self.assertEqual(job["items"][1]["status"], "pending")
        report = self.producer.get_sfx_batch_report(job["job_id"]).decode()
        self.assertIn("HTTP 429", report)
        self.assertIn("No automatic retry was made", report)
        self.assertIn("Approve & Enable to keep and skip", job["next_action"])
        self.assertIn("Delete to remove it", job["next_action"])

    def test_billing_uncertain_stops_batch_without_automatic_retry(self):
        opener = FakeOpener(socket.timeout("private timeout detail"))
        provider = self._provider(opener)
        self.producer.sfx_execute_provider_factory = lambda: provider
        plan = self.producer.create_sfx_plan([
            self._effect(slug="first_wind", title="First Wind"),
            self._effect(slug="second_wind", title="Second Wind"),
        ])
        queued = self.producer.start_sfx_batch_job(
            plan["plan_hash"],
            confirm_spend=True,
            approved_plan_hash=plan["plan_hash"],
            hard_request_limit=2,
        )
        job = self._wait_for_sfx(queued["job_id"])
        self.assertEqual(job["status"], "billing_uncertain")
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(job["requests_started"], 1)
        self.assertEqual(job["items"][0]["status"], "billing_uncertain")
        self.assertEqual(job["items"][1]["status"], "pending")
        report = self.producer.get_sfx_batch_report(job["job_id"]).decode()
        self.assertIn("Do not repeat this uncertain request", report)
        self.assertNotIn("private timeout detail", report)

    def test_returned_mp3_recovers_locally_without_another_request(self):
        opener = FakeOpener(FakeResponse(
            ElevenLabsSfxProvider.ENDPOINT,
            b"fake-mp3-response",
        ))
        provider = self._provider(opener)
        self.producer.sfx_execute_provider_factory = lambda: provider
        plan = self.producer.create_sfx_plan([
            self._effect(slug="recover_wind", title="Recover Wind"),
        ])
        with patch.object(
            self.producer,
            "_convert_sfx_mp3_to_master_wav",
            side_effect=BatchProductionError(
                "sfx_audio_decode_failed",
                "Temporary local conversion failure.",
                stage="audio_decode",
            ),
        ):
            queued = self.producer.start_sfx_batch_job(
                plan["plan_hash"],
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=1,
            )
            failed = self._wait_for_sfx(queued["job_id"])

        self.assertEqual(failed["status"], "failed")
        self.assertEqual(
            failed["items"][0]["status"],
            "audio_ready_for_recovery",
        )
        raw_audio = (
            self.producer.sfx_jobs_root
            / queued["job_id"]
            / "returned-audio"
            / "00.mp3"
        )
        self.assertTrue(raw_audio.is_file())

        recovered = self.producer.recover_sfx_batch_job(queued["job_id"])
        self.assertEqual(recovered["status"], "needs_review")
        self.assertEqual(recovered["outcome"], "local_audio_recovered")
        self.assertEqual(len(opener.requests), 1)
        self.assertIsNotNone(
            self.library.get_asset("custom.ambience.recover_wind")
        )
        self.assertFalse(raw_audio.exists())

    def test_saved_effect_survives_later_rate_limit(self):
        opener = FakeOpener(
            FakeResponse(
                ElevenLabsSfxProvider.ENDPOINT,
                b"fake-mp3-response",
            ),
            urllib.error.HTTPError(
                ElevenLabsSfxProvider.ENDPOINT,
                429,
                "rate limited",
                {},
                None,
            ),
        )
        self.producer.sfx_execute_provider_factory = lambda: self._provider(opener)
        plan = self.producer.create_sfx_plan([
            self._effect(slug="saved_wind", title="Saved Wind"),
            self._effect(slug="limited_wind", title="Limited Wind"),
        ])
        queued = self.producer.start_sfx_batch_job(
            plan["plan_hash"],
            confirm_spend=True,
            approved_plan_hash=plan["plan_hash"],
            hard_request_limit=2,
        )
        job = self._wait_for_sfx(queued["job_id"])
        self.assertEqual(job["status"], "rate_limited")
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(job["items"][0]["status"], "needs_review")
        self.assertEqual(job["items"][1]["status"], "rate_limited")
        self.assertIsNotNone(
            self.library.get_asset("custom.ambience.saved_wind")
        )
        report = self.producer.get_sfx_batch_report(job["job_id"]).decode()
        self.assertIn("HTTP 429", report)
        self.assertIn("Effect 1: needs_review", report)
        self.assertIn("Approve & Enable to keep and skip", job["next_action"])
        self.assertIn("Delete to remove it", job["next_action"])


if __name__ == "__main__":
    unittest.main()
