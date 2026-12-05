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
PUZZLE_SAFE_ASSET_MARKERS = frozenset({
    "procedural_single_event",
    "owner_approved_single_event",
})


class SoundPuzzleError(ValueError):
    """A sound puzzle specification or required sound asset is invalid."""


def puzzle_asset_safety(asset):
    """Return the explicit single-event approval marker from either catalogue shape."""
    if not isinstance(asset, dict):
        return None
    safety = asset.get("puzzle_safety")
    if safety is None:
        metadata = asset.get("asset_metadata")
        if isinstance(metadata, dict):
            safety = metadata.get("puzzle_safety")
    return safety if safety in PUZZLE_SAFE_ASSET_MARKERS else None


def is_puzzle_safe_asset(asset):
    return (
        isinstance(asset, dict)
        and asset.get("enabled") is True
        and asset.get("category") == "puzzle_sound"
        and puzzle_asset_safety(asset) is not None
    )


def _validate_countable_specification(specification, exact_group_count=None):
    if not isinstance(specification, dict) or set(specification) != {
        "asset_id",
        "groups",
        "spoken_recovery",
    }:
        raise SoundPuzzleError("The countable audio clue has invalid fields.")
    asset_id = specification.get("asset_id")
    groups = specification.get("groups")
    recovery = specification.get("spoken_recovery")
    if not isinstance(asset_id, str) or not ASSET_ID_PATTERN.fullmatch(asset_id):
        raise SoundPuzzleError("The countable audio asset identifier is invalid.")
    if (
        not isinstance(groups, list)
        or not 1 <= len(groups) <= 4
        or (
            exact_group_count is not None
            and len(groups) != exact_group_count
        )
        or any(
            type(count) is not int or not 1 <= count <= MAX_COUNT_PER_GROUP
            for count in groups
        )
    ):
        raise SoundPuzzleError(
            "Countable audio evidence must contain one to four groups of one to nine sounds."
        )
    if (
        not isinstance(recovery, str)
        or not recovery.strip()
        or len(recovery) > 500
        or any(ord(char) < 32 and char not in "\t\n\r" for char in recovery)
    ):
        raise SoundPuzzleError("The spoken audio recovery is invalid.")
    return {
        "asset_id": asset_id,
        "groups": list(groups),
        "spoken_recovery": recovery.strip(),
    }


def validate_sound_puzzle(
    specification, answer, reserved_codes=(), used_answers=()
):
    validated = _validate_countable_specification(
        specification, exact_group_count=4
    )
    asset_id = validated["asset_id"]
    groups = validated["groups"]
    recovery = validated["spoken_recovery"]
    if not isinstance(answer, str) or not re.fullmatch(r"\d{4}", answer):
        raise SoundPuzzleError("The sound puzzle answer is not a four-digit string.")
    if answer != "".join(str(count) for count in groups):
        raise SoundPuzzleError("The four sound-group counts do not match the answer.")
    if answer in set(reserved_codes) or answer in set(used_answers):
        raise SoundPuzzleError("The sound puzzle answer is reserved or already in use.")
    return {
        "asset_id": asset_id,
        "groups": groups,
        "spoken_recovery": recovery,
    }


def validate_countable_audio_clue(specification):
    """Validate one to four count groups used as part of a larger puzzle."""
    return _validate_countable_specification(specification)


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
    require_puzzle_safety=False,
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
    if (
        require_puzzle_safety
        and pinned_snapshot is None
        and not is_puzzle_safe_asset(asset)
    ):
        raise SoundPuzzleError(
            "The essential countable sound asset is not approved as a single event."
        )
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


def prepare_countable_audio_clue(
    specification,
    library,
    theme_id,
    character_ids=(),
    interpretation_id=None,
    pinned_snapshot=None,
    require_puzzle_safety=True,
):
    """Pin audio evidence that contributes to, but does not encode, the answer."""
    validated = validate_countable_audio_clue(specification)
    asset = library.get_asset(validated["asset_id"])
    if (
        not asset
        or asset.get("category") != "puzzle_sound"
        or (pinned_snapshot is None and asset.get("enabled") is not True)
    ):
        raise SoundPuzzleError("The countable audio asset is unavailable.")
    if (
        require_puzzle_safety
        and pinned_snapshot is None
        and not is_puzzle_safe_asset(asset)
    ):
        raise SoundPuzzleError(
            "The countable audio asset is not approved as a single event."
        )
    if pinned_snapshot is not None:
        if pinned_snapshot.get("asset_id") != validated["asset_id"]:
            raise SoundPuzzleError("The pinned sound asset does not match the clue.")
        snapshot = pinned_snapshot
    else:
        snapshot = library.snapshot_asset(
            validated["asset_id"],
            theme_id,
            character_ids=character_ids,
            interpretation_id=interpretation_id,
        )
    if not snapshot:
        raise SoundPuzzleError("The countable audio asset is not eligible for this story.")
    try:
        telephone_wav = library.read_snapshot(snapshot)
    except AudioLibraryError as error:
        raise SoundPuzzleError("The countable audio asset is unavailable.") from error
    sequence = build_count_sequence(telephone_wav, validated["groups"])
    return {
        "specification": validated,
        "asset_snapshot": snapshot,
        "sequence_sha256": sequence["sha256"],
        "duration_seconds": sequence["duration_seconds"],
        "events": sequence["events"],
        "pcm_s16le_mono_8khz": sequence["pcm_s16le_mono_8khz"],
    }


