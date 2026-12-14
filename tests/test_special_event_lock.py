import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from mystery_phone.special_event_lock import (
    OwnerSessions,
    SpecialEventLock,
    SpecialEventLockError,
)


class SpecialEventLockTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "special_event_lock.json"
        self.now = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
        self.lock = SpecialEventLock(self.path, clock=lambda: self.now)

    def test_unused_lock_does_not_create_a_file(self):
        self.assertFalse(self.lock.state()["active"])
        self.assertFalse(self.path.exists())

    def test_active_lock_survives_restart_and_expires_at_its_utc_instant(self):
        activated = self.lock.activate(
            "A special call",
            auto_unlock_at="2026-11-01T14:00:00+01:00",
            active_session_only=True,
        )
        self.assertTrue(activated["active"])
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved, activated)
        restarted = SpecialEventLock(self.path, clock=lambda: self.now)
        self.assertEqual(restarted.state(), activated)
        self.now += timedelta(hours=1)
        self.assertFalse(restarted.state()["active"])
        self.assertFalse(json.loads(self.path.read_text(encoding="utf-8"))["active"])
        self.assertFalse(SpecialEventLock(self.path, clock=lambda: self.now).state()["active"])

    def test_corrupt_or_inconsistent_saved_state_never_means_unlocked(self):
        for content in (
            b"{",
            b'{"active": false, "active": true}',
            b"x" * (16 * 1024 + 1),
            json.dumps({
                "active": True, "title": "Call", "auto_unlock_at": None,
                "activated_at": None, "active_session_only": False, "lock_id": None,
            }).encode(),
        ):
            with self.subTest(length=len(content)):
                self.path.write_bytes(content)
                with self.assertRaises(SpecialEventLockError):
                    self.lock.state()

    def test_expiry_write_failure_stays_closed_until_it_can_be_saved(self):
        active = self.lock.activate(
            "A special call", auto_unlock_at="2026-11-01T12:01:00Z"
        )
        self.now += timedelta(minutes=2)
        with patch(
            "mystery_phone.special_event_lock.prepared_adventures._write_atomic",
            side_effect=OSError("disk unavailable"),
        ):
            with self.assertRaises(SpecialEventLockError):
                self.lock.state()
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), active)
        self.assertFalse(self.lock.state()["active"])

    def test_clear_requires_current_lock_identity(self):
        active = self.lock.activate("A special call")
        for wrong in ("0" * 32, "not-valid", "x\u2603", None):
            with self.subTest(wrong=wrong):
                with self.assertRaises(SpecialEventLockError):
                    self.lock.clear(wrong)
                self.assertEqual(self.lock.state(), active)
        self.assertFalse(self.lock.clear(active["lock_id"])["active"])
        replacement = self.lock.activate("Another call")
        with self.assertRaises(SpecialEventLockError):
            self.lock.clear(active["lock_id"])
        self.assertEqual(self.lock.state(), replacement)

    def test_only_a_session_only_lock_clears_on_session_completion(self):
        active = self.lock.activate("A special call")
        self.assertEqual(self.lock.clear_completed_session(active["lock_id"]), active)
        self.lock.clear(active["lock_id"])
        active = self.lock.activate("A special call", active_session_only=True)
        with self.assertRaises(SpecialEventLockError):
            self.lock.clear_completed_session("0" * 32)
        self.assertFalse(self.lock.clear_completed_session(active["lock_id"])["active"])

    def test_invalid_activation_does_not_create_or_change_state(self):
        for title, unlock, session_only in (
            ("", None, False),
            ("Invalid\nTitle", None, False),
            ("\ud800", None, False),
            ("Call", "not-a-date", False),
            ("Call", "2026-11-01T12:00:00Z", False),
            ("Call", None, "yes"),
        ):
            with self.subTest(title=repr(title), unlock=unlock):
                with self.assertRaises(SpecialEventLockError):
                    self.lock.activate(title, auto_unlock_at=unlock, active_session_only=session_only)
                self.assertFalse(self.path.exists())
        active = self.lock.activate("A special call")
        with self.assertRaises(SpecialEventLockError):
            self.lock.activate("Replacement")
        self.assertEqual(self.lock.state(), active)

    def test_activation_waits_for_in_flight_requests_before_closing_access(self):
        first_entered = threading.Event()
        release_first = threading.Event()
        next_entered = threading.Event()
        order = []

        def first_request():
            with self.lock.request_scope():
                first_entered.set()
                release_first.wait(5)

        def activate():
            self.lock.activate("A special call")

        def next_request():
            with self.lock.request_scope():
                order.append(self.lock.state()["active"])
                next_entered.set()

        first = threading.Thread(target=first_request)
        first.start()
        self.assertTrue(first_entered.wait(5))
        writer = threading.Thread(target=activate)
        writer.start()
        second = None
        try:
            with self.lock._access:
                self.assertTrue(self.lock._access.wait_for(
                    lambda: self.lock._activation_pending, timeout=5
                ))
            second = threading.Thread(target=next_request)
            second.start()
            self.assertFalse(next_entered.wait(.05))
        finally:
            release_first.set()
        first.join(timeout=5)
        writer.join(timeout=5)
        if second is not None:
            second.join(timeout=5)
        self.assertEqual(order, [True])
        self.assertTrue(self.lock.state()["active"])

    def test_owner_http_request_can_activate_and_clear_inside_request_scope(self):
        result = []
        failures = []

        def mutate():
            try:
                with self.lock.request_scope():
                    active = self.lock.activate("A private call")
                    result.append(active)
                    result.append(self.lock.clear(active["lock_id"]))
            except Exception as error:
                failures.append(error)

        worker = threading.Thread(target=mutate)
        worker.start()
        worker.join(timeout=5)
        self.assertFalse(worker.is_alive(), "lock mutation deadlocked its request thread")
        self.assertEqual(failures, [])
        self.assertTrue(result[0]["active"])
        self.assertFalse(result[1]["active"])
        self.assertFalse(self.lock.state()["active"])

    def test_activation_timeout_releases_pending_writer_and_allows_later_requests(self):
        entered = threading.Event()
        release = threading.Event()

        def active_request():
            with self.lock.request_scope():
                entered.set()
                release.wait(5)

        worker = threading.Thread(target=active_request)
        worker.start()
        self.assertTrue(entered.wait(5))
        try:
            with patch(
                "mystery_phone.special_event_lock._ACTIVATION_TIMEOUT_SECONDS",
                0.05,
            ):
                with self.assertRaisesRegex(
                    SpecialEventLockError, "timed out waiting for requests"
                ):
                    self.lock.activate("A special call")
            with self.lock._access:
                self.assertFalse(self.lock._activation_pending)
                self.assertIsNone(self.lock._activation_owner)
        finally:
            release.set()
        worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        with self.lock.request_scope():
            self.assertFalse(self.lock.state()["active"])
        self.assertTrue(self.lock.activate("A later call")["active"])


class OwnerSessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.sessions = OwnerSessions(clock=lambda: self.now)
        self.lock_id = "a" * 32

    def test_pin_grant_is_scoped_to_user_lock_and_one_hour(self):
        token, error = self.sessions.grant("1234", "1234", self.lock_id, "user-id")
        self.assertIsNone(error)
        self.assertTrue(self.sessions.authorized(token, self.lock_id, "user-id"))
        self.assertFalse(self.sessions.authorized(token, self.lock_id, "other-user"))
        self.assertFalse(self.sessions.authorized(token, "b" * 32, "user-id"))
        self.assertFalse(OwnerSessions().authorized(token, self.lock_id, "user-id"))
        self.assertNotIn(token, repr(self.sessions._sessions))
        self.now += 3600
        self.assertFalse(self.sessions.authorized(token, self.lock_id, "user-id"))

    def test_pin_attempts_are_bounded_and_empty_pin_never_grants_access(self):
        for _ in range(5):
            token, error = self.sessions.grant("1234", "wrong", self.lock_id, None)
            self.assertIsNone(token)
            self.assertEqual(error, "invalid_pin")
        self.assertEqual(
            self.sessions.grant("1234", "1234", self.lock_id, None),
            (None, "rate_limited"),
        )
        self.now += 300
        self.assertEqual(
            self.sessions.grant("", "", self.lock_id, None),
            (None, "invalid_pin"),
        )
        self.assertIsNotNone(self.sessions.grant("1234", "1234", self.lock_id, None)[0])


if __name__ == "__main__":
    unittest.main()
