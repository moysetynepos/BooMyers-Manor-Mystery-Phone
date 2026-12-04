"""Deterministic, count-based audio evidence for optional sound puzzles."""

import hashlib
import io
import math
import re
import struct
import wave

if __package__:
    from .audio_library import ASSET_ID_PATTERN, AudioLibraryError
    from .audio_mixer import SAMPLE_RATE, gain_from_db
else:
    from audio_library import ASSET_ID_PATTERN, AudioLibraryError
    from audio_mixer import SAMPLE_RATE, gain_from_db


COUNT_SEQUENCE_SCHEMA_VERSION = 1
HIT_GAP_SECONDS = 0.42
GROUP_GAP_SECONDS = 1.35
MAX_COUNT_PER_GROUP = 9


class SoundPuzzleError(ValueError):
    """A sound puzzle specification or required sound asset is invalid."""


def validate_sound_puzzle(
    specification, answer, reserved_codes=(), used_answers=()
):
    if not isinstance(specification, dict) or set(specification) != {
        "asset_id",
        "groups",
        "spoken_recovery",
    }:
        raise SoundPuzzleError("The sound puzzle specification has invalid fields.")
    asset_id = specification.get("asset_id")
    groups = specification.get("groups")
    recovery = specification.get("spoken_recovery")
    if not isinstance(asset_id, str) or not ASSET_ID_PATTERN.fullmatch(asset_id):
        raise SoundPuzzleError("The sound puzzle asset identifier is invalid.")
    if (
        not isinstance(groups, list)
        or len(groups) != 4
        or any(type(count) is not int or not 1 <= count <= MAX_COUNT_PER_GROUP for count in groups)
    ):
        raise SoundPuzzleError("A count sequence must contain exactly four groups of one to nine sounds.")
    if not isinstance(answer, str) or not re.fullmatch(r"\d{4}", answer):
        raise SoundPuzzleError("The sound puzzle answer is not a four-digit string.")
    if answer != "".join(str(count) for count in groups):
        raise SoundPuzzleError("The four sound-group counts do not match the answer.")
    if answer in set(reserved_codes) or answer in set(used_answers):
        raise SoundPuzzleError("The sound puzzle answer is reserved or already in use.")
    if (
        not isinstance(recovery, str)
        or not recovery.strip()
        or len(recovery) > 500
        or any(ord(char) < 32 and char not in "\t\n\r" for char in recovery)
    ):
        raise SoundPuzzleError("The spoken sound recovery is invalid.")
    return {
        "asset_id": asset_id,
        "groups": list(groups),
        "spoken_recovery": recovery.strip(),
    }


def prepare_required_sound_puzzle(
    specification,
    answer,
    library,
    theme_id,
    character_ids=(),
    interpretation_id=None,
    reserved_codes=(),
    used_answers=(),
    pinned_snapshot=None,
):
    """Pin and validate an essential countable asset for a prepared story stage."""
    validated = validate_sound_puzzle(
        specification,
        answer,
        reserved_codes=reserved_codes,
        used_answers=used_answers,
    )
    asset = library.get_asset(validated["asset_id"])
    if (
        not asset
        or asset["category"] != "puzzle_sound"
        or (pinned_snapshot is None and not asset["enabled"])
    ):
        raise SoundPuzzleError("The essential countable sound asset is unavailable.")
    if pinned_snapshot is not None:
        if pinned_snapshot.get("asset_id") != validated["asset_id"]:
            raise SoundPuzzleError("The pinned sound asset does not match the puzzle.")
        snapshot = pinned_snapshot
    else:
        snapshot = library.snapshot_asset(
            validated["asset_id"],
            theme_id,
            character_ids=character_ids,
            interpretation_id=interpretation_id,
        )
    if not snapshot:
        raise SoundPuzzleError("The essential sound asset is not eligible for this story.")
    try:
        telephone_wav = library.read_snapshot(snapshot)
    except AudioLibraryError as error:
        raise SoundPuzzleError("The essential sound asset is unavailable.") from error
    sequence = build_count_sequence(telephone_wav, validated["groups"])
    return {
        "specification": validated,
        "asset_snapshot": snapshot,
        "sequence_sha256": sequence["sha256"],
        "duration_seconds": sequence["duration_seconds"],
        "events": sequence["events"],
        "pcm_s16le_mono_8khz": sequence["pcm_s16le_mono_8khz"],
    }


