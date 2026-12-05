"""Persistent, bounded coordination for ordinary telephone deliveries."""

import copy
import json
import os
import re
import tempfile
import threading
import time


JOB_ID_PATTERN = re.compile(r"\d{12}")
IDENTIFIER_PATTERN = re.compile(r"[0-9a-f]{32}")
MAX_ATTEMPTS = 500
MAX_EVENTS_PER_ATTEMPT = 40
MAX_CALLBACK_SECONDS = 720
MAX_PENDING_ORIGIN_HANGUPS = 256
PENDING_ORIGIN_HANGUP_SECONDS = 300

TERMINAL_STATES = {
    "audio_preparation_failed",
    "playback_completed",
    "playback_failed",
    "playback_interrupted",
    "busy",
    "unanswered",
    "unavailable",
    "origination_failed",
    "ready_webhook_failed",
    "cancelled",
    "expired",
}

ACTIVE_CALL_STATES = {
    "origination_claimed",
    "origination_requested",
    "ringing",
    "answered",
    "playback_started",
}

EVENT_STATES = {
    "audio_preparation_failed",
    "ready_webhook_dispatching",
    "ready_webhook_accepted",
    "ready_webhook_failed",
    "origination_requested",
    "ringing",
    "answered",
    "playback_started",
    "playback_completed",
    "playback_failed",
    "playback_interrupted",
    "busy",
    "unanswered",
    "unavailable",
    "origination_failed",
    "cancelled",
    "expired",
}

EVENT_PREDECESSORS = {
    "ready_webhook_accepted": {"ready_webhook_dispatching"},
    "origination_requested": {"origination_claimed"},
    "ringing": {"origination_requested"},
    "answered": {"origination_requested", "ringing"},
    "playback_started": {"answered"},
    "playback_completed": {"playback_started"},
    "playback_failed": {"playback_started"},
    "playback_interrupted": {"playback_started"},
    "busy": {"origination_requested", "ringing"},
    "unanswered": {"origination_requested", "ringing"},
    "unavailable": {"origination_requested", "ringing"},
    "origination_failed": {"origination_claimed", "origination_requested"},
    "ready_webhook_failed": {"ready_webhook_dispatching"},
}


class DeliveryConflict(ValueError):
    """Raised when a stale or out-of-order delivery operation is rejected."""


