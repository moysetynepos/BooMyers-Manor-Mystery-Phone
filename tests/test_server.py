import json
import os
import queue
import re
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from mystery_phone import server


ROOT = Path(__file__).resolve().parents[1]


class MysteryPhoneServerTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.token = "A" * 48
        self.webhook_id = "B" * 48
        self.options_path = Path(self.temporary_directory.name) / "options.json"
        self.options_path.write_text(json.dumps({
            "request_token": self.token,
            "gemini_api_key": "",
            "home_assistant_url": "http://homeassistant:8123",
            "webhook_id": self.webhook_id,
        }), encoding="utf-8")
        server.configure(str(self.options_path))
        server.work_queue = queue.Queue(maxsize=server.QUEUE_SIZE)
        server.pending_job_ids.clear()
        server.DELIVERY_JOURNAL = server.DeliveryJournal(
            Path(self.temporary_directory.name) / "delivery_attempts.json"
        )
        server.DELIVERY_COORDINATOR = Mock()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.MysteryPhoneHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_port}"

    def test_persistent_addon_data_is_used_for_private_profile(self):
        self.assertEqual(os.environ["MYSTERY_BASE_DIR"], "/data")
        self.assertEqual(os.environ["MYSTERY_GENERATION_PIPELINE"], "production")
        self.assertEqual(server.engine.BASE_DIR, "/data")
        self.assertEqual(
            os.path.normcase(os.path.normpath(os.path.join(
                server.engine.BASE_DIR, "private_profile.json"
            ))),
            os.path.normcase(os.path.normpath("/data/private_profile.json")),
        )

    def test_story_request_timeout_is_loaded_and_validated_from_addon_options(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        configured_options["gemini_request_timeout_seconds"] = 90
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        server.configure(str(self.options_path))
        self.assertEqual(
            server.engine.GEMINI_TEXT_CONFIG.request_timeout_seconds, 90
        )
        self.assertEqual(os.environ["GEMINI_REQUEST_TIMEOUT_SECONDS"], "90")

        configured_options["gemini_request_timeout_seconds"] = 10
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "between 30 and 300 seconds"):
            server.configure(str(self.options_path))

        configured_options.pop("gemini_request_timeout_seconds")
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        server.configure(str(self.options_path))
        self.assertEqual(
            server.engine.GEMINI_TEXT_CONFIG.request_timeout_seconds, 180
        )
        self.assertEqual(server.OPTIONS["gemini_request_timeout_seconds"], 180)
        self.assertEqual(os.environ["GEMINI_REQUEST_TIMEOUT_SECONDS"], "180")

    def test_elevenlabs_api_key_option_is_optional_and_type_checked(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(options["elevenlabs_api_key"], "")

        configured_options["elevenlabs_api_key"] = "test-elevenlabs-key"
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(options["elevenlabs_api_key"], "test-elevenlabs-key")

        configured_options["elevenlabs_api_key"] = ["not", "a", "key"]
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(RuntimeError, "ElevenLabs API key must be a string"):
            server.load_options(str(self.options_path))

        for invalid in ([], {}, 1, True):
            with self.subTest(value=invalid):
                configured_options["elevenlabs_api_key"] = invalid
                self.options_path.write_text(
                    json.dumps(configured_options), encoding="utf-8"
                )
                with self.assertRaisesRegex(
                    RuntimeError, "ElevenLabs API key must be a string"
                ):
                    server.load_options(str(self.options_path))

        configured_options["elevenlabs_api_key"] = None
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(options["elevenlabs_api_key"], "")

    def test_preparation_deadline_defaults_to_thirty_minutes_and_is_bounded(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(options["preparation_deadline_seconds"], 1800)

        for invalid in (899, 3601, True, "1800"):
            with self.subTest(value=invalid):
                configured_options["preparation_deadline_seconds"] = invalid
                self.options_path.write_text(
                    json.dumps(configured_options), encoding="utf-8"
                )
                with self.assertRaisesRegex(
                    RuntimeError, "from 900 to 3600 seconds"
                ):
                    server.load_options(str(self.options_path))

    def test_paid_provider_execution_opt_in_defaults_off_and_is_boolean(self):
        options, _ = server.load_options(str(self.options_path))
        self.assertFalse(options["batch_audio_execution_enabled"])

        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        configured_options["batch_audio_execution_enabled"] = True
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertTrue(options["batch_audio_execution_enabled"])

        configured_options["batch_audio_execution_enabled"] = "true"
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(
            RuntimeError, "batch_audio_execution_enabled must be enabled or disabled"
        ):
            server.load_options(str(self.options_path))

    def test_generation_pipeline_option_defaults_to_production_and_is_validated(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        self.assertNotIn("generation_pipeline", configured_options)
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(options["generation_pipeline"], "production")
        self.assertEqual(os.environ["MYSTERY_GENERATION_PIPELINE"], "production")

        configured_options["generation_pipeline"] = "modular_experimental"
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(options["generation_pipeline"], "modular_experimental")
        self.assertEqual(
            os.environ["MYSTERY_GENERATION_PIPELINE"], "modular_experimental"
        )

        configured_options["generation_pipeline"] = "unexpected"
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(RuntimeError, "Generation pipeline must be"):
            server.load_options(str(self.options_path))

        configured_options["generation_pipeline"] = ["production"]
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(RuntimeError, "Generation pipeline must be"):
            server.load_options(str(self.options_path))

    def test_owner_failure_notification_option_defaults_off_and_requires_boolean(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertFalse(options["owner_failure_notifications_enabled"])
        self.assertFalse(options["owner_mobile_notifications_enabled"])
        self.assertEqual(options["owner_mobile_notification_service"], "")
        self.assertEqual(options["owner_mobile_notification_target"], "")

        configured_options["owner_failure_notifications_enabled"] = "true"
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(
            RuntimeError,
            "owner_failure_notifications_enabled must be enabled or disabled",
        ):
            server.load_options(str(self.options_path))

    def test_silent_test_mode_is_volatile_and_starts_disabled_after_restart(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        configured_options["silent_test_mode"] = True
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )

        options, _ = server.load_options(str(self.options_path))

        self.assertFalse(options["silent_test_mode"])
        self.assertTrue(
            json.loads(
                self.options_path.read_text(encoding="utf-8")
            )["silent_test_mode"]
        )

    def test_mobile_notification_route_requires_an_owner_supplied_service(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        configured_options.update({
            "owner_mobile_notifications_enabled": True,
            "owner_failure_notifications_enabled": True,
        })
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(
            RuntimeError, "configure the Companion App notify.mobile_app"
        ):
            server.load_options(str(self.options_path))

        configured_options["owner_mobile_notification_service"] = (
            "notify.invalid_service"
        )
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(
            RuntimeError, "notify.mobile_app_\\* service"
        ):
            server.load_options(str(self.options_path))

        configured_options["owner_mobile_notification_service"] = (
            "notify.mobile_app_owner_phone"
        )
        configured_options["owner_mobile_notification_target"] = "owner_phone"
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertTrue(options["owner_mobile_notifications_enabled"])
        self.assertEqual(
            options["owner_mobile_notification_service"],
            "notify.mobile_app_owner_phone",
        )
        self.assertEqual(options["owner_mobile_notification_target"], "owner_phone")

    def test_partner_notification_service_is_optional_and_validated(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(options["partner_mobile_notification_service"], "")

        configured_options["partner_mobile_notification_service"] = (
            "notify.invalid_partner"
        )
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(
            RuntimeError, "partner Companion App service"
        ):
            server.load_options(str(self.options_path))

        configured_options["partner_mobile_notification_service"] = (
            "notify.mobile_app_partner_phone"
        )
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(
            options["partner_mobile_notification_service"],
            "notify.mobile_app_partner_phone",
        )

    def test_mobile_incoming_notification_targets_only_owner_service_with_spoiler_free_link(self):
        server.OPTIONS["owner_mobile_incoming_calls_enabled"] = True
        server.OPTIONS["owner_mobile_notification_service"] = (
            "notify.mobile_app_owner_phone"
        )
        reference = "C" * 43
        attempt = {
            "job_id": "123456789012",
            "attempt_id": "a" * 32,
            "destination": "home_assistant",
            "status": "visual_pending",
            "silent_test": True,
        }
        response = MagicMock(status=200)
        response.__enter__.return_value.status = 200

        with patch.object(
            server.urllib.request, "urlopen", return_value=response
        ) as urlopen:
            self.assertTrue(
                server.dispatch_mobile_incoming_notification(
                    attempt, reference
                )
            )

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(
            payload["mobile_notification_service"],
            "notify.mobile_app_owner_phone",
        )
        self.assertEqual(payload["notification_url"].split("?", 1)[0],
                         "/hassio/ingress/boomyers_mystery_phone/")
        self.assertTrue(payload["notification_url"].endswith(reference))
        self.assertTrue(payload["silent_test"])
        self.assertFalse(payload["callback_requested"])
        self.assertNotIn("adventure_id", payload)
        self.assertNotIn("title", payload)
        self.assertNotIn("story", payload)

        with patch.object(
            server.urllib.request, "urlopen", return_value=response
        ) as urlopen:
            self.assertTrue(
                server.dispatch_mobile_incoming_notification(
                    attempt, None, clear=True
                )
            )
        cleared = json.loads(urlopen.call_args.args[0].data)
        self.assertTrue(cleared["cancel_visual_notification"])
        self.assertNotIn("notification_url", cleared)
        self.assertNotIn(reference, json.dumps(cleared))

    def test_mobile_notification_routes_partner_only_and_suppresses_this_screen(self):
        server.OPTIONS["owner_mobile_incoming_calls_enabled"] = True
        server.OPTIONS["owner_mobile_notification_service"] = (
            "notify.mobile_app_owner_phone"
        )
        server.OPTIONS["partner_mobile_notification_service"] = (
            "notify.mobile_app_partner_phone"
        )
        response = MagicMock(status=200)
        response.__enter__.return_value.status = 200
        attempt = {
            "job_id": "123456789012",
            "attempt_id": "a" * 32,
            "destination": "home_assistant",
            "status": "visual_pending",
            "notification_target": "partner",
            "silent_test": False,
        }

        with patch.object(
            server.urllib.request, "urlopen", return_value=response
        ) as urlopen:
            self.assertTrue(
                server.dispatch_mobile_incoming_notification(
                    attempt, "E" * 43
                )
            )
        partner_payload = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(
            partner_payload["mobile_notification_service"],
            "notify.mobile_app_partner_phone",
        )

        attempt["notification_target"] = "this_screen"
        with patch.object(
            server.urllib.request, "urlopen", return_value=response
        ) as urlopen:
            self.assertFalse(
                server.dispatch_mobile_incoming_notification(
                    attempt, "E" * 43
                )
            )
        urlopen.assert_not_called()

    def test_mobile_notification_failure_log_redacts_webhook_and_reference(self):
        server.OPTIONS["owner_mobile_incoming_calls_enabled"] = True
        server.OPTIONS["owner_mobile_notification_service"] = (
            "notify.mobile_app_owner_phone"
        )
        reference = "D" * 43
        attempt = {
            "job_id": "123456789012",
            "attempt_id": "a" * 32,
            "destination": "home_assistant",
            "status": "visual_pending",
            "silent_test": False,
        }
        with patch.object(
            server.urllib.request,
            "urlopen",
            side_effect=urllib.error.URLError(reference),
        ):
            with self.assertLogs(
                "boomyers_mystery_phone", level="ERROR"
            ) as captured:
                self.assertFalse(
                    server.dispatch_mobile_incoming_notification(
                        attempt, reference
                    )
                )

        diagnostic = "\n".join(captured.output)
        self.assertNotIn(reference, diagnostic)
        self.assertNotIn(self.webhook_id, diagnostic)
        self.assertNotIn(self.token, diagnostic)

    def test_mobile_notification_automation_only_sends_failure_alerts_for_failures(self):
        automation = (ROOT / "mystery_phone_automation.yaml").read_text(
            encoding="utf-8"
        )
        self.assertRegex(
            automation,
            re.compile(
                r"- if:\s+- condition: template\s+value_template: >-\s+"
                r"\{\{ trigger\.json\.operational_failure \| default\(false\)"
                r"\s+and trigger\.json\.mobile_notification_service",
                re.DOTALL,
            ),
        )

    def test_silent_test_blocks_telephone_and_christmas_http_origination(self):
        server.OPTIONS["silent_test_mode"] = True

        for path, payload, expected_status in (
            ("/dial", {"code": "0001"}, 409),
            ("/delivery/claim", {}, 409),
            ("/christmas/prepare", {}, 410),
            ("/christmas/rehearse", {}, 410),
            ("/christmas/claim-call", {}, 410),
        ):
            with self.subTest(path=path):
                response = self.post(payload, self.token, path)
                self.assertEqual(response.status, expected_status)

        self.assertTrue(server.work_queue.empty())
        self.assertEqual(server.DELIVERY_JOURNAL.all_attempts(), [])

    def test_handset_safety_delay_defaults_to_five_and_rejects_shorter_values(self):
        configured_options = json.loads(
            self.options_path.read_text(encoding="utf-8")
        )
        self.assertNotIn("handset_safety_delay_seconds", configured_options)
        options, _ = server.load_options(str(self.options_path))
        self.assertEqual(options["handset_safety_delay_seconds"], 5)

        configured_options["handset_safety_delay_seconds"] = 4
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(RuntimeError, "at least five seconds"):
            server.load_options(str(self.options_path))

        configured_options["handset_safety_delay_seconds"] = 121
        self.options_path.write_text(
            json.dumps(configured_options), encoding="utf-8"
        )
        with self.assertRaisesRegex(RuntimeError, "from 5 to 120"):
            server.load_options(str(self.options_path))

    def tearDown(self):
        if server.DELIVERY_COORDINATOR:
            server.DELIVERY_COORDINATOR.cancel_all()
        self.httpd.shutdown()
        self.thread.join()
        self.httpd.server_close()
        self.temporary_directory.cleanup()

    def post(self, payload, token=None, path="/dial"):
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=body, headers=headers, method="POST"
        )
        try:
            response = urllib.request.urlopen(request, timeout=2)
        except urllib.error.HTTPError as error:
            response = error
        self.addCleanup(response.close)
        return response

    def get(self, path, token=None):
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(f"{self.base_url}{path}", headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=2)
        except urllib.error.HTTPError as error:
            response = error
        self.addCleanup(response.close)
        return response

    def write_asterisk_wav(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as audio_file:
            audio_file.setnchannels(1)
            audio_file.setsampwidth(2)
            audio_file.setframerate(8000)
            audio_file.writeframes(b"\x00\x00" * 800)

    def create_ready_delivery(self, job_id, attempt_id, transition_id=None):
        channel_id = f"PJSIP-origin-{job_id}"
        attempt, _ = server.DELIVERY_JOURNAL.create(
            job_id, attempt_id, channel_id
        )
        context = {
            "transition_id": transition_id,
            "case_id": None,
            "source_stage": None,
            "action": None,
            "current_transition_id": transition_id,
            "current_stage": None,
        }
        server.DELIVERY_JOURNAL.prepare_audio(
            job_id,
            attempt_id,
            context,
            "technical_notification",
            False,
        )
        server.DELIVERY_JOURNAL.caller_hung_up(job_id, channel_id)
        server.DELIVERY_JOURNAL.begin_webhook_dispatch(job_id, attempt_id)
        server.DELIVERY_JOURNAL.record_event(
            job_id,
            attempt_id,
            transition_id,
            "ready_webhook_accepted",
        )
        return server.DELIVERY_JOURNAL.get(job_id)

    def create_dashboard_ready_delivery(
        self,
        job_id,
        attempt_id,
        *,
        destination="physical_telephone",
        destination_extension="8000",
    ):
        attempt, _ = server.DELIVERY_JOURNAL.create(
            job_id,
            attempt_id,
            initiation_type="dashboard_originated",
            destination=destination,
            destination_extension=destination_extension,
            request_id=attempt_id,
        )
        context = {
            "transition_id": None,
            "case_id": None,
            "source_stage": None,
            "action": "start",
            "current_transition_id": None,
            "current_stage": None,
        }
        server.DELIVERY_JOURNAL.prepare_audio(
            job_id,
            attempt_id,
            context,
            "opening_scene",
            False,
        )
        server.DELIVERY_JOURNAL.begin_webhook_dispatch(job_id, attempt_id)
        server.DELIVERY_JOURNAL.record_event(
            job_id, attempt_id, None, "ready_webhook_accepted"
        )
        return server.DELIVERY_JOURNAL.get(job_id)

    def run_one_audio_job(
        self,
        audio_writer,
        unavailable_audio=None,
        dispatch_after_prepare=False,
    ):
        job_id = "123456789012"
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            audio_path = media_directory / f"{job_id}.wav"
            latest_path = media_directory / "last_call.wav"
            notification_path = media_directory / "last_notification.wav"
            self.write_asterisk_wav(latest_path)
            original_latest = latest_path.read_bytes()
            worker_queue = Mock()
            worker_queue.get.side_effect = [(job_id, "0001"), RuntimeError("stop")]
            attempt_id = "a" * 32
            server.DELIVERY_JOURNAL = server.DeliveryJournal(
                media_directory / "delivery_attempts.json"
            )
            server.DELIVERY_JOURNAL.create(
                job_id, attempt_id, "PJSIP-origin-uniqueid"
            )
            coordinator = Mock()
            notifications = None
            audio_is_valid = False
            latest_is_preserved = False
            notification_is_valid = False
            delivery_attempt = None
            with (
                patch.object(server, "work_queue", worker_queue),
                patch.object(server, "pending_job_ids", {job_id}),
                patch.object(server, "DELIVERY_JOURNAL", server.DELIVERY_JOURNAL),
                patch.object(server, "DELIVERY_COORDINATOR", coordinator),
                patch.object(server.engine, "MEDIA_DIR", str(media_directory)),
                patch.object(server.engine, "OUTPUT_WAV", str(latest_path)),
                patch.object(
                    server.engine, "LAST_NOTIFICATION_WAV", str(notification_path)
                ),
                patch.object(
                    server.engine,
                    "UNAVAILABLE_AUDIO",
                    str(
                        unavailable_audio
                        or ROOT / "mystery_phone/assets/unavailable_message.wav"
                    ),
                ),
                patch.object(server.engine, "handle_dial", side_effect=audio_writer),
                patch.object(server, "send_ready_webhook") as ready_webhook,
                patch.object(
                    server.engine,
                    "gameplay_delivery_context",
                    return_value={
                        "transition_id": None,
                        "case_id": None,
                        "source_stage": None,
                        "action": None,
                        "terminal_outcome": None,
                        "current_transition_id": None,
                        "current_stage": None,
                    },
                ),
                patch.object(server.time, "sleep"),
            ):
                with self.assertRaisesRegex(RuntimeError, "stop"):
                    server.process_queue()
                if dispatch_after_prepare:
                    prepared_attempt = server.DELIVERY_JOURNAL.get(job_id)
                    server.DELIVERY_JOURNAL.caller_hung_up(
                        job_id,
                        prepared_attempt["origin_channel_id"],
                    )
                    prepared_attempt = server.DELIVERY_JOURNAL.begin_webhook_dispatch(
                        job_id, attempt_id
                    )
                    server.dispatch_ready_webhook(prepared_attempt)
                notifications = ready_webhook.call_args_list
                audio_is_valid = server.engine._validate_asterisk_wav(
                    str(audio_path)
                )
                if audio_is_valid:
                    coordinator.consider.assert_called_once_with(job_id)
                else:
                    coordinator.consider.assert_not_called()
                latest_is_preserved = latest_path.read_bytes() == original_latest
                notification_is_valid = server.engine._validate_asterisk_wav(
                    str(notification_path)
                )
                delivery_attempt = server.DELIVERY_JOURNAL.get(job_id)
            return (
                notifications,
                audio_is_valid,
                latest_is_preserved,
                notification_is_valid,
                delivery_attempt,
            )

    def test_dial_endpoint_requires_token_and_queues_valid_codes(self):
        self.assertEqual(self.post({"code": "0001"}).status, 401)
        with patch.object(server.secrets, "randbelow", return_value=123):
            response = self.post(
                {"code": "0001", "origin_channel_id": "PJSIP-uniqueid-1"},
                self.token,
            )
        self.assertEqual(response.status, 202)
        job = json.loads(response.read())
        self.assertEqual(job["job_id"], "000000000123")
        self.assertEqual(server.work_queue.get_nowait(), (job["job_id"], "0001"))
        server.release_job_id(job["job_id"])

    def test_four_digit_dial_plan_preserves_theme_codes_and_leading_zero_answers(self):
        dialplan = (ROOT / "extensions.conf").read_text(encoding="utf-8")
        baseline = (ROOT / "DEVELOPMENT_BASELINE.md").read_text(encoding="utf-8")
        self.assertIn("exten => _XXXX,1,", dialplan)
        self.assertIn('"code":"${EXTEN}"', dialplan)
        self.assertIn("four-digit controls", baseline)
        self.assertIn("Puzzle answers preserve leading zeroes", baseline)

        with patch.object(
            server.secrets,
            "randbelow",
            side_effect=(123, 124, 125),
        ):
            for code in ("2801", "4705", "0040"):
                with self.subTest(code=code):
                    response = self.post(
                        {"code": code, "origin_channel_id": f"PJSIP-uniqueid-{code}"},
                        self.token,
                    )
                    self.assertEqual(response.status, 202)
                    job = json.loads(response.read())
                    self.assertEqual(
                        server.work_queue.get_nowait(), (job["job_id"], code)
                    )
                    server.release_job_id(job["job_id"])

    def test_ordinary_playback_path_matches_production_job_audio_directory(self):
        dialplan = (ROOT / "extensions.conf").read_text(encoding="utf-8")
        relative_media_directory = Path(server.engine.MEDIA_DIR).relative_to(
            server.engine.ASTERISK_MEDIA_DIR
        )
        expected_playback = (
            Path("/media/asterisk")
            / relative_media_directory
            / "${MYSTERY_JOB}"
        ).as_posix()

        self.assertIn(f"Playback({expected_playback})", dialplan)
        self.assertIn(
            "Playback(/media/asterisk/mystery_phone/${EXTEN})", dialplan
        )

    def test_ami_post_answer_context_cannot_repeat_callback_routing(self):
        dialplan = (ROOT / "extensions.conf").read_text(encoding="utf-8")
        home_assistant_script = (ROOT / "ring_mystery_phone.yaml").read_text(
            encoding="utf-8"
        )
        post_answer_context = "mystery-callback-post-answer"
        post_answer_section = dialplan.split(
            f"[{post_answer_context}]", maxsplit=1
        )[1].split("\n[", maxsplit=1)[0]

        self.assertIn(f"Context: {post_answer_context}", home_assistant_script)
        self.assertNotIn("Context: mystery-callback\n", home_assistant_script)
        self.assertNotIn("Dial(", post_answer_section)
        self.assertIn("Wait(600)", post_answer_section)
        self.assertIn("Hangup()", post_answer_section)

    def test_dial_u_passes_job_attempt_and_transition_as_ordered_arguments(self):
        dialplan = (ROOT / "extensions.conf").read_text(encoding="utf-8")
        callback_play_section = dialplan.split(
            "[mystery-callback-play]", maxsplit=1
        )[1].split("\n[", maxsplit=1)[0]

        self.assertIn(
            "Dial(PJSIP/${MYSTERY_SAFE_DESTINATION},60,U(mystery-callback-play^${EXTEN}^${MYSTERY_ATTEMPT_ID}^${MYSTERY_TRANSITION_ID}))",
            dialplan,
        )
        self.assertIn(
            "Set(MYSTERY_DESTINATION_EXTENSION=${CUT(MYSTERY_DELIVERY_IDS,:,3)})",
            dialplan,
        )
        self.assertIn("Set(MYSTERY_JOB=${ARG1})", callback_play_section)
        self.assertIn("Set(MYSTERY_ATTEMPT_ID=${ARG2})", callback_play_section)
        self.assertIn(
            "Set(MYSTERY_TRANSITION_ID=${ARG3})", callback_play_section
        )

    def test_worker_waits_for_confirmed_origin_hangup_after_audio_ready(self):
        def write_valid_audio(code, path):
            self.write_asterisk_wav(path)

        notifications, audio_is_valid, latest_preserved, _, attempt = (
            self.run_one_audio_job(write_valid_audio)
        )

        self.assertTrue(audio_is_valid)
        self.assertTrue(latest_preserved)
        self.assertEqual(notifications, [])
        self.assertIsNone(attempt.get("operational_failure"))

    def test_worker_uses_validated_offline_audio_after_tts_quota_failure(self):
        def fail_for_quota(code, path):
            raise server.engine.GeminiRequestError(
                "quota_limit", status_code=429
            )

        with self.assertLogs(server.LOG, level="ERROR") as captured:
            (
                notifications,
                audio_is_valid,
                latest_preserved,
                notification_valid,
                attempt,
            ) = self.run_one_audio_job(fail_for_quota)

        self.assertTrue(audio_is_valid)
        self.assertTrue(latest_preserved)
        self.assertTrue(notification_valid)
        self.assertEqual(notifications, [])
        self.assertIn("quota_limit", "\n".join(captured.output))
        self.assertNotIn("api key", "\n".join(captured.output).casefold())
        self.assertEqual(
            attempt["operational_failure"],
            {
                "processing_stage": "adventure_preparation",
                "failure_category": "quota_limit",
                "recovery_attempted": False,
                "diagnostic_reference": (
                    "preparation-progress/123456789012.json"
                ),
            },
        )

    def test_fallback_failure_handoff_keeps_the_callback_pending(self):
        def fail_for_quota(code, path):
            raise server.engine.GeminiRequestError(
                "quota_limit", status_code=429
            )

        with patch.dict(
            server.OPTIONS,
            {"owner_failure_notifications_enabled": True},
        ):
            with (
                patch.object(server.threading, "Timer"),
                patch.object(server.engine, "record_gameplay_notification"),
            ):
                (
                    notifications,
                    audio_is_valid,
                    latest_preserved,
                    notification_valid,
                    attempt,
                ) = self.run_one_audio_job(
                    fail_for_quota,
                    dispatch_after_prepare=True,
                )

        self.assertTrue(audio_is_valid)
        self.assertTrue(latest_preserved)
        self.assertTrue(notification_valid)
        self.assertEqual(len(notifications), 1)
        self.assertTrue(
            notifications[0].kwargs.get("callback_requested", True)
        )
        self.assertEqual(
            notifications[0].kwargs["operational_failure"],
            {
                "processing_stage": "adventure_preparation",
                "failure_category": "quota_limit",
                "recovery_attempted": False,
                "diagnostic_reference": (
                    "preparation-progress/123456789012.json"
                ),
            },
        )
        self.assertEqual(attempt["status"], "ready_webhook_accepted")

    def test_worker_does_not_notify_when_output_and_offline_audio_are_missing(self):
        def write_invalid_audio(code, path):
            Path(path).write_bytes(b"not a wav")

        with tempfile.TemporaryDirectory() as missing_assets:
            (
                notifications,
                audio_is_valid,
                latest_preserved,
                notification_valid,
                attempt,
            ) = self.run_one_audio_job(
                write_invalid_audio,
                unavailable_audio=Path(missing_assets) / "missing.wav",
            )

        self.assertFalse(audio_is_valid)
        self.assertTrue(latest_preserved)
        self.assertFalse(notification_valid)
        self.assertEqual(notifications, [])
        self.assertEqual(attempt["status"], "audio_preparation_failed")

    def test_exhausted_audio_fallback_hands_off_without_requesting_a_callback(self):
        def write_invalid_audio(code, path):
            Path(path).write_bytes(b"not a wav")

        with tempfile.TemporaryDirectory() as missing_assets:
            with patch.dict(
                server.OPTIONS,
                {"owner_failure_notifications_enabled": True},
            ):
                (
                    notifications,
                    audio_is_valid,
                    latest_preserved,
                    notification_valid,
                    attempt,
                ) = self.run_one_audio_job(
                    write_invalid_audio,
                    unavailable_audio=Path(missing_assets) / "missing.wav",
                )

        self.assertFalse(audio_is_valid)
        self.assertTrue(latest_preserved)
        self.assertFalse(notification_valid)
        self.assertEqual(attempt["status"], "audio_preparation_failed")
        self.assertEqual(len(notifications), 1)
        self.assertFalse(notifications[0].kwargs["callback_requested"])
        self.assertEqual(
            notifications[0].kwargs["operational_failure"],
            {
                "processing_stage": "fallback_audio_preparation",
                "failure_category": "offline_fallback_unavailable",
                "recovery_attempted": False,
                "diagnostic_reference": (
                    "preparation-progress/123456789012.json"
                ),
            },
        )

    def test_owner_failure_notice_is_opt_in_sanitized_and_non_calling(self):
        class AcceptedResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, _exception_type, _exception, _traceback):
                return False

        payloads = []

        def accept_webhook(request, timeout):
            self.assertEqual(timeout, 8)
            payloads.append(json.loads(request.data))
            return AcceptedResponse()

        failure = {
            "processing_stage": "adventure_preparation",
            "failure_category": "quota_limit",
        }
        with (
            patch.object(server, "HA_URL", "http://homeassistant:8123"),
            patch.object(server, "WEBHOOK_ID", self.webhook_id),
            patch.dict(
                server.OPTIONS,
                {
                    "owner_failure_notifications_enabled": False,
                    "owner_mobile_notifications_enabled": False,
                    "owner_mobile_notification_service": "",
                    "owner_mobile_notification_target": "",
                },
            ),
            patch.object(
                server.urllib.request,
                "urlopen",
                side_effect=accept_webhook,
            ),
        ):
            self.assertTrue(
                server.send_ready_webhook(
                    "123456789012",
                    True,
                    operational_failure=failure,
                )
            )
            self.assertNotIn("operational_failure", payloads[-1])

            server.OPTIONS["owner_failure_notifications_enabled"] = True
            self.assertTrue(
                server.send_ready_webhook(
                    "123456789013",
                    False,
                    operational_failure=failure,
                    callback_requested=False,
                )
            )
            self.assertTrue(
                server.send_ready_webhook(
                    "123456789014",
                    True,
                    operational_failure=failure,
                )
            )
            server.OPTIONS.update({
                "owner_mobile_notifications_enabled": True,
                "owner_mobile_notification_service": (
                    "notify.mobile_app_owner_phone"
                ),
                "owner_mobile_notification_target": "owner_phone",
            })
            self.assertTrue(
                server.send_ready_webhook(
                    "123456789015",
                    False,
                    operational_failure=failure,
                    callback_requested=False,
                )
            )

        self.assertEqual(len(payloads), 4)
        self.assertTrue(payloads[1]["operational_failure"])
        self.assertFalse(payloads[1]["callback_requested"])
        self.assertEqual(payloads[1]["failure_stage"], "adventure_preparation")
        self.assertEqual(payloads[1]["failure_category"], "quota_limit")
        self.assertTrue(payloads[2]["callback_requested"])
        self.assertNotIn("mobile_notification_service", payloads[1])
        self.assertEqual(
            payloads[3]["mobile_notification_service"],
            "notify.mobile_app_owner_phone",
        )
        self.assertEqual(payloads[3]["mobile_notification_target"], "owner_phone")
        self.assertFalse(payloads[3]["callback_requested"])
        self.assertNotIn(self.token, json.dumps(payloads))
        self.assertNotIn(self.token, json.dumps(payloads))
        automation = (ROOT / "mystery_phone_automation.yaml").read_text(
            encoding="utf-8"
        )
        self.assertIn("persistent_notification.create", automation)
        self.assertIn(
            "notification_id: boomyers_operational_failure",
            automation,
        )
        self.assertIn("continue_on_error: true", automation)
        self.assertIn(
            "trigger.json.callback_requested | default(true)",
            automation,
        )
        self.assertIn("tag: boomyers_operational_failure", automation)

    def test_dial_endpoint_rejects_malformed_codes_without_queueing(self):
        response = self.post({"code": "0001;drop"}, self.token)
        self.assertEqual(response.status, 400)
        self.assertTrue(server.work_queue.empty())

    def test_ordinary_dial_requires_origin_tracking(self):
        response = self.post({"code": "0001"}, self.token)
        self.assertEqual(response.status, 409)
        self.assertTrue(server.work_queue.empty())

    def test_duplicate_origin_requests_reuse_the_same_job(self):
        payload = {
            "code": "0001",
            "origin_channel_id": "PJSIP-origin-duplicate",
        }
        first = self.post(payload, self.token)
        second = self.post(payload, self.token)
        self.assertEqual(first.status, 202)
        self.assertEqual(second.status, 202)
        first_job = json.loads(first.read())["job_id"]
        second_body = json.loads(second.read())
        self.assertEqual(second_body["job_id"], first_job)
        self.assertEqual(second_body["status"], "already_queued")
        self.assertEqual(server.work_queue.qsize(), 1)

    def test_job_allocator_skips_ids_already_in_delivery_journal(self):
        server.DELIVERY_JOURNAL.create(
            "123456789012", "a" * 32, "PJSIP-old-origin"
        )
        with patch.object(
            server.secrets,
            "randbelow",
            side_effect=(123456789012, 123456789013),
        ):
            job_id = server.allocate_job_id()
        try:
            self.assertEqual(job_id, "123456789013")
        finally:
            server.release_job_id(job_id)

    def test_delivery_attempts_distinguish_replays_and_gameplay_recordings(self):
        cases = (
            ("0202", {"action": "correct_answer"}, False, "explicit_replay_0202"),
            ("0505", {"action": "correct_answer"}, False, "current_stage_recovery_0505"),
            ("1234", {"action": "correct_answer"}, False, "correct_answer_response"),
            ("1234", {"action": "incorrect_answer"}, False, "incorrect_answer_response"),
            ("0101", {"action": "hint"}, False, "hint"),
            ("1101", {"action": "case_opening"}, False, "opening_scene"),
            ("9999", {"action": "give_up"}, False, "ending_scene"),
            ("0001", {"action": None, "case_id": None}, False, "technical_notification"),
            ("1234", {"action": "correct_answer"}, True, "technical_notification"),
        )
        for code, context, fallback, expected in cases:
            with self.subTest(code=code, context=context, fallback=fallback):
                self.assertEqual(
                    server._recording_type_for(code, context, fallback), expected
                )

    def test_delivery_endpoints_authenticate_and_claim_exactly_once(self):
        attempt = self.create_ready_delivery(
            "123456789012", "a" * 32, transition_id=None
        )
        payload = {
            "job_id": attempt["job_id"],
            "attempt_id": attempt["attempt_id"],
            "transition_id": "",
        }
        self.assertEqual(self.post(payload, path="/delivery/claim").status, 401)
        self.assertEqual(self.post(
            {**payload, "event": "origination_requested"},
            path="/delivery/event",
        ).status, 401)

        with (
            patch.object(server.engine, "gameplay_delivery_is_current", return_value=True),
            patch.object(server.time, "time", return_value=attempt["origin_hung_up_at"] + 5),
        ):
            claim = self.post(payload, self.token, "/delivery/claim")
            self.assertEqual(claim.status, 200)
            self.assertEqual(
                self.post(payload, self.token, "/delivery/claim").status, 409
            )
            request_event = {**payload, "event": "origination_requested"}
            self.assertEqual(
                self.post(request_event, self.token, "/delivery/event").status,
                200,
            )
            self.assertEqual(
                self.post(request_event, self.token, "/delivery/event").status,
                200,
            )
            out_of_order = {**payload, "event": "playback_completed"}
            self.assertEqual(
                self.post(out_of_order, self.token, "/delivery/event").status,
                409,
            )

        self.assertEqual(
            server.DELIVERY_JOURNAL.get(attempt["job_id"])["status"],
            "origination_requested",
        )

    def test_dashboard_delivery_claim_uses_its_own_authenticated_prerequisites(self):
        attempt = self.create_dashboard_ready_delivery(
            "123456789014", "d" * 32, destination="linphone",
            destination_extension="8002",
        )
        payload = {
            "job_id": attempt["job_id"],
            "attempt_id": attempt["attempt_id"],
            "transition_id": "",
        }
        with (
            patch.dict(
                server.OPTIONS,
                {
                    "dashboard_telephone_delivery_enabled": True,
                    "physical_telephone_extension": "8000",
                    "linphone_extension": "8002",
                },
            ),
            patch.object(server.engine, "gameplay_delivery_is_current", return_value=True),
            patch.object(server.threading, "Timer"),
            patch.object(
                server.time,
                "time",
                return_value=attempt["callback_expires_at"] - 1,
            ),
        ):
            response = self.post(payload, self.token, "/delivery/claim")

        self.assertEqual(response.status, 200)
        claimed = server.DELIVERY_JOURNAL.get(attempt["job_id"])
        self.assertEqual(claimed["status"], "origination_claimed")
        self.assertEqual(claimed["destination"], "linphone")
        self.assertIsNone(claimed["origin_channel_id"])

    def test_dashboard_delivery_claim_rejects_disabled_or_unallowlisted_endpoints(self):
        disabled = self.create_dashboard_ready_delivery(
            "123456789015", "e" * 32
        )
        disabled_payload = {
            "job_id": disabled["job_id"],
            "attempt_id": disabled["attempt_id"],
            "transition_id": "",
        }
        with patch.dict(
            server.OPTIONS,
            {
                "dashboard_telephone_delivery_enabled": False,
                "physical_telephone_extension": "8000",
                "linphone_extension": "8002",
            },
        ):
            response = self.post(disabled_payload, self.token, "/delivery/claim")
        self.assertEqual(response.status, 403)

        unallowlisted = self.create_dashboard_ready_delivery(
            "123456789016",
            "f" * 32,
            destination_extension="9999",
        )
        unallowlisted_payload = {
            "job_id": unallowlisted["job_id"],
            "attempt_id": unallowlisted["attempt_id"],
            "transition_id": "",
        }
        with patch.dict(
            server.OPTIONS,
            {
                "dashboard_telephone_delivery_enabled": True,
                "physical_telephone_extension": "8000",
                "linphone_extension": "8002",
            },
        ):
            response = self.post(
                unallowlisted_payload, self.token, "/delivery/claim"
            )
        self.assertEqual(response.status, 409)

    def test_delivery_event_rejects_invalid_and_stale_identifiers(self):
        attempt = self.create_ready_delivery(
            "123456789012", "a" * 32, transition_id="b" * 32
        )
        payload = {
            "job_id": attempt["job_id"],
            "attempt_id": attempt["attempt_id"],
            "transition_id": "b" * 32,
            "event": "origination_requested",
        }
        self.assertEqual(
            self.post(
                {**payload, "attempt_id": "invalid"},
                self.token,
                "/delivery/event",
            ).status,
            400,
        )
        self.assertEqual(
            self.post(
                {**payload, "transition_id": "c" * 32},
                self.token,
                "/delivery/event",
            ).status,
            409,
        )
        self.assertEqual(
            self.post(
                {**payload, "job_id": "999999999999"},
                self.token,
                "/delivery/event",
            ).status,
            409,
        )

    def test_delivery_failure_handoff_is_deduplicated_and_success_is_suppressed(self):
        success = self.create_ready_delivery(
            "123456789012", "a" * 32, transition_id=None
        )
        failure = self.create_ready_delivery(
            "123456789013", "b" * 32, transition_id=None
        )
        with (
            patch.dict(
                server.OPTIONS,
                {"owner_failure_notifications_enabled": True},
            ),
            patch.object(
                server.engine,
                "gameplay_delivery_is_current",
                return_value=True,
            ),
            patch.object(server, "send_ready_webhook") as failure_handoff,
            patch.object(server.threading, "Timer"),
            patch.object(
                server.time,
                "time",
                return_value=max(
                    success["origin_hung_up_at"],
                    failure["origin_hung_up_at"],
                ) + 5,
            ),
        ):
            success_claim = {
                "job_id": success["job_id"],
                "attempt_id": success["attempt_id"],
                "transition_id": "",
            }
            self.assertEqual(
                self.post(
                    success_claim, self.token, "/delivery/claim"
                ).status,
                200,
            )
            self.assertEqual(
                self.post(
                    {**success_claim, "event": "origination_requested"},
                    self.token,
                    "/delivery/event",
                ).status,
                200,
            )

            for event in ("answered", "playback_started", "playback_completed"):
                self.assertEqual(
                    self.post(
                        {
                            "job_id": success["job_id"],
                            "attempt_id": success["attempt_id"],
                            "transition_id": "",
                            "event": event,
                        },
                        self.token,
                        "/delivery/event",
                    ).status,
                    200,
                )
            self.assertEqual(failure_handoff.call_count, 0)

            failure_claim = {
                "job_id": failure["job_id"],
                "attempt_id": failure["attempt_id"],
                "transition_id": "",
            }
            self.assertEqual(
                self.post(
                    failure_claim, self.token, "/delivery/claim"
                ).status,
                200,
            )
            self.assertEqual(
                self.post(
                    {**failure_claim, "event": "origination_requested"},
                    self.token,
                    "/delivery/event",
                ).status,
                200,
            )
            failure_event = {
                "job_id": failure["job_id"],
                "attempt_id": failure["attempt_id"],
                "transition_id": "",
                "event": "unanswered",
            }
            self.assertEqual(
                self.post(
                    failure_event,
                    self.token,
                    "/delivery/event",
                ).status,
                200,
            )
            self.assertEqual(
                self.post(
                    failure_event,
                    self.token,
                    "/delivery/event",
                ).status,
                200,
            )

        self.assertEqual(failure_handoff.call_count, 1)
        self.assertEqual(
            failure_handoff.call_args.kwargs["operational_failure"],
            {
                "processing_stage": "callback_delivery",
                "failure_category": "unanswered",
                "recovery_attempted": False,
                "diagnostic_reference": (
                    "preparation-progress/123456789013.json"
                ),
            },
        )
        self.assertFalse(failure_handoff.call_args.kwargs["callback_requested"])

    def test_unregistered_and_unreachable_events_trigger_precise_failure_handoffs(self):
        attempts = [
            (
                self.create_ready_delivery("123456789014", "c" * 32),
                "unregistered",
            ),
            (
                self.create_ready_delivery("123456789015", "d" * 32),
                "unreachable",
            ),
        ]
        with (
            patch.dict(
                server.OPTIONS,
                {"owner_failure_notifications_enabled": True},
            ),
            patch.object(
                server.engine,
                "gameplay_delivery_is_current",
                return_value=True,
            ),
            patch.object(server, "send_ready_webhook") as failure_handoff,
            patch.object(server.threading, "Timer"),
            patch.object(
                server.time,
                "time",
                return_value=max(
                    attempt["origin_hung_up_at"] for attempt, _ in attempts
                )
                + 5,
            ),
        ):
            for attempt, event in attempts:
                claim = {
                    "job_id": attempt["job_id"],
                    "attempt_id": attempt["attempt_id"],
                    "transition_id": "",
                }
                self.assertEqual(
                    self.post(claim, self.token, "/delivery/claim").status,
                    200,
                )
                self.assertEqual(
                    self.post(
                        {**claim, "event": "origination_requested"},
                        self.token,
                        "/delivery/event",
                    ).status,
                    200,
                )
                self.assertEqual(
                    self.post(
                        {**claim, "event": event},
                        self.token,
                        "/delivery/event",
                    ).status,
                    200,
                )

        self.assertEqual(failure_handoff.call_count, 2)
        self.assertEqual(
            {
                call.kwargs["operational_failure"]["failure_category"]
                for call in failure_handoff.call_args_list
            },
            {"unregistered", "unreachable"},
        )

    def test_superseded_gameplay_attempt_cannot_be_claimed_or_acknowledged(self):
        attempt = self.create_ready_delivery(
            "123456789012", "a" * 32, transition_id="b" * 32
        )
        payload = {
            "job_id": attempt["job_id"],
            "attempt_id": attempt["attempt_id"],
            "transition_id": attempt["transition_id"],
        }
        with (
            patch.object(server.engine, "gameplay_delivery_is_current", return_value=True),
            patch.object(
                server.engine,
                "gameplay_delivery_attempt_is_current",
                return_value=False,
            ),
            patch.object(server.time, "time", return_value=attempt["origin_hung_up_at"] + 5),
        ):
            self.assertEqual(
                self.post(payload, self.token, "/delivery/claim").status, 409
            )
            self.assertEqual(
                self.post(
                    {**payload, "event": "answered"},
                    self.token,
                    "/delivery/event",
                ).status,
                409,
            )
        self.assertEqual(
            server.DELIVERY_JOURNAL.get(attempt["job_id"])["status"],
            "cancelled",
        )

    def test_origin_hangup_event_is_channel_correlated_and_idempotent(self):
        attempt, _ = server.DELIVERY_JOURNAL.create(
            "123456789012", "a" * 32, "PJSIP-origin-exact"
        )
        payload = {
            "job_id": attempt["job_id"],
            "origin_channel_id": "PJSIP-origin-wrong",
            "event": "origin_hangup",
        }
        with patch.object(server.engine, "gameplay_delivery_is_current", return_value=True):
            self.assertEqual(
                self.post(payload, self.token, "/delivery/event").status, 409
            )
            payload["origin_channel_id"] = "PJSIP-origin-exact"
            self.assertEqual(
                self.post(payload, self.token, "/delivery/event").status, 200
            )
            self.assertEqual(
                self.post(payload, self.token, "/delivery/event").status, 200
            )
        self.assertIsNotNone(
            server.DELIVERY_JOURNAL.get(attempt["job_id"])["origin_hung_up_at"]
        )

    def test_origin_hangup_before_dial_response_is_correlated_by_channel(self):
        origin_channel_id = "PJSIP-origin-before-response"
        hangup = self.post(
            {
                "event": "origin_hangup",
                "origin_channel_id": origin_channel_id,
            },
            self.token,
            "/delivery/event",
        )
        self.assertEqual(hangup.status, 200)
        self.assertEqual(hangup.read(), b"pending")

        with patch.object(server.threading, "Timer") as timer_factory:
            response = self.post(
                {"code": "0001", "origin_channel_id": origin_channel_id},
                self.token,
            )
        self.assertEqual(response.status, 202)
        job_id = json.loads(response.read())["job_id"]
        attempt = server.DELIVERY_JOURNAL.get(job_id)
        self.assertIsNotNone(attempt["origin_hung_up_at"])
        self.assertEqual(
            attempt["events"][0]["event"], "caller_disconnected"
        )
        timer_factory.assert_called_once_with(
            server.ORIGIN_CALL_TIMEOUT_SECONDS,
            server._expire_origin_wait,
            args=(job_id, origin_channel_id),
        )
        timer_factory.return_value.start.assert_called_once()
        server.release_job_id(job_id)

    def test_origin_wait_times_out_if_hangup_ack_never_reaches_addon(self):
        attempt, _ = server.DELIVERY_JOURNAL.create(
            "123456789012", "a" * 32, "PJSIP-origin-timeout"
        )

        server._expire_origin_wait(
            attempt["job_id"], attempt["origin_channel_id"]
        )

        expired = server.DELIVERY_JOURNAL.get(attempt["job_id"])
        self.assertTrue(expired["origin_expired"])
        self.assertEqual(expired["status"], "expired")
        server.DELIVERY_COORDINATOR.cancel.assert_called_once_with(
            attempt["job_id"]
        )

    def test_restart_cancels_pending_delivery_without_rescheduling_it(self):
        attempt = self.create_ready_delivery(
            "123456789012", "a" * 32, transition_id=None
        )
        with patch.object(server, "send_ready_webhook") as ready_webhook:
            server.recover_interrupted_delivery_work()

        self.assertEqual(
            server.DELIVERY_JOURNAL.get(attempt["job_id"])["status"],
            "cancelled",
        )
        server.DELIVERY_COORDINATOR.cancel_all.assert_called_once_with()
        server.DELIVERY_COORDINATOR.consider.assert_not_called()
        ready_webhook.assert_not_called()

    def test_restart_reports_uncertain_special_ring_without_sending_again(self):
        job_id, attempt_id = "123456789012", "a" * 32
        server.DELIVERY_JOURNAL.reserve_visual_delivery(
            job_id, attempt_id, request_id="b" * 32, action="start",
            expected_state_version="c" * 32, purpose="special_ring_test",
            notification_service="notify.mobile_app_example",
            notification_target="owner",
        )
        server.DELIVERY_JOURNAL.set_notification_reference(job_id, attempt_id, "d" * 64)
        application = Mock()
        application._record_special_ring_test_report.return_value = True
        with patch.object(server, "AUDIO_MANAGEMENT_SERVER", Mock(mobile_application=application)):
            with patch.object(server, "send_ready_webhook") as ready_webhook:
                server.recover_interrupted_delivery_work()
        recovered = server.DELIVERY_JOURNAL.get(job_id)
        self.assertEqual(recovered["status"], "cancelled")
        self.assertEqual(recovered["mobile_notification_request_status"], "uncertain")
        application._record_special_ring_test_report.assert_called_once_with(
            "cancelled_after_restart", result=recovered["special_notification_result"]
        )
        ready_webhook.assert_not_called()

    def test_audio_cleanup_keeps_recent_files_latest_recording_and_queued_jobs(self):
        with tempfile.TemporaryDirectory() as directory:
            old_path = Path(directory) / "111111111111.wav"
            recent_path = Path(directory) / "222222222222.wav"
            pending_path = Path(directory) / "333333333333.wav"
            latest_path = Path(directory) / "last_call.wav"
            for path in (old_path, recent_path, pending_path, latest_path):
                path.write_bytes(b"audio")
            expired = time.time() - server.JOB_AUDIO_RETENTION_SECONDS - 1
            os.utime(old_path, (expired, expired))
            os.utime(pending_path, (expired, expired))
            server.pending_job_ids.add("333333333333")
            try:
                with patch.object(server.engine, "MEDIA_DIR", directory):
                    server.cleanup_old_job_audio()
            finally:
                server.pending_job_ids.discard("333333333333")

            self.assertFalse(old_path.exists())
            self.assertTrue(recent_path.exists())
            self.assertTrue(pending_path.exists())
            self.assertTrue(latest_path.exists())

    def test_legacy_christmas_preparation_is_authenticated_and_disabled(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            response = self.post({}, self.token, "/christmas/prepare")
            self.assertEqual(response.status, 410)
            self.assertEqual(self.post({}, path="/christmas/prepare").status, 401)
            self.assertTrue(server.work_queue.empty())

    def test_legacy_christmas_preparation_cannot_queue_generation(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            self.assertEqual(
                self.post({}, self.token, "/christmas/prepare").status, 410
            )
            self.assertEqual(
                self.post({}, self.token, "/christmas/prepare").status, 410
            )
            self.assertTrue(server.work_queue.empty())

    def test_legacy_christmas_callbacks_are_disabled(self):
        job_id = "123456789012"
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status(
                "ready", job_id=job_id, scheduled_started=True
            )
            self.assertEqual(
                self.post(
                    {"event": "ringing", "job_id": job_id},
                    self.token,
                    "/christmas/status",
                ).status,
                410,
            )
            self.assertEqual(
                self.post(
                    {"event": "ringing", "job_id": job_id},
                    self.token,
                    "/christmas/status",
                ).status,
                410,
            )
            self.assertEqual(
                self.post(
                    {"job_id": "999999999999", "rehearsal": "0"},
                    self.token,
                    "/christmas/answered",
                ).status,
                410,
            )
            self.assertEqual(
                server.engine.load_christmas_status()["status"], "ready"
            )
            self.assertEqual(
                self.post(
                    {"job_id": job_id, "rehearsal": "0"},
                    self.token,
                    "/christmas/answered",
                ).status,
                410,
            )
            self.assertEqual(
                server.engine.load_christmas_status()["status"], "ready"
            )

    def test_legacy_scheduled_call_claim_is_disabled(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        job_id = "123456789012"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status(
                "ringing", job_id=job_id, scheduled_started=True
            )
            response = self.post(
                {"job_id": job_id, "rehearsal": "false"},
                self.token,
                "/christmas/claim-call",
            )
            self.assertEqual(response.status, 410)
            self.assertFalse(
                server.engine.load_christmas_status()["call_attempt_active"]
            )

    def test_legacy_rehearsal_claim_is_disabled(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        job_id = "987654321098"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status(
                "ready", rehearsal_status="queued", rehearsal_job_id=job_id
            )
            self.assertEqual(
                self.post(
                    {"event": "rehearsal_ringing", "job_id": job_id},
                    self.token,
                    "/christmas/status",
                ).status,
                410,
            )
            self.assertEqual(
                self.post(
                    {"job_id": job_id, "rehearsal": "true"},
                    self.token,
                    "/christmas/claim-call",
                ).status,
                410,
            )
            self.assertEqual(
                self.post(
                    {"job_id": job_id, "rehearsal": "true"},
                    self.token,
                    "/christmas/claim-call",
                ).status,
                410,
            )
            self.assertEqual(
                self.post(
                    {"job_id": job_id, "rehearsal": "true"},
                    self.token,
                    "/christmas/answered",
                ).status,
                410,
            )
            status = server.engine.load_christmas_status()
            self.assertEqual(status["status"], "ready")
            self.assertEqual(status["rehearsal_status"], "queued")

    def test_worker_does_not_requeue_a_rehearsal_cancelled_while_queued(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        job_id = "987654321098"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status(
                "ready", rehearsal_status="cancelled", rehearsal_job_id=job_id
            )
            with patch.object(server.engine, "copy_christmas_opening") as copy_opening:
                self.assertFalse(
                    server.prepare_rehearsal_audio(job_id, "/tmp/rehearsal.wav")
                )
            copy_opening.assert_not_called()
            self.assertEqual(
                server.engine.load_christmas_status()["rehearsal_status"],
                "cancelled",
            )

    def test_worker_does_not_start_a_scheduled_call_cancelled_while_queued(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        job_id = "123456789012"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status(
                "cancelled", job_id=job_id, scheduled_started=True
            )
            self.assertFalse(server.scheduled_call_is_queued(job_id))

    def test_legacy_christmas_cancellation_is_disabled(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status(
                "answered",
                job_id="123456789012",
                scheduled_started=True,
            )
            response = self.post({}, self.token, "/christmas/cancel")
            self.assertEqual(response.status, 410)
            self.assertEqual(
                server.engine.load_christmas_status()["status"], "answered"
            )

    def test_legacy_manual_cancellation_does_not_mutate_status(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status(
                "ringing", job_id="123456789012"
            )
            response = self.post({}, self.token, "/christmas/cancel")
            self.assertEqual(response.status, 410)
            self.assertEqual(
                server.engine.load_christmas_status()["status"], "ringing"
            )

    def test_restart_recovery_stops_interrupted_calls_and_rehearsals(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status(
                "ringing",
                job_id="123456789012",
                scheduled_started=True,
                rehearsal_status="ringing",
                rehearsal_job_id="987654321098",
            )
            server.recover_interrupted_christmas_work()
            status = server.engine.load_christmas_status()

            self.assertEqual(status["status"], "failed")
            self.assertEqual(status["diagnostic"], "call_interrupted_by_restart")
            self.assertTrue(status["scheduled_started"])
            self.assertEqual(status["rehearsal_status"], "failed")
            self.assertEqual(
                self.post(
                    {"job_id": "123456789012", "rehearsal": "0"},
                    self.token,
                    "/christmas/answered",
                ).status,
                410,
            )

    def test_interrupted_advance_preparation_is_retryable_without_calling(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status("preparing", attempts=1)
            server.recover_interrupted_christmas_work()
            status = server.engine.load_christmas_status()
            self.assertEqual(status["status"], "failed")
            self.assertEqual(
                status["diagnostic"], "preparation_interrupted_by_restart"
            )
            self.assertFalse(status["scheduled_started"])
            self.assertEqual(
                self.post({}, self.token, "/christmas/prepare").status, 410
            )
            self.assertTrue(server.work_queue.empty())

    def test_legacy_rehearsal_endpoint_is_disabled(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status("ready", scheduled_started=True)
            with patch.object(server.engine, "load_christmas_prepared", return_value={}):
                response = self.post({}, self.token, "/christmas/rehearse")
            self.assertEqual(response.status, 410)
            self.assertTrue(server.work_queue.empty())

    def test_legacy_christmas_worker_jobs_are_rejected_without_processing(self):
        class StopWorker(Exception):
            pass

        class OneJobQueue:
            def __init__(self, code):
                self.code = code
                self.delivered = False

            def get(self):
                if self.delivered:
                    raise StopWorker
                self.delivered = True
                return "123456789012", self.code

            def task_done(self):
                return None

        for code in (
            "CHRISTMAS_PREPARE",
            "CHRISTMAS_PREPARE_FORCE",
            "CHRISTMAS_REHEARSAL",
            "SURPRISE_CHRISTMAS",
        ):
            with self.subTest(code=code):
                with (
                    patch.object(server, "work_queue", OneJobQueue(code)),
                    patch.object(server, "release_job_id") as release,
                    patch.object(server.engine, "prepare_christmas_case") as prepare,
                    patch.object(server.engine, "handle_dial") as handle_dial,
                ):
                    with self.assertRaises(StopWorker):
                        server.process_queue()
                release.assert_called_once_with("123456789012")
                prepare.assert_not_called()
                handle_dial.assert_not_called()

    def test_scheduled_christmas_dial_is_disabled_inside_the_window(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status("ready")
            with patch.object(server, "datetime") as mocked_datetime:
                mocked_datetime.now.return_value = datetime(
                    2026, 12, 24, 20, 0, tzinfo=timezone.utc
                )
                with patch.object(
                    server.engine, "load_christmas_prepared", return_value={}
                ):
                    response = self.post(
                        {"code": "SURPRISE_CHRISTMAS"}, self.token
                    )
                self.assertEqual(response.status, 410)
                self.assertTrue(server.work_queue.empty())
                self.assertEqual(
                    server.engine.load_christmas_status()["status"], "ready"
                )

    def test_scheduled_christmas_dial_is_disabled_outside_the_window(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status("ready")
            with patch.object(server, "datetime") as mocked_datetime:
                mocked_datetime.now.return_value = datetime(
                    2026, 12, 25, 20, 0, tzinfo=timezone.utc
                )
                response = self.post(
                    {"code": "SURPRISE_CHRISTMAS"}, self.token
                )
            self.assertEqual(response.status, 410)
            self.assertTrue(server.work_queue.empty())

    def test_scheduled_christmas_dial_does_not_read_legacy_prepared_audio(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            server.engine.set_christmas_status("ready")
            with patch.object(server, "datetime") as mocked_datetime:
                mocked_datetime.now.return_value = datetime(
                    2026, 12, 24, 20, 0, tzinfo=timezone.utc
                )
                with patch.object(
                    server.engine,
                    "load_christmas_prepared",
                    side_effect=FileNotFoundError,
                ):
                    response = self.post(
                        {"code": "SURPRISE_CHRISTMAS"}, self.token
                    )
            self.assertEqual(response.status, 410)
            self.assertTrue(server.work_queue.empty())
            self.assertEqual(
                server.engine.load_christmas_status()["status"], "ready"
            )

    def test_private_status_endpoint_requires_the_request_token(self):
        status_path = Path(self.temporary_directory.name) / "christmas_status.json"
        with patch.object(server.engine, "CHRISTMAS_STATUS_FILE", str(status_path)):
            self.assertEqual(self.get("/christmas/status").status, 401)
            response = self.get("/christmas/status", self.token)
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.read())["status"], "not_prepared")


if __name__ == "__main__":
    unittest.main()