def build_count_sequence(telephone_wav, groups, gain_db=-6.0):
    """Repeat one validated telephone asset with fixed, clearly separated group gaps."""
    if (
        not isinstance(groups, list)
        or len(groups) != 4
        or any(type(count) is not int or not 1 <= count <= MAX_COUNT_PER_GROUP for count in groups)
    ):
        raise SoundPuzzleError("A count sequence must contain exactly four groups of one to nine sounds.")
    try:
        with wave.open(io.BytesIO(telephone_wav), "rb") as wav_file:
            if (
                wav_file.getnchannels() != 1
                or wav_file.getsampwidth() != 2
                or wav_file.getframerate() != SAMPLE_RATE
                or wav_file.getcomptype() != "NONE"
                or wav_file.getnframes() <= 0
                or wav_file.getnframes() > SAMPLE_RATE * 5
            ):
                raise SoundPuzzleError("The puzzle sound is not a short telephone-compatible recording.")
            sound = wav_file.readframes(wav_file.getnframes())
    except (OSError, EOFError, wave.Error) as error:
        raise SoundPuzzleError("The puzzle sound recording is invalid.") from error
    if len(sound) % 2:
        raise SoundPuzzleError("The puzzle sound contains incomplete PCM samples.")

    sound_samples = struct.unpack(f"<{len(sound) // 2}h", sound)
    if not any(sound_samples):
        raise SoundPuzzleError("The puzzle sound is silent and cannot be counted.")
    if isinstance(gain_db, bool) or not isinstance(gain_db, (int, float)):
        raise SoundPuzzleError("The puzzle sound level is invalid.")
    gain_db = float(gain_db)
    if not math.isfinite(gain_db):
        raise SoundPuzzleError("The puzzle sound level is invalid.")
    gain = gain_from_db(max(-18.0, min(0.0, gain_db)))
    sound = struct.pack(
        f"<{len(sound_samples)}h",
        *(max(-32768, min(32767, int(sample * gain))) for sample in sound_samples),
    )
    hit_gap = bytes(round(HIT_GAP_SECONDS * SAMPLE_RATE) * 2)
    group_gap = bytes(round(GROUP_GAP_SECONDS * SAMPLE_RATE) * 2)
    output = bytearray()
    events = []
    for group_index, count in enumerate(groups, start=1):
        for event_index in range(1, count + 1):
            start_frame = len(output) // 2
            output.extend(sound)
            events.append({
                "group": group_index,
                "event": event_index,
                "start_frame": start_frame,
                "frame_count": len(sound_samples),
            })
            if event_index < count:
                output.extend(hit_gap)
        if group_index < len(groups):
            output.extend(group_gap)
    sequence = bytes(output)
    return {
        "schema_version": COUNT_SEQUENCE_SCHEMA_VERSION,
        "groups": list(groups),
        "pcm_s16le_mono_8khz": sequence,
        "events": events,
        "sha256": hashlib.sha256(sequence).hexdigest(),
        "duration_seconds": round(len(sequence) / (SAMPLE_RATE * 2), 3),
    }


def answer_blind_sequence_summary(sequence):
    """Return only the audible grouped-count representation, never an answer field."""
    groups = sequence.get("groups") if isinstance(sequence, dict) else None
    if (
        not isinstance(groups, list)
        or len(groups) != 4
        or any(type(value) is not int or not 1 <= value <= MAX_COUNT_PER_GROUP for value in groups)
    ):
        raise SoundPuzzleError("The answer-blind sequence summary is invalid.")
    return {
        "audible_evidence": (
            "One identical, countable sound repeated in four groups. "
            "Each event is clearly separated; group boundaries use a longer pause."
        ),
        "audible_group_counts": list(groups),
        "event_gap_seconds": HIT_GAP_SECONDS,
        "group_gap_seconds": GROUP_GAP_SECONDS,
    }


__all__ = [
    "COUNT_SEQUENCE_SCHEMA_VERSION",
    "GROUP_GAP_SECONDS",
    "HIT_GAP_SECONDS",
    "SoundPuzzleError",
    "answer_blind_sequence_summary",
    "build_count_sequence",
    "prepare_required_sound_puzzle",
    "validate_sound_puzzle",
]
