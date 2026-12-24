import hashlib
import io
import json
import os
import struct
import tempfile
import threading
import time
import uuid
import unittest
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from types import SimpleNamespace
from unittest.mock import patch

from mystery_phone import (
    audio_library,
    audio_management,
    creative_resources,
    engine,
    prepared_adventures,
    supervisor_notifications,
)
from mystery_phone.mobile_interface import BooMyersApplication, MobileInterfaceError
from mystery_phone.prepared_fixture import FIXTURE_ID, build_fixture_package
from mystery_phone.delivery import DeliveryJournal
from mystery_phone.batch_producer import BatchProducer, _batch_next_action


def _read_wav(path):
    with wave.open(str(path), "rb") as audio:
        channels = audio.getnchannels()
        sample_width = audio.getsampwidth()
        sample_rate = audio.getframerate()
        frame_count = audio.getnframes()
        pcm = audio.readframes(frame_count)
    return channels, sample_width, sample_rate, frame_count, pcm


class MobilePublicAccessTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared"
        )
        package = build_fixture_package(self.root / "fixture.zip")
        result = self.store.import_packages([package])[0]
        self.assertEqual(result["import_operation_status"], "imported")
        self.revision = result["revision"]

    def test_special_adventures_stay_out_of_public_menus_until_explicitly_active(self):
        source = build_fixture_package(
            self.root / "special-fixture.zip",
            adventure_id="private-special-fixture",
            event_kind="special",
        )
        imported = self.store.import_packages([source])[0]
        self.assertEqual(self.store.active_special_adventures(), [])
        self.assertNotIn(
            "private-special-fixture",
            {item["adventure_id"] for item in self.store.public_adventures()},
        )

        self.store.publish_special(
            "private-special-fixture",
            imported["revision"],
            confirm=True,
        )
        self.store.activate_special(
            "private-special-fixture",
            imported["revision"],
            confirm=True,
        )
        self.assertEqual(
            [
                item["adventure_id"]
                for item in self.store.active_special_adventures()
            ],
            ["private-special-fixture"],
        )
        self.assertNotIn(
            "private-special-fixture",
            {item["adventure_id"] for item in self.store.public_adventures()},
        )

    def test_disabled_adventure_is_visible_only_to_its_pinned_session(self):
        registry = self.store._read_registry()
        registry["adventures"][FIXTURE_ID]["enabled"] = False
        self.store._write_registry(registry)

        self.assertIsNone(self.store.public_adventure(FIXTURE_ID))
        pinned = self.store.public_adventure(
            FIXTURE_ID, self.revision, allow_pinned=True
        )

        self.assertEqual(pinned["adventure_id"], FIXTURE_ID)
        self.assertEqual(pinned["revision"], self.revision)
        self.assertNotIn("case", pinned)
        self.assertIsNone(
            self.store.public_adventure(
                FIXTURE_ID, self.revision + 1, allow_pinned=True
            )
        )

    def test_puzzle_history_export_is_optional_and_spoiler_free(self):
        source = build_fixture_package(
            self.root / "history-source.zip",
            adventure_id="history-mechanic-reuse",
        )
        with zipfile.ZipFile(source, "r") as archive:
            files = {
                entry.filename: archive.read(entry)
                for entry in archive.infolist()
                if not entry.is_dir()
            }
        adventure = json.loads(files["adventure.json"])
        for stage in adventure["case"]["stages"]:
            stage["puzzle_mechanic_id"] = "counted-details"
        files["adventure.json"] = json.dumps(
            adventure, ensure_ascii=False, sort_keys=True, indent=2
        ).encode("utf-8")
        manifest = json.loads(files["manifest.json"])
        manifest["files"] = {
            name: hashlib.sha256(content).hexdigest()
            for name, content in sorted(files.items())
            if name != "manifest.json"
        }
        files["manifest.json"] = json.dumps(
            manifest, sort_keys=True, indent=2
        ).encode("utf-8")
        package = self.root / "history-with-mechanics.zip"
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, content in sorted(files.items()):
                archive.writestr(name, content)

        imported = self.store.import_packages([package])[0]
        self.assertEqual(imported["import_operation_status"], "imported")
        history = self.store.public_puzzle_history()
        exported = next(
            item for item in history
            if item["adventure_id"] == "history-mechanic-reuse"
        )
        self.assertEqual(
            set(exported),
            {
                "adventure_id",
                "revision",
                "title",
                "theme_id",
                "difficulty",
                "imported_at",
                "played_at",
                "removed_from_library",
                "removed_at",
                "voices",
                "puzzle_mechanic_ids",
                "puzzle_families",
                "listening_stages",
                "keypad_word_stages",
                "story_dna",
            },
        )
        self.assertEqual(
            exported["puzzle_mechanic_ids"],
            ["counted-details", "counted-details"],
        )
        self.assertNotIn("codes_used", exported)
        serialized = json.dumps(exported)
        for spoiler in ("answer", "hint", "proof", "caller_speech", "text"):
            self.assertNotIn(spoiler, serialized)

    def test_safe_import_result_preserves_exact_playback_event_error_code(self):
        result = BooMyersApplication._safe_result({
            "package_index": 1,
            "package_id": f"{FIXTURE_ID}@1",
            "import_operation_status": "failed",
            "validation_status": "failed",
            "publication_status": "not_published",
            "playback_readiness": "not_ready",
            "failed_condition": {
                "code": "playback_event_missing",
                "field": "playback_events.stage:2",
                "expected": "required event",
                "actual": "missing",
            },
            "existing_content_preserved": True,
            "retry_possible": False,
            "next_action": "review_package",
        })

        self.assertEqual(
            result["failed_condition"]["code"], "playback_event_missing"
        )
        self.assertEqual(
            result["failed_condition"]["field"], "playback_events.stage:2"
        )

    def test_gameplay_archive_and_production_errors_include_recovery_steps(self):
        rate_limit = MobileInterfaceError(
            "provider_rate_limited",
            "Google AI Studio rejected the speech request.",
            status=429,
        )
        self.assertIn("8:00 AM UK time", rate_limit.next_action)
        self.assertIn("midnight Pacific Time", rate_limit.next_action)
        self.assertIn("Resume the saved plan", rate_limit.next_action)
        self.assertIn(
            "8:00 AM UK time",
            _batch_next_action("provider_rate_limited"),
        )
        self.assertIn(
            "Replay Scene",
            MobileInterfaceError(
                "paused_adventure_conflict",
                "The saved adventure is paused.",
                status=409,
            ).next_action,
        )

        response = {}
        handler = SimpleNamespace(
            _path=lambda: "/api/audio-library/recordings",
            _send_json=lambda status, body: response.update(
                status=status,
                body=body,
            ),
        )
        audio_management.AudioLibraryManagementHandler._send_error(
            handler,
            429,
            "The speech request was rate limited.",
            code="provider_rate_limited",
        )
        self.assertEqual(response["status"], 429)
        self.assertIn(
            "8:00 AM UK time",
            response["body"]["next_action"],
        )

        audio_management.AudioLibraryManagementHandler._send_error(
            handler,
            404,
            "The approved recording asset is missing.",
            code="recording_asset_missing",
        )
        self.assertIn(
            "Open the Sound Archive",
            response["body"]["next_action"],
        )


class SoundArchiveIngressTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.library = audio_library.AudioLibrary(
            self.root / "audio_library",
            low_space_min_bytes=0,
        )
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared",
            shared_asset_resolver=self.library.is_revision_available,
        )
        self.producer = BatchProducer(self.library, self.root, store=self.store)
        self.server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            audio_management.AudioLibraryManagementHandler,
            self.library,
            object(),
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
            batch_producer=self.producer,
        )
        self.server_thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True,
        )
        self.server_thread.start()
        self.addCleanup(self._stop_server)
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self.ingress_path = "/api/hassio_ingress/" + ("c" * 24)

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=3)

    def _get(self, path):
        request = Request(
            self.base_url + self.ingress_path + path,
            headers={"X-Ingress-Path": self.ingress_path},
        )
        with urlopen(request, timeout=15) as response:
            body = response.read()
            return response.status, body, response.headers

    def _add_ringtone(self):
        return self.library.get_asset("shared.ringtone.rotary_twin_bell")

    def test_mobile_service_discovery_is_ingress_only_and_has_manual_fallback(self):
        path = "/api/boomyers/mobile-notification-services"
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": ""}):
            status, content, headers = self._get(path)
        result = json.loads(content)
        self.assertEqual(status, 200)
        self.assertFalse(result["available"])
        self.assertEqual(result["services"], [])
        self.assertIn("yourself", result["next_action"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        with self.assertRaises(HTTPError) as error:
            urlopen(self.base_url + path, timeout=5)
        self.assertEqual(error.exception.code, 403)
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": ""}):
            status, content, _ = self._get("/api/boomyers/mobile-panel-info")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(content)["available"])

    def test_special_call_emblem_is_served_through_ingress(self):
        status, content, headers = self._get("/special-call-emblem.png")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "image/png")
        self.assertEqual(content, Path(audio_management.__file__).with_name("icon.png").read_bytes())

    def test_mobile_call_emblem_download_has_safe_attachment_headers(self):
        status, content, headers = self._get(
            "/api/boomyers/mobile-call-emblem.png"
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "image/png")
        self.assertEqual(headers["Content-Length"], str(len(content)))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(
            content,
            Path(audio_management.__file__).with_name("icon.png").read_bytes(),
        )

    def test_owner_http_request_can_activate_and_clear_guest_lock(self):
        self.server.options["owner_ha_usernames"] = ["owner-account"]

        def request(path, body):
            return urlopen(Request(
                self.base_url + self.ingress_path + path,
                data=json.dumps(body).encode(),
                method="POST",
                headers={
                    "X-Ingress-Path": self.ingress_path,
                    "X-Remote-User-Name": "owner-account",
                    "Content-Type": "application/json",
                    "X-BooMyers-Request": "same-origin",
                },
            ), timeout=5)

        with request("/api/boomyers/guest-lock", {
            "enabled": True,
            "title": "   ",
            "auto_unlock_at": "2099-01-01T00:00:00Z",
            "active_session_only": False,
        }) as response:
            active = json.loads(response.read())
        self.assertTrue(active["active"])
        self.assertEqual(active["title"], "BooMyers Manor Exchange")
        with request("/api/boomyers/guest-preview", {
            "enabled": True,
        }) as response:
            self.assertIn("boomyers_guest_preview=1", response.headers["Set-Cookie"])
        with request("/api/boomyers/guest-preview", {
            "enabled": False,
        }) as response:
            self.assertIn("boomyers_guest_preview=", response.headers["Set-Cookie"])
        with request("/api/boomyers/guest-lock", {
            "enabled": False, "lock_id": active["lock_id"],
        }) as response:
            cleared = json.loads(response.read())
        self.assertFalse(cleared["active"])
        self.assertFalse(self.server.special_event_lock.state()["active"])

    def test_live_dispatch_and_state_read_do_not_deadlock(self):
        state_entered = threading.Event()
        release_state = threading.Event()
        completed = []
        failures = []

        class ConcurrentApplication:
            def __init__(self):
                self._lock = threading.RLock()
                self._silent_test_lock = threading.RLock()
                self.engine = SimpleNamespace(load_state=lambda: None)
                self.delivery_journal = None

            def state(self):
                state_entered.set()
                if not release_state.wait(5):
                    raise TimeoutError("state request was not released")
                with self._lock:
                    return {"ready": True}

            def dispatch_special_ring_test(self, body):
                with self._silent_test_lock, self._lock:
                    return {"status": "sent", "mode": body["mode"]}

            def record_report(self, failure=None):
                return True

        self.server.options["owner_ha_usernames"] = ["owner-account"]
        self.server.mobile_application = ConcurrentApplication()
        base_headers = {
            "X-Ingress-Path": self.ingress_path,
            "X-Remote-User-Name": "owner-account",
        }

        def fetch_state():
            request = Request(
                self.base_url + self.ingress_path + "/api/boomyers/state",
                headers=base_headers,
            )
            with urlopen(request, timeout=5) as response:
                completed.append(("state", json.loads(response.read())))

        def dispatch():
            request = Request(
                self.base_url
                + self.ingress_path
                + "/api/boomyers/special-dispatch",
                data=json.dumps({
                    "mode": "live_special",
                    "guest_lock": True,
                    "service": "notify.mobile_app_example",
                    "main_adventure_id": "dispatch-main",
                }).encode(),
                method="POST",
                headers={
                    **base_headers,
                    "Content-Type": "application/json",
                    "X-BooMyers-Request": "same-origin",
                },
            )
            with urlopen(request, timeout=5) as response:
                completed.append(("dispatch", json.loads(response.read())))

        state_thread = threading.Thread(
            target=lambda: self._capture_thread_failure(fetch_state, failures)
        )
        dispatch_thread = threading.Thread(
            target=lambda: self._capture_thread_failure(dispatch, failures)
        )
        state_thread.start()
        self.assertTrue(state_entered.wait(5))
        dispatch_thread.start()
        try:
            with self.server.special_event_lock._access:
                activation_started = self.server.special_event_lock._access.wait_for(
                    lambda: self.server.special_event_lock._activation_pending,
                    timeout=3,
                )
        finally:
            release_state.set()
        state_thread.join(timeout=5)
        dispatch_thread.join(timeout=5)
        try:
            self.assertTrue(activation_started, "dispatch did not enter lock activation")
            self.assertFalse(state_thread.is_alive(), "state request deadlocked")
            self.assertFalse(dispatch_thread.is_alive(), "dispatch request deadlocked")
            self.assertEqual(failures, [])
            self.assertEqual({name for name, _ in completed}, {"state", "dispatch"})
            self.assertTrue(self.server.special_event_lock.state()["active"])
        finally:
            lock_state = self.server.special_event_lock.state()
            if lock_state["active"]:
                self.server.special_event_lock.clear(lock_state["lock_id"])

    @staticmethod
    def _capture_thread_failure(operation, failures):
        try:
            operation()
        except Exception as error:
            failures.append(error)

    def test_live_dispatch_conflict_does_not_leave_guest_lock_active(self):
        self.server.options["owner_ha_usernames"] = ["owner-account"]
        journal = DeliveryJournal(self.root / "dispatch-deliveries.json")
        self.server.mobile_application = BooMyersApplication(engine, journal)
        request = Request(
            self.base_url + self.ingress_path + "/api/boomyers/special-dispatch",
            data=json.dumps({
                "mode": "live_special",
                "service": "notify.mobile_app_example",
                "main_adventure_id": "unavailable-special",
            }).encode(),
            method="POST",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "X-Remote-User-Name": "owner-account",
                "X-BooMyers-Request": "same-origin",
                "Content-Type": "application/json",
            },
        )
        with patch.object(engine, "load_state", return_value={"terminal_outcome": None}):
            with self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=5)

        self.assertEqual(error.exception.code, 409)
        self.assertFalse(self.server.special_event_lock.state()["active"])
        self.assertEqual(journal.all_attempts(), [])

    def test_special_call_choices_and_dispatch_are_owner_only(self):
        requests = (
            ("GET", "/api/boomyers/special-dispatch/adventures"),
            ("POST", "/api/boomyers/special-dispatch"),
        )
        for method, path in requests:
            with self.subTest(method=method, path=path):
                request = Request(
                    self.base_url + self.ingress_path + path,
                    data=b"{}" if method == "POST" else None,
                    method=method,
                    headers={
                        "X-Ingress-Path": self.ingress_path,
                        "X-BooMyers-Request": "same-origin",
                        "Content-Type": "application/json",
                    },
                )
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=5)
                self.assertEqual(error.exception.code, 403)
                body = json.loads(error.exception.read())
                self.assertEqual(body["code"], "owner_access_required")

    def test_nonowners_are_denied_non_christmas_special_controls(self):
        requests = (
            ("GET", "/api/boomyers/special-events"),
            ("POST", "/api/boomyers/special-events/activate"),
            ("POST", "/api/boomyers/special-events/deactivate"),
        )
        for method, path in requests:
            with self.subTest(method=method, path=path):
                request = Request(
                    self.base_url + self.ingress_path + path,
                    data=(
                        json.dumps({
                            "adventure_id": "operator-welcome",
                            "revision": 1,
                            "confirm": True,
                        }).encode()
                        if method == "POST"
                        else None
                    ),
                    method=method,
                    headers={
                        "X-Ingress-Path": self.ingress_path,
                        "X-BooMyers-Request": "same-origin",
                        "Content-Type": "application/json",
                    },
                )
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=5)
                self.assertEqual(error.exception.code, 403)
                self.assertEqual(
                    json.loads(error.exception.read())["code"],
                    "owner_access_required",
                )

    def test_guest_lockdown_blocks_non_christmas_special_controls(self):
        self.server.options["owner_ha_usernames"] = ["owner-account"]
        self.server.special_event_lock.activate("Private call")
        requests = (
            ("GET", "/api/boomyers/special-events"),
            ("POST", "/api/boomyers/special-events/activate"),
            ("POST", "/api/boomyers/special-events/deactivate"),
        )
        for method, path in requests:
            with self.subTest(method=method, path=path):
                request = Request(
                    self.base_url + self.ingress_path + path,
                    data=(
                        json.dumps({
                            "adventure_id": "operator-welcome",
                            "revision": 1,
                            "confirm": True,
                        }).encode()
                        if method == "POST"
                        else None
                    ),
                    method=method,
                    headers={
                        "X-Ingress-Path": self.ingress_path,
                        "X-Remote-User-Name": "owner-account",
                        "X-BooMyers-Request": "same-origin",
                        "Content-Type": "application/json",
                    },
                )
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=5)
                self.assertEqual(error.exception.code, 403)
                self.assertEqual(
                    json.loads(error.exception.read())["code"],
                    "guest_lockdown_active",
                )
        self.server.special_event_lock.clear(
            self.server.special_event_lock.state()["lock_id"]
        )

    def test_guest_lockdown_special_events_error_is_spoiler_free_for_guests(self):
        self.server.options["owner_ha_usernames"] = ["owner-account"]
        self.server.special_event_lock.activate("Private call")
        request = Request(
            self.base_url + self.ingress_path + "/api/boomyers/special-events",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "X-BooMyers-Request": "same-origin",
            },
        )
        with self.assertRaises(HTTPError) as guest_error:
            urlopen(request, timeout=5)
        self.assertEqual(guest_error.exception.code, 403)
        guest_body = json.loads(guest_error.exception.read())
        self.assertEqual(guest_body["code"], "guest_locked")
        self.assertNotIn("christmas", json.dumps(guest_body).lower())
        self.assertNotIn("special", json.dumps(guest_body).lower())

        owner_request = Request(
            self.base_url + self.ingress_path + "/api/boomyers/special-events",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "X-Remote-User-Name": "owner-account",
                "X-BooMyers-Request": "same-origin",
            },
        )
        with self.assertRaises(HTTPError) as owner_error:
            urlopen(owner_request, timeout=5)
        self.assertEqual(owner_error.exception.code, 403)
        self.assertEqual(
            json.loads(owner_error.exception.read())["code"],
            "guest_lockdown_active",
        )
        self.server.special_event_lock.clear(
            self.server.special_event_lock.state()["lock_id"]
        )

    def test_guest_lock_omits_dashboard_and_blocks_non_call_apis(self):
        self.server.special_event_lock.activate("A special call")
        _, html, _ = self._get("/")
        _, state, _ = self._get("/api/boomyers/guest-state")
        self.assertIn(b"special-guest.js", html)
        self.assertEqual(json.loads(state)["title"], "A special call")
        for content in (html, state):
            content = content.lower().replace(b"theme-color", b"ui-color")
            for forbidden in (b"theme", b"adventure", b"catalogue", b"archive"):
                self.assertNotIn(forbidden, content)
        for method, path in (
            ("GET", "/api/boomyers/state"),
            ("GET", "/api/options"),
            ("GET", "/api/boomyers/mobile-notification-services"),
            ("GET", "/api/boomyers/audio/" + "a" * 32),
            ("POST", "/api/boomyers/actions"),
            ("PATCH", "/api/assets/example"),
            ("PUT", "/api/assets/example/recording"),
            ("DELETE", "/api/assets/example"),
        ):
            with self.subTest(method=method, path=path):
                request = Request(
                    self.base_url + self.ingress_path + path,
                    data=b"{}" if method != "GET" else None,
                    method=method,
                    headers={"X-Ingress-Path": self.ingress_path},
                )
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=5)
                self.assertEqual(error.exception.code, 403)
                response = error.exception.read().lower()
                for forbidden in (b"theme", b"adventure", b"catalogue", b"archive"):
                    self.assertNotIn(forbidden, response)
        _, redirected, _ = self._get("/sound-archive")
        self.assertEqual(redirected, html)

    def test_guest_lock_owner_name_pin_and_preview_are_isolated(self):
        self.server.options.update({
            "owner_ha_usernames": ["owner-account"],
            "guest_lock_owner_pin": "2468",
        })
        self.server.special_event_lock.activate("A special call")

        def request(path, *, method="GET", body=None, extra_headers=None):
            headers = {"X-Ingress-Path": self.ingress_path}
            headers.update(extra_headers or {})
            if body is not None:
                headers.update({
                    "Content-Type": "application/json",
                    "X-BooMyers-Request": "same-origin",
                })
            return urlopen(Request(
                self.base_url + self.ingress_path + path,
                data=json.dumps(body).encode() if body is not None else None,
                method=method,
                headers=headers,
            ), timeout=5)

        owner_headers = {"X-Remote-User-Name": "owner-account"}
        with request("/", extra_headers=owner_headers) as response:
            self.assertIn(b"boomyers.js", response.read())
        spoof_headers = {
            "X-Remote-User-Name": "another-account",
            "X-Remote-User-Display-Name": "owner-account",
        }
        with request("/", extra_headers=spoof_headers) as response:
            self.assertIn(b"special-guest.js", response.read())
        with self.assertRaises(HTTPError) as denied:
            request("/api/boomyers/guest-lock-state", extra_headers=spoof_headers)
        self.assertEqual(denied.exception.code, 403)
        self.assertEqual(
            json.loads(denied.exception.read())["current_ha_username"],
            "another-account",
        )
        with request("/", extra_headers={
            "X-Remote-User-Name": "OWNER-ACCOUNT",
        }) as response:
            self.assertIn(b"boomyers.js", response.read())
        self.server.mobile_application = SimpleNamespace(state=lambda: {})
        with request("/api/boomyers/state", extra_headers={
            "X-Remote-User-Name": "OWNER-ACCOUNT",
        }) as response:
            self.assertEqual(
                json.loads(response.read())["current_ha_username"],
                "OWNER-ACCOUNT",
            )
        with request(
            "/api/boomyers/guest-preview", method="POST",
            body={"enabled": True}, extra_headers=owner_headers,
        ) as response:
            preview_cookie = response.headers.get("Set-Cookie").split(";", 1)[0]
        preview_headers = {**owner_headers, "Cookie": preview_cookie}
        with request("/", extra_headers=preview_headers) as response:
            self.assertIn(b"special-guest.js", response.read())
        with request(
            "/api/boomyers/guest-preview", method="POST",
            body={"enabled": False}, extra_headers=preview_headers,
        ) as response:
            self.assertIn("Max-Age=0", response.headers.get("Set-Cookie"))
        with request(
            "/api/boomyers/guest-unlock", method="POST",
            body={"pin": "2468"},
            extra_headers={"X-Remote-User-Id": "user-one", "X-Forwarded-Proto": "https"},
        ) as response:
            owner_cookie = response.headers.get_all("Set-Cookie")[0]
            self.assertIn("HttpOnly", owner_cookie)
            self.assertIn("SameSite=Strict", owner_cookie)
            self.assertIn("Secure", owner_cookie)
        cookie = owner_cookie.split(";", 1)[0]
        with request("/", extra_headers={
            "Cookie": cookie, "X-Remote-User-Id": "user-one",
        }) as response:
            self.assertIn(b"boomyers.js", response.read())
        with request("/", extra_headers={
            "Cookie": cookie, "X-Remote-User-Id": "user-two",
        }) as response:
            self.assertIn(b"special-guest.js", response.read())

    def test_corrupt_guest_lock_blocks_all_access_instead_of_exposing_dashboard(self):
        self.server.special_event_lock.path.write_text("{", encoding="utf-8")
        with self.assertRaises(HTTPError) as error:
            self._get("/")
        self.assertEqual(error.exception.code, 503)
        self.assertNotIn(b"boomyers.js", error.exception.read())

    def test_mobile_ringtone_download_has_local_audio_cadence_and_safe_headers(self):
        self._add_ringtone()
        status, content, headers = self._get("/api/boomyers/mobile-ringtone.wav")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "audio/wav")
        self.assertEqual(
            headers["Content-Disposition"],
            'attachment; filename="boomyers-mobile-ringtone.wav"',
        )
        self.assertEqual(int(headers["Content-Length"]), len(content))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        with wave.open(io.BytesIO(content), "rb") as ringtone:
            self.assertEqual((ringtone.getnchannels(), ringtone.getsampwidth()), (1, 2))
            rate = ringtone.getframerate()
            self.assertEqual(rate, 8000)
            self.assertGreaterEqual(ringtone.getnframes() / rate, 16)
            self.assertLessEqual(ringtone.getnframes() / rate, 20.5)
            samples = [
                value for (value,) in struct.iter_unpack(
                    "<h", ringtone.readframes(ringtone.getnframes())
                )
            ]
        zero_runs = []
        run = 0
        for sample in samples:
            if sample == 0:
                run += 1
            elif run:
                zero_runs.append(run)
                run = 0
        zero_runs.append(run)
        self.assertGreaterEqual(sum(run >= rate * 1.7 for run in zero_runs), 5)
        self.assertGreater(max(abs(sample) for sample in samples), 1000)
        report = self.root / "test-results" / "mobile-ringtone" / "latest.txt"
        self.assertIn("successful", report.read_text(encoding="utf-8"))
        status, content, headers = self._get("/api/boomyers/mobile-ringtone/report")
        self.assertEqual(status, 200)
        self.assertIn("successful", content.decode("utf-8"))
        self.assertEqual(
            headers["Content-Disposition"],
            'attachment; filename="boomyers-ringtone-report.txt"',
        )

    def test_mobile_ringtone_is_built_from_verified_master_not_replaced_derivative(self):
        asset = self._add_ringtone()
        _, expected, _ = self._get("/api/boomyers/mobile-ringtone.wav")
        replacement = io.BytesIO()
        with wave.open(replacement, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 24000)
        self.library._safe_path(asset["telephone_file_reference"]).write_bytes(
            replacement.getvalue()
        )
        _, actual, _ = self._get("/api/boomyers/mobile-ringtone.wav")
        self.assertEqual(actual, expected)

    def test_seeded_ringtone_is_not_implicitly_selected_for_adventures(self):
        theme_id = next(iter(creative_resources.THEME_PROFILES))
        self.assertEqual(
            self.library.prompt_catalog(theme_id, categories="ringtone"),
            [],
        )
        self.assertIsNone(self.library.select_cue_by_tags(
            "call",
            "british twin bell ringtone",
            theme_id,
            category="ringtone",
        ))

    def test_mobile_ringtone_download_fails_closed_for_missing_disabled_and_bad_audio(self):
        path = "/api/boomyers/mobile-ringtone.wav"
        get_asset = self.library.get_asset
        with patch.object(
            self.library,
            "get_asset",
            side_effect=lambda asset_id: (
                None if asset_id == "shared.ringtone.rotary_twin_bell"
                else get_asset(asset_id)
            ),
        ):
            with self.assertRaises(HTTPError) as missing:
                self._get(path)
        self.assertEqual(missing.exception.code, 503)
        self.assertEqual(json.loads(missing.exception.read())["code"], "mobile_ringtone_unavailable")
        report = self.root / "test-results" / "mobile-ringtone" / "latest.txt"
        self.assertIn("failed", report.read_text(encoding="utf-8"))

        asset = self._add_ringtone()
        self.library.disable_asset(asset["id"], asset["metadata_revision"])
        with self.assertRaises(HTTPError) as disabled:
            self._get(path)
        self.assertEqual(disabled.exception.code, 503)

        self.library.update_metadata(asset["id"], {"enabled": True})
        asset = self.library.get_asset(asset["id"])
        self.library._safe_path(asset["file_reference"]).write_bytes(
            b"not the verified master" * 4
        )
        with self.assertRaises(HTTPError) as damaged:
            self._get(path)
        self.assertEqual(damaged.exception.code, 503)
        self.assertIn("failed", report.read_text(encoding="utf-8"))

    def test_mobile_ringtone_reports_a_failed_report_write(self):
        self._get("/api/boomyers/mobile-ringtone.wav")
        with patch.object(
            audio_management.prepared_adventures,
            "_write_atomic",
            side_effect=OSError("private storage detail"),
        ):
            with self.assertRaises(HTTPError) as failed:
                self._get("/api/boomyers/mobile-ringtone.wav")
        self.assertEqual(failed.exception.code, 503)
        body = json.loads(failed.exception.read())
        self.assertEqual(body["code"], "mobile_ringtone_report_unavailable")
        self.assertNotIn("private storage detail", json.dumps(body))

    def test_sound_archive_page_load_get_burst_completes_through_ingress(self):
        status, collection_body, _ = self._get(
            "/api/preparations/collections"
        )
        self.assertEqual(status, 200)
        collections = json.loads(collection_body)
        paths = [
            "/sound-archive/",
            "/audio_library.js",
            "/boomyers.css",
            "/favicon.ico",
            "/api/options",
            "/api/diagnostics",
            "/api/audio-library/recordings",
            "/api/preparations/collections",
            "/api/preparations/jobs",
            "/api/speech/batch-plan",
            "/api/audio-library/recordings?character=shared",
            "/api/audio-library/recordings?theme=shared",
            "/api/audio-library/recordings?category=sfx",
        ]
        if collections:
            paths.append(
                "/api/preparations/collections/"
                + collections[0]["id"]
            )

        def fetch(path):
            return path, self._get(path)

        with ThreadPoolExecutor(max_workers=len(paths)) as executor:
            responses = list(executor.map(fetch, paths))

        for path, (status, body, headers) in responses:
            with self.subTest(path=path):
                self.assertEqual(status, 204 if path == "/favicon.ico" else 200)
                if "Content-Length" in headers:
                    self.assertEqual(len(body), int(headers["Content-Length"]))

    def test_shared_filter_and_catalogue_export_are_accurate(self):
        status, body, _ = self._get(
            "/api/audio-library/recordings?character=shared"
        )
        self.assertEqual(status, 200)
        shared_recordings = json.loads(body)
        self.assertTrue(shared_recordings)
        self.assertTrue(all(
            not recording["characters"] for recording in shared_recordings
        ))
        self.assertNotIn(
            "resident_evil.mrx.footsteps",
            {recording["id"] for recording in shared_recordings},
        )
        clock = next(
            recording for recording in shared_recordings
            if recording["id"] == "shared.clock.chime"
        )
        self.assertEqual(clock["display_name"], "Clock Chime")

        status, body, _ = self._get(
            "/api/audio-library/recordings?theme=shared"
        )
        self.assertEqual(status, 200)
        theme_shared = json.loads(body)
        self.assertTrue(theme_shared)
        self.assertTrue(all(not recording["themes"] for recording in theme_shared))

        status, body, headers = self._get(
            "/api/audio-library/catalogue.json"
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            headers["Content-Type"],
            "application/json; charset=utf-8",
        )
        self.assertEqual(
            headers["Content-Disposition"],
            'attachment; filename="boomyers-sound-archive-catalogue.json"',
        )
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        catalogue = json.loads(body)
        self.assertIn("naming_convention", catalogue)
        self.assertTrue(catalogue["recordings"])
        expected_fields = {
            "asset_id",
            "revision",
            "title",
            "category",
            "theme_associations",
            "character_associations",
            "enabled",
            "validation_status",
            "usage_count",
            "duration_seconds",
            "default_gain_db",
            "speech_overlap_behavior",
            "alternative_group",
            "overrides_asset_ids",
        }
        self.assertTrue(
            expected_fields.issubset(catalogue["recordings"][0])
        )
        first = catalogue["recordings"][0]
        self.assertTrue(first["asset_id"])

        status, body, headers = self._get("/api/attributions.csv")
        self.assertEqual(status, 200)
        self.assertEqual(
            headers["Content-Type"],
            "text/csv; charset=utf-8",
        )
        self.assertEqual(
            headers["Content-Disposition"],
            'attachment; filename="audio-library-attributions.csv"',
        )
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertTrue(body.removeprefix(b"\xef\xbb\xbf").startswith(b"asset_id,"))
        asset = self.library.get_asset(first["asset_id"])
        self.assertEqual(first["revision"], asset["revision"])

    def test_production_plan_ingress_preflight_suggests_closest_asset(self):
        source_package = build_fixture_package(
            self.root / "preflight-fixture.zip",
            adventure_id="sound-archive-preflight-fixture",
        )
        with zipfile.ZipFile(source_package) as archive:
            adventure = json.loads(archive.read("adventure.json"))
        provider_setup_calls = []
        self.producer.execute_provider_factory = (
            lambda: provider_setup_calls.append(True)
        )
        payload = {
            "adventure": adventure,
            "production": {
                "sfx_anchors": {
                    "scene_opening": {
                        "asset_id": (
                            "core_foley.sfx.coastal_moorland_gael"
                        ),
                        "revision": 1,
                    },
                },
            },
        }
        request = Request(
            self.base_url + self.ingress_path + "/api/batch-production/plan",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "Content-Type": "application/json",
            },
        )
        with self.assertRaises(HTTPError) as rejected:
            urlopen(request, timeout=15)

        self.assertEqual(rejected.exception.code, 400)
        result = json.loads(rejected.exception.read())
        self.assertEqual(result["code"], "sound_archive_preflight_failed")
        self.assertEqual(result["stage"], "preflight")
        self.assertIn(
            "core_foley.sfx.coastal_moorland_gale (revision 1)",
            result["error"],
        )
        self.assertEqual(provider_setup_calls, [])

    def test_network_free_plan_rejection_returns_field_and_rule(self):
        source_package = build_fixture_package(
            self.root / "invalid-plan-fixture.zip",
            adventure_id="invalid-network-free-plan",
        )
        with zipfile.ZipFile(source_package) as archive:
            adventure = json.loads(archive.read("adventure.json"))
        adventure["case"]["stages"][0]["caller_speech"] = "x" * (
            engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS + 1
        )
        request = Request(
            self.base_url + self.ingress_path + "/api/batch-production/plan",
            data=json.dumps({"adventure": adventure}).encode("utf-8"),
            method="POST",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "Content-Type": "application/json",
            },
        )

        with self.assertRaises(HTTPError) as rejected:
            urlopen(request, timeout=15)

        self.assertEqual(rejected.exception.code, 400)
        result = json.loads(rejected.exception.read())
        self.assertEqual(result["code"], "invalid_puzzle_structure")
        self.assertEqual(result["stage"], "case_validation")
        self.assertEqual(
            result["details"]["field"],
            "case.stages[0].caller_speech",
        )
        self.assertIn("16001 characters", result["error"])
        self.assertIn("case.stages[0].caller_speech", result["details"]["field"])
        self.assertIn("create a fresh network-free plan", result["next_action"])
        self.assertNotIn("download", result["next_action"].lower())

    def test_audio_suitability_rejection_returns_exact_stage_field_and_reason(self):
        source_package = build_fixture_package(
            self.root / "audio-suitability-fixture.zip",
            adventure_id="audio-suitability-plan-fixture",
        )
        with zipfile.ZipFile(source_package) as archive:
            adventure = json.loads(archive.read("adventure.json"))
        stage = adventure["case"]["stages"][1]
        stage.pop("dialogue_turns", None)
        stage["caller_speech"] = (
            "Inspector Rowan: Look at the blue arrow on the map; it identifies "
            "the drawer."
        )
        request = Request(
            self.base_url + self.ingress_path + "/api/batch-production/plan",
            data=json.dumps({"adventure": adventure}).encode("utf-8"),
            method="POST",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "Content-Type": "application/json",
            },
        )

        with self.assertRaises(HTTPError) as rejected:
            urlopen(request, timeout=15)

        self.assertEqual(rejected.exception.code, 400)
        result = json.loads(rejected.exception.read())
        self.assertEqual(result["code"], "stage_audio_suitability_failed")
        self.assertEqual(result["stage"], "case_validation")
        self.assertEqual(result["details"]["stage_number"], 2)
        self.assertEqual(
            result["details"]["field"],
            "case.stages[1].caller_speech",
        )
        self.assertIn("stage 2", result["error"])
        self.assertIn(
            "directs the player to inspect visual material",
            result["error"],
        )
        self.assertIn(
            "spoken dialogue or audio cues",
            result["details"]["expected"],
        )
        self.assertIn("instruction to inspect", result["details"]["actual"])
        self.assertIn("create a fresh network-free plan", result["next_action"])
        self.assertNotIn("download", result["next_action"].lower())


class MobileGameplayIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.media = self.root / "media"
        self.output = self.media / "mobile-delivery.wav"
        for name, value in {
            "BASE_DIR": str(self.root),
            "STATE_FILE": str(self.root / "case_state.json"),
            "HISTORY_FILE": str(self.root / "case_history.json"),
            "MEDIA_DIR": str(self.media),
            "OUTPUT_WAV": str(self.output),
            "FALLBACK_TXT": str(self.root / "fallback.txt"),
            "DEMO_AUDIO": str(
                Path(__file__).resolve().parents[1]
                / "mystery_phone" / "assets" / "demo_message.wav"
            ),
            "UNAVAILABLE_AUDIO": str(
                Path(__file__).resolve().parents[1]
                / "mystery_phone" / "assets" / "unavailable_message.wav"
            ),
        }.items():
            patcher = patch.object(engine, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.provider_calls = []
        for name in (
            "get_api_key",
            "gemini_text_json",
            "gemini_text_plain",
            "gemini_tts_pcm24k",
            "gemini_tts_multi_pcm24k",
            "render_call",
            "generate_full_case",
            "_generate_modular_case_state",
            "synthesize_dialogue_pcm24k",
        ):
            def reject_provider(*args, _name=name, **kwargs):
                self.provider_calls.append(_name)
                raise AssertionError(
                    f"Prepared mobile gameplay reached provider boundary {_name}."
                )

            patcher = patch.object(engine, name, side_effect=reject_provider)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures"
        )
        imported = self.store.import_packages([
            build_fixture_package(self.root / "fixture.zip")
        ])
        self.revision = imported[0]["revision"]
        self.application = BooMyersApplication(engine)

    def test_mobile_state_exposes_only_validated_configured_services(self):
        state = self.application.state()
        self.assertEqual(state["owner_mobile_notification_service"], "")
        self.assertEqual(state["partner_mobile_notification_service"], "")

        self.application.options.update({
            "owner_mobile_incoming_calls_enabled": True,
            "owner_mobile_notification_service": " notify.mobile_app_pixel_10_pro ",
            "partner_mobile_notification_service": "notify.mobile_app_partner-phone",
        })
        state = self.application.state()

        self.assertEqual(
            state["owner_mobile_notification_service"],
            "notify.mobile_app_pixel_10_pro",
        )
        self.assertEqual(state["partner_mobile_notification_service"], "")
        self.assertTrue(state["mobile_notification_targets"]["owner"])
        self.assertFalse(state["mobile_notification_targets"]["partner"])

    def _activate_special(self, adventure_id):
        source = build_fixture_package(
            self.root / f"{adventure_id}.zip",
            adventure_id=adventure_id,
            event_kind="special",
        )
        imported = self.store.import_packages([source])[0]
        revision = imported["revision"]
        self.store.publish_special(adventure_id, revision, confirm=True)
        self.store.activate_special(adventure_id, revision, confirm=True)
        return revision

    def _import_non_christmas_special(
        self, adventure_id, *, revision=1, title=None
    ):
        source = build_fixture_package(
            self.root / f"{adventure_id}-revision-{revision}.zip",
            adventure_id=adventure_id,
            revision=revision,
            event_kind="special",
        )
        if title is None:
            return self.store.import_packages([source])[0]
        with zipfile.ZipFile(source, "r") as archive:
            files = {
                entry.filename: archive.read(entry)
                for entry in archive.infolist()
                if not entry.is_dir()
            }
        adventure = json.loads(files["adventure.json"])
        adventure["metadata"]["title"] = title
        files["adventure.json"] = json.dumps(
            adventure, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        files["manifest.json"] = json.dumps({
            "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
            "files": {
                name: hashlib.sha256(content).hexdigest()
                for name, content in sorted(files.items())
                if name != "manifest.json"
            },
        }, sort_keys=True).encode("utf-8")
        package = self.root / f"{adventure_id}-revision-{revision}-retitled.zip"
        with zipfile.ZipFile(
            package, "w", compression=zipfile.ZIP_STORED
        ) as archive:
            for name, content in sorted(files.items()):
                archive.writestr(name, content)
        return self.store.import_packages([package])[0]

    def _import_unpublished_christmas_special(self, adventure_id):
        source = build_fixture_package(
            self.root / f"{adventure_id}-source.zip",
            adventure_id=adventure_id,
            event_kind="special",
        )
        with zipfile.ZipFile(source, "r") as archive:
            files = {
                entry.filename: archive.read(entry)
                for entry in archive.infolist()
                if not entry.is_dir()
            }
        adventure = json.loads(files["adventure.json"])
        adventure["metadata"]["theme_id"] = "save_santa"
        adventure["season"] = "Christmas test content"
        files["adventure.json"] = json.dumps(
            adventure, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        files["manifest.json"] = json.dumps({
            "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
            "files": {
                name: hashlib.sha256(content).hexdigest()
                for name, content in sorted(files.items())
                if name != "manifest.json"
            },
        }, sort_keys=True).encode("utf-8")
        package = self.root / f"{adventure_id}-christmas.zip"
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, content in sorted(files.items()):
                archive.writestr(name, content)
        return self.store.import_packages([package])[0]

    def _arm_christmas_special_for_mobile_call(self, application, adventure_id):
        christmas = self._import_unpublished_christmas_special(adventure_id)
        state = engine.load_state()
        options = application.options
        mobile_ready = application._home_assistant_christmas_transport_ready(
            gameplay_state=state
        )
        self.assertTrue(mobile_ready)
        self.store.publish_christmas_special(
            adventure_id,
            christmas["revision"],
            confirm=True,
            options=options,
            gameplay_state=state,
            transport="home_assistant",
            mobile_transport_ready=mobile_ready,
        )
        self.store.mark_christmas_rehearsed(
            adventure_id, christmas["revision"]
        )
        readiness = self.store.arm_christmas(
            adventure_id,
            christmas["revision"],
            confirm=True,
            options=options,
            gameplay_state=state,
            transport="home_assistant",
            mobile_transport_ready=mobile_ready,
        )
        self.assertTrue(readiness["armed"])
        return christmas["revision"]

    def _dispatch_live_special(self, application, main_id, tutorial_id=""):
        return self._dispatch_special_call(application, {
            "mode": "live_special",
            "service": "notify.mobile_app_example",
            "main_adventure_id": main_id,
            "tutorial_adventure_id": tutorial_id,
            "action_id": uuid.uuid4().hex,
            "state_version": application._state_version(engine.load_state()),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        })

    def _dispatch_special_call(self, application, body):
        accepted = {
            "notification": "accepted",
            "notification_diagnostic": None,
            "wake_screen": "not_requested",
            "wake_screen_diagnostic": None,
        }
        with patch.object(
            supervisor_notifications,
            "send_special_notification",
            return_value=accepted,
        ):
            result = application.dispatch_special_ring_test(body)
            self._wait_special_notification(application)
        return result

    def _wait_special_notification(self, application):
        deadline = time.monotonic() + 5
        while application._special_ring_inflight and time.monotonic() < deadline:
            threading.Event().wait(0.01)
        self.assertFalse(application._special_ring_inflight)

    def _start_mobile_ingress(self, options):
        library = audio_library.AudioLibrary(
            self.root / "mobile-api-audio",
            low_space_min_bytes=0,
        )
        journal = DeliveryJournal(self.root / "mobile-api-deliveries.json")
        server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            audio_management.AudioLibraryManagementHandler,
            library,
            engine,
            options,
            trusted_proxy_ip="127.0.0.1",
            delivery_journal=journal,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self._stop_mobile_ingress, server, thread)
        return (
            server,
            f"http://127.0.0.1:{server.server_port}",
            "/api/hassio_ingress/" + ("d" * 24),
            journal,
        )

    @staticmethod
    def _stop_mobile_ingress(server, thread):
        lock_state = server.special_event_lock.state()
        if lock_state.get("active"):
            server.special_event_lock.clear(lock_state["lock_id"])
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

    def _mobile_api_request(
        self, base_url, ingress_path, path, *, method="GET", body=None, owner=False
    ):
        headers = {"X-Ingress-Path": ingress_path}
        if owner:
            headers["X-Remote-User-Name"] = "owner-account"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers.update({
                "Content-Type": "application/json",
                "X-BooMyers-Request": "same-origin",
            })
        request = Request(
            base_url + ingress_path + path,
            data=data,
            method=method,
            headers=headers,
        )
        with urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read())

    def test_owner_directly_starts_published_christmas_without_arming_or_answer_flow(self):
        tutorial_id = "operator_welcome_tutorial_2026"
        tutorial = self.store.import_packages([
            build_fixture_package(
                self.root / "completed-tutorial.zip",
                adventure_id=tutorial_id,
            )
        ])[0]
        self.assertTrue(engine.start_prepared_adventure(tutorial_id))
        completed = engine.load_state()
        completed["active"] = False
        completed["terminal_outcome"] = "success"
        completed["terminal_completed_at"] = datetime.now(timezone.utc).isoformat()
        engine.save_state(completed)
        self.assertEqual(engine.load_state()["prepared_adventure_id"], tutorial_id)

        christmas_id = "christmas_eve_2026_save_santa"
        christmas = self._import_unpublished_christmas_special(christmas_id)
        self.store.publish_christmas_special(
            christmas_id,
            christmas["revision"],
            confirm=True,
            options={},
            gameplay_state=engine.load_state(),
            transport="home_assistant",
            mobile_transport_ready=False,
        )
        options = {
            "audio_library_management_enabled": True,
            "owner_ha_usernames": ["owner-account"],
            "dashboard_telephone_delivery_enabled": False,
        }
        server, base_url, ingress_path, journal = self._start_mobile_ingress(
            options
        )
        application = server.mobile_application
        pending = application.reserve_visual_delivery({
            "action": "start",
            "action_id": "e" * 32,
            "state_version": application.state()["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "screen_owner_id": "0" * 32,
        })["delivery"]
        journal.claim_visual_delivery(
            pending["delivery_id"], pending["attempt_id"]
        )
        self.assertEqual(
            journal.get(pending["delivery_id"])["status"],
            "answer_claimed",
        )

        _, result = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/christmas/start-direct",
            method="POST",
            owner=True,
            body={"adventure_id": christmas_id},
        )

        active = engine.load_state()
        self.assertEqual(active["prepared_adventure_id"], christmas_id)
        self.assertEqual(active["prepared_revision"], christmas["revision"])
        self.assertTrue(active["active"])
        self.assertEqual(active["lives_left"], 5)
        self.assertEqual(result["state"]["active_adventure"]["status"], "active")
        self.assertEqual(result["state"]["active_adventure"]["lives_left"], 5)
        self.assertEqual(journal.get(pending["delivery_id"])["status"], "cancelled")
        readiness = self.store.inspect_christmas_readiness(
            christmas_id,
            christmas["revision"],
            options={},
            gameplay_state=active,
            transport="home_assistant",
            mobile_transport_ready=False,
        )
        self.assertTrue(readiness["checks"]["published_enabled"])
        self.assertFalse(readiness["checks"]["transport_safety_ready"])
        self.assertFalse(readiness["armed"])
        self.assertIsInstance(result["audio_url"], str)
        audio_request = Request(
            base_url + ingress_path + "/" + result["audio_url"],
            headers={
                "X-Ingress-Path": ingress_path,
                "X-Remote-User-Name": "owner-account",
            },
        )
        with urlopen(audio_request, timeout=10) as response:
            with wave.open(io.BytesIO(response.read()), "rb") as audio:
                self.assertGreater(audio.getnframes(), 0)
        self.assertEqual(self.provider_calls, [])

    def test_christmas_direct_start_is_owner_only_and_blocked_by_guest_lockdown(self):
        christmas_id = "christmas_eve_owner_auth_test"
        christmas = self._import_unpublished_christmas_special(christmas_id)
        self.store.publish_christmas_special(
            christmas_id,
            christmas["revision"],
            confirm=True,
            options={},
            gameplay_state=engine.load_state(),
            transport="home_assistant",
            mobile_transport_ready=False,
        )
        server, base_url, ingress_path, _ = self._start_mobile_ingress({
            "audio_library_management_enabled": True,
            "owner_ha_usernames": ["owner-account"],
        })
        request_body = {
            "adventure_id": christmas_id,
            "revision": christmas["revision"],
        }
        with self.assertRaises(HTTPError) as non_owner:
            self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/christmas/start-direct",
                method="POST",
                body=request_body,
            )
        self.assertEqual(non_owner.exception.code, 403)
        _, guest_state = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/state",
        )
        self.assertFalse(guest_state["owner_controls_available"])

        self.assertTrue(engine.start_prepared_adventure(FIXTURE_ID))
        with self.assertRaises(HTTPError) as active_game:
            self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/christmas/start-direct",
                method="POST",
                owner=True,
                body=request_body,
            )
        self.assertEqual(active_game.exception.code, 409)
        self.assertEqual(
            json.loads(active_game.exception.read())["code"],
            "active_adventure_conflict",
        )
        self.assertEqual(
            engine.load_state()["prepared_adventure_id"], FIXTURE_ID
        )

        server.special_event_lock.activate("Private call")
        for owner in (False, True):
            with self.assertRaises(HTTPError) as locked:
                self._mobile_api_request(
                    base_url,
                    ingress_path,
                    "/api/boomyers/christmas/start-direct",
                    method="POST",
                    body=request_body,
                    owner=owner,
                )
            self.assertEqual(locked.exception.code, 403)
        self.assertEqual(
            engine.load_state()["prepared_adventure_id"], FIXTURE_ID
        )

    def test_guest_lockdown_decline_cancels_only_matching_notification(self):
        options = {
            "audio_library_management_enabled": True,
            "owner_ha_usernames": ["owner-account"],
            "owner_mobile_incoming_calls_enabled": True,
            "owner_mobile_notification_service": "notify.mobile_app_owner_phone",
            "dashboard_telephone_delivery_enabled": False,
        }
        server, base_url, ingress_path, journal = self._start_mobile_ingress(
            options
        )
        application = server.mobile_application
        server.special_event_lock.activate("Private call")
        references = []
        notification_result = {
            "notification": "accepted",
            "notification_diagnostic": None,
            "wake_screen": "not_requested",
            "wake_screen_diagnostic": None,
        }

        def send_notification(service, reference, **kwargs):
            references.append(reference)
            return notification_result

        def dispatch():
            return application.dispatch_special_ring_test({
                "mode": "test_ring_only",
                "service": "notify.mobile_app_owner_phone",
                "action_id": uuid.uuid4().hex,
                "state_version": application.state()["state_version"],
                "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
            })

        def guest_decline(reference):
            try:
                status, result = self._mobile_api_request(
                    base_url,
                    ingress_path,
                    "/api/boomyers/guest-decline",
                    method="POST",
                    body={"reference": reference},
                )
                return status, result
            except HTTPError as error:
                return error.code, json.loads(error.read())

        with (
            patch.object(
                supervisor_notifications,
                "send_special_notification",
                side_effect=send_notification,
            ),
            patch.object(
                supervisor_notifications,
                "clear_special_notification",
                return_value=("accepted", None),
            ) as clear_notification,
        ):
            first = dispatch()
            self._wait_special_notification(application)
            first_reference = references[-1]
            self.assertEqual(len(first_reference), 43)
            attempt_one = journal.get(first["delivery"]["delivery_id"])
            self.assertEqual(attempt_one["status"], "visual_pending")

            status, response = guest_decline(first_reference)
            self.assertEqual(status, 200)
            self.assertEqual(response, {
                "status": "declined",
                "message": "The incoming call was declined.",
                "next_action": (
                    "Keep this screen open while you wait for the next call."
                ),
            })
            self._wait_special_notification(application)
            self.assertEqual(
                journal.get(first["delivery"]["delivery_id"])["status"],
                "cancelled",
            )
            clear_notification.assert_called_once_with(
                "notify.mobile_app_owner_phone"
            )
            self.assertTrue(server.special_event_lock.state()["active"])

            second = dispatch()
            self._wait_special_notification(application)
            second_reference = references[-1]
            self.assertNotEqual(first_reference, second_reference)
            status, _ = guest_decline(first_reference)
            self.assertEqual(status, 409)
            status, _ = guest_decline("z" * 43)
            self.assertEqual(status, 409)
            self.assertEqual(
                journal.get(second["delivery"]["delivery_id"])["status"],
                "visual_pending",
            )

            status, response = guest_decline(second_reference)
            self.assertEqual(status, 200)
            self.assertEqual(response["status"], "declined")
            self._wait_special_notification(application)
            self.assertEqual(
                journal.get(second["delivery"]["delivery_id"])["status"],
                "cancelled",
            )
            self.assertEqual(clear_notification.call_count, 2)

        self.assertTrue(server.special_event_lock.state()["active"])
        self.assertIsNone(application.state()["active_adventure"])
        self.assertEqual(self.provider_calls, [])

    def _complete_ordinary_adventure(self, application):
        state = engine.load_state()
        application.act({
            "action": "start",
            "action_id": uuid.uuid4().hex,
            "state_version": application._state_version(state),
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        while True:
            state = engine.load_state()
            if state.get("terminal_outcome") in {"success", "failure"}:
                return state
            answer = state["case"]["stages"][state["current_stage"]]["answer"]
            application.act({
                "action": "answer",
                "answer": answer,
                "action_id": uuid.uuid4().hex,
                "state_version": application._state_version(state),
            })

    def test_pending_standalone_christmas_delivery_preserves_mobile_readiness_and_answers(self):
        journal = DeliveryJournal(self.root / "pending-christmas.json")
        application = BooMyersApplication(
            engine,
            journal,
            options={"dashboard_telephone_delivery_enabled": False},
        )
        christmas_id = "christmas-pending-standalone"
        revision = self._arm_christmas_special_for_mobile_call(
            application, christmas_id
        )

        dispatched = self._dispatch_live_special(application, christmas_id)
        attempt = journal.get(dispatched["delivery"]["delivery_id"])
        self.assertEqual(attempt["destination"], "home_assistant")
        self.assertEqual(attempt["status"], "visual_pending")
        self.assertTrue(
            application._home_assistant_christmas_transport_ready(
                gameplay_state=engine.load_state()
            )
        )
        readiness = application.christmas_readiness(christmas_id, revision)
        self.assertTrue(readiness["checks"]["transport_safety_ready"])
        self.assertTrue(readiness["armed"])
        self.assertIsNotNone(
            application._active_special_selection(christmas_id, revision)
        )
        journal.claim_visual_delivery(attempt["job_id"], attempt["attempt_id"])
        self.assertTrue(
            application._home_assistant_christmas_transport_ready(
                gameplay_state=engine.load_state()
            )
        )
        self.assertTrue(
            application.christmas_readiness(christmas_id, revision)["armed"]
        )

        with patch.object(application, "_clear_mobile_notification"):
            answered = application.answer_visual_delivery({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
        self.assertEqual(answered["status"], "completed")
        self.assertEqual(
            engine.load_state()["prepared_adventure_id"], christmas_id
        )

    def test_pending_tutorial_chained_to_christmas_preserves_readiness_and_answers(self):
        journal = DeliveryJournal(self.root / "pending-chained-christmas.json")
        application = BooMyersApplication(
            engine,
            journal,
            options={"dashboard_telephone_delivery_enabled": False},
        )
        tutorial_id = "operator-welcome-pending-chain"
        christmas_id = "christmas-pending-chain"
        self._activate_special(tutorial_id)
        revision = self._arm_christmas_special_for_mobile_call(
            application, christmas_id
        )

        dispatched = self._dispatch_live_special(
            application, christmas_id, tutorial_id
        )
        attempt = journal.get(dispatched["delivery"]["delivery_id"])
        self.assertEqual(attempt["destination"], "home_assistant")
        self.assertEqual(attempt["status"], "visual_pending")
        self.assertEqual(
            attempt["special_chained_next_adventure"],
            {"adventure_id": christmas_id, "revision": revision},
        )
        self.assertTrue(
            application._home_assistant_christmas_transport_ready(
                gameplay_state=engine.load_state()
            )
        )
        readiness = application.christmas_readiness(christmas_id, revision)
        self.assertTrue(readiness["checks"]["transport_safety_ready"])
        self.assertTrue(readiness["armed"])
        self.assertIsNotNone(
            application._active_special_selection(christmas_id, revision)
        )

        with patch.object(application, "_clear_mobile_notification"):
            answered = application.guest_answer_call({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
        self.assertEqual(answered["status"], "answered")
        state = engine.load_state()
        self.assertEqual(state["prepared_adventure_id"], tutorial_id)
        self.assertEqual(
            state["chained_next_adventure"],
            {"adventure_id": christmas_id, "revision": revision},
        )

    def test_mobile_two_package_christmas_handoff_needs_no_telephone_origination(self):
        tutorial_id = "operator-welcome-tutorial"
        christmas_id = "christmas-main-show"
        tutorial = self._import_non_christmas_special(tutorial_id)
        tutorial_revision = tutorial["revision"]
        christmas = self._import_unpublished_christmas_special(christmas_id)
        options = {
            "audio_library_management_enabled": True,
            "owner_ha_usernames": ["owner-account"],
            "dashboard_telephone_delivery_enabled": False,
            "physical_telephone_extension": "8000",
            "handset_safety_delay_seconds": 5,
            "linphone_extension": "",
        }
        server, base_url, ingress_path, journal = self._start_mobile_ingress(
            options
        )
        application = server.mobile_application

        _, specials = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/special-events",
            owner=True,
        )
        self.assertEqual(
            [
                (item["adventure_id"], item["revision"])
                for item in specials["special_events"]
            ],
            [(tutorial_id, tutorial_revision)],
        )
        self.assertNotIn("case", specials["special_events"][0])
        self.assertNotIn("description", specials["special_events"][0])
        self.assertFalse(specials["special_events"][0]["active_for_dispatch"])
        self.assertEqual(
            specials["special_events"][0]["publication_status"],
            "awaiting_explicit_publication",
        )

        with self.assertRaises(HTTPError) as christmas_activation:
            self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/special-events/activate",
                method="POST",
                owner=True,
                body={
                    "adventure_id": christmas_id,
                    "revision": christmas["revision"],
                    "confirm": True,
                },
            )
        self.assertEqual(christmas_activation.exception.code, 409)
        self.assertEqual(
            json.loads(christmas_activation.exception.read())["code"],
            "christmas_control_room_required",
        )
        self.assertEqual(
            self.store._read_registry()["adventures"][christmas_id][
                "revisions"
            ][str(christmas["revision"])]["publication_status"],
            "awaiting_explicit_publication",
        )

        _, activated = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/special-events/activate",
            method="POST",
            owner=True,
            body={
                "adventure_id": tutorial_id,
                "revision": tutorial_revision,
                "confirm": True,
            },
        )
        self.assertTrue(activated["special"]["active_for_dispatch"])
        self.assertNotIn(
            tutorial_id,
            {item["adventure_id"] for item in self.store.public_adventures()},
        )
        catalog = application.catalog({"status": "all"})
        self.assertNotIn(
            tutorial_id,
            {item["adventure_id"] for item in catalog["adventures"]},
        )
        self.assertNotIn(
            christmas_id,
            {item["adventure_id"] for item in catalog["adventures"]},
        )
        self.assertEqual(
            application._selected_random_adventure({})["adventure_id"],
            FIXTURE_ID,
        )

        _, discovered_response = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/christmas/readiness",
            owner=True,
        )
        discovered = discovered_response["readiness"]
        self.assertEqual(discovered["adventure_id"], christmas_id)
        self.assertEqual(discovered["revision"], christmas["revision"])
        for check in (
            "package_present",
            "integrity_valid",
            "audio_ready",
            "reviews_approved",
        ):
            self.assertTrue(discovered["checks"][check], check)
        self.assertFalse(discovered["checks"]["published_enabled"])
        self.assertFalse(discovered["checks"]["rehearsal_complete"])
        self.assertEqual(
            {
                (item["adventure_id"], item["revision"])
                for item in discovered["packages"]
            },
            {(christmas_id, christmas["revision"])},
        )

        _, published = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/christmas/publish",
            method="POST",
            owner=True,
            body={
                "adventure_id": christmas_id,
                "revision": christmas["revision"],
                "confirm": True,
                "transport": "home_assistant",
            },
        )
        self.assertFalse(options["dashboard_telephone_delivery_enabled"])
        readiness_path = (
            "/api/boomyers/christmas/readiness"
            f"?adventure_id={christmas_id}"
            f"&revision={christmas['revision']}"
            "&transport=home_assistant"
        )
        _, readiness_response = self._mobile_api_request(
            base_url, ingress_path, readiness_path, owner=True
        )
        readiness = readiness_response["readiness"]
        self.assertTrue(readiness["checks"]["transport_safety_ready"])
        self.assertFalse(readiness["checks"]["rehearsal_complete"])
        self.assertTrue(published["readiness"]["checks"]["published_enabled"])

        _, soundcheck = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/christmas/soundcheck",
            method="POST",
            owner=True,
            body={
                "adventure_id": christmas_id,
                "revision": christmas["revision"],
                "transport": "home_assistant",
                "action_id": uuid.uuid4().hex,
                "state_version": application._state_version(
                    engine.load_state()
                ),
            },
        )
        soundcheck_token = soundcheck["audio_url"].rsplit("/", 1)[-1]
        for event in ("started", "completed"):
            self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/playback-event",
                method="POST",
                owner=True,
                body={"token": soundcheck_token, "event": event},
            )
        _, readiness_response = self._mobile_api_request(
            base_url, ingress_path, readiness_path, owner=True
        )
        readiness = readiness_response["readiness"]
        self.assertTrue(readiness["checks"]["rehearsal_complete"])
        self.assertTrue(readiness["ready"])

        _, armed = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/christmas/arm",
            method="POST",
            owner=True,
            body={
                "adventure_id": christmas_id,
                "revision": christmas["revision"],
                "confirm": True,
                "transport": "home_assistant",
            },
        )
        self.assertTrue(armed["readiness"]["armed"])
        self.assertFalse(options["dashboard_telephone_delivery_enabled"])
        ordinary_catalog = application.catalog({"status": "all"})
        self.assertNotIn(
            christmas_id,
            {item["adventure_id"] for item in ordinary_catalog["adventures"]},
        )
        self.assertEqual(
            application._selected_random_adventure({})["adventure_id"],
            FIXTURE_ID,
        )
        dispatch_choices = application.special_dispatch_adventures()
        self.assertEqual(
            {item["adventure_id"] for item in dispatch_choices},
            {tutorial_id, christmas_id},
        )
        _, api_dispatch_choices = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/special-dispatch/adventures",
            owner=True,
        )
        self.assertEqual(
            {
                item["adventure_id"]
                for item in api_dispatch_choices["adventures"]
            },
            {tutorial_id, christmas_id},
        )
        self.assertEqual(
            {
                item["adventure_id"]
                for item in self.store.special_event_packages()
            },
            {tutorial_id},
        )

        with patch.object(
            supervisor_notifications,
            "send_special_notification",
            return_value={
                "notification": "accepted",
                "notification_diagnostic": None,
                "wake_screen": "not_requested",
                "wake_screen_diagnostic": None,
            },
        ):
            _, dispatched = self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/special-dispatch",
                method="POST",
                owner=True,
                body={
                    "mode": "live_special",
                    "service": "notify.mobile_app_example",
                    "main_adventure_id": christmas_id,
                    "tutorial_adventure_id": tutorial_id,
                    "guest_lock": True,
                    "guest_lock_title": "BooMyers Manor Exchange",
                    "action_id": uuid.uuid4().hex,
                    "state_version": application._state_version(
                        engine.load_state()
                    ),
                    "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
                },
            )
            self._wait_special_notification(application)

        self.assertTrue(server.special_event_lock.state()["active"])
        dispatch_attempt = journal.get(
            dispatched["delivery"]["delivery_id"]
        )
        self.assertEqual(dispatch_attempt["special_call_mode"], "live_special")
        self.assertEqual(dispatch_attempt["adventure_id"], tutorial_id)
        self.assertEqual(
            dispatch_attempt["special_chained_next_adventure"],
            {
                "adventure_id": christmas_id,
                "revision": christmas["revision"],
            },
        )
        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            _, guest_answer = self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/guest-answer",
                method="POST",
                body={
                    "delivery_id": dispatch_attempt["job_id"],
                    "attempt_id": dispatch_attempt["attempt_id"],
                },
            )
        self.assertEqual(guest_answer["status"], "answered")
        self.assertTrue(guest_answer["audio_url"])

        def finish_guest_audio(token):
            for event in ("started", "completed"):
                self._mobile_api_request(
                    base_url,
                    ingress_path,
                    "/api/boomyers/guest-playback-event",
                    method="POST",
                    body={"token": token, "event": event},
                )

        opening_token = guest_answer["audio_url"].rsplit("/", 1)[-1]
        finish_guest_audio(opening_token)
        tutorial = engine.load_state()
        for _ in range(tutorial["stage_count"] + 1):
            tutorial = engine.load_state()
            stage = tutorial["case"]["stages"][tutorial["current_stage"]]
            guest_state = application.guest_call_state()
            action = self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/guest-action",
                method="POST",
                body={
                    "action": "answer",
                    "answer": stage["answer"],
                    "action_id": uuid.uuid4().hex,
                    "state_version": guest_state["state_version"],
                },
            )[1]
            token = action["audio_url"].rsplit("/", 1)[-1]
            finish_guest_audio(token)
            if action["call_status"] == "completion":
                break
        else:
            self.fail("The tutorial did not complete within its prepared stage count.")

        handed_off = engine.load_state()
        self.assertEqual(handed_off["prepared_adventure_id"], christmas_id)
        self.assertEqual(handed_off["prepared_revision"], christmas["revision"])
        self.assertEqual(handed_off["current_stage"], 0)
        self.assertEqual(handed_off["lives_left"], handed_off["max_lives"])
        main_call = application.guest_call_state()
        main_audio_token = main_call["audio_url"].rsplit("/", 1)[-1]
        self.assertTrue(application.guest_audio_token_allowed(main_audio_token))
        self.assertEqual(self.provider_calls, [])
        self.assertTrue(
            all(
                item["destination"] == "home_assistant"
                for item in journal.all_attempts()
            )
        )

    def test_special_deactivation_refuses_active_or_paused_game(self):
        special_id = "deactivation-check"
        imported = self._import_non_christmas_special(special_id)
        revision = imported["revision"]
        options = {
            "audio_library_management_enabled": True,
            "owner_ha_usernames": ["owner-account"],
            "dashboard_telephone_delivery_enabled": False,
        }
        _, base_url, ingress_path, _ = self._start_mobile_ingress(options)
        _, specials = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/special-events",
            owner=True,
        )
        special = specials["special_events"][0]
        self.assertEqual(special["adventure_id"], special_id)
        self.assertFalse(special["active_for_dispatch"])
        self.assertEqual(
            special["publication_status"],
            "awaiting_explicit_publication",
        )
        _, activated = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/special-events/activate",
            method="POST",
            owner=True,
            body={
                "adventure_id": special_id,
                "revision": revision,
                "confirm": True,
            },
        )
        self.assertTrue(activated["special"]["active_for_dispatch"])
        for status in ("active", "paused"):
            with self.subTest(status=status):
                active_game = {
                    "prepared_adventure_id": special_id,
                    "prepared_revision": revision,
                    "terminal_outcome": None,
                    "active": status == "active",
                    "paused": status == "paused",
                }
                with patch.object(
                    engine, "load_state", return_value=active_game
                ):
                    with self.assertRaises(HTTPError) as error:
                        self._mobile_api_request(
                            base_url,
                            ingress_path,
                            "/api/boomyers/special-events/deactivate",
                            method="POST",
                            owner=True,
                            body={
                                "adventure_id": special_id,
                                "revision": revision,
                                "confirm": True,
                            },
                        )
                self.assertEqual(error.exception.code, 409)
                self.assertEqual(
                    json.loads(error.exception.read())["code"],
                    "special_adventure_in_progress",
                )
        chained_game = {
            "prepared_adventure_id": "another-active-special",
            "prepared_revision": 1,
            "terminal_outcome": None,
            "active": True,
            "paused": False,
            "chained_next_adventure": {
                "adventure_id": special_id,
                "revision": revision,
            },
        }
        with patch.object(engine, "load_state", return_value=chained_game):
            with self.assertRaises(HTTPError) as chained_error:
                self._mobile_api_request(
                    base_url,
                    ingress_path,
                    "/api/boomyers/special-events/deactivate",
                    method="POST",
                    owner=True,
                    body={
                        "adventure_id": special_id,
                        "revision": revision,
                        "confirm": True,
                    },
                )
        self.assertEqual(chained_error.exception.code, 409)
        self.assertEqual(
            json.loads(chained_error.exception.read())["code"],
            "special_adventure_in_progress",
        )
        _, deactivated = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/special-events/deactivate",
            method="POST",
            owner=True,
            body={
                "adventure_id": special_id,
                "revision": revision,
                "confirm": True,
            },
        )
        self.assertEqual(deactivated["status"], "inactive")
        self.assertNotIn(
            special_id,
            {
                item["adventure_id"]
                for item in self.application.special_dispatch_adventures()
            },
        )

    def test_special_revision_update_and_chained_deactivation_guard(self):
        special_id = "operator-welcome-updated"
        first = self._import_non_christmas_special(special_id)
        second = self._import_non_christmas_special(
            special_id,
            revision=2,
            title="Operator Welcome Updated",
        )
        self.assertEqual(second["import_operation_status"], "imported")
        options = {
            "audio_library_management_enabled": True,
            "owner_ha_usernames": ["owner-account"],
            "dashboard_telephone_delivery_enabled": False,
        }
        _, base_url, ingress_path, _ = self._start_mobile_ingress(options)
        _, listed = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/special-events",
            owner=True,
        )
        revisions = {
            item["revision"]: item
            for item in listed["special_events"]
            if item["adventure_id"] == special_id
        }
        self.assertEqual(set(revisions), {first["revision"], second["revision"]})
        self.assertFalse(revisions[2]["active_for_dispatch"])
        self.assertEqual(
            revisions[2]["publication_status"],
            "awaiting_explicit_publication",
        )
        self.assertEqual(revisions[2]["title"], "Operator Welcome Updated")

        _, activated = self._mobile_api_request(
            base_url,
            ingress_path,
            "/api/boomyers/special-events/activate",
            method="POST",
            owner=True,
            body={
                "adventure_id": special_id,
                "revision": 2,
                "confirm": True,
            },
        )
        self.assertTrue(activated["special"]["active_for_dispatch"])
        self.assertEqual(activated["special"]["title"], "Operator Welcome Updated")
        registry_record = self.store._read_registry()["adventures"][special_id]
        self.assertEqual(registry_record["active_revision"], 2)
        self.assertEqual(registry_record["title"], "Operator Welcome Updated")
        self.assertEqual(
            self.store.active_special_selection(special_id)["revision"],
            2,
        )

        chained_game = {
            "prepared_adventure_id": "active-lead-in",
            "prepared_revision": 1,
            "terminal_outcome": None,
            "active": True,
            "paused": False,
            "chained_next_adventure": {
                "adventure_id": special_id,
                "revision": 2,
            },
        }
        with patch.object(engine, "load_state", return_value=chained_game):
            with self.assertRaises(HTTPError) as error:
                self._mobile_api_request(
                    base_url,
                    ingress_path,
                    "/api/boomyers/special-events/deactivate",
                    method="POST",
                    owner=True,
                    body={
                        "adventure_id": special_id,
                        "revision": 2,
                        "confirm": True,
                    },
                )
        self.assertEqual(error.exception.code, 409)
        self.assertEqual(
            json.loads(error.exception.read())["code"],
            "special_adventure_in_progress",
        )

    def test_tutorial_only_dispatch_starts_only_the_selected_active_special(self):
        revision = self._activate_special("dispatch-tutorial")
        journal = DeliveryJournal(self.root / "tutorial-deliveries.json")
        application = BooMyersApplication(engine, journal)
        body = {
            "mode": "tutorial_only",
            "service": "notify.mobile_app_example",
            "adventure_id": "dispatch-tutorial",
            "action_id": "d" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        }
        incoming = self._dispatch_special_call(application, body)
        attempt = journal.get(incoming["delivery"]["delivery_id"])
        self.assertEqual(attempt["special_call_mode"], "tutorial_only")
        self.assertEqual(attempt["adventure_id"], "dispatch-tutorial")
        self.assertEqual(attempt["revision"], revision)
        self.assertEqual(application.guest_call_state()["status"], "incoming")

        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            answered = application.answer_visual_delivery({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            self._wait_special_notification(application)
        self.assertTrue(answered["audio_url"])
        self.assertEqual(
            answered["state"]["current_audio_url"], answered["audio_url"]
        )
        answer_token = answered["audio_url"].rsplit("/", 1)[-1]
        self.assertTrue(application.guest_audio_token_allowed(answer_token))
        active = engine.load_state()
        self.assertEqual(active["prepared_adventure_id"], "dispatch-tutorial")
        self.assertTrue(active["special_event_session"])
        self.assertNotIn("chained_next_adventure", active)
        self.assertEqual(active["current_stage"], 0)
        self.assertEqual(active["lives_left"], active["max_lives"])
        self.assertNotIn(
            "dispatch-tutorial",
            {
                item["adventure_id"]
                for item in application.catalog({"status": "all"})["adventures"]
            },
        )
        self.assertEqual(
            application._selected_random_adventure({})["adventure_id"],
            FIXTURE_ID,
        )
        self.assertEqual(self.provider_calls, [])

    def test_special_dispatch_accepts_fixed_panel_paths_and_rejects_unsafe_urls(self):
        valid_paths = (
            "/7a3f9c1b_boomyers_mystery_phone",
            "/app/7a3f9c1b_boomyers_mystery_phone",
            "/hassio/ingress/7a3f9c1b_boomyers_mystery_phone/",
        )
        for index, ingress_base in enumerate(valid_paths):
            with self.subTest(ingress_base=ingress_base):
                journal = DeliveryJournal(
                    self.root / f"fixed-panel-path-{index}.json"
                )
                application = BooMyersApplication(engine, journal)
                started = self._dispatch_special_call(application, {
                    "mode": "test_ring_only",
                    "service": "notify.mobile_app_example",
                    "action_id": f"{index + 1:032x}",
                    "state_version": application._state_version(None),
                    "ingress_base": ingress_base,
                })
                delivery = started["delivery"]
                self.addCleanup(
                    application._cancel_notification_expiry,
                    delivery["delivery_id"],
                    delivery["attempt_id"],
                )
                self.assertEqual(
                    journal.get(delivery["delivery_id"])["special_ingress_base"],
                    ingress_base,
                )

        invalid_paths = (
            "https://example.test/",
            "http://example.test/",
            "/api/hassio_ingress/session-token/",
            "/panel?notification_ref=token",
            "/panel#incoming",
            "/panel/../other",
            "/panel with-space",
        )
        for index, ingress_base in enumerate(invalid_paths):
            with self.subTest(ingress_base=ingress_base):
                journal = DeliveryJournal(
                    self.root / f"invalid-panel-path-{index}.json"
                )
                application = BooMyersApplication(engine, journal)
                with patch.object(
                    supervisor_notifications, "send_special_notification"
                ) as send:
                    with self.assertRaises(MobileInterfaceError) as error:
                        application.dispatch_special_ring_test({
                            "mode": "test_ring_only",
                            "service": "notify.mobile_app_example",
                            "action_id": f"{index + 100:032x}",
                            "state_version": application._state_version(None),
                            "ingress_base": ingress_base,
                        })
                self.assertEqual(error.exception.code, "invalid_special_ingress")
                send.assert_not_called()
                self.assertEqual(journal.all_attempts(), [])
        self.assertEqual(self.provider_calls, [])

    def test_unpublished_christmas_special_stays_hidden_and_cannot_be_dispatched(self):
        imported = self._import_unpublished_christmas_special(
            "save-santa-unpublished"
        )
        self.assertEqual(imported["validation_status"], "ready")
        registry_record = self.store._read_registry()["adventures"][
            "save-santa-unpublished"
        ]
        self.assertEqual(registry_record["event_kind"], "special")
        self.assertFalse(registry_record["enabled"])
        self.assertIsNone(
            self.store.active_special_selection("save-santa-unpublished")
        )
        self.assertNotIn(
            "save-santa-unpublished",
            {item["adventure_id"] for item in self.store.public_adventures()},
        )

        journal = DeliveryJournal(self.root / "unpublished-christmas.json")
        application = BooMyersApplication(engine, journal)
        self.assertNotIn(
            "save-santa-unpublished",
            {
                item["adventure_id"]
                for item in application.special_dispatch_adventures()
            },
        )
        self.assertNotIn(
            "save-santa-unpublished",
            {
                item["adventure_id"]
                for item in application.catalog({"status": "all"})["adventures"]
            },
        )
        self.assertEqual(
            application._selected_random_adventure({})["adventure_id"],
            FIXTURE_ID,
        )
        for mode, fields in (
            ("tutorial_only", {"adventure_id": "save-santa-unpublished"}),
            ("live_special", {"main_adventure_id": "save-santa-unpublished"}),
        ):
            with self.subTest(mode=mode):
                with self.assertRaises(MobileInterfaceError) as error:
                    application.dispatch_special_ring_test({
                        "mode": mode,
                        **fields,
                        "service": "notify.mobile_app_example",
                        "action_id": "d" * 32,
                        "state_version": application._state_version(None),
                        "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
                    })
                self.assertIn("unavailable", error.exception.code)
        self.assertEqual(self.provider_calls, [])

    def test_live_special_without_leadin_starts_main_call_directly(self):
        revision = self._activate_special("dispatch-main-alone")
        journal = DeliveryJournal(self.root / "main-special-deliveries.json")
        application = BooMyersApplication(engine, journal)
        incoming = self._dispatch_special_call(application, {
            "mode": "live_special",
            "service": "notify.mobile_app_example",
            "main_adventure_id": "dispatch-main-alone",
            "tutorial_adventure_id": "",
            "action_id": "c" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        })
        attempt = journal.get(incoming["delivery"]["delivery_id"])
        self.assertIsNone(attempt.get("special_chained_next_adventure"))
        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            answered = application.answer_visual_delivery({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            self._wait_special_notification(application)
        self.assertTrue(answered["audio_url"])
        self.assertEqual(
            answered["state"]["current_audio_url"], answered["audio_url"]
        )
        answer_token = answered["audio_url"].rsplit("/", 1)[-1]
        self.assertTrue(application.guest_audio_token_allowed(answer_token))
        state = engine.load_state()
        self.assertEqual(state["prepared_adventure_id"], "dispatch-main-alone")
        self.assertEqual(state["prepared_revision"], revision)
        self.assertNotIn("chained_next_adventure", state)
        self.assertEqual(self.provider_calls, [])

    def test_live_special_rejects_same_tutorial_and_main_package(self):
        self._activate_special("dispatch-same-package")
        journal = DeliveryJournal(self.root / "same-special-deliveries.json")
        application = BooMyersApplication(engine, journal)
        with self.assertRaises(MobileInterfaceError) as error:
            application.dispatch_special_ring_test({
                "mode": "live_special",
                "service": "notify.mobile_app_example",
                "main_adventure_id": "dispatch-same-package",
                "tutorial_adventure_id": "dispatch-same-package",
                "action_id": "1" * 32,
                "state_version": application._state_version(None),
                "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
            })
        self.assertEqual(error.exception.code, "invalid_special_dispatch")
        self.assertEqual(error.exception.status, 400)
        self.assertEqual(
            error.exception.next_action,
            "Select a separate lead-in or choose No lead-in.",
        )
        self.assertEqual(journal.all_attempts(), [])

    def test_live_special_dispatch_hands_off_after_tutorial_playback_and_reload(self):
        tutorial_revision = self._activate_special("dispatch-leadin")
        main_revision = self._activate_special("dispatch-main")
        journal = DeliveryJournal(self.root / "live-special-deliveries.json")
        application = BooMyersApplication(engine, journal)
        body = {
            "mode": "live_special",
            "service": "notify.mobile_app_example",
            "main_adventure_id": "dispatch-main",
            "tutorial_adventure_id": "dispatch-leadin",
            "action_id": "e" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        }
        incoming = self._dispatch_special_call(application, body)
        attempt = journal.get(incoming["delivery"]["delivery_id"])
        self.assertEqual(attempt["special_call_mode"], "live_special")
        self.assertEqual(attempt["adventure_id"], "dispatch-leadin")
        self.assertEqual(attempt["revision"], tutorial_revision)
        self.assertEqual(
            attempt["special_chained_next_adventure"],
            {"adventure_id": "dispatch-main", "revision": main_revision},
        )
        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            answered = application.guest_answer_call({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            self._wait_special_notification(application)
        self.assertEqual(answered["status"], "answered")
        tutorial = engine.load_state()
        self.assertEqual(tutorial["prepared_adventure_id"], "dispatch-leadin")
        self.assertEqual(
            tutorial["chained_next_adventure"],
            {"adventure_id": "dispatch-main", "revision": main_revision},
        )
        self.assertEqual(tutorial["lives_left"], tutorial["max_lives"])

        reopened = BooMyersApplication(
            engine, DeliveryJournal(journal.path)
        )
        call = reopened.guest_call_state()
        self.assertEqual(call["status"], "active")
        self.assertTrue(call["audio_url"])
        opening_token = call["audio_url"].rsplit("/", 1)[-1]
        reopened.record_playback_event(opening_token, "started")
        reopened.record_playback_event(opening_token, "completed")
        safe_guest_state = json.dumps(call, sort_keys=True)
        self.assertNotIn("dispatch-leadin", safe_guest_state)
        self.assertNotIn("dispatch-main", safe_guest_state)
        self.assertNotIn("Mara Vale", safe_guest_state)
        audio_token = call["audio_url"].rsplit("/", 1)[-1]
        self.assertTrue(reopened.guest_audio_token_allowed(audio_token))
        self.assertFalse(reopened.guest_audio_token_allowed("f" * 32))
        stale_action_token = None
        for _ in range(tutorial["stage_count"] + 1):
            state = engine.load_state()
            stage_index = state["current_stage"]
            answer_code = state["case"]["stages"][stage_index]["answer"]
            call = reopened.guest_call_state()
            action = reopened.guest_call_action({
                "action": "answer",
                "answer": answer_code,
                "action_id": uuid.uuid4().hex,
                "state_version": call["state_version"],
            })
            if action["call_status"] == "completion":
                token = action["audio_url"].rsplit("/", 1)[-1]
                reopened.record_playback_event(token, "started")
                self.assertEqual(
                    engine.load_state()["last_transition"].get("event_id"),
                    "ending:success",
                )
                self.assertEqual(
                    reopened._audio_tokens[token].get("event_id"),
                    "ending:success",
                )
                self.assertIsNotNone(stale_action_token)
                self.assertNotEqual(
                    reopened._audio_tokens[stale_action_token].get("event_id"),
                    "ending:success",
                )
                delayed = reopened.record_playback_event(
                    stale_action_token, "completed"
                )
                self.assertFalse(delayed.get("chained_handoff"))
                self.assertEqual(
                    engine.load_state()["prepared_adventure_id"],
                    "dispatch-leadin",
                )
                completed = reopened.record_playback_event(token, "completed")
                self.assertTrue(completed["chained_handoff"])
                break
            action_token = action["audio_url"].rsplit("/", 1)[-1]
            stale_action_token = action_token
            reopened.record_playback_event(action_token, "started")
            playback = reopened.record_playback_event(
                action_token, "completed"
            )
            self.assertFalse(playback.get("chained_handoff"))
            after = engine.load_state()
            self.assertGreater(
                after["current_stage"],
                stage_index,
                json.dumps({
                    "answer": answer_code,
                    "result": action,
                    "before": state["last_transition"],
                    "after": after["last_transition"],
                    "playback": playback,
                }, sort_keys=True),
            )
        else:
            self.fail("The tutorial did not complete within its prepared stage count.")

        handed_off = engine.load_state()
        self.assertEqual(
            handed_off["prepared_adventure_id"],
            "dispatch-main",
            msg=json.dumps({
                "playback_result": completed,
                "last_transition": handed_off.get("last_transition"),
                "handoff_source": handed_off.get("chained_handoff_from"),
                "chain": handed_off.get("chained_next_adventure"),
            }, sort_keys=True),
        )
        self.assertEqual(handed_off["prepared_revision"], main_revision)
        self.assertEqual(handed_off["current_stage"], 0)
        self.assertEqual(handed_off["lives_left"], handed_off["max_lives"])
        guest_main_state = reopened.guest_call_state()
        self.assertEqual(guest_main_state["stage_number"], 1)
        self.assertNotIn("dispatch-main", json.dumps(guest_main_state))
        self.assertEqual(self.provider_calls, [])

    def test_live_special_hands_off_after_tutorial_failure_ending_playback(self):
        self._activate_special("dispatch-failing-leadin")
        main_revision = self._activate_special("dispatch-failure-main")
        journal = DeliveryJournal(self.root / "failure-handoff-deliveries.json")
        application = BooMyersApplication(engine, journal)
        incoming = self._dispatch_special_call(application, {
            "mode": "live_special",
            "service": "notify.mobile_app_example",
            "main_adventure_id": "dispatch-failure-main",
            "tutorial_adventure_id": "dispatch-failing-leadin",
            "action_id": "b" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        })
        attempt = journal.get(incoming["delivery"]["delivery_id"])
        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            application.guest_answer_call({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            self._wait_special_notification(application)

        failure_playback = None
        failure_state = None
        for index in range(10):
            state = engine.load_state()
            stage = state["case"]["stages"][state["current_stage"]]
            correct = stage["answer"]
            wrong = next(
                f"{value:04d}"
                for value in range(9999, -1, -1)
                if f"{value:04d}" != correct
                and f"{value:04d}" not in engine.RESERVED_CODES
            )
            call = application.guest_call_state()
            action = application.guest_call_action({
                "action": "answer",
                "answer": wrong,
                "action_id": uuid.uuid4().hex,
                "state_version": call["state_version"],
            })
            token = action["audio_url"].rsplit("/", 1)[-1]
            application.record_playback_event(token, "started")
            if action["call_status"] == "completion":
                failure_state = engine.load_state()
            failure_playback = application.record_playback_event(
                token, "completed"
            )
            if action["call_status"] == "completion":
                break
        else:
            self.fail("The tutorial did not reach its prepared failure ending.")

        self.assertIsNotNone(failure_state)
        self.assertEqual(failure_state["terminal_outcome"], "failure")
        self.assertTrue(
            failure_state["last_transition"]["event_id"].startswith("ending:failure")
        )
        self.assertTrue(failure_playback["chained_handoff"])
        handed_off = engine.load_state()
        self.assertEqual(
            handed_off["prepared_adventure_id"], "dispatch-failure-main"
        )
        self.assertEqual(handed_off["prepared_revision"], main_revision)
        self.assertEqual(handed_off["current_stage"], 0)
        self.assertEqual(self.provider_calls, [])

    def test_guest_call_actions_return_and_persist_the_latest_audio_token(self):
        self._activate_special("dispatch-action-audio")
        journal = DeliveryJournal(self.root / "guest-action-audio.json")
        application = BooMyersApplication(engine, journal)
        incoming = self._dispatch_special_call(application, {
            "mode": "tutorial_only",
            "service": "notify.mobile_app_example",
            "adventure_id": "dispatch-action-audio",
            "action_id": "a" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        })
        attempt = journal.get(incoming["delivery"]["delivery_id"])
        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            answered = application.guest_answer_call({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            self._wait_special_notification(application)
        self.assertTrue(answered["audio_url"])

        current_state = engine.load_state()
        answer = current_state["case"]["stages"][current_state["current_stage"]]["answer"]
        wrong_answer = next(
            f"{value:04d}"
            for value in range(9999, -1, -1)
            if f"{value:04d}" != answer
            and f"{value:04d}" not in engine.RESERVED_CODES
        )
        observed_tokens = set()
        for action, extra in (
            ("answer", {"answer": wrong_answer}),
            ("hint", {}),
            ("recap", {}),
            ("replay", {}),
            ("pause", {}),
            ("resume", {}),
        ):
            call = application.guest_call_state()
            result = application.guest_call_action({
                "action": action,
                "action_id": uuid.uuid4().hex,
                "state_version": call["state_version"],
                **extra,
            })
            audio_url = result["audio_url"]
            self.assertRegex(
                audio_url,
                r"^api/boomyers/audio/[0-9a-f]{32}$",
                msg=f"{action} did not return a playable audio token",
            )
            token = audio_url.rsplit("/", 1)[-1]
            self.assertNotIn(token, observed_tokens)
            observed_tokens.add(token)
            self.assertTrue(application.guest_audio_token_allowed(token))
            self.assertIsNotNone(application.audio_for_token(token))
            self.assertEqual(
                application.guest_call_state()["audio_url"],
                audio_url,
                msg=f"{action} audio was replaced by a stale cached clip",
            )
        self.assertEqual(len(observed_tokens), 6)
        self.assertEqual(self.provider_calls, [])

    def test_completed_ring_test_before_lock_activation_does_not_replace_waiting(self):
        journal = DeliveryJournal(self.root / "stale-ring-test.json")
        application = BooMyersApplication(engine, journal)
        incoming = self._dispatch_special_call(application, {
            "mode": "test_ring_only",
            "service": "notify.mobile_app_example",
            "action_id": "c" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        })
        attempt = journal.get(incoming["delivery"]["delivery_id"])
        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            application.answer_visual_delivery({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            self._wait_special_notification(application)
        completed_at = max(
            event["at"]
            for event in journal.get(attempt["job_id"])["events"]
            if event["event"] == "ring_test_completed"
        )
        activation_time = datetime.fromtimestamp(
            completed_at + 1, tz=timezone.utc
        ).isoformat()
        state = application.guest_call_state(
            lock_activated_at=activation_time
        )
        self.assertEqual(state["status"], "waiting")

    def test_completed_prelock_tutorial_rehearsal_is_hidden_from_guest_lock(self):
        self._activate_special("dispatch-prelock-rehearsal")
        journal = DeliveryJournal(self.root / "prelock-rehearsal.json")
        application = BooMyersApplication(engine, journal)
        incoming = self._dispatch_special_call(application, {
            "mode": "tutorial_only",
            "service": "notify.mobile_app_example",
            "adventure_id": "dispatch-prelock-rehearsal",
            "action_id": "f" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        })
        attempt = journal.get(incoming["delivery"]["delivery_id"])
        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            application.guest_answer_call({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            self._wait_special_notification(application)

        ending_audio_url = None
        while True:
            state = engine.load_state()
            if state.get("terminal_outcome") in {"success", "failure"}:
                break
            stage = state["case"]["stages"][state["current_stage"]]
            call = application.guest_call_state()
            result = application.guest_call_action({
                "action": "answer",
                "answer": stage["answer"],
                "action_id": uuid.uuid4().hex,
                "state_version": call["state_version"],
            })
            if result["call_status"] == "completion":
                ending_audio_url = result["audio_url"]
                break

        completed = engine.load_state()
        self.assertTrue(completed["special_session_started_at"])
        self.assertIn(completed["terminal_outcome"], {"success", "failure"})
        self.assertIsInstance(completed["terminal_completed_at"], str)
        datetime.fromisoformat(
            completed["terminal_completed_at"].replace("Z", "+00:00")
        )
        self.assertTrue(ending_audio_url)
        ending_token = ending_audio_url.rsplit("/", 1)[-1]
        self.assertEqual(
            application.guest_call_state()["status"], "completion"
        )
        self.assertTrue(application.guest_audio_token_allowed(ending_token))
        application.record_playback_event(ending_token, "started")
        application.record_playback_event(ending_token, "completed")

        lock_state = audio_management.special_event_lock.SpecialEventLock(
            self.root / "guest-lock.json"
        ).activate("BooMyers Manor Exchange")
        locked_call = application.guest_call_state(
            lock_activated_at=lock_state["activated_at"]
        )
        self.assertEqual(locked_call["status"], "waiting")
        self.assertNotIn("audio_url", locked_call)
        self.assertFalse(application.guest_audio_token_allowed(
            ending_token,
            lock_activated_at=lock_state["activated_at"],
        ))
        self.assertEqual(self.provider_calls, [])

    def test_pending_special_call_overrides_prior_completed_adventure(self):
        self._activate_special("dispatch-after-completion")
        journal = DeliveryJournal(self.root / "after-completed-game.json")
        application = BooMyersApplication(engine, journal)
        prior = self._complete_ordinary_adventure(application)
        self.assertEqual(prior["terminal_outcome"], "success")

        incoming = self._dispatch_special_call(application, {
            "mode": "live_special",
            "service": "notify.mobile_app_example",
            "main_adventure_id": "dispatch-after-completion",
            "tutorial_adventure_id": "",
            "action_id": "9" * 32,
            "state_version": application._state_version(prior),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        })
        attempt = journal.get(incoming["delivery"]["delivery_id"])
        guest_call = application.guest_call_state()
        self.assertEqual(guest_call["status"], "incoming")
        self.assertEqual(guest_call["delivery_id"], attempt["job_id"])
        current_delivery = application.state()["current_delivery"]
        self.assertEqual(current_delivery["status"], "visual_pending")
        self.assertEqual(current_delivery["delivery_id"], attempt["job_id"])

        with patch.object(
            supervisor_notifications,
            "clear_special_notification",
            return_value=("accepted", None),
        ):
            answered = application.guest_answer_call({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            self._wait_special_notification(application)
        self.assertEqual(answered["status"], "answered")
        self.assertTrue(answered["audio_url"])
        self.assertEqual(
            engine.load_state()["prepared_adventure_id"],
            "dispatch-after-completion",
        )
        self.assertEqual(self.provider_calls, [])

    def test_special_ring_test_uses_one_notification_and_never_starts_story(self):
        journal = DeliveryJournal(self.root / "special-deliveries.json")
        application = BooMyersApplication(engine, journal)
        recorded = threading.Event()
        cleared = threading.Event()
        original_record = journal.record_special_notification_request

        def record(*args):
            value = original_record(*args)
            recorded.set()
            return value

        result_value = {
            "notification": "accepted",
            "notification_diagnostic": None,
            "wake_screen": "not_requested",
            "wake_screen_diagnostic": None,
            "next_action": "Check the phone.",
        }
        def clear(_service):
            cleared.set()
            return "accepted", None

        with patch.object(journal, "record_special_notification_request", side_effect=record):
            with patch.object(
                supervisor_notifications, "send_special_notification", return_value=result_value
            ) as send:
                with patch.object(
                    supervisor_notifications, "clear_special_notification", side_effect=clear
                ):
                    body = {
                        "mode": "test_ring_only",
                        "service": "notify.mobile_app_example",
                        "wake_screen": False,
                        "action_id": "a" * 32,
                        "state_version": application._state_version(None),
                        "ingress_base": "/hassio/ingress/custom_panel/",
                    }
                    started = application.dispatch_special_ring_test(body)
                    delivery = started["delivery"]
                    self.addCleanup(
                        application._cancel_notification_expiry,
                        delivery["delivery_id"], delivery["attempt_id"],
                    )
                    self.assertTrue(recorded.wait(5))
                    duplicate = application.dispatch_special_ring_test(body)
                    self.assertEqual(duplicate["status"], "duplicate")
                    send.assert_called_once()
                    self.assertEqual(send.call_args.kwargs["ingress_base"], body["ingress_base"])
                    with self.assertRaises(MobileInterfaceError) as changed:
                        application.dispatch_special_ring_test({
                            **body, "ingress_base": "/hassio/ingress/other_panel/",
                        })
                    self.assertEqual(changed.exception.code, "special_dispatch_identity_conflict")
                    reference = send.call_args.args[1]
                    saved = journal.get(delivery["delivery_id"])
                    self.assertEqual(
                        saved["notification_reference_hash"],
                        hashlib.sha256(reference.encode("ascii")).hexdigest(),
                    )
                    self.assertNotIn(reference, json.dumps(saved))
                    opened = application.open_incoming_notification({"reference": reference})
                    self.assertEqual(opened["delivery"]["purpose"], "special_ring_test")
                    with self.assertRaises(MobileInterfaceError):
                        application.open_incoming_notification({"reference": reference})
                    answer = {
                        "delivery_id": delivery["delivery_id"],
                        "attempt_id": delivery["attempt_id"],
                    }
                    completed = application.answer_visual_delivery(answer)
                    self.assertEqual(completed["delivery"]["status"], "ring_test_completed")
                    self.assertIn("No story audio", completed["message"])
                    self.assertIsNone(completed["audio_url"])
                    self.assertIsNone(engine.load_state())
                    self.assertEqual(application.answer_visual_delivery(answer)["status"], "duplicate")
                    self.assertTrue(cleared.wait(5))
                    deadline = time.monotonic() + 5
                    while application._special_ring_inflight and time.monotonic() < deadline:
                        threading.Event().wait(.01)
                    self.assertFalse(application._special_ring_inflight)
        self.assertEqual(self.provider_calls, [])
        report = self.root / "test-results" / "special-mobile-dispatch" / "latest.txt"
        self.assertIn("Story audio played by the ring test: no", report.read_text())

    def test_special_ring_rejects_active_and_paused_adventures(self):
        journal = DeliveryJournal(self.root / "special-deliveries.json")
        application = BooMyersApplication(engine, journal)
        tutorial_revision = self._activate_special("dispatch-conflict-tutorial")
        main_revision = self._activate_special("dispatch-conflict-main")
        self.assertTrue(engine.start_prepared_adventure(FIXTURE_ID))
        with patch.object(supervisor_notifications, "send_special_notification") as send:
            for index in range(2):
                current = engine.load_state()
                body = {
                    "mode": "test_ring_only",
                    "service": "notify.mobile_app_example",
                    "action_id": ("b" if index == 0 else "c") * 32,
                    "state_version": application._state_version(current),
                    "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
                }
                with self.assertRaises(MobileInterfaceError) as error:
                    application.dispatch_special_ring_test(body)
                self.assertEqual(error.exception.code, "active_adventure_conflict")
                if index == 0:
                    self.assertTrue(engine.handle_mobile_action("0404", "d" * 32)["success"])
            for index, choices in enumerate((
                {
                    "mode": "tutorial_only",
                    "adventure_id": "dispatch-conflict-tutorial",
                },
                {
                    "mode": "live_special",
                    "main_adventure_id": "dispatch-conflict-main",
                },
            ), start=2):
                current = engine.load_state()
                body = {
                    **choices,
                    "service": "notify.mobile_app_example",
                    "action_id": ("e" if index == 2 else "f") * 32,
                    "state_version": application._state_version(current),
                    "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
                }
                with self.assertRaises(MobileInterfaceError) as error:
                    application.dispatch_special_ring_test(body)
                self.assertEqual(error.exception.code, "active_adventure_conflict")
            send.assert_not_called()
        self.assertEqual(tutorial_revision, 1)
        self.assertEqual(main_revision, 1)
        self.assertFalse(engine.load_state()["active"])
        self.assertEqual(self.provider_calls, [])

    def test_special_ring_reference_failure_cancels_unsent_reservation(self):
        journal = DeliveryJournal(self.root / "special-deliveries.json")
        application = BooMyersApplication(engine, journal)
        body = {
            "mode": "test_ring_only",
            "service": "notify.mobile_app_example",
            "action_id": "a" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        }
        with patch.object(journal, "set_notification_reference", side_effect=OSError("disk")):
            with patch.object(supervisor_notifications, "send_special_notification") as send:
                with self.assertRaises(MobileInterfaceError) as error:
                    application.dispatch_special_ring_test(body)
                send.assert_not_called()
        self.assertEqual(error.exception.code, "special_ring_reference_failed")
        self.assertEqual(journal.all_attempts()[0]["status"], "cancelled")
        self.assertIsNone(engine.load_state())

    def test_special_ring_does_not_interrupt_terminal_call_playback(self):
        journal = DeliveryJournal(self.root / "special-deliveries.json")
        application = BooMyersApplication(engine, journal)
        state = {"terminal_outcome": "success"}
        body = {
            "mode": "test_ring_only",
            "service": "notify.mobile_app_example",
            "action_id": "a" * 32,
            "state_version": application._state_version(state),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        }
        with patch.object(engine, "load_state", return_value=state):
            with patch.object(application, "_physical_attempt", return_value={
                "destination": "home_assistant", "status": "playback_started",
            }):
                with patch.object(supervisor_notifications, "send_special_notification") as send:
                    with self.assertRaises(MobileInterfaceError) as error:
                        application.dispatch_special_ring_test(body)
                    send.assert_not_called()
        self.assertEqual(error.exception.code, "active_adventure_conflict")
        self.assertEqual(journal.all_attempts(), [])

    def test_stale_terminal_visual_playback_does_not_block_special_dispatch(self):
        journal = DeliveryJournal(self.root / "stale-terminal-delivery.json")
        application = BooMyersApplication(engine, journal)
        prior = self._complete_ordinary_adventure(application)
        now = journal.clock()
        with patch.object(application, "_physical_attempt", return_value={
            "destination": "home_assistant",
            "status": "playback_started",
            "created_at": now - 601,
        }):
            incoming = self._dispatch_special_call(application, {
                "mode": "test_ring_only",
                "service": "notify.mobile_app_example",
                "action_id": "2" * 32,
                "state_version": application._state_version(prior),
                "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
            })
        self.assertEqual(incoming["status"], "incoming")
        self.assertEqual(len(journal.all_attempts()), 1)

    def test_expired_and_stale_visual_deliveries_do_not_block_mobile_christmas_arming(self):
        now = [1000.0]
        attempts = []
        journal = SimpleNamespace(
            clock=lambda: now[0],
            all_attempts=lambda: attempts,
        )
        options = {
            "dashboard_telephone_delivery_enabled": False,
            "silent_test_mode": False,
        }
        application = BooMyersApplication(
            engine,
            journal,
            options=options,
        )
        christmas_id = "christmas-readiness-stale-delivery"
        christmas = self._import_unpublished_christmas_special(christmas_id)
        gameplay_state = {"terminal_outcome": "success"}
        mobile_ready = application._home_assistant_christmas_transport_ready(
            gameplay_state=gameplay_state
        )
        self.assertTrue(mobile_ready)
        self.store.publish_christmas_special(
            christmas_id,
            christmas["revision"],
            confirm=True,
            options=options,
            gameplay_state=gameplay_state,
            transport="home_assistant",
            mobile_transport_ready=mobile_ready,
        )
        self.store.mark_christmas_rehearsed(
            christmas_id, christmas["revision"]
        )

        attempts[:] = [
            {
                "status": "visual_pending",
                "destination": "home_assistant",
                "purpose": "gameplay",
                "created_at": now[0] - 700,
                "updated_at": now[0] - 700,
                "expires_at": now[0] - 1,
            },
            {
                "status": "playback_started",
                "destination": "home_assistant",
                "purpose": "gameplay",
                "created_at": now[0] - 700,
                "updated_at": now[0] - 601,
            },
        ]
        mobile_ready = application._home_assistant_christmas_transport_ready(
            gameplay_state=gameplay_state
        )
        self.assertTrue(mobile_ready)
        self.assertTrue(
            application._home_assistant_christmas_transport_ready(
                gameplay_state=None
            )
        )
        armed = self.store.arm_christmas(
            christmas_id,
            christmas["revision"],
            confirm=True,
            options=options,
            gameplay_state=gameplay_state,
            transport="home_assistant",
            mobile_transport_ready=mobile_ready,
        )
        self.assertTrue(armed["checks"]["transport_safety_ready"])
        self.assertTrue(armed["armed"])

        self.store.disarm_christmas()
        blocked_attempts = (
            [
                {
                    "status": "visual_pending",
                    "destination": "home_assistant",
                    "created_at": now[0] - 1,
                    "updated_at": now[0] - 1,
                    "expires_at": now[0] + 1,
                },
            ],
            [
                {
                    "status": "playback_started",
                    "destination": "home_assistant",
                    "purpose": "gameplay",
                    "created_at": now[0] - 60,
                    "updated_at": now[0] - 30,
                },
            ],
            [
                {
                    "status": "playback_started",
                    "destination": "home_assistant",
                    "purpose": "christmas_soundcheck",
                    "created_at": now[0] - 700,
                    "updated_at": now[0] - 601,
                },
            ],
            [
                {
                    "status": "playback_started",
                    "destination": "home_assistant",
                    "purpose": "gameplay",
                },
            ],
        )
        for blocked in blocked_attempts:
            with self.subTest(attempt=blocked[0]):
                attempts[:] = blocked
                mobile_ready = application._home_assistant_christmas_transport_ready(
                    gameplay_state=gameplay_state
                )
                self.assertFalse(mobile_ready)
                readiness = self.store.inspect_christmas_readiness(
                    christmas_id,
                    christmas["revision"],
                    options=options,
                    gameplay_state=gameplay_state,
                    transport="home_assistant",
                    mobile_transport_ready=mobile_ready,
                )
                self.assertFalse(
                    readiness["checks"]["transport_safety_ready"]
                )

    def test_cancelled_inflight_ring_cannot_redial_or_enter_silent_mode(self):
        journal = DeliveryJournal(self.root / "special-deliveries.json")
        application = BooMyersApplication(engine, journal)
        sending = threading.Event()
        release = threading.Event()
        cleared = threading.Event()

        def send(*args, **kwargs):
            sending.set()
            release.wait(5)
            return {
                "notification": "accepted",
                "notification_diagnostic": None,
                "wake_screen": "not_requested",
                "wake_screen_diagnostic": None,
            }

        def clear(_service):
            cleared.set()
            return "accepted", None

        body = {
            "mode": "test_ring_only",
            "service": "notify.mobile_app_example",
            "action_id": "e" * 32,
            "state_version": application._state_version(None),
            "ingress_base": "/hassio/ingress/7a3f9c1b_boomyers/",
        }
        with patch.object(supervisor_notifications, "send_special_notification", side_effect=send) as sent:
            with patch.object(supervisor_notifications, "clear_special_notification", side_effect=clear):
                try:
                    started = application.dispatch_special_ring_test(body)
                    delivery = started["delivery"]
                    self.addCleanup(
                        application._cancel_notification_expiry,
                        delivery["delivery_id"], delivery["attempt_id"],
                    )
                    self.assertTrue(sending.wait(5))
                    self.assertTrue(engine.GAMEPLAY_STATE_LOCK.acquire(timeout=1))
                    engine.GAMEPLAY_STATE_LOCK.release()
                    application.decline_visual_delivery({
                        "delivery_id": delivery["delivery_id"],
                        "attempt_id": delivery["attempt_id"],
                    })
                    with self.assertRaises(MobileInterfaceError) as error:
                        application.dispatch_special_ring_test({**body, "action_id": "f" * 32})
                    self.assertEqual(error.exception.code, "special_notification_in_flight")
                    with self.assertRaises(MobileInterfaceError) as error:
                        application.set_silent_test_mode({"enabled": True, "expected_enabled": False})
                    self.assertEqual(error.exception.code, "special_notification_in_flight")
                finally:
                    release.set()
                self.assertTrue(cleared.wait(5))
                deadline = time.monotonic() + 5
                while application._special_ring_inflight and time.monotonic() < deadline:
                    threading.Event().wait(.01)
                self.assertFalse(application._special_ring_inflight)
                sent.assert_called_once()
        self.assertIsNone(engine.load_state())
        self.assertEqual(self.provider_calls, [])

    def test_paid_provider_production_requires_all_explicit_prerequisites(self):
        self.application.options.update({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": False,
            "gemini_api_key": "",
        })
        office = self.application.state()["production_office"]
        self.assertFalse(office["provider_execution_enabled"])

        self.application.options.update({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": False,
            "gemini_api_key": "test-provider-key",
        })
        self.assertFalse(
            self.application.state()["production_office"][
                "provider_execution_enabled"
            ]
        )

        self.application.options["batch_audio_execution_enabled"] = True
        self.assertTrue(
            self.application.state()["production_office"][
                "provider_execution_enabled"
            ]
        )

        for name, value in (
            ("audio_production_enabled", False),
            ("batch_audio_execution_enabled", False),
            ("gemini_api_key", "  "),
            ("silent_test_mode", True),
        ):
            with self.subTest(name=name):
                original = self.application.options.get(name)
                self.application.options[name] = value
                self.assertFalse(
                    self.application.state()["production_office"][
                        "provider_execution_enabled"
                    ]
                )
                self.application.options[name] = original

    def test_sfx_provider_status_exposes_only_key_configuration_boolean(self):
        secret = "test-elevenlabs-secret"
        self.application.options.update({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": True,
            "elevenlabs_api_key": secret,
            "silent_test_mode": False,
        })
        office = self.application.state()["production_office"]
        self.assertTrue(office["elevenlabs_api_key_configured"])
        self.assertTrue(office["sfx_provider_execution_enabled"])
        self.assertNotIn(secret, json.dumps(office))

        self.application.options["batch_audio_execution_enabled"] = False
        disabled = self.application.state()["production_office"]
        self.assertTrue(disabled["elevenlabs_api_key_configured"])
        self.assertFalse(disabled["sfx_provider_execution_enabled"])

    def configure_delivery(self, options=None):
        journal = DeliveryJournal(self.root / "delivery_attempts.json")
        dispatched = []

        def dispatcher(attempt):
            dispatched.append(attempt)
            journal.record_event(
                attempt["job_id"],
                attempt["attempt_id"],
                attempt["transition_id"],
                "ready_webhook_accepted",
            )

        self.application.delivery_journal = journal
        self.application.options = {
            "dashboard_telephone_delivery_enabled": True,
            "physical_telephone_extension": "8000",
            "linphone_extension": "8002",
            **(options or {}),
        }
        self.application.delivery_dispatcher = dispatcher
        return journal, dispatched

    def test_mobile_player_rehearsal_works_when_telephone_delivery_is_disabled(self):
        source = build_fixture_package(
            self.root / "synthetic-special-source.zip",
            adventure_id="synthetic-special",
            event_kind="special",
        )
        with zipfile.ZipFile(source, "r") as archive:
            files = {
                entry.filename: archive.read(entry)
                for entry in archive.infolist()
                if not entry.is_dir()
            }
        adventure = json.loads(files["adventure.json"])
        adventure["metadata"]["theme_id"] = "save_santa"
        adventure["season"] = "synthetic Christmas test"
        files["adventure.json"] = json.dumps(
            adventure, ensure_ascii=False, sort_keys=True, indent=2
        ).encode("utf-8")
        manifest = json.loads(files["manifest.json"])
        manifest["files"] = {
            name: hashlib.sha256(content).hexdigest()
            for name, content in sorted(files.items())
            if name != "manifest.json"
        }
        files["manifest.json"] = json.dumps(
            manifest, sort_keys=True, indent=2
        ).encode("utf-8")
        package = self.root / "synthetic-special.zip"
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, content in sorted(files.items()):
                archive.writestr(name, content)

        imported = self.store.import_packages([package])[0]
        self.store.publish_christmas_special(
            "synthetic-special",
            imported["revision"],
            confirm=True,
        )
        self.application.options = {
            "dashboard_telephone_delivery_enabled": False,
            "physical_telephone_extension": "8000",
        }
        with patch.object(
            engine,
            "CHRISTMAS_READINESS_OPTIONS",
            self.application.options,
        ):
            before = self.application.state()
            self.assertTrue(
                before["delivery_destinations"]["home_assistant"]["available"]
            )
            self.assertTrue(
                before["delivery_destinations"]["home_assistant"]["enabled"]
            )
            result = self.application.start_private_christmas_rehearsal({
                "adventure_id": "synthetic-special",
                "revision": imported["revision"],
                "transport": "home_assistant",
                "action_id": "a" * 32,
                "state_version": before["state_version"],
            })

        self.assertEqual(result["status"], "started")
        rehearsal_state = engine.load_state()
        self.assertTrue(rehearsal_state["private_rehearsal"])
        self.assertEqual(
            rehearsal_state["prepared_adventure_id"],
            "synthetic-special",
        )
        self.assertEqual(rehearsal_state["prepared_revision"], imported["revision"])
        self.assertEqual(self.provider_calls, [])

    def test_dashboard_delivery_selects_configured_endpoint_without_external_call(self):
        journal, dispatched = self.configure_delivery()
        before = self.application.state()
        result = self.application.initiate_telephone_delivery({
            "action": "start",
            "action_id": "a" * 32,
            "state_version": before["state_version"],
            "destination": "linphone",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "allow_replay": False,
        })

        self.assertEqual(result["status"], "requested")
        self.assertEqual(result["delivery"]["destination"], "linphone")
        self.assertEqual(dispatched[0]["destination_extension"], "8002")
        self.assertEqual(dispatched[0]["initiation_type"], "dashboard_originated")
        self.assertIsNone(dispatched[0]["origin_channel_id"])
        self.assertEqual(journal.get(result["delivery"]["delivery_id"])["status"], "ready_webhook_accepted")
        self.assertEqual(self.provider_calls, [])

    def test_dashboard_physical_delivery_uses_configured_allowlisted_endpoint(self):
        _, dispatched = self.configure_delivery()
        before = self.application.state()
        request = {
            "action": "start",
            "action_id": "9" * 32,
            "state_version": before["state_version"],
            "destination": "physical_telephone",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
        }

        result = self.application.initiate_telephone_delivery(request)

        self.assertEqual(result["delivery"]["destination"], "physical_telephone")
        self.assertEqual(dispatched[0]["destination_extension"], "8000")
        self.assertIsNone(dispatched[0]["origin_channel_id"])
        self.assertEqual(self.provider_calls, [])

    def test_dashboard_duplicate_request_reuses_original_delivery_attempt(self):
        journal, dispatched = self.configure_delivery()
        before = self.application.state()
        request = {
            "action": "start",
            "action_id": "8" * 32,
            "state_version": before["state_version"],
            "destination": "linphone",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
        }

        first = self.application.initiate_telephone_delivery(request)
        duplicate = self.application.initiate_telephone_delivery(request)

        self.assertEqual(first["status"], "requested")
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(
            duplicate["delivery"]["delivery_id"],
            first["delivery"]["delivery_id"],
        )
        self.assertEqual(len(dispatched), 1)
        self.assertEqual(len(journal.all_attempts()), 1)
        self.assertEqual(self.provider_calls, [])

    def test_invalid_or_disabled_destination_is_rejected_without_dispatch(self):
        _, dispatched = self.configure_delivery({
            "dashboard_telephone_delivery_enabled": False,
        })
        before = self.application.state()
        with self.assertRaises(MobileInterfaceError) as disabled:
            self.application.initiate_telephone_delivery({
                "action": "start",
                "action_id": "b" * 32,
                "state_version": before["state_version"],
                "destination": "physical_telephone",
                "adventure_id": FIXTURE_ID,
            })
        self.assertEqual(disabled.exception.code, "destination_not_configured")
        with self.assertRaises(MobileInterfaceError) as invalid:
            self.application.initiate_telephone_delivery({
                "action": "start",
                "action_id": "c" * 32,
                "state_version": before["state_version"],
                "destination": "sip:attacker@example.invalid",
                "adventure_id": FIXTURE_ID,
            })
        self.assertEqual(invalid.exception.code, "invalid_destination")
        self.assertEqual(
            invalid.exception.details["rejection_reason"],
            "destination_not_allowlisted",
        )
        self.assertTrue(
            invalid.exception.details["requested_value_redacted"]
        )
        self.assertEqual(dispatched, [])
        self.assertEqual(self.provider_calls, [])

    def test_visual_delivery_requires_answer_and_duplicate_answer_is_idempotent(self):
        journal, _ = self.configure_delivery()
        before = self.application.state()
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "d" * 32,
            "state_version": before["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "screen_owner_id": "0" * 32,
        })
        delivery = incoming["delivery"]
        self.assertEqual(delivery["status"], "visual_pending")
        self.assertIsNone(incoming["state"]["active_adventure"])

        answered = self.application.answer_visual_delivery({
            "delivery_id": delivery["delivery_id"],
            "attempt_id": delivery["attempt_id"],
        })
        duplicate = self.application.answer_visual_delivery({
            "delivery_id": delivery["delivery_id"],
            "attempt_id": delivery["attempt_id"],
        })

        self.assertEqual(answered["state"]["active_adventure"]["adventure_id"], FIXTURE_ID)
        self.assertEqual(answered["delivery"]["status"], "answered")
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(duplicate["state"]["active_adventure"]["lives_left"], 5)
        self.assertEqual(journal.get(delivery["delivery_id"])["status"], "answered")
        self.assertEqual(self.provider_calls, [])

    def test_mobile_delivery_persists_the_selected_partner_target(self):
        journal, _ = self.configure_delivery({
            "owner_mobile_incoming_calls_enabled": True,
            "owner_mobile_notification_service": "notify.mobile_app_owner_phone",
            "partner_mobile_notification_service": "notify.mobile_app_partner_phone",
        })
        before = self.application.state()
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "c" * 32,
            "state_version": before["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "notification_target": "partner",
        })

        attempt = journal.get(incoming["delivery"]["delivery_id"])
        self.assertEqual(attempt["notification_target"], "partner")
        self.assertIsNone(attempt["screen_owner_id"])

    def test_silent_test_mode_is_explicit_fixture_only_and_cancels_pending_test(self):
        journal, _ = self.configure_delivery()
        self.application._silent_test_delivery_active = lambda: True
        with self.assertRaises(MobileInterfaceError) as busy:
            self.application.set_silent_test_mode({
                "enabled": True,
                "expected_enabled": False,
            })
        self.assertEqual(busy.exception.code, "delivery_in_progress")
        self.application._silent_test_delivery_active = lambda: False
        enabled = self.application.set_silent_test_mode({
            "enabled": True,
            "expected_enabled": False,
        })
        self.assertTrue(enabled["state"]["silent_test_mode"])
        self.assertTrue(enabled["state"]["silent_test_fixture_available"])

        self.application.options.update({
            "owner_mobile_incoming_calls_enabled": True,
            "owner_mobile_notification_service": "notify.mobile_app_owner_phone",
            "partner_mobile_notification_service": "notify.mobile_app_partner_phone",
        })
        with self.assertRaises(MobileInterfaceError) as partner:
            self.application.reserve_visual_delivery({
                "action": "start",
                "action_id": "9" * 32,
                "state_version": enabled["state"]["state_version"],
                "adventure_id": FIXTURE_ID,
                "revision": self.revision,
                "notification_target": "partner",
            })
        self.assertEqual(
            partner.exception.code,
            "silent_test_partner_notification_blocked",
        )

        with self.assertRaises(MobileInterfaceError) as non_fixture:
            self.application.reserve_visual_delivery({
                "action": "start",
                "action_id": "e" * 32,
                "state_version": enabled["state"]["state_version"],
                "adventure_id": "not-the-test-fixture",
                "screen_owner_id": "0" * 32,
            })
        self.assertEqual(
            non_fixture.exception.code,
            "silent_test_fixture_required",
        )

        with self.assertRaises(MobileInterfaceError) as telephone:
            self.application.initiate_telephone_delivery({
                "action": "start",
                "action_id": "f" * 32,
                "state_version": enabled["state"]["state_version"],
                "destination": "physical_telephone",
                "adventure_id": FIXTURE_ID,
                "revision": self.revision,
            })
        self.assertEqual(
            telephone.exception.code,
            "silent_test_mode_active",
        )

        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "1" * 32,
            "state_version": enabled["state"]["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "screen_owner_id": "0" * 32,
        })
        delivery_id = incoming["delivery"]["delivery_id"]
        attempt = journal.get(delivery_id)
        self.assertTrue(attempt["silent_test"])
        self.assertEqual(attempt["status"], "visual_pending")

        disabled = self.application.set_silent_test_mode({
            "enabled": False,
            "expected_enabled": True,
        })
        self.assertFalse(disabled["state"]["silent_test_mode"])
        self.assertEqual(journal.get(delivery_id)["status"], "cancelled")
        self.assertEqual(self.provider_calls, [])

    def test_silent_test_mode_cannot_take_over_an_existing_test_fixture_session(self):
        state = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "0" * 32,
            "state_version": state["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        paused = self.application.act({
            "action": "pause",
            "action_id": "1" * 32,
            "state_version": started["state"]["state_version"],
        })
        case_id = engine.load_state()["case_id"]
        christmas_status = self.root / "christmas-status.json"
        with patch.object(engine, "CHRISTMAS_STATUS_FILE", str(christmas_status)):
            engine.set_christmas_status(
                "not_prepared",
                scheduled_started=False,
                call_attempt_active=False,
            )
            with self.assertRaises(MobileInterfaceError) as protected:
                self.application.set_silent_test_mode({
                    "enabled": True,
                    "expected_enabled": False,
                })
            self.assertEqual(
                protected.exception.code,
                "active_adventure_protected",
            )
            self.assertEqual(
                engine.load_christmas_status()["status"],
                "not_prepared",
            )

        current = self.application.state()
        self.assertFalse(current["silent_test_mode"])
        self.assertEqual(current["active_adventure"]["status"], "paused")
        self.assertEqual(current["active_adventure"]["adventure_id"], FIXTURE_ID)
        self.assertEqual(engine.load_state()["case_id"], case_id)
        self.assertEqual(paused["state"]["active_adventure"]["status"], "paused")
        self.assertEqual(self.provider_calls, [])

    def _configure_mobile_notifications(self, silent_test=False):
        journal, _ = self.configure_delivery({
            "owner_mobile_incoming_calls_enabled": True,
            "owner_mobile_notification_service": "notify.mobile_app_owner_phone",
            "silent_test_mode": silent_test,
        })
        calls = []
        dispatched = threading.Event()

        def dispatcher(attempt, reference, clear=False):
            calls.append((attempt, reference, clear))
            dispatched.set()
            return True

        self.application.mobile_notification_dispatcher = dispatcher
        return journal, calls, dispatched

    def _wait_for_mobile_notification(self, journal, job_id, status):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            current = journal.get(job_id)
            if current.get("mobile_notification_request_status") == status:
                return current
            time.sleep(0.005)
        self.fail(
            "Mobile notification outcome did not reach "
            f"{status!r}; got {journal.get(job_id)!r}."
        )

    def test_notification_open_response_sets_owner_controls_for_requester(self):
        options = {
            "audio_library_management_enabled": True,
            "owner_ha_usernames": ["owner-account"],
            "owner_mobile_incoming_calls_enabled": True,
            "owner_mobile_notification_service": "notify.mobile_app_owner_phone",
            "dashboard_telephone_delivery_enabled": False,
        }
        server, base_url, ingress_path, journal = self._start_mobile_ingress(
            options
        )
        application = server.mobile_application
        references = []

        def send_notification(service, reference, **kwargs):
            references.append(reference)
            return {
                "notification": "accepted",
                "notification_diagnostic": None,
                "wake_screen": "not_requested",
                "wake_screen_diagnostic": None,
            }

        def dispatch(action_id):
            _, result = self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/special-dispatch",
                method="POST",
                owner=True,
                body={
                    "mode": "test_ring_only",
                    "service": "notify.mobile_app_owner_phone",
                    "action_id": action_id,
                    "state_version": application.state()["state_version"],
                    "ingress_base": (
                        "/hassio/ingress/7a3f9c1b_boomyers/"
                    ),
                },
            )
            self._wait_special_notification(application)
            return result

        with patch.object(
            supervisor_notifications,
            "send_special_notification",
            side_effect=send_notification,
        ):
            first = dispatch(uuid.uuid4().hex)
            _, owner_opened = self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/notifications/open",
                method="POST",
                owner=True,
                body={"reference": references[-1]},
            )
            self.assertIs(
                owner_opened["state"]["owner_controls_available"], True
            )
            application.decline_visual_delivery({
                "delivery_id": first["delivery"]["delivery_id"],
                "attempt_id": first["delivery"]["attempt_id"],
            })
            self._wait_special_notification(application)

            dispatch(uuid.uuid4().hex)
            _, guest_opened = self._mobile_api_request(
                base_url,
                ingress_path,
                "/api/boomyers/notifications/open",
                method="POST",
                body={"reference": references[-1]},
            )
            self.assertIs(
                guest_opened["state"]["owner_controls_available"], False
            )

        self.assertIsNone(application.state()["active_adventure"])
        self.assertEqual(self.provider_calls, [])

    def test_mobile_notification_reference_is_single_use_and_requires_answer(self):
        journal, calls, dispatched = self._configure_mobile_notifications()
        state = self.application.state()
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "2" * 32,
            "state_version": state["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "notification_target": "owner",
        })
        delivery = incoming["delivery"]
        self.assertTrue(dispatched.wait(2))
        self._wait_for_mobile_notification(
            journal,
            delivery["delivery_id"],
            "home_assistant_webhook_accepted",
        )

        reference = calls[0][1]
        self.assertFalse(calls[0][2])
        self.assertEqual(len(reference), 43)
        self.assertNotIn(
            reference,
            Path(journal.path).read_text(encoding="utf-8"),
        )
        opened = self.application.open_incoming_notification({
            "reference": reference,
        })
        self.assertEqual(opened["delivery"]["status"], "visual_pending")
        self.assertIsNone(opened["state"]["active_adventure"])
        self.assertFalse(next(
            item
            for item in self.application.catalog({"status": "all"})["adventures"]
            if item["adventure_id"] == FIXTURE_ID
        )["played"])

        with self.assertRaises(MobileInterfaceError) as duplicate:
            self.application.open_incoming_notification({"reference": reference})
        self.assertEqual(duplicate.exception.code, "stale_notification_reference")
        self.assertIsNone(self.application.state()["active_adventure"])

        answered = self.application.answer_visual_delivery({
            "delivery_id": delivery["delivery_id"],
            "attempt_id": delivery["attempt_id"],
        })
        self.assertEqual(
            answered["state"]["active_adventure"]["adventure_id"],
            FIXTURE_ID,
        )
        self.assertEqual(answered["state"]["active_adventure"]["lives_left"], 5)
        deadline = time.monotonic() + 2
        while len(calls) < 3 and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(call[2] for call in calls[1:]))
        self.assertEqual(self.provider_calls, [])

    def test_declined_mobile_notification_is_cleared_without_starting_gameplay(self):
        journal, calls, dispatched = self._configure_mobile_notifications()
        state = self.application.state()
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "3" * 32,
            "state_version": state["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "notification_target": "owner",
        })
        delivery = incoming["delivery"]
        self.assertTrue(dispatched.wait(2))
        reference = calls[0][1]
        self.application.open_incoming_notification({"reference": reference})

        declined = self.application.decline_visual_delivery({
            "delivery_id": delivery["delivery_id"],
            "attempt_id": delivery["attempt_id"],
        })
        self.assertEqual(declined["status"], "cancelled")
        self.assertIsNone(declined["state"]["active_adventure"])
        self.assertFalse(next(
            item
            for item in self.application.catalog({"status": "all"})["adventures"]
            if item["adventure_id"] == FIXTURE_ID
        )["played"])
        deadline = time.monotonic() + 2
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertTrue(calls[1][2])
        with self.assertRaises(MobileInterfaceError):
            self.application.open_incoming_notification({"reference": reference})
        self.assertEqual(journal.get(delivery["delivery_id"])["status"], "cancelled")

    def test_expired_mobile_notification_reference_fails_closed(self):
        journal, calls, dispatched = self._configure_mobile_notifications()
        now = [journal.clock()]
        journal.clock = lambda: now[0]
        state = self.application.state()
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "4" * 32,
            "state_version": state["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "notification_target": "owner",
        })
        delivery = incoming["delivery"]
        self.assertTrue(dispatched.wait(2))
        reference = calls[0][1]
        now[0] += 601

        with self.assertRaises(MobileInterfaceError) as expired:
            self.application.open_incoming_notification({"reference": reference})
        self.assertEqual(expired.exception.code, "stale_notification_reference")
        self.assertEqual(journal.get(delivery["delivery_id"])["status"], "expired")
        self.assertIsNone(self.application.state()["active_adventure"])
        self.application._cancel_notification_expiry(
            delivery["delivery_id"], delivery["attempt_id"]
        )

    def test_silent_test_requires_the_verified_fixture_content_hash(self):
        journal, _, _ = self._configure_mobile_notifications()
        entry = self.store._read_registry()["adventures"][FIXTURE_ID]
        entry["revisions"]["1"]["content_sha256"] = "0" * 64
        registry = self.store._read_registry()
        registry["adventures"][FIXTURE_ID] = entry
        self.store._write_registry(registry)

        with self.assertRaises(MobileInterfaceError) as invalid:
            self.application.set_silent_test_mode({
                "enabled": True,
                "expected_enabled": False,
            })
        self.assertEqual(invalid.exception.code, "silent_test_fixture_unavailable")
        self.assertFalse(self.application.options["silent_test_mode"])
        self.assertEqual(journal.all_attempts(), [])

    def test_support_report_redacts_configured_secrets_and_notification_references(self):
        journal, calls, dispatched = self._configure_mobile_notifications()
        self.application.options.update({
            "request_token": "R" * 48,
            "webhook_id": "W" * 48,
            "gemini_api_key": "K" * 48,
        })
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "b" * 32,
            "state_version": self.application.state()["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "notification_target": "owner",
        })
        self.assertTrue(dispatched.wait(2))
        reference = calls[0][1]
        report_path, report = self.application.record_report()

        self.assertTrue(Path(report_path).is_file())
        self.assertIn("Generated local:", report)
        self.assertIn("Generated UTC (technical):", report)
        for secret in ("R" * 48, "W" * 48, "K" * 48, reference):
            self.assertNotIn(secret, report)
        self.assertEqual(
            journal.get(incoming["delivery"]["delivery_id"])["status"],
            "visual_pending",
        )
        self.application._cancel_notification_expiry(
            incoming["delivery"]["delivery_id"],
            incoming["delivery"]["attempt_id"],
        )

    def test_restart_cancels_an_outstanding_silent_notification(self):
        journal, calls, dispatched = self._configure_mobile_notifications(
            silent_test=True
        )
        state = self.application.state()
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "5" * 32,
            "state_version": state["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "notification_target": "owner",
        })
        delivery = incoming["delivery"]
        self.assertTrue(dispatched.wait(2))
        reference = calls[0][1]

        restarted_journal = DeliveryJournal(journal.path)
        recovered = restarted_journal.recover_after_restart()
        self.assertEqual(recovered[0]["status"], "cancelled")
        restarted = BooMyersApplication(
            engine,
            restarted_journal,
            options={
                "owner_mobile_incoming_calls_enabled": True,
                "owner_mobile_notification_service": "notify.mobile_app_owner_phone",
                "silent_test_mode": False,
            },
        )
        with self.assertRaises(MobileInterfaceError) as stale:
            restarted.open_incoming_notification({"reference": reference})
        self.assertEqual(stale.exception.code, "stale_notification_reference")
        self.assertIsNone(restarted.state()["active_adventure"])
        self.assertEqual(
            restarted_journal.get(delivery["delivery_id"])["status"],
            "cancelled",
        )
        self.application._cancel_notification_expiry(
            delivery["delivery_id"], delivery["attempt_id"]
        )
        self.assertEqual(self.provider_calls, [])

    def test_reopened_stores_preserve_adventure_revisions_art_audio_and_paused_state(self):
        journal, _ = self.configure_delivery()
        budget = engine.GenerationRequestBudget(
            "production",
            maximum_requests=4,
            report_id="c" * 32,
        )
        checkpoint = {
            "schema_version": 1,
            "binding_sha256": "d" * 64,
            "accepted_stages": {"opening": {"validated": True}},
            "last_validated_stage": "opening",
            "remaining_mandatory_stages": ["finale"],
        }
        budget.record_checkpoint(checkpoint)
        saved_budget = json.loads(
            Path(budget.report_path).read_text(encoding="utf-8")
        )
        state = self.application.state()
        first = self.application.act({
            "action": "start",
            "action_id": "6" * 32,
            "state_version": state["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        abandoned = self.application.act({
            "action": "end",
            "action_id": "7" * 32,
            "state_version": first["state"]["state_version"],
        })
        self.assertEqual(
            abandoned["state"]["active_adventure"]["status"],
            "abandoned",
        )
        self.application.set_played_status(FIXTURE_ID, {
            "played": False,
            "expected_played": True,
        })
        replay = self.application.act({
            "action": "start",
            "action_id": "8" * 32,
            "state_version": abandoned["state"]["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        paused = self.application.act({
            "action": "pause",
            "action_id": "9" * 32,
            "state_version": replay["state"]["state_version"],
        })
        pinned_case_id = engine.load_state()["case_id"]

        cover_package = self.root / "cover-source.zip"
        cover_archive = self.root / "cover-adventure.zip"
        build_fixture_package(
            cover_package,
            adventure_id="persisted-test-adventure",
        )
        artwork = b"\x89PNG\r\n\x1a\nassignment-25c-persistent-cover"
        with zipfile.ZipFile(cover_package) as source:
            files = {
                name: source.read(name)
                for name in source.namelist()
                if name != "manifest.json"
            }
        adventure = json.loads(files["adventure.json"])
        adventure["cover_art"] = "artwork/cover.png"
        files["adventure.json"] = json.dumps(
            adventure,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        ).encode("utf-8")
        files["artwork/cover.png"] = artwork
        manifest = {
            "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
            "files": {
                name: hashlib.sha256(content).hexdigest()
                for name, content in sorted(files.items())
            },
        }
        with zipfile.ZipFile(
            cover_archive, "w", compression=zipfile.ZIP_STORED
        ) as output:
            for name, content in sorted(files.items()):
                output.writestr(name, content)
            output.writestr(
                "manifest.json",
                json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"),
            )
        self.assertEqual(
            self.store.import_packages([cover_archive])[0][
                "import_operation_status"
            ],
            "imported",
        )

        audio_library_path = self.root / "audio_library"
        library = audio_library.AudioLibrary(
            audio_library_path,
            seed=False,
            low_space_min_bytes=0,
        )
        source_recording = self.store.resolve_event(FIXTURE_ID, 1, "opening")
        shared_audio = source_recording.read_bytes()
        library.add_recording(
            "assignment25c.restart-audio",
            shared_audio,
            "restart-audio.wav",
            {
                "display_name": "Assignment 25C restart audio",
                "category": "ambience",
                "themes": [],
                "characters": [],
                "description": "A local persistence fixture.",
                "intended_use": "Verify shared audio survives re-opening.",
            },
        )
        journal_state = self.application.reserve_visual_delivery({
            "action": "resume",
            "action_id": "a" * 32,
            "state_version": paused["state"]["state_version"],
            "destination": "home_assistant",
            "screen_owner_id": "0" * 32,
        })
        delivery = journal_state["delivery"]

        newer = build_fixture_package(
            self.root / "fixture-v2.zip",
            adventure_id=FIXTURE_ID,
            revision=2,
        )
        self.assertEqual(
            self.store.import_packages([newer])[0]["revision"],
            2,
        )
        self.assertEqual(
            self.application.state()["active_adventure"]["revision"],
            1,
        )

        christmas_status = self.root / "christmas_status.json"
        with patch.object(engine, "CHRISTMAS_STATUS_FILE", str(christmas_status)):
            engine.set_christmas_status(
                "not_prepared",
                scheduled_started=False,
                call_attempt_active=False,
            )
            settings_path = self.root / "protected_options.json"
            settings = {
                "request_token": "T" * 48,
                "webhook_id": "W" * 48,
                "physical_telephone_extension": "8000",
            }
            settings_path.write_text(json.dumps(settings), encoding="utf-8")

            reopened_store = prepared_adventures.PreparedAdventureStore(
                self.root / "prepared_adventures"
            )
            reopened_library = audio_library.AudioLibrary(
                audio_library_path,
                seed=False,
                low_space_min_bytes=0,
            )
            reopened_journal = DeliveryJournal(journal.path)
            recovered = reopened_journal.recover_after_restart()
            with patch.object(
                engine, "_prepared_store", return_value=reopened_store
            ):
                reopened_app = BooMyersApplication(
                    engine,
                    reopened_journal,
                    options={"dashboard_telephone_delivery_enabled": True},
                )
                restored = reopened_app.state()["active_adventure"]
                restored_history = engine.load_case_history()
                restored_christmas = engine.load_christmas_status()

            self.assertEqual(settings_path.read_text(encoding="utf-8"),
                             json.dumps(settings))

        self.assertEqual(restored["status"], "paused")
        self.assertEqual(engine.load_state()["case_id"], pinned_case_id)
        self.assertEqual(restored["adventure_id"], FIXTURE_ID)
        self.assertEqual(restored["revision"], 1)
        self.assertEqual(
            set(
                reopened_store._read_registry()["adventures"][FIXTURE_ID][
                    "revisions"
                ]
            ),
            {"1", "2"},
        )
        self.assertEqual(
            reopened_store.read_public_cover(
                "persisted-test-adventure", 1
            )[0],
            artwork,
        )
        self.assertEqual(
            reopened_store.resolve_event(FIXTURE_ID, 1, "opening").read_bytes(),
            source_recording.read_bytes(),
        )
        self.assertEqual(
            reopened_library.read_audio(
                "assignment25c.restart-audio", kind="master"
            ),
            shared_audio,
        )
        self.assertTrue(any(
            item.get("terminal_reason") == "abandoned"
            for item in restored_history
        ))
        self.assertEqual(restored_christmas["status"], "not_prepared")
        self.assertFalse(restored_christmas["scheduled_started"])
        self.assertEqual(
            reopened_journal.get(delivery["delivery_id"])["status"],
            "cancelled",
        )
        self.assertTrue(recovered)
        resumed_budget = engine.GenerationRequestBudget(
            "production",
            maximum_requests=4,
            resume_state=saved_budget,
            additional_request_limit=0,
        )
        self.assertEqual(
            resumed_budget.accepted_checkpoints,
            checkpoint,
        )
        self.assertEqual(resumed_budget.request_count, 0)
        self.assertEqual(resumed_budget.maximum_requests, 4)
        self.assertEqual(self.provider_calls, [])

    def test_paused_visual_adventure_hands_off_to_independent_linphone_destination(self):
        journal, dispatched = self.configure_delivery()
        before = self.application.state()
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "1" * 32,
            "state_version": before["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "screen_owner_id": "0" * 32,
        })
        answered = self.application.answer_visual_delivery({
            "delivery_id": incoming["delivery"]["delivery_id"],
            "attempt_id": incoming["delivery"]["attempt_id"],
        })
        active = answered["state"]["active_adventure"]
        paused = self.application.act({
            "action": "pause",
            "action_id": "2" * 32,
            "state_version": answered["state"]["state_version"],
        })
        handoff = self.application.initiate_telephone_delivery({
            "action": "resume",
            "action_id": "3" * 32,
            "state_version": paused["state"]["state_version"],
            "destination": "linphone",
        })

        self.assertEqual(handoff["delivery"]["destination"], "linphone")
        self.assertEqual(dispatched[-1]["destination_extension"], "8002")
        self.assertEqual(
            journal.get(incoming["delivery"]["delivery_id"])["status"],
            "cancelled",
        )
        resumed = handoff["state"]["active_adventure"]
        self.assertEqual(resumed["adventure_id"], active["adventure_id"])
        self.assertEqual(resumed["revision"], active["revision"])
        self.assertEqual(resumed["lives_left"], active["lives_left"])
        self.assertEqual(resumed["status"], "active")
        self.assertEqual(self.provider_calls, [])

    def test_visual_delivery_expiry_and_decline_leave_game_unstarted(self):
        now = [1000.0]
        journal = DeliveryJournal(
            self.root / "delivery_attempts.json",
            clock=lambda: now[0],
        )
        self.application.delivery_journal = journal
        before = self.application.state()
        incoming = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "e" * 32,
            "state_version": before["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "screen_owner_id": "0" * 32,
        })
        delivery = incoming["delivery"]
        now[0] += 91
        status = self.application.delivery_status({
            "delivery_id": delivery["delivery_id"],
            "attempt_id": delivery["attempt_id"],
        })
        self.assertEqual(status["delivery"]["status"], "expired")
        with self.assertRaises(MobileInterfaceError) as expired:
            self.application.answer_visual_delivery({
                "delivery_id": delivery["delivery_id"],
                "attempt_id": delivery["attempt_id"],
            })
        self.assertEqual(expired.exception.code, "delivery_not_claimable")
        self.assertIsNone(self.application.state()["active_adventure"])

        fresh = self.application.state()
        second = self.application.reserve_visual_delivery({
            "action": "start",
            "action_id": "f" * 32,
            "state_version": fresh["state_version"],
            "destination": "home_assistant",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "screen_owner_id": "0" * 32,
        })
        declined = self.application.decline_visual_delivery({
            "delivery_id": second["delivery"]["delivery_id"],
            "attempt_id": second["delivery"]["attempt_id"],
        })
        duplicate_decline = self.application.decline_visual_delivery({
            "delivery_id": second["delivery"]["delivery_id"],
            "attempt_id": second["delivery"]["attempt_id"],
        })
        self.assertEqual(declined["status"], "cancelled")
        self.assertFalse(duplicate_decline["changed"])
        self.assertIsNone(self.application.state()["active_adventure"])

    def test_mobile_actions_share_engine_and_preserve_duplicate_and_stale_guards(self):
        before = self.application.state()
        with self.assertRaisesRegex(ValueError, "changed before this action"):
            self.application.direct_dial({
                "code": "2701",
                "action_id": "0" * 32,
                "state_version": "0" * 32,
            })
        action_id = "1" * 32
        start = self.application.act({
            "action": "start",
            "action_id": action_id,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })

        self.assertEqual(start["status"], "completed")
        self.assertEqual(start["state"]["active_adventure"]["status"], "active")
        self.assertTrue(start["audio_url"].startswith("api/boomyers/audio/"))
        audio_token = start["audio_url"].rsplit("/", 1)[-1]
        self.assertIsNotNone(self.application.audio_for_token(audio_token))

        duplicate = self.application.act({
            "action": "start",
            "action_id": action_id,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        self.assertEqual(duplicate["status"], "duplicate")
        with self.assertRaisesRegex(ValueError, "changed before this action"):
            self.application.act({
                "action": "pause",
                "action_id": "2" * 32,
                "state_version": "0" * 32,
            })

        paused = self.application.act({
            "action": "pause",
            "action_id": "3" * 32,
            "state_version": start["state"]["state_version"],
        })
        self.assertEqual(paused["state"]["active_adventure"]["status"], "paused")
        resumed = self.application.act({
            "action": "resume",
            "action_id": "4" * 32,
            "state_version": paused["state"]["state_version"],
        })
        self.assertEqual(resumed["state"]["active_adventure"]["status"], "active")
        abandoned = self.application.act({
            "action": "end",
            "action_id": "5" * 32,
            "state_version": resumed["state"]["state_version"],
        })
        self.assertEqual(
            abandoned["state"]["active_adventure"]["status"], "abandoned"
        )
        self.assertTrue(os.path.isfile(self.output))
        self.assertEqual(self.provider_calls, [])
        self.assertTrue(
            self.application.adventure(FIXTURE_ID)["played"]
        )
        updated = self.application.set_played_status(FIXTURE_ID, {
            "played": False,
            "expected_played": True,
        })
        self.assertEqual(updated["status"], "updated")
        repeated = self.application.set_played_status(FIXTURE_ID, {
            "played": False,
            "expected_played": True,
        })
        self.assertEqual(repeated["status"], "unchanged")
        with self.assertRaisesRegex(ValueError, "changed before this update"):
            self.application.set_played_status(FIXTURE_ID, {
                "played": True,
                "expected_played": True,
            })
        self.assertFalse(self.application.adventure(FIXTURE_ID)["played"])

    def test_mobile_start_scene_and_stage_scoped_hint_replay_controls(self):
        started = self.application.act({
            "action": "start",
            "action_id": "1" * 32,
            "state_version": self.application.state()["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        self.assertEqual(
            started["state"]["active_adventure"]["hints_used_on_stage"], 0
        )
        opening = _read_wav(self.store.resolve_event(FIXTURE_ID, 1, "opening"))
        stage_one = _read_wav(self.store.resolve_event(FIXTURE_ID, 1, "stage:1"))
        expected_opening_pcm = opening[4] + (b"\0" * (5600 * 2)) + stage_one[4]
        start_audio = self.application.audio_for_token(
            started["audio_url"].rsplit("/", 1)[-1]
        )
        self.assertIsNotNone(start_audio)
        self.assertEqual(_read_wav(start_audio)[4], expected_opening_pcm)

        before_locked_replay = self.application.engine.load_state()
        with self.assertRaises(MobileInterfaceError) as locked:
            self.application.act({
                "action": "replay_hint",
                "hint_number": 1,
                "action_id": "1" * 32,
                "state_version": started["state"]["state_version"],
            })
        self.assertEqual(locked.exception.status, 409)
        self.assertEqual(locked.exception.code, "hint_not_unlocked")
        self.assertEqual(
            self.application.engine.load_state(), before_locked_replay
        )

        hint_one = self.application.act({
            "action": "hint",
            "action_id": "3" * 32,
            "state_version": started["state"]["state_version"],
        })
        self.assertEqual(
            hint_one["state"]["active_adventure"]["hints_used_on_stage"], 1
        )
        after_hint_one = self.application.engine.load_state()
        self.assertEqual(after_hint_one["hint_index"], 1)
        self.assertEqual(after_hint_one["lives_left"], 5)
        with self.assertRaises(MobileInterfaceError) as locked_second_hint:
            self.application.act({
                "action": "replay_hint",
                "hint_number": 2,
                "action_id": "3" * 32,
                "state_version": hint_one["state"]["state_version"],
            })
        self.assertEqual(locked_second_hint.exception.status, 409)
        self.assertEqual(
            locked_second_hint.exception.code, "hint_not_unlocked"
        )
        self.assertEqual(self.application.engine.load_state(), after_hint_one)

        replay_one = self.application.act({
            "action": "replay_hint",
            "hint_number": 1,
            "action_id": "5" * 32,
            "state_version": hint_one["state"]["state_version"],
        })
        replay_one_audio = self.application.audio_for_token(
            replay_one["audio_url"].rsplit("/", 1)[-1]
        )
        hint_one_audio = self.store.resolve_event(FIXTURE_ID, 1, "hint:1:1")
        self.assertEqual(_read_wav(replay_one_audio)[4], _read_wav(hint_one_audio)[4])
        self.assertEqual(self.application.engine.load_state(), after_hint_one)

        hint_two = self.application.act({
            "action": "hint",
            "action_id": "6" * 32,
            "state_version": hint_one["state"]["state_version"],
        })
        self.assertEqual(
            hint_two["state"]["active_adventure"]["hints_used_on_stage"], 2
        )
        after_hint_two = self.application.engine.load_state()
        replay_two = self.application.act({
            "action": "replay_hint",
            "hint_number": 2,
            "action_id": "7" * 32,
            "state_version": hint_two["state"]["state_version"],
        })
        replay_two_audio = self.application.audio_for_token(
            replay_two["audio_url"].rsplit("/", 1)[-1]
        )
        hint_two_audio = self.store.resolve_event(FIXTURE_ID, 1, "hint:1:2")
        self.assertEqual(_read_wav(replay_two_audio)[4], _read_wav(hint_two_audio)[4])
        self.assertEqual(self.application.engine.load_state(), after_hint_two)

        replay_all = self.application.act({
            "action": "replay_hint",
            "hint_number": "all",
            "action_id": "8" * 32,
            "state_version": hint_two["state"]["state_version"],
        })
        replay_all_audio = self.application.audio_for_token(
            replay_all["audio_url"].rsplit("/", 1)[-1]
        )
        expected_all_pcm = (
            _read_wav(hint_one_audio)[4]
            + (b"\0" * (5600 * 2))
            + _read_wav(hint_two_audio)[4]
        )
        all_audio = _read_wav(replay_all_audio)
        self.assertEqual(all_audio[:3], (1, 2, 8000))
        self.assertEqual(all_audio[4], expected_all_pcm)
        self.assertEqual(self.application.engine.load_state(), after_hint_two)
        self.assertEqual(
            replay_all["state"]["state_version"],
            hint_two["state"]["state_version"],
        )

        hint_three = self.application.act({
            "action": "hint",
            "action_id": "a" * 32,
            "state_version": replay_all["state"]["state_version"],
        })
        self.assertEqual(
            hint_three["state"]["active_adventure"]["hints_used_on_stage"], 3
        )
        after_hint_three = self.application.engine.load_state()
        self.assertEqual(after_hint_three["hint_index"], 2)
        replay_three = self.application.act({
            "action": "replay_hint",
            "hint_number": 3,
            "action_id": "b" * 32,
            "state_version": hint_three["state"]["state_version"],
        })
        replay_three_audio = self.application.audio_for_token(
            replay_three["audio_url"].rsplit("/", 1)[-1]
        )
        hint_three_audio = self.store.resolve_event(FIXTURE_ID, 1, "hint:1:3")
        self.assertEqual(
            _read_wav(replay_three_audio)[4], _read_wav(hint_three_audio)[4]
        )
        self.assertEqual(self.application.engine.load_state(), after_hint_three)
        replay_all_three = self.application.act({
            "action": "replay_hint",
            "hint_number": "all",
            "action_id": "c" * 32,
            "state_version": hint_three["state"]["state_version"],
        })
        replay_all_three_audio = self.application.audio_for_token(
            replay_all_three["audio_url"].rsplit("/", 1)[-1]
        )
        expected_all_three_pcm = (
            _read_wav(hint_one_audio)[4]
            + (b"\0" * (5600 * 2))
            + _read_wav(hint_two_audio)[4]
            + (b"\0" * (5600 * 2))
            + _read_wav(hint_three_audio)[4]
        )
        self.assertEqual(
            _read_wav(replay_all_three_audio)[4], expected_all_three_pcm
        )
        self.assertEqual(self.application.engine.load_state(), after_hint_three)

        advanced = self.application.act({
            "action": "answer",
            "answer": "2846",
            "action_id": "d" * 32,
            "state_version": replay_all_three["state"]["state_version"],
        })
        self.assertEqual(
            advanced["state"]["active_adventure"]["hints_used_on_stage"], 0
        )
        advanced_state = self.application.engine.load_state()
        self.assertEqual(advanced_state["current_stage"], 1)
        self.assertEqual(advanced_state["hint_index"], 0)
        self.assertEqual(advanced_state["hints_used_on_stage"], 0)
        self.assertEqual(advanced_state["lives_left"], 5)
        self.assertEqual(self.provider_calls, [])

    def test_reserved_keypad_codes_cannot_dispatch_controls_and_wrong_answers_cost_a_life(self):
        before = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "6" * 32,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        saved = self.application.engine.load_state()

        with self.assertRaises(MobileInterfaceError) as raised:
            self.application.act({
                "action": "answer",
                "action_id": "7" * 32,
                "state_version": started["state"]["state_version"],
                "answer": "0000",
            })
        self.assertEqual(raised.exception.code, "reserved_answer_code")
        self.assertEqual(self.application.engine.load_state(), saved)

        wrong = self.application.act({
            "action": "answer",
            "action_id": "8" * 32,
            "state_version": started["state"]["state_version"],
            "answer": "1111",
        })
        self.assertEqual(wrong["state"]["active_adventure"]["status"], "active")
        self.assertEqual(wrong["state"]["active_adventure"]["lives_left"], 4)
        self.assertEqual(wrong["message"], "That answer was not accepted. 4 lives remain.")
        self.assertEqual(self.provider_calls, [])

    def test_lost_gameplay_response_retry_does_not_consume_another_life(self):
        before = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "5" * 32,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        wrong_answer = {
            "action": "answer",
            "action_id": "4" * 32,
            "state_version": started["state"]["state_version"],
            "answer": "1111",
        }

        committed = self.application.act(wrong_answer)
        committed_engine_state = self.application.engine.load_state()
        retried = self.application.act(wrong_answer)

        self.assertEqual(committed["state"]["active_adventure"]["lives_left"], 4)
        self.assertEqual(retried["status"], "duplicate")
        self.assertEqual(
            retried["state"]["state_version"],
            committed["state"]["state_version"],
        )
        self.assertEqual(
            self.application.engine.load_state(),
            committed_engine_state,
        )
        self.assertEqual(self.application.engine.load_state()["lives_left"], 4)
        self.assertEqual(self.provider_calls, [])

    def test_theme_navigation_lists_all_active_themes_and_marks_empty_themes(self):
        catalog = self.application.catalog({"status": "all"})
        selectable = {
            theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if profile.get("selectable") is True
        }

        themes_by_id = {theme["id"]: theme for theme in catalog["themes"]}
        self.assertEqual(len(themes_by_id), 19)
        self.assertEqual(set(themes_by_id), selectable)
        self.assertEqual(
            themes_by_id["village_that_vanished"]["ready_count"], 1
        )
        self.assertEqual(
            themes_by_id["village_that_vanished"]["unplayed_count"], 1
        )
        empty_themes = [
            theme for theme in catalog["themes"] if theme["ready_count"] == 0
        ]
        self.assertTrue(empty_themes)
        self.assertTrue(all(theme["unplayed_count"] == 0 for theme in empty_themes))
        self.assertNotIn(
            "classic_pirates",
            themes_by_id,
        )
        self.assertFalse(
            set(creative_resources.RETIRED_THEME_IDS) & set(themes_by_id)
        )
        self.assertNotIn("inside_no_9", themes_by_id)
        empty_catalog = self.application.catalog({
            "status": "all",
            "theme": empty_themes[0]["id"],
        })
        self.assertEqual(empty_catalog["adventures"], [])
        self.assertEqual(empty_catalog["filters"]["theme"], empty_themes[0]["id"])

    def test_mobile_state_reports_telephone_delivery_disabled_until_preflight(self):
        state = self.application.state()

        self.assertFalse(state["physical_telephone"]["available"])
        self.assertIn(
            "disabled until the Home Assistant and Asterisk preflight",
            state["physical_telephone"]["reason"],
        )
        self.assertTrue(state["delivery_destinations"]["home_assistant"]["available"])

    def test_mobile_state_exposes_validated_notification_service_names(self):
        self.application.options.update({
            "owner_mobile_incoming_calls_enabled": True,
            "owner_mobile_notification_service": "notify.mobile_app_owner_secret",
            "partner_mobile_notification_service": "notify.mobile_app_partner_secret",
        })

        state = self.application.state()

        self.assertEqual(
            state["mobile_notification_targets"],
            {"owner": True, "partner": True},
        )
        self.assertEqual(
            state["owner_mobile_notification_service"],
            "notify.mobile_app_owner_secret",
        )
        self.assertEqual(
            state["partner_mobile_notification_service"],
            "notify.mobile_app_partner_secret",
        )

    def test_preview_endpoint_states_are_independent_of_home_assistant(self):
        cases = (
            ({"physical_telephone": "unavailable", "linphone": "available"},
             "unavailable", "available"),
            ({"physical_telephone": "available", "linphone": "unavailable"},
             "available", "unavailable"),
            ({"physical_telephone": "unavailable", "linphone": "unavailable"},
             "unavailable", "unavailable"),
        )
        for simulated, physical, linphone in cases:
            with self.subTest(simulated=simulated):
                application = BooMyersApplication(
                    engine,
                    options={
                        "dashboard_telephone_delivery_enabled": True,
                        "physical_telephone_extension": "8000",
                        "linphone_extension": "8002",
                        "delivery_simulation_enabled": True,
                        "delivery_simulated_availability": simulated,
                    },
                )
                destinations = application.state()["delivery_destinations"]
                self.assertEqual(
                    destinations["physical_telephone"]["availability"],
                    physical,
                )
                self.assertEqual(
                    destinations["linphone"]["availability"],
                    linphone,
                )
                self.assertTrue(destinations["home_assistant"]["available"])
                self.assertEqual(
                    destinations["physical_telephone"]["enabled"],
                    physical != "unavailable",
                )
                self.assertEqual(
                    destinations["linphone"]["enabled"],
                    linphone != "unavailable",
                )
        self.assertEqual(self.provider_calls, [])

    def test_safe_direct_dial_starts_pinned_fixture_once_without_provider_fallback(self):
        before = self.application.state()
        request = {
            "code": "2701",
            "action_id": "a" * 32,
            "state_version": before["state_version"],
        }

        result = self.application.direct_dial(request)

        self.assertEqual(result["status"], "completed")
        active = result["state"]["active_adventure"]
        self.assertEqual(active["adventure_id"], FIXTURE_ID)
        self.assertEqual(active["revision"], 1)
        self.assertEqual(active["lives_left"], 5)
        self.assertTrue(result["audio_url"].startswith("api/boomyers/audio/"))
        audio_token = result["audio_url"].rsplit("/", 1)[-1]
        self.assertIsNotNone(self.application.audio_for_token(audio_token))

        duplicate = self.application.direct_dial(request)
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(
            duplicate["state"]["active_adventure"]["lives_left"], 5
        )
        with self.assertRaisesRegex(ValueError, "not available"):
            self.application.direct_dial({
                **request,
                "code": "9999",
                "action_id": "b" * 32,
                "state_version": duplicate["state"]["state_version"],
            })
        self.assertEqual(self.provider_calls, [])

    def test_direct_dial_remains_blocked_during_silent_test_mode(self):
        before = self.application.state()
        self.application.options["silent_test_mode"] = True

        with self.assertRaises(MobileInterfaceError) as blocked:
            self.application.direct_dial({
                "code": "2701",
                "action_id": "c" * 32,
                "state_version": before["state_version"],
            })

        self.assertEqual(blocked.exception.code, "silent_test_dial_blocked")
        self.assertEqual(
            self.application.state()["active_adventure"],
            before["active_adventure"],
        )
        self.assertEqual(self.provider_calls, [])

    def test_physical_delivery_in_flight_blocks_mobile_resume_without_state_change(self):
        before = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "c" * 32,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        paused = self.application.act({
            "action": "pause",
            "action_id": "d" * 32,
            "state_version": started["state"]["state_version"],
        })
        saved = self.application.engine.load_state()
        preserved = (
            saved["prepared_adventure_id"],
            saved["prepared_revision"],
            saved["current_stage"],
            saved["lives_left"],
        )
        state_with_delivery = {
            **saved,
            "last_transition": {
                **saved["last_transition"],
                "delivery_attempt_job_id": "123456789012",
            },
        }

        class InFlightJournal:
            def get(self, job_id):
                if job_id != "123456789012":
                    raise AssertionError("Unexpected physical delivery identity.")
                return {"job_id": job_id, "status": "queued"}

            def all_attempts(self):
                return [{"job_id": "123456789012", "status": "queued"}]

        self.application.delivery_journal = InFlightJournal()
        with patch.object(
            self.application.engine,
            "load_state",
            return_value=state_with_delivery,
        ):
            transport_state = self.application.state()
            self.assertEqual(
                transport_state["transport"], "physical_in_flight"
            )
            with self.assertRaises(MobileInterfaceError) as raised:
                self.application.act({
                    "action": "resume",
                    "action_id": "e" * 32,
                    "state_version": transport_state["state_version"],
                })
            self.assertEqual(
                raised.exception.code, "physical_delivery_in_flight"
            )
            self.assertEqual(
                (
                    state_with_delivery["prepared_adventure_id"],
                    state_with_delivery["prepared_revision"],
                    state_with_delivery["current_stage"],
                    state_with_delivery["lives_left"],
                ),
                preserved,
            )

        self.assertEqual(self.application.engine.load_state(), saved)
        self.assertEqual(self.provider_calls, [])

    def test_ingress_rejects_unauthorised_and_cross_site_actions_and_serves_ranges(self):
        library = audio_library.AudioLibrary(self.root / "audio_library", seed=False)
        server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            audio_management.AudioLibraryManagementHandler,
            library,
            engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

        base_url = (
            f"http://127.0.0.1:{server.server_port}"
            "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX"
        )
        ingress_path = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        with self.assertRaises(HTTPError) as unauthorised:
            urlopen(f"{base_url}/api/boomyers/state", timeout=5)
        self.assertEqual(unauthorised.exception.code, 403)

        headers = {"X-Ingress-Path": ingress_path}
        with urlopen(
            Request(f"{base_url}/sound-archive/", headers=headers), timeout=5
        ) as response:
            archive_html = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn('src="../audio_library.js"', archive_html)
        with urlopen(
            Request(f"{base_url}/audio_library.js", headers=headers), timeout=5
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("function ingressUrl(path)", response.read().decode("utf-8"))
        with urlopen(
            Request(f"{base_url}/boomyers.css", headers=headers), timeout=5
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("text/css", response.headers["Content-Type"])
        with urlopen(
            Request(f"{base_url}/favicon.ico", headers=headers), timeout=5
        ) as response:
            self.assertEqual(response.status, 204)
        with urlopen(
            Request(
                f"{base_url}/api/boomyers/state",
                headers=headers,
            ),
            timeout=5,
        ) as response:
            before = json.loads(response.read())
        self.assertEqual(before["library"]["ready"], 1)

        with urlopen(
            Request(
                f"{base_url}/api/boomyers/christmas/readiness",
                headers=headers,
            ),
            timeout=5,
        ) as response:
            readiness = json.loads(response.read())["readiness"]
        self.assertFalse(readiness["ready"])
        self.assertTrue(all(value is False for value in readiness["checks"].values()))

        with self.assertRaises(HTTPError) as unauthorised_owner_action:
            urlopen(
                Request(
                    f"{base_url}/api/boomyers/christmas/disarm",
                    data=json.dumps({"confirm": True}).encode(),
                    headers={**headers, "Content-Type": "application/json"},
                    method="POST",
                ),
                timeout=5,
            )
        self.assertEqual(unauthorised_owner_action.exception.code, 403)

        with urlopen(
            Request(
                f"{base_url}/api/boomyers/christmas/disarm",
                data=json.dumps({"confirm": True}).encode(),
                headers={
                    **headers,
                    "X-BooMyers-Request": "same-origin",
                    "Content-Type": "application/json",
                },
                method="POST",
            ),
            timeout=5,
        ) as response:
            disarmed = json.loads(response.read())
        self.assertEqual(disarmed["status"], "disarmed")
        self.assertFalse(disarmed["readiness"]["armed"])

        cross_site_headers = {
            **headers,
            "Sec-Fetch-Site": "cross-site",
            "X-BooMyers-Request": "same-origin",
            "Content-Type": "application/json",
        }
        with self.assertRaises(HTTPError) as cross_site:
            urlopen(
                Request(
                    f"{base_url}/api/boomyers/actions",
                    data=json.dumps({
                        "action": "start",
                        "action_id": "a" * 32,
                        "state_version": before["state_version"],
                        "adventure_id": FIXTURE_ID,
                        "allow_replay": False,
                    }).encode(),
                    headers=cross_site_headers,
                    method="POST",
                ),
                timeout=5,
            )
        self.assertEqual(cross_site.exception.code, 403)

        action_headers = {
            **headers,
            "X-BooMyers-Request": "same-origin",
            "Content-Type": "application/json",
        }
        with urlopen(
            Request(
                f"{base_url}/api/boomyers/actions",
                data=json.dumps({
                    "action": "start",
                    "action_id": "b" * 32,
                    "state_version": before["state_version"],
                    "adventure_id": FIXTURE_ID,
                    "allow_replay": False,
                }).encode(),
                headers=action_headers,
                method="POST",
            ),
            timeout=10,
        ) as response:
            started = json.loads(response.read())
        with self.assertRaises(HTTPError) as locked_hint:
            urlopen(
                Request(
                    f"{base_url}/api/boomyers/actions",
                    data=json.dumps({
                        "action": "replay_hint",
                        "hint_number": 1,
                        "action_id": "b" * 32,
                        "state_version": started["state"]["state_version"],
                    }).encode(),
                    headers=action_headers,
                    method="POST",
                ),
                timeout=5,
            )
        self.assertEqual(locked_hint.exception.code, 409)
        self.assertEqual(
            json.loads(locked_hint.exception.read())["code"],
            "hint_not_unlocked",
        )
        with self.assertRaises(HTTPError) as active_delete:
            urlopen(
                Request(
                    f"{base_url}/api/boomyers/library/delete",
                    data=json.dumps({
                        "adventure_id": FIXTURE_ID,
                        "confirm": True,
                    }).encode(),
                    headers=action_headers,
                    method="POST",
                ),
                timeout=5,
            )
        self.assertEqual(active_delete.exception.code, 409)
        self.assertEqual(
            json.loads(active_delete.exception.read())["code"],
            "adventure_in_use",
        )
        audio_url = f"{base_url}/{started['audio_url']}"
        with urlopen(
            Request(audio_url, headers={**headers, "Range": "bytes=0-63"}),
            timeout=5,
        ) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(len(response.read()), 64)
            self.assertRegex(response.headers["Content-Range"], r"^bytes 0-63/\d+$")

        with self.assertRaises(HTTPError) as invalid_range:
            urlopen(
                Request(
                    audio_url,
                    headers={**headers, "Range": "bytes=0-1,4-5"},
                ),
                timeout=5,
            )
        self.assertEqual(invalid_range.exception.code, 416)
        self.assertEqual(self.provider_calls, [])

    def test_delivery_requests_persist_success_and_failure_support_reports(self):
        journal, dispatched = self.configure_delivery()
        library = audio_library.AudioLibrary(
            self.root / "audio_library", seed=False
        )
        options = {
            "audio_library_management_enabled": True,
            "dashboard_telephone_delivery_enabled": True,
            "physical_telephone_extension": "8000",
            "linphone_extension": "8002",
        }
        server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            audio_management.AudioLibraryManagementHandler,
            library,
            engine,
            options,
            trusted_proxy_ip="127.0.0.1",
            delivery_journal=journal,
            delivery_dispatcher=lambda attempt: (
                dispatched.append(attempt),
                journal.record_event(
                    attempt["job_id"],
                    attempt["attempt_id"],
                    attempt["transition_id"],
                    "ready_webhook_accepted",
                ),
            ),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

        base_url = (
            f"http://127.0.0.1:{server.server_port}"
            "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX"
        )
        ingress_path = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        headers = {
            "X-Ingress-Path": ingress_path,
            "X-BooMyers-Request": "same-origin",
            "Content-Type": "application/json",
        }
        with urlopen(
            Request(f"{base_url}/api/boomyers/state", headers={
                "X-Ingress-Path": ingress_path,
            }),
            timeout=5,
        ) as response:
            before = json.loads(response.read())
        request_body = {
            "action": "start",
            "action_id": "c" * 32,
            "state_version": before["state_version"],
            "destination": "linphone",
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
        }
        with urlopen(
            Request(
                f"{base_url}/api/boomyers/deliveries",
                data=json.dumps(request_body).encode(),
                headers=headers,
                method="POST",
            ),
            timeout=10,
        ) as response:
            requested = json.loads(response.read())
        self.assertEqual(requested["delivery"]["destination"], "linphone")
        self.assertTrue(dispatched)
        report_path = self.root / "boomyers-support-report.txt"
        report = report_path.read_text(encoding="utf-8")
        self.assertIn("dashboard_originated", report)
        self.assertIn("linphone", report)
        self.assertIn("ready_webhook_accepted", report)
        self.assertIn("Generated local:", report)
        self.assertIn("Generated UTC (technical):", report)
        self.assertIn(
            "Acknowledgement meaning: Home Assistant accepted the handoff; "
            "endpoint ringing and playback remain unconfirmed.",
            report,
        )
        self.assertIn(
            "Playback events are transport acknowledgements, not proof of human listening.",
            report,
        )

        invalid = {
            **request_body,
            "action_id": "d" * 32,
            "destination": "sip:arbitrary@example.invalid",
        }
        with self.assertRaises(HTTPError) as rejected:
            urlopen(
                Request(
                    f"{base_url}/api/boomyers/deliveries",
                    data=json.dumps(invalid).encode(),
                    headers=headers,
                    method="POST",
                ),
                timeout=5,
            )
        self.assertEqual(rejected.exception.code, 400)
        report = report_path.read_text(encoding="utf-8")
        self.assertIn("Most recent delivery operation failure", report)
        self.assertIn("invalid_destination", report)
        self.assertIn("Component: dashboard delivery request", report)
        self.assertIn("Rejection reason: destination_not_allowlisted", report)
        self.assertNotIn("arbitrary@example.invalid", report)
        self.assertEqual(self.provider_calls, [])