def _validate_single_sound_event(samples, sample_rate):
    """Reject assets containing multiple separated events before repetition."""
    if not samples:
        raise SoundPuzzleError("The puzzle sound is silent and cannot be counted.")
    window_frames = max(1, sample_rate // 100)
    peak = max(abs(sample) for sample in samples)
    threshold = max(32.0, peak * 0.04)
    active = []
    for start in range(0, len(samples), window_frames):
        block = samples[start:start + window_frames]
        rms = math.sqrt(sum(sample * sample for sample in block) / len(block))
        active.append(rms >= threshold)

    # Brief gaps in a decaying sound are part of the same event; longer silence
    # separates independently countable events.
    maximum_internal_gap = 5
    index = 0
    while index < len(active):
        if active[index]:
            index += 1
            continue
        gap_start = index
        while index < len(active) and not active[index]:
            index += 1
        if (
            gap_start > 0
            and index < len(active)
            and index - gap_start <= maximum_internal_gap
        ):
            active[gap_start:index] = [True] * (index - gap_start)

    regions = []
    index = 0
    while index < len(active):
        if not active[index]:
            index += 1
            continue
        start = index
        while index < len(active) and active[index]:
            index += 1
        if index - start >= 2:
            regions.append((start, index))
    if len(regions) != 1:
        raise SoundPuzzleError(
            "A countable asset must contain exactly one sound event."
        )


def build_count_sequence(telephone_wav, groups, gain_db=-6.0):
    """Repeat one validated telephone asset with fixed, clearly separated group gaps."""
    if (
        not isinstance(groups, list)
        or not 1 <= len(groups) <= 4
        or any(type(count) is not int or not 1 <= count <= MAX_COUNT_PER_GROUP for count in groups)
    ):
        raise SoundPuzzleError("A count sequence must contain one to four groups of one to nine sounds.")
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
    _validate_single_sound_event(sound_samples, SAMPLE_RATE)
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


def answer_blind_sequence_summary(
    sequence, asset_description=None, spoken_recovery=None
):
    """Return only the audible grouped-count representation, never an answer field."""
    groups = sequence.get("groups") if isinstance(sequence, dict) else None
    if (
        not isinstance(groups, list)
        or not 1 <= len(groups) <= 4
        or any(type(value) is not int or not 1 <= value <= MAX_COUNT_PER_GROUP for value in groups)
    ):
        raise SoundPuzzleError("The answer-blind sequence summary is invalid.")
    if asset_description is not None and (
        not isinstance(asset_description, str)
        or not asset_description.strip()
        or len(asset_description) > 500
    ):
        raise SoundPuzzleError("The audible sound description is invalid.")
    summary = {
        "audible_evidence": (
            "One identical, countable sound repeated in "
            f"{len(groups)} clearly separated group"
            f"{'' if len(groups) == 1 else 's'}. "
            "Each event is clearly separated; ordinary event gaps are "
            f"{HIT_GAP_SECONDS:g} seconds and group boundaries use a "
            f"{GROUP_GAP_SECONDS:g}-second pause. All groups contain at least "
            "one event; silence is not a zero group."
        ),
        "sound_type": (
            asset_description.strip()
            if isinstance(asset_description, str) and asset_description.strip()
            else "One repeated, locally validated single sound event."
        ),
        "audible_group_counts": list(groups),
        "groups_in_order": [
            {"group": index, "event_count": count}
            for index, count in enumerate(groups, start=1)
        ],
        "event_gap_seconds": HIT_GAP_SECONDS,
        "group_gap_seconds": GROUP_GAP_SECONDS,
        "text_review_limit": (
            "These scheduled counts establish logical evidence only. They do "
            "not establish human audibility, sound recognition, or listening "
            "difficulty; assess those only after listening to the rendered audio."
        ),
    }
    if asset_description is not None:
        summary["sound_description"] = asset_description.strip()
    if spoken_recovery is not None:
        if (
            not isinstance(spoken_recovery, str)
            or not spoken_recovery.strip()
            or len(spoken_recovery) > 500
        ):
            raise SoundPuzzleError("The spoken audio recovery is invalid.")
        summary["spoken_recovery"] = spoken_recovery.strip()
        summary["spoken_recovery_availability"] = (
            "Used only when the scheduled recording cannot be played; it is "
            "not additional evidence in the ordinary successful audio path."
        )
    return summary


__all__ = [
    "COUNT_SEQUENCE_SCHEMA_VERSION",
    "GROUP_GAP_SECONDS",
    "HIT_GAP_SECONDS",
    "PUZZLE_SAFE_ASSET_MARKERS",
    "SoundPuzzleError",
    "answer_blind_sequence_summary",
    "build_count_sequence",
    "is_puzzle_safe_asset",
    "prepare_countable_audio_clue",
    "prepare_required_sound_puzzle",
    "puzzle_asset_safety",
    "validate_countable_audio_clue",
    "validate_sound_puzzle",
]
