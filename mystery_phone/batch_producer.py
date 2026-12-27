"""Reviewed authored-script batch production with explicit provider safeguards."""

import copy
from array import array
from datetime import date, datetime, timezone
import difflib
import hashlib
import hmac
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave
import zipfile

if __package__:
    from . import (
        audio_collections,
        audio_library,
        audio_mixer,
        history_ledger,
        prepared_adventures,
    )
    from .provider_audio import (
        AudioProviderClient,
        BillingUncertainTimeoutError,
        ElevenLabsSfxProvider,
        GeminiAudioProvider,
        LYRIA_MODELS,
        MockAudioProvider,
        ProviderAudioError,
        render_tts_prompt,
        TTS_MODELS,
    )
else:
    import audio_collections
    import audio_library
    import audio_mixer
    import history_ledger
    import prepared_adventures
    from provider_audio import (
        AudioProviderClient,
        BillingUncertainTimeoutError,
        ElevenLabsSfxProvider,
        GeminiAudioProvider,
        LYRIA_MODELS,
        MockAudioProvider,
        ProviderAudioError,
        render_tts_prompt,
        TTS_MODELS,
    )


MIN_FREE_DISK_BYTES = 2 * 1024**3
MAX_PROVIDER_REQUESTS = 10000
MAX_VOICE_PHRASES_PER_BATCH = 40
MAX_SOUND_EFFECTS_PER_BATCH = 40
MAX_SOUND_EFFECT_BATCH_BYTES = 256 * 1024
DEFAULT_TTS_REQUEST_INTERVAL_SECONDS = 6.5
MIN_GLOBAL_TTS_INTERVAL_SECONDS = 1.5
TTS_PACING_CHECK_INTERVAL_SECONDS = 0.25
DEFAULT_CHARACTER_TTS_MODEL = "gemini-3.8-flash-tts"
DEFAULT_OPERATOR_TTS_MODEL = "gemini-3.8-flash-tts"
MAX_OPERATOR_AUDITION_REQUESTS = 6
OPERATOR_AUDITION_PHRASES = (
    ("opening_greeting", "Good evening. BooMyers Manor speaking. How may I connect your call?"),
    ("calm_hint", "Take your time, please. The clue is often nearer than it first appears."),
    ("stage_connection", "I am putting you through now. Please hold the line."),
)
TTS_PRICE_PER_MILLION_TEXT_TOKENS = 0.50
TTS_PRICE_PER_MILLION_AUDIO_TOKENS = 9.00
TTS_PRICING_SOURCE = "https://cloud.google.com/text-to-speech/pricing"
DEFAULT_OPERATOR_PERFORMANCE_DIRECTION = (
    "Authentic 1930s/1940s British GPO switchboard Received Pronunciation; "
    "warm, composed, crisp diction, with a polite vintage switchboard cadence."
)
MAX_PERFORMANCE_DIRECTION_CHARS = 2000
MAX_SCENE_DIRECTION_CHARS = 1000
VOICE_REUSE_MODES = {
    "pre_recorded_only",
    "mix",
    "newly_created_only",
}
PHRASE_BATCH_TERMINAL_STATES = {
    "completed",
    "needs_review",
    "failed",
    "billing_uncertain",
    "rate_limited",
    "cancelled",
}
MAX_EVENTS = 512
MAX_SCRIPT_TURNS = 128
DEFAULT_MULTI_SPEAKER_TURN_CAP = 4
MAX_MULTI_SPEAKER_TURN_CAP = 6
MAX_MULTI_SPEAKER_TEXT_CHARS = 1800
MAX_MULTI_SPEAKER_PAYLOAD_CHARS = 6500
MAX_MUSIC_CUES = 32
SFX_ANCHORS = audio_mixer.SFX_ANCHORS
MAX_SFX_CUES = audio_mixer.MAX_AUTHORED_CUES - len(SFX_ANCHORS)
TERMINAL_STATES = {
    "completed",
    "needs_review",
    "failed",
    "billing_uncertain",
    "cancelled",
}
CONTINUABLE_STOP_REASON_CODES = frozenset({
    "provider_timeout",
    "connection_lost",
    "server_error",
    "provider_connection_failed",
    "provider_error",
    "invalid_audio",
    "request_limit_reached",
    "request_rejected",
})
CHRISTMAS_MUSIC_THEMES = {
    "save_santa",
    "christmas_murder_mystery",
    "christmas_ghost_story",
}
CHRISTMAS_SECRET_GUARD = (
    "christmas eve 2026",
    "december 24 2026",
    "secret christmas eve",
    "save santa plot",
)
WINTER_MUSIC_GUIDANCE = (
    "Favor original warm piano and strings with restrained sleigh bells, "
    "celesta or glockenspiel and nostalgic Christmas-film orchestration; "
    "avoid panpipe leads and do not reference any story, plot, character, or answer."
)
MUSIC_DURATION_RANGES = {
    "opening_signature": (3.0, 8.0),
    "transition": (1.0, 4.0),
    "motif": (1.0, 4.0),
    "sting": (1.0, 4.0),
    "underscore": (1.0, 360.0),
    "success_closing": (5.0, 12.0),
    "failure_closing": (3.0, 10.0),
}
_WORKER_GUARD = threading.Lock()


def _without_operator_direction(direction, role):
    direction = direction.strip()
    if role == "operator":
        return direction
    if direction.startswith(DEFAULT_OPERATOR_PERFORMANCE_DIRECTION):
        return direction[len(DEFAULT_OPERATOR_PERFORMANCE_DIRECTION):].lstrip(
            " \t\r\n;,.:"
        )
    return direction


def _turn_tts_direction(turn):
    base_direction = turn.get("performance_direction", "")
    scene_direction = turn.get("direction", "")
    if not scene_direction:
        return base_direction
    scene_section = f"Scene / Line Delivery:\n{scene_direction}"
    return (
        f"{base_direction}\n\n{scene_section}"
        if base_direction
        else scene_section
    )


def _multi_speech_cache_key(turns, model):
    speaker_voices = {}
    ordered_turns = []
    for turn in turns:
        speaker_id = turn["speaker_id"]
        speaker_voices.setdefault(speaker_id, turn["voice_id"])
        ordered_turns.append({
            "speaker_id": speaker_id,
            "voice_effect": turn.get("voice_effect", "none"),
            "text": turn["text"],
            "style": render_tts_prompt(
                turn["text"],
                _turn_tts_direction(turn),
            )["style"],
        })
    return _sha256(_canonical_json({
        "kind": "multi_speaker_v1",
        "tts_model": model,
        "speaker_voice_map": list(speaker_voices.items()),
        "turns": ordered_turns,
    }))


def _merge_review_dismissals(path, job):
    dismissed_values = job.get("dismissed_review_asset_ids", [])
    if not isinstance(dismissed_values, list) or any(
        not isinstance(asset_id, str)
        or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
        for asset_id in dismissed_values
    ):
        raise BatchProductionError(
            "review_queue_checkpoint_invalid",
            "The review-queue dismissal list is invalid.",
            stage="review_queue",
        )
    dismissed = set(dismissed_values)
    if path.exists():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise BatchProductionError(
                "review_queue_checkpoint_invalid",
                "The saved review-queue state could not be verified.",
                stage="review_queue",
                next_action=(
                    "Keep The Sound Archive unchanged, download the Support "
                    "Report, and restore the saved batch checkpoint before "
                    "reviewing these recordings."
                ),
            ) from None
        if not isinstance(current, dict) or current.get("job_id") != job.get("job_id"):
            raise BatchProductionError(
                "review_queue_checkpoint_invalid",
                "The saved review-queue state does not match this batch.",
                stage="review_queue",
            )
        current_dismissed = current.get("dismissed_review_asset_ids", [])
        if not isinstance(current_dismissed, list) or any(
            not isinstance(asset_id, str)
            or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
            for asset_id in current_dismissed
        ):
            raise BatchProductionError(
                "review_queue_checkpoint_invalid",
                "The saved review-queue dismissal list is invalid.",
                stage="review_queue",
            )
        dismissed.update(current_dismissed)
    if any(
        not isinstance(asset_id, str)
        or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
        for asset_id in dismissed
    ):
        raise BatchProductionError(
            "review_queue_checkpoint_invalid",
            "The review-queue dismissal list contains an invalid recording ID.",
            stage="review_queue",
        )
    job["dismissed_review_asset_ids"] = sorted(dismissed)


def _batch_next_action(code):
    if code in {"provider_execution_disabled", "provider_unavailable"}:
        return (
            "In Home Assistant, open the BooMyers add-on Configuration and check "
            "Audio production and Batch audio execution. Confirm the provider key "
            "is configured, save, and restart the add-on."
        )
    if code in {"spend_approval_required", "audition_confirmation_required"}:
        return (
            "Review the request count, select the explicit paid-spend confirmation, "
            "and start only if you approve the cost."
        )
    if code in {"rate_limited", "provider_rate_limited"}:
        return (
            "Google AI Studio daily limits reset at 8:00 AM UK time / midnight "
            "Pacific Time. Resume the saved plan after then; completed clips stay "
            "cached and reuse costs £0.00."
        )
    if code in {
        "offline_asset_missing",
        "essential_music_missing",
        "essential_ambience_missing",
        "sound_archive_asset_missing",
    }:
        return (
            "Open the Sound Archive, refresh the recording, and enable a valid "
            "approved asset or choose a replacement before creating a new plan."
        )
    if code in {
        "active_adventure_conflict",
        "adventure_in_progress",
        "paused_adventure_conflict",
        "pending_action_recovery_failed",
    }:
        return (
            "Keep the saved adventure unchanged. Use Resume or Replay Scene when "
            "available; download the Support Report if recovery is still blocked."
        )
    if code.endswith("_invalid") or code.endswith("_missing"):
        return (
            "Correct the field or rule shown here, then create a fresh network-free "
            "plan. Validation must pass before a plan can be created."
        )
    return (
        "Keep saved work unchanged. Correct the field or rule shown here before "
        "retrying; validation must pass before a plan can be created."
    )


def _batch_error_field(code):
    if code.startswith(("audio_script", "event_script", "event_speaker", "event_text")):
        return "production.audio_script.events"
    if code == "tts_model_invalid":
        return "production.character_tts_model or production.operator_tts_model"
    if code.startswith(("music_cue", "music_timing", "music_model", "music_prompt")):
        return "production.music_cues"
    if code.startswith(("essential_music",)):
        return "production.music_cues"
    if code.startswith(("ambience", "essential_ambience")):
        return "production.ambience"
    if code.startswith("sfx_anchor"):
        return "production.sfx_anchors"
    if code.startswith(("sfx_cue", "inline_sfx")):
        return "production.sfx_cues"
    if code.startswith(("phrase_slots", "phrase_slot")):
        return "production.phrase_slots"
    if code == "voice_reuse_mode_invalid":
        return "production.voice_reuse_mode"
    if code in {"character_direction_invalid", "character_invalid", "operator_voice_invalid", "operator_identity_invalid", "kore_role_restricted"}:
        return "adventure.characters"
    if code == "production_script_invalid":
        return "production"
    return None


class BatchProductionError(ValueError):
    """A safe, actionable authored-script production error."""

    def __init__(
        self,
        code,
        message,
        *,
        stage="validation",
        details=None,
        next_action=None,
    ):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.details = dict(details or {})
        if not self.details.get("field"):
            field = _batch_error_field(code)
            if field:
                self.details["field"] = field
        self.next_action = next_action or _batch_next_action(code)


def _canonical_json(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _music_max_duration(duration):
    return duration + max(2.0, duration * 0.1)


def _music_cache_reference(descriptor, cue, cue_index):
    cache_ref = cue.get("music_cache")
    if isinstance(cache_ref, dict):
        return cache_ref
    cache_by_cue = descriptor.get("music_cache_by_cue")
    cache_ref = (
        cache_by_cue.get(str(cue_index))
        if isinstance(cache_by_cue, dict)
        else None
    )
    return cache_ref if isinstance(cache_ref, dict) else None


def _plan_descriptor_matches_hash(descriptor, plan_hash):
    if not isinstance(descriptor, dict):
        return False
    embedded_hash = descriptor.get("plan_hash")
    if embedded_hash is None:
        return _sha256(_canonical_json(descriptor)) == plan_hash
    payload = {
        key: value
        for key, value in descriptor.items()
        if key != "plan_hash"
    }
    return (
        embedded_hash == plan_hash
        and _sha256(_canonical_json(payload)) == plan_hash
    )


def _atomic_replace(source, destination):
    if os.name != "nt":
        os.replace(source, destination)
        return
    delay_seconds = 0.05
    for attempt in range(6):
        try:
            os.replace(source, destination)
            return
        except PermissionError as error:
            if (
                getattr(error, "winerror", None) not in {5, 32, 33}
                or attempt == 5
            ):
                raise
            time.sleep(delay_seconds)
            delay_seconds *= 2


def _atomic_write(path, content, *, mode=0o600):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}-",
        suffix=".pending",
        dir=path.parent,
    )
    try:
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        if os.name == "posix":
            os.chmod(temporary_name, mode)
        _atomic_replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def _atomic_write_verified(path, content, validator, *, mode=0o600):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}-",
        suffix=".pending",
        dir=path.parent,
    )
    try:
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        if os.name == "posix":
            os.chmod(temporary_name, mode)
        if not validator(Path(temporary_name)):
            raise ValueError("Temporary audio failed on-disk verification.")
        _atomic_replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def _valid_non_silent_wav_file(
    path,
    *,
    min_duration=0.05,
    max_duration=None,
    sample_rate=None,
    channels=None,
):
    try:
        source = io.BytesIO(path) if isinstance(path, bytes) else os.fspath(path)
        with wave.open(source, "rb") as wav_file:
            source_channels = wav_file.getnchannels()
            source_width = wav_file.getsampwidth()
            source_rate = wav_file.getframerate()
            frame_count = wav_file.getnframes()
            duration = frame_count / source_rate if source_rate > 0 else 0.0
            if (
                wav_file.getcomptype() != "NONE"
                or source_channels not in {1, 2}
                or (channels is not None and source_channels != channels)
                or source_width != 2
                or not 8000 <= source_rate <= 96000
                or (sample_rate is not None and source_rate != sample_rate)
                or frame_count <= 0
                or duration <= min_duration
                or (
                    max_duration is not None
                    and duration > max_duration
                )
            ):
                return False
            remaining = frame_count
            sample_count = 0
            square_total = 0
            peak = 0
            while remaining:
                chunk_frames = min(remaining, 8192)
                raw = wav_file.readframes(chunk_frames)
                if len(raw) != chunk_frames * source_channels * source_width:
                    return False
                samples = array("h")
                samples.frombytes(raw)
                if sys.byteorder != "little":
                    samples.byteswap()
                if not samples:
                    return False
                peak = max(peak, abs(min(samples)), abs(max(samples)))
                sumprod = getattr(math, "sumprod", None)
                square_total += (
                    sumprod(samples, samples)
                    if callable(sumprod)
                    else sum(sample * sample for sample in samples)
                )
                sample_count += len(samples)
                remaining -= chunk_frames
            rms = math.sqrt(square_total / sample_count) if sample_count else 0.0
            return peak > 1 and rms > 1.0
    except (OSError, EOFError, ZeroDivisionError, wave.Error):
        return False


def _read_source(value):
    if isinstance(value, dict):
        return copy.deepcopy(value)
    if not isinstance(value, (str, os.PathLike)) or (
        isinstance(value, str) and not value.strip()
    ):
        raise BatchProductionError(
            "authored_source_empty",
            "The authored adventure source is empty or missing.",
        )
    path = Path(value)
    try:
        content = path.read_bytes()
    except OSError:
        raise BatchProductionError(
            "authored_source_unreadable",
            "The authored adventure source could not be read.",
        ) from None
    if not content.strip():
        raise BatchProductionError(
            "authored_source_empty",
            "The authored adventure source is empty.",
        )
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BatchProductionError(
            "authored_source_encoding_invalid",
            "The authored adventure source is not valid UTF-8.",
        ) from None
    try:
        result = json.loads(text)
    except json.JSONDecodeError as error:
        raise BatchProductionError(
            "authored_source_json_invalid",
            "The authored adventure source contains invalid JSON at "
            f"line {error.lineno}, column {error.colno}.",
        ) from None
    if not isinstance(result, dict):
        raise BatchProductionError(
            "authored_source_invalid",
            "The authored adventure source must be a JSON object.",
        )
    return result


def _safe_prompt(prompt, answers, *, seasonal_music=False):
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
        raise BatchProductionError(
            "music_prompt_invalid",
            "A music direction is empty or exceeds the supported length.",
        )
    lowered = prompt.casefold()
    if any(term in lowered for term in CHRISTMAS_SECRET_GUARD):
        raise BatchProductionError(
            "special_prompt_blocked",
            "Christmas Eve 2026 story or other guarded special-event material is not permitted.",
        )
    if any(answer and answer in prompt for answer in answers):
        raise BatchProductionError(
            "music_prompt_contains_answer",
            "A music direction contains puzzle-answer material and was blocked.",
        )
    allowed_negation = re_sub_nonimitation(prompt)
    if re_contains_protected_imitation(allowed_negation):
        raise BatchProductionError(
            "music_prompt_imitation_blocked",
            "A music direction must describe original sound without naming protected works.",
        )
    if re.search(r"\bpanpipes?\b", lowered) and not re.search(
        r"\b(?:no|without|avoid|exclude|never|do not use)\s+(?:any\s+)?panpipes?\b",
        lowered,
    ):
        raise BatchProductionError(
            "panpipe_lead_blocked",
            "Panpipe leads are not permitted in authored music directions.",
        )
    result = prompt.strip()
    if seasonal_music and WINTER_MUSIC_GUIDANCE.casefold() not in lowered:
        result = f"{result} {WINTER_MUSIC_GUIDANCE}"
    if len(result) > 4000:
        raise BatchProductionError(
            "music_prompt_invalid",
            "The guarded music direction exceeds the supported length.",
        )
    return result


def re_sub_nonimitation(value):
    return re.sub(
        r"\b(?:do not|don't|never)\s+(?:imitate|copy)\b",
        "",
        value,
        flags=re.IGNORECASE,
    )


def re_contains_protected_imitation(value):
    import re

    return re.search(
        r"\b(?:imitate|copy|sound like|in the style of)\b",
        value,
        re.IGNORECASE,
    ) is not None


def _validated_voice_effect(value, field):
    if not isinstance(value, str) or value not in audio_mixer.VOICE_EFFECTS:
        raise BatchProductionError(
            "voice_effect_invalid",
            (
                f"{field} must be one of: "
                f"{', '.join(audio_mixer.VOICE_EFFECTS)}."
            ),
            details={"field": field},
        )
    return value


def _character_table(adventure):
    characters = adventure.get("characters")
    if not isinstance(characters, list) or not characters:
        raise BatchProductionError(
            "characters_missing",
            "The authored script must identify its speaking characters.",
        )
    case = adventure.get("case", {})
    direction_entries = case.get("character_voice_directions")
    if direction_entries is not None and not isinstance(direction_entries, list):
        raise BatchProductionError(
            "character_direction_invalid",
            "Per-character voice directions must be a list.",
        )
    directions = {}
    for entry in direction_entries or []:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("direction"), str)
            and len(entry["direction"].strip()) > MAX_PERFORMANCE_DIRECTION_CHARS
        ):
            raise BatchProductionError(
                "character_direction_invalid",
                (
                    "A per-character voice direction may contain no more "
                    f"than {MAX_PERFORMANCE_DIRECTION_CHARS:,} characters."
                ),
            )
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("speaker"), str)
            or not entry["speaker"].strip()
            or not isinstance(entry.get("direction"), str)
            or not entry["direction"].strip()
            or len(entry["direction"].strip()) > MAX_PERFORMANCE_DIRECTION_CHARS
        ):
            raise BatchProductionError(
                "character_direction_invalid",
                "A per-character voice direction is invalid.",
            )
        if "voice_effect" in entry:
            _validated_voice_effect(
                entry["voice_effect"],
                "case.character_voice_directions.voice_effect",
            )
        if "tts_model" in entry and entry["tts_model"] not in TTS_MODELS:
            raise BatchProductionError(
                "tts_model_invalid",
                "Choose one of the two supported 3.8 speech models.",
                details={"field": "case.character_voice_directions.tts_model"},
            )
        key = re.sub(r"[^a-z0-9]+", "", entry["speaker"].casefold())
        if key in directions:
            raise BatchProductionError(
                "character_direction_invalid",
                "A speaker has more than one per-character voice direction.",
            )
        directions[key] = entry
    table = {}
    operators = []
    matched_directions = set()
    for character in characters:
        if not isinstance(character, dict):
            raise BatchProductionError(
                "character_invalid",
                "A character record is invalid.",
            )
        character = copy.deepcopy(character)
        character_id = character.get("id")
        if "voice_effect" in character:
            _validated_voice_effect(
                character["voice_effect"],
                f"characters.{character_id or 'unknown'}.voice_effect",
            )
        name = character.get("name", character.get("id", ""))
        keys = {
            re.sub(r"[^a-z0-9]+", "", str(value).casefold())
            for value in (character.get("id", ""), name)
        }
        matched_direction = next((key for key in keys if key in directions), None)
        direction_entry = directions.get(matched_direction)
        if direction_entry is not None:
            matched_directions.add(matched_direction)
            character["performance_direction"] = direction_entry["direction"]
            supplied_voice = direction_entry.get(
                "voice_id",
                direction_entry.get("voice"),
            )
            if supplied_voice is not None:
                character["voice_id"] = supplied_voice
            if "voice_effect" in direction_entry:
                character["voice_effect"] = direction_entry["voice_effect"]
            if "tts_model" in direction_entry:
                character["tts_model"] = direction_entry["tts_model"]
        role = character.get("role")
        raw_performance_direction = character.get("performance_direction")
        if (
            isinstance(raw_performance_direction, str)
            and len(raw_performance_direction) > MAX_PERFORMANCE_DIRECTION_CHARS
        ):
            raise BatchProductionError(
                "character_direction_invalid",
                (
                    "A character performance direction may contain no more "
                    f"than {MAX_PERFORMANCE_DIRECTION_CHARS:,} characters."
                ),
            )
        if role != "operator" and isinstance(
            character.get("performance_direction"), str
        ):
            character["performance_direction"] = _without_operator_direction(
                character["performance_direction"],
                role,
            )
        voice = character.get("voice_id")
        if (
            not isinstance(character_id, str)
            or not character_id
            or character_id in table
            or role not in {"operator", "narrator", "character"}
            or not isinstance(voice, str)
            or not voice.strip()
            or len(voice) > 120
            or not isinstance(character.get("performance_direction"), str)
            or len(character.get("performance_direction", ""))
            > MAX_PERFORMANCE_DIRECTION_CHARS
        ):
            raise BatchProductionError(
                "character_invalid",
                "Every speaker needs a unique identity, voice, role, and direction.",
            )
        if role == "operator":
            operators.append(character)
            if voice != "Kore":
                raise BatchProductionError(
                    "operator_voice_invalid",
                    "The Operator must use Kore.",
                )
        elif voice == "Kore":
            raise BatchProductionError(
                "kore_role_restricted",
                "Kore is reserved exclusively for the Operator role.",
            )
        table[character_id] = character
    if set(directions) - matched_directions:
        raise BatchProductionError(
            "character_direction_invalid",
            "A per-character voice direction refers to an unknown speaker.",
        )
    if len(operators) != 1:
        raise BatchProductionError(
            "operator_identity_invalid",
            "The authored script must identify exactly one Operator.",
        )
    return table, operators[0]


def _case_script(adventure, production, required_events):
    case = adventure["case"]
    characters, operator = _character_table(adventure)
    non_operators = [
        character for character in characters.values()
        if character["role"] != "operator"
    ]
    default_caller = non_operators[0] if non_operators else operator
    stages = case.get("stages", [])
    custom = production.get("event_scripts", {})
    if not isinstance(custom, dict):
        raise BatchProductionError(
            "event_script_invalid",
            "production.event_scripts must be an object keyed by supported playback event IDs.",
            details={"field": "production.event_scripts"},
        )
    unsupported_events = sorted(set(custom) - set(required_events))
    if unsupported_events:
        event_id = unsupported_events[0]
        raise BatchProductionError(
            "event_script_invalid",
            (
                "production.event_scripts contains an unsupported playback "
                f"event ID {event_id!r}."
            ),
            details={
                "field": f"production.event_scripts.{event_id}",
                "event_id": event_id,
            },
        )
    script_field_by_event = {
        event_id: f"production.event_scripts.{event_id}"
        for event_id in custom
    }
    audio_script = production.get("audio_script")
    if audio_script is not None:
        schema_version = (
            audio_script.get("schema_version", 1)
            if isinstance(audio_script, dict)
            else None
        )
        if not isinstance(audio_script, dict):
            raise BatchProductionError(
                "audio_script_invalid",
                "production.audio_script must be a JSON object.",
                details={"field": "production.audio_script"},
            )
        unknown_audio_fields = set(audio_script) - {"schema_version", "events"}
        if unknown_audio_fields:
            field = f"production.audio_script.{sorted(unknown_audio_fields)[0]}"
            raise BatchProductionError(
                "audio_script_invalid",
                f"{field} is not a supported audio-script field.",
                details={"field": field},
            )
        if type(schema_version) is not int or schema_version != 1:
            raise BatchProductionError(
                "audio_script_invalid",
                "production.audio_script.schema_version must be integer 1.",
                details={"field": "production.audio_script.schema_version"},
            )
        audio_events = audio_script.get("events")
        if not isinstance(audio_events, dict):
            raise BatchProductionError(
                "audio_script_invalid",
                "production.audio_script.events must be an object keyed by playback event IDs.",
                details={"field": "production.audio_script.events"},
            )
        unsupported_audio_events = sorted(set(audio_events) - set(required_events))
        if unsupported_audio_events:
            event_id = unsupported_audio_events[0]
            raise BatchProductionError(
                "audio_script_invalid",
                (
                    "production.audio_script.events contains unsupported "
                    f"event ID {event_id!r}."
                ),
                details={
                    "field": f"production.audio_script.events.{event_id}",
                    "event_id": event_id,
                },
            )
        duplicate_events = sorted(set(custom) & set(audio_events))
        if duplicate_events:
            event_id = duplicate_events[0]
            raise BatchProductionError(
                "audio_script_invalid",
                (
                    "Playback event ID "
                    f"{event_id!r} is authored in both production.event_scripts "
                    "and production.audio_script.events."
                ),
                details={
                    "field": f"production.audio_script.events.{event_id}",
                    "event_id": event_id,
                },
            )
        custom = {**custom, **audio_events}
        script_field_by_event.update({
            event_id: f"production.audio_script.events.{event_id}"
            for event_id in audio_events
        })

    def turn(
        speaker,
        text,
        *,
        field="authored dialogue",
        voice_effect=None,
        tts_model=None,
        direction="",
    ):
        if isinstance(speaker, str):
            matches = [
                character for character in characters.values()
                if character["id"] == speaker or character["name"] == speaker
            ]
            speaker = matches[0] if matches else None
        if not isinstance(speaker, dict) or speaker.get("id") not in characters:
            raise BatchProductionError(
                "event_speaker_invalid",
                f"{field}.speaker refers to an unknown character.",
                details={"field": f"{field}.speaker"},
            )
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise BatchProductionError(
                "event_text_invalid",
                f"{field}.text must contain 1 to 4000 characters.",
                details={"field": f"{field}.text"},
            )
        if (
            not isinstance(direction, str)
            or len(direction.strip()) > MAX_SCENE_DIRECTION_CHARS
        ):
            raise BatchProductionError(
                "event_direction_invalid",
                (
                    f"{field}.direction must contain no more than "
                    f"{MAX_SCENE_DIRECTION_CHARS} characters."
                ),
                details={"field": f"{field}.direction"},
            )
        selected_voice_effect = (
            speaker.get("voice_effect", "none")
            if voice_effect is None
            else voice_effect
        )
        selected_tts_model = (
            speaker.get("tts_model")
            if tts_model is None
            else tts_model
        )
        if selected_tts_model is not None and selected_tts_model not in TTS_MODELS:
            raise BatchProductionError(
                "tts_model_invalid",
                "Choose one of the two supported 3.8 speech models.",
                details={"field": f"{field}.tts_model"},
            )
        result = {
            "speaker_id": speaker["id"],
            "role": speaker["role"],
            "voice_id": speaker["voice_id"],
            "performance_direction": speaker["performance_direction"],
            "voice_effect": selected_voice_effect,
            "text": text.strip(),
        }
        if selected_tts_model is not None:
            result["tts_model"] = selected_tts_model
        if direction.strip():
            result["direction"] = direction.strip()
        return result

    def inline_sfx(item):
        allowed = {
            "type",
            "asset_id",
            "revision",
            "gain_db",
            "overlap_mode",
            "pause_before_ms",
            "pause_after_ms",
            "essential",
            "duck_db",
        }
        asset_id = item.get("asset_id")
        revision = item.get("revision")
        gain = item.get("gain_db", -10.0)
        mode = item.get("overlap_mode", "insert_beat")
        pause_before = item.get("pause_before_ms", 0)
        pause_after = item.get("pause_after_ms", 0)
        essential = item.get("essential", False)
        duck = item.get("duck_db", -8.0)
        if (
            set(item) - allowed
            or not isinstance(asset_id, str)
            or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
            or type(revision) is not int
            or revision < 1
            or isinstance(gain, bool)
            or not isinstance(gain, (int, float))
            or not math.isfinite(gain)
            or not -60 <= gain <= 24
            or not isinstance(mode, str)
            or mode not in {"insert_beat", "under_next_turn"}
            or type(pause_before) is not int
            or not 0 <= pause_before <= 5000
            or type(pause_after) is not int
            or not 0 <= pause_after <= 5000
            or type(essential) is not bool
            or isinstance(duck, bool)
            or not isinstance(duck, (int, float))
            or not math.isfinite(duck)
            or not -24 <= duck <= 0
        ):
            raise BatchProductionError(
                "inline_sfx_invalid",
                "An inline sound-effect beat has an invalid asset, revision, timing, gain, or overlap mode.",
            )
        return {
            "type": "sfx",
            "asset_id": asset_id,
            "revision": revision,
            "gain_db": float(gain),
            "overlap_mode": mode,
            "pause_before_ms": pause_before,
            "pause_after_ms": pause_after,
            "essential": essential,
            "duck_db": float(duck),
        }

    def stage_lines(stage, caller_line, field):
        dialogue_turns = stage.get("dialogue_turns")
        if isinstance(dialogue_turns, list) and dialogue_turns:
            return [
                turn(
                    item["speaker"],
                    item["text"],
                    field=f"{field}.dialogue_turns[{index}]",
                )
                for index, item in enumerate(dialogue_turns)
            ]
        caller_speech = stage.get("caller_speech")
        if not isinstance(caller_speech, str) or not caller_speech.strip():
            raise BatchProductionError(
                "stage_dialogue_missing",
                f"{field}.caller_speech must contain caller dialogue.",
                details={"field": f"{field}.caller_speech"},
            )
        return [turn(caller_line, caller_speech, field=f"{field}.caller_speech")]

    first_stage = stages[0]
    scripts = {}
    for event_id in required_events:
        if event_id in custom:
            custom_turns = custom[event_id]
            event_field = script_field_by_event.get(
                event_id,
                f"production.audio_script.events.{event_id}",
            )
            if not isinstance(custom_turns, list) or not 1 <= len(custom_turns) <= MAX_SCRIPT_TURNS:
                raise BatchProductionError(
                    "event_script_invalid",
                    f"{event_field} requires between 1 and 128 dialogue turns.",
                    details={"field": event_field, "event_id": event_id},
                )
            scripts[event_id] = []
            for turn_index, item in enumerate(custom_turns):
                turn_field = f"{event_field}[{turn_index}]"
                if not isinstance(item, dict):
                    raise BatchProductionError(
                        "event_script_invalid",
                        f"{turn_field} must be a dialogue turn or inline sound effect.",
                        details={
                            "field": turn_field,
                            "event_id": event_id,
                            "turn_index": turn_index,
                        },
                    )
                if item.get("type") == "sfx":
                    try:
                        scripts[event_id].append(inline_sfx(item))
                    except BatchProductionError as error:
                        raise BatchProductionError(
                            error.code,
                            f"{turn_field}: {error}",
                            stage=error.stage,
                            details={
                                "field": turn_field,
                                "event_id": event_id,
                                "turn_index": turn_index,
                            },
                            next_action=error.next_action,
                        ) from error
                elif (
                    {"speaker", "text"}.issubset(item)
                    and set(item)
                    <= {
                        "speaker",
                        "text",
                        "voice_effect",
                        "direction",
                        "tts_model",
                    }
                ):
                    if (
                        "tts_model" in item
                        and (
                            not isinstance(item["tts_model"], str)
                            or item["tts_model"] not in TTS_MODELS
                        )
                    ):
                        raise BatchProductionError(
                            "tts_model_invalid",
                            "Choose one of the two supported 3.8 speech models.",
                            details={"field": f"{turn_field}.tts_model"},
                        )
                    voice_effect = None
                    if "voice_effect" in item:
                        voice_effect = _validated_voice_effect(
                            item["voice_effect"],
                            f"{turn_field}.voice_effect",
                        )
                    scripts[event_id].append(
                        turn(
                            item.get("speaker"),
                            item.get("text"),
                            field=turn_field,
                            voice_effect=voice_effect,
                            tts_model=item.get("tts_model"),
                            direction=item.get("direction", ""),
                        )
                    )
                else:
                    raise BatchProductionError(
                        "event_script_invalid",
                        f"{turn_field} must contain exactly speaker and text, or valid inline SFX fields.",
                        details={
                            "field": turn_field,
                            "event_id": event_id,
                            "turn_index": turn_index,
                        },
                    )
            if len(scripts[event_id]) != len(custom_turns):
                raise BatchProductionError(
                    "event_script_invalid",
                    f"{event_field} contains an invalid authored turn.",
                    details={"field": event_field, "event_id": event_id},
                )
            continue
        operator_line = operator
        caller_line = default_caller
        lines = []
        if event_id == "opening":
            lines = [turn(operator_line, case["operator_intro"])]
        elif event_id == "directory":
            summary = case.get("case_summary") or case["case_title"]
            lines = [turn(operator_line, f"The directory describes this case: {summary}")]
        elif event_id == "pause":
            lines = [turn(operator_line, "Your case is safely paused. You may resume when ready.")]
        elif event_id == "ending:success":
            lines = [
                turn(operator_line, case["victory_operator"]),
                turn(caller_line, case["victory_caller"]),
            ]
        elif event_id.startswith("stage:"):
            index = int(event_id.split(":")[1]) - 1
            stage = stages[index]
            lines = stage_lines(
                stage,
                caller_line,
                f"adventure.case.stages[{index}]",
            )
        elif event_id.startswith("recap:"):
            stage = stages[int(event_id.split(":")[1]) - 1]
            recap = stage.get("recap") or "Let's review the clue from this stage."
            lines = [turn(operator_line, recap)]
        elif event_id.startswith(("replay:", "resume:")):
            index = int(event_id.split(":")[1]) - 1
            stage = stages[index]
            lines = stage_lines(
                stage,
                caller_line,
                f"adventure.case.stages[{index}]",
            )
        elif event_id.startswith("hint:"):
            _, stage_number, hint_number = event_id.split(":")
            stage = stages[int(stage_number) - 1]
            lines = [turn(operator_line, stage["hints"][int(hint_number) - 1])]
        elif event_id.startswith("wrong:"):
            attempt_number = int(event_id.split(":")[1])
            reactions = first_stage.get("wrong_reactions", [])
            reaction_index = max(
                0, min(len(reactions) - 1, attempt_number - 1)
            )
            reaction = reactions[reaction_index] if reactions else "The line is quiet for a moment."
            lines = [turn(caller_line, reaction)]
        elif event_id.startswith("correct:"):
            stage = stages[int(event_id.split(":")[1]) - 1]
            transitions = stage.get("success_transition", [])
            lines = [
                turn(item["speaker"], item["text"])
                for item in transitions
            ]
            if not lines:
                lines = [turn(operator_line, "That evidence is recorded. The next part of the case follows.")]
        elif event_id.startswith("ending:failure:"):
            stage_number = int(event_id.rsplit(":", 1)[1])
            endings = case["failure_endings"]
            lines = [turn(caller_line, endings[(stage_number - 1) % len(endings)])]
        elif event_id.startswith("give_up:"):
            lines = [turn(caller_line, case["bad_ending_villain"])]
        else:
            lines = [turn(operator_line, "The line is quiet for a moment.")]
        scripts[event_id] = lines
    for event_id, lines in scripts.items():
        if not lines:
            raise BatchProductionError(
                "event_script_empty",
                "A required playback event contains no authored speech.",
            )
    return scripts, characters, operator


def _normalize_phrase_slot_requests(
    requests,
    required_events,
    scripts,
    character_ids,
):
    if requests is None:
        return {}, []
    if isinstance(requests, dict):
        if len(requests) > MAX_EVENTS:
            raise BatchProductionError(
                "phrase_slots_invalid",
                "Phrase slot requests exceed the supported event limit.",
            )
        entries = []
        for selector, specification in requests.items():
            if not isinstance(selector, str):
                raise BatchProductionError(
                    "phrase_slots_invalid",
                    "Phrase slot selectors must be event IDs or event IDs followed by @turn_index.",
                )
            event_id = selector
            turn_index = None
            if selector not in required_events and "@" in selector:
                event_id, index_text = selector.rsplit("@", 1)
                if not index_text.isdecimal():
                    raise BatchProductionError(
                        "phrase_slots_invalid",
                        "A turn-specific phrase slot must end in @turn_index.",
                    )
                turn_index = int(index_text)
            if (
                isinstance(specification, dict)
                and "event_id" in specification
            ):
                event_id = specification.get("event_id")
                turn_index = specification.get("turn_index", turn_index)
                specification = {
                    key: value
                    for key, value in specification.items()
                    if key not in {"event_id", "turn_index"}
                }
            entries.append((event_id, turn_index, specification))
    elif isinstance(requests, list) and len(requests) <= MAX_EVENTS:
        entries = []
        for specification in requests:
            if not isinstance(specification, dict):
                raise BatchProductionError(
                    "phrase_slots_invalid",
                    "Each phrase slot request must be a JSON object.",
                )
            event_id = specification.get("event_id")
            turn_index = specification.get("turn_index")
            entries.append((
                event_id,
                turn_index,
                {
                    key: value
                    for key, value in specification.items()
                    if key not in {"event_id", "turn_index"}
                },
            ))
    else:
        raise BatchProductionError(
            "phrase_slots_invalid",
            "phrase_slots must be an event mapping or a list of event/turn requests.",
        )

    resolved = {}
    normalized = []
    for event_id, turn_index, specification in entries:
        if (
            not isinstance(event_id, str)
            or event_id not in required_events
            or not isinstance(specification, dict)
            or set(specification)
            - {"slot", "role", "character_id", "prefer_theme"}
        ):
            raise BatchProductionError(
                "phrase_slots_invalid",
                "A phrase slot request contains an unknown event or unsupported field.",
            )
        slot = specification.get("slot")
        role = specification.get("role")
        character_id = specification.get("character_id")
        prefer_theme = specification.get("prefer_theme", True)
        if (
            not isinstance(slot, str)
            or slot not in audio_library.VOICE_PHRASE_SLOTS
            or not isinstance(role, str)
            or role not in {"operator", "character", "narrator"}
            or type(prefer_theme) is not bool
        ):
            raise BatchProductionError(
                "phrase_slots_invalid",
                "Phrase slot requests need a supported slot, role, and boolean prefer_theme value.",
            )
        if role == "operator":
            if character_id is not None and character_id != "operator":
                raise BatchProductionError(
                    "phrase_slots_invalid",
                    "Operator phrase slots may only name character_id operator.",
                )
        elif character_id is not None and (
            not isinstance(character_id, str)
            or character_id not in character_ids
        ):
            raise BatchProductionError(
                "phrase_slots_invalid",
                "A character phrase slot must identify a character in this adventure.",
            )
        if turn_index is not None and (
            type(turn_index) is not int
            or turn_index < 0
            or turn_index >= len(scripts[event_id])
        ):
            raise BatchProductionError(
                "phrase_slots_invalid",
                "A turn-specific phrase slot refers to an unavailable dialogue turn.",
            )
        candidate_indices = (
            [turn_index]
            if turn_index is not None
            else list(range(len(scripts[event_id])))
        )
        matching = []
        for index in candidate_indices:
            turn = scripts[event_id][index]
            if turn.get("role") != role:
                continue
            if character_id and turn.get("speaker_id") != character_id:
                continue
            if (
                role in {"character", "narrator"}
                and turn.get("speaker_id") not in character_ids
            ):
                continue
            matching.append(index)
        if not matching:
            raise BatchProductionError(
                "phrase_slots_invalid",
                "A phrase slot request does not match a speaker in its selected event.",
            )
        for index in matching:
            key = f"{event_id}\0{index}"
            if key in resolved:
                raise BatchProductionError(
                    "phrase_slots_ambiguous",
                    "A dialogue turn has more than one reusable phrase slot request.",
                )
            turn = scripts[event_id][index]
            item = {
                "event_id": event_id,
                "turn_index": index,
                "slot": slot,
                "role": role,
                "character_id": (
                    "operator"
                    if role == "operator"
                    else turn["speaker_id"]
                ),
                "prefer_theme": prefer_theme,
            }
            resolved[key] = item
            normalized.append(item)
    normalized.sort(
        key=lambda item: (
            required_events.index(item["event_id"]),
            item["turn_index"],
        )
    )
    return resolved, normalized


def _eligible_reusable_phrase(library, turn, phrase_by_text):
    if turn["role"] != "operator" or turn["voice_id"] != "Kore":
        return None
    phrase = phrase_by_text.get(turn["text"])
    if not phrase:
        return None
    asset = library.get_asset(phrase["id"])
    if (
        not asset
        or asset.get("id") != phrase["id"]
        or asset.get("category") != "reusable_speech"
        or asset.get("speech_voice") != "Kore"
        or asset.get("speech_key") != phrase["speech_key"]
        or asset.get("speech_text_sha256")
        != audio_library.reusable_speech_text_sha256(phrase["text"])
        or not asset.get("enabled")
        or asset.get("technical_metadata", {}).get("approval_status") != "approved"
        or not library._has_valid_recording(asset)
    ):
        return None
    return asset


def _safe_asset_audio(
    library,
    asset_id,
    theme_id,
    *,
    expected_categories=None,
    revision=None,
):
    if not isinstance(asset_id, str) or not asset_id:
        return None
    asset = library.get_asset(asset_id)
    if not asset or (
        expected_categories is not None
        and asset.get("category") not in expected_categories
    ):
        return None
    revision = asset.get("revision") if revision is None else revision
    revision_record = library._revision_for(asset, revision)
    if not revision_record or not library.is_revision_available(asset_id, revision):
        return None
    technical = revision_record.get("technical_metadata", {})
    is_reusable_speech = asset.get("category") == "reusable_speech"
    approval_status = technical.get("approval_status")
    approved = approval_status == "approved" or (
        approval_status is None and asset.get("owner_supplied") is False
    )
    if (
        not asset.get("enabled")
        or not approved
        or (
            is_reusable_speech
            and (
                expected_categories is None
                or "reusable_speech" not in expected_categories
            )
        )
        or not library._has_valid_recording({
            **asset,
            "technical_metadata": technical,
            "telephone_file_reference": revision_record.get(
                "telephone_file_reference"
            ),
        })
    ):
        return None
    try:
        return {
            "asset": asset,
            "revision": revision,
            "audio": library.read_audio(
                asset_id, kind="master", revision=revision
            ),
        }
    except (OSError, audio_library.AudioLibraryError):
        return None


def _sound_archive_reference_issues(library, adventure, production):
    assets = library.list_assets()
    enabled_assets = {
        asset["id"]: asset
        for asset in assets
        if asset.get("enabled") is True
    }

    def suggestions(asset_id, *, current=None):
        candidates = sorted(enabled_assets)
        matches = (
            difflib.get_close_matches(asset_id, candidates, n=3, cutoff=0.45)
            if isinstance(asset_id, str)
            else []
        )
        result = [
            f"{match} (revision {enabled_assets[match]['revision']})"
            for match in matches
            if library.is_revision_available(
                match, enabled_assets[match]["revision"]
            )
        ]
        if current and current not in result:
            result.insert(0, current)
        return result[:3]

    issues = []

    def inspect_reference(field, asset_id, revision):
        reason = None
        asset = None
        if (
            not isinstance(asset_id, str)
            or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
        ):
            reason = "asset_id is missing or malformed"
        else:
            asset = library.get_asset(asset_id)
            if asset is None:
                reason = "asset_id was not found in the Sound Archive"
            elif asset.get("enabled") is not True:
                reason = "the Sound Archive recording is disabled"
            elif type(revision) is not int or revision < 1:
                reason = "a positive pinned revision is required"
            elif library._revision_for(asset, revision) is None:
                reason = f"revision {revision} was not found"
            elif not library.is_revision_available(asset_id, revision):
                reason = f"revision {revision} is disabled or failed validation"
        if reason is None:
            return
        current = None
        if asset and asset.get("enabled") is True:
            latest = asset.get("revision")
            if type(latest) is int and library.is_revision_available(
                asset["id"], latest
            ):
                current = f"{asset['id']} (revision {latest})"
        issues.append({
            "field": field,
            "asset_id": (
                asset_id[:audio_library.MAX_ASSET_ID_LENGTH]
                if isinstance(asset_id, str)
                else None
            ),
            "revision": revision,
            "reason": reason,
            "suggestions": suggestions(
                asset_id,
                current=current if reason != "the Sound Archive recording is disabled" else None,
            ),
        })

    shared_assets = adventure.get("shared_assets", [])
    if isinstance(shared_assets, list):
        for index, reference in enumerate(shared_assets):
            if isinstance(reference, dict):
                inspect_reference(
                    f"shared_assets[{index}]",
                    reference.get("asset_id"),
                    reference.get("revision"),
                )
            else:
                issues.append({
                    "field": f"shared_assets[{index}]",
                    "asset_id": None,
                    "revision": None,
                    "reason": "a shared asset reference must be an object",
                    "suggestions": [],
                })

    anchors = production.get("sfx_anchors", {})
    if isinstance(anchors, dict):
        for anchor, cue in anchors.items():
            if isinstance(cue, dict) and "asset_id" in cue:
                inspect_reference(
                    f"production.sfx_anchors.{anchor}",
                    cue.get("asset_id"),
                    cue.get("revision"),
                )
    timed_sfx = production.get("sfx_cues", [])
    if isinstance(timed_sfx, list):
        for index, cue in enumerate(timed_sfx):
            if isinstance(cue, dict) and "asset_id" in cue:
                inspect_reference(
                    f"production.sfx_cues[{index}]",
                    cue.get("asset_id"),
                    cue.get("revision"),
                )
    for script_name in ("audio_script", "event_scripts"):
        authored = production.get(script_name)
        events = (
            authored.get("events")
            if script_name == "audio_script" and isinstance(authored, dict)
            else authored
        )
        if not isinstance(events, dict):
            continue
        for event_id, turns in events.items():
            if not isinstance(turns, list):
                continue
            for index, turn in enumerate(turns):
                if isinstance(turn, dict) and turn.get("type") == "sfx":
                    inspect_reference(
                        f"production.{script_name}.{event_id}[{index}]",
                        turn.get("asset_id"),
                        turn.get("revision"),
                    )
    return issues


def _validate_sound_archive_references(library, adventure, production):
    reference_issues = _sound_archive_reference_issues(
        library,
        adventure,
        production,
    )
    if not reference_issues:
        return
    issue_lines = []
    for issue in reference_issues:
        asset_id = issue["asset_id"] or "<missing>"
        revision = issue["revision"]
        revision_label = (
            f"revision {revision}"
            if type(revision) is int
            else f"revision {revision!r}"
        )
        line = (
            f"{issue['field']}: {asset_id} {revision_label} — "
            f"{issue['reason']}."
        )
        if issue["suggestions"]:
            line += (
                " Closest valid Sound Archive IDs: "
                + ", ".join(issue["suggestions"])
                + "."
            )
        issue_lines.append(line)
    raise BatchProductionError(
        "sound_archive_preflight_failed",
        "Sound Archive pre-flight failed; correct these references "
        "before starting production:\n" + "\n".join(issue_lines),
        stage="preflight",
        details={"issues": reference_issues},
    )


def _sfx_anchor_event_defaults(event_ids):
    first_stage = next(
        (event_id for event_id in event_ids if event_id.startswith("stage:")),
        "opening",
    )
    return {
        "scene_opening": "opening",
        "before_dialogue": "opening",
        "between_segments": first_stage,
        "character_arrival": first_stage,
        "after_dialogue": "ending:success",
        "scene_ending": "ending:success",
        "dramatic_interruption": first_stage,
    }


def _read_wav_duration(content):
    try:
        with wave.open(__import__("io").BytesIO(content), "rb") as wav:
            if (
                wav.getnchannels() != 1
                or wav.getsampwidth() != 2
                or wav.getcomptype() != "NONE"
                or wav.getframerate() != audio_mixer.MASTER_SAMPLE_RATE
                or wav.getnframes() <= 0
            ):
                return None
            return wav.getnframes() / wav.getframerate()
    except (OSError, EOFError, wave.Error):
        return None


def _pcm_to_wav(pcm):
    import io

    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(audio_mixer.MASTER_SAMPLE_RATE)
        target.writeframes(pcm)
    return stream.getvalue()


def _wav_8khz(samples):
    import io
    import struct

    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(8000)
        target.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return stream.getvalue()


def _safe_job(job):
    keys = (
        "job_id",
        "plan_hash",
        "adventure_title",
        "adventure_id",
        "package_id",
        "mode",
        "status",
        "stage",
        "completed_items",
        "total_items",
        "event_count",
        "request_count",
        "requests_started",
        "requests_counted",
        "rate_limit_rejections",
        "rate_limited_models",
        "tts_model_status",
        "speech_call_summary",
        "reused_count",
        "warnings",
        "started_at",
        "continuation_timestamps",
        "finished_at",
        "stopped_at",
        "provider_request_diagnostics",
        "updated_at",
        "report_available",
        "package_available",
        "outcome",
        "next_action",
        "import_summary",
        "auto_cleanup",
        "package_cleanup_status",
        "progress_schema_version",
        "newly_recorded_items",
        "mix_progress",
        "stop_reason_code",
        "stop_reason_title",
        "stop_reason_detail",
        "interrupted_item_label",
        "billing_may_have_occurred",
    )
    result = {key: copy.deepcopy(job.get(key)) for key in keys if key in job}
    prior_stop = job.get("continued_from_stop")
    if isinstance(prior_stop, dict):
        result["continued_from_stop"] = {
            key: copy.deepcopy(prior_stop[key])
            for key in (
                "stop_reason_code",
                "stop_reason_title",
                "stop_reason_detail",
                "interrupted_item_label",
                "billing_may_have_occurred",
                "stopped_at",
            )
            if key in prior_stop
        }
    result["billing_uncertain"] = job.get("status") == "billing_uncertain"
    result["max_requests"] = job.get("hard_request_limit", 0)
    result["max_provider_requests"] = job.get("hard_request_limit", 0)
    result["report_available"] = job.get("report_available") is True
    result["package_available"] = job.get("package_available") is True
    return result


def _nonnegative_count(value):
    return value if type(value) is int and value >= 0 else 0


def _format_utc_timestamp(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        return "unavailable"
    try:
        return (
            datetime.fromtimestamp(value, timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
    except (OverflowError, OSError, ValueError):
        return "unavailable"


def _job_progress_message(job):
    status = job.get("status")
    stage = job.get("stage")
    mode = job.get("mode")
    if status in {"completed", "needs_review"}:
        return "Step 3 of 3: Mixing finished scenes & packaging · Story package complete"
    if status == "cancelled":
        return "Production cancelled; saved work was preserved."
    if status in {"failed", "permanent_failure", "billing_uncertain"}:
        return "Production stopped; review the reason below."
    if status == "paused":
        return "Production is safely paused between items."
    if status == "queued" and stage == "queued":
        return "Waiting to start..."
    active = (
        status in {"running", "pause_requested"}
        or (status == "queued" and stage != "queued")
    )
    if not active:
        return "Production progress is being checked."
    if stage in {"saved_recordings", "recording_verification", "resuming"}:
        return "Step 1 of 3: Checking saved recordings"
    if job.get("provider_synthesis_pending") is True:
        mix_progress = job.get("mix_progress")
        if not isinstance(mix_progress, dict):
            mix_progress = {}
        scenes_ready = _nonnegative_count(mix_progress.get("scenes_ready"))
        scenes_total = _nonnegative_count(mix_progress.get("scenes_total"))
        suffix = (
            f" · {scenes_ready} of {scenes_total} scenes ready"
            if scenes_total > 0
            else ""
        )
        label = (
            "Recording new audio from Google"
            if mode in {"execute", None}
            else "Preparing rehearsal audio"
        )
        return f"Step 2 of 3: {label}{suffix}"
    if stage in {
        "speech",
        "music",
        "provider_synthesis",
        "audio_resolution",
        "rate_limited",
    }:
        return (
            "Step 2 of 3: Recording new audio from Google"
            if mode in {"execute", None}
            else "Step 2 of 3: Preparing rehearsal audio"
        )
    if isinstance(stage, str):
        match = re.fullmatch(r"mix:(\d+)/(\d+)", stage)
        mix_progress = job.get("mix_progress")
        if match:
            ready, total = (int(value) for value in match.groups())
            return (
                "Step 3 of 3: Mixing finished scenes & packaging · "
                f"Mixing scenes: {ready} of {total} ready"
            )
        if stage == "mixing" and isinstance(mix_progress, dict):
            ready = _nonnegative_count(mix_progress.get("scenes_ready"))
            total = _nonnegative_count(mix_progress.get("scenes_total"))
            return (
                "Step 3 of 3: Mixing finished scenes & packaging · "
                f"Mixing scenes: {ready} of {total} ready"
            )
        if stage in {
            "packaging",
            "package_import",
            "package_import_report",
            "complete",
        }:
            return (
                "Step 3 of 3: Mixing finished scenes & packaging · "
                "Packaging finished story..."
            )
    return "Production progress is being checked."


def _job_failure_summary(job):
    status = job.get("status")
    if status not in {
        "billing_uncertain",
        "failed",
        "permanent_failure",
        "paused",
    }:
        return None
    title = job.get("stop_reason_title")
    detail = job.get("stop_reason_detail")
    if isinstance(title, str) and title.strip():
        return (
            f"{title.strip()}. {detail.strip()}"
            if isinstance(detail, str) and detail.strip()
            else title.strip()
        )
    failures = job.get("failures")
    failure = next(
        (item for item in reversed(failures) if isinstance(item, dict)),
        {},
    ) if isinstance(failures, list) else {}
    code = failure.get("code")
    summaries = {
        "billing_uncertain_timeout": (
            "The provider request timed out before its result could be confirmed. "
            "It may have been billed. Do not repeat it; check provider billing "
            "before starting a new plan."
        ),
        "billing_uncertain": (
            "A provider request may have been billed, but its result could not "
            "be confirmed. Do not repeat it; check provider billing before "
            "starting a new plan."
        ),
        "orphan_in_flight": (
            "A provider request was in progress when the add-on stopped. Its "
            "result may have been billed. Do not repeat it; check provider "
            "billing before starting a new plan."
        ),
        "incomplete_stream": (
            "The provider returned an incomplete audio result that may have "
            "been billed. Do not repeat the request; check provider billing."
        ),
        "checkpoint_failed": (
            "The provider returned audio, but it could not be saved safely. "
            "The request may have been billed. Do not repeat it; check provider "
            "billing."
        ),
        "rate_limited": (
            "The provider returned a rate limit (HTTP 429). No automatic retry "
            "was made; wait for the limit to reset before resuming with fresh "
            "approval."
        ),
        "worker_interrupted": (
            "Production was interrupted. The last verified checkpoint was "
            "saved; review the report before resuming."
        ),
        "disk_space_low": (
            "Production stopped because there is not enough free disk space. "
            "Completed work is preserved; free space before resuming."
        ),
        "offline_asset_missing": (
            "An approved local audio asset is missing. No provider request was "
            "made; restore the asset and create a new plan."
        ),
        "audio_quality_failed": (
            "The generated audio did not pass its quality checks. Completed "
            "work is preserved; review the report and correct the indicated "
            "audio before making a new plan."
        ),
        "local_processing_failure": (
            "A local processing or storage step failed. Completed work is "
            "preserved; review the report and correct the local issue."
        ),
    }
    if isinstance(code, str) and code in summaries:
        return summaries[code]
    if status in {"billing_uncertain", "permanent_failure"}:
        return (
            "A provider request may have been billed, but its result could "
            "not be confirmed. Do not repeat it; check provider billing before "
            "starting a new plan."
        )
    if status == "paused":
        if job.get("stage") == "rate_limited":
            return summaries["rate_limited"]
        return (
            "Production is safely paused between items. Completed work is "
            "saved; resume the saved plan to continue."
        )
    if status in {"failed", "permanent_failure"}:
        return (
            "Production stopped during processing. Completed work is "
            "preserved; review the spoiler-free report before taking another "
            "action."
        )
    return None


def _provider_stop_metadata(error, job, *, timeout_seconds=None):
    status_code = error.status_code
    code = error.code
    interrupted = job.get("in_flight")
    item_kind = (
        interrupted.get("item_kind")
        if isinstance(interrupted, dict)
        else None
    )
    label = (
        "the current music cue"
        if item_kind == "music"
        else "the current speech recording"
    )
    billing_may_have_occurred = bool(
        error.billing_uncertain
        or status_code == 408
        or (type(status_code) is int and status_code >= 500)
    )
    if code == "rate_limited" and status_code == 429:
        reason_code = "rate_limited"
        title = "Google paused production after a rate limit"
        detail = (
            "No automatic retry was made. Wait for the provider limit to reset, "
            "then continue only with fresh request approval."
        )
    elif type(status_code) is int and status_code >= 500:
        reason_code = "server_error"
        title = "Google returned a server error while generating audio"
        detail = (
            f"Google returned HTTP {status_code}. The request may have been "
            "billed, but no usable clip was confirmed. Continuing will verify "
            "saved audio and re-request only missing clips."
        )
    elif code == "billing_uncertain_timeout":
        timeout = error.timeout_seconds
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            timeout = timeout_seconds
        if (
            isinstance(timeout, (int, float))
            and not isinstance(timeout, bool)
            and math.isfinite(timeout)
            and timeout > 0
        ):
            seconds = int(round(timeout))
            wait = (
                f"{seconds // 60} minute"
                f"{'s' if seconds // 60 != 1 else ''}"
                if seconds % 60 == 0
                else f"{seconds} seconds"
            )
        else:
            wait = "the configured time limit"
        reason_code = "provider_timeout"
        title = f"Timed out after {wait} waiting for Google"
        detail = (
            "The request may have been billed even though no usable clip was "
            "saved. Continuing will verify the saved audio and request any "
            "missing clip again."
        )
    elif status_code == 408:
        reason_code = "provider_timeout"
        title = "Google timed out while generating audio"
        detail = (
            "Google returned HTTP 408. The request may have been billed even "
            "though no usable clip was saved. Continuing will verify saved "
            "audio and re-request only missing clips."
        )
    elif code == "invalid_audio":
        reason_code = "invalid_audio"
        title = "Google returned damaged or silent audio"
        detail = (
            "Google returned damaged or silent audio. This request may have "
            "been billed; Continue will verify saved recordings and request "
            "only audio that is still missing."
        )
    elif code in {"connection_lost", "incomplete_stream", "billing_uncertain"}:
        reason_code = "connection_lost"
        title = "Connection lost while waiting for Google"
        detail = (
            "The request may have been billed, but the response did not contain "
            "a confirmed usable clip. Continuing will verify saved audio and "
            "re-request only missing clips."
        )
    elif code == "hard_request_limit_reached":
        reason_code = "request_limit_reached"
        title = "Approved request limit reached before the next clip was sent"
        detail = (
            "No additional provider request was sent. Continuing requires fresh "
            "approval for a cumulative request limit."
        )
    elif not billing_may_have_occurred:
        reason_code = (
            "provider_connection_failed"
            if code == "provider_connection_failed"
            else "request_rejected"
        )
        title = (
            "Could not connect to Google"
            if code == "provider_connection_failed"
            else "Google rejected the audio request"
        )
        detail = (
            "The provider connection could not be established, so no request was sent. "
            "Correct the local connection before continuing."
            if code == "provider_connection_failed"
            else (
                "Google rejected the request before generating audio, so it is "
                "not expected to have been billed. Correct the request or provider "
                "configuration before continuing."
            )
        )
    else:
        reason_code = "provider_error"
        title = "Google did not return a confirmed audio result"
        detail = (
            "The request may have been billed. No automatic retry was made; "
            "verify saved audio before choosing Continue."
        )
    return {
        "stop_reason_code": reason_code,
        "stop_reason_title": title,
        "stop_reason_detail": detail,
        "interrupted_item_label": label,
        "billing_may_have_occurred": billing_may_have_occurred,
        "interrupted_item_key_sha256": (
            interrupted.get("item_key_sha256")
            if isinstance(interrupted, dict)
            and isinstance(interrupted.get("item_key_sha256"), str)
            and re.fullmatch(r"[a-f0-9]{64}", interrupted["item_key_sha256"])
            else None
        ),
    }


class BatchProducer:
    """Plan, checkpoint, run, review, and package authored adventure audio."""

    def __init__(
        self,
        library,
        data_root,
        *,
        store=None,
        provider=None,
        execute_provider_factory=None,
        sfx_execute_provider_factory=None,
        disk_usage=shutil.disk_usage,
        ffmpeg_path=None,
        options=None,
    ):
        self.library = library
        self.root = Path(data_root).resolve()
        self.batch_root = self.root / "batch_production"
        self.plans_root = self.batch_root / "plans"
        self.auditions_root = self.batch_root / "auditions"
        self.audition_reports_root = (
            self.root / "test-results" / "operator-auditions"
        )
        self.ambience_repair_reports_root = (
            self.root / "test-results" / "ambience-repairs"
        )
        self.phrase_plans_root = self.batch_root / "phrase-plans"
        self.phrase_jobs_root = self.batch_root / "phrase-jobs"
        self.phrase_reports_root = self.root / "test-results" / "voice-phrases"
        self.sfx_plans_root = self.batch_root / "sfx-plans"
        self.sfx_jobs_root = self.batch_root / "sfx-jobs"
        self.sfx_reports_root = self.root / "test-results" / "sound-effects"
        self.jobs_root = self.root / "preparation-progress"
        self.cache_root = self.batch_root / "cache"
        self.speech_cache_root = self.batch_root / "speech_cache"
        self.music_cache_root = self.batch_root / "music_cache"
        self.packages_root = self.batch_root / "packages"
        self.reports_root = self.batch_root / "reports"
        self.recovery_root = self.root / "generation-recovery"
        for directory in (
            self.batch_root,
            self.plans_root,
            self.auditions_root,
            self.audition_reports_root,
            self.ambience_repair_reports_root,
            self.phrase_plans_root,
            self.phrase_jobs_root,
            self.phrase_reports_root,
            self.sfx_plans_root,
            self.sfx_jobs_root,
            self.sfx_reports_root,
            self.jobs_root,
            self.cache_root,
            self.speech_cache_root,
            self.music_cache_root,
            self.packages_root,
            self.reports_root,
            self.recovery_root,
        ):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._legacy_jobs_roots = tuple(dict.fromkeys((
            self.root / "jobs",
            self.batch_root / "jobs",
            self.batch_root / "preparation-progress",
        )))
        self._legacy_recovery_roots = tuple(dict.fromkeys((
            self.batch_root / "generation-recovery",
        )))
        self._migrate_legacy_checkpoints()
        self.store = store
        self.provider = provider
        self.execute_provider_factory = execute_provider_factory
        self.sfx_execute_provider_factory = sfx_execute_provider_factory
        self.disk_usage = disk_usage
        self.ffmpeg_path = ffmpeg_path or shutil.which("ffmpeg")
        self._lock = threading.RLock()
        self._checkpoint_lock = threading.RLock()
        self._worker = None
        self._audition_lock = threading.RLock()
        self._audition_worker = None
        self._phrase_batch_lock = threading.RLock()
        self._phrase_batch_worker = None
        self._sfx_batch_lock = threading.RLock()
        self._sfx_batch_worker = None
        self._process_lock_descriptor = None
        self._pause_requested = threading.Event()
        self._cancel_requested = threading.Event()
        self._job_summary_cache_lock = threading.RLock()
        self._job_summary_generation = 0
        self._job_summary_cache = {}
        self._cache_integrity_lock = threading.RLock()
        self._verified_speech_caches = {}
        self._verified_music_caches = {}
        self.configure_options(options or {})
        self._recover_orphans()
        self._recover_orphan_auditions()
        self._recover_orphan_phrase_batches()
        self._recover_orphan_sfx_batches()

    def configure_options(self, options):
        if not isinstance(options, dict):
            raise ValueError("Add-on audio production options must be an object.")
        character_model = options.get(
            "character_tts_model",
            DEFAULT_CHARACTER_TTS_MODEL,
        )
        operator_model = options.get(
            "operator_tts_model",
            DEFAULT_OPERATOR_TTS_MODEL,
        )
        if not isinstance(character_model, str) or character_model not in TTS_MODELS:
            raise ValueError("The configured character speech model is unsupported.")
        if not isinstance(operator_model, str) or operator_model not in TTS_MODELS:
            raise ValueError("The configured Operator speech model is unsupported.")
        interval = options.get(
            "tts_request_interval_seconds",
            DEFAULT_TTS_REQUEST_INTERVAL_SECONDS,
        )
        if (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float))
            or not math.isfinite(interval)
            or not 0 <= interval <= 30
        ):
            raise ValueError(
                "The speech request interval must be from 0 to 30 seconds."
            )
        self.options = dict(options)
        self.character_tts_model = character_model
        self.operator_tts_model = operator_model
        self.tts_request_interval_seconds = float(interval)

    def _selected_tts_models(self, production):
        legacy_model = production.get("tts_model")
        if "tts_model" in production and (
            not isinstance(legacy_model, str) or legacy_model not in TTS_MODELS
        ):
            raise BatchProductionError(
                "tts_model_invalid",
                "Choose one of the two supported 3.8 speech models.",
            )
        character_model = production.get(
            "character_tts_model",
            legacy_model or self.character_tts_model,
        )
        operator_model = production.get(
            "operator_tts_model",
            legacy_model or self.operator_tts_model,
        )
        if (
            not isinstance(character_model, str)
            or character_model not in TTS_MODELS
            or not isinstance(operator_model, str)
            or operator_model not in TTS_MODELS
        ):
            raise BatchProductionError(
                "tts_model_invalid",
                "Choose one of the two supported 3.8 speech models.",
            )
        return character_model, operator_model

    def _tts_model_for_turn(self, turn, production):
        character_model, operator_model = self._selected_tts_models(production)
        turn_model = turn.get("tts_model")
        if turn_model is not None:
            if not isinstance(turn_model, str) or turn_model not in TTS_MODELS:
                raise BatchProductionError(
                    "tts_model_invalid",
                    "Choose one of the two supported 3.8 speech models.",
                )
            return turn_model
        return operator_model if turn.get("role") == "operator" else character_model

    def _voice_phrase_candidates(self, story_character_ids):
        assets = []
        active_theme_ids = {
            theme["id"]
            for theme in self.library.selectable_themes()
            if isinstance(theme, dict) and isinstance(theme.get("id"), str)
        }
        for asset in self.library.list_assets(include_disabled=True):
            technical = asset.get("technical_metadata", {})
            if (
                asset.get("category") != "reusable_speech"
                or asset.get("enabled") is not True
                or technical.get("approval_status") != "approved"
                or not self.library._has_valid_recording(asset)
                or asset.get("phrase_slot")
                not in audio_library.VOICE_PHRASE_SLOTS
                or asset.get("theme_scope") != "generic"
                and asset.get("theme_scope")
                not in active_theme_ids
                or asset.get("role") not in {
                    "operator",
                    "character",
                    "narrator",
                }
                or not self.library.is_revision_available(
                    asset["id"],
                    asset.get("revision"),
                )
            ):
                continue
            if (
                asset.get("role") in {"character", "narrator"}
                and asset.get("character_id") not in story_character_ids
            ):
                continue
            assets.append(asset)
        if not assets:
            return assets, {}
        if self.store is None or not callable(
            getattr(self.store, "asset_usage_counts", None)
        ):
            raise BatchProductionError(
                "asset_usage_unavailable",
                "Prepared-adventure usage counts cannot be verified for reusable phrase selection.",
                stage="phrase_selection",
            )
        try:
            return assets, self.store.asset_usage_counts()
        except prepared_adventures.PreparedAdventureError as error:
            raise BatchProductionError(
                error.code,
                str(error),
                stage="phrase_selection",
            ) from error
    @staticmethod
    def _select_voice_phrase(
        assets,
        usage_counts,
        slot_request,
        turn,
        theme_id,
        adventure_id,
        event_id,
        already_selected,
        answers,
    ):
        if not assets:
            return None
        character_id = (
            "operator" if turn.get("role") == "operator" else turn["speaker_id"]
        )
        answer_text = [answer.casefold() for answer in answers if answer]
        eligible = []
        for asset in assets:
            if (
                asset.get("phrase_slot") != slot_request["slot"]
                or asset.get("role") != slot_request["role"]
                or asset.get("voice_id") != turn.get("voice_id")
                or (
                    slot_request["role"] in {"character", "narrator"}
                    and (
                        asset.get("character_id") != character_id
                        or character_id != slot_request["character_id"]
                    )
                )
                or (
                    slot_request["role"] == "operator"
                    and (
                        turn.get("voice_id") != "Kore"
                        or asset.get("character_id") != "operator"
                    )
                )
                or any(
                    answer in str(asset.get("spoken_text", "")).casefold()
                    for answer in answer_text
                )
            ):
                continue
            eligible.append(asset)
        theme_specific = [
            asset
            for asset in eligible
            if asset.get("theme_scope") == theme_id
        ]
        generic = [
            asset
            for asset in eligible
            if asset.get("theme_scope") == "generic"
        ]
        unused_theme = [
            asset for asset in theme_specific if asset["id"] not in already_selected
        ]
        unused_generic = [
            asset for asset in generic if asset["id"] not in already_selected
        ]
        if slot_request["prefer_theme"]:
            candidates = (
                unused_theme
                or unused_generic
                or theme_specific
                or generic
            )
        else:
            candidates = (
                unused_generic
                or unused_theme
                or generic
                or theme_specific
            )
        if not candidates:
            return None

        def sort_key(asset):
            usage = usage_counts.get(asset["id"], {})
            count = usage.get("usage_count", 0)
            if type(count) is not int or count < 0:
                count = 0
            tie_breaker = _sha256(
                f"{adventure_id}{event_id}{asset['id']}".encode("utf-8")
            )
            return count, tie_breaker

        return min(candidates, key=sort_key)

    def create_plan(self, adventure, production=None):
        try:
            result = self._create_plan(adventure, production)
        except BatchProductionError as error:
            self._write_preparation_failure(
                error.code,
                error.stage,
                str(error),
                details=error.details,
                next_action=error.next_action,
            )
            raise
        except Exception:
            self._write_preparation_failure(
                "local_plan_failure",
                "plan",
                "The local batch plan could not be saved or validated.",
            )
            raise BatchProductionError(
                "local_plan_failure",
                "The local batch plan could not be saved or validated.",
                stage="plan",
            ) from None
        self._write_plan_report(result)
        return result

    def _create_plan(self, adventure, production=None):
        source = _read_source(adventure)
        if source.get("event_kind") == "special":
            raise BatchProductionError(
                "special_calls_retired",
                "Special Calls have been retired. Set event_kind to 'ordinary' for all new stories.",
                stage="story_validation",
                details={"field": "event_kind", "actual": "special"},
                next_action="Change event_kind to 'ordinary' and run Check Story (Free) again.",
            )
        if source.get("event_kind") != "ordinary":
            raise BatchProductionError(
                "event_kind_invalid",
                "New stories must use event_kind 'ordinary'.",
                stage="story_validation",
                details={"field": "event_kind"},
            )
        embedded_production = source.pop("production", {})
        if not isinstance(embedded_production, dict):
            raise BatchProductionError(
                "production_script_invalid",
                "Embedded production instructions must be a JSON object.",
            )
        production = copy.deepcopy(
            embedded_production if production is None else production
        )
        if not isinstance(production, dict):
            raise BatchProductionError(
                "production_script_invalid",
                "Production instructions must be a JSON object.",
            )
        preflight_source = copy.deepcopy(source)
        source.pop("voice_model", None)
        characters_for_validation = source.get("characters")
        if isinstance(characters_for_validation, list):
            for character in characters_for_validation:
                if isinstance(character, dict):
                    character.pop("voice_model", None)
        character_tts_model, operator_tts_model = self._selected_tts_models(
            production
        )
        voice_reuse_mode = production.get("voice_reuse_mode", "mix")
        if not isinstance(voice_reuse_mode, str) or voice_reuse_mode not in VOICE_REUSE_MODES:
            raise BatchProductionError(
                "voice_reuse_mode_invalid",
                "Choose pre-recorded only, mix, or newly created only for story voice production.",
            )
        combine_two_speaker_scenes = production.get(
            "combine_two_speaker_scenes",
            True,
        )
        if type(combine_two_speaker_scenes) is not bool:
            raise BatchProductionError(
                "multi_speaker_setting_invalid",
                "Combine 2-speaker banter must be enabled or disabled.",
            )
        multi_speaker_turn_cap = production.get(
            "multi_speaker_turn_cap",
            DEFAULT_MULTI_SPEAKER_TURN_CAP,
        )
        if (
            type(multi_speaker_turn_cap) is not int
            or not 2 <= multi_speaker_turn_cap <= MAX_MULTI_SPEAKER_TURN_CAP
        ):
            raise BatchProductionError(
                "multi_speaker_setting_invalid",
                "The two-speaker turn cap must be from 2 through 6.",
            )
        production["character_tts_model"] = character_tts_model
        production["operator_tts_model"] = operator_tts_model
        production["voice_reuse_mode"] = voice_reuse_mode
        production["combine_two_speaker_scenes"] = combine_two_speaker_scenes
        production["multi_speaker_turn_cap"] = multi_speaker_turn_cap
        _validate_sound_archive_references(self.library, source, production)
        try:
            adventure_id, adventure_revision, _ = prepared_adventures._validate_metadata(
                source
            )
            prepared_adventures._validate_shared_assets(
                source,
                self.library.is_revision_available,
                adventure_id,
                adventure_revision,
            )
            case = prepared_adventures._validate_case(
                source,
                adventure_id,
                adventure_revision,
            )
            prepared_adventures._validate_reviews(
                source,
                adventure_id,
                adventure_revision,
            )
        except prepared_adventures.PreparedAdventureError as error:
            details = {
                key: value
                for key, value in {
                    "field": error.field,
                    "affected_file": error.affected_file,
                    "expected": error.expected,
                    "actual": error.actual,
                    "stage_number": error.stage_number,
                }.items()
                if value is not None
            }
            if error.field:
                details["field"] = error.field
            if error.stage:
                details["validation_stage"] = error.stage
            raise BatchProductionError(
                error.code,
                str(error),
                stage=error.stage,
                details=details,
                next_action=error.next_action,
            ) from error
        initial_state = production.get("initial_state", False)
        if initial_state is not False:
            raise BatchProductionError(
                "initial_state_forbidden",
                "Production jobs must start inactive.",
            )
        required = prepared_adventures.required_playback_events(case)
        if (
            not required
            or len(required) > MAX_EVENTS
            or len(set(required)) != len(required)
        ):
            raise BatchProductionError(
                "required_events_invalid",
                "The authored case does not produce a bounded playback-event set.",
            )
        expected = 7 + 10 * len(case.get("stages", ()))
        if len(required) != expected:
            raise BatchProductionError(
                "required_event_count_invalid",
                "The case must contain the complete 7 + 10N playback event set.",
            )
        scripts, characters, operator = _case_script(source, production, required)
        phrase_requests, normalized_phrase_slots = _normalize_phrase_slot_requests(
            production.get("phrase_slots"),
            required,
            scripts,
            set(characters),
        )
        production["phrase_slots"] = normalized_phrase_slots
        authored_audio_script = production.get("audio_script")
        legacy_event_scripts = production.get("event_scripts", {})
        if authored_audio_script is None and legacy_event_scripts:
            authored_audio_script = {
                "schema_version": 1,
                "events": copy.deepcopy(legacy_event_scripts),
            }
        answers = [
            str(stage.get("answer", ""))
            for stage in case.get("stages", [])
            if isinstance(stage, dict)
        ]
        phrase_by_text = {
            phrase["text"]: phrase
            for phrase in audio_collections.operator_phrase_manifest()
        }
        counts = {
            model: {"reuse": 0, "billable": 0}
            for model in sorted(TTS_MODELS | LYRIA_MODELS)
        }
        reusable_by_turn = {}
        reusable_revisions_by_turn = {}
        speech_cache_by_turn = {}
        tts_models_by_turn = {}
        invalid_speech_cache_found = False
        invalid_music_cache_found = False
        missing_phrase_slots = []
        selected_phrase_assets = []
        already_selected_phrase_assets = set()
        phrase_candidates, phrase_usage_counts = (
            self._voice_phrase_candidates(set(characters))
            if phrase_requests and voice_reuse_mode != "newly_created_only"
            else ([], {})
        )
        offline_assets = production.get("offline_assets", {})
        if not isinstance(offline_assets, dict) or set(offline_assets) - set(required):
            raise BatchProductionError(
                "offline_asset_map_invalid",
                "Offline recording references must use required playback events.",
            )
        if voice_reuse_mode == "newly_created_only" and offline_assets:
            raise BatchProductionError(
                "voice_reuse_mode_conflict",
                "Newly created only cannot use offline_assets; remove that map to synthesize every line freshly.",
            )
        for event_id, turns in scripts.items():
            speech_turns = [turn for turn in turns if turn.get("type") != "sfx"]
            supplied = offline_assets.get(event_id)
            if supplied is not None and (
                not isinstance(supplied, list) or len(supplied) != len(speech_turns)
            ):
                raise BatchProductionError(
                    "offline_asset_map_invalid",
                    "Each offline event must map one approved local recording per turn.",
                )
            speech_index = 0
            for turn_index, turn in enumerate(turns):
                if turn.get("type") == "sfx":
                    continue
                if any(answer and answer in turn["text"] for answer in answers):
                    raise BatchProductionError(
                        "spoken_answer_blocked",
                        "An authored playback line contains a puzzle answer and was blocked.",
                    )
                turn_key = f"{event_id}\0{turn_index}"
                slot_request = phrase_requests.get(turn_key)
                selected_phrase = None
                reusable = None
                asset_id = None
                revision = None
                if (
                    slot_request
                    and voice_reuse_mode != "newly_created_only"
                ):
                    selected_phrase = self._select_voice_phrase(
                        phrase_candidates,
                        phrase_usage_counts,
                        slot_request,
                        turn,
                        source["metadata"]["theme_id"],
                        adventure_id,
                        event_id,
                        already_selected_phrase_assets,
                        answers,
                    )
                    if selected_phrase is not None:
                        resolved_phrase = _safe_asset_audio(
                            self.library,
                            selected_phrase["id"],
                            source["metadata"]["theme_id"],
                            expected_categories={"reusable_speech"},
                            revision=selected_phrase["revision"],
                        )
                        if resolved_phrase:
                            selected_phrase = resolved_phrase["asset"]
                            asset_id = selected_phrase["id"]
                            revision = resolved_phrase["revision"]
                            already_selected_phrase_assets.add(asset_id)
                            selected_phrase_assets.append({
                                "event_id": event_id,
                                "turn_index": turn_index,
                                "slot": slot_request["slot"],
                                "theme_scope": selected_phrase["theme_scope"],
                                "role": selected_phrase["role"],
                                "character_id": selected_phrase["character_id"],
                                "asset_id": asset_id,
                                "revision": revision,
                            })
                        else:
                            selected_phrase = None
                    if selected_phrase is None and voice_reuse_mode == "pre_recorded_only":
                        missing_phrase_slots.append({
                            "slot": slot_request["slot"],
                            "theme_scope": source["metadata"]["theme_id"],
                            "character_id": slot_request["character_id"],
                        })
                elif voice_reuse_mode != "newly_created_only":
                    reusable = _eligible_reusable_phrase(
                        self.library, turn, phrase_by_text
                    )
                    if reusable is not None:
                        asset_id = reusable["id"]
                        revision = reusable["revision"]
                if supplied is not None and not slot_request and (
                    voice_reuse_mode != "newly_created_only"
                ):
                    candidate_id = supplied[speech_index]
                    candidate = _safe_asset_audio(
                        self.library,
                        candidate_id,
                        source["metadata"]["theme_id"],
                        expected_categories={"reusable_speech"},
                    )
                    expected_hash = audio_library.reusable_speech_text_sha256(
                        turn["text"]
                    )
                    if (
                        candidate
                        and candidate["asset"].get("speech_text_sha256") == expected_hash
                        and (
                            candidate["asset"].get("speech_voice")
                            or candidate["asset"].get("voice_id")
                        ) == turn["voice_id"]
                        and (
                            turn["voice_id"] != "Kore"
                            or (
                                reusable is not None
                                and candidate_id == reusable["id"]
                            )
                        )
                    ):
                        asset_id = candidate_id
                        revision = candidate["revision"]
                if (
                    voice_reuse_mode == "pre_recorded_only"
                    and asset_id is None
                ):
                    if not slot_request:
                        missing_phrase_slots.append({
                            "slot": "unslotted",
                            "theme_scope": source["metadata"]["theme_id"],
                            "character_id": (
                                "operator"
                                if turn["role"] == "operator"
                                else turn["speaker_id"]
                            ),
                        })
                reusable_by_turn[turn_key] = asset_id
                if asset_id and type(revision) is int:
                    reusable_revisions_by_turn[turn_key] = revision
                tts_model = self._tts_model_for_turn(turn, production)
                tts_models_by_turn[turn_key] = tts_model
                if (
                    not asset_id
                    and voice_reuse_mode != "pre_recorded_only"
                ):
                    speech_cache_key = self._speech_cache_key(turn, tts_model)
                    speech_cache = self._read_speech_cache(
                        speech_cache_key,
                        include_audio=False,
                    )
                    if speech_cache is not None:
                        speech_cache_by_turn[turn_key] = {
                            "key_sha256": speech_cache_key,
                            "master_sha256": speech_cache["master_sha256"],
                            "telephone_sha256": speech_cache[
                                "telephone_sha256"
                            ],
                        }
                    elif (
                        (self.speech_cache_root / f"{speech_cache_key}.json").exists()
                        or (
                            self.speech_cache_root
                            / f"{speech_cache_key}.master.wav"
                        ).exists()
                        or (
                            self.speech_cache_root
                            / f"{speech_cache_key}.telephone.wav"
                        ).exists()
                    ):
                        invalid_speech_cache_found = True
                counts[tts_model][
                    "reuse" if asset_id or turn_key in speech_cache_by_turn
                    else "billable"
                ] += 1
                speech_index += 1
        if len(scripts) != len(required):
            raise BatchProductionError(
                "required_events_invalid",
                "The resolved authored script does not match all required playback events.",
            )
        if missing_phrase_slots:
            missing_lines = [
                f"({item['slot']}, {item['theme_scope']}, {item['character_id']})"
                for item in missing_phrase_slots
            ]
            raise BatchProductionError(
                "pre_recorded_phrase_missing",
                "Pre-recorded only needs approved, enabled Sound Archive phrases for: "
                + ", ".join(missing_lines)
                + ". No provider request was made.",
                stage="phrase_selection",
                details={"missing_phrase_slots": missing_phrase_slots},
            )
        shared_phrase_assets = []
        shared_phrase_pairs = set()
        for selected in selected_phrase_assets:
            pair = (selected["asset_id"], selected["revision"])
            if pair in shared_phrase_pairs:
                continue
            shared_phrase_pairs.add(pair)
            shared_phrase_assets.append({
                "asset_id": selected["asset_id"],
                "revision": selected["revision"],
                "purpose": f"Reusable phrase slot {selected['slot']}",
            })
        if shared_phrase_assets:
            existing_shared_assets = source.setdefault("shared_assets", [])
            existing_pairs = {
                (item.get("asset_id"), item.get("revision"))
                for item in existing_shared_assets
                if isinstance(item, dict)
            }
            existing_shared_assets.extend(
                item
                for item in shared_phrase_assets
                if (item["asset_id"], item["revision"]) not in existing_pairs
            )
            try:
                prepared_adventures._validate_shared_assets(
                    source,
                    self.library.is_revision_available,
                    adventure_id,
                    adventure_revision,
                )
            except prepared_adventures.PreparedAdventureError as error:
                raise BatchProductionError(
                    error.code,
                    str(error),
                    stage=error.stage,
                ) from error
        inline_shared_assets = []
        inline_shared_pairs = set()
        authored_script_inputs = (
            production.get("audio_script"),
            production.get("event_scripts"),
        )
        for authored in authored_script_inputs:
            events = (
                authored.get("events")
                if isinstance(authored, dict) and "events" in authored
                else authored
            )
            if not isinstance(events, dict):
                continue
            for event_id, turns in events.items():
                if not isinstance(turns, list):
                    continue
                for turn in turns:
                    if not isinstance(turn, dict) or turn.get("type") != "sfx":
                        continue
                    pair = (turn.get("asset_id"), turn.get("revision"))
                    if pair in inline_shared_pairs:
                        continue
                    inline_shared_pairs.add(pair)
                    inline_shared_assets.append({
                        "asset_id": pair[0],
                        "revision": pair[1],
                        "purpose": f"Inline sound effect for {event_id}",
                    })
        if inline_shared_assets:
            existing_shared_assets = source.setdefault("shared_assets", [])
            existing_pairs = {
                (item.get("asset_id"), item.get("revision"))
                for item in existing_shared_assets
                if isinstance(item, dict)
            }
            existing_shared_assets.extend(
                item for item in inline_shared_assets
                if (item["asset_id"], item["revision"]) not in existing_pairs
            )
            try:
                prepared_adventures._validate_shared_assets(
                    source,
                    self.library.is_revision_available,
                    adventure_id,
                    adventure_revision,
                )
            except prepared_adventures.PreparedAdventureError as error:
                raise BatchProductionError(
                    error.code,
                    str(error),
                    stage=error.stage,
                ) from error
        turn_gap_ms = production.get(
            "turn_pause_ms",
            production.get("turn_gap_ms", 300),
        )
        if type(turn_gap_ms) is not int or not 0 <= turn_gap_ms <= 2000:
            raise BatchProductionError(
                "turn_gap_invalid",
                "The configured dialogue pause must be between 0 and 2000 milliseconds.",
            )
        ambience_crossfade_ms = production.get("ambience_crossfade_ms", 150)
        if type(ambience_crossfade_ms) is not int or ambience_crossfade_ms != 150:
            raise BatchProductionError(
                "ambience_crossfade_invalid",
                "Looped ambience must use the 150-millisecond equal-power crossfade.",
            )
        sfx = production.get("sfx_anchors", {})
        if not isinstance(sfx, dict) or set(sfx) - set(SFX_ANCHORS):
            raise BatchProductionError(
                "sfx_anchor_invalid",
                "The seven supported sound-effect anchors must be used.",
            )
        sfx = {anchor: sfx.get(anchor, {}) for anchor in SFX_ANCHORS}
        anchor_event_defaults = _sfx_anchor_event_defaults(required)
        countable_event_groups = {
            f"stage:{index}": list(specification["groups"])
            for index, stage in enumerate(case.get("stages", ()), start=1)
            if isinstance(stage, dict)
            for specification in (
                stage.get("sound_puzzle")
                or stage.get("countable_audio_clue"),
            )
            if isinstance(specification, dict)
            and isinstance(specification.get("groups"), list)
        }
        warnings = []
        if invalid_speech_cache_found:
            warnings.append("invalid_speech_cache_ignored")
        for anchor, cue in sfx.items():
            if not isinstance(cue, dict):
                raise BatchProductionError(
                    "sfx_anchor_invalid",
                    "Every sound-effect anchor must be an object.",
                )
            if set(cue) - {
                "asset_id",
                "revision",
                "essential",
                "event_id",
                "start_seconds",
                "gain_db",
                "duck_db",
                "speech_overlap_behavior",
                "countable_groups",
                "expected_count",
            }:
                raise BatchProductionError(
                    "sfx_anchor_invalid",
                    "A sound-effect anchor contains unsupported fields.",
                )
            if "essential" in cue and type(cue["essential"]) is not bool:
                raise BatchProductionError(
                    "sfx_anchor_invalid",
                    "Sound-effect essential flags must be true or false.",
                )
            groups = cue.get("countable_groups")
            expected_count = cue.get("expected_count")
            valid_groups = (
                groups is None
                or (
                    isinstance(groups, list)
                    and 1 <= len(groups) <= 32
                    and all(type(group) is int and 1 <= group <= 99 for group in groups)
                )
            )
            valid_expected_count = (
                expected_count is None
                or (
                    type(expected_count) is int
                    and expected_count > 0
                    and groups is not None
                    and valid_groups
                    and sum(groups) == expected_count
                )
            )
            if not valid_groups or not valid_expected_count:
                raise BatchProductionError(
                    "sfx_countable_groups_invalid",
                    "Sound-effect countable groups do not match their expected count.",
                )
            event_id = cue.get("event_id", anchor_event_defaults[anchor])
            if not isinstance(event_id, str) or event_id not in required:
                raise BatchProductionError(
                    "sfx_anchor_timing_invalid",
                    "A sound-effect anchor references an unknown event.",
                )
            expected_event_groups = countable_event_groups.get(event_id)
            if groups is not None or expected_count is not None:
                if (
                    expected_event_groups is None
                    or groups != expected_event_groups
                    or expected_count != sum(expected_event_groups)
                ):
                    raise BatchProductionError(
                        "sfx_countable_groups_invalid",
                        "Countable sound groups must match the validated groups for their playback event.",
                    )
                cue["_expected_event_groups"] = expected_event_groups
            cue["event_id"] = event_id
            gain = cue.get("gain_db", -10.0)
            if (
                isinstance(gain, bool)
                or not isinstance(gain, (int, float))
                or not math.isfinite(gain)
                or not -60 <= gain <= 24
            ):
                raise BatchProductionError(
                    "sfx_anchor_invalid",
                    "Sound-effect gain must be between -60 and +24 dB.",
                )
            duck_db = cue.get("duck_db", -8.0)
            if (
                isinstance(duck_db, bool)
                or not isinstance(duck_db, (int, float))
                or not math.isfinite(duck_db)
                or not -24 <= duck_db <= 0
            ):
                raise BatchProductionError(
                    "sfx_anchor_invalid",
                    "Sound-effect ducking must be between -24 and 0 dB.",
                )
            start_seconds = cue.get("start_seconds", 0.0)
            if (
                isinstance(start_seconds, bool)
                or not isinstance(start_seconds, (int, float))
                or not math.isfinite(start_seconds)
                or start_seconds < 0
                or cue.get(
                    "speech_overlap_behavior",
                    "between_dialogue_only",
                ) not in audio_library.SPEECH_OVERLAP_BEHAVIORS
            ):
                raise BatchProductionError(
                    "sfx_anchor_timing_invalid",
                    "Sound-effect timing or overlap behavior is invalid.",
                )
            asset = _safe_asset_audio(
                self.library,
                cue.get("asset_id"),
                source["metadata"]["theme_id"],
                revision=cue.get("revision"),
            )
            if asset is None and cue.get("essential") is True:
                raise BatchProductionError(
                    "essential_sfx_missing",
                    "A required sound-effect anchor has no approved local recording.",
                )
            if not asset and cue.get("asset_id"):
                warnings.append(f"optional_sfx_missing:{anchor}")

        production["sfx_anchors"] = sfx
        timed_sfx = production.get("sfx_cues", [])
        if not isinstance(timed_sfx, list) or len(timed_sfx) > MAX_SFX_CUES:
            raise BatchProductionError(
                "sfx_cues_invalid",
                f"Timed sound effects must be a list of no more than {MAX_SFX_CUES} cues.",
            )
        normalized_sfx_cues = []
        for index, cue in enumerate(timed_sfx):
            if not isinstance(cue, dict) or set(cue) - {
                "event_id",
                "asset_id",
                "revision",
                "start_seconds",
                "duration_seconds",
                "gain_db",
                "duck_db",
                "essential",
                "speech_overlap_behavior",
                "loop",
            }:
                raise BatchProductionError(
                    "sfx_cues_invalid",
                    "A timed sound-effect cue contains unsupported fields.",
                )
            event_id = cue.get("event_id")
            start_seconds = cue.get("start_seconds", 0.0)
            duration_seconds = cue.get("duration_seconds")
            gain = cue.get("gain_db", -10.0)
            duck_db = cue.get("duck_db", -8.0)
            essential = cue.get("essential", False)
            loop = cue.get("loop", False)
            overlap_behavior = cue.get(
                "speech_overlap_behavior",
                "between_dialogue_only",
            )
            if (
                ("essential" in cue and type(essential) is not bool)
                or ("loop" in cue and type(loop) is not bool)
            ):
                raise BatchProductionError(
                    "sfx_cues_invalid",
                    "Timed sound-effect essential and loop flags must be true or false.",
                )
            if (
                not isinstance(event_id, str)
                or event_id not in required
                or isinstance(start_seconds, bool)
                or not isinstance(start_seconds, (int, float))
                or not math.isfinite(start_seconds)
                or not 0 <= start_seconds <= audio_mixer.MAX_MIX_DURATION_SECONDS
                or isinstance(gain, bool)
                or not isinstance(gain, (int, float))
                or not math.isfinite(gain)
                or not -60 <= gain <= 24
                or isinstance(duck_db, bool)
                or not isinstance(duck_db, (int, float))
                or not math.isfinite(duck_db)
                or not -24 <= duck_db <= 0
                or (
                    overlap_behavior not in audio_library.SPEECH_OVERLAP_BEHAVIORS
                    and not (loop is True and overlap_behavior == "avoid_speech")
                )
                or isinstance(duration_seconds, bool)
                or (
                    duration_seconds is not None
                    and (
                        not isinstance(duration_seconds, (int, float))
                        or not math.isfinite(duration_seconds)
                        or not 0.01 <= duration_seconds <= 30
                    )
                )
            ):
                raise BatchProductionError(
                    "sfx_cue_timing_invalid",
                    "A timed sound-effect event, timing, gain, or overlap behavior is invalid.",
                )
            if (
                not isinstance(cue.get("asset_id"), str)
                or not audio_library.ASSET_ID_PATTERN.fullmatch(cue["asset_id"])
                or type(cue.get("revision")) is not int
                or cue["revision"] < 1
            ):
                raise BatchProductionError(
                    "sfx_cues_invalid",
                    "Timed sound effects require an asset ID and pinned positive revision.",
                )
            asset = _safe_asset_audio(
                self.library,
                cue.get("asset_id"),
                source["metadata"]["theme_id"],
                revision=cue.get("revision"),
            )
            if asset is None and essential:
                raise BatchProductionError(
                    "essential_sfx_missing",
                    "A required timed sound effect has no approved local recording.",
                )
            if not asset:
                warnings.append(f"optional_sfx_missing:{index}")
            normalized_sfx_cues.append({
                **cue,
                "event_id": event_id,
                "start_seconds": float(start_seconds),
                "gain_db": float(gain),
                "duck_db": float(duck_db),
                "essential": essential,
                "loop": loop,
                "speech_overlap_behavior": overlap_behavior,
            })
        production["sfx_cues"] = normalized_sfx_cues

        ambience = production.get("ambience")
        if ambience is not None:
            if not isinstance(ambience, dict) or set(ambience) - {
                "asset_id",
                "essential",
                "gain_db",
                "duck_db",
                "mode",
            }:
                raise BatchProductionError(
                    "ambience_invalid",
                    "The ambience instruction contains unsupported fields.",
                )
            if "essential" in ambience and type(ambience["essential"]) is not bool:
                raise BatchProductionError(
                    "ambience_invalid",
                    "Ambience essential flag must be true or false.",
                )
            ambience_mode = ambience.get("mode", "under_dialogue")
            if ambience_mode not in {"under_dialogue", "between_dialogue_only"}:
                raise BatchProductionError(
                    "ambience_invalid",
                    "Choose under_dialogue or between_dialogue_only ambience.",
                )
            for name, default, minimum, maximum in (
                ("gain_db", -2.0, -60.0, 0.0),
                ("duck_db", -16.0, -18.0, -14.0),
            ):
                value = ambience.get(name, default)
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or not minimum <= value <= maximum
                ):
                    raise BatchProductionError(
                        "ambience_invalid",
                        "Ambience gain and ducking values are outside supported limits.",
                    )
            asset = _safe_asset_audio(
                self.library,
                ambience.get("asset_id"),
                source["metadata"]["theme_id"],
            )
            if (
                asset
                and asset["asset"].get("loop_suitable") is not True
            ):
                asset = None
            if not asset and ambience.get("essential") is True:
                raise BatchProductionError(
                    "essential_ambience_missing",
                    "Required loop ambience is unavailable or not approved for looping.",
                )
            if not asset:
                warnings.append("optional_ambience_missing")

        music = production.get("music_cues", [])
        if not isinstance(music, list) or len(music) > MAX_MUSIC_CUES:
            raise BatchProductionError(
                "music_cues_invalid",
                "Music cues must be a list of no more than 32 entries.",
                details={"field": "production.music_cues"},
            )

        def music_error(code, message, cue_index, event_id=None, field=None):
            field = field or f"production.music_cues[{cue_index}]"
            details = {"field": field}
            location = f"Field: {field}."
            if isinstance(event_id, str):
                details["event_id"] = event_id
                location += f" Event ID: {event_id}."
            raise BatchProductionError(
                code,
                f"{message} {location}",
                details=details,
            )

        music_plan = []
        music_cache_by_cue = {}
        planned_music_cache_keys = set()
        for cue_index, cue in enumerate(music):
            if not isinstance(cue, dict) or set(cue) - {
                "event_id",
                "start_seconds",
                "duration_seconds",
                "cue_type",
                "music_type",
                "asset_id",
                "prompt",
                "model",
                "essential",
                "gain_db",
                "duck_db",
                "fade_in_seconds",
                "fade_out_seconds",
                "loop",
                "cover_scene",
                "crossfade_ms",
            }:
                music_error(
                    "music_cue_invalid",
                    "A music cue contains unsupported fields.",
                    cue_index,
                    cue.get("event_id") if isinstance(cue, dict) else None,
                )
            event_id = cue.get("event_id")
            duration = cue.get("duration_seconds")
            start = cue.get("start_seconds", 0)
            default_type = (
                "opening_signature"
                if event_id == "opening"
                else "success_closing"
                if event_id == "ending:success"
                else "failure_closing"
                if isinstance(event_id, str) and event_id.startswith("ending:failure:")
                else "transition"
            )
            supplied_types = {
                value
                for value in (cue.get("cue_type"), cue.get("music_type"))
                if value is not None
            }
            if len(supplied_types) > 1:
                music_error(
                    "music_cue_invalid",
                    "A music cue cannot select conflicting cue types.",
                    cue_index,
                    event_id,
                )
            cue_type = next(iter(supplied_types), default_type)
            duration_range = MUSIC_DURATION_RANGES.get(cue_type)
            if (
                event_id not in required
                or isinstance(start, bool)
                or not isinstance(start, (int, float))
                or not math.isfinite(start)
                or start < 0
                or isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or not 1 <= duration <= 360
                or duration_range is None
                or not duration_range[0] <= duration <= duration_range[1]
            ):
                music_error(
                    "music_timing_invalid",
                    "Music timing must match the selected cue type's exact duration range.",
                    cue_index,
                    event_id,
                )
            fade_in = cue.get("fade_in_seconds", 0.15)
            fade_out = cue.get("fade_out_seconds", 0.65)
            loop = cue.get("loop", False)
            cover_scene = cue.get("cover_scene", False)
            crossfade_ms = cue.get("crossfade_ms", 400)
            if (
                isinstance(fade_in, bool)
                or not isinstance(fade_in, (int, float))
                or not math.isfinite(fade_in)
                or not 0 <= fade_in <= 10
                or isinstance(fade_out, bool)
                or not isinstance(fade_out, (int, float))
                or not math.isfinite(fade_out)
                or not 0 <= fade_out <= 10
                or type(loop) is not bool
                or type(cover_scene) is not bool
                or type(crossfade_ms) is not int
                or not 0 <= crossfade_ms <= 2000
                or ((loop or cover_scene) and cue_type != "underscore")
            ):
                music_error(
                    "music_cue_invalid",
                    "Music fades, loop settings, and scene coverage must be within supported limits.",
                    cue_index,
                    event_id,
                )
            if "essential" in cue and type(cue["essential"]) is not bool:
                music_error(
                    "music_cue_invalid",
                    "Music essential flag must be true or false.",
                    cue_index,
                    event_id,
                )
            if "model" in cue and cue["model"] not in LYRIA_MODELS:
                music_error(
                    "music_model_invalid",
                    "The selected Lyria model is unsupported.",
                    cue_index,
                    event_id,
                    field=f"production.music_cues[{cue_index}].model",
                )
            default_gain_db = -14.0 if cue_type == "underscore" else -16.0
            gain = cue.get("gain_db", default_gain_db)
            if (
                isinstance(gain, bool)
                or not isinstance(gain, (int, float))
                or not math.isfinite(gain)
                or not -60 <= gain <= 24
            ):
                music_error(
                    "music_cue_invalid",
                    "Music gain must be between -60 and +24 dB.",
                    cue_index,
                    event_id,
                    field=f"production.music_cues[{cue_index}].gain_db",
                )
            default_duck_db = -4.0 if cue_type == "underscore" else -2.0
            duck_db = cue.get("duck_db", default_duck_db)
            if (
                isinstance(duck_db, bool)
                or not isinstance(duck_db, (int, float))
                or not math.isfinite(duck_db)
                or not -18 <= duck_db <= 0
            ):
                music_error(
                    "music_cue_invalid",
                    "Music ducking must be between -18 and 0 dB.",
                    cue_index,
                    event_id,
                    field=f"production.music_cues[{cue_index}].duck_db",
                )
            synthesis_duration = (
                min(float(duration), 180.0)
                if cue_type == "underscore"
                else float(duration)
            )
            asset = _safe_asset_audio(
                self.library,
                cue.get("asset_id"),
                source["metadata"]["theme_id"],
                expected_categories={"music", "musical_transition"},
            ) if cue.get("asset_id") else None
            if cue.get("asset_id") and asset is None and cue.get("essential") is True:
                music_error(
                    "essential_music_missing",
                    "An essential music cue has no approved local recording.",
                    cue_index,
                    event_id,
                    field=f"production.music_cues[{cue_index}].asset_id",
                )
            if asset:
                model = asset["asset"].get("model")
                if model in counts:
                    counts[model]["reuse"] += 1
                music_plan.append({
                    **{
                        "event_id": cue["event_id"],
                        "start_seconds": float(start),
                        "duration_seconds": float(duration),
                        "cue_type": cue_type,
                    },
                    "asset_id": cue["asset_id"],
                    "model": model,
                    "reuse": True,
                    "essential": cue.get("essential") is True,
                    "gain_db": gain,
                    "duck_db": duck_db,
                    "fade_in_seconds": float(fade_in),
                    "fade_out_seconds": float(fade_out),
                    "loop": loop,
                    "cover_scene": cover_scene,
                    "crossfade_ms": crossfade_ms,
                })
                continue
            if cue.get("asset_id"):
                if cue.get("essential") is True:
                    music_error(
                        "essential_music_missing",
                        "An essential music cue has no approved local recording.",
                        cue_index,
                        event_id,
                        field=f"production.music_cues[{cue_index}].asset_id",
                    )
                warnings.append("optional_music_asset_missing")
            theme_id = str(source["metadata"]["theme_id"]).casefold()
            seasonal_music = (
                theme_id in CHRISTMAS_MUSIC_THEMES
                or theme_id in {"11", "12", "13"}
            )
            try:
                prompt = _safe_prompt(
                    cue.get("prompt"),
                    answers,
                    seasonal_music=seasonal_music,
                )
            except BatchProductionError as error:
                raise BatchProductionError(
                    error.code,
                    (
                        f"{error} Field: "
                        f"production.music_cues[{cue_index}].prompt. "
                        f"Event ID: {event_id}."
                    ),
                    stage=error.stage,
                    details={
                        "field": f"production.music_cues[{cue_index}].prompt",
                        "event_id": event_id,
                    },
                    next_action=error.next_action,
                ) from error
            model = audio_collections.select_lyria_model(
                synthesis_duration, model_override=cue.get("model")
            )
            if (
                model == audio_collections.LYRIA_3_CLIP_MODEL
                and synthesis_duration > 30
            ):
                raise BatchProductionError(
                    "music_duration_invalid",
                    "Lyria Clip Preview supports no more than 30 seconds.",
                )
            cache_key = self._music_cache_key(
                model,
                prompt,
                synthesis_duration,
            )
            cached_music = self._read_music_cache(
                cache_key,
                model=model,
                prompt=prompt,
                duration=synthesis_duration,
                include_audio=False,
            )
            in_plan_cache_hit = False
            if cached_music is not None:
                counts[model]["reuse"] += 1
                music_cache_by_cue[str(cue_index)] = {
                    "key_sha256": cache_key,
                    "content_sha256": cached_music["content_sha256"],
                }
            elif cache_key in planned_music_cache_keys:
                counts[model]["reuse"] += 1
                in_plan_cache_hit = True
            else:
                counts[model]["billable"] += 1
                planned_music_cache_keys.add(cache_key)
                if (
                    (self.music_cache_root / f"{cache_key}.json").exists()
                    or (self.music_cache_root / f"{cache_key}.wav").exists()
                ):
                    invalid_music_cache_found = True
            music_plan.append({
                "event_id": event_id,
                "start_seconds": float(start),
                "duration_seconds": float(duration),
                "synthesis_duration_seconds": synthesis_duration,
                "cue_type": cue_type,
                "model": model,
                "prompt": prompt,
                "synthesis_key_sha256": cache_key,
                "in_plan_cache_hit": in_plan_cache_hit,
                "reuse": False,
                "essential": cue.get("essential") is True,
                "gain_db": gain,
                "duck_db": duck_db,
                "fade_in_seconds": float(fade_in),
                "fade_out_seconds": float(fade_out),
                "loop": loop,
                "cover_scene": cover_scene,
                "crossfade_ms": crossfade_ms,
                **(
                    {"music_cache": music_cache_by_cue[str(cue_index)]}
                    if str(cue_index) in music_cache_by_cue
                    else {}
                ),
            })
        if invalid_music_cache_found:
            warnings.append("invalid_music_cache_ignored")
        multi_speaker_groups = {}
        if combine_two_speaker_scenes:
            anchor_event_defaults = _sfx_anchor_event_defaults(required)
            timed_sfx_events = {
                event_id
                for anchor, cue in sfx.items()
                if isinstance(cue, dict)
                and cue.get("asset_id")
                for event_id in [
                    cue.get(
                        "event_id",
                        anchor_event_defaults.get(anchor),
                    )
                ]
                if isinstance(event_id, str)
            }
            timed_sfx_events.update(
                cue.get("event_id")
                for cue in production.get("sfx_cues", [])
                if isinstance(cue, dict)
                and cue.get("loop") is not True
                and isinstance(cue.get("event_id"), str)
            )
            seen_multi_speaker_keys = set()
            for event_id, turns in sorted(
                scripts.items(),
                key=lambda item: (item[0].startswith("replay:"), item[0]),
            ):
                if event_id in timed_sfx_events:
                    continue
                isolated_turns = set()
                for sfx_index, item in enumerate(turns):
                    if (
                        not isinstance(item, dict)
                        or item.get("type") != "sfx"
                        or item.get("overlap_mode") != "under_next_turn"
                    ):
                        continue
                    target = next(
                        (
                            candidate_index
                            for candidate_index in range(sfx_index + 1, len(turns))
                            if turns[candidate_index].get("type") != "sfx"
                        ),
                        None,
                    )
                    if target is not None:
                        isolated_turns.add(target)
                event_groups = []
                index = 0
                while index < len(turns):
                    first = turns[index]
                    first_key = f"{event_id}\0{index}"
                    if (
                        not isinstance(first, dict)
                        or first.get("type") == "sfx"
                        or first.get("role") == "operator"
                        or first.get("voice_id") == "Kore"
                        or index in isolated_turns
                        or reusable_by_turn.get(first_key)
                    ):
                        index += 1
                        continue
                    candidate_indices = [index]
                    speaker_order = [first["speaker_id"]]
                    voice_by_speaker = {first["speaker_id"]: first["voice_id"]}
                    combined_text = len(first["text"])
                    payload_chars = combined_text + len(
                        render_tts_prompt(
                            first["text"],
                            _turn_tts_direction(first),
                        )["style"]
                    )
                    model = tts_models_by_turn[first_key]
                    effect = first.get("voice_effect", "none")
                    next_index = index + 1
                    while next_index < len(turns) and len(candidate_indices) < multi_speaker_turn_cap:
                        next_turn = turns[next_index]
                        next_key = f"{event_id}\0{next_index}"
                        if (
                            not isinstance(next_turn, dict)
                            or next_turn.get("type") == "sfx"
                            or next_turn.get("role") == "operator"
                            or next_turn.get("voice_id") == "Kore"
                            or next_index in isolated_turns
                            or reusable_by_turn.get(next_key)
                            or next_turn["speaker_id"] == speaker_order[-1]
                            or tts_models_by_turn[next_key] != model
                            or next_turn.get("voice_effect", "none") != effect
                        ):
                            break
                        next_speakers = set(speaker_order) | {next_turn["speaker_id"]}
                        if len(next_speakers) > 2:
                            break
                        prior_voice = voice_by_speaker.get(next_turn["speaker_id"])
                        if (
                            prior_voice is not None
                            and prior_voice != next_turn["voice_id"]
                        ):
                            break
                        next_text = combined_text + len(next_turn["text"])
                        next_payload = payload_chars + len(next_turn["text"]) + len(
                            render_tts_prompt(
                                next_turn["text"],
                                _turn_tts_direction(next_turn),
                            )["style"]
                        )
                        if (
                            next_text > MAX_MULTI_SPEAKER_TEXT_CHARS
                            or next_payload > MAX_MULTI_SPEAKER_PAYLOAD_CHARS
                        ):
                            break
                        candidate_indices.append(next_index)
                        speaker_order.append(next_turn["speaker_id"])
                        voice_by_speaker[next_turn["speaker_id"]] = (
                            next_turn["voice_id"]
                        )
                        combined_text = next_text
                        payload_chars = next_payload
                        next_index += 1
                    speaker_ids = list(dict.fromkeys(speaker_order))
                    voice_ids = [voice_by_speaker[key] for key in speaker_ids]
                    if (
                        len(candidate_indices) < 2
                        or len(speaker_ids) != 2
                        or len(set(voice_ids)) != 2
                    ):
                        index += 1
                        continue
                    turn_keys = [
                        f"{event_id}\0{turn_index}"
                        for turn_index in candidate_indices
                    ]
                    group_turns = [
                        turns[turn_index] for turn_index in candidate_indices
                    ]
                    cache_key = _multi_speech_cache_key(group_turns, model)
                    cached_group = self._read_speech_cache(
                        cache_key,
                        include_audio=False,
                    )
                    if cached_group is None and any(
                        (self.speech_cache_root / f"{cache_key}{suffix}").exists()
                        for suffix in (".json", ".master.wav", ".telephone.wav")
                    ):
                        warnings.append("invalid_speech_cache_ignored")
                    cache_reference = (
                        {
                            "key_sha256": cache_key,
                            "master_sha256": cached_group["master_sha256"],
                            "telephone_sha256": cached_group[
                                "telephone_sha256"
                            ],
                        }
                        if cached_group is not None
                        else None
                    )
                    previous_billable = sum(
                        key not in speech_cache_by_turn
                        for key in turn_keys
                    )
                    in_plan_cache_hit = cache_key in seen_multi_speaker_keys
                    if (
                        cached_group is None
                        and not in_plan_cache_hit
                        and previous_billable <= 1
                    ):
                        index += 1
                        continue
                    speakers = [
                        {
                            "speaker_id": speaker_id,
                            "voice_id": voice_by_speaker[speaker_id],
                            "voice_effect": effect,
                            "tts_model": model,
                        }
                        for speaker_id in speaker_ids
                    ]
                    group = {
                        "turn_indices": candidate_indices,
                        "turn_count": len(candidate_indices),
                        "model": model,
                        "voice_effect": effect,
                        "speakers": speakers,
                        "speaker_voices": {
                            speaker_id: voice_by_speaker[speaker_id]
                            for speaker_id in speaker_ids
                        },
                        "cache_key_sha256": cache_key,
                        "speech_cache": cache_reference,
                        "in_plan_cache_hit": in_plan_cache_hit,
                        "previous_billable": previous_billable,
                    }
                    event_groups.append(group)
                    seen_multi_speaker_keys.add(cache_key)
                    index = candidate_indices[-1] + 1
                if event_groups:
                    multi_speaker_groups[event_id] = event_groups
        grouped_turn_keys = {
            f"{event_id}\0{turn_index}"
            for event_id, groups in multi_speaker_groups.items()
            for group in groups
            for turn_index in group["turn_indices"]
        }
        seen_single_speech_keys = set()
        for event_id in sorted(
            scripts,
            key=lambda value: (value.startswith("replay:"), value),
        ):
            turns = scripts[event_id]
            for turn_index, turn in enumerate(turns):
                turn_key = f"{event_id}\0{turn_index}"
                if (
                    turn.get("type") == "sfx"
                    or turn_key in grouped_turn_keys
                    or reusable_by_turn.get(turn_key)
                ):
                    continue
                model = tts_models_by_turn[turn_key]
                cache_key = self._speech_cache_key(turn, model)
                if turn_key in speech_cache_by_turn:
                    seen_single_speech_keys.add(cache_key)
                    continue
                if cache_key in seen_single_speech_keys:
                    speech_cache_by_turn[turn_key] = {
                        "key_sha256": cache_key,
                        "in_plan_cache_hit": True,
                    }
                else:
                    seen_single_speech_keys.add(cache_key)
        music_cost = sum(
            audio_collections.LYRIA_MODEL_PRICES_USD[model] * counts[model]["billable"]
            for model in LYRIA_MODELS
        )
        speech_model_breakdown = {
            model: {"planned": 0, "cached": 0, "billable": 0}
            for model in sorted(TTS_MODELS)
        }
        tts_text_tokens = {model: 0 for model in TTS_MODELS}
        tts_audio_tokens = {model: 0 for model in TTS_MODELS}
        grouped_starts = {
            (event_id, group["turn_indices"][0]): group
            for event_id, groups in multi_speaker_groups.items()
            for group in groups
        }
        for model in TTS_MODELS:
            counts[model] = {"reuse": 0, "billable": 0}
        for event_id, turns in scripts.items():
            turn_index = 0
            while turn_index < len(turns):
                group = grouped_starts.get((event_id, turn_index))
                if group is not None:
                    model = group["model"]
                    model_counts = speech_model_breakdown[model]
                    model_counts["planned"] += 1
                    if (
                        group["speech_cache"]
                        or group.get("in_plan_cache_hit")
                    ):
                        model_counts["cached"] += 1
                        counts[model]["reuse"] += 1
                    else:
                        model_counts["billable"] += 1
                        counts[model]["billable"] += 1
                        grouped_text = " ".join(
                            turns[index]["text"]
                            for index in group["turn_indices"]
                        )
                        tts_text_tokens[model] += max(
                            1,
                            math.ceil(len(grouped_text.encode("utf-8")) / 4),
                        )
                        tts_audio_tokens[model] += math.ceil(
                            max(0.5, len(grouped_text.split()) / 2.5) * 25
                        )
                    turn_index = group["turn_indices"][-1] + 1
                    continue
                turn = turns[turn_index]
                if turn.get("type") == "sfx":
                    turn_index += 1
                    continue
                turn_key = f"{event_id}\0{turn_index}"
                if reusable_by_turn.get(turn_key):
                    counts[tts_models_by_turn[turn_key]]["reuse"] += 1
                    turn_index += 1
                    continue
                model = tts_models_by_turn[turn_key]
                model_counts = speech_model_breakdown[model]
                model_counts["planned"] += 1
                if turn_key in speech_cache_by_turn:
                    model_counts["cached"] += 1
                    counts[model]["reuse"] += 1
                    turn_index += 1
                    continue
                model_counts["billable"] += 1
                counts[model]["billable"] += 1
                tts_text_tokens[model] += max(
                        1,
                        math.ceil(len(turn["text"].encode("utf-8")) / 4),
                    )
                estimated_seconds = max(0.5, len(turn["text"].split()) / 2.5)
                tts_audio_tokens[model] += math.ceil(estimated_seconds * 25)
                turn_index += 1
        billable = sum(item["billable"] for item in counts.values())
        speech_billable = sum(
            item["billable"] for item in speech_model_breakdown.values()
        )
        music_billable = sum(
            counts[model]["billable"] for model in LYRIA_MODELS
        )
        if billable != speech_billable + music_billable:
            raise BatchProductionError(
                "request_accounting_invalid",
                "Planned billable request totals do not match the speech and music breakdown.",
            )
        if billable > MAX_PROVIDER_REQUESTS:
            raise BatchProductionError(
                "request_limit_exceeded",
                "The batch exceeds the maximum supported provider request count.",
            )
        pricing_before_2027 = datetime.now(timezone.utc).date() <= date(2026, 12, 31)
        audio_token_prices = {
            "gemini-3.8-flash-tts": 9.0 if pricing_before_2027 else 18.0,
            "gemini-3.8-flash-lite-tts": 6.0 if pricing_before_2027 else 12.0,
        }
        tts_model_costs = {
            model: round(
                (
                    tts_text_tokens[model]
                    * TTS_PRICE_PER_MILLION_TEXT_TOKENS
                    + tts_audio_tokens[model] * audio_token_prices[model]
                )
                / 1_000_000,
                4,
            )
            for model in TTS_MODELS
        }
        estimated_tts_cost = (
            sum(tts_model_costs.values())
        )
        complete_cost_estimate = round(music_cost + estimated_tts_cost, 4)
        planned_multi_speaker_calls = sum(
            group.get("speech_cache") is None
            and not group.get("in_plan_cache_hit")
            for groups in multi_speaker_groups.values()
            for group in groups
        )
        requests_saved_by_batching = sum(
            max(0, group.get("previous_billable", 0) - 1)
            for groups in multi_speaker_groups.values()
            for group in groups
            if (
                group.get("speech_cache") is None
                and not group.get("in_plan_cache_hit")
            )
        )
        planned_speech_calls = sum(
            counts["billable"] for counts in speech_model_breakdown.values()
        )
        planned_single_speaker_calls = max(
            0,
            planned_speech_calls - planned_multi_speaker_calls,
        )
        history_entries = []
        history_lookup_warning = None
        if self.store is not None and callable(
            getattr(self.store, "history_entries_for_preflight", None)
        ):
            try:
                history_entries = self.store.history_entries_for_preflight()
            except (OSError, RuntimeError, ValueError) as error:
                history_lookup_warning = type(error).__name__
        variety_warnings, code_collision_warnings = (
            history_ledger.variety_advisories(
                source,
                history_entries,
                audio_script=production.get("audio_script"),
            )
        )
        variety_warnings.extend(code_collision_warnings)
        preflight_warnings = history_ledger.production_preflight_warnings(
            preflight_source,
            production,
            self.library,
        )
        locked_character_ids = {
            "santa_claus",
            "mrs_claus",
            "head_elf",
            "private_cat_a",
            "cat_a",
        }
        character_by_id = {
            item.get("id"): item
            for item in source.get("characters", [])
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        lite_assigned_locked = any(
            tts_models_by_turn.get(f"{event_id}\0{turn_index}")
            == "gemini-3.8-flash-lite-tts"
            and (
                turn.get("role") == "operator"
                or turn.get("voice_id") == "Kore"
                or turn.get("speaker_id") in locked_character_ids
                or character_by_id.get(turn.get("speaker_id"), {}).get("id")
                in locked_character_ids
            )
            for event_id, turns in scripts.items()
            for turn_index, turn in enumerate(turns)
            if turn.get("type") != "sfx"
        )
        for model, label in (
            ("gemini-3.8-flash-tts", "3.8 Flash"),
            ("gemini-3.8-flash-lite-tts", "3.8 Flash-Lite"),
        ):
            if speech_model_breakdown[model]["billable"] > 100:
                preflight_warnings.append(
                    f"{label} exceeds 100/day Tier 1 quota "
                    f"({speech_model_breakdown[model]['billable']} billable requests)."
                )
        if lite_assigned_locked:
            preflight_warnings.append(
                "Flash-Lite is assigned to the Operator or a locked recurring character; use 3.8 Flash for those roles."
            )
        preflight_warnings = list(dict.fromkeys(preflight_warnings))
        if history_lookup_warning:
            variety_warnings = [
                warning
                for warning in variety_warnings
                if not warning.startswith((
                    "Puzzle mechanics:",
                    "Puzzle-family overlap:",
                    "Puzzle-family overlap warning:",
                ))
            ]
            variety_warnings.extend([
                "Puzzle mechanics: FAIL — the recent History Ledger could not be checked.",
                "Puzzle-family overlap: not evaluated because the recent History Ledger could not be checked.",
            ])
            variety_warnings.append(
                "The local history ledger could not be checked for variety or code collisions. "
                "Refresh History after storage is healthy and check this draft again."
            )
        descriptor = {
            "adventure": source,
            "production": production,
            "events": required,
            "script": scripts,
            "audio_script": authored_audio_script,
            "reusable": reusable_by_turn,
            "reusable_revisions": reusable_revisions_by_turn,
            "selected_reusable_phrases": selected_phrase_assets,
            "shared_assets": shared_phrase_assets,
            "speech_cache": speech_cache_by_turn,
            "multi_speaker_groups": multi_speaker_groups,
            "combine_two_speaker_scenes": combine_two_speaker_scenes,
            "music_cache_by_cue": music_cache_by_cue,
            "tts_models": tts_models_by_turn,
            "offline_assets": offline_assets,
            "music": music_plan,
            "model_counts": counts,
            "speech_model_breakdown": speech_model_breakdown,
            "multi_speaker_call_count": sum(
                len(groups) for groups in multi_speaker_groups.values()
            ),
            "planned_single_speaker_calls": planned_single_speaker_calls,
            "planned_multi_speaker_calls": planned_multi_speaker_calls,
            "requests_saved_by_batching": requests_saved_by_batching,
            "estimated_cost_usd": {
                "known_lyria_usd": round(music_cost, 2),
                "estimated_tts_usd": round(estimated_tts_cost, 4),
                "speech_by_model_usd": tts_model_costs,
                "total_usd": complete_cost_estimate,
            },
            "warnings": warnings,
            "variety_advisories": variety_warnings,
            "production_preflight_warnings": preflight_warnings,
        }
        plan_hash = _sha256(_canonical_json(descriptor))
        plan_path = self.plans_root / f"{plan_hash}.json"
        persisted_descriptor = {**descriptor, "plan_hash": plan_hash}
        if plan_path.exists():
            try:
                existing_descriptor = json.loads(
                    plan_path.read_text(encoding="utf-8")
                )
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
                raise BatchProductionError(
                    "plan_hash_mismatch",
                    "The existing local plan descriptor could not be verified.",
                    stage="plan",
                ) from error
            if not _plan_descriptor_matches_hash(existing_descriptor, plan_hash):
                raise BatchProductionError(
                    "plan_hash_mismatch",
                    "The existing local plan descriptor does not match its approved hash.",
                    stage="plan",
                )
            if existing_descriptor.get("plan_hash") != plan_hash:
                _atomic_write(plan_path, _canonical_json(persisted_descriptor))
        else:
            _atomic_write(plan_path, _canonical_json(persisted_descriptor))
        public = {
            "status": "plan",
            "plan_hash": plan_hash,
            "event_count": len(required),
            "stage_count": len(case["stages"]),
            "request_count": billable,
            "reused_count": sum(item["reuse"] for item in counts.values()),
            "model_counts": counts,
            "speech_model_breakdown": speech_model_breakdown,
            "multi_speaker_call_count": sum(
                len(groups) for groups in multi_speaker_groups.values()
            ),
            "planned_single_speaker_calls": planned_single_speaker_calls,
            "planned_multi_speaker_calls": planned_multi_speaker_calls,
            "requests_saved_by_batching": requests_saved_by_batching,
            "estimated_cost_usd": {
                "known_lyria_usd": round(music_cost, 2),
                "estimated_tts_usd": round(estimated_tts_cost, 4),
                "speech_by_model_usd": tts_model_costs,
                "estimated_tts_input_tokens": tts_text_tokens,
                "estimated_tts_audio_tokens": tts_audio_tokens,
                "tts_pricing": (
                    "Audio tokens: Flash $9/M and Flash-Lite $6/M through 31 Dec 2026; "
                    "Flash $18/M and Flash-Lite $12/M from 1 Jan 2027. "
                    "Text tokens estimated at $0.50/M."
                ),
                "pricing_source": TTS_PRICING_SOURCE,
                "total_usd": complete_cost_estimate,
            },
            "warnings": warnings,
            "variety_advisories": variety_warnings,
            "production_preflight_warnings": preflight_warnings,
            "initial_state": False,
            "provider_calls": 0,
            "network_free": True,
            "report_available": True,
            "character_tts_model": character_tts_model,
            "operator_tts_model": operator_tts_model,
            "voice_reuse_mode": voice_reuse_mode,
            "combine_two_speaker_scenes": combine_two_speaker_scenes,
            "multi_speaker_turn_cap": multi_speaker_turn_cap,
            "reusable_phrases": [
                {
                    "event_id": item["event_id"],
                    "turn_index": item["turn_index"],
                    "slot": item["slot"],
                    "theme_scope": item["theme_scope"],
                    "role": item["role"],
                    "character_id": item["character_id"],
                    "asset_id": item["asset_id"],
                    "revision": item["revision"],
                }
                for item in selected_phrase_assets
            ],
        }
        return public

    def create_phrase_plan(self, phrases, tts_model=None):
        try:
            descriptor, public = self._create_phrase_plan(phrases, tts_model)
            plan_hash = public["plan_hash"]
            _atomic_write(
                self.phrase_plans_root / f"{plan_hash}.json",
                _canonical_json(descriptor),
            )
            self._write_phrase_plan_report(public)
            return public
        except BatchProductionError as error:
            self._write_phrase_batch_failure(error.code, error.stage)
            raise
        except Exception as error:
            self._write_phrase_batch_failure(
                "phrase_plan_local_failure",
                "plan",
                error_type=type(error).__name__,
            )
            raise BatchProductionError(
                "phrase_plan_local_failure",
                "The local phrase plan could not be validated or saved.",
                stage="plan",
            ) from None

    def _create_phrase_plan(self, phrases, tts_model):
        if not isinstance(phrases, list) or not phrases:
            raise BatchProductionError(
                "phrase_batch_invalid",
                "Choose a JSON batch containing one or more voice phrases.",
            )
        if len(phrases) > MAX_VOICE_PHRASES_PER_BATCH:
            raise BatchProductionError(
                "phrase_batch_too_large",
                "A batch can contain no more than 40 phrases. Split the JSON into smaller batches.",
                details={"maximum_phrases": MAX_VOICE_PHRASES_PER_BATCH},
            )
        selected_model = (
            self.operator_tts_model if tts_model is None else tts_model
        )
        if (
            not isinstance(selected_model, str)
            or selected_model not in audio_library.VOICE_PHRASE_MODELS
        ):
            raise BatchProductionError(
                "phrase_tts_model_invalid",
                "Choose 3.8 Flash or 3.8 Flash-Lite for reusable voice phrase production.",
            )
        active_themes = {
            theme["id"]
            for theme in self.library.selectable_themes()
            if isinstance(theme, dict) and isinstance(theme.get("id"), str)
        }
        required_fields = {
            "slug",
            "title",
            "phrase_slot",
            "theme_scope",
            "role",
            "character_id",
            "voice_id",
            "spoken_text",
        }
        allowed_fields = required_fields | {
            "performance_direction",
            "tts_model",
        }
        normalized = []
        for index, phrase in enumerate(phrases):
            if not isinstance(phrase, dict) or required_fields - set(phrase):
                raise BatchProductionError(
                    "phrase_entry_invalid",
                    f"Phrase {index + 1} is missing required structured fields.",
                    details={"phrase_index": index},
                )
            if set(phrase) - allowed_fields:
                raise BatchProductionError(
                    "phrase_entry_invalid",
                    f"Phrase {index + 1} contains unsupported fields.",
                    details={"phrase_index": index},
                )
            slug = phrase.get("slug")
            title = phrase.get("title")
            slot = phrase.get("phrase_slot")
            theme_scope = phrase.get("theme_scope")
            role = phrase.get("role")
            character_id = phrase.get("character_id")
            voice_id = phrase.get("voice_id")
            spoken_text = phrase.get("spoken_text")
            if (
                not isinstance(slug, str)
                or not re.fullmatch(r"[a-z0-9]+(?:[_-][a-z0-9]+)*", slug)
                or not isinstance(title, str)
                or not title.strip()
                or len(title.strip()) > 120
                or audio_library.title_case_display_name(title.strip()) != title.strip()
            ):
                raise BatchProductionError(
                    "phrase_naming_invalid",
                    f"Phrase {index + 1} needs a lowercase stable slug and a Title Case title.",
                    details={"phrase_index": index},
                )
            if (
                not isinstance(slot, str)
                or slot not in audio_library.VOICE_PHRASE_SLOTS
            ):
                raise BatchProductionError(
                    "phrase_slot_invalid",
                    f"Phrase {index + 1} uses an unsupported phrase slot.",
                    details={"phrase_index": index},
                )
            if (
                not isinstance(theme_scope, str)
                or (
                    theme_scope != "generic"
                    and theme_scope not in active_themes
                )
            ):
                raise BatchProductionError(
                    "phrase_theme_invalid",
                    f"Phrase {index + 1} needs generic scope or an active canonical theme.",
                    details={"phrase_index": index},
                )
            if not isinstance(role, str) or role not in {
                "operator",
                "character",
                "narrator",
            }:
                raise BatchProductionError(
                    "phrase_role_invalid",
                    (
                        f"Phrase {index + 1} role must be operator, character, "
                        "or narrator."
                    ),
                    details={"phrase_index": index},
                )
            if (
                not isinstance(voice_id, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", voice_id)
                or (role == "operator" and voice_id != "Kore")
                or (role != "operator" and voice_id == "Kore")
            ):
                raise BatchProductionError(
                    "phrase_voice_invalid",
                    (
                        f"Phrase {index + 1} must use Kore for the Operator; "
                        "Kore is reserved for that role."
                    ),
                    details={"phrase_index": index},
                )
            if role == "operator":
                if character_id != "operator":
                    raise BatchProductionError(
                        "phrase_character_invalid",
                        f"Phrase {index + 1} must use character_id operator for the Operator role.",
                        details={"phrase_index": index},
                    )
            elif (
                not isinstance(character_id, str)
                or character_id == "operator"
                or not re.fullmatch(r"[a-z0-9]+(?:[_-][a-z0-9]+)*", character_id)
            ):
                raise BatchProductionError(
                    "phrase_character_invalid",
                    f"Phrase {index + 1} needs a stable character_id.",
                    details={"phrase_index": index},
                )
            if (
                not isinstance(spoken_text, str)
                or not spoken_text.strip()
                or len(spoken_text.strip()) > 800
            ):
                raise BatchProductionError(
                    "phrase_text_invalid",
                    f"Phrase {index + 1} spoken_text must contain 1 to 800 characters.",
                    details={"phrase_index": index},
                )
            custom_direction = phrase.get("performance_direction", "")
            if (
                not isinstance(custom_direction, str)
                or len(custom_direction.strip()) > MAX_PERFORMANCE_DIRECTION_CHARS
            ):
                raise BatchProductionError(
                    "phrase_direction_invalid",
                    (
                        f"Phrase {index + 1} performance_direction may contain "
                        "no more than "
                        f"{MAX_PERFORMANCE_DIRECTION_CHARS:,} characters."
                    ),
                    details={"phrase_index": index},
                )
            model = phrase.get("tts_model", selected_model)
            if (
                not isinstance(model, str)
                or model not in audio_library.VOICE_PHRASE_MODELS
            ):
                raise BatchProductionError(
                    "phrase_tts_model_invalid",
                    f"Phrase {index + 1} selects an unsupported Gemini 3.8 TTS model.",
                    details={"phrase_index": index},
                )
            direction = _without_operator_direction(custom_direction, role)
            if role == "operator" and not direction:
                direction = DEFAULT_OPERATOR_PERFORMANCE_DIRECTION
            scope_segment = "generic" if theme_scope == "generic" else theme_scope
            asset_prefix = {
                "operator": "operator",
                "character": "character",
                "narrator": "narrator",
            }[role]
            asset_id = (
                f"operator.{slot}.{scope_segment}.{slug}"
                if role == "operator"
                else (
                    f"{asset_prefix}.{character_id}.{slot}."
                    f"{scope_segment}.{slug}"
                )
            )
            if not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id):
                raise BatchProductionError(
                    "phrase_naming_invalid",
                    f"Phrase {index + 1} does not produce a valid stable Sound Archive ID.",
                    details={"phrase_index": index},
                )
            metadata = {
                "display_name": title.strip(),
                "category": "reusable_speech",
                "themes": [theme_scope] if theme_scope != "generic" else [],
                "characters": [character_id] if role != "operator" else [],
                "description": (
                    "Reusable, telephone-ready voice phrase prepared for "
                    f"the {slot.replace('_', ' ')} slot."
                ),
                "intended_use": (
                    "Use only for an explicitly selected matching story phrase slot."
                ),
                "speech_overlap_behavior": "never_overlap_dialogue",
                "default_gain_db": -3.0,
                "loop_suitable": False,
                "enabled": True,
                "source": f"Gemini {model} reusable voice phrase production",
                "attribution": "Generated using the owner's explicitly approved TTS request.",
                "licence": "Owner-managed generated recording; review applicable provider terms.",
                "owner_supplied": False,
                "phrase_slot": slot,
                "theme_scope": theme_scope,
                "role": role,
                "character_id": character_id,
                "voice_id": voice_id,
                "tts_model": model,
                "spoken_text": spoken_text.strip(),
                "performance_direction": direction,
            }
            normalized.append({
                "phrase_index": index,
                "title": title.strip(),
                "asset_id": asset_id,
                "phrase_slot": slot,
                "theme_scope": theme_scope,
                "role": role,
                "character_id": character_id,
                "voice_id": voice_id,
                "tts_model": model,
                "spoken_text": spoken_text.strip(),
                "performance_direction": direction,
                "metadata": metadata,
            })

        all_assets = {
            asset["id"]: asset
            for asset in self.library.list_assets(include_disabled=True)
        }
        enabled_phrases = [
            asset
            for asset in all_assets.values()
            if asset.get("enabled") is True
            and asset.get("phrase_slot")
            and asset.get("role") in {"operator", "character", "narrator"}
        ]
        existing_by_tuple = {}
        for asset in enabled_phrases:
            key = (
                asset.get("role"),
                asset.get("character_id"),
                asset.get("voice_id"),
                asset.get("tts_model"),
                asset.get("spoken_text"),
            )
            existing_by_tuple.setdefault(key, asset)
        in_batch_ids = {}
        in_batch_tuples = {}
        items = []
        for phrase in normalized:
            tuple_key = (
                phrase["role"],
                phrase["character_id"],
                phrase["voice_id"],
                phrase["tts_model"],
                phrase["spoken_text"],
            )
            existing = all_assets.get(phrase["asset_id"])
            if existing and existing.get("phrase_slot") and existing.get("enabled"):
                duplicate = existing
                skip_reason = "This enabled Sound Archive phrase already uses the asset ID."
            elif tuple_key in existing_by_tuple:
                duplicate = existing_by_tuple[tuple_key]
                skip_reason = "An enabled Sound Archive phrase already has the same role, voice, model, and wording."
            elif phrase["asset_id"] in in_batch_ids:
                prior = in_batch_ids[phrase["asset_id"]]
                if (
                    (
                        prior["role"],
                        prior["character_id"],
                        prior["voice_id"],
                        prior["tts_model"],
                        prior["spoken_text"],
                    )
                    != tuple_key
                ):
                    raise BatchProductionError(
                        "phrase_asset_id_conflict",
                        "Two different phrases in this batch produce the same Sound Archive ID. Use distinct slugs.",
                        details={
                            "phrase_index": phrase["phrase_index"],
                            "conflicting_phrase_index": prior["phrase_index"],
                        },
                    )
                duplicate = None
                skip_reason = "This asset ID is already present earlier in the batch."
                phrase["duplicate_item_index"] = prior["phrase_index"]
            elif tuple_key in in_batch_tuples:
                prior = in_batch_tuples[tuple_key]
                duplicate = None
                skip_reason = "This wording is already present earlier in the batch."
                phrase["duplicate_item_index"] = prior["phrase_index"]
            else:
                duplicate = None
                skip_reason = None
            if existing and not existing.get("phrase_slot") and duplicate is None:
                raise BatchProductionError(
                    "phrase_asset_id_conflict",
                    "A phrase asset ID is already used by a different Sound Archive recording.",
                    details={"phrase_index": phrase["phrase_index"]},
                )
            if duplicate is not None:
                phrase["status"] = "skip_existing"
                phrase["skip_reason"] = skip_reason
                phrase["asset_id"] = duplicate["id"]
                phrase["existing_revision"] = duplicate["revision"]
                phrase["existing_metadata_revision"] = duplicate.get(
                    "metadata_revision"
                )
                phrase["existing_enabled"] = duplicate.get("enabled") is True
                phrase["existing_approval_status"] = (
                    duplicate.get("technical_metadata", {}).get(
                        "approval_status"
                    )
                )
            elif phrase.get("duplicate_item_index") is not None:
                phrase["status"] = "skip_existing"
                phrase["skip_reason"] = skip_reason
                phrase["asset_id"] = (
                    normalized[phrase["duplicate_item_index"]]["asset_id"]
                )
                phrase["existing_revision"] = None
            else:
                phrase["status"] = "pending"
                phrase["skip_reason"] = None
                phrase["replace_existing"] = bool(
                    existing and existing.get("phrase_slot")
                )
                phrase["existing_metadata_revision"] = (
                    existing.get("metadata_revision") if existing else None
                )
                in_batch_ids[phrase["asset_id"]] = phrase
                in_batch_tuples[tuple_key] = phrase
            items.append(phrase)

        request_count = sum(item["status"] == "pending" for item in items)
        skipped_count = len(items) - request_count
        descriptor = {
            "schema_version": 1,
            "selected_tts_model": selected_model,
            "items": items,
            "request_count": request_count,
            "skipped_count": skipped_count,
        }
        plan_hash = _sha256(_canonical_json(descriptor))
        descriptor["plan_hash"] = plan_hash
        plan_hash = _sha256(_canonical_json({
            key: value for key, value in descriptor.items() if key != "plan_hash"
        }))
        descriptor["plan_hash"] = plan_hash
        public_items = [
            {
                "phrase_index": item["phrase_index"],
                "title": item["title"],
                "asset_id": item["asset_id"],
                "phrase_slot": item["phrase_slot"],
                "theme_scope": item["theme_scope"],
                "role": item["role"],
                "character_id": item["character_id"],
                "voice_id": item["voice_id"],
                "tts_model": item["tts_model"],
                "status": item["status"],
                "skip_reason": item["skip_reason"],
                "revision": item.get("existing_revision"),
            }
            for item in items
        ]
        return descriptor, {
            "status": "plan",
            "plan_hash": plan_hash,
            "phrase_count": len(items),
            "request_count": request_count,
            "skipped_count": skipped_count,
            "selected_tts_model": selected_model,
            "items": public_items,
            "summary": (
                f"{len(items)} phrase(s) planned: {request_count} paid request(s), "
                f"{skipped_count} skipped because an enabled archive phrase or an earlier batch entry already provides it."
            ),
            "provider_calls": 0,
            "network_free": True,
            "report_available": True,
        }

    def _load_phrase_plan(self, plan_hash):
        if not isinstance(plan_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", plan_hash):
            raise BatchProductionError(
                "phrase_plan_hash_invalid",
                "A valid reusable phrase plan hash is required.",
            )
        try:
            descriptor = json.loads(
                (self.phrase_plans_root / f"{plan_hash}.json").read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise BatchProductionError(
                "phrase_plan_unavailable",
                "The saved reusable phrase plan is unavailable; create a fresh plan.",
            ) from None
        expected_hash = _sha256(_canonical_json({
            key: value for key, value in descriptor.items() if key != "plan_hash"
        }))
        if descriptor.get("plan_hash") != plan_hash or expected_hash != plan_hash:
            raise BatchProductionError(
                "phrase_plan_hash_mismatch",
                "The saved reusable phrase plan failed its integrity check.",
            )
        return descriptor

    def get_phrase_plan_report(self, plan_hash):
        if not isinstance(plan_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", plan_hash):
            return None
        try:
            return (self.phrase_reports_root / f"plan-{plan_hash}.txt").read_bytes()
        except OSError:
            return None

    def start_phrase_batch_job(
        self,
        plan_hash,
        *,
        confirm_spend=False,
        approved_plan_hash=None,
        hard_request_limit=None,
    ):
        descriptor = self._load_phrase_plan(plan_hash)
        request_count = descriptor["request_count"]
        if self.options.get("batch_audio_execution_enabled") is not True:
            raise BatchProductionError(
                "provider_execution_disabled",
                "Reusable phrase generation is off. Enable Batch audio execution in add-on Configuration.",
                stage="preflight",
            )
        if not self._provider_execution_available():
            raise BatchProductionError(
                "provider_unavailable",
                "Paid reusable phrase generation needs enabled audio production and a configured provider key.",
                stage="preflight",
            )
        if (
            confirm_spend is not True
            or approved_plan_hash != plan_hash
            or type(hard_request_limit) is not int
            or not request_count <= hard_request_limit <= MAX_VOICE_PHRASES_PER_BATCH
        ):
            raise BatchProductionError(
                "spend_approval_required",
                "Phrase generation requires explicit approval for this exact plan and a hard request ceiling from the planned count through 40.",
                stage="preflight",
            )
        with self._phrase_batch_lock:
            if self._phrase_batch_worker and self._phrase_batch_worker.is_alive():
                raise BatchProductionError(
                    "worker_busy",
                    "Another reusable phrase batch is already running.",
                    stage="job_start",
                )
            if not _WORKER_GUARD.acquire(blocking=False):
                raise BatchProductionError(
                    "worker_busy",
                    "Another audio production task is already running.",
                    stage="job_start",
                )
            job_id = uuid.uuid4().hex
            job = {
                "job_id": job_id,
                "plan_hash": plan_hash,
                "status": "queued",
                "stage": "queued",
                "request_count": request_count,
                "requests_started": 0,
                "requests_counted": 0,
                "hard_request_limit": hard_request_limit,
                "approved_plan_hash": plan_hash,
                "completed_items": 0,
                "total_items": len(descriptor["items"]),
                "dismissed_review_asset_ids": [],
                "items": [
                    {
                        "phrase_index": item["phrase_index"],
                        "title": item["title"],
                        "asset_id": item["asset_id"],
                        "phrase_slot": item["phrase_slot"],
                        "theme_scope": item["theme_scope"],
                        "role": item["role"],
                        "character_id": item["character_id"],
                        "tts_model": item["tts_model"],
                        "status": item["status"],
                        "skip_reason": item.get("skip_reason"),
                        "revision": item.get("existing_revision"),
                        "metadata_revision": item.get(
                            "existing_metadata_revision"
                        ),
                        "enabled": item.get("existing_enabled"),
                        "approval_status": item.get(
                            "existing_approval_status"
                        ),
                        "duplicate_item_index": item.get("duplicate_item_index"),
                    }
                    for item in descriptor["items"]
                ],
                "in_flight": None,
                "cancel_requested": False,
                "failures": [],
                "started_at": time.time(),
                "updated_at": time.time(),
                "outcome": None,
                "next_action": "The approved phrase batch is queued.",
            }
            self._save_phrase_batch_job(job)
            self._write_phrase_batch_report(job, descriptor)
            try:
                self._phrase_batch_worker = threading.Thread(
                    target=self._run_phrase_batch_job,
                    args=(job_id, descriptor),
                    name=f"voice-phrases-{job_id[:8]}",
                    daemon=True,
                )
                self._phrase_batch_worker.start()
            except Exception:
                job.update({
                    "status": "failed",
                    "stage": "job_start",
                    "outcome": "recoverable",
                    "next_action": (
                        "No provider request was started. Check local storage and "
                        "start a new explicitly approved phrase batch."
                    ),
                })
                self._save_phrase_batch_job(job)
                self._write_phrase_batch_report(job, descriptor)
                _WORKER_GUARD.release()
                raise BatchProductionError(
                    "phrase_job_start_failed",
                    "The phrase batch could not be started locally; no provider request was started.",
                    stage="job_start",
                ) from None
        return self.get_phrase_batch_job(job_id)

    def _phrase_job_path(self, job_id):
        return self.phrase_jobs_root / f"{job_id}.json"

    def _load_phrase_batch_job(self, job_id):
        if not re_full_job_id(job_id):
            raise BatchProductionError(
                "phrase_job_id_invalid",
                "The reusable phrase job identifier is invalid.",
            )
        try:
            job = json.loads(self._phrase_job_path(job_id).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise BatchProductionError(
                "phrase_job_unavailable",
                "The saved reusable phrase job is unavailable.",
            ) from None
        if not isinstance(job, dict) or job.get("job_id") != job_id:
            raise BatchProductionError(
                "phrase_job_unavailable",
                "The saved reusable phrase job is unavailable.",
            )
        return job

    def _save_phrase_batch_job(self, job):
        with self._phrase_batch_lock:
            path = self._phrase_job_path(job["job_id"])
            _merge_review_dismissals(path, job)
            job["updated_at"] = time.time()
            _atomic_write(path, _canonical_json(job))
            self._invalidate_job_list_cache()

    def _public_phrase_batch_job(self, job):
        public_fields = (
            "job_id",
            "plan_hash",
            "status",
            "stage",
            "request_count",
            "requests_started",
            "requests_counted",
            "hard_request_limit",
            "completed_items",
            "total_items",
            "started_at",
            "updated_at",
            "outcome",
            "next_action",
            "dismissed_review_asset_ids",
        )
        result = {
            field: copy.deepcopy(job.get(field))
            for field in public_fields
            if field in job
        }
        result["items"] = [
            {
                key: copy.deepcopy(item[key])
                for key in (
                    "phrase_index",
                    "title",
                    "asset_id",
                    "phrase_slot",
                    "theme_scope",
                    "role",
                    "character_id",
                    "tts_model",
                    "status",
                    "skip_reason",
                    "revision",
                    "metadata_revision",
                    "enabled",
                    "approval_status",
                    "quality",
                    "can_approve",
                    "error_code",
                )
                if key in item
            }
            for item in job.get("items", [])
        ]
        dismissed_values = result.get("dismissed_review_asset_ids", [])
        if not isinstance(dismissed_values, list) or any(
            not isinstance(asset_id, str)
            or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
            for asset_id in dismissed_values
        ):
            raise BatchProductionError(
                "review_queue_checkpoint_invalid",
                "The saved phrase review-queue state is invalid.",
                stage="phrase_job_read",
            )
        dismissed = set(dismissed_values)
        for item in result["items"]:
            asset_id = item.get("asset_id")
            item["review_dismissed"] = asset_id in dismissed
            asset = (
                self.library.get_asset(asset_id)
                if isinstance(asset_id, str) and asset_id
                else None
            )
            if (
                item.get("status") in {"completed", "needs_review"}
                and asset_id
                and asset is None
            ):
                item["status"] = "deleted"
                item["enabled"] = False
                item["approval_status"] = "deleted"
                item["metadata_revision"] = None
                item.pop("audio_endpoint", None)
                item.pop("disable_endpoint", None)
                continue
            if (
                item.get("status") == "needs_review"
                and asset is not None
                and (
                    type(asset.get("metadata_revision")) is not int
                    or asset["metadata_revision"] < 1
                )
            ):
                raise BatchProductionError(
                    "phrase_review_revision_unavailable",
                    "A phrase waiting for review has no valid Sound Archive revision.",
                    stage="phrase_job_read",
                    next_action=(
                        "Refresh the Sound Archive and inspect the saved phrase "
                        "before approving it."
                    ),
                )
            if asset and asset.get("category") == "reusable_speech":
                technical = asset.get("technical_metadata", {})
                if not isinstance(technical, dict):
                    technical = {}
                item["enabled"] = asset.get("enabled") is True
                item["metadata_revision"] = asset.get("metadata_revision")
                item["approval_status"] = technical.get("approval_status")
                quality_details = technical.get("quality", {})
                if not isinstance(quality_details, dict):
                    quality_details = {}
                item["quality"] = copy.deepcopy(quality_details)
                quality_status = item["quality"].get("status")
                source_clipped_fraction = item["quality"].get(
                    "source_clipped_fraction"
                )
                quality_is_approvable = (
                    quality_status == "valid"
                    or (
                        isinstance(quality_status, str)
                        and quality_status.endswith("_review")
                        and quality_status
                        not in {
                            "clipping_review",
                            "silent_or_near_silent_review",
                            "failed_review",
                            "invalid_review",
                            "unplayable_review",
                        }
                    )
                )
                if (
                    isinstance(source_clipped_fraction, (int, float))
                    and not isinstance(source_clipped_fraction, bool)
                    and source_clipped_fraction > 0.001
                ):
                    quality_is_approvable = False
                item["can_approve"] = (
                    technical.get("validation_status") == "valid"
                    and technical.get("telephone_conversion_status") == "valid"
                    and technical.get("approval_status") == "needs_review"
                    and quality_is_approvable
                )
                if (
                    item.get("status") == "needs_review"
                    and item["approval_status"] == "approved"
                    and item["enabled"] is True
                ):
                    item["status"] = "completed"
                elif (
                    item["approval_status"] == "approved"
                    and item["enabled"] is False
                ):
                    item["status"] = "disabled"
            if item.get("asset_id") and type(item.get("revision")) is int:
                item["audio_endpoint"] = (
                    f"api/assets/{item['asset_id']}/telephone"
                    f"?revision={item['revision']}"
                )
                item["disable_endpoint"] = (
                    f"api/assets/{item['asset_id']}/disable"
                )
        report_path = None
        try:
            report_path = Path(job.get("report_path", ""))
        except (TypeError, ValueError):
            pass
        result["report_available"] = bool(report_path and report_path.is_file())
        if result["report_available"]:
            result["report_endpoint"] = (
                f"api/batch-production/phrase-batches/jobs/"
                f"{job['job_id']}/report"
            )
        result["billing_uncertain"] = job.get("status") == "billing_uncertain"
        return result

    def get_phrase_batch_job(self, job_id):
        try:
            job = self._load_phrase_batch_job(job_id)
        except BatchProductionError:
            return None
        return self._public_phrase_batch_job(job)

    def review_phrase_batch_assets(
        self,
        job_id,
        asset_ids,
        *,
        action,
        expected_metadata_revisions=None,
    ):
        return self._review_batch_assets(
            "phrase",
            job_id,
            asset_ids,
            action=action,
            expected_metadata_revisions=expected_metadata_revisions,
        )

    def list_phrase_batch_jobs(self, limit=10):
        return self._cached_job_list(
            ("phrase", limit),
            (self.phrase_jobs_root, self.phrase_reports_root),
            lambda: self._read_recent_job_list(
                self.phrase_jobs_root,
                self.get_phrase_batch_job,
                limit,
            ),
        )

    def get_phrase_batch_report(self, job_id):
        if not re_full_job_id(job_id):
            return None
        try:
            return (self.phrase_reports_root / f"{job_id}.txt").read_bytes()
        except OSError:
            return None

    def cancel_phrase_batch_job(self, job_id):
        job = self._load_phrase_batch_job(job_id)
        if job.get("status") not in {"queued", "running"}:
            raise BatchProductionError(
                "phrase_job_not_cancellable",
                "Only a queued or running phrase batch can be cancelled.",
                stage="cancel",
            )
        job["cancel_requested"] = True
        job["stage"] = "cancel_requested"
        job["next_action"] = (
            "The batch will stop safely between requests; completed phrases remain saved."
        )
        self._save_phrase_batch_job(job)
        descriptor = self._load_phrase_plan(job["plan_hash"])
        self._write_phrase_batch_report(job, descriptor)
        return self._public_phrase_batch_job(job)

    def recover_phrase_batch_job(self, job_id):
        job = self._load_phrase_batch_job(job_id)
        descriptor = self._load_phrase_plan(job.get("plan_hash"))
        recoverable = [
            item
            for item in job.get("items", [])
            if item.get("status") == "audio_ready_for_recovery"
        ]
        if not recoverable:
            raise BatchProductionError(
                "phrase_audio_not_recoverable",
                "This phrase batch has no safely saved provider audio to recover locally.",
                stage="recovery",
            )
        if not _WORKER_GUARD.acquire(blocking=False):
            raise BatchProductionError(
                "worker_busy",
                "Wait for the other audio production task before recovering saved phrase audio.",
                stage="recovery",
            )
        job["status"] = "running"
        job["stage"] = "local_audio_recovery"
        job["next_action"] = "Saved provider audio is being validated and added to the Sound Archive."
        self._save_phrase_batch_job(job)
        try:
            for item in recoverable:
                try:
                    self._recover_phrase_item_audio(job, descriptor, item)
                except BatchProductionError as error:
                    self._record_phrase_local_failure(job, item, error.code, error.stage)
                    job["status"] = "failed"
                    job["outcome"] = "recoverable"
                    job["next_action"] = (
                        "The original provider audio is preserved. Correct the local "
                        "audio-library or storage issue, then retry local recovery."
                    )
                    self._save_phrase_batch_job(job)
                    self._write_phrase_batch_report(job, descriptor)
                    return self._public_phrase_batch_job(job)
            remaining = any(
                item.get("status") == "pending"
                for item in job.get("items", [])
            )
            job["status"] = "completed" if not remaining else "failed"
            job["outcome"] = "local_audio_recovered"
            job["stage"] = "recovery_complete"
            job["next_action"] = (
                "Saved phrase audio was added locally. Create a fresh plan to skip "
                "completed phrases and explicitly approve any remaining requests."
            )
            self._save_phrase_batch_job(job)
            self._write_phrase_batch_report(job, descriptor)
            return self._public_phrase_batch_job(job)
        finally:
            _WORKER_GUARD.release()

    def _run_phrase_batch_job(self, job_id, descriptor):
        acquired = False
        try:
            if not self._acquire_process_lock():
                raise BatchProductionError(
                    "worker_lock",
                    "Another audio production process holds the local worker lock.",
                    stage="worker_lock",
                )
            acquired = True
            provider = self._resolve_execute_provider()
            job = self._load_phrase_batch_job(job_id)
            job["status"] = "running"
            job["stage"] = "provider_setup"
            job["next_action"] = "The approved voice phrases are being generated and saved one at a time."
            self._save_phrase_batch_job(job)
            client = AudioProviderClient(
                provider,
                max_requests=job["hard_request_limit"],
                on_request_start=lambda count: self._checkpoint_phrase_request(
                    job_id,
                    count,
                ),
            )
            for item in descriptor["items"]:
                job = self._load_phrase_batch_job(job_id)
                current = job["items"][item["phrase_index"]]
                if current.get("status") == "skip_existing":
                    duplicate_index = current.get("duplicate_item_index")
                    if (
                        type(duplicate_index) is int
                        and 0 <= duplicate_index < len(job["items"])
                    ):
                        earlier = job["items"][duplicate_index]
                        current["asset_id"] = earlier.get("asset_id")
                        current["revision"] = earlier.get("revision")
                        current["metadata_revision"] = earlier.get(
                            "metadata_revision"
                        )
                        current["enabled"] = earlier.get("enabled")
                        current["approval_status"] = earlier.get(
                            "approval_status"
                        )
                    self._mark_phrase_item_complete(job, current)
                    self._save_phrase_batch_job(job)
                    continue
                if current.get("status") in {
                    "completed",
                    "needs_review",
                    "audio_ready_for_recovery",
                }:
                    continue
                if self._phrase_batch_cancel_requested(job_id):
                    self._finish_phrase_batch(
                        job_id,
                        descriptor,
                        "cancelled",
                        "cancelled",
                        "The batch was cancelled safely; all saved phrases remain in the Sound Archive.",
                    )
                    return
                duplicate = self._find_enabled_phrase_duplicate(item)
                if duplicate:
                    current.update({
                        "status": "skip_existing",
                        "asset_id": duplicate["id"],
                        "revision": duplicate["revision"],
                        "metadata_revision": duplicate.get(
                            "metadata_revision"
                        ),
                        "enabled": True,
                        "approval_status": duplicate.get(
                            "technical_metadata", {}
                        ).get("approval_status"),
                        "skip_reason": "An enabled duplicate was saved after this plan was created.",
                    })
                    self._mark_phrase_item_complete(job, current)
                    self._save_phrase_batch_job(job)
                    self._write_phrase_batch_report(job, descriptor)
                    continue
                if not self._wait_for_phrase_batch_slot(job_id):
                    self._finish_phrase_batch(
                        job_id,
                        descriptor,
                        "cancelled",
                        "cancelled",
                        "The batch was cancelled while waiting; saved phrases remain available.",
                    )
                    return
                current["status"] = "in_progress"
                job["stage"] = f"synthesis:{item['phrase_index'] + 1}"
                self._save_phrase_batch_job(job)
                try:
                    audio = client.synthesize_speech(
                        item["spoken_text"],
                        item["voice_id"],
                        direction=item["performance_direction"],
                        model=item["tts_model"],
                    )
                except ProviderAudioError:
                    raise
                except Exception:
                    raise BillingUncertainTimeoutError(
                        "The provider adapter failed after a request may have been sent.",
                        code="provider_error",
                    ) from None
                if not isinstance(audio, bytes) or not audio:
                    raise BillingUncertainTimeoutError(
                        "The provider returned no complete voice recording.",
                        code="incomplete_stream",
                    )
                job = self._load_phrase_batch_job(job_id)
                current = job["items"][item["phrase_index"]]
                self._save_returned_phrase_audio(job_id, current, audio)
                job["in_flight"] = None
                current["status"] = "audio_ready_for_recovery"
                job["stage"] = f"audio_validation:{item['phrase_index'] + 1}"
                self._save_phrase_batch_job(job)
                self._write_phrase_batch_report(job, descriptor)
                try:
                    self._recover_phrase_item_audio(job, descriptor, current)
                except BatchProductionError as error:
                    self._record_phrase_local_failure(
                        job,
                        current,
                        error.code,
                        error.stage,
                    )
                    job["status"] = "failed"
                    job["outcome"] = "recoverable"
                    job["stage"] = error.stage
                    job["next_action"] = (
                        "The returned provider audio was preserved locally. Fix the "
                        "audio-library or storage issue, then use Retry local save; "
                        "do not pay to synthesize this phrase again."
                    )
                    self._save_phrase_batch_job(job)
                    self._write_phrase_batch_report(job, descriptor)
                    return
                job = self._load_phrase_batch_job(job_id)
                if self._phrase_batch_cancel_requested(job_id):
                    self._finish_phrase_batch(
                        job_id,
                        descriptor,
                        "cancelled",
                        "cancelled",
                        "The batch was cancelled safely; the phrase just saved remains in the Sound Archive.",
                    )
                    return
            job = self._load_phrase_batch_job(job_id)
            has_review = any(
                item.get("status") == "needs_review"
                for item in job.get("items", [])
            )
            self._finish_phrase_batch(
                job_id,
                descriptor,
                "needs_review" if has_review else "completed",
                "needs_review" if has_review else "completed",
                (
                    "Some phrases were saved disabled for quality review. Open their "
                    "Sound Archive previews before enabling them."
                    if has_review
                    else "All generated phrases are saved in the Sound Archive."
                ),
            )
        except ProviderAudioError as error:
            job = self._load_phrase_batch_job(job_id)
            if error.code == "phrase_batch_cancelled":
                status = "cancelled"
                outcome = "cancelled"
                next_action = "The batch was cancelled safely; completed phrases remain saved."
            elif error.code == "rate_limited" and error.status_code == 429:
                status = "rate_limited"
                outcome = "recoverable"
                next_action = (
                    "The provider returned HTTP 429. No automatic retry was made. "
                    "Wait until 8:00 AM UK time / midnight Pacific Time, then create "
                    "a fresh plan; saved phrases will be skipped automatically at £0.00. "
                    "Explicitly approve only the remaining requests."
                )
            elif error.billing_uncertain:
                status = "billing_uncertain"
                outcome = "permanent_failure"
                next_action = (
                    "Do not repeat this uncertain request. Review the report and "
                    "preserve all previously saved phrases."
                )
            else:
                status = "failed"
                outcome = "recoverable"
                next_action = (
                    "Review the report and correct the provider configuration before "
                    "creating a fresh explicitly approved batch."
                )
            self._record_phrase_provider_failure(job, error, descriptor)
            job["status"] = status
            job["outcome"] = outcome
            job["stage"] = "provider_request"
            job["in_flight"] = None
            job["next_action"] = next_action
            self._save_phrase_batch_job(job)
            self._write_phrase_batch_report(job, descriptor)
        except BatchProductionError as error:
            try:
                job = self._load_phrase_batch_job(job_id)
                job["status"] = "failed"
                job["outcome"] = "recoverable"
                job["stage"] = error.stage
                job["in_flight"] = None
                job["failures"].append({
                    "code": error.code,
                    "stage": error.stage,
                    "error_type": type(error).__name__,
                    "message": str(error)[:300],
                })
                job["next_action"] = error.next_action
                self._save_phrase_batch_job(job)
                self._write_phrase_batch_report(job, descriptor)
            except (BatchProductionError, OSError):
                pass
        except Exception as error:
            try:
                job = self._load_phrase_batch_job(job_id)
                in_flight = job.get("in_flight") is not None
                job["status"] = "billing_uncertain" if in_flight else "failed"
                job["outcome"] = "permanent_failure" if in_flight else "recoverable"
                job["stage"] = "local_processing"
                job["failures"].append({
                    "code": "local_phrase_batch_failure",
                    "stage": "local_processing",
                    "error_type": type(error).__name__,
                    "billing_uncertain": in_flight,
                })
                job["next_action"] = (
                    "Do not repeat the in-flight provider request. Download the "
                    "report and preserve all completed phrases."
                    if in_flight
                    else "Download the report and check local storage before trying again."
                )
                self._save_phrase_batch_job(job)
                self._write_phrase_batch_report(job, descriptor)
            except (BatchProductionError, OSError):
                pass
        finally:
            if acquired:
                self._release_process_lock()
            with self._phrase_batch_lock:
                self._phrase_batch_worker = None
            _WORKER_GUARD.release()

    def _checkpoint_phrase_request(self, job_id, request_count):
        job = self._load_phrase_batch_job(job_id)
        if job.get("cancel_requested") is True:
            raise ProviderAudioError(
                "phrase_batch_cancelled",
                "The phrase batch was cancelled before another request started.",
            )
        item = next(
            (
                value
                for value in job["items"]
                if value.get("status") == "in_progress"
            ),
            None,
        )
        if item is None or request_count > job["hard_request_limit"]:
            raise ProviderAudioError(
                "phrase_request_limit_invalid",
                "The approved phrase request ceiling was reached.",
            )
        job["requests_started"] = request_count
        job["requests_counted"] = request_count
        job["in_flight"] = {
            "phrase_index": item["phrase_index"],
            "started_at": time.time(),
        }
        job["last_request_at"] = time.time()
        job["stage"] = f"provider_request:{item['phrase_index'] + 1}"
        self._save_phrase_batch_job(job)

    def _phrase_batch_cancel_requested(self, job_id):
        try:
            return self._load_phrase_batch_job(job_id).get("cancel_requested") is True
        except BatchProductionError:
            return True

    def _wait_for_phrase_batch_slot(self, job_id):
        while True:
            if self._phrase_batch_cancel_requested(job_id):
                return False
            job = self._load_phrase_batch_job(job_id)
            last_request_at = job.get("last_request_at")
            if type(last_request_at) not in {int, float}:
                return True
            remaining = max(
                0.0,
                self.tts_request_interval_seconds
                - max(0.0, time.time() - last_request_at),
            )
            if remaining <= 0:
                return True
            time.sleep(min(remaining, TTS_PACING_CHECK_INTERVAL_SECONDS))

    def _save_returned_phrase_audio(self, job_id, item, content):
        directory = self.phrase_jobs_root / job_id / "returned-audio"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / f"{item['phrase_index']:02d}.audio"
        _atomic_write(path, content)
        item["returned_audio_sha256"] = _sha256(content)

    def _recover_phrase_item_audio(self, job, descriptor, item):
        plan_item = descriptor["items"][item["phrase_index"]]
        path = (
            self.phrase_jobs_root
            / job["job_id"]
            / "returned-audio"
            / f"{item['phrase_index']:02d}.audio"
        )
        try:
            content = path.read_bytes()
        except OSError:
            raise BatchProductionError(
                "phrase_audio_unavailable",
                "The returned phrase audio could not be read for local recovery.",
                stage="audio_recovery",
            ) from None
        if (
            not isinstance(item.get("returned_audio_sha256"), str)
            or _sha256(content) != item["returned_audio_sha256"]
        ):
            raise BatchProductionError(
                "phrase_audio_hash_mismatch",
                "The returned phrase audio failed its integrity check.",
                stage="audio_recovery",
            )
        try:
            master = (
                audio_mixer._master_wav_bytes(
                    audio_mixer._read_master_wav(content)
                )
                if content.startswith(b"RIFF")
                else _pcm_to_wav(content)
            )
        except (OSError, ValueError, audio_mixer.AudioMixError):
            raise BatchProductionError(
                "phrase_audio_invalid",
                "The returned phrase audio could not be decoded as telephone speech.",
                stage="audio_validation",
            ) from None
        if not self._valid_cached_master_wav(master):
            raise BatchProductionError(
                "phrase_audio_invalid",
                "The returned phrase audio failed local master validation.",
                stage="audio_validation",
            )
        existing = self.library.get_asset(plan_item["asset_id"])
        try:
            if existing is not None:
                if (
                    existing.get("category") != "reusable_speech"
                    or not existing.get("phrase_slot")
                    or existing.get("enabled") is True
                ):
                    raise BatchProductionError(
                        "phrase_asset_conflict",
                        "The phrase ID now belongs to an enabled or incompatible Sound Archive recording.",
                        stage="audio_library_save",
                    )
                saved = self.library.replace_reusable_voice_phrase(
                    plan_item["asset_id"],
                    master,
                    f"{plan_item['asset_id']}.wav",
                    existing["metadata_revision"],
                    plan_item["metadata"],
                )
            else:
                saved = self.library.add_reusable_voice_phrase(
                    plan_item["asset_id"],
                    master,
                    f"{plan_item['asset_id']}.wav",
                    plan_item["metadata"],
                )
        except BatchProductionError:
            raise
        except (audio_library.AudioLibraryError, OSError) as error:
            raise BatchProductionError(
                "phrase_archive_save_failed",
                "The phrase audio is intact, but it could not be saved to the Sound Archive.",
                stage="audio_library_save",
                details={"error_type": type(error).__name__},
            ) from None
        technical = saved.get("technical_metadata", {})
        quality = technical.get("quality", {})
        item.update({
            "asset_id": saved["id"],
            "revision": saved["revision"],
            "metadata_revision": saved.get("metadata_revision"),
            "enabled": saved.get("enabled") is True,
            "approval_status": technical.get("approval_status"),
            "quality": {
                key: quality.get(key)
                for key in (
                    "status",
                    "peak_dbfs",
                    "rms_dbfs",
                    "clipped_fraction",
                    "source_clipped_fraction",
                )
            },
            "status": (
                "completed"
                if technical.get("approval_status") == "approved"
                else "needs_review"
            ),
        })
        self._mark_phrase_item_complete(job, item)
        self._save_phrase_batch_job(job)
        try:
            path.unlink()
        except OSError:
            item["raw_cleanup_warning"] = True
            self._save_phrase_batch_job(job)

    def _mark_phrase_item_complete(self, job, item):
        if item.get("status") == "skip_existing":
            item["approval_status"] = "approved"
        completed = {
            "completed",
            "needs_review",
            "skip_existing",
        }
        job["completed_items"] = sum(
            value.get("status") in completed
            for value in job.get("items", [])
        )

    def _find_enabled_phrase_duplicate(self, plan_item):
        tuple_key = (
            plan_item["role"],
            plan_item["character_id"],
            plan_item["voice_id"],
            plan_item["tts_model"],
            plan_item["spoken_text"],
        )
        for asset in self.library.list_assets(include_disabled=True):
            if (
                asset.get("enabled") is True
                and asset.get("phrase_slot")
                and asset.get("id") == plan_item["asset_id"]
            ):
                return asset
            if (
                asset.get("enabled") is True
                and asset.get("phrase_slot")
                and (
                    asset.get("role"),
                    asset.get("character_id"),
                    asset.get("voice_id"),
                    asset.get("tts_model"),
                    asset.get("spoken_text"),
                ) == tuple_key
            ):
                return asset
        return None

    def _record_phrase_provider_failure(self, job, error, descriptor):
        item_index = (
            job.get("in_flight", {}).get("phrase_index")
            if isinstance(job.get("in_flight"), dict)
            else None
        )
        if type(item_index) is int and 0 <= item_index < len(job.get("items", [])):
            job["items"][item_index]["status"] = (
                "billing_uncertain"
                if error.billing_uncertain
                else "rate_limited"
                if error.code == "rate_limited"
                else "failed"
            )
            job["items"][item_index]["error_code"] = error.code
        message = str(error).replace(
            str(self.options.get("gemini_api_key", "")),
            "[REDACTED]",
        )
        for phrase in descriptor.get("items", []):
            for protected_text in (
                phrase.get("spoken_text"),
                phrase.get("performance_direction"),
            ):
                if isinstance(protected_text, str) and protected_text:
                    message = message.replace(
                        protected_text,
                        "[REDACTED AUTHORED PHRASE]",
                    )
        job["failures"].append({
            "code": str(error.code)[:80],
            "stage": "provider_request",
            "error_type": type(error).__name__,
            "provider_http_status": error.status_code,
            "billing_uncertain": error.billing_uncertain,
            "message": message[:300],
        })

    def _record_phrase_local_failure(self, job, item, code, stage):
        item["status"] = "audio_ready_for_recovery"
        item["error_code"] = code
        job["failures"].append({
            "code": code,
            "stage": stage,
            "error_type": "local_processing_failure",
            "billing_uncertain": False,
        })

    def _finish_phrase_batch(
        self,
        job_id,
        descriptor,
        status,
        outcome,
        next_action,
    ):
        job = self._load_phrase_batch_job(job_id)
        job["status"] = status
        job["outcome"] = outcome
        job["stage"] = status
        job["in_flight"] = None
        job["next_action"] = next_action
        self._save_phrase_batch_job(job)
        self._write_phrase_batch_report(job, descriptor)

    def _write_phrase_plan_report(self, plan):
        lines = [
            "Outcome: REUSABLE PHRASE PLAN READY",
            f"Plan SHA-256: {plan['plan_hash']}",
            f"Phrases in batch: {plan['phrase_count']}",
            f"Billable requests planned: {plan['request_count']}",
            f"Duplicate phrases skipped: {plan['skipped_count']}",
            f"Selected model: {plan['selected_tts_model']}",
            "Network requests made: 0",
            plan["summary"],
            "Spoken wording and performance directions: excluded.",
            "Next action: Review the count, then use the explicit approval checkbox before paid execution.",
            "",
        ]
        _atomic_write(
            self.phrase_reports_root / f"plan-{plan['plan_hash']}.txt",
            "\n".join(lines).encode("utf-8"),
        )

    def _write_phrase_batch_failure(self, code, stage, *, error_type=None):
        lines = [
            "Outcome: REUSABLE PHRASE PLAN FAILED",
            f"Stage: {stage}",
            f"Failure code: {code}",
            *([f"Local error type: {error_type}"] if error_type else []),
            "Spoken wording and performance directions: excluded.",
            "Next action: Correct the indicated JSON fields, then create a fresh network-free plan.",
            "",
        ]
        _atomic_write(
            self.phrase_reports_root
            / f"plan-failure-{uuid.uuid4().hex}.txt",
            "\n".join(lines).encode("utf-8"),
        )

    def _write_phrase_batch_report(self, job, descriptor):
        lines = [
            f"Outcome: {str(job.get('outcome') or job.get('status')).upper()}",
            f"Job: {job['job_id']}",
            f"Status: {job.get('status')}",
            f"Stage: {job.get('stage')}",
            f"Plan SHA-256: {job.get('plan_hash')}",
            f"Planned provider requests: {job.get('request_count', 0)}",
            f"Provider requests started: {job.get('requests_started', 0)}",
            f"Hard request ceiling: {job.get('hard_request_limit', 0)}",
            f"Completed or skipped items: {job.get('completed_items', 0)} / {job.get('total_items', 0)}",
            f"TTS model default: {descriptor.get('selected_tts_model')}",
            "Telephone format: 8 kHz mono 16-bit PCM WAV; filtered to the telephone speech band.",
            "Spoken wording and performance directions: excluded.",
            "Phrase results:",
        ]
        for item in job.get("items", []):
            quality = item.get("quality", {})
            lines.append(
                f"  {item.get('title', 'Untitled')}: {item.get('status')}; "
                f"{item.get('asset_id') or 'no asset'}"
                + (
                    f" revision {item['revision']}"
                    if type(item.get("revision")) is int
                    else ""
                )
                + (
                    f"; approval={item['approval_status']}"
                    if item.get("approval_status")
                    else ""
                )
                + (
                    f"; quality={quality['status']}"
                    if quality.get("status")
                    else ""
                )
                + (
                    f"; failure={item['error_code']}"
                    if item.get("error_code")
                    else ""
                )
            )
        if job.get("failures"):
            lines.append("Failures:")
            for failure in job["failures"]:
                lines.append(
                    "  "
                    + f"{failure.get('stage')}:{failure.get('code')}"
                    + (
                        f" (HTTP {failure['provider_http_status']})"
                        if type(failure.get("provider_http_status")) is int
                        else ""
                    )
                    + (
                        f": {failure['message']}"
                        if failure.get("message")
                        else ""
                    )
                )
        lines.extend([
            f"Next action: {job.get('next_action') or 'Review saved Sound Archive phrases.'}",
            "",
        ])
        report_path = self.phrase_reports_root / f"{job['job_id']}.txt"
        _atomic_write(report_path, "\n".join(lines).encode("utf-8"))
        job["report_path"] = str(report_path)
        self._save_phrase_batch_job(job)

    def create_sfx_plan(self, effects):
        try:
            descriptor, public = self._create_sfx_plan(effects)
            _atomic_write(
                self.sfx_plans_root / f"{public['plan_hash']}.json",
                _canonical_json(descriptor),
            )
            self._write_sfx_plan_report(public)
            return public
        except BatchProductionError as error:
            self._write_sfx_batch_failure(error.code, error.stage)
            raise
        except Exception as error:
            self._write_sfx_batch_failure(
                "sfx_plan_local_failure",
                "plan",
                error_type=type(error).__name__,
            )
            raise BatchProductionError(
                "sfx_plan_local_failure",
                "The local sound-effects plan could not be validated or saved.",
                stage="plan",
            ) from None

    def _create_sfx_plan(self, effects):
        if not isinstance(effects, list) or not effects:
            raise BatchProductionError(
                "sfx_batch_invalid",
                "Choose a JSON batch containing one or more sound effects.",
                stage="validation",
            )
        if len(effects) > MAX_SOUND_EFFECTS_PER_BATCH:
            raise BatchProductionError(
                "sfx_batch_too_large",
                "A batch can contain no more than 40 sound effects. Split the JSON into smaller batches.",
                stage="validation",
                details={"maximum_effects": MAX_SOUND_EFFECTS_PER_BATCH},
            )
        active_themes = {
            theme_id
            for theme_id, profile in audio_library.creative_resources.THEME_PROFILES.items()
            if isinstance(profile, dict) and profile.get("selectable") is True
        }
        all_assets = {
            asset["id"]: asset
            for asset in self.library.list_assets(include_disabled=True)
            if isinstance(asset, dict) and isinstance(asset.get("id"), str)
        }
        required_fields = {"slug", "title", "category", "prompt"}
        allowed_fields = required_fields | {
            "theme_scope",
            "duration_seconds",
            "loop",
            "prompt_influence",
            "tags",
        }
        items = []
        seen_ids = {}
        for index, raw in enumerate(effects):
            effect_number = index + 1
            errors = []
            if not isinstance(raw, dict):
                items.append({
                    "effect_index": index,
                    "status": "invalid",
                    "errors": [
                        f"Effect {effect_number} must be a JSON object."
                    ],
                })
                continue
            if required_fields - set(raw):
                for field in sorted(required_fields - set(raw)):
                    errors.append(
                        f"Effect {effect_number} is missing required field `{field}`."
                    )
            if set(raw) - allowed_fields:
                errors.append(
                    f"Effect {effect_number} contains unsupported fields."
                )

            slug = raw.get("slug")
            if (
                not isinstance(slug, str)
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", slug)
            ):
                errors.append(
                    f"Effect {effect_number} `slug` must start with a lowercase letter or number and contain only lowercase letters, numbers, underscores, or hyphens."
                )
            title = raw.get("title")
            if (
                not isinstance(title, str)
                or not title
                or len(title) > 120
                or title.strip() != title
                or audio_library.title_case_display_name(title) != title
            ):
                errors.append(
                    f"Effect {effect_number} `title` must be Title Case and contain 1 to 120 characters."
                )
            category = raw.get("category")
            if not isinstance(category, str) or category not in {
                "sfx",
                "ambience",
            }:
                errors.append(
                    f"Effect {effect_number} `category` must be `sfx` or `ambience`."
                )
            prompt = raw.get("prompt")
            if (
                not isinstance(prompt, str)
                or not prompt.strip()
                or len(prompt.strip()) > 450
            ):
                errors.append(
                    f"Effect {effect_number} `prompt` must contain 1 to 450 characters."
                )
            theme_scope = raw.get("theme_scope", "generic")
            if (
                not isinstance(theme_scope, str)
                or (
                    theme_scope != "generic"
                    and theme_scope not in active_themes
                )
            ):
                errors.append(
                    f"Effect {effect_number} `theme_scope` must be `generic` or an active canonical theme ID."
                )
            duration_seconds = raw.get("duration_seconds")
            if duration_seconds is not None and (
                isinstance(duration_seconds, bool)
                or not isinstance(duration_seconds, (int, float))
                or not math.isfinite(duration_seconds)
                or not 0.5 <= duration_seconds <= 30.0
            ):
                errors.append(
                    f"Effect {effect_number} `duration_seconds` must be null or a number from 0.5 to 30.0."
                )
            loop = raw.get("loop", False)
            if type(loop) is not bool:
                errors.append(
                    f"Effect {effect_number} `loop` must be true or false."
                )
            prompt_influence = raw.get("prompt_influence", 0.35)
            if (
                isinstance(prompt_influence, bool)
                or not isinstance(prompt_influence, (int, float))
                or not math.isfinite(prompt_influence)
                or not 0.0 <= prompt_influence <= 1.0
            ):
                errors.append(
                    f"Effect {effect_number} `prompt_influence` must be a number from 0.0 to 1.0."
                )
            raw_tags = raw.get("tags", [])
            tags = []
            if not isinstance(raw_tags, list) or len(raw_tags) > 20:
                errors.append(
                    f"Effect {effect_number} `tags` must be a list of no more than 20 short strings."
                )
            else:
                for tag_index, tag in enumerate(raw_tags, start=1):
                    if (
                        not isinstance(tag, str)
                        or not tag.strip()
                        or len(tag.strip()) > 40
                        or any(ord(char) < 32 for char in tag)
                    ):
                        errors.append(
                            f"Effect {effect_number} tag {tag_index} must contain 1 to 40 printable characters."
                        )
                    else:
                        tags.append(tag.strip())
                tags = list(dict.fromkeys(tags))

            if errors:
                items.append({
                    "effect_index": index,
                    "title": title if isinstance(title, str) and len(title) <= 120 else "",
                    "status": "invalid",
                    "errors": errors,
                })
                continue

            prompt = prompt.strip()
            asset_id = f"custom.{category}.{slug}"
            if not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id):
                items.append({
                    "effect_index": index,
                    "title": title,
                    "status": "invalid",
                    "errors": [
                        f"Effect {effect_number} does not produce a valid Sound Archive ID."
                    ],
                })
                continue
            normalized = {
                "effect_index": index,
                "title": title,
                "asset_id": asset_id,
                "category": category,
                "theme_scope": theme_scope,
                "prompt": prompt,
                "duration_seconds": (
                    float(duration_seconds)
                    if duration_seconds is not None
                    else None
                ),
                "loop": loop,
                "prompt_influence": float(prompt_influence),
                "tags": tags,
                "metadata": {
                    "display_name": title,
                    "category": category,
                    "themes": (
                        [theme_scope] if theme_scope != "generic" else []
                    ),
                    "tags": tags,
                    "description": (
                        "A generated sound effect prepared for review in "
                        "The Sound Archive."
                    ),
                    "intended_use": (
                        "Review and explicitly approve before using in a "
                        "prepared adventure."
                    ),
                    "default_gain_db": -16.0 if category == "ambience" else -10.0,
                    "loop_suitable": loop,
                    "enabled": False,
                    "source": "ElevenLabs SFX v3",
                    "source_provider": "elevenlabs_sfx_v3",
                    "source_description": (
                        "Generated with an explicitly approved ElevenLabs "
                        "Sound Effects v3 request."
                    ),
                    "source_creator": "ElevenLabs",
                    "source_licence": (
                        "Owner-managed generated recording; review applicable "
                        "provider terms."
                    ),
                    "source_prompt": prompt,
                    "source_prompt_sha256": _sha256(prompt.encode("utf-8")),
                    "attribution": (
                        "Generated using an explicitly approved ElevenLabs "
                        "Sound Effects v3 request."
                    ),
                    "licence": (
                        "Owner-managed generated recording; review applicable "
                        "provider terms."
                    ),
                    "owner_supplied": False,
                },
            }
            existing = all_assets.get(asset_id)
            if existing is not None:
                if existing.get("enabled") is True:
                    normalized.update({
                        "status": "skip_existing",
                        "skip_reason": (
                            "An enabled Sound Archive asset already uses this ID."
                        ),
                        "existing_revision": existing.get("revision"),
                        "existing_metadata_revision": existing.get(
                            "metadata_revision"
                        ),
                        "estimated_credits": 0,
                    })
                else:
                    items.append({
                        "effect_index": index,
                        "title": title,
                        "status": "invalid",
                        "errors": [
                            f"Effect {effect_number} uses an ID already occupied by a disabled Sound Archive asset. Review that asset instead of overwriting it."
                        ],
                    })
                    continue
            elif asset_id in seen_ids:
                previous = seen_ids[asset_id]
                signature = (
                    normalized["title"],
                    normalized["category"],
                    normalized["theme_scope"],
                    normalized["prompt"],
                    normalized["duration_seconds"],
                    normalized["loop"],
                    normalized["prompt_influence"],
                    normalized["tags"],
                )
                if signature != previous["signature"]:
                    items.append({
                        "effect_index": index,
                        "title": title,
                        "status": "invalid",
                        "errors": [
                            f"Effect {effect_number} conflicts with another effect using the same Sound Archive ID. Use a distinct slug."
                        ],
                    })
                    continue
                normalized.update({
                    "status": "skip_existing",
                    "skip_reason": (
                        "The same effect already appears earlier in this batch."
                    ),
                    "duplicate_item_index": previous["effect_index"],
                    "estimated_credits": 0,
                })
            else:
                estimated_credits = (
                    200
                    if normalized["duration_seconds"] is None
                    else round(normalized["duration_seconds"] * 40)
                )
                normalized.update({
                    "status": "pending",
                    "skip_reason": None,
                    "estimated_credits": estimated_credits,
                })
                seen_ids[asset_id] = {
                    "effect_index": index,
                    "signature": (
                        normalized["title"],
                        normalized["category"],
                        normalized["theme_scope"],
                        normalized["prompt"],
                        normalized["duration_seconds"],
                        normalized["loop"],
                        normalized["prompt_influence"],
                        normalized["tags"],
                    ),
                }
            items.append(normalized)

        request_count = sum(item.get("status") == "pending" for item in items)
        skipped_count = sum(
            item.get("status") == "skip_existing" for item in items
        )
        invalid_count = sum(item.get("status") == "invalid" for item in items)
        estimated_credits = sum(
            item.get("estimated_credits", 0) for item in items
        )
        validation_errors = [
            error
            for item in items
            for error in item.get("errors", [])
        ]
        descriptor = {
            "schema_version": 1,
            "items": items,
            "request_count": request_count,
            "skipped_count": skipped_count,
            "invalid_count": invalid_count,
            "estimated_elevenlabs_credits": estimated_credits,
            "validation_errors": validation_errors,
        }
        plan_hash = _sha256(_canonical_json(descriptor))
        descriptor["plan_hash"] = plan_hash
        public_items = [
            {
                key: item[key]
                for key in (
                    "effect_index",
                    "title",
                    "asset_id",
                    "category",
                    "theme_scope",
                    "duration_seconds",
                    "loop",
                    "status",
                    "skip_reason",
                    "estimated_credits",
                    "errors",
                )
                if key in item
            }
            for item in items
        ]
        return descriptor, {
            "status": "invalid" if invalid_count else "plan",
            "plan_hash": plan_hash,
            "effect_count": len(items),
            "request_count": request_count,
            "billable_request_count": request_count,
            "skipped_count": skipped_count,
            "invalid_count": invalid_count,
            "estimated_elevenlabs_credits": estimated_credits,
            "items": public_items,
            "validation_errors": validation_errors,
            "summary": (
                f"{len(items)} effect(s) checked: {request_count} billable "
                f"request(s), {skipped_count} duplicate(s) skipped, and "
                f"{invalid_count} item(s) needing correction. Estimated cost: "
                f"{estimated_credits} ElevenLabs credits."
            ),
            "provider_calls": 0,
            "network_free": True,
            "report_available": True,
        }

    def _load_sfx_plan(self, plan_hash):
        if not isinstance(plan_hash, str) or not re.fullmatch(
            r"[a-f0-9]{64}", plan_hash
        ):
            raise BatchProductionError(
                "sfx_plan_hash_invalid",
                "A valid sound-effects plan hash is required.",
                stage="preflight",
            )
        try:
            descriptor = json.loads(
                (self.sfx_plans_root / f"{plan_hash}.json").read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise BatchProductionError(
                "sfx_plan_unavailable",
                "The saved sound-effects plan is unavailable; create a fresh plan.",
                stage="preflight",
            ) from None
        expected_hash = _sha256(_canonical_json({
            key: value
            for key, value in descriptor.items()
            if key != "plan_hash"
        }))
        if descriptor.get("plan_hash") != plan_hash or expected_hash != plan_hash:
            raise BatchProductionError(
                "sfx_plan_hash_mismatch",
                "The saved sound-effects plan failed its integrity check.",
                stage="preflight",
            )
        return descriptor

    def get_sfx_plan_report(self, plan_hash):
        if not isinstance(plan_hash, str) or not re.fullmatch(
            r"[a-f0-9]{64}", plan_hash
        ):
            return None
        try:
            return (
                self.sfx_reports_root / f"plan-{plan_hash}.txt"
            ).read_bytes()
        except OSError:
            return None

    def start_sfx_batch_job(
        self,
        plan_hash,
        *,
        confirm_spend=False,
        approved_plan_hash=None,
        hard_request_limit=None,
    ):
        try:
            return self._start_sfx_batch_job(
                plan_hash,
                confirm_spend=confirm_spend,
                approved_plan_hash=approved_plan_hash,
                hard_request_limit=hard_request_limit,
            )
        except BatchProductionError as error:
            self._write_sfx_batch_failure(error.code, error.stage)
            raise
        except Exception as error:
            self._write_sfx_batch_failure(
                "sfx_job_start_local_failure",
                "job_start",
                error_type=type(error).__name__,
            )
            raise BatchProductionError(
                "sfx_job_start_local_failure",
                "The sound-effects job could not be started locally.",
                stage="job_start",
            ) from None

    def _start_sfx_batch_job(
        self,
        plan_hash,
        *,
        confirm_spend,
        approved_plan_hash,
        hard_request_limit,
    ):
        descriptor = self._load_sfx_plan(plan_hash)
        request_count = descriptor["request_count"]
        if descriptor.get("invalid_count") or descriptor.get("validation_errors"):
            raise BatchProductionError(
                "sfx_plan_invalid",
                "Correct every item-level error in the network-free plan before requesting audio.",
                stage="preflight",
            )
        if self.options.get("batch_audio_execution_enabled") is not True:
            raise BatchProductionError(
                "provider_execution_disabled",
                "Sound Effects v3 generation is off. Enable Batch audio execution in add-on Configuration.",
                stage="preflight",
            )
        if not self._sfx_provider_execution_available():
            raise BatchProductionError(
                "sfx_provider_unavailable",
                "Sound Effects v3 needs enabled audio production and a configured ElevenLabs API key.",
                stage="preflight",
            )
        if request_count == 0:
            raise BatchProductionError(
                "sfx_no_requests",
                "Every valid effect is already available in The Sound Archive; no paid job is needed.",
                stage="preflight",
            )
        if (
            confirm_spend is not True
            or approved_plan_hash != plan_hash
            or type(hard_request_limit) is not int
            or not request_count <= hard_request_limit <= MAX_SOUND_EFFECTS_PER_BATCH
        ):
            raise BatchProductionError(
                "spend_approval_required",
                "Sound Effects v3 requires explicit approval for this exact plan and a hard request ceiling from the planned count through 40.",
                stage="preflight",
            )
        with self._sfx_batch_lock:
            if self._sfx_batch_worker and self._sfx_batch_worker.is_alive():
                raise BatchProductionError(
                    "worker_busy",
                    "Another sound-effects batch is already running.",
                    stage="job_start",
                )
            if not _WORKER_GUARD.acquire(blocking=False):
                raise BatchProductionError(
                    "worker_busy",
                    "Another audio production task is already running.",
                    stage="job_start",
                )
            job_id = uuid.uuid4().hex
            job = {
                "job_id": job_id,
                "plan_hash": plan_hash,
                "status": "queued",
                "stage": "queued",
                "request_count": request_count,
                "estimated_elevenlabs_credits": descriptor[
                    "estimated_elevenlabs_credits"
                ],
                "requests_started": 0,
                "requests_counted": 0,
                "hard_request_limit": hard_request_limit,
                "approved_plan_hash": plan_hash,
                "completed_items": 0,
                "total_items": len(descriptor["items"]),
                "dismissed_review_asset_ids": [],
                "items": [
                    {
                        "effect_index": item["effect_index"],
                        "title": item["title"],
                        "asset_id": item["asset_id"],
                        "category": item["category"],
                        "theme_scope": item["theme_scope"],
                        "duration_seconds": item["duration_seconds"],
                        "loop": item["loop"],
                        "status": item["status"],
                        "skip_reason": item.get("skip_reason"),
                        "estimated_credits": item.get("estimated_credits", 0),
                        "revision": item.get("existing_revision"),
                        "metadata_revision": item.get(
                            "existing_metadata_revision"
                        ),
                        "duplicate_item_index": item.get(
                            "duplicate_item_index"
                        ),
                    }
                    for item in descriptor["items"]
                ],
                "in_flight": None,
                "cancel_requested": False,
                "failures": [],
                "started_at": time.time(),
                "updated_at": time.time(),
                "outcome": None,
                "next_action": "The approved sound-effects batch is queued.",
            }
            self._save_sfx_batch_job(job)
            self._write_sfx_batch_report(job, descriptor)
            try:
                self._sfx_batch_worker = threading.Thread(
                    target=self._run_sfx_batch_job,
                    args=(job_id, descriptor),
                    name=f"sfx-batch-{job_id[:8]}",
                    daemon=True,
                )
                self._sfx_batch_worker.start()
            except Exception:
                job.update({
                    "status": "failed",
                    "stage": "job_start",
                    "outcome": "recoverable",
                    "next_action": (
                        "No provider request was started. Check local storage, "
                        "then create a fresh network-free plan."
                    ),
                })
                self._save_sfx_batch_job(job)
                self._write_sfx_batch_report(job, descriptor)
                _WORKER_GUARD.release()
                raise BatchProductionError(
                    "sfx_job_start_failed",
                    "The sound-effects batch could not be started locally; no provider request was started.",
                    stage="job_start",
                ) from None
        return self.get_sfx_batch_job(job_id)

    def _sfx_provider_execution_available(self):
        api_key = self.options.get("elevenlabs_api_key")
        if not isinstance(api_key, str) or not api_key.strip():
            api_key = os.environ.get("ELEVENLABS_API_KEY", "")
        return (
            self.options.get("audio_production_enabled") is True
            and self.options.get("batch_audio_execution_enabled") is True
            and isinstance(api_key, str)
            and bool(api_key.strip())
            and self.options.get("silent_test_mode") is not True
        )

    def _resolve_execute_sfx_provider(self):
        if self.sfx_execute_provider_factory is not None:
            if not callable(self.sfx_execute_provider_factory):
                raise BatchProductionError(
                    "sfx_provider_invalid",
                    "The configured Sound Effects v3 provider factory is unavailable.",
                    stage="provider_setup",
                )
            try:
                provider = self.sfx_execute_provider_factory()
            except (OSError, RuntimeError, TypeError, ValueError):
                raise BatchProductionError(
                    "sfx_provider_unavailable",
                    "The configured ElevenLabs Sound Effects v3 provider could not be initialized.",
                    stage="provider_setup",
                ) from None
        else:
            provider = self.provider
            if isinstance(provider, AudioProviderClient):
                provider = provider.provider
        if not isinstance(provider, ElevenLabsSfxProvider):
            raise BatchProductionError(
                "sfx_provider_invalid",
                "Sound-effect production requires the built-in ElevenLabs SFX v3 provider.",
                stage="provider_setup",
            )
        return provider

    def _sfx_job_path(self, job_id):
        return self.sfx_jobs_root / f"{job_id}.json"

    def _load_sfx_batch_job(self, job_id):
        if not re_full_job_id(job_id):
            raise BatchProductionError(
                "sfx_job_id_invalid",
                "The sound-effects job identifier is invalid.",
                stage="job_read",
            )
        try:
            job = json.loads(
                self._sfx_job_path(job_id).read_text(encoding="utf-8")
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise BatchProductionError(
                "sfx_job_unavailable",
                "The saved sound-effects job is unavailable.",
                stage="job_read",
            ) from None
        if not isinstance(job, dict) or job.get("job_id") != job_id:
            raise BatchProductionError(
                "sfx_job_unavailable",
                "The saved sound-effects job is unavailable.",
                stage="job_read",
            )
        return job

    def _save_sfx_batch_job(self, job):
        with self._sfx_batch_lock:
            path = self._sfx_job_path(job["job_id"])
            _merge_review_dismissals(path, job)
            job["updated_at"] = time.time()
            _atomic_write(path, _canonical_json(job))
            self._invalidate_job_list_cache()

    def _public_sfx_batch_job(self, job):
        public_fields = (
            "job_id",
            "plan_hash",
            "status",
            "stage",
            "request_count",
            "estimated_elevenlabs_credits",
            "requests_started",
            "requests_counted",
            "hard_request_limit",
            "completed_items",
            "total_items",
            "started_at",
            "updated_at",
            "outcome",
            "next_action",
            "dismissed_review_asset_ids",
        )
        result = {
            field: copy.deepcopy(job.get(field))
            for field in public_fields
            if field in job
        }
        result["items"] = [
            {
                key: copy.deepcopy(item[key])
                for key in (
                    "effect_index",
                    "title",
                    "asset_id",
                    "category",
                    "theme_scope",
                    "duration_seconds",
                    "loop",
                    "status",
                    "skip_reason",
                    "estimated_credits",
                    "revision",
                    "metadata_revision",
                    "enabled",
                    "approval_status",
                    "quality",
                    "can_approve",
                    "error_code",
                )
                if key in item
            }
            for item in job.get("items", [])
        ]
        dismissed_values = result.get("dismissed_review_asset_ids", [])
        if not isinstance(dismissed_values, list) or any(
            not isinstance(asset_id, str)
            or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
            for asset_id in dismissed_values
        ):
            raise BatchProductionError(
                "review_queue_checkpoint_invalid",
                "The saved sound-effects review-queue state is invalid.",
                stage="sfx_job_read",
            )
        dismissed = set(dismissed_values)
        for item in result["items"]:
            asset_id = item.get("asset_id")
            item["review_dismissed"] = asset_id in dismissed
            asset = (
                self.library.get_asset(asset_id)
                if isinstance(asset_id, str) and asset_id
                else None
            )
            if item.get("revision") is not None and asset is None:
                item["status"] = "deleted"
                item["enabled"] = False
                item["approval_status"] = "deleted"
                item["metadata_revision"] = None
                continue
            if asset and asset.get("category") in {"sfx", "ambience"}:
                technical = asset.get("technical_metadata", {})
                item["enabled"] = asset.get("enabled") is True
                item["metadata_revision"] = asset.get("metadata_revision")
                item["approval_status"] = technical.get("approval_status")
                item["quality"] = copy.deepcopy(
                    technical.get("quality", {})
                )
                if asset.get("revision") is not None:
                    item["revision"] = asset["revision"]
                if item["enabled"]:
                    item["status"] = "completed"
                elif technical.get("approval_status") == "approved":
                    item["status"] = "disabled"
                    item["enable_endpoint"] = (
                        f"api/assets/{item['asset_id']}/enable"
                    )
                elif item.get("status") not in {
                    "skip_existing",
                    "deleted",
                    "audio_ready_for_recovery",
                }:
                    item["status"] = "needs_review"
                quality_status = technical.get("quality", {}).get("status")
                quality_is_approvable = (
                    quality_status == "valid"
                    or (
                        isinstance(quality_status, str)
                        and quality_status.endswith("_review")
                        and quality_status not in {
                            "clipping_review",
                            "silent_or_near_silent_review",
                            "failed_review",
                            "invalid_review",
                            "unplayable_review",
                        }
                    )
                )
                item["can_approve"] = (
                    technical.get("validation_status") == "valid"
                    and technical.get("telephone_conversion_status") == "valid"
                    and technical.get("approval_status") == "needs_review"
                    and quality_is_approvable
                )
                if type(item.get("revision")) is int:
                    item["audio_endpoint"] = (
                        f"api/assets/{item['asset_id']}/telephone"
                        f"?revision={item['revision']}"
                    )
                    item["disable_endpoint"] = (
                        f"api/assets/{item['asset_id']}/disable"
                    )
        report_path = None
        try:
            report_path = Path(job.get("report_path", ""))
        except (TypeError, ValueError):
            pass
        result["report_available"] = bool(
            report_path and report_path.is_file()
        )
        if result["report_available"]:
            result["report_endpoint"] = (
                "api/batch-production/sfx-batches/jobs/"
                f"{job['job_id']}/report"
            )
        result["billing_uncertain"] = (
            job.get("status") == "billing_uncertain"
        )
        return result

    def get_sfx_batch_job(self, job_id):
        try:
            job = self._load_sfx_batch_job(job_id)
        except BatchProductionError:
            return None
        return self._public_sfx_batch_job(job)

    def review_sfx_batch_assets(
        self,
        job_id,
        asset_ids,
        *,
        action,
        expected_metadata_revisions=None,
    ):
        return self._review_batch_assets(
            "sfx",
            job_id,
            asset_ids,
            action=action,
            expected_metadata_revisions=expected_metadata_revisions,
        )

    def _review_batch_assets(
        self,
        batch_kind,
        job_id,
        asset_ids,
        *,
        action,
        expected_metadata_revisions=None,
    ):
        if batch_kind == "phrase":
            lock = self._phrase_batch_lock
            loader = self._load_phrase_batch_job
            saver = self._save_phrase_batch_job
            public = self._public_phrase_batch_job
            category_filter = {"reusable_speech"}
        elif batch_kind == "sfx":
            lock = self._sfx_batch_lock
            loader = self._load_sfx_batch_job
            saver = self._save_sfx_batch_job
            public = self._public_sfx_batch_job
            category_filter = {"sfx", "ambience"}
        else:
            raise ValueError("Unsupported batch review type.")

        if action not in {"accept", "disable", "dismiss_deleted"}:
            raise BatchProductionError(
                "review_action_invalid",
                "Choose Accept, Disable, or confirm that a deleted recording is missing.",
                stage="review_queue",
            )
        if (
            not isinstance(asset_ids, list)
            or not asset_ids
            or len(asset_ids) > MAX_VOICE_PHRASES_PER_BATCH
            or any(
                not isinstance(asset_id, str)
                or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
                for asset_id in asset_ids
            )
            or len(asset_ids) != len(set(asset_ids))
        ):
            raise BatchProductionError(
                "review_asset_ids_invalid",
                "Select one to 40 distinct saved recording IDs from this batch.",
                stage="review_queue",
            )
        expected_metadata_revisions = expected_metadata_revisions or {}
        if action != "dismiss_deleted" and (
            not isinstance(expected_metadata_revisions, dict)
            or set(expected_metadata_revisions) != set(asset_ids)
            or any(
                type(revision) is not int or revision < 1
                for revision in expected_metadata_revisions.values()
            )
        ):
            raise BatchProductionError(
                "review_revisions_invalid",
                "Refresh the batch before acting; each selected recording needs its current metadata revision.",
                stage="review_queue",
            )

        with lock:
            job = loader(job_id)
            batch_items = job.get("items")
            if not isinstance(batch_items, list):
                raise BatchProductionError(
                    "review_queue_checkpoint_invalid",
                    "The saved batch has no reviewable recording list.",
                    stage="review_queue",
                )
            item_by_id = {
                item.get("asset_id"): item
                for item in batch_items
                if isinstance(item, dict)
                and isinstance(item.get("asset_id"), str)
            }
            if any(asset_id not in item_by_id for asset_id in asset_ids):
                raise BatchProductionError(
                    "review_asset_not_in_job",
                    "One or more selected recordings do not belong to this batch.",
                    stage="review_queue",
                )

            dismissed_values = job.get("dismissed_review_asset_ids", [])
            if not isinstance(dismissed_values, list) or any(
                not isinstance(asset_id, str)
                or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
                for asset_id in dismissed_values
            ):
                raise BatchProductionError(
                    "review_queue_checkpoint_invalid",
                    "The saved review-queue dismissal list is invalid.",
                    stage="review_queue",
                )
            dismissed = set(dismissed_values)
            results = []
            for asset_id in asset_ids:
                item = item_by_id[asset_id]
                result = {
                    "asset_id": asset_id,
                    "title": item.get("title", "Recording"),
                    "status": "skipped",
                }
                try:
                    asset = self.library.get_asset(asset_id)
                except (audio_library.AudioLibraryError, OSError):
                    raise BatchProductionError(
                        "review_archive_unavailable",
                        "The Sound Archive could not be verified, so no review action was completed.",
                        stage="review_queue",
                        next_action=(
                            "Keep the Sound Archive unchanged, refresh the batch, "
                            "and check the Support Report before retrying."
                        ),
                    ) from None
                if action == "dismiss_deleted":
                    if asset is None:
                        dismissed.add(asset_id)
                        result.update({
                            "status": "completed",
                            "message": (
                                "The recording was permanently deleted and "
                                "removed from this review list."
                            ),
                        })
                    else:
                        result["message"] = (
                            "The recording is still in The Sound Archive, so "
                            "it was not cleared from this review list."
                        )
                    results.append(result)
                    continue
                if asset is None:
                    result["message"] = (
                        "This recording is not saved in The Sound Archive; it "
                        "was kept in the review list."
                    )
                    results.append(result)
                    continue
                if asset.get("category") not in category_filter:
                    result["message"] = (
                        "This recording no longer matches the batch type; "
                        "refresh the batch before taking action."
                    )
                    results.append(result)
                    continue
                expected_revision = expected_metadata_revisions[asset_id]
                if asset.get("metadata_revision") != expected_revision:
                    result["message"] = (
                        "This recording changed in The Sound Archive; refresh "
                        "the batch before taking action."
                    )
                    results.append(result)
                    continue
                technical = asset.get("technical_metadata", {})
                approval_status = (
                    technical.get("approval_status")
                    if isinstance(technical, dict)
                    else None
                )
                if action == "disable":
                    try:
                        disabled = (
                            asset
                            if asset.get("enabled") is False
                            else self.library.disable_asset(
                                asset_id,
                                expected_metadata_revision=expected_revision,
                            )
                        )
                    except audio_library.AudioLibraryConflict as error:
                        result["message"] = str(error)
                    except (audio_library.AudioLibraryError, OSError):
                        result["message"] = (
                            "The Sound Archive could not safely disable this "
                            "recording. Refresh it and try again."
                        )
                    else:
                        if disabled.get("enabled") is False:
                            dismissed.add(asset_id)
                            result.update({
                                "status": "completed",
                                "message": (
                                    "Disabled and removed from this review list. "
                                    "It remains safely disabled in The Sound Archive."
                                ),
                            })
                        else:
                            result["message"] = (
                                "The Sound Archive did not confirm that this "
                                "recording was disabled."
                            )
                    results.append(result)
                    continue

                quality = (
                    technical.get("quality", {})
                    if isinstance(technical, dict)
                    else {}
                )
                quality_status = (
                    quality.get("status")
                    if isinstance(quality, dict)
                    else None
                )
                source_clipped_fraction = (
                    quality.get("source_clipped_fraction")
                    if isinstance(quality, dict)
                    else None
                )
                hard_quality_failure = (
                    quality_status
                    in {
                        "clipping",
                        "clipping_review",
                        "silent_or_near_silent",
                        "silent_or_near_silent_review",
                        "failed",
                        "failed_review",
                        "invalid",
                        "invalid_review",
                        "unplayable",
                        "unplayable_review",
                    }
                    or (
                        isinstance(source_clipped_fraction, (int, float))
                        and not isinstance(source_clipped_fraction, bool)
                        and source_clipped_fraction > 0.001
                    )
                )
                if hard_quality_failure:
                    result["message"] = (
                        "This recording failed clipping, silence, or other "
                        "hard quality checks; it was kept in the list for "
                        "deletion or retry."
                    )
                    results.append(result)
                    continue
                if asset.get("enabled") is True and approval_status == "approved":
                    dismissed.add(asset_id)
                    result.update({
                        "status": "completed",
                        "message": (
                            "Already approved and enabled; removed from this "
                            "review list and left enabled in The Sound Archive."
                        ),
                    })
                    results.append(result)
                    continue
                if approval_status != "needs_review":
                    result["message"] = (
                        "This recording is not eligible for approval; it was "
                        "kept in the review list."
                    )
                    results.append(result)
                    continue
                try:
                    approved = self.library.approve_asset(
                        asset_id,
                        expected_metadata_revision=expected_revision,
                    )
                except audio_library.AudioLibraryConflict as error:
                    result["message"] = str(error)
                except (audio_library.AudioLibraryError, OSError):
                    result["message"] = (
                        "This recording did not pass the Sound Archive approval "
                        "checks; it was kept in the list for deletion or retry."
                    )
                else:
                    if (
                        approved.get("enabled") is True
                        and approved.get("technical_metadata", {}).get(
                            "approval_status"
                        ) == "approved"
                    ):
                        dismissed.add(asset_id)
                        result.update({
                            "status": "completed",
                            "message": (
                                "Approved and enabled; removed from this "
                                "review list."
                            ),
                        })
                    else:
                        result["message"] = (
                            "The Sound Archive did not confirm approval; this "
                            "recording was kept in the review list."
                        )
                results.append(result)

            job["dismissed_review_asset_ids"] = sorted(dismissed)
            saver(job)
            completed = sum(
                result["status"] == "completed" for result in results
            )
            skipped = len(results) - completed
            if action == "accept":
                summary = (
                    f"Accepted {completed} recording(s) and removed them from "
                    "this review list."
                )
                if skipped:
                    summary += (
                        f" {skipped} recording(s) were kept in the list because "
                        "they changed, were unavailable, or failed approval checks."
                    )
            elif action == "disable":
                summary = (
                    f"Disabled {completed} recording(s) and removed them from "
                    "this review list. Disabled recordings remain in The Sound Archive."
                )
                if skipped:
                    summary += (
                        f" {skipped} recording(s) could not be safely disabled "
                        "and were kept in the list."
                    )
            else:
                summary = (
                    f"Removed {completed} permanently deleted recording(s) "
                    "from this review list."
                )
                if skipped:
                    summary += (
                        f" {skipped} recording(s) are still in The Sound Archive "
                        "and were not cleared."
                    )
            return {
                "action": action,
                "completed": completed,
                "skipped": skipped,
                "dismissed_asset_ids": sorted(dismissed),
                "summary": summary,
                "results": results,
                "job": public(job),
            }

    def list_sfx_batch_jobs(self, limit=10):
        return self._cached_job_list(
            ("sfx", limit),
            (self.sfx_jobs_root, self.sfx_reports_root),
            lambda: self._read_recent_job_list(
                self.sfx_jobs_root,
                self.get_sfx_batch_job,
                limit,
            ),
        )

    def _recover_orphan_sfx_batches(self):
        if self._sfx_batch_worker and self._sfx_batch_worker.is_alive():
            return
        for path in self.sfx_jobs_root.glob("*.json"):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            if (
                not isinstance(job, dict)
                or not re_full_job_id(job.get("job_id"))
                or path.stem != job.get("job_id")
                or job.get("status") not in {"queued", "running"}
            ):
                continue
            uncertain = job.get("in_flight") is not None
            status = "billing_uncertain" if uncertain else "failed"
            error_code = (
                "billing_uncertain_after_restart"
                if uncertain
                else "sfx_batch_interrupted_by_restart"
            )
            for item in job.get("items", []):
                if isinstance(item, dict) and item.get("status") == "in_progress":
                    item["status"] = status
                    item["error_code"] = error_code
            job.update({
                "status": status,
                "outcome": (
                    "permanent_failure" if uncertain else "recoverable"
                ),
                "stage": "restart_recovery",
                "in_flight": None,
                "next_action": (
                    "A request was in progress when BooMyers restarted, so it "
                    "may have been billed. Do not retry it. Check ElevenLabs "
                    "usage and review saved effects in The Sound Archive before "
                    "creating a fresh plan."
                    if uncertain
                    else "The batch stopped before another request started. "
                    "Review saved disabled effects in The Sound Archive and "
                    "use Approve & Enable to keep and skip an effect, or Delete "
                    "to remove it so it can be created again; then create a fresh plan."
                ),
            })
            failures = job.get("failures")
            if not isinstance(failures, list):
                failures = []
                job["failures"] = failures
            failures.append({
                "code": error_code,
                "stage": "restart_recovery",
                "error_type": "process_restart",
                "billing_uncertain": uncertain,
            })
            self._save_sfx_batch_job(job)
            self._write_sfx_batch_report(job, {})

    def get_sfx_batch_report(self, job_id):
        if not re_full_job_id(job_id):
            return None
        try:
            return (self.sfx_reports_root / f"{job_id}.txt").read_bytes()
        except OSError:
            return None

    def cancel_sfx_batch_job(self, job_id):
        job = self._load_sfx_batch_job(job_id)
        if job.get("status") not in {"queued", "running"}:
            raise BatchProductionError(
                "sfx_job_not_cancellable",
                "Only a queued or running sound-effects batch can be cancelled.",
                stage="cancel",
            )
        job["cancel_requested"] = True
        job["stage"] = "cancel_requested"
        job["next_action"] = (
            "The batch will stop between requests; completed effects remain in The Sound Archive."
        )
        self._save_sfx_batch_job(job)
        descriptor = self._load_sfx_plan(job["plan_hash"])
        self._write_sfx_batch_report(job, descriptor)
        return self._public_sfx_batch_job(job)

    def recover_sfx_batch_job(self, job_id):
        job = self._load_sfx_batch_job(job_id)
        descriptor = self._load_sfx_plan(job.get("plan_hash"))
        recoverable = [
            item
            for item in job.get("items", [])
            if item.get("status") == "audio_ready_for_recovery"
        ]
        if not recoverable:
            raise BatchProductionError(
                "sfx_audio_not_recoverable",
                "This sound-effects batch has no safely saved provider audio to recover locally.",
                stage="recovery",
            )
        if not _WORKER_GUARD.acquire(blocking=False):
            raise BatchProductionError(
                "worker_busy",
                "Wait for the other audio production task before recovering saved sound-effect audio.",
                stage="recovery",
            )
        job["status"] = "running"
        job["stage"] = "local_audio_recovery"
        job["next_action"] = (
            "Saved provider audio is being converted and added to The Sound Archive."
        )
        self._save_sfx_batch_job(job)
        try:
            for item in recoverable:
                try:
                    self._recover_sfx_item_audio(job, descriptor, item)
                except BatchProductionError as error:
                    self._record_sfx_local_failure(
                        job,
                        item,
                        error.code,
                        error.stage,
                    )
                    job["status"] = "failed"
                    job["outcome"] = "recoverable"
                    job["stage"] = error.stage
                    job["next_action"] = (
                        "The original provider audio is preserved locally. Correct "
                        "the FFmpeg, archive, or storage issue, then retry local save "
                        "without making another provider request."
                    )
                    self._save_sfx_batch_job(job)
                    self._write_sfx_batch_report(job, descriptor)
                    return self._public_sfx_batch_job(job)
            remaining = any(
                item.get("status") in {"pending", "audio_ready_for_recovery"}
                for item in job.get("items", [])
            )
            has_review = any(
                item.get("status") == "needs_review"
                for item in job.get("items", [])
            )
            job["status"] = (
                "failed" if remaining else "needs_review" if has_review else "completed"
            )
            job["outcome"] = "local_audio_recovered"
            job["stage"] = "recovery_complete"
            job["next_action"] = (
                "Saved effects are in The Sound Archive. Review their telephone "
                "previews and approve only the recordings you want to enable."
                if has_review
                else "Saved sound effects are in The Sound Archive."
            )
            self._save_sfx_batch_job(job)
            self._write_sfx_batch_report(job, descriptor)
            return self._public_sfx_batch_job(job)
        finally:
            _WORKER_GUARD.release()

    def _sfx_batch_cancel_requested(self, job_id):
        try:
            return (
                self._load_sfx_batch_job(job_id).get("cancel_requested")
                is True
            )
        except BatchProductionError:
            return True

    def _checkpoint_sfx_request(self, job_id, request_count):
        job = self._load_sfx_batch_job(job_id)
        if job.get("cancel_requested") is True:
            raise ProviderAudioError(
                "sfx_batch_cancelled",
                "The sound-effects batch was cancelled before another request started.",
            )
        item = next(
            (
                value
                for value in job["items"]
                if value.get("status") == "in_progress"
            ),
            None,
        )
        if item is None or request_count > job["hard_request_limit"]:
            raise ProviderAudioError(
                "sfx_request_limit_invalid",
                "The approved sound-effects request ceiling was reached.",
            )
        job["requests_started"] = request_count
        job["requests_counted"] = request_count
        job["in_flight"] = {
            "effect_index": item["effect_index"],
            "started_at": time.time(),
        }
        job["stage"] = f"provider_request:{item['effect_index'] + 1}"
        self._save_sfx_batch_job(job)

    def _save_returned_sfx_audio(self, job_id, item, content):
        directory = self.sfx_jobs_root / job_id / "returned-audio"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / f"{item['effect_index']:02d}.mp3"
        _atomic_write(path, content)
        item["returned_audio_sha256"] = _sha256(content)

    def _convert_sfx_mp3_to_master_wav(self, content):
        if not isinstance(content, bytes) or not content:
            raise BatchProductionError(
                "sfx_audio_invalid",
                "The returned sound-effect audio is empty.",
                stage="audio_decode",
            )
        if not self.ffmpeg_path:
            raise BatchProductionError(
                "sfx_ffmpeg_unavailable",
                "The returned MP3 is preserved, but FFmpeg is not available for local conversion.",
                stage="audio_decode",
            )
        try:
            with tempfile.TemporaryDirectory(
                prefix="sfx-convert-",
                dir=self.batch_root,
            ) as directory:
                source = Path(directory) / "provider-audio.mp3"
                destination = Path(directory) / "master.wav"
                source.write_bytes(content)
                command = [
                    self.ffmpeg_path,
                    "-v",
                    "error",
                    "-nostdin",
                    "-y",
                    "-threads",
                    "1",
                    "-i",
                    os.fspath(source),
                    "-t",
                    "35",
                    "-map",
                    "0:a:0",
                    "-vn",
                    "-ac",
                    "2",
                    "-ar",
                    "48000",
                    "-c:a",
                    "pcm_s16le",
                    os.fspath(destination),
                ]
                result = subprocess.run(
                    command,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=90,
                )
                if result.returncode != 0:
                    raise BatchProductionError(
                        "sfx_audio_decode_failed",
                        "FFmpeg could not decode the returned MP3; the original audio is preserved.",
                        stage="audio_decode",
                    )
                master = destination.read_bytes()
        except BatchProductionError:
            raise
        except (OSError, subprocess.TimeoutExpired) as error:
            raise BatchProductionError(
                "sfx_audio_decode_failed",
                "FFmpeg could not convert the returned MP3 within the local time limit.",
                stage="audio_decode",
                details={"error_type": type(error).__name__},
            ) from None
        try:
            with wave.open(io.BytesIO(master), "rb") as wav:
                duration = wav.getnframes() / float(wav.getframerate())
                if (
                    wav.getcomptype() != "NONE"
                    or wav.getnchannels() != 2
                    or wav.getsampwidth() != 2
                    or wav.getframerate() != 48000
                    or wav.getnframes() <= 0
                    or not 0.15 <= duration <= 32.0
                ):
                    raise BatchProductionError(
                        "sfx_master_invalid",
                        "The converted master is not clean 48 kHz stereo 16-bit PCM between 0.15 and 32 seconds.",
                        stage="audio_validation",
                    )
        except (OSError, EOFError, wave.Error, ZeroDivisionError):
            raise BatchProductionError(
                "sfx_master_invalid",
                "FFmpeg output failed clean PCM WAV validation.",
                stage="audio_validation",
            ) from None
        try:
            self.library.validate_audio_candidate(
                master,
                "sound-effect-master.wav",
                resource_bounded=True,
            )
        except (audio_library.AudioLibraryError, OSError) as error:
            raise BatchProductionError(
                "sfx_master_invalid",
                "The converted sound-effect master failed Sound Archive audio validation.",
                stage="audio_validation",
                details={"error_type": type(error).__name__},
            ) from None
        return master

    def _recover_sfx_item_audio(self, job, descriptor, item):
        plan_item = descriptor["items"][item["effect_index"]]
        path = (
            self.sfx_jobs_root
            / job["job_id"]
            / "returned-audio"
            / f"{item['effect_index']:02d}.mp3"
        )
        try:
            content = path.read_bytes()
        except OSError:
            raise BatchProductionError(
                "sfx_audio_unavailable",
                "The returned sound-effect MP3 could not be read for local recovery.",
                stage="audio_recovery",
            ) from None
        if (
            not isinstance(item.get("returned_audio_sha256"), str)
            or _sha256(content) != item["returned_audio_sha256"]
        ):
            raise BatchProductionError(
                "sfx_audio_hash_mismatch",
                "The returned sound-effect MP3 failed its integrity check.",
                stage="audio_recovery",
            )
        master = self._convert_sfx_mp3_to_master_wav(content)
        if self.library.get_asset(plan_item["asset_id"]) is not None:
            raise BatchProductionError(
                "sfx_asset_conflict",
                "The Sound Archive ID is now occupied. The paid MP3 remains preserved and no existing recording was replaced.",
                stage="audio_library_save",
            )
        try:
            saved = self.library.add_generated_sound_effect(
                plan_item["asset_id"],
                master,
                f"{plan_item['asset_id']}.wav",
                plan_item["metadata"],
            )
        except (audio_library.AudioLibraryError, OSError) as error:
            raise BatchProductionError(
                "sfx_archive_save_failed",
                "The converted sound effect is intact, but it could not be saved to The Sound Archive.",
                stage="audio_library_save",
                details={"error_type": type(error).__name__},
            ) from None
        technical = saved.get("technical_metadata", {})
        quality = technical.get("quality", {})
        item.update({
            "asset_id": saved["id"],
            "revision": saved["revision"],
            "metadata_revision": saved.get("metadata_revision"),
            "enabled": saved.get("enabled") is True,
            "approval_status": technical.get("approval_status"),
            "quality": {
                key: quality.get(key)
                for key in (
                    "status",
                    "peak_dbfs",
                    "rms_dbfs",
                    "clipped_fraction",
                    "source_clipped_fraction",
                )
            },
            "status": "needs_review",
        })
        self._mark_sfx_item_complete(job)
        self._save_sfx_batch_job(job)
        try:
            path.unlink()
        except OSError:
            item["raw_cleanup_warning"] = True
            self._save_sfx_batch_job(job)

    @staticmethod
    def _mark_sfx_item_complete(job):
        job["completed_items"] = sum(
            item.get("status")
            in {"completed", "needs_review", "skip_existing"}
            for item in job.get("items", [])
        )

    def _record_sfx_provider_failure(self, job, error, descriptor):
        item_index = (
            job.get("in_flight", {}).get("effect_index")
            if isinstance(job.get("in_flight"), dict)
            else None
        )
        if type(item_index) is int and 0 <= item_index < len(job.get("items", [])):
            job["items"][item_index]["status"] = (
                "billing_uncertain"
                if error.billing_uncertain
                else "rate_limited"
                if error.code == "rate_limited"
                else "failed"
            )
            job["items"][item_index]["error_code"] = error.code
        message = str(error)
        for secret in (
            self.options.get("elevenlabs_api_key"),
            os.environ.get("ELEVENLABS_API_KEY"),
        ):
            if isinstance(secret, str) and secret:
                message = message.replace(secret, "[REDACTED]")
        for effect in descriptor.get("items", []):
            prompt = effect.get("prompt")
            if isinstance(prompt, str) and prompt:
                message = message.replace(prompt, "[REDACTED PROMPT]")
        job.setdefault("failures", []).append({
            "code": str(error.code)[:80],
            "stage": "provider_request",
            "error_type": type(error).__name__,
            "provider_http_status": error.status_code,
            "billing_uncertain": error.billing_uncertain,
            "message": message[:300],
        })

    def _record_sfx_local_failure(self, job, item, code, stage):
        item["status"] = "audio_ready_for_recovery"
        item["error_code"] = code
        job.setdefault("failures", []).append({
            "code": code,
            "stage": stage,
            "error_type": "local_processing_failure",
            "billing_uncertain": False,
        })

    def _finish_sfx_batch(
        self,
        job_id,
        descriptor,
        status,
        outcome,
        next_action,
    ):
        job = self._load_sfx_batch_job(job_id)
        job["status"] = status
        job["outcome"] = outcome
        job["stage"] = status
        job["in_flight"] = None
        job["next_action"] = next_action
        self._save_sfx_batch_job(job)
        self._write_sfx_batch_report(job, descriptor)

    def _run_sfx_batch_job(self, job_id, descriptor):
        acquired = False
        try:
            if not self._acquire_process_lock():
                raise BatchProductionError(
                    "worker_lock",
                    "Another audio production process holds the local worker lock.",
                    stage="worker_lock",
                )
            acquired = True
            provider = self._resolve_execute_sfx_provider()
            job = self._load_sfx_batch_job(job_id)
            job["status"] = "running"
            job["stage"] = "provider_setup"
            job["next_action"] = (
                "The approved sound effects are being generated and saved one at a time."
            )
            self._save_sfx_batch_job(job)
            client = AudioProviderClient(
                provider,
                max_requests=job["hard_request_limit"],
                on_request_start=lambda count: self._checkpoint_sfx_request(
                    job_id,
                    count,
                ),
            )
            for plan_item in descriptor["items"]:
                job = self._load_sfx_batch_job(job_id)
                current = job["items"][plan_item["effect_index"]]
                if current.get("status") == "skip_existing":
                    duplicate_index = current.get("duplicate_item_index")
                    if (
                        type(duplicate_index) is int
                        and 0 <= duplicate_index < len(job["items"])
                    ):
                        earlier = job["items"][duplicate_index]
                        current["asset_id"] = earlier.get("asset_id")
                        current["revision"] = earlier.get("revision")
                        current["metadata_revision"] = earlier.get(
                            "metadata_revision"
                        )
                        current["enabled"] = earlier.get("enabled")
                    self._mark_sfx_item_complete(job)
                    self._save_sfx_batch_job(job)
                    continue
                if current.get("status") in {
                    "completed",
                    "needs_review",
                    "audio_ready_for_recovery",
                }:
                    continue
                if self._sfx_batch_cancel_requested(job_id):
                    self._finish_sfx_batch(
                        job_id,
                        descriptor,
                        "cancelled",
                        "cancelled",
                        "The batch was cancelled safely; completed effects remain saved.",
                    )
                    return
                existing = self.library.get_asset(plan_item["asset_id"])
                if existing is not None:
                    if existing.get("enabled") is True:
                        current.update({
                            "status": "skip_existing",
                            "revision": existing.get("revision"),
                            "metadata_revision": existing.get(
                                "metadata_revision"
                            ),
                            "enabled": True,
                            "skip_reason": (
                                "An enabled Sound Archive asset appeared after the plan was created."
                            ),
                        })
                        self._mark_sfx_item_complete(job)
                        self._save_sfx_batch_job(job)
                        self._write_sfx_batch_report(job, descriptor)
                        continue
                    raise BatchProductionError(
                        "sfx_asset_conflict",
                        "A disabled Sound Archive asset now uses this ID; it was not overwritten and no request was sent.",
                        stage="preflight",
                    )
                current["status"] = "in_progress"
                job["stage"] = f"synthesis:{plan_item['effect_index'] + 1}"
                self._save_sfx_batch_job(job)
                try:
                    content = client.generate_sound_effect(
                        plan_item["prompt"],
                        duration_seconds=plan_item["duration_seconds"],
                        loop=plan_item["loop"],
                        prompt_influence=plan_item["prompt_influence"],
                    )
                except ProviderAudioError:
                    raise
                except Exception:
                    raise BillingUncertainTimeoutError(
                        "The provider adapter failed after a request may have been sent; do not retry.",
                        code="provider_error",
                    ) from None
                if not isinstance(content, bytes) or not content:
                    raise BillingUncertainTimeoutError(
                        "The provider returned no complete sound-effect audio; do not retry.",
                        code="incomplete_stream",
                    )
                job = self._load_sfx_batch_job(job_id)
                current = job["items"][plan_item["effect_index"]]
                self._save_returned_sfx_audio(job_id, current, content)
                job["in_flight"] = None
                current["status"] = "audio_ready_for_recovery"
                job["stage"] = (
                    f"audio_validation:{plan_item['effect_index'] + 1}"
                )
                self._save_sfx_batch_job(job)
                self._write_sfx_batch_report(job, descriptor)
                try:
                    self._recover_sfx_item_audio(job, descriptor, current)
                except BatchProductionError as error:
                    self._record_sfx_local_failure(
                        job,
                        current,
                        error.code,
                        error.stage,
                    )
                    job["status"] = "failed"
                    job["outcome"] = "recoverable"
                    job["stage"] = error.stage
                    job["next_action"] = (
                        "The paid MP3 is preserved locally. Correct the FFmpeg, "
                        "audio-quality, archive, or storage issue, then use Retry "
                        "local save; do not pay to generate this effect again."
                    )
                    self._save_sfx_batch_job(job)
                    self._write_sfx_batch_report(job, descriptor)
                    return
                job = self._load_sfx_batch_job(job_id)
                if self._sfx_batch_cancel_requested(job_id):
                    self._finish_sfx_batch(
                        job_id,
                        descriptor,
                        "cancelled",
                        "cancelled",
                        "The batch was cancelled safely; the effect just saved remains in The Sound Archive.",
                    )
                    return
            job = self._load_sfx_batch_job(job_id)
            has_review = any(
                item.get("status") == "needs_review"
                for item in job.get("items", [])
            )
            self._finish_sfx_batch(
                job_id,
                descriptor,
                "needs_review" if has_review else "completed",
                "needs_review" if has_review else "completed",
                (
                    "Generated effects are saved disabled in The Sound Archive. "
                    "Preview and approve only the recordings you want to enable."
                    if has_review
                    else "All generated sound effects are saved in The Sound Archive."
                ),
            )
        except ProviderAudioError as error:
            job = self._load_sfx_batch_job(job_id)
            if error.code == "sfx_batch_cancelled":
                status = "cancelled"
                outcome = "cancelled"
                next_action = (
                    "The batch was cancelled safely; completed effects remain saved."
                )
            elif error.code == "rate_limited" and error.status_code == 429:
                status = "rate_limited"
                outcome = "recoverable"
                next_action = (
                    "ElevenLabs returned HTTP 429. No automatic retry was made. "
                    "First review saved disabled effects in The Sound Archive. "
                    "Use Approve & Enable to keep and skip an effect, or Delete "
                    "to remove it so it can be created again. After the provider "
                    "limit clears, create a fresh plan for the remaining effects."
                )
            elif error.billing_uncertain:
                status = "billing_uncertain"
                outcome = "permanent_failure"
                next_action = (
                    "Do not repeat this uncertain request. Review the report and "
                    "preserve all previously saved effects."
                )
            else:
                status = "failed"
                outcome = "recoverable"
                next_action = (
                    "Review the report and correct the ElevenLabs API key or "
                    "account permission before creating a fresh approved plan."
                )
            self._record_sfx_provider_failure(job, error, descriptor)
            job["status"] = status
            job["outcome"] = outcome
            job["stage"] = "provider_request"
            job["in_flight"] = None
            job["next_action"] = next_action
            self._save_sfx_batch_job(job)
            self._write_sfx_batch_report(job, descriptor)
        except BatchProductionError as error:
            try:
                job = self._load_sfx_batch_job(job_id)
                job["status"] = "failed"
                job["outcome"] = "recoverable"
                job["stage"] = error.stage
                job["in_flight"] = None
                job.setdefault("failures", []).append({
                    "code": error.code,
                    "stage": error.stage,
                    "error_type": type(error).__name__,
                    "message": str(error)[:300],
                })
                job["next_action"] = error.next_action
                self._save_sfx_batch_job(job)
                self._write_sfx_batch_report(job, descriptor)
            except (BatchProductionError, OSError):
                pass
        except Exception as error:
            try:
                job = self._load_sfx_batch_job(job_id)
                in_flight = job.get("in_flight") is not None
                job["status"] = "billing_uncertain" if in_flight else "failed"
                job["outcome"] = (
                    "permanent_failure" if in_flight else "recoverable"
                )
                job["stage"] = "local_processing"
                job.setdefault("failures", []).append({
                    "code": "local_sfx_batch_failure",
                    "stage": "local_processing",
                    "error_type": type(error).__name__,
                    "billing_uncertain": in_flight,
                })
                job["next_action"] = (
                    "Do not repeat the in-flight provider request. Download the "
                    "report and preserve all completed effects."
                    if in_flight
                    else "Download the report and check local storage before trying again."
                )
                self._save_sfx_batch_job(job)
                self._write_sfx_batch_report(job, descriptor)
            except (BatchProductionError, OSError):
                pass
        finally:
            if acquired:
                self._release_process_lock()
            with self._sfx_batch_lock:
                self._sfx_batch_worker = None
            _WORKER_GUARD.release()

    def _write_sfx_plan_report(self, plan):
        lines = [
            (
                "Outcome: SOUND EFFECTS PLAN READY"
                if plan["status"] == "plan"
                else "Outcome: SOUND EFFECTS PLAN NEEDS CORRECTION"
            ),
            f"Plan SHA-256: {plan['plan_hash']}",
            f"Effects in batch: {plan['effect_count']}",
            f"Billable ElevenLabs requests: {plan['billable_request_count']}",
            f"Duplicate effects skipped: {plan['skipped_count']}",
            f"Items needing correction: {plan['invalid_count']}",
            f"Estimated ElevenLabs credits: {plan['estimated_elevenlabs_credits']}",
            "Network requests made: 0",
            plan["summary"],
        ]
        if plan["validation_errors"]:
            lines.append("Item-level validation:")
            lines.extend(f"  {error}" for error in plan["validation_errors"])
        lines.extend([
            "Prompts and story text: excluded.",
            (
                "Next action: Correct the listed fields and create another "
                "network-free plan."
                if plan["invalid_count"]
                else "Next action: Review the request and credit counts before explicitly approving paid generation."
            ),
            "",
        ])
        _atomic_write(
            self.sfx_reports_root / f"plan-{plan['plan_hash']}.txt",
            "\n".join(lines).encode("utf-8"),
        )

    def _write_sfx_batch_failure(self, code, stage, *, error_type=None):
        lines = [
            "Outcome: SOUND EFFECTS OPERATION FAILED",
            f"Stage: {stage}",
            f"Failure code: {code}",
            *([f"Local error type: {error_type}"] if error_type else []),
            "Prompts, credentials, and story text: excluded.",
            "Next action: Correct the reported configuration or local issue, then create a fresh network-free plan.",
            "",
        ]
        _atomic_write(
            self.sfx_reports_root
            / f"operation-failure-{uuid.uuid4().hex}.txt",
            "\n".join(lines).encode("utf-8"),
        )

    def _write_sfx_batch_report(self, job, descriptor):
        lines = [
            f"Outcome: {str(job.get('outcome') or job.get('status')).upper()}",
            f"Job: {job['job_id']}",
            f"Status: {job.get('status')}",
            f"Stage: {job.get('stage')}",
            f"Plan SHA-256: {job.get('plan_hash')}",
            f"Planned provider requests: {job.get('request_count', 0)}",
            f"Estimated ElevenLabs credits: {job.get('estimated_elevenlabs_credits', 0)}",
            f"Provider requests started: {job.get('requests_started', 0)}",
            f"Hard request ceiling: {job.get('hard_request_limit', 0)}",
            f"Completed or skipped effects: {job.get('completed_items', 0)} / {job.get('total_items', 0)}",
            "Provider: ElevenLabs Sound Effects v3; output: MP3 44.1 kHz, 128 kbps.",
            "Archive output: clean PCM master WAV and 8 kHz mono 16-bit telephone WAV.",
            "Prompts, credentials, and story text: excluded.",
            "Effect results:",
        ]
        for item in job.get("items", []):
            quality = item.get("quality", {})
            lines.append(
                f"  Effect {item.get('effect_index', -1) + 1}: "
                f"{item.get('status')}; quality={quality.get('status', 'not available')}"
                + (
                    f"; failure={item['error_code']}"
                    if item.get("error_code")
                    else ""
                )
            )
        if job.get("failures"):
            lines.append("Failures:")
            for failure in job["failures"]:
                lines.append(
                    "  "
                    + f"{failure.get('stage')}:{failure.get('code')}"
                    + (
                        f" (HTTP {failure['provider_http_status']})"
                        if type(failure.get("provider_http_status")) is int
                        else ""
                    )
                    + (
                        f": {failure['message']}"
                        if failure.get("message")
                        else ""
                    )
                )
        lines.extend([
            f"Next action: {job.get('next_action') or 'Review saved effects in The Sound Archive.'}",
            "",
        ])
        report_path = self.sfx_reports_root / f"{job['job_id']}.txt"
        _atomic_write(report_path, "\n".join(lines).encode("utf-8"))
        job["report_path"] = str(report_path)
        self._save_sfx_batch_job(job)

    def start_job(
        self,
        plan_hash,
        *,
        mode="plan",
        confirm_spend=False,
        approved_plan_hash=None,
        hard_request_limit=None,
    ):
        try:
            return self._start_job(
                plan_hash,
                mode=mode,
                confirm_spend=confirm_spend,
                approved_plan_hash=approved_plan_hash,
                hard_request_limit=hard_request_limit,
            )
        except BatchProductionError as error:
            self._write_preparation_failure(error.code, error.stage)
            raise
        except Exception:
            self._write_preparation_failure("job_start_failure", "job_start")
            raise BatchProductionError(
                "job_start_failure",
                "The local batch job could not be started.",
                stage="job_start",
            ) from None

    def _start_job(
        self,
        plan_hash,
        *,
        mode="plan",
        confirm_spend=False,
        approved_plan_hash=None,
        hard_request_limit=None,
    ):
        if mode not in {"mock", "offline-assets", "execute"}:
            raise BatchProductionError(
                "mode_invalid",
                "Choose mock, offline-assets, or execute mode.",
            )
        if not isinstance(plan_hash, str) or len(plan_hash) != 64:
            raise BatchProductionError(
                "plan_hash_invalid",
                "A valid plan hash is required.",
            )
        path = self.plans_root / f"{plan_hash}.json"
        try:
            descriptor = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise BatchProductionError(
                "plan_unavailable",
                "The approved local batch plan is unavailable; create a new plan.",
            ) from None
        if not _plan_descriptor_matches_hash(descriptor, plan_hash):
            raise BatchProductionError(
                "plan_hash_mismatch",
                "The persisted plan no longer matches its approved hash.",
            )
        _validate_sound_archive_references(
            self.library,
            descriptor.get("adventure", {}),
            descriptor.get("production", {}),
        )
        request_count = sum(
            item["billable"]
            for item in descriptor["model_counts"].values()
        )
        if mode == "execute":
            if (
                confirm_spend is not True
                or approved_plan_hash != plan_hash
                or type(hard_request_limit) is not int
                or not request_count <= hard_request_limit <= MAX_PROVIDER_REQUESTS
            ):
                raise BatchProductionError(
                    "spend_approval_required",
                    "Provider execution requires explicit spend approval, the exact plan hash, and a sufficient hard request limit.",
                )
        else:
            hard_request_limit = 0
        with self._lock:
            if self._worker and self._worker.is_alive():
                raise BatchProductionError(
                    "worker_busy",
                    "Another batch production worker is already active.",
                    stage="job_start",
                )
            self._pause_requested.clear()
            self._cancel_requested.clear()
            if not _WORKER_GUARD.acquire(blocking=False):
                raise BatchProductionError(
                    "worker_busy",
                    "Another batch production worker is already active.",
                    stage="job_start",
                )
            try:
                job_id = uuid.uuid4().hex
                adventure = descriptor.get("adventure", {})
                metadata = (
                    adventure.get("metadata", {})
                    if isinstance(adventure, dict)
                    else {}
                )
                if not isinstance(metadata, dict):
                    metadata = {}
                adventure_id = self._summary_identity(
                    adventure.get("adventure_id")
                    if isinstance(adventure, dict)
                    else None
                )
                package_id = self._summary_identity(
                    adventure.get("package_id")
                    if isinstance(adventure, dict)
                    else None
                )
                adventure_title = self._summary_identity(metadata.get("title"))
                job = {
                    "job_id": job_id,
                    "plan_hash": plan_hash,
                    "adventure_title": adventure_title or adventure_id or package_id,
                    "adventure_id": adventure_id,
                    "package_id": package_id,
                    "mode": mode,
                    "status": "queued",
                    "stage": "queued",
                    "progress_schema_version": 1,
                    "completed_items": 0,
                    "total_items": self._item_count(descriptor),
                    "event_count": len(descriptor["events"]),
                    "combine_two_speaker_scenes": descriptor.get(
                        "combine_two_speaker_scenes",
                        descriptor.get("production", {}).get(
                            "combine_two_speaker_scenes",
                            False,
                        ),
                    ),
                    "request_count": request_count,
                    "requests_started": 0,
                    "requests_counted": 0,
                    "newly_recorded_items": 0,
                    "rate_limit_rejections": 0,
                    "hard_request_limit": (
                        hard_request_limit if mode == "execute" else 0
                    ),
                    "approved_plan_hash": (
                        plan_hash if mode == "execute" and confirm_spend is True else None
                    ),
                    "reused_count": sum(
                        bool(item) for item in descriptor["reusable"].values()
                    ) + sum(
                        1 for item in descriptor["music"] if item.get("reuse")
                    ) + sum(
                        1 for item in descriptor["music"]
                        if item.get("music_cache")
                    ),
                    "warnings": len(descriptor.get("warnings", [])),
                    "started_at": time.time(),
                    "updated_at": time.time(),
                    "items": {},
                    "warning_codes": list(descriptor.get("warnings", [])),
                    "failures": [],
                    "outcome": None,
                    "next_action": "Waiting to start...",
                    "in_flight": None,
                    "paths": {},
                }
                self._save_job(job)
                self._worker = threading.Thread(
                    target=self._run_job,
                    args=(job_id, descriptor),
                    name=f"audio-batch-{job_id[:8]}",
                    daemon=True,
                )
                self._worker.start()
                return self._public_job(job, descriptor)
            except Exception:
                _WORKER_GUARD.release()
                raise

    @staticmethod
    def _item_count(descriptor):
        return sum(
            sum(turn.get("type") != "sfx" for turn in turns)
            for turns in descriptor["script"].values()
        ) + sum(not cue.get("reuse") for cue in descriptor["music"])

    @staticmethod
    def _summary_identity(value):
        if not isinstance(value, str):
            return None
        value = value.strip()
        return value if value and value.casefold() != "unknown" else None

    def _public_job(self, job, descriptor=None):
        result = _safe_job(job)
        if descriptor is None:
            try:
                descriptor = self._load_plan(job.get("plan_hash"))
            except BatchProductionError:
                descriptor = None

        adventure = (
            descriptor.get("adventure", {})
            if isinstance(descriptor, dict)
            else {}
        )
        if not isinstance(adventure, dict):
            adventure = {}
        metadata = adventure.get("metadata", {})
        if not isinstance(metadata, dict):
            metadata = {}
        descriptor_adventure_id = (
            self._summary_identity(descriptor.get("adventure_id"))
            if isinstance(descriptor, dict)
            else None
        )
        descriptor_package_id = (
            self._summary_identity(descriptor.get("package_id"))
            if isinstance(descriptor, dict)
            else None
        )
        descriptor_title = (
            self._summary_identity(descriptor.get("title"))
            if isinstance(descriptor, dict)
            else None
        )
        adventure_id = self._summary_identity(
            result.get("adventure_id")
        ) or self._summary_identity(
            adventure.get("adventure_id")
        ) or descriptor_adventure_id
        package_id = self._summary_identity(
            result.get("package_id")
        ) or self._summary_identity(
            adventure.get("package_id")
        ) or descriptor_package_id
        adventure_title = (
            self._summary_identity(result.get("adventure_title"))
            or self._summary_identity(job.get("title"))
            or self._summary_identity(metadata.get("title"))
            or self._summary_identity(adventure.get("title"))
            or descriptor_title
            or adventure_id
            or package_id
        )
        if adventure_title:
            result["adventure_title"] = adventure_title
        if adventure_id:
            result["adventure_id"] = adventure_id
        if package_id:
            result["package_id"] = package_id

        failure_summary = _job_failure_summary(job)
        result["failure_summary"] = failure_summary
        result["last_error_message"] = failure_summary
        progress_message = _job_progress_message(job)
        result["progress_message"] = progress_message
        result["status_text"] = progress_message
        result["progress_step"] = next(
            (
                step
                for step, prefix in (
                    (1, "Step 1 of 3:"),
                    (2, "Step 2 of 3:"),
                    (3, "Step 3 of 3:"),
                )
                if progress_message.startswith(prefix)
            ),
            0,
        )
        result["continue_available"] = (
            job.get("mode") == "execute"
            and self._continue_eligible(job)
        )
        requests_sent = _nonnegative_count(
            job.get("requests_counted", job.get("requests_started", 0))
        )
        approved_requests = _nonnegative_count(
            job.get(
                "hard_request_limit",
                job.get("request_count", 0),
            )
        )
        total_pieces = (
            _nonnegative_count(self._item_count(descriptor))
            if isinstance(descriptor, dict)
            else _nonnegative_count(job.get("total_items", 0))
        )
        completed_pieces = min(
            total_pieces,
            _nonnegative_count(job.get("completed_items", 0)),
        )
        cached_pieces = 0
        if isinstance(descriptor, dict):
            work_summary = self._job_work_summary(job, descriptor)
            total_pieces = _nonnegative_count(self._item_count(descriptor))
            completed_keys = job.get("completed_item_keys")
            valid_completed_keys = (
                {
                    key for key in completed_keys
                    if isinstance(key, str)
                    and re.fullmatch(r"[a-f0-9]{64}", key)
                }
                if isinstance(completed_keys, list)
                else set()
            )
            completed_count = _nonnegative_count(
                job.get("completed_items", 0)
            )
            if len(valid_completed_keys) >= completed_count:
                cached_pieces = min(
                    max(0, total_pieces - completed_pieces),
                    _nonnegative_count(work_summary.get("cached_items")),
                )
            result.update(work_summary)
            production = descriptor.get("production")
            production = production if isinstance(production, dict) else {}
            result["combine_two_speaker_scenes"] = descriptor.get(
                "combine_two_speaker_scenes",
                production.get("combine_two_speaker_scenes", False),
            )
            result["multi_speaker_turn_cap"] = production.get(
                "multi_speaker_turn_cap",
                DEFAULT_MULTI_SPEAKER_TURN_CAP,
            )
        ready_pieces = min(total_pieces, completed_pieces + cached_pieces)
        progress_tracking = (
            job.get("progress_schema_version") == 1
            or "newly_recorded_items" in job
        )
        item_records = job.get("items")
        generated_pieces = _nonnegative_count(job.get("newly_recorded_items"))
        if isinstance(item_records, dict):
            generated_pieces = max(
                generated_pieces,
                sum(
                    _nonnegative_count(item.get("story_pieces", 0))
                    for item in item_records.values()
                    if isinstance(item, dict)
                    and item.get("audio_origin") == "generated"
                ),
            )
        generated_pieces = min(ready_pieces, generated_pieces)
        cached_display = max(0, ready_pieces - generated_pieces)
        remaining_pieces = max(0, total_pieces - ready_pieces)
        result["paid_requests_sent"] = requests_sent
        result["approved_billable_requests"] = approved_requests
        result["story_pieces_ready"] = ready_pieces
        result["story_pieces_total"] = total_pieces
        result["story_pieces_newly_recorded"] = generated_pieces
        result["story_pieces_cached"] = cached_display
        result["story_pieces_remaining"] = remaining_pieces
        result["story_piece_breakdown_available"] = progress_tracking
        result["story_piece_helper_note"] = (
            "Story pieces count every individual line, cached replay, and "
            "two-speaker scene line; grouped two-speaker lines can use one paid request."
        )
        result["production_progress"] = {
            "step": result["progress_step"],
            "message": progress_message,
            "paid_requests_sent": requests_sent,
            "approved_billable_requests": approved_requests,
            "story_pieces_ready": ready_pieces,
            "story_pieces_total": total_pieces,
            "story_pieces_newly_recorded": generated_pieces,
            "story_pieces_cached": cached_display,
            "story_pieces_remaining": remaining_pieces,
            "story_piece_breakdown_available": progress_tracking,
        }
        result["billing_may_have_occurred"] = (
            job.get("billing_may_have_occurred") is True
            or job.get("status") == "billing_uncertain"
        )
        return result

    def _job_work_summary(self, job, descriptor):
        completed_keys = job.get("completed_item_keys")
        completed_keys = {
            key for key in completed_keys
            if isinstance(key, str) and re.fullmatch(r"[a-f0-9]{64}", key)
        } if isinstance(completed_keys, list) else set()
        completed_item = lambda item_key: (
            _sha256(item_key.encode("utf-8")) in completed_keys
        )
        cached_items = 0
        remaining_speech = 0
        remaining_music = 0
        mode = job.get("mode")
        provider_kind = "mock" if mode == "mock" else "gemini-v1"

        def has_generated_cache(
            item_key,
            model,
            text,
            voice,
            direction,
            duration,
            multi_speaker_turns=None,
            multi_speaker_voice_map=None,
        ):
            signature_fields = {
                "plan_hash": job.get("plan_hash"),
                "provider_kind": provider_kind,
                "item_key": item_key,
                "model": model,
                "text": text,
                "voice": voice,
                "direction": direction,
                "duration": duration,
            }
            if multi_speaker_turns is not None:
                signature_fields.update({
                    "synthesis_kind": "multi_speaker_v1",
                    "speaker_voice_map": multi_speaker_voice_map,
                    "turns": multi_speaker_turns,
                })
            if mode == "mock":
                return False
            signature = _sha256(_canonical_json(signature_fields))
            generated = self._read_cache(signature)
            if generated is None:
                return False
            try:
                normalized = self._normalize_generated_cache(
                    generated,
                    model,
                    item_key,
                    duration,
                )
            except (
                OSError,
                ValueError,
                BatchProductionError,
                audio_mixer.AudioMixError,
                subprocess.TimeoutExpired,
            ):
                return False
            if mode == "execute":
                try:
                    mock_audio = (
                        self._mock_multi_speaker_audio(
                            multi_speaker_turns,
                            multi_speaker_voice_map,
                            model,
                        )
                        if multi_speaker_turns is not None
                        else self._mock_audio_for(
                            model,
                            text,
                            voice,
                            direction,
                            duration,
                        )
                    )
                    if mock_audio is not None:
                        mock_audio = self._normalize_generated_cache(
                            mock_audio,
                            model,
                            item_key,
                            duration,
                        )
                except Exception:
                    mock_audio = None
                if mock_audio is not None and normalized == mock_audio:
                    return False
            return True

        adventure = descriptor.get("adventure", {})
        metadata = adventure.get("metadata", {}) if isinstance(adventure, dict) else {}
        theme_id = metadata.get("theme_id") if isinstance(metadata, dict) else None
        speech_cache = descriptor.get("speech_cache", {})
        reusable = descriptor.get("reusable", {})
        reusable_revisions = descriptor.get("reusable_revisions", {})
        tts_models = descriptor.get("tts_models", {})
        groups_by_start = {
            (event_id, group["turn_indices"][0]): group
            for event_id, groups in descriptor.get(
                "multi_speaker_groups",
                {},
            ).items()
            for group in groups
            if (
                isinstance(group, dict)
                and isinstance(group.get("turn_indices"), list)
                and group["turn_indices"]
            )
        }
        grouped_turns = {
            (event_id, index)
            for event_id, groups in descriptor.get(
                "multi_speaker_groups",
                {},
            ).items()
            for group in groups
            if isinstance(group, dict)
            for index in group.get("turn_indices", [])
        }

        for event_id, turns in descriptor.get("script", {}).items():
            if not isinstance(turns, list):
                continue
            for turn_index, turn in enumerate(turns):
                if not isinstance(turn, dict) or turn.get("type") == "sfx":
                    continue
                group = groups_by_start.get((event_id, turn_index))
                if group is not None:
                    indices = group["turn_indices"]
                    group_turns = [turns[index] for index in indices]
                    request_item_key = (
                        f"speech-batch:{event_id}:"
                        f"{indices[0]}-{indices[-1]}"
                    )
                    cache_ref = group.get("speech_cache")
                    locally_available = False
                    if isinstance(cache_ref, dict):
                        cached_group = self._read_speech_cache(
                            cache_ref.get("key_sha256"),
                            expected_master_sha256=cache_ref.get(
                                "master_sha256"
                            ),
                            expected_telephone_sha256=cache_ref.get(
                                "telephone_sha256"
                            ),
                            include_audio=False,
                        )
                        if cached_group is None:
                            cached_group = self._read_speech_cache(
                                cache_ref.get("key_sha256"),
                                include_audio=False,
                            )
                        locally_available = cached_group is not None
                    cache_key = group.get("cache_key_sha256")
                    if not locally_available and isinstance(cache_key, str):
                        locally_available = self._read_speech_cache(
                            cache_key,
                            include_audio=False,
                        ) is not None
                    provider_turns = [
                        {
                            "speaker_id": turn["speaker_id"],
                            "text": turn["text"],
                            "direction": _turn_tts_direction(turn),
                        }
                        for turn in group_turns
                    ]
                    speaker_voices = group.get("speaker_voices", {})
                    if not locally_available:
                        locally_available = has_generated_cache(
                            request_item_key,
                            group.get("model"),
                            " ".join(turn["text"] for turn in group_turns),
                            _canonical_json(speaker_voices).decode("utf-8"),
                            "",
                            None,
                            provider_turns,
                            speaker_voices,
                        )
                    for index in indices:
                        if completed_item(f"speech:{event_id}:{index}"):
                            continue
                        if locally_available:
                            cached_items += 1
                        else:
                            remaining_speech += 1
                    continue
                if (event_id, turn_index) in grouped_turns:
                    continue
                item_key = f"speech:{event_id}:{turn_index}"
                if completed_item(item_key):
                    continue
                turn_key = f"{event_id}\0{turn_index}"
                locally_available = False
                reusable_id = reusable.get(turn_key)
                model = tts_models.get(turn_key)
                if reusable_id and isinstance(theme_id, str):
                    locally_available = _safe_asset_audio(
                        self.library,
                        reusable_id,
                        theme_id,
                        expected_categories={"reusable_speech"},
                        revision=reusable_revisions.get(turn_key),
                    ) is not None
                cached_speech = speech_cache.get(turn_key)
                if (
                    isinstance(cached_speech, dict)
                    and cached_speech.get("in_plan_cache_hit") is True
                ):
                    cached_audio = self._read_speech_cache(
                        cached_speech.get("key_sha256"),
                        include_audio=False,
                    )
                    if cached_audio is not None:
                        cached_items += 1
                        continue
                if not locally_available and isinstance(cached_speech, dict):
                    locally_available = self._read_speech_cache(
                        cached_speech.get("key_sha256"),
                        expected_master_sha256=cached_speech.get("master_sha256"),
                        expected_telephone_sha256=cached_speech.get(
                            "telephone_sha256"
                        ),
                        include_audio=False,
                    ) is not None
                    if not locally_available:
                        locally_available = self._read_speech_cache(
                            cached_speech.get("key_sha256"),
                            include_audio=False,
                        ) is not None
                if (
                    not locally_available
                    and isinstance(model, str)
                    and model in TTS_MODELS
                ):
                    locally_available = self._read_speech_cache(
                        self._speech_cache_key(turn, model),
                        include_audio=False,
                    ) is not None
                if (
                    not locally_available
                    and isinstance(model, str)
                    and isinstance(turn.get("text"), str)
                ):
                    locally_available = has_generated_cache(
                        item_key,
                        model,
                        turn["text"],
                        turn.get("voice_id"),
                        _turn_tts_direction(turn),
                        None,
                    )
                if locally_available:
                    cached_items += 1
                else:
                    remaining_speech += 1

        seen_music_keys = set()
        resolved_music_keys = set()
        for cue_index, cue in enumerate(descriptor.get("music", [])):
            if not isinstance(cue, dict) or cue.get("reuse"):
                continue
            item_key = f"music:{cue_index}"
            duration = cue.get(
                "synthesis_duration_seconds",
                cue.get("duration_seconds"),
            )
            synthesis_key = self._music_cache_key(
                cue.get("model"),
                cue.get("prompt"),
                duration,
            )
            if completed_item(item_key):
                seen_music_keys.add(synthesis_key)
                resolved_music_keys.add(synthesis_key)
                continue
            if synthesis_key in seen_music_keys:
                if synthesis_key in resolved_music_keys:
                    cached_items += 1
                continue
            seen_music_keys.add(synthesis_key)
            music_cache = _music_cache_reference(
                descriptor,
                cue,
                cue_index,
            )
            if music_cache is not None:
                locally_available = self._read_music_cache(
                    music_cache.get("key_sha256"),
                    model=cue.get("model"),
                    prompt=cue.get("prompt"),
                    duration=duration,
                    expected_content_sha256=music_cache.get(
                        "content_sha256"
                    ),
                    include_audio=False,
                ) is not None
                if not locally_available:
                    locally_available = self._read_music_cache(
                        music_cache.get("key_sha256"),
                        model=cue.get("model"),
                        prompt=cue.get("prompt"),
                        duration=duration,
                        include_audio=False,
                    ) is not None
                if locally_available:
                    cached_items += 1
                    resolved_music_keys.add(synthesis_key)
                else:
                    remaining_music += 1
                continue
            if has_generated_cache(
                item_key,
                cue.get("model"),
                cue.get("prompt"),
                None,
                "",
                cue.get(
                    "synthesis_duration_seconds",
                    cue.get("duration_seconds"),
                ),
            ):
                cached_items += 1
                resolved_music_keys.add(synthesis_key)
            else:
                remaining_music += 1

        return {
            "remaining_items": remaining_speech + remaining_music,
            "remaining_speech_items": remaining_speech,
            "remaining_music_items": remaining_music,
            "cached_items": cached_items,
        }

    def _scratch_continue_verification(self, job, descriptor):
        self.invalidate_audio_cache_validation()
        scripts = descriptor.get("script")
        if not isinstance(scripts, dict):
            raise BatchProductionError(
                "continue_plan_invalid",
                "The saved production plan cannot be verified safely.",
                stage="continue_verification",
            )
        adventure = descriptor.get("adventure", {})
        metadata = adventure.get("metadata", {}) if isinstance(adventure, dict) else {}
        theme_id = metadata.get("theme_id") if isinstance(metadata, dict) else None
        reusable = descriptor.get("reusable", {})
        reusable_revisions = descriptor.get("reusable_revisions", {})
        speech_cache = descriptor.get("speech_cache", {})
        tts_models = descriptor.get("tts_models", {})
        groups_by_start = {
            (event_id, group["turn_indices"][0]): group
            for event_id, groups in descriptor.get(
                "multi_speaker_groups",
                {},
            ).items()
            for group in groups
            if isinstance(group, dict)
            and isinstance(group.get("turn_indices"), list)
            and group["turn_indices"]
        }
        total_pieces = 0
        verified_pieces = 0
        verified_item_keys = set()
        verified_request_keys = set()
        remaining_request_keys = set()
        fingerprint = []
        verified_group_audio = {}
        verified_single_audio = {}
        verified_generated_signatures = set()
        job_items = job.get("items")
        if not isinstance(job_items, dict):
            job_items = {}

        def read_generated_audio(
            generated,
            item_key,
            model,
            text,
            voice,
            direction,
            duration,
            multi_speaker_turns=None,
            multi_speaker_voice_map=None,
        ):
            try:
                audio = self._normalize_generated_cache(
                    generated,
                    model,
                    item_key,
                    duration,
                )
            except (
                OSError,
                ValueError,
                BatchProductionError,
                audio_mixer.AudioMixError,
                subprocess.TimeoutExpired,
            ):
                return None
            if job.get("mode") == "execute":
                try:
                    mock_audio = (
                        self._mock_multi_speaker_audio(
                            multi_speaker_turns,
                            multi_speaker_voice_map,
                            model,
                        )
                        if multi_speaker_turns is not None
                        else self._mock_audio_for(
                            model,
                            text,
                            voice,
                            direction,
                            duration,
                        )
                    )
                    if mock_audio is not None:
                        mock_audio = self._normalize_generated_cache(
                            mock_audio,
                            model,
                            item_key,
                            duration,
                        )
                except Exception:
                    mock_audio = None
                if mock_audio is not None and audio == mock_audio:
                    return None
            return audio

        def fingerprint_item(item_key, audio):
            fingerprint.append((
                _sha256(item_key.encode("utf-8")),
                _sha256(audio) if isinstance(audio, bytes) else "missing",
            ))

        def mark_verified(item_key, audio, signature=None):
            nonlocal verified_pieces
            verified_pieces += 1
            verified_item_keys.add(_sha256(item_key.encode("utf-8")))
            generated_item = job_items.get(signature)
            if (
                isinstance(signature, str)
                and isinstance(generated_item, dict)
                and generated_item.get("audio_origin") == "generated"
            ):
                verified_generated_signatures.add(signature)
            fingerprint_item(item_key, audio)

        for event_id, turns in sorted(
            scripts.items(),
            key=lambda item: (item[0].startswith("replay:"), item[0]),
        ):
            if not isinstance(turns, list):
                raise BatchProductionError(
                    "continue_plan_invalid",
                    "The saved production script cannot be verified safely.",
                    stage="continue_verification",
                )
            turn_index = 0
            while turn_index < len(turns):
                group = groups_by_start.get((event_id, turn_index))
                if group is not None:
                    indices = group["turn_indices"]
                    group_turns = [turns[index] for index in indices]
                    request_item_key = (
                        f"speech-batch:{event_id}:"
                        f"{indices[0]}-{indices[-1]}"
                    )
                    cache_key = group.get("cache_key_sha256")
                    audio = verified_group_audio.get(cache_key)
                    cache_ref = group.get("speech_cache")
                    if (
                        not isinstance(cache_key, str)
                        and isinstance(cache_ref, dict)
                    ):
                        cache_key = cache_ref.get("key_sha256")
                    provider_turns = [
                        {
                            "speaker_id": turn["speaker_id"],
                            "text": turn["text"],
                            "direction": _turn_tts_direction(turn),
                        }
                        for turn in group_turns
                    ]
                    cache_signature = self._generated_audio_signature(
                        job,
                        request_item_key,
                        group.get("model"),
                        " ".join(turn["text"] for turn in group_turns),
                        _canonical_json(
                            group.get("speaker_voices", {})
                        ).decode("utf-8"),
                        "",
                        None,
                        provider_turns,
                        group.get("speaker_voices", {}),
                    )
                    if audio is None and isinstance(cache_ref, dict):
                        cached = self._read_speech_cache(
                            cache_ref.get("key_sha256"),
                            expected_master_sha256=cache_ref.get(
                                "master_sha256"
                            ),
                            expected_telephone_sha256=cache_ref.get(
                                "telephone_sha256"
                            ),
                        )
                        if cached is not None:
                            audio = cached["master"]
                    if audio is None and isinstance(cache_key, str):
                        cached = self._read_speech_cache(cache_key)
                        if cached is not None:
                            audio = cached["master"]
                    if audio is None:
                        generated = self._read_cache(cache_signature)
                        if generated is not None:
                            audio = read_generated_audio(
                                generated,
                                request_item_key,
                                group.get("model"),
                                " ".join(
                                    turn["text"] for turn in group_turns
                                ),
                                _canonical_json(
                                    group.get("speaker_voices", {})
                                ).decode("utf-8"),
                                "",
                                None,
                                provider_turns,
                                group.get("speaker_voices", {}),
                            )
                    if isinstance(cache_key, str) and audio is not None:
                        verified_group_audio[cache_key] = audio
                    if isinstance(audio, bytes):
                        verified_request_keys.add(
                            _sha256(request_item_key.encode("utf-8"))
                        )
                    total_pieces += len(indices)
                    for index in indices:
                        item_key = f"speech:{event_id}:{index}"
                        if audio is not None:
                            mark_verified(item_key, audio, cache_signature)
                        else:
                            fingerprint_item(item_key, None)
                    if audio is None:
                        remaining_request_keys.add((
                            "two-speaker",
                            cache_key
                            if isinstance(cache_key, str)
                            else _sha256(request_item_key.encode("utf-8")),
                        ))
                    turn_index = indices[-1] + 1
                    continue

                turn = turns[turn_index]
                if not isinstance(turn, dict):
                    raise BatchProductionError(
                        "continue_plan_invalid",
                        "The saved production script cannot be verified safely.",
                        stage="continue_verification",
                    )
                if turn.get("type") == "sfx":
                    turn_index += 1
                    continue
                total_pieces += 1
                item_key = f"speech:{event_id}:{turn_index}"
                turn_key = f"{event_id}\0{turn_index}"
                audio = None
                reusable_id = reusable.get(turn_key)
                if reusable_id and isinstance(theme_id, str):
                    resolved = _safe_asset_audio(
                        self.library,
                        reusable_id,
                        theme_id,
                        expected_categories={"reusable_speech"},
                        revision=reusable_revisions.get(turn_key),
                    )
                    if resolved is not None:
                        audio = resolved.get("audio")
                cache_ref = speech_cache.get(turn_key)
                if audio is None and isinstance(cache_ref, dict):
                    cached = self._read_speech_cache(
                        cache_ref.get("key_sha256"),
                        expected_master_sha256=cache_ref.get("master_sha256"),
                        expected_telephone_sha256=cache_ref.get(
                            "telephone_sha256"
                        ),
                    )
                    if cached is not None:
                        audio = cached["master"]
                model = tts_models.get(turn_key)
                single_cache_key = (
                    self._speech_cache_key(turn, model)
                    if isinstance(model, str) and model in TTS_MODELS
                    else None
                )
                if audio is None and single_cache_key:
                    audio = verified_single_audio.get(single_cache_key)
                if audio is None and single_cache_key:
                    cached = self._read_speech_cache(single_cache_key)
                    if cached is not None:
                        audio = cached["master"]
                if audio is None and isinstance(model, str):
                    direction = _turn_tts_direction(turn)
                    cache_signature = self._generated_audio_signature(
                        job,
                        item_key,
                        model,
                        turn.get("text"),
                        turn.get("voice_id"),
                        direction,
                        None,
                    )
                    generated = self._read_cache(cache_signature)
                    if generated is not None:
                        audio = read_generated_audio(
                            generated,
                            item_key,
                            model,
                            turn.get("text"),
                            turn.get("voice_id"),
                            direction,
                            None,
                        )
                if isinstance(audio, bytes):
                    if single_cache_key:
                        verified_single_audio[single_cache_key] = audio
                    cache_signature = (
                        self._generated_audio_signature(
                            job,
                            item_key,
                            model,
                            turn.get("text"),
                            turn.get("voice_id"),
                            _turn_tts_direction(turn),
                            None,
                        )
                        if isinstance(model, str)
                        else None
                    )
                    verified_request_keys.add(
                        _sha256(item_key.encode("utf-8"))
                    )
                    mark_verified(item_key, audio, cache_signature)
                else:
                    fingerprint_item(item_key, None)
                    remaining_request_keys.add((
                        "single-speaker",
                        single_cache_key or _sha256(item_key.encode("utf-8")),
                    ))
                turn_index += 1

        missing_music_keys = set()
        for cue_index, cue in enumerate(descriptor.get("music", [])):
            if not isinstance(cue, dict) or cue.get("reuse"):
                continue
            total_pieces += 1
            item_key = f"music:{cue_index}"
            duration = cue.get(
                "synthesis_duration_seconds",
                cue.get("duration_seconds"),
            )
            cache_ref = _music_cache_reference(
                descriptor,
                cue,
                cue_index,
            )
            computed_key = self._music_cache_key(
                cue.get("model"),
                cue.get("prompt"),
                duration,
            )
            key_sha256 = cue.get("synthesis_key_sha256")
            if not isinstance(key_sha256, str) or key_sha256 != computed_key:
                key_sha256 = computed_key
            audio = None
            if isinstance(cache_ref, dict):
                key_sha256 = cache_ref.get("key_sha256")
            if not isinstance(key_sha256, str) or key_sha256 != computed_key:
                key_sha256 = computed_key
            if isinstance(cache_ref, dict):
                cached = self._read_music_cache(
                    key_sha256,
                    model=cue.get("model"),
                    prompt=cue.get("prompt"),
                    duration=duration,
                    expected_content_sha256=cache_ref.get("content_sha256"),
                )
                if cached is not None:
                    audio = cached["audio"]
            if audio is None:
                cached = self._read_music_cache(
                    key_sha256,
                    model=cue.get("model"),
                    prompt=cue.get("prompt"),
                    duration=duration,
                )
                if cached is not None:
                    audio = cached["audio"]
            cache_signature = self._generated_audio_signature(
                job,
                item_key,
                cue.get("model"),
                cue.get("prompt"),
                None,
                "",
                duration,
            )
            if audio is None:
                generated = self._read_cache(cache_signature)
                if generated is not None:
                    audio = read_generated_audio(
                        generated,
                        item_key,
                        cue.get("model"),
                        cue.get("prompt"),
                        None,
                        "",
                        duration,
                    )
            if isinstance(audio, bytes):
                verified_request_keys.add(
                    _sha256(item_key.encode("utf-8"))
                )
                mark_verified(item_key, audio, cache_signature)
            else:
                fingerprint_item(item_key, None)
                if key_sha256 not in missing_music_keys:
                    missing_music_keys.add(key_sha256)
                    remaining_request_keys.add(("music", key_sha256))

        if total_pieces != self._item_count(descriptor):
            raise BatchProductionError(
                "continue_plan_invalid",
                "The saved production plan item count changed during verification.",
                stage="continue_verification",
            )
        already_sent = _nonnegative_count(
            job.get("requests_counted", job.get("requests_started", 0))
        )
        minimum_limit = already_sent + len(remaining_request_keys)
        token_material = {
            "job_id": job.get("job_id"),
            "plan_hash": job.get("plan_hash"),
            "verified_pieces": verified_pieces,
            "total_pieces": total_pieces,
            "remaining_requests": len(remaining_request_keys),
            "fingerprint": sorted(fingerprint),
        }
        return {
            "verified_clips": verified_pieces,
            "total_clips": total_pieces,
            "remaining_clips": max(0, total_pieces - verified_pieces),
            "already_sent": already_sent,
            "remaining_requests": len(remaining_request_keys),
            "minimum_request_limit": minimum_limit,
            "maximum_request_limit": MAX_PROVIDER_REQUESTS,
            "verified_item_keys": sorted(verified_item_keys),
            "verified_request_keys": sorted(verified_request_keys),
            "verified_generated_signatures": sorted(
                verified_generated_signatures
            ),
            "verification_token": _sha256(_canonical_json(token_material)),
        }

    @staticmethod
    def _continue_eligible(job):
        if job.get("dismissed_by_owner") is True:
            return False
        status = job.get("status")
        if status == "billing_uncertain":
            return True
        if status == "failed":
            return job.get("stop_reason_code") in CONTINUABLE_STOP_REASON_CODES
        if status != "paused":
            return False
        stop_reason_code = job.get("stop_reason_code")
        if (
            not isinstance(stop_reason_code, str)
            and job.get("progress_schema_version") != 1
        ):
            failures = job.get("failures")
            latest_failure = (
                failures[-1]
                if isinstance(failures, list)
                and failures
                and isinstance(failures[-1], dict)
                else {}
            )
            stop_reason_code = latest_failure.get("code")
        return stop_reason_code in {
            "worker_interrupted",
            "orphan_in_flight",
        }

    @staticmethod
    def _archive_recovered_failures(job):
        failures = job.get("failures")
        if not isinstance(failures, list) or not failures:
            return
        job.setdefault("recovered_failures", []).extend(
            copy.deepcopy(failures)
        )
        job["failures"] = []

    def verify_continue_job(self, job_id):
        job = self._load_job(job_id)
        if not self._continue_eligible(job) or job.get("mode") != "execute":
            raise BatchProductionError(
                "job_not_continuable",
                "This production job is not an interrupted paid job that can be continued.",
                stage="continue_verification",
            )
        descriptor = self._load_plan(job.get("plan_hash"))
        verification = self._scratch_continue_verification(job, descriptor)
        prior = job.get("continued_from_stop")
        interrupted_item_key = job.get("interrupted_item_key_sha256")
        if (
            not isinstance(interrupted_item_key, str)
            and isinstance(prior, dict)
        ):
            interrupted_item_key = prior.get("interrupted_item_key_sha256")
        interrupted_item_verified = (
            isinstance(interrupted_item_key, str)
            and interrupted_item_key in verification["verified_request_keys"]
        )
        billing_may_have_occurred = (
            job.get("billing_may_have_occurred") is True
            or job.get("status") == "billing_uncertain"
            or (
                isinstance(prior, dict)
                and prior.get("billing_may_have_occurred") is True
            )
        )
        stop_reason_code = (
            job.get("stop_reason_code")
            or (prior.get("stop_reason_code") if isinstance(prior, dict) else None)
        )
        if (
            billing_may_have_occurred
            and interrupted_item_key is not None
            and not interrupted_item_verified
        ):
            billing_acknowledgement = (
                "One interrupted request may already have been billed by Google, "
                "even though no usable clip was saved. Continuing will re-request "
                "that missing clip."
            )
        elif billing_may_have_occurred and interrupted_item_verified:
            billing_acknowledgement = (
                "The interrupted request may already have been billed. Its audio "
                "is verified intact on disk, so it will not be requested again; "
                "only missing clips will be requested."
            )
        elif billing_may_have_occurred:
            billing_acknowledgement = (
                "An earlier interrupted request may have been billed. Continuing "
                "will request only audio missing from the fresh disk check."
            )
        elif stop_reason_code == "request_limit_reached":
            billing_acknowledgement = (
                "The approved limit was reached before the next request was sent. "
                "Continuing will request only audio missing from the fresh disk check."
            )
        elif stop_reason_code == "provider_connection_failed":
            billing_acknowledgement = (
                "No provider request was sent. Continuing will request only audio "
                "missing from the fresh disk check."
            )
        elif stop_reason_code == "request_rejected":
            billing_acknowledgement = (
                "The provider rejected its request, which is not expected to have "
                "been billed. Continuing will request only audio missing from the "
                "fresh disk check."
            )
        else:
            billing_acknowledgement = (
                "No provider request was recorded in progress when this job "
                "stopped. Continuing will request only clips missing from the "
                "fresh disk check."
            )
        return {
            "job_id": job_id,
            "plan_hash": job.get("plan_hash"),
            "stop_reason_code": stop_reason_code,
            "stop_reason_title": job.get("stop_reason_title")
            or (prior.get("stop_reason_title") if isinstance(prior, dict) else None),
            "stop_reason_detail": job.get("stop_reason_detail")
            or (prior.get("stop_reason_detail") if isinstance(prior, dict) else None),
            "interrupted_item_label": job.get("interrupted_item_label")
            or "the interrupted audio clip",
            "billing_may_have_occurred": billing_may_have_occurred,
            "interrupted_item_verified": interrupted_item_verified,
            "billing_acknowledgement": billing_acknowledgement,
            "combine_two_speaker_scenes": descriptor.get(
                "combine_two_speaker_scenes",
                descriptor.get("production", {}).get(
                    "combine_two_speaker_scenes",
                    False,
                ),
            ),
            **{
                key: verification[key]
                for key in (
                    "verified_clips",
                    "total_clips",
                    "remaining_clips",
                    "already_sent",
                    "remaining_requests",
                    "minimum_request_limit",
                    "maximum_request_limit",
                    "verification_token",
                )
            },
        }

    def continue_job(
        self,
        job_id,
        *,
        verification_token,
        confirm_continue=False,
        confirm_spend=False,
        approved_plan_hash=None,
        hard_request_limit=None,
    ):
        if self.options.get("batch_audio_execution_enabled") is not True:
            raise BatchProductionError(
                "provider_execution_disabled",
                "Live provider execution is disabled in this installation.",
                stage="continue",
            )
        if confirm_continue is not True:
            raise BatchProductionError(
                "continue_confirmation_required",
                "Continuing requires explicit confirmation.",
                stage="continue",
            )
        with self._lock:
            worker_started = False
            if self._worker and self._worker.is_alive():
                raise BatchProductionError(
                    "worker_busy",
                    "Another production worker is already active.",
                    stage="continue",
                )
            if not _WORKER_GUARD.acquire(blocking=False):
                raise BatchProductionError(
                    "worker_busy",
                    "Another production worker is already active.",
                    stage="continue",
                )
            try:
                job = self._load_job(job_id)
                if not self._continue_eligible(job) or job.get("mode") != "execute":
                    raise BatchProductionError(
                        "job_not_continuable",
                        "This production job is not an interrupted paid job that can be continued.",
                        stage="continue",
                    )
                descriptor = self._load_plan(job.get("plan_hash"))
                expected_combine = descriptor.get(
                    "combine_two_speaker_scenes",
                    descriptor.get("production", {}).get(
                        "combine_two_speaker_scenes",
                        False,
                    ),
                )
                if (
                    job.get("combine_two_speaker_scenes", expected_combine)
                    is not expected_combine
                ):
                    raise BatchProductionError(
                        "combine_setting_changed",
                        "The saved two-speaker batching choice does not match the approved plan.",
                        stage="continue",
                    )
                if (
                    confirm_spend is not True
                    or approved_plan_hash != job.get("plan_hash")
                    or type(hard_request_limit) is not int
                ):
                    raise BatchProductionError(
                        "spend_approval_required",
                        "Continue requires renewed explicit approval for the same plan and a cumulative request limit.",
                        stage="continue",
                    )
                verification = self._scratch_continue_verification(
                    job,
                    descriptor,
                )
                if (
                    not isinstance(verification_token, str)
                    or not hmac.compare_digest(
                        verification_token,
                        verification["verification_token"],
                    )
                ):
                    raise BatchProductionError(
                        "continue_verification_stale",
                        "The verified clips changed after the confirmation was shown. Verify the saved files again before continuing.",
                        stage="continue_verification",
                        details={
                            key: verification[key]
                            for key in (
                                "verified_clips",
                                "total_clips",
                                "remaining_clips",
                                "already_sent",
                                "remaining_requests",
                                "minimum_request_limit",
                                "maximum_request_limit",
                                "verification_token",
                            )
                        },
                    )
                if not (
                    verification["minimum_request_limit"]
                    <= hard_request_limit
                    <= MAX_PROVIDER_REQUESTS
                ):
                    raise BatchProductionError(
                        "spend_approval_required",
                        (
                            "Continue needs a cumulative request limit of at least "
                            f"{verification['minimum_request_limit']} to finish, "
                            f"and no more than {MAX_PROVIDER_REQUESTS}."
                        ),
                        stage="continue",
                    )
                try:
                    _validate_sound_archive_references(
                        self.library,
                        descriptor.get("adventure", {}),
                        descriptor.get("production", {}),
                    )
                except BatchProductionError:
                    raise
                old_stop = {
                    key: job.get(key)
                    for key in (
                        "stop_reason_code",
                        "stop_reason_title",
                        "stop_reason_detail",
                        "interrupted_item_label",
                        "billing_may_have_occurred",
                        "interrupted_item_key_sha256",
                        "stopped_at",
                    )
                }
                job_before_continue = copy.deepcopy(job)
                job["continued_from_stop"] = old_stop
                self._archive_recovered_failures(job)
                job["completed_item_keys"] = verification["verified_item_keys"]
                job["completed_items"] = verification["verified_clips"]
                job["total_items"] = verification["total_clips"]
                verified_generated = set(
                    verification.get("verified_generated_signatures", [])
                )
                old_items = job.get("items")
                if isinstance(old_items, dict):
                    job["items"] = {
                        key: item
                        for key, item in old_items.items()
                        if key in verified_generated
                    }
                    job["newly_recorded_items"] = sum(
                        _nonnegative_count(item.get("story_pieces", 0))
                        for item in job["items"].values()
                        if isinstance(item, dict)
                        and item.get("audio_origin") == "generated"
                    )
                job["rate_limited_models"] = {}
                job.pop("tts_model_status", None)
                job["provider_synthesis_pending"] = False
                job["hard_request_limit"] = hard_request_limit
                job["approved_plan_hash"] = job["plan_hash"]
                job["status"] = "queued"
                job["stage"] = "queued"
                job["outcome"] = None
                job["in_flight"] = None
                job["next_action"] = "Checking saved recordings on disk..."
                job["continue_verification"] = {
                    "verified_clips": verification["verified_clips"],
                    "total_clips": verification["total_clips"],
                    "remaining_requests": verification["remaining_requests"],
                    "already_sent": verification["already_sent"],
                }
                for key in (
                    "stop_reason_code",
                    "stop_reason_title",
                    "stop_reason_detail",
                    "interrupted_item_label",
                    "billing_may_have_occurred",
                    "interrupted_item_key_sha256",
                    "stopped_at",
                    "finished_at",
                ):
                    job.pop(key, None)
                job.setdefault("continuation_timestamps", []).append({
                    "kind": "continued",
                    "at": time.time(),
                })
                self._pause_requested.clear()
                self._cancel_requested.clear()
                self._save_job(job)
                self._worker = threading.Thread(
                    target=self._run_job,
                    args=(job_id, descriptor),
                    name=f"audio-batch-{job_id[:8]}",
                    daemon=True,
                )
                try:
                    self._worker.start()
                    worker_started = True
                except Exception:
                    self._save_job(job_before_continue)
                    raise BatchProductionError(
                        "continue_start_failed",
                        "The verified production worker could not be started.",
                        stage="continue_start",
                    ) from None
                return self._public_job(job, descriptor)
            except Exception:
                if not worker_started:
                    _WORKER_GUARD.release()
                raise

    def get_job(self, job_id):
        if not isinstance(job_id, str) or not re_full_job_id(job_id):
            return None
        for path in self._job_paths(job_id):
            try:
                with self._checkpoint_lock:
                    content = path.read_text(encoding="utf-8")
                job = json.loads(content)
                return self._public_job(job)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
        return None

    def list_jobs(self):
        return self._cached_job_list(
            ("jobs", 50),
            (self.jobs_root, *self._legacy_jobs_roots),
            lambda: self._read_job_list(),
        )

    @staticmethod
    def _directory_signature(directories):
        signature = []
        for directory in directories:
            try:
                info = directory.stat()
            except FileNotFoundError:
                signature.append((os.fspath(directory), None))
            except OSError:
                signature.append((os.fspath(directory), "unavailable"))
            else:
                signature.append((
                    os.fspath(directory),
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                    getattr(info, "st_ino", None),
                ))
        return tuple(signature)

    def _invalidate_job_list_cache(self):
        with self._job_summary_cache_lock:
            self._job_summary_generation += 1
            self._job_summary_cache.clear()

    def invalidate_audio_cache_validation(self):
        with self._cache_integrity_lock:
            self._verified_speech_caches.clear()
            self._verified_music_caches.clear()

    def _cached_job_list(self, key, directories, build):
        with self._job_summary_cache_lock:
            generation = self._job_summary_generation
            signature = self._directory_signature(directories)
            cached = self._job_summary_cache.get(key)
            if cached and cached[0] == (generation, signature):
                return copy.deepcopy(cached[1])
        result = build()
        with self._job_summary_cache_lock:
            current_signature = self._directory_signature(directories)
            if (
                generation == self._job_summary_generation
                and signature == current_signature
            ):
                self._job_summary_cache[key] = (
                    (generation, current_signature),
                    copy.deepcopy(result),
                )
        return result

    def _read_job_list(self):
        jobs = []
        job_ids = {
            path.stem
            for root in (self.jobs_root, *self._legacy_jobs_roots)
            for path in root.glob("*.json")
        }
        for job_id in sorted(job_ids):
            job = self.get_job(job_id)
            if job:
                jobs.append(job)
        return jobs[-50:]

    @staticmethod
    def _read_recent_job_list(root, get_job, limit):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError("limit must be a non-negative integer.")
        paths = sorted(
            root.glob("*.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        return [
            job
            for path in paths[:limit]
            if (job := get_job(path.stem)) is not None
        ]

    def _recent_job_records(self):
        job_ids = {
            path.stem
            for root in (self.jobs_root, *self._legacy_jobs_roots)
            for path in root.glob("*.json")
            if re_full_job_id(path.stem)
        }
        records = []
        for job_id in sorted(job_ids):
            try:
                job = self._load_job(job_id)
            except BatchProductionError:
                continue
            if not isinstance(job, dict) or job.get("job_id") != job_id:
                continue
            try:
                updated = float(job.get("updated_at"))
                if not math.isfinite(updated):
                    raise ValueError
            except (TypeError, ValueError):
                record_path = next(
                    (
                        path
                        for path in self._job_paths(job_id)
                        if path.is_file()
                    ),
                    None,
                )
                try:
                    updated = record_path.stat().st_mtime
                except (AttributeError, OSError):
                    continue
            records.append((updated, job_id, job))
        return sorted(
            records,
            key=lambda record: (-record[0], record[1]),
        )

    def describe_job(self, job_id, job=None):
        if not isinstance(job_id, str) or not re_full_job_id(job_id):
            return None
        if job is None:
            try:
                job = self._load_job(job_id)
            except BatchProductionError:
                return None
        if not isinstance(job, dict) or job.get("job_id") != job_id:
            return None
        result = self._public_job(job)
        saved_paths = job.get("paths")
        paths = saved_paths if isinstance(saved_paths, dict) else {}
        result["paths"] = {
            key: copy.deepcopy(paths[key])
            for key in ("package", "import_status", "import_report")
            if isinstance(paths.get(key), str)
        }
        result["import_status"] = result["paths"].get(
            "import_status",
            "unknown",
        )

        report_path = self.reports_root / f"{job_id}.txt"
        result["report_available"] = report_path.is_file()
        if result["report_available"]:
            result["report_endpoint"] = (
                f"api/batch-production/jobs/{job_id}/report"
            )

        import_report_path = self.reports_root / f"import-{job_id}.txt"
        if import_report_path.is_file():
            result["import_report_endpoint"] = (
                f"api/batch-production/jobs/{job_id}/import-report"
            )

        package_path = self.packages_root / f"{job_id}.zip"
        result["package_available"] = package_path.is_file()
        review_report_path = self.reports_root / f"review-{job_id}.json"
        result["review_report_available"] = (
            package_path.is_file() or review_report_path.is_file()
        )
        if result["package_available"]:
            result["package_endpoint"] = (
                f"api/batch-production/jobs/{job_id}/package"
            )
        if result["review_report_available"]:
            result["review_report_endpoint"] = (
                f"api/batch-production/jobs/{job_id}/production-review-report"
            )
        elif result.get("import_status") in {
            "imported",
            "already_available",
            "published",
        }:
            result["package_cleanup_status"] = "imported_zip_cleared"
        return result

    def recent_jobs(self, limit=10):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError("limit must be a non-negative integer.")
        return self._cached_job_list(
            ("recent", limit),
            (
                self.jobs_root,
                *self._legacy_jobs_roots,
                self.packages_root,
                self.reports_root,
            ),
            lambda: self._read_recent_story_jobs(limit),
        )

    def _read_recent_story_jobs(self, limit):
        if limit == 0:
            return []
        jobs = []
        for _updated, job_id, job in self._recent_job_records():
            if (
                job.get("status") == "cancelled"
                or job.get("dismissed_by_owner") is True
            ):
                continue
            summary = self.describe_job(job_id, job)
            if summary is not None:
                jobs.append(summary)
                if len(jobs) >= limit:
                    break
        return jobs

    def latest_job(self):
        jobs = self.recent_jobs(limit=1)
        return jobs[0] if jobs else None

    def start_operator_audition(self, mode, *, confirm_paid_spend=False):
        if not self._provider_execution_available():
            raise BatchProductionError(
                "provider_execution_disabled",
                "Paid audio production is turned off in this installation.",
                stage="preflight",
            )
        if confirm_paid_spend is not True:
            raise BatchProductionError(
                "audition_confirmation_required",
                "Confirm the paid voice audition before any provider request can start.",
                stage="preflight",
            )
        if (
            not isinstance(mode, str)
            or mode not in {"flash_only", "lite_only", "side_by_side"}
        ):
            raise BatchProductionError(
                "audition_mode_invalid",
                "Choose Flash, Flash-Lite, or a side-by-side voice comparison.",
                stage="validation",
            )
        if not callable(self.execute_provider_factory) and self.provider is None:
            raise BatchProductionError(
                "provider_unavailable",
                "The approved speech provider is not available.",
                stage="preflight",
            )
        audition_model = (
            "gemini-3.8-flash-tts"
            if mode == "flash_only"
            else "gemini-3.8-flash-lite-tts"
        )
        request_models = (
            [audition_model] * len(OPERATOR_AUDITION_PHRASES)
            if mode != "side_by_side"
            else [
                model
                for _phrase_id, _text in OPERATOR_AUDITION_PHRASES
                for model in (
                    "gemini-3.8-flash-lite-tts",
                    "gemini-3.8-flash-tts",
                )
            ]
        )
        if len(request_models) > MAX_OPERATOR_AUDITION_REQUESTS:
            raise BatchProductionError(
                "audition_request_limit_invalid",
                "The voice audition exceeds its six-request safety limit.",
                stage="preflight",
            )
        if not _WORKER_GUARD.acquire(blocking=False):
            raise BatchProductionError(
                "worker_busy",
                "Another audio production task is already running.",
                stage="preflight",
            )

        audition_id = uuid.uuid4().hex
        items = []
        for index, (phrase_id, _text) in enumerate(OPERATOR_AUDITION_PHRASES):
            label = phrase_id.replace("_", " ").capitalize()
            models = (
                (audition_model,)
                if mode != "side_by_side"
                else (
                    "gemini-3.8-flash-lite-tts",
                    "gemini-3.8-flash-tts",
                )
            )
            for model in models:
                items.append({
                    "index": len(items),
                    "phrase_id": phrase_id,
                    "label": label,
                    "model": model,
                    "status": "queued",
                })
        state = {
            "schema_version": 1,
            "audition_id": audition_id,
            "mode": mode,
            "status": "queued",
            "stage": "queued",
            "request_limit": len(request_models),
            "requests_started": 0,
            "requests_counted": 0,
            "completed_items": 0,
            "items": items,
            "in_flight": None,
            "cancel_requested": False,
            "failure": None,
            "next_action": "The paid Operator voice audition is queued.",
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        try:
            with self._audition_lock:
                self._save_operator_audition(state)
                self._write_operator_audition_report(state)
                worker = threading.Thread(
                    target=self._run_operator_audition,
                    args=(audition_id,),
                    name=f"operator-audition-{audition_id[:8]}",
                    daemon=True,
                )
                self._audition_worker = worker
                worker.start()
        except Exception:
            with self._audition_lock:
                state["status"] = "failed"
                state["stage"] = "job_start"
                state["failure"] = {
                    "code": "audition_job_start_failed",
                    "error_type": "local_start_failure",
                    "billing_uncertain": False,
                }
                state["next_action"] = (
                    "No voice request was started. Download the audition report "
                    "and check local storage before trying again."
                )
                state["updated_at"] = time.time()
                try:
                    self._save_operator_audition(state)
                    self._write_operator_audition_report(state)
                except OSError:
                    pass
            _WORKER_GUARD.release()
            raise BatchProductionError(
                "audition_job_start_failed",
                "The voice audition could not be started locally.",
                stage="job_start",
            ) from None
        return self.get_operator_audition(audition_id)

    def _provider_execution_available(self):
        api_key = self.options.get("gemini_api_key")
        return (
            self.options.get("audio_production_enabled") is True
            and self.options.get("batch_audio_execution_enabled") is True
            and isinstance(api_key, str)
            and bool(api_key.strip())
            and self.options.get("silent_test_mode") is not True
        )

    def get_operator_audition(self, audition_id):
        state = self._load_operator_audition(audition_id)
        if state is None:
            return None
        return self._public_operator_audition(state)

    def get_operator_audition_audio(self, audition_id, item_index):
        if (
            not isinstance(audition_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", audition_id)
            or type(item_index) is not int
            or not 0 <= item_index < MAX_OPERATOR_AUDITION_REQUESTS
        ):
            return None
        state = self._load_operator_audition(audition_id)
        if state is None:
            return None
        item = next(
            (
                value for value in state.get("items", [])
                if isinstance(value, dict)
                and value.get("index") == item_index
                and value.get("status") == "completed"
                and value.get("model") in TTS_MODELS
            ),
            None,
        )
        if item is None:
            return None
        path = self.auditions_root / (
            f"{audition_id}-{item_index}-{item['model']}-telephone.wav"
        )
        maximum_bytes = 8000 * self.library.max_duration_seconds * 2 + 64 * 1024
        try:
            with path.open("rb") as audio_file:
                content = audio_file.read(maximum_bytes + 1)
        except OSError:
            return None
        if (
            len(content) > maximum_bytes
            or not self._valid_cached_speech_wav(content)
        ):
            return None
        return content

    def get_operator_audition_report(self, audition_id):
        if (
            not isinstance(audition_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", audition_id)
        ):
            return None
        state = self._load_operator_audition(audition_id)
        if state is None:
            return None
        path = self.audition_reports_root / f"{audition_id}.txt"
        try:
            return path.read_bytes()
        except OSError:
            return None

    def cancel_operator_audition(self, audition_id):
        with self._audition_lock:
            state = self._load_operator_audition(audition_id)
            if state is None:
                return None
            if state.get("status") not in {"queued", "running"}:
                raise BatchProductionError(
                    "audition_not_cancellable",
                    "This voice audition has already finished.",
                    stage="cancel",
                )
            state["cancel_requested"] = True
            state["stage"] = "cancel_requested"
            state["next_action"] = (
                "The audition will stop safely after any voice request already in progress."
            )
            state["updated_at"] = time.time()
            self._save_operator_audition(state)
            return self._public_operator_audition(state)

    def _run_operator_audition(self, audition_id):
        last_request_at = None
        state = None
        try:
            with self._audition_lock:
                state = self._load_operator_audition(audition_id)
                if state is None:
                    return
                state["status"] = "running"
                state["stage"] = "provider_setup"
                state["next_action"] = (
                    "The audition is preparing three fixed Operator phrases."
                )
                state["updated_at"] = time.time()
                self._save_operator_audition(state)
            provider = self._resolve_execute_provider()
            client = AudioProviderClient(
                provider,
                max_requests=state["request_limit"],
                on_request_start=lambda count: self._checkpoint_audition_request(
                    audition_id,
                    count,
                ),
            )
            for item in state["items"]:
                if self._audition_cancellation_requested(audition_id):
                    self._finish_operator_audition(
                        audition_id,
                        "cancelled",
                        "cancelled",
                        "The audition was stopped safely; completed recordings remain available.",
                    )
                    return
                if last_request_at is not None:
                    if not self._wait_for_audition_tts_slot(
                        audition_id,
                        last_request_at,
                    ):
                        self._finish_operator_audition(
                            audition_id,
                            "cancelled",
                            "cancelled",
                            "The audition was stopped safely; completed recordings remain available.",
                        )
                        return
                phrase = next(
                    text for phrase_id, text in OPERATOR_AUDITION_PHRASES
                    if phrase_id == item["phrase_id"]
                )
                direction = (
                    f"{DEFAULT_OPERATOR_PERFORMANCE_DIRECTION} "
                    "Deliver the short switchboard line naturally, without theatrical exaggeration."
                )
                try:
                    audio = client.synthesize_speech(
                        phrase,
                        "Kore",
                        direction=direction,
                        model=item["model"],
                    )
                except ProviderAudioError:
                    raise
                except Exception:
                    raise BillingUncertainTimeoutError(
                        "The provider adapter failed after a request may have been sent.",
                        code="provider_error",
                    ) from None
                if not isinstance(audio, bytes) or not audio:
                    raise BillingUncertainTimeoutError(
                        "The provider returned no complete voice recording.",
                        code="incomplete_stream",
                    )
                with self._audition_lock:
                    state = self._load_operator_audition(audition_id)
                    if state is None:
                        raise BatchProductionError(
                            "audition_checkpoint_missing",
                            "The audition checkpoint could not be found.",
                            stage="checkpoint",
                        )
                    state["in_flight"] = None
                    state["stage"] = "audio_conversion"
                    state["updated_at"] = time.time()
                    self._save_operator_audition(state)
                master = (
                    audio_mixer._master_wav_bytes(
                        audio_mixer._read_master_wav(audio)
                    )
                    if audio.startswith(b"RIFF")
                    else _pcm_to_wav(audio)
                )
                if not self._valid_cached_master_wav(master):
                    raise BatchProductionError(
                        "audition_audio_invalid",
                        "The returned voice recording did not pass audio checks.",
                        stage="audio_validation",
                    )
                master_path = self.auditions_root / (
                    f"{audition_id}-{item['index']}-{item['model']}-master.wav"
                )
                _atomic_write(master_path, master)
                telephone, quality = self._telephone_derivative(master)
                if (
                    not self._valid_cached_speech_wav(telephone)
                    or quality.get("status") != "valid"
                    or not self._quality_is_acceptable(quality)
                ):
                    raise BatchProductionError(
                        "telephone_conversion_failed",
                        "A telephone-quality recording could not be validated.",
                        stage="telephone_conversion",
                    )
                telephone_path = self.auditions_root / (
                    f"{audition_id}-{item['index']}-{item['model']}-telephone.wav"
                )
                _atomic_write(telephone_path, telephone)
                with self._audition_lock:
                    state = self._load_operator_audition(audition_id)
                    if state is None:
                        raise BatchProductionError(
                            "audition_checkpoint_missing",
                            "The audition checkpoint could not be found.",
                            stage="checkpoint",
                        )
                    current_item = state["items"][item["index"]]
                    current_item["status"] = "completed"
                    current_item["quality"] = {
                        "status": quality.get("status"),
                        "peak_dbfs": quality.get("peak_dbfs"),
                        "rms_dbfs": quality.get("rms_dbfs"),
                    }
                    state["completed_items"] += 1
                    state["in_flight"] = None
                    state["stage"] = "voice_audition"
                    state["updated_at"] = time.time()
                    self._save_operator_audition(state)
                last_request_at = state.get("last_request_at")
                if self._audition_cancellation_requested(audition_id):
                    self._finish_operator_audition(
                        audition_id,
                        "cancelled",
                        "cancelled",
                        "The audition was stopped safely; completed recordings remain available.",
                    )
                    return
            self._finish_operator_audition(
                audition_id,
                "completed",
                "completed",
                "Play the saved recordings below to compare the Operator voice.",
            )
        except ProviderAudioError as error:
            if error.code == "audition_cancelled":
                self._finish_operator_audition(
                    audition_id,
                    "cancelled",
                    "cancelled",
                    "The audition was stopped safely; completed recordings remain available.",
                )
                return
            uncertain = error.billing_uncertain
            rate_limited = error.code == "rate_limited" and error.status_code == 429
            failure_code = (
                "provider_rate_limited" if rate_limited else error.code
            )
            status = "rate_limited" if rate_limited else (
                "billing_uncertain" if uncertain else "failed"
            )
            next_action = (
                _batch_next_action("provider_rate_limited")
                if rate_limited
                else (
                    "Do not repeat this uncertain voice request. Review the saved "
                    "audition report; completed recordings are preserved."
                    if uncertain
                    else _batch_next_action(failure_code)
                )
            )
            self._fail_operator_audition(
                audition_id,
                status,
                failure_code,
                "provider_request",
                next_action,
                error_type=type(error).__name__,
                provider_http_status=error.status_code,
                billing_uncertain=uncertain,
            )
        except BatchProductionError as error:
            self._fail_operator_audition(
                audition_id,
                "failed",
                error.code,
                error.stage,
                (
                    "Review the saved audition report. Previously completed "
                    "recordings and the returned master are preserved."
                ),
                error_type=type(error).__name__,
                billing_uncertain=False,
            )
        except Exception as error:
            state = self._load_operator_audition(audition_id)
            uncertain = bool(state and state.get("in_flight") is not None)
            self._fail_operator_audition(
                audition_id,
                "billing_uncertain" if uncertain else "failed",
                "local_audition_failure",
                "local_processing",
                (
                    "Do not repeat a possibly billed voice request. Download the "
                    "audition report; completed recordings are preserved."
                    if uncertain
                    else "Download the audition report and check local storage before trying again."
                ),
                error_type=type(error).__name__,
                billing_uncertain=uncertain,
            )
        finally:
            with self._audition_lock:
                self._audition_worker = None
            _WORKER_GUARD.release()

    def _checkpoint_audition_request(self, audition_id, request_count):
        with self._audition_lock:
            state = self._load_operator_audition(audition_id)
            if state is None:
                raise ValueError("The audition checkpoint is unavailable.")
            if state.get("cancel_requested") is True:
                raise ProviderAudioError(
                    "audition_cancelled",
                    "The audition was cancelled before another voice request started.",
                )
            item = next(
                (
                    value for value in state["items"]
                    if value.get("status") == "queued"
                ),
                None,
            )
            if item is None or request_count > state["request_limit"]:
                raise ProviderAudioError(
                    "audition_request_limit_invalid",
                    "The audition request ceiling was reached; no extra request was sent.",
                )
            started_at = time.time()
            item["status"] = "in_progress"
            state["requests_started"] = request_count
            state["requests_counted"] = request_count
            state["in_flight"] = {
                "item_index": item["index"],
                "started_at": started_at,
            }
            state["last_request_at"] = started_at
            state["stage"] = "provider_request"
            state["updated_at"] = started_at
            self._save_operator_audition(state)

    def _audition_cancellation_requested(self, audition_id):
        with self._audition_lock:
            state = self._load_operator_audition(audition_id)
            return state is None or state.get("cancel_requested") is True

    def _wait_for_audition_tts_slot(self, audition_id, last_request_at):
        while True:
            if self._audition_cancellation_requested(audition_id):
                return False
            elapsed = max(0.0, time.time() - last_request_at)
            remaining = max(0.0, self.tts_request_interval_seconds - elapsed)
            if remaining <= 0:
                return True
            time.sleep(min(remaining, TTS_PACING_CHECK_INTERVAL_SECONDS))

    def _finish_operator_audition(
        self,
        audition_id,
        status,
        outcome,
        next_action,
    ):
        with self._audition_lock:
            state = self._load_operator_audition(audition_id)
            if state is None:
                return
            state["status"] = status
            state["outcome"] = outcome
            state["stage"] = status
            state["in_flight"] = None
            state["next_action"] = next_action
            state["updated_at"] = time.time()
            self._save_operator_audition(state)
            self._write_operator_audition_report(state)

    def _fail_operator_audition(
        self,
        audition_id,
        status,
        code,
        stage,
        next_action,
        *,
        error_type,
        billing_uncertain,
        provider_http_status=None,
    ):
        with self._audition_lock:
            state = self._load_operator_audition(audition_id)
            if state is None:
                return
            in_flight = state.get("in_flight")
            state["status"] = status
            state["outcome"] = status
            state["stage"] = stage
            state["failure"] = {
                "code": code,
                "stage": stage,
                "error_type": error_type,
                "billing_uncertain": billing_uncertain,
                "provider_http_status": (
                    provider_http_status
                    if type(provider_http_status) is int
                    else None
                ),
                "in_flight_item": (
                    in_flight.get("item_index")
                    if isinstance(in_flight, dict)
                    and type(in_flight.get("item_index")) is int
                    else None
                ),
            }
            state["in_flight"] = None
            state["next_action"] = next_action
            state["updated_at"] = time.time()
            self._save_operator_audition(state)
            self._write_operator_audition_report(state)

    def _public_operator_audition(self, state):
        audition_id = state["audition_id"]
        report_path = self.audition_reports_root / f"{audition_id}.txt"
        items = []
        for item in state.get("items", []):
            if not isinstance(item, dict):
                continue
            result = {
                "index": item["index"],
                "label": item["label"],
                "model": item["model"],
                "status": item["status"],
            }
            if item.get("status") == "completed":
                result["audio_url"] = (
                    f"api/batch-production/operator-auditions/"
                    f"{audition_id}/audio/{item['index']}"
                )
            items.append(result)
        return {
            "audition_id": audition_id,
            "mode": state.get("mode"),
            "status": state.get("status"),
            "stage": state.get("stage"),
            "requests_started": state.get("requests_started", 0),
            "requests_counted": state.get("requests_counted", 0),
            "request_limit": state.get("request_limit", 0),
            "completed_items": state.get("completed_items", 0),
            "total_items": len(items),
            "items": items,
            "failure": copy.deepcopy(state.get("failure")),
            "next_action": state.get("next_action"),
            "report_available": report_path.is_file(),
            "report_endpoint": (
                f"api/batch-production/operator-auditions/"
                f"{audition_id}/report"
                if report_path.is_file()
                else None
            ),
        }

    def _save_operator_audition(self, state):
        state["updated_at"] = time.time()
        path = self.auditions_root / f"{state['audition_id']}.json"
        _atomic_write(path, _canonical_json(state))

    def _load_operator_audition(self, audition_id):
        if (
            not isinstance(audition_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", audition_id)
        ):
            return None
        path = self.auditions_root / f"{audition_id}.json"
        with self._audition_lock:
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                return None
            if (
                not isinstance(state, dict)
                or state.get("schema_version") != 1
                or state.get("audition_id") != audition_id
                or state.get("mode")
                not in {"flash_only", "lite_only", "side_by_side"}
                or not isinstance(state.get("items"), list)
                or len(state["items"]) not in {3, 6}
            ):
                return None
            return state

    def _write_operator_audition_report(self, state):
        failure = state.get("failure")
        lines = [
            "BooMyers Operator Voice Audition",
            f"Outcome: {str(state.get('outcome') or state.get('status')).upper()}",
            f"Audition: {state.get('audition_id')}",
            f"Mode: {state.get('mode')}",
            f"Stage: {state.get('stage')}",
            f"Requests planned: {state.get('request_limit', 0)}",
            f"Requests started: {state.get('requests_started', 0)}",
            f"Requests counted against the hard limit: {state.get('requests_counted', 0)}",
            f"Completed recordings: {state.get('completed_items', 0)} / {len(state.get('items', []))}",
            "Voice: Kore (Operator only)",
            "Provider calls: only explicitly confirmed requests",
        ]
        for item in state.get("items", []):
            if isinstance(item, dict):
                lines.append(
                    f"Recording {item.get('index')}: {item.get('label')} "
                    f"model={item.get('model')} status={item.get('status')}"
                )
        if isinstance(failure, dict):
            lines.extend([
                f"Failure code: {failure.get('code', 'unknown')}",
                f"Failure stage: {failure.get('stage', 'unknown')}",
                f"Error type: {failure.get('error_type', 'unknown')}",
                f"Billing uncertain: {failure.get('billing_uncertain') is True}",
            ])
            if type(failure.get("provider_http_status")) is int:
                lines.append(
                    f"Provider HTTP status: {failure['provider_http_status']}"
                )
        lines.extend([
            "Puzzle answers and ordinary gameplay data: not used.",
            f"What to do next: {state.get('next_action') or 'Review the saved recordings.'}",
            "",
        ])
        _atomic_write(
            self.audition_reports_root / f"{state['audition_id']}.txt",
            "\n".join(lines).encode("utf-8"),
        )

    def _recover_orphan_auditions(self):
        for path in self.auditions_root.glob("*.json"):
            audition_id = path.stem
            state = self._load_operator_audition(audition_id)
            if state is None or state.get("status") not in {"queued", "running"}:
                continue
            in_flight = state.get("in_flight")
            uncertain = isinstance(in_flight, dict)
            state["status"] = (
                "billing_uncertain"
                if uncertain
                else "cancelled"
                if state.get("cancel_requested") is True
                else "failed"
            )
            state["outcome"] = state["status"]
            state["stage"] = "restart_recovery"
            state["failure"] = {
                "code": (
                    "billing_uncertain_after_restart"
                    if uncertain
                    else "audition_interrupted_by_restart"
                ),
                "stage": "restart_recovery",
                "error_type": "process_restart",
                "billing_uncertain": uncertain,
                "provider_http_status": None,
                "in_flight_item": (
                    in_flight.get("item_index")
                    if isinstance(in_flight, dict)
                    else None
                ),
            }
            state["in_flight"] = None
            state["next_action"] = (
                "Do not repeat the possibly billed request. Download the audition "
                "report; any completed recordings remain available."
                if uncertain
                else "The interrupted audition did not start another request. Review the report before starting a new one."
            )
            self._save_operator_audition(state)
            self._write_operator_audition_report(state)

    def _recover_orphan_phrase_batches(self):
        for path in self.phrase_jobs_root.glob("*.json"):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
            if (
                not isinstance(job, dict)
                or not re_full_job_id(job.get("job_id"))
                or job.get("status") not in {"queued", "running"}
            ):
                continue
            in_flight = job.get("in_flight")
            uncertain = isinstance(in_flight, dict)
            job["status"] = (
                "billing_uncertain"
                if uncertain
                else "cancelled"
                if job.get("cancel_requested") is True
                else "failed"
            )
            job["outcome"] = "permanent_failure" if uncertain else job["status"]
            job["stage"] = "restart_recovery"
            job["in_flight"] = None
            job["failures"].append({
                "code": (
                    "billing_uncertain_after_restart"
                    if uncertain
                    else "phrase_batch_interrupted_by_restart"
                ),
                "stage": "restart_recovery",
                "error_type": "process_restart",
                "billing_uncertain": uncertain,
            })
            job["next_action"] = (
                "Do not repeat the possibly billed request. Download the report; "
                "all previously saved phrases are preserved."
                if uncertain
                else (
                    "The interrupted batch started no uncertain request. Create a "
                    "fresh plan; saved phrases will be skipped automatically."
                )
            )
            self._save_phrase_batch_job(job)
            try:
                descriptor = self._load_phrase_plan(job.get("plan_hash"))
            except BatchProductionError:
                descriptor = {"selected_tts_model": "unknown"}
            self._write_phrase_batch_report(job, descriptor)

    def pause_job(self, job_id):
        job = self._load_job(job_id)
        if job.get("status") not in {"queued", "running", "pause_requested"}:
            raise BatchProductionError(
                "job_not_pausable",
                "Only a queued or running batch can be paused.",
                stage="pause",
            )
        self._pause_requested.set()
        job["status"] = "pause_requested"
        job["stage"] = "pause_requested"
        job["next_action"] = "The worker will pause safely after its current item."
        self._save_job(job)
        return self._public_job(job)

    def resume_job(
        self,
        job_id,
        *,
        confirm_spend=False,
        approved_plan_hash=None,
        hard_request_limit=None,
    ):
        job = self._load_job(job_id)
        if job.get("status") != "paused":
            raise BatchProductionError(
                "job_not_resumable",
                "Only a safely paused batch can be resumed.",
                stage="resume",
            )
        if job.get("mode") == "execute":
            if (
                confirm_spend is not True
                or approved_plan_hash != job["plan_hash"]
                or type(hard_request_limit) is not int
            ):
                raise BatchProductionError(
                    "spend_approval_required",
                    "Resume requires renewed explicit approval for the same plan and a cumulative request limit.",
                    stage="resume",
                )
        descriptor = self._load_plan(job["plan_hash"])
        if job.get("mode") == "execute":
            used_requests = job.get(
                "requests_counted",
                job.get("requests_started", 0),
            )
            if type(used_requests) is not int or used_requests < 0:
                raise BatchProductionError(
                    "job_progress_invalid",
                    "The saved provider request count is invalid; the job was not resumed.",
                    stage="resume",
                    next_action="Keep the saved job unchanged and download its production report for review.",
                )
            verification = self._scratch_continue_verification(
                job,
                descriptor,
            )
            remaining_requests = verification["remaining_requests"]
            minimum_request_limit = used_requests + remaining_requests
            if not minimum_request_limit <= hard_request_limit <= MAX_PROVIDER_REQUESTS:
                raise BatchProductionError(
                    "spend_approval_required",
                    (
                        f"Resume needs a cumulative request limit of at least "
                        f"{used_requests} already used + {remaining_requests} remaining "
                        f"= {minimum_request_limit} to finish, and no more than "
                        f"{MAX_PROVIDER_REQUESTS}."
                    ),
                    stage="resume",
                )
        try:
            _validate_sound_archive_references(
                self.library,
                descriptor.get("adventure", {}),
                descriptor.get("production", {}),
            )
        except BatchProductionError as error:
            self._write_preparation_failure(
                error.code,
                error.stage,
                str(error),
            )
            raise
        with self._lock:
            if self._worker and self._worker.is_alive():
                self._worker.join(timeout=5)
                if self._worker.is_alive():
                    raise BatchProductionError(
                        "worker_busy",
                        "Another batch production worker is still active.",
                        stage="resume",
                    )
            if not _WORKER_GUARD.acquire(blocking=False):
                raise BatchProductionError(
                    "worker_busy",
                    "Another batch production worker is already active.",
                    stage="resume",
                )
            self._pause_requested.clear()
            self._cancel_requested.clear()
            prior_stop = {
                key: copy.deepcopy(job.get(key))
                for key in (
                    "stop_reason_code",
                    "stop_reason_title",
                    "stop_reason_detail",
                    "interrupted_item_label",
                    "billing_may_have_occurred",
                    "stopped_at",
                )
                if key in job
            }
            if prior_stop:
                job.setdefault("recovered_stops", []).append(prior_stop)
            self._archive_recovered_failures(job)
            job.pop("rate_limited_models", None)
            job.pop("tts_model_status", None)
            for key in (
                "stop_reason_code",
                "stop_reason_title",
                "stop_reason_detail",
                "interrupted_item_label",
                "billing_may_have_occurred",
                "interrupted_item_key_sha256",
                "stopped_at",
                "finished_at",
            ):
                job.pop(key, None)
            if job.get("mode") == "execute":
                job["hard_request_limit"] = hard_request_limit
            job["provider_synthesis_pending"] = False
            job["status"] = "queued"
            job["stage"] = "resuming"
            job["next_action"] = "Checking saved recordings on disk..."
            job["updated_at"] = time.time()
            job.setdefault("continuation_timestamps", []).append({
                "kind": "resumed",
                "at": job["updated_at"],
            })
            self._save_job(job)
            self._worker = threading.Thread(
                target=self._run_job,
                args=(job_id, descriptor),
                name=f"audio-batch-{job_id[:8]}",
                daemon=True,
            )
            try:
                self._worker.start()
            except Exception:
                _WORKER_GUARD.release()
                raise
        return self._public_job(job, descriptor)

    def get_report(self, job_id):
        if not re_full_job_id(job_id):
            return None
        path = self.reports_root / f"{job_id}.txt"
        try:
            return path.read_bytes()
        except OSError:
            return None

    def get_import_report(self, job_id):
        if not re_full_job_id(job_id):
            return None
        path = self.reports_root / f"import-{job_id}.txt"
        try:
            return path.read_bytes()
        except OSError:
            return None

    def get_production_review_report(self, job_id):
        if not re_full_job_id(job_id):
            return None
        if not self._load_job(job_id):
            return None
        report_path = self.reports_root / f"review-{job_id}.json"
        try:
            content = report_path.read_bytes()
        except FileNotFoundError:
            content = None
        except OSError:
            return None
        if content is not None:
            return self._validated_production_review_report(content)
        try:
            path = self.packages_root / f"{job_id}.zip"
            with zipfile.ZipFile(path, "r") as archive:
                content = archive.read("sources/production-review-report.json")
            return self._validated_production_review_report(content)
        except (
            KeyError,
            OSError,
            zipfile.BadZipFile,
        ):
            return None

    def _write_ambience_repair_report(self, report):
        stem = report["operation_id"]
        path = self.ambience_repair_reports_root / f"{stem}.json"
        text_path = self.ambience_repair_reports_root / f"{stem}.txt"
        try:
            _atomic_write(path, _canonical_json(report))
            lines = [
                (
                    "Outcome: PREVIEW READY"
                    if report.get("status") == "preview_ready"
                    else "Outcome: SUCCESS"
                    if report.get("status") == "completed"
                    else "Outcome: FAILED"
                ),
                f"Operation: {report.get('operation', 'unknown')}",
                (
                    "Installed adventure: "
                    f"{report.get('adventure_id', 'unknown')}@"
                    f"{report.get('revision', 'unknown')}"
                ),
                f"Provider API calls: {report.get('provider_calls', 0)}",
                (
                    "Estimated cost: £"
                    f"{report.get('estimated_cost_gbp', 0.0):.2f}"
                ),
                (
                    "Master files required: "
                    f"{report.get('master_files_required', 0)}"
                ),
                "",
                "Events:",
            ]
            events = report.get("events", [])
            if isinstance(events, list):
                for event in events:
                    if not isinstance(event, dict):
                        continue
                    line = f"- {event.get('event_id', 'unknown event')}"
                    if isinstance(event.get("file"), str):
                        line += f" ({event['file']})"
                    if isinstance(event.get("duration_seconds"), (int, float)):
                        line += f": {event['duration_seconds']} seconds"
                    lines.append(line)
                    cues = event.get("cues", [])
                    if isinstance(cues, list):
                        for cue in cues:
                            if not isinstance(cue, dict):
                                continue
                            lines.append(
                                "  - "
                                f"{cue.get('asset_id', 'unknown asset')} "
                                f"revision {cue.get('revision', 'unknown')}, "
                                f"gain {cue.get('gain_db', 'unknown')} dB"
                            )
                    quality = event.get("quality")
                    if isinstance(quality, dict):
                        lines.append(
                            "  - Telephone quality: "
                            f"peak {quality.get('peak_dbfs', 'unknown')} dBFS, "
                            f"RMS {quality.get('rms_dbfs', 'unknown')} dBFS, "
                            "clipped fraction "
                            f"{quality.get('clipped_fraction', 'unknown')}"
                        )
            failure = report.get("failure")
            if isinstance(failure, dict):
                lines.extend([
                    "",
                    "Failure:",
                    f"- Code: {failure.get('code', 'unknown')}",
                    f"- Stage: {failure.get('stage', 'unknown')}",
                    f"- What happened: {failure.get('message', 'unknown')}",
                ])
                details = failure.get("details")
                if isinstance(details, dict):
                    for key, value in details.items():
                        if isinstance(value, (str, int, float, bool)):
                            lines.append(
                                f"- {key.replace('_', ' ').title()}: {value}"
                            )
                lines.append(
                    f"- Next action: {failure.get('next_action', 'Review the report.')}"
                )
            _atomic_write(
                text_path,
                ("\n".join(lines) + "\n").encode("utf-8"),
            )
            return text_path.name
        except OSError as error:
            LOGGER.exception(
                "Ambience repair report save failed operation=%s error_type=%s.",
                stem,
                type(error).__name__,
            )
            return None

    @staticmethod
    def _ambience_repair_error_report(
        operation_id,
        operation,
        adventure_id,
        revision,
        error,
    ):
        details = (
            error.details if isinstance(error, BatchProductionError) else {}
        )
        return {
            "schema_version": 1,
            "operation_id": operation_id,
            "operation": operation,
            "status": "failed",
            "adventure_id": adventure_id,
            "revision": revision,
            "failure": {
                "code": (
                    error.code if isinstance(error, BatchProductionError)
                    else "ambience_repair_failed"
                ),
                "stage": (
                    error.stage if isinstance(error, BatchProductionError)
                    else "ambience_repair"
                ),
                "message": str(error)[:500],
                "exception_type": type(error).__name__,
                "details": details,
                "next_action": (
                    error.next_action
                    if isinstance(error, BatchProductionError)
                    else "Download the report and retry after confirming the installed adventure and Sound Archive are healthy."
                ),
            },
            "provider_calls": 0,
            "estimated_cost_gbp": 0.0,
        }

    def _prepare_installed_ambience_repair(
        self,
        adventure_id,
        revision,
        production,
        *,
        confirmed_unmixed,
    ):
        if (
            self.store is None
            or not isinstance(adventure_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", adventure_id)
            or type(revision) is not int
            or revision < 1
            or not isinstance(production, dict)
            or type(confirmed_unmixed) is not bool
        ):
            raise BatchProductionError(
                "ambience_repair_request_invalid",
                "Choose an installed adventure revision and provide its production JSON object.",
                stage="ambience_repair_preview",
            )
        cues = production.get("sfx_cues")
        if not isinstance(cues, list) or not cues or len(cues) > MAX_SFX_CUES:
            raise BatchProductionError(
                "ambience_repair_cues_invalid",
                "Production JSON must contain one or more bounded sfx_cues.",
                stage="ambience_repair_preview",
            )
        registry = self.store._read_registry()
        record = registry.get("adventures", {}).get(adventure_id)
        revision_info = (
            record.get("revisions", {}).get(str(revision))
            if isinstance(record, dict)
            else None
        )
        if (
            not isinstance(revision_info, dict)
            or revision_info.get("validation_status") != "ready"
            or revision_info.get("publication_status") != "published"
        ):
            raise BatchProductionError(
                "ambience_repair_adventure_unavailable",
                "The selected installed adventure revision does not exist as a published, validated package.",
                stage="ambience_repair_preview",
            )
        try:
            self.store._verify_installed_files(
                self.store._revision_directory(adventure_id, revision),
                revision_info["file_hashes"],
                adventure_id,
                revision,
            )
            revision_root, manifest, adventure = (
                self.store._read_installed_adventure(
                    adventure_id,
                    revision,
                    revision_info,
                )
            )
        except prepared_adventures.PreparedAdventureError as error:
            raise BatchProductionError(
                error.code,
                str(error),
                stage=error.stage or "ambience_repair_preview",
                details={
                    key: value
                    for key, value in {
                        "field": error.field,
                        "affected_file": error.affected_file,
                        "expected": error.expected,
                        "actual": error.actual,
                    }.items()
                    if value is not None
                },
                next_action=error.next_action,
            ) from error
        manifest_path = revision_root / "manifest.json"
        manifest_bytes = manifest_path.read_bytes()
        manifest_sha256 = _sha256(manifest_bytes)
        expected_manifest_sha256 = (
            revision_info.get("installed_manifest_sha256")
            or revision_info.get("file_hashes", {}).get("manifest.json")
        )
        if expected_manifest_sha256 != manifest_sha256:
            raise BatchProductionError(
                "ambience_repair_manifest_mismatch",
                "The installed manifest does not match the registry revision pin.",
                stage="ambience_repair_preview",
                details={
                    "expected": expected_manifest_sha256,
                    "actual": manifest_sha256,
                },
                next_action="Restore the installed adventure from a verified package backup before repairing it.",
            )
        playback_events = adventure.get("playback_events")
        if not isinstance(playback_events, dict):
            raise BatchProductionError(
                "ambience_repair_events_invalid",
                "The installed adventure has no validated playback-event map.",
                stage="ambience_repair_preview",
            )
        prepared_cues = {}
        cue_snapshots = {}
        for index, cue in enumerate(cues):
            if not isinstance(cue, dict):
                raise BatchProductionError(
                    "ambience_repair_cue_invalid",
                    f"Sound Archive cue {index + 1} is not an object.",
                    stage="ambience_repair_preview",
                )
            event_id = cue.get("event_id")
            asset_id = cue.get("asset_id")
            asset_revision = cue.get("revision")
            loop = cue.get("loop", False)
            start_seconds = cue.get("start_seconds", 0.0)
            duration_seconds = cue.get("duration_seconds")
            gain_db = cue.get("gain_db", -10.0)
            if (
                not isinstance(event_id, str)
                or event_id not in playback_events
                or not isinstance(asset_id, str)
                or not audio_library.ASSET_ID_PATTERN.fullmatch(asset_id)
                or type(asset_revision) is not int
                or asset_revision < 1
                or type(loop) is not bool
                or isinstance(start_seconds, bool)
                or not isinstance(start_seconds, (int, float))
                or not math.isfinite(start_seconds)
                or start_seconds < 0
                or isinstance(duration_seconds, bool)
                or (
                    duration_seconds is not None
                    and (
                        not isinstance(duration_seconds, (int, float))
                        or not math.isfinite(duration_seconds)
                        or not 0.01 <= duration_seconds
                        <= audio_mixer.MAX_AUTHORED_EVENT_DURATION_SECONDS
                    )
                )
                or isinstance(gain_db, bool)
                or not isinstance(gain_db, (int, float))
                or not math.isfinite(gain_db)
                or not -60 <= gain_db <= 24
            ):
                raise BatchProductionError(
                    "ambience_repair_cue_invalid",
                    f"Sound Archive cue {index + 1} has an invalid event, revision, timing, loop flag, or gain.",
                    stage="ambience_repair_preview",
                )
            asset = self.library.get_asset(asset_id)
            asset_revision_record = (
                self.library._revision_for(asset, asset_revision)
                if isinstance(asset, dict)
                else None
            )
            selected_asset = (
                {
                    **asset,
                    **asset_revision_record,
                    "revision": asset_revision,
                }
                if isinstance(asset, dict)
                and isinstance(asset_revision_record, dict)
                else None
            )
            health = (
                self.library.recording_file_health(selected_asset)
                if selected_asset is not None
                else {"status": "missing"}
            )
            technical = (
                asset_revision_record.get("technical_metadata")
                if isinstance(asset_revision_record, dict)
                else None
            )
            if (
                not isinstance(asset, dict)
                or asset.get("enabled") is not True
                or not isinstance(technical, dict)
                or technical.get("validation_status") != "valid"
                or technical.get("telephone_conversion_status") != "valid"
                or health.get("status") != "available"
                or not self.library.is_revision_available(
                    asset_id,
                    asset_revision,
                )
            ):
                raise BatchProductionError(
                    "ambience_repair_asset_unavailable",
                    f"Sound Archive asset {asset_id} revision {asset_revision} is not enabled, valid, and locally available.",
                    stage="ambience_repair_asset_validation",
                    details={
                        "asset_id": asset_id,
                        "revision": asset_revision,
                        "health": health.get("status"),
                        "validation_status": (
                            technical.get("validation_status")
                            if isinstance(technical, dict)
                            else None
                        ),
                    },
                    next_action="Open The Sound Archive, repair or enable this exact revision, and run the dry-run preview again.",
                )
            try:
                audio = self.library.read_audio(
                    asset_id,
                    kind="telephone",
                    revision=asset_revision,
                )
            except (OSError, audio_library.AudioLibraryError) as error:
                raise BatchProductionError(
                    "ambience_repair_asset_unavailable",
                    f"Sound Archive asset {asset_id} revision {asset_revision} could not be read.",
                    stage="ambience_repair_asset_validation",
                    details={
                        "asset_id": asset_id,
                        "revision": asset_revision,
                        "exception_type": type(error).__name__,
                    },
                    next_action="Open The Sound Archive and verify that both local recording files are available.",
                ) from error
            normalized_cue = {
                "audio": audio,
                "asset_id": asset_id,
                "revision": asset_revision,
                "event_id": event_id,
                "loop": loop,
                "start_seconds": float(start_seconds),
                "duration_seconds": (
                    float(duration_seconds)
                    if duration_seconds is not None
                    else None
                ),
                "gain_db": float(gain_db),
                "speech_overlap_behavior": cue.get(
                    "speech_overlap_behavior"
                ),
            }
            cue_snapshot = {
                "asset_id": asset_id,
                "revision": asset_revision,
                "event_id": event_id,
                "loop": loop,
                "start_seconds": normalized_cue["start_seconds"],
                "duration_seconds": normalized_cue["duration_seconds"],
                "gain_db": normalized_cue["gain_db"],
                "audio_sha256": _sha256(audio),
            }
            cue_snapshots.setdefault(event_id, []).append(cue_snapshot)
            if loop:
                if normalized_cue["speech_overlap_behavior"] == "avoid_speech":
                    raise BatchProductionError(
                        "ambience_repair_speech_boundaries_unavailable",
                        f"Event {event_id} requests speech-avoiding ambience, but installed WAVs do not retain dialogue boundaries.",
                        stage="ambience_repair_preview",
                        details={"event_id": event_id},
                        next_action="Use an under-dialogue ambience cue or restore authored dialogue boundaries before repair.",
                    )
                prepared_cues.setdefault(event_id, []).append(normalized_cue)
        if not prepared_cues:
            raise BatchProductionError(
                "ambience_repair_no_looping_cues",
                "No looping Sound Archive ambience cues target this installed adventure.",
                stage="ambience_repair_preview",
            )
        markers = manifest.get("ambience_repairs", {})
        review_report = {}
        report_name = "sources/production-review-report.json"
        if report_name in revision_info["file_hashes"]:
            try:
                review_bytes = (
                    revision_root.joinpath(*PurePosixPath(report_name).parts)
                    .read_bytes()
                )
                if _sha256(review_bytes) != revision_info["file_hashes"][report_name]:
                    raise ValueError("the installed review report hash did not match")
                review_report = json.loads(review_bytes.decode("utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
                raise BatchProductionError(
                    "ambience_repair_review_report_invalid",
                    "The installed production review report could not be safely checked for prior ambience mixing.",
                    stage="ambience_repair_preview",
                    next_action="Restore the verified installed package or review its production report before repairing audio.",
                ) from None
        mixed_cues = review_report.get("mixed_cues", {})
        event_previews = []
        event_updates = {}
        for event_id, event_cues in sorted(prepared_cues.items()):
            event = playback_events[event_id]
            filename = prepared_adventures._safe_package_path(
                event.get("file")
            )
            if (
                not filename
                or filename not in revision_info["file_hashes"]
                or filename in {"manifest.json", "adventure.json"}
            ):
                raise BatchProductionError(
                    "ambience_repair_event_invalid",
                    f"Installed event {event_id} does not reference a verified local WAV.",
                    stage="ambience_repair_preview",
                )
            path = revision_root.joinpath(
                *prepared_adventures.PurePosixPath(filename).parts
            )
            content = path.read_bytes()
            content_sha256 = _sha256(content)
            if content_sha256 != revision_info["file_hashes"][filename]:
                raise BatchProductionError(
                    "ambience_repair_event_hash_mismatch",
                    f"Installed event {event_id} no longer matches its registry hash.",
                    stage="ambience_repair_preview",
                    details={
                        "event_id": event_id,
                        "expected": revision_info["file_hashes"][filename],
                        "actual": content_sha256,
                    },
                    next_action="Restore the exact installed revision before repairing its ambience.",
                )
            try:
                telephone_samples = audio_mixer._read_telephone_wav(content)
            except audio_mixer.AudioMixError as error:
                raise BatchProductionError(
                    "ambience_repair_event_invalid",
                    f"Installed event {event_id} is not a valid 8 kHz mono WAV.",
                    stage="ambience_repair_preview",
                    details={"event_id": event_id, "actual": str(error)},
                ) from error
            duration = len(telephone_samples) / 8000
            for cue in event_cues:
                start = round(cue["start_seconds"] * 8000)
                if (
                    start >= len(telephone_samples)
                    or (
                        cue["duration_seconds"] is not None
                        and round(cue["duration_seconds"] * 8000) <= 0
                    )
                ):
                    raise BatchProductionError(
                        "ambience_repair_cue_out_of_range",
                        f"Looping ambience for event {event_id} starts outside the installed recording.",
                        stage="ambience_repair_preview",
                        details={"event_id": event_id},
                    )
            marker = markers.get(event_id) if isinstance(markers, dict) else None
            marker_mixed = isinstance(marker, dict)
            if marker_mixed and (
                marker.get("status") != "repaired"
                or not isinstance(marker.get("output_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", marker["output_sha256"])
            ):
                raise BatchProductionError(
                    "ambience_repair_metadata_invalid",
                    f"Installed repair metadata for event {event_id} is invalid.",
                    stage="ambience_repair_preview",
                )
            marker_is_current = (
                marker_mixed
                and marker.get("output_sha256") == content_sha256
            )
            review_entries = (
                mixed_cues.get(event_id, [])
                if isinstance(mixed_cues, dict)
                else []
            )
            review_mixed = isinstance(review_entries, list) and any(
                isinstance(entry, dict)
                and entry.get("kind") == "sound_effect"
                and entry.get("status") == "mixed"
                and entry.get("looped") is True
                for entry in review_entries
            )
            if marker_is_current or (
                (marker_mixed or review_mixed)
                and not confirmed_unmixed
            ):
                raise BatchProductionError(
                    "ambience_repair_double_layer_blocked",
                    f"Event {event_id} already contains repaired or mixed looping ambience.",
                    stage="ambience_repair_preview",
                    details={
                        "event_id": event_id,
                        "marker_present": marker_mixed,
                        "review_report_mixed": review_mixed,
                        "current_matches_repair_output": marker_is_current,
                    },
                    next_action=(
                        "Do not layer the event again. Restore a version with ambience explicitly removed, then confirm that in the preview."
                    ),
                )
            event_previews.append({
                "event_id": event_id,
                "file": filename,
                "duration_seconds": round(duration, 3),
                "input_sha256": content_sha256,
                "cues": [
                    {
                        "asset_id": cue["asset_id"],
                        "revision": cue["revision"],
                        "start_seconds": cue["start_seconds"],
                        "duration_seconds": cue["duration_seconds"],
                        "gain_db": cue["gain_db"],
                    }
                    for cue in event_cues
                ],
            })
            event_updates[event_id] = {
                "path": filename,
                "input_sha256": content_sha256,
                "telephone_wav": content,
                "cues": event_cues,
            }
        preview_data = {
            "adventure_id": adventure_id,
            "revision": revision,
            "installed_manifest_sha256": manifest_sha256,
            "confirmed_unmixed": confirmed_unmixed,
            "events": event_previews,
            "cue_assets": cue_snapshots,
        }
        preview_hash = _sha256(_canonical_json(preview_data))
        public = {
            "status": "preview",
            "adventure_id": adventure_id,
            "revision": revision,
            "events": event_previews,
            "preview_hash": preview_hash,
            "provider_calls": 0,
            "estimated_cost_gbp": 0.0,
            "master_files_required": 0,
            "dry_run": True,
        }
        return {
            "public": public,
            "preview_data": preview_data,
            "manifest_sha256": manifest_sha256,
            "event_updates": event_updates,
        }

    def preview_installed_ambience_repair(
        self,
        adventure_id,
        revision,
        production,
        *,
        confirmed_unmixed=False,
    ):
        operation_id = uuid.uuid4().hex
        acquired = False
        try:
            if not _WORKER_GUARD.acquire(blocking=False):
                raise BatchProductionError(
                    "worker_busy",
                    "Wait for all active production workers to finish before repairing installed ambience.",
                    stage="ambience_repair_preview",
                )
            acquired = True
            if self.store is None:
                raise BatchProductionError(
                    "ambience_repair_store_unavailable",
                    "The installed prepared-adventure store is unavailable.",
                    stage="ambience_repair_preview",
                )
            with self.store._locked(), self.library._lock:
                prepared = self._prepare_installed_ambience_repair(
                    adventure_id,
                    revision,
                    production,
                    confirmed_unmixed=confirmed_unmixed,
                )
            result = {
                **prepared["public"],
                "operation_id": operation_id,
            }
            report = {
                "schema_version": 1,
                "operation_id": operation_id,
                "operation": "preview",
                "status": "preview_ready",
                "adventure_id": adventure_id,
                "revision": revision,
                "events": result["events"],
                "preview_hash": result["preview_hash"],
                "provider_calls": 0,
                "estimated_cost_gbp": 0.0,
                "master_files_required": 0,
            }
            result["report"] = self._write_ambience_repair_report(report)
            return result
        except Exception as error:
            report = self._ambience_repair_error_report(
                operation_id,
                "preview",
                adventure_id,
                revision,
                error,
            )
            report_name = self._write_ambience_repair_report(report)
            if report_name is None:
                report["report_save_failed"] = True
            if isinstance(error, BatchProductionError):
                error.details.setdefault("operation_id", operation_id)
                if report_name:
                    error.details.setdefault("report", report_name)
                raise
            raise BatchProductionError(
                "ambience_repair_preview_failed",
                "The installed ambience dry-run could not be completed.",
                stage="ambience_repair_preview",
                details={
                    "exception_type": type(error).__name__,
                    "operation_id": operation_id,
                    "report": report_name,
                },
                next_action="Download the repair report, verify the installed revision and Sound Archive files, then run the preview again.",
            ) from error
        finally:
            if acquired:
                _WORKER_GUARD.release()

    def execute_installed_ambience_repair(
        self,
        adventure_id,
        revision,
        production,
        *,
        preview_hash,
        confirmed_unmixed=False,
    ):
        operation_id = uuid.uuid4().hex
        acquired = False
        try:
            if not _WORKER_GUARD.acquire(blocking=False):
                raise BatchProductionError(
                    "worker_busy",
                    "Wait for all active production workers to finish before repairing installed ambience.",
                    stage="ambience_repair_execute",
                )
            acquired = True
            if (
                not isinstance(preview_hash, str)
                or not re.fullmatch(r"[0-9a-f]{64}", preview_hash)
            ):
                raise BatchProductionError(
                    "ambience_repair_preview_required",
                    "A current dry-run preview is required before repair.",
                    stage="ambience_repair_execute",
                )
            if self.store is None:
                raise BatchProductionError(
                    "ambience_repair_store_unavailable",
                    "The installed prepared-adventure store is unavailable.",
                    stage="ambience_repair_execute",
                )
            with self.store._locked(), self.library._lock:
                prepared = self._prepare_installed_ambience_repair(
                    adventure_id,
                    revision,
                    production,
                    confirmed_unmixed=confirmed_unmixed,
                )
            if prepared["public"]["preview_hash"] != preview_hash:
                raise BatchProductionError(
                    "ambience_repair_preview_stale",
                    "The installed adventure, cue assets, or confirmation changed after preview.",
                    stage="ambience_repair_execute",
                    details={
                        "expected": preview_hash,
                        "actual": prepared["public"]["preview_hash"],
                    },
                    next_action="Run a new dry-run preview and confirm its exact event list before continuing.",
                )
            event_updates = {}
            for event_id, event in prepared["event_updates"].items():
                try:
                    mixed_audio = audio_mixer.mix_looping_cues_into_telephone_wav(
                        event["telephone_wav"],
                        event["cues"],
                    )
                except audio_mixer.AudioMixError as error:
                    raise BatchProductionError(
                        "ambience_repair_mix_failed",
                        f"Installed event {event_id} could not be mixed safely.",
                        stage="ambience_repair_mix",
                        details={
                            "event_id": event_id,
                            "exception_type": type(error).__name__,
                            "actual": str(error),
                        },
                    ) from error
                quality = self._inspect_final_telephone(mixed_audio)
                if not self._quality_is_acceptable(quality):
                    raise BatchProductionError(
                        "ambience_repair_quality_failed",
                        f"Installed event {event_id} failed the telephone-quality gate; no files were replaced.",
                        stage="ambience_repair_quality_gate",
                        details={
                            "event_id": event_id,
                            "peak_dbfs": quality.get("peak_dbfs"),
                            "rms_dbfs": quality.get("rms_dbfs"),
                            "clipped_fraction": quality.get(
                                "clipped_fraction"
                            ),
                            "status": quality.get("status"),
                        },
                        next_action="Lower the ambience gain or correct the installed recording, then run a fresh dry-run preview.",
                    )
                event_updates[event_id] = {
                    "audio": mixed_audio,
                    "expected_sha256": event["input_sha256"],
                    "cues": [
                        {
                            "asset_id": cue["asset_id"],
                            "revision": cue["revision"],
                        }
                        for cue in event["cues"]
                    ],
                    "quality": {
                        "peak_dbfs": quality.get("peak_dbfs"),
                        "rms_dbfs": quality.get("rms_dbfs"),
                        "clipped_fraction": quality.get(
                            "clipped_fraction"
                        ),
                    },
                }
            result = self.store.update_installed_event_audio(
                adventure_id,
                revision,
                expected_manifest_sha256=prepared["manifest_sha256"],
                event_updates=event_updates,
            )
            report = {
                "schema_version": 1,
                "operation_id": operation_id,
                "operation": "execute",
                "status": "completed",
                "adventure_id": adventure_id,
                "revision": revision,
                "events": [
                    {
                        "event_id": event_id,
                        "quality": event_updates[event_id]["quality"],
                    }
                    for event_id in result["updated_events"]
                ],
                "installed_manifest_sha256": result[
                    "installed_manifest_sha256"
                ],
                "provider_calls": 0,
                "estimated_cost_gbp": 0.0,
                "master_files_required": 0,
            }
            response = {
                **result,
                "status": "completed",
                "operation_id": operation_id,
                "provider_calls": 0,
                "estimated_cost_gbp": 0.0,
                "master_files_required": 0,
            }
            response["report"] = self._write_ambience_repair_report(report)
            return response
        except Exception as error:
            report = self._ambience_repair_error_report(
                operation_id,
                "execute",
                adventure_id,
                revision,
                error,
            )
            report_name = self._write_ambience_repair_report(report)
            if report_name is None:
                report["report_save_failed"] = True
            if isinstance(error, BatchProductionError):
                error.details.setdefault("operation_id", operation_id)
                if report_name:
                    error.details.setdefault("report", report_name)
                raise
            if isinstance(error, prepared_adventures.PreparedAdventureError):
                raise BatchProductionError(
                    error.code,
                    str(error),
                    stage=error.stage or "ambience_repair_commit",
                    details={
                        key: value
                        for key, value in {
                            "field": error.field,
                            "affected_file": error.affected_file,
                            "expected": error.expected,
                            "actual": error.actual,
                            "operation_id": operation_id,
                            "report": report_name,
                        }.items()
                        if value is not None
                    },
                    next_action=error.next_action,
                ) from error
            raise BatchProductionError(
                "ambience_repair_failed",
                "The installed ambience repair failed before completion.",
                stage="ambience_repair_execute",
                details={
                    "exception_type": type(error).__name__,
                    "operation_id": operation_id,
                    "report": report_name,
                },
                next_action="Download the repair report, keep the installed revision unchanged, and run a fresh preview before retrying.",
            ) from error
        finally:
            if acquired:
                _WORKER_GUARD.release()

    @staticmethod
    def _validated_production_review_report(content):
        try:
            value = json.loads(content.decode("utf-8"))
        except (AttributeError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != 1
            or value.get("spoiler_policy")
            != "No answers or authored story text included."
        ):
            return None
        return content

    def preserve_production_review_report(self, job_id):
        if not re_full_job_id(job_id):
            return False
        package_path = self.packages_root / f"{job_id}.zip"
        try:
            with zipfile.ZipFile(package_path, "r") as archive:
                content = archive.read("sources/production-review-report.json")
        except KeyError:
            return True
        except (OSError, zipfile.BadZipFile):
            return False
        if self._validated_production_review_report(content) is None:
            return False
        report_path = self.reports_root / f"review-{job_id}.json"
        try:
            _atomic_write(report_path, content)
        except OSError:
            return False
        return True

    def record_auto_cleanup(self, job_id, result):
        if not re_full_job_id(job_id) or not isinstance(result, dict):
            return None
        with self._lock:
            job = self._load_job(job_id)
            if not isinstance(job, dict) or job.get("job_id") != job_id:
                return None
            job["auto_cleanup"] = copy.deepcopy(result)
            if result.get("zip_deleted") is True:
                job["package_cleanup_status"] = "imported_zip_cleared"
            self._save_job(job)
            return self.describe_job(job_id, job)

    def get_plan_report(self, plan_hash):
        if (
            not isinstance(plan_hash, str)
            or re.fullmatch(r"[a-f0-9]{64}", plan_hash) is None
        ):
            return None
        try:
            return (self.reports_root / f"plan-{plan_hash}.txt").read_bytes()
        except OSError:
            return None

    def get_package(self, job_id):
        job = self._load_job(job_id)
        if not job:
            return None
        path = self.packages_root / f"{job_id}.zip"
        try:
            return path.read_bytes()
        except OSError:
            return None

    def import_saved_package(self, job_id):
        if not re_full_job_id(job_id):
            raise BatchProductionError(
                "job_id_invalid",
                "The batch job identifier is invalid.",
                stage="package_import",
            )
        with self._lock:
            job = self._load_job(job_id)
            if not isinstance(job, dict) or job.get("job_id") != job_id:
                raise BatchProductionError(
                    "job_unavailable",
                    "The batch job is unavailable.",
                    stage="package_import",
                )
            package_path = self.packages_root / f"{job_id}.zip"
            if not package_path.is_file():
                raise BatchProductionError(
                    "package_unavailable",
                    "The saved batch package is unavailable.",
                    stage="package_import",
                )
            if self._worker and self._worker.is_alive():
                raise BatchProductionError(
                    "worker_busy",
                    "Wait for the active batch production job to finish before importing a saved package.",
                    stage="package_import",
                )

            import_result = self._import_package(package_path)
            readiness = import_result.get("playback_readiness", "unknown")
            paths = job.get("paths")
            if not isinstance(paths, dict):
                paths = {}
                job["paths"] = paths
            paths["import_status"] = readiness
            job["import_status"] = readiness
            job["import_summary"] = self._import_summary(import_result)
            job["stage"] = "package_import_report"
            if readiness == "ready":
                job["status"] = "completed"
                job["stage"] = "complete"
                job["outcome"] = "ready"
                job["next_action"] = (
                    "The validated package is available in the prepared library."
                )
            else:
                job["status"] = "needs_review"
                job["stage"] = "review"
                job["outcome"] = "not_ready"
                job["next_action"] = (
                    "Review the package import report; no adventure was activated."
                )
            job["in_flight"] = None
            try:
                self._write_import_report(job, import_result)
            except OSError as error:
                job.setdefault("failures", []).append({
                    "code": "import_report_write_failed",
                    "stage": "package_import_report",
                    "error_type": type(error).__name__,
                    "retry_possible": True,
                })
                job["next_action"] = (
                    "The package import completed, but its report could not be saved. "
                    "Check local storage before importing this package again."
                )
                self._save_job(job)
                raise BatchProductionError(
                    "import_report_write_failed",
                    "The package import completed, but its report could not be saved.",
                    stage="package_import_report",
                ) from None
            self._save_job(job)
            return self.describe_job(job_id)

    def _load_job(self, job_id):
        if not re_full_job_id(job_id):
            raise BatchProductionError("job_id_invalid", "The batch job identifier is invalid.")
        for path in self._job_paths(job_id):
            try:
                with self._checkpoint_lock:
                    content = path.read_text(encoding="utf-8")
                return json.loads(content)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
        raise BatchProductionError("job_unavailable", "The batch job is unavailable.") from None

    def _job_paths(self, job_id):
        return (
            self.jobs_root / f"{job_id}.json",
            *(
                root / f"{job_id}.json"
                for root in self._legacy_jobs_roots
            ),
        )

    def _migrate_legacy_checkpoints(self):
        for legacy_root in self._legacy_jobs_roots:
            if not legacy_root.is_dir() or legacy_root == self.jobs_root:
                continue
            for source in legacy_root.glob("*.json"):
                destination = self.jobs_root / source.name
                if destination.exists():
                    continue
                try:
                    os.replace(source, destination)
                except OSError:
                    continue
        for legacy_root in self._legacy_recovery_roots:
            if not legacy_root.is_dir() or legacy_root == self.recovery_root:
                continue
            for source in legacy_root.glob("*.json"):
                destination = self.recovery_root / source.name
                if destination.exists():
                    continue
                try:
                    os.replace(source, destination)
                except OSError:
                    continue

    def _load_plan(self, plan_hash):
        path = self.plans_root / f"{plan_hash}.json"
        try:
            descriptor = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise BatchProductionError("plan_unavailable", "The batch plan is unavailable.") from None
        if not _plan_descriptor_matches_hash(descriptor, plan_hash):
            raise BatchProductionError("plan_hash_mismatch", "The batch plan integrity check failed.")
        return descriptor

    def _save_job(self, job):
        if job.get("status") in {"completed", "needs_review"}:
            job.setdefault("finished_at", time.time())
        elif job.get("status") in {
            "failed",
            "billing_uncertain",
            "cancelled",
            "paused",
        }:
            job.setdefault("stopped_at", time.time())
        with self._checkpoint_lock:
            job["updated_at"] = time.time()
            _atomic_write(
                self.jobs_root / f"{job['job_id']}.json",
                _canonical_json(job),
            )
            self._invalidate_job_list_cache()

    def _recover_orphans(self):
        if not self._acquire_process_lock():
            return
        try:
            paths = {
                path
                for root in (self.jobs_root, *self._legacy_jobs_roots)
                for path in root.glob("*.json")
            }
            for path in sorted(paths):
                try:
                    job = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    continue
                status = job.get("status")
                if status in TERMINAL_STATES or status == "paused":
                    continue
                if job.get("in_flight"):
                    interrupted_request = job.get("in_flight")
                    if (
                        isinstance(interrupted_request, dict)
                        and interrupted_request.get("timing_failure_recorded")
                        is not True
                        and (
                            interrupted_request.get("connect_attempted_at")
                            is not None
                            or interrupted_request.get("request_sent_at")
                            is not None
                        )
                    ):
                        sent_at = interrupted_request.get("request_sent_at")
                        connect_at = interrupted_request.get(
                            "connect_attempted_at"
                        )
                        elapsed_start = (
                            sent_at
                            if isinstance(sent_at, (int, float))
                            else connect_at
                        )
                        detected_at = time.time()
                        diagnostics = job.setdefault(
                            "provider_request_diagnostics",
                            [],
                        )
                        diagnostics.append({
                            "model": interrupted_request.get("model"),
                            "item_kind": interrupted_request.get(
                                "item_kind"
                            ),
                            "connect_attempted_at": connect_at,
                            "request_sent_at": sent_at,
                            "failed_at": None,
                            "interruption_detected_at": detected_at,
                            "elapsed_seconds": (
                                round(
                                    max(0.0, detected_at - elapsed_start),
                                    3,
                                )
                                if isinstance(elapsed_start, (int, float))
                                else None
                            ),
                            "elapsed_basis": (
                                "send" if sent_at is not None else "connect"
                            ),
                            "failure_stage": "interrupted",
                            "error_code": "orphan_in_flight",
                        })
                    self._persist_generation_recovery(
                        job,
                        status="billing_uncertain",
                        failure_code="orphan_in_flight",
                        stage="recovery",
                    )
                    job["stop_reason_code"] = "orphan_in_flight"
                    job["stop_reason_title"] = (
                        "Production stopped while a request was in progress"
                    )
                    job["stop_reason_detail"] = (
                        "Google may have billed the interrupted request, but no usable "
                        "clip was confirmed. Continuing will verify saved audio and "
                        "re-request missing clips."
                    )
                    job["interrupted_item_label"] = (
                        "the current music cue"
                        if (
                            isinstance(job["in_flight"], dict)
                            and job["in_flight"].get("item_kind") == "music"
                        )
                        else "the current speech recording"
                    )
                    item_key_sha256 = (
                        job["in_flight"].get("item_key_sha256")
                        if isinstance(job["in_flight"], dict)
                        else None
                    )
                    if (
                        isinstance(item_key_sha256, str)
                        and re.fullmatch(r"[a-f0-9]{64}", item_key_sha256)
                    ):
                        job["interrupted_item_key_sha256"] = item_key_sha256
                    job["billing_may_have_occurred"] = True
                    job["status"] = "billing_uncertain"
                    job["stage"] = "recovery"
                    job["in_flight"] = None
                    job["outcome"] = "billing_uncertain"
                    job["next_action"] = (
                        "Do not repeat the request. Review provider billing and the saved report."
                    )
                    job.setdefault("failures", []).append({
                        "code": "orphan_in_flight",
                        "stage": "recovery",
                        "retry_possible": False,
                    })
                elif status in {"queued", "running", "pause_requested"}:
                    job["stop_reason_code"] = "worker_interrupted"
                    job["stop_reason_title"] = (
                        "Production stopped before the next saved checkpoint"
                    )
                    job["stop_reason_detail"] = (
                        "No provider request was recorded as in progress. Saved "
                        "audio will be checked again before continuing."
                    )
                    job["interrupted_item_label"] = (
                        "the next unverified audio clip"
                    )
                    job["billing_may_have_occurred"] = False
                    job["status"] = "paused"
                    job["stage"] = "recovery"
                    job["next_action"] = (
                        "Resume the safely checkpointed batch to continue."
                    )
                    job.setdefault("failures", []).append({
                        "code": "worker_interrupted",
                        "stage": "recovery",
                        "retry_possible": True,
                    })
                else:
                    continue
                self._save_job(job)
                try:
                    descriptor = self._load_plan(job["plan_hash"])
                except BatchProductionError:
                    descriptor = {"adventure": {"event_kind": "unknown"}}
                self._write_report(job, descriptor)
        finally:
            self._release_process_lock()

    def _acquire_process_lock(self):
        if self._process_lock_descriptor is not None:
            return True
        lock_path = self.root / ".worker.lock"
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b"0")
            os.lseek(descriptor, 0, os.SEEK_SET)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError):
            os.close(descriptor)
            return False
        self._process_lock_descriptor = descriptor
        return True

    def _release_process_lock(self):
        descriptor = self._process_lock_descriptor
        if descriptor is None:
            return
        try:
            os.lseek(descriptor, 0, os.SEEK_SET)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(descriptor)
        self._process_lock_descriptor = None

    def _persist_generation_recovery(
        self,
        job,
        *,
        status="billing_uncertain",
        failure_code="billing_uncertain",
        stage="provider_request",
    ):
        in_flight = job.get("in_flight")
        record = {
            "job_id": job["job_id"],
            "status": status,
            "request_count": int(job.get("requests_started", 0)),
            "failure_code": str(failure_code)[:80],
            "stage": str(stage)[:80],
            "item_key_sha256": (
                in_flight.get("item_key_sha256")
                if isinstance(in_flight, dict)
                and isinstance(in_flight.get("item_key_sha256"), str)
                else None
            ),
            "recorded_at": time.time(),
        }
        _atomic_write(
            self.recovery_root / f"{job['job_id']}.json",
            _canonical_json(record),
        )

    def _run_job(self, job_id, descriptor):
        try:
            job = self._load_job(job_id)
        except Exception:
            _WORKER_GUARD.release()
            return
        if not self._acquire_process_lock():
            job.update({
                "status": "failed",
                "stage": "worker_lock",
                "outcome": "recoverable",
                "next_action": "Wait for the other production job to finish, then retry this batch.",
            })
            self._save_job(job)
            self._write_report(job, descriptor)
            _WORKER_GUARD.release()
            return
        try:
            job["status"] = "running"
            job["stage"] = "saved_recordings"
            job["provider_synthesis_pending"] = False
            job["next_action"] = "Checking saved recordings on disk..."
            self._save_job(job)
            _validate_sound_archive_references(
                self.library,
                descriptor.get("adventure", {}),
                descriptor.get("production", {}),
            )
            verification = self._scratch_continue_verification(
                job,
                descriptor,
            )
            job["completed_item_keys"] = verification["verified_item_keys"]
            job["completed_items"] = verification["verified_clips"]
            job["total_items"] = verification["total_clips"]
            job["cache_verification"] = {
                "verified_clips": verification["verified_clips"],
                "total_clips": verification["total_clips"],
                "remaining_requests": verification["remaining_requests"],
            }
            job_provider = self.provider
            if job["mode"] == "execute":
                job_provider = self._resolve_execute_provider()
                job_provider = AudioProviderClient(
                    job_provider,
                    max_requests=job.get("hard_request_limit", 0),
                    request_count=job.get(
                        "requests_counted",
                        job.get("requests_started", 0),
                    ),
                    on_request_start=lambda count: self._checkpoint_provider_start(
                        job,
                        count,
                    ),
                )
            elif job["mode"] == "mock":
                if not isinstance(job_provider, MockAudioProvider):
                    job_provider = MockAudioProvider()
            self._check_resources()
            if os.name == "posix" and hasattr(os, "nice"):
                try:
                    os.nice(10)
                except OSError:
                    pass
            job["stage"] = (
                "provider_synthesis"
                if verification["remaining_requests"] > 0
                else "mixing"
            )
            job["provider_synthesis_pending"] = (
                verification["remaining_requests"] > 0
            )
            job["next_action"] = (
                "Recording new audio from Google..."
                if job["provider_synthesis_pending"]
                and job["mode"] == "execute"
                else "Preparing rehearsal audio..."
                if job["provider_synthesis_pending"]
                else "Mixing finished scenes and running telephone quality checks..."
            )
            job["mix_progress"] = {
                "scenes_ready": 0,
                "scenes_total": len(descriptor.get("events", [])),
            }
            self._save_job(job)
            products = self._render_all(job, descriptor, job_provider)
            job["multi_speaker_diagnostics"] = copy.deepcopy(
                products.get("multi_speaker_diagnostics", [])
            )
            job["batching_plan_summary"] = {
                "planned_single_speaker_calls": descriptor.get(
                    "planned_single_speaker_calls",
                    0,
                ),
                "planned_multi_speaker_calls": descriptor.get(
                    "planned_multi_speaker_calls",
                    0,
                ),
                "requests_saved_by_batching": descriptor.get(
                    "requests_saved_by_batching",
                    0,
                ),
            }
            self._save_job(job)
            if job["status"] in TERMINAL_STATES or job["status"] == "paused":
                return
            job["provider_synthesis_pending"] = False
            job["stage"] = "packaging"
            job["next_action"] = "Packaging finished story..."
            self._save_job(job)
            package_path = self._build_package(job, descriptor, products)
            job["paths"]["package"] = str(package_path)
            job["package_available"] = True
            needs_review = any(
                item.get("status") == "needs_review"
                for item in products["quality"].values()
            )
            job["stage"] = "package_import"
            job["next_action"] = "Packaging finished story..."
            import_result = self._import_package(package_path)
            failed_condition = import_result.get("failed_condition")
            if (
                isinstance(failed_condition, dict)
                and failed_condition.get("code") == "revision_conflict"
            ):
                attempted_revision = import_result.get("revision")
                next_revision = self._next_package_revision(
                    import_result.get("adventure_id"),
                    attempted_revision,
                )
                revised_descriptor = copy.deepcopy(descriptor)
                revised_descriptor["adventure"]["revision"] = next_revision
                job["package_revision_resolution"] = {
                    "attempted_revision": attempted_revision,
                    "assigned_revision": next_revision,
                    "status": "retrying",
                }
                package_path = self._build_package(
                    job,
                    revised_descriptor,
                    products,
                )
                job["paths"]["package"] = str(package_path)
                self._save_job(job)
                import_result = self._import_package(package_path)
                resolution = job["package_revision_resolution"]
                resolution["status"] = (
                    "recovered"
                    if import_result.get("validation_status") == "ready"
                    else "failed"
                )
                if resolution["status"] == "failed":
                    failed_condition = import_result.get("failed_condition")
                    if isinstance(failed_condition, dict):
                        resolution["failure_code"] = failed_condition.get("code")
            job["paths"]["import_status"] = import_result.get(
                "playback_readiness", "unknown"
            )
            job["import_status"] = job["paths"]["import_status"]
            job["import_summary"] = self._import_summary(import_result)
            job["stage"] = "package_import_report"
            self._write_import_report(job, import_result)
            if (
                needs_review
                or import_result.get("playback_readiness") == "needs_review"
            ):
                job["status"] = "needs_review"
                job["stage"] = "review"
                job["outcome"] = "not_ready"
                job["next_action"] = (
                    "Review the saved audio-quality report, make a local correction, then produce a new batch; this revision remains inactive."
                )
            else:
                if import_result.get("playback_readiness") == "ready":
                    job["status"] = "completed"
                    job["outcome"] = "ready"
                    self._archive_recovered_failures(job)
                    job["next_action"] = (
                        "The validated package is available in the prepared library."
                    )
                else:
                    job["status"] = "needs_review"
                    job["outcome"] = "not_ready"
                    job["next_action"] = (
                        "Review the package import report; no adventure was activated."
                    )
            job["stage"] = "complete"
            job["in_flight"] = None
            self._write_report(job, descriptor)
        except ProviderAudioError as error:
            rate_limited = (
                error.code == "rate_limited"
                and error.status_code == 429
            )
            primary_error = error
            music_continuation_blocked = False
            if not rate_limited:
                job.setdefault("failures", []).append({
                    "code": error.code,
                    "stage": "provider_request",
                    "message": str(error)[:240],
                    "provider_http_status": error.status_code,
                    "retry_possible": False,
                })
            if rate_limited:
                job["rate_limit_rejections"] = (
                    int(job.get("rate_limit_rejections", 0)) + 1
                )
                job["requests_counted"] = max(
                    0,
                    int(job.get(
                        "requests_started",
                        job.get("requests_counted", 0),
                    )) - job["rate_limit_rejections"],
                )
                job.setdefault("failures", []).append({
                    "code": error.code,
                    "stage": "provider_request",
                    "message": str(error)[:240],
                    "provider_http_status": error.status_code,
                    "retry_possible": True,
                })
                if self._speech_request_in_flight(job, descriptor):
                    job["in_flight"] = None
                    self._save_job(job)
                    try:
                        self._continue_pending_music_after_speech_rate_limit(
                            job,
                            descriptor,
                            job_provider,
                        )
                    except ProviderAudioError as continuation_error:
                        if continuation_error.code == "hard_request_limit_reached":
                            music_continuation_blocked = True
                            job.setdefault("failures", []).append({
                                "code": continuation_error.code,
                                "stage": "music_continuation",
                                "message": str(continuation_error)[:240],
                                "retry_possible": True,
                            })
                        else:
                            primary_error = continuation_error
                            if (
                                continuation_error.code == "rate_limited"
                                and continuation_error.status_code == 429
                            ):
                                music_continuation_blocked = True
                                job["rate_limit_rejections"] = (
                                    int(job.get("rate_limit_rejections", 0)) + 1
                                )
                                job["requests_counted"] = max(
                                    0,
                                    int(job.get(
                                        "requests_started",
                                        job.get("requests_counted", 0),
                                    )) - job["rate_limit_rejections"],
                                )
                    except BatchProductionError as continuation_error:
                        music_continuation_blocked = True
                        job.setdefault("failures", []).append({
                            "code": continuation_error.code,
                            "stage": continuation_error.stage,
                            "message": str(continuation_error)[:240],
                            "retry_possible": True,
                        })
                    if job.get("status") in {"paused", "cancelled"}:
                        self._write_report(job, descriptor)
                        return
            if primary_error.billing_uncertain:
                try:
                    self._persist_generation_recovery(
                        job,
                        status="billing_uncertain",
                        failure_code=primary_error.code,
                        stage="provider_request",
                    )
                except OSError:
                    job.setdefault("failures", []).append({
                        "code": "recovery_checkpoint_failed",
                        "stage": "recovery",
                        "error_type": "OSError",
                        "retry_possible": False,
                    })
            provider_for_timeout = (
                job_provider.provider
                if isinstance(job_provider, AudioProviderClient)
                else job_provider
            )
            job.update(_provider_stop_metadata(
                primary_error,
                job,
                timeout_seconds=getattr(
                    provider_for_timeout,
                    "timeout_seconds",
                    None,
                ),
            ))
            if (
                not job["billing_may_have_occurred"]
                and primary_error.code == "provider_connection_failed"
                and job.get("in_flight") is not None
                and "hard_request_limit_reached"
                not in {primary_error.code, error.code}
            ):
                job["pre_send_failures"] = (
                    _nonnegative_count(job.get("pre_send_failures", 0)) + 1
                )
                job["requests_counted"] = max(
                    0,
                    _nonnegative_count(job.get("requests_started", 0))
                    - _nonnegative_count(job.get("rate_limit_rejections", 0))
                    - job["pre_send_failures"],
                )
            job["in_flight"] = None
            rate_rejections = int(job.get("rate_limit_rejections", 0))
            if rate_rejections:
                job["requests_counted"] = max(
                    0,
                    int(job.get("requests_started", 0))
                    - rate_rejections
                    - _nonnegative_count(job.get("pre_send_failures", 0)),
                )
            if primary_error is not error:
                job.setdefault("failures", []).append({
                    "code": primary_error.code,
                    "stage": "provider_request",
                    "message": str(primary_error)[:240],
                    "provider_http_status": primary_error.status_code,
                    "retry_possible": (
                        primary_error.code == "rate_limited"
                        and primary_error.status_code == 429
                    ),
                })
            final_rate_limited = (
                primary_error.code == "rate_limited"
                and primary_error.status_code == 429
            )
            if final_rate_limited:
                job["status"] = "paused"
                job["stage"] = "rate_limited"
                job["outcome"] = "rate_limited"
                job["next_action"] = (
                    "Google AI Studio daily limits reset at 8:00 AM UK time / "
                    "midnight Pacific Time. Resume this saved plan after then "
                    "with fresh approval; completed clips stay cached and reuse "
                    "costs £0.00. A fresh plan also reuses matching cached clips."
                    + (
                        " Review the report for any music cues that could not be completed "
                        "within this request limit."
                        if music_continuation_blocked
                        else ""
                    )
                )
            elif primary_error.billing_uncertain:
                job["status"] = "billing_uncertain"
                job["stage"] = "billing_uncertain"
                job["outcome"] = "permanent_failure"
                job["next_action"] = (
                    "Do not repeat this request. Check provider billing before creating a new plan."
                )
            else:
                job["status"] = "failed"
                job["stage"] = "provider_request"
                job["outcome"] = "recoverable"
                job["next_action"] = (
                    "Review the local provider configuration and start a new approved batch if appropriate."
                )
            if (
                job.get("status") in {"billing_uncertain", "failed"}
                and job.get("stop_reason_code")
                in CONTINUABLE_STOP_REASON_CODES
            ):
                job["next_action"] = (
                    "Continue Interrupted Production after reviewing the fresh "
                    "disk verification and approving a cumulative request limit."
                )
            self._save_job(job)
            self._write_report(job, descriptor)
        except BatchProductionError as error:
            if error.stage == "package_import":
                self._record_import_failure(
                    job,
                    error.code,
                    error.stage,
                )
            job["in_flight"] = None
            job.setdefault("failures", []).append({
                "code": error.code,
                "stage": error.stage,
                "message": str(error)[:240],
                "retry_possible": error.code not in {"disk_space_low", "essential_sfx_missing"},
            })
            job["status"] = "needs_review" if error.code in {
                "audio_quality_failed",
                "essential_sfx_missing",
                "essential_sfx_invalid",
                "essential_audio_mix_failed",
                "essential_ambience_missing",
            } else "failed"
            job["stage"] = error.stage
            job["outcome"] = "not_ready" if job["status"] == "needs_review" else "recoverable"
            job["next_action"] = "Review the saved spoiler-free report and correct the indicated production input."
            self._save_job(job)
            self._write_report(job, descriptor)
        except Exception as error:
            if job.get("stage") == "package_import":
                self._record_import_failure(
                    job,
                    "local_package_import_failure",
                    "package_import",
                    error_type=type(error).__name__,
                )
            job["in_flight"] = None
            failure = {
                "code": "local_processing_failure",
                "stage": job.get("stage", "local_processing"),
                "error_type": type(error).__name__,
                "retry_possible": False,
            }
            for attribute in ("errno", "winerror"):
                value = getattr(error, attribute, None)
                if type(value) is int:
                    failure[attribute] = value
            job.setdefault("failures", []).append(failure)
            job["status"] = "failed"
            job["outcome"] = "recoverable"
            job["next_action"] = "Preserve the report and correct the local processing or storage issue before retrying."
            self._save_job(job)
            self._write_report(job, descriptor)
        finally:
            self._release_process_lock()
            _WORKER_GUARD.release()

    def _resolve_execute_provider(self):
        if self.execute_provider_factory is not None:
            if not callable(self.execute_provider_factory):
                raise BatchProductionError(
                    "execute_provider_invalid",
                    "The configured provider factory is unavailable.",
                    stage="provider_setup",
                )
            try:
                provider = self.execute_provider_factory()
            except (OSError, RuntimeError, TypeError, ValueError):
                raise BatchProductionError(
                    "execute_provider_unavailable",
                    "The configured Gemini provider could not be initialized.",
                    stage="provider_setup",
                ) from None
        else:
            provider = self.provider
            if isinstance(provider, AudioProviderClient):
                provider = provider.provider
            if provider is None:
                provider = GeminiAudioProvider()

        if isinstance(provider, AudioProviderClient):
            provider = provider.provider
        if type(provider) is not GeminiAudioProvider:
            raise BatchProductionError(
                "execute_provider_invalid",
                "Paid provider production requires GeminiAudioProvider; mock and custom audio adapters are not allowed.",
                stage="provider_setup",
            )
        return provider

    def _checkpoint_provider_start(self, job, request_count):
        job["requests_started"] = int(job.get("requests_started", 0)) + 1
        job["requests_counted"] = request_count
        self._save_job(job)

    def _provider_request_timing_callback(self, job, model, item_kind):
        def record(event, timestamp, *, error_code=None):
            in_flight = job.get("in_flight")
            if not isinstance(in_flight, dict):
                return
            if event == "connect_attempt":
                in_flight["connect_attempted_at"] = timestamp
                in_flight["model"] = model
                in_flight["item_kind"] = item_kind
            elif event == "request_sent":
                in_flight["request_sent_at"] = timestamp
            elif event == "failed":
                if in_flight.get("timing_failure_recorded") is True:
                    return
                in_flight["failed_at"] = timestamp
                in_flight["timing_failure_recorded"] = True
                connect_at = in_flight.get("connect_attempted_at")
                sent_at = in_flight.get("request_sent_at")
                start_at = sent_at if isinstance(sent_at, (int, float)) else connect_at
                elapsed = (
                    max(0.0, timestamp - start_at)
                    if isinstance(start_at, (int, float))
                    else None
                )
                diagnostics = job.setdefault(
                    "provider_request_diagnostics",
                    [],
                )
                diagnostics.append({
                    "model": model,
                    "item_kind": item_kind,
                    "connect_attempted_at": connect_at,
                    "request_sent_at": sent_at,
                    "failed_at": timestamp,
                    "elapsed_seconds": (
                        round(elapsed, 3) if elapsed is not None else None
                    ),
                    "elapsed_basis": "send" if sent_at is not None else "connect",
                    "failure_stage": "post_send" if sent_at is not None else "pre_send",
                    "error_code": (
                        error_code[:80]
                        if isinstance(error_code, str)
                        else "provider_error"
                    ),
                })
            else:
                return
            self._save_job(job)

        return record

    def cancel_job(self, job_id):
        job = self._load_job(job_id)
        if job.get("status") not in {
            "queued",
            "running",
            "pause_requested",
        }:
            raise BatchProductionError(
                "job_not_cancellable",
                "Only a queued or running batch can be cancelled.",
                stage="cancel",
            )
        self._cancel_requested.set()
        job["status"] = "cancel_requested"
        job["stage"] = "cancel_requested"
        job["next_action"] = "The worker will cancel safely between provider requests."
        self._save_job(job)
        return self._public_job(job)

    def _check_resources(self):
        try:
            free = self.disk_usage(self.root).free
        except OSError:
            raise BatchProductionError(
                "disk_space_unknown",
                "Free disk space could not be checked safely.",
                stage="resources",
            ) from None
        if free < MIN_FREE_DISK_BYTES:
            raise BatchProductionError(
                "disk_space_low",
                "At least 2 GiB of free space is required for audio production.",
                stage="resources",
            )

    @staticmethod
    def _speech_request_in_flight(job, descriptor):
        in_flight = job.get("in_flight")
        key_sha256 = (
            in_flight.get("item_key_sha256")
            if isinstance(in_flight, dict)
            else None
        )
        if not isinstance(key_sha256, str):
            return False
        for event_id, turns in descriptor.get("script", {}).items():
            if not isinstance(turns, list):
                continue
            for turn_index, turn in enumerate(turns):
                if (
                    isinstance(turn, dict)
                    and turn.get("type") != "sfx"
                    and key_sha256 == _sha256(
                        f"speech:{event_id}:{turn_index}".encode("utf-8")
                    )
                ):
                    return True
        return False

    def _continue_pending_music_after_speech_rate_limit(
        self,
        job,
        descriptor,
        job_provider,
    ):
        completed_keys = job.get("completed_item_keys")
        completed_keys = {
            key for key in completed_keys
            if isinstance(key, str) and re.fullmatch(r"[a-f0-9]{64}", key)
        } if isinstance(completed_keys, list) else set()
        total_items = self._item_count(descriptor)
        music_audio_by_key = {}
        for cue_index, cue in enumerate(descriptor.get("music", [])):
            if not isinstance(cue, dict) or cue.get("reuse"):
                continue
            item_key = f"music:{cue_index}"
            if _sha256(item_key.encode("utf-8")) in completed_keys:
                continue
            if self._pause_or_cancel(job):
                return False
            synthesis_key = self._music_cache_key(
                cue.get("model"),
                cue.get("prompt"),
                cue.get(
                    "synthesis_duration_seconds",
                    cue.get("duration_seconds"),
                ),
            )
            audio = music_audio_by_key.get(synthesis_key)
            cache_ref = _music_cache_reference(
                descriptor,
                cue,
                cue_index,
            )
            if audio is None and cache_ref is not None:
                cached_music = self._read_music_cache(
                    cache_ref.get("key_sha256"),
                    model=cue.get("model"),
                    prompt=cue.get("prompt"),
                    duration=cue.get(
                        "synthesis_duration_seconds",
                        cue.get("duration_seconds"),
                    ),
                    expected_content_sha256=cache_ref.get(
                        "content_sha256"
                    ),
                )
                if cached_music is None:
                    raise BatchProductionError(
                        "music_cache_invalid",
                        "A validated Lyria clip changed or became unavailable after this plan was created.",
                        stage="audio_resolution",
                    )
                audio = cached_music["audio"]
            elif audio is None:
                cached_music = self._read_music_cache(
                    synthesis_key,
                    model=cue.get("model"),
                    prompt=cue.get("prompt"),
                    duration=cue.get(
                        "synthesis_duration_seconds",
                        cue.get("duration_seconds"),
                    ),
                )
                if cached_music is not None:
                    audio = cached_music["audio"]
                else:
                    audio = self._get_or_create_audio(
                        job,
                        descriptor,
                        item_key,
                        cue.get("model"),
                        cue.get("prompt"),
                        None,
                        duration=cue.get(
                            "synthesis_duration_seconds",
                            cue.get("duration_seconds"),
                        ),
                        job_provider=job_provider,
                    )
            if audio:
                music_audio_by_key[synthesis_key] = audio
                self._mark_item_complete(job, item_key, total_items)
                completed_keys.add(_sha256(item_key.encode("utf-8")))
        return True

    def _render_all(self, job, descriptor, job_provider):
        adventure = descriptor["adventure"]
        production = descriptor["production"]
        theme_id = adventure["metadata"]["theme_id"]
        phrase_by_id = {
            phrase["id"]: phrase
            for phrase in audio_collections.operator_phrase_manifest()
        }
        scripts = descriptor["script"]
        music = descriptor["music"]
        sfx_config = production.get("sfx_anchors", {})
        products = {
            "audio": {},
            "quality": {},
            "mix_cues": {},
            "rendered_speaker_diagnostics": {},
            "multi_speaker_diagnostics": [],
            "turn_assets": {},
            "single_speech_audio_by_key": {},
        }
        event_ids = descriptor["events"]
        sfx_events = {event_id: [] for event_id in event_ids}
        anchor_event_defaults = _sfx_anchor_event_defaults(event_ids)
        for anchor in SFX_ANCHORS:
            cue = sfx_config.get(anchor, {})
            asset = _safe_asset_audio(
                self.library,
                cue.get("asset_id"),
                theme_id,
                revision=cue.get("revision"),
            )
            if not asset:
                if cue.get("essential") is True:
                    raise BatchProductionError(
                        "essential_sfx_missing",
                        "A required sound-effect anchor is unavailable.",
                        stage="mix",
                    )
                if cue.get("asset_id"):
                    job["warning_codes"].append(
                        f"optional_sfx_missing:{anchor}"
                    )
            event_id = cue.get("event_id", anchor_event_defaults[anchor])
            if not isinstance(event_id, str) or event_id not in sfx_events:
                raise BatchProductionError(
                    "sfx_anchor_timing_invalid",
                    "A sound-effect anchor references an unknown event.",
                    stage="mix",
                )
            sfx_events[event_id].append({
                "audio": asset["audio"] if asset else None,
                "asset_id": cue.get("asset_id"),
                "revision": cue.get("revision"),
                "anchor_id": anchor,
                "essential": cue.get("essential") is True,
                "start_seconds": cue.get(
                    "start_seconds",
                    0.0 if anchor in {"scene_opening", "before_dialogue"} else 0.0,
                ),
                "gain_db": cue.get(
                    "gain_db",
                    -10.0,
                ),
                "duck_db": cue.get("duck_db", -8.0),
                "speech_overlap_behavior": cue.get(
                    "speech_overlap_behavior",
                    asset["asset"].get(
                        "speech_overlap_behavior",
                        "between_dialogue_only",
                    ) if asset else "between_dialogue_only",
                ),
                "countable_groups": cue.get("countable_groups"),
                "expected_count": cue.get("expected_count"),
                "expected_event_groups": cue.get("_expected_event_groups"),
            })
        for cue in production.get("sfx_cues", []):
            asset = _safe_asset_audio(
                self.library,
                cue["asset_id"],
                theme_id,
                revision=cue["revision"],
            )
            if not asset:
                if cue.get("essential") is True:
                    raise BatchProductionError(
                        "essential_sfx_missing",
                        "A required timed sound effect is unavailable.",
                        stage="mix",
                    )
                job["warning_codes"].append(
                    f"optional_sfx_missing:{cue['asset_id']}"
                )
            sfx_events[cue["event_id"]].append({
                "audio": asset["audio"] if asset else None,
                "asset_id": cue["asset_id"],
                "revision": cue["revision"],
                "anchor_id": "between_segments",
                "essential": cue.get("essential") is True,
                "start_seconds": cue.get("start_seconds", 0.0),
                "duration_seconds": cue.get("duration_seconds"),
                "loop": cue.get("loop", False),
                "gain_db": cue.get("gain_db", -10.0),
                "duck_db": cue.get("duck_db", -8.0),
                "speech_overlap_behavior": cue.get(
                    "speech_overlap_behavior",
                    "between_dialogue_only",
                ),
            })
        ambience_audio = None
        ambience = production.get("ambience")
        if ambience:
            resolved = _safe_asset_audio(self.library, ambience.get("asset_id"), theme_id)
            if resolved and resolved["asset"].get("loop_suitable") is True:
                ambience_audio = {
                    "audio": resolved["audio"],
                    "essential": ambience.get("essential") is True,
                }
            elif ambience.get("essential") is True:
                raise BatchProductionError(
                    "essential_ambience_missing",
                    "Required loop ambience is unavailable.",
                    stage="mix",
                )
            else:
                job["warning_codes"].append("optional_ambience_missing")

        music_by_event = {event_id: [] for event_id in event_ids}
        total_items = self._item_count(descriptor)
        music_audio_by_key = {}
        failed_music_keys = set()
        for cue_index, cue in enumerate(music):
            if self._pause_or_cancel(job):
                return products
            audio = None
            synthesis_key = None
            if not cue.get("reuse"):
                synthesis_key = self._music_cache_key(
                    cue.get("model"),
                    cue.get("prompt"),
                    cue.get(
                        "synthesis_duration_seconds",
                        cue.get("duration_seconds"),
                    ),
                )
                if synthesis_key in failed_music_keys:
                    if cue.get("essential") is True:
                        raise BatchProductionError(
                            "essential_music_missing",
                            "Required timed music is unavailable.",
                            stage="mix",
                        )
                    job["warning_codes"].append("optional_music_missing")
                    continue
                audio = music_audio_by_key.get(synthesis_key)
            cache_ref = _music_cache_reference(
                descriptor,
                cue,
                cue_index,
            )
            if cue.get("reuse"):
                resolved = _safe_asset_audio(
                    self.library,
                    cue.get("asset_id"),
                    theme_id,
                    expected_categories={"music", "musical_transition"},
                    revision=cue.get("revision"),
                )
                audio = resolved["audio"] if resolved else None
            elif cache_ref is not None:
                cached_music = self._read_music_cache(
                    cache_ref.get("key_sha256"),
                    model=cue.get("model"),
                    prompt=cue.get("prompt"),
                    duration=cue.get(
                        "synthesis_duration_seconds",
                        cue.get("duration_seconds"),
                    ),
                    expected_content_sha256=cache_ref.get(
                        "content_sha256"
                    ),
                )
                if cached_music is None:
                    cached_music = self._read_music_cache(
                        cache_ref.get("key_sha256"),
                        model=cue.get("model"),
                        prompt=cue.get("prompt"),
                        duration=cue.get(
                            "synthesis_duration_seconds",
                            cue.get("duration_seconds"),
                        ),
                    )
                if cached_music is not None:
                    audio = cached_music["audio"]
            if audio is None and not cue.get("reuse"):
                audio = self._get_or_create_audio(
                    job,
                    descriptor,
                    f"music:{cue_index}",
                    cue.get("model"),
                    cue.get("prompt"),
                    None,
                    duration=cue.get(
                        "synthesis_duration_seconds",
                        cue.get("duration_seconds"),
                    ),
                    job_provider=job_provider,
                )
                if (
                    job.get("status") in TERMINAL_STATES
                    or job.get("status") == "paused"
                ):
                    return products
            if not audio:
                if synthesis_key is not None:
                    failed_music_keys.add(synthesis_key)
                if cue.get("essential") is True:
                    raise BatchProductionError(
                        "essential_music_missing",
                        "Required timed music is unavailable.",
                        stage="mix",
                    )
                job["warning_codes"].append("optional_music_missing")
                continue
            if synthesis_key is not None:
                music_audio_by_key[synthesis_key] = audio
            try:
                audio = self._normalize_music(audio, job["job_id"], cue_index)
            except (OSError, BatchProductionError):
                if cue.get("essential") is True:
                    raise
                if synthesis_key is not None:
                    failed_music_keys.add(synthesis_key)
                job["warning_codes"].append("optional_music_invalid")
                continue
            music_by_event[cue["event_id"]].append({
                "audio": audio,
                "asset_id": cue.get("asset_id"),
                "anchor_id": cue["cue_type"],
                "start_seconds": cue["start_seconds"],
                "duration_seconds": cue["duration_seconds"],
                "gain_db": cue.get(
                    "gain_db",
                    production.get("music_gain_db", -16.0),
                ),
                "duck_db": cue.get("duck_db", -2.0),
                "speech_overlap_behavior": "duck_under_dialogue",
                "essential": cue.get("essential") is True,
                "fade_in_seconds": cue.get("fade_in_seconds", 0.15),
                "fade_out_seconds": cue.get("fade_out_seconds", 0.65),
                "loop": cue.get("loop", False),
                "cover_scene": cue.get("cover_scene", False),
                "crossfade_ms": cue.get("crossfade_ms", 400),
            })
            if not cue.get("reuse"):
                self._mark_item_complete(
                    job,
                    f"music:{cue_index}",
                    total_items,
                )
                if self._pause_or_cancel(job):
                    return products

        groups_by_event_and_start = {
            (event_id, group["turn_indices"][0]): group
            for event_id, groups in descriptor.get(
                "multi_speaker_groups",
                {},
            ).items()
            for group in groups
        }
        multi_speaker_audio_by_key = {}
        scenes_ready = 0
        scenes_total = len(event_ids)
        for event_id in sorted(
            event_ids,
            key=lambda value: (value.startswith("replay:"), value),
        ):
            rendered_turns = []
            rendered_speakers = []
            event_missing_speech = False
            event_duration_review = False
            turn_index = 0
            while turn_index < len(scripts[event_id]):
                if self._pause_or_cancel(job):
                    return products
                group = groups_by_event_and_start.get((event_id, turn_index))
                if group is not None:
                    group_turns = [
                        scripts[event_id][index]
                        for index in group["turn_indices"]
                    ]
                    cache_ref = group.get("speech_cache")
                    clip_reused = False
                    audio = None
                    if cache_ref:
                        cached_speech = self._read_speech_cache(
                            cache_ref.get("key_sha256"),
                            expected_master_sha256=cache_ref.get(
                                "master_sha256"
                            ),
                            expected_telephone_sha256=cache_ref.get(
                                "telephone_sha256"
                            ),
                        )
                        if cached_speech is None:
                            cached_speech = self._read_speech_cache(
                                cache_ref.get("key_sha256"),
                            )
                        if cached_speech is None:
                            cache_ref = None
                        else:
                            audio = cached_speech["master"]
                            clip_reused = True
                    cache_key = group["cache_key_sha256"]
                    if audio is None:
                        audio = multi_speaker_audio_by_key.get(cache_key)
                        if audio is not None:
                            clip_reused = True
                        else:
                            cached_speech = self._read_speech_cache(cache_key)
                            if cached_speech is not None:
                                audio = cached_speech["master"]
                                clip_reused = True
                        if audio is None and (
                            group["model"] in job.get("rate_limited_models", {})
                        ):
                            event_missing_speech = True
                            turn_index = group["turn_indices"][-1] + 1
                            continue
                        if audio is None:
                            provider_turns = [
                                {
                                    "speaker_id": turn["speaker_id"],
                                    "text": turn["text"],
                                    "direction": _turn_tts_direction(turn),
                                }
                                for turn in group_turns
                            ]
                            audio = self._get_or_create_audio(
                                job,
                                descriptor,
                                (
                                    f"speech-batch:{event_id}:"
                                    f"{group['turn_indices'][0]}-"
                                    f"{group['turn_indices'][-1]}"
                                ),
                                group["model"],
                                " ".join(turn["text"] for turn in group_turns),
                                _canonical_json(
                                    group["speaker_voices"]
                                ).decode("utf-8"),
                                job_provider=job_provider,
                                multi_speaker_turns=provider_turns,
                                multi_speaker_voice_map=group["speaker_voices"],
                                multi_speech_cache_key=cache_key,
                            )
                        if (
                            audio is None
                            and (
                                job.get("status") in TERMINAL_STATES
                                or job.get("status") == "paused"
                            )
                        ):
                            return products
                        if audio is None:
                            if group["model"] in job.get(
                                "rate_limited_models",
                                {},
                            ):
                                event_missing_speech = True
                                turn_index = group["turn_indices"][-1] + 1
                                continue
                            raise BatchProductionError(
                                "speech_audio_missing",
                                "A multi-speaker item returned no audio and has no safe resumable state.",
                                stage="audio_resolution",
                            )
                    if isinstance(audio, bytes) and not audio.startswith(b"RIFF"):
                        audio = _pcm_to_wav(audio)
                    multi_speaker_audio_by_key[
                        group["cache_key_sha256"]
                    ] = audio
                    rendered_speakers.extend(
                        copy.deepcopy(group["speakers"])
                    )
                    spoken_text = " ".join(
                        turn["text"] for turn in group_turns
                    )
                    actual_duration = _read_wav_duration(audio)
                    expected_duration = max(
                        0.5,
                        len(spoken_text.split()) / 2.5,
                    )
                    duration_valid = (
                        actual_duration is not None
                        and expected_duration * 0.2
                        <= actual_duration
                        <= max(5.0, expected_duration * 4.0)
                    )
                    if not duration_valid:
                        event_duration_review = True
                        if (
                            "multi_speaker_duration_needs_review"
                            not in job["warning_codes"]
                        ):
                            job["warning_codes"].append(
                                "multi_speaker_duration_needs_review"
                            )
                    rendered_turns.append({
                        **group_turns[0],
                        "audio": audio,
                    })
                    for index in group["turn_indices"]:
                        products["turn_assets"][f"{event_id}:{index}"] = {
                            "reuse": clip_reused,
                            "multi_speaker_batch": True,
                            "cache_key_sha256": group["cache_key_sha256"],
                        }
                        self._mark_item_complete(
                            job,
                            f"speech:{event_id}:{index}",
                            total_items,
                        )
                    products["multi_speaker_diagnostics"].append({
                        "event_id": event_id,
                        "turn_count": group["turn_count"],
                        "model": group["model"],
                        "voice_effect": group["voice_effect"],
                        "speakers": copy.deepcopy(group["speakers"]),
                        "spoken_characters": len(spoken_text),
                        "actual_duration_seconds": actual_duration,
                        "expected_duration_seconds": round(
                            expected_duration,
                            2,
                        ),
                        "duration_status": (
                            "valid" if duration_valid else "needs_review"
                        ),
                    })
                    turn_index = group["turn_indices"][-1] + 1
                    continue
                turn = scripts[event_id][turn_index]
                if turn.get("type") == "sfx":
                    resolved = _safe_asset_audio(
                        self.library,
                        turn["asset_id"],
                        theme_id,
                        revision=turn["revision"],
                    )
                    if not resolved:
                        if turn.get("essential") is True:
                            raise BatchProductionError(
                                "essential_sfx_missing",
                                "A required inline sound effect is no longer available at its pinned revision.",
                                stage="mix",
                            )
                        job["warning_codes"].append(
                            f"optional_inline_sfx_missing:{turn['asset_id']}"
                        )
                    rendered_turns.append({
                        **turn,
                        "audio": resolved["audio"] if resolved else None,
                    })
                    turn_index += 1
                    continue
                turn_key = f"{event_id}\0{turn_index}"
                reusable_id = descriptor["reusable"].get(
                    turn_key
                )
                if reusable_id:
                    pinned_revision = descriptor.get(
                        "reusable_revisions", {}
                    ).get(turn_key)
                    resolved = _safe_asset_audio(
                        self.library,
                        reusable_id,
                        theme_id,
                        expected_categories={"reusable_speech"},
                        revision=pinned_revision,
                    )
                    if not resolved:
                        reusable_id = None
                    else:
                        audio = resolved["audio"]
                        products["turn_assets"][f"{event_id}:{turn_index}"] = {
                            "reuse": True,
                            "asset_id": reusable_id,
                            "revision": resolved["revision"],
                        }
                rendered_model = descriptor.get(
                    "tts_models", {}
                ).get(turn_key)
                if rendered_model not in TTS_MODELS:
                    rendered_model = self._tts_model_for_turn(
                        turn,
                        production,
                    )
                if not reusable_id:
                    audio = None
                    speech_cache = descriptor.get("speech_cache", {}).get(turn_key)
                    if speech_cache:
                        cache_key = speech_cache.get("key_sha256")
                        audio = (
                            products["single_speech_audio_by_key"].get(cache_key)
                            if speech_cache.get("in_plan_cache_hit") is True
                            else None
                        )
                        if audio is None:
                            cached_speech = self._read_speech_cache(
                                cache_key,
                                expected_master_sha256=speech_cache.get(
                                    "master_sha256"
                                ),
                                expected_telephone_sha256=speech_cache.get(
                                    "telephone_sha256"
                                ),
                            )
                            if cached_speech is None:
                                cached_speech = self._read_speech_cache(cache_key)
                            if cached_speech is not None:
                                audio = cached_speech["master"]
                        if audio is not None:
                            products["turn_assets"][
                                f"{event_id}:{turn_index}"
                            ] = {
                                "reuse": True,
                                "speech_cache_key_sha256": cache_key,
                            }
                    if audio is None:
                        model = descriptor.get("tts_models", {}).get(turn_key)
                        if model not in TTS_MODELS:
                            model = self._tts_model_for_turn(turn, production)
                        if model in job.get("rate_limited_models", {}):
                            event_missing_speech = True
                            turn_index += 1
                            continue
                        audio = self._get_or_create_audio(
                            job,
                            descriptor,
                            f"speech:{event_id}:{turn_index}",
                            model,
                            turn["text"],
                            turn["voice_id"],
                            direction=_turn_tts_direction(turn),
                            single_speech_cache_key=self._speech_cache_key(
                                turn,
                                model,
                            ),
                            job_provider=job_provider,
                        )
                        if (
                            job.get("status") in TERMINAL_STATES
                            or job.get("status") == "paused"
                        ):
                            return products
                        if audio is None:
                            if model in job.get("rate_limited_models", {}):
                                event_missing_speech = True
                                turn_index += 1
                                continue
                            raise BatchProductionError(
                                "speech_audio_missing",
                                "A speech item returned no audio and has no safe resumable state.",
                                stage="audio_resolution",
                            )
                        products["turn_assets"][f"{event_id}:{turn_index}"] = {
                            "reuse": False,
                        }
                    if isinstance(audio, bytes) and not audio.startswith(b"RIFF"):
                        audio = _pcm_to_wav(audio)
                    products["single_speech_audio_by_key"][
                        self._speech_cache_key(turn, rendered_model)
                    ] = audio
                elif isinstance(audio, bytes) and not audio.startswith(b"RIFF"):
                    audio = _pcm_to_wav(audio)
                rendered_speakers.append({
                    "speaker_id": turn.get("speaker_id", ""),
                    "voice_id": turn.get("voice_id", ""),
                    "voice_effect": turn.get("voice_effect", "none"),
                    "tts_model": rendered_model,
                })
                rendered_turns.append({
                    **turn,
                    "audio": audio,
                })
                self._mark_item_complete(
                    job,
                    f"speech:{event_id}:{turn_index}",
                    total_items,
                )
                if self._pause_or_cancel(job):
                    return products
                turn_index += 1
            if event_missing_speech:
                continue
            job["stage"] = "mixing"
            job["provider_synthesis_pending"] = (
                self._job_work_summary(job, descriptor)["remaining_items"] > 0
            )
            job["next_action"] = (
                "Recording new audio from Google..."
                if job["provider_synthesis_pending"]
                and job.get("mode") == "execute"
                else "Preparing rehearsal audio..."
                if job["provider_synthesis_pending"]
                else "Mixing finished scenes and running telephone quality checks..."
            )
            job["mix_progress"] = {
                "scenes_ready": scenes_ready,
                "scenes_total": scenes_total,
            }
            self._save_job(job)
            mix_production = descriptor["production"]
            ambience = mix_production.get("ambience") or {}
            mix_diagnostics = {}
            try:
                master = audio_mixer.mix_authored_script(
                    rendered_turns,
                    ambience=ambience_audio,
                    sound_effects=sfx_events[event_id],
                    music_cues=music_by_event[event_id],
                    turn_gap_ms=mix_production.get(
                        "turn_pause_ms",
                        mix_production.get("turn_gap_ms", 300),
                    ),
                    ambience_crossfade_ms=mix_production.get(
                        "ambience_crossfade_ms",
                        150,
                    ),
                    ambience_gain_db=ambience.get("gain_db", -2.0),
                    ambience_mode=ambience.get("mode", "under_dialogue"),
                    ambience_duck_db=ambience.get("duck_db", -16.0),
                    diagnostics=mix_diagnostics,
                )
            except audio_mixer.EssentialSFXError as error:
                raise BatchProductionError(
                    "essential_sfx_invalid",
                    str(error),
                    stage="mix",
                ) from None
            except audio_mixer.AudioMixError as error:
                raise BatchProductionError(
                    "essential_audio_mix_failed",
                    str(error),
                    stage="mix",
                ) from None
            speaker_rows = {}
            for speaker in rendered_speakers:
                key = (
                    speaker.get("speaker_id", ""),
                    speaker.get("voice_id", ""),
                    speaker.get("voice_effect", "none"),
                    speaker.get("tts_model", ""),
                )
                speaker_rows.setdefault(key, {
                    "speaker_id": key[0],
                    "voice_id": key[1],
                    "voice_effect": key[2],
                    "tts_model": key[3],
                })
            products["rendered_speaker_diagnostics"][event_id] = list(
                speaker_rows.values()
            )
            products["mix_cues"][event_id] = [
                {
                    key: cue.get(key)
                    for key in (
                        "kind",
                        "type",
                        "asset_id",
                        "revision",
                        "anchor",
                        "status",
                        "overlap_mode",
                        "gain_db",
                        "duck_db_under_speech",
                        "effective_gain_db_under_speech",
                        "requested_start_seconds",
                        "start_seconds",
                        "duration_seconds",
                        "fade_in_seconds",
                        "fade_out_seconds",
                        "looped",
                        "crossfade_ms",
                    )
                    if key in cue
                }
                for cue in mix_diagnostics.get("cues", [])
                if cue.get("kind") in {"sound_effect", "music"}
            ]
            master_hash = _sha256(master)
            job["stage"] = f"master_cache:{event_id}"
            cache_content = self._cache_content(master)
            master = cache_content
            job["stage"] = f"telephone_mastering:{event_id}"
            telephone, quality = self._telephone_derivative(master)
            if quality.get("status") != "valid" or event_duration_review:
                quality = {
                    **quality,
                    "status": "needs_review",
                    "master_sha256": master_hash,
                }
            if event_duration_review:
                quality["multi_speaker_duration_status"] = "needs_review"
            products["audio"][f"audio/{_safe_event_filename(event_id)}.wav"] = telephone
            products["quality"][event_id] = quality
            job.setdefault("quality_summary", {})[event_id] = {
                key: quality.get(key)
                for key in (
                    "status",
                    "peak_dbfs",
                    "rms_dbfs",
                    "clipped_fraction",
                    "source_clipped_fraction",
                    "telephone_gain_db",
                )
                if key in quality
            }
            if quality.get("status") == "needs_review":
                job["warning_codes"].append("audio_quality_needs_review")
            scenes_ready += 1
            job["stage"] = "mixing"
            job["provider_synthesis_pending"] = (
                self._job_work_summary(job, descriptor)["remaining_items"] > 0
            )
            job["next_action"] = (
                "Recording new audio from Google..."
                if job["provider_synthesis_pending"]
                and job.get("mode") == "execute"
                else "Preparing rehearsal audio..."
                if job["provider_synthesis_pending"]
                else "Mixing finished scenes and running telephone quality checks..."
            )
            job["mix_progress"] = {
                "scenes_ready": scenes_ready,
                "scenes_total": scenes_total,
            }
            self._save_job(job)
        rate_limited_models = job.get("rate_limited_models", {})
        if isinstance(rate_limited_models, dict) and rate_limited_models:
            completed_keys = set(job.get("completed_item_keys", []))
            tts_models = descriptor.get("tts_models", {})
            remaining_by_model = {model: 0 for model in TTS_MODELS}
            remaining_group_keys = {model: set() for model in TTS_MODELS}
            grouped_starts = {
                (event_id, group["turn_indices"][0]): group
                for event_id, groups in descriptor.get(
                    "multi_speaker_groups",
                    {},
                ).items()
                for group in groups
            }
            for event_id, turns in scripts.items():
                turn_index = 0
                while turn_index < len(turns):
                    group = grouped_starts.get((event_id, turn_index))
                    if group is not None:
                        model = group.get("model")
                        indices = group["turn_indices"]
                        if (
                            model in TTS_MODELS
                            and group.get("speech_cache") is None
                        ):
                            completed_group = all(
                                _sha256(
                                    f"speech:{event_id}:{index}".encode("utf-8")
                                )
                                in completed_keys
                                for index in indices
                            )
                            cache_key = group.get("cache_key_sha256")
                            if (
                                not completed_group
                                and isinstance(cache_key, str)
                                and cache_key not in remaining_group_keys[model]
                            ):
                                remaining_by_model[model] += 1
                                remaining_group_keys[model].add(cache_key)
                        turn_index = indices[-1] + 1
                        continue
                    turn = turns[turn_index]
                    if turn.get("type") == "sfx":
                        turn_index += 1
                        continue
                    turn_key = f"{event_id}\0{turn_index}"
                    model = tts_models.get(turn_key)
                    if (
                        model not in TTS_MODELS
                        or descriptor.get("reusable", {}).get(turn_key)
                        or descriptor.get("speech_cache", {}).get(turn_key)
                    ):
                        turn_index += 1
                        continue
                    item_digest = _sha256(
                        f"speech:{event_id}:{turn_index}".encode("utf-8")
                    )
                    if item_digest not in completed_keys:
                        remaining_by_model[model] += 1
                    turn_index += 1
            model_status = {
                model: {
                    "status": (
                        "rate_limited"
                        if model in rate_limited_models
                        else "available"
                    ),
                    "remaining_requests": remaining_by_model[model],
                }
                for model in sorted(TTS_MODELS)
            }
            job["tts_model_status"] = model_status
            job["status"] = "paused"
            job["stage"] = "rate_limited"
            job["outcome"] = "rate_limited"
            job["stop_reason_code"] = "rate_limited"
            job["stop_reason_title"] = (
                "Google paused production after a rate limit"
            )
            job["stop_reason_detail"] = (
                "No automatic retry was made. Wait for the provider limit to reset, "
                "then resume only with fresh request approval."
            )
            job["interrupted_item_label"] = "the next audio request"
            job["billing_may_have_occurred"] = False
            status_text = "; ".join(
                f"3.8 {'Flash-Lite' if 'lite' in model else 'Flash'}: "
                f"{'daily limit reached' if values['status'] == 'rate_limited' else 'available'}, "
                f"{values['remaining_requests']} requests remain"
                for model, values in model_status.items()
            )
            job["next_action"] = (
                "Production paused after HTTP 429. "
                + status_text
                + ". Wait for the affected model's daily limit to reset at "
                "8:00 AM UK time / midnight Pacific Time, then resume with fresh "
                "approval; completed clips remain saved."
            )
            self._save_job(job)
            self._write_report(job, descriptor)
        return products

    def _mark_item_complete(self, job, item_key, total_items):
        digest = _sha256(item_key.encode("utf-8"))
        completed = job.setdefault("completed_item_keys", [])
        if digest not in completed:
            completed.append(digest)
        job["completed_items"] = min(total_items, len(completed))
        self._save_job(job)

    def _pause_or_cancel(self, job):
        if self._cancel_requested.is_set():
            job["status"] = "cancelled"
            job["stage"] = "cancelled"
            job["outcome"] = "cancelled"
            job["next_action"] = "The batch was cancelled between provider requests; saved work was preserved."
            self._save_job(job)
            self._write_report(job, self._load_plan(job["plan_hash"]))
            return True
        if self._pause_requested.is_set():
            job["status"] = "paused"
            job["stage"] = "paused"
            job["next_action"] = "Resume this job to continue from its verified local checkpoints."
            self._save_job(job)
            self._write_report(job, self._load_plan(job["plan_hash"]))
            return True
        return False

    def _wait_for_tts_slot(self, job, model="gemini-3.8-flash-tts"):
        if self._pause_or_cancel(job):
            return False
        last_by_model = job.get("last_tts_request_at_by_model")
        last_request_at = (
            last_by_model.get(model)
            if isinstance(last_by_model, dict)
            else None
        )
        if last_request_at is None and (
            not isinstance(last_by_model, dict) or not last_by_model
        ):
            last_request_at = job.get("last_tts_request_at")
        if (
            type(last_request_at) not in {int, float}
            or not math.isfinite(last_request_at)
        ):
            model_remaining = 0.0
        else:
            model_elapsed = max(0.0, time.time() - last_request_at)
            model_remaining = max(
                0.0,
                self.tts_request_interval_seconds - model_elapsed,
            )
        global_remaining = 0.0
        if job.get("last_tts_model") not in {None, model}:
            last_any = job.get("last_any_tts_request_at")
            if type(last_any) in {int, float} and math.isfinite(last_any):
                global_remaining = max(
                    0.0,
                    min(
                        MIN_GLOBAL_TTS_INTERVAL_SECONDS,
                        self.tts_request_interval_seconds,
                    )
                    - max(0.0, time.time() - last_any),
                )
        remaining = max(model_remaining, global_remaining)
        while remaining > 0:
            if self._pause_or_cancel(job):
                return False
            interval = min(remaining, TTS_PACING_CHECK_INTERVAL_SECONDS)
            time.sleep(interval)
            remaining -= interval
        return not self._pause_or_cancel(job)

    @staticmethod
    def _generated_audio_signature(
        job,
        item_key,
        model,
        text,
        voice,
        direction,
        duration,
        multi_speaker_turns=None,
        multi_speaker_voice_map=None,
        provider_kind=None,
    ):
        provider_kind = provider_kind or (
            "mock" if job["mode"] == "mock" else "gemini-v1"
        )
        signature_fields = {
            "plan_hash": job["plan_hash"],
            "provider_kind": provider_kind,
            "item_key": item_key,
            "model": model,
            "text": text,
            "voice": voice,
            "direction": direction,
            "duration": duration,
        }
        if multi_speaker_turns is not None:
            signature_fields.update({
                "synthesis_kind": "multi_speaker_v1",
                "speaker_voice_map": multi_speaker_voice_map,
                "turns": multi_speaker_turns,
            })
        return _sha256(_canonical_json(signature_fields))

    def _normalize_speech_audio(self, content):
        if not isinstance(content, bytes) or not content:
            raise ValueError("Speech audio is empty.")
        if content.startswith(b"RIFF"):
            if not _valid_non_silent_wav_file(
                content,
                max_duration=self.library.max_duration_seconds,
            ):
                raise ValueError("Speech WAV failed frame or waveform validation.")
            samples = audio_mixer._read_master_wav(content)
            normalized = audio_mixer._master_wav_bytes(samples)
        else:
            if (
                len(content) % 2
                or len(content) <= round(
                    audio_mixer.MASTER_SAMPLE_RATE * 2 * 0.05
                )
            ):
                raise ValueError("Speech PCM is truncated or too short.")
            samples = array("h")
            samples.frombytes(content)
            if sys.byteorder != "little":
                samples.byteswap()
            peak = max(abs(min(samples)), abs(max(samples)))
            sumprod = getattr(math, "sumprod", None)
            square_total = (
                sumprod(samples, samples)
                if callable(sumprod)
                else sum(sample * sample for sample in samples)
            )
            rms = math.sqrt(
                square_total / len(samples)
            )
            duration = len(samples) / audio_mixer.MASTER_SAMPLE_RATE
            if (
                peak <= 1
                or rms <= 1.0
                or duration > self.library.max_duration_seconds
            ):
                raise ValueError("Speech PCM failed duration or waveform validation.")
            normalized = _pcm_to_wav(content)
        if not _valid_non_silent_wav_file(
            normalized,
            sample_rate=audio_mixer.MASTER_SAMPLE_RATE,
            channels=1,
            max_duration=self.library.max_duration_seconds,
        ):
            raise ValueError("Normalized speech WAV failed on-disk validation.")
        return normalized

    def _normalize_generated_cache(self, content, model, item_key, duration):
        if model in TTS_MODELS:
            return self._normalize_speech_audio(content)
        if model in LYRIA_MODELS:
            cue_index = int(item_key.rsplit(":", 1)[1])
            normalized = self._normalize_music(
                content,
                "cache",
                cue_index,
            )
            if not self._valid_cached_music_wav(normalized, duration):
                raise ValueError("Cached music failed audio verification.")
            return normalized
        raise ValueError("The generated audio model is unsupported.")

    def _get_or_create_audio(
        self,
        job,
        descriptor,
        item_key,
        model,
        text,
        voice,
        *,
        job_provider,
        direction="",
        duration=None,
        multi_speaker_turns=None,
        multi_speaker_voice_map=None,
        multi_speech_cache_key=None,
        single_speech_cache_key=None,
    ):
        provider_kind = "mock" if job["mode"] == "mock" else "gemini-v1"
        provider_adapter = (
            job_provider.provider
            if isinstance(job_provider, AudioProviderClient)
            else job_provider
        )
        if (
            job["mode"] == "execute"
            and type(provider_adapter) is not GeminiAudioProvider
        ):
            raise BatchProductionError(
                "execute_provider_invalid",
                "Paid provider production requires GeminiAudioProvider; mock and custom audio adapters are not allowed.",
                stage="provider_setup",
            )
        if multi_speaker_turns is not None and (
            not isinstance(multi_speaker_voice_map, dict)
            or not callable(
                getattr(provider_adapter, "synthesize_multi_speaker_speech", None)
            )
        ):
            raise BatchProductionError(
                "multi_speaker_provider_unavailable",
                "The selected audio provider does not support the planned two-speaker request.",
                stage="provider_setup",
            )
        signature = self._generated_audio_signature(
            job,
            item_key,
            model,
            text,
            voice,
            direction,
            duration,
            multi_speaker_turns,
            multi_speaker_voice_map,
        )
        expected_mock_audio = None
        mock_audio_checked = False

        def get_expected_mock_audio():
            nonlocal expected_mock_audio, mock_audio_checked
            if mock_audio_checked or provider_kind == "mock":
                return expected_mock_audio
            mock_audio_checked = True
            try:
                if multi_speaker_turns is not None:
                    mock_audio = self._mock_multi_speaker_audio(
                        multi_speaker_turns,
                        multi_speaker_voice_map,
                        model,
                    )
                else:
                    mock_audio = self._mock_audio_for(
                        model,
                        text,
                        voice,
                        direction,
                        duration,
                    )
                if mock_audio is not None:
                    expected_mock_audio = self._normalize_generated_cache(
                        mock_audio,
                        model,
                        item_key,
                        duration,
                    )
            except Exception:
                self._warn_mock_cache_rejected(job)
            return expected_mock_audio

        cached = self._read_cache(signature)
        if cached is not None:
            try:
                cached = self._normalize_generated_cache(
                    cached,
                    model,
                    item_key,
                    duration,
                )
            except (OSError, ValueError, BatchProductionError, audio_mixer.AudioMixError):
                cached = None
                self._warn_generated_cache_rejected(job)
        if cached is not None:
            if cached != get_expected_mock_audio():
                self._cache_generated_speech(
                    job,
                    model,
                    text,
                    voice,
                    direction,
                    cached,
                    multi_speech_cache_key=multi_speech_cache_key,
                    single_speech_cache_key=single_speech_cache_key,
                )
                normalized_music = self._cache_generated_music(
                    job,
                    item_key,
                    model,
                    text,
                    duration,
                    cached,
                )
                return normalized_music or cached
            self._warn_mock_cache_rejected(job)
        if provider_kind == "gemini-v1":
            legacy_signature = self._generated_audio_signature(
                job,
                item_key,
                model,
                text,
                voice,
                direction,
                duration,
                multi_speaker_turns,
                multi_speaker_voice_map,
                provider_kind="provider",
            )
            legacy_cached = self._read_cache(legacy_signature)
            if legacy_cached is not None:
                try:
                    legacy_cached = self._normalize_generated_cache(
                        legacy_cached,
                        model,
                        item_key,
                        duration,
                    )
                except (
                    OSError,
                    ValueError,
                    BatchProductionError,
                    audio_mixer.AudioMixError,
                ):
                    legacy_cached = None
                    self._warn_generated_cache_rejected(job)
            if legacy_cached is not None:
                if legacy_cached == get_expected_mock_audio():
                    self._warn_mock_cache_rejected(job)
                else:
                    self._cache_generated_speech(
                        job,
                        model,
                        text,
                        voice,
                        direction,
                        legacy_cached,
                        multi_speech_cache_key=multi_speech_cache_key,
                        single_speech_cache_key=single_speech_cache_key,
                    )
                    normalized_music = self._cache_generated_music(
                        job,
                        item_key,
                        model,
                        text,
                        duration,
                        legacy_cached,
                    )
                    return normalized_music or legacy_cached
        if job["mode"] == "offline-assets":
            raise BatchProductionError(
                "offline_asset_missing",
                "An approved local audio asset is missing; offline-assets mode made no provider request.",
                stage="audio_resolution",
            )
        provider = job_provider
        if provider is None:
            raise BatchProductionError(
                "provider_unavailable",
                "No provider adapter is configured.",
                stage="provider_request",
            )
        provider_adapter = (
            provider.provider
            if isinstance(provider, AudioProviderClient)
            else provider
        )
        if (
            model in TTS_MODELS
            and job["mode"] == "execute"
            and isinstance(provider_adapter, GeminiAudioProvider)
        ):
            if not self._wait_for_tts_slot(job, model):
                return None
            request_started_at = time.time()
            last_by_model = job.setdefault("last_tts_request_at_by_model", {})
            if not isinstance(last_by_model, dict):
                last_by_model = {}
                job["last_tts_request_at_by_model"] = last_by_model
            last_by_model[model] = request_started_at
            job["last_tts_request_at"] = request_started_at
            job["last_any_tts_request_at"] = request_started_at
            job["last_tts_model"] = model
        job["in_flight"] = {
            "item_key_sha256": _sha256(item_key.encode("utf-8")),
            "model": model,
            "item_kind": "music" if model in LYRIA_MODELS else "speech",
            "started_at": time.time(),
        }
        job["stage"] = "provider_synthesis"
        job["provider_synthesis_pending"] = True
        job["next_action"] = (
            "Recording new audio from Google..."
            if job.get("mode") == "execute"
            else "Preparing rehearsal audio..."
        )
        if job["mode"] == "execute":
            if job.get("approved_plan_hash") != job.get("plan_hash"):
                job["in_flight"] = None
                self._save_job(job)
                raise BatchProductionError(
                    "spend_approval_required",
                    "The provider request lacks matching explicit approval.",
                    stage="provider_request",
                )
        self._save_job(job)
        timing_callback = (
            self._provider_request_timing_callback(
                job,
                model,
                "music" if model in LYRIA_MODELS else "speech",
            )
            if (
                job.get("mode") == "execute"
                and isinstance(provider_adapter, GeminiAudioProvider)
            )
            else None
        )
        request_options = (
            {"request_timing_callback": timing_callback}
            if timing_callback is not None
            else {}
        )
        try:
            if model in TTS_MODELS:
                if multi_speaker_turns is not None:
                    result = provider.synthesize_multi_speaker_speech(
                        multi_speaker_turns,
                        multi_speaker_voice_map,
                        model,
                        **request_options,
                    )
                else:
                    result = provider.synthesize_speech(
                        text,
                        voice,
                        direction=direction,
                        model=model,
                        **request_options,
                    )
                if job["mode"] == "mock" and not result.startswith(b"RIFF"):
                    result = _pcm_to_wav(result)
            elif model in LYRIA_MODELS:
                result = provider.generate_music(
                    text,
                    model,
                    duration,
                    **request_options,
                )
            else:
                raise BatchProductionError(
                    "provider_model_invalid",
                    "The provider model is not approved.",
                    stage="provider_request",
                )
        except ProviderAudioError as error:
            if (
                model in TTS_MODELS
                and error.code == "rate_limited"
                and error.status_code == 429
                and not error.billing_uncertain
            ):
                limited = job.setdefault("rate_limited_models", {})
                limited[model] = {
                    "status": "rate_limited",
                    "provider_http_status": 429,
                    "recorded_at": time.time(),
                }
                job["rate_limit_rejections"] = (
                    int(job.get("rate_limit_rejections", 0)) + 1
                )
                if isinstance(job_provider, AudioProviderClient):
                    job["requests_counted"] = job_provider.request_count
                else:
                    job["requests_counted"] = max(
                        0,
                        int(job.get("requests_counted", 0)) - 1,
                    )
                job["in_flight"] = None
                job.setdefault("failures", []).append({
                    "code": "rate_limited",
                    "stage": "provider_request",
                    "model": model,
                    "provider_http_status": 429,
                    "retry_possible": False,
                    "message": str(error)[:240],
                })
                self._save_job(job)
                return None
            if (
                error.billing_uncertain
                and not isinstance(error, BillingUncertainTimeoutError)
            ):
                raise BillingUncertainTimeoutError(
                    str(error),
                    status_code=error.status_code,
                    code=error.code,
                ) from None
            raise
        except Exception:
            raise BillingUncertainTimeoutError(
                "The provider adapter failed without a recoverable response.",
                code="provider_error",
            ) from None
        if not isinstance(result, bytes) or not result:
            raise BillingUncertainTimeoutError(
                "The provider returned no complete audio content.",
                code="incomplete_stream",
            )
        try:
            if model in TTS_MODELS:
                result = self._normalize_speech_audio(result)
            else:
                cue_index = int(item_key.rsplit(":", 1)[1])
                result = self._normalize_music(
                    result,
                    job["job_id"],
                    cue_index,
                )
                if not self._valid_cached_music_wav(result, duration):
                    raise ValueError("Music failed decoded waveform verification.")
        except (
            OSError,
            ValueError,
            BatchProductionError,
            audio_mixer.AudioMixError,
            subprocess.TimeoutExpired,
        ):
            raise BillingUncertainTimeoutError(
                "Google returned audio that failed full on-disk audio validation; do not retry automatically.",
                code="invalid_audio",
            ) from None
        if model in TTS_MODELS:
            call_summary = job.setdefault(
                "speech_call_summary",
                {
                    "single_speaker_calls": 0,
                    "two_speaker_calls": 0,
                    "requests_saved_by_batching": 0,
                },
            )
            if multi_speaker_turns is None:
                call_summary["single_speaker_calls"] += 1
            else:
                call_summary["two_speaker_calls"] += 1
                call_summary["requests_saved_by_batching"] += max(
                    0,
                    len(multi_speaker_turns) - 1,
                )
        try:
            cache_key = self._cache_content(result)
            index_path = self.cache_root / f"{signature}.json"
            _atomic_write(
                index_path,
                _canonical_json({
                    "content_sha256": _sha256(cache_key),
                    "filename": _sha256(cache_key) + ".audio",
                }),
            )
            job["in_flight"] = None
            job.setdefault("items", {})[signature] = {
                "content_sha256": _sha256(cache_key),
                "status": "completed",
                "audio_origin": "generated",
                "story_pieces": (
                    len(multi_speaker_turns)
                    if multi_speaker_turns is not None
                    else 1
                ),
            }
            self._save_job(job)
        except (OSError, RuntimeError, ValueError):
            raise BillingUncertainTimeoutError(
                "Provider audio returned but could not be durably checkpointed; do not retry.",
                code="checkpoint_failed",
            ) from None
        self._cache_generated_speech(
            job,
            model,
            text,
            voice,
            direction,
            cache_key,
            multi_speech_cache_key=multi_speech_cache_key,
            single_speech_cache_key=single_speech_cache_key,
        )
        normalized_music = self._cache_generated_music(
            job,
            item_key,
            model,
            text,
            duration,
            cache_key,
        )
        return normalized_music or cache_key

    @staticmethod
    def _mock_multi_speaker_audio(turns, speaker_voices, model):
        return MockAudioProvider().synthesize_multi_speaker_speech(
            turns,
            speaker_voices,
            model,
        )

    @staticmethod
    def _mock_audio_for(model, text, voice, direction, duration):
        provider = MockAudioProvider()
        if model in TTS_MODELS:
            return provider.synthesize_speech(
                text,
                voice,
                direction=direction,
                model=model,
            )
        if model in LYRIA_MODELS:
            return provider.generate_music(text, model, duration)
        return None

    @staticmethod
    def _warn_mock_cache_rejected(job):
        warning = "mock_audio_cache_rejected"
        if warning not in job.setdefault("warning_codes", []):
            job["warning_codes"].append(warning)

    @staticmethod
    def _warn_generated_cache_rejected(job):
        warning = "generated_audio_cache_rejected"
        if warning not in job.setdefault("warning_codes", []):
            job["warning_codes"].append(warning)

    def _read_cache(self, signature):
        index_path = self.cache_root / f"{signature}.json"
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
            digest = index["content_sha256"]
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or index.get("filename") != f"{digest}.audio"
            ):
                return None
            content = (self.cache_root / index["filename"]).read_bytes()
        except (OSError, KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        return content if _sha256(content) == digest else None

    @staticmethod
    def _music_cache_key(model, prompt, duration, provider_kind="gemini-v1"):
        return _sha256(_canonical_json({
            "provider_kind": provider_kind,
            "model": model,
            "prompt": prompt,
            "synthesis_duration_seconds": duration,
        }))

    def _valid_cached_music_wav(self, content, duration):
        if (
            not isinstance(content, bytes)
            or not content
            or isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or not 1 <= duration <= 180
        ):
            return False
        maximum_duration = _music_max_duration(duration)
        if not _valid_non_silent_wav_file(content, max_duration=maximum_duration):
            return False
        try:
            with wave.open(io.BytesIO(content), "rb") as wav_file:
                channels = wav_file.getnchannels()
                sample_width = wav_file.getsampwidth()
                sample_rate = wav_file.getframerate()
                frames = wav_file.getnframes()
                if (
                    wav_file.getcomptype() != "NONE"
                    or channels not in {1, 2}
                    or sample_width != 2
                    or not 8000 <= sample_rate <= 96000
                    or frames <= 0
                    or frames > sample_rate * maximum_duration
                    or len(content) > sample_rate * 2 * channels * maximum_duration + 64 * 1024
                    or len(wav_file.readframes(frames)) != frames * channels * sample_width
                ):
                    return False
            audio_mixer._read_master_wav(content)
        except (OSError, EOFError, wave.Error, audio_mixer.AudioMixError):
            return False
        return True

    @staticmethod
    def _cache_file_signature(paths):
        signature = []
        for path in paths:
            try:
                info = path.stat()
            except OSError:
                return None
            signature.append((
                os.fspath(path),
                info.st_mtime_ns,
                info.st_ctime_ns,
                info.st_size,
                getattr(info, "st_ino", None),
            ))
        return tuple(signature)

    def _read_music_cache(
        self,
        key_sha256,
        *,
        model,
        prompt,
        duration,
        provider_kind="gemini-v1",
        expected_content_sha256=None,
        include_audio=True,
    ):
        if (
            not isinstance(key_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", key_sha256)
            or model not in LYRIA_MODELS
            or not isinstance(prompt, str)
            or not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or not math.isfinite(duration)
            or key_sha256 != self._music_cache_key(
                model,
                prompt,
                duration,
                provider_kind,
            )
        ):
            return None
        manifest_path = self.music_cache_root / f"{key_sha256}.json"
        audio_path = self.music_cache_root / f"{key_sha256}.wav"
        maximum_bytes = int(
            96000 * 2 * 2 * _music_max_duration(duration) + 64 * 1024
        )
        signature = self._cache_file_signature((manifest_path, audio_path))
        if signature is None or signature[-1][3] > maximum_bytes:
            return None
        with self._cache_integrity_lock:
            cached = self._verified_music_caches.get(key_sha256)
        if cached and cached["signature"] == signature:
            digest = cached["content_sha256"]
            if (
                expected_content_sha256 is not None
                and digest != expected_content_sha256
            ):
                return None
            result = {
                "key_sha256": key_sha256,
                "content_sha256": digest,
            }
            if include_audio:
                try:
                    result["audio"] = audio_path.read_bytes()
                except OSError:
                    return None
                if self._cache_file_signature((manifest_path, audio_path)) != signature:
                    return None
            return result
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            digest = manifest.get("content_sha256")
            if (
                manifest.get("schema_version") != 1
                or manifest.get("key_sha256") != key_sha256
                or manifest.get("provider_kind") != provider_kind
                or manifest.get("model") != model
                or manifest.get("prompt") != prompt
                or manifest.get("synthesis_duration_seconds") != duration
                or manifest.get("filename") != audio_path.name
                or not isinstance(digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or (
                    expected_content_sha256 is not None
                    and digest != expected_content_sha256
                )
            ):
                return None
            content = audio_path.read_bytes()
        except (
            OSError,
            AttributeError,
            TypeError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ):
            return None
        if (
            _sha256(content) != digest
            or not self._valid_cached_music_wav(content, duration)
            or self._cache_file_signature((manifest_path, audio_path)) != signature
        ):
            return None
        with self._cache_integrity_lock:
            self._verified_music_caches[key_sha256] = {
                "signature": signature,
                "content_sha256": digest,
            }
            if len(self._verified_music_caches) > 256:
                self._verified_music_caches.pop(
                    next(iter(self._verified_music_caches))
                )
        result = {
            "key_sha256": key_sha256,
            "content_sha256": digest,
        }
        if include_audio:
            result["audio"] = content
        return result

    def _write_music_cache(
        self,
        key_sha256,
        content,
        *,
        model,
        prompt,
        duration,
        provider_kind="gemini-v1",
    ):
        if (
            key_sha256 != self._music_cache_key(
                model,
                prompt,
                duration,
                provider_kind,
            )
            or not self._valid_cached_music_wav(content, duration)
        ):
            raise ValueError("The normalized Lyria clip failed cache validation.")
        audio_path = self.music_cache_root / f"{key_sha256}.wav"
        digest = _sha256(content)
        _atomic_write_verified(
            audio_path,
            content,
            lambda temporary: (
                _valid_non_silent_wav_file(
                    temporary,
                    max_duration=_music_max_duration(duration),
                )
                and _sha256(temporary.read_bytes()) == digest
            ),
        )
        _atomic_write(
            self.music_cache_root / f"{key_sha256}.json",
            _canonical_json({
                "schema_version": 1,
                "key_sha256": key_sha256,
                "provider_kind": provider_kind,
                "model": model,
                "prompt": prompt,
                "synthesis_duration_seconds": duration,
                "content_sha256": digest,
                "filename": audio_path.name,
            }),
        )
        with self._cache_integrity_lock:
            self._verified_music_caches.pop(key_sha256, None)
        if self._read_music_cache(
            key_sha256,
            model=model,
            prompt=prompt,
            duration=duration,
            provider_kind=provider_kind,
            expected_content_sha256=digest,
            include_audio=False,
        ) is None:
            raise OSError("The saved Lyria music cache failed verification.")

    def _cache_generated_music(self, job, item_key, model, prompt, duration, audio):
        if job.get("mode") != "execute" or model not in LYRIA_MODELS:
            return None
        try:
            cue_index = int(item_key.rsplit(":", 1)[1])
            normalized = self._normalize_music(audio, job["job_id"], cue_index)
            key_sha256 = self._music_cache_key(model, prompt, duration)
            self._write_music_cache(
                key_sha256,
                normalized,
                model=model,
                prompt=prompt,
                duration=duration,
            )
            return normalized
        except (
            OSError,
            RuntimeError,
            ValueError,
            BatchProductionError,
            subprocess.TimeoutExpired,
        ):
            warning_codes = job.setdefault("warning_codes", [])
            if "music_cache_write_failed" not in warning_codes:
                warning_codes.append("music_cache_write_failed")
            return None

    def _cache_content(self, content):
        if not isinstance(content, bytes) or not _valid_non_silent_wav_file(content):
            raise ValueError("Generated audio failed cache validation.")
        digest = _sha256(content)
        path = self.cache_root / f"{digest}.audio"
        existing = None
        try:
            existing = path.read_bytes()
        except OSError:
            pass
        if (
            existing is None
            or _sha256(existing) != digest
        ):
            _atomic_write_verified(
                path,
                content,
                lambda temporary: (
                    _valid_non_silent_wav_file(temporary)
                    and _sha256(temporary.read_bytes()) == digest
                ),
            )
        saved = path.read_bytes()
        if _sha256(saved) != digest:
            raise OSError("The saved generated-audio cache failed verification.")
        return saved

    @staticmethod
    def _speech_cache_key(turn, model):
        direction = _turn_tts_direction(turn)
        return _sha256(_canonical_json({
            "voice_id": turn["voice_id"],
            "tts_model": model,
            "voice_effect": turn.get("voice_effect", "none"),
            "performance_direction": turn.get(
                "performance_direction",
                "",
            ),
            "direction": turn.get("direction", ""),
            "text": turn["text"],
            "rendered_prompt": render_tts_prompt(
                turn["text"],
                direction,
            ),
        }))

    def _cache_generated_speech(
        self,
        job,
        model,
        text,
        voice,
        direction,
        audio,
        *,
        multi_speech_cache_key=None,
        single_speech_cache_key=None,
    ):
        if model in TTS_MODELS and job.get("mode") == "execute":
            self._write_speech_cache(
                multi_speech_cache_key
                or single_speech_cache_key
                or self._speech_cache_key({
                    "voice_id": voice,
                    "performance_direction": direction,
                    "text": text,
                }, model),
                audio,
                job,
            )

    def _read_speech_cache(
        self,
        key_sha256,
        *,
        expected_master_sha256=None,
        expected_telephone_sha256=None,
        include_audio=True,
    ):
        if (
            not isinstance(key_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", key_sha256)
        ):
            return None
        manifest_path = self.speech_cache_root / f"{key_sha256}.json"
        master_path = self.speech_cache_root / f"{key_sha256}.master.wav"
        telephone_path = self.speech_cache_root / f"{key_sha256}.telephone.wav"
        maximum_master_bytes = (
            audio_mixer.MASTER_SAMPLE_RATE
            * self.library.max_duration_seconds
            * 2
            + 64 * 1024
        )
        maximum_telephone_bytes = (
            8000 * self.library.max_duration_seconds * 2 + 64 * 1024
        )
        signature = self._cache_file_signature(
            (manifest_path, master_path, telephone_path)
        )
        if (
            signature is None
            or signature[1][3] > maximum_master_bytes
            or signature[2][3] > maximum_telephone_bytes
        ):
            return None
        with self._cache_integrity_lock:
            cached = self._verified_speech_caches.get(key_sha256)
        if cached and cached["signature"] == signature:
            master_digest = cached["master_sha256"]
            telephone_digest = cached["telephone_sha256"]
            if (
                expected_master_sha256 is not None
                and master_digest != expected_master_sha256
            ) or (
                expected_telephone_sha256 is not None
                and telephone_digest != expected_telephone_sha256
            ):
                return None
            result = {
                "master_sha256": master_digest,
                "telephone_sha256": telephone_digest,
            }
            if include_audio:
                try:
                    result["master"] = master_path.read_bytes()
                    result["telephone"] = telephone_path.read_bytes()
                except OSError:
                    return None
                if self._cache_file_signature(
                    (manifest_path, master_path, telephone_path)
                ) != signature:
                    return None
            return result
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            master_digest = manifest.get("master_sha256")
            telephone_digest = manifest.get("telephone_sha256")
            if (
                manifest.get("schema_version") != 1
                or manifest.get("key_sha256") != key_sha256
                or manifest.get("master_filename") != master_path.name
                or manifest.get("telephone_filename") != telephone_path.name
                or not isinstance(master_digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", master_digest)
                or not isinstance(telephone_digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", telephone_digest)
                or (
                    expected_master_sha256 is not None
                    and master_digest != expected_master_sha256
                )
                or (
                    expected_telephone_sha256 is not None
                    and telephone_digest != expected_telephone_sha256
                )
            ):
                return None
            with master_path.open("rb") as master_file:
                master = master_file.read(maximum_master_bytes + 1)
            with telephone_path.open("rb") as telephone_file:
                telephone = telephone_file.read(maximum_telephone_bytes + 1)
        except (
            OSError,
            AttributeError,
            TypeError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ):
            return None
        if (
            len(master) > maximum_master_bytes
            or len(telephone) > maximum_telephone_bytes
            or _sha256(master) != master_digest
            or _sha256(telephone) != telephone_digest
            or not self._valid_cached_master_wav(master)
            or not self._valid_cached_speech_wav(telephone)
            or self._cache_file_signature(
                (manifest_path, master_path, telephone_path)
            ) != signature
        ):
            return None
        with self._cache_integrity_lock:
            self._verified_speech_caches[key_sha256] = {
                "signature": signature,
                "master_sha256": master_digest,
                "telephone_sha256": telephone_digest,
            }
            if len(self._verified_speech_caches) > 256:
                self._verified_speech_caches.pop(
                    next(iter(self._verified_speech_caches))
                )
        result = {
            "master_sha256": master_digest,
            "telephone_sha256": telephone_digest,
        }
        if include_audio:
            result["master"] = master
            result["telephone"] = telephone
        return result

    def _valid_cached_master_wav(self, content):
        if not _valid_non_silent_wav_file(
            content,
            sample_rate=audio_mixer.MASTER_SAMPLE_RATE,
            channels=1,
            max_duration=self.library.max_duration_seconds,
        ):
            return False
        try:
            with wave.open(io.BytesIO(content), "rb") as wav_file:
                return (
                    wav_file.getnchannels() == 1
                    and wav_file.getsampwidth() == 2
                    and wav_file.getframerate()
                    == audio_mixer.MASTER_SAMPLE_RATE
                    and wav_file.getcomptype() == "NONE"
                    and 0 < wav_file.getnframes()
                    <= audio_mixer.MASTER_SAMPLE_RATE
                    * self.library.max_duration_seconds
                )
        except (OSError, EOFError, wave.Error):
            return False

    def _valid_cached_speech_wav(self, content):
        if not _valid_non_silent_wav_file(
            content,
            sample_rate=8000,
            channels=1,
            max_duration=self.library.max_duration_seconds,
        ):
            return False
        try:
            with wave.open(io.BytesIO(content), "rb") as wav_file:
                if (
                    wav_file.getnchannels() != 1
                    or wav_file.getsampwidth() != 2
                    or wav_file.getframerate() != 8000
                    or wav_file.getcomptype() != "NONE"
                    or wav_file.getnframes() <= 0
                    or wav_file.getnframes()
                    > 8000 * self.library.max_duration_seconds
                ):
                    return False
        except (OSError, EOFError, wave.Error):
            return False
        quality = self._inspect_final_telephone(content)
        return (
            quality.get("status") == "valid"
            and self._quality_is_acceptable(quality)
        )

    def _write_speech_cache(self, key_sha256, audio, job):
        if job.get("mode") != "execute":
            return
        try:
            if self._read_speech_cache(
                key_sha256,
                include_audio=False,
            ) is not None:
                return
            master = (
                audio_mixer._master_wav_bytes(
                    audio_mixer._read_master_wav(audio)
                )
                if audio.startswith(b"RIFF")
                else _pcm_to_wav(audio)
            )
            if not self._valid_cached_master_wav(master):
                raise audio_mixer.AudioMixError(
                    "The normalized speech master is invalid."
                )
            telephone, quality = self._telephone_derivative(master)
            if (
                quality.get("status") != "valid"
                or not self._quality_is_acceptable(quality)
            ):
                warning_codes = job.setdefault("warning_codes", [])
                if "speech_cache_quality_rejected" not in warning_codes:
                    warning_codes.append("speech_cache_quality_rejected")
                return
            master_sha256 = _sha256(master)
            telephone_sha256 = _sha256(telephone)
            master_path = self.speech_cache_root / f"{key_sha256}.master.wav"
            telephone_path = (
                self.speech_cache_root / f"{key_sha256}.telephone.wav"
            )
            manifest_path = self.speech_cache_root / f"{key_sha256}.json"
            _atomic_write_verified(
                master_path,
                master,
                lambda temporary: self._valid_cached_master_wav(
                    temporary.read_bytes()
                ),
            )
            try:
                _atomic_write_verified(
                    telephone_path,
                    telephone,
                    lambda temporary: self._valid_cached_speech_wav(
                        temporary.read_bytes()
                    ),
                )
            except Exception:
                try:
                    master_path.unlink()
                except OSError:
                    pass
                raise
            _atomic_write(
                manifest_path,
                _canonical_json({
                    "schema_version": 1,
                    "key_sha256": key_sha256,
                    "master_sha256": master_sha256,
                    "telephone_sha256": telephone_sha256,
                    "master_filename": master_path.name,
                    "telephone_filename": telephone_path.name,
                }),
            )
            with self._cache_integrity_lock:
                self._verified_speech_caches.pop(key_sha256, None)
            if self._read_speech_cache(
                key_sha256,
                expected_master_sha256=master_sha256,
                expected_telephone_sha256=telephone_sha256,
                include_audio=False,
            ) is None:
                warning_codes = job.setdefault("warning_codes", [])
                if "speech_cache_verification_failed" not in warning_codes:
                    warning_codes.append("speech_cache_verification_failed")
        except (
            OSError,
            RuntimeError,
            ValueError,
            audio_library.AudioLibraryError,
            audio_mixer.AudioMixError,
            subprocess.TimeoutExpired,
        ):
            warning_codes = job.setdefault("warning_codes", [])
            if "speech_cache_write_failed" not in warning_codes:
                warning_codes.append("speech_cache_write_failed")

    def _normalize_music(self, content, job_id, cue_index):
        try:
            audio_mixer._read_master_wav(content)
            return content
        except audio_mixer.AudioMixError:
            pass
        if not self.ffmpeg_path:
            raise BatchProductionError(
                "music_decode_unavailable",
                "FFmpeg is required to decode the music result.",
                stage="music_decode",
            )
        try:
            with tempfile.TemporaryDirectory(
                prefix=f"music-{job_id}-{cue_index}-",
                dir=self.batch_root,
            ) as directory:
                source = Path(directory) / "source.audio"
                destination = Path(directory) / "music.wav"
                source.write_bytes(content)
                result = subprocess.run(
                    [
                        self.ffmpeg_path,
                        "-v", "error",
                        "-nostdin",
                        "-y",
                        "-threads", "1",
                        "-i", str(source),
                        "-map", "0:a:0",
                        "-vn",
                        "-threads", "1",
                        "-ac", "1",
                        "-ar", str(audio_mixer.MASTER_SAMPLE_RATE),
                        "-c:a", "pcm_s16le",
                        str(destination),
                    ],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=60,
                )
                if result.returncode != 0:
                    raise BatchProductionError(
                        "music_decode_failed",
                        "FFmpeg could not decode a complete music result.",
                        stage="music_decode",
                    )
                return destination.read_bytes()
        except BatchProductionError:
            raise
        except (OSError, subprocess.TimeoutExpired):
            raise BatchProductionError(
                "music_decode_failed",
                "FFmpeg could not decode the music result within its time limit.",
                stage="music_decode",
            ) from None

    def _telephone_derivative(self, master):
        source_clipped_fraction = audio_library.AudioLibrary._pcm16_clipped_fraction(
            master,
            "authored-master.wav",
        )
        if source_clipped_fraction is None:
            raise BatchProductionError(
                "source_audio_quality_unavailable",
                "The source recording could not be inspected for clipping.",
                stage="audio_quality",
                next_action=(
                    "Preserve the authored audio, review the preparation report, "
                    "and correct the source recording before continuing."
                ),
            )
        chosen = 0
        candidate_quality = {
            "status": "needs_review",
            "reason": "candidate_validation_failed",
        }
        candidates = []
        refinement_count = 0
        for attempt in range(3):
            try:
                technical = self.library.validate_audio_candidate(
                    master,
                    "authored-master.wav",
                    telephone_gain_db=chosen,
                    resource_bounded=True,
                )
            except (audio_library.AudioLibraryError, OSError):
                break
            quality = technical.get("quality", {})
            candidates.append((self._quality_score(quality), chosen, quality))
            if self._quality_is_acceptable(quality):
                candidate_quality = quality
                break
            candidate_quality = quality
            if attempt == 2:
                break
            try:
                peak = float(quality["peak_dbfs"])
                rms = float(quality["rms_dbfs"])
                if not math.isfinite(peak) or not math.isfinite(rms):
                    raise ValueError
                adjustment = min(-18.0 - rms, -3.0 - peak)
            except (KeyError, TypeError, ValueError):
                if quality.get("status") != "silent_or_near_silent":
                    break
                adjustment = 24.0 - chosen
            next_gain = max(-24, min(24, round(chosen + adjustment, 2)))
            if next_gain == chosen:
                break
            chosen = next_gain
            refinement_count += 1
        if candidates and not self._quality_is_acceptable(candidate_quality):
            _, chosen, candidate_quality = min(candidates, key=lambda item: item[0])

        telephone = None
        conversion_error = None
        if self.ffmpeg_path:
            try:
                with tempfile.TemporaryDirectory(
                    prefix="telephone-",
                    dir=self.batch_root,
                ) as directory:
                    source = Path(directory) / "master.wav"
                    destination = Path(directory) / "telephone.wav"
                    source.write_bytes(master)
                    command = [
                        self.ffmpeg_path,
                        "-v", "error",
                        "-nostdin",
                        "-y",
                        "-threads", "1",
                        "-i", str(source),
                        "-t", str(self.library.max_duration_seconds),
                        "-map", "0:a:0",
                        "-vn",
                        "-threads", "1",
                        "-ac", "1",
                        "-ar", "8000",
                        "-af", "highpass=f=280,lowpass=f=3400"
                        + (f",volume={chosen:.3f}dB" if chosen else ""),
                        "-c:a", "pcm_s16le",
                        str(destination),
                    ]
                    result = subprocess.run(
                        command,
                        check=False,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=30,
                    )
                    if result.returncode == 0:
                        telephone = destination.read_bytes()
                    else:
                        conversion_error = "telephone_conversion_failed"
            except (OSError, subprocess.TimeoutExpired):
                conversion_error = "telephone_conversion_failed"
        else:
            conversion_error = "ffmpeg_unavailable"
        if telephone is None:
            try:
                telephone = self._fallback_telephone(master, chosen)
            except (OSError, audio_library.AudioLibraryError, audio_mixer.AudioMixError):
                raise BatchProductionError(
                    "telephone_conversion_failed",
                    "A valid bounded telephone WAV derivative could not be created.",
                    stage="telephone_conversion",
                ) from None
        actual_quality = self._inspect_final_telephone(telephone)
        if actual_quality.get("status") == "invalid_final_derivative":
            telephone = self._fallback_telephone(master, chosen)
            actual_quality = self._inspect_final_telephone(telephone)
            conversion_error = conversion_error or "invalid_final_derivative"
        quality_status = (
            "valid"
            if (
                self._quality_is_acceptable(actual_quality)
                and conversion_error is None
                and source_clipped_fraction <= 0.001
            )
            else "needs_review"
        )
        return telephone, {
            **candidate_quality,
            **actual_quality,
            "status": quality_status,
            "source_clipped_fraction": round(source_clipped_fraction, 6),
            "telephone_gain_db": chosen,
            "gain_search_db": [-24, 24],
            "gain_refinements": refinement_count,
            "conversion": (
                "FFmpeg highpass=280,lowpass=3400,mono,8kHz,pcm_s16le,threads=1"
                if not conversion_error
                else (
                    "valid PCM fallback with 280-3400 Hz bandpass after "
                    "FFmpeg conversion failure; needs review"
                )
            ),
            **({"reason": conversion_error} if conversion_error else {}),
            **(
                {
                    "reason": "source_clipped",
                    "next_action": (
                        "Correct the clipped source recording and create a fresh "
                        "audio preparation; attenuation cannot restore lost peaks."
                    ),
                }
                if source_clipped_fraction > 0.001
                else {}
            ),
            **(
                {}
                if quality_status == "valid"
                else {
                    "reason": actual_quality.get("status", "quality_out_of_range"),
                    "next_action": (
                        "Review the recording on headphones and correct its source mix before re-exporting."
                    ),
                }
            ),
        }

    @staticmethod
    def _quality_is_acceptable(quality):
        try:
            peak = float(quality["peak_dbfs"])
            rms = float(quality["rms_dbfs"])
            clipped = float(quality["clipped_fraction"])
        except (KeyError, TypeError, ValueError):
            return False
        return (
            quality.get("status") == "valid"
            and -54.19 <= peak < -0.46
            and -66.23 <= rms < -6.23
            and clipped <= 0.001
        )

    @classmethod
    def _quality_score(cls, quality):
        try:
            peak = float(quality["peak_dbfs"])
            rms = float(quality["rms_dbfs"])
            clipped = float(quality["clipped_fraction"])
        except (KeyError, TypeError, ValueError):
            return float("inf")
        violation = (
            max(0.0, -54.19 - peak)
            + max(0.0, peak + 0.46)
            + max(0.0, -66.23 - rms)
            + max(0.0, rms + 6.23)
            + max(0.0, clipped - 0.001) * 1000
        )
        return violation + (0.0 if quality.get("status") == "valid" else 1.0)

    def _fallback_telephone(self, master, gain):
        samples = audio_mixer._read_master_wav(master)
        samples = samples[
            : round(self.library.max_duration_seconds * audio_mixer.MASTER_SAMPLE_RATE)
        ]
        scale = audio_mixer.gain_from_db(gain)
        downsampled = []
        def coefficients(cutoff_hz, highpass):
            omega = 2 * math.pi * cutoff_hz / audio_mixer.MASTER_SAMPLE_RATE
            cosine = math.cos(omega)
            alpha = math.sin(omega) / (2 * math.sqrt(0.5))
            a0 = 1 + alpha
            if highpass:
                b0 = (1 + cosine) / (2 * a0)
                b1 = -(1 + cosine) / a0
                b2 = b0
            else:
                b0 = (1 - cosine) / (2 * a0)
                b1 = (1 - cosine) / a0
                b2 = b0
            return b0, b1, b2, -2 * cosine / a0, (1 - alpha) / a0

        highpass = coefficients(280, True)
        lowpass = coefficients(3400, False)
        high_x1 = high_x2 = high_y1 = high_y2 = 0.0
        low_x1 = low_x2 = low_y1 = low_y2 = 0.0
        group_sum = 0.0
        group_count = 0
        for index, source_sample in enumerate(samples):
            sample = (
                highpass[0] * source_sample
                + highpass[1] * high_x1
                + highpass[2] * high_x2
                - highpass[3] * high_y1
                - highpass[4] * high_y2
            )
            high_x2, high_x1 = high_x1, source_sample
            high_y2, high_y1 = high_y1, sample
            filtered = (
                lowpass[0] * sample
                + lowpass[1] * low_x1
                + lowpass[2] * low_x2
                - lowpass[3] * low_y1
                - lowpass[4] * low_y2
            )
            low_x2, low_x1 = low_x1, sample
            low_y2, low_y1 = low_y1, filtered
            group_sum += filtered
            group_count += 1
            if group_count == 3 or index + 1 == len(samples):
                result = round(group_sum / group_count * scale)
                downsampled.append(max(-32768, min(32767, result)))
                group_sum = 0.0
                group_count = 0
        return _wav_8khz(downsampled)

    def _inspect_final_telephone(self, content):
        try:
            with tempfile.TemporaryDirectory(
                prefix="telephone-check-",
                dir=self.jobs_root,
            ) as directory:
                path = Path(directory) / "telephone.wav"
                path.write_bytes(content)
                with wave.open(os.fspath(path), "rb") as wav:
                    if (
                        wav.getnchannels() != 1
                        or wav.getsampwidth() != 2
                        or wav.getframerate() != 8000
                        or wav.getcomptype() != "NONE"
                        or wav.getnframes() <= 0
                        or wav.getnframes() > 8000 * self.library.max_duration_seconds
                    ):
                        raise audio_library.AudioLibraryError(
                            "The final telephone WAV has an invalid format or duration."
                        )
                return self.library._inspect_telephone(path)
        except (OSError, EOFError, wave.Error, audio_library.AudioLibraryError):
            return {
                "status": "invalid_final_derivative",
                "peak_dbfs": None,
                "rms_dbfs": None,
                "clipped_fraction": None,
            }

    def _build_package(self, job, descriptor, products):
        adventure = copy.deepcopy(descriptor["adventure"])
        speech_call_summary = job.get("speech_call_summary", {})
        if not isinstance(speech_call_summary, dict):
            speech_call_summary = {}
        files = {}
        for name, content in products["audio"].items():
            files[name] = content
        event_map = {}
        for event_id in descriptor["events"]:
            filename = f"audio/{_safe_event_filename(event_id)}.wav"
            event_map[event_id] = {
                "file": filename,
                "content_refs": (
                    adventure.get("playback_events", {})
                    .get(event_id, {})
                    .get("content_refs", [])
                ),
            }
        adventure["playback_events"] = event_map
        adventure["original_masters"] = []
        files["adventure.json"] = _canonical_json(adventure)
        source_note = {
            "source": "authored-script batch production",
            "plan_hash": job["plan_hash"],
            "event_count": len(descriptor["events"]),
            "master_format": "24 kHz mono 16-bit PCM WAV, unfiltered",
            "telephone_format": "8 kHz mono 16-bit PCM WAV",
            "quality": products["quality"],
            "provider_models": {
                model: {
                    "reuse": counts["reuse"],
                    "billable": counts["billable"],
                }
                for model, counts in descriptor["model_counts"].items()
            },
            "batching_plan_summary": {
                "planned_single_speaker_calls": descriptor.get(
                    "planned_single_speaker_calls",
                    0,
                ),
                "planned_multi_speaker_calls": descriptor.get(
                    "planned_multi_speaker_calls",
                    0,
                ),
                "requests_saved_by_batching": descriptor.get(
                    "requests_saved_by_batching",
                    0,
                ),
            },
            "speech_call_summary": copy.deepcopy(speech_call_summary),
            "tts_model_mix": {
                "flash_turns": 0,
                "flash_lite_turns": 0,
                "flash_roles": 0,
                "flash_lite_roles": 0,
                "two_speaker_batched_calls": max(
                    speech_call_summary.get("two_speaker_calls", 0),
                    len(products.get("multi_speaker_diagnostics", [])),
                ),
            },
            "voice_cast_profile": [],
            "speaking_cast_count": 0,
            "selected_reusable_phrases": copy.deepcopy(
                descriptor.get("selected_reusable_phrases", [])
            ),
            "uses_underscore_music": any(
                cue.get("cue_type") == "underscore"
                for cue in descriptor.get("music", [])
                if isinstance(cue, dict)
            ),
            "multi_speaker_diagnostics": copy.deepcopy(
                products.get("multi_speaker_diagnostics", [])
            ),
        }
        model_turn_counts = {model: 0 for model in TTS_MODELS}
        model_speakers = {model: set() for model in TTS_MODELS}
        non_operator_speakers = set()
        voice_cast_profile = set()
        production = descriptor.get("production", {})
        production = production if isinstance(production, dict) else {}
        for event_id, turns in descriptor.get("script", {}).items():
            if not isinstance(turns, list):
                continue
            for turn_index, turn in enumerate(turns):
                if not isinstance(turn, dict) or turn.get("type") == "sfx":
                    continue
                turn_key = f"{event_id}\0{turn_index}"
                model = descriptor.get("tts_models", {}).get(turn_key)
                if model not in TTS_MODELS:
                    model = self._tts_model_for_turn(turn, production)
                model_turn_counts[model] += 1
                speaker_id = turn.get("speaker_id")
                if isinstance(speaker_id, str) and speaker_id:
                    model_speakers[model].add(speaker_id)
                voice_id = turn.get("voice_id")
                role = turn.get("role")
                if (
                    role == "operator"
                    or voice_id == "Kore"
                    or not isinstance(voice_id, str)
                    or not voice_id.strip()
                ):
                    continue
                if isinstance(speaker_id, str) and speaker_id:
                    non_operator_speakers.add(speaker_id)
                voice_cast_profile.add((
                    voice_id.strip(),
                    turn.get("voice_effect", "none"),
                    model,
                ))
        source_note["tts_model_mix"].update({
            "flash_turns": model_turn_counts["gemini-3.8-flash-tts"],
            "flash_lite_turns": model_turn_counts[
                "gemini-3.8-flash-lite-tts"
            ],
            "flash_roles": len(model_speakers["gemini-3.8-flash-tts"]),
            "flash_lite_roles": len(
                model_speakers["gemini-3.8-flash-lite-tts"]
            ),
        })
        source_note["voice_cast_profile"] = [
            {
                "voice_id": voice_id,
                "voice_effect": effect,
                "tts_model": model,
            }
            for voice_id, effect, model in sorted(voice_cast_profile)
        ]
        source_note["speaking_cast_count"] = len(non_operator_speakers)
        files["sources/audio-production.json"] = _canonical_json(source_note)
        if descriptor.get("audio_script") is not None:
            files["sources/audio_script.json"] = _canonical_json(
                descriptor["audio_script"]
            )
        files["sources/production-review-report.json"] = _canonical_json({
            "schema_version": 1,
            "outcome": (
                "needs_review"
                if any(
                    item.get("status") != "valid"
                    for item in products["quality"].values()
                )
                else "ready_for_import"
            ),
            "activation_blocked": any(
                item.get("status") != "valid"
                for item in products["quality"].values()
            ),
            "quality_measurements": products["quality"],
            "mixed_cues": products.get("mix_cues", {}),
            "rendered_speaker_diagnostics": products.get(
                "rendered_speaker_diagnostics",
                {},
            ),
            "speech_call_summary": copy.deepcopy(
                job.get("speech_call_summary", {})
            ),
            "batching_plan_summary": copy.deepcopy(
                job.get("batching_plan_summary", {})
            ),
            "multi_speaker_diagnostics": copy.deepcopy(
                products.get("multi_speaker_diagnostics", [])
            ),
            "shared_assets": descriptor.get("shared_assets", []),
            "selected_reusable_phrases": descriptor.get(
                "selected_reusable_phrases",
                [],
            ),
            "expected_telephone_quality": {
                "peak_dbfs": "at least -54.19 and below -0.46",
                "rms_dbfs": "at least -66.23 and below -6.23",
                "clipped_fraction": "at most 0.001",
                "source_clipped_fraction": "at most 0.001 before conversion",
                "format": "8 kHz mono 16-bit PCM WAV",
            },
            "spoiler_policy": "No answers or authored story text included.",
        })
        manifest = {
            "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
            "files": {
                name: _sha256(content)
                for name, content in sorted(files.items())
            },
        }
        files["manifest.json"] = _canonical_json(manifest)
        destination = self.packages_root / f"{job['job_id']}.zip"
        temporary = self.packages_root / f".{job['job_id']}.pending.zip"
        try:
            with zipfile.ZipFile(
                temporary,
                "w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=6,
            ) as archive:
                for name, content in sorted(files.items()):
                    info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o100600 << 16
                    archive.writestr(info, content)
            with temporary.open("r+b") as archive_file:
                archive_file.flush()
                os.fsync(archive_file.fileno())
            _atomic_replace(temporary, destination)
            self._invalidate_job_list_cache()
        except (OSError, zipfile.BadZipFile):
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
            raise BatchProductionError(
                "package_write_failed",
                "The prepared package could not be written atomically.",
                stage="package_write",
            ) from None
        return destination

    def _import_package(self, package_path):
        store = self.store
        if store is None:
            raise BatchProductionError(
                "prepared_store_unavailable",
                "The existing prepared-adventure import service is unavailable.",
                stage="package_import",
            )
        results = store.import_packages([package_path])
        if not results:
            return {"playback_readiness": "not_ready"}
        result = results[0]
        return result

    @staticmethod
    def _import_summary(import_result):
        validation = import_result.get("validation_status")
        readiness = import_result.get("playback_readiness")
        if validation == "ready" and readiness == "ready":
            return None
        if validation == "needs_review" or readiness == "needs_review":
            return (
                    "Package import needs review before this revision can be made "
                    "available. Review the Package Import Report."
            )
        failed_condition = import_result.get("failed_condition")
        if isinstance(failed_condition, dict):
            code = failed_condition.get("code")
            stage = failed_condition.get("stage")
            if (
                not isinstance(code, str)
                or re.fullmatch(r"[a-z0-9_]{1,80}", code) is None
            ):
                    code = "validation_failed"
            reason = code.replace("_", " ")
            if isinstance(stage, str) and re.fullmatch(r"[a-z0-9_]{1,80}", stage):
                    return (
                        f"Package import failed during {stage.replace('_', ' ')}: "
                        f"{reason}. Review the Package Import Report."
                    )
            return (
                    f"Package import failed: {reason}. "
                    "Review the Package Import Report."
            )
        return (
            "Package import did not produce a ready package. "
            "Review the Package Import Report for validation details."
        )

    def _write_import_report(self, job, import_result):
        report_path = self.reports_root / f"import-{job['job_id']}.txt"
        prepared_adventures.support_report(
            [import_result],
            report_path,
            operation="batch package import",
        )
        job.setdefault("paths", {})["import_report"] = str(report_path)

    def _record_import_failure(
        self,
        job,
        code,
        stage,
        *,
        error_type=None,
    ):
        safe_code = (
            code
            if isinstance(code, str)
            and re.fullmatch(r"[a-z0-9_]{1,80}", code)
            else "package_import_failed"
        )
        safe_stage = (
            stage
            if isinstance(stage, str)
            and re.fullmatch(r"[a-z0-9_]{1,80}", stage)
            else "package_import"
        )
        import_result = {
            "package_index": 1,
            "package_id": "unknown",
            "import_operation_status": "failed",
            "validation_status": "failed",
            "publication_status": "not_published",
            "playback_readiness": "not_ready",
            "failed_condition": {
                "code": safe_code,
                "stage": safe_stage,
                "expected": "the prepared package imports successfully",
                "actual": error_type or "the package import failed",
            },
            "existing_content_preserved": True,
            "retry_possible": True,
            "next_action": (
                "Review the Package Import Report and correct the local import "
                "or storage issue before retrying."
            ),
        }
        job.setdefault("paths", {})["import_status"] = "not_ready"
        job["import_status"] = "not_ready"
        job["import_summary"] = self._import_summary(import_result)
        try:
            self._write_import_report(job, import_result)
        except OSError as report_error:
            job.setdefault("failures", []).append({
                "code": "import_report_write_failed",
                "stage": "package_import_report",
                "error_type": type(report_error).__name__,
                "retry_possible": False,
            })

    def _next_package_revision(self, adventure_id, attempted_revision):
        if (
            self.store is None
            or not isinstance(adventure_id, str)
            or type(attempted_revision) is not int
            or attempted_revision < 1
        ):
            raise BatchProductionError(
                "package_revision_unavailable",
                "The conflicting package revision could not be resolved safely.",
                stage="package_import",
            )
        try:
            record = self.store._read_registry()["adventures"].get(adventure_id)
            revisions = record.get("revisions") if isinstance(record, dict) else None
            if not isinstance(revisions, dict) or str(attempted_revision) not in revisions:
                raise ValueError
            known_revisions = [int(value) for value in revisions]
            if any(
                revision < 1 or str(revision) not in revisions
                for revision in known_revisions
            ):
                raise ValueError
        except (OSError, KeyError, TypeError, ValueError):
            raise BatchProductionError(
                "package_revision_unavailable",
                "The existing adventure revisions could not be read safely after a package conflict.",
                stage="package_import",
            ) from None
        return max(known_revisions) + 1

    def _write_report(self, job, descriptor):
        if job.get("status") in {"completed", "needs_review"}:
            job.setdefault("finished_at", time.time())
        elif job.get("status") in {
            "failed",
            "billing_uncertain",
            "cancelled",
            "paused",
        }:
            job.setdefault("stopped_at", time.time())
        failures = job.get("failures", [])
        speech_summary = job.get("speech_call_summary")
        if not isinstance(speech_summary, dict):
            speech_summary = {}
        batching_summary = job.get("batching_plan_summary")
        if not isinstance(batching_summary, dict):
            batching_summary = {}
        multi_speaker_diagnostics = job.get("multi_speaker_diagnostics")
        if not isinstance(multi_speaker_diagnostics, list):
            multi_speaker_diagnostics = []
        request_timing_diagnostics = job.get(
            "provider_request_diagnostics"
        )
        if not isinstance(request_timing_diagnostics, list):
            request_timing_diagnostics = []
        continuation_timestamps = job.get("continuation_timestamps")
        if not isinstance(continuation_timestamps, list):
            continuation_timestamps = []
        timing_lines = []
        for item in request_timing_diagnostics:
            if not isinstance(item, dict):
                continue
            item_kind = (
                item.get("item_kind")
                if isinstance(item.get("item_kind"), str)
                and item.get("item_kind") in {"speech", "music"}
                else "audio"
            )
            model_value = item.get("model")
            model = (
                model_value
                if isinstance(model_value, str)
                and model_value in TTS_MODELS | LYRIA_MODELS
                else "unknown"
            )
            connect_at = _format_utc_timestamp(
                item.get("connect_attempted_at")
            )
            sent_at = _format_utc_timestamp(item.get("request_sent_at"))
            failed_at = _format_utc_timestamp(item.get("failed_at"))
            interrupted_at = _format_utc_timestamp(
                item.get("interruption_detected_at")
            )
            row = (
                f"  {item_kind} ({model}): connect attempted at UTC "
                f"{connect_at}; "
                + (
                    f"request sent at UTC {sent_at}"
                    if sent_at != "unavailable"
                    else "no request bytes sent"
                )
            )
            if item.get("failure_stage") == "interrupted":
                row += (
                    "; exact failure time unavailable after abrupt worker "
                    f"stop; interruption detected at UTC {interrupted_at}"
                )
            else:
                row += f"; failed at UTC {failed_at}"
            elapsed = item.get("elapsed_seconds")
            if (
                isinstance(elapsed, (int, float))
                and not isinstance(elapsed, bool)
                and math.isfinite(elapsed)
                and elapsed >= 0
            ):
                if item.get("failure_stage") == "interrupted":
                    row += (
                        f"; elapsed through recovery was {elapsed:.1f}s "
                        f"from {item.get('elapsed_basis', 'connect')}"
                    )
                elif item.get("failure_stage") == "post_send":
                    if item.get("error_code") == "billing_uncertain_timeout":
                        wait_detail = "before read timeout"
                    else:
                        wait_detail = (
                            "before provider response failure "
                            f"({item.get('error_code', 'provider_error')})"
                        )
                    row += f"; waited {elapsed:.1f}s after send {wait_detail}"
                else:
                    if item.get("error_code") == "provider_connect_timeout":
                        row += (
                            f"; connect timed out after {elapsed:.1f}s before send"
                        )
                    else:
                        row += f"; connect failed after {elapsed:.1f}s before send"
            timing_lines.append(row)
        lines = [
            f"Outcome: {str(job.get('outcome') or job.get('status')).upper()}",
            f"Job: {job['job_id']}",
            f"Status: {job.get('status')}",
            f"Stage: {job.get('stage')}",
            f"Job started at UTC: {_format_utc_timestamp(job.get('started_at'))}",
            *(
                f"Job {item.get('kind')} at UTC: "
                f"{_format_utc_timestamp(item.get('at'))}"
                for item in continuation_timestamps
                if isinstance(item, dict)
                and item.get("kind") in {"continued", "resumed"}
            ),
            *(
                [f"Job finished at UTC: {_format_utc_timestamp(job.get('finished_at'))}"]
                if job.get("finished_at") is not None
                else []
            ),
            *(
                [f"Job stopped at UTC: {_format_utc_timestamp(job.get('stopped_at'))}"]
                if job.get("stopped_at") is not None
                else []
            ),
            f"Plan SHA-256: {job.get('plan_hash')}",
            f"Playback events: {job.get('event_count', 0)}",
            f"Provider requests planned: {job.get('request_count', 0)}",
            f"Provider request attempts started: {job.get('requests_started', 0)}",
            (
                "Provider requests counted against approved limit: "
                f"{job.get('requests_counted', job.get('requests_started', 0))}"
            ),
            f"HTTP 429 rate-limit rejections: {job.get('rate_limit_rejections', 0)}",
            "Provider request timing diagnostics (UTC; no prompts or dialogue):",
            *(timing_lines or ["  none recorded"]),
            f"Provider mode: {job.get('mode')}",
            "Provider calls: " + (
                "0 (offline mode)"
                if job.get("mode") in {"mock", "offline-assets", "plan"}
                else "only explicitly approved requests"
            ),
            "Audio quality measurements (expected peak -54.19 to below -0.46 dBFS; "
            "RMS -66.23 to -6.23 dBFS; derivative and source clipping <=0.001):",
            *(
                f"  {event_id}: status={item.get('status')}; "
                f"peak_dbfs={item.get('peak_dbfs', 'not measured')}; "
                f"rms_dbfs={item.get('rms_dbfs', 'not measured')}; "
                f"clipped_fraction={item.get('clipped_fraction', 'not measured')}; "
                f"source_clipped_fraction={item.get('source_clipped_fraction', 'not measured')}; "
                f"telephone_gain_db={item.get('telephone_gain_db', 'not selected')}"
                for event_id, item in sorted(job.get("quality_summary", {}).items())
            ),
            "Model counts: " + ", ".join(
                f"{model} reuse={counts['reuse']} billable={counts['billable']}"
                for model, counts in sorted(descriptor.get("model_counts", {}).items())
            ),
            "Speech call summary: " + (
                "single-speaker="
                f"{speech_summary.get('single_speaker_calls', 0)}; "
                "two-speaker="
                f"{speech_summary.get('two_speaker_calls', 0)}; "
                "requests saved by batching="
                f"{speech_summary.get('requests_saved_by_batching', 0)}"
            ),
            "Batching plan: " + (
                "single-speaker="
                f"{batching_summary.get('planned_single_speaker_calls', descriptor.get('planned_single_speaker_calls', 0))}; "
                "two-speaker="
                f"{batching_summary.get('planned_multi_speaker_calls', descriptor.get('planned_multi_speaker_calls', 0))}; "
                "requests saved="
                f"{batching_summary.get('requests_saved_by_batching', descriptor.get('requests_saved_by_batching', 0))}"
            ),
            "Multi-speaker clip diagnostics:",
            *(
                f"  event={item.get('event_id')}; turns={item.get('turn_count')}; "
                f"tts_model={item.get('model')}; voice_effect={item.get('voice_effect')}; "
                f"duration={item.get('actual_duration_seconds', 'not measured')}s; "
                f"expected={item.get('expected_duration_seconds', 'not measured')}s; "
                f"duration_check={item.get('duration_status', 'not measured')}; "
                "speakers="
                + ", ".join(
                    f"{speaker.get('speaker_id')} voice={speaker.get('voice_id')} "
                    f"model={speaker.get('tts_model')} effect={speaker.get('voice_effect')}"
                    for speaker in item.get("speakers", [])
                    if isinstance(speaker, dict)
                )
                for item in multi_speaker_diagnostics
                if isinstance(item, dict)
            ),
            f"Known Lyria estimate: ${descriptor.get('estimated_cost_usd', {}).get('known_lyria_usd', 0):.2f}",
            (
                "Estimated total: unavailable."
                if descriptor.get("estimated_cost_usd", {}).get("total_usd") is None
                else (
                    "Estimated total: $"
                    f"{descriptor['estimated_cost_usd']['total_usd']:.4f}."
                )
            ),
            f"Recovered work: {len(job.get('items', {}))} cached item(s)",
            "Warnings: " + (
                ", ".join(sorted(set(job.get("warning_codes", []))))
                if job.get("warning_codes")
                else "none"
            ),
            "Puzzle answers and authored story text: excluded.",
            "Initial state: false",
            "Failure codes: " + (
                ", ".join(
                    f"{item.get('stage')}:{item.get('code')}"
                    + (
                        f" (HTTP {item['provider_http_status']})"
                        if type(item.get("provider_http_status")) is int
                        else ""
                    )
                    + (
                        f" ({item['error_type']})"
                        if isinstance(item.get("error_type"), str)
                        else ""
                    )
                    + (
                        f" (errno={item['errno']})"
                        if type(item.get("errno")) is int
                        else ""
                    )
                    + (
                        f" (WinError {item['winerror']})"
                        if type(item.get("winerror")) is int
                        else ""
                    )
                    + (
                        f": {item['message']}"
                        if isinstance(item.get("message"), str)
                        else ""
                    )
                    for item in failures
                )
                if failures else "none"
            ),
            f"Next action: {job.get('next_action') or 'Review the local result.'}",
            "",
        ]
        if (
            job.get("status")
            in {"billing_uncertain", "failed", "permanent_failure", "paused"}
            and isinstance(job.get("stop_reason_title"), str)
        ):
            lines.extend([
                f"Why production stopped: {job['stop_reason_title']}",
                (
                    f"Details: {job['stop_reason_detail']}"
                    if isinstance(job.get("stop_reason_detail"), str)
                    else "Details: unavailable."
                ),
                (
                    f"Interrupted item: {job['interrupted_item_label']}"
                    if isinstance(job.get("interrupted_item_label"), str)
                    else "Interrupted item: unavailable."
                ),
                (
                    "The request may have been billed."
                    if job.get("billing_may_have_occurred") is True
                    else "The request is not expected to have been billed."
                ),
                "",
            ])
        revision_resolution = job.get("package_revision_resolution")
        if isinstance(revision_resolution, dict):
            lines.append(
                "Package revision conflict resolution: "
                f"source revision {revision_resolution.get('attempted_revision')} "
                f"was preserved; production output used revision "
                f"{revision_resolution.get('assigned_revision')} "
                f"({revision_resolution.get('status')})."
            )
            if revision_resolution.get("failure_code"):
                lines.append(
                    "Package revision recovery failure code: "
                    f"{revision_resolution['failure_code']}"
                )
        _atomic_write(
            self.reports_root / f"{job['job_id']}.txt",
            "\n".join(lines).encode("utf-8"),
        )
        job.setdefault("paths", {})["report"] = str(
            self.reports_root / f"{job['job_id']}.txt"
        )
        job["report_available"] = True
        self._save_job(job)

    def _write_plan_report(self, plan):
        lines = [
            "Outcome: PLAN READY",
            f"Plan SHA-256: {plan['plan_hash']}",
            f"Playback events: {plan['event_count']}",
            f"Provider requests planned: {plan['request_count']}",
            "Network requests made: 0",
            "Puzzle answers and authored story text: excluded.",
            "Initial state: false",
            "Model counts: " + ", ".join(
                f"{model} reuse={counts['reuse']} billable={counts['billable']}"
                for model, counts in sorted(plan["model_counts"].items())
            ),
            f"Known Lyria estimate: ${plan['estimated_cost_usd']['known_lyria_usd']:.2f}",
            (
                "TTS estimate: unavailable for the selected lite model."
                if plan["estimated_cost_usd"]["estimated_tts_usd"] is None
                else (
                    "Estimated TTS cost: $"
                    f"{plan['estimated_cost_usd']['estimated_tts_usd']:.4f} "
                    "(approximate token counts; provider usage may differ)."
                )
            ),
            (
                "Total estimate: unavailable."
                if plan["estimated_cost_usd"]["total_usd"] is None
                else f"Estimated total: ${plan['estimated_cost_usd']['total_usd']:.4f}."
            ),
            "Warnings: " + (
                ", ".join(sorted(set(plan["warnings"])))
                if plan.get("warnings") else "none"
            ),
            "",
        ]
        _atomic_write(
            self.reports_root / f"plan-{plan['plan_hash']}.txt",
            "\n".join(lines).encode("utf-8"),
        )

    def _write_preparation_failure(
        self,
        code,
        stage,
        reason=None,
        *,
        details=None,
        next_action=None,
    ):
        details = details if isinstance(details, dict) else {}
        lines = [
            "Outcome: PLAN FAILED",
            f"Stage: {stage}",
            f"Failure code: {code}",
            *([f"Reason: {reason}"] if reason else []),
            *(
                [f"Field: {details['field']}"]
                if isinstance(details.get("field"), str)
                else []
            ),
            *(
                [f"Event ID: {details['event_id']}"]
                if isinstance(details.get("event_id"), str)
                else []
            ),
            *(
                [f"Expected: {details['expected']}"]
                if isinstance(details.get("expected"), str)
                else []
            ),
            *(
                [f"Actual: {details['actual']}"]
                if isinstance(details.get("actual"), str)
                else []
            ),
            "Puzzle answers and authored story text: excluded.",
            (
                "What to do next: "
                f"{next_action or 'Correct the identified source or review field and create a new plan.'}"
            ),
            "",
        ]
        report_id = uuid.uuid4().hex
        _atomic_write(
            self.reports_root / f"plan-failure-{report_id}.txt",
            "\n".join(lines).encode("utf-8"),
        )


def _safe_event_filename(event_id):
    return event_id.replace(":", "-")


def re_full_job_id(value):
    import re

    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value) is not None


__all__ = [
    "BatchProducer",
    "BatchProductionError",
    "MIN_FREE_DISK_BYTES",
    "SFX_ANCHORS",
]
