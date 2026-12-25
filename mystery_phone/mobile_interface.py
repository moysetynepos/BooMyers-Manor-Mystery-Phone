"""Authenticated-interface support for the prepared-adventure mobile player."""

import hashlib
import hmac
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone

if __package__:
    from . import creative_resources, prepared_adventures, prepared_fixture
    from .delivery import DeliveryConflict, TERMINAL_STATES
else:
    import creative_resources
    import prepared_adventures
    import prepared_fixture
    from delivery import DeliveryConflict, TERMINAL_STATES


APPLICATION_VERSION = "0.1.56"
SILENT_TEST_ADVENTURE_ID = prepared_fixture.FIXTURE_ID
LOGGER = logging.getLogger("boomyers.mobile_interface")
MAX_IMPORTED_PACKAGES = 8
MAX_MOBILE_AUDIO_TOKENS = 32
MOBILE_AUDIO_TOKEN_SECONDS = 4 * 60 * 60
ACTION_ID_PATTERN = re.compile(r"[0-9a-f]{32}\Z")
ADVENTURE_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}\Z")


def provider_execution_enabled(options):
    api_key = options.get("gemini_api_key")
    return (
        options.get("batch_audio_execution_enabled") is True
        and options.get("audio_production_enabled") is True
        and isinstance(api_key, str)
        and bool(api_key.strip())
        and options.get("silent_test_mode") is not True
    )


def sfx_provider_execution_enabled(options):
    api_key = options.get("elevenlabs_api_key")
    if not isinstance(api_key, str) or not api_key.strip():
        api_key = os.environ.get("ELEVENLABS_API_KEY", "")
    return (
        options.get("batch_audio_execution_enabled") is True
        and options.get("audio_production_enabled") is True
        and isinstance(api_key, str)
        and bool(api_key.strip())
        and options.get("silent_test_mode") is not True
    )