class DeliveryJournal:
    def __init__(self, path, clock=None):
        self.path = os.fspath(path)
        self.clock = clock or time.time
        self._lock = threading.RLock()
        self._data = self._read()

    def _read(self):
        try:
            with open(self.path, "r", encoding="utf-8") as journal_file:
                data = json.load(journal_file)
        except FileNotFoundError:
            return {
                "version": 1,
                "attempts": {},
                "pending_origin_hangups": {},
            }
        except (json.JSONDecodeError, OSError) as error:
            raise RuntimeError("Delivery journal could not be loaded.") from error
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or not isinstance(data.get("attempts"), dict)
        ):
            raise RuntimeError("Delivery journal has an unsupported format.")
        if "pending_origin_hangups" not in data:
            data["pending_origin_hangups"] = {}
        elif not isinstance(data["pending_origin_hangups"], dict):
            raise RuntimeError("Delivery journal has invalid pending origin events.")
        return data

    def _write(self):
        directory = os.path.dirname(self.path)
        os.makedirs(directory, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=directory,
                prefix=".delivery-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                json.dump(self._data, temporary_file, separators=(",", ":"))
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, self.path)
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.remove(temporary_path)

    def _append_event(self, attempt, event):
        events = attempt.setdefault("events", [])
        events.append({"event": event, "at": self.clock()})
        del events[:-MAX_EVENTS_PER_ATTEMPT]
        attempt["updated_at"] = self.clock()

    def _prune(self):
        attempts = self._data["attempts"]
        if len(attempts) <= MAX_ATTEMPTS:
            return
        terminal = sorted(
            (
                attempt
                for attempt in attempts.values()
                if attempt.get("status") in TERMINAL_STATES
            ),
            key=lambda attempt: attempt.get("updated_at", 0),
        )
        for attempt in terminal:
            if len(attempts) <= MAX_ATTEMPTS:
                break
            attempts.pop(attempt.get("job_id"), None)

    def _prune_pending_origin_hangups(self):
        pending = self._data["pending_origin_hangups"]
        cutoff = self.clock() - PENDING_ORIGIN_HANGUP_SECONDS
        for channel_id, hung_up_at in list(pending.items()):
            if (
                not isinstance(channel_id, str)
                or not isinstance(hung_up_at, (int, float))
                or hung_up_at < cutoff
                or hung_up_at > self.clock()
            ):
                pending.pop(channel_id, None)
        if len(pending) > MAX_PENDING_ORIGIN_HANGUPS:
            oldest = sorted(pending, key=pending.get)
            for channel_id in oldest[: len(pending) - MAX_PENDING_ORIGIN_HANGUPS]:
                pending.pop(channel_id, None)

    def get(self, job_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            return copy.deepcopy(attempt) if attempt else None

    def all_attempts(self):
        with self._lock:
            return copy.deepcopy(list(self._data["attempts"].values()))

    def get_by_origin(self, origin_channel_id):
        if not origin_channel_id:
            return None
        with self._lock:
            matches = [
                attempt
                for attempt in self._data["attempts"].values()
                if attempt.get("origin_channel_id") == origin_channel_id
            ]
            if not matches:
                return None
            attempt = max(matches, key=lambda item: item.get("created_at", 0))
            return copy.deepcopy(attempt)

    def create(self, job_id, attempt_id, origin_channel_id=None):
        if not isinstance(job_id, str) or not JOB_ID_PATTERN.fullmatch(job_id):
            raise ValueError("Invalid delivery job identifier.")
        if not isinstance(attempt_id, str) or not IDENTIFIER_PATTERN.fullmatch(
            attempt_id
        ):
            raise ValueError("Invalid delivery attempt identifier.")
        if origin_channel_id is not None and (
            not isinstance(origin_channel_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", origin_channel_id)
        ):
            raise ValueError("Invalid originating channel identifier.")

        with self._lock:
            self._prune_pending_origin_hangups()
            existing = self._data["attempts"].get(job_id)
            if existing:
                return copy.deepcopy(existing), False
            if origin_channel_id:
                for attempt in self._data["attempts"].values():
                    if attempt.get("origin_channel_id") == origin_channel_id:
                        return copy.deepcopy(attempt), False
            now = self.clock()
            origin_hung_up_at = (
                self._data["pending_origin_hangups"].pop(origin_channel_id, None)
                if origin_channel_id
                else None
            )
            events = [{"event": "queued", "at": now}]
            if origin_hung_up_at is not None:
                events.insert(
                    0,
                    {"event": "caller_disconnected", "at": origin_hung_up_at},
                )
            attempt = {
                "job_id": job_id,
                "attempt_id": attempt_id,
                "transition_id": None,
                "source_action": None,
                "case_id": None,
                "source_stage": None,
                "current_transition_id": None,
                "current_stage": None,
                "recording_type": "pending",
                "recording_file": f"{job_id}.wav",
                "origin_channel_id": origin_channel_id,
                "origin_hung_up_at": origin_hung_up_at,
                "origin_expired": False,
                "audio_prepared": False,
                "fallback": False,
                "status": "queued",
                "events": events,
                "created_at": now,
                "updated_at": now,
            }
            self._data["attempts"][job_id] = attempt
            self._prune()
            self._write()
            return copy.deepcopy(attempt), True

    def fail_audio_preparation(self, job_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if not attempt or attempt.get("status") in TERMINAL_STATES:
                return False
            attempt["status"] = "audio_preparation_failed"
            self._append_event(attempt, "audio_preparation_failed")
            self._write()
            return True

    def prepare_audio(
        self,
        job_id,
        attempt_id,
        context,
        recording_type,
        fallback,
        operational_failure=None,
    ):
        if not isinstance(context, dict):
            raise ValueError("Invalid delivery context.")
        transition_id = context.get("transition_id")
        if transition_id is not None and (
            not isinstance(transition_id, str)
            or not IDENTIFIER_PATTERN.fullmatch(transition_id)
        ):
            raise ValueError("Invalid delivery transition identifier.")
        current_transition_id = context.get("current_transition_id")
        if current_transition_id is not None and (
            not isinstance(current_transition_id, str)
            or not IDENTIFIER_PATTERN.fullmatch(current_transition_id)
        ):
            raise ValueError("Invalid current transition identifier.")
        action = context.get("action")
        if action is not None and (
            not isinstance(action, str)
            or not re.fullmatch(r"[a-z_]{1,32}", action)
        ):
            raise ValueError("Invalid delivery action.")
        case_id = context.get("case_id")
        if case_id is not None and (
            not isinstance(case_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", case_id)
        ):
            raise ValueError("Invalid delivery case identifier.")
        source_stage = context.get("source_stage")
        if source_stage is not None and (
            isinstance(source_stage, bool)
            or not isinstance(source_stage, int)
            or source_stage < 0
        ):
            raise ValueError("Invalid delivery stage.")
        current_stage = context.get("current_stage")
        if current_stage is not None and (
            isinstance(current_stage, bool)
            or not isinstance(current_stage, int)
            or current_stage < 0
        ):
            raise ValueError("Invalid current delivery stage.")
        allowed_recording_types = {
            "original_narrative",
            "correct_answer_response",
            "incorrect_answer_response",
            "hint",
            "opening_scene",
            "ending_scene",
            "explicit_replay_0202",
            "current_stage_recovery_0505",
            "technical_notification",
        }
        if recording_type not in allowed_recording_types:
            raise ValueError("Invalid delivery recording type.")
        if operational_failure is not None and (
            not isinstance(operational_failure, dict)
            or set(operational_failure) not in (
                {"processing_stage", "failure_category"},
                {
                    "processing_stage",
                    "failure_category",
                    "recovery_attempted",
                    "diagnostic_reference",
                },
            )
            or not isinstance(operational_failure.get("processing_stage"), str)
            or not re.fullmatch(
                r"[a-z][a-z0-9_]{0,63}",
                operational_failure.get("processing_stage", ""),
            )
            or not isinstance(operational_failure.get("failure_category"), str)
            or not re.fullmatch(
                r"[a-z][a-z0-9_]{0,63}",
                operational_failure.get("failure_category", ""),
            )
            or (
                "recovery_attempted" in operational_failure
                and type(operational_failure["recovery_attempted"]) is not bool
            )
            or (
                "diagnostic_reference" in operational_failure
                and (
                    not isinstance(
                        operational_failure["diagnostic_reference"], str
                    )
                    or not re.fullmatch(
                        r"(?:generation-recovery|preparation-progress)/"
                        r"[A-Za-z0-9._-]{1,120}\.json",
                        operational_failure["diagnostic_reference"],
                    )
                )
            )
            or not fallback
        ):
            raise ValueError("Invalid operational failure context.")

        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if not attempt or attempt.get("attempt_id") != attempt_id:
                raise DeliveryConflict("Delivery attempt is unknown or stale.")
            if attempt.get("status") in TERMINAL_STATES:
                raise DeliveryConflict("Delivery attempt is no longer current.")
            if attempt.get("audio_prepared"):
                return copy.deepcopy(attempt)
            attempt.update(
                transition_id=transition_id,
                source_action=action,
                case_id=case_id,
                source_stage=source_stage,
                current_transition_id=context.get("current_transition_id"),
                current_stage=context.get("current_stage"),
                recording_type=recording_type,
                audio_prepared=True,
                fallback=bool(fallback),
                status="audio_prepared",
            )
            if operational_failure is not None:
                attempt["operational_failure"] = copy.deepcopy(
                    operational_failure
                )
            attempt["recording_file"] = f"{job_id}.wav"
            self._append_event(attempt, "audio_prepared")
            self._write()
            return copy.deepcopy(attempt)

    def caller_hung_up(self, job_id, origin_channel_id):
        attempt = self.caller_hung_up_by_origin(origin_channel_id, job_id)
        if attempt is None:
            raise DeliveryConflict("Originating call event is stale.")
        return attempt

    def caller_hung_up_by_origin(self, origin_channel_id, job_id=None):
        if not isinstance(origin_channel_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_.-]{1,128}", origin_channel_id
        ):
            raise ValueError("Invalid originating channel identifier.")
        if job_id is not None and (
            not isinstance(job_id, str) or not JOB_ID_PATTERN.fullmatch(job_id)
        ):
            raise ValueError("Invalid delivery job identifier.")
        with self._lock:
            if job_id is not None:
                attempt = self._data["attempts"].get(job_id)
            else:
                matches = [
                    item
                    for item in self._data["attempts"].values()
                    if item.get("origin_channel_id") == origin_channel_id
                ]
                attempt = (
                    max(matches, key=lambda item: item.get("created_at", 0))
                    if matches
                    else None
                )
            if attempt is None and job_id is None:
                self._prune_pending_origin_hangups()
                pending = self._data["pending_origin_hangups"]
                pending.setdefault(origin_channel_id, self.clock())
                self._prune_pending_origin_hangups()
                self._write()
                return None
            if not attempt or attempt.get("origin_channel_id") != origin_channel_id:
                raise DeliveryConflict("Originating call event is stale.")
            if attempt.get("origin_hung_up_at") is not None:
                return copy.deepcopy(attempt)
            if attempt.get("origin_expired") or attempt.get("status") in TERMINAL_STATES:
                raise DeliveryConflict("Originating call event is stale.")
            attempt["origin_hung_up_at"] = self.clock()
            self._append_event(attempt, "caller_disconnected")
            self._write()
            return copy.deepcopy(attempt)

    def expire_origin(self, job_id, origin_channel_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("origin_channel_id") != origin_channel_id
                or attempt.get("origin_hung_up_at") is not None
            ):
                raise DeliveryConflict("Originating call expiry is stale.")
            if attempt.get("status") not in TERMINAL_STATES:
                attempt["origin_expired"] = True
                attempt["status"] = "expired"
                self._append_event(attempt, "expired")
                self._write()
            return copy.deepcopy(attempt)

    def begin_webhook_dispatch(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if not attempt or attempt.get("attempt_id") != attempt_id:
                raise DeliveryConflict("Delivery attempt is unknown or stale.")
            if attempt.get("status") in TERMINAL_STATES:
                raise DeliveryConflict("Delivery attempt is no longer current.")
            if attempt.get("status") in {
                "ready_webhook_dispatching",
                "ready_webhook_accepted",
                "origination_claimed",
                "origination_requested",
                "ringing",
                "answered",
                "playback_started",
            }:
                return copy.deepcopy(attempt)
            if (
                not attempt.get("audio_prepared")
                or attempt.get("origin_hung_up_at") is None
                or attempt.get("origin_expired")
            ):
                raise DeliveryConflict("Delivery attempt is not eligible.")
            attempt["status"] = "ready_webhook_dispatching"
            attempt["callback_expires_at"] = self.clock() + MAX_CALLBACK_SECONDS
            self._append_event(attempt, "ready_webhook_dispatching")
            self._write()
            return copy.deepcopy(attempt)

    def claim_origination(self, job_id, attempt_id, transition_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("transition_id") != transition_id
            ):
                raise DeliveryConflict("Delivery identifiers are unknown or stale.")
            if attempt.get("status") not in {
                "ready_webhook_accepted",
                "ready_webhook_dispatching",
            }:
                raise DeliveryConflict("Delivery attempt is not ready to originate.")
            if attempt.get("callback_expires_at", 0) <= self.clock():
                attempt["status"] = "expired"
                self._append_event(attempt, "expired")
                self._write()
                raise DeliveryConflict("Delivery attempt has expired.")
            if (
                not attempt.get("audio_prepared")
                or attempt.get("origin_hung_up_at") is None
                or attempt.get("origin_expired")
            ):
                raise DeliveryConflict("Delivery attempt is not eligible.")
            if any(
                other.get("job_id") != job_id
                and other.get("status") in ACTIVE_CALL_STATES
                for other in self._data["attempts"].values()
            ):
                raise DeliveryConflict("Another callback is in progress.")
            attempt["status"] = "origination_claimed"
            attempt["claim_expires_at"] = self.clock() + 30
            self._append_event(attempt, "origination_claimed")
            self._write()
            return copy.deepcopy(attempt)

    def record_event(self, job_id, attempt_id, transition_id, event):
        if event not in EVENT_STATES:
            raise ValueError("Invalid delivery event.")
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("transition_id") != transition_id
            ):
                raise DeliveryConflict("Delivery identifiers are unknown or stale.")

            current = attempt.get("status")
            if event in {item["event"] for item in attempt.get("events", [])}:
                return copy.deepcopy(attempt), False
            if current in TERMINAL_STATES:
                return copy.deepcopy(attempt), False
            if event in {"ready_webhook_dispatching", "origination_claimed"}:
                raise DeliveryConflict("Delivery event is internal.")
            if event == "ready_webhook_accepted":
                if current != "ready_webhook_dispatching":
                    if current in ACTIVE_CALL_STATES:
                        attempt["ready_webhook_outcome"] = "accepted"
                        self._append_event(attempt, event)
                        self._write()
                        return copy.deepcopy(attempt), False
                    raise DeliveryConflict("Ready webhook event is out of order.")
            elif event == "ready_webhook_failed":
                if current != "ready_webhook_dispatching":
                    if current in ACTIVE_CALL_STATES:
                        attempt["ready_webhook_outcome"] = "accepted"
                        self._append_event(attempt, "ready_webhook_accepted")
                        self._write()
                        return copy.deepcopy(attempt), False
                    raise DeliveryConflict("Ready webhook event is out of order.")
            elif event == "origination_requested":
                if current != "origination_claimed":
                    raise DeliveryConflict("Origination event is out of order.")
            else:
                allowed_previous = EVENT_PREDECESSORS.get(event, set())
                if current not in allowed_previous:
                    if current in TERMINAL_STATES or (
                        current in ACTIVE_CALL_STATES
                        and event in {
                            "answered",
                            "ringing",
                            "playback_started",
                        }
                    ):
                        return copy.deepcopy(attempt), False
                    raise DeliveryConflict("Delivery event is out of order.")

            attempt["status"] = event
            if event == "ready_webhook_accepted":
                attempt["ready_webhook_outcome"] = "accepted"
            elif event == "ready_webhook_failed":
                attempt["ready_webhook_outcome"] = "failed"
            elif event == "origination_requested":
                attempt["call_expires_at"] = self.clock() + MAX_CALLBACK_SECONDS
            if event in TERMINAL_STATES:
                attempt.pop("claim_expires_at", None)
            self._append_event(attempt, event)
            self._write()
            return copy.deepcopy(attempt), True

    def recover_after_restart(self):
        with self._lock:
            changed = False
            if self._data["pending_origin_hangups"]:
                self._data["pending_origin_hangups"].clear()
                changed = True
            recovered = []
            for attempt in self._data["attempts"].values():
                status = attempt.get("status")
                if status in TERMINAL_STATES:
                    continue
                if status in ACTIVE_CALL_STATES:
                    attempt["status"] = "expired"
                    self._append_event(attempt, "expired")
                    changed = True
                elif status != "queued":
                    attempt["status"] = "cancelled"
                    self._append_event(attempt, "cancelled")
                    changed = True
                else:
                    attempt["status"] = "cancelled"
                    self._append_event(attempt, "cancelled")
                    changed = True
                attempt["origin_expired"] = True
                recovered.append(copy.deepcopy(attempt))
            if changed:
                self._write()
            return recovered

    def expire_claims(self):
        with self._lock:
            changed = False
            for attempt in self._data["attempts"].values():
                if (
                    attempt.get("status") == "origination_claimed"
                    and attempt.get("claim_expires_at", 0) <= self.clock()
                ):
                    attempt["status"] = "origination_failed"
                    attempt.pop("claim_expires_at", None)
                    self._append_event(attempt, "origination_failed")
                    changed = True
            if changed:
                self._write()

    def expire_unclaimed_callback(self, job_id, attempt_id, transition_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("transition_id") != transition_id
                or attempt.get("status")
                not in {"ready_webhook_dispatching", "ready_webhook_accepted"}
                or attempt.get("callback_expires_at", 0) > self.clock()
            ):
                return None
            attempt["status"] = "expired"
            self._append_event(attempt, "expired")
            self._write()
            return copy.deepcopy(attempt)

    def expire_active_call(self, job_id, attempt_id, transition_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("transition_id") != transition_id
                or attempt.get("status") not in ACTIVE_CALL_STATES
                or attempt.get("call_expires_at", 0) > self.clock()
            ):
                return None
            attempt["status"] = "expired"
            attempt.pop("claim_expires_at", None)
            self._append_event(attempt, "expired")
            self._write()
            return copy.deepcopy(attempt)

    def cancel(self, job_id, attempt_id, transition_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("transition_id") != transition_id
            ):
                raise DeliveryConflict("Delivery identifiers are unknown or stale.")
            if attempt.get("status") in ACTIVE_CALL_STATES:
                raise DeliveryConflict("An active callback cannot be cancelled here.")
            if attempt.get("status") in TERMINAL_STATES:
                return copy.deepcopy(attempt), False
            attempt["status"] = "cancelled"
            self._append_event(attempt, "cancelled")
            self._write()
            return copy.deepcopy(attempt), True

    def cancel_unstarted(self, job_id, attempt_id, transition_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("transition_id") != transition_id
            ):
                raise DeliveryConflict("Delivery identifiers are unknown or stale.")
            if attempt.get("status") not in {
                "origination_requested",
                "ringing",
                "answered",
            }:
                raise DeliveryConflict("Playback has started or delivery is terminal.")
            attempt["status"] = "cancelled"
            attempt.pop("claim_expires_at", None)
            self._append_event(attempt, "cancelled")
            self._write()
            return copy.deepcopy(attempt)


class DeliveryCoordinator:
    def __init__(
        self,
        journal,
        delay_seconds,
        on_eligible,
        is_current,
        clock=None,
        timer_factory=None,
    ):
        if not isinstance(delay_seconds, int) or delay_seconds < 5:
            raise ValueError("Handset safety delay must be at least five seconds.")
        self.journal = journal
        self.delay_seconds = delay_seconds
        self.on_eligible = on_eligible
        self.is_current = is_current
        self.clock = clock or time.time
        self.timer_factory = timer_factory or threading.Timer
        self._lock = threading.Lock()
        self._timers = {}

    def consider(self, job_id):
        attempt = self.journal.get(job_id)
        if (
            not attempt
            or not attempt.get("audio_prepared")
            or attempt.get("origin_hung_up_at") is None
            or attempt.get("origin_expired")
            or attempt.get("status") not in {"queued", "audio_prepared"}
        ):
            return False
        due_at = attempt["origin_hung_up_at"] + self.delay_seconds
        delay = max(0, due_at - self.clock())
        with self._lock:
            if job_id in self._timers:
                return False
            timer = self.timer_factory(delay, self._deliver, args=(job_id,))
            timer.daemon = True
            self._timers[job_id] = timer
            timer.start()
        return True

    def _deliver(self, job_id):
        with self._lock:
            self._timers.pop(job_id, None)
        attempt = self.journal.get(job_id)
        if (
            not attempt
            or not attempt.get("audio_prepared")
            or attempt.get("origin_hung_up_at") is None
            or attempt.get("origin_expired")
            or attempt.get("status") != "audio_prepared"
        ):
            return
        if self.clock() < attempt["origin_hung_up_at"] + self.delay_seconds:
            self.consider(job_id)
            return
        if not self.is_current(attempt):
            try:
                self.journal.cancel(
                    attempt["job_id"],
                    attempt["attempt_id"],
                    attempt.get("transition_id"),
                )
            except DeliveryConflict:
                pass
            return
        try:
            dispatch_attempt = self.journal.begin_webhook_dispatch(
                attempt["job_id"], attempt["attempt_id"]
            )
        except DeliveryConflict:
            return
        self.on_eligible(dispatch_attempt)

    def cancel(self, job_id):
        with self._lock:
            timer = self._timers.pop(job_id, None)
        if timer:
            timer.cancel()
            return True
        return False

    def cancel_all(self):
        with self._lock:
            timers = list(self._timers.values())
            self._timers.clear()
        for timer in timers:
            timer.cancel()
