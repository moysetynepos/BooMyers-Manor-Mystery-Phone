import base64
import copy
import http.client
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import struct
import tempfile
import time
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch
import wave

from mystery_phone import (
    audio_collections,
    audio_library,
    audio_mixer,
    batch_producer,
    creative_resources,
    engine,
    prepared_adventures,
    storage_management,
)
from mystery_phone.batch_producer import (
    BatchProducer,
    BatchProductionError,
    DEFAULT_OPERATOR_PERFORMANCE_DIRECTION,
    SFX_ANCHORS,
    _atomic_replace,
    _canonical_json,
    _pcm_to_wav,
    _case_script,
    _sha256,
    _safe_asset_audio,
    _turn_tts_direction,
    _WORKER_GUARD,
)
from mystery_phone.prepared_fixture import build_fixture_package
from mystery_phone.provider_audio import (
    AudioProviderClient,
    BillingUncertainTimeoutError,
    CONNECT_TIMEOUT_SECONDS,
    ElevenLabsSfxProvider,
    GeminiAudioProvider,
    LYRIA_MODELS,
    MockAudioProvider,
    ProviderAudioError,
    TTS_MODELS,
    _ProviderHTTPSConnection,
    _ProviderHTTPSHandler,
    _ProviderPreSendTimeout,
    _ProviderTLSHandshakeError,
    render_tts_prompt,
)
from mystery_phone.audio_management import (
    AudioLibraryManagementHandler,
    AudioLibraryManagementServer,
    create_server,
    provider_execution_enabled,
)
from produce_adventure_audio import _parser as _audio_cli_parser


OFFLINE_FFMPEG = "offline-test-ffmpeg"
_ORIGINAL_SUBPROCESS_RUN = subprocess.run


def _read_adventure(package_path):
    with zipfile.ZipFile(package_path) as package:
        return json.loads(package.read("adventure.json"))


def _test_wav(amplitude=2400, frames=2400):
    import math
    import struct

    samples = (
        int(amplitude * math.sin(2 * math.pi * 440 * index / 24000))
        for index in range(frames)
    )
    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(24000)
        target.writeframes(struct.pack(f"<{frames}h", *samples))
    return stream.getvalue()


def _clipped_test_wav():
    sample_rate = 24000
    frames = 2400
    samples = [
        max(
            -32768,
            min(
                32767,
                int(50000 * math.sin(2 * math.pi * 440 * index / sample_rate)),
            ),
        )
        for index in range(frames)
    ]
    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(sample_rate)
        target.writeframes(struct.pack(f"<{frames}h", *samples))
    return stream.getvalue()


def _test_speech_pcm(duration_seconds=1.2):
    import math
    import struct

    sample_rate = 24000
    frames = round(sample_rate * duration_seconds)
    samples = bytearray(frames * 2)
    phase = 0.0
    for index in range(frames):
        elapsed = index / sample_rate
        frequency = 125 + 35 * math.sin(2 * math.pi * 2.3 * elapsed)
        phase += 2 * math.pi * frequency / sample_rate
        envelope = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(
            2 * math.pi * 3.1 * elapsed
        ))
        sample = int(
            6000 * envelope * (
                0.65 * math.sin(phase)
                + 0.24 * math.sin(2 * phase)
                + 0.11 * math.sin(3 * phase)
            )
        )
        struct.pack_into("<h", samples, index * 2, sample)
    return bytes(samples)


class BatchProducerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch_root = Path.cwd() / ".test-work"
        cls.scratch_root.mkdir(exist_ok=True)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="batch-production-test-",
            dir=self.scratch_root,
        )
        self.root = Path(self.temporary.name)
        self.source_package = self.root / "source.zip"
        build_fixture_package(
            self.source_package,
            adventure_id="assignment26-batch-fixture",
        )
        self.adventure = _read_adventure(self.source_package)
        self.library = audio_library.AudioLibrary(
            self.root / "audio-library",
            low_space_min_bytes=0,
            seed=False,
        )
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared",
            shared_asset_resolver=self.library.is_revision_available,
        )
        self.producer = BatchProducer(
            self.library,
            self.root / "batch",
            store=self.store,
            provider=MockAudioProvider(),
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
            ffmpeg_path=OFFLINE_FFMPEG,
        )
        ffmpeg_patch = patch(
            "mystery_phone.batch_producer.subprocess.run",
            side_effect=self._run_offline_ffmpeg,
        )
        ffmpeg_patch.start()
        self.addCleanup(ffmpeg_patch.stop)

    def _run_offline_ffmpeg(self, command, **kwargs):
        if not command or command[0] != OFFLINE_FFMPEG:
            return _ORIGINAL_SUBPROCESS_RUN(command, **kwargs)
        source = Path(command[command.index("-i") + 1])
        destination = Path(command[-1])
        filter_options = command[command.index("-af") + 1]
        gain = 0.0
        if "volume=" in filter_options:
            gain = float(filter_options.split("volume=", 1)[1].split("dB", 1)[0])
        destination.write_bytes(
            self.producer._fallback_telephone(source.read_bytes(), gain)
        )
        return SimpleNamespace(returncode=0)

    def test_import_rechecks_shared_audio_inside_registry_lock(self):
        validation_count = 0

        def fail_second_validation(*_args):
            nonlocal validation_count
            validation_count += 1
            if validation_count == 2:
                raise prepared_adventures.PreparedAdventureError(
                    "shared_asset_unavailable",
                    "A referenced recording is no longer available.",
                    adventure_id="assignment26-batch-fixture",
                    revision=1,
                    stage="shared_asset_validation",
                )

        with patch.object(
            prepared_adventures,
            "_validate_shared_assets",
            side_effect=fail_second_validation,
        ):
            result = self.store.import_packages([self.source_package])[0]

        self.assertEqual(validation_count, 2)
        self.assertEqual(result["import_operation_status"], "failed")
        self.assertEqual(
            result["failed_condition"]["stage"],
            "shared_asset_validation",
        )
        self.assertEqual(self.store.public_adventures(), [])

    def tearDown(self):
        self.temporary.cleanup()

    def test_atomic_replace_retries_only_transient_windows_lock_errors(self):
        error = PermissionError(13, "Access is denied.")
        error.winerror = 32
        attempts = 0

        def replace_with_transient_lock(_source, _destination):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise error

        with (
            patch("mystery_phone.batch_producer.os.name", "nt"),
            patch(
                "mystery_phone.batch_producer.os.replace",
                side_effect=replace_with_transient_lock,
            ),
            patch("mystery_phone.batch_producer.time.sleep") as sleep,
        ):
            _atomic_replace("temporary", "destination")

        self.assertEqual(attempts, 3)
        self.assertEqual(sleep.call_count, 2)

        denied = PermissionError(13, "Access is denied.")
        denied.winerror = 5
        with (
            patch("mystery_phone.batch_producer.os.name", "nt"),
            patch(
                "mystery_phone.batch_producer.os.replace",
                side_effect=denied,
            ) as replace,
            patch("mystery_phone.batch_producer.time.sleep") as sleep,
        ):
            with self.assertRaises(PermissionError):
                _atomic_replace("temporary", "destination")
        self.assertEqual(replace.call_count, 6)
        self.assertEqual(sleep.call_count, 5)

    def test_recent_job_summaries_are_cached_until_checkpoint_updates(self):
        job_id = "b" * 32
        with patch.object(
            self.producer,
            "_read_recent_story_jobs",
            wraps=self.producer._read_recent_story_jobs,
        ) as read_recent:
            self.assertEqual(self.producer.recent_jobs(), [])
            self.assertEqual(self.producer.recent_jobs(), [])
            self.assertEqual(read_recent.call_count, 1)

            self.producer._save_job({
                "job_id": job_id,
                "status": "paused",
            })
            jobs = self.producer.recent_jobs()
            self.assertEqual([job["job_id"] for job in jobs], [job_id])
            self.assertEqual(read_recent.call_count, 2)

    def test_terminal_job_timestamps_are_saved_with_checkpoints(self):
        finished_states = ("completed", "needs_review")
        stopped_states = (
            "failed",
            "billing_uncertain",
            "paused",
            "cancelled",
        )

        for index, status in enumerate(finished_states + stopped_states, start=1):
            with self.subTest(status=status):
                job_id = f"{index:032x}"
                self.producer._save_job({
                    "job_id": job_id,
                    "status": status,
                })
                saved = self.producer._load_job(job_id)
                expected_key = (
                    "finished_at" if status in finished_states else "stopped_at"
                )
                self.assertIsInstance(saved.get(expected_key), (int, float))
                other_key = (
                    "stopped_at" if expected_key == "finished_at" else "finished_at"
                )
                self.assertNotIn(other_key, saved)

    def test_job_progress_waits_for_checkpoint_replacement(self):
        job_id = "a" * 32
        self.producer._save_job({"job_id": job_id, "status": "queued"})
        original_write = batch_producer._atomic_write
        original_read = Path.read_text
        writing = threading.Event()
        release = threading.Event()
        reading = threading.Event()
        finished = threading.Event()

        def held_write(path, content):
            writing.set()
            if not release.wait(5):
                raise TimeoutError("Checkpoint test did not release the writer.")
            return original_write(path, content)

        def windows_style_read(path, *args, **kwargs):
            if writing.is_set() and not release.is_set():
                error = PermissionError("Checkpoint is being replaced.")
                error.winerror = 32
                raise error
            return original_read(path, *args, **kwargs)

        def read_progress():
            reading.set()
            try:
                return self.producer.get_job(job_id)
            finally:
                finished.set()

        with (
            patch.object(batch_producer, "_atomic_write", side_effect=held_write),
            patch.object(Path, "read_text", autospec=True, side_effect=windows_style_read),
            patch.object(self.producer, "_public_job", side_effect=lambda job: job),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            write = pool.submit(self.producer._save_job, {"job_id": job_id, "status": "completed"})
            try:
                self.assertTrue(writing.wait(5))
                read = pool.submit(read_progress)
                self.assertTrue(reading.wait(5))
                self.assertFalse(finished.wait(.1))
            finally:
                release.set()
            write.result(timeout=5)
            self.assertEqual(read.result(timeout=5)["status"], "completed")

    def test_production_progress_and_stop_reason_fields_are_plain_english(self):
        progress = batch_producer._job_progress_message
        self.assertEqual(
            progress({"status": "queued", "stage": "queued"}),
            "Waiting to start...",
        )
        self.assertEqual(
            progress({"status": "running", "stage": "saved_recordings"}),
            "Step 1 of 3: Checking saved recordings",
        )
        self.assertEqual(
            progress({
                "status": "running",
                "stage": "provider_synthesis",
                "mode": "execute",
                "provider_synthesis_pending": True,
                "completed_items": 120,
                "total_items": 208,
                "mix_progress": {
                    "scenes_ready": 24,
                    "scenes_total": 57,
                },
            }),
            "Step 2 of 3: Recording new audio from Google · 24 of 57 scenes ready",
        )
        self.assertEqual(
            progress({
                "status": "running",
                "stage": "provider_synthesis",
                "mode": "mock",
                "provider_synthesis_pending": True,
                "mix_progress": {"scenes_ready": 2, "scenes_total": 5},
            }),
            "Step 2 of 3: Preparing rehearsal audio · 2 of 5 scenes ready",
        )
        for stage in ("saved_recordings", "recording_verification", "resuming"):
            self.assertEqual(
                progress({
                    "status": "running",
                    "stage": stage,
                    "provider_synthesis_pending": True,
                }),
                "Step 1 of 3: Checking saved recordings",
            )
        mixed = progress({
            "status": "running",
            "stage": "mixing",
            "mix_progress": {"scenes_ready": 24, "scenes_total": 57},
        })
        self.assertIn("Mixing scenes: 24 of 57 ready", mixed)
        self.assertNotIn("mix:24/57", mixed)
        self.assertIn(
            "Packaging finished story...",
            progress({"status": "running", "stage": "packaging"}),
        )
        for job, expected in (
            (
                {"status": "completed", "stage": "complete"},
                "Step 3 of 3: Mixing finished scenes & packaging · Story package complete",
            ),
            (
                {"status": "paused", "stage": "rate_limited"},
                "Production is safely paused between items.",
            ),
            (
                {"status": "billing_uncertain", "stage": "provider_synthesis"},
                "Production stopped; review the reason below.",
            ),
            (
                {"status": "cancelled", "stage": "mixing"},
                "Production cancelled; saved work was preserved.",
            ),
        ):
            self.assertEqual(progress(job), expected)
        for status in (
            "running",
            "completed",
            "needs_review",
            "cancelled",
        ):
            self.assertIsNone(batch_producer._job_failure_summary({
                "status": status,
                "stop_reason_title": "Stale pause reason",
            }))

        timeout = BillingUncertainTimeoutError(
            "private timeout",
            timeout_seconds=300,
        )
        timeout_metadata = batch_producer._provider_stop_metadata(
            timeout,
            {"in_flight": {"item_kind": "speech"}},
        )
        self.assertEqual(
            timeout_metadata["stop_reason_title"],
            "Timed out after 5 minutes waiting for Google",
        )
        self.assertTrue(timeout_metadata["billing_may_have_occurred"])
        self.assertIn("speech recording", timeout_metadata["interrupted_item_label"])
        server_error = batch_producer._provider_stop_metadata(
            ProviderAudioError(
                "provider_rejected",
                "private server message",
                billing_uncertain=True,
                status_code=503,
            ),
            {},
        )
        self.assertEqual(
            server_error["stop_reason_title"],
            "Google returned a server error while generating audio",
        )
        self.assertTrue(server_error["billing_may_have_occurred"])
        pre_send = batch_producer._provider_stop_metadata(
            ProviderAudioError(
                "provider_connection_failed",
                "private DNS failure",
            ),
            {},
        )
        self.assertFalse(pre_send["billing_may_have_occurred"])
        self.assertEqual(
            pre_send["stop_reason_code"],
            "provider_connection_failed",
        )

    def test_synthesis_next_action_matches_paid_rehearsal_and_mixing_stages(self):
        plan = self.producer.create_plan(self.adventure)
        provider = GeminiAudioProvider()
        self.producer.options["batch_audio_execution_enabled"] = True
        self.producer.execute_provider_factory = lambda: provider
        observed = []

        def stop_before_render(job, descriptor, _provider):
            observed.append((
                job["mode"],
                job["provider_synthesis_pending"],
                job["next_action"],
            ))
            job["status"] = "paused"
            job["stage"] = "paused"
            self.producer._write_report(job, descriptor)
            return {}

        real_verification = self.producer._scratch_continue_verification

        def no_remaining_requests(job, descriptor):
            verification = real_verification(job, descriptor)
            verification["remaining_requests"] = 0
            return verification

        with (
            patch.object(
                self.producer,
                "_render_all",
                side_effect=stop_before_render,
            ),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            rehearsal = self.producer.start_job(plan["plan_hash"], mode="mock")
            self._wait(rehearsal["job_id"])
            paid = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            self._wait(paid["job_id"])
            with patch.object(
                self.producer,
                "_scratch_continue_verification",
                side_effect=no_remaining_requests,
            ):
                mixing = self.producer.start_job(
                    plan["plan_hash"],
                    mode="execute",
                    confirm_spend=True,
                    approved_plan_hash=plan["plan_hash"],
                    hard_request_limit=plan["request_count"],
                )
                self._wait(mixing["job_id"])

        self.assertEqual(observed, [
            (
                "mock",
                True,
                "Preparing rehearsal audio...",
            ),
            (
                "execute",
                True,
                "Recording new audio from Google...",
            ),
            (
                "execute",
                False,
                "Mixing finished scenes and running telephone quality checks...",
            ),
        ])

    def test_generated_audio_cache_rejects_truncated_and_silent_files_atomically(self):
        valid = _test_wav()
        truncated = valid[:-7]
        silent = _test_wav(amplitude=0)
        for content in (truncated, silent):
            with self.subTest(size=len(content)):
                with self.assertRaises(ValueError):
                    self.producer._cache_content(content)
        destination = self.producer.cache_root / "rejected.wav"
        with self.assertRaises(ValueError):
            batch_producer._atomic_write_verified(
                destination,
                valid,
                lambda _temporary: False,
            )
        self.assertFalse(destination.exists())
        self.assertEqual(list(self.producer.cache_root.iterdir()), [])

        speech_job = {"mode": "execute", "warning_codes": []}
        self.producer._write_speech_cache("a" * 64, silent, speech_job)
        self.assertFalse(list(self.producer.speech_cache_root.glob("*.wav")))
        music_model = next(iter(LYRIA_MODELS))
        music_key = self.producer._music_cache_key(
            music_model,
            "Original test music prompt",
            3,
        )
        with self.assertRaises(ValueError):
            self.producer._write_music_cache(
                music_key,
                silent,
                model=music_model,
                prompt="Original test music prompt",
                duration=3,
            )
        self.assertFalse(list(self.producer.music_cache_root.glob("*.wav")))
        self.assertFalse(list(self.producer.music_cache_root.glob("*.json")))

    def test_lyria_three_accepts_a_realistic_long_clip(self):
        frames = round(32.8 * audio_mixer.MASTER_SAMPLE_RATE)
        stream = io.BytesIO()
        with wave.open(stream, "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(audio_mixer.MASTER_SAMPLE_RATE)
            target.writeframes(struct.pack("<h", 1200) * frames)
        self.assertTrue(
            self.producer._valid_cached_music_wav(stream.getvalue(), 30)
        )

    def test_provider_pre_send_classification_and_response_socket_cleanup(self):
        import socket
        import ssl

        handler = _ProviderHTTPSHandler()
        if hasattr(handler, "_check_hostname"):
            del handler._check_hostname
        opened = {}

        def capture_open(connection_class, request, **kwargs):
            opened.update({
                "connection_class": connection_class,
                "request": request,
                "kwargs": kwargs,
            })
            return "opened"

        handler.do_open = capture_open
        request = urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/test",
        )
        self.assertEqual(handler.https_open(request), "opened")
        self.assertIs(opened["connection_class"], _ProviderHTTPSConnection)
        self.assertIs(opened["request"], request)
        self.assertEqual(opened["kwargs"], {"context": handler._context})

        for failure in (
            socket.gaierror("private DNS failure"),
            ConnectionRefusedError("private connection refusal"),
            _ProviderPreSendTimeout("private connect timeout"),
            _ProviderTLSHandshakeError("private TLS handshake failure"),
        ):
            class FailedOpener:
                def open(self, *_args, **_kwargs):
                    raise failure

            provider = GeminiAudioProvider(
                provider_engine=object(),
                opener=FailedOpener(),
            )
            with self.subTest(error=type(failure).__name__):
                with self.assertRaises(ProviderAudioError) as raised:
                    provider._open(
                        urllib.request.Request(
                            "https://generativelanguage.googleapis.com/v1beta/test",
                            data=b"{}",
                            method="POST",
                        )
                    )
                self.assertEqual(
                    raised.exception.code,
                    "provider_connection_failed",
                )
                self.assertFalse(raised.exception.billing_uncertain)

        for failure, expected_error in (
            (
                ssl.SSLError("private TLS handshake failure"),
                _ProviderTLSHandshakeError,
            ),
            (
                TimeoutError("private connect timeout"),
                _ProviderPreSendTimeout,
            ),
        ):
            connection = _ProviderHTTPSConnection(
                "generativelanguage.googleapis.com"
            )
            with (
                patch.object(
                    http.client.HTTPSConnection,
                    "connect",
                    side_effect=failure,
                ),
                patch.object(
                    connection,
                    "close",
                    wraps=connection.close,
                ) as close,
                self.assertRaises(expected_error),
            ):
                connection.connect()
            close.assert_called_once()

        connection = _ProviderHTTPSConnection(
            "generativelanguage.googleapis.com"
        )
        with (
            patch.object(
                http.client.HTTPSConnection,
                "getresponse",
                side_effect=http.client.BadStatusLine("private bad status"),
            ),
            patch.object(connection, "close") as close,
            self.assertRaises(http.client.BadStatusLine),
        ):
            connection.getresponse()
        close.assert_called_once()

        class UnclassifiedTLSErrorOpener:
            def open(self, *_args, **_kwargs):
                raise ssl.SSLError("private unclassified TLS error")

        provider = GeminiAudioProvider(
            provider_engine=object(),
            opener=UnclassifiedTLSErrorOpener(),
        )
        with self.assertRaises(ProviderAudioError) as raised:
            provider._open(
                urllib.request.Request(
                    "https://generativelanguage.googleapis.com/v1beta/test",
                    data=b"{}",
                    method="POST",
                )
            )
        self.assertTrue(raised.exception.billing_uncertain)
        self.assertEqual(raised.exception.code, "connection_lost")

        for failure, expected_code in (
            (
                http.client.BadStatusLine("private bad status"),
                "connection_lost",
            ),
            (
                urllib.error.URLError(TimeoutError("private response timeout")),
                "billing_uncertain_timeout",
            ),
        ):
            class BrokenResponseOpener:
                def open(self, *_args, **_kwargs):
                    raise failure

            provider = GeminiAudioProvider(
                provider_engine=object(),
                opener=BrokenResponseOpener(),
            )
            with self.subTest(error=type(failure).__name__):
                with self.assertRaises(ProviderAudioError) as raised:
                    provider._open(
                        urllib.request.Request(
                            "https://generativelanguage.googleapis.com/v1beta/test",
                            data=b"{}",
                            method="POST",
                        )
                    )
                self.assertEqual(raised.exception.code, expected_code)
                self.assertTrue(raised.exception.billing_uncertain)

        for provider_class in (GeminiAudioProvider, ElevenLabsSfxProvider):
            class BrokenResponseOpener:
                def open(self, *_args, **_kwargs):
                    raise http.client.BadStatusLine("private bad status")

            provider = provider_class(
                opener=BrokenResponseOpener(),
                api_key_provider=lambda: "test-only-key",
                **(
                    {"provider_engine": object()}
                    if provider_class is GeminiAudioProvider
                    else {}
                ),
            )
            with self.subTest(provider=provider_class.__name__):
                with self.assertRaises(ProviderAudioError) as raised:
                    provider._open(
                        urllib.request.Request(
                            "https://generativelanguage.googleapis.com/v1beta/test",
                            data=b"{}",
                            method="POST",
                        )
                    )
                self.assertEqual(raised.exception.code, "connection_lost")
                self.assertTrue(raised.exception.billing_uncertain)

        for status_code in (400, 401, 403, 404):
            body = io.BytesIO(b"rejected")

            class RejectedOpener:
                def open(self, request, **_kwargs):
                    raise urllib.error.HTTPError(
                        request.full_url,
                        status_code,
                        "private rejection",
                        {},
                        body,
                    )

            provider = GeminiAudioProvider(
                provider_engine=object(),
                opener=RejectedOpener(),
            )
            with self.subTest(status_code=status_code):
                with self.assertRaises(ProviderAudioError) as raised:
                    provider._open(
                        urllib.request.Request(
                            "https://generativelanguage.googleapis.com/v1beta/test",
                            data=b"{}",
                            method="POST",
                        )
                    )
                self.assertEqual(raised.exception.status_code, status_code)
                self.assertFalse(raised.exception.billing_uncertain)
                self.assertTrue(body.closed)

        class DroppedResponse:
            def __init__(self, error):
                self.error = error
                self.closed = False
                self.headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

            def geturl(self):
                return "https://generativelanguage.googleapis.com/v1beta/test"

            def getcode(self):
                return 200

            def read(self, _limit):
                raise self.error

            def close(self):
                self.closed = True

        for failure, expected_code in (
            (ConnectionResetError("private socket reset"), "connection_lost"),
            (ssl.SSLError("private TLS response failure"), "connection_lost"),
            (TimeoutError("private read timeout"), "billing_uncertain_timeout"),
            (
                http.client.BadStatusLine("private malformed status"),
                "connection_lost",
            ),
            (
                urllib.error.URLError(TimeoutError("private wrapped timeout")),
                "billing_uncertain_timeout",
            ),
        ):
            response = DroppedResponse(failure)

            class ResponseOpener:
                def open(self, *_args, **_kwargs):
                    return response

            provider = GeminiAudioProvider(
                provider_engine=object(),
                opener=ResponseOpener(),
            )
            with self.subTest(error=type(failure).__name__):
                with self.assertRaises(ProviderAudioError) as raised:
                    provider._open(
                        urllib.request.Request(
                            "https://generativelanguage.googleapis.com/v1beta/test",
                            data=b"{}",
                            method="POST",
                        )
                    )
                self.assertEqual(raised.exception.code, expected_code)
                self.assertTrue(raised.exception.billing_uncertain)
                self.assertTrue(response.closed)

    def test_provider_connect_timeout_and_keepalive_are_pre_send(self):
        import socket

        class FakeSocket:
            def __init__(self):
                self.options = []
                self.timeouts = []

            def setsockopt(self, level, option, value):
                self.options.append((level, option, value))

            def settimeout(self, value):
                self.timeouts.append(value)

        connection = _ProviderHTTPSConnection(
            "generativelanguage.googleapis.com",
            timeout=180,
            response_timeout=180,
        )
        fake_socket = FakeSocket()
        observed_connect_timeouts = []

        def fake_connect(instance):
            observed_connect_timeouts.append(instance.timeout)
            instance.sock = fake_socket

        with patch.object(
            http.client.HTTPSConnection,
            "connect",
            new=fake_connect,
        ):
            connection.connect()

        self.assertEqual(observed_connect_timeouts, [CONNECT_TIMEOUT_SECONDS])
        self.assertEqual(connection.timeout, 180)
        self.assertEqual(fake_socket.timeouts, [180])
        self.assertIn(
            (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
            fake_socket.options,
        )
        if __import__("sys").platform.startswith("linux"):
            for name, value in (
                ("TCP_KEEPIDLE", 30),
                ("TCP_KEEPINTVL", 10),
                ("TCP_KEEPCNT", 6),
            ):
                option = getattr(socket, name, None)
                if option is not None:
                    self.assertIn(
                        (socket.IPPROTO_TCP, option, value),
                        fake_socket.options,
                    )

        class TimedOutConnectOpener:
            def open(self, request, **_kwargs):
                request._provider_timing_callback(
                    "connect_attempt",
                    1_700_000_000.0,
                )
                raise urllib.error.URLError(
                    _ProviderPreSendTimeout("private connection timeout")
                )

        provider = GeminiAudioProvider(
            provider_engine=object(),
            opener=TimedOutConnectOpener(),
        )
        events = []
        request = urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/test",
            data=b"{}",
            method="POST",
        )
        with self.assertRaises(ProviderAudioError) as raised:
            provider._open(
                request,
                request_timing_callback=lambda event, timestamp, **kwargs: (
                    events.append((event, timestamp, kwargs.get("error_code")))
                ),
            )
        self.assertEqual(raised.exception.code, "provider_connection_failed")
        self.assertFalse(raised.exception.billing_uncertain)
        self.assertEqual(
            [event[0] for event in events],
            ["connect_attempt", "failed"],
        )
        self.assertEqual(events[-1][2], "provider_connect_timeout")

    def test_https_first_send_is_timed_before_write_and_connect_is_capped(self):
        class FakeSocket:
            def __init__(self):
                self.options = []
                self.timeouts = []
                self.writes = []

            def setsockopt(self, level, option, value):
                self.options.append((level, option, value))

            def settimeout(self, value):
                self.timeouts.append(value)

            def sendall(self, data):
                self.writes.append(data)

        fake_socket = FakeSocket()
        events = []
        connection = _ProviderHTTPSConnection(
            "generativelanguage.googleapis.com",
            timeout=180,
            response_timeout=10,
            timing_callback=lambda event, *_args, **_kwargs: events.append(
                (event, len(fake_socket.writes))
            ),
        )
        observed_connect_timeouts = []

        def fake_connect(instance):
            observed_connect_timeouts.append(instance.timeout)
            instance.sock = fake_socket

        with patch.object(
            http.client.HTTPSConnection,
            "connect",
            new=fake_connect,
        ):
            connection.send(b"request headers")

        self.assertEqual(observed_connect_timeouts, [10])
        self.assertEqual(
            events,
            [("connect_attempt", 0), ("request_sent", 0)],
        )
        self.assertEqual(fake_socket.writes, [b"request headers"])
        self.assertEqual(fake_socket.timeouts, [10])

        callback_failure_connection = _ProviderHTTPSConnection(
            "generativelanguage.googleapis.com",
            timing_callback=lambda *_args, **_kwargs: (_ for _ in ()).throw(
                OSError("local timing persistence failed")
            ),
        )
        callback_failure_socket = FakeSocket()

        def fake_callback_failure_connect(instance):
            instance.sock = callback_failure_socket

        with patch.object(
            http.client.HTTPSConnection,
            "connect",
            new=fake_callback_failure_connect,
        ):
            callback_failure_connection.send(b"request headers")

        self.assertEqual(callback_failure_socket.writes, [b"request headers"])
        for invalid_timeout in (float("inf"), float("nan"), 10 ** 1000):
            with self.subTest(response_timeout=invalid_timeout):
                invalid_connection = _ProviderHTTPSConnection(
                    "generativelanguage.googleapis.com",
                    timeout=180,
                    response_timeout=invalid_timeout,
                )
                self.assertEqual(invalid_connection._response_timeout, 180)

    def test_spoiler_free_report_includes_request_wait_timing(self):
        plan = self.producer.create_plan(self.adventure)
        job = {
            "job_id": "c" * 32,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "status": "billing_uncertain",
            "stage": "billing_uncertain",
            "outcome": "billing_uncertain",
            "started_at": 1_700_000_000.0,
            "stopped_at": 1_700_001_020.0,
            "continuation_timestamps": [{
                "kind": "continued",
                "at": 1_700_000_001.0,
            }],
            "request_count": 2,
            "requests_started": 2,
            "requests_counted": 2,
            "rate_limit_rejections": 0,
            "failures": [],
            "items": {},
            "warning_codes": [],
            "paths": {},
            "provider_request_diagnostics": [],
            "in_flight": {
                "item_key_sha256": "a" * 64,
            },
        }
        music_timing = self.producer._provider_request_timing_callback(
            job,
            audio_collections.LYRIA_3_CLIP_MODEL,
            "music",
        )
        music_timing("connect_attempt", 1_700_000_000.0)
        self.assertEqual(
            job["in_flight"]["model"],
            audio_collections.LYRIA_3_CLIP_MODEL,
        )
        self.assertEqual(job["in_flight"]["item_kind"], "music")
        music_timing("request_sent", 1_700_000_001.0)
        music_timing(
            "failed",
            1_700_000_301.1,
            error_code="billing_uncertain_timeout",
        )
        job["in_flight"] = {
            "item_key_sha256": "b" * 64,
        }
        speech_timing = self.producer._provider_request_timing_callback(
            job,
            "gemini-3.8-flash-lite-tts",
            "speech",
        )
        speech_timing("connect_attempt", 1_700_001_000.0)
        self.assertEqual(
            job["in_flight"]["model"],
            "gemini-3.8-flash-lite-tts",
        )
        self.assertEqual(job["in_flight"]["item_kind"], "speech")
        speech_timing(
            "failed",
            1_700_001_020.0,
            error_code="provider_connect_timeout",
        )
        self.producer._write_report(job, self.producer._load_plan(plan["plan_hash"]))

        report = self.producer.get_report(job["job_id"]).decode("utf-8")
        self.assertIn("Job started at UTC: 2023-11-14T22:13:20.000Z", report)
        self.assertIn("Job continued at UTC: 2023-11-14T22:13:21.000Z", report)
        self.assertIn("Job stopped at UTC: 2023-11-14T22:30:20.000Z", report)
        self.assertIn(
            "music (lyria-3-clip-preview): connect attempted at UTC "
            "2023-11-14T22:13:20.000Z; request sent at UTC "
            "2023-11-14T22:13:21.000Z; failed at UTC "
            "2023-11-14T22:18:21.100Z; waited 300.1s after send before read timeout",
            report,
        )
        self.assertIn(
            "speech (gemini-3.8-flash-lite-tts): connect attempted at UTC "
            "2023-11-14T22:30:00.000Z; no request bytes sent; failed at UTC "
            "2023-11-14T22:30:20.000Z; connect timed out after 20.0s before send",
            report,
        )
        self.assertNotIn("moonlit manor", report)

    def test_continue_verification_rechecks_disk_and_detects_removed_audio(self):
        plan = self.producer.create_plan(self.adventure)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        grouped_turns = {
            (event_id, turn_index)
            for event_id, groups in descriptor.get(
                "multi_speaker_groups",
                {},
            ).items()
            for group in groups
            for turn_index in group["turn_indices"]
        }
        selected = None
        for event_id, turns in descriptor["script"].items():
            for turn_index, turn in enumerate(turns):
                turn_key = f"{event_id}\0{turn_index}"
                if (
                    turn.get("type") != "sfx"
                    and (event_id, turn_index) not in grouped_turns
                    and not descriptor.get("reusable", {}).get(turn_key)
                    and not descriptor.get("speech_cache", {}).get(turn_key)
                ):
                    selected = (event_id, turn_index, turn)
                    break
            if selected:
                break
        self.assertIsNotNone(selected)
        event_id, turn_index, turn = selected
        job = {
            "job_id": "c" * 32,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "status": "billing_uncertain",
            "requests_counted": 3,
            "hard_request_limit": plan["request_count"],
        }
        item_key = f"speech:{event_id}:{turn_index}"
        model = descriptor["tts_models"][f"{event_id}\0{turn_index}"]
        signature = self.producer._generated_audio_signature(
            job,
            item_key,
            model,
            turn["text"],
            turn["voice_id"],
            _turn_tts_direction(turn),
            None,
        )
        normalized = self.producer._normalize_speech_audio(_test_speech_pcm())
        stored = self.producer._cache_content(normalized)
        digest = _sha256(stored)
        (self.producer.cache_root / f"{signature}.json").write_bytes(
            _canonical_json({
                "content_sha256": digest,
                "filename": f"{digest}.audio",
            })
        )
        first = self.producer._scratch_continue_verification(job, descriptor)
        self.assertEqual(first["verified_clips"], 1)
        self.assertEqual(
            first["remaining_requests"],
            plan["request_count"] - 1,
        )
        (self.producer.cache_root / f"{digest}.audio").unlink()
        second = self.producer._scratch_continue_verification(job, descriptor)
        self.assertEqual(second["verified_clips"], 0)
        self.assertEqual(
            second["remaining_requests"],
            first["remaining_requests"] + 1,
        )
        self.assertNotEqual(
            first["verification_token"],
            second["verification_token"],
        )

    def test_hard_request_limit_stop_preserves_cumulative_count(self):
        plan = self.producer.create_plan(self.adventure)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        job_id = "f" * 32
        self.producer.execute_provider_factory = lambda: GeminiAudioProvider()
        self.producer._save_job({
            "job_id": job_id,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "status": "queued",
            "stage": "queued",
            "approved_plan_hash": plan["plan_hash"],
            "hard_request_limit": 1,
            "requests_started": 1,
            "requests_counted": 1,
            "failures": [],
            "items": {},
            "paths": {},
        })

        def hit_request_limit(_job, _descriptor, provider):
            provider.synthesize_speech("a line", "Kore")

        self.assertTrue(_WORKER_GUARD.acquire(blocking=False))
        try:
            with patch.object(
                self.producer,
                "_render_all",
                side_effect=hit_request_limit,
            ):
                self.producer._run_job(job_id, descriptor)
        finally:
            if _WORKER_GUARD.locked():
                _WORKER_GUARD.release()

        saved = self.producer._load_job(job_id)
        self.assertEqual(saved["status"], "failed")
        self.assertEqual(saved["requests_started"], 1)
        self.assertEqual(saved["requests_counted"], 1)
        self.assertEqual(saved["stop_reason_code"], "request_limit_reached")
        self.assertTrue(self.producer._continue_eligible(saved))
        verification = self.producer.verify_continue_job(job_id)
        self.assertIn(
            "before the next request was sent",
            verification["billing_acknowledgement"],
        )

    def test_continue_verification_matches_saved_two_speaker_request(self):
        adventure, production = self._two_speaker_source_and_turns([
            {"speaker": "mara_vale", "text": "The lamps are lit."},
            {
                "speaker": "second_detective",
                "text": "Then the room is occupied.",
            },
        ])
        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        selected = next(
            (
                event_id,
                group,
            )
            for event_id, groups in descriptor["multi_speaker_groups"].items()
            for group in groups
        )
        event_id, group = selected
        indices = group["turn_indices"]
        turns = descriptor["script"][event_id]
        group_turns = [turns[index] for index in indices]
        request_item_key = (
            f"speech-batch:{event_id}:{indices[0]}-{indices[-1]}"
        )
        provider_turns = [
            {
                "speaker_id": turn["speaker_id"],
                "text": turn["text"],
                "direction": _turn_tts_direction(turn),
            }
            for turn in group_turns
        ]
        job = {
            "job_id": "e" * 32,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "status": "billing_uncertain",
            "requests_counted": 1,
            "hard_request_limit": plan["request_count"],
            "billing_may_have_occurred": True,
            "interrupted_item_label": "the current speech recording",
            "interrupted_item_key_sha256": _sha256(
                request_item_key.encode("utf-8")
            ),
        }
        self.producer._save_job(job)
        signature = self.producer._generated_audio_signature(
            job,
            request_item_key,
            group["model"],
            " ".join(turn["text"] for turn in group_turns),
            _canonical_json(group["speaker_voices"]).decode("utf-8"),
            "",
            None,
            provider_turns,
            group["speaker_voices"],
        )
        stored = self.producer._cache_content(
            self.producer._normalize_speech_audio(_test_speech_pcm())
        )
        digest = _sha256(stored)
        (self.producer.cache_root / f"{signature}.json").write_bytes(
            _canonical_json({
                "content_sha256": digest,
                "filename": f"{digest}.audio",
            })
        )

        verification = self.producer.verify_continue_job(job["job_id"])

        self.assertTrue(verification["interrupted_item_verified"])
        self.assertIn(
            "verified intact on disk",
            verification["billing_acknowledgement"],
        )
        self.assertIn(
            "will not be requested again",
            verification["billing_acknowledgement"],
        )

    def test_continue_verification_uses_music_cache_map_fallback(self):
        content_hash = "f" * 64
        descriptor = {
            "script": {},
            "music": [{
                "model": "lyria-3-clip-preview",
                "prompt": "A prepared instrumental cue.",
                "duration_seconds": 30,
            }],
            "music_cache_by_cue": {
                "0": {
                    "key_sha256": "e" * 64,
                    "content_sha256": content_hash,
                },
            },
            "adventure": {"metadata": {"theme_id": "theme-1"}},
            "events": [],
            "production": {},
        }
        job = {
            "job_id": "f" * 32,
            "plan_hash": "d" * 64,
            "mode": "execute",
            "status": "billing_uncertain",
        }
        cached_music = {
            "audio": _test_wav(),
            "content_sha256": content_hash,
        }
        with patch.object(
            self.producer,
            "_read_music_cache",
            return_value=cached_music,
        ) as read_music:
            summary = self.producer._job_work_summary(job, descriptor)
            verification = self.producer._scratch_continue_verification(
                job,
                descriptor,
            )
        self.assertEqual(summary["cached_items"], 1)
        self.assertEqual(verification["verified_clips"], 1)
        self.assertEqual(verification["remaining_requests"], 0)
        self.assertTrue(any(
            call.args[0] == "e" * 64
            and call.kwargs.get("expected_content_sha256") == content_hash
            for call in read_music.call_args_list
        ))

    def test_continue_locks_batching_checks_budget_and_requeues_verified_plan(self):
        plan = self.producer.create_plan(self.adventure)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        combine_setting = descriptor.get(
            "combine_two_speaker_scenes",
            descriptor.get("production", {}).get(
                "combine_two_speaker_scenes",
                False,
            ),
        )
        job_id = "d" * 32
        interrupted_item_key = next(
            f"speech:{event_id}:{turn_index}"
            for event_id, turns in descriptor["script"].items()
            for turn_index, turn in enumerate(turns)
            if turn.get("type") != "sfx"
        )
        interrupted_item_key_sha256 = _sha256(
            interrupted_item_key.encode("utf-8")
        )
        self.producer.options["batch_audio_execution_enabled"] = True
        self.producer._save_job({
            "job_id": job_id,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "status": "billing_uncertain",
            "stage": "billing_uncertain",
            "combine_two_speaker_scenes": combine_setting,
            "requests_counted": 1,
            "hard_request_limit": plan["request_count"],
            "stop_reason_code": "provider_timeout",
            "stop_reason_title": "Timed out after 5 minutes waiting for Google",
            "billing_may_have_occurred": True,
            "interrupted_item_key_sha256": interrupted_item_key_sha256,
        })
        verification = self.producer.verify_continue_job(job_id)
        self.assertTrue(verification["billing_may_have_occurred"])
        self.assertFalse(verification["interrupted_item_verified"])
        self.assertIn(
            "even though no usable clip was saved",
            verification["billing_acknowledgement"],
        )
        self.assertIn(
            "re-request that missing clip",
            verification["billing_acknowledgement"],
        )
        self.assertEqual(
            verification["minimum_request_limit"],
            verification["already_sent"] + verification["remaining_requests"],
        )
        self.assertEqual(
            verification["maximum_request_limit"],
            batch_producer.MAX_PROVIDER_REQUESTS,
        )
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.continue_job(
                job_id,
                verification_token=verification["verification_token"],
                confirm_continue=True,
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=verification["minimum_request_limit"] - 1,
            )
        self.assertEqual(raised.exception.code, "spend_approval_required")
        self.producer._worker = SimpleNamespace(is_alive=lambda: True)
        try:
            with self.assertRaises(BatchProductionError) as raised:
                self.producer.continue_job(
                    job_id,
                    verification_token=verification["verification_token"],
                    confirm_continue=True,
                    confirm_spend=True,
                    approved_plan_hash=plan["plan_hash"],
                    hard_request_limit=verification["minimum_request_limit"],
                )
            self.assertEqual(raised.exception.code, "worker_busy")
        finally:
            self.producer._worker = None

        class FailingWorker:
            def __init__(self, **_kwargs):
                pass

            def start(self):
                raise RuntimeError("thread start failed")

            def is_alive(self):
                return False

        with patch(
            "mystery_phone.batch_producer.threading.Thread",
            FailingWorker,
        ):
            with self.assertRaises(BatchProductionError) as raised:
                self.producer.continue_job(
                    job_id,
                    verification_token=verification["verification_token"],
                    confirm_continue=True,
                    confirm_spend=True,
                    approved_plan_hash=plan["plan_hash"],
                    hard_request_limit=verification["minimum_request_limit"],
                )
        self.assertEqual(raised.exception.code, "continue_start_failed")
        restored = self.producer._load_job(job_id)
        self.assertEqual(restored["status"], "billing_uncertain")
        self.assertTrue(restored["billing_may_have_occurred"])
        self.assertTrue(_WORKER_GUARD.acquire(blocking=False))
        _WORKER_GUARD.release()

        class DeferredWorker:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
                self.running = False

            def start(self):
                self.running = True

            def is_alive(self):
                return self.running

        with patch(
            "mystery_phone.batch_producer.threading.Thread",
            DeferredWorker,
        ):
            continued = self.producer.continue_job(
                job_id,
                verification_token=verification["verification_token"],
                confirm_continue=True,
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=verification["minimum_request_limit"],
            )
        try:
            self.assertEqual(continued["status"], "queued")
            self.assertNotIn("interrupted_item_key_sha256", continued)
            self.assertNotIn(
                "interrupted_item_key_sha256",
                continued.get("continued_from_stop", {}),
            )
            saved = self.producer._load_job(job_id)
            self.assertEqual(
                saved["hard_request_limit"],
                verification["minimum_request_limit"],
            )
            self.assertEqual(
                saved["continued_from_stop"]["stop_reason_code"],
                "provider_timeout",
            )
            self.assertEqual(
                saved["continued_from_stop"]["interrupted_item_key_sha256"],
                interrupted_item_key_sha256,
            )
            self.assertNotIn("stop_reason_title", saved)
        finally:
            self.producer._worker = None
            if _WORKER_GUARD.locked():
                _WORKER_GUARD.release()

    def test_continue_runs_two_speaker_plan_through_mixing_and_import(self):
        adventure, production = self._two_speaker_source_and_turns([
            {"speaker": "mara_vale", "text": "The lamps are lit."},
            {
                "speaker": "second_detective",
                "text": "Then the room is occupied.",
            },
        ])
        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        job_id = "b" * 32
        self.producer.options["batch_audio_execution_enabled"] = True
        self.producer._save_job({
            "job_id": job_id,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "status": "billing_uncertain",
            "stage": "billing_uncertain",
            "combine_two_speaker_scenes": descriptor.get(
                "combine_two_speaker_scenes",
                descriptor.get("production", {}).get(
                    "combine_two_speaker_scenes",
                    False,
                ),
            ),
            "requests_counted": 0,
            "requests_started": 0,
            "hard_request_limit": plan["request_count"],
            "stop_reason_code": "provider_timeout",
            "billing_may_have_occurred": True,
            "rate_limited_models": {"gemini-3.8-flash-tts": {"status": "rate_limited"}},
            "tts_model_status": {"gemini-3.8-flash-tts": {"status": "rate_limited"}},
            "items": {},
            "paths": {},
            "failures": [{
                "code": "billing_uncertain_timeout",
                "stage": "provider_request",
                "message": "The provider response timed out.",
                "retry_possible": False,
            }],
        })
        verification = self.producer.verify_continue_job(job_id)
        provider = GeminiAudioProvider()
        speech_audio = _test_speech_pcm()
        group_calls = []

        def synthesize_group(turns, voice_map, model, **_kwargs):
            group_calls.append((turns, voice_map, model))
            return speech_audio

        self.producer.execute_provider_factory = lambda: provider
        with (
            patch.object(
                provider,
                "synthesize_speech",
                return_value=speech_audio,
            ),
            patch.object(
                provider,
                "synthesize_multi_speaker_speech",
                side_effect=synthesize_group,
            ),
            patch.object(provider, "generate_music", return_value=_test_wav()),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            continued = self.producer.continue_job(
                job_id,
                verification_token=verification["verification_token"],
                confirm_continue=True,
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=verification["minimum_request_limit"],
            )
            completed = self._wait(continued["job_id"])

        self.assertEqual(
            completed["status"],
            "completed",
            (
                f"Failures: {completed.get('failures')!r}\n"
                f"Report: {(self.producer.get_report(job_id) or b'').decode('utf-8')}"
            ),
        )
        self.assertTrue(completed["package_available"])
        self.assertTrue(self.producer.get_package(job_id).startswith(b"PK"))
        self.assertGreaterEqual(len(group_calls), 1)
        self.assertEqual(
            completed["requests_started"],
            verification["remaining_requests"],
        )
        self.assertEqual(
            completed["requests_counted"],
            verification["remaining_requests"],
        )
        self.assertEqual(
            completed["story_pieces_ready"],
            completed["story_pieces_total"],
        )
        self.assertEqual(
            completed["progress_message"],
            "Step 3 of 3: Mixing finished scenes & packaging · Story package complete",
        )
        report = self.producer.get_report(job_id).decode("utf-8")
        self.assertEqual(completed["outcome"], "ready")
        self.assertIn("Outcome: READY", report)
        self.assertIn("Failure codes: none", report)
        self.assertNotIn(
            "provider_request:billing_uncertain_timeout",
            report,
        )
        self.assertNotIn("Why production stopped:", report)
        saved_job = self.producer._load_job(job_id)
        self.assertEqual(saved_job.get("failures"), [])
        self.assertNotIn("stop_reason_code", saved_job)
        self.assertNotIn("stop_reason_title", saved_job)
        self.assertNotIn("stop_reason_detail", saved_job)
        self.assertNotIn("billing_may_have_occurred", saved_job)
        self.assertEqual(
            saved_job["recovered_failures"][0]["code"],
            "billing_uncertain_timeout",
        )

    def test_pre_send_failure_continues_at_the_exact_request_limit(self):
        adventure, production = self._two_speaker_source_and_turns([
            {"speaker": "mara_vale", "text": "The lamps are lit."},
            {
                "speaker": "second_detective",
                "text": "Then the room is occupied.",
            },
        ])
        plan = self.producer.create_plan(adventure, production)
        provider = GeminiAudioProvider()
        failed_once = False

        def pre_send_failure():
            nonlocal failed_once
            if not failed_once:
                failed_once = True
                raise ProviderAudioError(
                    "provider_connection_failed",
                    "The provider connection could not be established; no request was sent.",
                )

        def synthesize(*_args, **_kwargs):
            pre_send_failure()
            return _test_speech_pcm()

        def synthesize_group(*_args, **_kwargs):
            pre_send_failure()
            return _test_speech_pcm()

        def generate_music(*_args, **_kwargs):
            pre_send_failure()
            return _test_wav()

        self.producer.options["batch_audio_execution_enabled"] = True
        self.producer.execute_provider_factory = lambda: provider
        with (
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(
                provider,
                "synthesize_multi_speaker_speech",
                side_effect=synthesize_group,
            ),
            patch.object(provider, "generate_music", side_effect=generate_music),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            stopped = self._wait(queued["job_id"])
            self.assertEqual(stopped["status"], "failed", stopped)
            self.assertEqual(stopped["stop_reason_code"], "provider_connection_failed")
            self.assertEqual(stopped["requests_started"], 1)
            self.assertEqual(stopped["requests_counted"], 0)
            self.assertEqual(
                self.producer._load_job(queued["job_id"])["pre_send_failures"],
                1,
            )

            verification = self.producer.verify_continue_job(queued["job_id"])
            self.assertEqual(
                verification["minimum_request_limit"],
                plan["request_count"],
            )
            continued = self.producer.continue_job(
                queued["job_id"],
                verification_token=verification["verification_token"],
                confirm_continue=True,
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=verification["minimum_request_limit"],
            )
            completed = self._wait(continued["job_id"])

        self.assertIn(
            completed["status"],
            {"completed", "needs_review"},
            (
                f"Failures: {completed.get('failures')!r}\n"
                f"Report: {(self.producer.get_report(queued['job_id']) or b'').decode('utf-8')}"
            ),
        )
        self.assertEqual(completed["requests_counted"], verification["minimum_request_limit"])
        self.assertEqual(
            completed["requests_started"],
            verification["remaining_requests"] + 1,
        )
        self.assertEqual(
            self.producer._load_job(queued["job_id"])["pre_send_failures"],
            1,
        )
        self.assertTrue(completed["package_available"])
        package = self.producer.get_package(queued["job_id"])
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            self.assertIn("adventure.json", archive.namelist())
            self.assertIsInstance(
                json.loads(archive.read("adventure.json")),
                dict,
            )

    def test_continue_regenerates_deleted_shared_group_cache_once(self):
        turns = [
            {"speaker": "mara_vale", "text": "The north gate is open."},
            {"speaker": "second_detective", "text": "Then the road is clear."},
            {"speaker": "mara_vale", "text": "Only until the bells ring."},
            {"speaker": "second_detective", "text": "We should move now."},
        ]
        adventure, production = self._two_speaker_source_and_turns(turns)
        production["audio_script"]["events"]["replay:1"] = copy.deepcopy(
            turns
        )
        initial_plan = self.producer.create_plan(adventure, production)
        initial_descriptor = self.producer._load_plan(initial_plan["plan_hash"])
        speech_audio = _pcm_to_wav(_test_speech_pcm())
        grouped_turns = set()
        for event_id, groups in initial_descriptor["multi_speaker_groups"].items():
            for group in groups:
                self.producer._write_speech_cache(
                    group["cache_key_sha256"],
                    speech_audio,
                    {"mode": "execute"},
                )
                grouped_turns.update(
                    (event_id, turn_index)
                    for turn_index in group["turn_indices"]
                )
        for event_id, script_turns in initial_descriptor["script"].items():
            for turn_index, turn in enumerate(script_turns):
                if (
                    turn.get("type") == "sfx"
                    or (event_id, turn_index) in grouped_turns
                ):
                    continue
                cache_key = self.producer._speech_cache_key(
                    turn,
                    initial_descriptor["tts_models"][
                        f"{event_id}\0{turn_index}"
                    ],
                )
                self.producer._write_speech_cache(
                    cache_key,
                    speech_audio,
                    {"mode": "execute"},
                )
        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        stage_group = descriptor["multi_speaker_groups"]["stage:1"][0]
        replay_group = descriptor["multi_speaker_groups"]["replay:1"][0]
        self.assertIsInstance(stage_group.get("speech_cache"), dict)
        self.assertTrue(replay_group["in_plan_cache_hit"])
        self.assertEqual(
            stage_group["cache_key_sha256"],
            replay_group["cache_key_sha256"],
        )
        self.assertEqual(plan["request_count"], 0)
        cache_key = stage_group["cache_key_sha256"]
        old_cache_hashes = {
            stage_group["speech_cache"]["master_sha256"],
            stage_group["speech_cache"]["telephone_sha256"],
        }
        for suffix in (".json", ".master.wav", ".telephone.wav"):
            (self.producer.speech_cache_root / f"{cache_key}{suffix}").unlink()

        job_id = "a" * 32
        self.producer._save_job({
            "job_id": job_id,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "status": "billing_uncertain",
            "stage": "billing_uncertain",
            "combine_two_speaker_scenes": True,
            "requests_counted": initial_plan["request_count"],
            "requests_started": initial_plan["request_count"],
            "hard_request_limit": initial_plan["request_count"],
            "stop_reason_code": "provider_timeout",
            "billing_may_have_occurred": True,
            "interrupted_item_key_sha256": _sha256(
                b"speech-batch:stage:1:0-3"
            ),
            "warning_codes": [],
            "items": {},
            "paths": {},
            "failures": [],
        })
        verification = self.producer.verify_continue_job(job_id)
        self.assertEqual(
            verification["verified_clips"],
            self.producer._item_count(descriptor) - 8,
        )
        self.assertEqual(verification["remaining_requests"], 1)
        self.assertFalse(verification["interrupted_item_verified"])
        self.producer.options["batch_audio_execution_enabled"] = True
        second_provider = GeminiAudioProvider()
        second_group_calls = []
        regenerated_speech = _test_speech_pcm(1.4)
        self.producer.execute_provider_factory = lambda: second_provider

        with (
            patch.object(
                second_provider,
                "synthesize_speech",
                return_value=regenerated_speech,
            ),
            patch.object(
                second_provider,
                "synthesize_multi_speaker_speech",
                side_effect=lambda *args, **_kwargs: (
                    second_group_calls.append(args) or regenerated_speech
                ),
            ),
            patch.object(second_provider, "generate_music", return_value=_test_wav()),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            continued = self.producer.continue_job(
                job_id,
                verification_token=verification["verification_token"],
                confirm_continue=True,
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=verification["minimum_request_limit"],
            )
            completed = self._wait(continued["job_id"])

        self.assertIn(
            completed["status"],
            {"completed", "needs_review"},
            (
                f"Failures: {completed.get('failures')!r}\n"
                f"Report: {(self.producer.get_report(job_id) or b'').decode('utf-8')}"
            ),
        )
        self.assertEqual(len(second_group_calls), 1)
        self.assertTrue(completed["package_available"])
        self.assertEqual(
            completed["requests_counted"],
            initial_plan["request_count"] + 1,
        )
        self.assertEqual(
            completed["requests_started"],
            initial_plan["request_count"] + 1,
        )
        refreshed_cache = self.producer._read_speech_cache(cache_key)
        self.assertIsNotNone(refreshed_cache)
        self.assertNotIn(refreshed_cache["master_sha256"], old_cache_hashes)
        self.assertNotIn(refreshed_cache["telephone_sha256"], old_cache_hashes)
        self.assertEqual(
            completed["story_pieces_ready"],
            completed["story_pieces_total"],
        )

    def test_response_writes_close_cleanly_when_a_client_disconnects(self):
        class DisconnectedWriter:
            def __init__(self, error):
                self.error = error

            def write(self, _content):
                raise self.error

        for send_method, error in (
            ("bytes", BrokenPipeError()),
            ("download", ConnectionResetError()),
        ):
            with self.subTest(error=type(error).__name__):
                headers = []
                handler = SimpleNamespace(
                    close_connection=False,
                    wfile=DisconnectedWriter(error),
                    send_response=lambda _status: None,
                    send_header=lambda name, value: headers.append((name, value)),
                    end_headers=lambda: None,
                )
                handler._headers = lambda content_type, length: (
                    AudioLibraryManagementHandler._headers(
                        handler,
                        content_type,
                        length,
                    )
                )
                handler._write_response_body = lambda content: (
                    AudioLibraryManagementHandler._write_response_body(
                        handler,
                        content,
                    )
                )
                if send_method == "bytes":
                    AudioLibraryManagementHandler._send_bytes(
                        handler,
                        200,
                        b"saved package bytes",
                        "application/zip",
                    )
                else:
                    AudioLibraryManagementHandler._send_download(
                        handler,
                        b"saved package bytes",
                        "application/zip",
                        "saved-package.zip",
                    )
                self.assertTrue(handler.close_connection)
                self.assertIn(("Content-Length", "19"), headers)
                self.assertIn(("X-Content-Type-Options", "nosniff"), headers)

    def _wait(self, job_id, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.producer.get_job(job_id)
            worker = self.producer._worker
            if job and job["status"] in {
                "completed",
                "needs_review",
                "failed",
                "billing_uncertain",
                "cancelled",
                "paused",
            } and job.get("report_available") and (
                worker is None or not worker.is_alive()
            ):
                return job
            time.sleep(0.05)
        self.fail("Batch producer worker did not reach a stable state.")

    def _phrase_spec(
        self,
        slug="operator-greeting",
        title="Operator Greeting",
        *,
        phrase_slot="opening",
        theme_scope="generic",
        role="operator",
        character_id="operator",
        voice_id="Kore",
        spoken_text="Good evening. Please hold the line.",
        tts_model=None,
        performance_direction=None,
    ):
        phrase = {
            "slug": slug,
            "title": title,
            "phrase_slot": phrase_slot,
            "theme_scope": theme_scope,
            "role": role,
            "character_id": character_id,
            "voice_id": voice_id,
            "spoken_text": spoken_text,
        }
        if tts_model is not None:
            phrase["tts_model"] = tts_model
        if performance_direction is not None:
            phrase["performance_direction"] = performance_direction
        return phrase

    def _add_reusable_phrase(self, **phrase_options):
        phrase = self._phrase_spec(**phrase_options)
        plan = self.producer.create_phrase_plan([phrase])
        descriptor = json.loads(
            (self.producer.phrase_plans_root / f"{plan['plan_hash']}.json")
            .read_text(encoding="utf-8")
        )
        item = descriptor["items"][0]
        return self.library.add_reusable_voice_phrase(
            item["asset_id"],
            _pcm_to_wav(_test_speech_pcm()),
            f"{item['asset_id']}.wav",
            item["metadata"],
        )

    def _wait_phrase_batch(self, job_id, timeout=30, producer=None):
        producer = producer or self.producer
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = producer.get_phrase_batch_job(job_id)
            worker = producer._phrase_batch_worker
            if (
                job
                and job["status"]
                in {
                    "completed",
                    "needs_review",
                    "failed",
                    "rate_limited",
                    "billing_uncertain",
                    "cancelled",
                }
                and job.get("report_available")
                and (worker is None or not worker.is_alive())
            ):
                return job
            time.sleep(0.05)
        self.fail("Phrase batch worker did not reach a stable state.")

    def _write_recent_job(
        self,
        producer,
        *,
        job_id,
        status,
        updated_at,
        completed_items,
        import_status="unknown",
        import_summary=None,
    ):
        paths = {"import_status": import_status}
        job = {
            "job_id": job_id,
            "status": status,
            "stage": "audio_resolution" if status == "failed" else "review",
            "completed_items": completed_items,
            "total_items": 41,
            "updated_at": updated_at,
            "paths": paths,
            "package_available": import_summary is not None,
        }
        if import_summary is not None:
            package_path = producer.packages_root / f"{job_id}.zip"
            with zipfile.ZipFile(package_path, "w") as package:
                package.writestr(
                    "sources/production-review-report.json",
                    json.dumps({
                        "schema_version": 1,
                        "outcome": "needs_review",
                        "spoiler_policy": "No answers or authored story text included.",
                    }),
                )
            import_report_path = producer.reports_root / f"import-{job_id}.txt"
            import_report_path.write_text("Safe test import report.\n", encoding="utf-8")
            paths.update({
                "package": str(package_path),
                "import_report": str(import_report_path),
            })
            job["import_summary"] = import_summary
        (producer.jobs_root / f"{job_id}.json").write_text(
            json.dumps(job),
            encoding="utf-8",
        )
        return job

    def test_import_saved_package_marks_a_locally_imported_revision_ready(self):
        job_id = "6" * 32
        self._write_recent_job(
            self.producer,
            job_id=job_id,
            status="needs_review",
            updated_at=time.time(),
            completed_items=41,
            import_status="needs_review",
            import_summary="The previous import was held for review.",
        )
        package_path = self.producer.packages_root / f"{job_id}.zip"
        package_path.write_bytes(self.source_package.read_bytes())
        (self.producer.reports_root / f"import-{job_id}.txt").unlink()

        updated = self.producer.import_saved_package(job_id)

        self.assertEqual(updated["status"], "completed")
        self.assertEqual(updated["import_status"], "ready")
        self.assertEqual(updated["paths"]["import_status"], "ready")
        self.assertIsNone(updated["import_summary"])
        self.assertTrue(
            updated["import_report_endpoint"].endswith(
                f"{job_id}/import-report"
            )
        )
        self.assertIn(
            b"Playback readiness: ready",
            (self.producer.reports_root / f"import-{job_id}.txt").read_bytes(),
        )

    def test_plan_is_network_free_and_resolves_complete_event_set(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("network call")):
            plan = self.producer.create_plan(self.adventure)
        self.assertEqual(plan["event_count"], 27)
        self.assertEqual(plan["request_count"], 23)
        self.assertEqual(plan["provider_calls"], 0)
        self.assertTrue(plan["network_free"])
        self.assertIn("plan_hash", plan)
        self.assertEqual(plan["estimated_cost_usd"]["known_lyria_usd"], 0)

    def test_check_story_plan_returns_history_and_production_advisory_groups(self):
        self.store.import_packages([self.source_package])
        draft = json.loads(json.dumps(self.adventure))
        draft["adventure_id"] = "assignment26-variety-draft"
        speaker = next(
            character
            for character in draft["characters"]
            if character.get("role") != "operator"
        )
        speaker["voice_id"] = "Achernar"
        draft["characters"].append({
            "id": "second_detective",
            "name": "Inspector Vale",
            "role": "character",
            "performance_direction": "Calm and precise.",
            "voice_id": "Puck",
        })
        lite = "gemini-3.8-flash-lite-tts"
        audio_script = {
            "schema_version": 1,
            "events": {
                "stage:1": [
                    {
                        "speaker": speaker["id"],
                        "voice_effect": "tannoy",
                        "tts_model": lite,
                        "text": "The north gate is open.",
                    },
                    {
                        "speaker": "second_detective",
                        "voice_effect": "tannoy",
                        "tts_model": lite,
                        "text": "Then the road is clear.",
                    }
                ]
            },
        }
        prior = copy.deepcopy(draft)
        prior_id = "assignment26-variety-prior"
        prior["adventure_id"] = prior_id
        prior_entry = batch_producer.history_ledger.entry_from_adventure(
            prior,
            time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
            audio_script=audio_script,
        )
        with self.store._locked():
            ledger = self.store._read_history_ledger()
            ledger["entries"][prior_id] = prior_entry
            self.store._write_history_ledger(ledger)

        with patch.object(
            batch_producer.history_ledger,
            "variety_advisories",
            wraps=batch_producer.history_ledger.variety_advisories,
        ) as analyze_variety:
            plan = self.producer.create_plan(
                draft,
                {
                    "voice_model": "unsupported legacy spelling",
                    "audio_script": audio_script,
                },
            )

        self.assertTrue(
            any(
                "reuses a 4-digit code" in warning
                for warning in plan["variety_advisories"]
            )
        )
        self.assertTrue(
            any(
                "voice_model" in warning
                for warning in plan["production_preflight_warnings"]
            )
        )
        self.assertEqual(plan["planned_multi_speaker_calls"], 1)
        self.assertEqual(
            plan["speech_model_breakdown"][lite]["planned"],
            1,
        )
        variety_warning = next(
            (
                warning
                for warning in plan["variety_advisories"]
                if "Overused recent voices" in warning
            ),
            "",
        )
        self.assertIn("Achernar", variety_warning)
        self.assertIn("Puck", variety_warning)
        self.assertEqual(
            analyze_variety.call_args.kwargs["audio_script"],
            audio_script,
        )
        self.assertTrue(plan["network_free"])
        self.assertEqual(plan["provider_calls"], 0)

    def test_full_length_radio_drama_stage_passes_network_free_preflight(self):
        adventure = json.loads(json.dumps(self.adventure))
        stage = adventure["case"]["stages"][0]
        stage.pop("dialogue_turns", None)
        stage["caller_speech"] = (
            Path(__file__).parent
            .joinpath("fixtures", "prepared_radio_drama_dialogue.txt")
            .read_text(encoding="utf-8")
        )
        self.assertGreaterEqual(len(stage["caller_speech"].split()), 450)
        self.assertLessEqual(len(stage["caller_speech"].split()), 600)
        engine.validate_case_data(
            adventure["case"],
            max_lives=5,
            difficulty=adventure["metadata"]["difficulty"],
            prepared=True,
        )
        speaker = next(
            character
            for character in adventure["characters"]
            if character["role"] != "operator"
        )
        authored_stage_events = [
            {"speaker": speaker["id"], "text": "Short recorded test line."}
        ]
        production = {
            "audio_script": {
                "schema_version": 1,
                "events": {
                    event_id: authored_stage_events
                    for event_id in ("stage:1", "replay:1", "resume:1")
                },
            },
        }

        with patch(
            "urllib.request.urlopen",
            side_effect=AssertionError("network call"),
        ):
            plan = self.producer.create_plan(adventure, production)

        self.assertEqual(plan["provider_calls"], 0)
        self.assertTrue(plan["network_free"])

        schema = json.loads(
            (
                Path(__file__).parents[1]
                / "schemas"
                / "prepared-adventure-v1.schema.json"
            ).read_text(encoding="utf-8")
        )
        schema_limit = schema["$defs"]["stage"]["properties"]["caller_speech"][
            "maxLength"
        ]

        self.assertEqual(
            schema_limit,
            engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS,
        )

    def _add_core_foley(self, asset_id="core_foley.sfx.coastal_moorland_gale"):
        variant = audio_library.OFFLINE_FOLEY_BY_ID[asset_id]
        return self.library.add_recording(
            asset_id,
            audio_library.generate_offline_foley_wav(asset_id),
            f"{asset_id}.wav",
            audio_library._offline_foley_metadata(variant),
        )

    def _install_ambience_repair_fixture(self, peak_dbfs=None):
        package_path = self.root / "ambience-repair-source.zip"
        with zipfile.ZipFile(self.source_package) as source:
            files = {
                name: source.read(name)
                for name in source.namelist()
            }
        frames = 16000
        samples = [
            int(3000 * math.sin(2 * math.pi * 440 * index / 8000))
            for index in range(frames)
        ]
        if peak_dbfs is not None:
            samples[0] = round(
                32767 * audio_mixer.gain_from_db(peak_dbfs)
            )
        stream = io.BytesIO()
        with wave.open(stream, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(8000)
            output.writeframes(struct.pack(f"<{frames}h", *samples))
        event_path = "audio/opening.wav"
        files[event_path] = stream.getvalue()
        manifest = json.loads(files["manifest.json"])
        manifest["files"][event_path] = _sha256(files[event_path])
        files["manifest.json"] = json.dumps(
            manifest,
            sort_keys=True,
            indent=2,
        ).encode("utf-8")
        with zipfile.ZipFile(
            package_path,
            "w",
            compression=zipfile.ZIP_STORED,
        ) as destination:
            for name, content in sorted(files.items()):
                destination.writestr(name, content)
        imported = self.store.import_packages([package_path])[0]
        self.assertEqual(imported["playback_readiness"], "ready")
        asset = self._add_core_foley("core_foley.sfx.rain_windowpane")
        production = {
            "sfx_cues": [{
                "event_id": "opening",
                "asset_id": asset["id"],
                "revision": 1,
                "start_seconds": 0,
                "loop": True,
                "gain_db": -20,
            }],
        }
        return imported, asset, production

    def test_installed_ambience_repair_preview_execute_and_prevent_double_layer(self):
        imported, asset, production = self._install_ambience_repair_fixture()
        adventure_id = imported["adventure_id"]
        revision = imported["revision"]
        self.store.save_history_feedback(
            adventure_id,
            revision,
            5,
            "Keep the quiet rain bed.",
        )
        history_before = self.store.history_ledger_path.read_bytes()
        catalog_before = self.library.catalog_path.read_bytes()
        revision_info = self.store._read_registry()["adventures"][
            adventure_id
        ]["revisions"][str(revision)]
        revision_root, _manifest, _adventure = self.store._read_installed_adventure(
            adventure_id,
            revision,
            revision_info,
        )
        event_path = revision_root / "audio" / "opening.wav"
        input_audio = event_path.read_bytes()
        manifest_path = revision_root / "manifest.json"
        manifest_before = manifest_path.read_bytes()
        registry_before = self.store._read_registry()

        self.producer.options["batch_audio_execution_enabled"] = False
        with (
            patch.object(
                self.producer.provider,
                "synthesize_speech",
                side_effect=AssertionError("repair attempted speech generation"),
            ),
            patch.object(
                self.producer.provider,
                "generate_music",
                side_effect=AssertionError("repair attempted music generation"),
            ),
        ):
            preview = self.producer.preview_installed_ambience_repair(
                adventure_id,
                revision,
                production,
            )
            self.assertEqual(preview["status"], "preview")
            self.assertTrue(preview["dry_run"])
            self.assertEqual(
                [event["event_id"] for event in preview["events"]],
                ["opening"],
            )
            self.assertEqual(preview["events"][0]["cues"][0]["asset_id"], asset["id"])
            self.assertEqual(preview["provider_calls"], 0)
            self.assertEqual(preview["estimated_cost_gbp"], 0.0)
            self.assertEqual(preview["master_files_required"], 0)
            preview_report = (
                self.producer.ambience_repair_reports_root
                / preview["report"]
            ).read_text(encoding="utf-8")
            self.assertIn("Outcome: PREVIEW READY", preview_report)
            self.assertIn("Estimated cost: £0.00", preview_report)
            self.assertEqual(event_path.read_bytes(), input_audio)
            self.assertEqual(manifest_path.read_bytes(), manifest_before)
            self.assertEqual(
                self.store.history_ledger_path.read_bytes(),
                history_before,
            )

            repaired = self.producer.execute_installed_ambience_repair(
                adventure_id,
                revision,
                production,
                preview_hash=preview["preview_hash"],
            )

        self.assertEqual(repaired["status"], "completed")
        self.assertEqual(repaired["updated_events"], ["opening"])
        self.assertEqual(repaired["provider_calls"], 0)
        self.assertEqual(repaired["estimated_cost_gbp"], 0.0)
        self.assertEqual(repaired["master_files_required"], 0)
        completed_report = (
            self.producer.ambience_repair_reports_root
            / repaired["report"]
        ).read_text(encoding="utf-8")
        self.assertIn("Outcome: SUCCESS", completed_report)
        output_audio = event_path.read_bytes()
        self.assertNotEqual(output_audio, input_audio)
        self.assertEqual(self.store.history_ledger_path.read_bytes(), history_before)
        self.assertEqual(self.library.catalog_path.read_bytes(), catalog_before)
        manifest = json.loads(manifest_path.read_bytes())
        repair_marker = manifest["ambience_repairs"]["opening"]
        self.assertEqual(repair_marker["status"], "repaired")
        self.assertEqual(repair_marker["output_sha256"], _sha256(output_audio))
        self.assertEqual(
            self.store._read_registry()["adventures"][adventure_id]["revisions"][
                str(revision)
            ]["installed_manifest_sha256"],
            _sha256(manifest_path.read_bytes()),
        )
        with self.assertRaises(BatchProductionError) as repeated:
            self.producer.preview_installed_ambience_repair(
                adventure_id,
                revision,
                production,
            )
        self.assertEqual(
            repeated.exception.code,
            "ambience_repair_double_layer_blocked",
        )
        manifest["files"]["audio/opening.wav"] = _sha256(input_audio)
        manifest_after_unmix = json.dumps(
            manifest,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        event_path.write_bytes(input_audio)
        manifest_path.write_bytes(manifest_after_unmix)
        registry_after_unmix = self.store._read_registry()
        revision_after_unmix = registry_after_unmix["adventures"][
            adventure_id
        ]["revisions"][str(revision)]
        revision_after_unmix["file_hashes"]["audio/opening.wav"] = _sha256(
            input_audio
        )
        revision_after_unmix["file_hashes"]["manifest.json"] = _sha256(
            manifest_after_unmix
        )
        revision_after_unmix["installed_manifest_sha256"] = _sha256(
            manifest_after_unmix
        )
        self.store._write_registry(registry_after_unmix)
        with self.assertRaises(BatchProductionError) as unmix_not_confirmed:
            self.producer.preview_installed_ambience_repair(
                adventure_id,
                revision,
                production,
            )
        self.assertEqual(
            unmix_not_confirmed.exception.code,
            "ambience_repair_double_layer_blocked",
        )
        confirmed_unmix = self.producer.preview_installed_ambience_repair(
            adventure_id,
            revision,
            production,
            confirmed_unmixed=True,
        )
        self.assertEqual(confirmed_unmix["status"], "preview")
        self.assertEqual(
            [event["event_id"] for event in confirmed_unmix["events"]],
            ["opening"],
        )
        self.assertEqual(
            self.store.history_ledger_path.read_bytes(),
            history_before,
        )

    def test_installed_ambience_repair_scales_hot_speech_before_quantizing(self):
        imported, _asset, production = self._install_ambience_repair_fixture(
            peak_dbfs=-0.54,
        )
        revision_info = self.store._read_registry()["adventures"][
            imported["adventure_id"]
        ]["revisions"][str(imported["revision"])]
        revision_root, _manifest, adventure = self.store._read_installed_adventure(
            imported["adventure_id"],
            imported["revision"],
            revision_info,
        )
        event_path = revision_root.joinpath(
            *prepared_adventures.PurePosixPath(
                adventure["playback_events"]["opening"]["file"]
            ).parts
        )
        input_samples = audio_mixer._read_telephone_wav(event_path.read_bytes())
        input_peak_dbfs = 20 * math.log10(
            max(abs(sample) for sample in input_samples) / 32768
        )
        self.assertAlmostEqual(input_peak_dbfs, -0.54, places=2)
        preview = self.producer.preview_installed_ambience_repair(
            imported["adventure_id"],
            imported["revision"],
            production,
        )
        repaired = self.producer.execute_installed_ambience_repair(
            imported["adventure_id"],
            imported["revision"],
            production,
            preview_hash=preview["preview_hash"],
        )

        self.assertEqual(repaired["status"], "completed")
        revision_info = self.store._read_registry()["adventures"][
            imported["adventure_id"]
        ]["revisions"][str(imported["revision"])]
        revision_root, _manifest, adventure = self.store._read_installed_adventure(
            imported["adventure_id"],
            imported["revision"],
            revision_info,
        )
        event_path = revision_root.joinpath(
            *prepared_adventures.PurePosixPath(
                adventure["playback_events"]["opening"]["file"]
            ).parts
        )
        quality = self.producer._inspect_final_telephone(event_path.read_bytes())
        self.assertEqual(quality["clipped_fraction"], 0.0)
        self.assertLess(quality["peak_dbfs"], -0.46)

    def test_installed_ambience_repair_uses_telephone_derivative_of_high_rate_master(self):
        imported, _asset, production = self._install_ambience_repair_fixture()
        frames = 44100
        samples = [
            int(5000 * math.sin(2 * math.pi * 440 * index / 44100))
            for index in range(frames)
        ]
        stream = io.BytesIO()
        with wave.open(stream, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(44100)
            output.writeframes(struct.pack(f"<{frames}h", *samples))
        metadata = audio_library._offline_foley_metadata(
            audio_library.OFFLINE_FOLEY_BY_ID[
                "core_foley.sfx.rain_windowpane"
            ]
        )
        metadata.update({
            "category": "ambience",
            "loop_suitable": True,
            "speech_overlap_behavior": "duck_under_dialogue",
        })
        archive_asset = self.library.add_recording(
            "custom.archive.high_rate_ambience",
            stream.getvalue(),
            "archive-rain.wav",
            metadata,
        )
        registry = self.store._read_registry()
        revision_info = registry["adventures"][
            imported["adventure_id"]
        ]["revisions"][str(imported["revision"])]
        source_manifest_sha256 = revision_info["source_manifest_sha256"]
        revision_info.pop("installed_manifest_sha256")
        self.store._write_registry(registry)
        self.store.public_adventures()
        self.assertIsNotNone(self.store._public_adventures_cache)
        production["sfx_cues"][0]["asset_id"] = archive_asset["id"]
        master = self.library.read_audio(
            archive_asset["id"],
            kind="master",
            revision=archive_asset["revision"],
        )
        telephone = self.library.read_audio(
            archive_asset["id"],
            kind="telephone",
            revision=archive_asset["revision"],
        )
        with wave.open(io.BytesIO(master), "rb") as master_wav:
            self.assertEqual(master_wav.getframerate(), 44100)
        with wave.open(io.BytesIO(telephone), "rb") as telephone_wav:
            self.assertEqual(telephone_wav.getframerate(), 8000)

        preview = self.producer.preview_installed_ambience_repair(
            imported["adventure_id"],
            imported["revision"],
            production,
        )
        repaired = self.producer.execute_installed_ambience_repair(
            imported["adventure_id"],
            imported["revision"],
            production,
            preview_hash=preview["preview_hash"],
        )

        self.assertEqual(preview["status"], "preview")
        self.assertEqual(repaired["status"], "completed")
        repaired_revision = self.store._read_registry()["adventures"][
            imported["adventure_id"]
        ]["revisions"][str(imported["revision"])]
        self.assertEqual(
            repaired_revision["source_manifest_sha256"],
            source_manifest_sha256,
        )
        self.assertIsNone(self.store._public_adventures_cache)

    def test_installed_ambience_repair_rollback_invalidates_public_adventure_cache(self):
        imported, _asset, production = self._install_ambience_repair_fixture()
        preview = self.producer.preview_installed_ambience_repair(
            imported["adventure_id"],
            imported["revision"],
            production,
        )
        revision_info = self.store._read_registry()["adventures"][
            imported["adventure_id"]
        ]["revisions"][str(imported["revision"])]
        revision_root, _manifest, adventure = self.store._read_installed_adventure(
            imported["adventure_id"],
            imported["revision"],
            revision_info,
        )
        event_path = revision_root.joinpath(
            *prepared_adventures.PurePosixPath(
                adventure["playback_events"]["opening"]["file"]
            ).parts
        )
        manifest_path = revision_root / "manifest.json"
        event_before = event_path.read_bytes()
        manifest_before = manifest_path.read_bytes()
        registry_before = self.store.registry_path.read_bytes()
        self.store.public_adventures()
        self.assertIsNotNone(self.store._public_adventures_cache)

        with (
            patch.object(
                self.store,
                "_write_registry",
                side_effect=OSError("injected registry write failure"),
            ),
            self.assertRaises(BatchProductionError) as raised,
        ):
            self.producer.execute_installed_ambience_repair(
                imported["adventure_id"],
                imported["revision"],
                production,
                preview_hash=preview["preview_hash"],
            )

        self.assertEqual(
            raised.exception.code,
            "ambience_repair_commit_failed",
        )
        self.assertEqual(event_path.read_bytes(), event_before)
        self.assertEqual(manifest_path.read_bytes(), manifest_before)
        self.assertEqual(self.store.registry_path.read_bytes(), registry_before)
        self.assertIsNone(self.store._public_adventures_cache)

    def test_installed_ambience_repair_quality_failure_leaves_every_event_untouched(self):
        imported, _asset, production = self._install_ambience_repair_fixture()
        adventure_id = imported["adventure_id"]
        revision = imported["revision"]
        production["sfx_cues"].append({
            **production["sfx_cues"][0],
            "event_id": "directory",
        })
        preview = self.producer.preview_installed_ambience_repair(
            adventure_id,
            revision,
            production,
        )
        revision_info = self.store._read_registry()["adventures"][
            adventure_id
        ]["revisions"][str(revision)]
        revision_root, _manifest, _adventure = self.store._read_installed_adventure(
            adventure_id,
            revision,
            revision_info,
        )
        event_paths = {
            name: revision_root / "audio" / f"{name}.wav"
            for name in ("opening", "directory")
        }
        input_bytes = {
            name: path.read_bytes()
            for name, path in event_paths.items()
        }
        manifest_path = revision_root / "manifest.json"
        manifest_before = manifest_path.read_bytes()
        registry_before = self.store.registry_path.read_bytes()
        failure_report = None
        with patch.object(
            self.producer,
            "_inspect_final_telephone",
            side_effect=[
                {
                    "status": "valid",
                    "peak_dbfs": -20.0,
                    "rms_dbfs": -30.0,
                    "clipped_fraction": 0.0,
                },
                {
                    "status": "invalid",
                    "peak_dbfs": 0.0,
                    "rms_dbfs": -30.0,
                    "clipped_fraction": 0.01,
                },
            ],
        ):
            with self.assertRaises(BatchProductionError) as raised:
                self.producer.execute_installed_ambience_repair(
                    adventure_id,
                    revision,
                    production,
                    preview_hash=preview["preview_hash"],
                )
        self.assertEqual(
            raised.exception.code,
            "ambience_repair_quality_failed",
        )
        failure_report = raised.exception.details.get("report")
        self.assertTrue(failure_report)
        self.assertTrue(
            (
                self.producer.ambience_repair_reports_root
                / failure_report
            ).is_file()
        )
        self.assertEqual(
            {name: path.read_bytes() for name, path in event_paths.items()},
            input_bytes,
        )
        self.assertEqual(manifest_path.read_bytes(), manifest_before)
        self.assertEqual(self.store.registry_path.read_bytes(), registry_before)

    def test_ambience_repair_endpoint_returns_409_while_worker_is_active(self):
        options = {
            "audio_library_management_enabled": True,
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": False,
        }
        management_server = AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            AudioLibraryManagementHandler,
            self.library,
            object(),
            options,
            trusted_proxy_ip="127.0.0.1",
            batch_producer=self.producer,
        )
        server_thread = threading.Thread(
            target=management_server.serve_forever,
            daemon=True,
        )
        server_thread.start()
        ingress_path = "/api/hassio_ingress/" + ("d" * 24)
        base_url = (
            f"http://127.0.0.1:{management_server.server_port}"
            f"{ingress_path}"
        )
        worker_guard_acquired = False
        try:
            worker_guard_acquired = _WORKER_GUARD.acquire(blocking=False)
            self.assertTrue(worker_guard_acquired)
            request = urllib.request.Request(
                base_url + "/api/prepared-adventures/ambience-repair/preview",
                data=json.dumps({
                    "adventure_id": "assignment26-batch-fixture",
                    "revision": 1,
                    "production": {"sfx_cues": []},
                    "confirmed_unmixed": False,
                }).encode("utf-8"),
                headers={
                    "X-Ingress-Path": ingress_path,
                    "Content-Type": "application/json",
                    "X-BooMyers-Request": "same-origin",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    status = response.status
                    body = response.read()
            except urllib.error.HTTPError as error:
                status = error.code
                body = error.read()
            self.assertEqual(status, 409)
            self.assertEqual(json.loads(body)["code"], "worker_busy")
        finally:
            if worker_guard_acquired:
                _WORKER_GUARD.release()
            management_server.shutdown()
            server_thread.join(timeout=3)
            management_server.server_close()

    def test_sound_archive_preflight_rejects_bad_ids_revisions_and_disabled_assets(self):
        asset = self._add_core_foley()
        typo = asset["id"].replace("gale", "gael")
        production = {
            "sfx_anchors": {
                "scene_opening": {
                    "asset_id": typo,
                    "revision": 1,
                },
            },
        }
        with self.assertRaises(BatchProductionError) as missing_id:
            self.producer.create_plan(self.adventure, production)
        self.assertEqual(
            missing_id.exception.code,
            "sound_archive_preflight_failed",
        )
        self.assertIn(asset["id"], str(missing_id.exception))
        self.assertEqual(
            missing_id.exception.details["issues"][0]["field"],
            "production.sfx_anchors.scene_opening",
        )

        production["sfx_anchors"]["scene_opening"] = {
            "asset_id": asset["id"],
            "revision": 88,
        }
        with self.assertRaises(BatchProductionError) as missing_revision:
            self.producer.create_plan(self.adventure, production)
        self.assertIn("revision 88 was not found", str(missing_revision.exception))
        self.assertIn("revision 1", str(missing_revision.exception))

        production["sfx_anchors"]["scene_opening"]["revision"] = 1
        valid_plan = self.producer.create_plan(self.adventure, production)
        self.library.disable_asset(
            asset["id"],
            expected_metadata_revision=asset["metadata_revision"],
        )
        with self.assertRaises(BatchProductionError) as disabled:
            self.producer.create_plan(self.adventure, production)
        self.assertIn("recording is disabled", str(disabled.exception))
        provider_setup_calls = []
        self.producer.execute_provider_factory = (
            lambda: provider_setup_calls.append(True)
        )
        with self.assertRaises(BatchProductionError) as stale_plan:
            self.producer.start_job(
                valid_plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=valid_plan["plan_hash"],
                hard_request_limit=valid_plan["request_count"],
            )
        self.assertEqual(
            stale_plan.exception.code,
            "sound_archive_preflight_failed",
        )
        self.assertEqual(provider_setup_calls, [])
        self.assertEqual(tuple(SFX_ANCHORS), (
            "scene_opening",
            "before_dialogue",
            "between_segments",
            "character_arrival",
            "after_dialogue",
            "scene_ending",
            "dramatic_interruption",
        ))

    def test_one_stage_fogpoint_adventure_plans_complete_17_event_set(self):
        source = json.loads(
            (
                Path(__file__).parent
                / "fixtures"
                / "fogpoint-night-watch-test.json"
            ).read_text(encoding="utf-8")
        )
        source["metadata"]["theme_id"] = self.adventure["metadata"]["theme_id"]
        for puzzle_style in ("witness_contradiction", "logical_elimination"):
            adventure = json.loads(json.dumps(source))
            adventure["case"]["stages"][0]["puzzle_style"] = puzzle_style
            adventure_source = adventure
            if puzzle_style == "witness_contradiction":
                adventure_path = self.root / "fogpoint-utf8.json"
                adventure_path.write_text(
                    json.dumps(adventure, ensure_ascii=False),
                    encoding="utf-8-sig",
                )
                adventure_source = adventure_path
            with self.subTest(puzzle_style=puzzle_style), patch(
                "urllib.request.urlopen",
                side_effect=AssertionError("network call"),
            ):
                plan = self.producer.create_plan(adventure_source)
            self.assertEqual(plan["event_count"], 17)
            self.assertTrue(plan["network_free"])
            self.assertEqual(plan["provider_calls"], 0)

    def test_correct_transition_and_next_stage_are_separate_authored_events(self):
        scripts, _, _ = _case_script(
            self.adventure,
            {},
            ["correct:1", "stage:2"],
        )
        transition = self.adventure["case"]["stages"][0].get(
            "success_transition", []
        )
        expected_transition_text = [
            item["text"] for item in transition
        ]
        if not expected_transition_text:
            self.assertEqual(len(scripts["correct:1"]), 1)
            self.assertEqual(scripts["correct:1"][0]["role"], "operator")
        else:
            self.assertEqual(
                [item["text"] for item in scripts["correct:1"]],
                expected_transition_text,
            )
        next_stage = self.adventure["case"]["stages"][1]
        next_stage_turns = next_stage.get("dialogue_turns")
        expected_stage_text = (
            [item["text"] for item in next_stage_turns]
            if isinstance(next_stage_turns, list) and next_stage_turns
            else [next_stage["caller_speech"]]
        )
        next_stage_text = set(expected_stage_text)
        self.assertTrue(next_stage_text)
        self.assertFalse(
            next_stage_text.intersection(
                item["text"] for item in scripts["correct:1"]
            )
        )
        self.assertEqual(
            [item["text"] for item in scripts["stage:2"]],
            expected_stage_text,
        )

    def test_wrong_reaction_scripts_are_indexed_by_attempt_number(self):
        required_events = [f"wrong:{attempt}" for attempt in range(1, 5)]
        scripts, _, _ = _case_script(self.adventure, {}, required_events)
        reactions = self.adventure["case"]["stages"][0]["wrong_reactions"]

        self.assertEqual(
            [scripts[event_id][0]["text"] for event_id in required_events],
            reactions[:4],
        )

    def test_voice_effect_validation_defaults_and_explicit_turn_override(self):
        speaker = next(
            item
            for item in self.adventure["characters"]
            if item.get("role") != "operator"
        )
        adventure = json.loads(json.dumps(self.adventure))
        caller = next(
            item
            for item in adventure["characters"]
            if item.get("role") != "operator"
        )
        caller["voice_effect"] = "tannoy"

        scripts, _, _ = _case_script(adventure, {}, ["wrong:1"])
        self.assertEqual(scripts["wrong:1"][0]["voice_effect"], "tannoy")
        operator_script, _, _ = _case_script(adventure, {}, ["opening"])
        self.assertEqual(operator_script["opening"][0]["voice_effect"], "none")
        directed_adventure = json.loads(json.dumps(self.adventure))
        directed_adventure["case"]["character_voice_directions"] = [{
            "speaker": speaker["id"],
            "direction": "A narrow intercom sound.",
            "voice_effect": "intercom",
        }]
        production_default, _, _ = _case_script(
            directed_adventure, {}, ["wrong:1"]
        )
        self.assertEqual(
            production_default["wrong:1"][0]["voice_effect"], "intercom"
        )

        custom = {
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "wrong:1": [{
                        "speaker": speaker["id"],
                        "text": "The caller speaks through a radio.",
                        "voice_effect": "radio",
                    }]
                },
            }
        }
        for effect in audio_mixer.VOICE_EFFECTS:
            authored = json.loads(json.dumps(custom))
            authored["audio_script"]["events"]["wrong:1"][0][
                "voice_effect"
            ] = effect
            scripts, _, _ = _case_script(adventure, authored, ["wrong:1"])
            with self.subTest(effect=effect):
                self.assertEqual(scripts["wrong:1"][0]["voice_effect"], effect)

        invalid_character = json.loads(json.dumps(adventure))
        next(
            item
            for item in invalid_character["characters"]
            if item.get("role") != "operator"
        )["voice_effect"] = "megaphone"
        with self.assertRaises(BatchProductionError) as raised:
            _case_script(invalid_character, {}, ["wrong:1"])
        self.assertEqual(raised.exception.code, "voice_effect_invalid")
        self.assertIn("none, tannoy, intercom, radio", str(raised.exception))

        invalid_masked_character = json.loads(json.dumps(self.adventure))
        masked_caller = next(
            item
            for item in invalid_masked_character["characters"]
            if item.get("role") != "operator"
        )
        masked_caller["voice_effect"] = "megaphone"
        invalid_masked_character["case"]["character_voice_directions"] = [{
            "speaker": masked_caller["id"],
            "direction": "A valid overriding production direction.",
            "voice_effect": "radio",
        }]
        with self.assertRaises(BatchProductionError) as raised:
            _case_script(invalid_masked_character, {}, ["wrong:1"])
        self.assertEqual(raised.exception.code, "voice_effect_invalid")

        invalid_direction = json.loads(json.dumps(self.adventure))
        invalid_direction["case"]["character_voice_directions"] = [{
            "speaker": speaker["id"],
            "direction": "A test direction.",
            "voice_effect": "megaphone",
        }]
        with self.assertRaises(BatchProductionError) as raised:
            _case_script(invalid_direction, {}, ["wrong:1"])
        self.assertEqual(raised.exception.code, "voice_effect_invalid")
        self.assertIn("none, tannoy, intercom, radio", str(raised.exception))

        invalid_turn = json.loads(json.dumps(custom))
        invalid_turn["audio_script"]["events"]["wrong:1"][0][
            "voice_effect"
        ] = "megaphone"
        with self.assertRaises(BatchProductionError) as raised:
            _case_script(adventure, invalid_turn, ["wrong:1"])
        self.assertEqual(raised.exception.code, "voice_effect_invalid")
        self.assertIn("none, tannoy, intercom, radio", str(raised.exception))

    def test_mock_production_applies_voice_effects_and_reports_rendered_speakers(self):
        caller_id = "mara_vale"
        operator_id = "switchboard_operator"
        authored_script = {
            "schema_version": 1,
            "events": {
                "opening": [
                    {
                        "speaker": operator_id,
                        "text": "The line is open. Please tell us what happened.",
                    },
                    {
                        "speaker": caller_id,
                        "text": "I found the lantern burning beside the gate.",
                        "voice_effect": "radio",
                    },
                ],
            },
        }

        def produce(adventure_id, default_effect, direction_effect, turn_effect):
            adventure = json.loads(json.dumps(self.adventure))
            adventure["adventure_id"] = adventure_id
            caller = next(
                item for item in adventure["characters"]
                if item["id"] == caller_id
            )
            caller["voice_effect"] = default_effect
            operator = next(
                item for item in adventure["characters"]
                if item["id"] == operator_id
            )
            adventure["case"]["character_voice_directions"] = [{
                "speaker": operator_id,
                "direction": operator["performance_direction"],
                "voice_effect": direction_effect,
            }]
            production = {
                "audio_script": {
                    "schema_version": 1,
                    "events": {
                        "opening": [
                            dict(authored_script["events"]["opening"][0]),
                            {
                                **authored_script["events"]["opening"][1],
                                "voice_effect": turn_effect,
                            },
                        ],
                    },
                },
            }
            plan = self.producer.create_plan(adventure, production)
            queued = self.producer.start_job(plan["plan_hash"], mode="mock")
            job = self._wait(queued["job_id"])
            self.assertEqual(
                job["status"],
                "completed",
                (
                    f"Failures: {job.get('failures')!r}\n"
                    f"Report: {(self.producer.get_report(job['job_id']) or b'').decode('utf-8')}"
                ),
            )
            package = self.producer.get_package(job["job_id"])
            with zipfile.ZipFile(io.BytesIO(package)) as archive:
                opening_audio = archive.read("audio/opening.wav")
                review = json.loads(
                    archive.read("sources/production-review-report.json")
                )
            registry = self.store._read_registry()["adventures"]
            revision = registry[adventure_id]["revisions"][
                str(registry[adventure_id]["active_revision"])
            ]
            self.assertEqual(revision["validation_status"], "ready")
            self.assertEqual(review["outcome"], "ready_for_import")
            return opening_audio, review

        baseline_audio, baseline_review = produce(
            "assignment26-voice-effect-none",
            "none",
            "none",
            "none",
        )
        effected_audio, effected_review = produce(
            "assignment26-voice-effect-applied",
            "tannoy",
            "intercom",
            "radio",
        )

        self.assertNotEqual(effected_audio, baseline_audio)
        baseline_speakers = baseline_review["rendered_speaker_diagnostics"]
        effect_speakers = effected_review["rendered_speaker_diagnostics"]
        self.assertEqual(
            {item["voice_effect"] for item in baseline_speakers["opening"]},
            {"none"},
        )
        opening_effects = {
            item["speaker_id"]: item["voice_effect"]
            for item in effect_speakers["opening"]
        }
        self.assertEqual(
            opening_effects,
            {
                operator_id: "intercom",
                caller_id: "radio",
            },
        )
        self.assertEqual(
            effect_speakers["stage:1"],
            [{
                "speaker_id": caller_id,
                "voice_id": "fixture_voice",
                "voice_effect": "tannoy",
                "tts_model": "gemini-3.8-flash-tts",
            }],
        )

    def test_voice_effects_are_distinct_telephone_safe_and_cache_sensitive(self):
        source = _test_wav(amplitude=6000, frames=24000)
        outputs = {
            effect: audio_mixer.mix_authored_script([{
                "audio": source,
                "voice_effect": effect,
            }])
            for effect in audio_mixer.VOICE_EFFECTS
        }
        self.assertEqual(len(set(outputs.values())), len(audio_mixer.VOICE_EFFECTS))

        for effect, master in outputs.items():
            telephone = self.producer._fallback_telephone(master, 0)
            quality = self.producer._inspect_final_telephone(telephone)
            with self.subTest(effect=effect):
                self.assertEqual(quality["status"], "valid", quality)
                self.assertLessEqual(quality["clipped_fraction"], 0.001)
                self.assertGreaterEqual(quality["peak_dbfs"], -54.19)
                self.assertLess(quality["peak_dbfs"], -0.46)
                self.assertGreaterEqual(quality["rms_dbfs"], -66.23)
                self.assertLess(quality["rms_dbfs"], -6.23)

        turn = {
            "voice_id": "Aoede",
            "performance_direction": "Natural and clear.",
            "text": "The transmission is breaking up.",
        }
        cache_keys = {
            self.producer._speech_cache_key(
                {**turn, "voice_effect": effect},
                "gemini-3.8-flash-tts",
            )
            for effect in audio_mixer.VOICE_EFFECTS
        }
        self.assertEqual(len(cache_keys), len(audio_mixer.VOICE_EFFECTS))
        mix_keys = {
            audio_mixer.mix_cache_key(
                {
                    "dialogue": [{
                        "speaker": "Mara Vale",
                        "text": turn["text"],
                        "voice_effect": effect,
                    }],
                },
                {},
                [],
                {},
                audio_mixer.DEFAULT_MIX_SETTINGS,
            )
            for effect in audio_mixer.VOICE_EFFECTS
        }
        self.assertEqual(len(mix_keys), len(audio_mixer.VOICE_EFFECTS))

        radio_silence = audio_mixer.mix_authored_script([{
            "audio": _test_wav(amplitude=0, frames=24000),
            "voice_effect": "radio",
        }])
        telephone_static = self.producer._fallback_telephone(radio_silence, 0)
        with wave.open(io.BytesIO(telephone_static), "rb") as rendered:
            telephone_samples = struct.unpack(
                f"<{rendered.getnframes()}h",
                rendered.readframes(rendered.getnframes()),
            )
        static_rms = math.sqrt(
            sum(sample * sample for sample in telephone_samples[:8000])
            / 8000
        )
        static_dbfs = 20 * math.log10(static_rms / 32768)
        self.assertGreaterEqual(static_dbfs, -46.0)
        self.assertLessEqual(static_dbfs, -39.0)

    def test_planner_reports_precise_source_validation_errors(self):
        source = json.loads(
            (
                Path(__file__).parent
                / "fixtures"
                / "fogpoint-night-watch-test.json"
            ).read_text(encoding="utf-8")
        )
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(source)
        self.assertEqual(raised.exception.code, "theme_not_selectable")
        self.assertEqual(
            str(raised.exception),
            "The package references an unknown or retired canonical theme.",
        )
        failure_reports = sorted(
            self.producer.reports_root.glob("plan-failure-*.txt")
        )
        self.assertIn(
            "Reason: The package references an unknown or retired canonical theme.",
            failure_reports[-1].read_text(encoding="utf-8"),
        )

        invalid_schema = json.loads(json.dumps(source))
        invalid_schema["unexpected_field"] = True
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(invalid_schema)
        self.assertEqual(raised.exception.code, "adventure_fields_invalid")
        self.assertEqual(
            str(raised.exception),
            "The adventure source is missing required fields or has unknown top-level fields.",
        )

        empty_source = self.root / "empty-adventure.json"
        empty_source.write_bytes(b"")
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(empty_source)
        self.assertEqual(raised.exception.code, "authored_source_empty")
        self.assertEqual(
            str(raised.exception),
            "The authored adventure source is empty.",
        )

        invalid_json = self.root / "invalid-adventure.json"
        invalid_json.write_text("{", encoding="utf-8")
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(invalid_json)
        self.assertEqual(raised.exception.code, "authored_source_json_invalid")
        self.assertEqual(
            str(raised.exception),
            "The authored adventure source contains invalid JSON at line 1, column 2.",
        )

    def test_production_validation_names_instruction_field_and_event(self):
        unknown_event = {
            "audio_script": {
                "schema_version": 1,
                "events": {"stage:99": []},
            },
        }
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(self.adventure, unknown_event)
        self.assertEqual(raised.exception.code, "audio_script_invalid")
        self.assertEqual(
            raised.exception.details["field"],
            "production.audio_script.events.stage:99",
        )
        self.assertEqual(raised.exception.details["event_id"], "stage:99")
        self.assertIn("event ID 'stage:99'", str(raised.exception))
        failure_reports = list(
            self.producer.reports_root.glob("plan-failure-*.txt")
        )
        self.assertEqual(len(failure_reports), 1)
        failure_report = failure_reports[0].read_text(encoding="utf-8")
        self.assertIn("Field: production.audio_script.events.stage:99", failure_report)
        self.assertIn("Event ID: stage:99", failure_report)
        self.assertIn("What to do next:", failure_report)

        invalid_music_cue = {
            "music_cues": [{
                "event_id": "stage:1",
                "duration_seconds": 0,
                "prompt": "Original instrumental suspense.",
            }],
        }
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(self.adventure, invalid_music_cue)
        self.assertEqual(raised.exception.code, "music_timing_invalid")
        self.assertEqual(
            raised.exception.details["field"],
            "production.music_cues[0]",
        )
        self.assertEqual(raised.exception.details["event_id"], "stage:1")
        self.assertIn("Event ID: stage:1", str(raised.exception))

    def test_legacy_batch_checkpoints_migrate_into_data_root_locations(self):
        data_root = self.root / "data"
        legacy_job_root = data_root / "batch_production" / "jobs"
        legacy_recovery_root = (
            data_root / "batch_production" / "generation-recovery"
        )
        legacy_job_root.mkdir(parents=True)
        legacy_recovery_root.mkdir(parents=True)
        job_id = "b" * 32
        job = {
            "job_id": job_id,
            "plan_hash": "0" * 64,
            "status": "paused",
            "stage": "recovery",
        }
        recovery = {
            "job_id": job_id,
            "status": "billing_uncertain",
            "request_count": 1,
        }
        (legacy_job_root / f"{job_id}.json").write_text(
            json.dumps(job),
            encoding="utf-8",
        )
        (legacy_recovery_root / f"{job_id}.json").write_text(
            json.dumps(recovery),
            encoding="utf-8",
        )
        producer = BatchProducer(
            self.library,
            data_root,
            store=self.store,
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
        )
        self.assertEqual(
            producer.jobs_root,
            data_root / "preparation-progress",
        )
        self.assertTrue((producer.jobs_root / f"{job_id}.json").is_file())
        self.assertTrue(
            (data_root / "generation-recovery" / f"{job_id}.json").is_file()
        )
        self.assertFalse((legacy_job_root / f"{job_id}.json").exists())

    def test_job_status_reports_safe_failure_and_remaining_speech_music(self):
        plan = self.producer.create_plan(self.adventure)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        descriptor["script"] = {
            "opening": [
                {
                    "type": "speech",
                    "text": "A private story line.",
                    "voice_id": "mara",
                    "performance_direction": "calm",
                },
                {
                    "type": "speech",
                    "text": "Another private story line.",
                    "voice_id": "mara",
                    "performance_direction": "calm",
                },
            ],
        }
        descriptor["tts_models"] = {
            "opening\0" + "0": "gemini-3.8-flash-tts",
            "opening\0" + "1": "gemini-3.8-flash-tts",
        }
        descriptor["reusable"] = {}
        descriptor["reusable_revisions"] = {}
        descriptor["speech_cache"] = {}
        descriptor["music"] = [{
            "model": "lyria-3-clip-preview",
            "prompt": "Original instrumental suspense.",
            "duration_seconds": 10,
            "synthesis_duration_seconds": 10,
        }]
        cached_audio = _test_wav()
        cached_digest = _sha256(cached_audio)
        (self.producer.cache_root / f"{cached_digest}.audio").write_bytes(
            cached_audio
        )
        cache_signature = _sha256(_canonical_json({
            "plan_hash": plan["plan_hash"],
            "provider_kind": "gemini-v1",
            "item_key": "speech:opening:1",
            "model": "gemini-3.8-flash-tts",
            "text": "Another private story line.",
            "voice": "mara",
            "direction": "calm",
            "duration": None,
        }))
        (self.producer.cache_root / f"{cache_signature}.json").write_text(
            json.dumps({
                "content_sha256": cached_digest,
                "filename": f"{cached_digest}.audio",
            }),
            encoding="utf-8",
        )
        job = {
            "job_id": "c" * 32,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "status": "paused",
            "stage": "rate_limited",
            "completed_items": 1,
            "total_items": 3,
            "completed_item_keys": [
                _sha256(b"speech:opening:0"),
            ],
            "failures": [{
                "code": "rate_limited",
                "stage": "provider_request",
                "message": "A private story answer 2846 must not be returned.",
            }],
        }

        status = self.producer._public_job(job, descriptor)

        self.assertEqual(status["remaining_items"], 1)
        self.assertEqual(status["remaining_speech_items"], 0)
        self.assertEqual(status["remaining_music_items"], 1)
        self.assertEqual(status["cached_items"], 1)
        self.assertIn("HTTP 429", status["failure_summary"])
        self.assertEqual(status["failure_summary"], status["last_error_message"])
        self.assertNotIn("2846", json.dumps(status))
        legacy_status = self.producer._public_job(
            {key: value for key, value in job.items() if key != "completed_item_keys"},
            descriptor,
        )
        self.assertEqual(legacy_status["story_pieces_ready"], 1)
        self.assertEqual(legacy_status["story_pieces_remaining"], 2)
        fallback_descriptor = json.loads(json.dumps(descriptor))
        fallback_descriptor["adventure"]["metadata"].pop("title", None)
        job_with_title = {**job, "title": "Saved Job Title"}
        self.assertEqual(
            self.producer._public_job(
                job_with_title,
                fallback_descriptor,
            )["adventure_title"],
            "Saved Job Title",
        )
        self.assertEqual(
            self.producer._public_job(job, fallback_descriptor)["adventure_title"],
            fallback_descriptor["adventure"]["adventure_id"],
        )
        fallback_descriptor["adventure"].pop("adventure_id", None)
        fallback_descriptor["package_id"] = "arklay@1"
        self.assertEqual(
            self.producer._public_job(job, fallback_descriptor)["adventure_title"],
            "arklay@1",
        )

    def test_reviewers_must_be_distinct(self):
        adventure = json.loads(json.dumps(self.adventure))
        adventure["reviews"]["puzzle"]["reviewer_id"] = (
            adventure["reviews"]["editorial"]["reviewer_id"]
        )
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(adventure)
        self.assertEqual(raised.exception.code, "reviews_not_independent")
        self.assertEqual(
            str(raised.exception),
            "Editorial and puzzle review records must identify different reviewers.",
        )

    def test_new_special_story_plan_is_rejected_with_retirement_guidance(self):
        adventure = json.loads(json.dumps(self.adventure))
        adventure["event_kind"] = "special"

        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(adventure)

        self.assertEqual(raised.exception.code, "special_calls_retired")
        self.assertEqual(
            str(raised.exception),
            "Special Calls have been retired. Set event_kind to 'ordinary' for all new stories.",
        )
        self.assertEqual(
            raised.exception.next_action,
            "Change event_kind to 'ordinary' and run Check Story (Free) again.",
        )

    def test_execute_needs_plan_hash_explicit_approval_and_hard_limit(self):
        plan = self.producer.create_plan(self.adventure)
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.start_job(plan["plan_hash"], mode="execute")
        self.assertEqual(raised.exception.code, "spend_approval_required")
        with self.assertRaises(BatchProductionError):
            self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash="0" * 64,
                hard_request_limit=plan["request_count"],
            )
        with self.assertRaises(BatchProductionError):
            self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"] - 1,
            )

    def test_execute_requires_explicit_max_requests_even_without_billable_items(self):
        plan = self.producer.create_plan(self.adventure)
        descriptor_path = self.producer.plans_root / f"{plan['plan_hash']}.json"
        descriptor = json.loads(descriptor_path.read_text(encoding="utf-8"))
        for counts in descriptor["model_counts"].values():
            counts["billable"] = 0
        descriptor_without_hash = {
            key: value
            for key, value in descriptor.items()
            if key != "plan_hash"
        }
        no_billable_plan_hash = _sha256(
            _canonical_json(descriptor_without_hash)
        )
        descriptor["plan_hash"] = no_billable_plan_hash
        (self.producer.plans_root / f"{no_billable_plan_hash}.json").write_bytes(
            _canonical_json(descriptor)
        )
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.start_job(
                no_billable_plan_hash,
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=no_billable_plan_hash,
            )
        self.assertEqual(raised.exception.code, "spend_approval_required")

    def test_music_duration_model_cost_and_essential_sfx_guard(self):
        production = {
            "character_tts_model": "gemini-3.8-flash-tts",
            "operator_tts_model": "gemini-3.8-flash-tts",
            "music_cues": [
                {
                    "event_id": "opening",
                    "cue_type": "opening_signature",
                    "start_seconds": 0,
                    "duration_seconds": 4,
                    "prompt": "An original restrained instrumental cue; do not imitate existing music.",
                    "model": audio_collections.LYRIA_3_CLIP_MODEL,
                },
                {
                    "event_id": "directory",
                    "cue_type": "transition",
                    "start_seconds": 0,
                    "duration_seconds": 4,
                    "prompt": "An original quiet piano and strings passage.",
                    "model": audio_collections.LYRIA_3_PRO_MODEL,
                },
            ],
        }
        plan = self.producer.create_plan(self.adventure, production)
        self.assertEqual(
            plan["model_counts"]["lyria-3-clip-preview"]["billable"],
            1,
        )
        self.assertEqual(
            plan["model_counts"]["lyria-3-pro-preview"]["billable"],
            1,
        )
        self.assertEqual(plan["estimated_cost_usd"]["known_lyria_usd"], 0.12)
        self.assertGreater(plan["estimated_cost_usd"]["estimated_tts_usd"], 0)
        for cue_type, duration in (
            ("opening_signature", 2),
            ("transition", 5),
            ("success_closing", 4),
            ("failure_closing", 11),
        ):
            with self.subTest(cue_type=cue_type, duration=duration):
                with self.assertRaises(BatchProductionError) as raised:
                    self.producer.create_plan(
                        self.adventure,
                        {"music_cues": [{
                            "event_id": "opening",
                            "cue_type": cue_type,
                            "start_seconds": 0,
                            "duration_seconds": duration,
                            "prompt": "An original restrained instrumental cue.",
                        }]},
                    )
                self.assertEqual(raised.exception.code, "music_timing_invalid")
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(
                self.adventure,
                {"sfx_anchors": {"scene_opening": {"essential": True}}},
            )
        self.assertEqual(raised.exception.code, "essential_sfx_missing")

    def test_underscore_plan_caps_synthesis_but_covers_up_to_six_minutes(self):
        plan = self.producer.create_plan(
            self.adventure,
            {"music_cues": [{
                "event_id": "stage:1",
                "cue_type": "underscore",
                "duration_seconds": 360,
                "cover_scene": True,
                "loop": True,
                "prompt": "A restrained original atmospheric instrumental bed.",
            }]},
        )
        descriptor = json.loads(
            (self.producer.plans_root / f"{plan['plan_hash']}.json").read_text(
                encoding="utf-8"
            )
        )
        cue = descriptor["music"][0]
        self.assertEqual(cue["duration_seconds"], 360)
        self.assertEqual(cue["synthesis_duration_seconds"], 180)
        self.assertTrue(cue["cover_scene"])

    def test_sfx_countable_groups_must_match_their_validated_playback_event(self):
        adventure = json.loads(json.dumps(self.adventure))
        adventure["case"]["stages"][0]["countable_audio_clue"] = {
            "asset_id": "fixture-countable",
            "groups": [1, 2],
            "spoken_recovery": "The two separated groups contain distinct sounds.",
        }
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(
                adventure,
                {"sfx_anchors": {
                    "between_segments": {
                        "event_id": "stage:1",
                        "countable_groups": [2, 1],
                        "expected_count": 3,
                    },
                }},
            )
        self.assertEqual(
            raised.exception.code,
            "sfx_countable_groups_invalid",
        )

    def test_every_music_cue_type_accepts_only_its_declared_duration_bounds(self):
        bounds = {
            "opening_signature": (3, 8, "opening"),
            "transition": (1, 4, "directory"),
            "motif": (1, 4, "directory"),
            "sting": (1, 4, "directory"),
            "underscore": (1, 180, "directory"),
            "success_closing": (5, 12, "ending:success"),
            "failure_closing": (3, 10, "ending:failure:1"),
        }
        for cue_type, (minimum, maximum, event_id) in bounds.items():
            for duration in {minimum, maximum}:
                with self.subTest(cue_type=cue_type, duration=duration):
                    plan = self.producer.create_plan(
                        self.adventure,
                        {"music_cues": [{
                            "event_id": event_id,
                            "music_type": cue_type,
                            "start_seconds": 0,
                            "duration_seconds": duration,
                            "prompt": "An original short instrumental cue.",
                        }]},
                    )
                    self.assertEqual(plan["request_count"], 24)

    def test_seasonal_music_guidance_accepts_theme_but_blocks_secret_and_panpipes(self):
        adventure = json.loads(json.dumps(self.adventure))
        adventure["metadata"]["theme_id"] = "christmas_ghost_story"
        production = {
            "music_cues": [{
                "event_id": "opening",
                "cue_type": "opening_signature",
                "start_seconds": 0,
                "duration_seconds": 4,
                "prompt": "A warm Christmas musical theme with an original melody.",
            }]
        }
        plan = self.producer.create_plan(adventure, production)
        self.assertNotIn("special_event", plan)
        descriptor = json.loads(
            (self.producer.plans_root / f"{plan['plan_hash']}.json").read_text(
                encoding="utf-8"
            )
        )
        prompt = descriptor["music"][0]["prompt"]
        self.assertIn("celesta", prompt)
        self.assertIn("avoid panpipe leads", prompt)
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(
                adventure,
                {"music_cues": [{
                    "event_id": "opening",
                    "cue_type": "opening_signature",
                    "start_seconds": 0,
                    "duration_seconds": 4,
                    "prompt": "A Christmas Eve 2026 plot cue.",
                }]},
            )
        self.assertEqual(raised.exception.code, "special_prompt_blocked")
        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(
                self.adventure,
                {"music_cues": [{
                    "event_id": "opening",
                    "cue_type": "opening_signature",
                    "start_seconds": 0,
                    "duration_seconds": 4,
                    "prompt": "An original panpipe lead.",
                }]},
            )
        self.assertEqual(raised.exception.code, "panpipe_lead_blocked")

    def test_case_voice_directions_and_authored_audio_script_are_preserved(self):
        adventure = json.loads(json.dumps(self.adventure))
        adventure["case"]["character_voice_directions"] = [{
            "speaker": "Mara Vale",
            "direction": "Gentle, observant, and quietly urgent.",
        }]
        stage = adventure["case"]["stages"][0]
        stage.pop("caller_speech")
        stage.pop("recap")
        stage["dialogue_turns"] = [
            {
                "speaker": "switchboard_operator",
                "text": "The line is open. Please tell us what happened.",
            },
            {
                "speaker": "Mara Vale",
                "text": "I found the lantern burning beside the locked gate.",
            },
        ]
        audio_script = {
            "schema_version": 1,
            "events": {
                "opening": [{
                    "speaker": "switchboard_operator",
                    "text": "Good evening. This authored line is locally reviewed.",
                }],
            },
        }
        production = {"audio_script": audio_script}
        plan = self.producer.create_plan(adventure, production)
        descriptor = json.loads(
            (self.producer.plans_root / f"{plan['plan_hash']}.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            descriptor["script"]["stage:1"][1]["performance_direction"],
            "Gentle, observant, and quietly urgent.",
        )
        for event_id in ("stage:1", "replay:1", "resume:1"):
            self.assertEqual(
                [turn["speaker_id"] for turn in descriptor["script"][event_id]],
                ["switchboard_operator", "mara_vale"],
            )
            self.assertEqual(
                descriptor["script"][event_id][1]["performance_direction"],
                "Gentle, observant, and quietly urgent.",
            )
        self.assertIn("review the clue", descriptor["script"]["recap:1"][0]["text"])
        queued = self.producer.start_job(plan["plan_hash"], mode="mock")
        job = self._wait(queued["job_id"])
        self.assertEqual(
            job["status"],
            "completed",
            (
                f"Failures: {job.get('failures')!r}\n"
                f"Report: {(self.producer.get_report(job['job_id']) or b'').decode('utf-8')}"
            ),
        )
        with zipfile.ZipFile(io.BytesIO(self.producer.get_package(job["job_id"]))) as archive:
            self.assertEqual(
                json.loads(archive.read("sources/audio_script.json")),
                audio_script,
            )
            review_report = json.loads(
                archive.read("sources/production-review-report.json")
            )
            self.assertEqual(review_report["outcome"], "ready_for_import")
        report = self.producer.get_report(job["job_id"]).decode("utf-8")
        self.assertNotIn("Good evening", report)
        with self.assertRaises(BatchProductionError):
            self.producer.create_plan(
                self.adventure,
                {"audio_script": {"events": {"not-a-playback-event": []}}},
            )

    def test_phrase_directions_are_role_scoped_and_allow_two_thousand_characters(self):
        direction_prefix = (
            "Voice Profile:\n"
            "A specific Yorkshire accent with dry, unhurried phrasing.\n"
            "Delivery & Pacing:\n"
            "Let the final words fall naturally; keep the local vowels distinct.\n"
            "Vocal Texture:\n"
        )
        long_direction = direction_prefix + (
            "x" * (2000 - len(direction_prefix))
        )
        self.assertEqual(len(long_direction), 2000)
        narrator_direction = (
            "Voice Profile:\nA light Atlantic Canadian accent.\n"
            "Delivery & Pacing:\nBright, quick, and conversational."
        )
        phrases = [
            self._phrase_spec(
                slug="mara-long-performance",
                title="Mara Long Performance",
                role="character",
                character_id="mara_vale",
                voice_id="Achernar",
                spoken_text="'Ell... I'm messin' with the old latch—aren't I?!",
                performance_direction=long_direction,
            ),
            self._phrase_spec(
                slug="narrator-natural-performance",
                title="Narrator Natural Performance",
                role="narrator",
                character_id="manor_narrator",
                voice_id="Puck",
                spoken_text="The hallway went quiet.",
                performance_direction=narrator_direction,
            ),
            self._phrase_spec(),
        ]

        plan = self.producer.create_phrase_plan(phrases)
        descriptor = json.loads(
            (
                self.producer.phrase_plans_root
                / f"{plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        items = {item["role"]: item for item in descriptor["items"]}
        character_item = items["character"]
        narrator_item = items["narrator"]
        operator_item = items["operator"]

        self.assertEqual(character_item["performance_direction"], long_direction)
        self.assertEqual(
            character_item["metadata"]["performance_direction"],
            long_direction,
        )
        self.assertEqual(
            narrator_item["performance_direction"],
            narrator_direction,
        )
        for item in (character_item, narrator_item):
            self.assertNotIn(
                "1930s/1940s British GPO",
                item["performance_direction"],
            )
        self.assertIn(
            "1930s/1940s British GPO",
            operator_item["performance_direction"],
        )

        saved = self.library.add_reusable_voice_phrase(
            character_item["asset_id"],
            _pcm_to_wav(_test_speech_pcm()),
            f"{character_item['asset_id']}.wav",
            character_item["metadata"],
        )
        self.assertEqual(saved["performance_direction"], long_direction)
        self.assertNotIn("1930s/1940s British GPO", saved["performance_direction"])

        with self.assertRaises(BatchProductionError) as overlong_phrase:
            self.producer.create_phrase_plan([{
                **phrases[0],
                "slug": "mara-overlong-performance",
                "title": "Mara Overlong Performance",
                "performance_direction": long_direction + "x",
            }])
        self.assertEqual(
            overlong_phrase.exception.code,
            "phrase_direction_invalid",
        )
        self.assertIn("2,000 characters", str(overlong_phrase.exception))

        overlong_metadata = {
            **character_item["metadata"],
            "performance_direction": long_direction + "x",
        }
        with self.assertRaisesRegex(
            audio_library.AudioLibraryError,
            "no more than 2,000 characters",
        ):
            self.library.add_reusable_voice_phrase(
                "character.mara_vale.opening.generic.metadata-overlong",
                _pcm_to_wav(_test_speech_pcm()),
                "metadata-overlong.wav",
                overlong_metadata,
            )

    def test_story_turn_direction_is_optional_structured_and_cache_sensitive(self):
        adventure = json.loads(json.dumps(self.adventure))
        direction_prefix = (
            "Voice Profile:\n"
            "A distinctly regional Hull accent; keep the vowels broad and lived-in.\n"
            "Delivery & Pacing:\n"
            "Start guarded, then let the last phrase turn quietly amused.\n"
            "Vocal Texture:\n"
        )
        long_direction = direction_prefix + (
            "x" * (2000 - len(direction_prefix))
        )
        self.assertEqual(len(long_direction), 2000)
        scene_prefix = (
            "A sudden, private realization; lower the voice, then let the ending "
            "lift with restrained disbelief.\n"
        )
        scene_direction = scene_prefix + "x" * (1000 - len(scene_prefix))
        self.assertEqual(len(scene_direction), 1000)
        adventure["characters"][1]["performance_direction"] = long_direction
        adventure["characters"].append({
            "id": "manor_narrator",
            "name": "The Narrator",
            "role": "narrator",
            "performance_direction": "A conversational, lightly amused narrator.",
            "voice_id": "Puck",
        })
        adventure["case"]["character_voice_directions"] = [{
            "speaker": "Mara Vale",
            "direction": long_direction,
        }]
        transcript = "'Ell... I'm messin' with the latch—did you hear that?!"
        production = {
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "wrong:1": [
                        {
                            "speaker": "Mara Vale",
                            "text": transcript,
                            "direction": scene_direction,
                        },
                        {
                            "speaker": "The Narrator",
                            "text": "The pause lasted only a moment...",
                        },
                    ],
                },
            },
        }
        scripts, _characters, _operator = _case_script(
            adventure,
            production,
            ["opening", "wrong:1", "wrong:2"],
        )
        character_turn, narrator_turn = scripts["wrong:1"]
        self.assertEqual(character_turn["performance_direction"], long_direction)
        self.assertEqual(character_turn["direction"], scene_direction)
        self.assertNotIn(
            "1930s/1940s British GPO",
            character_turn["performance_direction"],
        )
        self.assertNotIn(
            "1930s/1940s British GPO",
            narrator_turn["performance_direction"],
        )
        self.assertNotIn("direction", narrator_turn)
        self.assertNotIn("direction", scripts["wrong:2"][0])

        final_direction = _turn_tts_direction(character_turn)
        self.assertTrue(final_direction.startswith(long_direction))
        self.assertIn(
            f"\n\nScene / Line Delivery:\n{scene_direction}",
            final_direction,
        )
        rendered = render_tts_prompt(transcript, final_direction)
        self.assertEqual(rendered["spoken_text"], transcript)
        self.assertIn("Voice Profile:\n", rendered["style"])
        self.assertIn("Scene / Line Delivery:\n", rendered["style"])
        self.assertIn("Vocal Texture:\n", rendered["style"])
        self.assertIn(transcript, rendered["spoken_text"])

        model = "gemini-3.8-flash-tts"
        base_key = self.producer._speech_cache_key(character_turn, model)
        expected_key = _sha256(_canonical_json({
            "voice_id": character_turn["voice_id"],
            "tts_model": model,
            "voice_effect": character_turn.get("voice_effect", "none"),
            "performance_direction": character_turn.get(
                "performance_direction",
                "",
            ),
            "direction": character_turn.get("direction", ""),
            "text": character_turn["text"],
            "rendered_prompt": rendered,
        }))
        self.assertEqual(base_key, expected_key)
        without_scene_direction = dict(character_turn)
        without_scene_direction.pop("direction")
        self.assertNotEqual(
            base_key,
            self.producer._speech_cache_key(
                without_scene_direction,
                model,
            ),
        )
        old_operator_wrapped_direction = dict(character_turn)
        old_operator_wrapped_direction["performance_direction"] = (
            DEFAULT_OPERATOR_PERFORMANCE_DIRECTION
            + "\n\n"
            + long_direction
        )
        self.assertNotEqual(
            base_key,
            self.producer._speech_cache_key(
                old_operator_wrapped_direction,
                model,
            ),
        )
        changed_text = {**character_turn, "text": transcript + "!"}
        changed_voice = {**character_turn, "voice_id": "Achernar"}
        self.assertNotEqual(
            base_key,
            self.producer._speech_cache_key(changed_text, model),
        )
        self.assertNotEqual(
            base_key,
            self.producer._speech_cache_key(changed_voice, model),
        )
        self.assertNotEqual(
            base_key,
            self.producer._speech_cache_key(
                character_turn,
                "gemini-3.8-flash-lite-tts",
            ),
        )

        overlong_scene = json.loads(json.dumps(production))
        overlong_scene["audio_script"]["events"]["wrong:1"][0][
            "direction"
        ] += "x"
        with self.assertRaises(BatchProductionError) as overlong_turn:
            _case_script(
                adventure,
                overlong_scene,
                ["wrong:1"],
            )
        self.assertEqual(overlong_turn.exception.code, "event_direction_invalid")
        self.assertIn("1000 characters", str(overlong_turn.exception))

        overlong_character = json.loads(json.dumps(adventure))
        overlong_character["case"].pop("character_voice_directions")
        overlong_character["characters"][1][
            "performance_direction"
        ] = long_direction + "x"
        with self.assertRaises(BatchProductionError) as overlong_profile:
            _case_script(overlong_character, {}, ["opening"])
        self.assertEqual(
            overlong_profile.exception.code,
            "character_direction_invalid",
        )
        self.assertIn("2,000 characters", str(overlong_profile.exception))

        overlong_case_direction = json.loads(json.dumps(adventure))
        overlong_case_direction["case"]["character_voice_directions"][0][
            "direction"
        ] += "x"
        with self.assertRaises(BatchProductionError) as overlong_case:
            _case_script(overlong_case_direction, {}, ["opening"])
        self.assertEqual(
            overlong_case.exception.code,
            "character_direction_invalid",
        )
        self.assertIn("2,000 characters", str(overlong_case.exception))

    def test_legacy_operator_style_is_stripped_from_non_operator_turns(self):
        adventure = json.loads(json.dumps(self.adventure))
        caller = next(
            item
            for item in adventure["characters"]
            if item.get("role") != "operator"
        )
        operator = next(
            item
            for item in adventure["characters"]
            if item.get("role") == "operator"
        )
        operator_direction = operator["performance_direction"]
        caller_direction = "A broad Hull accent with a blunt, dry delivery."
        narrator_direction = "A conversational, lightly amused narrator."
        operator_prefix = DEFAULT_OPERATOR_PERFORMANCE_DIRECTION + "\n\n"
        caller["performance_direction"] = operator_prefix + caller_direction
        narrator = {
            "id": "test_narrator",
            "name": "The Narrator",
            "role": "narrator",
            "voice_id": "Puck",
            "performance_direction": operator_prefix + narrator_direction,
        }
        adventure["characters"].append(narrator)
        production = {
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "wrong:1": [
                        {
                            "speaker": caller["name"],
                            "text": "That latch is stuck.",
                        },
                        {
                            "speaker": narrator["name"],
                            "text": "The room fell quiet.",
                        },
                    ],
                },
            },
        }

        scripts, characters, prepared_operator = _case_script(
            adventure,
            production,
            ["wrong:1"],
        )

        caller_turn, narrator_turn = scripts["wrong:1"]
        self.assertEqual(caller_turn["performance_direction"], caller_direction)
        self.assertEqual(
            narrator_turn["performance_direction"],
            narrator_direction,
        )
        self.assertEqual(
            characters[operator["id"]]["performance_direction"],
            operator_direction,
        )
        self.assertEqual(
            prepared_operator["performance_direction"],
            operator_direction,
        )

    def test_mock_production_imports_ready_package_without_network_or_spoilers(self):
        plan = self.producer.create_plan(self.adventure)
        with (
            patch("urllib.request.urlopen", side_effect=AssertionError("network call")),
            patch(
                "mystery_phone.batch_producer._atomic_replace",
                wraps=_atomic_replace,
            ) as atomic_replace,
            patch(
                "mystery_phone.batch_producer.uuid.uuid4",
                return_value=SimpleNamespace(hex="a" * 32),
            ),
        ):
            queued = self.producer.start_job(plan["plan_hash"], mode="mock")
            job = self._wait(queued["job_id"])
        self.assertEqual(job["status"], "completed")
        self.assertTrue(job["report_available"] if "report_available" in job else True)
        report = self.producer.get_report(job["job_id"]).decode("utf-8")
        self.assertIn("Outcome: READY", report)
        self.assertIn("Puzzle answers and authored story text: excluded.", report)
        self.assertNotIn("2846", report)
        self.assertNotIn("7319", report)
        package = self.producer.get_package(job["job_id"])
        self.assertTrue(package.startswith(b"PK"))
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            adventure = json.loads(archive.read("adventure.json"))
            self.assertEqual(len(adventure["playback_events"]), 27)
            self.assertNotIn("wrong_answer_event_contract", adventure)
            self.assertEqual(set(manifest["files"]), set(archive.namelist()) - {"manifest.json"})
            self.assertEqual(adventure["original_masters"], [])
            self.assertFalse(any(name.startswith("masters/") for name in archive.namelist()))
        for attempt_number in range(1, 5):
            recording = self.store.resolve_event(
                "assignment26-batch-fixture",
                1,
                f"wrong:{attempt_number}",
            )
            self.assertEqual(recording.name, f"wrong-{attempt_number}.wav")
        registry = self.store._read_registry()["adventures"]
        self.assertEqual(
            registry["assignment26-batch-fixture"]["revisions"]["1"]["validation_status"],
            "ready",
        )
        self.assertTrue(any(
            Path(args[1]).suffix == ".zip"
            for args, _kwargs in atomic_replace.call_args_list
        ))
        stored_job = self.producer._load_job(job["job_id"])
        stored_job["status"] = "failed"
        self.producer._save_job(stored_job)
        review_report = self.producer.get_production_review_report(job["job_id"])
        self.assertEqual(
            json.loads(review_report)["outcome"],
            "ready_for_import",
        )

    def test_core_foley_mixes_imports_and_counts_once_as_shared_asset(self):
        asset = self._add_core_foley()
        asset_id = asset["id"]
        adventure = json.loads(json.dumps(self.adventure))
        adventure["shared_assets"] = [{
            "asset_id": asset_id,
            "revision": 1,
            "purpose": "A restrained opening weather effect.",
        }]
        production = {
            "sfx_anchors": {
                "scene_opening": {
                    "asset_id": asset_id,
                    "revision": 1,
                    "essential": True,
                },
            },
            "sfx_cues": [
                {
                    "event_id": "ending:success",
                    "asset_id": asset_id,
                    "revision": 1,
                    "start_seconds": 0.1,
                    "duration_seconds": 0.05,
                    "essential": True,
                },
                {
                    "event_id": "ending:success",
                    "asset_id": asset_id,
                    "revision": 1,
                    "start_seconds": 0.2,
                    "duration_seconds": 0.05,
                    "essential": True,
                },
            ],
            "music_cues": [{
                "event_id": "ending:success",
                "cue_type": "success_closing",
                "start_seconds": 0,
                "duration_seconds": 5,
                "prompt": "A brief original, restrained victory closing.",
            }],
        }
        self.assertEqual(
            self.store.asset_usage_counts().get(asset_id, {}).get("usage_count", 0),
            0,
        )
        plan = self.producer.create_plan(adventure, production)
        self.assertFalse(any(
            warning.startswith("optional_sfx_missing:")
            for warning in plan["warnings"]
        ))

        with patch(
            "mystery_phone.audio_mixer.mix_authored_script",
            wraps=audio_mixer.mix_authored_script,
        ) as mixer:
            queued = self.producer.start_job(plan["plan_hash"], mode="mock")
            job = self._wait(queued["job_id"])

        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["warnings"], 0)
        opening = next(
            call for call in mixer.call_args_list
            if any(
                cue.get("anchor_id") == "scene_opening"
                for cue in call.kwargs["sound_effects"]
            )
        )
        cue = next(
            cue for cue in opening.kwargs["sound_effects"]
            if cue.get("asset_id") == asset_id
        )
        self.assertEqual(cue["revision"], 1)
        self.assertEqual(
            cue["audio"],
            self.library.read_audio(asset_id, kind="master", revision=1),
        )
        self.assertTrue(any(
            item.get("kind") == "sound_effect"
            and item.get("anchor") == "scene_opening"
            and item.get("status") == "mixed"
            for item in opening.kwargs["diagnostics"]["cues"]
        ))
        usage = self.store.asset_usage_counts()[asset_id]
        self.assertEqual(usage["usage_count"], 1)
        self.assertEqual(
            usage["used_in_adventures"],
            [adventure["adventure_id"]],
        )
        imported = self.store._read_registry()["adventures"][
            adventure["adventure_id"]
        ]
        self.assertEqual(
            imported["revisions"]["1"]["validation_status"],
            "ready",
        )
        with zipfile.ZipFile(
            io.BytesIO(self.producer.get_package(job["job_id"]))
        ) as archive:
            packaged_adventure = json.loads(archive.read("adventure.json"))
            self.assertEqual(
                packaged_adventure["shared_assets"][0]["asset_id"],
                asset_id,
            )
            review = json.loads(
                archive.read("sources/production-review-report.json")
            )
            success_cues = review["mixed_cues"]["ending:success"]
            timed_effects = [
                cue for cue in success_cues
                if cue.get("kind") == "sound_effect"
                and cue.get("asset_id") == asset_id
            ]
            self.assertEqual(len(timed_effects), 2)
            self.assertTrue(all(cue["gain_db"] == -10.0 for cue in timed_effects))
            self.assertLessEqual(
                timed_effects[0]["start_seconds"]
                + timed_effects[0]["duration_seconds"],
                timed_effects[1]["start_seconds"] + 1e-6,
            )
            closing_music = next(
                cue for cue in success_cues
                if cue.get("kind") == "music"
                and cue.get("anchor") == "success_closing"
            )
            self.assertTrue(all(
                cue["start_seconds"] + cue["duration_seconds"]
                <= closing_music["start_seconds"] + 1e-6
                for cue in timed_effects
            ))
            self.assertEqual(closing_music["gain_db"], -16.0)
            self.assertEqual(closing_music["effective_gain_db_under_speech"], -18.0)
            for name in archive.namelist():
                if name.startswith("audio/") and name.endswith(".wav"):
                    with wave.open(io.BytesIO(archive.read(name)), "rb") as wav:
                        self.assertEqual(wav.getframerate(), 8000)
                        self.assertEqual(wav.getnchannels(), 1)
                        self.assertEqual(wav.getsampwidth(), 2)

    def test_inline_script_sfx_is_pinned_registered_mixed_and_reported(self):
        asset = self._add_core_foley()
        adventure = json.loads(json.dumps(self.adventure))
        operator = next(
            character
            for character in adventure["characters"]
            if character["role"] == "operator"
        )
        callers = [
            character
            for character in adventure["characters"]
            if character["role"] != "operator"
        ]
        caller = callers[0]
        second_caller = callers[1] if len(callers) > 1 else caller
        production = {
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "correct:1": [
                        {"speaker": caller["id"], "text": "The evidence is clear."},
                        {
                            "type": "sfx",
                            "asset_id": asset["id"],
                            "revision": 1,
                            "gain_db": -8,
                            "overlap_mode": "insert_beat",
                            "pause_before_ms": 20,
                            "pause_after_ms": 30,
                            "essential": True,
                        },
                        {"speaker": second_caller["id"], "text": "Listen, the next room is open."},
                    ],
                    "ending:failure:1": [
                        {"speaker": caller["id"], "text": "The storm closed the road."},
                        {"speaker": second_caller["id"], "text": "Then we must use the river path."},
                    ],
                },
            },
        }
        broken = json.loads(json.dumps(production))
        broken["audio_script"]["events"]["correct:1"][1]["revision"] = 88
        with self.assertRaises(BatchProductionError) as rejected:
            self.producer.create_plan(adventure, broken)
        self.assertEqual(rejected.exception.code, "sound_archive_preflight_failed")

        plan = self.producer.create_plan(adventure, production)
        descriptor = json.loads(
            (self.producer.plans_root / f"{plan['plan_hash']}.json").read_text(
                encoding="utf-8"
            )
        )
        correct_script = descriptor["script"]["correct:1"]
        self.assertEqual(
            [turn.get("speaker_id") for turn in correct_script if turn.get("type") != "sfx"],
            [caller["id"], second_caller["id"]],
        )
        self.assertNotIn(operator["id"], [
            turn.get("speaker_id")
            for turn in correct_script
            if turn.get("type") != "sfx"
        ])
        self.assertEqual(correct_script[1]["type"], "sfx")
        self.assertEqual(len(descriptor["script"]["ending:failure:1"]), 2)
        self.assertIn(
            (asset["id"], 1),
            {
                (item["asset_id"], item["revision"])
                for item in descriptor["adventure"]["shared_assets"]
            },
        )
        queued = self.producer.start_job(plan["plan_hash"], mode="mock")
        job = self._wait(queued["job_id"])
        self.assertEqual(job["status"], "completed")
        with zipfile.ZipFile(io.BytesIO(self.producer.get_package(job["job_id"]))) as archive:
            package_adventure = json.loads(archive.read("adventure.json"))
            report = json.loads(
                archive.read("sources/production-review-report.json")
            )
        self.assertIn(
            (asset["id"], 1),
            {
                (item["asset_id"], item["revision"])
                for item in package_adventure["shared_assets"]
            },
        )
        inline = [
            cue for cue in report["mixed_cues"]["correct:1"]
            if cue.get("asset_id") == asset["id"]
        ]
        self.assertEqual(len(inline), 1)
        self.assertEqual(inline[0]["status"], "inserted_beat")
        self.assertEqual(inline[0]["overlap_mode"], "insert_beat")
        self.assertEqual(
            self.store.asset_usage_counts()[asset["id"]]["usage_count"],
            1,
        )

    def test_operator_reuse_is_limited_to_manifest_and_verified_text(self):
        phrase = audio_collections.operator_phrase_manifest()[0]
        self.assertEqual(len(audio_collections.operator_phrase_manifest()), 52)
        metadata = {
            "display_name": phrase["display_name"],
            "category": "reusable_speech",
            "themes": [],
            "characters": [],
            "description": "Approved exact Operator wording.",
            "intended_use": "Manifest-matched Operator phrase.",
            "owner_supplied": True,
            "speech_key": phrase["speech_key"],
            "speech_text": phrase["text"],
            "speech_text_sha256": audio_library.reusable_speech_text_sha256(phrase["text"]),
            "speech_voice": "Kore",
            "source": "Owner supplied",
            "licence": "Owner supplied",
        }
        self.library.add_recording(
            phrase["id"],
            _test_wav(),
            "operator.wav",
            metadata,
        )
        catalog = self.library._catalog()
        stored = next(asset for asset in catalog["assets"] if asset["id"] == phrase["id"])
        stored["technical_metadata"]["approval_status"] = "needs_review"
        stored["revisions"][-1]["technical_metadata"]["approval_status"] = "needs_review"
        self.library._write_catalog(catalog)
        adventure = json.loads(json.dumps(self.adventure))
        adventure["characters"][0]["voice_id"] = "Kore"
        production = {
            "offline_assets": {"opening": [phrase["id"]]},
            "event_scripts": {
                "opening": [{
                    "speaker": "switchboard_operator",
                    "text": phrase["text"],
                }],
            }
        }
        unapproved_plan = self.producer.create_plan(adventure, production)
        self.assertEqual(
            unapproved_plan["model_counts"]["gemini-3.8-flash-tts"]["reuse"],
            5,
        )
        catalog = self.library._catalog()
        stored = next(asset for asset in catalog["assets"] if asset["id"] == phrase["id"])
        stored["technical_metadata"]["approval_status"] = "approved"
        stored["revisions"][-1]["technical_metadata"]["approval_status"] = "approved"
        self.library._write_catalog(catalog)
        plan = self.producer.create_plan(adventure, production)
        self.assertEqual(
            plan["model_counts"]["gemini-3.8-flash-tts"]["reuse"],
            6,
        )
        self.assertEqual(
            plan["model_counts"]["gemini-3.8-flash-tts"]["billable"],
            22,
        )
        self.assertEqual(
            plan["model_counts"]["gemini-3.8-flash-lite-tts"]["billable"],
            0,
        )

    def test_local_layer_assets_require_explicit_approval(self):
        class FakeLibrary:
            def __init__(self, approval_status):
                self.asset = {
                    "id": "test.ambience",
                    "category": "ambience",
                    "revision": 1,
                    "enabled": True,
                    "owner_supplied": True,
                    "technical_metadata": {
                        "approval_status": approval_status,
                    },
                    "revisions": [{
                        "revision": 1,
                        "telephone_file_reference": "test.wav",
                        "technical_metadata": {
                            "approval_status": approval_status,
                        },
                    }],
                }

            def get_asset(self, _asset_id):
                return self.asset

            @staticmethod
            def _revision_for(asset, revision):
                return next(
                    (
                        item for item in asset["revisions"]
                        if item["revision"] == revision
                    ),
                    None,
                )

            @staticmethod
            def is_revision_available(_asset_id, revision):
                return revision == 1

            @staticmethod
            def _has_valid_recording(_asset):
                return True

            @staticmethod
            def read_audio(_asset_id, *, kind, revision):
                return b"approved-test-audio"

        for approval_status in (None, "pending", "needs_review", "rejected"):
            with self.subTest(approval_status=approval_status):
                self.assertIsNone(
                    _safe_asset_audio(
                        FakeLibrary(approval_status),
                        "test.ambience",
                        "any-theme",
                        expected_categories={"ambience"},
                    )
                )
        approved = _safe_asset_audio(
            FakeLibrary("approved"),
            "test.ambience",
            "any-theme",
            expected_categories={"ambience"},
        )
        self.assertEqual(approved["audio"], b"approved-test-audio")

    def test_provider_uncertainty_is_not_retryable_and_orphans_quarantine(self):
        provider = GeminiAudioProvider()
        calls = 0

        def uncertain(*_args, **_kwargs):
            nonlocal calls
            calls += 1
            raise ProviderAudioError(
                "timeout",
                "provider uncertain",
                billing_uncertain=True,
            )

        self.producer.provider = provider
        plan = self.producer.create_plan(self.adventure)
        with (
            patch.object(provider, "synthesize_speech", side_effect=uncertain),
            patch.object(provider, "generate_music", side_effect=uncertain),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            job = self._wait(queued["job_id"])
        self.assertEqual(job["status"], "billing_uncertain")
        self.assertEqual(calls, 1)
        recovery_path = (
            self.root
            / "batch"
            / "generation-recovery"
            / f"{queued['job_id']}.json"
        )
        self.assertEqual(
            self.producer.jobs_root,
            self.root / "batch" / "preparation-progress",
        )
        self.assertEqual(
            self.producer.recovery_root,
            self.root / "batch" / "generation-recovery",
        )
        recovery = json.loads(recovery_path.read_text(encoding="utf-8"))
        self.assertEqual(recovery["status"], "billing_uncertain")
        self.assertEqual(recovery["request_count"], 1)
        self.assertNotIn("sensitive", recovery_path.read_text(encoding="utf-8"))
        with self.assertRaises(BatchProductionError):
            self.producer.resume_job(queued["job_id"])

        orphan_id = "a" * 32
        orphan = {
            "job_id": orphan_id,
            "plan_hash": plan["plan_hash"],
            "status": "running",
            "stage": "speech",
            "in_flight": {"item_key_sha256": "f" * 64},
            "failures": [],
        }
        legacy_job_path = self.root / "batch" / "jobs" / f"{orphan_id}.json"
        legacy_job_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_job_path.write_text(
            json.dumps(orphan),
            encoding="utf-8",
        )
        recovered = BatchProducer(
            self.library,
            self.root / "batch",
            store=self.store,
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
        )
        self.assertEqual(recovered.get_job(orphan_id)["status"], "billing_uncertain")
        orphan_recovery = json.loads(
            (
                self.root
                / "batch"
                / "generation-recovery"
                / f"{orphan_id}.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(orphan_recovery["status"], "billing_uncertain")
        self.assertEqual(orphan_recovery["request_count"], 0)

    def test_socket_reset_uses_billing_uncertain_exception_without_retry(self):
        class ResettingOpener:
            def __init__(self):
                self.calls = 0

            def open(self, *args, **kwargs):
                self.calls += 1
                raise ConnectionResetError("private connection detail")

        opener = ResettingOpener()
        provider = GeminiAudioProvider(provider_engine=object(), opener=opener)
        with self.assertRaises(BillingUncertainTimeoutError) as raised:
            provider._open(
                urllib.request.Request(
                    "https://generativelanguage.googleapis.com/v1beta/test",
                    data=b"{}",
                    method="POST",
                )
            )
        self.assertTrue(raised.exception.billing_uncertain)
        self.assertEqual(raised.exception.code, "connection_lost")
        self.assertEqual(opener.calls, 1)

    def test_saved_legacy_paused_job_preserves_audio_cache_and_resumes_without_rebilling(self):
        entered = threading.Event()
        release = threading.Event()
        calls = 0

        def synthesize(*_args, **_kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("test release timeout")
            return _test_speech_pcm()

        provider = GeminiAudioProvider()
        self.producer.provider = provider
        plan = self.producer.create_plan(self.adventure)
        with (
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", return_value=_test_wav()),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            self.assertTrue(entered.wait(5))
            self.producer.pause_job(queued["job_id"])
            release.set()
            paused = self._wait(queued["job_id"])
            self.assertEqual(paused["status"], "paused")
            job_path = self.producer.jobs_root / f"{queued['job_id']}.json"
            saved_job = json.loads(job_path.read_text(encoding="utf-8"))
            cached_files_before = {
                path: path.read_bytes()
                for root in (
                    self.producer.cache_root,
                    self.producer.speech_cache_root,
                )
                for path in root.rglob("*")
                if path.is_file()
            }
            self.assertTrue(saved_job["items"])
            self.assertTrue(cached_files_before)
            for added_field in (
                "adventure_title",
                "adventure_id",
                "package_id",
            ):
                saved_job.pop(added_field, None)
            job_path.write_text(json.dumps(saved_job), encoding="utf-8")
            legacy_job_bytes = job_path.read_bytes()
            restored = self.producer.get_job(queued["job_id"])
            self.assertEqual(restored["status"], "paused")
            self.assertEqual(
                restored["adventure_title"],
                self.adventure["metadata"]["title"],
            )
            self.assertEqual(job_path.read_bytes(), legacy_job_bytes)
            self.assertEqual(
                self.producer._load_job(queued["job_id"])["items"],
                saved_job["items"],
            )
            for path, content in cached_files_before.items():
                self.assertEqual(path.read_bytes(), content)
            resumed = self.producer.resume_job(
                queued["job_id"],
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            completed = self._wait(resumed["job_id"])
        self.producer.provider = provider
        report = self.producer.get_report(resumed["job_id"])
        self.assertEqual(
            completed["status"],
            "completed",
            report.decode("utf-8", "replace") if report else "No job report was saved.",
        )
        self.assertEqual(calls, plan["request_count"])
        for path, content in cached_files_before.items():
            self.assertEqual(path.read_bytes(), content)

    def test_cross_plan_speech_cache_reuses_validated_clips_without_provider_calls(self):
        provider = GeminiAudioProvider()
        calls = 0

        def synthesize(*_args, **_kwargs):
            nonlocal calls
            calls += 1
            return _test_speech_pcm()

        self.producer.provider = provider
        plan = self.producer.create_plan(self.adventure)
        with (
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", return_value=_test_wav()),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            completed = self._wait(queued["job_id"])
            self.assertEqual(completed["status"], "completed")
            first_plan_calls = calls
            self.assertGreater(first_plan_calls, 0)

            next_plan = self.producer.create_plan(self.adventure)
            for model in TTS_MODELS:
                self.assertEqual(
                    next_plan["model_counts"][model]["billable"],
                    0,
                )
                self.assertEqual(
                    next_plan["model_counts"][model]["reuse"],
                    plan["model_counts"][model]["reuse"]
                    + plan["model_counts"][model]["billable"],
                )
            self.assertEqual(first_plan_calls, plan["request_count"])
            self.assertEqual(next_plan["request_count"], 0)
            descriptor = self.producer._load_plan(next_plan["plan_hash"])
            cached_speech = next(iter(descriptor["speech_cache"].values()))
            master_path = (
                self.producer.speech_cache_root
                / f"{cached_speech['key_sha256']}.master.wav"
            )
            with wave.open(os.fspath(master_path), "rb") as cached_master:
                self.assertEqual(
                    cached_master.getframerate(),
                    audio_mixer.MASTER_SAMPLE_RATE,
                )
                self.assertEqual(cached_master.getnchannels(), 1)
                self.assertEqual(cached_master.getsampwidth(), 2)
            queued = self.producer.start_job(
                next_plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=next_plan["plan_hash"],
                hard_request_limit=0,
            )
            completed = self._wait(queued["job_id"])
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(calls, first_plan_calls)

        (
            self.producer.speech_cache_root
            / f"{cached_speech['key_sha256']}.telephone.wav"
        ).write_bytes(b"corrupt cached audio")
        damaged_plan = self.producer.create_plan(self.adventure)
        damaged_counts = damaged_plan["model_counts"]["gemini-3.8-flash-tts"]
        self.assertGreater(damaged_counts["billable"], 0)
        self.assertIn("invalid_speech_cache_ignored", damaged_plan["warnings"])
        self.assertEqual(calls, first_plan_calls)

    def test_cross_plan_music_cache_reuses_verified_lyria_clips(self):
        provider = GeminiAudioProvider()
        speech_calls = 0
        music_calls = 0
        production = {
            "music_cues": [{
                "event_id": "opening",
                "cue_type": "opening_signature",
                "start_seconds": 0,
                "duration_seconds": 3,
                "prompt": "An original, gentle orchestral opening.",
            }],
        }

        def synthesize(*_args, **_kwargs):
            nonlocal speech_calls
            speech_calls += 1
            return _test_speech_pcm()

        def generate_music(*_args, **_kwargs):
            nonlocal music_calls
            music_calls += 1
            return _test_wav()

        self.producer.provider = provider
        plan = self.producer.create_plan(self.adventure, production)
        model = audio_collections.LYRIA_3_CLIP_MODEL
        self.assertEqual(plan["model_counts"][model]["billable"], 1)
        with (
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", side_effect=generate_music),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            completed = self._wait(queued["job_id"])
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(music_calls, 1)
        self.assertGreater(speech_calls, 0)

        next_plan = self.producer.create_plan(self.adventure, production)
        self.assertNotEqual(next_plan["plan_hash"], plan["plan_hash"])
        self.assertEqual(next_plan["model_counts"][model]["reuse"], 1)
        self.assertEqual(next_plan["model_counts"][model]["billable"], 0)
        self.assertEqual(next_plan["request_count"], 0)
        descriptor = self.producer._load_plan(next_plan["plan_hash"])
        cache_ref = descriptor["music"][0]["music_cache"]
        cache_audio = self.producer.music_cache_root / (
            f"{cache_ref['key_sha256']}.wav"
        )
        self.assertTrue(cache_audio.is_file())

        with (
            patch.object(
                provider,
                "synthesize_speech",
                side_effect=AssertionError("cached speech must not be billed"),
            ),
            patch.object(
                provider,
                "generate_music",
                side_effect=AssertionError("cached music must not be billed"),
            ),
        ):
            queued = self.producer.start_job(
                next_plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=next_plan["plan_hash"],
                hard_request_limit=0,
            )
            reused = self._wait(queued["job_id"])
        self.assertEqual(reused["status"], "completed")
        self.assertEqual(music_calls, 1)
        self.assertEqual(speech_calls, plan["request_count"] - 1)

        cache_audio.write_bytes(b"tampered music cache")
        damaged_plan = self.producer.create_plan(self.adventure, production)
        self.assertEqual(damaged_plan["model_counts"][model]["reuse"], 0)
        self.assertEqual(damaged_plan["model_counts"][model]["billable"], 1)
        self.assertIn("invalid_music_cache_ignored", damaged_plan["warnings"])

    def test_repeated_music_prompts_bill_once_per_synthesis_key(self):
        provider = GeminiAudioProvider()
        self.producer.provider = provider
        self.producer.options["batch_audio_execution_enabled"] = True
        stages = self.adventure["case"]["stages"]
        self.assertGreaterEqual(len(stages), 2)
        prompts = [
            "A restrained orchestral motif for the moonlit manor.",
            "A delicate piano motif for the quiet library.",
            "A low, tense motif for the locked gallery.",
            "A soft resolution motif for the candlelit study.",
        ]
        cues = []

        def add_cue(event_id, cue_type, duration, prompt, *, loop=False):
            cue_index = len(cues)
            cues.append({
                "event_id": event_id,
                "cue_type": cue_type,
                "start_seconds": 0,
                "duration_seconds": duration,
                "prompt": prompt,
                "gain_db": -5 - cue_index,
                "duck_db": -2 - (cue_index % 3),
                "fade_in_seconds": 0.1 + (cue_index * 0.01),
                "fade_out_seconds": 0.3 + (cue_index * 0.02),
                "loop": loop,
                "crossfade_ms": 200 + (cue_index * 10),
                "essential": True,
            })

        for index in range(2):
            for event_id, cue_type, loop in (
                (f"stage:{index + 1}", "transition", False),
                (
                    f"replay:{index + 1}",
                    "underscore" if index == 0 else "transition",
                    index == 0,
                ),
                (
                    f"ending:failure:{index + 1}",
                    "failure_closing",
                    False,
                ),
            ):
                add_cue(
                    event_id,
                    cue_type,
                    3,
                    prompts[index],
                    loop=loop,
                )
        add_cue("opening", "opening_signature", 3, prompts[2])
        add_cue("ending:success", "success_closing", 5, prompts[3])
        production = {"music_cues": cues}
        plan = self.producer.create_plan(self.adventure, production)
        model = audio_collections.LYRIA_3_CLIP_MODEL
        self.assertEqual(plan["model_counts"][model]["billable"], 4)
        self.assertEqual(
            plan["model_counts"][model]["reuse"],
            len(cues) - 4,
        )
        self.assertEqual(
            plan["estimated_cost_usd"]["known_lyria_usd"],
            0.16,
        )
        descriptor = self.producer._load_plan(plan["plan_hash"])
        self.assertEqual(
            sum(not cue.get("in_plan_cache_hit") for cue in descriptor["music"]),
            4,
        )
        self.assertEqual(
            sum(
                bool(cue.get("in_plan_cache_hit"))
                for cue in descriptor["music"]
            ),
            len(cues) - 4,
        )

        music_calls = []

        def generate_music(prompt, selected_model, duration, **_kwargs):
            music_calls.append((selected_model, prompt, duration))
            return _test_wav()

        with (
            patch.object(
                provider,
                "synthesize_speech",
                return_value=_test_speech_pcm(),
            ),
            patch.object(provider, "generate_music", side_effect=generate_music),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
            patch(
                "mystery_phone.audio_mixer.mix_authored_script",
                wraps=audio_mixer.mix_authored_script,
            ) as mixer,
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            completed = self._wait(queued["job_id"])
            self.assertEqual(
                completed["status"],
                "completed",
                (self.producer.get_report(queued["job_id"]) or b"").decode(
                    "utf-8",
                    "replace",
                ),
            )
            review = json.loads(
                self.producer.get_production_review_report(queued["job_id"])
            )

        expected_keys = {
            (cue["model"], cue["prompt"], cue["synthesis_duration_seconds"])
            for cue in descriptor["music"]
        }
        self.assertEqual(len(expected_keys), 4)
        self.assertEqual(len(music_calls), 4)
        self.assertEqual(set(music_calls), expected_keys)
        self.assertEqual(completed["requests_counted"], plan["request_count"])
        for cue in cues:
            event_mix = next(
                call for call in mixer.call_args_list
                if any(
                    music_cue.get("gain_db") == cue["gain_db"]
                    for music_cue in call.kwargs.get("music_cues", [])
                )
            )
            mixed = next(
                item for item in event_mix.kwargs["music_cues"]
                if item.get("gain_db") == cue["gain_db"]
            )
            self.assertEqual(mixed["gain_db"], cue["gain_db"])
            self.assertEqual(mixed["duck_db"], cue["duck_db"])
            self.assertEqual(
                mixed["fade_in_seconds"],
                cue["fade_in_seconds"],
            )
            self.assertEqual(
                mixed["fade_out_seconds"],
                cue["fade_out_seconds"],
            )
            self.assertEqual(mixed["loop"], cue["loop"])
            reported = next(
                item for item in review["mixed_cues"][cue["event_id"]]
                if item.get("kind") == "music"
                and item.get("anchor") == cue["cue_type"]
            )
            self.assertEqual(reported["gain_db"], cue["gain_db"])
            self.assertEqual(reported["looped"], cue["loop"])

        next_plan = self.producer.create_plan(self.adventure, production)
        self.assertEqual(next_plan["model_counts"][model]["billable"], 0)
        self.assertEqual(
            next_plan["model_counts"][model]["reuse"],
            len(cues),
        )
        self.assertEqual(next_plan["request_count"], 0)
        next_descriptor = self.producer._load_plan(next_plan["plan_hash"])
        self.assertTrue(all(
            isinstance(cue.get("music_cache"), dict)
            for cue in next_descriptor["music"]
        ))
        with (
            patch.object(
                provider,
                "synthesize_speech",
                side_effect=AssertionError("cached speech must not be billed"),
            ),
            patch.object(
                provider,
                "generate_music",
                side_effect=AssertionError("cached music must not be billed"),
            ),
        ):
            queued = self.producer.start_job(
                next_plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=next_plan["plan_hash"],
                hard_request_limit=0,
            )
            reused = self._wait(queued["job_id"])
        self.assertEqual(reused["status"], "completed")
        self.assertEqual(len(music_calls), 4)

    def test_completed_duplicate_music_cues_are_not_counted_as_cached_twice(self):
        cue = {
            "model": audio_collections.LYRIA_3_CLIP_MODEL,
            "prompt": "One shared instrumental cue.",
            "duration_seconds": 3,
        }
        descriptor = {
            "script": {},
            "music": [dict(cue), dict(cue)],
            "adventure": {"metadata": {"theme_id": "theme-1"}},
            "production": {},
        }
        job = {
            "mode": "execute",
            "completed_item_keys": [_sha256(b"music:0")],
        }

        summary = self.producer._job_work_summary(job, descriptor)

        self.assertEqual(summary["cached_items"], 1)
        self.assertEqual(summary["remaining_music_items"], 0)

    def test_continue_verification_deduplicates_missing_music_cues(self):
        repeated = {
            "model": audio_collections.LYRIA_3_CLIP_MODEL,
            "prompt": "Repeated cue absent from the local cache.",
            "duration_seconds": 3,
        }
        unique = {
            "model": audio_collections.LYRIA_3_CLIP_MODEL,
            "prompt": "A second missing unique cue.",
            "duration_seconds": 3,
        }
        descriptor = {
            "plan_hash": "f" * 64,
            "script": {},
            "music": [dict(repeated), dict(repeated), dict(unique)],
        }
        job = {
            "job_id": "f" * 32,
            "plan_hash": descriptor["plan_hash"],
            "mode": "execute",
            "requests_counted": 1,
        }

        with (
            patch.object(self.producer, "_read_music_cache", return_value=None),
            patch.object(self.producer, "_read_cache", return_value=None),
        ):
            verification = self.producer._scratch_continue_verification(
                job,
                descriptor,
            )

        self.assertEqual(verification["remaining_clips"], 3)
        self.assertEqual(verification["remaining_requests"], 2)
        self.assertEqual(verification["minimum_request_limit"], 3)

    def test_speech_rate_limit_reuses_completed_duplicate_music_from_cache(self):
        cue = {
            "model": audio_collections.LYRIA_3_CLIP_MODEL,
            "prompt": "One shared instrumental cue.",
            "duration_seconds": 3,
        }
        descriptor = {
            "script": {},
            "music": [dict(cue), dict(cue)],
        }
        synthesis_key = self.producer._music_cache_key(
            cue["model"],
            cue["prompt"],
            cue["duration_seconds"],
        )
        job = {
            "job_id": "d" * 32,
            "status": "running",
            "completed_items": 1,
            "completed_item_keys": [_sha256(b"music:0")],
        }

        with (
            patch.object(
                self.producer,
                "_read_music_cache",
                return_value={"audio": _test_wav()},
            ) as read_music,
            patch.object(
                self.producer,
                "_get_or_create_audio",
                side_effect=AssertionError("completed Lyria cue must not be billed"),
            ),
        ):
            result = self.producer._continue_pending_music_after_speech_rate_limit(
                job,
                descriptor,
                GeminiAudioProvider(),
            )

        self.assertTrue(result)
        read_music.assert_called_once_with(
            synthesis_key,
            model=cue["model"],
            prompt=cue["prompt"],
            duration=cue["duration_seconds"],
        )
        self.assertIn(_sha256(b"music:1"), job["completed_item_keys"])
        self.assertEqual(job["completed_items"], 2)

    def test_failed_optional_music_is_not_regenerated_for_duplicate_cues(self):
        prompt = "One optional instrumental cue."
        plan = self.producer.create_plan(
            self.adventure,
            {
                "music_cues": [
                    {
                        "event_id": "opening",
                        "cue_type": "opening_signature",
                        "start_seconds": 0,
                        "duration_seconds": 3,
                        "prompt": prompt,
                        "essential": False,
                    },
                    {
                        "event_id": "stage:1",
                        "cue_type": "transition",
                        "start_seconds": 0,
                        "duration_seconds": 3,
                        "prompt": prompt,
                        "essential": True,
                    },
                ],
            },
        )
        descriptor = self.producer._load_plan(plan["plan_hash"])
        job = {
            "job_id": "e" * 32,
            "status": "running",
            "warning_codes": [],
        }

        with (
            patch.object(
                self.producer,
                "_get_or_create_audio",
                return_value=None,
            ) as get_audio,
            self.assertRaises(BatchProductionError) as raised,
        ):
            self.producer._render_all(job, descriptor, GeminiAudioProvider())

        self.assertEqual(raised.exception.code, "essential_music_missing")
        self.assertEqual(get_audio.call_count, 1)

    def test_uncertain_speech_continuation_verifies_and_reuses_plan_music(self):
        provider = GeminiAudioProvider()
        self.producer.provider = provider
        self.producer.options["batch_audio_execution_enabled"] = True
        production = {
            "music_cues": [
                {
                    "event_id": "opening",
                    "cue_type": "opening_signature",
                    "start_seconds": 0,
                    "duration_seconds": 3,
                    "prompt": "A soft motif for a quiet arrival.",
                },
                {
                    "event_id": "stage:1",
                    "cue_type": "transition",
                    "start_seconds": 0,
                    "duration_seconds": 3,
                    "prompt": "A soft motif for a quiet arrival.",
                },
                {
                    "event_id": "replay:1",
                    "cue_type": "underscore",
                    "start_seconds": 0,
                    "duration_seconds": 3,
                    "prompt": "A restrained motif for a dark hallway.",
                },
                {
                    "event_id": "ending:failure:1",
                    "cue_type": "failure_closing",
                    "start_seconds": 0,
                    "duration_seconds": 3,
                    "prompt": "A restrained motif for a dark hallway.",
                },
            ],
        }
        plan = self.producer.create_plan(self.adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        music_keys = {
            cue["synthesis_key_sha256"]
            for cue in descriptor["music"]
            if not cue.get("reuse")
        }
        expected_reused = sum(
            bool(item)
            for item in descriptor.get("reusable", {}).values()
        ) + sum(
            1 for cue in descriptor["music"] if cue.get("reuse")
        ) + sum(
            1 for cue in descriptor["music"] if cue.get("music_cache")
        )
        music_calls = []
        speech_calls = 0

        def generate_music(prompt, model, duration, **_kwargs):
            music_calls.append((model, prompt, duration))
            return _test_wav()

        def synthesize_speech(*_args, **_kwargs):
            nonlocal speech_calls
            speech_calls += 1
            if speech_calls == 1:
                raise BillingUncertainTimeoutError(
                    "The first speech request may have been billed."
                )
            return _test_speech_pcm()

        with (
            patch.object(
                provider,
                "synthesize_speech",
                side_effect=synthesize_speech,
            ),
            patch.object(
                provider,
                "generate_music",
                side_effect=generate_music,
            ),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            self.assertLessEqual(
                queued["reused_count"],
                queued["total_items"],
            )
            self.assertEqual(queued["reused_count"], expected_reused)
            stopped = self._wait(queued["job_id"])
            self.assertEqual(stopped["status"], "billing_uncertain")
            verification = self.producer.verify_continue_job(queued["job_id"])
            saved_job = self.producer._load_job(queued["job_id"])
            work = self.producer._job_work_summary(
                saved_job,
                descriptor,
            )
            speech_request_count = (
                plan["request_count"] - len(music_keys)
            )
            self.assertEqual(work["remaining_music_items"], 0)
            self.assertEqual(
                verification["remaining_clips"],
                work["remaining_speech_items"],
            )
            self.assertEqual(
                verification["remaining_requests"],
                speech_request_count,
            )
            self.assertLessEqual(
                verification["verified_clips"],
                verification["total_clips"],
            )
            self.assertEqual(len(music_calls), len(music_keys))

            continued = self.producer.continue_job(
                queued["job_id"],
                verification_token=verification["verification_token"],
                confirm_continue=True,
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=verification["minimum_request_limit"],
            )
            completed = self._wait(continued["job_id"])

        self.assertEqual(completed["status"], "completed")
        self.assertLessEqual(
            completed["completed_items"],
            completed["total_items"],
        )
        self.assertEqual(len(music_calls), len(music_keys))
        self.assertEqual(
            {
                self.producer._music_cache_key(model, prompt, duration)
                for model, prompt, duration in music_calls
            },
            music_keys,
        )

    def test_uncertain_first_music_cue_continuation_deduplicates_requests(self):
        provider = GeminiAudioProvider()
        self.producer.provider = provider
        self.producer.options["batch_audio_execution_enabled"] = True
        production = {
            "music_cues": [
                {
                    "event_id": "opening",
                    "cue_type": "opening_signature",
                    "start_seconds": 0,
                    "duration_seconds": 3,
                    "prompt": "Unique repeated cue after uncertain first request.",
                },
                {
                    "event_id": "stage:1",
                    "cue_type": "transition",
                    "start_seconds": 0,
                    "duration_seconds": 3,
                    "prompt": "Unique repeated cue after uncertain first request.",
                },
                {
                    "event_id": "replay:1",
                    "cue_type": "underscore",
                    "start_seconds": 0,
                    "duration_seconds": 3,
                    "prompt": "A separate cue needed once after continuation.",
                },
            ],
        }
        plan = self.producer.create_plan(self.adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        music_keys = {
            cue["synthesis_key_sha256"]
            for cue in descriptor["music"]
            if not cue.get("reuse")
        }
        self.assertEqual(len(music_keys), 2)
        music_attempts = []
        speech_calls = 0

        def generate_music(prompt, model, duration, **_kwargs):
            synthesis_key = self.producer._music_cache_key(
                model,
                prompt,
                duration,
            )
            music_attempts.append(synthesis_key)
            if len(music_attempts) == 1:
                raise BillingUncertainTimeoutError(
                    "The first Lyria response may have been billed."
                )
            return _test_wav()

        def synthesize_speech(*_args, **_kwargs):
            nonlocal speech_calls
            speech_calls += 1
            return _test_speech_pcm()

        with (
            patch.object(
                provider,
                "synthesize_speech",
                side_effect=synthesize_speech,
            ),
            patch.object(
                provider,
                "generate_music",
                side_effect=generate_music,
            ),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            stopped = self._wait(queued["job_id"])
            self.assertEqual(stopped["status"], "billing_uncertain")
            self.assertEqual(len(music_attempts), 1)
            first_key = music_attempts[0]
            self.assertFalse(
                (self.producer.music_cache_root / f"{first_key}.wav").exists()
            )
            self.assertFalse(
                (self.producer.music_cache_root / f"{first_key}.json").exists()
            )

            verification = self.producer.verify_continue_job(queued["job_id"])
            speech_request_count = plan["request_count"] - len(music_keys)
            expected_remaining = speech_request_count + len(music_keys)
            self.assertEqual(
                verification["remaining_requests"],
                expected_remaining,
            )
            self.assertEqual(
                verification["minimum_request_limit"],
                verification["already_sent"] + expected_remaining,
            )

            continuation_start = len(music_attempts)
            continued = self.producer.continue_job(
                queued["job_id"],
                verification_token=verification["verification_token"],
                confirm_continue=True,
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=verification["minimum_request_limit"],
            )
            completed = self._wait(continued["job_id"])

        self.assertEqual(completed["status"], "completed")
        self.assertLessEqual(
            completed["completed_items"],
            completed["total_items"],
        )
        self.assertEqual(
            Counter(music_attempts[continuation_start:]),
            Counter(music_keys),
        )
        self.assertEqual(speech_calls, plan["request_count"] - len(music_keys))

    def test_configured_gemini_timeout_is_used_for_tts_and_lyria_requests(self):
        class FakeResponse:
            def __init__(self, url, body):
                self.url = url
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def geturl(self):
                return self.url

            def getcode(self):
                return 200

            def read(self, _maximum):
                return self.body

        class CapturingOpener:
            def __init__(self, responses):
                self.responses = iter(responses)
                self.timeouts = []
                self.requests = []

            def open(self, request, timeout):
                self.timeouts.append(timeout)
                self.requests.append(request)
                return next(self.responses)

        speech_response = json.dumps({
            "candidates": [{
                "content": {
                    "parts": [{
                        "inlineData": {
                            "data": base64.b64encode(
                                _test_speech_pcm()
                            ).decode("ascii")
                        }
                    }]
                }
            }]
        }).encode("utf-8")
        music_response = json.dumps({
            "output_audio": {
                "data": base64.b64encode(b"offline-test-music").decode("ascii")
            }
        }).encode("utf-8")
        opener = CapturingOpener([
            FakeResponse(
                "https://generativelanguage.googleapis.com/v1beta/models/"
                "gemini-3.8-flash-lite-tts:generateContent",
                speech_response,
            ),
            FakeResponse(
                "https://generativelanguage.googleapis.com/v1beta/interactions",
                music_response,
            ),
        ])
        management_server = object.__new__(AudioLibraryManagementServer)
        management_server.options = {
            "gemini_api_key": "offline-test-key",
            "gemini_request_timeout_seconds": 180,
        }
        provider = management_server._create_execute_provider()
        provider.engine = SimpleNamespace(
            get_api_key=lambda: "offline-test-key"
        )
        provider.opener = opener
        transcript = "'Ell... I'm messin' with it—aren't I?!"
        direction = (
            "Voice Profile:\n"
            "Yorkshire vowels, gravelly low register, and an unhurried cadence.\n"
            "Delivery & Pacing:\n"
            "Whisper the opening, then bark the final word."
        )
        provider.synthesize_speech(
            transcript,
            "Achernar",
            direction=direction,
            model="gemini-3.8-flash-lite-tts",
        )
        provider.generate_music(
            "Original instrumental test cue.",
            next(iter(LYRIA_MODELS)),
            3,
        )
        self.assertEqual(opener.timeouts, [180.0, 180.0])
        self.assertEqual(
            [
                request.get_header("Connection")
                for request in opener.requests
            ],
            ["close", "close"],
        )
        self.assertEqual(
            [
                request._provider_response_timeout
                for request in opener.requests
            ],
            [180.0, 180.0],
        )
        request_payload = json.loads(opener.requests[0].data)
        speech_part = request_payload["contents"][0]["parts"][0]
        self.assertEqual(speech_part["text"], transcript)
        self.assertIn("Voice Profile:\n", speech_part["speechMetadata"]["style"])
        self.assertIn(direction, speech_part["speechMetadata"]["style"])
        self.assertIn(
            "Speak only the supplied transcript verbatim.",
            speech_part["speechMetadata"]["style"],
        )
        self.assertEqual(
            request_payload["generationConfig"]["speechConfig"]["voiceConfig"][
                "prebuiltVoiceConfig"
            ]["voiceName"],
            "Achernar",
        )
        self.assertNotIn("temperature", request_payload["generationConfig"])

    def test_gemini_timeout_defaults_to_180_and_clamps_environment_values(self):
        with patch.dict(os.environ):
            os.environ.pop("GEMINI_REQUEST_TIMEOUT_SECONDS", None)
            provider = GeminiAudioProvider(provider_engine=object())
        self.assertEqual(provider.timeout_seconds, 180.0)

        for configured, expected in (("20", 30.0), ("301", 300.0)):
            with self.subTest(configured=configured), patch.dict(
                os.environ,
                {"GEMINI_REQUEST_TIMEOUT_SECONDS": configured},
            ):
                provider = GeminiAudioProvider(provider_engine=object())
                self.assertEqual(provider.timeout_seconds, expected)

    def test_gemini_multi_speaker_requests_use_v1beta_structured_turn_metadata(self):
        class FakeResponse:
            def __init__(self, url, body):
                self.url = url
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def geturl(self):
                return self.url

            def getcode(self):
                return 200

            def read(self, _maximum):
                return self.body

        class CapturingOpener:
            def __init__(self):
                self.requests = []

            def open(self, request, timeout):
                self.requests.append(request)
                model = request.full_url.split("/models/", 1)[1].split(":", 1)[0]
                response = {
                    "candidates": [{
                        "content": {
                            "parts": [{
                                "inlineData": {
                                    "data": base64.b64encode(
                                        _test_speech_pcm()
                                    ).decode("ascii"),
                                },
                            }],
                        },
                    }],
                }
                return FakeResponse(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    json.dumps(response).encode("utf-8"),
                )

        opener = CapturingOpener()
        provider = GeminiAudioProvider(
            provider_engine=SimpleNamespace(
                get_api_key=lambda: "offline-test-key",
            ),
            opener=opener,
        )
        turns = [
            {
                "speaker_id": "mara",
                "text": "The north gate is open.",
                "direction": "Quietly, with a clipped final word.",
            },
            {
                "speaker_id": "inspector",
                "text": "Then we have only minutes.",
                "direction": "Measured and urgent.",
            },
        ]
        voices = {"mara": "Achernar", "inspector": "Puck"}
        for model in sorted(TTS_MODELS):
            with self.subTest(model=model):
                provider.synthesize_multi_speaker_speech(
                    turns,
                    voices,
                    model,
                )

        self.assertEqual(len(opener.requests), 2)
        for request in opener.requests:
            model = request.full_url.split("/models/", 1)[1].split(":", 1)[0]
            payload = json.loads(request.data)
            config = payload["generationConfig"]["speechConfig"][
                "multiSpeakerVoiceConfig"
            ]
            self.assertIn(model, TTS_MODELS)
            self.assertEqual(
                {
                    item["speaker"]: item["voiceConfig"][
                        "prebuiltVoiceConfig"
                    ]["voiceName"]
                    for item in config["speakerVoiceConfigs"]
                },
                {"Speaker1": "Achernar", "Speaker2": "Puck"},
            )
            parts = payload["contents"][0]["parts"]
            self.assertEqual([part["text"] for part in parts], [
                "The north gate is open.",
                "Then we have only minutes.",
            ])
            self.assertEqual(
                [part["speechMetadata"]["speaker"] for part in parts],
                ["Speaker1", "Speaker2"],
            )
            self.assertIn(
                turns[0]["direction"],
                parts[0]["speechMetadata"]["style"],
            )
            self.assertNotIn("British GPO", json.dumps(payload))
            self.assertTrue(all(
                not part["text"].startswith(("Speaker 1:", "Speaker 2:"))
                for part in parts
            ))

    def test_tts_pacing_is_per_model_with_a_small_cross_model_floor(self):
        clock = [101.0]
        slept = []
        job = {
            "job_id": "a" * 32,
            "plan_hash": "b" * 64,
            "mode": "execute",
            "status": "running",
            "last_tts_request_at_by_model": {
                "gemini-3.8-flash-tts": 100.0,
            },
            "last_any_tts_request_at": 100.0,
            "last_tts_model": "gemini-3.8-flash-tts",
        }

        def fake_sleep(interval):
            slept.append(interval)
            clock[0] += interval

        with (
            patch.object(self.producer, "tts_request_interval_seconds", 6.5),
            patch("mystery_phone.batch_producer.time.time", side_effect=lambda: clock[0]),
            patch("mystery_phone.batch_producer.time.sleep", side_effect=fake_sleep),
        ):
            self.assertTrue(self.producer._wait_for_tts_slot(
                job,
                "gemini-3.8-flash-lite-tts",
            ))
            self.assertAlmostEqual(sum(slept), 0.5)
            job["last_tts_model"] = "gemini-3.8-flash-lite-tts"
            job["last_any_tts_request_at"] = clock[0]
            self.assertTrue(self.producer._wait_for_tts_slot(
                job,
                "gemini-3.8-flash-tts",
            ))
        self.assertAlmostEqual(sum(slept), 5.5)

    def _two_speaker_source_and_turns(self, turns):
        adventure = json.loads(json.dumps(self.adventure))
        mara = next(
            character
            for character in adventure["characters"]
            if character["id"] == "mara_vale"
        )
        mara["voice_id"] = "Achernar"
        adventure["characters"].append({
            "id": "second_detective",
            "name": "Inspector Vale",
            "role": "character",
            "performance_direction": "Calm and precise.",
            "voice_id": "Puck",
        })
        return adventure, {
            "character_tts_model": "gemini-3.8-flash-lite-tts",
            "operator_tts_model": "gemini-3.8-flash-tts",
            "audio_script": {
                "schema_version": 1,
                "events": {"stage:1": turns},
            },
        }

    def test_two_speaker_grouping_caps_toggle_and_under_next_turn_isolation(self):
        turns = [
            {"speaker": speaker, "text": f"Line {index}."}
            for index, speaker in enumerate(
                (
                    "mara_vale",
                    "second_detective",
                    "mara_vale",
                    "second_detective",
                    "mara_vale",
                    "second_detective",
                    "mara_vale",
                    "second_detective",
                )
            )
        ]
        adventure, production = self._two_speaker_source_and_turns(turns)
        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        self.assertEqual(
            [
                group["turn_indices"]
                for group in descriptor["multi_speaker_groups"]["stage:1"]
            ],
            [[0, 1, 2, 3], [4, 5, 6, 7]],
        )
        self.assertTrue(plan["combine_two_speaker_scenes"])
        self.assertEqual(plan["planned_multi_speaker_calls"], 2)

        six_turn_plan = self.producer.create_plan(
            adventure,
            {**production, "multi_speaker_turn_cap": 6},
        )
        six_turn_descriptor = self.producer._load_plan(
            six_turn_plan["plan_hash"]
        )
        self.assertEqual(
            [
                group["turn_indices"]
                for group in six_turn_descriptor["multi_speaker_groups"]["stage:1"]
            ],
            [[0, 1, 2, 3, 4, 5], [6, 7]],
        )
        with self.assertRaises(BatchProductionError) as invalid_cap:
            self.producer.create_plan(
                adventure,
                {**production, "multi_speaker_turn_cap": 7},
            )
        self.assertEqual(
            invalid_cap.exception.code,
            "multi_speaker_setting_invalid",
        )

        disabled = self.producer.create_plan(
            adventure,
            {**production, "combine_two_speaker_scenes": False},
        )
        disabled_descriptor = self.producer._load_plan(disabled["plan_hash"])
        self.assertFalse(disabled["combine_two_speaker_scenes"])
        self.assertFalse(disabled_descriptor["multi_speaker_groups"])

        asset = self._add_core_foley()
        under_next_turn = turns[:1] + [{
            "type": "sfx",
            "asset_id": asset["id"],
            "revision": 1,
            "overlap_mode": "under_next_turn",
            "essential": True,
        }] + turns[1:7]
        under_next_adventure, under_next_production = (
            self._two_speaker_source_and_turns(under_next_turn)
        )
        under_next_plan = self.producer.create_plan(
            under_next_adventure,
            under_next_production,
        )
        under_next_descriptor = self.producer._load_plan(
            under_next_plan["plan_hash"]
        )
        self.assertEqual(
            [
                group["turn_indices"]
                for group in under_next_descriptor["multi_speaker_groups"][
                    "stage:1"
                ]
            ],
            [[3, 4, 5, 6]],
        )

        insert_beat_turns = turns[:1] + [{
            "type": "sfx",
            "asset_id": asset["id"],
            "revision": 1,
            "overlap_mode": "insert_beat",
            "pause_before_ms": 20,
            "pause_after_ms": 30,
            "essential": True,
        }] + turns[1:6]
        insert_adventure, insert_production = (
            self._two_speaker_source_and_turns(insert_beat_turns)
        )
        insert_plan = self.producer.create_plan(
            insert_adventure,
            insert_production,
        )
        insert_descriptor = self.producer._load_plan(insert_plan["plan_hash"])
        self.assertEqual(
            [
                group["turn_indices"]
                for group in insert_descriptor["multi_speaker_groups"]["stage:1"]
            ],
            [[2, 3, 4, 5]],
        )

    def test_looping_sfx_ambience_does_not_disable_two_speaker_grouping(self):
        asset = self._add_core_foley()
        turns = [
            {"speaker": "mara_vale", "text": "The lamps are lit."},
            {"speaker": "second_detective", "text": "Then the room is occupied."},
        ]
        adventure, production = self._two_speaker_source_and_turns(turns)
        production["sfx_cues"] = [{
            "event_id": "stage:1",
            "asset_id": asset["id"],
            "revision": 1,
            "start_seconds": 0,
            "duration_seconds": 0.5,
            "loop": True,
        }]

        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])

        self.assertEqual(
            descriptor["multi_speaker_groups"]["stage:1"][0]["turn_indices"],
            [0, 1],
        )

    def test_looping_sfx_ambience_is_mixed_and_reported_in_rendered_event(self):
        asset = self._add_core_foley("core_foley.sfx.rain_windowpane")
        event_script = {
            "schema_version": 1,
            "events": {
                "stage:1": [{
                    "speaker": "mara_vale",
                    "text": "The rain is still falling against the glass.",
                }],
            },
        }

        def render(adventure_id, with_ambience):
            adventure = copy.deepcopy(self.adventure)
            adventure["adventure_id"] = adventure_id
            production = {
                "audio_script": copy.deepcopy(event_script),
                "combine_two_speaker_scenes": False,
            }
            if with_ambience:
                production["sfx_cues"] = [{
                    "event_id": "stage:1",
                    "asset_id": asset["id"],
                    "revision": 1,
                    "start_seconds": 0,
                    "loop": True,
                    "gain_db": -20,
                }]
            plan = self.producer.create_plan(adventure, production)
            queued = self.producer.start_job(plan["plan_hash"], mode="mock")
            completed = self._wait(queued["job_id"])
            self.assertEqual(completed["status"], "completed")
            package = self.producer.get_package(queued["job_id"])
            with zipfile.ZipFile(io.BytesIO(package)) as archive:
                rendered_audio = archive.read("audio/stage-1.wav")
            review = json.loads(
                self.producer.get_production_review_report(queued["job_id"])
            )
            return rendered_audio, review

        without_ambience, _ = render(
            "assignment26-looping-sfx-without-bed",
            False,
        )
        with_ambience, review = render(
            "assignment26-looping-sfx-with-bed",
            True,
        )
        cue = next(
            item
            for item in review["mixed_cues"]["stage:1"]
            if item.get("asset_id") == asset["id"]
        )

        self.assertNotEqual(with_ambience, without_ambience)
        self.assertEqual(cue["kind"], "sound_effect")
        self.assertEqual(cue["asset_id"], asset["id"])
        self.assertEqual(cue["revision"], 1)
        self.assertTrue(cue["looped"])
        self.assertGreater(cue["duration_seconds"], 0)
        self.assertEqual(cue["gain_db"], -20)
        self.assertEqual(cue["status"], "mixed")

    def test_work_summary_detects_new_speech_cache_for_stage_and_replay(self):
        model = "gemini-3.8-flash-tts"
        single_turn = {
            "text": "The lamps are lit.",
            "voice_id": "Kore",
            "speaker_id": "first",
        }
        single_cache_key = self.producer._speech_cache_key(
            single_turn,
            model,
        )
        single_descriptor = {
            "adventure": {"metadata": {"theme_id": "cache-summary-test"}},
            "script": {
                "stage:1": [single_turn],
                "replay:1": [dict(single_turn)],
            },
            "tts_models": {
                f"stage:1\0{0}": model,
                f"replay:1\0{0}": model,
            },
            "speech_cache": {},
            "reusable": {},
            "reusable_revisions": {},
            "multi_speaker_groups": {},
            "music": [],
        }
        group_turns = [
            {
                "text": "The lamps are lit.",
                "voice_id": "Kore",
                "speaker_id": "first",
            },
            {
                "text": "Then the room is occupied.",
                "voice_id": "Puck",
                "speaker_id": "second",
            },
        ]
        group_cache_key = "a" * 64
        group = {
            "turn_indices": [0, 1],
            "cache_key_sha256": group_cache_key,
            "model": model,
            "speaker_voices": {"first": "Kore", "second": "Puck"},
        }
        group_descriptor = {
            "adventure": {"metadata": {"theme_id": "cache-summary-test"}},
            "script": {
                "stage:1": group_turns,
                "replay:1": copy.deepcopy(group_turns),
            },
            "tts_models": {},
            "speech_cache": {},
            "reusable": {},
            "reusable_revisions": {},
            "multi_speaker_groups": {
                "stage:1": [group],
                "replay:1": [dict(group)],
            },
            "music": [],
        }

        def read_cached_speech(key, **_kwargs):
            return {"master_sha256": "b" * 64} if key in {
                single_cache_key,
                group_cache_key,
            } else None

        with patch.object(
            self.producer,
            "_read_speech_cache",
            side_effect=read_cached_speech,
        ):
            single_summary = self.producer._job_work_summary(
                {
                    "plan_hash": "c" * 64,
                    "mode": "execute",
                    "completed_item_keys": [],
                },
                single_descriptor,
            )
            group_summary = self.producer._job_work_summary(
                {
                    "plan_hash": "d" * 64,
                    "mode": "execute",
                    "completed_item_keys": [],
                },
                group_descriptor,
            )

        self.assertEqual(single_summary["remaining_items"], 0)
        self.assertEqual(single_summary["cached_items"], 2)
        self.assertEqual(group_summary["remaining_items"], 0)
        self.assertEqual(group_summary["cached_items"], 4)

        group_without_direct_key = {
            **group,
            "speech_cache": {"key_sha256": group_cache_key},
        }
        group_without_direct_key.pop("cache_key_sha256")
        fallback_descriptor = {
            **group_descriptor,
            "script": {"stage:1": group_turns},
            "multi_speaker_groups": {"stage:1": [group_without_direct_key]},
        }
        with patch.object(
            self.producer,
            "_read_speech_cache",
            side_effect=lambda key, **_kwargs: (
                {"master": _test_wav()} if key == group_cache_key else None
            ),
        ) as read_speech_cache:
            verification = self.producer._scratch_continue_verification(
                {
                    "job_id": "e" * 32,
                    "plan_hash": "f" * 64,
                    "mode": "execute",
                    "status": "billing_uncertain",
                    "requests_counted": 0,
                    "hard_request_limit": 1,
                    "items": {},
                },
                fallback_descriptor,
            )
        self.assertEqual(verification["verified_clips"], 2)
        self.assertEqual(verification["remaining_requests"], 0)
        self.assertTrue(any(
            call.args[0] == group_cache_key
            for call in read_speech_cache.call_args_list
        ))

    def test_identical_replay_batches_are_planned_and_synthesized_once(self):
        turns = [
            {"speaker": "mara_vale", "text": "The north gate is open."},
            {"speaker": "second_detective", "text": "Then the road is clear."},
            {"speaker": "mara_vale", "text": "Only until the bells ring."},
            {"speaker": "second_detective", "text": "We should move now."},
        ]
        adventure, production = self._two_speaker_source_and_turns(turns)
        production["audio_script"]["events"]["replay:1"] = copy.deepcopy(
            turns
        )

        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        stage_group = descriptor["multi_speaker_groups"]["stage:1"][0]
        replay_group = descriptor["multi_speaker_groups"]["replay:1"][0]
        model = stage_group["model"]
        speech_billable = sum(
            counts["billable"]
            for counts in plan["speech_model_breakdown"].values()
        )
        music_billable = sum(
            counts["billable"]
            for model, counts in plan["model_counts"].items()
            if model in LYRIA_MODELS
        )

        self.assertEqual(stage_group["cache_key_sha256"], replay_group["cache_key_sha256"])
        self.assertFalse(stage_group["in_plan_cache_hit"])
        self.assertTrue(replay_group["in_plan_cache_hit"])
        self.assertEqual(plan["planned_multi_speaker_calls"], 1)
        self.assertEqual(
            plan["model_counts"][model]["billable"],
            plan["speech_model_breakdown"][model]["billable"],
        )
        self.assertEqual(
            plan["request_count"],
            sum(
                counts["billable"]
                for counts in plan["model_counts"].values()
            ),
        )
        self.assertEqual(
            plan["request_count"],
            speech_billable + music_billable,
        )

        with patch.object(
            self.producer.provider,
            "synthesize_multi_speaker_speech",
            wraps=self.producer.provider.synthesize_multi_speaker_speech,
        ) as synthesize_multi:
            queued = self.producer.start_job(plan["plan_hash"], mode="mock")
            completed = self._wait(queued["job_id"])

        self.assertEqual(completed["status"], "completed")
        synthesize_multi.assert_called_once()
        review = json.loads(
            self.producer.get_production_review_report(queued["job_id"])
        )
        speakers = review["rendered_speaker_diagnostics"]["stage:1"]
        self.assertEqual(
            {
                (
                    speaker["speaker_id"],
                    speaker["voice_id"],
                    speaker["voice_effect"],
                    speaker["tts_model"],
                )
                for speaker in speakers
            },
            {
                (
                    "mara_vale",
                    "Achernar",
                    "none",
                    "gemini-3.8-flash-lite-tts",
                ),
                (
                    "second_detective",
                    "Puck",
                    "none",
                    "gemini-3.8-flash-lite-tts",
                ),
            },
        )

    def test_identical_single_speaker_stage_and_replay_turns_deduplicate(self):
        repeated_text = "The lantern is still burning beside the old bridge."
        production = {
            "combine_two_speaker_scenes": False,
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "stage:1": [{
                        "speaker": "mara_vale",
                        "text": repeated_text,
                    }],
                    "replay:1": [{
                        "speaker": "mara_vale",
                        "text": repeated_text,
                    }],
                },
            },
        }
        distinct_production = copy.deepcopy(production)
        distinct_production["audio_script"]["events"]["replay:1"][0][
            "text"
        ] = "The lantern has gone dark beside the old bridge."
        plan = self.producer.create_plan(self.adventure, production)
        distinct_plan = self.producer.create_plan(
            self.adventure,
            distinct_production,
        )
        descriptor = self.producer._load_plan(plan["plan_hash"])
        stage_turn = descriptor["script"]["stage:1"][0]
        replay_turn = descriptor["script"]["replay:1"][0]
        replay_cache = descriptor["speech_cache"][f"replay:1\0{0}"]
        cache_key = self.producer._speech_cache_key(
            stage_turn,
            descriptor["tts_models"][f"stage:1\0{0}"],
        )

        self.assertEqual(cache_key, replay_cache["key_sha256"])
        self.assertTrue(replay_cache["in_plan_cache_hit"])
        self.assertEqual(replay_turn["text"], repeated_text)
        self.assertEqual(plan["request_count"] + 1, distinct_plan["request_count"])

        provider = GeminiAudioProvider()
        self.producer.provider = provider
        calls = []

        def synthesize(text, *_args, **_kwargs):
            calls.append(text)
            return _test_speech_pcm()

        render_products = {}
        real_render_all = self.producer._render_all

        def capture_render_products(*args, **kwargs):
            products = real_render_all(*args, **kwargs)
            render_products.update(products)
            return products

        with (
            patch.object(
                self.producer,
                "_render_all",
                side_effect=capture_render_products,
            ),
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", return_value=_test_wav()),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            completed = self._wait(queued["job_id"])

        self.assertEqual(completed["status"], "completed")
        self.assertEqual(calls.count(repeated_text), 1)
        self.assertEqual(len(calls), plan["request_count"])
        self.assertEqual(
            render_products["turn_assets"]["replay:1:0"],
            {
                "reuse": True,
                "speech_cache_key_sha256": cache_key,
            },
        )

    def test_identical_radio_stage_and_replay_turns_apply_effect_once(self):
        repeated_text = "The lantern is still burning beside the old bridge."
        turn = {
            "speaker": "mara_vale",
            "text": repeated_text,
            "voice_effect": "radio",
        }
        production = {
            "combine_two_speaker_scenes": False,
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "stage:1": [turn],
                    "replay:1": [turn],
                },
            },
        }
        plan = self.producer.create_plan(self.adventure, production)
        queued = self.producer.start_job(plan["plan_hash"], mode="mock")
        completed = self._wait(queued["job_id"])

        self.assertEqual(completed["status"], "completed")
        package = self.producer.get_package(queued["job_id"])
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            self.assertEqual(
                archive.read("audio/stage-1.wav"),
                archive.read("audio/replay-1.wav"),
            )

    def test_two_speaker_batch_is_skipped_when_only_one_single_turn_is_uncached(self):
        turns = [
            {"speaker": "mara_vale", "text": "The north gate is open."},
            {"speaker": "second_detective", "text": "Then the road is clear."},
            {"speaker": "mara_vale", "text": "Only until the bells ring."},
            {"speaker": "second_detective", "text": "We should move now."},
        ]
        adventure, production = self._two_speaker_source_and_turns(turns)
        initial = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(initial["plan_hash"])
        single_audio = _pcm_to_wav(_test_speech_pcm())
        for index, turn in enumerate(descriptor["script"]["stage:1"][:3]):
            cache_key = self.producer._speech_cache_key(
                turn,
                descriptor["tts_models"][f"stage:1\0{index}"],
            )
            self.producer._write_speech_cache(
                cache_key,
                single_audio,
                {"mode": "execute"},
            )

        cached_plan = self.producer.create_plan(adventure, production)
        cached_descriptor = self.producer._load_plan(cached_plan["plan_hash"])

        self.assertNotIn(
            "stage:1",
            cached_descriptor["multi_speaker_groups"],
        )
        self.assertEqual(cached_plan["planned_multi_speaker_calls"], 0)
        self.assertEqual(
            cached_plan["speech_model_breakdown"][
                "gemini-3.8-flash-lite-tts"
            ]["cached"],
            7,
        )

    def test_two_speaker_grouping_splits_on_effect_model_sfx_anchors_and_caps(self):
        turns = [
            {"speaker": "mara_vale", "text": "First line."},
            {"speaker": "second_detective", "text": "Second line."},
            {
                "speaker": "mara_vale",
                "text": "Third line.",
                "voice_effect": "radio",
            },
            {
                "speaker": "second_detective",
                "text": "Fourth line.",
                "voice_effect": "radio",
            },
            {
                "speaker": "mara_vale",
                "text": "Fifth line.",
                "tts_model": "gemini-3.8-flash-tts",
            },
            {
                "speaker": "second_detective",
                "text": "Sixth line.",
                "tts_model": "gemini-3.8-flash-tts",
            },
        ]
        adventure, production = self._two_speaker_source_and_turns(turns)
        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        self.assertEqual(
            [
                group["turn_indices"]
                for group in descriptor["multi_speaker_groups"]["stage:1"]
            ],
            [[0, 1], [2, 3], [4, 5]],
        )

        long_text_adventure, long_text_production = (
            self._two_speaker_source_and_turns([
                {
                    "speaker": speaker,
                    "text": f"Line {index}. " + ("x" * 600),
                }
                for index, speaker in enumerate(
                    (
                        "mara_vale",
                        "second_detective",
                        "mara_vale",
                        "second_detective",
                    )
                )
            ])
        )
        long_text_plan = self.producer.create_plan(
            long_text_adventure,
            long_text_production,
        )
        long_text_descriptor = self.producer._load_plan(
            long_text_plan["plan_hash"]
        )
        self.assertEqual(
            long_text_descriptor["multi_speaker_groups"]["stage:1"][0][
                "turn_indices"
            ],
            [0, 1],
        )

        long_directions_adventure, long_directions_production = (
            self._two_speaker_source_and_turns([
                {
                    "speaker": speaker,
                    "text": f"Line {index}.",
                    "direction": "x" * 900,
                }
                for index, speaker in enumerate(
                    (
                        "mara_vale",
                        "second_detective",
                        "mara_vale",
                        "second_detective",
                    )
                )
            ])
        )
        long_directions_adventure["characters"][1][
            "performance_direction"
        ] = "y" * 1800
        long_directions_adventure["characters"][-1][
            "performance_direction"
        ] = "z" * 1800
        long_directions_plan = self.producer.create_plan(
            long_directions_adventure,
            long_directions_production,
        )
        long_directions_descriptor = self.producer._load_plan(
            long_directions_plan["plan_hash"]
        )
        self.assertEqual(
            [
                group["turn_indices"]
                for group in long_directions_descriptor[
                    "multi_speaker_groups"
                ]["stage:1"]
            ],
            [[0, 1], [2, 3]],
        )

        asset = self._add_core_foley()
        anchored_plan = self.producer.create_plan(
            adventure,
            {
                **production,
                "sfx_anchors": {
                    "between_segments": {
                        "event_id": "stage:1",
                        "asset_id": asset["id"],
                        "revision": 1,
                    },
                },
            },
        )
        anchored_descriptor = self.producer._load_plan(
            anchored_plan["plan_hash"]
        )
        self.assertNotIn(
            "stage:1",
            anchored_descriptor["multi_speaker_groups"],
        )

    def test_two_speaker_cache_reuse_and_single_line_cache_prevent_rebilling(self):
        source_turns = [
            {"speaker": "mara_vale", "text": "The north gate is open."},
            {"speaker": "second_detective", "text": "Then the road is clear."},
            {"speaker": "mara_vale", "text": "Only until the bells ring."},
            {"speaker": "second_detective", "text": "We should move now."},
        ]
        adventure, production = self._two_speaker_source_and_turns(
            source_turns
        )
        production["audio_script"]["events"]["replay:1"] = source_turns
        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        stage_group = descriptor["multi_speaker_groups"]["stage:1"][0]
        self.assertEqual(
            stage_group["turn_indices"],
            [0, 1, 2, 3],
        )
        cache_audio = _pcm_to_wav(_test_speech_pcm())
        self.producer._write_speech_cache(
            stage_group["cache_key_sha256"],
            cache_audio,
            {"mode": "execute"},
        )
        replay_plan = self.producer.create_plan(adventure, production)
        replay_descriptor = self.producer._load_plan(
            replay_plan["plan_hash"]
        )
        for event_id in ("stage:1", "replay:1"):
            group = replay_descriptor["multi_speaker_groups"][event_id][0]
            self.assertIsNotNone(group["speech_cache"])

        ungrouped = self.producer.create_plan(
            adventure,
            {**production, "combine_two_speaker_scenes": False},
        )
        ungrouped_descriptor = self.producer._load_plan(ungrouped["plan_hash"])
        single_speech = _pcm_to_wav(_test_speech_pcm())
        for event_id in ("stage:1", "replay:1"):
            for index, turn in enumerate(ungrouped_descriptor["script"][event_id]):
                key = self.producer._speech_cache_key(
                    turn,
                    ungrouped_descriptor["tts_models"][f"{event_id}\0{index}"],
                )
                self.producer._write_speech_cache(
                    key,
                    single_speech,
                    {"mode": "execute"},
                )
        cached_singles = self.producer.create_plan(adventure, production)
        cached_descriptor = self.producer._load_plan(cached_singles["plan_hash"])
        self.assertIn(
            "stage:1",
            cached_descriptor["multi_speaker_groups"],
        )
        self.assertIn(
            "replay:1",
            cached_descriptor["multi_speaker_groups"],
        )
        self.assertEqual(cached_singles["planned_multi_speaker_calls"], 0)
        self.assertTrue(all(
            f"{event_id}\0{index}" in cached_descriptor["speech_cache"]
            for event_id in ("stage:1", "replay:1")
            for index in range(4)
        ))

    def test_mock_two_speaker_production_reports_cast_and_batch_savings(self):
        turns = [
            {"speaker": "mara_vale", "text": "The north gate is open."},
            {"speaker": "second_detective", "text": "Then the road is clear."},
            {"speaker": "mara_vale", "text": "Only until the bells ring."},
            {"speaker": "second_detective", "text": "We should move now."},
        ]
        adventure, production = self._two_speaker_source_and_turns(turns)
        plan = self.producer.create_plan(adventure, production)
        queued = self.producer.start_job(plan["plan_hash"], mode="mock")
        completed = self._wait(queued["job_id"])

        self.assertEqual(
            completed["status"],
            "completed",
            self.producer.get_report(queued["job_id"]).decode(
                "utf-8",
                "replace",
            ),
        )
        self.assertEqual(
            completed["speech_call_summary"]["two_speaker_calls"],
            plan["planned_multi_speaker_calls"],
        )
        self.assertGreater(
            completed["speech_call_summary"]["requests_saved_by_batching"],
            0,
        )
        report = json.loads(
            self.producer.get_production_review_report(queued["job_id"])
        )
        diagnostic = next(
            item
            for item in report["multi_speaker_diagnostics"]
            if item["event_id"] == "stage:1"
        )
        self.assertEqual(diagnostic["turn_count"], 4)
        self.assertEqual(diagnostic["duration_status"], "valid")
        self.assertEqual(
            {
                (
                    speaker["voice_id"],
                    speaker["tts_model"],
                    speaker["voice_effect"],
                )
                for speaker in diagnostic["speakers"]
            },
            {
                ("Achernar", "gemini-3.8-flash-lite-tts", "none"),
                ("Puck", "gemini-3.8-flash-lite-tts", "none"),
            },
        )
        self.assertNotIn(
            "The north gate is open",
            json.dumps(report),
        )

    def test_rate_limited_tts_call_does_not_increment_speech_summary(self):
        job = {
            "job_id": "a" * 32,
            "mode": "mock",
            "plan_hash": "b" * 64,
            "status": "running",
            "warning_codes": [],
        }
        with patch.object(
            self.producer.provider,
            "synthesize_speech",
            side_effect=batch_producer.ProviderAudioError(
                "rate_limited",
                "HTTP 429 quota limit.",
                status_code=429,
            ),
        ):
            result = self.producer._get_or_create_audio(
                job,
                {},
                "speech:stage:1:0",
                "gemini-3.8-flash-tts",
                "A local test line.",
                "Achernar",
                job_provider=self.producer.provider,
            )

        self.assertIsNone(result)
        self.assertNotIn("speech_call_summary", job)
        self.assertEqual(job["rate_limit_rejections"], 1)

    def test_mock_two_speaker_import_auto_cleans_only_build_files(self):
        root = self.root / "auto-clean-integration"
        library = audio_library.AudioLibrary(
            root / "audio-library",
            low_space_min_bytes=0,
            seed=False,
        )
        store = prepared_adventures.PreparedAdventureStore(
            root / "prepared",
            shared_asset_resolver=library.is_revision_available,
        )
        producer = BatchProducer(
            library,
            root,
            store=store,
            provider=MockAudioProvider(),
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
            ffmpeg_path=OFFLINE_FFMPEG,
        )
        turns = [
            {"speaker": "mara_vale", "text": "The north gate is open."},
            {"speaker": "second_detective", "text": "Then the road is clear."},
            {"speaker": "mara_vale", "text": "Only until the bells ring."},
            {"speaker": "second_detective", "text": "We should move now."},
        ]
        adventure, production = self._two_speaker_source_and_turns(turns)
        plan = producer.create_plan(adventure, production)
        queued = producer.start_job(plan["plan_hash"], mode="mock")
        deadline = time.monotonic() + 60
        completed = None
        while time.monotonic() < deadline:
            completed = producer.get_job(queued["job_id"])
            if completed and completed["status"] in {
                "completed",
                "needs_review",
                "failed",
                "billing_uncertain",
                "cancelled",
                "paused",
            }:
                if producer._worker is None or not producer._worker.is_alive():
                    break
            time.sleep(0.05)
        self.assertEqual(
            completed["status"],
            "completed",
            producer.get_report(queued["job_id"]).decode("utf-8", "replace"),
        )
        descriptor = producer._load_plan(plan["plan_hash"])
        group = descriptor["multi_speaker_groups"]["stage:1"][0]
        self.assertGreater(completed["speech_call_summary"]["two_speaker_calls"], 0)
        producer._write_speech_cache(
            group["cache_key_sha256"],
            _pcm_to_wav(_test_speech_pcm()),
            {"mode": "execute"},
        )

        archive_path = library.root / "recordings" / "preserved-archive.wav"
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        archive_path.write_bytes(b"Sound Archive recording.")
        imported = producer.import_saved_package(queued["job_id"])
        self.assertEqual(imported["import_status"], "ready")
        self.assertIsNotNone(store.select(adventure_id=adventure["adventure_id"]))
        revision_root, _manifest, _installed = store._read_installed_adventure(
            adventure["adventure_id"],
            1,
            store._read_registry()["adventures"][
                adventure["adventure_id"]
            ]["revisions"]["1"],
        )
        playable_wavs = {
            path.relative_to(store.root).as_posix(): path.read_bytes()
            for path in store.root.rglob("*.wav")
        }
        self.assertTrue(playable_wavs)
        history_path = store.history_ledger_path
        history_before_cleanup = history_path.read_bytes()
        archive_before_cleanup = archive_path.read_bytes()
        review_path = producer.reports_root / f"review-{queued['job_id']}.json"
        manager = storage_management.StorageManager(
            root,
            store,
            producer,
            library,
        )
        records = manager._snapshot_jobs()
        job_record = next(
            record
            for record in records
            if record["kind"] == "story"
            and record["job_id"] == queued["job_id"]
        )
        files = manager._walk_files()
        files_by_relative = {
            relative.as_posix(): path.resolve()
            for path, relative, _size in files
        }
        own_cache_paths = manager._story_cache_files(
            job_record,
            files_by_relative,
        )
        existing_cache_paths = {
            path for path in own_cache_paths if path.is_file()
        }
        self.assertTrue(any(
            path.parent.name == "speech_cache"
            and path.name.startswith(group["cache_key_sha256"])
            for path in existing_cache_paths
        ))
        self.assertTrue(any(
            path.parent.name == "cache"
            for path in existing_cache_paths
        ))

        class EngineStub:
            BASE_DIR = str(root)

        server = create_server(
            ("127.0.0.1", 0),
            library,
            EngineStub(),
            {
                "audio_library_management_enabled": True,
                "audio_production_enabled": True,
                "batch_audio_execution_enabled": True,
            },
            trusted_proxy_ip="127.0.0.1",
            batch_producer=producer,
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        ingress = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}{ingress}"
            f"api/batch-production/jobs/{queued['job_id']}/import",
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "X-Ingress-Path": ingress,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                result = json.loads(response.read())
                self.assertEqual(response.status, 200)
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

        auto_cleanup = result["job"]["auto_cleanup"]
        self.assertTrue(auto_cleanup["zip_deleted"], repr(auto_cleanup))
        self.assertTrue(auto_cleanup["caches_cleaned"])
        self.assertFalse(
            (producer.packages_root / f"{queued['job_id']}.zip").exists()
        )
        self.assertTrue(review_path.is_file())
        self.assertTrue(existing_cache_paths)
        self.assertTrue(all(not path.exists() for path in existing_cache_paths))
        self.assertEqual(
            {
                path.relative_to(store.root).as_posix(): path.read_bytes()
                for path in store.root.rglob("*.wav")
            },
            playable_wavs,
        )
        self.assertEqual(archive_path.read_bytes(), archive_before_cleanup)
        self.assertEqual(history_path.read_bytes(), history_before_cleanup)

    def test_execute_tts_calls_are_paced_but_mock_and_lyria_are_not(self):
        self.assertEqual(self.producer.tts_request_interval_seconds, 6.5)
        self.producer.configure_options({
            "tts_request_interval_seconds": 2.25,
        })
        plan = self.producer.create_plan(self.adventure)
        provider = GeminiAudioProvider()
        speech_calls = 0
        music_calls = 0

        def synthesize(*_args, **_kwargs):
            nonlocal speech_calls
            speech_calls += 1
            return _test_speech_pcm()

        def generate_music(*_args, **_kwargs):
            nonlocal music_calls
            music_calls += 1
            return _test_wav()

        job = {
            "job_id": "b" * 32,
            "plan_hash": plan["plan_hash"],
            "mode": "execute",
            "approved_plan_hash": plan["plan_hash"],
            "hard_request_limit": 3,
            "requests_started": 0,
            "requests_counted": 0,
            "items": {},
            "failures": [],
        }
        client = AudioProviderClient(
            provider,
            max_requests=3,
            on_request_start=lambda count: self.producer._checkpoint_provider_start(
                job,
                count,
            ),
        )
        slept = []
        clock = [1000.0]

        def fake_sleep(interval):
            slept.append(interval)
            clock[0] += interval

        with (
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", side_effect=generate_music),
            patch.object(self.producer, "_cache_generated_speech"),
            patch(
                "mystery_phone.batch_producer.time.sleep",
                side_effect=fake_sleep,
            ),
            patch(
                "mystery_phone.batch_producer.time.time",
                side_effect=lambda: clock[0],
            ),
        ):
            for index in range(2):
                self.producer._get_or_create_audio(
                    job,
                    {},
                    f"speech:{index}",
                    next(iter(TTS_MODELS)),
                    f"Line {index}",
                    "Kore",
                    job_provider=client,
                )
            self.producer._get_or_create_audio(
                job,
                {},
                "music:0",
                next(iter(LYRIA_MODELS)),
                "A restrained cue.",
                None,
                duration=3,
                job_provider=client,
            )
        self.assertAlmostEqual(sum(slept), 2.25, places=2)
        self.assertEqual(speech_calls, 2)
        self.assertEqual(music_calls, 1)

        class OfflineExecuteProvider:
            @staticmethod
            def synthesize_speech(*args, **kwargs):
                return b"offline test audio"

        fake_job = {
            **job,
            "job_id": "e" * 32,
            "requests_started": 0,
            "requests_counted": 0,
            "items": {},
            "last_tts_request_at": time.time(),
        }
        fake_client = AudioProviderClient(
            OfflineExecuteProvider(),
            max_requests=1,
            on_request_start=lambda count: self.producer._checkpoint_provider_start(
                fake_job,
                count,
            ),
        )
        with (
            patch("mystery_phone.batch_producer.time.sleep") as sleep,
            self.assertRaises(BatchProductionError) as raised,
        ):
            self.producer._get_or_create_audio(
                fake_job,
                {},
                "speech:fake-execute",
                next(iter(TTS_MODELS)),
                "Offline execute adapter.",
                "Kore",
                job_provider=fake_client,
            )
        self.assertEqual(raised.exception.code, "execute_provider_invalid")
        sleep.assert_not_called()

        mock_job = {
            **job,
            "job_id": "c" * 32,
            "mode": "mock",
            "items": {},
            "requests_started": 0,
            "requests_counted": 0,
        }
        with patch("mystery_phone.batch_producer.time.sleep") as sleep:
            self.producer._get_or_create_audio(
                mock_job,
                {},
                "speech:mock",
                next(iter(TTS_MODELS)),
                "Offline rehearsal.",
                "Kore",
                job_provider=MockAudioProvider(),
            )
        sleep.assert_not_called()

    def test_tts_pacing_stops_promptly_when_job_is_paused(self):
        plan = self.producer.create_plan(self.adventure)
        job = {
            "job_id": "d" * 32,
            "plan_hash": plan["plan_hash"],
            "status": "running",
            "mode": "execute",
            "last_tts_request_at": time.time(),
            "failures": [],
        }
        self.producer._pause_requested.set()
        with patch("mystery_phone.batch_producer.time.sleep") as sleep:
            self.assertFalse(self.producer._wait_for_tts_slot(job))
        sleep.assert_not_called()
        self.assertEqual(job["status"], "paused")
        self.assertTrue(self.producer.get_report(job["job_id"]))

    def test_operator_and_character_models_route_separately_and_scope_cache_keys(self):
        flash = "gemini-3.8-flash-tts"
        lite = "gemini-3.8-flash-lite-tts"
        self.assertEqual(TTS_MODELS, {flash, lite})
        plan = self.producer.create_plan(
            self.adventure,
            {
                "character_tts_model": lite,
                "operator_tts_model": flash,
            },
        )
        descriptor = self.producer._load_plan(plan["plan_hash"])
        roles = set()
        turn_keys = {}
        for event_id, turns in descriptor["script"].items():
            for turn_index, turn in enumerate(turns):
                turn_key = f"{event_id}\0{turn_index}"
                roles.add(turn["role"])
                turn_keys[turn["role"]] = (turn, turn_key)
                expected_model = (
                    flash if turn["role"] == "operator" else lite
                )
                self.assertEqual(
                    descriptor["tts_models"][turn_key],
                    expected_model,
                )
        self.assertIn("operator", roles)
        self.assertTrue(roles - {"operator"})

        operator_turn, _operator_key = turn_keys["operator"]
        flash_cache_key = self.producer._speech_cache_key(operator_turn, flash)
        lite_cache_key = self.producer._speech_cache_key(operator_turn, lite)
        self.assertNotEqual(flash_cache_key, lite_cache_key)

        with self.assertRaises(BatchProductionError) as raised:
            self.producer.create_plan(
                self.adventure,
                {"operator_tts_model": "gemini-2.5-flash-tts"},
            )
        self.assertEqual(raised.exception.code, "tts_model_invalid")
        with self.assertRaises(ValueError):
            self.producer.configure_options({
                "character_tts_model": "gemini-2.5-flash-tts",
            })

    def test_tts_model_precedence_and_invalid_turn_models_fail_closed(self):
        flash = "gemini-3.8-flash-tts"
        lite = "gemini-3.8-flash-lite-tts"
        adventure = json.loads(json.dumps(self.adventure))
        mara = next(
            character
            for character in adventure["characters"]
            if character["id"] == "mara_vale"
        )
        mara["tts_model"] = lite
        adventure["case"]["character_voice_directions"] = [{
            "speaker": "Mara Vale",
            "direction": "Warm and steady.",
            "tts_model": flash,
        }]
        adventure["characters"].append({
            "id": "santa_claus",
            "name": "Santa Claus",
            "role": "character",
            "performance_direction": "Warm and reassuring.",
            "voice_id": "Achird",
            "tts_model": lite,
        })
        production = {
            "tts_model": flash,
            "combine_two_speaker_scenes": False,
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "stage:1": [
                        {
                            "speaker": "mara_vale",
                            "text": "This turn overrides the character direction.",
                            "tts_model": lite,
                        },
                        {
                            "speaker": "santa_claus",
                            "text": "The character model overrides the production default.",
                        },
                        {
                            "speaker": "mara_vale",
                            "text": "The character direction overrides the character default.",
                        },
                    ],
                },
            },
        }
        plan = self.producer.create_plan(adventure, production)
        descriptor = self.producer._load_plan(plan["plan_hash"])
        self.assertEqual(
            [
                descriptor["tts_models"][f"stage:1\0{index}"]
                for index in range(3)
            ],
            [lite, lite, flash],
        )
        self.assertTrue(any(
            turn["role"] == "operator" and model == flash
            for event_id, turns in descriptor["script"].items()
            for index, turn in enumerate(turns)
            if (
                model := descriptor["tts_models"].get(
                    f"{event_id}\0{index}"
                )
            )
        ))

        invalid_sources = []
        invalid_production = json.loads(json.dumps(production))
        invalid_production["tts_model"] = "gemini-3.8-flahs-tts"
        invalid_sources.append((adventure, invalid_production))
        invalid_turn = json.loads(json.dumps(production))
        invalid_turn["audio_script"]["events"]["stage:1"][0][
            "tts_model"
        ] = None
        invalid_sources.append((adventure, invalid_turn))
        invalid_character = json.loads(json.dumps(adventure))
        invalid_character["characters"][-1]["tts_model"] = "unknown-model"
        invalid_sources.append((invalid_character, production))
        invalid_direction = json.loads(json.dumps(adventure))
        invalid_direction["case"]["character_voice_directions"][0][
            "tts_model"
        ] = "unknown-model"
        invalid_sources.append((invalid_direction, production))
        for source, options in invalid_sources:
            with self.subTest(options=options):
                with self.assertRaises(BatchProductionError) as raised:
                    self.producer.create_plan(source, options)
                self.assertEqual(raised.exception.code, "tts_model_invalid")

    def test_check_story_warns_for_model_quotas_and_locked_lite_cast(self):
        flash = "gemini-3.8-flash-tts"
        lite = "gemini-3.8-flash-lite-tts"
        adventure = json.loads(json.dumps(self.adventure))
        locked_ids = (
            "santa_claus",
            "mrs_claus",
            "head_elf",
            "private_cat_a",
            "cat_a",
        )
        voices = ("Achird", "Algenib", "Enceladus", "Fenrir", "Gacrux")
        for character_id, voice_id in zip(locked_ids, voices):
            adventure["characters"].append({
                "id": character_id,
                "name": character_id.replace("_", " ").title(),
                "role": "character",
                "performance_direction": "Clear and attentive.",
                "voice_id": voice_id,
            })
        repeated = lambda model: [
            {
                "speaker": "mara_vale",
                "text": f"Line number {index}.",
                "tts_model": model,
            }
            for index in range(101)
        ]
        production = {
            "operator_tts_model": lite,
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "stage:1": repeated(flash),
                    "correct:1": repeated(lite),
                    "wrong:1": [
                        {
                            "speaker": character_id,
                            "text": f"{character_id} speaks.",
                            "tts_model": lite,
                        }
                        for character_id in locked_ids
                    ],
                },
            },
        }
        plan = self.producer.create_plan(adventure, production)
        self.assertGreater(
            plan["speech_model_breakdown"][flash]["billable"],
            100,
        )
        self.assertGreater(
            plan["speech_model_breakdown"][lite]["billable"],
            100,
        )
        self.assertTrue(any("3.8 Flash exceeds 100/day" in warning
                            for warning in plan["production_preflight_warnings"]))
        self.assertTrue(any("3.8 Flash-Lite exceeds 100/day" in warning
                            for warning in plan["production_preflight_warnings"]))
        self.assertTrue(any(
            "Flash-Lite is assigned to the Operator or a locked recurring character"
            in warning
            for warning in plan["production_preflight_warnings"]
        ))

    def test_operator_audition_checkpoint_cancellation_is_clean_and_reported(self):
        audition_id = "f" * 32
        items = [{
            "index": index,
            "phrase_id": "opening_greeting",
            "label": "Opening greeting",
            "model": "gemini-3.8-flash-lite-tts",
            "status": "queued",
        } for index in range(3)]
        self.producer.configure_options({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": True,
            "gemini_api_key": "offline-test-only",
            "tts_request_interval_seconds": 0,
        })
        self.producer._save_operator_audition({
            "schema_version": 1,
            "audition_id": audition_id,
            "mode": "lite_only",
            "status": "queued",
            "stage": "queued",
            "request_limit": 3,
            "requests_started": 0,
            "requests_counted": 0,
            "completed_items": 0,
            "items": items,
            "in_flight": None,
            "cancel_requested": True,
            "failure": None,
            "next_action": "The audition was cancelled before it began.",
        })
        provider = GeminiAudioProvider()
        self.producer.execute_provider_factory = lambda: provider
        with (
            patch.object(provider, "synthesize_speech") as synthesize,
            patch.object(
                self.producer,
                "_audition_cancellation_requested",
                return_value=False,
            ),
            patch(
                "mystery_phone.batch_producer._WORKER_GUARD",
                _WORKER_GUARD,
            ),
        ):
            _WORKER_GUARD.acquire()
            self.producer._run_operator_audition(audition_id)
        synthesize.assert_not_called()

        saved = self.producer._load_operator_audition(audition_id)
        self.assertEqual(saved["status"], "cancelled")
        self.assertEqual(saved["requests_started"], 0)
        self.assertEqual(saved["requests_counted"], 0)
        self.assertIsNone(saved["failure"])
        report = self.producer.get_operator_audition_report(audition_id)
        self.assertIn(b"Outcome: CANCELLED", report)

    def test_operator_audition_requires_gates_and_serves_validated_ingress_audio(self):
        options = {
            "audio_library_management_enabled": True,
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": False,
            "gemini_api_key": "offline-test-only",
            "tts_request_interval_seconds": 0,
        }
        management_server = AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            AudioLibraryManagementHandler,
            self.library,
            object(),
            options,
            trusted_proxy_ip="127.0.0.1",
            batch_producer=self.producer,
        )
        provider_calls = []
        provider = GeminiAudioProvider()

        def synthesize(text, voice, direction="", model=None):
            provider_calls.append((text, voice, model))
            return _test_speech_pcm()

        synthesize_patch = patch.object(
            provider,
            "synthesize_speech",
            side_effect=synthesize,
        )
        synthesize_patch.start()
        self.addCleanup(synthesize_patch.stop)
        self.producer.execute_provider_factory = lambda: provider
        server_thread = threading.Thread(
            target=management_server.serve_forever,
            daemon=True,
        )
        server_thread.start()
        self.addCleanup(management_server.server_close)
        self.addCleanup(server_thread.join, 3)
        self.addCleanup(management_server.shutdown)
        ingress_path = "/api/hassio_ingress/" + ("c" * 24)
        base_url = (
            f"http://127.0.0.1:{management_server.server_port}"
            f"{ingress_path}"
        )

        def request(method, path, payload=None, *, authenticated=True):
            headers = {}
            if authenticated:
                headers["X-Ingress-Path"] = ingress_path
            data = None
            if payload is not None:
                headers.update({
                    "Content-Type": "application/json",
                    "X-BooMyers-Request": "same-origin",
                })
                data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                base_url + path,
                data=data,
                headers=headers,
                method=method,
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as response:
                    return response.status, response.read(), response.headers
            except urllib.error.HTTPError as error:
                return error.code, error.read(), error.headers

        route = "/api/batch-production/operator-auditions"
        status, body, _headers = request(
            "POST",
            route,
            {"mode": "lite_only", "confirm_paid_spend": True},
            authenticated=False,
        )
        self.assertEqual(status, 403)

        status, body, _headers = request(
            "POST",
            route,
            {"mode": "lite_only", "confirm_paid_spend": True},
        )
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(body)["code"], "provider_execution_disabled")
        self.assertEqual(provider_calls, [])

        options["batch_audio_execution_enabled"] = True
        self.producer.configure_options(options)
        status, body, _headers = request(
            "POST",
            route,
            {"mode": [], "confirm_paid_spend": True},
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["code"], "audition_mode_invalid")
        self.assertEqual(provider_calls, [])

        status, body, _headers = request(
            "POST",
            route,
            {"mode": "lite_only", "confirm_paid_spend": False},
        )
        self.assertEqual(status, 409)
        self.assertEqual(
            json.loads(body)["code"],
            "audition_confirmation_required",
        )
        self.assertEqual(provider_calls, [])

        def run_audition(mode, expected_requests):
            status, body, _headers = request(
                "POST",
                route,
                {"mode": mode, "confirm_paid_spend": True},
            )
            self.assertEqual(status, 202, body)
            audition = json.loads(body)
            status_path = f"{route}/{audition['audition_id']}"
            for _attempt in range(1000):
                status, body, _headers = request("GET", status_path)
                self.assertEqual(status, 200)
                audition = json.loads(body)
                if audition["status"] not in {"queued", "running"}:
                    break
                time.sleep(0.01)
            self.assertEqual(audition["status"], "completed", audition)
            self.assertEqual(audition["requests_counted"], expected_requests)
            self.assertEqual(audition["request_limit"], expected_requests)
            self.assertEqual(audition["completed_items"], expected_requests)
            for _attempt in range(1000):
                if not _WORKER_GUARD.locked():
                    break
                time.sleep(0.01)
            self.assertFalse(_WORKER_GUARD.locked())
            return audition

        lite = run_audition("lite_only", 3)
        self.assertTrue(all(
            model == "gemini-3.8-flash-lite-tts"
            for _text, _voice, model in provider_calls[:3]
        ))
        comparison = run_audition("side_by_side", 6)
        self.assertEqual(
            [model for _text, _voice, model in provider_calls[3:]],
            [
                model
                for _phrase in range(3)
                for model in (
                    "gemini-3.8-flash-lite-tts",
                    "gemini-3.8-flash-tts",
                )
            ],
        )
        self.assertEqual(len(provider_calls), 9)

        for audition in (lite, comparison):
            self.assertTrue(audition["report_available"])
            self.assertEqual(
                len([item for item in audition["items"] if item["status"] == "completed"]),
                audition["completed_items"],
            )
        audio_path = "/" + lite["items"][0]["audio_url"]
        status, content, headers = request("GET", audio_path)
        self.assertEqual(status, 200)
        self.assertEqual(int(headers["Content-Length"]), len(content))
        self.assertIn("inline", headers["Content-Disposition"])
        with wave.open(io.BytesIO(content), "rb") as wav_file:
            self.assertEqual(wav_file.getnchannels(), 1)
            self.assertEqual(wav_file.getsampwidth(), 2)
            self.assertEqual(wav_file.getframerate(), 8000)
            self.assertGreater(wav_file.getnframes(), 0)
        self.assertTrue(
            (self.root / "batch" / "batch_production" / "auditions").is_dir()
        )
        self.assertTrue(
            (
                self.root
                / "batch"
                / "test-results"
                / "operator-auditions"
            ).is_dir()
        )

    def test_http_429_pauses_and_resumes_without_repeating_cached_audio(self):
        provider = GeminiAudioProvider()
        speech_calls = 0
        music_calls = 0
        rate_limit_raised = False

        def synthesize(*_args, **_kwargs):
            nonlocal speech_calls, rate_limit_raised
            speech_calls += 1
            if speech_calls == 11 and not rate_limit_raised:
                rate_limit_raised = True
                raise ProviderAudioError(
                    "rate_limited",
                    "The provider rejected the request due to rate limiting.",
                    status_code=429,
                )
            return _test_speech_pcm()

        def generate_music(*_args, **_kwargs):
            nonlocal music_calls
            music_calls += 1
            return _test_wav()

        self.producer.provider = provider
        plan = self.producer.create_plan(self.adventure)
        real_sleep = time.sleep

        def fast_worker_sleep(interval):
            if threading.current_thread() is self.producer._worker:
                return
            real_sleep(interval)

        with (
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", side_effect=generate_music),
            patch(
                "mystery_phone.batch_producer.time.sleep",
                side_effect=fast_worker_sleep,
            ),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            paused = self._wait(queued["job_id"])
            self.assertEqual(paused["status"], "paused")
            self.assertEqual(paused["stage"], "rate_limited")
            self.assertEqual(paused["outcome"], "rate_limited")
            self.assertFalse(paused["billing_uncertain"])
            self.assertEqual(paused["rate_limit_rejections"], 1)
            self.assertEqual(paused["requests_counted"], 10, paused)
            self.assertEqual(paused["requests_started"], 11)
            self.assertEqual(paused["completed_items"], 11)
            self.assertEqual(speech_calls + music_calls, 11)
            self.assertIn("8:00 AM UK time", paused["next_action"])
            self.assertIn("midnight Pacific Time", paused["next_action"])
            self.assertFalse(
                (
                    self.root
                    / "batch"
                    / "generation-recovery"
                    / f"{queued['job_id']}.json"
                ).exists()
            )

            resumed = self.producer.resume_job(
                queued["job_id"],
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            self.assertIsNone(resumed["failure_summary"])
            completed = self._wait(resumed["job_id"])
        self.assertIsNone(completed["failure_summary"])
        descriptor = self.producer._load_plan(plan["plan_hash"])
        self.producer._write_report(
            {
                **self.producer._load_job(resumed["job_id"]),
                "stop_reason_title": "Stale rate-limit reason",
            },
            descriptor,
        )
        report = self.producer.get_report(resumed["job_id"])
        self.assertNotIn(b"Why production stopped:", report)
        self.assertIn(
            completed["status"],
            {"completed", "needs_review"},
            (completed, report.decode("utf-8", "replace") if report else None),
        )
        self.assertTrue(completed["package_available"])
        self.assertEqual(completed["requests_counted"], plan["request_count"])
        self.assertLessEqual(
            completed["requests_counted"],
            completed["max_provider_requests"],
        )
        self.assertEqual(completed["requests_started"], plan["request_count"] + 1)
        self.assertEqual(completed["rate_limit_rejections"], 1)
        self.assertEqual(completed["completed_items"], completed["total_items"])
        self.assertEqual(
            speech_calls + music_calls,
            plan["request_count"] + 1,
        )

    def test_one_tts_model_429_continues_other_model_and_music_then_pauses(self):
        flash = "gemini-3.8-flash-tts"
        lite = "gemini-3.8-flash-lite-tts"
        provider = GeminiAudioProvider()
        speech_calls = []
        music_calls = 0
        rate_limited_model = None

        def synthesize(_text, _voice, *, direction="", model, **_kwargs):
            nonlocal rate_limited_model
            speech_calls.append(model)
            if rate_limited_model is None:
                rate_limited_model = model
                raise ProviderAudioError(
                    "rate_limited",
                    "The provider rejected the request due to rate limiting.",
                    status_code=429,
                )
            return _test_speech_pcm()

        def generate_music(*_args, **_kwargs):
            nonlocal music_calls
            music_calls += 1
            return _test_wav()

        production = {
            "character_tts_model": lite,
            "operator_tts_model": flash,
            "combine_two_speaker_scenes": False,
            "music_cues": [{
                "event_id": "opening",
                "cue_type": "opening_signature",
                "start_seconds": 0,
                "duration_seconds": 3,
                "prompt": "A short, original, restrained orchestral opening.",
            }],
        }
        plan = self.producer.create_plan(self.adventure, production)
        self.producer.provider = provider
        with (
            patch.object(
                provider,
                "synthesize_speech",
                side_effect=synthesize,
            ),
            patch.object(provider, "generate_music", side_effect=generate_music),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            paused = self._wait(queued["job_id"])

        self.assertEqual(paused["status"], "paused")
        self.assertEqual(paused["stage"], "rate_limited")
        available_model = lite if rate_limited_model == flash else flash
        self.assertEqual(speech_calls[0], rate_limited_model)
        self.assertEqual(speech_calls.count(rate_limited_model), 1)
        self.assertGreater(speech_calls.count(available_model), 0)
        self.assertEqual(music_calls, 1)
        self.assertEqual(
            paused["tts_model_status"][rate_limited_model]["status"],
            "rate_limited",
        )
        self.assertGreater(
            paused["tts_model_status"][rate_limited_model]["remaining_requests"],
            0,
        )
        self.assertEqual(
            paused["tts_model_status"][available_model]["remaining_requests"],
            0,
        )
        self.assertIn(
            "daily limit reached",
            paused["next_action"],
        )
        self.assertIn("available", paused["next_action"])

    def test_multi_speaker_provider_error_never_falls_back_to_billable_single_turns(self):
        provider = MockAudioProvider()
        job = {
            "job_id": "9" * 32,
            "plan_hash": "a" * 64,
            "mode": "mock",
            "items": {},
            "failures": [],
        }
        turns = [
            {"speaker_id": "mara", "text": "The door is open.", "direction": ""},
            {"speaker_id": "inspector", "text": "We should leave now.", "direction": ""},
        ]
        voices = {"mara": "Achernar", "inspector": "Puck"}
        with (
            patch.object(
                provider,
                "synthesize_multi_speaker_speech",
                side_effect=ProviderAudioError(
                    "rate_limited",
                    "The provider rejected the request due to rate limiting.",
                    status_code=429,
                ),
            ) as multi_speaker,
            patch.object(
                provider,
                "synthesize_speech",
                side_effect=AssertionError(
                    "a failed batch must not bill single-speaker fallbacks"
                ),
            ) as single_speaker,
        ):
            result = self.producer._get_or_create_audio(
                job,
                {},
                "speech-batch:stage:1:0-1",
                "gemini-3.8-flash-tts",
                "The door is open. We should leave now.",
                _canonical_json(voices).decode("utf-8"),
                job_provider=provider,
                multi_speaker_turns=turns,
                multi_speaker_voice_map=voices,
                multi_speech_cache_key="b" * 64,
            )
        self.assertIsNone(result)
        multi_speaker.assert_called_once()
        single_speaker.assert_not_called()
        self.assertIn(
            "gemini-3.8-flash-tts",
            job["rate_limited_models"],
        )
        self.assertNotIn("speech_call_summary", job)

    def test_multi_speaker_direction_accepts_combined_single_speaker_limit(self):
        provider = GeminiAudioProvider()
        direction = (
            "p" * 2000
            + "\n\nScene / Line Delivery:\n"
            + "d" * 1000
        )
        turns = [
            {
                "speaker_id": "mara",
                "text": "The north gate is open.",
                "direction": direction,
            },
            {
                "speaker_id": "inspector",
                "text": "Then the road is clear.",
                "direction": "Quiet and urgent.",
            },
        ]
        with (
            patch.object(
                provider,
                "_post_json",
                return_value={"candidates": []},
            ) as post,
            patch(
                "mystery_phone.provider_audio.engine._tts_pcm_from_response",
                return_value=_test_speech_pcm(),
            ),
        ):
            provider.synthesize_speech(
                turns[0]["text"],
                "Achernar",
                direction=direction,
                model="gemini-3.8-flash-tts",
            )
            result = provider.synthesize_multi_speaker_speech(
                turns,
                {"mara": "Achernar", "inspector": "Puck"},
                "gemini-3.8-flash-tts",
            )

        self.assertTrue(result)
        self.assertEqual(post.call_count, 2)
        payload = post.call_args.args[1]
        self.assertEqual(
            payload["contents"][0]["parts"][0]["speechMetadata"]["style"],
            render_tts_prompt(turns[0]["text"], direction)["style"],
        )

    def test_mock_multi_speaker_audio_supports_long_scene_duration(self):
        turns = [
            {
                "speaker_id": speaker,
                "text": "word " * 75,
                "direction": "",
            }
            for speaker in ("mara", "inspector", "mara", "inspector")
        ]
        audio = _pcm_to_wav(
            MockAudioProvider().synthesize_multi_speaker_speech(
                turns,
                {"mara": "Achernar", "inspector": "Puck"},
                "gemini-3.8-flash-tts",
            )
        )

        with wave.open(io.BytesIO(audio), "rb") as rendered:
            self.assertGreater(
                rendered.getnframes() / rendered.getframerate(),
                30.0,
            )

    def test_speech_http_429_completes_pending_music_within_approved_limit(self):
        provider = GeminiAudioProvider()
        music_calls = 0
        speech_calls = 0
        production = {
            "music_cues": [{
                "event_id": "opening",
                "cue_type": "opening_signature",
                "start_seconds": 0,
                "duration_seconds": 3,
                "prompt": "An original, gentle orchestral opening.",
            }],
        }

        def synthesize(*_args, **_kwargs):
            nonlocal speech_calls
            speech_calls += 1
            if speech_calls == plan["request_count"]:
                raise ProviderAudioError(
                    "rate_limited",
                    "The provider returned HTTP 429.",
                    status_code=429,
                )
            return _test_speech_pcm()

        def stop_at_speech_rate_limit(job, descriptor, _job_provider):
            event_id, turns = next(iter(descriptor["script"].items()))
            turn_index = next(
                index for index, turn in enumerate(turns)
                if turn.get("type") != "sfx"
            )
            item_key = f"speech:{event_id}:{turn_index}"
            for _ in range(_job_provider.max_requests - 1):
                job["in_flight"] = {
                    "item_key_sha256": _sha256(item_key.encode("utf-8")),
                    "model": "gemini-3.8-flash-tts",
                    "started_at": time.time(),
                }
                _job_provider.synthesize_speech(
                    "Simulated prior approved request.",
                    "Fixture",
                    model="gemini-3.8-flash-tts",
                )
            job["in_flight"] = {
                "item_key_sha256": _sha256(item_key.encode("utf-8")),
                "model": "gemini-3.8-flash-tts",
                "started_at": time.time(),
            }
            _job_provider.synthesize_speech(
                "Simulated rate-limited request.",
                "Fixture",
                model="gemini-3.8-flash-tts",
            )

        def generate_music(*_args, **_kwargs):
            nonlocal music_calls
            music_calls += 1
            return _test_wav()

        self.producer.provider = provider
        plan = self.producer.create_plan(self.adventure, production)
        with (
            patch.object(
                self.producer,
                "_render_all",
                side_effect=stop_at_speech_rate_limit,
            ),
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", side_effect=generate_music),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            paused = self._wait(queued["job_id"])

        self.assertEqual(paused["status"], "paused")
        self.assertEqual(paused["stage"], "rate_limited")
        self.assertEqual(paused["rate_limit_rejections"], 1)
        self.assertEqual(paused["requests_started"], plan["request_count"] + 1)
        self.assertEqual(paused["requests_counted"], plan["request_count"])
        self.assertEqual(paused["completed_items"], 1)
        self.assertEqual(speech_calls, plan["request_count"])
        self.assertEqual(music_calls, 1)
        completed_keys = self.producer._load_job(
            queued["job_id"]
        )["completed_item_keys"]
        self.assertIn(
            _sha256(b"music:0"),
            completed_keys,
        )

    def test_speech_billing_uncertainty_does_not_continue_pending_music(self):
        provider = GeminiAudioProvider()
        music_calls = 0
        production = {
            "music_cues": [{
                "event_id": "opening",
                "cue_type": "opening_signature",
                "start_seconds": 0,
                "duration_seconds": 3,
                "prompt": "An original, gentle orchestral opening.",
            }],
        }

        def stop_at_uncertain_speech(job, descriptor, _job_provider):
            event_id, turns = next(iter(descriptor["script"].items()))
            turn_index = next(
                index for index, turn in enumerate(turns)
                if turn.get("type") != "sfx"
            )
            item_key = f"speech:{event_id}:{turn_index}"
            job["in_flight"] = {
                "item_key_sha256": _sha256(item_key.encode("utf-8")),
                "model": "gemini-3.8-flash-tts",
                "started_at": time.time(),
            }
            self.producer._checkpoint_provider_start(
                job,
                job["requests_counted"] + 1,
            )
            raise BillingUncertainTimeoutError(
                "The request timed out; do not retry."
            )

        def generate_music(*_args, **_kwargs):
            nonlocal music_calls
            music_calls += 1
            return _test_wav()

        self.producer.provider = provider
        plan = self.producer.create_plan(self.adventure, production)
        with (
            patch.object(
                self.producer,
                "_render_all",
                side_effect=stop_at_uncertain_speech,
            ),
            patch.object(provider, "generate_music", side_effect=generate_music),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            uncertain = self._wait(queued["job_id"])

        self.assertEqual(uncertain["status"], "billing_uncertain")
        self.assertEqual(uncertain["requests_started"], 1)
        self.assertEqual(music_calls, 0)
        saved_job = self.producer._load_job(queued["job_id"])
        self.assertIn(
            "billing_uncertain_timeout",
            [failure["code"] for failure in saved_job["failures"]],
        )
        self.assertTrue(
            uncertain["failure_summary"].startswith(
                "Timed out after 3 minutes waiting for Google"
            ),
            uncertain,
        )
        report = self.producer.get_report(queued["job_id"])
        self.assertIsNotNone(report)
        self.assertIn(
            b"provider_request:billing_uncertain_timeout",
            report,
        )
        self.assertTrue(
            (
                self.producer.recovery_root
                / f"{queued['job_id']}.json"
            ).is_file()
        )

    def test_pause_and_cancel_are_checked_between_music_provider_items(self):
        entered = threading.Event()
        release = threading.Event()

        class PausableMusicProvider(MockAudioProvider):
            def __init__(self):
                self.music_calls = 0
                self.speech_calls = 0

            def generate_music(self, *args, **kwargs):
                self.music_calls += 1
                if self.music_calls == 1:
                    entered.set()
                    if not release.wait(5):
                        raise RuntimeError("test release timeout")
                return super().generate_music(*args, **kwargs)

            def synthesize_speech(self, *args, **kwargs):
                self.speech_calls += 1
                return super().synthesize_speech(*args, **kwargs)

        provider = PausableMusicProvider()
        self.producer.provider = provider
        plan = self.producer.create_plan(
            self.adventure,
            {"music_cues": [{
                "event_id": "opening",
                "cue_type": "opening_signature",
                "start_seconds": 0,
                "duration_seconds": 3,
                "gain_db": -7.5,
                "prompt": "An original warm orchestral signature.",
            }]},
        )
        queued = self.producer.start_job(plan["plan_hash"], mode="mock")
        self.assertTrue(entered.wait(5))
        self.producer.pause_job(queued["job_id"])
        release.set()
        paused = self._wait(queued["job_id"])
        self.assertEqual(paused["status"], "paused")
        self.assertEqual(provider.speech_calls, 0)
        with patch(
            "mystery_phone.batch_producer.audio_mixer.mix_authored_script",
            wraps=audio_mixer.mix_authored_script,
        ) as mix_spy:
            resumed = self.producer.resume_job(queued["job_id"])
            complete = self._wait(resumed["job_id"])
        self.assertEqual(complete["status"], "completed")
        self.assertEqual(provider.music_calls, 1)
        self.assertTrue(any(
            cue.get("gain_db") == -7.5
            for call in mix_spy.call_args_list
            for cue in call.kwargs.get("music_cues", ())
        ))

        entered.clear()
        release.clear()
        cancelled_provider = PausableMusicProvider()
        self.producer.provider = cancelled_provider
        plan = self.producer.create_plan(
            self.adventure,
            {"music_cues": [{
                "event_id": "opening",
                "cue_type": "opening_signature",
                "start_seconds": 0,
                "duration_seconds": 3,
                "prompt": "A second original warm orchestral signature.",
            }]},
        )
        queued = self.producer.start_job(plan["plan_hash"], mode="mock")
        self.assertTrue(entered.wait(5))
        self.producer.cancel_job(queued["job_id"])
        release.set()
        cancelled = self._wait(queued["job_id"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(cancelled_provider.speech_calls, 0)

    def test_quality_failure_imports_revision_as_inactive_needs_review(self):
        baseline = self.store.import_packages([self.source_package])[0]
        self.assertEqual(baseline["playback_readiness"], "ready")
        adventure = json.loads(json.dumps(self.adventure))
        adventure["revision"] = 2
        master = _test_wav()
        telephone = self.producer._fallback_telephone(master, 0)
        poor_quality = {
            "status": "needs_review",
            "peak_dbfs": -30.0,
            "rms_dbfs": -35.0,
            "clipped_fraction": 0.0,
            "reason": "test_quality_failure",
        }
        with patch.object(
            self.producer,
            "_telephone_derivative",
            return_value=(telephone, poor_quality),
        ):
            plan = self.producer.create_plan(adventure)
            queued = self.producer.start_job(plan["plan_hash"], mode="mock")
            job = self._wait(queued["job_id"])
        self.assertEqual(
            job["status"],
            "needs_review",
            (
                f"Failures: {job.get('failures')!r}\n"
                f"Report: {(self.producer.get_report(job['job_id']) or b'').decode('utf-8')}"
            ),
        )
        self.assertTrue(job["package_available"])
        with zipfile.ZipFile(io.BytesIO(self.producer.get_package(job["job_id"]))) as archive:
            for name in archive.namelist():
                if name.startswith("audio/") and name.endswith(".wav"):
                    with wave.open(io.BytesIO(archive.read(name)), "rb") as wav:
                        self.assertEqual(wav.getframerate(), 8000)
                        self.assertEqual(wav.getnchannels(), 1)
                        self.assertEqual(wav.getsampwidth(), 2)
                        self.assertGreater(wav.getnframes(), 0)
            review = json.loads(
                archive.read("sources/production-review-report.json")
            )
            self.assertEqual(review["outcome"], "needs_review")
            self.assertTrue(review["activation_blocked"])
        self.assertEqual(
            self.producer._load_job(job["job_id"])["paths"]["import_status"],
            "needs_review",
        )
        stored_job = self.producer._load_job(job["job_id"])
        self.assertIn("needs review", stored_job["import_summary"].lower())
        self.assertIn(
            b"Playback readiness: needs_review",
            self.producer.get_import_report(job["job_id"]),
        )
        older_job_id = "0" * 32
        older_job = self.producer.jobs_root / f"{older_job_id}.json"
        older_job.write_text(
            json.dumps({
                "job_id": older_job_id,
                "status": "completed",
                "updated_at": stored_job["updated_at"] - 1,
                "paths": {},
            }),
            encoding="utf-8",
        )
        record = self.store._read_registry()["adventures"][
            "assignment26-batch-fixture"
        ]
        self.assertTrue(record["enabled"])
        self.assertEqual(record["active_revision"], 1)
        self.assertEqual(
            record["revisions"]["1"]["validation_status"],
            "ready",
        )
        revision = record["revisions"]["2"]
        self.assertEqual(revision["validation_status"], "needs_review")
        self.assertFalse(revision["enabled"])

        restarted = BatchProducer(
            self.library,
            self.root / "batch",
            store=self.store,
            provider=MockAudioProvider(),
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
            ffmpeg_path=OFFLINE_FFMPEG,
        )
        latest = restarted.latest_job()
        self.assertEqual(latest["job_id"], job["job_id"])
        self.assertEqual(latest["import_summary"], stored_job["import_summary"])
        self.assertEqual(latest["import_status"], "needs_review")
        self.assertIn("import_report", latest["paths"])
        self.assertTrue(latest["import_report_endpoint"].endswith("/import-report"))
        self.assertTrue(latest["report_endpoint"].endswith("/report"))
        self.assertTrue(latest["review_report_endpoint"].endswith("/production-review-report"))
        self.assertTrue(latest["package_endpoint"].endswith("/package"))

    def test_recent_jobs_keep_needs_review_package_after_newer_failure(self):
        review_id = "1" * 32
        failed_id = "2" * 32
        review_summary = (
            "Package import needs review before this revision can be made available."
        )
        now = time.time()
        self._write_recent_job(
            self.producer,
            job_id=review_id,
            status="needs_review",
            updated_at=now - 10,
            completed_items=41,
            import_status="needs_review",
            import_summary=review_summary,
        )
        self._write_recent_job(
            self.producer,
            job_id=failed_id,
            status="failed",
            updated_at=now,
            completed_items=0,
        )

        recent = self.producer.recent_jobs(limit=10)
        self.assertEqual([job["job_id"] for job in recent], [failed_id, review_id])
        self.assertEqual(recent[0]["status"], "failed")
        self.assertEqual(recent[0]["completed_items"], 0)
        self.assertEqual(recent[0]["total_items"], 41)
        self.assertEqual(recent[1]["status"], "needs_review")
        self.assertEqual(recent[1]["completed_items"], 41)
        self.assertEqual(recent[1]["import_summary"], review_summary)
        self.assertEqual(recent[1]["import_status"], "needs_review")
        self.assertIn("import_report", recent[1]["paths"])
        self.assertTrue(recent[1]["import_report_endpoint"].endswith("/import-report"))
        self.assertTrue(recent[1]["review_report_endpoint"].endswith("/production-review-report"))
        self.assertTrue(recent[1]["package_endpoint"].endswith("/package"))
        self.assertEqual(
            self.producer.describe_job(review_id),
            recent[1],
        )

    def test_legacy_special_job_and_report_remain_available_in_recent_jobs(self):
        job_id = "3" * 32
        self._write_recent_job(
            self.producer,
            job_id=job_id,
            status="completed",
            updated_at=time.time(),
            completed_items=41,
        )
        job_path = self.producer.jobs_root / f"{job_id}.json"
        job = json.loads(job_path.read_text(encoding="utf-8"))
        job.update({
            "event_kind": "special",
            "special_call_mode": "retired",
            "mobile_notification_result": "accepted",
        })
        job_path.write_text(json.dumps(job), encoding="utf-8")
        report_path = self.producer.reports_root / f"{job_id}.txt"
        report_path.write_text(
            "Legacy special-call preparation report.\n",
            encoding="utf-8",
        )

        recent = self.producer.recent_jobs(limit=10)

        self.assertEqual([item["job_id"] for item in recent], [job_id])
        self.assertEqual(recent[0]["status"], "completed")
        self.assertTrue(recent[0]["report_available"])
        self.assertEqual(
            recent[0]["report_endpoint"],
            f"api/batch-production/jobs/{job_id}/report",
        )

    def test_import_exception_saves_spoiler_safe_summary_and_report(self):
        plan = self.producer.create_plan(self.adventure)
        with patch.object(
            self.producer,
            "_import_package",
            side_effect=BatchProductionError(
                "prepared_store_unavailable",
                "The existing prepared-adventure import service is unavailable.",
                stage="package_import",
            ),
        ):
            queued = self.producer.start_job(plan["plan_hash"], mode="mock")
            job = self._wait(queued["job_id"])

        self.assertEqual(job["status"], "failed")
        self.assertIn("prepared store unavailable", job["import_summary"])
        self.assertNotIn("2846", job["import_summary"])
        import_report = self.producer.get_import_report(job["job_id"])
        self.assertIsNotNone(import_report)
        self.assertIn(b"prepared_store_unavailable", import_report)
        self.assertIn(b"Story text, puzzle answers", import_report)
        self.assertTrue(self.producer.get_package(job["job_id"]).startswith(b"PK"))

        restarted = BatchProducer(
            self.library,
            self.root / "batch",
            store=self.store,
            provider=MockAudioProvider(),
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
            ffmpeg_path=OFFLINE_FFMPEG,
        )
        latest = restarted.latest_job()
        self.assertEqual(latest["job_id"], job["job_id"])
        self.assertEqual(latest["import_summary"], job["import_summary"])
        self.assertEqual(latest["import_status"], "not_ready")
        self.assertIn("import_report", latest["paths"])
        self.assertTrue(latest["import_report_endpoint"].endswith("/import-report"))
        self.assertTrue(latest["package_endpoint"].endswith("/package"))

    def test_execute_uses_current_server_key_and_rejects_mock_provider(self):
        self.producer.provider = MockAudioProvider()
        options = {
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": True,
            "gemini_api_key": "initial-test-key",
        }
        self.assertTrue(provider_execution_enabled(options))
        server = create_server(
            ("127.0.0.1", 0),
            self.library,
            SimpleNamespace(),
            options,
            batch_producer=self.producer,
        )
        try:
            provider = self.producer._resolve_execute_provider()
            self.assertIs(type(provider), GeminiAudioProvider)
            self.assertEqual(provider._api_key(), "initial-test-key")
            options["gemini_api_key"] = "updated-test-key"
            self.assertEqual(provider._api_key(), "updated-test-key")
        finally:
            server.server_close()

        self.producer.execute_provider_factory = None
        plan = self.producer.create_plan(self.adventure)
        queued = self.producer.start_job(
            plan["plan_hash"],
            mode="execute",
            confirm_spend=True,
            approved_plan_hash=plan["plan_hash"],
            hard_request_limit=plan["request_count"],
        )
        result = self._wait(queued["job_id"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["stage"], "provider_setup")
        self.assertEqual(result["requests_started"], 0)
        self.assertFalse(result["package_available"])
        report = self.producer.get_report(queued["job_id"])
        self.assertIn(b"GeminiAudioProvider", report)
        self.assertNotIn(b"updated-test-key", report)

    def test_embedded_production_music_and_sfx_mix_to_telephone_wav(self):
        adventure = json.loads(
            (
                Path(__file__).parent
                / "fixtures"
                / "fogpoint-night-watch-test.json"
            ).read_text(encoding="utf-8")
        )
        adventure["metadata"]["theme_id"] = self.adventure["metadata"]["theme_id"]
        clock_asset = self.library.add_recording(
            "shared.clock.chime",
            _test_wav(),
            "clock-chime.wav",
            {
                "display_name": "Test clock chime",
                "category": "clock",
                "description": "A test-only recording for authored-mix coverage.",
                "intended_use": "Exercise local sound-effect resolution in tests.",
                "source": "Offline unit-test fixture",
                "attribution": "Generated only for the test suite.",
                "licence": "Test fixture",
                "owner_supplied": False,
                "default_gain_db": -24.0,
                "speech_overlap_behavior": "between_dialogue_only",
                "loop_suitable": False,
                "themes": [],
                "characters": [],
            },
        )
        catalog = self.library._catalog()
        stored_clock = next(
            asset for asset in catalog["assets"] if asset["id"] == clock_asset["id"]
        )
        stored_clock["technical_metadata"]["approval_status"] = "approved"
        stored_clock["revisions"][-1]["technical_metadata"][
            "approval_status"
        ] = "approved"
        self.library._write_catalog(catalog)
        adventure["production"] = {
            "sfx_anchors": {
                "scene_opening": {
                    "asset_id": clock_asset["id"],
                    "revision": 1,
                    "essential": True,
                    "gain_db": -24.0,
                },
                "dramatic_interruption": {},
            },
            "music_cues": [
                {
                    "event_id": "opening",
                    "cue_type": "opening_signature",
                    "start_seconds": 0,
                    "duration_seconds": 4,
                    "prompt": "A quiet original instrumental opening; do not imitate existing music.",
                    "model": audio_collections.LYRIA_3_CLIP_MODEL,
                    "gain_db": -24.0,
                },
                {
                    "event_id": "directory",
                    "cue_type": "transition",
                    "start_seconds": 0,
                    "duration_seconds": 4,
                    "prompt": "A restrained original instrumental transition; do not imitate existing music.",
                    "model": audio_collections.LYRIA_3_PRO_MODEL,
                    "gain_db": -24.0,
                },
            ],
        }
        plan = self.producer.create_plan(adventure)
        descriptor = json.loads(
            (self.producer.plans_root / f"{plan['plan_hash']}.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(len(descriptor["adventure"]["case"]["stages"]), 1)
        self.assertNotIn("production", descriptor["adventure"])
        self.assertEqual(len(descriptor["music"]), 2)
        self.assertEqual(
            descriptor["music"][0]["model"],
            audio_collections.LYRIA_3_CLIP_MODEL,
        )
        self.assertEqual(
            descriptor["music"][1]["model"],
            audio_collections.LYRIA_3_PRO_MODEL,
        )
        self.assertEqual(
            descriptor["production"]["sfx_anchors"]["scene_opening"]["asset_id"],
            clock_asset["id"],
        )
        self.assertFalse(any(
            warning.startswith("optional_sfx_missing:")
            for warning in plan["warnings"]
        ))

        provider = GeminiAudioProvider()
        calls = 0

        def synthesize(*_args, **_kwargs):
            nonlocal calls
            calls += 1
            return _test_speech_pcm()

        self.producer.provider = provider
        with (
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", return_value=_test_wav()) as music,
            patch.object(
                audio_mixer,
                "mix_authored_script",
                wraps=audio_mixer.mix_authored_script,
            ) as mixer,
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            result = self._wait(queued["job_id"])

        report = self.producer.get_report(queued["job_id"])
        self.assertEqual(
            result["status"],
            "completed",
            report.decode("utf-8", "replace") if report else "No job report.",
        )
        self.assertEqual(
            calls,
            sum(
                plan["model_counts"][model]["billable"]
                for model in TTS_MODELS
            ),
        )
        self.assertEqual(music.call_count, 2)
        self.assertEqual(
            {call.args[1] for call in music.call_args_list},
            {
                audio_collections.LYRIA_3_CLIP_MODEL,
                audio_collections.LYRIA_3_PRO_MODEL,
            },
        )
        directory_mix = next(
            call for call in mixer.call_args_list
            if any(
                cue.get("anchor_id") == "transition"
                for cue in call.kwargs["music_cues"]
            )
        )
        self.assertEqual(
            directory_mix.kwargs["music_cues"][0]["speech_overlap_behavior"],
            "duck_under_dialogue",
        )
        self.assertTrue(any(
            cue["kind"] == "music" and cue["status"] == "mixed"
            for cue in directory_mix.kwargs["diagnostics"]["cues"]
        ))
        opening_mix = next(
            call for call in mixer.call_args_list
            if any(
                cue.get("anchor_id") == "scene_opening"
                for cue in call.kwargs["sound_effects"]
            )
        )
        self.assertTrue(any(
            cue["kind"] == "sound_effect"
            and cue["anchor"] == "scene_opening"
            and cue["status"] == "mixed"
            for cue in opening_mix.kwargs["diagnostics"]["cues"]
        ))
        self.assertEqual(
            self.producer._load_job(queued["job_id"])["paths"]["import_status"],
            "ready",
        )
        with zipfile.ZipFile(
            io.BytesIO(self.producer.get_package(queued["job_id"]))
        ) as archive:
            review = json.loads(
                archive.read("sources/production-review-report.json")
            )
            self.assertEqual(review["outcome"], "ready_for_import")
            self.assertTrue(review["quality_measurements"])
            self.assertTrue(all(
                item["status"] == "valid"
                for item in review["quality_measurements"].values()
            ))
            self.assertTrue(review["mixed_cues"]["opening"])
            self.assertTrue(review["mixed_cues"]["directory"])
            wav_names = [
                name
                for name in archive.namelist()
                if name.startswith("audio/") and name.endswith(".wav")
            ]
            self.assertTrue(wav_names)
            for name in wav_names:
                with wave.open(io.BytesIO(archive.read(name)), "rb") as wav:
                    self.assertEqual(wav.getframerate(), 8000)
                    self.assertEqual(wav.getnchannels(), 1)
                    self.assertEqual(wav.getsampwidth(), 2)

    def test_telephone_bandpass_preserves_audible_sfx_and_ducked_underscore(self):
        turns = [
            {"audio": audio_library._pcm_wav_bytes(
                [
                    int(6000 * math.sin(2 * math.pi * 440 * index / 24000))
                    for index in range(7200)
                ],
                sample_rate=24000,
            )},
            {"audio": audio_library._pcm_wav_bytes(
                [
                    int(6000 * math.sin(2 * math.pi * 440 * index / 24000))
                    for index in range(7200)
                ],
                sample_rate=24000,
            )},
        ]
        music = audio_library._pcm_wav_bytes(
            [
                int(6000 * math.sin(2 * math.pi * 1200 * index / 24000))
                for index in range(28800)
            ],
            sample_rate=24000,
        )
        effect = audio_library._pcm_wav_bytes(
            [
                int(6000 * math.sin(2 * math.pi * 880 * index / 24000))
                for index in range(1200)
            ],
            sample_rate=24000,
        )
        underscore = {
            "audio": music,
            "anchor_id": "underscore",
            "start_seconds": 0,
            "duration_seconds": 1.2,
            "speech_overlap_behavior": "duck_under_dialogue",
        }
        speech_only = audio_mixer.mix_authored_script(turns, turn_gap_ms=600)
        with_music = audio_mixer.mix_authored_script(
            turns,
            turn_gap_ms=600,
            music_cues=[underscore],
        )
        diagnostics = {}
        with_effect = audio_mixer.mix_authored_script(
            turns,
            turn_gap_ms=600,
            sound_effects=[{
                "audio": effect,
                "asset_id": "test.sfx.mid_scene_bell",
                "revision": 1,
                "anchor_id": "between_segments",
                "start_seconds": 0.32,
                "speech_overlap_behavior": "between_dialogue_only",
            }],
            music_cues=[underscore],
            diagnostics=diagnostics,
        )
        telephone_speech = self.producer._fallback_telephone(speech_only, 0)
        telephone_music = self.producer._fallback_telephone(with_music, 0)
        telephone_full = self.producer._fallback_telephone(with_effect, 0)
        quality = self.producer._inspect_final_telephone(telephone_full)
        self.assertEqual(quality["status"], "valid")
        self.assertLessEqual(quality["clipped_fraction"], 0.001)
        effect_diagnostic = next(
            cue for cue in diagnostics["cues"]
            if cue["kind"] == "sound_effect"
        )
        self.assertEqual(effect_diagnostic["status"], "mixed")
        self.assertEqual(effect_diagnostic["gain_db"], -10.0)
        music_diagnostic = next(
            cue for cue in diagnostics["cues"]
            if cue["kind"] == "music"
        )
        self.assertEqual(music_diagnostic["gain_db"], -14.0)
        self.assertEqual(music_diagnostic["effective_gain_db_under_speech"], -18.0)

        def samples(content):
            with wave.open(io.BytesIO(content), "rb") as wav:
                return list(struct.unpack(
                    f"<{wav.getnframes()}h",
                    wav.readframes(wav.getnframes()),
                ))

        speech_samples = samples(telephone_speech)
        music_samples = samples(telephone_music)
        full_samples = samples(telephone_full)

        def rms(values):
            return (sum(value * value for value in values) / len(values)) ** 0.5

        speech_rms = rms(speech_samples[800:2000])
        music_under = rms([
            music_samples[index] - speech_samples[index]
            for index in range(960, 2000)
        ]) / speech_rms
        music_pause = rms([
            music_samples[index] - speech_samples[index]
            for index in range(4800, 6000)
        ]) / speech_rms
        effect_rms = rms([
            full_samples[index] - music_samples[index]
            for index in range(2600, 2920)
        ]) / speech_rms
        self.assertGreater(music_under, 0.08)
        self.assertLess(music_under, 0.18)
        self.assertGreater(music_pause, music_under * 1.4)
        self.assertGreater(effect_rms, 0.25)
        self.assertLess(effect_rms, 0.38)

    def test_mock_cache_isolated_from_execute_and_provider_is_job_local(self):
        mock_provider = MockAudioProvider()
        self.producer.provider = mock_provider
        adventure = json.loads(
            (
                Path(__file__).parent
                / "fixtures"
                / "fogpoint-night-watch-test.json"
            ).read_text(encoding="utf-8")
        )
        adventure["metadata"]["theme_id"] = self.adventure["metadata"]["theme_id"]
        plan = self.producer.create_plan(
            adventure,
            {
                "sfx_anchors": {},
                "music_cues": [],
                "combine_two_speaker_scenes": False,
            },
        )
        mocked = self.producer.start_job(plan["plan_hash"], mode="mock")
        mock_result = self._wait(mocked["job_id"])
        self.assertEqual(
            mock_result["status"],
            "completed",
            (
                f"Failures: {mock_result.get('failures')!r}\n"
                f"Report: {(self.producer.get_report(mocked['job_id']) or b'').decode('utf-8')}"
            ),
        )
        self.assertIs(self.producer.provider, mock_provider)

        descriptor = json.loads(
            (self.producer.plans_root / f"{plan['plan_hash']}.json").read_text(
                encoding="utf-8"
            )
        )
        event_id = descriptor["events"][0]
        turn = descriptor["script"][event_id][0]
        model = descriptor["tts_models"][f"{event_id}\0{0}"]
        speech_pcm = _test_speech_pcm()

        def cache_signature(
            event_id,
            turn_index,
            turn,
            provider_kind,
            selected_model,
        ):
            return _sha256(_canonical_json({
                "plan_hash": plan["plan_hash"],
                "provider_kind": provider_kind,
                "item_key": f"speech:{event_id}:{turn_index}",
                "model": selected_model,
                "text": turn["text"],
                "voice": turn["voice_id"],
                "direction": turn["performance_direction"],
                "duration": None,
            }))

        def seed_cache(signature, content):
            normalized = self.producer._normalize_speech_audio(content)
            stored = self.producer._cache_content(normalized)
            (self.producer.cache_root / f"{signature}.json").write_bytes(
                _canonical_json({
                    "content_sha256": _sha256(stored),
                    "filename": _sha256(stored) + ".audio",
                })
            )

        mock_audio = mock_provider.synthesize_speech(
            turn["text"],
            turn["voice_id"],
            direction=batch_producer._turn_tts_direction(turn),
            model=model,
        )
        legacy_signature = cache_signature(
            event_id,
            0,
            turn,
            "provider",
            model,
        )
        seed_cache(legacy_signature, mock_audio)

        reused_event_id = descriptor["events"][1]
        reused_turn = descriptor["script"][reused_event_id][0]
        reused_model = descriptor["tts_models"][f"{reused_event_id}\0{0}"]
        reused_legacy_signature = cache_signature(
            reused_event_id,
            0,
            reused_turn,
            "provider",
            reused_model,
        )
        seed_cache(reused_legacy_signature, speech_pcm)

        provider = GeminiAudioProvider()
        speech_calls = 0
        music_calls = 0

        def synthesize(*_args, **_kwargs):
            nonlocal speech_calls
            speech_calls += 1
            return speech_pcm

        def generate_music(*_args, **_kwargs):
            nonlocal music_calls
            music_calls += 1
            return _test_wav()

        self.producer.execute_provider_factory = lambda: provider
        with (
            patch.object(provider, "synthesize_speech", side_effect=synthesize),
            patch.object(provider, "generate_music", side_effect=generate_music),
            patch.object(self.producer, "tts_request_interval_seconds", 0),
        ):
            executed = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            execute_result = self._wait(executed["job_id"])
        self.assertEqual(
            execute_result["status"],
            "completed",
            (
                f"Failures: {execute_result.get('failures')!r}\n"
                f"Report: {(self.producer.get_report(executed['job_id']) or b'').decode('utf-8')}"
            ),
        )
        self.assertEqual(
            speech_calls + music_calls,
            plan["request_count"] - 1,
        )
        self.assertEqual(
            execute_result["requests_started"],
            plan["request_count"] - 1,
        )
        self.assertEqual(
            execute_result["completed_items"],
            execute_result["total_items"],
        )
        self.assertIs(self.producer.provider, mock_provider)
        self.assertEqual(
            self.producer._read_cache(
                cache_signature(event_id, 0, turn, "gemini-v1", model)
            ),
            self.producer._normalize_speech_audio(speech_pcm),
        )
        self.assertEqual(
            self.producer._read_cache(legacy_signature),
            self.producer._normalize_speech_audio(mock_audio),
        )
        self.assertEqual(
            self.producer._read_cache(
                cache_signature(event_id, 0, turn, "mock", model)
            ),
            _pcm_to_wav(mock_audio),
        )
        self.assertEqual(
            self.producer._read_cache(reused_legacy_signature),
            self.producer._normalize_speech_audio(speech_pcm),
        )
        completed_job = self.producer._load_job(executed["job_id"])
        generated_cache_signatures = [
            signature
            for signature, item in completed_job.get("items", {}).items()
            if isinstance(item, dict)
            and item.get("audio_origin") == "generated"
        ]
        self.assertTrue(generated_cache_signatures)
        self.assertTrue(all(
            self.producer._read_cache(signature) is not None
            for signature in generated_cache_signatures
        ))
        self.assertEqual(
            completed_job["package_revision_resolution"],
            {
                "attempted_revision": 1,
                "assigned_revision": 2,
                "status": "recovered",
            },
        )
        self.assertEqual(completed_job["paths"]["import_status"], "ready")
        self.assertIn(
            "mock_audio_cache_rejected",
            completed_job["warning_codes"],
        )
        self.assertIn(
            b"source revision 1 was preserved; production output used revision 2",
            self.producer.get_report(executed["job_id"]),
        )
        record = self.store._read_registry()["adventures"][
            "fogpoint-night-watch-test"
        ]
        self.assertEqual(record["active_revision"], 2)
        self.assertEqual(record["revisions"]["1"]["validation_status"], "ready")
        self.assertEqual(record["revisions"]["2"]["validation_status"], "ready")

    def test_missing_ffmpeg_keeps_the_valid_pcm_fallback_in_needs_review(self):
        self.producer.ffmpeg_path = None

        telephone, quality = self.producer._telephone_derivative(_test_wav())

        self.assertTrue(telephone.startswith(b"RIFF"))
        self.assertEqual(quality["status"], "needs_review")
        self.assertIn("needs review", quality["conversion"])
        self.assertGreaterEqual(quality["peak_dbfs"], -54.19)
        self.assertLess(quality["peak_dbfs"], -0.46)
        self.assertGreaterEqual(quality["rms_dbfs"], -66.23)
        self.assertLess(quality["rms_dbfs"], -6.23)
        self.assertLessEqual(quality["clipped_fraction"], 0.001)

    def test_actual_final_telephone_wav_is_revalidated_even_when_poor(self):
        measured_gains = []

        def measure(_master, _name, *, telephone_gain_db, **_kwargs):
            measured_gains.append(telephone_gain_db)
            if telephone_gain_db == 0:
                quality = {
                    "status": "high_level_review",
                    "peak_dbfs": -45.0,
                    "rms_dbfs": -60.0,
                    "clipped_fraction": 0.0,
                }
            else:
                quality = {
                    "status": "valid",
                    "peak_dbfs": -21.0,
                    "rms_dbfs": -36.0,
                    "clipped_fraction": 0.0,
                }
            return {"quality": quality}

        with patch.object(
            self.library,
            "validate_audio_candidate",
            side_effect=measure,
        ):
            telephone, quality = self.producer._telephone_derivative(_test_wav(1))
        with wave.open(io.BytesIO(telephone), "rb") as wav:
            self.assertEqual(wav.getframerate(), 8000)
            self.assertEqual(wav.getnchannels(), 1)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertGreater(wav.getnframes(), 0)
        self.assertEqual(quality["status"], "needs_review")
        self.assertEqual(measured_gains, [0, 24])
        self.assertLessEqual(quality["gain_refinements"], 2)
        self.assertEqual(list(self.producer.batch_root.glob("telephone-*")), [])

    def test_ffmpeg_scratch_directories_are_cleaned_after_music_normalization(self):
        self.producer.ffmpeg_path = "ffmpeg"
        scratch_directories = []

        def normalize(command, **_kwargs):
            source = Path(command[command.index("-i") + 1])
            destination = Path(command[-1])
            scratch_directories.append(source.parent)
            destination.write_bytes(_test_wav())
            return SimpleNamespace(returncode=0)

        with patch(
            "mystery_phone.batch_producer.subprocess.run",
            side_effect=normalize,
        ):
            result = self.producer._normalize_music(b"provider-audio", "job", 1)

        self.assertTrue(result.startswith(b"RIFF"))
        self.assertEqual(len(scratch_directories), 1)
        self.assertFalse(scratch_directories[0].exists())
        self.assertFalse((self.root / "jobs").exists())

    def test_provider_timeout_is_billing_uncertain_without_retry_or_secret(self):
        class FakeEngine:
            @staticmethod
            def get_api_key():
                return "sensitive-test-token"

        class TimeoutOpener:
            def __init__(self):
                self.calls = 0

            def open(self, request, timeout):
                self.calls += 1
                raise urllib.error.HTTPError(
                    request.full_url,
                    504,
                    "gateway timeout",
                    {},
                    io.BytesIO(),
                )

        opener = TimeoutOpener()
        provider = GeminiAudioProvider(
            provider_engine=FakeEngine(),
            opener=opener,
        )
        with self.assertRaises(BillingUncertainTimeoutError) as raised:
            provider.synthesize_speech(
                "A safe test phrase.",
                "Kore",
                model="gemini-3.8-flash-tts",
            )
        self.assertTrue(raised.exception.billing_uncertain)
        self.assertEqual(raised.exception.status_code, 504)
        self.assertEqual(opener.calls, 1)
        self.assertNotIn("sensitive-test-token", str(raised.exception))

    def test_provider_http_429_is_rate_limited_not_billing_uncertain(self):
        class RateLimitOpener:
            def __init__(self):
                self.calls = 0

            def open(self, request, timeout):
                self.calls += 1
                raise urllib.error.HTTPError(
                    request.full_url,
                    429,
                    "rate limited",
                    {},
                    io.BytesIO(),
                )

        opener = RateLimitOpener()
        provider = GeminiAudioProvider(
            provider_engine=SimpleNamespace(get_api_key=lambda: "test-key"),
            opener=opener,
        )
        with self.assertRaises(ProviderAudioError) as raised:
            provider.synthesize_speech(
                "A safe test phrase.",
                "Kore",
                model="gemini-3.8-flash-tts",
            )
        self.assertEqual(raised.exception.code, "rate_limited")
        self.assertEqual(raised.exception.status_code, 429)
        self.assertFalse(raised.exception.billing_uncertain)
        self.assertEqual(opener.calls, 1)

    def test_provider_timeout_exception_is_billing_uncertain_without_retry(self):
        class TimeoutOpener:
            def __init__(self):
                self.calls = 0

            def open(self, *args, **kwargs):
                self.calls += 1
                raise TimeoutError("private timeout detail")

        opener = TimeoutOpener()
        provider = GeminiAudioProvider(
            provider_engine=SimpleNamespace(get_api_key=lambda: "test-key"),
            opener=opener,
        )
        with self.assertRaises(BillingUncertainTimeoutError) as raised:
            provider.synthesize_speech(
                "A safe test phrase.",
                "Kore",
                model="gemini-3.8-flash-tts",
            )
        self.assertTrue(raised.exception.billing_uncertain)
        self.assertEqual(opener.calls, 1)

    def test_invalid_provider_audio_is_not_reported_as_a_timeout(self):
        provider = GeminiAudioProvider(
            provider_engine=SimpleNamespace(get_api_key=lambda: "test-key"),
        )
        turns = [
            {"speaker_id": "first", "text": "The door is open."},
            {"speaker_id": "second", "text": "Then we should leave."},
        ]
        voices = {"first": "Kore", "second": "Puck"}
        for pcm in (b"", b"\x00"):
            with self.subTest(pcm_length=len(pcm)):
                with (
                    patch.object(provider, "_post_json", return_value={}),
                    patch(
                        "mystery_phone.provider_audio.engine._tts_pcm_from_response",
                        return_value=pcm,
                    ),
                ):
                    for synthesize, args in (
                        (
                            provider.synthesize_speech,
                            ("A safe test phrase.", "Kore"),
                        ),
                        (
                            provider.synthesize_multi_speaker_speech,
                            (turns, voices, "gemini-3.8-flash-tts"),
                        ),
                    ):
                        with self.subTest(synthesizer=synthesize.__name__):
                            with self.assertRaises(
                                BillingUncertainTimeoutError
                            ) as raised:
                                synthesize(*args)
                            self.assertEqual(raised.exception.code, "invalid_audio")
                            self.assertNotIn(
                                "Timed out after",
                                str(raised.exception),
                            )
        with (
            patch.object(
                provider,
                "_open",
                return_value=json.dumps({
                    "output_audio": {"data": ""},
                }).encode("utf-8"),
            ),
            self.assertRaises(BillingUncertainTimeoutError) as raised,
        ):
            provider.generate_music(
                "A safe test music prompt.",
                next(iter(LYRIA_MODELS)),
                3,
            )
        self.assertEqual(raised.exception.code, "invalid_audio")
        self.assertNotIn("Timed out after", str(raised.exception))

    def test_request_timing_callback_errors_do_not_mask_provider_errors(self):
        def timing_callback(*_args, **_kwargs):
            raise OSError("local timing checkpoint could not be written")

        provider = GeminiAudioProvider(
            provider_engine=SimpleNamespace(get_api_key=lambda: "test-key"),
        )
        with (
            patch.object(provider, "_post_json", return_value={}),
            patch(
                "mystery_phone.provider_audio.engine._tts_pcm_from_response",
                return_value=b"",
            ),
            self.assertRaises(BillingUncertainTimeoutError) as raised,
        ):
            provider.synthesize_speech(
                "A safe test phrase.",
                "Kore",
                model="gemini-3.8-flash-tts",
                request_timing_callback=timing_callback,
            )

        self.assertEqual(raised.exception.code, "invalid_audio")
        self.assertTrue(raised.exception.billing_uncertain)

        class RejectedOpener:
            @staticmethod
            def open(request, timeout):
                raise urllib.error.HTTPError(
                    request.full_url,
                    429,
                    "rate limited",
                    {},
                    io.BytesIO(),
                )

        rejected_provider = GeminiAudioProvider(
            provider_engine=SimpleNamespace(get_api_key=lambda: "test-key"),
            opener=RejectedOpener(),
        )
        with self.assertRaises(ProviderAudioError) as raised:
            rejected_provider.synthesize_speech(
                "A safe test phrase.",
                "Kore",
                model="gemini-3.8-flash-tts",
                request_timing_callback=timing_callback,
            )
        self.assertEqual(raised.exception.code, "rate_limited")

    def test_audio_provider_client_enforces_hard_ceiling_before_dispatch(self):
        class CountingProvider:
            def __init__(self):
                self.calls = 0

            def synthesize_speech(self, *args, **kwargs):
                self.calls += 1
                return b"audio"

        provider = CountingProvider()
        client = AudioProviderClient(provider, max_requests=1)
        self.assertEqual(client.synthesize_speech("text", "voice"), b"audio")
        with self.assertRaises(ProviderAudioError) as raised:
            client.generate_music("prompt", "model", 4)
        self.assertEqual(raised.exception.code, "hard_request_limit_reached")
        self.assertEqual(provider.calls, 1)
        self.assertEqual(client.request_count, 1)

    def test_cli_paid_approval_uses_documented_flag_names_and_aliases(self):
        primary = _audio_cli_parser().parse_args([
            "adventure.json",
            "--mode",
            "execute",
            "--enable-provider-execution",
            "--approve-paid-spend",
            "--plan-hash",
            "a" * 64,
            "--max-requests",
            "7",
        ])
        self.assertTrue(primary.approve_paid_spend)
        self.assertEqual(primary.plan_hash, "a" * 64)
        self.assertEqual(primary.max_requests, 7)
        self.assertIsNone(_audio_cli_parser().parse_args(["adventure.json"]).max_requests)
        alias = _audio_cli_parser().parse_args([
            "adventure.json",
            "--confirm-spend",
            "--approved-plan-hash",
            "b" * 64,
            "--hard-request-limit",
            "9",
        ])
        self.assertTrue(alias.approve_paid_spend)
        self.assertEqual(alias.plan_hash, "b" * 64)
        self.assertEqual(alias.max_requests, 9)



    def test_authenticated_storage_visibility_dismissal_and_package_deletion(self):
        data_root = self.root / "storage-api"
        library = audio_library.AudioLibrary(
            data_root / "audio_library",
            low_space_min_bytes=0,
            seed=False,
        )
        store = prepared_adventures.PreparedAdventureStore(
            data_root / "prepared_adventures"
        )
        installed_source = build_fixture_package(
            self.root / "storage-api-installed.zip",
            adventure_id="storage-api-installed",
        )
        store.import_packages([installed_source])
        playable = store.resolve_event("storage-api-installed", 1, "opening")
        archive_file = data_root / "audio_library" / "recordings" / "preserved.wav"
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"archive content stays")
        history = store.history_ledger_path
        preserved = (
            playable.read_bytes(),
            archive_file.read_bytes(),
            history.read_bytes(),
        )

        class EngineStub:
            BASE_DIR = str(data_root)

            @staticmethod
            def _prepared_store(shared_asset_resolver=None):
                return store

        producer = BatchProducer(
            library,
            data_root,
            store=store,
            provider=MockAudioProvider(),
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
            ffmpeg_path=OFFLINE_FFMPEG,
        )
        server = create_server(
            ("127.0.0.1", 0),
            library,
            EngineStub(),
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
            batch_producer=producer,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        ingress = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        base = f"http://127.0.0.1:{server.server_port}{ingress}"

        def request(path, method="GET", body=None, authenticated=True):
            headers = {}
            if authenticated:
                headers["X-Ingress-Path"] = ingress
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

        stale_job_id = "3" * 32
        producer._save_job({
            "job_id": stale_job_id,
            "plan_hash": "f" * 64,
            "adventure_title": "Stale Storage Test",
            "status": "paused",
            "items": [],
            "in_flight": None,
        })
        status, body = request("api/storage/breakdown")
        self.assertEqual(status, 200, body.decode("utf-8"))
        breakdown = json.loads(body)
        self.assertEqual(len(breakdown["categories"]), 9)
        stale_job = next(
            item for item in breakdown["protected_jobs"]
            if item["job_id"] == stale_job_id
        )
        self.assertEqual(stale_job["title"], "Stale Storage Test")
        self.assertTrue(stale_job["can_dismiss"])
        self.assertEqual(
            self._post_json_status(
                request,
                "api/storage/dismiss-job",
                {"kind": "story", "job_id": stale_job_id},
                authenticated=False,
            ),
            403,
        )
        status, body = request(
            "api/storage/dismiss-job",
            "POST",
            json.dumps({
                "kind": "story",
                "job_id": stale_job_id,
            }).encode("utf-8"),
        )
        self.assertEqual(status, 200, body.decode("utf-8"))
        dismissed = json.loads(body)
        self.assertEqual(dismissed["status"], "dismissed")
        self.assertEqual(dismissed["breakdown"]["protected_jobs"], [])

        unimported_source = build_fixture_package(
            self.root / "storage-api-unimported.zip",
            adventure_id="storage-api-unimported",
        )
        unimported_path = producer.packages_root / f"{'4' * 32}.zip"
        shutil.copyfile(unimported_source, unimported_path)
        status, body = request("api/storage/breakdown")
        self.assertEqual(status, 200, body.decode("utf-8"))
        package = next(
            item for item in json.loads(body)["unimported_packages"]
            if item["filename"] == unimported_path.name
        )
        self.assertEqual(
            self._post_json_status(
                request,
                "api/storage/delete-package",
                {
                    "filename": unimported_path.name,
                    "expected_bytes": package["bytes"],
                },
                authenticated=False,
            ),
            403,
        )
        status, body = request(
            "api/storage/delete-package",
            "POST",
            json.dumps({
                "filename": unimported_path.name,
                "expected_bytes": package["bytes"],
            }).encode("utf-8"),
        )
        self.assertEqual(status, 200, body.decode("utf-8"))
        deleted = json.loads(body)
        self.assertEqual(deleted["status"], "deleted")
        self.assertFalse(unimported_path.exists())
        self.assertEqual(deleted["breakdown"]["unimported_packages"], [])
        self.assertEqual(
            (
                playable.read_bytes(),
                archive_file.read_bytes(),
                history.read_bytes(),
            ),
            preserved,
        )

    @staticmethod
    def _post_json_status(request, path, body, *, authenticated):
        return request(
            path,
            "POST",
            json.dumps(body).encode("utf-8"),
            authenticated=authenticated,
        )[0]

    def test_authenticated_management_hooks_plan_job_progress_and_reports(self):
        server_root = self.root / "management"
        api_library = audio_library.AudioLibrary(
            server_root / "audio-library",
            low_space_min_bytes=0,
            seed=False,
        )
        api_store = prepared_adventures.PreparedAdventureStore(
            server_root / "prepared"
        )
        history_fixture = build_fixture_package(
            server_root / "history-fixture.zip",
            adventure_id="management-history-fixture",
        )
        api_store.import_packages([history_fixture])

        class EngineStub:
            BASE_DIR = str(server_root)

            @staticmethod
            def _prepared_store(shared_asset_resolver=None):
                return api_store

        producer = BatchProducer(
            api_library,
            server_root / "batch",
            store=api_store,
            provider=MockAudioProvider(),
            disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
            ffmpeg_path=OFFLINE_FFMPEG,
            options={
                "batch_audio_execution_enabled": True,
                "audio_production_enabled": True,
                "gemini_api_key": "test-provider-key",
            },
        )
        server = create_server(
            ("127.0.0.1", 0),
            api_library,
            EngineStub(),
            {
                "audio_library_management_enabled": True,
                "audio_production_enabled": True,
                "batch_audio_execution_enabled": True,
                "gemini_api_key": "test-provider-key",
            },
            trusted_proxy_ip="127.0.0.1",
            batch_producer=producer,
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        ingress = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        base = f"http://127.0.0.1:{server.server_port}{ingress}"

        def request(
            path,
            method="GET",
            body=None,
            authenticated=True,
            extra_headers=None,
        ):
            headers = dict(extra_headers or {})
            if authenticated:
                headers["X-Ingress-Path"] = ingress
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
            status, _ = request("api/batch-production/jobs", authenticated=False)
            self.assertEqual(status, 403)
            status, _ = request(
                f"api/batch-production/jobs/{'5' * 32}/import",
                "POST",
                authenticated=False,
            )
            self.assertEqual(status, 403)
            status, body = request("api/batch-production/latest")
            self.assertEqual(status, 200)
            self.assertIsNone(json.loads(body)["job"])
            status, _ = request(
                "api/prepared-adventures/history-export.json",
                authenticated=False,
            )
            self.assertEqual(status, 403)
            status, _ = request(
                "api/storage/breakdown",
                authenticated=False,
            )
            self.assertEqual(status, 403)
            status, body = request("api/storage/breakdown")
            self.assertEqual(status, 200)
            storage = json.loads(body)
            self.assertIn("total_bytes", storage)
            self.assertEqual(len(storage["categories"]), 9)
            status, _ = request(
                "api/storage/cleanup",
                "POST",
                json.dumps({
                    "action": "unused_masters",
                    "expected_reclaimable_bytes": 0,
                }).encode("utf-8"),
                authenticated=False,
            )
            self.assertEqual(status, 403)
            status, body = request("api/prepared-adventures/history-export.json")
            self.assertEqual(status, 200)
            history = json.loads(body)
            fixture = next(
                item for item in history
                if item["adventure_id"] == "management-history-fixture"
            )
            self.assertTrue({
                "adventure_id",
                "revision",
                "title",
                "theme_id",
                "difficulty",
                "imported_at",
                "played_at",
                "removed_from_library",
                "voices",
                "puzzle_families",
                "codes_used",
            } - {"codes_used"} <= set(fixture))
            self.assertNotIn("codes_used", fixture)
            self.assertNotIn("answer", body.decode("utf-8"))
            status, _ = request(
                "api/batch-production/jobs/not-a-job/import",
                "POST",
            )
            self.assertEqual(status, 400)
            status, _ = request(
                f"api/batch-production/jobs/{'5' * 32}/import",
                "POST",
            )
            self.assertEqual(status, 404)
            status, body = request(
                "api/batch-production/plan",
                "POST",
                json.dumps({"adventure": self.adventure}).encode("utf-8"),
            )
            self.assertEqual(status, 200)
            plan = json.loads(body)
            self.assertEqual(plan["event_count"], 27)
            timeout_job_id = "e" * 32
            descriptor = producer._load_plan(plan["plan_hash"])
            producer._save_job({
                "job_id": timeout_job_id,
                "plan_hash": plan["plan_hash"],
                "mode": "execute",
                "status": "billing_uncertain",
                "stage": "billing_uncertain",
                "completed_items": 0,
                "total_items": producer._item_count(descriptor),
                "failures": [{
                    "code": "billing_uncertain_timeout",
                    "stage": "provider_request",
                    "message": "A private story answer 2846 must not be exposed.",
                }],
            })
            status, body = request(
                f"api/batch-production/jobs/{timeout_job_id}/progress"
            )
            self.assertEqual(status, 200)
            timeout_progress = json.loads(body)
            self.assertEqual(
                timeout_progress["failure_summary"],
                "The provider request timed out before its result could be confirmed. "
                "It may have been billed. Do not repeat it; check provider billing "
                "before starting a new plan.",
            )
            self.assertEqual(
                timeout_progress["adventure_title"],
                self.adventure["metadata"]["title"],
            )
            self.assertEqual(
                timeout_progress["remaining_items"],
                timeout_progress["remaining_speech_items"]
                + timeout_progress["remaining_music_items"],
            )
            self.assertNotIn("2846", body.decode("utf-8"))
            status, body = request(
                f"api/batch-production/jobs/{timeout_job_id}/continue-verification"
            )
            self.assertEqual(status, 200)
            verification = json.loads(body)
            self.assertEqual(verification["verified_clips"], 0)
            self.assertEqual(
                verification["remaining_requests"],
                plan["request_count"],
            )
            self.assertTrue(verification["billing_may_have_occurred"])
            self.assertEqual(
                verification["maximum_request_limit"],
                batch_producer.MAX_PROVIDER_REQUESTS,
            )
            continue_body = {
                "verification_token": verification["verification_token"],
                "confirm_continue": True,
                "confirm_spend": True,
                "approved_plan_hash": plan["plan_hash"],
                "hard_request_limit": verification["minimum_request_limit"],
            }
            stale_body = {
                **continue_body,
                "verification_token": "0" * 64,
            }
            status, body = request(
                f"api/batch-production/jobs/{timeout_job_id}/continue",
                "POST",
                json.dumps(stale_body).encode("utf-8"),
            )
            self.assertEqual(status, 409)
            self.assertEqual(
                json.loads(body)["code"],
                "continue_verification_stale",
            )
            producer._worker = SimpleNamespace(is_alive=lambda: True)
            status, body = request(
                f"api/batch-production/jobs/{timeout_job_id}/continue",
                "POST",
                json.dumps(continue_body).encode("utf-8"),
            )
            self.assertEqual(status, 409)
            self.assertEqual(json.loads(body)["code"], "worker_busy")
            producer._worker = None
            server.options["batch_audio_execution_enabled"] = False
            status, body = request(
                f"api/batch-production/jobs/{timeout_job_id}/continue",
                "POST",
                json.dumps(continue_body).encode("utf-8"),
            )
            self.assertEqual(status, 409)
            self.assertEqual(
                json.loads(body)["code"],
                "provider_execution_disabled",
            )
            server.options["batch_audio_execution_enabled"] = True
            paid_request = json.dumps({
                "plan_hash": plan["plan_hash"],
                "mode": "execute",
                "approve_paid_spend": True,
                "max_provider_requests": plan["request_count"],
            }).encode("utf-8")
            for name, value in (
                ("batch_audio_execution_enabled", False),
                ("audio_production_enabled", False),
                ("gemini_api_key", " "),
                ("silent_test_mode", True),
            ):
                with self.subTest(prerequisite=name):
                    previous = server.options.get(name)
                    server.options[name] = value
                    status, body = request(
                        "api/batch-production/jobs",
                        "POST",
                        paid_request,
                    )
                    self.assertEqual(status, 400)
                    self.assertEqual(
                        json.loads(body)["code"],
                        "provider_execution_disabled",
                    )
                    server.options[name] = previous
            status, body = request(
                "api/batch-production/plans/"
                + plan["plan_hash"]
                + "/report"
            )
            self.assertEqual(status, 200)
            self.assertNotIn(b"2846", body)
            status, body = request(
                "api/batch-production/jobs",
                "POST",
                json.dumps({
                    "plan_hash": plan["plan_hash"],
                    "mode": "mock",
                    "approve_paid_spend": False,
                    "max_requests": 0,
                }).encode("utf-8"),
            )
            self.assertEqual(status, 202)
            job = json.loads(body)
            deadline = time.monotonic() + 30
            progress = None
            while time.monotonic() < deadline:
                status, body = request(
                    f"api/batch-production/jobs/{job['job_id']}/progress"
                )
                progress = json.loads(body)
                if progress["status"] in {
                    "completed", "needs_review", "failed", "billing_uncertain"
                }:
                    break
                time.sleep(0.05)
            failure_report = producer.get_report(job["job_id"])
            self.assertEqual(
                progress["status"],
                "completed",
                failure_report.decode("utf-8", "replace")
                if failure_report
                else "No job report was saved.",
            )
            status, report = request(
                f"api/batch-production/jobs/{job['job_id']}/report"
            )
            self.assertEqual(status, 200)
            self.assertNotIn(b"2846", report)
            package_request = urllib.request.Request(
                base + f"api/batch-production/jobs/{job['job_id']}/package",
                headers={"X-Ingress-Path": ingress},
            )
            with urllib.request.urlopen(package_request, timeout=5) as response:
                status = response.status
                content_length = response.headers.get("Content-Length")
                package = response.read()
            self.assertEqual(status, 200)
            self.assertTrue(package.startswith(b"PK"))
            self.assertEqual(content_length, str(len(package)))
            status, review_report = request(
                f"api/batch-production/jobs/{job['job_id']}/production-review-report"
            )
            self.assertEqual(status, 200)
            self.assertEqual(
                json.loads(review_report)["outcome"],
                "ready_for_import",
            )
            phrase = self._phrase_spec(
                slug="api-greeting",
                title="Api Greeting",
                spoken_text="Good evening. I will connect your call.",
            )
            character_phrase = self._phrase_spec(
                slug="api-character-greeting",
                title="Api Character Greeting",
                role="character",
                character_id="mara_vale",
                voice_id="Achernar",
                spoken_text="The lantern is still burning.",
            )
            status, phrase_plan_body = request(
                "api/batch-production/phrase-batches/plan",
                "POST",
                json.dumps({
                    "phrases": [phrase, character_phrase],
                }).encode("utf-8"),
            )
            self.assertEqual(status, 200, phrase_plan_body.decode("utf-8"))
            phrase_plan = json.loads(phrase_plan_body)
            self.assertEqual(phrase_plan["request_count"], 2)
            self.assertTrue(phrase_plan["network_free"])
            status, phrase_plan_report = request(
                "api/batch-production/phrase-batches/plans/"
                f"{phrase_plan['plan_hash']}/report"
            )
            self.assertEqual(status, 200)
            self.assertIn(b"Network requests made: 0", phrase_plan_report)

            phrase_job_request = json.dumps({
                "plan_hash": phrase_plan["plan_hash"],
                "approve_paid_spend": True,
                "max_provider_requests": 2,
            }).encode("utf-8")
            server.options["batch_audio_execution_enabled"] = False
            status, disabled_body = request(
                "api/batch-production/phrase-batches/jobs",
                "POST",
                phrase_job_request,
            )
            self.assertEqual(status, 409)
            self.assertEqual(
                json.loads(disabled_body)["code"],
                "provider_execution_disabled",
            )
            server.options["batch_audio_execution_enabled"] = True
            phrase_provider = GeminiAudioProvider()
            producer.execute_provider_factory = lambda: phrase_provider
            with patch.object(
                phrase_provider,
                "synthesize_speech",
                return_value=_test_speech_pcm(),
            ):
                status, phrase_job_body = request(
                    "api/batch-production/phrase-batches/jobs",
                    "POST",
                    phrase_job_request,
                )
                self.assertEqual(status, 202)
                phrase_job = self._wait_phrase_batch(
                    json.loads(phrase_job_body)["job_id"],
                    producer=producer,
                )
            status, phrase_status_body = request(
                "api/batch-production/phrase-batches/jobs/"
                f"{phrase_job['job_id']}"
            )
            self.assertEqual(status, 200)
            phrase_status = json.loads(phrase_status_body)
            self.assertEqual(phrase_status["status"], "completed")
            self.assertEqual(len(phrase_status["items"]), 2)
            phrase_item = next(
                item
                for item in phrase_status["items"]
                if item["role"] == "operator"
            )
            character_item = next(
                item
                for item in phrase_status["items"]
                if item["role"] == "character"
            )
            self.assertTrue(phrase_item["audio_endpoint"])
            self.assertTrue(phrase_item["disable_endpoint"])
            status, phrase_audio = request(phrase_item["audio_endpoint"])
            self.assertEqual(status, 200)
            self.assertTrue(phrase_audio.startswith(b"RIFF"))
            status, phrase_report = request(phrase_status["report_endpoint"])
            self.assertEqual(status, 200)
            self.assertIn(b"Outcome: COMPLETED", phrase_report)
            status, phrase_jobs_body = request(
                "api/batch-production/phrase-batches/jobs"
            )
            self.assertEqual(status, 200)
            self.assertTrue(any(
                saved["job_id"] == phrase_job["job_id"]
                for saved in json.loads(phrase_jobs_body)
            ))

            status, accepted_body = request(
                f"api/batch-production/phrase-batches/jobs/"
                f"{phrase_job['job_id']}/review",
                "POST",
                json.dumps({
                    "action": "accept",
                    "asset_ids": [
                        phrase_item["asset_id"],
                        character_item["asset_id"],
                    ],
                    "expected_metadata_revisions": {
                        phrase_item["asset_id"]: phrase_item["metadata_revision"],
                        character_item["asset_id"]: character_item[
                            "metadata_revision"
                        ],
                    },
                }).encode("utf-8"),
            )
            self.assertEqual(status, 200, accepted_body.decode("utf-8"))
            accepted = json.loads(accepted_body)
            self.assertEqual(accepted["completed"], 2)
            self.assertIn(
                phrase_item["asset_id"],
                accepted["job"]["dismissed_review_asset_ids"],
            )
            self.assertIn(
                character_item["asset_id"],
                accepted["job"]["dismissed_review_asset_ids"],
            )
            self.assertTrue(
                api_library.get_asset(phrase_item["asset_id"])["enabled"]
            )
            self.assertTrue(
                api_library.get_asset(character_item["asset_id"])["enabled"]
            )

            status, disabled_review_body = request(
                f"api/batch-production/phrase-batches/jobs/"
                f"{phrase_job['job_id']}/review",
                "POST",
                json.dumps({
                    "action": "disable",
                    "asset_ids": [character_item["asset_id"]],
                    "expected_metadata_revisions": {
                        character_item["asset_id"]: character_item[
                            "metadata_revision"
                        ],
                    },
                }).encode("utf-8"),
            )
            self.assertEqual(
                status,
                200,
                disabled_review_body.decode("utf-8"),
            )
            disabled_review = json.loads(disabled_review_body)
            self.assertEqual(disabled_review["completed"], 1)
            self.assertIn(
                character_item["asset_id"],
                disabled_review["job"]["dismissed_review_asset_ids"],
            )
            self.assertFalse(
                api_library.get_asset(character_item["asset_id"])["enabled"]
            )

            status, disabled_phrase = request(
                phrase_item["disable_endpoint"],
                "POST",
                b"{}",
                extra_headers={
                    "If-Match": f'"{phrase_item["metadata_revision"]}"',
                },
            )
            self.assertEqual(status, 200)
            self.assertFalse(json.loads(disabled_phrase)["enabled"])
            refreshed_phrase_job = producer.get_phrase_batch_job(
                phrase_job["job_id"]
            )
            self.assertFalse(refreshed_phrase_job["items"][0]["enabled"])
            status, import_report = request(
                f"api/batch-production/jobs/{job['job_id']}/import-report"
            )
            self.assertEqual(status, 200)
            self.assertIn(b"Playback readiness: ready", import_report)
            status, _ = request(
                "api/batch-production/latest",
                authenticated=False,
            )
            self.assertEqual(status, 403)

            producer = BatchProducer(
                api_library,
                server_root / "batch",
                store=api_store,
                provider=MockAudioProvider(),
                disk_usage=lambda _path: SimpleNamespace(free=3 * 1024**3),
                ffmpeg_path=OFFLINE_FFMPEG,
            )
            server.batch_producer = producer
            status, latest_response = request("api/batch-production/latest")
            self.assertEqual(status, 200)
            latest = json.loads(latest_response)["job"]
            self.assertEqual(latest["job_id"], job["job_id"])
            self.assertEqual(latest["import_status"], "ready")
            self.assertEqual(latest["paths"]["import_status"], "ready")
            self.assertTrue(latest["report_endpoint"].endswith("/report"))
            self.assertTrue(latest["import_report_endpoint"].endswith("/import-report"))
            self.assertTrue(latest["review_report_endpoint"].endswith("/production-review-report"))
            self.assertTrue(latest["package_endpoint"].endswith("/package"))

            review_id = "3" * 32
            failed_id = "4" * 32
            review_summary = (
                "Package import needs review before this revision can be made available."
            )
            now = time.time()
            self._write_recent_job(
                producer,
                job_id=review_id,
                status="needs_review",
                updated_at=now - 10,
                completed_items=41,
                import_status="needs_review",
                import_summary=review_summary,
            )
            self._write_recent_job(
                producer,
                job_id=failed_id,
                status="failed",
                updated_at=now,
                completed_items=0,
            )
            status, response_body = request("api/batch-production/latest")
            self.assertEqual(status, 200)
            response = json.loads(response_body)
            self.assertEqual(response["job"]["job_id"], failed_id)
            recent_ids = [saved["job_id"] for saved in response["recent_jobs"]]
            self.assertLess(recent_ids.index(failed_id), recent_ids.index(review_id))
            saved_review = next(
                saved
                for saved in response["recent_jobs"]
                if saved["job_id"] == review_id
            )
            self.assertEqual(saved_review["status"], "needs_review")
            self.assertEqual(saved_review["completed_items"], 41)
            self.assertEqual(saved_review["total_items"], 41)
            self.assertEqual(saved_review["import_summary"], review_summary)
            self.assertTrue(
                saved_review["import_report_endpoint"].endswith("/import-report")
            )
            self.assertTrue(saved_review["package_endpoint"].endswith("/package"))
            status, import_report = request(saved_review["import_report_endpoint"])
            self.assertEqual(status, 200)
            self.assertIn(b"Safe test import report.", import_report)
            status, _ = request(
                f"api/batch-production/jobs/{failed_id}/import",
                "POST",
            )
            self.assertEqual(status, 404)
            status, prepared_package = request(saved_review["package_endpoint"])
            self.assertEqual(status, 200)
            self.assertTrue(prepared_package.startswith(b"PK"))
            (producer.reports_root / f"import-{review_id}.txt").unlink()
            with patch.object(
                producer,
                "_import_package",
                wraps=producer._import_package,
            ) as import_saved_package:
                status, imported_response = request(
                    f"api/batch-production/jobs/{review_id}/import",
                    "POST",
                )
            self.assertEqual(status, 200)
            import_saved_package.assert_called_once_with(
                producer.packages_root / f"{review_id}.zip"
            )
            imported_job = json.loads(imported_response)["job"]
            self.assertEqual(imported_job["job_id"], review_id)
            self.assertEqual(imported_job["status"], "needs_review")
            self.assertEqual(imported_job["import_status"], "not_ready")
            self.assertEqual(
                imported_job["paths"]["import_status"],
                "not_ready",
            )
            self.assertTrue(imported_job["import_summary"])
            self.assertTrue(
                imported_job["import_report_endpoint"].endswith(
                    f"{review_id}/import-report"
                )
            )
            self.assertTrue(
                (producer.reports_root / f"import-{review_id}.txt").is_file()
            )
            status, regenerated_report = request(
                imported_job["import_report_endpoint"]
            )
            self.assertEqual(status, 200)
            self.assertNotIn(b"Safe test import report.", regenerated_report)

            provider = GeminiAudioProvider()
            with (
                patch.object(
                    provider,
                    "synthesize_speech",
                    return_value=_test_speech_pcm(),
                ),
                patch.object(provider, "generate_music", return_value=_test_wav()),
                patch.object(producer, "tts_request_interval_seconds", 0),
            ):
                producer.execute_provider_factory = lambda: provider
                status, body = request(
                    "api/batch-production/jobs", "POST", paid_request
                )
                self.assertEqual(status, 202)
                simulated = json.loads(body)
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    status, body = request(
                        f"api/batch-production/jobs/{simulated['job_id']}/progress"
                    )
                    self.assertEqual(
                        status, 200,
                        f"Progress request returned HTTP {status}: {body.decode('utf-8', 'replace')}",
                    )
                    progress = json.loads(body)
                    if progress["status"] in {
                        "completed", "needs_review", "failed", "billing_uncertain"
                    }:
                        break
                    time.sleep(0.05)
                failure_report = producer.get_report(simulated["job_id"])
                self.assertEqual(
                    progress["status"],
                    "completed",
                    failure_report.decode("utf-8", "replace")
                    if failure_report
                    else "No job report was saved.",
                )
                self.assertEqual(
                    progress["requests_started"],
                    plan["request_count"],
                )
                self.assertEqual(
                    progress["completed_items"],
                    progress["total_items"],
                )
                stored = producer._load_job(simulated["job_id"])
                stored["status"] = "paused"
                stored["stage"] = "paused"
                producer._save_job(stored)
                status, body = request(
                    f"api/batch-production/jobs/{simulated['job_id']}/resume",
                    "POST",
                    json.dumps({
                        "plan_hash": plan["plan_hash"],
                        "approve_paid_spend": True,
                        "max_provider_requests": plan["request_count"] - 1,
                    }).encode("utf-8"),
                )
                self.assertEqual(status, 409)
                response = json.loads(body)
                self.assertEqual(response["code"], "spend_approval_required")
                self.assertIn(
                    f"{plan['request_count']} already used + 0 remaining "
                    f"= {plan['request_count']}",
                    response["error"],
                )
                server.options["batch_audio_execution_enabled"] = False
                status, body = request(
                    f"api/batch-production/jobs/{simulated['job_id']}/resume",
                    "POST",
                    json.dumps({
                        "plan_hash": plan["plan_hash"],
                        "approve_paid_spend": True,
                        "max_provider_requests": plan["request_count"],
                    }).encode("utf-8"),
                )
                self.assertEqual(status, 409)
                self.assertEqual(
                    json.loads(body)["code"],
                    "provider_execution_disabled",
                )
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

    def test_structured_voice_phrase_metadata_exports_and_skips_enabled_duplicates(self):
        phrase = self._phrase_spec(
            slug="staff-opening",
            title="Staff Opening",
            spoken_text="Good evening. Please hold the line.",
        )
        plan = self.producer.create_phrase_plan([phrase])
        self.assertTrue(plan["network_free"])
        self.assertEqual(plan["provider_calls"], 0)
        self.assertEqual(plan["request_count"], 1)
        descriptor = json.loads(
            (self.producer.phrase_plans_root / f"{plan['plan_hash']}.json")
            .read_text(encoding="utf-8")
        )
        item = descriptor["items"][0]
        self.assertEqual(item["asset_id"], "operator.opening.generic.staff-opening")
        self.assertEqual(item["tts_model"], "gemini-3.8-flash-tts")
        self.assertIn("1930s/1940s British GPO", item["performance_direction"])

        saved = self.library.add_reusable_voice_phrase(
            item["asset_id"],
            _pcm_to_wav(_test_speech_pcm()),
            f"{item['asset_id']}.wav",
            item["metadata"],
        )
        self.assertEqual(saved["phrase_slot"], "opening")
        self.assertEqual(saved["theme_scope"], "generic")
        self.assertEqual(saved["role"], "operator")
        self.assertEqual(saved["character_id"], "operator")
        self.assertEqual(saved["voice_id"], "Kore")
        self.assertEqual(saved["spoken_text"], phrase["spoken_text"])
        self.assertEqual(
            saved["technical_metadata"]["approval_status"],
            "approved",
        )
        self.assertTrue(saved["enabled"])

        hot_phrase = self._phrase_spec(
            slug="hot-clean-greeting",
            title="Hot Clean Greeting",
            spoken_text="Please lower the receiver before the next connection.",
        )
        hot_plan = self.producer.create_phrase_plan([hot_phrase])
        hot_descriptor = json.loads(
            (
                self.producer.phrase_plans_root
                / f"{hot_plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        hot_item = hot_descriptor["items"][0]
        hot_master = _test_wav(amplitude=32700)
        original_quality = self.library.validate_audio_candidate(
            hot_master, f"{hot_item['asset_id']}.wav"
        )["quality"]
        self.assertEqual(original_quality["status"], "high_level_review")
        calibrated = self.library.add_reusable_voice_phrase(
            hot_item["asset_id"],
            hot_master,
            f"{hot_item['asset_id']}.wav",
            hot_item["metadata"],
        )
        self.assertEqual(
            calibrated["technical_metadata"]["approval_status"],
            "approved",
        )
        self.assertTrue(calibrated["enabled"])
        calibrated_technical = calibrated["technical_metadata"]
        self.assertLess(calibrated_technical["telephone_gain_db"], 0)
        calibrated_quality = calibrated_technical["quality"]
        self.assertEqual(calibrated_quality["status"], "valid")
        self.assertGreaterEqual(calibrated_quality["peak_dbfs"], -54.19)
        self.assertLess(calibrated_quality["peak_dbfs"], -0.46)
        self.assertGreaterEqual(calibrated_quality["rms_dbfs"], -66.23)
        self.assertLess(calibrated_quality["rms_dbfs"], -6.23)
        self.assertLessEqual(calibrated_quality["clipped_fraction"], 0.001)
        self.assertEqual(
            self.library._safe_path(calibrated["file_reference"]).read_bytes(),
            hot_master,
        )

        duplicate = self.producer.create_phrase_plan([phrase])
        self.assertEqual(duplicate["request_count"], 0)
        self.assertEqual(duplicate["skipped_count"], 1)
        self.assertEqual(duplicate["items"][0]["status"], "skip_existing")

        archive_server = SimpleNamespace(
            library=self.library,
            lyria_presets=SimpleNamespace(_usage_counts=lambda: {}),
        )
        archive_handler = SimpleNamespace(server=archive_server)
        catalogue = json.loads(
            AudioLibraryManagementHandler._catalogue_export(
                archive_handler
            )
        )
        exported = next(
            item
            for item in catalogue["recordings"]
            if item["asset_id"] == saved["id"]
        )
        for field in (
            "phrase_slot",
            "theme_scope",
            "role",
            "character_id",
            "voice_id",
            "tts_model",
            "spoken_text",
            "performance_direction",
        ):
            self.assertEqual(exported[field], saved[field])
        plan_report = self.producer.get_phrase_plan_report(
            plan["plan_hash"]
        ).decode("utf-8")
        self.assertNotIn(phrase["spoken_text"], plan_report)

    def test_clean_hot_master_with_one_telephone_overshoot_sample_auto_approves(self):
        phrase = self._phrase_spec(
            slug="single-overshoot-clean-master",
            title="Single Overshoot Clean Master",
            spoken_text="Please hold while I connect your call.",
        )
        plan = self.producer.create_phrase_plan([phrase])
        descriptor = json.loads(
            (
                self.producer.phrase_plans_root / f"{plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        item = descriptor["items"][0]
        hot_master = _test_wav(amplitude=32700, frames=24000)
        self.assertEqual(
            self.library._pcm16_clipped_fraction(
                hot_master,
                f"{item['asset_id']}.wav",
            ),
            0.0,
        )
        inspect_telephone = self.library._inspect_telephone
        inspections = 0

        def report_single_preview_overshoot(path):
            nonlocal inspections
            quality = inspect_telephone(path)
            inspections += 1
            if inspections == 1:
                self.assertEqual(quality["status"], "high_level_review")
                quality = dict(quality)
                quality["clipped_fraction"] = round(
                    1 / quality["sample_count"],
                    6,
                )
                self.assertLessEqual(quality["clipped_fraction"], 0.001)
            return quality

        with patch.object(
            self.library,
            "_inspect_telephone",
            side_effect=report_single_preview_overshoot,
        ):
            calibrated = self.library.add_reusable_voice_phrase(
                item["asset_id"],
                hot_master,
                f"{item['asset_id']}.wav",
                item["metadata"],
            )

        self.assertEqual(inspections, 2)
        self.assertLess(calibrated["technical_metadata"]["telephone_gain_db"], 0)
        self.assertEqual(
            calibrated["technical_metadata"]["quality"]["status"],
            "valid",
        )
        self.assertLessEqual(
            calibrated["technical_metadata"]["quality"]["clipped_fraction"],
            0.001,
        )
        self.assertEqual(
            calibrated["technical_metadata"]["quality"]["source_clipped_fraction"],
            0.0,
        )
        self.assertEqual(
            calibrated["technical_metadata"]["approval_status"],
            "approved",
        )
        self.assertTrue(calibrated["enabled"])

    def test_public_phrase_job_marks_deleted_recordings_without_breaking_load(self):
        phrase = self._phrase_spec(
            slug="deleted-review-phrase",
            title="Deleted Review Phrase",
            spoken_text="A phrase removed from the Sound Archive.",
        )
        plan = self.producer.create_phrase_plan([phrase])
        descriptor = json.loads(
            (
                self.producer.phrase_plans_root / f"{plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        plan_item = descriptor["items"][0]
        asset = self.library.add_reusable_voice_phrase(
            plan_item["asset_id"],
            _pcm_to_wav(_test_speech_pcm()),
            f"{plan_item['asset_id']}.wav",
            plan_item["metadata"],
        )
        self.library.delete_asset(asset["id"], asset["revision"])

        job_id = "33333333333333333333333333333333"
        self.producer._save_phrase_batch_job({
            "job_id": job_id,
            "plan_hash": plan["plan_hash"],
            "status": "needs_review",
            "dismissed_review_asset_ids": [],
            "items": [{
                "title": phrase["title"],
                "asset_id": asset["id"],
                "revision": asset["revision"],
                "metadata_revision": asset["metadata_revision"],
                "status": "needs_review",
            }],
        })
        public_job = self.producer.get_phrase_batch_job(job_id)

        removed = public_job["items"][0]
        self.assertEqual(removed["status"], "deleted")
        self.assertEqual(removed["approval_status"], "deleted")
        self.assertFalse(removed["enabled"])
        self.assertIsNone(removed["metadata_revision"])
        self.assertNotIn("audio_endpoint", removed)
        self.assertNotIn("disable_endpoint", removed)
        dismissal = self.producer.review_phrase_batch_assets(
            job_id,
            [asset["id"]],
            action="dismiss_deleted",
        )
        self.assertEqual(dismissal["completed"], 1)
        self.assertIn(asset["id"], dismissal["job"]["dismissed_review_asset_ids"])
        self.assertIn(
            asset["id"],
            self.producer._load_phrase_batch_job(job_id)[
                "dismissed_review_asset_ids"
            ],
        )

    def test_public_phrase_job_requires_revision_only_for_existing_review_asset(self):
        phrase = self._phrase_spec(
            slug="missing-review-revision",
            title="Missing Review Revision",
            spoken_text="An existing review phrase.",
        )
        plan = self.producer.create_phrase_plan([phrase])
        descriptor = json.loads(
            (
                self.producer.phrase_plans_root / f"{plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        plan_item = descriptor["items"][0]
        asset = self.library.add_reusable_voice_phrase(
            plan_item["asset_id"],
            _pcm_to_wav(_test_speech_pcm()),
            f"{plan_item['asset_id']}.wav",
            plan_item["metadata"],
        )
        invalid_asset = dict(asset, metadata_revision=None)

        with patch.object(self.library, "get_asset", return_value=invalid_asset):
            with self.assertRaises(BatchProductionError) as missing_revision:
                self.producer._public_phrase_batch_job({
                    "job_id": "44444444444444444444444444444444",
                    "status": "needs_review",
                    "items": [{
                        "asset_id": asset["id"],
                        "revision": asset["revision"],
                        "status": "needs_review",
                    }],
                })
        self.assertEqual(
            missing_revision.exception.code,
            "phrase_review_revision_unavailable",
        )

    def test_public_phrase_job_syncs_approved_live_archive_state(self):
        phrase = self._phrase_spec(
            slug="approved-live-review-phrase",
            title="Approved Live Review Phrase",
            spoken_text="A review phrase approved in the Sound Archive.",
        )
        plan = self.producer.create_phrase_plan([phrase])
        descriptor = json.loads(
            (
                self.producer.phrase_plans_root / f"{plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        plan_item = descriptor["items"][0]
        asset = self.library.add_recording(
            plan_item["asset_id"],
            _test_wav(amplitude=32700),
            f"{plan_item['asset_id']}.wav",
            plan_item["metadata"],
        )
        self.assertEqual(
            asset["technical_metadata"]["approval_status"],
            "needs_review",
        )
        self.assertFalse(asset["enabled"])
        approved = self.library.approve_asset(
            asset["id"],
            expected_metadata_revision=asset["metadata_revision"],
        )
        self.assertEqual(approved["technical_metadata"]["approval_status"], "approved")
        self.assertTrue(approved["enabled"])

        public_job = self.producer._public_phrase_batch_job({
            "job_id": "55555555555555555555555555555555",
            "status": "needs_review",
            "items": [{
                "asset_id": asset["id"],
                "revision": asset["revision"],
                "metadata_revision": asset["metadata_revision"],
                "status": "needs_review",
                "approval_status": "needs_review",
                "enabled": False,
            }],
        })

        live_item = public_job["items"][0]
        self.assertEqual(live_item["status"], "completed")
        self.assertEqual(live_item["approval_status"], "approved")
        self.assertTrue(live_item["enabled"])
        self.assertTrue(live_item["disable_endpoint"])

    def test_phrase_calibration_keeps_clipped_silent_and_unplayable_audio_blocked(self):
        phrase = self._phrase_spec(
            slug="damaged-calibration-source",
            title="Damaged Calibration Source",
            spoken_text="A controlled fixture phrase.",
        )
        plan = self.producer.create_phrase_plan([phrase])
        descriptor = json.loads(
            (
                self.producer.phrase_plans_root / f"{plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        item = descriptor["items"][0]
        clipped = self.library.add_reusable_voice_phrase(
            item["asset_id"],
            _clipped_test_wav(),
            f"{item['asset_id']}.wav",
            item["metadata"],
        )
        clipped_quality = clipped["technical_metadata"]["quality"]
        self.assertEqual(
            clipped["technical_metadata"]["approval_status"],
            "needs_review",
        )
        self.assertFalse(clipped["enabled"])
        self.assertGreater(clipped_quality["source_clipped_fraction"], 0.001)
        self.assertIn(clipped_quality["status"], {"clipping", "clipping_review"})
        with self.assertRaises(audio_library.AudioQualityError):
            self.library.approve_asset(
                clipped["id"],
                expected_metadata_revision=clipped["metadata_revision"],
            )

        recovered = self.library.replace_reusable_voice_phrase(
            clipped["id"],
            _test_wav(amplitude=32700),
            f"{item['asset_id']}.wav",
            clipped["metadata_revision"],
            item["metadata"],
        )
        self.assertEqual(
            recovered["technical_metadata"]["approval_status"],
            "approved",
        )
        self.assertEqual(recovered["technical_metadata"]["quality"]["status"], "valid")
        self.assertLess(recovered["technical_metadata"]["telephone_gain_db"], 0)

        silent_phrase = self._phrase_spec(
            slug="silent-calibration-source",
            title="Silent Calibration Source",
            spoken_text="A silent fixture phrase.",
        )
        silent_plan = self.producer.create_phrase_plan([silent_phrase])
        silent_descriptor = json.loads(
            (
                self.producer.phrase_plans_root
                / f"{silent_plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        silent_item = silent_descriptor["items"][0]
        silent = self.library.add_reusable_voice_phrase(
            silent_item["asset_id"],
            _test_wav(amplitude=0),
            f"{silent_item['asset_id']}.wav",
            silent_item["metadata"],
        )
        self.assertEqual(
            silent["technical_metadata"]["approval_status"],
            "needs_review",
        )
        self.assertFalse(silent["enabled"])
        self.assertEqual(
            silent["technical_metadata"]["quality"]["status"],
            "silent_or_near_silent",
        )

        invalid_phrase = self._phrase_spec(
            slug="unplayable-calibration-source",
            title="Unplayable Calibration Source",
            spoken_text="An invalid fixture phrase.",
        )
        invalid_plan = self.producer.create_phrase_plan([invalid_phrase])
        invalid_descriptor = json.loads(
            (
                self.producer.phrase_plans_root
                / f"{invalid_plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        invalid_item = invalid_descriptor["items"][0]
        with self.assertRaises(audio_library.AudioLibraryError):
            self.library.add_reusable_voice_phrase(
                invalid_item["asset_id"],
                b"not a playable WAV",
                f"{invalid_item['asset_id']}.wav",
                invalid_item["metadata"],
            )
        self.assertIsNone(self.library.get_asset(invalid_item["asset_id"]))

    def test_phrase_calibration_accepts_whispers_barks_and_shrill_dynamic_takes(self):
        sample_rate = 24000

        def dynamic_acting_wav():
            samples = []
            for amplitude, frequency in (
                (200, 440),
                (32000, 440),
                (12000, 2800),
            ):
                frames = sample_rate * 2 // 5
                samples.extend(
                    int(
                        amplitude
                        * math.sin(2 * math.pi * frequency * index / sample_rate)
                    )
                    for index in range(frames)
                )
            stream = io.BytesIO()
            with wave.open(stream, "wb") as target:
                target.setnchannels(1)
                target.setsampwidth(2)
                target.setframerate(sample_rate)
                target.writeframes(struct.pack(f"<{len(samples)}h", *samples))
            return stream.getvalue()

        takes = (
            ("quiet-whisper", _test_wav(amplitude=200)),
            ("loud-bark", _test_wav(amplitude=32000)),
            ("shrill-comic-voice", dynamic_acting_wav()),
        )
        for slug, source in takes:
            with self.subTest(slug=slug):
                phrase = self._phrase_spec(
                    slug=slug,
                    title=slug.replace("-", " ").title(),
                    role="character",
                    character_id=f"mara_{slug.replace('-', '_')}",
                    voice_id="Achernar",
                    spoken_text="A controlled expressive test line.",
                    performance_direction=(
                        "Voice Profile:\n"
                        "Use the specified regional accent and full vocal texture.\n"
                        "Delivery & Pacing:\n"
                        "Keep quiet phrases quiet and let the bark stay forceful."
                    ),
                )
                plan = self.producer.create_phrase_plan([phrase])
                descriptor = json.loads(
                    (
                        self.producer.phrase_plans_root
                        / f"{plan['plan_hash']}.json"
                    ).read_text(encoding="utf-8")
                )
                item = descriptor["items"][0]
                saved = self.library.add_reusable_voice_phrase(
                    item["asset_id"],
                    source,
                    f"{item['asset_id']}.wav",
                    item["metadata"],
                )
                technical = saved["technical_metadata"]
                self.assertEqual(technical["approval_status"], "approved")
                self.assertTrue(saved["enabled"])
                self.assertEqual(technical["quality"]["status"], "valid")
                self.assertLessEqual(
                    technical["quality"]["clipped_fraction"],
                    0.001,
                )
                self.assertEqual(
                    technical["quality"]["source_clipped_fraction"],
                    0.0,
                )
                if slug == "loud-bark":
                    self.assertLess(technical["telephone_gain_db"], 0)

    def test_deleted_reusable_phrase_slug_can_be_prepared_again(self):
        phrase = self._phrase_spec(
            slug="discarded-operator-line",
            title="Discarded Operator Line",
            spoken_text="The connection is clear. Please continue.",
        )
        original_plan = self.producer.create_phrase_plan([phrase])
        original_descriptor = json.loads(
            (
                self.producer.phrase_plans_root
                / f"{original_plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        original_item = original_descriptor["items"][0]
        original = self.library.add_reusable_voice_phrase(
            original_item["asset_id"],
            _pcm_to_wav(_test_speech_pcm()),
            f"{original_item['asset_id']}.wav",
            original_item["metadata"],
        )
        self.library.delete_asset(
            original["id"],
            expected_revision=original["revision"],
        )

        fresh_plan = self.producer.create_phrase_plan([phrase])
        self.assertEqual(fresh_plan["request_count"], 1)
        self.assertEqual(fresh_plan["skipped_count"], 0)
        self.assertEqual(fresh_plan["items"][0]["status"], "pending")
        fresh_descriptor = json.loads(
            (
                self.producer.phrase_plans_root
                / f"{fresh_plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        fresh_item = fresh_descriptor["items"][0]
        recreated = self.library.add_reusable_voice_phrase(
            fresh_item["asset_id"],
            _pcm_to_wav(_test_speech_pcm()),
            f"{fresh_item['asset_id']}.wav",
            fresh_item["metadata"],
        )
        self.assertEqual(recreated["id"], original["id"])
        self.assertEqual(recreated["revision"], 1)

    def test_phrase_plan_enforces_kore_exclusivity_and_forty_item_cap(self):
        operator_phrase = self._phrase_spec(voice_id="fixture_voice")
        with self.assertRaises(BatchProductionError) as wrong_operator_voice:
            self.producer.create_phrase_plan([operator_phrase])
        self.assertEqual(
            wrong_operator_voice.exception.code,
            "phrase_voice_invalid",
        )

        character_phrase = self._phrase_spec(
            slug="mara-greeting",
            title="Mara Greeting",
            role="character",
            character_id="mara_vale",
            voice_id="Kore",
            spoken_text="I found the lantern by the gate.",
        )
        with self.assertRaises(BatchProductionError) as character_kore:
            self.producer.create_phrase_plan([character_phrase])
        self.assertEqual(character_kore.exception.code, "phrase_voice_invalid")

        valid = self._phrase_spec()
        with self.assertRaises(BatchProductionError) as too_many:
            self.producer.create_phrase_plan([valid] * 41)
        self.assertEqual(too_many.exception.code, "phrase_batch_too_large")
        self.assertIn("no more than 40", str(too_many.exception))

    def test_phrase_plan_uses_shared_asset_id_limit_and_rejects_retired_theme_scope(self):
        phrase = self._phrase_spec(
            slug="a" * 90,
            title="Boundary Phrase",
            phrase_slot="opening",
            theme_scope="save_santa",
            role="character",
            character_id="m" * 40,
            voice_id="Pulcherrima",
            spoken_text="The line is clear.",
        )
        plan = self.producer.create_phrase_plan([phrase])
        descriptor = json.loads(
            (
                self.producer.phrase_plans_root
                / f"{plan['plan_hash']}.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            len(descriptor["items"][0]["asset_id"]),
            audio_library.MAX_ASSET_ID_LENGTH,
        )

        too_long_phrase = {
            **phrase,
            "slug": "a" * 91,
            "title": "Overlong Phrase",
        }
        with self.assertRaises(BatchProductionError) as too_long:
            self.producer.create_phrase_plan([too_long_phrase])
        self.assertEqual(too_long.exception.code, "phrase_naming_invalid")

        retired_phrase = self._phrase_spec(
            slug="pauline-recap",
            title="Pauline Recap",
            phrase_slot="recap_lead_in",
            theme_scope="league_of_gentlemen_psychoville",
            role="character",
            character_id="pauline_campbell_jones",
            voice_id="Pulcherrima",
            spoken_text="Listen very carefully.",
        )
        with self.assertRaises(BatchProductionError) as retired_scope:
            self.producer.create_phrase_plan([retired_phrase])
        self.assertEqual(retired_scope.exception.code, "phrase_theme_invalid")

        murdoch_phrase = self._phrase_spec(
            slug="murdoch-recording",
            title="Murdoch Recording",
            phrase_slot="recap_lead_in",
            theme_scope="murdoch_mysteries",
            role="character",
            character_id="william_murdoch",
            voice_id="Charon",
            spoken_text="The station house is quiet.",
        )
        with self.assertRaises(BatchProductionError) as retired_murdoch_scope:
            self.producer.create_phrase_plan([murdoch_phrase])
        self.assertEqual(
            retired_murdoch_scope.exception.code,
            "phrase_theme_invalid",
        )

    def test_phrase_batch_execution_is_gated_and_saves_each_item_before_429(self):
        phrases = [
            self._phrase_spec(
                slug="opening-line",
                title="Opening Line",
                spoken_text="Good evening. The manor is on the line.",
            ),
            self._phrase_spec(
                slug="directory-line",
                title="Directory Line",
                phrase_slot="directory",
                spoken_text="I will check the directory for you.",
            ),
        ]
        plan = self.producer.create_phrase_plan(phrases)
        with self.assertRaises(BatchProductionError) as disabled:
            self.producer.start_phrase_batch_job(
                plan["plan_hash"],
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=2,
            )
        self.assertEqual(disabled.exception.code, "provider_execution_disabled")

        self.producer.configure_options({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": True,
            "gemini_api_key": "unit-test-key",
            "tts_request_interval_seconds": 0,
        })
        with self.assertRaises(BatchProductionError) as unapproved:
            self.producer.start_phrase_batch_job(
                plan["plan_hash"],
                hard_request_limit=2,
            )
        self.assertEqual(unapproved.exception.code, "spend_approval_required")

        provider = GeminiAudioProvider()
        calls = []

        def synthesize(text, voice, direction="", model=None):
            calls.append(text)
            if len(calls) == 2:
                raise ProviderAudioError(
                    "rate_limited",
                    "The provider returned HTTP 429.",
                    status_code=429,
                )
            return _test_speech_pcm()

        provider.synthesize_speech = synthesize
        self.producer.execute_provider_factory = lambda: provider
        queued = self.producer.start_phrase_batch_job(
            plan["plan_hash"],
            confirm_spend=True,
            approved_plan_hash=plan["plan_hash"],
            hard_request_limit=2,
        )
        job = self._wait_phrase_batch(queued["job_id"])
        self.assertEqual(job["status"], "rate_limited")
        self.assertEqual(job["requests_started"], 2)
        self.assertEqual(job["completed_items"], 1)
        self.assertEqual(job["items"][0]["status"], "completed")
        self.assertEqual(job["items"][1]["status"], "rate_limited")
        self.assertIn("8:00 AM UK time / midnight Pacific Time", job["next_action"])
        self.assertIn("fresh plan", job["next_action"])
        self.assertIn("skipped automatically at £0.00", job["next_action"])
        first_asset = self.library.get_asset(job["items"][0]["asset_id"])
        self.assertTrue(first_asset["enabled"])
        self.assertEqual(first_asset["revision"], 1)
        self.assertEqual(len(calls), 2)
        report = self.producer.get_phrase_batch_report(
            queued["job_id"]
        ).decode("utf-8")
        self.assertIn("HTTP 429", report)
        self.assertNotIn(phrases[0]["spoken_text"], report)

        fresh_plan = self.producer.create_phrase_plan(phrases)
        self.assertEqual(fresh_plan["request_count"], 1)
        self.assertEqual(fresh_plan["skipped_count"], 1)
        self.assertEqual(fresh_plan["items"][0]["status"], "skip_existing")

    def test_story_phrase_modes_select_least_used_theme_then_generic_and_import_usage(self):
        theme_id = self.adventure["metadata"]["theme_id"]
        theme_phrase_a = self._add_reusable_phrase(
            slug="theme-greeting-a",
            title="Theme Greeting A",
            phrase_slot="opening",
            theme_scope=theme_id,
            spoken_text="A quiet switchboard greeting for this manor.",
        )
        theme_phrase_b = self._add_reusable_phrase(
            slug="theme-greeting-b",
            title="Theme Greeting B",
            phrase_slot="opening",
            theme_scope=theme_id,
            spoken_text="The manor line is ready for your call.",
        )
        generic_phrase = self._add_reusable_phrase(
            slug="generic-greeting",
            title="Generic Greeting",
            phrase_slot="opening",
            spoken_text="Please hold while I connect your call.",
        )
        foreign_character = self._add_reusable_phrase(
            slug="foreign-character-greeting",
            title="Foreign Character Greeting",
            phrase_slot="opening",
            role="character",
            character_id="not_in_this_story",
            voice_id="fixture_voice",
            spoken_text="I am not part of this adventure.",
        )
        self.assertNotIn(
            foreign_character["id"],
            [
                asset["id"]
                for asset in self.producer._voice_phrase_candidates(
                    {"mara_vale"}
                )[0]
            ],
        )

        phrase_slots = {
            event: {"slot": "opening", "role": "operator"}
            for event in ("opening", "directory", "pause")
        }
        production = {"phrase_slots": phrase_slots}
        usage_counts = {
            theme_phrase_a["id"]: {"usage_count": 2},
            theme_phrase_b["id"]: {"usage_count": 1},
            generic_phrase["id"]: {"usage_count": 0},
            foreign_character["id"]: {"usage_count": 0},
        }
        with patch.object(
            self.store,
            "asset_usage_counts",
            return_value=usage_counts,
        ):
            plan = self.producer.create_plan(self.adventure, production)
            repeated_plan = self.producer.create_plan(self.adventure, production)
        self.assertEqual(plan["voice_reuse_mode"], "mix")
        chosen = plan["reusable_phrases"]
        self.assertEqual(
            [item["asset_id"] for item in chosen],
            [
                theme_phrase_b["id"],
                theme_phrase_a["id"],
                generic_phrase["id"],
            ],
        )
        self.assertEqual(chosen, repeated_plan["reusable_phrases"])
        self.assertEqual(len({item["asset_id"] for item in chosen}), 3)
        descriptor = json.loads(
            (self.producer.plans_root / f"{plan['plan_hash']}.json")
            .read_text(encoding="utf-8")
        )
        self.assertEqual(
            descriptor["reusable_revisions"]["opening\0" + "0"],
            theme_phrase_a["revision"],
        )
        self.assertEqual(
            len(descriptor["shared_assets"]),
            3,
        )

        self.producer.configure_options({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": True,
            "gemini_api_key": "unit-test-key",
            "tts_request_interval_seconds": 0,
        })
        provider = GeminiAudioProvider()
        self.producer.execute_provider_factory = lambda: provider
        with patch.object(
            provider,
            "synthesize_speech",
            return_value=_test_speech_pcm(),
        ):
            queued = self.producer.start_job(
                plan["plan_hash"],
                mode="execute",
                confirm_spend=True,
                approved_plan_hash=plan["plan_hash"],
                hard_request_limit=plan["request_count"],
            )
            job = self._wait(queued["job_id"])
        self.assertEqual(
            job["status"],
            "completed",
            (self.producer.get_report(job["job_id"]) or b"").decode("utf-8"),
        )
        with zipfile.ZipFile(
            io.BytesIO(self.producer.get_package(job["job_id"]))
        ) as archive:
            package_adventure = json.loads(archive.read("adventure.json"))
            review = json.loads(
                archive.read("sources/production-review-report.json")
            )
        self.assertEqual(
            {
                (item["asset_id"], item["revision"])
                for item in package_adventure["shared_assets"]
            },
            {(item["asset_id"], item["revision"]) for item in chosen},
        )
        self.assertEqual(
            review["selected_reusable_phrases"],
            chosen,
        )
        counts = self.store.asset_usage_counts()
        for phrase_asset in (theme_phrase_a, theme_phrase_b, generic_phrase):
            self.assertEqual(counts[phrase_asset["id"]]["usage_count"], 1)
        catalogue_handler = SimpleNamespace(
            server=SimpleNamespace(
                library=self.library,
                lyria_presets=SimpleNamespace(
                    _usage_counts=self.store.asset_usage_counts,
                ),
            )
        )
        exported_catalogue = json.loads(
            AudioLibraryManagementHandler._catalogue_export(
                catalogue_handler
            )
        )
        for phrase_asset in (theme_phrase_a, theme_phrase_b, generic_phrase):
            exported = next(
                item
                for item in exported_catalogue["recordings"]
                if item["asset_id"] == phrase_asset["id"]
            )
            self.assertEqual(exported["usage_count"], 1)

        newly_created = self.producer.create_plan(
            self.adventure,
            {
                **production,
                "voice_reuse_mode": "newly_created_only",
            },
        )
        self.assertEqual(newly_created["reusable_phrases"], [])
        self.assertEqual(newly_created["voice_reuse_mode"], "newly_created_only")
        self.assertEqual(newly_created["request_count"], 3)

        pre_recorded_production = {
            **production,
            "voice_reuse_mode": "pre_recorded_only",
            "phrase_slots": {
                **phrase_slots,
                "stage:1": {
                    "slot": "opening",
                    "role": "character",
                },
            },
        }
        with self.assertRaises(BatchProductionError) as missing:
            self.producer.create_plan(
                self.adventure,
                pre_recorded_production,
            )
        self.assertEqual(
            missing.exception.code,
            "pre_recorded_phrase_missing",
        )
        self.assertTrue(any(
            item["slot"] == "opening"
            and item["character_id"] == "mara_vale"
            for item in missing.exception.details["missing_phrase_slots"]
        ))

    def test_production_office_ui_exposes_authenticated_relative_batch_flow(self):
        frontend = (
            Path(__file__).resolve().parents[1]
            / "mystery_phone"
            / "boomyers.js"
        ).read_text(encoding="utf-8")
        self.assertNotIn(
            "Separate voice, music, effects and atmosphere collections are not available here.",
            frontend,
        )
        for endpoint in (
            "api/batch-production/plan",
            "api/batch-production/jobs",
            "api/batch-production/jobs/${batchJob.job_id}/${action}",
            "api/batch-production/jobs/${jobId}/progress",
            "api/batch-production/jobs/${batchJob.job_id}/report",
            "api/batch-production/jobs/${batchJob.job_id}/production-review-report",
        ):
            self.assertIn(endpoint, frontend)
        self.assertIn("function pauseBatchJob", frontend)
        self.assertIn("function resumeBatchJob", frontend)
        self.assertIn('"Request limit"', frontend)
        self.assertIn(
            "Google AI Studio has reached its current speech-request limit.",
            frontend,
        )
        self.assertIn("8:00 AM UK time / midnight Pacific Time", frontend)
        self.assertIn("approve_paid_spend", frontend)
        self.assertIn("max_requests", frontend)
        self.assertIn("max_provider_requests", frontend)
        self.assertNotIn('node("select", "form-select")', frontend)
        self.assertIn('node("div", "segmented-control")', frontend)
        self.assertIn('setAttribute("aria-pressed"', frontend)
        self.assertIn("Open Production Office", frontend)
        self.assertIn(
            "function batchJsonPicker(title, accept, selectedFile, onChange)",
            frontend,
        )
        self.assertIn("Selected file (filename unavailable)", frontend)
        self.assertIn('new TextDecoder("utf-8", { fatal: true })', frontend)
        self.assertIn("The selected JSON file is empty.", frontend)
        self.assertIn(
            ".json,application/json,text/json,text/plain,application/octet-stream",
            frontend,
        )


if __name__ == "__main__":
    unittest.main()
