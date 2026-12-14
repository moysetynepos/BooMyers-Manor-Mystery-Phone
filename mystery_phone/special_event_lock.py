"""Persistent, fail-closed state for the special-event guest view."""

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from . import prepared_adventures
else:
    import prepared_adventures


_FIELDS = {
    "active", "title", "auto_unlock_at", "activated_at",
    "active_session_only", "lock_id",
}
_LOCK_ID = re.compile(r"[0-9a-f]{32}\Z")
_ACTIVATION_TIMEOUT_SECONDS = 5
_MAX_LOCK_BYTES = 16 * 1024
_DEFAULT_TITLE = "BooMyers Manor Exchange"


class SpecialEventLockError(ValueError):
    """Lock state cannot safely be read or changed."""


def _now_utc():
    return datetime.now(timezone.utc)


def _timestamp(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        raise SpecialEventLockError("The unlock time is not a valid date and time.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError, OSError) as error:
        raise SpecialEventLockError(
            "The unlock time is not a valid date and time."
        ) from error


def _empty_state():
    return {
        "active": False,
        "title": _DEFAULT_TITLE,
        "auto_unlock_at": None,
        "activated_at": None,
        "active_session_only": False,
        "lock_id": None,
    }


class SpecialEventLock:
    """Store lock state atomically without creating a file for an unused lock."""

    def __init__(self, path, *, clock=None):
        self.path = Path(path)
        self.clock = clock or _now_utc
        self._lock = threading.RLock()
        self._access = threading.Condition()
        self._request_threads = {}
        self._activation_pending = False
        self._activation_owner = None
        self._activation_depth = 0

    @contextmanager
    def request_scope(self):
        thread = threading.get_ident()
        with self._access:
            while self._activation_pending and thread not in self._request_threads:
                self._access.wait()
            self._request_threads[thread] = self._request_threads.get(thread, 0) + 1
        try:
            yield
        finally:
            with self._access:
                remaining = self._request_threads[thread] - 1
                if remaining:
                    self._request_threads[thread] = remaining
                else:
                    del self._request_threads[thread]
                self._access.notify_all()

    @contextmanager
    def _activate_scope(self):
        armed = False
        reentrant = False
        thread = threading.get_ident()
        deadline = time.monotonic() + _ACTIVATION_TIMEOUT_SECONDS
        try:
            with self._access:
                if self._activation_owner == thread:
                    self._activation_depth += 1
                    reentrant = True
                else:
                    if self._activation_pending and thread in self._request_threads:
                        raise SpecialEventLockError(
                            "Another guest lock change is already in progress."
                        )
                    while self._activation_pending:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise SpecialEventLockError(
                                "The guest lock change timed out waiting for another change."
                            )
                        self._access.wait(remaining)
                    self._activation_pending = True
                    self._activation_owner = thread
                    self._activation_depth = 1
                    armed = True
                    self._access.notify_all()
                    while sum(
                        count for owner, count in self._request_threads.items()
                        if owner != thread
                    ):
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise SpecialEventLockError(
                                "The guest lock change timed out waiting for requests to finish."
                            )
                        self._access.wait(remaining)
            yield
        finally:
            if armed or reentrant:
                with self._access:
                    if armed:
                        self._activation_depth = 0
                        self._activation_owner = None
                        self._activation_pending = False
                    else:
                        self._activation_depth -= 1
                    self._access.notify_all()

    def _time(self):
        value = self.clock()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise SpecialEventLockError("The current time is not available safely.")
        return value.astimezone(timezone.utc)

    @staticmethod
    def _validate(state):
        if not isinstance(state, dict) or set(state) != _FIELDS:
            raise SpecialEventLockError("The saved guest lock has an invalid format.")
        if type(state["active"]) is not bool or type(state["active_session_only"]) is not bool:
            raise SpecialEventLockError("The saved guest lock has an invalid setting.")
        title = state["title"]
        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title) > 120
            or any(
                ord(char) < 32
                or ord(char) == 127
                or 0xD800 <= ord(char) <= 0xDFFF
                for char in title
            )
        ):
            raise SpecialEventLockError("The saved guest lock has an invalid title.")
        if state["auto_unlock_at"] is not None:
            _timestamp(state["auto_unlock_at"])
        if state["activated_at"] is not None:
            _timestamp(state["activated_at"])
        if state["active"]:
            if (
                not isinstance(state["lock_id"], str)
                or not _LOCK_ID.fullmatch(state["lock_id"])
                or state["activated_at"] is None
            ):
                raise SpecialEventLockError("The saved guest lock has an invalid identity.")
        elif (
            state["lock_id"] is not None
            or state["auto_unlock_at"] is not None
            or state["activated_at"] is not None
            or state["active_session_only"]
        ):
            raise SpecialEventLockError("The saved guest lock has inconsistent settings.")
        return state

    def _write(self, state):
        self._validate(state)
        prepared_adventures._write_atomic(
            self.path,
            (json.dumps(state, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"),
        )

    def _read(self):
        try:
            with self.path.open("rb") as source:
                data = source.read(_MAX_LOCK_BYTES + 1)
        except FileNotFoundError:
            return _empty_state()
        except OSError as error:
            raise SpecialEventLockError("The saved guest lock could not be read.") from error
        try:
            state = prepared_adventures._strict_json(
                data, field="special_event_lock.json", maximum=_MAX_LOCK_BYTES
            )
        except prepared_adventures.PreparedAdventureError as error:
            raise SpecialEventLockError("The saved guest lock is invalid.") from error
        return self._validate(state)

    def state(self):
        with self._lock:
            state = self._read()
            if (
                state["active"]
                and state["auto_unlock_at"] is not None
                and _timestamp(state["auto_unlock_at"]) <= self._time()
            ):
                state = _empty_state()
                try:
                    self._write(state)
                except OSError as error:
                    raise SpecialEventLockError(
                        "The expired guest lock could not be cleared safely."
                    ) from error
            return state

    def activate(self, title, *, auto_unlock_at=None, active_session_only=False):
        with self._activate_scope(), self._lock:
            if self.state()["active"]:
                raise SpecialEventLockError("A guest lock is already active.")
            if type(active_session_only) is not bool:
                raise SpecialEventLockError("The guest lock session choice is invalid.")
            now = self._time()
            if auto_unlock_at is not None:
                unlock = _timestamp(auto_unlock_at)
                if unlock <= now:
                    raise SpecialEventLockError("Choose an unlock time in the future.")
                auto_unlock_at = unlock.isoformat()
            state = {
                "active": True,
                "title": title,
                "auto_unlock_at": auto_unlock_at,
                "activated_at": now.isoformat(),
                "active_session_only": active_session_only,
                "lock_id": secrets.token_hex(16),
            }
            self._write(state)
            return state.copy()

    def clear(self, expected_lock_id):
        with self._activate_scope(), self._lock:
            state = self.state()
            if (
                not state["active"]
                or not isinstance(expected_lock_id, str)
                or not _LOCK_ID.fullmatch(expected_lock_id)
                or not secrets.compare_digest(state["lock_id"], expected_lock_id)
            ):
                raise SpecialEventLockError("The guest lock changed; refresh before unlocking.")
            cleared = _empty_state()
            self._write(cleared)
            return cleared

    def clear_completed_session(self, expected_lock_id):
        with self._lock:
            state = self.state()
            if not state["active"] or not state["active_session_only"]:
                return state
            return self.clear(expected_lock_id)


class OwnerSessions:
    """Keep short-lived PIN grants in memory, scoped to one lock and HA identity."""

    def __init__(self, *, clock=None):
        self.clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._sessions = {}
        self._failures = deque()

    def grant(self, configured_pin, submitted_pin, lock_id, identity):
        with self._lock:
            now = self.clock()
            while self._failures and self._failures[0] <= now - 300:
                self._failures.popleft()
            if len(self._failures) >= 5:
                return None, "rate_limited"
            valid = (
                isinstance(configured_pin, str)
                and bool(configured_pin)
                and isinstance(submitted_pin, str)
                and len(submitted_pin) <= 128
                and isinstance(lock_id, str)
                and bool(_LOCK_ID.fullmatch(lock_id))
            )
            if valid:
                try:
                    valid = hmac.compare_digest(
                        configured_pin.encode("utf-8"), submitted_pin.encode("utf-8")
                    )
                except UnicodeEncodeError:
                    valid = False
            if not valid:
                self._failures.append(now)
                return None, "invalid_pin"
            self._failures.clear()
            self._sessions = {
                digest: item
                for digest, item in self._sessions.items()
                if item["expires_at"] > now
            }
            if len(self._sessions) >= 128:
                return None, "session_limit"
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
            self._sessions[digest] = {
                "lock_id": lock_id,
                "identity": identity,
                "expires_at": now + 3600,
            }
            return token, None

    def authorized(self, token, lock_id, identity):
        if (
            not isinstance(token, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
        ):
            return False
        with self._lock:
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
            item = self._sessions.get(digest)
            if not item:
                return False
            if item["expires_at"] <= self.clock():
                self._sessions.pop(digest, None)
                return False
            return item["lock_id"] == lock_id and item["identity"] == identity
