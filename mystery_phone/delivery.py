"""Persistent, bounded coordination for ordinary telephone deliveries."""

import copy
import hashlib
import hmac
import json
import os
import re
import tempfile
import threading
import time

if __package__:
    from . import supervisor_notifications
else:
    import supervisor_notifications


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
    "declined",
    "unavailable",
    "unregistered",
    "unreachable",
    "origination_failed",
    "ready_webhook_failed",
    "cancelled",
    "expired",
    "ring_test_completed",
}

ACTIVE_CALL_STATES = {
    "origination_claimed",
    "origination_requested",
    "ringing",
    "answered",
    "playback_started",
}

PHONE_DESTINATIONS = {"physical_telephone", "linphone"}
VISUAL_DESTINATION = "home_assistant"
INITIATION_TYPES = {
    "telephone_originated",
    "linphone_originated",
    "dashboard_originated",
    "scheduled_authorized",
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
    "declined",
    "unavailable",
    "unregistered",
    "unreachable",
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
    "declined": {"origination_requested", "ringing", "answered"},
    "unavailable": {"origination_requested", "ringing"},
    "unregistered": {"origination_requested", "ringing"},
    "unreachable": {"origination_requested", "ringing"},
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

    def create(
        self,
        job_id,
        attempt_id,
        origin_channel_id=None,
        *,
        initiation_type="telephone_originated",
        destination="physical_telephone",
        destination_extension=None,
        request_id=None,
        adventure_id=None,
        revision=None,
        gameplay_session_id=None,
        transaction_id=None,
        purpose="gameplay",
        soundcheck_content_sha256=None,
        notification_target=None,
        screen_owner_id=None,
    ):
        if not isinstance(job_id, str) or not JOB_ID_PATTERN.fullmatch(job_id):
            raise ValueError("Invalid delivery job identifier.")
        if not isinstance(attempt_id, str) or not IDENTIFIER_PATTERN.fullmatch(
            attempt_id
        ):
            raise ValueError("Invalid delivery attempt identifier.")
        if initiation_type not in INITIATION_TYPES:
            raise ValueError("Invalid delivery initiation type.")
        if initiation_type == "scheduled_authorized":
            raise DeliveryConflict("Scheduled delivery is disabled.")
        if destination not in PHONE_DESTINATIONS | {VISUAL_DESTINATION}:
            raise ValueError("Invalid delivery destination.")
        if purpose not in {"gameplay", "christmas_soundcheck", "special_ring_test"}:
            raise ValueError("Invalid delivery purpose.")
        if purpose == "christmas_soundcheck":
            if (
                initiation_type != "dashboard_originated"
                or not isinstance(adventure_id, str)
                or not isinstance(revision, int)
                or isinstance(revision, bool)
                or revision < 1
                or not isinstance(soundcheck_content_sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", soundcheck_content_sha256)
            ):
                raise ValueError("Invalid Christmas soundcheck identity.")
        elif soundcheck_content_sha256 is not None:
            raise ValueError("Unexpected soundcheck revision identity.")
        if purpose == "special_ring_test" and (
            initiation_type != "dashboard_originated"
            or destination != VISUAL_DESTINATION
            or adventure_id is not None
            or revision is not None
            or gameplay_session_id is not None
            or transaction_id is not None
        ):
            raise ValueError("Invalid special ring test identity.")
        if notification_target is not None and notification_target not in {
            "this_screen",
            "owner",
            "partner",
        }:
            raise ValueError("Invalid mobile notification target.")
        if screen_owner_id is not None and (
            not isinstance(screen_owner_id, str)
            or not IDENTIFIER_PATTERN.fullmatch(screen_owner_id)
        ):
            raise ValueError("Invalid screen owner identifier.")
        if (
            destination_extension is None
            and initiation_type == "telephone_originated"
            and destination == "physical_telephone"
        ):
            destination_extension = "8000"
        if initiation_type == "dashboard_originated" and origin_channel_id is not None:
            raise ValueError("Dashboard delivery cannot have an originating channel.")
        if initiation_type in {"telephone_originated", "linphone_originated"} and (
            origin_channel_id is None
        ):
            raise ValueError("Telephone delivery requires an originating channel.")
        if origin_channel_id is not None and (
            not isinstance(origin_channel_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", origin_channel_id)
        ):
            raise ValueError("Invalid originating channel identifier.")
        if destination in PHONE_DESTINATIONS:
            if not isinstance(destination_extension, str) or not re.fullmatch(
                r"\d{3,5}", destination_extension
            ):
                raise ValueError("A configured telephone extension is required.")
        elif destination_extension is not None:
            raise ValueError("Visual delivery cannot have a telephone extension.")
        if request_id is not None and (
            not isinstance(request_id, str)
            or not IDENTIFIER_PATTERN.fullmatch(request_id)
        ):
            raise ValueError("Invalid delivery request identifier.")
        if adventure_id is not None and (
            not isinstance(adventure_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", adventure_id)
        ):
            raise ValueError("Invalid adventure identifier.")
        if revision is not None and (
            isinstance(revision, bool)
            or not isinstance(revision, int)
            or revision < 1
        ):
            raise ValueError("Invalid adventure revision.")
        for value, label in (
            (gameplay_session_id, "gameplay session"),
            (transaction_id, "gameplay transaction"),
        ):
            if value is not None and (
                not isinstance(value, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value)
            ):
                raise ValueError(f"Invalid {label} identifier.")

        with self._lock:
            self._prune_pending_origin_hangups()
            existing = self._data["attempts"].get(job_id)
            if existing:
                return copy.deepcopy(existing), False
            if request_id:
                for attempt in self._data["attempts"].values():
                    if attempt.get("request_id") == request_id:
                        return copy.deepcopy(attempt), False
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
                "request_id": request_id,
                "initiation_type": initiation_type,
                "destination": destination,
                "purpose": purpose,
                "soundcheck_content_sha256": soundcheck_content_sha256,
                "notification_target": notification_target,
                "screen_owner_id": screen_owner_id,
                "destination_extension": destination_extension,
                "transition_id": None,
                "transaction_id": transaction_id,
                "gameplay_session_id": gameplay_session_id,
                "adventure_id": adventure_id,
                "revision": revision,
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
                "acknowledgement_state": "not_started",
                "recovery_state": "recoverable",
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
                transaction_id=transition_id or attempt.get("transaction_id"),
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

    def reserve_visual_delivery(
        self,
        job_id,
        attempt_id,
        *,
        request_id,
        action,
        adventure_id=None,
        revision=None,
        gameplay_session_id=None,
        transaction_id=None,
        expires_in=90,
        expected_state_version=None,
        allow_replay=False,
        silent_test=False,
        notification_target="this_screen",
        screen_owner_id=None,
        purpose="gameplay",
        notification_service=None,
        wake_screen=False,
        notification_ingress_base=None,
        special_call_mode=None,
        special_chained_next_adventure=None,
        special_notification_image_url=None,
    ):
        if action not in {"start", "random", "resume"}:
            raise ValueError("Invalid visual delivery action.")
        if (
            isinstance(expires_in, bool)
            or not isinstance(expires_in, int)
            or not 1 <= expires_in <= 600
        ):
            raise ValueError("Invalid visual delivery expiry.")
        if expected_state_version is not None and (
            not isinstance(expected_state_version, str)
            or not IDENTIFIER_PATTERN.fullmatch(expected_state_version)
        ):
            raise ValueError("Invalid visual delivery state version.")
        if type(allow_replay) is not bool:
            raise ValueError("Invalid visual delivery replay choice.")
        if type(silent_test) is not bool:
            raise ValueError("Invalid silent test delivery flag.")
        if notification_target not in {"this_screen", "owner", "partner"}:
            raise ValueError("Invalid mobile notification target.")
        if screen_owner_id is not None and (
            not isinstance(screen_owner_id, str)
            or not IDENTIFIER_PATTERN.fullmatch(screen_owner_id)
        ):
            raise ValueError("Invalid screen owner identifier.")
        if purpose == "special_ring_test":
            if notification_ingress_base is not None:
                try:
                    notification_ingress_base = (
                        supervisor_notifications.validate_ingress_base(
                            notification_ingress_base
                        )
                    )
                except ValueError as error:
                    raise ValueError(
                        "Invalid special ring test notification."
                    ) from error
            if (
                action != "start"
                or not isinstance(notification_service, str)
                or not re.fullmatch(
                    r"notify\.mobile_app_[A-Za-z0-9_]{1,80}",
                    notification_service,
                )
                or type(wake_screen) is not bool
            ):
                raise ValueError("Invalid special ring test notification.")
            if special_call_mode not in {
                None, "test_ring_only", "tutorial_only", "live_special"
            }:
                raise ValueError("Invalid special call mode.")
            if special_call_mode == "test_ring_only" and (
                adventure_id is not None or revision is not None
            ):
                raise ValueError("A ring-only test cannot select an adventure.")
            if special_call_mode in {"tutorial_only", "live_special"} and (
                not isinstance(adventure_id, str)
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", adventure_id)
                or type(revision) is not int
                or revision < 1
            ):
                raise ValueError("A special call requires a pinned adventure revision.")
            if special_chained_next_adventure is not None and (
                special_call_mode != "live_special"
                or not isinstance(special_chained_next_adventure, dict)
                or set(special_chained_next_adventure) != {
                    "adventure_id", "revision"
                }
                or not isinstance(
                    special_chained_next_adventure.get("adventure_id"), str
                )
                or type(special_chained_next_adventure.get("revision")) is not int
                or special_chained_next_adventure["revision"] < 1
            ):
                raise ValueError("Invalid chained special call revision.")
            if (
                special_call_mode in {"test_ring_only", "tutorial_only"}
                and special_chained_next_adventure is not None
            ):
                raise ValueError("This special call mode cannot have a chained call.")
            if special_notification_image_url not in (None, ""):
                try:
                    special_notification_image_url = (
                        supervisor_notifications.validate_local_image_url(
                            special_notification_image_url
                        )
                    )
                except ValueError as error:
                    raise ValueError(
                        "Invalid special call notification image."
                    ) from error
        elif (
            purpose != "gameplay"
            or notification_service is not None
            or wake_screen is not False
            or notification_ingress_base is not None
            or special_call_mode is not None
            or special_chained_next_adventure is not None
            or special_notification_image_url is not None
        ):
            raise ValueError("Invalid visual delivery purpose.")
        attempt, created = self.create(
            job_id,
            attempt_id,
            None,
            initiation_type="dashboard_originated",
            destination=VISUAL_DESTINATION,
            request_id=request_id,
            adventure_id=(
                None if purpose == "special_ring_test" else adventure_id
            ),
            revision=None if purpose == "special_ring_test" else revision,
            gameplay_session_id=gameplay_session_id,
            transaction_id=transaction_id,
            notification_target=notification_target,
            screen_owner_id=screen_owner_id,
            purpose=purpose,
        )
        if not created:
            return attempt, False
        with self._lock:
            current = self._data["attempts"].get(job_id)
            if (
                not current
                or current.get("attempt_id") != attempt_id
                or current.get("status") != "queued"
            ):
                raise DeliveryConflict("Visual delivery reservation is stale.")
            current["source_action"] = action
            current["expected_state_version"] = expected_state_version
            current["allow_replay"] = allow_replay
            current["silent_test"] = silent_test
            if purpose == "special_ring_test":
                current["special_notification_service"] = notification_service
                current["special_wake_screen"] = wake_screen
                if special_call_mode in {"tutorial_only", "live_special"}:
                    current["adventure_id"] = adventure_id
                    current["revision"] = revision
                if special_call_mode is not None:
                    current["special_call_mode"] = special_call_mode
                if special_chained_next_adventure is not None:
                    current["special_chained_next_adventure"] = copy.deepcopy(
                        special_chained_next_adventure
                    )
                if special_notification_image_url not in (None, ""):
                    current["special_notification_image_url"] = (
                        special_notification_image_url
                    )
                if notification_ingress_base is not None:
                    current["special_ingress_base"] = notification_ingress_base
            current["status"] = "visual_pending"
            current["expires_at"] = self.clock() + expires_in
            current["acknowledgement_state"] = "awaiting_owner"
            self._append_event(current, "incoming_call")
            self._write()
            return copy.deepcopy(current), True

    def complete_special_ring_test(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("purpose") != "special_ring_test"
                or attempt.get("destination") != VISUAL_DESTINATION
            ):
                raise DeliveryConflict("The ring test is unknown or stale.")
            if attempt.get("status") == "ring_test_completed":
                return copy.deepcopy(attempt), False
            if (
                attempt.get("status") != "visual_pending"
                or attempt.get("expires_at", 0) <= self.clock()
            ):
                raise DeliveryConflict("The ring test can no longer be answered.")
            attempt["status"] = "ring_test_completed"
            attempt["acknowledgement_state"] = "answered"
            attempt["recovery_state"] = "not_started"
            attempt["notification_reference_consumed"] = True
            self._append_event(attempt, "ring_test_completed")
            self._write()
            return copy.deepcopy(attempt), True

    def bind_gameplay(
        self,
        job_id,
        attempt_id,
        *,
        transition_id,
        transaction_id,
        gameplay_session_id,
        adventure_id,
        revision,
        case_id,
    ):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("status")
                not in {
                    "queued",
                    "audio_prepared",
                    "visual_pending",
                    "answer_claimed",
                    "answered",
                }
            ):
                raise DeliveryConflict("Delivery attempt is unknown or stale.")
            if (
                not isinstance(transition_id, str)
                or not IDENTIFIER_PATTERN.fullmatch(transition_id)
                or not isinstance(transaction_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", transaction_id)
                or not isinstance(gameplay_session_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", gameplay_session_id)
                or not isinstance(adventure_id, str)
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", adventure_id)
                or isinstance(revision, bool)
                or not isinstance(revision, int)
                or revision < 1
                or not isinstance(case_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", case_id)
            ):
                raise ValueError("Invalid gameplay delivery binding.")
            attempt.update(
                transition_id=transition_id,
                transaction_id=transaction_id,
                gameplay_session_id=gameplay_session_id,
                adventure_id=adventure_id,
                revision=revision,
                case_id=case_id,
            )
            self._write()
            return copy.deepcopy(attempt)

    def claim_visual_delivery(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if not attempt or attempt.get("attempt_id") != attempt_id:
                raise DeliveryConflict("Delivery attempt is unknown or stale.")
            if attempt.get("destination") != VISUAL_DESTINATION:
                raise DeliveryConflict("This is not a visual delivery.")
            if attempt.get("status") == "answered":
                return copy.deepcopy(attempt), False
            if attempt.get("status") == "answer_claimed":
                return copy.deepcopy(attempt), False
            if attempt.get("status") != "visual_pending":
                raise DeliveryConflict("Visual delivery is no longer claimable.")
            if attempt.get("expires_at", 0) <= self.clock():
                attempt["status"] = "expired"
                attempt["acknowledgement_state"] = "expired"
                attempt["recovery_state"] = "not_started"
                attempt["notification_reference_consumed"] = True
                if (
                    attempt.get("mobile_notification_request_status") == "dispatching"
                    and attempt.get("purpose") != "special_ring_test"
                ):
                    attempt["mobile_notification_request_status"] = "expired"
                self._append_event(attempt, "expired")
                self._write()
                raise DeliveryConflict("Visual delivery has expired.")
            attempt["status"] = "answer_claimed"
            attempt["acknowledgement_state"] = "answer_claimed"
            self._append_event(attempt, "answer_claimed")
            self._write()
            return copy.deepcopy(attempt), True

    def complete_visual_delivery(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if not attempt or attempt.get("attempt_id") != attempt_id:
                raise DeliveryConflict("Delivery attempt is unknown or stale.")
            if attempt.get("status") == "answered":
                return copy.deepcopy(attempt), False
            if attempt.get("status") != "answer_claimed":
                raise DeliveryConflict("Visual delivery was not claimed for Answer.")
            attempt["status"] = "answered"
            attempt["acknowledgement_state"] = "answered"
            attempt["notification_reference_consumed"] = True
            self._append_event(attempt, "answered")
            self._write()
            return copy.deepcopy(attempt), True

    def release_visual_delivery_claim(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("status") != "answer_claimed"
            ):
                return copy.deepcopy(attempt) if attempt else None
            if attempt.get("expires_at", 0) <= self.clock():
                attempt["status"] = "expired"
                attempt["acknowledgement_state"] = "expired"
                self._append_event(attempt, "expired")
            else:
                attempt["status"] = "visual_pending"
                attempt["acknowledgement_state"] = "awaiting_owner"
                self._append_event(attempt, "answer_claim_released")
            self._write()
            return copy.deepcopy(attempt)

    def expire_visual_delivery(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("status") != "visual_pending"
                or attempt.get("expires_at", 0) > self.clock()
            ):
                return copy.deepcopy(attempt) if attempt else None
            attempt["status"] = "expired"
            attempt["acknowledgement_state"] = "expired"
            attempt["recovery_state"] = "not_started"
            attempt["notification_reference_consumed"] = True
            if (
                attempt.get("mobile_notification_request_status") == "dispatching"
                and attempt.get("purpose") != "special_ring_test"
            ):
                attempt["mobile_notification_request_status"] = "expired"
            self._append_event(attempt, "expired")
            self._write()
            return copy.deepcopy(attempt)

    def cancel_visual_delivery(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if not attempt or attempt.get("attempt_id") != attempt_id:
                raise DeliveryConflict("Delivery attempt is unknown or stale.")
            if attempt.get("destination") != VISUAL_DESTINATION:
                raise DeliveryConflict("This is not a visual delivery.")
            if attempt.get("status") in TERMINAL_STATES:
                return copy.deepcopy(attempt), False
            if attempt.get("status") != "visual_pending":
                raise DeliveryConflict("Visual delivery has already been answered.")
            attempt["status"] = "cancelled"
            attempt["acknowledgement_state"] = "declined"
            attempt["recovery_state"] = "not_started"
            attempt["notification_reference_consumed"] = True
            if (
                attempt.get("mobile_notification_request_status") == "dispatching"
                and attempt.get("purpose") != "special_ring_test"
            ):
                attempt["mobile_notification_request_status"] = "cancelled"
            self._append_event(attempt, "cancelled")
            self._write()
            return copy.deepcopy(attempt), True

    def begin_soundcheck_playback(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("purpose") != "christmas_soundcheck"
                or attempt.get("destination") != VISUAL_DESTINATION
                or attempt.get("status") != "audio_prepared"
            ):
                raise DeliveryConflict("Soundcheck is not available for playback.")
            attempt["status"] = "answered"
            attempt["acknowledgement_state"] = "answered"
            attempt["expires_at"] = self.clock() + 300
            self._append_event(attempt, "answered")
            self._write()
            return copy.deepcopy(attempt)

    def expire_soundcheck(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("purpose") != "christmas_soundcheck"
                or attempt.get("status") not in {"answered", "playback_started"}
                or attempt.get("expires_at", 0) > self.clock()
            ):
                return copy.deepcopy(attempt) if attempt else None
            attempt["status"] = "expired"
            attempt["acknowledgement_state"] = "expired"
            attempt["recovery_state"] = "available"
            self._append_event(attempt, "expired")
            self._write()
            return copy.deepcopy(attempt)

    def set_notification_reference(self, job_id, attempt_id, reference_hash):
        if not isinstance(reference_hash, str) or not re.fullmatch(
            r"[0-9a-f]{64}", reference_hash
        ):
            raise ValueError("Invalid mobile notification reference digest.")
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("destination") != VISUAL_DESTINATION
                or attempt.get("status") != "visual_pending"
                or attempt.get("expires_at", 0) <= self.clock()
                or attempt.get("notification_reference_hash")
            ):
                raise DeliveryConflict(
                    "Mobile notification reference cannot be issued."
                )
            attempt["notification_reference_hash"] = reference_hash
            attempt["notification_reference_consumed"] = False
            attempt["mobile_notification_request_status"] = "dispatching"
            self._write()
            return copy.deepcopy(attempt)

    def consume_notification_reference(self, reference_hash):
        if not isinstance(reference_hash, str) or not re.fullmatch(
            r"[0-9a-f]{64}", reference_hash
        ):
            return None, "invalid"
        with self._lock:
            for attempt in self._data["attempts"].values():
                stored_hash = attempt.get("notification_reference_hash")
                if not isinstance(stored_hash, str) or not hmac.compare_digest(
                    stored_hash, reference_hash
                ):
                    continue
                if attempt.get("notification_reference_consumed") is True:
                    return None, "already_used"
                attempt["notification_reference_consumed"] = True
                if attempt.get("status") != "visual_pending":
                    self._write()
                    return None, "not_pending"
                if attempt.get("expires_at", 0) <= self.clock():
                    attempt["status"] = "expired"
                    attempt["acknowledgement_state"] = "expired"
                    attempt["recovery_state"] = "not_started"
                    self._append_event(attempt, "expired")
                    self._write()
                    return None, "expired"
                self._append_event(attempt, "mobile_notification_opened")
                self._write()
                return copy.deepcopy(attempt), "opened"
        return None, "unknown"

    def record_mobile_notification_request(self, job_id, attempt_id, accepted):
        if type(accepted) is not bool:
            raise ValueError("Mobile notification outcome must be boolean.")
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("destination") != VISUAL_DESTINATION
                or attempt.get("mobile_notification_request_status")
                != "dispatching"
            ):
                return copy.deepcopy(attempt) if attempt else None
            status = "home_assistant_webhook_accepted" if accepted else "failed"
            attempt["mobile_notification_request_status"] = status
            self._append_event(
                attempt,
                (
                    "mobile_notification_webhook_accepted"
                    if accepted
                    else "mobile_notification_request_failed"
                ),
            )
            self._write()
            return copy.deepcopy(attempt)

    def record_special_notification_request(self, job_id, attempt_id, result):
        if (
            not isinstance(result, dict)
            or result.get("notification") not in {"accepted", "rejected", "uncertain", "not_sent"}
            or result.get("wake_screen") not in {"accepted", "rejected", "uncertain", "not_sent", "not_requested"}
        ):
            raise ValueError("Invalid special notification result.")
        diagnostics = {}
        for key in ("notification_diagnostic", "wake_screen_diagnostic"):
            value = result.get(key)
            if value is not None and (
                not isinstance(value, str)
                or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", value)
            ):
                raise ValueError("Invalid special notification diagnostic.")
            diagnostics[key] = value
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("purpose") != "special_ring_test"
                or attempt.get("mobile_notification_request_status") != "dispatching"
            ):
                return copy.deepcopy(attempt) if attempt else None
            attempt["mobile_notification_request_status"] = {
                "accepted": "home_assistant_service_accepted",
                "rejected": "failed",
                "not_sent": "failed",
                "uncertain": "uncertain",
            }[result["notification"]]
            attempt["special_notification_result"] = {
                "notification": result["notification"],
                "wake_screen": result["wake_screen"],
                **diagnostics,
            }
            self._append_event(attempt, "special_notification_request_recorded")
            self._write()
            return copy.deepcopy(attempt)

    def claim_special_notification_clear(self, job_id, attempt_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("purpose") != "special_ring_test"
                or attempt.get("special_notification_clear") is not None
            ):
                return None
            service = attempt.get("special_notification_service")
            if not isinstance(service, str) or not re.fullmatch(
                r"notify\.mobile_app_[A-Za-z0-9_]{1,80}", service
            ):
                raise DeliveryConflict("The notification service is unavailable.")
            attempt["special_notification_clear"] = {"status": "dispatching"}
            self._append_event(attempt, "special_notification_clear_dispatching")
            self._write()
            return service

    def record_special_notification_clear(self, job_id, attempt_id, status, diagnostic):
        if status not in {"accepted", "rejected", "uncertain", "not_sent"} or (
            diagnostic is not None
            and (
                not isinstance(diagnostic, str)
                or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", diagnostic)
            )
        ):
            raise ValueError("Invalid special notification clear result.")
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("purpose") != "special_ring_test"
                or attempt.get("special_notification_clear", {}).get("status") != "dispatching"
            ):
                return copy.deepcopy(attempt) if attempt else None
            attempt["special_notification_clear"] = {
                "status": status, "diagnostic": diagnostic,
            }
            self._append_event(attempt, "special_notification_clear_recorded")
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
                attempt["notification_reference_consumed"] = True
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
            ):
                raise DeliveryConflict("Delivery attempt is not eligible.")
            initiation_type = attempt.get(
                "initiation_type", "telephone_originated"
            )
            if initiation_type in {
                "telephone_originated",
                "linphone_originated",
            }:
                if (
                    attempt.get("origin_hung_up_at") is None
                    or attempt.get("origin_expired")
                ):
                    raise DeliveryConflict("Originating call safeguards are incomplete.")
            elif initiation_type == "dashboard_originated":
                if (
                    attempt.get("origin_channel_id") is not None
                    or attempt.get("destination") not in PHONE_DESTINATIONS
                    or not attempt.get("destination_extension")
                ):
                    raise DeliveryConflict("Configured outbound destination is invalid.")
            else:
                raise DeliveryConflict("Delivery initiation type is not authorized.")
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
            if not attempt.get("audio_prepared"):
                raise DeliveryConflict("Delivery attempt is not eligible.")
            initiation_type = attempt.get(
                "initiation_type", "telephone_originated"
            )
            if initiation_type in {
                "telephone_originated",
                "linphone_originated",
            }:
                if (
                    attempt.get("origin_hung_up_at") is None
                    or attempt.get("origin_expired")
                ):
                    raise DeliveryConflict("Originating call safeguards are incomplete.")
            elif initiation_type == "dashboard_originated":
                if (
                    attempt.get("origin_channel_id") is not None
                    or attempt.get("destination") not in PHONE_DESTINATIONS
                    or not attempt.get("destination_extension")
                ):
                    raise DeliveryConflict("Configured outbound destination is invalid.")
            else:
                raise DeliveryConflict("Delivery initiation type is not authorized.")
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
                attempt["acknowledgement_state"] = "handoff_accepted"
            elif event == "ready_webhook_failed":
                attempt["ready_webhook_outcome"] = "failed"
                attempt["acknowledgement_state"] = "handoff_failed"
            elif event == "origination_requested":
                attempt["call_expires_at"] = self.clock() + MAX_CALLBACK_SECONDS
                attempt["acknowledgement_state"] = "requested"
            elif event in {"ringing", "answered", "playback_started"}:
                attempt["acknowledgement_state"] = event
            if event in TERMINAL_STATES:
                attempt["recovery_state"] = (
                    "available" if event != "playback_completed" else "complete"
                )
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
                special_changed = False
                if attempt.get("purpose") == "special_ring_test":
                    if attempt.get("mobile_notification_request_status") == "dispatching":
                        attempt["mobile_notification_request_status"] = "uncertain"
                        attempt["special_notification_result"] = {
                            "notification": "uncertain",
                            "notification_diagnostic": "interrupted_by_restart",
                            "wake_screen": (
                                "uncertain" if attempt.get("special_wake_screen") is True
                                else "not_requested"
                            ),
                            "wake_screen_diagnostic": None,
                        }
                        self._append_event(attempt, "special_notification_interrupted")
                        special_changed = True
                    clear = attempt.get("special_notification_clear")
                    if isinstance(clear, dict) and clear.get("status") == "dispatching":
                        attempt["special_notification_clear"] = {
                            "status": "uncertain",
                            "diagnostic": "interrupted_by_restart",
                        }
                        self._append_event(attempt, "special_notification_clear_interrupted")
                        special_changed = True
                    if status not in TERMINAL_STATES:
                        attempt["notification_reference_consumed"] = True
                        attempt["acknowledgement_state"] = "cancelled"
                        attempt["recovery_state"] = "not_started"
                        special_changed = True
                    changed = changed or special_changed
                if status in TERMINAL_STATES:
                    if special_changed:
                        recovered.append(copy.deepcopy(attempt))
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
                raise DeliveryConflict("An active telephone call cannot be cancelled here.")
            if attempt.get("status") in TERMINAL_STATES:
                return copy.deepcopy(attempt), False
            attempt["status"] = "cancelled"
            attempt["acknowledgement_state"] = "cancelled"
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
            attempt["acknowledgement_state"] = "cancelled"
            attempt.pop("claim_expires_at", None)
            self._append_event(attempt, "cancelled")
            self._write()
            return copy.deepcopy(attempt)

    def cancel_dashboard(self, job_id, attempt_id, transition_id):
        with self._lock:
            attempt = self._data["attempts"].get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("transition_id") != transition_id
                or attempt.get("initiation_type") != "dashboard_originated"
            ):
                raise DeliveryConflict("Delivery identifiers are unknown or stale.")
            if attempt.get("status") in TERMINAL_STATES:
                return copy.deepcopy(attempt), False
            if (
                attempt.get("status") == "playback_started"
                and attempt.get("destination") != VISUAL_DESTINATION
            ):
                raise DeliveryConflict("Delivery playback has already started.")
            was_in_flight = attempt.get("status") in ACTIVE_CALL_STATES
            attempt["status"] = "cancelled"
            attempt["acknowledgement_state"] = "cancelled"
            attempt["recovery_state"] = "available"
            attempt["call_may_still_ring"] = (
                was_in_flight and attempt.get("destination") in PHONE_DESTINATIONS
            )
            attempt.pop("claim_expires_at", None)
            self._append_event(attempt, "cancelled")
            self._write()
            return copy.deepcopy(attempt), True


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
