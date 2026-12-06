"""Authenticated-interface support for the prepared-adventure mobile player."""

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone

if __package__:
    from . import creative_resources, prepared_adventures
    from .delivery import TERMINAL_STATES
else:
    import creative_resources
    import prepared_adventures
    from delivery import TERMINAL_STATES


APPLICATION_VERSION = "0.1.8"
MAX_IMPORTED_PACKAGES = 8
MAX_MOBILE_AUDIO_TOKENS = 32
MOBILE_AUDIO_TOKEN_SECONDS = 4 * 60 * 60
ACTION_ID_PATTERN = re.compile(r"[0-9a-f]{32}\Z")
ADVENTURE_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}\Z")


class MobileInterfaceError(ValueError):
    def __init__(self, code, message, *, status=400, next_action=None, details=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.next_action = next_action
        self.details = details or {}


class BooMyersApplication:
    """Expose spoiler-safe prepared content and shared-engine mobile actions."""

    def __init__(self, engine, delivery_journal=None):
        self.engine = engine
        self.delivery_journal = delivery_journal
        self.root = Path(engine.BASE_DIR)
        self._lock = threading.RLock()
        self._import_lock = threading.Lock()
        self._audio_tokens = {}
        self._playback_events = []
        self._last_import = None
        self._last_operation_id = None

    def _store(self):
        return self.engine._prepared_store()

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
        return {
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

    def cover(self, adventure_id, revision=None):
        return self._store().read_public_cover(adventure_id, revision)

    def _physical_attempt(self, state):
        if not isinstance(state, dict) or not self.delivery_journal:
            return None
        transition = state.get("pending_transition")
        if not isinstance(transition, dict):
            transition = state.get("last_transition")
        job_id = (
            transition.get("job_id", transition.get("notification_job_id"))
            if isinstance(transition, dict)
            else None
        )
        if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
            return None
        attempt = self.delivery_journal.get(job_id)
        if (
            isinstance(attempt, dict)
            and attempt.get("status") not in TERMINAL_STATES
        ):
            return attempt
        return None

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
        }
        while len(self._audio_tokens) > MAX_MOBILE_AUDIO_TOKENS:
            oldest = min(
                self._audio_tokens,
                key=lambda key: self._audio_tokens[key]["expires_at"],
            )
            self._audio_tokens.pop(oldest, None)
        return token

    def audio_for_token(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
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
                or state.get("prepared_adventure_id") != item.get("adventure_id")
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
        result = {
            "application_version": APPLICATION_VERSION,
            "system_status": "local gameplay available",
            "library": catalog["summary"],
            "local_playback": (
                "available" if catalog["summary"]["ready"] else "no ready recordings"
            ),
            "physical_telephone": {
                "available": False,
                "reason": (
                    "Mobile-initiated physical delivery is not implemented. "
                    "The existing callback route requires an Asterisk-originated "
                    "call and its correlated channel."
                ),
            },
            "active_adventure": None,
            "state_version": self._state_version(state),
            "current_audio_url": None,
            "current_audio_status": "unavailable",
            "transport": "mobile",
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
            "title": adventure["title"] if adventure else "Pinned adventure",
            "theme": adventure["theme_name"] if adventure else "Prepared adventure",
            "difficulty": adventure["difficulty"] if adventure else None,
            "status": game_status,
            "lives_left": state.get("lives_left"),
            "maximum_lives": state.get("max_lives"),
            "can_resume": game_status == "paused",
            "can_pause": game_status == "active",
            "can_end": game_status in {"active", "paused"},
            "pending_action": isinstance(state.get("pending_transition"), dict),
        }
        attempt = self._physical_attempt(state)
        if attempt:
            result["transport"] = "physical_in_flight"
            result["transport_status"] = attempt.get("status", "in progress")
            result["transport_message"] = (
                "The physical telephone has an in-flight delivery. Wait for its "
                "safe completion before switching to mobile."
            )
        audio_path = self._state_audio_path(state)
        if audio_path:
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

    def _check_transport(self, state):
        attempt = self._physical_attempt(state)
        if attempt:
            raise MobileInterfaceError(
                "physical_delivery_in_flight",
                "A physical telephone delivery is still in progress.",
                status=409,
                next_action=(
                    "Wait for the existing telephone attempt to finish safely, "
                    "then refresh before resuming on mobile."
                ),
                details={"transport_status": attempt.get("status", "in progress")},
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
        path = self._state_audio_path(state)
        if action in {"replay", "recap"}:
            path = output_path if self.engine._validate_asterisk_wav(output_path) else path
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
        output_path = os.path.join(self.engine.BASE_DIR, "mobile-delivery.wav")
        with self._lock:
            state = self.engine.load_state()
            was_committed = self.engine._mobile_action_was_committed(
                state, action_id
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
            self._check_transport(state)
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
                    required_active = action in {"hint", "replay", "recap", "pause"}
                    if required_active and not active:
                        raise MobileInterfaceError(
                            "adventure_paused",
                            "The adventure is paused.",
                            status=409,
                            next_action="Resume the adventure before using this control.",
                        )
                    if action == "resume" and active:
                        return {
                            "status": "unchanged",
                            "message": "The adventure is already active.",
                            "state": self.state(),
                            "audio_url": None,
                        }
                    code = {
                        "hint": "0101",
                        "replay": "0202",
                        "recap": "0303",
                        "pause": "0404",
                        "resume": "0505",
                        "end": "9999",
                    }.get(action)
                    if code is None:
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
            "recap": "The current local recap is ready.",
            "pause": "The adventure is paused safely.",
            "resume": "The adventure has resumed.",
            "end": "The adventure was deliberately abandoned.",
        }.get(action, "The local action completed.")

    def direct_dial(self, body):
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
                or len(content) > prepared_adventures.MAX_ARCHIVE_BYTES
            ):
                raise MobileInterfaceError(
                    "invalid_package_upload",
                    "One selected file is empty, oversized, or not a ZIP package.",
                    status=413,
                    next_action="Select a complete ZIP within the package size limit.",
                )
        total_size = sum(len(content) for _, content in uploads)
        if total_size > prepared_adventures.MAX_ARCHIVE_BYTES:
            raise MobileInterfaceError(
                "upload_batch_too_large",
                "The combined upload exceeds the 64 MiB request limit.",
                status=413,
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
            f"Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
            f"Local gameplay: {state_info.get('system_status', 'unknown')}",
            f"Prepared adventures ready: {state_info['library']['ready']}",
            f"Prepared adventures unplayed: {state_info['library']['unplayed']}",
            f"Local playback readiness: {state_info.get('local_playback', 'unknown')}",
            "Physical telephone: unavailable from browser; existing correlated route retained",
            f"Transport state: {state_info.get('transport', 'unknown')}",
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

    def record_report(self):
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
