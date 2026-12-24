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
    from . import creative_resources, prepared_adventures, prepared_fixture, supervisor_notifications
    from .delivery import DeliveryConflict, TERMINAL_STATES
else:
    import creative_resources
    import prepared_adventures
    import prepared_fixture
    import supervisor_notifications
    from delivery import DeliveryConflict, TERMINAL_STATES


APPLICATION_VERSION = "0.1.55"
SILENT_TEST_ADVENTURE_ID = prepared_fixture.FIXTURE_ID
MOBILE_NOTIFICATION_REFERENCE_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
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


def _validated_mobile_notification_service(options, option_name):
    service = options.get(option_name, "")
    if not isinstance(service, str):
        return ""
    service = service.strip()
    return (
        service
        if re.fullmatch(r"notify\.mobile_app_[A-Za-z0-9_]{1,80}", service)
        else ""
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
    "mobile_notification_opened",
    "mobile_notification_request_accepted",
    "mobile_notification_request_failed",
    "mobile_notification_webhook_accepted",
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
    "ring_test_completed",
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
        mobile_notification_dispatcher=None,
        silent_test_lock=None,
        silent_test_delivery_active=None,
        shared_asset_resolver=None,
    ):
        self.engine = engine
        self.delivery_journal = delivery_journal
        self.options = options or {}
        self.delivery_dispatcher = delivery_dispatcher
        self.mobile_notification_dispatcher = mobile_notification_dispatcher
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
        self._guest_audio_tokens = {}
        self._playback_events = []
        self._notification_expiry_timers = {}
        self._special_ring_inflight = set()
        self._last_import = None
        self._last_operation_id = None
        self._last_delivery_failure = None

    def _store(self):
        return self.engine._prepared_store(
            shared_asset_resolver=self.shared_asset_resolver
        )

    def special_dispatch_adventures(self):
        try:
            return self._store().active_special_adventures()
        except (
            OSError,
            RuntimeError,
            ValueError,
            prepared_adventures.PreparedAdventureError,
        ) as error:
            raise MobileInterfaceError(
                "special_dispatch_catalogue_unavailable",
                "Active special-call choices could not be checked safely.",
                status=503,
                next_action="Keep special events inactive and check the local package report.",
            ) from error

    def special_events(self):
        try:
            return {
                "special_events": self._store().special_event_packages()
            }
        except (
            OSError,
            RuntimeError,
            ValueError,
            prepared_adventures.PreparedAdventureError,
        ) as error:
            raise MobileInterfaceError(
                "special_events_unavailable",
                "Validated non-Christmas special packages could not be checked safely.",
                status=503,
                next_action="Keep special events inactive and check the local package report.",
            ) from error

    @staticmethod
    def _special_event_identity(body):
        if (
            not isinstance(body, dict)
            or set(body) != {"adventure_id", "revision", "confirm"}
            or not isinstance(body.get("adventure_id"), str)
            or not ADVENTURE_ID_PATTERN.fullmatch(body["adventure_id"])
            or type(body.get("revision")) is not int
            or body["revision"] < 1
        ):
            raise MobileInterfaceError(
                "invalid_special_identity",
                "Select a valid prepared special revision.",
                next_action="Refresh the special-event list and select a validated revision.",
            )
        if body.get("confirm") is not True:
            raise MobileInterfaceError(
                "explicit_special_confirmation_required",
                "Changing a special event requires explicit owner confirmation.",
                status=409,
                next_action="Use the confirmation dialog in The Control Room.",
            )
        return body["adventure_id"], body["revision"]

    def activate_special_event(self, body):
        adventure_id, revision = self._special_event_identity(body)
        store = self._store()
        try:
            status = store.inspect_special_revision(adventure_id, revision)
            if status["is_christmas"]:
                raise MobileInterfaceError(
                    "christmas_control_room_required",
                    "Christmas specials cannot be activated from the non-Christmas special controls.",
                    status=409,
                    next_action="Use the Christmas Control Room after the spoiler-free soundcheck and its explicit readiness steps.",
                )
            store.publish_special(
                adventure_id, revision, confirm=True
            )
            store.activate_special(
                adventure_id, revision, confirm=True
            )
            return {
                "status": "active",
                "special": store.inspect_special_revision(
                    adventure_id, revision
                ),
                "state": self.state(),
            }
        except MobileInterfaceError:
            raise
        except prepared_adventures.PreparedAdventureError:
            raise
        except (OSError, RuntimeError, ValueError) as error:
            raise MobileInterfaceError(
                "special_activation_failed",
                "The validated special could not be activated safely.",
                status=503,
                next_action="Keep the special out of dispatch and check the local package report before retrying.",
            ) from error

    def deactivate_special_event(self, body):
        adventure_id, revision = self._special_event_identity(body)
        try:
            with self._lock:
                gameplay_state = self.engine.load_state()
                result = self._store().deactivate_special(
                    adventure_id,
                    revision,
                    confirm=True,
                    gameplay_state=gameplay_state,
                )
            return {
                "status": "inactive",
                "special": result,
                "state": self.state(),
            }
        except prepared_adventures.PreparedAdventureError:
            raise
        except (OSError, RuntimeError, ValueError) as error:
            raise MobileInterfaceError(
                "special_deactivation_failed",
                "The special could not be deactivated safely.",
                status=503,
                next_action="Preserve the current package and check the local report before retrying.",
            ) from error

    def _active_special_selection(self, adventure_id, revision=None):
        try:
            return self._store().active_special_selection(
                adventure_id, revision
            )
        except (
            OSError,
            RuntimeError,
            ValueError,
            prepared_adventures.PreparedAdventureError,
        ) as error:
            raise MobileInterfaceError(
                "special_revision_check_failed",
                "The local special revision could not be checked safely.",
                status=503,
                next_action="Keep special events inactive and ask the owner to check the package report.",
            ) from error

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
        except prepared_adventures.PreparedAdventureError as error:
            self._record_christmas_operation(error)
            raise
        except (OSError, RuntimeError, ValueError) as error:
            self._record_christmas_operation(error)
            raise MobileInterfaceError(
                "adventure_delete_failed",
                "The prepared adventure could not be deleted safely.",
                status=503,
                next_action="Preserve the library and export a support report before retrying.",
            ) from error
        self._record_christmas_operation()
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

    def _pending_special_call(self):
        if not self.delivery_journal:
            return None
        clock = getattr(self.delivery_journal, "clock", None)
        now = clock() if callable(clock) else time.time()
        pending = [
            attempt
            for attempt in self.delivery_journal.all_attempts()
            if attempt.get("purpose") == "special_ring_test"
            and attempt.get("status") == "visual_pending"
            and isinstance(attempt.get("expires_at"), (int, float))
            and not isinstance(attempt.get("expires_at"), bool)
            and math.isfinite(attempt["expires_at"])
            and attempt["expires_at"] > now
        ]
        return max(pending, key=lambda item: item.get("created_at", 0), default=None)

    def _current_delivery_attempt(self, state):
        pending_special = self._pending_special_call()
        if pending_special is not None:
            return pending_special
        attempt = self._physical_attempt(state)
        if (
            isinstance(attempt, dict)
            and attempt.get("purpose") == "special_ring_test"
            and attempt.get("status") == "visual_pending"
        ):
            return None
        return attempt

    @staticmethod
    def _terminal_special_session_predates_lock(state, lock_activated_at):
        if (
            not isinstance(state, dict)
            or state.get("special_event_session") is not True
            or state.get("terminal_outcome") not in {"success", "failure"}
            or lock_activated_at is None
        ):
            return False
        try:
            activated = datetime.fromisoformat(
                lock_activated_at.replace("Z", "+00:00")
            )
            if activated.tzinfo is None:
                return True
            completed_value = (
                state.get("terminal_completed_at")
                or state.get("special_session_started_at")
                or state.get("started_at")
            )
            completed = datetime.fromisoformat(
                completed_value.replace("Z", "+00:00")
            )
            if completed.tzinfo is None:
                return True
            return completed.astimezone(timezone.utc) <= activated.astimezone(
                timezone.utc
            )
        except (AttributeError, OverflowError, TypeError, ValueError):
            return True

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
        special_result = attempt.get("special_notification_result")
        special_wake = (
            special_result.get("wake_screen")
            if isinstance(special_result, dict)
            else None
        )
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
            "purpose": (
                attempt.get("purpose")
                if attempt.get("purpose") in {
                    "gameplay", "christmas_soundcheck", "special_ring_test"
                }
                else "unknown"
            ),
            "special_call_mode": (
                attempt.get("special_call_mode")
                if attempt.get("special_call_mode")
                in {"test_ring_only", "tutorial_only", "live_special"}
                else None
            ),
            "notification_target": (
                attempt.get("notification_target")
                if attempt.get("notification_target")
                in {"this_screen", "owner", "partner"}
                else None
            ),
            "screen_owner_id": (
                attempt.get("screen_owner_id")
                if isinstance(attempt.get("screen_owner_id"), str)
                and ACTION_ID_PATTERN.fullmatch(attempt["screen_owner_id"])
                else None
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
            "mobile_notification_request_status": (
                attempt.get("mobile_notification_request_status")
                if attempt.get("mobile_notification_request_status")
                in {
                    "dispatching",
                    "home_assistant_webhook_accepted",
                    "home_assistant_service_accepted",
                    "failed",
                    "uncertain",
                }
                else None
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
        special_call_mode = attempt.get("special_call_mode")
        if (
            attempt.get("purpose") == "special_ring_test"
            and special_call_mode in {None, "test_ring_only"}
        ):
            safe["special_wake_screen_status"] = (
                special_wake
                if special_wake in {"accepted", "rejected", "uncertain", "not_sent", "not_requested"}
                else None
            )
        return safe

    @staticmethod
    def _safe_christmas_readiness(readiness):
        if not isinstance(readiness, dict):
            readiness = {}
        checks = readiness.get("checks")
        safe_checks = {
            check_id: (
                checks.get(check_id) is True
                if isinstance(checks, dict)
                else False
            )
            for check_id in prepared_adventures.CHRISTMAS_CHECK_IDS
        }
        packages = []
        for item in readiness.get("packages", []):
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("adventure_id"), str)
                or not ADVENTURE_ID_PATTERN.fullmatch(item["adventure_id"])
                or type(item.get("revision")) is not int
                or item["revision"] < 1
            ):
                continue
            packages.append({
                "adventure_id": item["adventure_id"],
                "revision": item["revision"],
                "publication_status": (
                    item.get("publication_status")
                    if item.get("publication_status")
                    in {"published", "awaiting_explicit_publication"}
                    else "unknown"
                ),
                "enabled": item.get("enabled") is True,
                "armed": item.get("armed") is True,
            })
        return {
            "adventure_id": (
                readiness.get("adventure_id")
                if isinstance(readiness.get("adventure_id"), str)
                and ADVENTURE_ID_PATTERN.fullmatch(readiness["adventure_id"])
                else None
            ),
            "revision": (
                readiness.get("revision")
                if type(readiness.get("revision")) is int
                and readiness["revision"] > 0
                else None
            ),
            "checks": safe_checks,
            "ready": all(safe_checks.values()),
            "armed": readiness.get("armed") is True,
            "event_count": (
                readiness.get("event_count")
                if type(readiness.get("event_count")) is int
                and readiness["event_count"] >= 0
                else 0
            ),
            "needs_review_count": (
                readiness.get("needs_review_count")
                if type(readiness.get("needs_review_count")) is int
                and readiness["needs_review_count"] >= 0
                else 0
            ),
            "packages": packages,
        }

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
                    if (
                        item
                        and item.get("purpose") == "christmas_soundcheck"
                        and self.delivery_journal
                    ):
                        expired = self.delivery_journal.expire_soundcheck(
                            item.get("delivery_id"),
                            item.get("delivery_attempt_id"),
                        )
                        if expired and expired.get("status") == "expired":
                            self.record_christmas_soundcheck_delivery_outcome(
                                expired
                            )
                    return None
                path = item["path"]
                if item.get("purpose") == "christmas_soundcheck":
                    if not self.delivery_journal:
                        return None
                    attempt = self.delivery_journal.get(
                        item.get("delivery_id")
                    )
                    if (
                        not isinstance(attempt, dict)
                        or attempt.get("attempt_id")
                        != item.get("delivery_attempt_id")
                        or attempt.get("transition_id")
                        != item.get("delivery_transition_id")
                        or attempt.get("purpose") != "christmas_soundcheck"
                        or attempt.get("status")
                        not in {"answered", "playback_started"}
                    ):
                        return None
                    try:
                        identity = self.engine.christmas_soundcheck_identity(
                            item.get("adventure_id"), item.get("revision")
                        )
                    except prepared_adventures.PreparedAdventureError:
                        return None
                    if not secrets.compare_digest(
                        identity["content_sha256"],
                        item.get("content_sha256", ""),
                    ):
                        return None
                    if not self.engine._validate_asterisk_wav(path):
                        return None
                    return Path(path)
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

    def guest_audio_token_allowed(self, token, *, lock_activated_at=None):
        if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
            return False
        with self._lock:
            item = self._audio_tokens.get(token)
            state = self.engine.load_state()
            if (
                not isinstance(item, dict)
                or not isinstance(state, dict)
                or state.get("special_event_session") is not True
                or state.get("case_id") != item.get("case_id")
                or state.get("prepared_adventure_id") != item.get("adventure_id")
                or state.get("prepared_revision") != item.get("revision")
                or self._terminal_special_session_predates_lock(
                    state, lock_activated_at
                )
            ):
                return False
            return self._active_special_selection(
                item.get("adventure_id"), item.get("revision")
            ) is not None

    def guest_call_state(self, *, lock_activated_at=None):
        state = self.engine.load_state()
        attempt = self._current_delivery_attempt(state)
        if (
            attempt is None
            and not (
                isinstance(state, dict)
                and state.get("special_event_session") is True
            )
            and self.delivery_journal
            and isinstance(lock_activated_at, str)
        ):
            try:
                activation_time = datetime.fromisoformat(
                    lock_activated_at.replace("Z", "+00:00")
                ).timestamp()
            except (OSError, OverflowError, ValueError):
                activation_time = None
            if activation_time is not None:
                now = time.time()
                attempts = self.delivery_journal.all_attempts()
                completed_tests = []
                for item in attempts:
                    if (
                        item.get("purpose") != "special_ring_test"
                        or item.get("special_call_mode") != "test_ring_only"
                        or item.get("status") != "ring_test_completed"
                    ):
                        continue
                    completed_at = max(
                        (
                            event.get("at")
                            for event in item.get("events", [])
                            if isinstance(event, dict)
                            and event.get("event") == "ring_test_completed"
                            and isinstance(event.get("at"), (int, float))
                            and not isinstance(event.get("at"), bool)
                            and math.isfinite(event.get("at"))
                        ),
                        default=None,
                    )
                    if (
                        completed_at is None
                        or completed_at <= activation_time
                        or now - completed_at > 600
                        or completed_at > now
                    ):
                        continue
                    newer_special = any(
                        other.get("purpose") == "special_ring_test"
                        and other.get("special_call_mode")
                        in {"tutorial_only", "live_special"}
                        and isinstance(other.get("created_at"), (int, float))
                        and not isinstance(other.get("created_at"), bool)
                        and math.isfinite(other.get("created_at"))
                        and other["created_at"] > completed_at
                        for other in attempts
                    )
                    if not newer_special:
                        completed_tests.append((completed_at, item))
                attempt = max(completed_tests, key=lambda pair: pair[0], default=(0, None))[1]
        if (
            isinstance(attempt, dict)
            and attempt.get("purpose") == "special_ring_test"
            and attempt.get("special_call_mode")
            in {"test_ring_only", "tutorial_only", "live_special"}
        ):
            if attempt.get("status") == "visual_pending":
                return {
                    "status": "incoming",
                    "delivery_id": attempt.get("job_id"),
                    "attempt_id": attempt.get("attempt_id"),
                    "special_call_mode": attempt.get("special_call_mode"),
                    "state_version": self._state_version(state),
                    "next_action": "Answer the call or keep waiting.",
                }
            if (
                attempt.get("special_call_mode") == "test_ring_only"
                and attempt.get("status") == "ring_test_completed"
            ):
                return {
                    "status": "test_completed",
                    "special_call_mode": "test_ring_only",
                    "next_action": "The screen test finished without story audio.",
                }
        if self._terminal_special_session_predates_lock(
            state, lock_activated_at
        ):
            return {
                "status": "waiting",
                "next_action": "Keep this screen open while you wait for the call.",
            }
        if (
            not isinstance(state, dict)
            or state.get("special_event_session") is not True
            or self._active_special_selection(
                state.get("prepared_adventure_id"),
                state.get("prepared_revision"),
            ) is None
        ):
            return {
                "status": "waiting",
                "next_action": "Keep this screen open while you wait for the call.",
            }
        status = (
            "completion"
            if state.get("terminal_outcome") in {"success", "failure"}
            else "active" if state.get("active") is True
            else "paused"
        )
        audio_url = self._guest_audio_url(state)
        return {
            "status": status,
            "active": state.get("active") is True,
            "stage_number": (
                state.get("current_stage", 0) + 1
                if type(state.get("current_stage")) is int
                and state.get("terminal_outcome") not in {"success", "failure"}
                else None
            ),
            "stage_count": (
                state.get("stage_count")
                if type(state.get("stage_count")) is int
                else None
            ),
            "lives_left": (
                state.get("lives_left")
                if type(state.get("lives_left")) is int
                else None
            ),
            "maximum_lives": (
                state.get("max_lives")
                if type(state.get("max_lives")) is int
                else None
            ),
            "state_version": self._state_version(state),
            "audio_url": audio_url,
            "next_action": (
                "Use the call controls on this screen."
                if status in {"active", "paused"}
                else "Wait for the final recording to finish."
            ),
        }

    def _guest_audio_url(self, state):
        transition = state.get("last_transition")
        transition_id = (
            transition.get("transition_id")
            if isinstance(transition, dict)
            else None
        )
        case_id = state.get("case_id")
        if not isinstance(transition_id, str) or not isinstance(case_id, str):
            return None
        cache_key = (case_id, transition_id)
        token = self._guest_audio_tokens.get(cache_key)
        token_info = self._audio_tokens.get(token) if token else None
        if token_info and token_info.get("expires_at", 0) > time.time():
            return f"api/boomyers/audio/{token}"
        result = self._action_audio_url(
            "resume",
            state,
            os.path.join(self.engine.BASE_DIR, "mobile-delivery.wav"),
        )
        if not result:
            return None
        token = result.rsplit("/", 1)[-1]
        self._guest_audio_tokens[cache_key] = token
        return result

    def _remember_guest_audio(self, state, audio_url):
        match = (
            re.fullmatch(r"api/boomyers/audio/([0-9a-f]{32})", audio_url)
            if isinstance(audio_url, str)
            else None
        )
        transition = state.get("last_transition") if isinstance(state, dict) else None
        case_id = state.get("case_id") if isinstance(state, dict) else None
        if not match or not isinstance(transition, dict) or not isinstance(case_id, str):
            return audio_url
        token = match.group(1)
        item = self._audio_tokens.get(token)
        if (
            isinstance(item, dict)
            and item.get("case_id") == case_id
            and item.get("adventure_id") == state.get("prepared_adventure_id")
            and item.get("revision") == state.get("prepared_revision")
        ):
            self._guest_audio_tokens[
                (case_id, transition.get("transition_id"))
            ] = token
        return audio_url

    def guest_call_action(self, body):
        if not isinstance(body, dict) or body.get("action") not in {
            "answer", "hint", "replay", "recap", "pause", "resume"
        }:
            raise MobileInterfaceError(
                "guest_call_action_invalid",
                "That call control is not available.",
                status=400,
                next_action="Choose a visible call control and try again.",
            )
        required_fields = {"action", "action_id", "state_version"}
        expected_fields = (
            required_fields | {"answer"}
            if body["action"] == "answer"
            else required_fields
        )
        if set(body) != expected_fields:
            raise MobileInterfaceError(
                "guest_call_action_invalid",
                "The call control request is malformed.",
                status=400,
                next_action="Refresh the private call screen and try again.",
            )
        before = self.engine.load_state()
        if (
            not isinstance(before, dict)
            or before.get("special_event_session") is not True
            or self._active_special_selection(
                before.get("prepared_adventure_id"),
                before.get("prepared_revision"),
            ) is None
        ):
            raise MobileInterfaceError(
                "guest_call_unavailable",
                "There is no active private call.",
                status=409,
                next_action="Keep the private screen open and ask the owner for help.",
            )
        result = self.act(body)
        after = self.engine.load_state()
        audio_url = result.get("audio_url") or self._guest_audio_url(after)
        audio_url = self._remember_guest_audio(after, audio_url)
        return {
            "status": result.get("status"),
            "audio_url": audio_url,
            "state_version": self._state_version(after),
            "call_status": (
                "completion"
                if after.get("terminal_outcome") in {"success", "failure"}
                else "active" if after.get("active") is True
                else "paused"
            ),
        }

    def guest_answer_call(self, body):
        state = self.guest_call_state()
        if (
            not isinstance(body, dict)
            or set(body) != {"delivery_id", "attempt_id"}
            or state.get("status") != "incoming"
            or body.get("delivery_id") != state.get("delivery_id")
            or body.get("attempt_id") != state.get("attempt_id")
        ):
            raise MobileInterfaceError(
                "guest_call_not_pending",
                "This private call is no longer waiting.",
                status=409,
                next_action="Refresh the call screen and wait for the owner to send another call.",
            )
        result = self.answer_visual_delivery(body)
        if result.get("delivery", {}).get("special_call_mode") == "test_ring_only":
            return {
                "status": "test_completed",
                "message": "Ring and call screen test succeeded. No story audio was played.",
                "audio_url": None,
                "next_action": "The screen test finished without story audio.",
            }
        call = self.guest_call_state()
        return {
            "status": "answered",
            "audio_url": call.get("audio_url"),
            "next_action": "The private call is ready on this screen.",
        }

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
        if item.get("purpose") == "christmas_soundcheck":
            if not self.delivery_journal:
                raise MobileInterfaceError(
                    "soundcheck_journal_unavailable",
                    "Soundcheck playback status could not be recorded.",
                    status=503,
                    next_action="Keep the special disarmed and export a support report.",
                )
            delivery_event = {
                "started": "playback_started",
                "completed": "playback_completed",
                "interrupted": "playback_interrupted",
                "failed": "playback_failed",
            }[event]
            try:
                updated, applied = self.delivery_journal.record_event(
                    item["delivery_id"],
                    item["delivery_attempt_id"],
                    item["delivery_transition_id"],
                    delivery_event,
                )
            except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                raise MobileInterfaceError(
                    "soundcheck_playback_status_not_saved",
                    "The soundcheck playback occurred, but its status could not be saved.",
                    status=503,
                    next_action="Readiness remains unchanged. Export a support report before another attempt.",
                ) from error
            if applied and event == "completed":
                self.complete_christmas_soundcheck_delivery(updated)
            elif applied and event in {"interrupted", "failed"}:
                self._record_christmas_soundcheck_report(
                    "incomplete",
                    adventure_id=item.get("adventure_id"),
                    revision=item.get("revision"),
                    transport="home_assistant",
                    attempt=updated,
                    failure=MobileInterfaceError(
                        "soundcheck_playback_incomplete",
                        "The generic operator soundcheck did not complete.",
                        status=409,
                        next_action="Refresh readiness and explicitly start one new soundcheck.",
                    ),
                )
            return {
                "status": "recorded",
                "soundcheck": True,
                "acknowledges_human_listening": False,
            }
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
        terminal_state = self.engine.load_state()
        transition = (
            terminal_state.get("last_transition")
            if isinstance(terminal_state, dict)
            else None
        )
        event_id = transition.get("event_id") if isinstance(transition, dict) else None
        terminal_outcome = (
            terminal_state.get("terminal_outcome")
            if isinstance(terminal_state, dict)
            else None
        )
        terminal_ending_completed = (
            isinstance(terminal_state, dict)
            and item.get("case_id") == terminal_state.get("case_id")
            and item.get("event_id") == event_id
            and event == "completed"
            and (
                terminal_outcome == "success"
                and event_id == "ending:success"
                or terminal_outcome == "failure"
                and isinstance(event_id, str)
                and event_id.startswith("ending:failure")
            )
        )
        if terminal_ending_completed:
            output_path = os.path.join(
                self.engine.BASE_DIR, "mobile-delivery.wav"
            )
            try:
                handed_off = self.engine.handoff_chained_special_adventure(
                    output_wav=output_path
                )
            except prepared_adventures.PreparedAdventureError as error:
                raise MobileInterfaceError(
                    "special_handoff_failed",
                    "The tutorial finished, but the next special call could not start.",
                    status=503,
                    next_action=error.next_action,
                ) from error
            except (OSError, RuntimeError, ValueError) as error:
                raise MobileInterfaceError(
                    "special_handoff_failed",
                    "The tutorial finished, but the next special call could not start.",
                    status=503,
                    next_action="Keep the saved game unchanged and ask the owner to check the local call report.",
                ) from error
            if handed_off:
                state = self.engine.load_state()
                return {
                    "status": "recorded",
                    "acknowledges_human_listening": False,
                    "chained_handoff": True,
                    "audio_url": self._guest_audio_url(state),
                }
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
        christmas_readiness = self._safe_christmas_readiness(
            self._store().inspect_christmas_readiness(
                options=self.options,
                gameplay_state=state,
                transport="home_assistant",
                mobile_transport_ready=(
                    self._home_assistant_christmas_transport_ready(
                        gameplay_state=state
                    )
                ),
            )
        )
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
            "christmas_readiness": christmas_readiness,
            "silent_test_mode": self.options.get("silent_test_mode") is True,
            "silent_test_fixture_available": fixture is not None,
            "mobile_incoming_notifications_enabled": (
                self.options.get("owner_mobile_incoming_calls_enabled") is True
                and any(
                    self._mobile_notification_available(target)
                    for target in ("owner", "partner")
                )
            ),
            "mobile_notification_targets": {
                target: self._mobile_notification_available(target)
                for target in ("owner", "partner")
            },
            "owner_mobile_notification_service": (
                _validated_mobile_notification_service(
                    self.options, "owner_mobile_notification_service"
                )
            ),
            "partner_mobile_notification_service": (
                _validated_mobile_notification_service(
                    self.options, "partner_mobile_notification_service"
                )
            ),
            "owner_mobile_notification_image_url": (
                self.options.get("owner_mobile_notification_image_url", "")
                if isinstance(
                    self.options.get("owner_mobile_notification_image_url", ""), str
                )
                else ""
            ),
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
            "private_rehearsal": state.get("private_rehearsal") is True,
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
            "special_events_automatically_activated": False,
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

    def _dispatch_mobile_notification(self, attempt, reference):
        accepted = False
        try:
            current = self.delivery_journal.get(attempt["job_id"])
            if (
                not current
                or current.get("attempt_id") != attempt["attempt_id"]
                or current.get("status") != "visual_pending"
            ):
                return
            accepted = bool(
                self.mobile_notification_dispatcher(
                    current,
                    reference,
                )
            )
        except (OSError, RuntimeError, ValueError, TimeoutError) as error:
            LOGGER.error(
                "Incoming mobile notification request failed job_id=%s "
                "stage=home_assistant_handoff category=%s.",
                attempt["job_id"],
                type(error).__name__,
            )
        try:
            self.delivery_journal.record_mobile_notification_request(
                attempt["job_id"],
                attempt["attempt_id"],
                accepted,
            )
        except (OSError, RuntimeError, ValueError) as error:
            LOGGER.error(
                "Incoming mobile notification outcome could not be saved "
                "job_id=%s category=%s.",
                attempt["job_id"],
                type(error).__name__,
            )

    def _record_christmas_soundcheck_report(
        self,
        status,
        *,
        adventure_id=None,
        revision=None,
        transport=None,
        attempt=None,
        failure=None,
    ):
        safe_status = (
            status if isinstance(status, str) and re.fullmatch(r"[a-z_]{1,32}", status)
            else "unknown"
        )
        safe_adventure_id = (
            adventure_id
            if isinstance(adventure_id, str)
            and ADVENTURE_ID_PATTERN.fullmatch(adventure_id)
            else "unknown"
        )
        safe_revision = (
            revision
            if type(revision) is int and revision > 0
            else "unknown"
        )
        safe_transport = (
            transport
            if transport in {
                "home_assistant",
                "linphone",
                "physical_telephone",
            }
            else "unknown"
        )
        lines = [
            "BooMyers Spoiler-Free Christmas Soundcheck Report",
            f"Application version: {APPLICATION_VERSION}",
            f"Status: {safe_status}",
            f"Adventure identity: {safe_adventure_id}",
            f"Revision: {safe_revision}",
            f"Transport: {safe_transport}",
            "Audio source: generic offline operator soundcheck fixture",
            "Christmas package story text/audio accessed by this operation: no",
        ]
        if isinstance(attempt, dict):
            job_id = attempt.get("job_id")
            safe_job_id = (
                job_id
                if isinstance(job_id, str) and re.fullmatch(r"\d{12}", job_id)
                else "unknown"
            )
            delivery_status = attempt.get("status")
            safe_delivery_status = (
                delivery_status
                if isinstance(delivery_status, str)
                and re.fullmatch(r"[a-z_]{1,40}", delivery_status)
                else "unknown"
            )
            lines.append(
                f"Delivery identity: {safe_job_id}"
            )
            lines.append(f"Delivery status: {safe_delivery_status}")
            content_hash = attempt.get("soundcheck_content_sha256")
            lines.append(
                "Selected revision hash: "
                + (
                    content_hash
                    if isinstance(content_hash, str)
                    and re.fullmatch(r"[0-9a-f]{64}", content_hash)
                    else "unknown"
                )
            )
        if failure is not None:
            code = getattr(failure, "code", "local_processing_failure")
            next_action = getattr(
                failure,
                "next_action",
                "Preserve the special and review the local delivery status.",
            )
            stage = prepared_adventures._report_field(
                getattr(failure, "stage", None)
            )
            expected = prepared_adventures._report_value(
                getattr(failure, "expected", None)
            )
            actual = prepared_adventures._report_value(
                getattr(failure, "actual", None)
            )
            lines.extend([
                f"Failure category: {code if isinstance(code, str) and re.fullmatch(r'[a-z0-9_]{1,64}', code) else 'unknown'}",
                f"Failure type: {type(failure).__name__}",
                f"Processing stage: {stage}",
                f"Expected: {expected}",
                f"Actual: {actual}",
                f"Next action: {next_action[:240] if isinstance(next_action, str) else 'Export a support report.'}",
            ])
        report_path = self.root / "christmas-soundcheck-report.txt"
        try:
            prepared_adventures._write_atomic(
                report_path,
                ("\n".join(lines) + "\n").encode("utf-8"),
            )
        except OSError as error:
            LOGGER.error(
                "Spoiler-free soundcheck report could not be saved "
                "stage=diagnostics error_type=%s.",
                type(error).__name__,
            )
            return False
        return True

    def _schedule_mobile_notification(self, attempt):
        target = attempt.get("notification_target", "owner")
        if (
            target not in {"owner", "partner"}
            or not self._mobile_notification_available(target)
            or self.options.get("owner_mobile_incoming_calls_enabled") is not True
            or not callable(self.mobile_notification_dispatcher)
        ):
            return
        reference = secrets.token_urlsafe(32)
        reference_hash = hashlib.sha256(reference.encode("ascii")).hexdigest()
        try:
            self.delivery_journal.set_notification_reference(
                attempt["job_id"],
                attempt["attempt_id"],
                reference_hash,
            )
        except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
            LOGGER.error(
                "Incoming mobile notification reference could not be saved "
                "job_id=%s category=%s.",
                attempt["job_id"],
                type(error).__name__,
            )
            return
        if not self._schedule_notification_expiry(attempt):
            try:
                self.delivery_journal.record_mobile_notification_request(
                    attempt["job_id"],
                    attempt["attempt_id"],
                    False,
                )
            except (OSError, RuntimeError, ValueError):
                LOGGER.error(
                    "Incoming mobile notification failure outcome could not be "
                    "saved job_id=%s.",
                    attempt["job_id"],
                )
            return
        worker = threading.Thread(
            target=self._dispatch_mobile_notification,
            args=(attempt, reference),
            name="boomyers-mobile-notification",
            daemon=True,
        )
        try:
            worker.start()
        except RuntimeError as error:
            LOGGER.error(
                "Incoming mobile notification worker could not start "
                "job_id=%s category=%s.",
                attempt["job_id"],
                type(error).__name__,
            )
            try:
                self.delivery_journal.record_mobile_notification_request(
                    attempt["job_id"],
                    attempt["attempt_id"],
                    False,
                )
            except (OSError, RuntimeError, ValueError):
                LOGGER.error(
                    "Incoming mobile notification failure outcome could not be "
                    "saved job_id=%s.",
                    attempt["job_id"],
                )

    def _mobile_notification_available(self, target):
        option_name = (
            "owner_mobile_notification_service"
            if target == "owner"
            else "partner_mobile_notification_service"
            if target == "partner"
            else None
        )
        if option_name is None:
            return False
        return (
            self.options.get("owner_mobile_incoming_calls_enabled") is True
            and bool(
                _validated_mobile_notification_service(self.options, option_name)
            )
        )

    def _schedule_notification_expiry(self, attempt):
        delay = max(
            0,
            attempt.get("expires_at", 0) - self.delivery_journal.clock(),
        )
        timer = threading.Timer(
            delay,
            self._expire_mobile_notification,
            args=(attempt["job_id"], attempt["attempt_id"]),
        )
        timer.daemon = True
        key = (attempt["job_id"], attempt["attempt_id"])
        with self._lock:
            previous = self._notification_expiry_timers.pop(key, None)
            if previous:
                previous.cancel()
            self._notification_expiry_timers[key] = timer
        try:
            timer.start()
        except RuntimeError as error:
            with self._lock:
                self._notification_expiry_timers.pop(key, None)
            LOGGER.error(
                "Incoming mobile notification expiry could not be scheduled "
                "job_id=%s category=%s.",
                attempt["job_id"],
                type(error).__name__,
            )
            return False
        return True

    def _cancel_notification_expiry(self, job_id, attempt_id):
        with self._lock:
            timer = self._notification_expiry_timers.pop(
                (job_id, attempt_id), None
            )
        if timer:
            timer.cancel()

    def _expire_mobile_notification(self, job_id, attempt_id):
        with self._silent_test_lock:
            return self._expire_mobile_notification_locked(job_id, attempt_id)

    def _expire_mobile_notification_locked(self, job_id, attempt_id):
        try:
            attempt = self.delivery_journal.expire_visual_delivery(
                job_id, attempt_id
            )
        except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
            LOGGER.error(
                "Incoming mobile notification expiry failed job_id=%s "
                "category=%s.",
                job_id,
                type(error).__name__,
            )
            return
        finally:
            self._cancel_notification_expiry(job_id, attempt_id)
        if attempt and attempt.get("status") == "expired":
            self._clear_mobile_notification(attempt)

    def open_incoming_notification(self, body):
        with self._silent_test_lock:
            return self._open_incoming_notification(body)

    def guest_decline_call(self, body):
        with self._silent_test_lock:
            if (
                not isinstance(body, dict)
                or set(body) != {"reference"}
                or not isinstance(body["reference"], str)
                or not MOBILE_NOTIFICATION_REFERENCE_PATTERN.fullmatch(
                    body["reference"]
                )
                or not self.delivery_journal
            ):
                raise MobileInterfaceError(
                    "invalid_guest_decline",
                    "This incoming call is no longer available.",
                    status=400,
                    next_action="Keep this screen open and wait for the next call.",
                )

            reference_hash = hashlib.sha256(
                body["reference"].encode("ascii")
            ).hexdigest()
            matches = [
                attempt
                for attempt in self.delivery_journal.all_attempts()
                if isinstance(
                    attempt.get("notification_reference_hash"), str
                )
                and re.fullmatch(
                    r"[0-9a-f]{64}",
                    attempt["notification_reference_hash"],
                )
                and hmac.compare_digest(
                    attempt["notification_reference_hash"], reference_hash
                )
            ]
            if (
                len(matches) != 1
                or matches[0].get("purpose") != "special_ring_test"
                or matches[0].get("destination") != "home_assistant"
                or matches[0].get("notification_reference_consumed") is True
                or matches[0].get("status") != "visual_pending"
            ):
                raise MobileInterfaceError(
                    "stale_guest_decline",
                    "This incoming call is no longer available.",
                    status=409,
                    next_action="Keep this screen open and wait for the next call.",
                )

            attempt = matches[0]
            expires_at = attempt.get("expires_at")
            if (
                isinstance(expires_at, bool)
                or not isinstance(expires_at, (int, float))
                or not math.isfinite(expires_at)
            ):
                raise MobileInterfaceError(
                    "stale_guest_decline",
                    "This incoming call is no longer available.",
                    status=409,
                    next_action="Keep this screen open and wait for the next call.",
                )
            if expires_at <= self.delivery_journal.clock():
                self._expire_mobile_notification_locked(
                    attempt["job_id"], attempt["attempt_id"]
                )
                raise MobileInterfaceError(
                    "stale_guest_decline",
                    "This incoming call is no longer available.",
                    status=409,
                    next_action="Keep this screen open and wait for the next call.",
                )

            result = self.decline_visual_delivery({
                "delivery_id": attempt["job_id"],
                "attempt_id": attempt["attempt_id"],
            })
            if result.get("status") != "cancelled" or result.get("changed") is not True:
                raise MobileInterfaceError(
                    "stale_guest_decline",
                    "This incoming call is no longer available.",
                    status=409,
                    next_action="Keep this screen open and wait for the next call.",
                )
            return {
                "status": "declined",
                "message": "The incoming call was declined.",
                "next_action": "Keep this screen open while you wait for the next call.",
            }

    def _open_incoming_notification(self, body):
        reference = body.get("reference") if isinstance(body, dict) else None
        if (
            not isinstance(reference, str)
            or not MOBILE_NOTIFICATION_REFERENCE_PATTERN.fullmatch(reference)
            or not self.delivery_journal
        ):
            raise MobileInterfaceError(
                "invalid_notification_reference",
                "This incoming-call notification reference is invalid.",
                status=400,
                next_action="Return to BooMyers and request a new incoming call.",
            )
        attempt, outcome = self.delivery_journal.consume_notification_reference(
            hashlib.sha256(reference.encode("ascii")).hexdigest()
        )
        if attempt is None:
            messages = {
                "expired": "This incoming call expired. No adventure was started.",
                "already_used": "This incoming call was already opened. No adventure was started.",
                "not_pending": "This incoming call was cancelled or already accepted. No adventure was started.",
            }
            raise MobileInterfaceError(
                "stale_notification_reference",
                messages.get(
                    outcome,
                    "This incoming-call notification is no longer available. No adventure was started.",
                ),
                status=410,
                next_action="Return to the adventure library and request a new call.",
            )
        if attempt.get("silent_test") is True and (
            self.options.get("silent_test_mode") is not True
            or self._silent_test_fixture() is None
            or attempt.get("adventure_id") != SILENT_TEST_ADVENTURE_ID
            or attempt.get("revision") != 1
        ):
            try:
                cancelled, _ = self.delivery_journal.cancel_visual_delivery(
                    attempt["job_id"], attempt["attempt_id"]
                )
                self._cancel_notification_expiry(
                    attempt["job_id"], attempt["attempt_id"]
                )
                self._clear_mobile_notification(cancelled)
            except (DeliveryConflict, OSError, RuntimeError, ValueError):
                LOGGER.error(
                    "Stale silent test delivery could not be cancelled "
                    "job_id=%s.",
                    attempt["job_id"],
                )
            raise MobileInterfaceError(
                "silent_test_delivery_stale",
                "This silent test call is no longer valid. No adventure was started.",
                status=410,
                next_action="Re-enable Silent Test Mode and request a new fixture call.",
            )
        self._clear_mobile_notification(attempt)
        return {
            "status": "incoming",
            "delivery": self._safe_delivery(attempt),
            "state": self.state(),
        }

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
            if self._special_ring_inflight:
                raise MobileInterfaceError(
                    "special_notification_in_flight",
                    "An audible notification is still being processed.",
                    status=409,
                    next_action="Wait for the notification request to finish before enabling Silent Test Mode.",
                )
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
            christmas_loader = getattr(
                self.engine, "load_christmas_status", None
            )
            if callable(christmas_loader):
                christmas_state = christmas_loader()
                if (
                    christmas_state.get("call_attempt_active") is True
                    or christmas_state.get("status") == "ringing"
                    or christmas_state.get("rehearsal_status") == "ringing"
                ):
                    raise MobileInterfaceError(
                        "christmas_delivery_in_progress",
                        "Silent Test Mode cannot start while a Christmas telephone delivery is active.",
                        status=409,
                        next_action="Leave the existing event unchanged and wait until its telephone delivery is no longer active.",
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
                self._clear_mobile_notification(attempt)
        self.options["silent_test_mode"] = body["enabled"]
        return {"status": "updated", "state": self.state()}

    def _clear_mobile_notification(self, attempt):
        if attempt.get("purpose") == "special_ring_test":
            with self._silent_test_lock:
                job_id = attempt.get("job_id")
                attempt_id = attempt.get("attempt_id")
                if job_id in self._special_ring_inflight:
                    return
                result = attempt.get("special_notification_result")
                if isinstance(result, dict) and result.get("notification") in {"not_sent", "rejected"}:
                    return
                try:
                    service = self.delivery_journal.claim_special_notification_clear(
                        job_id, attempt_id
                    )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    LOGGER.error(
                        "Special notification clear could not be saved stage=clear error_type=%s.",
                        type(error).__name__,
                    )
                    return
                if service is None:
                    return
                self._special_ring_inflight.add(job_id)
                worker = threading.Thread(
                    target=self._finish_special_notification_clear,
                    args=(job_id, attempt_id, service),
                    name="boomyers-special-ring-clear",
                    daemon=True,
                )
                try:
                    worker.start()
                except RuntimeError as error:
                    self._special_ring_inflight.discard(job_id)
                    self.delivery_journal.record_special_notification_clear(
                        job_id, attempt_id, "not_sent", type(error).__name__
                    )
                    LOGGER.error(
                        "Special notification clear could not start stage=clear error_type=%s.",
                        type(error).__name__,
                    )
            return
        if (
            self.options.get("owner_mobile_incoming_calls_enabled") is not True
            or not callable(self.mobile_notification_dispatcher)
        ):
            return
        worker = threading.Thread(
            target=self.mobile_notification_dispatcher,
            args=(attempt, None, True),
            name="boomyers-mobile-notification-clear",
            daemon=True,
        )
        try:
            worker.start()
        except RuntimeError as error:
            LOGGER.error(
                "Incoming mobile notification could not be cleared "
                "job_id=%s category=%s.",
                attempt.get("job_id", "unknown"),
                type(error).__name__,
            )

    def _finish_special_notification_clear(self, job_id, attempt_id, service):
        try:
            try:
                status, diagnostic = supervisor_notifications.clear_special_notification(service)
            except (OSError, RuntimeError, ValueError) as error:
                status, diagnostic = "uncertain", type(error).__name__
            with self._silent_test_lock:
                try:
                    updated = self.delivery_journal.record_special_notification_clear(
                        job_id, attempt_id, status, diagnostic
                    )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    LOGGER.error(
                        "Special notification clear result could not be saved stage=clear error_type=%s.",
                        type(error).__name__,
                    )
                    updated = None
                report_result = dict(
                    updated.get("special_notification_result", {})
                    if isinstance(updated, dict)
                    else {}
                )
                report_result.update({
                    "notification_clear": status,
                    "notification_clear_diagnostic": diagnostic,
                })
                final_status = (
                    updated.get("status", "notification_requested")
                    if isinstance(updated, dict)
                    else "notification_clear_unrecorded"
                )
                self._record_special_ring_test_report(
                    final_status, result=report_result,
                )
        finally:
            with self._silent_test_lock:
                self._special_ring_inflight.discard(job_id)

    def _send_special_ring_notification(
        self, job_id, attempt_id, service, reference, ingress_base, wake_screen,
        image_url=None,
    ):
        try:
            with self._silent_test_lock:
                current = self.delivery_journal.get(job_id)
                should_send = (
                    current
                    and current.get("attempt_id") == attempt_id
                    and current.get("status") == "visual_pending"
                    and self.options.get("silent_test_mode") is not True
                )
            if should_send:
                try:
                    result = supervisor_notifications.send_special_notification(
                        service,
                        reference,
                        ingress_base=ingress_base,
                        wake_screen=wake_screen,
                        image_url=image_url,
                    )
                except (OSError, RuntimeError, ValueError) as error:
                    result = {
                        "notification": "uncertain",
                        "notification_diagnostic": type(error).__name__,
                        "wake_screen": "not_sent",
                        "wake_screen_diagnostic": None,
                    }
            else:
                result = {
                    "notification": "not_sent",
                    "notification_diagnostic": "cancelled_before_dispatch",
                    "wake_screen": "not_sent",
                    "wake_screen_diagnostic": None,
                }
            clear_service = None
            with self._silent_test_lock:
                try:
                    current = self.delivery_journal.record_special_notification_request(
                        job_id, attempt_id, result
                    )
                    if (
                        current
                        and result["notification"] in {"accepted", "uncertain"}
                        and (
                            current.get("status") in TERMINAL_STATES
                            or current.get("notification_reference_consumed") is True
                        )
                    ):
                        clear_service = self.delivery_journal.claim_special_notification_clear(
                            job_id, attempt_id
                        )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    LOGGER.error(
                        "Special notification outcome could not be saved stage=dispatch error_type=%s.",
                        type(error).__name__,
                    )
                self._record_special_ring_test_report(
                    (
                        current.get("status")
                        if isinstance(current, dict)
                        and current.get("status") in TERMINAL_STATES
                        else "notification_requested"
                    ),
                    result=result,
                    mode=(
                        current.get("special_call_mode", "test_ring_only")
                        if isinstance(current, dict)
                        else "test_ring_only"
                    ),
                )
            if clear_service:
                self._finish_special_notification_clear(job_id, attempt_id, clear_service)
        finally:
            with self._silent_test_lock:
                self._special_ring_inflight.discard(job_id)

    def _check_transport(self, state, allow_delivery_job_id=None):
        if self.delivery_journal:
            soundcheck = next(
                (
                    attempt
                    for attempt in self.delivery_journal.all_attempts()
                    if attempt.get("purpose") == "christmas_soundcheck"
                    and attempt.get("status") not in TERMINAL_STATES
                    and attempt.get("job_id") != allow_delivery_job_id
                ),
                None,
            )
            if soundcheck:
                raise MobileInterfaceError(
                    "soundcheck_in_flight",
                    "A special-event soundcheck is still in progress.",
                    status=409,
                    next_action="Wait for the soundcheck to finish before starting or switching an adventure.",
                    details={"delivery": self._safe_delivery(soundcheck)},
                )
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
            if (
                isinstance(updated_state, dict)
                and updated_state.get("private_rehearsal") is True
                and updated_state.get("terminal_outcome") in {"success", "failure"}
                and updated_state.get("terminal_reason") != "abandoned"
            ):
                self._record_christmas_operation()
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

    def _record_special_ring_test_report(
        self, status, *, result=None, failure=None, mode="test_ring_only"
    ):
        ring_only = mode == "test_ring_only"
        lines = [
            (
                "BooMyers Special Call Ring Test Report"
                if ring_only
                else "BooMyers Special Call Dispatch Report"
            ),
            f"Application version: {APPLICATION_VERSION}",
            f"Status: {status}",
            (
                "Story audio played by the ring test: no"
                if ring_only
                else f"Dispatch mode: {mode}"
            ),
            "Home Assistant acceptance confirms neither device receipt nor playback.",
        ]
        if isinstance(result, dict):
            for name in (
                "notification", "notification_diagnostic",
                "wake_screen", "wake_screen_diagnostic",
                "notification_clear", "notification_clear_diagnostic",
            ):
                value = result.get(name)
                if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_]{1,64}", value):
                    lines.append(f"{name}: {value}")
        if failure is not None:
            code = getattr(failure, "code", "local_processing_failure")
            lines.append(
                "Failure category: "
                + (code if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,64}", code) else "unknown")
            )
        lines.append(
            "What to do next: Check the phone and Home Assistant before requesting another call."
        )
        try:
            prepared_adventures._write_atomic(
                self.root / "test-results" / "special-mobile-dispatch" / "latest.txt",
                ("\n".join(lines) + "\n").encode("utf-8"),
            )
        except OSError as error:
            LOGGER.error(
                "Special ring test report could not be saved stage=diagnostics error_type=%s.",
                type(error).__name__,
            )
            return False
        return True

    def dispatch_special_ring_test(self, body):
        with self._silent_test_lock:
            try:
                result = self._dispatch_special_ring_test(body)
            except MobileInterfaceError as error:
                if (
                    isinstance(body, dict)
                    and body.get("mode") == "test_ring_only"
                    and not self._record_special_ring_test_report(
                        "failed", failure=error, mode=body.get("mode")
                    )
                ):
                    error.next_action += " The automatic ring-test report could not be saved."
                raise
        try:
            result["state"] = self.state()
        except (OSError, RuntimeError, ValueError) as error:
            raise MobileInterfaceError(
                "special_ring_state_unavailable",
                "The call request was saved, but the screen could not be refreshed.",
                status=503,
                next_action="Check the phone before any new request; the notification may have arrived.",
            ) from error
        return result

    def _dispatch_special_ring_test(self, body):
        if not isinstance(body, dict) or not self.delivery_journal:
            raise MobileInterfaceError(
                "special_ring_test_unavailable",
                "The ring test is not available.",
                status=503,
                next_action="Keep the current call unchanged and check the delivery service.",
            )
        if set(body) - {
            "mode", "service", "wake_screen", "action_id", "state_version",
            "ingress_base", "image_url", "adventure_id",
            "tutorial_adventure_id", "main_adventure_id",
        }:
            raise MobileInterfaceError(
                "invalid_special_dispatch",
                "The call request contains unsupported choices.",
            )
        special_mode = body.get("mode")
        if special_mode not in {"test_ring_only", "tutorial_only", "live_special"}:
            raise MobileInterfaceError(
                "special_dispatch_mode_unavailable",
                "Choose one of the available special-call modes.",
                next_action="Refresh the Control Room and choose a call mode.",
            )
        adventure_id = None
        revision = None
        chained_next = None
        if special_mode == "test_ring_only" and any(
            body.get(key) not in (None, "")
            for key in (
                "adventure_id", "tutorial_adventure_id", "main_adventure_id"
            )
        ):
            raise MobileInterfaceError(
                "invalid_special_dispatch",
                "The ring-only test cannot include a story choice.",
                next_action="Remove the special-call selection and send a ring-only test.",
            )
        if special_mode == "tutorial_only" and any(
            key in body for key in ("tutorial_adventure_id", "main_adventure_id")
        ):
            raise MobileInterfaceError(
                "invalid_special_dispatch",
                "The tutorial-only call contains an unsupported choice.",
                next_action="Choose one tutorial from the tutorial picker.",
            )
        if special_mode == "live_special" and "adventure_id" in body:
            raise MobileInterfaceError(
                "invalid_special_dispatch",
                "The live call contains an unsupported choice.",
                next_action="Choose a main call and, if wanted, a lead-in tutorial.",
            )
        if special_mode == "tutorial_only":
            adventure_id = body.get("adventure_id")
            selection = self._active_special_selection(adventure_id)
            if selection is None:
                raise MobileInterfaceError(
                    "special_tutorial_unavailable",
                    "That tutorial is not an explicitly active, ready special.",
                    status=409,
                    next_action="Keep special events inactive until their separate readiness phase is approved.",
                )
            revision = selection["revision"]
        elif special_mode == "live_special":
            main_id = body.get("main_adventure_id")
            tutorial_id = body.get("tutorial_adventure_id")
            if tutorial_id and tutorial_id == main_id:
                raise MobileInterfaceError(
                    "invalid_special_dispatch",
                    "Choose a different package for the lead-in tutorial and the main call.",
                    status=400,
                    next_action="Select a separate lead-in or choose No lead-in.",
                )
            main_selection = self._active_special_selection(main_id)
            if main_selection is None:
                raise MobileInterfaceError(
                    "special_main_unavailable",
                    "That main call is not an explicitly active, ready special.",
                    status=409,
                    next_action="Keep special events inactive until their separate readiness phase is approved.",
                )
            if tutorial_id:
                tutorial_selection = self._active_special_selection(
                    tutorial_id
                )
                if tutorial_selection is None:
                    raise MobileInterfaceError(
                        "special_tutorial_unavailable",
                        "That lead-in is not an explicitly active, ready special.",
                        status=409,
                        next_action="Choose an active, ready lead-in or leave it blank.",
                    )
                adventure_id = tutorial_id
                revision = tutorial_selection["revision"]
                chained_next = {
                    "adventure_id": main_id,
                    "revision": main_selection["revision"],
                }
            else:
                adventure_id = main_id
                revision = main_selection["revision"]
        action_id = self._delivery_action_id(body)
        service = body.get("service")
        wake_screen = body.get("wake_screen", False)
        ingress_base = body.get("ingress_base", supervisor_notifications.DEFAULT_INGRESS_BASE)
        image_url = body.get(
            "image_url", self.options.get("owner_mobile_notification_image_url", "")
        )
        if (
            not isinstance(service, str)
            or not re.fullmatch(r"notify\.mobile_app_[A-Za-z0-9_]{1,80}", service)
            or type(wake_screen) is not bool
        ):
            raise MobileInterfaceError(
                "invalid_special_notification",
                "Choose a valid mobile notification service.",
                next_action="Select or enter a notify.mobile_app_* service and try again.",
            )
        try:
            ingress_base = supervisor_notifications.validate_ingress_base(
                ingress_base
            )
        except ValueError as error:
            raise MobileInterfaceError(
                "invalid_special_ingress",
                "The Home Assistant panel path is invalid.",
                next_action="Use the configured BooMyers ingress panel path.",
            ) from error
        try:
            supervisor_notifications.validate_local_image_url(image_url)
        except ValueError as error:
            raise MobileInterfaceError(
                "invalid_special_emblem",
                "The Android notification emblem path is invalid.",
                next_action="Use a /local/ image path ending in PNG, JPG, JPEG, or WEBP.",
            ) from error
        if self.options.get("silent_test_mode") is True:
            raise MobileInterfaceError(
                "silent_test_ring_blocked",
                "The audible ring test is unavailable in Silent Test Mode.",
                status=409,
                next_action="Leave Silent Test Mode before testing an audible notification.",
            )
        with self._lock, self.engine.GAMEPLAY_STATE_LOCK:
            existing = next(
                (item for item in self.delivery_journal.all_attempts() if item.get("request_id") == action_id),
                None,
            )
            if existing is not None:
                if (
                    existing.get("purpose") != "special_ring_test"
                    or existing.get("special_notification_service") != service
                    or existing.get("special_wake_screen") is not wake_screen
                    or existing.get(
                        "special_ingress_base", supervisor_notifications.DEFAULT_INGRESS_BASE
                    ) != ingress_base
                    or existing.get("special_call_mode") != special_mode
                    or (
                        existing.get("special_notification_image_url") or ""
                    ) != (image_url or "")
                    or special_mode in {"tutorial_only", "live_special"}
                    and (
                        existing.get("adventure_id") != adventure_id
                        or existing.get("revision") != revision
                        or existing.get("special_chained_next_adventure")
                        != chained_next
                    )
                ):
                    raise MobileInterfaceError(
                        "special_dispatch_identity_conflict",
                        "This call request identity has already been used.",
                        status=409,
                        next_action="Refresh the screen before making a new choice.",
                    )
                return {
                    "status": "duplicate",
                    "delivery": self._safe_delivery(existing),
                    "notification": existing.get("special_notification_result"),
                }
            if self._special_ring_inflight:
                raise MobileInterfaceError(
                    "special_notification_in_flight",
                    "Another mobile notification is still being processed.",
                    status=409,
                    next_action="Wait for it to finish before requesting another call.",
                )
            for pending in self.delivery_journal.all_attempts():
                if (
                    pending.get("purpose") == "special_ring_test"
                    and pending.get("status") == "visual_pending"
                    and pending.get("expires_at", 0) <= self.delivery_journal.clock()
                ):
                    self._expire_mobile_notification(
                        pending["job_id"], pending["attempt_id"]
                    )
            if self._special_ring_inflight:
                raise MobileInterfaceError(
                    "special_notification_in_flight",
                    "An earlier mobile notification is being cleared.",
                    status=409,
                    next_action="Wait for it to finish before requesting another call.",
                )
            state = self.engine.load_state()
            self._require_state_version(state, body.get("state_version"))
            if isinstance(state, dict) and state.get("terminal_outcome") not in {"success", "failure"}:
                raise MobileInterfaceError(
                    "active_adventure_conflict",
                    "Another call is active or paused.",
                    status=409,
                    next_action="Resume or deliberately end the existing call before testing another.",
                )
            current_delivery = self._physical_attempt(state)
            terminal_delivery_is_stale = False
            if (
                isinstance(state, dict)
                and state.get("terminal_outcome") in {"success", "failure"}
                and isinstance(current_delivery, dict)
                and current_delivery.get("status")
                in {"answered", "playback_started"}
            ):
                timestamps = [
                    value
                    for value in (
                        current_delivery.get("updated_at"),
                        current_delivery.get("created_at"),
                    )
                    if isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and math.isfinite(value)
                ]
                clock = getattr(self.delivery_journal, "clock", None)
                now = clock() if callable(clock) else time.time()
                terminal_delivery_is_stale = bool(
                    timestamps and now - max(timestamps) > 600
                )
            if (
                current_delivery
                and not terminal_delivery_is_stale
                and current_delivery.get("destination") == "home_assistant"
                and current_delivery.get("status") in {"answered", "playback_started"}
            ):
                raise MobileInterfaceError(
                    "active_adventure_conflict",
                    "Another call is still playing or being answered.",
                    status=409,
                    next_action="Wait for the current call to finish before testing another.",
                )
            self._check_transport(state)
            attempt = None
            for _ in range(5):
                job_id = f"{secrets.randbelow(10**12):012d}"
                attempt_id = uuid.uuid4().hex
                try:
                    candidate, created = self.delivery_journal.reserve_visual_delivery(
                        job_id,
                        attempt_id,
                        request_id=action_id,
                        action="start",
                        adventure_id=adventure_id,
                        revision=revision,
                        expected_state_version=body["state_version"],
                        notification_target="owner",
                        expires_in=600,
                        purpose="special_ring_test",
                        notification_service=service,
                        wake_screen=wake_screen,
                        notification_ingress_base=ingress_base,
                        special_call_mode=special_mode,
                        special_chained_next_adventure=chained_next,
                        special_notification_image_url=image_url,
                    )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "special_ring_reservation_failed",
                        "The ring test could not be saved safely.",
                        status=503,
                        next_action="Keep the current call unchanged and check the delivery report.",
                    ) from error
                if created:
                    attempt = candidate
                    break
            if attempt is None:
                raise MobileInterfaceError(
                    "special_ring_identity_unavailable",
                    "The ring test could not be given a safe identity.",
                    status=503,
                    next_action="No call was sent. Refresh and try again.",
                )
            if not self._record_special_ring_test_report(
                "preparing", mode=special_mode
            ):
                self.delivery_journal.cancel_visual_delivery(job_id, attempt_id)
                raise MobileInterfaceError(
                    "special_dispatch_report_unavailable",
                    "The local call report could not be saved.",
                    status=503,
                    next_action="Restore writable storage before requesting a call.",
                )
            reference = secrets.token_urlsafe(32)
            try:
                self.delivery_journal.set_notification_reference(
                    job_id, attempt_id, hashlib.sha256(reference.encode("ascii")).hexdigest()
                )
            except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                try:
                    self.delivery_journal.cancel_visual_delivery(job_id, attempt_id)
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as cleanup_error:
                    LOGGER.error(
                        "Unsent ring test could not be cancelled stage=reservation_cleanup error_type=%s.",
                        type(cleanup_error).__name__,
                    )
                    raise MobileInterfaceError(
                        "special_ring_reservation_cleanup_failed",
                        "The unsent ring test could not be cleared safely.",
                        status=503,
                        next_action="No notification was sent. Check delivery status and storage before another test.",
                    ) from cleanup_error
                raise MobileInterfaceError(
                    "special_ring_reference_failed",
                    "The incoming call link could not be saved safely.",
                    status=503,
                    next_action="No call was sent. Check the delivery report before trying again.",
                ) from error
            if not self._schedule_notification_expiry(attempt):
                self.delivery_journal.cancel_visual_delivery(job_id, attempt_id)
                raise MobileInterfaceError(
                    "special_ring_expiry_unavailable",
                    "The incoming call could not be given a safe expiry.",
                    status=503,
                    next_action="No notification was sent. Check the delivery service.",
                )
            self._special_ring_inflight.add(job_id)
            worker = threading.Thread(
                target=self._send_special_ring_notification,
                args=(
                    job_id, attempt_id, service, reference, ingress_base,
                    wake_screen, image_url,
                ),
                name="boomyers-special-ring",
                daemon=True,
            )
            try:
                worker.start()
            except RuntimeError as error:
                self._special_ring_inflight.discard(job_id)
                self._cancel_notification_expiry(job_id, attempt_id)
                self.delivery_journal.cancel_visual_delivery(job_id, attempt_id)
                raise MobileInterfaceError(
                    "special_ring_worker_unavailable",
                    "The notification request could not be started.",
                    status=503,
                    next_action="No notification was sent. Check the delivery service.",
                ) from error
            attempt = self.delivery_journal.get(job_id)
            return {
                "status": "incoming",
                "delivery": self._safe_delivery(attempt),
                "notification": {
                    "notification": "dispatching",
                    "next_action": "Wait for Home Assistant to respond, then check the phone.",
                },
            }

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
        notification_target = body.get("notification_target", "this_screen")
        screen_owner_id = body.get("screen_owner_id")
        if notification_target not in {"this_screen", "owner", "partner"}:
            raise MobileInterfaceError(
                "invalid_notification_target",
                "Choose a supported device for incoming-call notifications.",
            )
        if notification_target == "this_screen" and (
            not isinstance(screen_owner_id, str)
            or not ACTION_ID_PATTERN.fullmatch(screen_owner_id)
        ):
            raise MobileInterfaceError(
                "screen_owner_required",
                "This screen could not safely claim ownership of the incoming call.",
                status=409,
                next_action="Refresh the interface and start the delivery once.",
            )
        if notification_target in {"owner", "partner"} and (
            self.options.get("owner_mobile_incoming_calls_enabled") is not True
            or not self._mobile_notification_available(notification_target)
        ):
            raise MobileInterfaceError(
                "notification_target_unavailable",
                "The selected Companion App notification target is not configured.",
                status=409,
                next_action="Choose This screen only or configure the selected phone in Home Assistant.",
            )
        silent_test = self.options.get("silent_test_mode") is True
        if silent_test and notification_target == "partner":
            raise MobileInterfaceError(
                "silent_test_partner_notification_blocked",
                "Silent Test Mode does not send test-call notifications to the partner device.",
                status=409,
                next_action="Choose This screen only or the configured owner test channel.",
            )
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
                        notification_target=notification_target,
                        screen_owner_id=screen_owner_id,
                        expires_in=(
                            600
                            if notification_target in {"owner", "partner"}
                            and callable(self.mobile_notification_dispatcher)
                            else 90
                        ),
                    )
                except (OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "delivery_reservation_failed",
                        "The incoming visual delivery could not be saved.",
                        status=503,
                        next_action="The adventure state is unchanged. Export a support report before retrying.",
                    ) from error
                if created:
                    self._schedule_mobile_notification(attempt)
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
            special_call_mode = attempt.get("special_call_mode")
            if (
                attempt.get("purpose") == "special_ring_test"
                and special_call_mode in {None, "test_ring_only"}
            ):
                if attempt.get("status") != "ring_test_completed":
                    self._require_state_version(
                        self.engine.load_state(), attempt.get("expected_state_version")
                    )
                try:
                    completed, created = self.delivery_journal.complete_special_ring_test(
                        job_id, attempt_id
                    )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "ring_test_no_longer_available",
                        "The ring test can no longer be answered.",
                        status=409,
                        next_action="Check the phone before requesting another test.",
                    ) from error
                self._cancel_notification_expiry(job_id, attempt_id)
                self._clear_mobile_notification(completed)
                warning = None
                report_status = (
                    "ring_test_completed"
                    if special_call_mode == "test_ring_only"
                    else "call_answered"
                )
                if not self._record_special_ring_test_report(
                    report_status,
                    mode=special_call_mode or "test_ring_only",
                ):
                    warning = "The ring-test report could not be saved. Check storage before another test."
                return {
                    "status": "completed" if created else "duplicate",
                    "message": "Ring and call screen test succeeded. No story audio was played.",
                    "delivery": self._safe_delivery(completed),
                    "state": self.state(),
                    "audio_url": None,
                    "diagnostic_warning": warning,
                }
            if attempt.get("status") == "answered":
                self._cancel_notification_expiry(job_id, attempt_id)
                self._clear_mobile_notification(attempt)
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
                if special_call_mode in {"tutorial_only", "live_special"}:
                    current = self._active_special_selection(
                        attempt.get("adventure_id"), attempt.get("revision")
                    )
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
                if special_call_mode in {"tutorial_only", "live_special"}:
                    started = self.engine.start_prepared_special_adventure(
                        attempt["adventure_id"],
                        attempt["revision"],
                        output_wav=os.path.join(
                            self.engine.BASE_DIR, "mobile-delivery.wav"
                        ),
                        action_id=attempt["request_id"],
                        chained_next_adventure=attempt.get(
                            "special_chained_next_adventure"
                        ),
                    )
                    if not started:
                        raise MobileInterfaceError(
                            "special_call_start_failed",
                            "The prepared special call could not start.",
                            status=503,
                            next_action="Preserve the current delivery and ask the owner to check the local package report.",
                        )
                    result = {"status": "completed"}
                else:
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
            self._clear_mobile_notification(claimed)
            self._cancel_notification_expiry(job_id, attempt_id)
            current_state = self.engine.load_state()
            output_path = os.path.join(
                self.engine.BASE_DIR, "mobile-delivery.wav"
            )
            audio_url = self._action_audio_url(
                engine_action, current_state, output_path
            )
            audio_url = self._remember_guest_audio(current_state, audio_url)
            if (
                special_call_mode in {"tutorial_only", "live_special"}
                and not audio_url
            ):
                raise MobileInterfaceError(
                    "special_call_audio_unavailable",
                    "The special call started, but its opening recording is not ready to play.",
                    status=503,
                    next_action="Keep the prepared session saved and ask the owner to check its local audio report.",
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
        if changed:
            self._cancel_notification_expiry(job_id, attempt_id)
            self._clear_mobile_notification(attempt)
            if attempt.get("purpose") == "special_ring_test":
                self._record_special_ring_test_report(
                    "cancelled", result=attempt.get("special_notification_result")
                )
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

    def _christmas_package_identity(self, body):
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("adventure_id"), str)
            or not ADVENTURE_ID_PATTERN.fullmatch(body["adventure_id"])
            or type(body.get("revision")) is not int
            or body["revision"] < 1
        ):
            raise MobileInterfaceError(
                "invalid_special_identity",
                "Select a valid prepared special revision.",
                next_action="Refresh Christmas readiness and select an available package revision.",
            )
        return body["adventure_id"], body["revision"]

    @staticmethod
    def _christmas_transport(body=None, default="home_assistant"):
        transport = body.get("transport", default) if isinstance(body, dict) else default
        if transport not in {
            "home_assistant",
            "linphone",
            "physical_telephone",
            "telephone",
        }:
            raise MobileInterfaceError(
                "invalid_christmas_transport",
                "Choose a supported Christmas readiness transport.",
                next_action="Select the Home Assistant player, configured Linphone extension, or physical telephone.",
            )
        return transport

    def _home_assistant_christmas_transport_ready(self, gameplay_state=None):
        if (
            self.delivery_journal is None
            or self.options.get("silent_test_mode") is True
            or self.options.get("scheduled_christmas_delivery_enabled") is True
            or prepared_adventures.CHRISTMAS_SCHEDULED_DELIVERY_ENABLED is not False
        ):
            return False
        visual_destination = self._destination_settings().get(
            "home_assistant"
        )
        if (
            not isinstance(visual_destination, dict)
            or visual_destination.get("available") is not True
            or visual_destination.get("enabled") is not True
        ):
            return False
        try:
            attempts = self.delivery_journal.all_attempts()
        except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
            LOGGER.warning(
                "Home Assistant Christmas readiness failed "
                "stage=delivery_journal error_type=%s.",
                type(error).__name__,
            )
            return False
        if not isinstance(attempts, list):
            return False
        clock = getattr(self.delivery_journal, "clock", None)
        try:
            now = clock() if callable(clock) else time.time()
        except (OSError, OverflowError, RuntimeError, TypeError, ValueError):
            return False

        def finite_timestamp(value):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                return False
            try:
                return math.isfinite(value)
            except (OverflowError, TypeError, ValueError):
                return False

        if not finite_timestamp(now):
            return False
        finished_game = gameplay_state is None or (
            isinstance(gameplay_state, dict)
            and gameplay_state.get("terminal_outcome") in {"success", "failure"}
        )

        def is_armed_christmas_dispatch(attempt):
            if (
                attempt.get("purpose") != "special_ring_test"
                or attempt.get("destination") != "home_assistant"
                or attempt.get("special_call_mode")
                not in {"tutorial_only", "live_special"}
            ):
                return False
            candidates = [
                (attempt.get("adventure_id"), attempt.get("revision")),
            ]
            chained = attempt.get("special_chained_next_adventure")
            if isinstance(chained, dict):
                candidates.append(
                    (chained.get("adventure_id"), chained.get("revision"))
                )
            for adventure_id, revision in candidates:
                if not isinstance(adventure_id, str) or type(revision) is not int:
                    continue
                try:
                    selection = self._store().active_special_selection(
                        adventure_id, revision
                    )
                except (
                    OSError,
                    RuntimeError,
                    ValueError,
                    prepared_adventures.PreparedAdventureError,
                ) as error:
                    LOGGER.warning(
                        "Home Assistant Christmas readiness failed "
                        "stage=pending_special_validation error_type=%s.",
                        type(error).__name__,
                    )
                    return False
                if (
                    isinstance(selection, dict)
                    and selection.get("theme_id")
                    in prepared_adventures.CHRISTMAS_SPECIAL_THEME_IDS
                ):
                    return True
            return False

        for attempt in attempts:
            if not isinstance(attempt, dict):
                return False
            status = attempt.get("status")
            if not isinstance(status, str):
                return False
            if status in TERMINAL_STATES:
                continue
            timestamps = [
                value
                for value in (
                    attempt.get("updated_at"),
                    attempt.get("created_at"),
                )
                if finite_timestamp(value)
            ]
            if status in {"visual_pending", "answer_claimed"}:
                if not timestamps:
                    return False
                if status == "visual_pending":
                    expires_at = attempt.get("expires_at")
                    if not finite_timestamp(expires_at):
                        return False
                    if expires_at <= now:
                        continue
                else:
                    expires_at = attempt.get("expires_at")
                    if not finite_timestamp(expires_at) or expires_at <= now:
                        return False
                if is_armed_christmas_dispatch(attempt):
                    continue
                return False
            if (
                attempt.get("destination") == "home_assistant"
                and status in {"answered", "playback_started"}
                and attempt.get("purpose") != "christmas_soundcheck"
                and finished_game
                and timestamps
                and now - max(timestamps) > 600
            ):
                continue
            if not timestamps:
                return False
            return False
        return True

    def _record_christmas_operation(self, failure=None):
        try:
            self.record_report(failure=failure)
        except (OSError, RuntimeError, ValueError) as error:
            LOGGER.error(
                "Christmas owner-operation report could not be saved "
                "error_type=%s; readiness and gameplay state were preserved.",
                type(error).__name__,
            )

    def christmas_readiness(
        self, adventure_id=None, revision=None, transport="home_assistant"
    ):
        transport = self._christmas_transport(
            {"transport": transport}
        )
        gameplay_state = self.engine.load_state()
        readiness = self._store().inspect_christmas_readiness(
            adventure_id,
            revision,
            options=self.options,
            gameplay_state=gameplay_state,
            transport=transport,
            mobile_transport_ready=(
                self._home_assistant_christmas_transport_ready(
                    gameplay_state=gameplay_state
                )
                if transport == "home_assistant"
                else False
            ),
        )
        return self._safe_christmas_readiness(readiness)

    def publish_christmas_special(self, body):
        adventure_id, revision = self._christmas_package_identity(body)
        transport = self._christmas_transport(body)
        if not isinstance(body, dict) or body.get("confirm") is not True:
            raise MobileInterfaceError(
                "explicit_publication_required",
                "Confirm publication of the validated special package.",
                status=409,
                next_action="Use the themed confirmation dialog to publish explicitly.",
            )
        try:
            gameplay_state = self.engine.load_state()
            readiness = self._store().publish_christmas_special(
                adventure_id,
                revision,
                confirm=True,
                options=self.options,
                gameplay_state=gameplay_state,
                transport=transport,
                mobile_transport_ready=(
                    self._home_assistant_christmas_transport_ready(
                        gameplay_state=gameplay_state
                    )
                    if transport == "home_assistant"
                    else False
                ),
            )
        except prepared_adventures.PreparedAdventureError as error:
            self._record_christmas_operation(error)
            raise
        except (OSError, RuntimeError, ValueError) as error:
            self._record_christmas_operation(error)
            raise MobileInterfaceError(
                "special_publication_failed",
                "The special package could not be published safely.",
                status=503,
                next_action="Keep it disarmed, export a support report, and retry after resolving local storage or validation errors.",
            ) from error
        self._record_christmas_operation()
        return {
            "status": "published",
            "readiness": self._safe_christmas_readiness(readiness),
            "state": self.state(),
        }

    def start_published_christmas_direct(self, body):
        if (
            not isinstance(body, dict)
            or set(body) - {"adventure_id", "revision"}
            or not isinstance(body.get("adventure_id"), str)
            or not ADVENTURE_ID_PATTERN.fullmatch(body["adventure_id"])
            or (
                body.get("revision") is not None
                and (
                    type(body["revision"]) is not int
                    or body["revision"] < 1
                )
            )
        ):
            raise MobileInterfaceError(
                "invalid_special_identity",
                "Select a valid published Christmas special.",
                next_action="Refresh Christmas Eve and select an explicitly published package.",
            )
        if self.options.get("silent_test_mode") is True:
            raise MobileInterfaceError(
                "silent_test_mode_active",
                "Christmas gameplay is unavailable while Silent Test Mode is active.",
                status=409,
                next_action="Leave Silent Test Mode before starting a published Christmas special.",
            )

        adventure_id = body["adventure_id"]
        revision = body.get("revision")
        with self._silent_test_lock, self._lock:
            try:
                gameplay_state = self.engine.load_state()
                if (
                    isinstance(gameplay_state, dict)
                    and gameplay_state.get("terminal_outcome")
                    not in {"success", "failure"}
                ):
                    raise MobileInterfaceError(
                        "active_adventure_conflict",
                        "Another adventure is active or paused.",
                        status=409,
                        next_action="Resume or deliberately end the existing adventure before starting the published Christmas special.",
                    )

                store = self._store()
                selection = store.published_christmas_selection(
                    adventure_id, revision
                )
                revision = selection["revision"]

                if self.delivery_journal:
                    try:
                        attempts = self.delivery_journal.all_attempts()
                    except (
                        DeliveryConflict,
                        OSError,
                        RuntimeError,
                        ValueError,
                    ) as error:
                        raise MobileInterfaceError(
                            "pending_delivery_check_failed",
                            "An open visual delivery could not be checked safely.",
                            status=503,
                            next_action="Keep the existing game unchanged and export a support report before retrying.",
                        ) from error
                    for attempt in attempts:
                        if (
                            not isinstance(attempt, dict)
                            or attempt.get("destination") != "home_assistant"
                            or attempt.get("status")
                            not in {"visual_pending", "answer_claimed"}
                        ):
                            continue
                        job_id = attempt.get("job_id")
                        attempt_id = attempt.get("attempt_id")
                        if (
                            not isinstance(job_id, str)
                            or not re.fullmatch(r"\d{12}", job_id)
                            or not isinstance(attempt_id, str)
                            or not ACTION_ID_PATTERN.fullmatch(attempt_id)
                        ):
                            raise MobileInterfaceError(
                                "pending_delivery_identity_invalid",
                                "An open visual delivery has an invalid local identity.",
                                status=503,
                                next_action="Keep the existing game unchanged and export a support report.",
                            )
                        if attempt["status"] == "answer_claimed":
                            released = self.delivery_journal.release_visual_delivery_claim(
                                job_id, attempt_id
                            )
                            if released and released.get("status") == "expired":
                                self._cancel_notification_expiry(
                                    job_id, attempt_id
                                )
                                continue
                            if not released or released.get("status") != "visual_pending":
                                raise MobileInterfaceError(
                                    "pending_delivery_cancel_failed",
                                    "The open visual delivery could not be safely released for cancellation.",
                                    status=409,
                                    next_action="Refresh the player and resolve the existing delivery before starting another adventure.",
                                )
                        try:
                            _, changed = (
                                self.delivery_journal.cancel_visual_delivery(
                                    job_id, attempt_id
                                )
                            )
                        except DeliveryConflict as error:
                            raise MobileInterfaceError(
                                "pending_delivery_cancel_failed",
                                "The open visual delivery could not be safely cancelled.",
                                status=409,
                                next_action="Refresh the player and resolve the existing delivery before starting another adventure.",
                            ) from error
                        if changed:
                            self._cancel_notification_expiry(job_id, attempt_id)

                action_id = uuid.uuid4().hex
                output_path = os.path.join(
                    self.engine.BASE_DIR, "mobile-delivery.wav"
                )
                started = self.engine.start_published_christmas_adventure(
                    adventure_id,
                    revision,
                    output_wav=output_path,
                    action_id=action_id,
                    store=store,
                )
                if not started:
                    raise MobileInterfaceError(
                        "adventure_start_failed",
                        "The published Christmas special could not start from its local recording.",
                        status=503,
                        next_action="Preserve the package and export a support report before retrying.",
                    )
                updated_state = self.engine.load_state()
                if (
                    not isinstance(updated_state, dict)
                    or updated_state.get("prepared_adventure_id") != adventure_id
                    or updated_state.get("prepared_revision") != revision
                    or updated_state.get("active") is not True
                ):
                    raise MobileInterfaceError(
                        "adventure_start_verification_failed",
                        "The local engine did not confirm the requested Christmas adventure as active.",
                        status=503,
                        next_action="Do not retry automatically; refresh The Telephone and export a support report.",
                    )
                audio_url = self._action_audio_url(
                    "start", updated_state, output_path
                )
                result = {
                    "status": "started",
                    "adventure_id": adventure_id,
                    "revision": revision,
                    "state": self.state(),
                    "audio_url": audio_url,
                    "message": "The published Christmas adventure is ready in The Telephone.",
                }
                self._record_christmas_operation()
                return result
            except MobileInterfaceError as error:
                self._record_christmas_operation(error)
                raise
            except prepared_adventures.PreparedAdventureError as error:
                self._record_christmas_operation(error)
                raise
            except (OSError, RuntimeError, ValueError) as error:
                self._record_christmas_operation(error)
                raise MobileInterfaceError(
                    "christmas_direct_start_failed",
                    "The published Christmas adventure could not be started safely.",
                    status=503,
                    next_action="Keep the package and existing game unchanged; export a support report before retrying.",
                ) from error

    def arm_christmas(self, body):
        adventure_id, revision = self._christmas_package_identity(body)
        transport = self._christmas_transport(body)
        if not isinstance(body, dict) or body.get("confirm") is not True:
            raise MobileInterfaceError(
                "explicit_arming_required",
                "Confirm arming the Christmas Eve special.",
                status=409,
                next_action="Use the themed confirmation dialog to arm explicitly.",
            )
        try:
            gameplay_state = self.engine.load_state()
            readiness = self._store().arm_christmas(
                adventure_id,
                revision,
                confirm=True,
                options=self.options,
                gameplay_state=gameplay_state,
                transport=transport,
                mobile_transport_ready=(
                    self._home_assistant_christmas_transport_ready(
                        gameplay_state=gameplay_state
                    )
                    if transport == "home_assistant"
                    else False
                ),
            )
        except prepared_adventures.PreparedAdventureError as error:
            self._record_christmas_operation(error)
            raise
        except (OSError, RuntimeError, ValueError) as error:
            self._record_christmas_operation(error)
            raise MobileInterfaceError(
                "special_arming_failed",
                "The special could not be armed safely.",
                status=503,
                next_action="Keep it disarmed, export a support report, and retry after resolving the local readiness-state error.",
            ) from error
        self._record_christmas_operation()
        return {
            "status": "armed",
            "readiness": self._safe_christmas_readiness(readiness),
            "state": self.state(),
        }

    def disarm_christmas(self, body):
        if not isinstance(body, dict) or body.get("confirm") is not True:
            raise MobileInterfaceError(
                "explicit_disarm_required",
                "Confirm disarming the Christmas Eve special.",
                status=409,
                next_action="Use the themed confirmation dialog to disarm explicitly.",
            )
        try:
            result = self._store().disarm_christmas()
        except (OSError, RuntimeError, ValueError) as error:
            self._record_christmas_operation(error)
            raise MobileInterfaceError(
                "special_disarm_failed",
                "The disarm state could not be saved.",
                status=503,
                next_action="Do not assume the special is disarmed. Keep scheduled delivery disabled and export a support report.",
            ) from error
        self._record_christmas_operation()
        return {"status": "disarmed", "readiness": result, "state": self.state()}

    def start_private_christmas_rehearsal(self, body):
        adventure_id, revision = self._christmas_package_identity(body)
        if not isinstance(body, dict):
            raise MobileInterfaceError(
                "invalid_rehearsal_request",
                "The rehearsal request is invalid.",
            )
        transport = body.get("transport")
        if transport not in {"home_assistant", "linphone", "physical_telephone"}:
            raise MobileInterfaceError(
                "invalid_rehearsal_transport",
                "Choose one configured rehearsal transport.",
                next_action="Select the Home Assistant player, configured Linphone extension, or enabled physical telephone.",
            )
        action_id = body.get("action_id")
        if not isinstance(action_id, str) or not ACTION_ID_PATTERN.fullmatch(action_id):
            raise MobileInterfaceError(
                "invalid_action_id",
                "The rehearsal action identity is invalid.",
                next_action="Refresh the interface and start the rehearsal once.",
            )
        if self.options.get("silent_test_mode") is True:
            raise MobileInterfaceError(
                "silent_test_mode_active",
                "Special-event rehearsal is unavailable while Silent Test Mode is active.",
                status=409,
                next_action="Leave Silent Test Mode before starting a private rehearsal.",
            )
        if transport != "home_assistant":
            try:
                result = self._initiate_telephone_delivery(
                    {
                        **body,
                        "action": "start",
                        "destination": transport,
                    },
                    private_rehearsal=True,
                )
            except (
                MobileInterfaceError,
                prepared_adventures.PreparedAdventureError,
            ) as error:
                self._record_christmas_operation(error)
                raise
            self._record_christmas_operation()
            return result

        with self._silent_test_lock, self._lock:
            state = self.engine.load_state()
            self._require_state_version(state, body.get("state_version"))
            self._check_transport(state)
            output_path = os.path.join(self.engine.BASE_DIR, "mobile-delivery.wav")
            try:
                self.engine.start_private_christmas_rehearsal(
                    adventure_id,
                    revision,
                    output_wav=output_path,
                    action_id=action_id,
                )
            except prepared_adventures.PreparedAdventureError as error:
                self._record_christmas_operation(error)
                raise
            except (OSError, RuntimeError, ValueError) as error:
                self._record_christmas_operation(error)
                raise MobileInterfaceError(
                    "private_rehearsal_failed",
                    "The local private rehearsal could not be started safely.",
                    status=503,
                    next_action="No provider fallback was attempted. Preserve the package and export a support report.",
                ) from error
            updated_state = self.engine.load_state()
            audio_url = self._action_audio_url("start", updated_state, output_path)
            self._record_christmas_operation()
            return {
                "status": "started",
                "state": self.state(),
                "audio_url": audio_url,
                "message": "Private rehearsal started from the pinned local package.",
            }

    def start_christmas_soundcheck(self, body):
        context = body if isinstance(body, dict) else {}
        adventure_id = context.get("adventure_id")
        revision = context.get("revision")
        transport = context.get("transport")
        try:
            return self._start_christmas_soundcheck(body)
        except (
            MobileInterfaceError,
            prepared_adventures.PreparedAdventureError,
            OSError,
            RuntimeError,
            ValueError,
        ) as error:
            self._record_christmas_soundcheck_report(
                (
                    "uncertain"
                    if getattr(error, "code", None)
                    == "soundcheck_dispatch_uncertain"
                    else "failed"
                ),
                adventure_id=adventure_id,
                revision=revision,
                transport=transport,
                failure=error,
            )
            raise

    def _start_christmas_soundcheck(self, body):
        adventure_id, revision = self._christmas_package_identity(body)
        transport = body.get("transport")
        if transport not in {"home_assistant", "linphone", "physical_telephone"}:
            raise MobileInterfaceError(
                "invalid_soundcheck_transport",
                "Choose one configured soundcheck transport.",
            )
        action_id = body.get("action_id")
        if not isinstance(action_id, str) or not ACTION_ID_PATTERN.fullmatch(action_id):
            raise MobileInterfaceError(
                "invalid_action_id",
                "The soundcheck action identity is invalid.",
                next_action="Refresh the interface and start the soundcheck once.",
            )
        if self.options.get("silent_test_mode") is True:
            raise MobileInterfaceError(
                "silent_test_mode_active",
                "The soundcheck is unavailable while Silent Test Mode is active.",
                status=409,
                next_action="Leave Silent Test Mode before testing a special-event transport.",
            )
        if not self.delivery_journal:
            raise MobileInterfaceError(
                "soundcheck_delivery_unavailable",
                "The protected delivery journal is unavailable.",
                status=503,
                next_action="Keep the special disarmed and restore delivery storage before soundchecking.",
            )

        with self._silent_test_lock, self._lock:
            state = self.engine.load_state()
            self._require_state_version(state, body.get("state_version"))
            if (
                isinstance(state, dict)
                and state.get("terminal_outcome") not in {"success", "failure"}
            ):
                raise MobileInterfaceError(
                    "active_adventure_conflict",
                    "Soundcheck requires no active or paused adventure.",
                    status=409,
                    next_action="Finish or explicitly end the current adventure before soundchecking.",
                )
            for attempt in self.delivery_journal.all_attempts():
                if attempt.get("status") not in TERMINAL_STATES:
                    raise MobileInterfaceError(
                        "delivery_in_flight",
                        "Soundcheck cannot start while another delivery is in progress.",
                        status=409,
                        next_action="Wait for or safely resolve the current delivery before soundchecking.",
                        details={"delivery": self._safe_delivery(attempt)},
                    )

            identity = self.engine.christmas_soundcheck_identity(
                adventure_id, revision
            )

            destination_settings = self._destination_settings()[transport]
            if transport != "home_assistant" and (
                not destination_settings["enabled"]
                or self.delivery_dispatcher is None
            ):
                error = MobileInterfaceError(
                    "soundcheck_transport_unavailable",
                    "The selected telephone endpoint is not enabled for dashboard delivery.",
                    status=409,
                    next_action="Use the Home Assistant player or complete the endpoint preflight.",
                    details={"destination": destination_settings},
                )
                raise error

            existing = next(
                (
                    attempt
                    for attempt in self.delivery_journal.all_attempts()
                    if attempt.get("request_id") == action_id
                ),
                None,
            )
            if existing is not None:
                raise MobileInterfaceError(
                    "duplicate_soundcheck_action",
                    "This soundcheck action was already submitted and will not be replayed.",
                    status=409,
                    next_action="Refresh Christmas readiness and begin a new soundcheck explicitly.",
                    details={"delivery": self._safe_delivery(existing)},
                )

            job_id = None
            attempt_id = None
            transition_id = None
            created = None
            for _ in range(5):
                job_id = f"{secrets.randbelow(10**12):012d}"
                attempt_id = uuid.uuid4().hex
                transition_id = uuid.uuid4().hex
                try:
                    created, is_created = self.delivery_journal.create(
                        job_id,
                        attempt_id,
                        initiation_type="dashboard_originated",
                        destination=transport,
                        destination_extension=(
                            self.options.get(
                                "physical_telephone_extension", "8000"
                            )
                            if transport == "physical_telephone"
                            else self.options.get("linphone_extension", "")
                            if transport == "linphone"
                            else None
                        ),
                        request_id=action_id,
                        adventure_id=adventure_id,
                        revision=revision,
                        transaction_id=transition_id,
                        purpose="christmas_soundcheck",
                        soundcheck_content_sha256=identity["content_sha256"],
                    )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    raise MobileInterfaceError(
                        "soundcheck_reservation_failed",
                        "The soundcheck could not be saved in the protected delivery journal.",
                        status=503,
                        next_action="No sound was sent. Export a support report before starting one new attempt.",
                    ) from error
                if is_created:
                    break
            else:
                raise MobileInterfaceError(
                    "soundcheck_id_collision",
                    "A unique soundcheck identity could not be allocated.",
                    status=503,
                    next_action="No sound was sent. Refresh and retry once.",
                )

            audio_path = None
            handoff_started = False
            try:
                audio = prepared_fixture.operator_soundcheck_wav(8000)
                if transport == "home_assistant":
                    audio_path = os.path.join(
                        self.engine.BASE_DIR,
                        f"christmas-soundcheck-{action_id}.wav",
                    )
                    prepared_adventures._write_atomic(
                        Path(audio_path), audio
                    )
                    if not self.engine._validate_asterisk_wav(audio_path):
                        raise OSError("Generated soundcheck WAV failed validation.")
                else:
                    audio_path = self._install_soundcheck_audio(job_id, audio)
                prepared = self.delivery_journal.prepare_audio(
                    job_id,
                    attempt_id,
                    {
                        "transition_id": transition_id,
                        "action": "soundcheck",
                        "case_id": None,
                    },
                    "technical_notification",
                    False,
                )
                if transport == "home_assistant":
                    self.delivery_journal.begin_soundcheck_playback(
                        job_id, attempt_id
                    )
                    audio_url = self._register_soundcheck_audio(
                        audio_path,
                        job_id,
                        attempt_id,
                        transition_id,
                        identity,
                    )
                    result = {
                        "status": "started",
                        "transport": transport,
                        "soundcheck_id": job_id,
                        "audio_url": f"api/boomyers/audio/{audio_url}",
                        "message": "A generic local operator soundcheck is ready in this Home Assistant player.",
                    }
                else:
                    ready = self.delivery_journal.begin_webhook_dispatch(
                        job_id, attempt_id
                    )
                    handoff_started = True
                    try:
                        self.delivery_dispatcher(ready)
                    except (OSError, RuntimeError, ValueError, TimeoutError) as error:
                        raise MobileInterfaceError(
                            "soundcheck_dispatch_uncertain",
                            "The soundcheck was saved, but telephone handoff acceptance is uncertain.",
                            status=503,
                            next_action="Do not redial automatically. Check the delivery status and export a support report.",
                        ) from error
                    result = {
                        "status": "requested",
                        "transport": transport,
                        "soundcheck_id": job_id,
                        "delivery": self._safe_delivery(
                            self.delivery_journal.get(job_id) or prepared
                        ),
                        "message": "A generic local operator soundcheck was requested; endpoint reachability is not confirmed.",
                    }
            except MobileInterfaceError as error:
                if not handoff_started:
                    self.delivery_journal.fail_audio_preparation(job_id)
                raise
            except (
                DeliveryConflict,
                OSError,
                RuntimeError,
                ValueError,
                prepared_adventures.PreparedAdventureError,
            ) as error:
                self.delivery_journal.fail_audio_preparation(job_id)
                raise MobileInterfaceError(
                    "soundcheck_preparation_failed",
                    "The generic operator soundcheck could not be prepared safely.",
                    status=503,
                    next_action="The Christmas package was not read or played. Export a support report before trying again.",
                ) from error
            self._record_christmas_soundcheck_report(
                result["status"],
                adventure_id=adventure_id,
                revision=revision,
                transport=transport,
                attempt=self.delivery_journal.get(job_id),
            )
            return result

    def _install_soundcheck_audio(self, job_id, content):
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
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            if not self.engine._validate_asterisk_wav(os.fspath(temporary)):
                raise OSError("Generated telephone soundcheck WAV failed validation.")
            os.replace(temporary, target)
            temporary = None
            if not self.engine._validate_asterisk_wav(os.fspath(target)):
                raise OSError("Installed telephone soundcheck WAV failed validation.")
            return os.fspath(target)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()

    def _register_soundcheck_audio(
        self, path, job_id, attempt_id, transition_id, identity
    ):
        if not self.engine._validate_asterisk_wav(path):
            raise OSError("Soundcheck audio failed validation before playback.")
        token = uuid.uuid4().hex
        now = time.time()
        self._audio_tokens = {
            key: value
            for key, value in self._audio_tokens.items()
            if value["expires_at"] > now
        }
        self._audio_tokens[token] = {
            "path": os.path.abspath(path),
            "purpose": "christmas_soundcheck",
            "adventure_id": identity["adventure_id"],
            "revision": identity["revision"],
            "content_sha256": identity["content_sha256"],
            "delivery_id": job_id,
            "delivery_attempt_id": attempt_id,
            "delivery_transition_id": transition_id,
            "expires_at": now + 300,
        }
        while len(self._audio_tokens) > MAX_MOBILE_AUDIO_TOKENS:
            oldest = min(
                self._audio_tokens,
                key=lambda key: self._audio_tokens[key]["expires_at"],
            )
            self._audio_tokens.pop(oldest, None)
        return token

    def complete_christmas_soundcheck_delivery(self, attempt):
        if (
            not isinstance(attempt, dict)
            or attempt.get("purpose") != "christmas_soundcheck"
            or attempt.get("status") != "playback_completed"
        ):
            error = MobileInterfaceError(
                "soundcheck_completion_unverified",
                "The soundcheck playback completion could not be verified.",
                status=409,
                next_action="Keep Christmas readiness disarmed and review the delivery report.",
            )
            self._record_christmas_soundcheck_report(
                "failed",
                adventure_id=attempt.get("adventure_id") if isinstance(attempt, dict) else None,
                revision=attempt.get("revision") if isinstance(attempt, dict) else None,
                transport=attempt.get("destination") if isinstance(attempt, dict) else None,
                attempt=attempt,
                failure=error,
            )
            raise error
        try:
            result = self.engine.mark_christmas_soundcheck_complete(
                attempt.get("adventure_id"),
                attempt.get("revision"),
                attempt.get("soundcheck_content_sha256"),
            )
        except (prepared_adventures.PreparedAdventureError, OSError, RuntimeError, ValueError) as error:
            self._record_christmas_soundcheck_report(
                "failed",
                adventure_id=attempt.get("adventure_id"),
                revision=attempt.get("revision"),
                transport=attempt.get("destination"),
                attempt=attempt,
                failure=error,
            )
            raise MobileInterfaceError(
                "soundcheck_readiness_not_saved",
                "Soundcheck completed, but readiness could not be saved for the selected revision.",
                status=503,
                next_action="The delivery remains recorded. Refresh readiness, verify the revision, and soundcheck again.",
            ) from error
        self._record_christmas_soundcheck_report(
            "completed",
            adventure_id=attempt.get("adventure_id"),
            revision=attempt.get("revision"),
            transport=attempt.get("destination"),
            attempt=attempt,
        )
        return result

    def record_christmas_soundcheck_delivery_outcome(self, attempt):
        if (
            isinstance(attempt, dict)
            and attempt.get("status") == "playback_completed"
        ):
            return self.complete_christmas_soundcheck_delivery(attempt)
        status = (
            attempt.get("status", "unknown")
            if isinstance(attempt, dict)
            else "unknown"
        )
        self._record_christmas_soundcheck_report(
            status,
            adventure_id=attempt.get("adventure_id") if isinstance(attempt, dict) else None,
            revision=attempt.get("revision") if isinstance(attempt, dict) else None,
            transport=attempt.get("destination") if isinstance(attempt, dict) else None,
            attempt=attempt,
            failure=MobileInterfaceError(
                "soundcheck_delivery_incomplete",
                "The generic operator soundcheck did not complete.",
                status=409,
                next_action=(
                    f"Review delivery status {status}, then refresh readiness and "
                    "explicitly start a new soundcheck if appropriate."
                ),
            ),
        )
        return {"status": status}

    def initiate_telephone_delivery(self, body):
        with self._silent_test_lock:
            return self._initiate_telephone_delivery(body)

    def _initiate_telephone_delivery(self, body, *, private_rehearsal=False):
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
            if private_rehearsal:
                self._require_state_version(
                    before_state, body.get("state_version")
                )
                self._check_transport(before_state)
                self.engine.start_private_christmas_rehearsal(
                    body.get("adventure_id"),
                    body.get("revision"),
                    output_wav=os.path.join(
                        self.engine.BASE_DIR, "mobile-delivery.wav"
                    ),
                    action_id=action_id,
                )
                result = {"status": "started"}
            else:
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
        if attempt.get("purpose") == "christmas_soundcheck":
            try:
                updated, changed = self.delivery_journal.cancel_dashboard(
                    job_id, attempt_id, attempt.get("transition_id")
                )
            except DeliveryConflict as error:
                raise MobileInterfaceError(
                    "soundcheck_cannot_be_cancelled",
                    "The soundcheck has advanced beyond its safe cancellation point.",
                    status=409,
                    next_action="Wait for the endpoint callback to reach a terminal status; do not redial.",
                ) from error
            self.record_christmas_soundcheck_delivery_outcome(updated)
            return {
                "status": updated["status"],
                "changed": changed,
                "delivery": self._safe_delivery(updated),
                "message": (
                    "Soundcheck was cancelled before playback."
                    if not updated.get("call_may_still_ring")
                    else "Soundcheck playback was cancelled, but an already-originated call may still ring."
                ),
            }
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
        if attempt.get("purpose") == "christmas_soundcheck":
            previous_status = attempt.get("status")
            attempt = self.delivery_journal.expire_soundcheck(
                job_id, attempt_id
            ) or attempt
            if (
                attempt.get("status") == "expired"
                and previous_status != "expired"
            ):
                self.record_christmas_soundcheck_delivery_outcome(attempt)
        elif attempt.get("purpose") == "special_ring_test":
            with self._silent_test_lock:
                previous_status = attempt.get("status")
                attempt = self.delivery_journal.expire_visual_delivery(
                    job_id, attempt_id
                ) or attempt
                if attempt.get("status") == "expired" and previous_status != "expired":
                    self._cancel_notification_expiry(job_id, attempt_id)
                    self._clear_mobile_notification(attempt)
        else:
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
        if attempt.get("purpose") == "christmas_soundcheck":
            return {
                "delivery": safe,
                "availability": self._destination_settings().get(
                    attempt.get("destination"), {}
                ).get("availability", "unknown"),
                "soundcheck": True,
            }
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
        christmas_readiness = state_info.get("christmas_readiness", {})
        christmas_checks = christmas_readiness.get("checks", {})
        lines.append("Christmas Eve readiness booleans:")
        for check_id in prepared_adventures.CHRISTMAS_CHECK_IDS:
            lines.append(
                f"  {check_id}: "
                f"{christmas_checks.get(check_id) is True if isinstance(christmas_checks, dict) else False}"
            )
        lines.append(
            f"  armed: {christmas_readiness.get('armed') is True}"
        )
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
            "Answers, future scenes, hidden story data, credentials, private profile data, "
            "and protected special-event content are excluded."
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
