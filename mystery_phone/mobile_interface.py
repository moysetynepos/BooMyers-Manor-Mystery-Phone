"""Authenticated-interface support for the prepared-adventure mobile player."""

import hashlib
import hmac
import json
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone

if __package__:
    from . import creative_resources, prepared_adventures, prepared_fixture
else:
    import creative_resources
    import prepared_adventures
    import prepared_fixture


APPLICATION_VERSION = "0.1.61"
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
        *,
        options=None,
        silent_test_lock=None,
        shared_asset_resolver=None,
    ):
        self.engine = engine
        self.options = options if options is not None else {}
        self.options.setdefault("silent_test_mode", False)
        self.shared_asset_resolver = shared_asset_resolver
        self._silent_test_lock = (
            silent_test_lock
            or self.options.get("_silent_test_lock")
            or threading.RLock()
        )
        self.root = Path(engine.BASE_DIR)
        self._lock = threading.RLock()
        self._import_lock = threading.Lock()
        self._audio_tokens = {}
        self._playback_events = []
        self._last_import = None
        self._last_operation_id = None
        self._last_failure = None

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
        store = self._store()
        return {
            "entries": store.history_ledger(),
            "summary": store.history_summary(),
        }

    def showrunner_brief(self):
        store = self._store()
        return {
            "brief": store.showrunner_brief(),
            "summary": store.history_summary(),
        }

    def save_history_feedback(self, body):
        required_fields = {"adventure_id", "revision", "rating"}
        allowed_fields = required_fields | {"player_note"}
        if (
            not isinstance(body, dict)
            or not required_fields.issubset(body)
            or not set(body).issubset(allowed_fields)
            or not isinstance(body.get("adventure_id"), str)
            or not ADVENTURE_ID_PATTERN.fullmatch(body["adventure_id"])
            or type(body.get("revision")) is not int
            or body["revision"] < 1
            or (
                body.get("rating") is not None
                and (
                    type(body["rating"]) is not int
                    or not 1 <= body["rating"] <= 5
                )
            )
            or (
                "player_note" in body
                and body.get("player_note") is not None
                and not isinstance(body["player_note"], str)
            )
        ):
            raise MobileInterfaceError(
                "invalid_history_feedback",
                "Feedback needs an existing story, an optional 1-to-5 rating, and a note of at most 240 characters.",
                next_action="Choose an ordinary story and use a rating from 1 to 5 or a shorter note.",
            )
        note_present = "player_note" in body
        note = (
            body["player_note"].strip()
            if note_present and body["player_note"] is not None
            else None
        )
        if note is not None and len(note) > 240:
            raise MobileInterfaceError(
                "invalid_history_feedback",
                "The player note must be 240 characters or fewer.",
                next_action="Shorten the note and save it again.",
            )
        try:
            entry = self._store().save_history_feedback(
                body["adventure_id"],
                body["revision"],
                body["rating"],
                note,
                preserve_player_note=not note_present,
            )
        except prepared_adventures.PreparedAdventureError as error:
            status = {
                "history_entry_not_found": 404,
                "invalid_history_feedback": 400,
                "special_history_feedback_forbidden": 409,
                "history_ledger_corrupt": 503,
            }.get(error.code, 503)
            raise MobileInterfaceError(
                error.code,
                str(error),
                status=status,
                next_action=error.next_action,
            ) from error
        return {"status": "saved", "entry": entry}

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
            if path and self.engine._validate_wav(path):
                return path
        path = self.engine._gameplay_recording_path(
            state.get("current_stage_recording_file")
        )
        if path and self.engine._validate_wav(path):
            return path
        return None

    def _register_audio(self, path, state):
        if not isinstance(path, str) or not self.engine._validate_wav(path):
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
                if not self.engine._validate_wav(path):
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
        fixture = self._silent_test_fixture()
        result = {
            "application_version": APPLICATION_VERSION,
            "system_status": "local gameplay available",
            "library": catalog["summary"],
            "local_playback": (
                "available" if catalog["summary"]["ready"] else "no ready recordings"
            ),
            "active_adventure": None,
            "state_version": self._state_version(state),
            "current_audio_url": None,
            "current_audio_status": "unavailable",
            "transport": "home_assistant",
            "silent_test_mode": self.options.get("silent_test_mode") is True,
            "silent_test_fixture_available": fixture is not None,
            "production_office": self.production_office(),
        }
        if fixture is not None:
            result["silent_test_fixture"] = {
                "adventure_id": SILENT_TEST_ADVENTURE_ID,
                "revision": fixture["revision"],
            }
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
            "event_kind": adventure.get("event_kind") if adventure else None,
            "theme_id": adventure.get("theme_id") if adventure else None,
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
            "ambience_repair_preview_endpoint": (
                "api/prepared-adventures/ambience-repair/preview"
            ),
            "ambience_repair_apply_endpoint": (
                "api/prepared-adventures/ambience-repair/apply"
            ),
            "ambience_repair_adventures": [
                {
                    "adventure_id": adventure["adventure_id"],
                    "revision": adventure["revision"],
                    "title": adventure["title"],
                }
                for adventure in self._store().public_adventures()
            ],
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
        self.options["silent_test_mode"] = body["enabled"]
        return {"status": "updated", "state": self.state()}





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
            path = output_path if self.engine._validate_wav(output_path) else path
        if not path:
            return None
        token = self._register_audio(os.fspath(path), state)
        return f"api/boomyers/audio/{token}" if token else None

    def act(self, body):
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
                fixture = self._silent_test_fixture()
                if (
                    action != "start"
                    or not fixture
                    or body.get("adventure_id") != SILENT_TEST_ADVENTURE_ID
                    or body.get("revision", fixture["revision"])
                    != fixture["revision"]
                ):
                    raise MobileInterfaceError(
                        "silent_test_fixture_required",
                        "Silent Test Mode can start only the verified deterministic fixture.",
                        status=409,
                        next_action="Open the verified non-spoiler fixture from The Control Room.",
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
        output_path = os.path.join(self.engine.BASE_DIR, "mobile-playback.wav")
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
                            "That keypad sequence is reserved for a player control and cannot be submitted as a puzzle answer.",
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
            "Player: Home Assistant visual player",
        ]
        if isinstance(adventure, dict) and adventure.get("adventure_id"):
            lines.extend([
                f"Adventure identity: {adventure['adventure_id']}@{adventure.get('revision', 'unknown')}",
                f"Gameplay state: {adventure.get('status', 'unknown')}",
                f"Remaining lives: {adventure.get('lives_left', 'unknown')}",
                f"Playback state: {state_info.get('current_audio_status', 'unknown')}",
            ])
        else:
            lines.append("Gameplay state: no ordinary prepared adventure is active")
        if self._last_failure:
            failure = self._last_failure
            lines.extend([
                "Most recent local operation failure:",
                f"  Stage: {failure['stage']}",
                f"  Condition: {failure['condition']}",
                f"  Error type: {failure['error_type']}",
                f"  Next action: {failure['next_action']}",
            ])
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
        lines.extend([
            f"Playback acknowledgements recorded: {len(self.playback_events())}",
            "Playback acknowledgements do not prove human listening.",
            "Answers, future scenes, hidden story data, credentials, and private profile data are excluded.",
            "",
        ])
        return "\n".join(lines)

    def record_report(self, failure=None):
        if failure is not None:
            code = getattr(failure, "code", "local_processing_failure")
            next_action = getattr(
                failure,
                "next_action",
                "Keep the saved adventure unchanged and export a support report.",
            )
            stage = getattr(failure, "stage", "mobile_action")
            self._last_failure = {
                "stage": (
                    stage
                    if isinstance(stage, str)
                    and re.fullmatch(r"[a-z0-9_]{1,64}", stage)
                    else "mobile_action"
                ),
                "condition": (
                    code
                    if isinstance(code, str)
                    and re.fullmatch(r"[a-z0-9_]{1,64}", code)
                    else "unknown_failure"
                ),
                "error_type": type(failure).__name__,
                "next_action": (
                    next_action[:240]
                    if isinstance(next_action, str)
                    else "Export the support report and review the saved gameplay state."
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