SAFE_DELIVERY_EVENTS = {
    "queued",
    "caller_disconnected",
    "incoming_call",
    "answer_claimed",
    "answer_claim_released",
    "audio_prepared",
    "visual_pending",
    "answer_claimed",
    "audio_preparation_failed",
    "ready_webhook_dispatching",
    "ready_webhook_accepted",
    "ready_webhook_failed",
    "origination_claimed",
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
SAFE_DELIVERY_FAILURES = {
    "audio_preparation_failed",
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
}


class MobileInterfaceError(ValueError):
    def __init__(self, code, message, *, status=400, next_action=None, details=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.next_action = next_action or self._default_next_action(code)
        self.details = details or {}

    @staticmethod
    def _default_next_action(code):
        if code in {
            "provider_execution_disabled",
            "provider_unavailable",
        }:
            return (
                "In Home Assistant, open the BooMyers add-on Configuration and "
                "check Audio production and Batch audio execution. Confirm the "
                "provider key is configured, save, and restart the add-on."
            )
        if code in {
            "rate_limited",
            "provider_rate_limited",
            "provider_daily_limit",
        }:
            return (
                "Google AI Studio daily limits reset at 8:00 AM UK time / midnight "
                "Pacific Time. Resume the saved plan after then; completed clips "
                "stay cached and reuse costs £0.00."
            )
        if any(word in code for word in ("adventure", "paused", "pending_action")):
            return (
                "Keep the saved adventure unchanged. Use Resume or Replay Scene "
                "when available; download the Support Report if recovery is still blocked."
            )
        if any(word in code for word in ("asset", "audio", "recording", "sound")):
            return (
                "Open the Sound Archive, refresh the recording, and enable a valid "
                "approved asset or choose a replacement."
            )
        if "package" in code or "import" in code:
            return (
                "Keep the existing adventure unchanged, correct the package, and "
                "download the Package Import Report before trying again."
            )
        return (
            "Keep the saved game unchanged, check the selected values, and download "
            "the Support Report if the problem continues."
        )


class BooMyersApplication:
    """Expose spoiler-safe prepared content and shared-engine mobile actions."""

    def __init__(
        self,
        engine,
        delivery_journal=None,
        *,
        options=None,
        delivery_dispatcher=None,
        silent_test_lock=None,
        silent_test_delivery_active=None,
        shared_asset_resolver=None,
    ):
        self.engine = engine
        self.delivery_journal = delivery_journal
        self.options = options if options is not None else {}
        self.options.setdefault("silent_test_mode", False)
        self.delivery_dispatcher = delivery_dispatcher
        self.shared_asset_resolver = shared_asset_resolver
        self._silent_test_lock = (
            silent_test_lock
            or self.options.get("_silent_test_lock")
            or threading.RLock()
        )
        self._silent_test_delivery_active = silent_test_delivery_active
        self.root = Path(engine.BASE_DIR)
        self._lock = threading.RLock()
        self._import_lock = threading.Lock()
        self._audio_tokens = {}
        self._playback_events = []
        self._last_import = None
        self._last_operation_id = None
        self._last_delivery_failure = None

    def _store(self):
        return self.engine._prepared_store(
            shared_asset_resolver=self.shared_asset_resolver
        )







    @staticmethod
    def _safe_result(result):
        failure = result.get("failed_condition")
        if isinstance(failure, dict):
            event_field = prepared_adventures._report_field(failure.get("field"))
            safe_failure = {
                "code": prepared_adventures._report_value(
                    failure.get("code")
                ),
                "field": event_field,
                "expected": prepared_adventures._report_value(
                    failure.get("expected")
                ),
                "actual": prepared_adventures._report_value(
                    failure.get("actual")
                ),
            }
        else:
            safe_failure = None
        package_id = result.get("package_id")
        if not isinstance(package_id, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9_-]{1,63}@\d{1,6}", package_id
        ):
            package_id = "not identified"
        safe_result = {
            "package_index": result.get("package_index"),
            "package_id": package_id,
            "import_operation_status": prepared_adventures._report_value(
                result.get("import_operation_status")
            ),
            "validation_status": prepared_adventures._report_value(
                result.get("validation_status")
            ),
            "publication_status": prepared_adventures._report_value(
                result.get("publication_status")
            ),
            "playback_readiness": prepared_adventures._report_value(
                result.get("playback_readiness")
            ),
            "failed_condition": safe_failure,
            "existing_content_preserved": result.get(
                "existing_content_preserved"
            ) is True,
            "retry_possible": result.get("retry_possible") is True,
            "next_action": prepared_adventures._report_value(
                result.get("next_action")
            ),
        }
        history_status = result.get("history_ledger_status")
        if history_status in {
            "recorded",
            "excluded",
            "dismissed",
            "preserved_newer_revision",
            "unavailable",
        }:
            safe_result["history_ledger_status"] = history_status
        history_warning = result.get("history_ledger_warning")
        if isinstance(history_warning, str):
            safe_result["history_ledger_warning"] = (
                prepared_adventures._report_value(history_warning)
            )
        return safe_result

    def _themes(self, adventures):
        counts = {}
        artwork = {}
        for adventure in adventures:
            entry = counts.setdefault(
                adventure["theme_id"], {"ready": 0, "unplayed": 0}
            )
            entry["ready"] += 1
            entry["unplayed"] += not adventure["played"]
            if adventure.get("cover_available") is True:
                artwork.setdefault(adventure["theme_id"], adventure)
        themes = []
        for theme_id, profile in creative_resources.THEME_PROFILES.items():
            if (
                not isinstance(profile, dict)
                or profile.get("selectable") is not True
            ):
                continue
            ready_count = counts.get(theme_id, {}).get("ready", 0)
            dial_code = profile.get("dial_code")
            if not isinstance(dial_code, str) or not re.fullmatch(r"\d{2}", dial_code):
                continue
            themes.append({
                "id": theme_id,
                "name": profile["display_name"],
                "ready_count": ready_count,
                "unplayed_count": counts.get(theme_id, {}).get("unplayed", 0),
                "artwork_available": theme_id in artwork,
                "artwork_url": (
                    "api/boomyers/adventures/"
                    f"{artwork[theme_id]['adventure_id']}/cover"
                    f"?revision={artwork[theme_id]['revision']}"
                    if theme_id in artwork
                    else None
                ),
            })
        return sorted(themes, key=lambda theme: theme["name"].casefold())

    def catalog(self, filters=None):
        filters = filters or {}
        search = filters.get("q", "").strip().casefold()
        if len(search) > 120:
            raise MobileInterfaceError(
                "search_too_long",
                "Search is limited to 120 characters.",
                next_action="Shorten the title search and try again.",
            )
        status = filters.get("status", "unplayed")
        if status not in {"unplayed", "played", "all"}:
            raise MobileInterfaceError(
                "invalid_status_filter",
                "Choose Unplayed, Played, or All.",
                next_action="Select a supported played-status filter.",
            )
        theme_id = filters.get("theme", "")
        difficulty_text = filters.get("difficulty", "")
        length = filters.get("length", "")
        valid_lengths = {"", "short", "standard", "extended", "feature_special"}
        if length not in valid_lengths:
            raise MobileInterfaceError(
                "invalid_length_filter",
                "Choose a supported adventure length.",
                next_action="Clear the Length filter and try again.",
            )
        difficulty = None
        if difficulty_text:
            if not re.fullmatch(r"[1-5]", difficulty_text):
                raise MobileInterfaceError(
                    "invalid_difficulty_filter",
                    "Choose a difficulty from 1 to 5.",
                    next_action="Choose one of the listed difficulty levels.",
                )
            difficulty = int(difficulty_text)

        adventures = self._store().public_adventures()
        themes = self._themes(adventures)
        known_themes = {theme["id"] for theme in themes}
        if theme_id and theme_id not in known_themes:
            raise MobileInterfaceError(
                "invalid_theme_filter",
                "That theme is not selectable.",
                next_action="Choose an active theme from the list.",
            )
        summary = {
            "ready": len(adventures),
            "unplayed": sum(not item["played"] for item in adventures),
            "played": sum(item["played"] for item in adventures),
        }
        filtered = []
        for adventure in adventures:
            if status == "unplayed" and adventure["played"]:
                continue
            if status == "played" and not adventure["played"]:
                continue
            if theme_id and adventure["theme_id"] != theme_id:
                continue
            if difficulty is not None and adventure["difficulty"] != difficulty:
                continue
            if length and adventure["length_category"] != length:
                continue
            if search and search not in adventure["title"].casefold():
                continue
            filtered.append(adventure)
        return {
            "summary": summary,
            "themes": themes,
            "adventures": filtered,
            "filters": {
                "status": status,
                "theme": theme_id,
                "difficulty": difficulty,
                "length": length,
                "q": filters.get("q", "").strip(),
            },
        }

    def adventure(self, adventure_id, revision=None):
        return self._store().public_adventure(adventure_id, revision)

    def puzzle_history_export(self):
        return self._store().public_puzzle_history()

    def history_ledger(self):
        return {"entries": self._store().history_ledger()}

    def showrunner_brief(self):
        return {"brief": self._store().showrunner_brief()}

    def remove_history_entry(self, body):
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("adventure_id"), str)
            or not ADVENTURE_ID_PATTERN.fullmatch(body["adventure_id"])
            or type(body.get("revision")) is not int
            or body["revision"] < 1
        ):
            raise MobileInterfaceError(
                "invalid_history_identity",
                "Select a valid adventure history entry.",
                next_action="Refresh the history list and select a valid entry.",
            )
        if body.get("confirm") is not True:
            raise MobileInterfaceError(
                "explicit_history_removal_confirmation_required",
                "Confirm removal from the permanent history ledger.",
                status=409,
                next_action="No history entry or installed audio was changed.",
            )
        return self._store().remove_history_entry(
            body["adventure_id"],
            body["revision"],
        )

    def cover(self, adventure_id, revision=None):
        return self._store().read_public_cover(adventure_id, revision)

    def delete_adventure(self, body):
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("adventure_id"), str)
            or not ADVENTURE_ID_PATTERN.fullmatch(body["adventure_id"])
        ):
            raise MobileInterfaceError(
                "invalid_adventure_identity",
                "Select a valid prepared adventure to delete.",
            )
        adventure_id = body["adventure_id"]
        if body.get("confirm") is not True:
            raise MobileInterfaceError(
                "explicit_delete_confirmation_required",
                "Confirm deletion in the protected BooMyers dialog.",
                status=409,
                next_action="No package or registry entry was changed.",
            )
        try:
            result = self._store().delete_adventure(
                adventure_id, confirm=True
            )
        except prepared_adventures.PreparedAdventureError:
            raise
        except (OSError, RuntimeError, ValueError) as error:
            raise MobileInterfaceError(
                "adventure_delete_failed",
                "The prepared adventure could not be deleted safely.",
                status=503,
                next_action="Preserve the library and export a support report before retrying.",
            ) from error
        return result

    def _physical_attempt(self, state):
        if not self.delivery_journal:
            return None
        transition = None
        if isinstance(state, dict):
            transition = state.get("pending_transition")
            if not isinstance(transition, dict):
                transition = state.get("last_transition")
        job_id = (
            transition.get(
                "delivery_attempt_job_id",
                transition.get("job_id", transition.get("notification_job_id")),
            )
            if isinstance(transition, dict)
            else None
        )
        if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
            job_id = None
        if job_id:
            attempt = self.delivery_journal.get(job_id)
            if (
                isinstance(attempt, dict)
                and attempt.get("status") not in TERMINAL_STATES
            ):
                return attempt
        current_case_id = (
            state.get("case_id") if isinstance(state, dict) else None
        )
        candidates = [
            attempt
            for attempt in self.delivery_journal.all_attempts()
            if attempt.get("status") not in TERMINAL_STATES
            and (
                attempt.get("status") == "visual_pending"
                or current_case_id is not None
                and (
                    attempt.get("case_id") == current_case_id
                    or attempt.get("gameplay_session_id") == current_case_id
                ),
            )
        ]
        if candidates:
            return max(candidates, key=lambda item: item.get("created_at", 0))
        pending = [
            attempt
            for attempt in self.delivery_journal.all_attempts()
            if attempt.get("status") == "visual_pending"
        ]
        return (
            max(pending, key=lambda item: item.get("created_at", 0))
            if pending
            else None
        )


    def _current_delivery_attempt(self, state):
        return self._physical_attempt(state)


    def _destination_settings(self):
        telephone_enabled = (
            self.options.get("dashboard_telephone_delivery_enabled") is True
        )
        physical_extension = self.options.get(
            "physical_telephone_extension", "8000"
        )
        linphone_extension = self.options.get("linphone_extension", "")
        physical_configured = isinstance(physical_extension, str) and bool(
            re.fullmatch(r"\d{3,5}", physical_extension)
        )
        linphone_configured = isinstance(linphone_extension, str) and bool(
            re.fullmatch(r"\d{3,5}", linphone_extension)
        )
        destinations = {
            "home_assistant": {
                "destination": "home_assistant",
                "title": "PLAY IN HOME ASSISTANT",
                "subtitle": "Visual player and BooMyers keypad.",
                "icon": "home",
                "configuration_state": "configured",
                "availability": "available",
                "available": True,
                "enabled": True,
                "reason": "Local prepared audio is served by this interface.",
            },
            "linphone": {
                "destination": "linphone",
                "title": "CALL MY MOBILE",
                "subtitle": "Receive a telephone call through Linphone.",
                "icon": "phone",
                "configuration_state": (
                    "configured" if linphone_configured else "not_configured"
                ),
                "availability": "unknown",
                "available": False,
                "enabled": telephone_enabled and linphone_configured,
                "reason": (
                    "Registration and reachability are not observable here."
                    if linphone_configured
                    else "Set a separate Linphone SIP extension after owner preflight."
                ),
            },
            "physical_telephone": {
                "destination": "physical_telephone",
                "title": "RING THE LANDLINE",
                "subtitle": "Use your physical telephone.",
                "icon": "phone",
                "configuration_state": (
                    "configured" if physical_configured else "not_configured"
                ),
                "availability": "unknown",
                "available": False,
                "enabled": telephone_enabled and physical_configured,
                "reason": (
                    "Registration and handset state are not observable here."
                    if physical_configured
                    else "Configure the existing physical SIP endpoint."
                ),
            },
        }
        if not telephone_enabled:
            for name in ("linphone", "physical_telephone"):
                destinations[name]["reason"] = (
                    "Dashboard telephone delivery is disabled until the "
                    "Home Assistant and Asterisk preflight is complete."
                )
        if self.options.get("delivery_simulation_enabled") is True:
            simulated = self.options.get("delivery_simulated_availability", {})
            if isinstance(simulated, dict):
                for name in ("linphone", "physical_telephone"):
                    availability = simulated.get(name)
                    if availability not in {"available", "unavailable", "unknown"}:
                        continue
                    destination = destinations[name]
                    destination["availability"] = availability
                    destination["available"] = availability == "available"
                    if availability == "unavailable":
                        destination["enabled"] = False
                    destination["reason"] = (
                        f"Preview simulation: {availability}; no real endpoint "
                        "registration or reachability was checked."
                    )
        return destinations

    @staticmethod
    def _safe_delivery(attempt):
        if not isinstance(attempt, dict):
            return None
        reveal_adventure = not (
            attempt.get("destination") == "home_assistant"
            and attempt.get("status") == "visual_pending"
        )
        job_id = attempt.get("job_id")
        attempt_id = attempt.get("attempt_id")
        destination = attempt.get("destination")
        initiation_type = attempt.get("initiation_type")
        revision = attempt.get("revision")
        status = attempt.get("status")
        acknowledgement = attempt.get("acknowledgement_state")
        recovery = attempt.get("recovery_state")
        safe = {
            "delivery_id": (
                job_id if isinstance(job_id, str) and re.fullmatch(r"\d{12}", job_id)
                else None
            ),
            "attempt_id": (
                attempt_id
                if isinstance(attempt_id, str) and ACTION_ID_PATTERN.fullmatch(attempt_id)
                else None
            ),
            "initiation_type": (
                initiation_type
                if initiation_type in {
                    "telephone_originated",
                    "linphone_originated",
                    "dashboard_originated",
                    "scheduled_authorized",
                }
                else "unknown"
            ),
            "destination": (
                destination
                if isinstance(destination, str) and destination in {
                    "physical_telephone",
                    "linphone",
                    "home_assistant",
                }
                else "unknown"
            ),
            "status": (
                status
                if isinstance(status, str) and status in SAFE_DELIVERY_EVENTS
                else "unknown"
            ),
            "action": (
                attempt.get("source_action")
                if attempt.get("source_action") in {"start", "random", "resume"}
                else "unknown"
            ),
            "silent_test": attempt.get("silent_test") is True,
            "acknowledgement_state": (
                acknowledgement
                if isinstance(acknowledgement, str)
                and acknowledgement in SAFE_DELIVERY_EVENTS | {
                    "awaiting_owner",
                    "not_started",
                    "handoff_accepted",
                    "handoff_failed",
                    "requested",
                }
                else "unknown"
            ),
            "recovery_state": (
                recovery
                if isinstance(recovery, str) and recovery in {
                    "recoverable",
                    "available",
                    "complete",
                    "not_started",
                    "unknown",
                }
                else "unknown"
            ),
            "adventure_id": (
                attempt.get("adventure_id")
                if reveal_adventure
                and isinstance(attempt.get("adventure_id"), str)
                and ADVENTURE_ID_PATTERN.fullmatch(attempt["adventure_id"])
                else None
            ),
            "revision": (
                revision
                if reveal_adventure
                and isinstance(revision, int)
                and not isinstance(revision, bool)
                and revision > 0
                else None
            ),
            "created_at": (
                attempt.get("created_at")
                if isinstance(attempt.get("created_at"), (int, float))
                else None
            ),
            "expires_at": (
                attempt.get(
                    "expires_at", attempt.get("callback_expires_at")
                )
                if isinstance(
                    attempt.get("expires_at", attempt.get("callback_expires_at")),
                    (int, float),
                )
                else None
            ),
            "call_may_still_ring": attempt.get("call_may_still_ring") is True,
        }
        return safe


    def _state_version(self, state):
        if not isinstance(state, dict):
            material = {"state": "empty"}
        else:
            pending = state.get("pending_transition")
            transition = state.get("last_transition")
            material = {
                "case_id": state.get("case_id"),
                "adventure_id": state.get("prepared_adventure_id"),
                "revision": state.get("prepared_revision"),
                "current_stage": state.get("current_stage"),
                "lives_left": state.get("lives_left"),
                "hint_index": state.get("hint_index"),
                "hints_used_on_stage": (
                    self.engine.prepared_hints_used_on_stage(state)
                ),
                "active": state.get("active"),
                "terminal_outcome": state.get("terminal_outcome"),
                "terminal_reason": state.get("terminal_reason"),
                "pending_id": (
                    pending.get("transition_id")
                    if isinstance(pending, dict)
                    else None
                ),
                "last_transition_id": (
                    transition.get("transition_id")
                    if isinstance(transition, dict)
                    else None
                ),
            }
        digest = hashlib.sha256(
            json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return digest[:32]

    def _state_audio_path(self, state):
        if not isinstance(state, dict) or state.get("game_mode") != "prepared":
            return None
        if isinstance(state.get("pending_transition"), dict):
            return None
        current_stage = state.get("current_stage")
        transition = state.get("last_transition")
        if (
            isinstance(transition, dict)
            and transition.get("case_id") == state.get("case_id")
            and transition.get("target_stage") == current_stage
        ):
            path = self.engine._gameplay_recording_path(
                transition.get("recording_file")
            )
            if path and self.engine._validate_asterisk_wav(path):
                return path
        path = self.engine._gameplay_recording_path(
            state.get("current_stage_recording_file")
        )
        if path and self.engine._validate_asterisk_wav(path):
            return path
        return None

    def _register_audio(self, path, state):
        if not isinstance(path, str) or not self.engine._validate_asterisk_wav(path):
            return None
        token = uuid.uuid4().hex
        now = time.time()
        self._audio_tokens = {
            key: value
            for key, value in self._audio_tokens.items()
            if value["expires_at"] > now
        }
        self._audio_tokens[token] = {
            "path": os.path.abspath(path),
            "case_id": state.get("case_id") if isinstance(state, dict) else None,
            "adventure_id": (
                state.get("prepared_adventure_id")
                if isinstance(state, dict)
                else None
            ),
            "revision": (
                state.get("prepared_revision") if isinstance(state, dict) else None
            ),
            "expires_at": now + MOBILE_AUDIO_TOKEN_SECONDS,
            "event_id": (
                state.get("last_transition", {}).get("event_id")
                if isinstance(state, dict)
                and isinstance(state.get("last_transition"), dict)
                else None
            ),
        }
        delivery = self._physical_attempt(state)
        if (
            delivery
            and delivery.get("destination") == "home_assistant"
            and delivery.get("status") == "answered"
        ):
            self._audio_tokens[token].update({
                "delivery_id": delivery.get("job_id"),
                "delivery_attempt_id": delivery.get("attempt_id"),
                "delivery_transition_id": delivery.get("transition_id"),
            })
        while len(self._audio_tokens) > MAX_MOBILE_AUDIO_TOKENS:
            oldest = min(
                self._audio_tokens,
                key=lambda key: self._audio_tokens[key]["expires_at"],
            )
            self._audio_tokens.pop(oldest, None)
        return token

    def audio_for_token(self, token):
        with self._silent_test_lock:
            if self.options.get("silent_test_mode") is True:
                return None
            if not isinstance(token, str) or not re.fullmatch(
                r"[0-9a-f]{32}", token
            ):
                return None
            with self._lock:
                item = self._audio_tokens.get(token)
                if not item or item["expires_at"] <= time.time():
                    self._audio_tokens.pop(token, None)
                    return None
                path = item["path"]
                state = self.engine.load_state()
                if (
                    not isinstance(state, dict)
                    or state.get("case_id") != item.get("case_id")
                    or state.get("prepared_adventure_id")
                    != item.get("adventure_id")
                    or state.get("prepared_revision") != item.get("revision")
                ):
                    return None
                if not self.engine._validate_asterisk_wav(path):
                    return None
                return Path(path)







    def record_playback_event(self, token, event):
        if event not in {"started", "completed", "interrupted", "failed"}:
            raise MobileInterfaceError(
                "invalid_playback_event",
                "The playback status is not supported.",
                next_action="Refresh the player and try local playback again.",
            )
        if self.audio_for_token(token) is None:
            raise MobileInterfaceError(
                "stale_audio_reference",
                "This recording is no longer available to the current adventure.",
                status=409,
                next_action="Refresh the player to request the current local recording.",
            )
        item = self._audio_tokens.get(token, {})
        with self._lock:
            key = (token, event)
            if not any(item["key"] == key for item in self._playback_events):
                state = self.engine.load_state()
                self._playback_events.append({
                    "key": key,
                    "event": event,
                    "recording_identity": token,
                    "adventure_id": state.get("prepared_adventure_id"),
                    "revision": state.get("prepared_revision"),
                    "recorded_at": datetime.now(timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                })
                self._playback_events = self._playback_events[-100:]
            item = self._audio_tokens.get(token, {})
            job_id = item.get("delivery_id")
            attempt_id = item.get("delivery_attempt_id")
            transition_id = item.get("delivery_transition_id")
            if job_id and self.delivery_journal:
                delivery_event = {
                    "started": "playback_started",
                    "completed": "playback_completed",
                    "interrupted": "playback_interrupted",
                    "failed": "playback_failed",
                }[event]
                try:
                    updated, applied = self.delivery_journal.record_event(
                        job_id,
                        attempt_id,
                        transition_id,
                        delivery_event,
                    )
                    if applied and transition_id:
                        self.engine.record_gameplay_delivery(
                            job_id, transition_id, delivery_event
                        )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "playback_lifecycle_not_saved",
                        "Browser playback occurred, but its delivery status could not be saved.",
                        status=503,
                        next_action="The prepared adventure state remains available. Export a support report.",
                    ) from error
        return {"status": "recorded", "acknowledges_human_listening": False}

    def _safe_active_adventure(self, state):
        adventure_id = state.get("prepared_adventure_id")
        revision = state.get("prepared_revision")
        if not isinstance(adventure_id, str) or type(revision) is not int:
            return None
        return self._store().public_adventure(
            adventure_id, revision, allow_pinned=True
        )

    def state(self):
        catalog = self.catalog({"status": "all"})
        state = self.engine.load_state()
        destinations = self._destination_settings()
        fixture = self._silent_test_fixture()
        result = {
            "application_version": APPLICATION_VERSION,
            "system_status": "local gameplay available",
            "library": catalog["summary"],
            "local_playback": (
                "available" if catalog["summary"]["ready"] else "no ready recordings"
            ),
            "delivery_destinations": destinations,
            "delivery_simulation": self.options.get(
                "delivery_simulation_enabled"
            ) is True,
            "physical_telephone": destinations["physical_telephone"],
            "active_adventure": None,
            "state_version": self._state_version(state),
            "current_audio_url": None,
            "current_audio_status": "unavailable",
            "transport": "mobile",
            "silent_test_mode": self.options.get("silent_test_mode") is True,
            "silent_test_fixture_available": fixture is not None,
            "production_office": self.production_office(),
        }
        if fixture is not None:
            result["silent_test_fixture"] = {
                "adventure_id": SILENT_TEST_ADVENTURE_ID,
                "revision": fixture["revision"],
            }
        current_delivery = self._current_delivery_attempt(state)
        if current_delivery:
            result["current_delivery"] = self._safe_delivery(current_delivery)
        if not isinstance(state, dict):
            result["system_status"] = (
                "ready" if catalog["summary"]["ready"] else "no ready adventures"
            )
            return result

        if state.get("game_mode") != "prepared":
            result["active_adventure"] = {
                "status": "protected session unavailable",
                "message": (
                    "A saved non-library session exists. It is not exposed or "
                    "changed by the mobile player."
                ),
            }
            return result

        adventure = self._safe_active_adventure(state)
        outcome = state.get("terminal_outcome")
        if outcome == "success":
            game_status = "completed"
        elif outcome == "failure" and state.get("terminal_reason") == "abandoned":
            game_status = "abandoned"
        elif outcome == "failure":
            game_status = "failed"
        elif state.get("active") is True:
            game_status = "active"
        else:
            game_status = "paused"
        result["active_adventure"] = {
            "adventure_id": state.get("prepared_adventure_id"),
            "revision": state.get("prepared_revision"),
            "title": adventure["title"] if adventure else "Pinned adventure",
            "theme": adventure["theme_name"] if adventure else "Prepared adventure",
            "difficulty": adventure["difficulty"] if adventure else None,
            "status": game_status,
            "lives_left": state.get("lives_left"),
            "maximum_lives": state.get("max_lives"),
            "hints_used_on_stage": (
                self.engine.prepared_hints_used_on_stage(state)
            ),
            "can_resume": game_status == "paused",
            "can_pause": game_status == "active",
            "can_end": game_status in {"active", "paused"},
            "pending_action": isinstance(state.get("pending_transition"), dict),
        }
        attempt = current_delivery
        if attempt:
            owns_visual_player = (
                attempt.get("destination") == "home_assistant"
                and attempt.get("status") in {"answered", "playback_started"}
            )
            result["transport"] = (
                "home_assistant"
                if owns_visual_player
                else (
                    "physical_in_flight"
                    if attempt.get("destination", "physical_telephone")
                    == "physical_telephone"
                    else (
                        f"{attempt['destination']}_in_flight"
                        if isinstance(attempt.get("destination"), str)
                        and attempt.get("destination") in {"linphone", "home_assistant"}
                        else "delivery_in_flight"
                    )
                )
            )
            result["transport_status"] = attempt.get("status", "in progress")
            result["transport_message"] = (
                "The Home Assistant visual player owns this prepared adventure."
                if owns_visual_player
                else
                "A delivery is in flight. Wait for a safe handover before "
                "submitting another gameplay action."
            )
        audio_path = self._state_audio_path(state)
        if self.options.get("silent_test_mode") is True:
            result["current_audio_status"] = (
                "Silent Test Mode is active; local prepared audio is suppressed."
            )
        elif audio_path:
            token = self._register_audio(os.fspath(audio_path), state)
            result["current_audio_url"] = f"api/boomyers/audio/{token}"
            result["current_audio_status"] = "recording ready"
        elif isinstance(state.get("pending_transition"), dict):
            result["current_audio_status"] = (
                "A gameplay transaction is recovering. State was preserved; "
                "wait for recovery before replaying or switching transport."
            )
        elif game_status not in {"completed", "failed", "abandoned"}:
            result["current_audio_status"] = (
                "The current local recording is unavailable. The adventure "
                "was preserved; use Replay Scene after the recording is repaired."
            )
        return result

    def production_office(self):
        """Return spoiler-free links and safeguards for authenticated batch tools."""
        allowed_models = {
            "gemini-3.8-flash-tts",
            "gemini-3.8-flash-lite-tts",
        }
        character_model = self.options.get("character_tts_model")
        operator_model = self.options.get("operator_tts_model")
        interval = self.options.get("tts_request_interval_seconds", 6.5)
        elevenlabs_key = self.options.get("elevenlabs_api_key")
        if not isinstance(elevenlabs_key, str) or not elevenlabs_key.strip():
            elevenlabs_key = os.environ.get("ELEVENLABS_API_KEY", "")
        if not isinstance(character_model, str) or character_model not in allowed_models:
            character_model = "gemini-3.8-flash-tts"
        if not isinstance(operator_model, str) or operator_model not in allowed_models:
            operator_model = "gemini-3.8-flash-tts"
        if (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float))
            or not 0 <= interval <= 30
        ):
            interval = 6.5
        return {
            "plan_endpoint": "api/batch-production/plan",
            "jobs_endpoint": "api/batch-production/jobs",
            "plan_report_endpoint": "api/batch-production/plans/{plan_hash}/report",
            "job_report_endpoint": "api/batch-production/jobs/{job_id}/report",
            "package_endpoint": "api/batch-production/jobs/{job_id}/package",
            "production_review_report_endpoint": (
                "api/batch-production/jobs/{job_id}/production-review-report"
            ),
            "progress_endpoint": "api/batch-production/jobs/{job_id}/progress",
            "phrase_batch_plan_endpoint": (
                "api/batch-production/phrase-batches/plan"
            ),
            "phrase_batch_jobs_endpoint": (
                "api/batch-production/phrase-batches/jobs"
            ),
            "phrase_batch_job_endpoint": (
                "api/batch-production/phrase-batches/jobs/{job_id}"
            ),
            "phrase_batch_report_endpoint": (
                "api/batch-production/phrase-batches/jobs/{job_id}/report"
            ),
            "phrase_batch_maximum": 40,
            "voice_reuse_modes": [
                "pre_recorded_only",
                "mix",
                "newly_created_only",
            ],
            "operator_audition_endpoint": (
                "api/batch-production/operator-auditions"
            ),
            "operator_audition_report_endpoint": (
                "api/batch-production/operator-auditions/"
                "{audition_id}/report"
            ),
            "provider_execution_enabled": provider_execution_enabled(self.options),
            "elevenlabs_api_key_configured": (
                isinstance(elevenlabs_key, str)
                and bool(elevenlabs_key.strip())
            ),
            "sfx_provider_execution_enabled": sfx_provider_execution_enabled(
                self.options
            ),
            "provider_execution_requires_approval": True,
            "approve_paid_spend_required": True,
            "plan_hash_required": True,
            "max_requests_required": True,
            "max_provider_requests_required": True,
            "pause_resume_supported": True,
            "spoiler_free_reports": True,
            "ordinary_gameplay_provider_access": False,
            "character_tts_model": character_model,
            "operator_tts_model": operator_model,
            "tts_request_interval_seconds": interval,
        }

    def _silent_test_fixture(self):
        fixture = self._store().public_adventure(SILENT_TEST_ADVENTURE_ID)
        if not isinstance(fixture, dict) or fixture.get("revision") != 1:
            return None
        registry = self._store()._read_registry()
        entry = registry.get("adventures", {}).get(SILENT_TEST_ADVENTURE_ID)
        revision_info = (
            entry.get("revisions", {}).get("1")
            if isinstance(entry, dict)
            else None
        )
        if (
            not isinstance(revision_info, dict)
            or revision_info.get("content_sha256")
            != prepared_fixture.FIXTURE_CONTENT_SHA256
        ):
            return None
        return fixture












    def set_silent_test_mode(self, body):
        with self._silent_test_lock:
            return self._set_silent_test_mode(body)

    def _set_silent_test_mode(self, body):
        if (
            not isinstance(body, dict)
            or type(body.get("enabled")) is not bool
            or type(body.get("expected_enabled")) is not bool
        ):
            raise MobileInterfaceError(
                "invalid_silent_test_setting",
                "Choose whether Silent Test Mode should be enabled.",
            )
        current = self.options.get("silent_test_mode") is True
        if current != body["expected_enabled"]:
            raise MobileInterfaceError(
                "stale_silent_test_setting",
                "Silent Test Mode changed in another open session.",
                status=409,
                next_action="Refresh the Control Room and review the current mode.",
            )
        if current == body["enabled"]:
            return {"status": "unchanged", "state": self.state()}
        if body["enabled"]:
            if self._silent_test_fixture() is None:
                raise MobileInterfaceError(
                    "silent_test_fixture_unavailable",
                    "The deterministic, non-spoiler test adventure is not imported and ready.",
                    status=409,
                    next_action="Import the deterministic test fixture before enabling Silent Test Mode.",
                )
            if callable(self._silent_test_delivery_active):
                try:
                    delivery_active = self._silent_test_delivery_active()
                except (OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "delivery_readiness_unknown",
                        "Pending telephone work could not be checked safely.",
                        status=503,
                        next_action="Keep Silent Test Mode off and retry after pending delivery diagnostics are available.",
                    ) from error
                if delivery_active:
                    raise MobileInterfaceError(
                        "delivery_in_progress",
                        "Silent Test Mode cannot start while telephone work is queued or processing.",
                        status=409,
                        next_action="Wait for telephone processing to finish, then enable Silent Test Mode.",
                    )
            active_state = self.engine.load_state()
            if (
                isinstance(active_state, dict)
                and active_state.get("game_mode") == "prepared"
                and active_state.get("terminal_outcome") not in {"success", "failure"}
            ):
                raise MobileInterfaceError(
                    "active_adventure_protected",
                    "Silent Test Mode cannot take over an active or paused adventure.",
                    status=409,
                    next_action="Keep the existing adventure unchanged and enable test mode only after it is complete or abandoned.",
                )
            attempts = (
                self.delivery_journal.all_attempts()
                if self.delivery_journal
                else []
            )
            pending_phone = [
                attempt
                for attempt in attempts
                if attempt.get("status") not in TERMINAL_STATES
                and (
                    attempt.get("destination") in {"physical_telephone", "linphone"}
                    or (
                        attempt.get("destination") == "home_assistant"
                        and attempt.get("silent_test") is not True
                    )
                )
            ]
            if pending_phone:
                raise MobileInterfaceError(
                    "delivery_in_progress",
                    "Silent Test Mode cannot start while another delivery is still active.",
                    status=409,
                    next_action="Wait for or safely cancel the current delivery before enabling Silent Test Mode.",
                )
        else:
            attempts = (
                self.delivery_journal.all_attempts()
                if self.delivery_journal
                else []
            )
            pending_test_attempts = [
                attempt
                for attempt in attempts
                if attempt.get("silent_test") is True
                and attempt.get("status") in {"visual_pending", "answer_claimed"}
            ]
            if any(
                attempt.get("status") == "answer_claimed"
                for attempt in pending_test_attempts
            ):
                raise MobileInterfaceError(
                    "silent_test_answer_in_progress",
                    "A test call is currently being accepted and cannot be cancelled safely.",
                    status=409,
                    next_action="Wait for the current answer operation to finish, then leave Silent Test Mode.",
                )
            for attempt in pending_test_attempts:
                try:
                    self.delivery_journal.cancel_visual_delivery(
                        attempt["job_id"], attempt["attempt_id"]
                    )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "silent_test_delivery_not_cancelled",
                        "A pending silent test delivery could not be safely cancelled.",
                        status=503,
                        next_action="Keep Silent Test Mode enabled and cancel the pending incoming call before leaving the mode.",
                    ) from error
        self.options["silent_test_mode"] = body["enabled"]
        return {"status": "updated", "state": self.state()}




    def _check_transport(self, state, allow_delivery_job_id=None):
        attempt = self._physical_attempt(state)
        if (
            attempt
            and attempt.get("destination") == "home_assistant"
            and attempt.get("status") in {"answered", "playback_started"}
        ):
            return
        if attempt and attempt.get("job_id") != allow_delivery_job_id:
            raise MobileInterfaceError(
                (
                    "physical_delivery_in_flight"
                    if attempt.get("destination", "physical_telephone")
                    == "physical_telephone"
                    else "delivery_in_flight"
                ),
                "A telephone or visual delivery is still in progress.",
                status=409,
                next_action=(
                    "Wait for the existing delivery to finish safely, then "
                    "refresh before submitting another gameplay action."
                ),
                details={
                    "delivery": self._safe_delivery(attempt),
                    "transport_status": attempt.get("status", "in progress"),
                },
            )

    def _require_state_version(self, state, value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
            raise MobileInterfaceError(
                "state_version_required",
                "Refresh the adventure before sending an action.",
                status=409,
                next_action="Refresh the player to obtain the current safe game state.",
            )
        if value != self._state_version(state):
            raise MobileInterfaceError(
                "stale_action",
                "The adventure changed before this action was submitted.",
                status=409,
                next_action="Refresh the player; the latest server state is preserved.",
            )

    def _action_audio_url(self, action, state, output_path):
        if self.options.get("silent_test_mode") is True:
            return None
        path = self._state_audio_path(state)
        if action in {"replay", "replay_hint", "recap"}:
            path = output_path if self.engine._validate_asterisk_wav(output_path) else path
        if not path:
            return None
        token = self._register_audio(os.fspath(path), state)
        return f"api/boomyers/audio/{token}" if token else None

    def act(self, body, *, allow_delivery_job_id=None):
        if not isinstance(body, dict):
            raise MobileInterfaceError(
                "invalid_request",
                "The gameplay action is malformed.",
                next_action="Refresh the player and select one action.",
            )
        action_id = body.get("action_id")
        if not isinstance(action_id, str) or not ACTION_ID_PATTERN.fullmatch(action_id):
            raise MobileInterfaceError(
                "invalid_action_id",
                "The gameplay action identity is invalid.",
                next_action="Refresh the player and retry the action once.",
            )
        action = body.get("action")
        if action not in {
            "start",
            "random",
            "answer",
            "hint",
            "replay",
            "replay_hint",
            "recap",
            "pause",
            "resume",
            "end",
        }:
            raise MobileInterfaceError(
                "unsupported_action",
                "That gameplay action is not available.",
                next_action="Choose a visible player control and try again.",
            )
        if self.options.get("silent_test_mode") is True:
            if action in {"start", "random"}:
                attempt = (
                    self.delivery_journal.get(allow_delivery_job_id)
                    if allow_delivery_job_id and self.delivery_journal
                    else None
                )
                if (
                    action != "start"
                    or not attempt
                    or attempt.get("status") != "answer_claimed"
                    or attempt.get("silent_test") is not True
                    or attempt.get("adventure_id") != SILENT_TEST_ADVENTURE_ID
                    or attempt.get("revision") != 1
                ):
                    raise MobileInterfaceError(
                        "silent_test_delivery_required",
                        "Silent Test Mode starts only through the verified incoming test call.",
                        status=409,
                        next_action="Use Deliver Non-Spoiler Test Call, then explicitly answer the themed screen.",
                    )
            else:
                current_state = self.engine.load_state()
                if (
                    not isinstance(current_state, dict)
                    or current_state.get("game_mode") != "prepared"
                    or current_state.get("prepared_adventure_id")
                    != SILENT_TEST_ADVENTURE_ID
                    or current_state.get("prepared_revision") != 1
                ):
                    raise MobileInterfaceError(
                        "silent_test_fixture_required",
                        "Silent Test Mode gameplay is restricted to the approved fixture revision.",
                        status=409,
                        next_action="No other adventure was changed. Leave Silent Test Mode before normal play.",
                    )
        output_path = os.path.join(self.engine.BASE_DIR, "mobile-delivery.wav")
        with self._lock:
            state = self.engine.load_state()
            was_committed = (
                False
                if action == "replay_hint"
                else self.engine._mobile_action_was_committed(state, action_id)
            )
            if was_committed == "pending":
                pending = state.get("pending_transition")
                action_code = (
                    pending.get("action_code")
                    if isinstance(pending, dict)
                    else None
                )
                if not isinstance(action_code, str):
                    raise MobileInterfaceError(
                        "pending_action_identity_missing",
                        "The pending local action could not be identified safely.",
                        status=503,
                        next_action="Preserve the current game and export a support report before retrying.",
                    )
                recovery = self.engine.handle_mobile_action(
                    action_code, action_id, output_wav=output_path
                )
                if not recovery.get("success"):
                    raise MobileInterfaceError(
                        "pending_action_recovery_failed",
                        "The local action is still recovering; no second action was applied.",
                        status=503,
                        next_action="Keep the adventure open, export the support report, and retry only after recovery is resolved.",
                    )
                return {
                    "status": "duplicate",
                    "message": "The original local action was recovered; no second action was applied.",
                    "state": self.state(),
                    "audio_url": None,
                }
            if was_committed:
                return {
                    "status": "duplicate",
                    "message": "This action was already processed; no second action was applied.",
                    "state": self.state(),
                    "audio_url": None,
                }
            self._require_state_version(state, body.get("state_version"))
            self._check_transport(state, allow_delivery_job_id)
            if action in {"start", "random"}:
                if isinstance(state, dict) and state.get(
                    "terminal_outcome"
                ) not in {"success", "failure"}:
                    raise MobileInterfaceError(
                        "active_adventure_conflict",
                        "Another adventure is active or paused.",
                        status=409,
                        next_action=(
                            "Resume the existing adventure, cancel this selection, "
                            "or deliberately end the existing adventure first."
                        ),
                        details={"state": self.state()},
                    )
                allow_replay = body.get("allow_replay", False)
                if type(allow_replay) is not bool:
                    raise MobileInterfaceError(
                        "invalid_replay_choice",
                        "The replay choice is invalid.",
                        next_action="Choose Play or confirm deliberate replay.",
                    )
                if action == "random":
                    theme_id = body.get("theme_id") or None
                    difficulty = body.get("difficulty")
                    if difficulty is not None and (
                        type(difficulty) is not int or not 1 <= difficulty <= 5
                    ):
                        raise MobileInterfaceError(
                            "invalid_difficulty",
                            "Choose an available difficulty from 1 to 5.",
                            next_action="Select a difficulty available in the library.",
                        )
                    selection = self.engine.select_prepared_adventure(
                        theme_id=theme_id,
                        difficulty=difficulty,
                        random_surprise=True,
                    )
                    if selection is None:
                        raise MobileInterfaceError(
                            "no_eligible_adventure",
                            "No eligible unplayed adventure matches those choices.",
                            status=409,
                            next_action="Choose another theme or difficulty, or import a ready adventure.",
                        )
                    adventure_id = selection["adventure_id"]
                else:
                    adventure_id = body.get("adventure_id")
                selected = self._store().public_adventure(adventure_id)
                if selected is None:
                    raise MobileInterfaceError(
                        "adventure_not_available",
                        "That adventure is not available for ordinary play.",
                        status=404,
                        next_action="Choose a ready adventure from the library.",
                    )
                if selected["played"] and not allow_replay:
                    raise MobileInterfaceError(
                        "replay_confirmation_required",
                        "This adventure has already been played.",
                        status=409,
                        next_action="Confirm Play Again to deliberately replay it.",
                    )
                succeeded = self.engine.start_prepared_adventure(
                    adventure_id,
                    output_wav=output_path,
                    allow_replay=allow_replay,
                    action_id=action_id,
                )
                if not succeeded:
                    raise MobileInterfaceError(
                        "adventure_start_failed",
                        "The adventure could not start from its pinned local recording.",
                        status=503,
                        next_action="Preserve the support report, repair the package recording, then retry.",
                    )
            else:
                if (
                    not isinstance(state, dict)
                    or state.get("game_mode") != "prepared"
                    or state.get("terminal_outcome") in {"success", "failure"}
                ):
                    raise MobileInterfaceError(
                        "no_active_adventure",
                        "There is no resumable prepared adventure.",
                        status=409,
                        next_action="Choose a ready adventure from the library.",
                    )
                if state.get("pending_transition"):
                    raise MobileInterfaceError(
                        "transaction_in_progress",
                        "A gameplay action is still being safely recovered.",
                        status=409,
                        next_action="Wait for recovery and refresh before sending another action.",
                    )
                active = state.get("active") is True
                if action == "answer":
                    answer = body.get("answer")
                    if not isinstance(answer, str) or not re.fullmatch(r"\d{4}", answer):
                        raise MobileInterfaceError(
                            "invalid_answer_format",
                            "Enter exactly four digits before submitting.",
                            next_action="Return to the keypad, keep any leading zeroes, and submit four digits.",
                        )
                    if answer in self.engine.RESERVED_CODES:
                        raise MobileInterfaceError(
                            "reserved_answer_code",
                            "That keypad sequence is reserved for a telephone control and cannot be submitted as a puzzle answer.",
                            next_action="Enter a different four-digit answer.",
                        )
                    if not active:
                        raise MobileInterfaceError(
                            "adventure_paused",
                            "The adventure is paused.",
                            status=409,
                            next_action="Resume the adventure before submitting an answer.",
                        )
                    code = answer
                else:
                    required_active = action in {
                        "hint",
                        "replay",
                        "replay_hint",
                        "recap",
                        "pause",
                    }
                    if required_active and not active:
                        raise MobileInterfaceError(
                            "adventure_paused",
                            "The adventure is paused.",
                            status=409,
                            next_action="Resume the adventure before using this control.",
                        )
                    if action == "replay_hint":
                        hint_number = body.get("hint_number")
                        if hint_number != "all" and (
                            type(hint_number) is not int or hint_number < 1
                        ):
                            raise MobileInterfaceError(
                                "invalid_hint_number",
                                "Choose a valid hint to replay.",
                                status=400,
                                next_action="Choose one of the unlocked hints.",
                            )
                        hints_used = self.engine.prepared_hints_used_on_stage(state)
                        if hints_used == 0 or (
                            hint_number != "all" and hint_number > hints_used
                        ):
                            raise MobileInterfaceError(
                                "hint_not_unlocked",
                                "That hint has not been unlocked on this stage.",
                                status=409,
                                next_action="Request the hint on the current stage before replaying it.",
                            )
                        try:
                            self.engine.replay_prepared_hints(
                                hint_number,
                                output_wav=output_path,
                                expected_case_id=state.get("case_id"),
                                expected_stage=state.get("current_stage"),
                                expected_hints_used=hints_used,
                            )
                        except prepared_adventures.PreparedAdventureError as error:
                            raise MobileInterfaceError(
                                error.code,
                                str(error),
                                status=(
                                    409
                                    if error.code
                                    in {"hint_not_unlocked", "stale_action", "no_active_adventure"}
                                    else 503
                                ),
                                next_action=error.next_action,
                            ) from error
                        code = None
                    else:
                        code = {
                            "hint": "0101",
                            "replay": "0202",
                            "recap": "0303",
                            "pause": "0404",
                            "resume": "0505",
                            "end": "9999",
                        }.get(action)
                    if action == "resume" and active:
                        return {
                            "status": "unchanged",
                            "message": "The adventure is already active.",
                            "state": self.state(),
                            "audio_url": None,
                        }
                    if action != "replay_hint" and code is None:
                        raise MobileInterfaceError(
                            "unsupported_action",
                            "That action is not available in the current state.",
                            next_action="Refresh the player and choose an enabled control.",
                        )
                    if action == "end" and type(state.get("active")) is not bool:
                        raise MobileInterfaceError(
                            "invalid_game_state",
                            "The adventure state could not be verified.",
                            status=409,
                            next_action="Preserve the state and export a support report.",
                        )
                if action != "replay_hint":
                    result = self.engine.handle_mobile_action(
                        code, action_id, output_wav=output_path
                    )
                    if not result["success"]:
                        raise MobileInterfaceError(
                            "local_gameplay_action_failed",
                            "The local gameplay action did not complete.",
                            status=503,
                            next_action=(
                                "The adventure state was preserved. Export the support "
                                "report and repair the named local recording before retrying."
                            ),
                        )
            updated_state = self.engine.load_state()
            safe_state = self.state()
            audio_url = self._action_audio_url(action, updated_state, output_path)
            return {
                "status": "completed",
                "duplicate": False,
                "state": safe_state,
                "audio_url": audio_url,
                "playback": (
                    "recording ready" if audio_url else "local recording unavailable"
                ),
                "message": self._action_message(action, updated_state),
            }

    @staticmethod
    def _action_message(action, state):
        if action == "answer":
            if state.get("terminal_outcome") == "success":
                return "The adventure is complete."
            if state.get("terminal_outcome") == "failure":
                return "The adventure has ended."
            transition = state.get("last_transition")
            if isinstance(transition, dict) and transition.get("action") == "correct_answer":
                return "Answer accepted. The next local transmission is ready."
            if isinstance(transition, dict) and transition.get("action") == "incorrect_answer":
                return f"That answer was not accepted. {state.get('lives_left')} lives remain."
        return {
            "start": "The local opening transmission is ready.",
            "random": "A ready unplayed adventure was selected locally.",
            "hint": "The next local hint transmission is ready.",
            "replay": "The current local recording is ready to replay.",
            "replay_hint": "The unlocked local hint recording is ready to replay.",
            "recap": "The current local recap is ready.",
            "pause": "The adventure is paused safely.",
            "resume": "The adventure has resumed.",
            "end": "The adventure was deliberately abandoned.",
        }.get(action, "The local action completed.")

    @staticmethod
    def _delivery_action_id(body):
        action_id = body.get("action_id")
        if not isinstance(action_id, str) or not ACTION_ID_PATTERN.fullmatch(
            action_id
        ):
            raise MobileInterfaceError(
                "invalid_action_id",
                "The delivery request identity is invalid.",
                next_action="Refresh the page and start one delivery attempt.",
            )
        return action_id

    def _selected_random_adventure(self, body):
        theme_id = body.get("theme_id") or None
        difficulty = body.get("difficulty")
        if difficulty is not None and (
            type(difficulty) is not int or not 1 <= difficulty <= 5
        ):
            raise MobileInterfaceError(
                "invalid_difficulty",
                "Choose an available difficulty from 1 to 5.",
                next_action="Select a difficulty available in the library.",
            )
        selection = self.engine.select_prepared_adventure(
            theme_id=theme_id,
            difficulty=difficulty,
            random_surprise=True,
        )
        if selection is None:
            raise MobileInterfaceError(
                "no_eligible_adventure",
                "No eligible unplayed adventure matches those choices.",
                status=409,
                next_action="Keep the selected criteria or choose another available theme or difficulty.",
            )
        return selection




    def reserve_visual_delivery(self, body):
        with self._silent_test_lock:
            return self._reserve_visual_delivery(body)

    def _reserve_visual_delivery(self, body):
        if not isinstance(body, dict) or not self.delivery_journal:
            raise MobileInterfaceError(
                "delivery_unavailable",
                "A safe delivery reservation is not available.",
                status=503,
                next_action="Keep the adventure unchanged and export a support report.",
            )
        action_id = self._delivery_action_id(body)
        action = body.get("action")
        if action not in {"start", "random", "resume"}:
            raise MobileInterfaceError(
                "unsupported_delivery_action",
                "Choose a prepared adventure or resume the paused adventure.",
            )
        silent_test = self.options.get("silent_test_mode") is True
        if silent_test and action == "random":
            raise MobileInterfaceError(
                "silent_test_fixture_required",
                "Silent Test Mode can use only the deterministic test adventure.",
                status=409,
                next_action="Choose the Control Room's test-delivery action.",
            )
        with self._lock:
            state = self.engine.load_state()
            self._require_state_version(state, body.get("state_version"))
            self._check_transport(state)
            adventure_id = None
            revision = None
            allow_replay = body.get("allow_replay", False)
            if type(allow_replay) is not bool:
                raise MobileInterfaceError(
                    "invalid_replay_choice",
                    "The replay choice is invalid.",
                )
            if action == "resume":
                if (
                    not isinstance(state, dict)
                    or state.get("game_mode") != "prepared"
                    or state.get("active") is not False
                    or state.get("terminal_outcome") in {"success", "failure"}
                    or state.get("pending_transition")
                ):
                    raise MobileInterfaceError(
                        "adventure_not_resumable",
                        "There is no safely paused prepared adventure to resume.",
                        status=409,
                        next_action="Refresh the current adventure; its saved state has not changed.",
                    )
                adventure_id = state.get("prepared_adventure_id")
                revision = state.get("prepared_revision")
                if silent_test and adventure_id != SILENT_TEST_ADVENTURE_ID:
                    raise MobileInterfaceError(
                        "silent_test_fixture_required",
                        "Silent Test Mode cannot resume a non-test adventure.",
                        status=409,
                        next_action="Keep the existing adventure unchanged and leave Silent Test Mode before resuming it.",
                    )
            else:
                if isinstance(state, dict) and state.get(
                    "terminal_outcome"
                ) not in {"success", "failure"}:
                    raise MobileInterfaceError(
                        "active_adventure_conflict",
                        "Another adventure is active or paused.",
                        status=409,
                        next_action="Resume or deliberately end the existing adventure first.",
                    )
                if action == "random":
                    selection = self._selected_random_adventure(body)
                    adventure_id = selection["adventure_id"]
                    revision = selection["revision"]
                    allow_replay = False
                else:
                    adventure_id = body.get("adventure_id")
                    if silent_test and adventure_id != SILENT_TEST_ADVENTURE_ID:
                        raise MobileInterfaceError(
                            "silent_test_fixture_required",
                            "Silent Test Mode can use only the deterministic test adventure.",
                            status=409,
                            next_action="Choose the Control Room's test-delivery action.",
                        )
                    adventure = self._store().public_adventure(adventure_id)
                    requested_revision = body.get("revision")
                    if (
                        adventure is None
                        or requested_revision is not None
                        and requested_revision != adventure["revision"]
                    ):
                        raise MobileInterfaceError(
                            "adventure_revision_changed",
                            "The selected prepared revision is no longer the current playable revision.",
                            status=409,
                            next_action="Return to the library and review the current adventure revision.",
                        )
                    if adventure["played"] and not allow_replay:
                        raise MobileInterfaceError(
                            "replay_confirmation_required",
                            "This adventure has already been played.",
                            status=409,
                            next_action="Confirm Play Again to deliberately replay it.",
                        )
                    revision = adventure["revision"]
            if not isinstance(adventure_id, str) or type(revision) is not int:
                raise MobileInterfaceError(
                    "adventure_not_available",
                    "The pinned prepared adventure could not be verified.",
                    status=409,
                    next_action="Return to the library and select a ready adventure.",
                )
            if any(
                attempt.get("request_id") == action_id
                for attempt in self.delivery_journal.all_attempts()
            ):
                existing = next(
                    attempt
                    for attempt in self.delivery_journal.all_attempts()
                    if attempt.get("request_id") == action_id
                )
                return {
                    "status": "duplicate",
                    "delivery": self._safe_delivery(existing),
                    "state": self.state(),
                }
            if action == "resume":
                latest = state.get("last_transition")
                transaction_id = (
                    latest.get("transition_id")
                    if isinstance(latest, dict)
                    else None
                )
                session_id = state.get("case_id")
            else:
                transaction_id = None
                session_id = None
            for _ in range(5):
                job_id = f"{secrets.randbelow(10**12):012d}"
                attempt_id = uuid.uuid4().hex
                try:
                    attempt, created = self.delivery_journal.reserve_visual_delivery(
                        job_id,
                        attempt_id,
                        request_id=action_id,
                        action=action,
                        adventure_id=adventure_id,
                        revision=revision,
                        gameplay_session_id=session_id,
                        transaction_id=transaction_id,
                        expected_state_version=body["state_version"],
                        allow_replay=allow_replay,
                        silent_test=silent_test,
                        expires_in=90,
                    )
                except (OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "delivery_reservation_failed",
                        "The incoming visual delivery could not be saved.",
                        status=503,
                        next_action="The adventure state is unchanged. Export a support report before retrying.",
                    ) from error
                if created:
                    return {
                        "status": "incoming",
                        "delivery": self._safe_delivery(attempt),
                        "state": self.state(),
                    }
            raise MobileInterfaceError(
                "delivery_id_collision",
                "A unique delivery identity could not be allocated.",
                status=503,
                next_action="No adventure was started. Refresh and retry once.",
            )

    def answer_visual_delivery(self, body):
        with self._silent_test_lock:
            return self._answer_visual_delivery(body)

    def _answer_visual_delivery(self, body):
        if not isinstance(body, dict) or not self.delivery_journal:
            raise MobileInterfaceError(
                "delivery_unavailable",
                "The pending visual delivery cannot be claimed.",
                status=503,
            )
        job_id = body.get("delivery_id")
        attempt_id = body.get("attempt_id")
        if (
            not isinstance(job_id, str)
            or not re.fullmatch(r"\d{12}", job_id)
            or not isinstance(attempt_id, str)
            or not ACTION_ID_PATTERN.fullmatch(attempt_id)
        ):
            raise MobileInterfaceError(
                "invalid_delivery_identity",
                "The incoming delivery identity is invalid.",
            )
        with self._lock:
            attempt = self.delivery_journal.get(job_id)
            if (
                not attempt
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("destination") != "home_assistant"
            ):
                raise MobileInterfaceError(
                    "stale_delivery",
                    "This incoming delivery is no longer current.",
                    status=409,
                    next_action="Return to the library and select the adventure again.",
                )
            if attempt.get("status") == "answered":
                state = self.engine.load_state()
                audio_url = self._action_audio_url(
                    "resume", state, os.path.join(self.engine.BASE_DIR, "mobile-delivery.wav")
                )
                return {
                    "status": "duplicate",
                    "message": "This incoming delivery was already answered.",
                    "delivery": self._safe_delivery(attempt),
                    "state": self.state(),
                    "audio_url": audio_url,
                }
            if attempt.get("status") not in {"visual_pending", "answer_claimed"}:
                raise MobileInterfaceError(
                    "delivery_not_claimable",
                    "This incoming delivery has expired or was cancelled.",
                    status=409,
                    next_action="Choose a destination again; the adventure was not started.",
                )
            state = self.engine.load_state()
            if attempt.get("status") == "visual_pending":
                self._require_state_version(
                    state, attempt.get("expected_state_version")
                )
                try:
                    self.delivery_journal.claim_visual_delivery(
                        job_id, attempt_id
                    )
                except DeliveryConflict as error:
                    raise MobileInterfaceError(
                        "delivery_not_claimable",
                        "This incoming delivery has expired or was cancelled.",
                        status=409,
                        next_action="Choose a destination again; the adventure was not started.",
                    ) from error
            action = attempt.get("source_action")
            if action == "resume":
                action_body = {
                    "action": "resume",
                    "action_id": attempt["request_id"],
                    "state_version": attempt["expected_state_version"],
                }
                engine_action = "resume"
            else:
                current = self._store().public_adventure(
                    attempt.get("adventure_id")
                )
                if current is None or current.get("revision") != attempt.get("revision"):
                    raise MobileInterfaceError(
                        "pinned_revision_unavailable",
                        "The reserved prepared revision changed before Answer.",
                        status=409,
                        next_action="Cancel this incoming call and ask the owner to check the pinned revision.",
                    )
                action_body = {
                    "action": "start",
                    "action_id": attempt["request_id"],
                    "state_version": attempt["expected_state_version"],
                    "adventure_id": attempt["adventure_id"],
                    "allow_replay": attempt.get("allow_replay", False),
                }
                engine_action = "start"
            try:
                result = self.act(action_body, allow_delivery_job_id=job_id)
            except prepared_adventures.PreparedAdventureError as error:
                self.delivery_journal.release_visual_delivery_claim(
                    job_id, attempt_id
                )
                raise MobileInterfaceError(
                    error.code,
                    str(error),
                    status=409 if error.code == "active_adventure_conflict" else 503,
                    next_action=error.next_action,
                ) from error
            except MobileInterfaceError:
                self.delivery_journal.release_visual_delivery_claim(
                    job_id, attempt_id
                )
                raise
            updated_state = self.engine.load_state()
            transition = updated_state.get("last_transition")
            if not isinstance(transition, dict):
                raise MobileInterfaceError(
                    "gameplay_transaction_missing",
                    "The adventure started without a verifiable gameplay transaction.",
                    status=503,
                    next_action="Preserve the current state and export a support report.",
                )
            transition_id = transition.get("transition_id")
            try:
                bound = self.delivery_journal.bind_gameplay(
                    job_id,
                    attempt_id,
                    transition_id=transition_id,
                    transaction_id=transition_id,
                    gameplay_session_id=updated_state["case_id"],
                    adventure_id=updated_state["prepared_adventure_id"],
                    revision=updated_state["prepared_revision"],
                    case_id=updated_state["case_id"],
                )
                claimed, _ = self.delivery_journal.complete_visual_delivery(
                    job_id, attempt_id
                )
                self.engine.register_gameplay_delivery_attempt(
                    job_id, transition_id
                )
            except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                raise MobileInterfaceError(
                    "visual_delivery_claim_failed",
                    "The visual delivery state could not be safely acknowledged.",
                    status=503,
                    next_action="The saved adventure remains recoverable. Export a support report before retrying.",
                ) from error
            current_state = self.engine.load_state()
            output_path = os.path.join(
                self.engine.BASE_DIR, "mobile-delivery.wav"
            )
            audio_url = self._action_audio_url(
                engine_action, current_state, output_path
            )
            state_response = self.state()
            if audio_url:
                state_response["current_audio_url"] = audio_url
                state_response["current_audio_status"] = "recording ready"
            return {
                "status": result.get("status", "completed"),
                "message": self._action_message(engine_action, current_state),
                "delivery": self._safe_delivery(claimed),
                "state": state_response,
                "audio_url": audio_url,
                "playback": (
                    "recording ready" if audio_url else "local recording unavailable"
                ),
            }

    def decline_visual_delivery(self, body):
        with self._silent_test_lock:
            return self._decline_visual_delivery(body)

    def _decline_visual_delivery(self, body):
        if not isinstance(body, dict) or not self.delivery_journal:
            raise MobileInterfaceError(
                "delivery_unavailable",
                "The incoming delivery could not be cancelled.",
                status=503,
            )
        job_id = body.get("delivery_id")
        attempt_id = body.get("attempt_id")
        if (
            not isinstance(job_id, str)
            or not re.fullmatch(r"\d{12}", job_id)
            or not isinstance(attempt_id, str)
            or not ACTION_ID_PATTERN.fullmatch(attempt_id)
        ):
            raise MobileInterfaceError(
                "invalid_delivery_identity",
                "The incoming delivery identity is invalid.",
            )
        try:
            attempt, changed = self.delivery_journal.cancel_visual_delivery(
                job_id, attempt_id
            )
        except DeliveryConflict as error:
            raise MobileInterfaceError(
                "delivery_cannot_be_cancelled",
                "This delivery has already been answered or is no longer current.",
                status=409,
                next_action="Refresh the page; any active adventure remains saved.",
            ) from error
        return {
            "status": attempt["status"],
            "changed": changed,
            "delivery": self._safe_delivery(attempt),
            "state": self.state(),
            "message": "The call was declined. No adventure was started.",
        }

    def _delivery_context(self, state):
        transition = state.get("pending_transition")
        if not isinstance(transition, dict):
            transition = state.get("last_transition")
        if not isinstance(transition, dict):
            raise MobileInterfaceError(
                "gameplay_transaction_missing",
                "The current gameplay transaction could not be verified.",
                status=409,
                next_action="Keep the adventure open and export a support report.",
            )
        transition_id = transition.get("transition_id")
        case_id = state.get("case_id")
        if (
            not isinstance(transition_id, str)
            or not ACTION_ID_PATTERN.fullmatch(transition_id)
            or not isinstance(case_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", case_id)
        ):
            raise MobileInterfaceError(
                "gameplay_transaction_invalid",
                "The current gameplay transaction is invalid.",
                status=409,
                next_action="Keep the adventure open and export a support report.",
            )
        return transition, {
            "transition_id": transition_id,
            "case_id": case_id,
            "source_stage": transition.get("source_stage", state.get("current_stage", 0)),
            "current_transition_id": transition_id,
            "current_stage": state.get("current_stage", 0),
            "action": transition.get("action", "resume"),
        }

    def _copy_delivery_audio(self, job_id, state):
        source = self._state_audio_path(state)
        if not source or not self.engine._validate_asterisk_wav(source):
            raise MobileInterfaceError(
                "prepared_audio_unavailable",
                "The pinned local recording is missing or invalid.",
                status=409,
                next_action="The adventure state was preserved. Repair the prepared recording before retrying.",
            )
        media_directory = Path(self.engine.MEDIA_DIR)
        media_directory.mkdir(parents=True, exist_ok=True)
        target = media_directory / f"{job_id}.wav"
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=media_directory,
                prefix=f".{job_id}-",
                suffix=".tmp",
                delete=False,
            ) as output:
                temporary = Path(output.name)
                with open(source, "rb") as input_file:
                    shutil.copyfileobj(input_file, output)
                output.flush()
                os.fsync(output.fileno())
            if not self.engine._validate_asterisk_wav(os.fspath(temporary)):
                raise OSError("The copied telephone recording failed WAV validation.")
            os.replace(temporary, target)
            temporary = None
            if not self.engine._validate_asterisk_wav(os.fspath(target)):
                raise OSError("The installed telephone recording failed WAV validation.")
            return target
        except OSError as error:
            raise MobileInterfaceError(
                "telephone_audio_copy_failed",
                "The local recording could not be safely prepared for Asterisk.",
                status=503,
                next_action="Keep the saved adventure unchanged and export a support report.",
            ) from error
        finally:
            if temporary and temporary.exists():
                temporary.unlink()

















    def initiate_telephone_delivery(self, body):
        with self._silent_test_lock:
            return self._initiate_telephone_delivery(body)

    def _initiate_telephone_delivery(self, body):
        if not isinstance(body, dict) or not self.delivery_journal:
            raise MobileInterfaceError(
                "delivery_unavailable",
                "Telephone delivery is not available.",
                status=503,
            )
        if self.options.get("silent_test_mode") is True:
            raise MobileInterfaceError(
                "silent_test_mode_active",
                "Telephone delivery is disabled while Silent Test Mode is active.",
                status=409,
                next_action="Use the local Home Assistant test delivery or explicitly leave Silent Test Mode first.",
            )
        destination = body.get("destination")
        if destination not in {"physical_telephone", "linphone"}:
            raise MobileInterfaceError(
                "invalid_destination",
                "Choose a configured telephone destination.",
                details={
                    "component": "dashboard delivery request",
                    "rejection_reason": "destination_not_allowlisted",
                    "allowed_destinations": [
                        "physical_telephone",
                        "linphone",
                    ],
                    "requested_value_redacted": True,
                },
            )
        settings = self._destination_settings()[destination]
        if not settings["enabled"]:
            raise MobileInterfaceError(
                "destination_not_configured",
                settings["reason"],
                status=409,
                next_action="Use the Home Assistant visual player or complete the owner preflight.",
                details={"destination": settings},
            )
        if self.delivery_dispatcher is None:
            raise MobileInterfaceError(
                "telephone_dispatch_unavailable",
                "The server-side Home Assistant delivery handoff is not configured.",
                status=503,
                next_action="Use Home Assistant visual playback; no call was attempted.",
            )
        action_id = self._delivery_action_id(body)
        with self._lock:
            for previous in self.delivery_journal.all_attempts():
                if previous.get("request_id") == action_id:
                    return {
                        "status": "duplicate",
                        "delivery": self._safe_delivery(previous),
                        "state": self.state(),
                    }
            action = body.get("action")
            action_body = {
                key: value
                for key, value in body.items()
                if key in {
                    "action", "action_id", "state_version", "adventure_id",
                    "allow_replay", "theme_id", "difficulty",
                }
            }
            before_state = self.engine.load_state()
            if (
                action == "resume"
                and isinstance(before_state, dict)
                and before_state.get("active") is False
            ):
                previous = self._physical_attempt(before_state)
                if (
                    previous
                    and previous.get("destination") == "home_assistant"
                    and previous.get("initiation_type") == "dashboard_originated"
                    and previous.get("status") in {"answered", "playback_started"}
                ):
                    try:
                        self.delivery_journal.cancel_dashboard(
                            previous["job_id"],
                            previous["attempt_id"],
                            previous.get("transition_id"),
                        )
                    except (DeliveryConflict, OSError, RuntimeError) as error:
                        raise MobileInterfaceError(
                            "transport_handover_failed",
                            "The Home Assistant transport could not be safely released.",
                            status=409,
                            next_action="The adventure remains paused and recoverable in the existing player.",
                        ) from error
            result = self.act(action_body)
            state = self.engine.load_state()
            if not isinstance(state, dict) or state.get("game_mode") != "prepared":
                raise MobileInterfaceError(
                    "gameplay_state_unavailable",
                    "The prepared adventure state could not be verified after selection.",
                    status=503,
                    next_action="Open the Home Assistant player and export a support report.",
                )
            _, context = self._delivery_context(state)
            for _ in range(5):
                job_id = f"{secrets.randbelow(10**12):012d}"
                attempt_id = uuid.uuid4().hex
                try:
                    attempt, created = self.delivery_journal.create(
                        job_id,
                        attempt_id,
                        initiation_type="dashboard_originated",
                        destination=destination,
                        destination_extension=(
                            self.options.get("physical_telephone_extension", "8000")
                            if destination == "physical_telephone"
                            else self.options.get("linphone_extension", "")
                        ),
                        request_id=action_id,
                        adventure_id=state.get("prepared_adventure_id"),
                        revision=state.get("prepared_revision"),
                        gameplay_session_id=state.get("case_id"),
                        transaction_id=context["transition_id"],
                    )
                    if not created:
                        return {
                            "status": "duplicate",
                            "delivery": self._safe_delivery(attempt),
                            "state": self.state(),
                        }
                    self._copy_delivery_audio(job_id, state)
                    prepared = self.delivery_journal.prepare_audio(
                        job_id,
                        attempt_id,
                        context,
                        "opening_scene" if action in {"start", "random"} else "current_stage_recovery_0505",
                        False,
                    )
                    if not self.engine.register_gameplay_delivery_attempt(
                        job_id, context["transition_id"]
                    ):
                        raise DeliveryConflict("Gameplay transaction changed before delivery.")
                    ready = self.delivery_journal.begin_webhook_dispatch(
                        job_id, attempt_id
                    )
                except MobileInterfaceError:
                    self.delivery_journal.fail_audio_preparation(job_id)
                    raise
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    self.delivery_journal.fail_audio_preparation(job_id)
                    raise MobileInterfaceError(
                        "telephone_delivery_prepare_failed",
                        "The adventure is saved, but its telephone delivery could not be prepared.",
                        status=503,
                        next_action="Continue in Home Assistant or export a support report; no automatic redial was attempted.",
                    ) from error
                try:
                    self.delivery_dispatcher(ready)
                except (OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "telephone_delivery_dispatch_failed",
                        "The delivery attempt is saved, but Home Assistant did not accept the call request.",
                        status=503,
                        next_action="Use Retry Call after reviewing the delivery status; the saved adventure was not advanced.",
                    ) from error
                return {
                    "status": "requested",
                    "message": (
                        "The selected telephone delivery was requested. "
                        "The endpoint may be unavailable; ringing is not confirmed."
                    ),
                    "delivery": self._safe_delivery(
                        self.delivery_journal.get(job_id) or prepared
                    ),
                    "state": self.state(),
                    "availability": settings["availability"],
                }
            raise MobileInterfaceError(
                "delivery_id_collision",
                "A unique telephone delivery identity could not be allocated.",
                status=503,
                next_action="The adventure remains saved; refresh before retrying.",
            )

    def cancel_telephone_delivery(self, body):
        if not isinstance(body, dict) or not self.delivery_journal:
            raise MobileInterfaceError(
                "delivery_unavailable",
                "Telephone delivery cancellation is unavailable.",
                status=503,
            )
        job_id = body.get("delivery_id")
        attempt_id = body.get("attempt_id")
        if (
            not isinstance(job_id, str)
            or not re.fullmatch(r"\d{12}", job_id)
            or not isinstance(attempt_id, str)
            or not ACTION_ID_PATTERN.fullmatch(attempt_id)
        ):
            raise MobileInterfaceError(
                "invalid_delivery_identity",
                "The delivery identity is invalid.",
            )
        attempt = self.delivery_journal.get(job_id)
        if not attempt or attempt.get("attempt_id") != attempt_id:
            raise MobileInterfaceError(
                "stale_delivery",
                "This telephone delivery is no longer current.",
                status=409,
            )
        try:
            updated, changed = self.delivery_journal.cancel_dashboard(
                job_id, attempt_id, attempt.get("transition_id")
            )
        except DeliveryConflict as error:
            raise MobileInterfaceError(
                "delivery_cannot_be_cancelled",
                "Playback has started or this delivery is no longer cancellable.",
                status=409,
                next_action="The saved adventure remains recoverable in the player.",
            ) from error
        if updated.get("transition_id"):
            self.engine.record_gameplay_delivery(
                job_id, updated["transition_id"], "cancelled"
            )
        return {
            "status": updated["status"],
            "changed": changed,
            "delivery": self._safe_delivery(updated),
            "state": self.state(),
            "message": (
                "The delivery claim was cancelled. An already-originated call "
                "may still ring, but it can no longer start playback."
                if updated.get("call_may_still_ring")
                else "The delivery was cancelled before origination."
            ),
        }

    def delivery_status(self, body):
        if not isinstance(body, dict) or not self.delivery_journal:
            raise MobileInterfaceError(
                "delivery_unavailable",
                "Delivery status is unavailable.",
                status=503,
            )
        job_id = body.get("delivery_id")
        attempt_id = body.get("attempt_id")
        if (
            not isinstance(job_id, str)
            or not re.fullmatch(r"\d{12}", job_id)
            or not isinstance(attempt_id, str)
            or not ACTION_ID_PATTERN.fullmatch(attempt_id)
        ):
            raise MobileInterfaceError(
                "invalid_delivery_identity",
                "The delivery identity is invalid.",
            )
        attempt = self.delivery_journal.get(job_id)
        if not attempt or attempt.get("attempt_id") != attempt_id:
            raise MobileInterfaceError(
                "stale_delivery",
                "This delivery is no longer available.",
                status=404,
            )
        attempt = self.delivery_journal.expire_visual_delivery(
            job_id, attempt_id
        ) or attempt
        safe = self._safe_delivery(attempt)
        safe["events"] = [
            {
                "event": event.get("event"),
                "at": event.get("at"),
            }
            for event in attempt.get("events", [])
            if isinstance(event, dict)
            and event.get("event") in SAFE_DELIVERY_EVENTS
            and isinstance(event.get("at"), (int, float))
        ]
        safe["failure_condition"] = (
            attempt.get("status")
            if attempt.get("status") in SAFE_DELIVERY_FAILURES
            else None
        )
        return {
            "delivery": safe,
            "availability": self._destination_settings().get(
                attempt.get("destination"), {}
            ).get("availability", "unknown"),
            "state": self.state(),
        }

    def direct_dial(self, body):
        if self.options.get("silent_test_mode") is True:
            raise MobileInterfaceError(
                "silent_test_dial_blocked",
                "Direct dial codes are disabled while Silent Test Mode is active.",
                status=409,
                next_action="Use only the non-spoiler visual fixture delivery.",
            )
        if not isinstance(body, dict):
            raise MobileInterfaceError("invalid_request", "Enter a supported test dial code.")
        code = body.get("code")
        if not isinstance(code, str) or not re.fullmatch(r"\d{4}", code):
            raise MobileInterfaceError(
                "invalid_dial_code",
                "Direct test dialling accepts exactly four digits.",
                next_action="Enter a four-digit theme and difficulty selection code.",
            )
        safe_codes = {"0001", "0202", "0303", "0404", "0505"}
        safe_theme_codes = {
            str(profile.get("dial_code")): theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if isinstance(profile, dict)
            and profile.get("selectable") is True
            and isinstance(profile.get("dial_code"), str)
        }
        match = re.fullmatch(r"(\d{2})0([1-5])", code)
        if code not in safe_codes and not (
            match and match.group(1) in safe_theme_codes
        ):
            raise MobileInterfaceError(
                "direct_code_not_allowed",
                "This code is not available in the non-destructive test keypad.",
                next_action="Use the adventure player for answers; destructive and administrative codes are not exposed here.",
            )
        action_id = body.get("action_id")
        if not isinstance(action_id, str) or not ACTION_ID_PATTERN.fullmatch(action_id):
            raise MobileInterfaceError(
                "invalid_action_id",
                "The test action identity is invalid.",
                next_action="Refresh the test screen before submitting one code.",
            )
        output_path = os.path.join(self.engine.BASE_DIR, "mobile-delivery.wav")
        with self._lock:
            state = self.engine.load_state()
            was_committed = self.engine._mobile_action_was_committed(
                state, action_id
            )
            if was_committed == "pending":
                pending = state.get("pending_transition")
                pending_code = (
                    pending.get("action_code")
                    if isinstance(pending, dict)
                    else None
                )
                if not isinstance(pending_code, str):
                    raise MobileInterfaceError(
                        "pending_action_identity_missing",
                        "The pending test action could not be identified safely.",
                        status=503,
                        next_action="Preserve the current game and export a support report before retrying.",
                    )
                recovery = self.engine.handle_mobile_action(
                    pending_code, action_id, output_wav=output_path
                )
                if not recovery.get("success"):
                    raise MobileInterfaceError(
                        "pending_action_recovery_failed",
                        "The local test action is still recovering; no second action was applied.",
                        status=503,
                        next_action="Export the support report and resolve recovery before retrying.",
                    )
                return {
                    "status": "duplicate",
                    "message": "The original test action was recovered.",
                    "state": self.state(),
                }
            if was_committed:
                return {
                    "status": "duplicate",
                    "message": "This test code was already processed.",
                    "state": self.state(),
                }
            self._require_state_version(state, body.get("state_version"))
            self._check_transport(state)
            result = self.engine.handle_mobile_action(
                code, action_id, output_wav=output_path
            )
            if not result["success"]:
                raise MobileInterfaceError(
                    "direct_dial_failed",
                    "The test dial code did not complete using local content.",
                    status=503,
                    next_action="Check the library or export a support report. No provider fallback was attempted.",
                )
            state = self.engine.load_state()
            return {
                "status": "completed",
                "message": "The prepared local test code completed.",
                "state": self.state(),
                "audio_url": self._action_audio_url("start", state, output_path),
            }

    def set_played_status(self, adventure_id, body):
        if (
            not isinstance(body, dict)
            or type(body.get("played")) is not bool
            or type(body.get("expected_played")) is not bool
        ):
            raise MobileInterfaceError(
                "invalid_played_status",
                "Choose Played or Unplayed.",
                next_action="Refresh the adventure and select one of the available played-status choices.",
            )
        state = self.engine.load_state()
        if (
            isinstance(state, dict)
            and state.get("prepared_adventure_id") == adventure_id
            and state.get("terminal_outcome") not in {"success", "failure"}
        ):
            raise MobileInterfaceError(
                "adventure_in_progress",
                "Played status cannot be changed while this adventure is active or paused.",
                status=409,
                next_action="Complete or deliberately end the adventure before changing its history.",
            )
        return self._store().set_played_status(
            adventure_id,
            body["played"],
            expected_played=body["expected_played"],
        )

    def import_packages(self, uploads):
        if not isinstance(uploads, list) or not 1 <= len(uploads) <= MAX_IMPORTED_PACKAGES:
            raise MobileInterfaceError(
                "invalid_package_count",
                f"Select from 1 to {MAX_IMPORTED_PACKAGES} prepared ZIP packages.",
                next_action="Choose one or more complete prepared adventure ZIP files.",
            )
        for name, content in uploads:
            if (
                not isinstance(name, str)
                or not name.lower().endswith(".zip")
                or not isinstance(content, bytes)
                or not content
            ):
                raise MobileInterfaceError(
                    "invalid_package_upload",
                    "One selected file is empty, oversized, or not a ZIP package.",
                    status=413,
                    next_action="Select a complete ZIP within the package size limit.",
                )
            if len(content) > prepared_adventures.MAX_ARCHIVE_BYTES:
                raise MobileInterfaceError(
                    "invalid_package_upload",
                    "A prepared package exceeds the 512 MiB package limit.",
                    status=413,
                    details={
                        "expected": (
                            f"at most {prepared_adventures.MAX_ARCHIVE_BYTES} bytes"
                        ),
                        "actual": prepared_adventures._format_package_size(
                            len(content)
                        ),
                    },
                    next_action="Select a complete ZIP within the package size limit.",
                )
        total_size = sum(len(content) for _, content in uploads)
        if total_size > prepared_adventures.MAX_ARCHIVE_BYTES:
            raise MobileInterfaceError(
                "upload_batch_too_large",
                "The combined upload exceeds the 512 MiB request limit.",
                status=413,
                details={
                    "expected": (
                        f"at most {prepared_adventures.MAX_ARCHIVE_BYTES} bytes total"
                    ),
                    "actual": prepared_adventures._format_package_size(total_size),
                },
                next_action="Import a smaller batch; each package will receive an independent result.",
            )
        with self._import_lock:
            store = self._store()
            incoming = store.root / ".incoming"
            incoming.mkdir(parents=True, exist_ok=True)
            paths = []
            results = []
            operation_id = uuid.uuid4().hex
            try:
                for index, (_, content) in enumerate(uploads, start=1):
                    with tempfile.NamedTemporaryFile(
                        mode="wb",
                        prefix=f"upload-{index}-",
                        suffix=".zip",
                        dir=incoming,
                        delete=False,
                    ) as package_file:
                        package_file.write(content)
                        package_file.flush()
                        os.fsync(package_file.fileno())
                        paths.append(Path(package_file.name))
                results = store.import_packages(paths)
                safe_results = [self._safe_result(item) for item in results]
                self._last_import = safe_results
                self._last_operation_id = operation_id
                self._write_import_report(safe_results, operation_id)
                return {
                    "operation_id": operation_id,
                    "results": safe_results,
                    "summary": {
                        "imported": sum(
                            item["import_operation_status"] in {
                                "imported", "already_available"
                            }
                            for item in safe_results
                        ),
                        "rejected": sum(
                            item["import_operation_status"] in {
                                "rejected", "failed", "conflict"
                            }
                            for item in safe_results
                        ),
                        "incomplete": sum(
                            item["import_operation_status"] == "incomplete"
                            for item in safe_results
                        ),
                    },
                }
            finally:
                cleanup_errors = []
                for path in paths:
                    try:
                        path.unlink()
                    except FileNotFoundError:
                        pass
                    except OSError as error:
                        cleanup_errors.append(type(error).__name__)
                try:
                    incoming.rmdir()
                except OSError:
                    pass
                if cleanup_errors:
                    raise MobileInterfaceError(
                        "temporary_upload_cleanup_failed",
                        "The import ran, but a temporary package could not be removed.",
                        status=500,
                        next_action="Do not repeat the import until its report is reviewed; accepted revisions remain preserved.",
                        details={
                            "cleanup_failures": len(cleanup_errors),
                            "operation_id": operation_id,
                        },
                    )

    def _write_import_report(self, results, operation_id):
        report_path = self.root / "prepared-adventure-support-report.txt"
        prepared_adventures.support_report(
            results, report_path, operation="prepared package import"
        )
        current = report_path.read_text(encoding="utf-8")
        header = (
            f"Application version: {APPLICATION_VERSION}\n"
            f"Operation identity: {operation_id}\n"
        )
        temporary = report_path.with_name(report_path.name + ".mobile.tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as report:
            report.write(header)
            report.write(current)
            report.flush()
            os.fsync(report.fileno())
        os.replace(temporary, report_path)

    def support_report(self):
        state = self.engine.load_state()
        state_info = self.state()
        operation_id = uuid.uuid4().hex
        adventure = state_info.get("active_adventure")
        lines = [
            "BooMyers Manor Mystery Phone Support Report",
            f"Application version: {APPLICATION_VERSION}",
            f"Operation identity: {operation_id}",
            f"Generated local: {datetime.now().astimezone().isoformat(timespec='seconds')}",
            f"Generated UTC (technical): {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
            f"Local gameplay: {state_info.get('system_status', 'unknown')}",
            f"Prepared adventures ready: {state_info['library']['ready']}",
            f"Prepared adventures unplayed: {state_info['library']['unplayed']}",
            f"Local playback readiness: {state_info.get('local_playback', 'unknown')}",
            f"Transport state: {state_info.get('transport', 'unknown')}",
        ]
        for destination_name, destination in state_info[
            "delivery_destinations"
        ].items():
            lines.extend([
                f"Destination {destination_name}:",
                f"  Configuration: {destination.get('configuration_state', 'unknown')}",
                f"  Initiation enabled: {destination.get('enabled') is True}",
                f"  Observed availability: {destination.get('availability', 'unknown')}",
            ])
        if self.delivery_journal:
            attempts = sorted(
                self.delivery_journal.all_attempts(),
                key=lambda item: item.get("updated_at", 0),
                reverse=True,
            )[:10]
            lines.append(f"Recent delivery attempts included: {len(attempts)}")
            for attempt in attempts:
                job_id = attempt.get("job_id")
                attempt_id = attempt.get("attempt_id")
                destination_name = attempt.get("destination")
                adventure_id = attempt.get("adventure_id")
                transaction_id = attempt.get("transaction_id")
                safe_job_id = (
                    job_id
                    if isinstance(job_id, str)
                    and re.fullmatch(r"\d{12}", job_id)
                    else "unknown"
                )
                safe_attempt_id = (
                    attempt_id
                    if isinstance(attempt_id, str)
                    and ACTION_ID_PATTERN.fullmatch(attempt_id)
                    else "unknown"
                )
                safe_destination = (
                    destination_name
                    if destination_name in {
                        "home_assistant",
                        "linphone",
                        "physical_telephone",
                    }
                    else "unknown"
                )
                safe_adventure_id = (
                    adventure_id
                    if isinstance(adventure_id, str)
                    and ADVENTURE_ID_PATTERN.fullmatch(adventure_id)
                    else "unknown"
                )
                safe_transaction_id = (
                    transaction_id
                    if isinstance(transaction_id, str)
                    and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", transaction_id)
                    else "unknown"
                )
                status = attempt.get("status")
                safe_status = (
                    status if status in SAFE_DELIVERY_EVENTS else "unknown"
                )
                source = attempt.get("initiation_type")
                safe_source = (
                    source
                    if source in {
                        "telephone_originated",
                        "linphone_originated",
                        "dashboard_originated",
                        "scheduled_authorized",
                    }
                    else "unknown"
                )
                revision = attempt.get("revision")
                safe_revision = (
                    str(revision)
                    if isinstance(revision, int) and not isinstance(revision, bool)
                    and revision > 0
                    else "unknown"
                )
                lines.extend([
                    f"Delivery {safe_job_id} attempt {safe_attempt_id}:",
                    f"  Initiation source: {safe_source}",
                    f"  Selected destination: {safe_destination}",
                    f"  Delivery outcome: {safe_status}",
                    f"  Acknowledgement: "
                    f"{attempt.get('acknowledgement_state') if attempt.get('acknowledgement_state') in SAFE_DELIVERY_EVENTS | {'awaiting_owner', 'not_started', 'handoff_accepted', 'handoff_failed', 'requested', 'answer_claimed'} else 'unknown'}",
                    f"  Recovery state: "
                    f"{attempt.get('recovery_state') if attempt.get('recovery_state') in {'recoverable', 'available', 'complete', 'not_started', 'unknown'} else 'unknown'}",
                    f"  Adventure and revision: "
                    f"{safe_adventure_id}@{safe_revision}",
                    f"  Gameplay transaction: {safe_transaction_id}",
                    f"  Endpoint availability: "
                    f"{state_info['delivery_destinations'].get(safe_destination, {}).get('availability', 'unknown')}",
                    f"  Call may still ring: {attempt.get('call_may_still_ring') is True}",
                ])
                for event in attempt.get("events", []):
                    if (
                        isinstance(event, dict)
                        and event.get("event") in SAFE_DELIVERY_EVENTS
                        and isinstance(event.get("at"), (int, float))
                    ):
                        try:
                            local_event_time = datetime.fromtimestamp(
                                event["at"]
                            ).astimezone().isoformat(timespec="seconds")
                        except (OverflowError, OSError, ValueError):
                            local_event_time = "unavailable (invalid timestamp)"
                        lines.append(
                            f"  Event: {event['event']} | local: "
                            f"{local_event_time} | epoch: {event['at']}"
                        )
                if safe_status in SAFE_DELIVERY_FAILURES:
                    lines.append(f"  Failed condition: {safe_status}")
                lines.append(
                    "  Gameplay preservation: the pinned adventure and transaction "
                    "remain in the shared local engine."
                )
                lines.append(
                    "  Recovery: choose the same or another destination explicitly; "
                    "no automatic call is started."
                )
                if safe_status == "ready_webhook_accepted":
                    lines.append(
                        "  Acknowledgement meaning: Home Assistant accepted the "
                        "handoff; endpoint ringing and playback remain unconfirmed."
                    )
        else:
            lines.append("Recent delivery attempts: delivery journal is not configured.")
        if self._last_delivery_failure:
            failure = self._last_delivery_failure
            lines.extend([
                "Most recent delivery operation failure:",
                f"  Component: {failure['component']}",
                f"  Stage: {failure['stage']}",
                f"  Condition: {failure['condition']}",
                f"  Rejection reason: {failure['rejection_reason']}",
                f"  Error type: {failure['error_type']}",
                f"  Next action: {failure['next_action']}",
            ])
        if isinstance(adventure, dict) and adventure.get("adventure_id"):
            lines.extend([
                f"Adventure identity: {adventure['adventure_id']}@{adventure.get('revision', 'unknown')}",
                f"Gameplay state: {adventure.get('status', 'unknown')}",
                f"Remaining lives: {adventure.get('lives_left', 'unknown')}",
                f"Playback state: {state_info.get('current_audio_status', 'unknown')}",
            ])
        else:
            lines.append("Gameplay state: no ordinary prepared adventure is active")
        if self._last_import:
            lines.append(f"Last import operation identity: {self._last_operation_id}")
            for result in self._last_import:
                lines.extend([
                    f"Import package: {result['package_id']}",
                    f"  Status: {result['import_operation_status']}",
                    f"  Validation: {result['validation_status']}",
                    f"  Publication: {result['publication_status']}",
                    f"  Playback readiness: {result['playback_readiness']}",
                ])
                failure = result.get("failed_condition")
                if failure:
                    lines.extend([
                        f"  Failed condition: {failure['code']}",
                        f"  Field/event: {failure['field']}",
                        f"  Expected: {failure['expected']}",
                        f"  Actual: {failure['actual']}",
                    ])
                lines.append(f"  Next action: {result['next_action']}")
        lines.append("")
        lines.append(
            "Playback events are transport acknowledgements, not proof of human listening."
        )
        lines.append(
            "Answers, future scenes, hidden story data, credentials, and private profile data are excluded."
        )
        lines.append("")
        return "\n".join(lines)

    def record_report(self, failure=None):
        if failure is not None:
            code = getattr(failure, "code", "local_processing_failure")
            details = getattr(failure, "details", None)
            details = details if isinstance(details, dict) else {}
            next_action = getattr(
                failure,
                "next_action",
                "Keep the saved adventure unchanged and export a support report.",
            )
            self._last_delivery_failure = {
                "stage": "dashboard_delivery",
                "condition": (
                    code
                    if isinstance(code, str)
                    and re.fullmatch(r"[a-z0-9_]{1,64}", code)
                    else "unknown_failure"
                ),
                "component": (
                    details["component"]
                    if details.get("component") == "dashboard delivery request"
                    else "dashboard delivery"
                ),
                "rejection_reason": (
                    details["rejection_reason"]
                    if details.get("rejection_reason")
                    == "destination_not_allowlisted"
                    else "not recorded"
                ),
                "error_type": type(failure).__name__,
                "next_action": (
                    next_action[:240]
                    if isinstance(next_action, str)
                    else "Export the support report and review the saved delivery state."
                ),
            }
        report = self.support_report()
        report_path = self.root / "boomyers-support-report.txt"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = report_path.with_name(report_path.name + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as output:
            output.write(report)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, report_path)
        return report_path, report

    def playback_events(self):
        with self._lock:
            return [
                {key: value for key, value in item.items() if key != "key"}
                for item in self._playback_events
            ]


__all__ = [
    "APPLICATION_VERSION",
    "BooMyersApplication",
    "MAX_IMPORTED_PACKAGES",
    "MobileInterfaceError",
]
