"""Persistent, provider-independent audio asset catalogue."""

import hashlib
import copy
import errno
from functools import lru_cache
import io
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import wave
import zipfile

if __package__:
    from . import audio_collections, creative_resources
else:
    import audio_collections
    import creative_resources


OFFLINE_FOLEY_VARIANTS = audio_collections.OFFLINE_FOLEY_VARIANTS
OFFLINE_FOLEY_BY_ID = {
    variant["id"]: variant for variant in OFFLINE_FOLEY_VARIANTS
}
_OFFLINE_STARTER_VARIANTS = {
    "shared.bell.clear": "core_foley.sfx.brass_counter_bell",
    "shared.clock.chime": "core_foley.sfx.grandfather_clock_chime",
    "shared.footsteps.heavy": "core_foley.sfx.stone_corridor_footsteps",
    "shared.door.creak": "core_foley.sfx.heavy_oak_door",
    "shared.rain.soft": "core_foley.sfx.rain_windowpane",
    "shared.wind.thunder": "core_foley.sfx.distant_thunderclap",
    "shared.radio.static": "core_foley.sfx.valve_wireless_tuning",
    "shared.telephone.interference": "core_foley.sfx.valve_wireless_tuning",
    "save_santa.sleigh_bells": "christmas.sfx.sleigh_bells",
    "christmas_ghost_story.winter_wind": "christmas.sfx.north_pole_blizzard",
    "wartime_coastal_wireless_1940s.shortwave": "core_foley.sfx.valve_wireless_tuning",
    "haunted_hotel_1930s.elevator.storm": "core_foley.sfx.distant_thunderclap",
    "silent_hill.radio.static": "core_foley.sfx.valve_wireless_tuning",
    "resident_evil.mrx.footsteps": "core_foley.sfx.stone_corridor_footsteps",
    "murdoch_mysteries.telegraph": "core_foley.sfx.telegraph_morse_key",
}
CATALOG_SCHEMA_VERSION = 1
TELEPHONE_FORMAT = {
    "sample_rate_hz": 8000,
    "channels": 1,
    "sample_width_bytes": 2,
    "container": "wav",
}
SUPPORTED_EXTENSIONS = {".wav", ".mp3", ".ogg", ".flac", ".m4a"}
MAX_ASSET_ID_LENGTH = 160
_ASSET_ID_PATTERN_SOURCE = r"[a-z0-9]+(?:[._-][a-z0-9]+)*"
ASSET_ID_PATTERN = re.compile(
    rf"(?=.{{1,{MAX_ASSET_ID_LENGTH}}}\Z){_ASSET_ID_PATTERN_SOURCE}\Z"
)
ASSET_ID_PATH_PATTERN = (
    rf"(?=.{{1,{MAX_ASSET_ID_LENGTH}}}(?:/|$)){_ASSET_ID_PATTERN_SOURCE}"
)
VOICE_PHRASE_SLOTS = frozenset({
    "opening",
    "directory",
    "stage_transition",
    "wrong_answer",
    "hint_lead_in",
    "recap_lead_in",
    "pause",
    "resume",
    "give_up",
    "ending_success_outro",
    "ending_failure_outro",
})
VOICE_PHRASE_MODELS = frozenset({
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
})
CUSTOM_ASSET_ID_PATTERN = re.compile(
    r"custom\.(?:sfx|music|speech)\.[a-z0-9]+(?:_[a-z0-9]+)*\Z"
)
CORE_FOLEY_ASSET_ID_PATTERN = re.compile(
    r"core_foley\.sfx\.[a-z0-9]+(?:_[a-z0-9]+)*\Z"
)
CATEGORY_PATTERN = re.compile(r"[a-z0-9][a-z0-9 _.-]{0,47}\Z")
SPEECH_OVERLAP_BEHAVIORS = {
    "duck_under_dialogue",
    "between_dialogue_only",
    "never_overlap_dialogue",
    "allow_overlap",
}
ASSET_CUE_PLACEMENTS = {
    "scene_opening",
    "before_dialogue",
    "after_dialogue",
    "between_segments",
    "under_dialogue",
    "scene_transition",
    "character_arrival",
    "dramatic_interruption",
    "scene_ending",
    "gradual_approach",
}


def custom_asset_type(category):
    category = str(category).casefold()
    if category in {"music", "musical_transition"}:
        return "music"
    if category in {"reusable_speech", "operator_speech"}:
        return "speech"
    return "sfx"


def is_canonical_custom_asset_id(asset_id, category=None):
    if not isinstance(asset_id, str) or not CUSTOM_ASSET_ID_PATTERN.fullmatch(
        asset_id
    ):
        return False
    return (
        category is None
        or asset_id.split(".", 2)[1] == custom_asset_type(category)
    )


def title_case_display_name(value):
    text = str(value).strip().casefold()
    return re.sub(
        r"(^|[\s-])([a-z])",
        lambda match: match.group(1) + match.group(2).upper(),
        text,
    )


REUSABLE_SPEECH_KEYS = {
    "technical_failure",
    "switchboard_greeting",
    "connection_failure",
    "no_active_adventure",
    "incorrect_answer_4",
    "incorrect_answer_3",
    "incorrect_answer_2",
    "final_life_warning",
    "progress_saved",
    "hint_introduction",
    "replay_introduction",
    "recovery_message",
    "invalid_number",
    "maintenance_message",
    "directory_instructions",
}
PUZZLE_SAFETY_STATUSES = {
    "not_verified",
    "procedural_single_event",
    "owner_approved_single_event",
}
MAX_PROMPT_ASSETS = 20
MAX_ASSET_COUNT = 5000
MAX_CUES_PER_SCENE = 12
MAX_CUE_DURATION_SECONDS = 360
MAX_ASSET_DURATION_SECONDS = 600
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_ASSET_DESCRIPTION = 500
MAX_ASSET_TEXT = 300


class AudioLibraryError(ValueError):
    """A safe audio library validation or persistence error."""

    def __init__(self, message, diagnostics=None):
        self.diagnostics = copy.deepcopy(diagnostics)
        super().__init__(message)


class AudioQualityError(AudioLibraryError):
    """A telephone derivative failed a measured quality check."""


class AudioStorageLow(AudioLibraryError):
    """The configured free-space safeguard prevents writing an asset."""


class AudioLibraryConflict(AudioLibraryError):
    """A concurrent catalogue edit made the requested update stale."""


class AudioLibraryDeletionError(AudioLibraryError):
    """A permanent deletion failed, optionally after its catalogue commit."""

    def __init__(self, message, *, committed=False):
        self.committed = committed
        super().__init__(message)


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def reusable_speech_text_sha256(text):
    normalized = re.sub(r"[*_`#~\[\]]", "", str(text or ""))
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return _sha256(normalized.encode("utf-8"))


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _bounded_text(value, field, maximum, required=False):
    if not isinstance(value, str):
        raise AudioLibraryError(f"{field} must be text.")
    value = value.strip()
    if required and not value:
        raise AudioLibraryError(f"{field} is required.")
    if len(value) > maximum or any(ord(char) < 32 and char not in "\t\n\r" for char in value):
        raise AudioLibraryError(f"{field} is too long or contains control characters.")
    return value


def _bounded_string_list(value, field, maximum_items=20, maximum_length=MAX_ASSET_TEXT):
    if not isinstance(value, list) or len(value) > maximum_items:
        raise AudioLibraryError(f"{field} must be a short list of text values.")
    result = []
    for item in value:
        text = _bounded_text(item, field, maximum_length, required=True)
        if text not in result:
            result.append(text)
    return result


def _finite_number(value, field, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AudioLibraryError(f"{field} must be a number.")
    value = float(value)
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise AudioLibraryError(f"{field} is outside its supported range.")
    return value


def validate_cue_specification(cue):
    fields = {
        "cue_id",
        "asset_id",
        "placement",
        "segment_index",
        "offset_seconds",
        "gain_db",
        "loop",
        "duration_limit_seconds",
    }
    if not isinstance(cue, dict) or set(cue) - fields:
        raise AudioLibraryError("The audio cue has unsupported fields.")
    cue_id = cue.get("cue_id")
    asset_id = cue.get("asset_id")
    placement = cue.get("placement")
    if (
        not isinstance(cue_id, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", cue_id)
        or not isinstance(asset_id, str)
        or not ASSET_ID_PATTERN.fullmatch(asset_id)
        or not isinstance(placement, str)
        or placement not in ASSET_CUE_PLACEMENTS
    ):
        raise AudioLibraryError("The audio cue identifier, asset, or placement is invalid.")
    gain_db = cue.get("gain_db")
    if gain_db is not None:
        gain_db = _finite_number(gain_db, "Cue gain", -36.0, 6.0)
    loop = cue.get("loop", False)
    if type(loop) is not bool:
        raise AudioLibraryError("The audio cue loop setting is invalid.")
    duration_limit = cue.get("duration_limit_seconds")
    if duration_limit is not None:
        duration_limit = _finite_number(
            duration_limit, "Cue duration", 0.1, MAX_CUE_DURATION_SECONDS
        )
    segment_index = cue.get("segment_index")
    if segment_index is not None and (
        type(segment_index) is not int or not 0 <= segment_index <= 1
    ):
        raise AudioLibraryError("The audio cue segment index is invalid.")
    if placement == "between_segments" and segment_index not in (None, 0):
        raise AudioLibraryError("Between-segment cues support only the available dialogue gap.")
    if placement == "character_arrival" and segment_index not in (None, 1):
        raise AudioLibraryError(
            "Character-arrival cues support only the available Operator/dialogue boundary."
        )
    offset_seconds = _finite_number(
        cue.get("offset_seconds", 0.0),
        "Cue offset",
        0.0,
        MAX_CUE_DURATION_SECONDS,
    )
    return {
        "cue_id": cue_id,
        "asset_id": asset_id,
        "placement": placement,
        "segment_index": segment_index,
        "offset_seconds": offset_seconds,
        "gain_db": gain_db,
        "loop": loop,
        "duration_limit_seconds": duration_limit,
    }


def _pcm_wav_bytes(samples, sample_rate=24000):
    pcm = struct.pack(f"<{len(samples)}h", *samples)
    with tempfile.SpooledTemporaryFile(max_size=1_000_000) as stream:
        with wave.open(stream, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(pcm)
        stream.seek(0)
        return stream.read()


def _resonant_bandpass(samples, sample_rate, center_hz, quality):
    omega = 2.0 * math.pi * center_hz / sample_rate
    alpha = math.sin(omega) / (2.0 * quality)
    a0 = 1.0 + alpha
    b0 = alpha / a0
    b1 = 0.0
    b2 = -alpha / a0
    a1 = -2.0 * math.cos(omega) / a0
    a2 = (1.0 - alpha) / a0
    output = []
    x1 = x2 = y1 = y2 = 0.0
    for sample in samples:
        value = b0 * sample + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        output.append(value)
        x2, x1 = x1, sample
        y2, y1 = y1, value
    return output


@lru_cache(maxsize=64)
def generate_offline_foley_wav(asset_id, sample_rate=8000):
    """Create a deterministic, layered original acoustic Foley WAV offline."""
    if type(sample_rate) is not int or sample_rate != 8000:
        raise ValueError("Offline Foley assets must use 8 kHz telephone audio.")
    variant = OFFLINE_FOLEY_BY_ID.get(asset_id)
    if variant is None:
        raise AudioLibraryError("No offline Foley variant is registered for this asset.")

    frame_count = int(round(variant["duration_seconds"] * sample_rate))
    seed = int.from_bytes(hashlib.sha256(asset_id.encode("ascii")).digest()[:8], "big")
    generator = random.Random(seed)
    noise = [generator.uniform(-1.0, 1.0) for _ in range(frame_count)]
    samples = [0.0] * frame_count
    layer_gains = (1.0, 0.62, 0.35)
    qualities = (0.9, 2.4, 4.8)
    phase_offset = (seed % 6283) / 1000.0

    for layer_index, (center_hz, layer_gain, quality) in enumerate(
        zip(variant["resonances_hz"], layer_gains, qualities)
    ):
        filtered = _resonant_bandpass(
            noise,
            sample_rate,
            min(float(center_hz), sample_rate * 0.44),
            quality,
        )
        gain = variant["texture_gain"] * layer_gain
        for frame, value in enumerate(filtered):
            seconds = frame / sample_rate
            slow_motion = 0.78 + 0.22 * math.sin(
                2.0 * math.pi * (0.17 + layer_index * 0.07) * seconds
                + phase_offset
            )
            samples[frame] += value * gain * slow_motion

    event_interval = variant["event_interval_seconds"]
    decay_seconds = variant["decay_seconds"]
    for event_index in range(variant["event_count"]):
        jitter = generator.uniform(-0.012, 0.012)
        event_seconds = max(
            0.06,
            0.12 + event_index * event_interval + jitter,
        )
        event_start = int(event_seconds * sample_rate)
        if event_start >= frame_count:
            continue
        event_frames = min(
            frame_count - event_start,
            max(1, int(sample_rate * min(0.65, decay_seconds * 5.0))),
        )
        impact_hz = float(variant["impact_hz"])
        modal_frequencies = (
            min(impact_hz, sample_rate * 0.42),
            min(impact_hz * 1.414, sample_rate * 0.42),
            min(impact_hz * 2.16, sample_rate * 0.42),
        )
        previous_noise = noise[event_start - 1] if event_start else 0.0
        for offset in range(event_frames):
            frame = event_start + offset
            age = offset / sample_rate
            attack = min(1.0, age / 0.0015)
            envelope = attack * math.exp(-age / decay_seconds)
            modal = sum(
                level * math.sin(
                    2.0 * math.pi * frequency * age
                    + 0.014 * math.sin(2.0 * math.pi * frequency * 1.414 * age)
                )
                for frequency, level in zip(
                    modal_frequencies, (1.0, 0.34, 0.15)
                )
            )
            current_noise = noise[frame]
            click = current_noise - previous_noise
            previous_noise = current_noise
            samples[frame] += variant["impact_gain"] * envelope * (
                0.36 * modal + 0.12 * click
            )

    reflection_delay = int(sample_rate * 0.021)
    dry = samples.copy()
    for frame in range(reflection_delay, frame_count):
        samples[frame] += dry[frame - reflection_delay] * 0.075

    fade_in_frames = int(sample_rate * 0.03)
    fade_out_frames = int(sample_rate * 0.08)
    for frame in range(frame_count):
        envelope = 1.0
        if frame < fade_in_frames:
            envelope *= 0.5 - 0.5 * math.cos(
                math.pi * frame / fade_in_frames
            )
        remaining = frame_count - 1 - frame
        if remaining < fade_out_frames:
            envelope *= 0.5 - 0.5 * math.cos(
                math.pi * remaining / fade_out_frames
            )
        samples[frame] *= envelope

    peak = max((abs(sample) for sample in samples), default=0.0)
    target_peak = 11500.0
    scale = target_peak / peak if peak else 0.0
    pcm = struct.pack(
        f"<{frame_count}h",
        *(
            max(-32767, min(32767, int(round(sample * scale))))
            for sample in samples
        ),
    )
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm)
    return output.getvalue()


def _offline_foley_metadata(variant):
    return {
        "display_name": title_case_display_name(variant["display_name"]),
        "category": variant["category"],
        "themes": [],
        "characters": [],
        "description": variant["description"],
        "intended_use": (
            "Original locally synthesized Foley for reviewed, prepared adventures."
        ),
        "prohibited_uses": [],
        "default_gain_db": (
            -2.0
            if variant["category"] in {"ambience", "weather"}
            else -10.0
        ),
        "loop_suitable": False,
        "fade_preferences": {"in_seconds": 0.03, "out_seconds": 0.08},
        "speech_overlap_behavior": "between_dialogue_only",
        "suggested_duration_limits": {
            "minimum_seconds": 0.0,
            "maximum_seconds": 8.0,
        },
        "selection_weight": 1.0,
        "enabled": True,
        "source": "BooMyers offline procedural acoustic Foley generator",
        "source_description": (
            "Deterministic original synthesis; no external recording or provider."
        ),
        "source_creator": "BooMyers Mystery Phone",
        "source_licence": "Original offline procedural audio.",
        "technical_validation_status": "valid",
        "attribution": (
            "Generated locally by BooMyers Mystery Phone's offline Foley renderer."
        ),
        "licence": "Original offline procedural audio; no third-party recording.",
        "owner_supplied": False,
    }


def _offline_ringtone_metadata():
    return {
        "display_name": "British GPO Twin-Bell Telephone Ring",
        "category": "ringtone",
        "themes": [],
        "characters": [],
        "description": (
            "A locally synthesized 1930s/1940s twin-bell telephone ring "
            "with the classic UK double-ring cadence."
        ),
        "intended_use": "Incoming-call presentation only.",
        "prohibited_uses": [],
        "default_gain_db": -12.0,
        "loop_suitable": False,
        "fade_preferences": {"in_seconds": 0.015, "out_seconds": 0.015},
        "speech_overlap_behavior": "never_overlap_dialogue",
        "suggested_duration_limits": {
            "minimum_seconds": 2.0,
            "maximum_seconds": 4.0,
        },
        "selection_weight": 1.0,
        "enabled": True,
        "source": "BooMyers offline physical-model renderer",
        "source_description": (
            "Synthesized locally; no external recording or provider."
        ),
        "source_creator": "BooMyers Mystery Phone",
        "source_licence": "Original offline procedural audio.",
        "technical_validation_status": "valid",
        "attribution": "Generated locally by BooMyers Mystery Phone.",
        "licence": "Original offline procedural audio; no third-party recording.",
        "owner_supplied": False,
    }


def is_builtin_ringtone(asset):
    return (
        asset.get("id") == "shared.ringtone.rotary_twin_bell"
        and asset.get("owner_supplied") is False
    )


def _procedural_samples(asset_id):
    """Return small deterministic original sound effects, not commercial recordings."""
    sample_rate = 24000

    def hit(frequency, duration, amplitude, decay=7.0, overtone=0.0, seed=1):
        count = int(sample_rate * duration)
        output = []
        for index in range(count):
            seconds = index / sample_rate
            envelope = min(1.0, index / (sample_rate * 0.03), (count - index) / (sample_rate * 0.08))
            envelope *= math.exp(-decay * seconds)
            modulation = 0.035 * math.sin(2 * math.pi * frequency * 0.013 * seconds)
            tone = math.sin(2 * math.pi * frequency * seconds + modulation)
            tone += 0.32 * math.sin(2 * math.pi * frequency * 1.414 * seconds)
            tone += 0.12 * math.sin(2 * math.pi * frequency * 2.76 * seconds)
            if overtone:
                tone += overtone * math.sin(2 * math.pi * frequency * 1.73 * seconds)
            noise = (((index * 1103515245 + seed * 12345) & 0x7FFFFFFF) / 0x7FFFFFFF) * 2 - 1
            transient = noise * math.exp(-seconds * 180.0)
            value = amplitude * envelope * (tone * 0.48 + 0.18 * noise + 0.34 * transient)
            output.append(max(-32768, min(32767, int(value * 32767))))
        return output

    def silence(duration):
        return [0] * int(sample_rate * duration)

    def tone_mix(tones, duration, amplitude=0.18, decay=2.2):
        count = int(sample_rate * duration)
        output = []
        for index in range(count):
            seconds = index / sample_rate
            envelope = min(1.0, index / 240, (count - index) / 1200)
            envelope *= math.exp(-decay * seconds)
            value = sum(
                math.sin(2 * math.pi * frequency * seconds) * weight
                for frequency, weight in tones
            )
            output.append(max(-32768, min(32767, int(value * amplitude * envelope * 32767))))
        return output

    if asset_id == "shared.knocks":
        return hit(150, 0.16, 0.52, seed=2)
    if asset_id == "shared.bell.clear":
        return hit(784, 1.1, 0.2, decay=2.4, overtone=0.48, seed=3)
    if asset_id == "shared.clock.chime":
        return hit(659, 1.25, 0.18, decay=1.9, overtone=0.4, seed=4)
    if asset_id == "shared.puzzle.knock.single":
        return hit(145, 0.18, 0.6, decay=9.0, seed=41)
    if asset_id == "shared.puzzle.bell.single":
        return hit(880, 0.95, 0.22, decay=3.2, overtone=0.46, seed=42)
    if asset_id == "shared.puzzle.clock.single":
        return hit(660, 1.1, 0.2, decay=2.8, overtone=0.38, seed=43)
    if asset_id == "shared.music.soft_transition":
        return tone_mix(((220, 0.45), (330, 0.6), (440, 0.38)), 1.8, 0.13, 1.2)
    if asset_id == "shared.music.revelation":
        return (
            tone_mix(((392, 0.75), (494, 0.34)), 0.62, 0.14, 2.0)
            + silence(0.06)
            + tone_mix(((523, 0.75), (659, 0.34)), 0.82, 0.14, 1.8)
        )
    if asset_id == "save_santa.music.gentle_suspense":
        return tone_mix(((110, 0.62), (147, 0.45), (185, 0.3)), 2.0, 0.11, 0.45)
    if asset_id == "save_santa.music.revelation":
        return (
            tone_mix(((392, 0.65), (494, 0.35)), 0.58, 0.13, 2.0)
            + silence(0.06)
            + tone_mix(((523, 0.68), (659, 0.35)), 0.88, 0.13, 1.7)
        )
    if asset_id == "save_santa.music.triumphant":
        return tone_mix(((262, 0.62), (330, 0.5), (392, 0.42), (523, 0.24)), 2.4, 0.12, 0.75)
    if asset_id == "save_santa.music.warm_ending":
        return tone_mix(((262, 0.55), (330, 0.45), (392, 0.4), (523, 0.22)), 3.6, 0.105, 0.4)
    if asset_id == "save_santa.music.soft_transition":
        return tone_mix(((294, 0.48), (370, 0.42), (440, 0.34)), 1.7, 0.12, 1.1)
    if asset_id == "save_santa.magic.sparkle":
        return tone_mix(((1175, 0.7), (1568, 0.55), (2093, 0.36)), 0.9, 0.14, 3.0)
    if asset_id == "save_santa.magic.disturbance":
        return tone_mix(((196, 0.58), (294, 0.42), (880, 0.24)), 1.5, 0.12, 0.95)
    if asset_id == "shared.footsteps.heavy":
        return (
            hit(72, 0.32, 0.55, seed=4)
            + silence(0.18)
            + hit(66, 0.34, 0.58, seed=5)
            + silence(0.3)
            + hit(72, 0.32, 0.55, seed=6)
        )
    if asset_id == "shared.door.creak":
        return tone_mix(((180, 0.7), (270, 0.35)), 1.3, 0.15, 0.8)
    if asset_id in {"shared.rain.soft", "haunted_hotel_1930s.elevator.storm"}:
        duration = 4.0 if asset_id == "shared.rain.soft" else 3.5
        count = int(sample_rate * duration)
        result = []
        for index in range(count):
            noise = (((index * 1664525 + 1013904223) & 0xFFFFFFFF) / 0xFFFFFFFF) * 2 - 1
            seconds = index / sample_rate
            rumble = math.sin(2 * math.pi * (36 + 20 * math.sin(seconds * 0.7)) * seconds)
            envelope = min(1.0, index / 1200, (count - index) / 2400)
            value = envelope * (noise * (0.16 if "storm" not in asset_id else 0.11) + rumble * 0.16)
            result.append(max(-32768, min(32767, int(value * 32767))))
        return result
    if asset_id in {"shared.wind.thunder", "christmas_ghost_story.winter_wind"}:
        count = int(sample_rate * 3.0)
        result = []
        for index in range(count):
            seconds = index / sample_rate
            noise = (((index * 22695477 + 1) & 0xFFFFFFFF) / 0xFFFFFFFF) * 2 - 1
            rumble = math.sin(2 * math.pi * (42 + 14 * math.sin(seconds * 0.8)) * seconds)
            envelope = min(1.0, index / 2000, (count - index) / 3000)
            result.append(int(max(-1, min(1, envelope * (0.16 * noise + 0.2 * rumble))) * 32767))
        return result
    if asset_id in {
        "shared.radio.static",
        "shared.telephone.interference",
        "silent_hill.radio.static",
    }:
        count = int(sample_rate * (2.6 if asset_id != "silent_hill.radio.static" else 3.5))
        result = []
        for index in range(count):
            noise = (((index * 1103515245 + 12345) & 0x7FFFFFFF) / 0x7FFFFFFF) * 2 - 1
            carrier = math.sin(2 * math.pi * (720 + 80 * math.sin(index / 13000)) * index / sample_rate)
            envelope = min(1.0, index / 900, (count - index) / 1800)
            result.append(int(max(-1, min(1, envelope * (noise * 0.16 + carrier * 0.09))) * 32767))
        return result
    if asset_id == "save_santa.sleigh_bells":
        return (
            tone_mix(((1318, 0.8), (1976, 0.4), (2637, 0.2)), 0.5, 0.17, 7.0)
            + silence(0.08)
            + tone_mix(((1568, 0.7), (2349, 0.4), (3136, 0.2)), 0.65, 0.16, 6.0)
        )
    if asset_id == "gothic_haunted_mansion.organ.sting":
        return tone_mix(((196, 0.8), (247, 0.55), (294, 0.4), (392, 0.25)), 2.0, 0.16, 0.3)
    if asset_id == "shared.music.suspense_sting":
        return tone_mix(((147, 0.7), (175, 0.55), (220, 0.4)), 1.8, 0.13, 0.4)
    if asset_id == "shared.music.closing_resolution":
        return tone_mix(
            ((262, 0.6), (330, 0.5), (392, 0.45), (523, 0.25)),
            5.2,
            0.1,
            0.24,
        )
    if asset_id == "save_santa.opening_signature":
        bells = _procedural_samples("save_santa.sleigh_bells")
        chord = tone_mix(
            ((262, 0.55), (330, 0.45), (392, 0.4), (523, 0.25)),
            3.4,
            0.11,
            0.18,
        )
        return bells + silence(0.08) + chord
    if asset_id == "save_santa.music.magical_opening":
        bells = _procedural_samples("save_santa.sleigh_bells")
        chord = tone_mix(
            ((294, 0.5), (370, 0.42), (440, 0.36), (587, 0.22)),
            2.6,
            0.11,
            0.48,
        )
        return bells + silence(0.08) + chord
    if asset_id == "resident_evil.mrx.footsteps":
        return (
            hit(58, 0.4, 0.65, seed=11)
            + silence(0.25)
            + hit(58, 0.4, 0.68, seed=12)
            + silence(0.15)
            + hit(62, 0.4, 0.72, seed=13)
        )
    if asset_id == "murdoch_mysteries.telegraph":
        return hit(950, 0.1, 0.25, seed=21) + silence(0.09) + hit(950, 0.08, 0.24, seed=22)
    if asset_id == "wartime_coastal_wireless_1940s.shortwave":
        return tone_mix(((440, 0.55), (880, 0.3)), 1.6, 0.1, 0.2) + silence(0.12) + hit(1100, 0.08, 0.12, seed=30)
    if asset_id == "ghost_ship_pirates_the_fog.foghorn":
        return tone_mix(((110, 0.8), (165, 0.35)), 2.8, 0.2, 0.15)
    raise AudioLibraryError("No procedural starter is registered for this asset.")


_STARTER_ASSETS = (
    {
        "id": "shared.knocks",
        "display_name": "Clear single knock",
        "category": "puzzle_sound",
        "description": "One clear, evenly struck wooden knock.",
        "intended_use": "Countable knocks or an isolated door cue; keep repetitions clearly separated.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "never_overlap_dialogue",
        "puzzle_safety": "procedural_single_event",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.bell.clear",
        "display_name": "Clear bell",
        "category": "puzzle_sound",
        "description": "A short, clean bell strike with a gentle decay.",
        "intended_use": "Clearly separated bell counts, a doorbell, or a brief signal.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "never_overlap_dialogue",
        "puzzle_safety": "procedural_single_event",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.clock.chime",
        "display_name": "Clock chime",
        "category": "puzzle_sound",
        "description": "A short, simple two-tone clock chime.",
        "intended_use": "Clock or bell atmosphere, or countable chimes when played as separated events.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "never_overlap_dialogue",
        "puzzle_safety": "procedural_single_event",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.footsteps.heavy",
        "display_name": "Heavy approaching footsteps",
        "category": "footsteps",
        "description": "A few slow, heavy, deliberate boots approaching.",
        "intended_use": "A generic approaching presence; not a recording of a named commercial character.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.door.creak",
        "display_name": "Low door creak",
        "category": "doors",
        "description": "A brief low wooden creak.",
        "intended_use": "A door opening or a quiet transition in an old interior.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.rain.soft",
        "display_name": "Soft rain",
        "category": "weather",
        "description": "Steady, soft rain with no distinct thunder or voices.",
        "intended_use": "Subtle outdoor or window ambience beneath speech.",
        "themes": [],
        "loop_suitable": True,
        "speech_overlap_behavior": "duck_under_dialogue",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.wind.thunder",
        "display_name": "Wind and distant thunder",
        "category": "weather",
        "description": "A short gust of wind with a soft distant low rumble.",
        "intended_use": "Weather transitions or a restrained storm cue; do not imply a specific franchise.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "duck_under_dialogue",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.radio.static",
        "display_name": "Radio static burst",
        "category": "radio_telephone",
        "description": "A brief, soft burst of original broadband radio static.",
        "intended_use": "A short radio interruption or transmission transition.",
        "themes": [],
        "loop_suitable": True,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.telephone.interference",
        "display_name": "Telephone line interference",
        "category": "radio_telephone",
        "description": "A short low-level telephone-line crackle and carrier tone.",
        "intended_use": "A restrained telephone connection or interference cue.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "save_santa.sleigh_bells",
        "display_name": "Original sleigh-bell flourish",
        "category": "character_motif",
        "description": "A brief, bright, original synthetic cluster of sleigh-bell-like tones.",
        "intended_use": "An occasional magical Christmas arrival or transition; not a commercial recording.",
        "themes": ["save_santa"],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "christmas_ghost_story.winter_wind",
        "display_name": "Winter wind",
        "category": "weather",
        "description": "A soft original gust with a distant low winter rumble.",
        "intended_use": "A restrained Christmas ghost-story transition.",
        "themes": ["christmas_ghost_story"],
        "loop_suitable": True,
        "speech_overlap_behavior": "duck_under_dialogue",
        "selection_weight": 1.0,
    },
    {
        "id": "ghost_ship_pirates_the_fog.foghorn",
        "display_name": "Distant foghorn",
        "category": "vehicles",
        "description": "A short, low original foghorn-like call.",
        "intended_use": "A distant maritime signal or foggy sea transition.",
        "themes": ["ghost_ship_pirates_the_fog"],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "wartime_coastal_wireless_1940s.shortwave",
        "display_name": "Shortwave carrier",
        "category": "radio_telephone",
        "description": "A short original carrier tone and two soft telegraph-like clicks.",
        "intended_use": "A period-radio transition; not Morse code or a message.",
        "themes": ["wartime_coastal_wireless_1940s"],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "gothic_haunted_mansion.organ.sting",
        "display_name": "Gothic organ sting",
        "category": "music",
        "description": "A short original sustained Gothic organ-like chord.",
        "intended_use": "A brief Haunted Mansion-style theatrical sting or transition.",
        "themes": ["gothic_haunted_mansion"],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.music.suspense_sting",
        "display_name": "Original suspense sting",
        "category": "music",
        "description": "A brief original low three-note suspense chord.",
        "intended_use": "A selective transition or revelation sting; do not loop beneath the whole adventure.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "shared.music.closing_resolution",
        "display_name": "Original closing resolution",
        "category": "music",
        "description": "A short, gentle original resolving chord with a soft decay.",
        "intended_use": "A brief successful or reflective ending where the story supports it.",
        "themes": [],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "save_santa.opening_signature",
        "display_name": "Save Santa opening signature",
        "category": "music",
        "description": "A short original Christmas opening with synthetic sleigh-bell-like tones and a warm chord.",
        "intended_use": "Establish a Save Santa adventure once at its opening; not a commercial theme recording.",
        "themes": ["save_santa"],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "haunted_hotel_1930s.elevator.storm",
        "display_name": "Elevator and distant storm",
        "category": "machinery",
        "description": "A brief original low storm rumble suitable beneath a period elevator scene.",
        "intended_use": "Haunted Hotel electrical-storm atmosphere; not a Tower of Terror recording.",
        "themes": ["haunted_hotel_1930s"],
        "loop_suitable": True,
        "speech_overlap_behavior": "duck_under_dialogue",
        "selection_weight": 1.0,
    },
    {
        "id": "silent_hill.radio.static",
        "display_name": "Industrial radio static",
        "category": "character_motif",
        "description": "A short original rough static burst with a faint low carrier.",
        "intended_use": "Silent Hill radio interference; original procedural sound, not game audio.",
        "themes": ["silent_hill"],
        "loop_suitable": True,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "resident_evil.mrx.footsteps",
        "display_name": "Heavy pursuit footsteps",
        "category": "footsteps",
        "description": "Slow, heavy, deliberate boots approaching along a corridor.",
        "intended_use": "Mr. X approaching or pursuing in Resident Evil 2; not an authentic game recording.",
        "themes": ["resident_evil"],
        "characters": ["mr_x_game"],
        "interpretations": ["resident_evil_2"],
        "prohibited_uses": [
            "Do not use for ordinary humans, military movement, zombies, or Nemesis."
        ],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
    {
        "id": "murdoch_mysteries.telegraph",
        "display_name": "Early telegraph clicks",
        "category": "machinery",
        "description": "Two crisp original telegraph-like clicks.",
        "intended_use": "A short period laboratory, station-house, or telegraph-room cue.",
        "themes": ["murdoch_mysteries"],
        "loop_suitable": False,
        "speech_overlap_behavior": "between_dialogue_only",
        "selection_weight": 1.0,
    },
)


class AudioLibrary:
    """Atomic catalogue and content-addressed persistent audio storage."""

    def __init__(
        self,
        root,
        soft_limit_bytes=10 * 1024**3,
        low_space_min_bytes=1024**3,
        max_upload_bytes=MAX_UPLOAD_BYTES,
        max_duration_seconds=MAX_ASSET_DURATION_SECONDS,
        ffmpeg_path=None,
        ffprobe_path=None,
        seed=True,
    ):
        self.root = Path(root).resolve()
        self.catalog_path = self.root / "catalog.v1.json"
        self.soft_limit_bytes = int(soft_limit_bytes)
        self.low_space_min_bytes = int(low_space_min_bytes)
        self.max_upload_bytes = int(max_upload_bytes)
        self.max_duration_seconds = int(max_duration_seconds)
        self.ffmpeg_path = ffmpeg_path or shutil.which("ffmpeg")
        self.ffprobe_path = ffprobe_path or shutil.which("ffprobe")
        self._lock = threading.RLock()
        self._ensure_directories()
        if self.catalog_path.exists():
            self._read_catalog()
            if seed:
                self._seed_offline_foley()
                self._upgrade_legacy_starters()
                self._upgrade_legacy_ringtone()
                self._normalize_builtin_titles()
        else:
            self._write_catalog({"schema_version": CATALOG_SCHEMA_VERSION, "assets": []})
            if seed:
                self._seed_starters()

    def _ensure_directories(self):
        for directory in ("masters", "telephone", "temporary", "reusable_speech"):
            (self.root / directory).mkdir(parents=True, exist_ok=True)

    def _read_catalog(self):
        try:
            with self.catalog_path.open("r", encoding="utf-8") as catalog_file:
                catalog = json.load(catalog_file)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AudioLibraryError("The audio catalogue cannot be read.") from error
        if (
            not isinstance(catalog, dict)
            or catalog.get("schema_version") != CATALOG_SCHEMA_VERSION
            or not isinstance(catalog.get("assets"), list)
        ):
            raise AudioLibraryError("The audio catalogue has an unsupported schema.")
        ids = []
        for asset in catalog["assets"]:
            asset.setdefault("metadata_revision", 1)
            self._validate_catalog_asset(asset)
            ids.append(asset["id"])
        if len(ids) != len(set(ids)):
            raise AudioLibraryError("The audio catalogue contains duplicate asset IDs.")
        return catalog

    def _write_catalog(self, catalog):
        self.root.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".catalog-", suffix=".tmp", dir=self.root
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as catalog_file:
                json.dump(catalog, catalog_file, ensure_ascii=False, indent=2, sort_keys=True)
                catalog_file.write("\n")
                catalog_file.flush()
                os.fsync(catalog_file.fileno())
            os.replace(temporary_name, self.catalog_path)
            if os.name != "nt":
                directory_fd = os.open(self.root, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        finally:
            try:
                os.remove(temporary_name)
            except FileNotFoundError:
                pass

    def _validate_catalog_asset(self, asset):
        if not isinstance(asset, dict) or not ASSET_ID_PATTERN.fullmatch(
            str(asset.get("id", ""))
        ):
            raise AudioLibraryError("The audio catalogue has an invalid asset ID.")
        if type(asset.get("revision")) is not int or asset["revision"] < 1:
            raise AudioLibraryError("The audio catalogue has an invalid asset revision.")
        if (
            type(asset.get("metadata_revision")) is not int
            or asset["metadata_revision"] < 1
        ):
            raise AudioLibraryError("The audio catalogue has an invalid metadata revision.")
        if not re.fullmatch(r"[a-f0-9]{64}", str(asset.get("content_sha256", ""))):
            raise AudioLibraryError("The audio catalogue has an invalid content hash.")
        for field in ("file_reference", "telephone_file_reference"):
            self._safe_path(asset.get(field))
        revisions = asset.get("revisions")
        if not isinstance(revisions, list) or not revisions:
            raise AudioLibraryError("The audio catalogue has no asset revisions.")
        for revision in revisions:
            if (
                not isinstance(revision, dict)
                or type(revision.get("revision")) is not int
                or revision["revision"] < 1
                or not re.fullmatch(
                    r"[a-f0-9]{64}", str(revision.get("content_sha256", ""))
                )
            ):
                raise AudioLibraryError("The audio catalogue has an invalid revision.")
            self._safe_path(revision.get("file_reference"))
            self._safe_path(revision.get("telephone_file_reference"))
        revision_numbers = [item["revision"] for item in revisions]
        if (
            revision_numbers != list(range(1, asset["revision"] + 1))
            or revisions[-1]["content_sha256"] != asset["content_sha256"]
            or revisions[-1]["file_reference"] != asset["file_reference"]
            or revisions[-1]["telephone_file_reference"]
            != asset["telephone_file_reference"]
        ):
            raise AudioLibraryError("The audio catalogue has inconsistent asset revisions.")
        if not isinstance(asset.get("enabled"), bool):
            raise AudioLibraryError("The audio catalogue has an invalid enabled state.")
        self._validate_editable_metadata(asset, asset, asset["id"])

    def _safe_path(self, reference):
        if (
            not isinstance(reference, str)
            or not reference
            or "\\" in reference
            or Path(reference).is_absolute()
            or any(part in {"", ".", ".."} for part in reference.split("/"))
        ):
            raise AudioLibraryError("The audio catalogue contains an unsafe file reference.")
        candidate = (self.root / reference).resolve()
        if not candidate.is_relative_to(self.root):
            raise AudioLibraryError("The audio catalogue contains an unsafe file reference.")
        return candidate

    @staticmethod
    def _has_valid_recording(asset):
        technical = asset.get("technical_metadata") if isinstance(asset, dict) else None
        quality_status = (
            technical.get("quality", {}).get("status")
            if isinstance(technical, dict)
            and isinstance(technical.get("quality"), dict)
            else None
        )
        approval_status = (
            technical.get("approval_status")
            if isinstance(technical, dict)
            else None
        )
        return (
            isinstance(technical, dict)
            and technical.get("validation_status") == "valid"
            and quality_status in {None, "valid"}
            and approval_status not in ("needs_review", "rejected")
            and isinstance(asset.get("telephone_file_reference"), str)
            and bool(asset["telephone_file_reference"])
        )

    def _check_storage(self, additional_bytes=0):
        usage = self.storage_usage()
        if usage["free_bytes"] - additional_bytes < self.low_space_min_bytes:
            raise AudioStorageLow("Free storage is below the configured safety reserve.")
        return usage

    def storage_usage(self):
        permanent_bytes = 0
        temporary_bytes = 0
        if self.root.exists():
            for path in self.root.rglob("*"):
                try:
                    if not path.is_file():
                        continue
                    size = path.stat().st_size
                except OSError:
                    continue
                if "temporary" in path.relative_to(self.root).parts:
                    temporary_bytes += size
                else:
                    permanent_bytes += size
        try:
            free_bytes = shutil.disk_usage(self.root).free
        except OSError:
            free_bytes = 0
        return {
            "permanent_bytes": permanent_bytes,
            "temporary_bytes": temporary_bytes,
            "free_bytes": free_bytes,
            "soft_limit_bytes": self.soft_limit_bytes,
            "soft_limit_exceeded": permanent_bytes > self.soft_limit_bytes,
            "low_space": free_bytes < self.low_space_min_bytes,
        }

    def cleanup_temporary(self, retention_days=7):
        if (
            isinstance(retention_days, bool)
            or not isinstance(retention_days, int)
            or not 1 <= retention_days <= 90
        ):
            raise AudioLibraryError("Temporary retention must be 1 to 90 days.")
        directory = self.root / "temporary"
        cutoff = time.time() - retention_days * 86400
        removed = 0
        for path in directory.rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except FileNotFoundError:
                continue
        return removed

    def _probe_audio(self, path, original_size):
        if self.ffprobe_path:
            command = [
                self.ffprobe_path,
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries",
                "stream=codec_name,sample_rate,channels:format=format_name,duration",
                "-of", "json",
                os.fspath(path),
            ]
            try:
                result = subprocess.run(
                    command,
                    check=False,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=20,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                raise AudioLibraryError(
                    "The uploaded audio could not be analysed within the time limit."
                ) from error
            if result.returncode != 0:
                raise AudioLibraryError("The uploaded file is not decodable audio.")
            try:
                data = json.loads(result.stdout.decode("utf-8"))
                stream = data["streams"][0]
                duration = float(data["format"]["duration"])
                sample_rate = int(stream["sample_rate"])
                channels = int(stream["channels"])
                audio_format = str(stream.get("codec_name", "unknown"))
                container_format = str(data["format"].get("format_name", "unknown"))
            except (KeyError, IndexError, TypeError, ValueError, UnicodeDecodeError):
                raise AudioLibraryError("The uploaded audio metadata is invalid.") from None
        else:
            try:
                with wave.open(os.fspath(path), "rb") as wav_file:
                    if wav_file.getcomptype() != "NONE":
                        raise AudioLibraryError("Compressed WAV is not supported without FFmpeg.")
                    frames = wav_file.getnframes()
                    sample_rate = wav_file.getframerate()
                    channels = wav_file.getnchannels()
                    duration = frames / float(sample_rate)
                    audio_format = "pcm_s16le" if wav_file.getsampwidth() == 2 else "pcm"
                    container_format = "wav"
            except (OSError, wave.Error) as error:
                raise AudioLibraryError(
                    "This format needs the bundled FFmpeg decoder."
                ) from error
        if (
            not math.isfinite(duration)
            or duration <= 0
            or duration > self.max_duration_seconds
            or sample_rate < 4000
            or sample_rate > 192000
            or channels < 1
            or channels > 8
        ):
            raise AudioLibraryError("The audio duration or technical format is outside supported limits.")
        return {
            "duration_seconds": round(duration, 3),
            "file_format": audio_format,
            "container_format": container_format,
            "sample_rate_hz": sample_rate,
            "channels": channels,
            "file_size_bytes": original_size,
            "validation_status": "valid",
            "telephone_conversion_status": "valid",
        }

    @staticmethod
    def _wav_to_telephone(source, destination, gain_db=0.0):
        gain = 10 ** (float(gain_db) / 20)
        with wave.open(os.fspath(source), "rb") as wav_file:
            channels = wav_file.getnchannels()
            sample_width = wav_file.getsampwidth()
            rate = wav_file.getframerate()
            frame_count = wav_file.getnframes()
            if wav_file.getcomptype() != "NONE" or sample_width not in {1, 2, 3, 4}:
                raise AudioLibraryError("This WAV requires FFmpeg for conversion.")
            output_count = max(
                1,
                round(frame_count * TELEPHONE_FORMAT["sample_rate_hz"] / rate),
            )
            bytes_per_frame = channels * sample_width

            def coefficients(cutoff_hz, highpass):
                omega = 2 * math.pi * cutoff_hz / rate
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
            lowpass = coefficients(min(3400, rate * 0.45), False)
            high_x1 = high_x2 = high_y1 = high_y2 = 0.0
            low_x1 = low_x2 = low_y1 = low_y2 = 0.0
            previous = None
            source_index = -1
            output_index = 0
            with wave.open(os.fspath(destination), "wb") as output_file:
                output_file.setnchannels(1)
                output_file.setsampwidth(2)
                output_file.setframerate(TELEPHONE_FORMAT["sample_rate_hz"])
                while True:
                    raw = wav_file.readframes(4096)
                    if not raw:
                        break
                    converted = []
                    for frame_offset in range(0, len(raw), bytes_per_frame):
                        total = 0
                        for channel in range(channels):
                            offset = frame_offset + channel * sample_width
                            sample_bytes = raw[offset:offset + sample_width]
                            if sample_width == 1:
                                sample = (sample_bytes[0] - 128) << 8
                            elif sample_width == 2:
                                sample = struct.unpack("<h", sample_bytes)[0]
                            elif sample_width == 3:
                                value = int.from_bytes(sample_bytes, "little", signed=False)
                                sample = (
                                    value - (1 << 24) if value & (1 << 23) else value
                                ) >> 8
                            else:
                                sample = struct.unpack("<i", sample_bytes)[0] >> 16
                            total += sample
                        mono = total / channels
                        filtered = (
                            highpass[0] * mono
                            + highpass[1] * high_x1
                            + highpass[2] * high_x2
                            - highpass[3] * high_y1
                            - highpass[4] * high_y2
                        )
                        high_x2, high_x1 = high_x1, mono
                        high_y2, high_y1 = high_y1, filtered
                        current = (
                            lowpass[0] * filtered
                            + lowpass[1] * low_x1
                            + lowpass[2] * low_x2
                            - lowpass[3] * low_y1
                            - lowpass[4] * low_y2
                        )
                        low_x2, low_x1 = low_x1, filtered
                        low_y2, low_y1 = low_y1, current
                        source_index += 1
                        while output_index < output_count:
                            position = (
                                output_index
                                * rate
                                / TELEPHONE_FORMAT["sample_rate_hz"]
                            )
                            if position > source_index:
                                break
                            left_index = int(position)
                            fraction = position - left_index
                            if left_index == source_index or previous is None:
                                value = current
                            else:
                                value = previous * (1 - fraction) + current * fraction
                            scaled = int(value * gain)
                            converted.append(max(-32768, min(32767, scaled)))
                            output_index += 1
                        previous = current
                    if converted:
                        output_file.writeframes(
                            struct.pack(f"<{len(converted)}h", *converted)
                        )
                if output_index < output_count and previous is not None:
                    tail = [previous] * (output_count - output_index)
                    output_file.writeframes(struct.pack(f"<{len(tail)}h", *tail))

    def _convert_telephone(
        self, source, destination, gain_db=0.0, *, resource_bounded=False
    ):
        if (
            isinstance(gain_db, bool)
            or not isinstance(gain_db, (int, float))
            or not math.isfinite(gain_db)
            or not -24 <= gain_db <= 24
        ):
            raise AudioLibraryError("Telephone derivative gain must be from -24 to 24 dB.")
        if self.ffmpeg_path:
            command = [
                self.ffmpeg_path,
                "-v", "error",
                "-nostdin",
                "-y",
                *(["-threads", "1"] if resource_bounded else []),
                "-i", os.fspath(source),
                "-t", str(self.max_duration_seconds),
                "-map", "0:a:0",
                "-vn",
                *(["-threads", "1"] if resource_bounded else []),
                "-ac", "1",
                "-ar", str(TELEPHONE_FORMAT["sample_rate_hz"]),
                "-af",
                "highpass=f=280,lowpass=f=3400"
                + (f",volume={gain_db:.3f}dB" if gain_db else ""),
                "-c:a", "pcm_s16le",
                os.fspath(destination),
            ]
            try:
                result = subprocess.run(
                    command,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                raise AudioLibraryError(
                    "FFmpeg could not convert the recording within the time limit."
                ) from error
            if result.returncode != 0:
                raise AudioLibraryError("FFmpeg could not create the telephone derivative.")
        else:
            self._wav_to_telephone(source, destination, gain_db)
        with wave.open(os.fspath(destination), "rb") as telephone_file:
            if (
                telephone_file.getnchannels() != 1
                or telephone_file.getsampwidth() != 2
                or telephone_file.getframerate() != 8000
                or telephone_file.getnframes() == 0
            ):
                raise AudioLibraryError("The telephone derivative failed WAV validation.")

    @staticmethod
    def _inspect_telephone(path):
        try:
            with wave.open(os.fspath(path), "rb") as wav_file:
                if (
                    wav_file.getnchannels() != 1
                    or wav_file.getsampwidth() != 2
                    or wav_file.getframerate() != TELEPHONE_FORMAT["sample_rate_hz"]
                ):
                    raise AudioLibraryError(
                        "The telephone derivative failed quality inspection."
                    )
                sample_count = 0
                sum_squares = 0
                peak = 0
                clipped = 0
                while True:
                    frames = wav_file.readframes(8192)
                    if not frames:
                        break
                    for (sample,) in struct.iter_unpack("<h", frames):
                        magnitude = abs(sample)
                        sample_count += 1
                        sum_squares += sample * sample
                        peak = max(peak, magnitude)
                        clipped += magnitude >= 32760
        except (OSError, wave.Error) as error:
            raise AudioLibraryError(
                "The telephone derivative failed quality inspection."
            ) from error
        if sample_count == 0:
            raise AudioLibraryError("The telephone derivative contains no audio.")
        rms = math.sqrt(sum_squares / sample_count)
        clipped_fraction = clipped / sample_count
        if peak < 64 or rms < 16:
            status = "silent_or_near_silent"
        elif clipped_fraction > 0.001:
            status = "clipping"
        elif peak >= 31100 or rms >= 16000:
            status = "high_level_review"
        else:
            status = "valid"
        peak_dbfs = 20 * math.log10(peak / 32768) if peak else -120.0
        rms_dbfs = 20 * math.log10(rms / 32768) if rms else -120.0
        return {
            "status": status,
            "peak_dbfs": round(peak_dbfs, 2),
            "rms_dbfs": round(rms_dbfs, 2),
            "clipped_fraction": round(clipped_fraction, 6),
            "sample_count": sample_count,
            "measurement": "Telephone derivative peak, RMS, digital silence, and full-scale sample ratio.",
        }

    @staticmethod
    def _pcm16_clipped_fraction(content, filename):
        if Path(str(filename)).suffix.lower() != ".wav":
            return None
        try:
            with wave.open(io.BytesIO(content), "rb") as wav_file:
                if wav_file.getcomptype() != "NONE" or wav_file.getsampwidth() != 2:
                    return None
                sample_count = 0
                clipped_count = 0
                while True:
                    frames = wav_file.readframes(8192)
                    if not frames:
                        break
                    if len(frames) % 2:
                        return None
                    for (sample,) in struct.iter_unpack("<h", frames):
                        sample_count += 1
                        clipped_count += abs(sample) >= 32767
        except (OSError, EOFError, wave.Error, struct.error):
            return None
        return clipped_count / sample_count if sample_count else None

    def _automatic_phrase_telephone_settings(
        self, content, filename, requested_gain_db
    ):
        technical = self.validate_audio_candidate(
            content,
            filename,
            resource_bounded=True,
        )
        quality = technical.get("quality")
        source_clipped_fraction = self._pcm16_clipped_fraction(content, filename)
        gain_db = requested_gain_db
        if (
            not isinstance(requested_gain_db, bool)
            and isinstance(requested_gain_db, (int, float))
            and requested_gain_db == 0
            and isinstance(quality, dict)
            and quality.get("status") == "high_level_review"
            and (
                source_clipped_fraction is None
                or source_clipped_fraction <= 0.001
            )
        ):
            try:
                peak_dbfs = float(quality["peak_dbfs"])
                rms_dbfs = float(quality["rms_dbfs"])
                clipped_fraction = float(quality["clipped_fraction"])
                if not all(
                    math.isfinite(value)
                    for value in (peak_dbfs, rms_dbfs, clipped_fraction)
                ):
                    raise ValueError
                if (
                    not -120.0 <= peak_dbfs <= 0.0
                    or not -120.0 <= rms_dbfs <= 0.0
                    or not 0.0 <= clipped_fraction <= 1.0
                ):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                pass
            else:
                if clipped_fraction <= 0.001:
                    attenuation_db = min(
                        -3.0 - peak_dbfs,
                        -18.0 - rms_dbfs,
                    )
                    if attenuation_db < 0:
                        gain_db = max(
                            -24.0,
                            min(0.0, math.floor(attenuation_db * 100) / 100),
                        )
        return gain_db, source_clipped_fraction

    @staticmethod
    def _record_automatic_phrase_settings(
        technical, gain_db, source_clipped_fraction
    ):
        if gain_db != 0:
            technical["telephone_gain_db"] = round(float(gain_db), 3)
        if source_clipped_fraction is None:
            return
        quality = technical.get("quality")
        if not isinstance(quality, dict):
            return
        quality = dict(quality)
        quality["source_clipped_fraction"] = round(source_clipped_fraction, 6)
        if (
            source_clipped_fraction > 0.001
            and quality.get("status") in {"valid", "high_level_review"}
        ):
            quality["telephone_derivative_status"] = quality["status"]
            quality["status"] = "clipping_review"
        technical["quality"] = quality

    def validate_audio_candidate(
        self,
        content,
        filename,
        telephone_gain_db=0.0,
        *,
        resource_bounded=False,
    ):
        """Decode and inspect a candidate without registering it in the catalogue."""
        if not isinstance(content, bytes) or not content:
            raise AudioLibraryError("An audio file is required.")
        if len(content) > self.max_upload_bytes:
            raise AudioLibraryError("The audio file exceeds the configured upload limit.")
        extension = Path(str(filename)).suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            raise AudioLibraryError("Use a WAV, MP3, OGG, FLAC, or M4A audio file.")
        with tempfile.TemporaryDirectory(
            prefix="candidate-", dir=self.root / "temporary"
        ) as directory:
            source = Path(directory) / f"candidate{extension}"
            telephone = Path(directory) / "telephone.wav"
            source.write_bytes(content)
            technical = self._probe_audio(source, len(content))
            self._convert_telephone(
                source,
                telephone,
                telephone_gain_db,
                resource_bounded=resource_bounded,
            )
            quality = self._inspect_telephone(telephone)
            technical["telephone_file_size_bytes"] = telephone.stat().st_size
            technical["quality"] = quality
            return technical

    def _store_upload(self, content, filename, telephone_gain_db=0.0):
        if not isinstance(content, bytes) or not content:
            raise AudioLibraryError("An audio file is required.")
        if len(content) > self.max_upload_bytes:
            raise AudioLibraryError("The audio file exceeds the configured upload limit.")
        extension = Path(str(filename)).suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            raise AudioLibraryError("Use a WAV, MP3, OGG, FLAC, or M4A audio file.")
        estimated_telephone_bytes = (
            self.max_duration_seconds
            * TELEPHONE_FORMAT["sample_rate_hz"]
            * TELEPHONE_FORMAT["sample_width_bytes"]
        )
        self._check_storage(len(content) + estimated_telephone_bytes)
        content_hash = _sha256(content)
        master_relative = f"masters/{content_hash[:2]}/{content_hash}{extension}"
        telephone_conversion_id = (
            "telephone-v1"
            if not telephone_gain_db
            else f"telephone-gain-v1:{telephone_gain_db:.3f}"
        )
        telephone_hash = _sha256(
            (content_hash + ":" + telephone_conversion_id).encode("ascii")
        )
        telephone_relative = f"telephone/{telephone_hash[:2]}/{telephone_hash}.wav"
        master_path = self._safe_path(master_relative)
        telephone_path = self._safe_path(telephone_relative)
        master_path.parent.mkdir(parents=True, exist_ok=True)
        telephone_path.parent.mkdir(parents=True, exist_ok=True)
        temp_master = None
        temp_telephone = None
        try:
            if not master_path.exists():
                descriptor, temp_master = tempfile.mkstemp(
                    prefix=".master-", dir=master_path.parent
                )
                with os.fdopen(descriptor, "wb") as audio_file:
                    audio_file.write(content)
                    audio_file.flush()
                    os.fsync(audio_file.fileno())
            else:
                temp_master = os.fspath(master_path)
            technical = self._probe_audio(temp_master, len(content))
            if not telephone_path.exists():
                descriptor, temp_telephone = tempfile.mkstemp(
                    prefix=".telephone-", suffix=".wav", dir=telephone_path.parent
                )
                os.close(descriptor)
                self._convert_telephone(
                    temp_master, temp_telephone, telephone_gain_db
                )
                with open(temp_telephone, "r+b") as telephone_file:
                    os.fsync(telephone_file.fileno())
                os.replace(temp_telephone, telephone_path)
                temp_telephone = None
            if not master_path.exists():
                os.replace(temp_master, master_path)
                temp_master = None
            technical["telephone_file_size_bytes"] = telephone_path.stat().st_size
            technical["quality"] = self._inspect_telephone(telephone_path)
            return content_hash, master_relative, telephone_relative, technical
        finally:
            for temporary in (temp_master, temp_telephone):
                if temporary and temporary not in {
                    os.fspath(master_path),
                    os.fspath(telephone_path),
                }:
                    try:
                        os.remove(temporary)
                    except FileNotFoundError:
                        pass

    def _validate_editable_metadata(self, metadata, previous=None, asset_id=None):
        previous = previous or {}
        asset_id = asset_id or previous.get("id") or metadata.get("id")
        if not isinstance(metadata, dict):
            raise AudioLibraryError("Asset metadata must be an object.")
        display_name = _bounded_text(
            metadata.get("display_name", previous.get("display_name", "")),
            "Display name",
            120,
            required=True,
        )
        category = _bounded_text(
            metadata.get("category", previous.get("category", "")),
            "Category",
            48,
            required=True,
        ).lower()
        if not CATEGORY_PATTERN.fullmatch(category):
            raise AudioLibraryError("Category may contain letters, numbers, spaces, dots, and hyphens.")
        themes = metadata.get("themes", previous.get("themes", []))
        if not isinstance(themes, list) or len(themes) > 25:
            raise AudioLibraryError("Choose zero to 25 theme associations.")
        known_themes = set(creative_resources.THEME_PROFILES)
        if any(not isinstance(theme, str) or theme not in known_themes for theme in themes):
            raise AudioLibraryError("An asset is associated with an unknown theme.")
        previous_themes = previous.get("themes", [])
        if not isinstance(previous_themes, list):
            previous_themes = []
        selectable_themes = {
            theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if profile.get("selectable") is True
        }
        if any(
            theme not in selectable_themes and theme not in previous_themes
            for theme in themes
        ):
            raise AudioLibraryError(
                "New recordings can only be associated with an active canonical theme."
            )
        themes = list(dict.fromkeys(themes))
        tags = _bounded_string_list(
            metadata.get("tags", previous.get("tags", [])),
            "Tags",
            maximum_items=20,
            maximum_length=40,
        )
        characters = _bounded_string_list(
            metadata.get("characters", previous.get("characters", [])),
            "Character associations",
            maximum_items=20,
            maximum_length=80,
        )
        if any(not ASSET_ID_PATTERN.fullmatch(character) for character in characters):
            raise AudioLibraryError("Character associations must use stable character identifiers.")
        interpretations = _bounded_string_list(
            metadata.get(
                "interpretations", previous.get("interpretations", [])
            ),
            "Interpretation restrictions",
            maximum_items=20,
            maximum_length=100,
        )
        if any(not ASSET_ID_PATTERN.fullmatch(item) for item in interpretations):
            raise AudioLibraryError("Interpretation restrictions must use stable identifiers.")
        prohibited_uses = _bounded_string_list(
            metadata.get("prohibited_uses", previous.get("prohibited_uses", [])),
            "Prohibited uses",
            maximum_items=10,
            maximum_length=160,
        )
        override_asset_ids = _bounded_string_list(
            metadata.get("overrides", previous.get("overrides", [])),
            "Theme-specific overrides",
            maximum_items=20,
            maximum_length=100,
        )
        if any(not ASSET_ID_PATTERN.fullmatch(item) for item in override_asset_ids):
            raise AudioLibraryError("Theme-specific overrides must use stable asset identifiers.")
        speech_behavior = metadata.get(
            "speech_overlap_behavior",
            previous.get("speech_overlap_behavior", "duck_under_dialogue"),
        )
        if (
            not isinstance(speech_behavior, str)
            or speech_behavior not in SPEECH_OVERLAP_BEHAVIORS
        ):
            raise AudioLibraryError("Choose a supported speech-overlap behaviour.")
        loop_suitable = metadata.get(
            "loop_suitable", previous.get("loop_suitable", False)
        )
        enabled = metadata.get("enabled", previous.get("enabled", True))
        owner_supplied = metadata.get(
            "owner_supplied", previous.get("owner_supplied", True)
        )
        puzzle_safety = metadata.get(
            "puzzle_safety", previous.get("puzzle_safety", "not_verified")
        )
        if type(loop_suitable) is not bool:
            raise AudioLibraryError("Loop suitability must be enabled or disabled.")
        if type(enabled) is not bool:
            raise AudioLibraryError("Enabled state must be enabled or disabled.")
        if type(owner_supplied) is not bool:
            raise AudioLibraryError("Source ownership must be selected.")
        if owner_supplied:
            display_name = title_case_display_name(display_name)
        if (
            not isinstance(puzzle_safety, str)
            or puzzle_safety not in PUZZLE_SAFETY_STATUSES
        ):
            raise AudioLibraryError("Puzzle-sound validation status is invalid.")
        if category != "puzzle_sound":
            puzzle_safety = "not_verified"
        fades = metadata.get(
            "fade_preferences", previous.get("fade_preferences", {})
        )
        if not isinstance(fades, dict) or set(fades) - {"in_seconds", "out_seconds"}:
            raise AudioLibraryError("Fade preferences are invalid.")
        fade_preferences = {
            "in_seconds": _finite_number(
                fades.get("in_seconds", 0.0), "Fade-in", 0.0, 30.0
            ),
            "out_seconds": _finite_number(
                fades.get("out_seconds", 0.0), "Fade-out", 0.0, 30.0
            ),
        }
        duration_limits = metadata.get(
            "suggested_duration_limits",
            previous.get("suggested_duration_limits", {}),
        )
        if (
            not isinstance(duration_limits, dict)
            or set(duration_limits) - {"minimum_seconds", "maximum_seconds"}
        ):
            raise AudioLibraryError("Suggested duration limits are invalid.")
        minimum_duration = _finite_number(
            duration_limits.get("minimum_seconds", 0.0),
            "Minimum duration",
            0.0,
            MAX_ASSET_DURATION_SECONDS,
        )
        maximum_duration = _finite_number(
            duration_limits.get("maximum_seconds", MAX_ASSET_DURATION_SECONDS),
            "Maximum duration",
            0.1,
            MAX_ASSET_DURATION_SECONDS,
        )
        if maximum_duration < minimum_duration:
            raise AudioLibraryError("Maximum duration must not be shorter than minimum duration.")
        default_playback_duration = metadata.get(
            "default_playback_duration_seconds",
            previous.get("default_playback_duration_seconds"),
        )
        if default_playback_duration is not None:
            default_playback_duration = _finite_number(
                default_playback_duration,
                "Default playback duration",
                0.1,
                MAX_CUE_DURATION_SECONDS,
            )
        speech_key = _bounded_text(
            metadata.get("speech_key", previous.get("speech_key", "")),
            "Reusable speech key",
            80,
        )
        speech_text_sha256 = _bounded_text(
            metadata.get(
                "speech_text_sha256", previous.get("speech_text_sha256", "")
            ),
            "Reusable speech text hash",
            64,
        )
        speech_text = _bounded_text(
            metadata.get("speech_text", previous.get("speech_text", "")),
            "Reusable speech wording",
            800,
        )
        speech_voice = _bounded_text(
            metadata.get("speech_voice", previous.get("speech_voice", "")),
            "Reusable speech voice",
            40,
        )
        phrase_metadata = self._validate_voice_phrase_metadata(
            metadata,
            previous,
            category,
            asset_id,
        )
        if category == "reusable_speech" and phrase_metadata is None:
            expected_speech_hash = reusable_speech_text_sha256(speech_text)
            if (
                not isinstance(speech_key, str)
                or speech_key not in REUSABLE_SPEECH_KEYS
                or not speech_text
                or speech_text_sha256 != expected_speech_hash
                or speech_voice != "Kore"
            ):
                raise AudioLibraryError(
                    "Reusable speech needs its exact wording, a supported message key, and Kore voice."
                )
        elif phrase_metadata is not None:
            speech_key = ""
            speech_text_sha256 = ""
            speech_text = ""
            speech_voice = ""
        else:
            speech_key = ""
            speech_text_sha256 = ""
            speech_text = ""
            speech_voice = ""
        source_relevance = metadata.get(
            "source_relevance",
            previous.get(
                "source_relevance",
                {
                    "status": "not_assessed",
                    "score": 0.0,
                    "matched_required_concepts": [],
                    "missing_required_concepts": [],
                    "matched_preferred_concepts": [],
                    "incompatible_concepts": [],
                    "metadata_fields_considered": [],
                    "uncertainty": "",
                },
            ),
        )
        relevance_fields = {
            "status",
            "score",
            "matched_required_concepts",
            "matched_required_concept_count",
            "missing_required_concepts",
            "matched_preferred_concepts",
            "matched_preferred_concept_count",
            "incompatible_concepts",
            "metadata_fields_considered",
            "uncertainty",
        }
        relevance_statuses = {
            "not_assessed",
            "metadata_match",
            "insufficient_metadata",
            "incompatible_metadata",
        }
        if (
            not isinstance(source_relevance, dict)
            or set(source_relevance) - relevance_fields
            or source_relevance.get("status", "not_assessed")
            not in relevance_statuses
        ):
            raise AudioLibraryError("Source relevance metadata is invalid.")
        matched_required_concept_count = source_relevance.get(
            "matched_required_concept_count", 0
        )
        matched_preferred_concept_count = source_relevance.get(
            "matched_preferred_concept_count", 0
        )
        if any(
            type(count) is not int or not 0 <= count <= 20
            for count in (
                matched_required_concept_count,
                matched_preferred_concept_count,
            )
        ):
            raise AudioLibraryError("Source relevance concept counts are invalid.")
        source_relevance = {
            "status": source_relevance.get("status", "not_assessed"),
            "score": _finite_number(
                source_relevance.get("score", 0.0),
                "Source relevance score",
                0.0,
                1.0,
            ),
            "matched_required_concepts": _bounded_string_list(
                source_relevance.get("matched_required_concepts", []),
                "Matched source concepts",
                maximum_items=20,
                maximum_length=200,
            ),
            "matched_required_concept_count": matched_required_concept_count,
            "missing_required_concepts": _bounded_string_list(
                source_relevance.get("missing_required_concepts", []),
                "Missing source concepts",
                maximum_items=20,
                maximum_length=200,
            ),
            "matched_preferred_concepts": _bounded_string_list(
                source_relevance.get("matched_preferred_concepts", []),
                "Preferred source concepts",
                maximum_items=20,
                maximum_length=200,
            ),
            "matched_preferred_concept_count": matched_preferred_concept_count,
            "incompatible_concepts": _bounded_string_list(
                source_relevance.get("incompatible_concepts", []),
                "Incompatible source concepts",
                maximum_items=20,
                maximum_length=200,
            ),
            "metadata_fields_considered": _bounded_string_list(
                source_relevance.get("metadata_fields_considered", []),
                "Source metadata fields",
                maximum_items=10,
                maximum_length=80,
            ),
            "uncertainty": _bounded_text(
                source_relevance.get("uncertainty", ""),
                "Source relevance uncertainty",
                300,
            ),
        }
        source_url = _bounded_text(
            metadata.get("source_url", previous.get("source_url", "")),
            "Source URL",
            500,
        )
        if source_url and not source_url.startswith("https://"):
            raise AudioLibraryError("Source URLs must use HTTPS.")
        source_categories = _bounded_string_list(
            metadata.get("source_categories", previous.get("source_categories", [])),
            "Source categories",
            maximum_items=20,
            maximum_length=160,
        )
        source_prompt = _bounded_text(
            metadata.get("source_prompt", previous.get("source_prompt", "")),
            "Source generation prompt",
            2000,
        )
        source_prompt_sha256 = _bounded_text(
            metadata.get(
                "source_prompt_sha256",
                previous.get("source_prompt_sha256", ""),
            ),
            "Source prompt hash",
            64,
        )
        if source_prompt_sha256 and (
            not re.fullmatch(r"[a-f0-9]{64}", source_prompt_sha256)
            or not source_prompt
            or hashlib.sha256(source_prompt.encode("utf-8")).hexdigest()
            != source_prompt_sha256
        ):
            raise AudioLibraryError("Source generation prompt integrity is invalid.")
        source_title = _bounded_text(
            metadata.get("source_title", previous.get("source_title", "")),
            "Original source title",
            240,
        )
        source_description = _bounded_text(
            metadata.get(
                "source_description",
                previous.get("source_description", ""),
            ),
            "Original source description",
            1500,
        )
        source_creator = _bounded_text(
            metadata.get("source_creator", previous.get("source_creator", "")),
            "Source creator",
            300,
        )
        source_provider = _bounded_text(
            metadata.get("source_provider", previous.get("source_provider", "")),
            "Source provider",
            80,
        )
        source_licence = _bounded_text(
            metadata.get("source_licence", previous.get("source_licence", "")),
            "Source licence",
            300,
        )
        modification_notice = _bounded_text(
            metadata.get(
                "modification_notice",
                previous.get("modification_notice", ""),
            ),
            "Source modification notice",
            500,
        )
        provenance_fields = (
            "source",
            "source_url",
            "source_title",
            "source_description",
            "source_categories",
            "source_creator",
            "source_provider",
            "source_licence",
            "attribution",
            "licence",
            "modification_notice",
        )
        provenance_changed = bool(previous) and any(
            key in metadata and metadata[key] != previous.get(key)
            for key in provenance_fields
        )
        if provenance_changed and "source_relevance" not in metadata:
            source_relevance = {
                "status": "not_assessed",
                "score": 0.0,
                "matched_required_concepts": [],
                "missing_required_concepts": [],
                "matched_preferred_concepts": [],
                "incompatible_concepts": [],
                "metadata_fields_considered": [],
                "uncertainty": (
                    "Source metadata was edited by the owner and has not been "
                    "re-assessed automatically."
                ),
            }
        return {
            "display_name": display_name,
            "category": category,
            "themes": themes,
            "tags": tags,
            "characters": characters,
            "interpretations": interpretations,
            "description": _bounded_text(
                metadata.get("description", previous.get("description", "")),
                "Audible description",
                MAX_ASSET_DESCRIPTION,
            ),
            "intended_use": _bounded_text(
                metadata.get("intended_use", previous.get("intended_use", "")),
                "Intended use",
                MAX_ASSET_DESCRIPTION,
            ),
            "prohibited_uses": prohibited_uses,
            "default_gain_db": _finite_number(
                metadata.get(
                    "default_gain_db",
                    previous.get(
                        "default_gain_db",
                        -16.0
                        if category in {"music", "musical_transition"}
                        else -2.0
                        if category in {"ambience", "weather"}
                        else -10.0,
                    ),
                ),
                "Default gain",
                -36.0,
                6.0,
            ),
            "loop_suitable": loop_suitable,
            "fade_preferences": fade_preferences,
            "speech_overlap_behavior": speech_behavior,
            "puzzle_safety": puzzle_safety,
            "suggested_duration_limits": {
                "minimum_seconds": minimum_duration,
                "maximum_seconds": maximum_duration,
            },
            "default_playback_duration_seconds": default_playback_duration,
            "alternative_group": _bounded_text(
                metadata.get(
                    "alternative_group", previous.get("alternative_group", "")
                ),
                "Alternative group",
                100,
            ),
            "selection_weight": _finite_number(
                metadata.get("selection_weight", previous.get("selection_weight", 1.0)),
                "Selection weight",
                0.1,
                10.0,
            ),
            "enabled": enabled,
            "source": _bounded_text(
                metadata.get("source", previous.get("source", "Owner supplied")),
                "Source",
                200,
            ),
            "source_url": source_url,
            "source_title": source_title,
            "source_description": source_description,
            "source_categories": source_categories,
            "source_creator": source_creator,
            "source_provider": source_provider,
            "source_licence": source_licence,
            "source_prompt": source_prompt,
            "source_prompt_sha256": source_prompt_sha256,
            "source_relevance": source_relevance,
            "technical_validation_status": _bounded_text(
                metadata.get(
                    "technical_validation_status",
                    previous.get("technical_validation_status", "not_assessed"),
                ),
                "Source technical validation status",
                40,
            ),
            "modification_notice": modification_notice,
            "attribution": _bounded_text(
                metadata.get("attribution", previous.get("attribution", "")),
                "Attribution",
                300,
            ),
            "licence": _bounded_text(
                metadata.get("licence", previous.get("licence", "Owner supplied")),
                "Licence",
                200,
            ),
            "owner_supplied": owner_supplied,
            "overrides": override_asset_ids,
            "speech_key": speech_key,
            "speech_text_sha256": speech_text_sha256,
            "speech_text": speech_text,
            "speech_voice": speech_voice,
            **(
                phrase_metadata
                if phrase_metadata is not None
                else {
                    "phrase_slot": "",
                    "theme_scope": "",
                    "role": "",
                    "character_id": "",
                    "voice_id": "",
                    "tts_model": "",
                    "spoken_text": "",
                    "performance_direction": "",
                }
            ),
        }

    @staticmethod
    def _validate_voice_phrase_metadata(metadata, previous, category, asset_id):
        phrase_fields = {
            "phrase_slot",
            "theme_scope",
            "role",
            "character_id",
            "voice_id",
            "tts_model",
            "spoken_text",
            "performance_direction",
        }
        values = {
            key: metadata.get(key, previous.get(key, ""))
            for key in phrase_fields
        }
        if not any(value is not None and value != "" for value in values.values()):
            return None
        if category != "reusable_speech":
            raise AudioLibraryError(
                "Structured voice phrase metadata requires the reusable_speech category."
            )
        phrase_slot = _bounded_text(values["phrase_slot"], "Phrase slot", 40, required=True)
        theme_scope = _bounded_text(values["theme_scope"], "Phrase theme scope", 80, required=True)
        role = _bounded_text(values["role"], "Phrase role", 20, required=True)
        character_id = _bounded_text(
            values["character_id"], "Phrase character ID", 80, required=True
        )
        voice_id = _bounded_text(values["voice_id"], "Phrase voice ID", 120, required=True)
        tts_model = _bounded_text(values["tts_model"], "Phrase TTS model", 80, required=True)
        spoken_text = _bounded_text(
            values["spoken_text"], "Phrase spoken text", 800, required=True
        )
        raw_direction = values["performance_direction"]
        if (
            isinstance(raw_direction, str)
            and len(raw_direction.strip()) > 2000
        ):
            raise AudioLibraryError(
                "Phrase performance direction must contain no more than 2,000 characters."
            )
        performance_direction = _bounded_text(
            raw_direction,
            "Phrase performance direction",
            2000,
        )
        if phrase_slot not in VOICE_PHRASE_SLOTS:
            raise AudioLibraryError("Choose a supported reusable voice phrase slot.")
        active_themes = {
            theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if isinstance(profile, dict) and profile.get("selectable") is True
        }
        if (
            theme_scope != "generic"
            and theme_scope not in active_themes
            and theme_scope != previous.get("theme_scope")
        ):
            raise AudioLibraryError(
                "Choose generic scope or an active canonical theme."
            )
        if role not in {"operator", "character", "narrator"}:
            raise AudioLibraryError(
                "Phrase role must be operator, character, or narrator."
            )
        if role == "operator" and not performance_direction:
            raise AudioLibraryError(
                "Operator phrases require a performance direction."
            )
        if tts_model not in VOICE_PHRASE_MODELS:
            raise AudioLibraryError("Choose one of the supported Gemini 3.8 TTS models.")
        if role == "operator":
            if character_id != "operator" or voice_id != "Kore":
                raise AudioLibraryError(
                    "Operator phrases require character_id operator and Kore voice."
                )
        elif (
            character_id == "operator"
            or not re.fullmatch(r"[a-z0-9]+(?:[_-][a-z0-9]+)*", character_id)
            or voice_id == "Kore"
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", voice_id)
        ):
            raise AudioLibraryError(
                "Character phrases require a stable character ID and a non-Kore voice."
            )
        slug = str(asset_id or "").rsplit(".", 1)[-1]
        if not re.fullmatch(r"[a-z0-9]+(?:[_-][a-z0-9]+)*", slug):
            raise AudioLibraryError("The reusable phrase asset ID has an invalid slug.")
        scope_segment = "generic" if theme_scope == "generic" else theme_scope
        expected_asset_id = (
            f"operator.{phrase_slot}.{scope_segment}.{slug}"
            if role == "operator"
            else (
                f"{role}.{character_id}.{phrase_slot}."
                f"{scope_segment}.{slug}"
            )
        )
        if asset_id != expected_asset_id:
            raise AudioLibraryError(
                "The reusable phrase asset ID does not match its structured naming convention."
            )
        return {
            "phrase_slot": phrase_slot,
            "theme_scope": theme_scope,
            "role": role,
            "character_id": character_id,
            "voice_id": voice_id,
            "tts_model": tts_model,
            "spoken_text": spoken_text,
            "performance_direction": performance_direction,
        }

    def _seed_starters(self):
        for seed in _STARTER_ASSETS:
            asset_id = seed["id"]
            if asset_id not in {asset["id"] for asset in self._read_catalog()["assets"]}:
                variant_id = _OFFLINE_STARTER_VARIANTS.get(asset_id)
                variant = OFFLINE_FOLEY_BY_ID.get(variant_id)
                content = (
                    generate_offline_foley_wav(variant_id)
                    if variant_id is not None
                    else _pcm_wav_bytes(_procedural_samples(asset_id))
                )
                metadata = {
                    **seed,
                    "display_name": title_case_display_name(
                        seed["display_name"]
                    ),
                    "source": "Bundled original procedural recording",
                    "attribution": "Generated by BooMyers Mystery Phone's original procedural starter renderer.",
                    "licence": "Original procedural sound; no third-party recording or composition.",
                    "owner_supplied": False,
                    "default_gain_db": (
                        -6.0 if seed["category"] == "puzzle_sound"
                        else -16.0
                        if seed["category"] in {"music", "musical_transition"}
                        else -2.0
                        if seed["category"] in {"ambience", "weather"}
                        else -10.0
                    ),
                    "fade_preferences": {"in_seconds": 0.05, "out_seconds": 0.1},
                    "suggested_duration_limits": {
                        "minimum_seconds": 0.0,
                        "maximum_seconds": min(8.0, MAX_ASSET_DURATION_SECONDS),
                    },
                }
                if variant is not None:
                    offline_metadata = _offline_foley_metadata(variant)
                    for field in (
                        "fade_preferences",
                        "source",
                        "source_description",
                        "source_creator",
                        "source_licence",
                        "technical_validation_status",
                        "attribution",
                        "licence",
                    ):
                        metadata[field] = offline_metadata[field]
                self.add_recording(asset_id, content, f"{asset_id}.wav", metadata)
        self._seed_offline_foley()
        self._upgrade_legacy_starters()
        self._upgrade_legacy_ringtone()
        self._normalize_builtin_titles()

    def _normalize_builtin_titles(self):
        names = {
            seed["id"]: title_case_display_name(seed["display_name"])
            for seed in _STARTER_ASSETS
        }
        names.update({
            variant["id"]: title_case_display_name(
                variant["display_name"]
            )
            for variant in OFFLINE_FOLEY_VARIANTS
        })
        for asset_id, title in names.items():
            asset = self.get_asset(asset_id)
            if (
                asset is None
                or asset.get("owner_supplied") is not False
                or asset.get("display_name") == title
            ):
                continue
            self.update_metadata(
                asset_id,
                {"display_name": title},
                expected_metadata_revision=asset["metadata_revision"],
            )

    def _seed_offline_foley(self):
        for variant in OFFLINE_FOLEY_VARIANTS:
            asset_id = variant["id"]
            if asset_id.startswith("core_foley.") and not (
                CORE_FOLEY_ASSET_ID_PATTERN.fullmatch(asset_id)
            ):
                raise AudioLibraryError(
                    "Built-in core Foley IDs must use "
                    "core_foley.sfx.<snake_case_name>."
                )
            current = self.get_asset(asset_id)
            if current is not None and (
                current.get("owner_supplied") is not False
                or current.get("metadata_revision") != 1
            ):
                continue
            content = generate_offline_foley_wav(asset_id)
            if current is None:
                self.add_recording(
                    asset_id,
                    content,
                    f"{asset_id}.wav",
                    _offline_foley_metadata(variant),
                )
            elif current.get("content_sha256") != _sha256(content):
                self.replace_recording(
                    asset_id,
                    content,
                    f"{asset_id}.wav",
                    expected_metadata_revision=current["metadata_revision"],
                    replacement_metadata=_offline_foley_metadata(variant),
                )

    def _upgrade_legacy_ringtone(self):
        asset_id = "shared.ringtone.rotary_twin_bell"
        current = self.get_asset(asset_id)
        if (
            current is not None
            and (
                current.get("owner_supplied") is not False
                or current.get("metadata_revision") != 1
            )
        ):
            return
        if __package__:
            from .prepared_fixture import rotary_twin_bell_wav
        else:
            from prepared_fixture import rotary_twin_bell_wav
        content = rotary_twin_bell_wav()
        if current is None:
            self.add_recording(
                asset_id,
                content,
                "rotary-twin-bell.wav",
                _offline_ringtone_metadata(),
            )
            return
        if current.get("content_sha256") == _sha256(content):
            return
        self.replace_recording(
            asset_id,
            content,
            "rotary-twin-bell.wav",
            expected_metadata_revision=current["metadata_revision"],
            replacement_metadata=_offline_ringtone_metadata(),
        )

    def _upgrade_legacy_starters(self):
        for asset_id, variant_id in _OFFLINE_STARTER_VARIANTS.items():
            current = self.get_asset(asset_id)
            if (
                current is None
                or current.get("owner_supplied") is not False
                or current.get("metadata_revision") != 1
            ):
                continue
            content = generate_offline_foley_wav(variant_id)
            if current.get("content_sha256") == _sha256(content):
                continue
            variant = OFFLINE_FOLEY_BY_ID[variant_id]
            replacement_metadata = dict(current)
            offline_metadata = _offline_foley_metadata(variant)
            for field in (
                "fade_preferences",
                "source",
                "source_description",
                "source_creator",
                "source_licence",
                "technical_validation_status",
                "attribution",
                "licence",
                "owner_supplied",
            ):
                replacement_metadata[field] = offline_metadata[field]
            replacement_metadata.update({
                "source_url": "",
                "source_title": "",
                "source_categories": [],
                "source_prompt": "",
                "source_prompt_sha256": "",
                "source_relevance": {
                    "status": "not_assessed",
                    "score": 0.0,
                    "matched_required_concepts": [],
                    "missing_required_concepts": [],
                    "matched_preferred_concepts": [],
                    "incompatible_concepts": [],
                    "metadata_fields_considered": [],
                    "uncertainty": "",
                },
            })
            self.replace_recording(
                asset_id,
                content,
                f"{asset_id}.wav",
                expected_metadata_revision=current["metadata_revision"],
                replacement_metadata=replacement_metadata,
            )

    def _catalog(self):
        return self._read_catalog()

    @staticmethod
    def _source_provenance(asset):
        return {
            key: json.loads(json.dumps(asset.get(key, default)))
            for key, default in {
                "source": "",
                "source_url": "",
                "source_title": "",
                "source_description": "",
                "source_categories": [],
                "source_creator": "",
                "source_provider": "",
                "source_licence": "",
                "source_prompt": "",
                "source_prompt_sha256": "",
                "source_relevance": {
                    "status": "not_assessed",
                    "score": 0.0,
                    "matched_required_concepts": [],
                    "missing_required_concepts": [],
                    "matched_preferred_concepts": [],
                    "incompatible_concepts": [],
                    "metadata_fields_considered": [],
                    "uncertainty": "",
                },
                "technical_validation_status": "not_assessed",
                "modification_notice": "",
                "attribution": "",
                "licence": "",
                "owner_supplied": False,
            }.items()
        }

    def list_assets(self, include_disabled=True):
        with self._lock:
            assets = self._catalog()["assets"]
            return [
                json.loads(json.dumps(asset))
                for asset in assets
                if include_disabled or asset["enabled"]
            ]

    def get_asset(self, asset_id):
        with self._lock:
            for asset in self._catalog()["assets"]:
                if asset["id"] == asset_id:
                    return json.loads(json.dumps(asset))
        return None

    def _next_revision(self, asset, content_hash, master_ref, telephone_ref, technical):
        revision_number = asset["revision"] + 1
        revision = {
            "revision": revision_number,
            "content_sha256": content_hash,
            "file_reference": master_ref,
            "telephone_file_reference": telephone_ref,
            "technical_metadata": technical,
            "source_provenance": self._source_provenance(asset),
            "created_at": _now(),
        }
        updated = dict(asset)
        updated.update({
            "revision": revision_number,
            "metadata_revision": asset.get("metadata_revision", 1) + 1,
            "content_sha256": content_hash,
            "file_reference": master_ref,
            "telephone_file_reference": telephone_ref,
            "technical_metadata": technical,
            "updated_at": _now(),
            "revisions": [*asset["revisions"], revision],
        })
        return updated

    def add_recording(
        self,
        asset_id,
        content,
        filename,
        metadata,
        telephone_gain_db=0.0,
        approval_status=None,
        _automatic_phrase_approval=False,
        _automatic_telephone_calibration=False,
    ):
        if not isinstance(asset_id, str) or not ASSET_ID_PATTERN.fullmatch(asset_id):
            raise AudioLibraryError("Asset ID must use lowercase letters, numbers, dots, underscores, or hyphens.")
        if approval_status not in {None, "approved"}:
            raise AudioLibraryError("Generated recordings can only be explicitly approved.")
        if _automatic_phrase_approval and (
            approval_status is not None
            or not isinstance(metadata, dict)
            or not metadata.get("phrase_slot")
        ):
            raise AudioLibraryError(
                "Automatic phrase approval requires structured reusable voice metadata."
            )
        if type(_automatic_telephone_calibration) is not bool:
            raise AudioLibraryError(
                "Automatic telephone calibration must be enabled or disabled."
            )
        with self._lock:
            catalog = self._catalog()
            if any(asset["id"] == asset_id for asset in catalog["assets"]):
                raise AudioLibraryError("That stable asset ID is already in use.")
            if len(catalog["assets"]) >= MAX_ASSET_COUNT:
                raise AudioLibraryError("The audio catalogue has reached its asset limit.")
            source_clipped_fraction = None
            if _automatic_phrase_approval or _automatic_telephone_calibration:
                telephone_gain_db, source_clipped_fraction = (
                    self._automatic_phrase_telephone_settings(
                        content, filename, telephone_gain_db
                    )
                )
            content_hash, master_ref, telephone_ref, technical = self._store_upload(
                content, filename, telephone_gain_db
            )
            if _automatic_phrase_approval or _automatic_telephone_calibration:
                self._record_automatic_phrase_settings(
                    technical, telephone_gain_db, source_clipped_fraction
                )
            quality = technical.get("quality", {})
            if (
                not _automatic_phrase_approval
                and approval_status == "approved"
                and quality.get("status") != "valid"
            ):
                raise AudioQualityError(
                    "The generated recording did not meet the approved telephone quality envelope.",
                    diagnostics=quality,
                )
            if _automatic_phrase_approval:
                if quality.get("status") == "valid":
                    technical["approval_status"] = "approved"
                else:
                    metadata = dict(metadata)
                    metadata["enabled"] = False
                    technical["approval_status"] = "needs_review"
                    technical["quality_review_reason"] = (
                        "Generated phrase failed telephone quality checks: "
                        f"{quality.get('status', 'unknown')}."
                    )
            elif quality.get("status") not in {None, "valid"}:
                metadata = dict(metadata)
                metadata["enabled"] = False
                technical["approval_status"] = "needs_review"
                technical["quality_review_reason"] = (
                    "Telephone derivative quality status "
                    f"{quality.get('status')}; peak {quality.get('peak_dbfs')} "
                    "dBFS, RMS "
                    f"{quality.get('rms_dbfs')} dBFS, clipped fraction "
                    f"{quality.get('clipped_fraction')}."
                )
            elif _automatic_telephone_calibration:
                metadata = dict(metadata)
                metadata["enabled"] = False
                technical["approval_status"] = "needs_review"
            elif approval_status == "approved":
                technical["approval_status"] = "approved"
            editable = self._validate_editable_metadata(
                metadata,
                asset_id=asset_id,
            )
            if editable["suggested_duration_limits"]["maximum_seconds"] < technical["duration_seconds"]:
                raise AudioLibraryError("The recording exceeds its suggested duration limit.")
            revision = {
                "revision": 1,
                "content_sha256": content_hash,
                "file_reference": master_ref,
                "telephone_file_reference": telephone_ref,
                "technical_metadata": technical,
                "source_provenance": self._source_provenance(editable),
                "created_at": _now(),
            }
            asset = {
                "id": asset_id,
                "metadata_revision": 1,
                **editable,
                "revision": 1,
                "content_sha256": content_hash,
                "file_reference": master_ref,
                "telephone_file_reference": telephone_ref,
                "technical_metadata": technical,
                "created_at": _now(),
                "updated_at": _now(),
                "revisions": [revision],
            }
            catalog["assets"].append(asset)
            self._write_catalog(catalog)
            return json.loads(json.dumps(asset))

    def add_reusable_voice_phrase(self, asset_id, content, filename, metadata):
        return self.add_recording(
            asset_id,
            content,
            filename,
            metadata,
            _automatic_phrase_approval=True,
        )

    def add_generated_sound_effect(self, asset_id, content, filename, metadata):
        return self.add_recording(
            asset_id,
            content,
            filename,
            metadata,
            _automatic_telephone_calibration=True,
        )

    def replace_recording(
        self,
        asset_id,
        content,
        filename,
        expected_metadata_revision=None,
        *,
        telephone_gain_db=0.0,
        approval_status=None,
        replacement_metadata=None,
        _automatic_phrase_approval=False,
    ):
        if approval_status not in {None, "approved"}:
            raise AudioLibraryError("Generated recordings can only be explicitly approved.")
        if _automatic_phrase_approval and (
            approval_status is not None
            or not isinstance(replacement_metadata, dict)
            or not replacement_metadata.get("phrase_slot")
        ):
            raise AudioLibraryError(
                "Automatic phrase approval requires structured reusable voice metadata."
            )
        with self._lock:
            catalog = self._catalog()
            index = next(
                (i for i, asset in enumerate(catalog["assets"]) if asset["id"] == asset_id),
                None,
            )
            if index is None:
                raise AudioLibraryError("The requested asset does not exist.")
            old_asset = catalog["assets"][index]
            if (
                expected_metadata_revision is not None
                and expected_metadata_revision != old_asset["metadata_revision"]
            ):
                raise AudioLibraryConflict(
                    "This recording changed in another session. Reload it before replacing."
                )
            source_clipped_fraction = None
            if _automatic_phrase_approval:
                telephone_gain_db, source_clipped_fraction = (
                    self._automatic_phrase_telephone_settings(
                        content, filename, telephone_gain_db
                    )
                )
            content_hash, master_ref, telephone_ref, technical = self._store_upload(
                content, filename, telephone_gain_db
            )
            if _automatic_phrase_approval:
                self._record_automatic_phrase_settings(
                    technical, telephone_gain_db, source_clipped_fraction
                )
            quality = technical.get("quality", {})
            if (
                not _automatic_phrase_approval
                and approval_status == "approved"
                and quality.get("status") != "valid"
            ):
                raise AudioQualityError(
                    "The generated recording did not meet the approved telephone quality envelope.",
                    diagnostics=quality,
                )
            if (
                old_asset["suggested_duration_limits"]["maximum_seconds"]
                < technical["duration_seconds"]
            ):
                raise AudioLibraryError("The replacement exceeds the asset's duration limit.")
            previous_revisions = [
                dict(revision) for revision in old_asset["revisions"]
            ]
            for revision in previous_revisions:
                if (
                    revision.get("revision") == old_asset["revision"]
                    and "source_provenance" not in revision
                ):
                    revision["source_provenance"] = self._source_provenance(old_asset)
            updated_metadata = dict(old_asset)
            updated_metadata["revisions"] = previous_revisions
            if replacement_metadata is None:
                updated_metadata.update(
                    {
                        "source": "Owner replacement; provenance pending verification",
                        "source_url": "",
                        "source_title": "",
                        "source_description": "",
                        "source_categories": [],
                        "source_creator": "",
                        "source_licence": "",
                        "source_prompt": "",
                        "source_prompt_sha256": "",
                        "source_relevance": {
                            "status": "not_assessed",
                            "score": 0.0,
                            "matched_required_concepts": [],
                            "missing_required_concepts": [],
                            "matched_preferred_concepts": [],
                            "incompatible_concepts": [],
                            "metadata_fields_considered": [],
                            "uncertainty": (
                                "The recording was replaced by the owner; its source "
                                "metadata has not been independently assessed."
                            ),
                        },
                        "technical_validation_status": "valid",
                        "modification_notice": (
                            "Recording replaced by the owner; confirm the new source, "
                            "licence and attribution before distribution."
                        ),
                        "attribution": "",
                        "licence": "Owner supplied; verify distribution rights.",
                        "owner_supplied": True,
                    }
                )
            else:
                editable = self._validate_editable_metadata(
                    replacement_metadata, old_asset
                )
                updated_metadata.update(editable)
                if _automatic_phrase_approval and quality.get("status") == "valid":
                    updated_metadata["enabled"] = True
                    technical["approval_status"] = "approved"
                elif _automatic_phrase_approval:
                    updated_metadata["enabled"] = False
                    technical["approval_status"] = "needs_review"
                    technical["quality_review_reason"] = (
                        "Generated phrase failed telephone quality checks: "
                        f"{quality.get('status', 'unknown')}."
                    )
                elif quality.get("status") not in {None, "valid"}:
                    updated_metadata["enabled"] = False
                    technical["approval_status"] = "needs_review"
                    technical["quality_review_reason"] = (
                        "Telephone derivative did not meet the approved quality envelope."
                    )
                elif approval_status == "approved":
                    technical["approval_status"] = "approved"
            updated = self._next_revision(
                updated_metadata,
                content_hash,
                master_ref,
                telephone_ref,
                technical,
            )
            self._validate_catalog_asset(updated)
            catalog["assets"][index] = updated
            self._write_catalog(catalog)
            return json.loads(json.dumps(updated))

    def replace_reusable_voice_phrase(
        self, asset_id, content, filename, expected_metadata_revision, metadata
    ):
        return self.replace_recording(
            asset_id,
            content,
            filename,
            expected_metadata_revision=expected_metadata_revision,
            replacement_metadata=metadata,
            _automatic_phrase_approval=True,
        )

    def update_metadata(
        self, asset_id, metadata, expected_metadata_revision=None
    ):
        with self._lock:
            catalog = self._catalog()
            index = next(
                (i for i, asset in enumerate(catalog["assets"]) if asset["id"] == asset_id),
                None,
            )
            if index is None:
                raise AudioLibraryError("The requested asset does not exist.")
            old_asset = catalog["assets"][index]
            if (
                expected_metadata_revision is not None
                and expected_metadata_revision != old_asset["metadata_revision"]
            ):
                raise AudioLibraryConflict(
                    "This recording changed in another session. Reload it before editing."
                )
            updated = dict(old_asset)
            updated.update(self._validate_editable_metadata(metadata, old_asset))
            updated["metadata_revision"] = old_asset["metadata_revision"] + 1
            if (
                updated["suggested_duration_limits"]["maximum_seconds"]
                < updated["technical_metadata"]["duration_seconds"]
            ):
                raise AudioLibraryError(
                    "Maximum duration cannot be shorter than the current recording."
                )
            updated["revisions"] = [
                dict(revision) for revision in old_asset["revisions"]
            ]
            updated["revisions"][-1]["source_provenance"] = (
                self._source_provenance(updated)
            )
            updated["updated_at"] = _now()
            self._validate_catalog_asset(updated)
            catalog["assets"][index] = updated
            self._write_catalog(catalog)
            return json.loads(json.dumps(updated))

    def approve_asset(self, asset_id, expected_metadata_revision=None):
        with self._lock:
            catalog = self._catalog()
            index = next(
                (i for i, asset in enumerate(catalog["assets"]) if asset["id"] == asset_id),
                None,
            )
            if index is None:
                raise AudioLibraryError("The requested asset does not exist.")
            old_asset = catalog["assets"][index]
            if (
                expected_metadata_revision is not None
                and expected_metadata_revision != old_asset["metadata_revision"]
            ):
                raise AudioLibraryConflict(
                    "This recording changed in another session. Reload it before approving."
                )
            technical = old_asset.get("technical_metadata", {})
            if not isinstance(technical, dict):
                raise AudioQualityError(
                    "This recording has no verified telephone-quality details and cannot be approved."
                )
            quality = technical.get("quality", {})
            if not isinstance(quality, dict):
                raise AudioQualityError(
                    "This recording has invalid telephone-quality details and cannot be approved."
                )
            if technical.get("approval_status") != "needs_review":
                raise AudioLibraryConflict(
                    "This recording is no longer waiting for approval. Reload it before continuing."
                )
            quality_status = quality.get("status")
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
                technical.get("validation_status") != "valid"
                or technical.get("telephone_conversion_status") != "valid"
                or not quality_is_approvable
            ):
                raise AudioQualityError(
                    "This recording has not passed telephone-quality checks and cannot be approved."
                )

            updated = dict(old_asset)
            updated["enabled"] = True
            updated["metadata_revision"] = old_asset["metadata_revision"] + 1
            updated["technical_metadata"] = {
                **technical,
                "approval_status": "approved",
            }
            updated["revisions"] = [
                dict(revision) for revision in old_asset["revisions"]
            ]
            updated["revisions"][-1]["technical_metadata"] = dict(
                updated["technical_metadata"]
            )
            updated["revisions"][-1]["source_provenance"] = (
                self._source_provenance(updated)
            )
            updated["updated_at"] = _now()
            self._validate_catalog_asset(updated)
            catalog["assets"][index] = updated
            self._write_catalog(catalog)
            return json.loads(json.dumps(updated))

    def delete_asset(self, asset_id, expected_revision):
        if not isinstance(asset_id, str) or not ASSET_ID_PATTERN.fullmatch(asset_id):
            raise AudioLibraryError("Asset ID is invalid.")
        if type(expected_revision) is not int or expected_revision < 1:
            raise AudioLibraryError("Asset revision is invalid.")

        with self._lock:
            catalog = self._catalog()
            index = next(
                (i for i, asset in enumerate(catalog["assets"]) if asset["id"] == asset_id),
                None,
            )
            if index is None:
                raise AudioLibraryError("The requested asset does not exist.")
            asset = catalog["assets"][index]
            if asset["revision"] != expected_revision:
                raise AudioLibraryConflict(
                    "This recording changed in another session. Reload it before deleting."
                )
            if asset_id.startswith("core_foley."):
                raise AudioLibraryDeletionError(
                    "Built-in sound effects can be disabled but not permanently deleted."
                )

            asset_paths = set()
            remaining_paths = set()
            for asset_index, catalogue_asset in enumerate(catalog["assets"]):
                references = asset_paths if asset_index == index else remaining_paths
                for revision in catalogue_asset["revisions"]:
                    for field in ("file_reference", "telephone_file_reference"):
                        references.add(self._safe_path(revision[field]))

            paths_to_stage = sorted(asset_paths - remaining_paths, key=os.fspath)
            stage_directory = Path(
                tempfile.mkdtemp(prefix=".delete-", dir=self.root / "temporary")
            )
            staged = []

            def restore_staged_files():
                failures = []
                for original, staged_path in reversed(staged):
                    if not staged_path.exists():
                        continue
                    try:
                        original.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(staged_path, original)
                    except OSError as error:
                        failures.append(type(error).__name__)
                try:
                    stage_directory.rmdir()
                except OSError:
                    pass
                return failures

            try:
                for path in paths_to_stage:
                    if not path.exists():
                        continue
                    if not path.is_file():
                        raise OSError("A recording file reference is not a regular file.")
                    staged_path = stage_directory / f"{len(staged):04d}.audio"
                    os.replace(path, staged_path)
                    staged.append((path, staged_path))
            except OSError as error:
                restore_failures = restore_staged_files()
                detail = (
                    " Some staged files could not be restored; preserve the audio "
                    "library and check the Support Report."
                    if restore_failures
                    else " The catalogue entry and recording were left unchanged."
                )
                raise AudioLibraryDeletionError(
                    "Recording files could not be staged for deletion "
                    f"({type(error).__name__})." + detail
                ) from error

            updated_catalog = dict(catalog)
            updated_catalog["assets"] = [
                item for item in catalog["assets"] if item["id"] != asset_id
            ]
            catalogue_write_error = None
            try:
                self._write_catalog(updated_catalog)
            except OSError as error:
                try:
                    catalog_after_write = self._read_catalog()
                except AudioLibraryError:
                    restore_failures = restore_staged_files()
                    detail = (
                        " Staged files could not all be restored; preserve the "
                        "audio library and check the Support Report."
                        if restore_failures
                        else ""
                    )
                    raise AudioLibraryDeletionError(
                        "The catalogue update failed "
                        f"({type(error).__name__}) and its final state could not be verified."
                        + detail
                    ) from error
                if any(item["id"] == asset_id for item in catalog_after_write["assets"]):
                    restore_failures = restore_staged_files()
                    detail = (
                        " Staged files could not all be restored; preserve the "
                        "audio library and check the Support Report."
                        if restore_failures
                        else " The recording remains in the catalogue."
                    )
                    raise AudioLibraryDeletionError(
                        "The catalogue could not be updated "
                        f"({type(error).__name__})." + detail
                    ) from error
                catalogue_write_error = error

            cleanup_errors = []
            for _, staged_path in staged:
                try:
                    staged_path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as error:
                    cleanup_errors.append(type(error).__name__)
            for original in paths_to_stage:
                base_directory = next(
                    (
                        base
                        for base in (
                            self.root / "masters",
                            self.root / "telephone",
                        )
                        if original.is_relative_to(base)
                    ),
                    None,
                )
                if base_directory is None:
                    continue
                parent = original.parent
                while parent != base_directory:
                    try:
                        parent.rmdir()
                    except FileNotFoundError:
                        pass
                    except OSError as error:
                        if error.errno in {errno.ENOTEMPTY, errno.EEXIST}:
                            break
                        cleanup_errors.append(type(error).__name__)
                        break
                    parent = parent.parent
            try:
                stage_directory.rmdir()
            except FileNotFoundError:
                pass
            except OSError as error:
                cleanup_errors.append(type(error).__name__)

            if catalogue_write_error is not None:
                cleanup_errors.append(
                    f"catalogue_sync:{type(catalogue_write_error).__name__}"
                )
            if cleanup_errors:
                raise AudioLibraryDeletionError(
                    "The recording was removed from the catalogue, but file cleanup or catalogue durability could not be confirmed "
                    f"({', '.join(sorted(set(cleanup_errors)))}). "
                    "Restart the BooMyers add-on and check the Support Report.",
                    committed=True,
                )
            return json.loads(json.dumps(asset))

    def disable_asset(self, asset_id, expected_metadata_revision=None):
        return self.update_metadata(
            asset_id,
            {"enabled": False},
            expected_metadata_revision=expected_metadata_revision,
        )

    def read_audio(self, asset_id, kind="telephone", revision=None):
        asset = self.get_asset(asset_id)
        if not asset:
            raise AudioLibraryError("The requested asset does not exist.")
        selected = asset
        if revision is not None and revision != asset["revision"]:
            selected = next(
                (item for item in asset["revisions"] if item["revision"] == revision),
                None,
            )
            if not selected:
                raise AudioLibraryError("The requested asset revision does not exist.")
        field = "file_reference" if kind == "master" else "telephone_file_reference"
        path = self._safe_path(selected.get(field))
        try:
            return path.read_bytes()
        except OSError as error:
            raise AudioLibraryError("The recording is unavailable.") from error

    def recording_file_health(self, asset):
        with self._lock:
            if not isinstance(asset, dict):
                return {
                    "status": "broken",
                    "message": "The Sound Archive entry has no valid recording revision.",
                    "unavailable_components": ["recording metadata"],
                }
            revision = self._revision_for(asset, asset.get("revision"))
            if revision is None:
                return {
                    "status": "broken",
                    "message": "The Sound Archive entry has no valid recording revision.",
                    "unavailable_components": ["recording metadata"],
                }

            missing = []
            broken = []
            for component, field in (
                ("original audio", "file_reference"),
                ("telephone audio", "telephone_file_reference"),
            ):
                try:
                    path = self._safe_path(revision.get(field))
                    file_size = path.stat().st_size
                except FileNotFoundError:
                    missing.append(component)
                    continue
                except (AudioLibraryError, OSError):
                    broken.append(component)
                    continue
                maximum_size = (
                    MAX_UPLOAD_BYTES
                    if field == "file_reference"
                    else (
                        TELEPHONE_FORMAT["sample_rate_hz"]
                        * TELEPHONE_FORMAT["sample_width_bytes"]
                        * MAX_ASSET_DURATION_SECONDS
                        + 65536
                    )
                )
                if (
                    not path.is_file()
                    or file_size <= 0
                    or file_size > maximum_size
                ):
                    broken.append(component)
                    continue
                try:
                    content = path.read_bytes()
                except OSError:
                    broken.append(component)
                    continue
                if field == "file_reference":
                    if _sha256(content) != revision.get("content_sha256"):
                        broken.append(component)
                    continue
                try:
                    with wave.open(io.BytesIO(content), "rb") as recording:
                        frame_count = recording.getnframes()
                        valid_format = (
                            recording.getnchannels() == 1
                            and recording.getsampwidth() == 2
                            and recording.getframerate()
                            == TELEPHONE_FORMAT["sample_rate_hz"]
                            and recording.getcomptype() == "NONE"
                            and 1
                            <= frame_count
                            <= TELEPHONE_FORMAT["sample_rate_hz"]
                            * MAX_ASSET_DURATION_SECONDS
                        )
                        frames = recording.readframes(frame_count)
                    if not valid_format or len(frames) != frame_count * 2:
                        broken.append(component)
                except (EOFError, OSError, struct.error, wave.Error):
                    broken.append(component)

            components = sorted(set(missing + broken))
            if broken:
                status = "broken"
                message = (
                    "The Sound Archive entry is intact, but its saved audio is unreadable "
                    "or fails integrity checks. It can still be managed or deleted if unused."
                )
            elif missing:
                status = "missing"
                message = (
                    "The Sound Archive entry is intact, but its saved audio file is missing. "
                    "It can still be managed or deleted if unused."
                )
            else:
                status = "available"
                message = ""
            return {
                "status": status,
                "message": message,
                "unavailable_components": components,
            }

    def mobile_ringtone_wav(self):
        """Build a bounded looping ringtone from the approved local bell."""
        asset_id = "shared.ringtone.rotary_twin_bell"
        with self._lock:
            asset = self.get_asset(asset_id)
            if (
                not asset
                or not self.is_revision_available(asset_id, asset.get("revision"))
            ):
                raise AudioLibraryError(
                    "The enabled, approved twin-bell recording is unavailable."
                )
            master = self.read_audio(
                asset_id, kind="master", revision=asset["revision"]
            )
            if hashlib.sha256(master).hexdigest() != asset["content_sha256"]:
                raise AudioLibraryError("The twin-bell master no longer matches its saved revision.")
            extension = Path(asset["file_reference"]).suffix.lower()
            if extension not in SUPPORTED_EXTENSIONS:
                raise AudioLibraryError("The twin-bell master has an unsupported format.")

        try:
            with tempfile.TemporaryDirectory(
                prefix="mobile-ringtone-", dir=self.root / "temporary"
            ) as directory:
                master_path = Path(directory) / f"master{extension}"
                telephone_path = Path(directory) / "telephone.wav"
                master_path.write_bytes(master)
                self._convert_telephone(master_path, telephone_path)
                content = telephone_path.read_bytes()
        except (EOFError, struct.error, wave.Error) as error:
            raise AudioLibraryError(
                "The twin-bell master could not be converted to a complete WAV file."
            ) from error

        try:
            with wave.open(io.BytesIO(content), "rb") as source:
                rate = source.getframerate()
                count = source.getnframes()
                if (
                    source.getnchannels() != 1
                    or source.getsampwidth() != 2
                    or rate != TELEPHONE_FORMAT["sample_rate_hz"]
                    or source.getcomptype() != "NONE"
                    or not 1 <= count <= rate * 5
                ):
                    raise AudioLibraryError(
                        "The twin-bell recording has an unsupported format or length."
                    )
                frames = source.readframes(count)
            if len(frames) != count * 2:
                raise AudioLibraryError("The twin-bell recording is incomplete.")
            samples = struct.iter_unpack("<h", frames)
            audible = [
                index for index, (sample,) in enumerate(samples) if abs(sample) > 16
            ]
            if not audible:
                raise AudioLibraryError("The twin-bell recording is silent.")
            first = max(0, audible[0] - rate // 50)
            last = min(count, audible[-1] + 1 + rate * 8 // 100)
            cycle = frames[first * 2:last * 2] + b"\0\0" * (rate * 17 // 10)
            cycles = max(1, round(18 * rate / (len(cycle) // 2)))
            repeated = cycle * cycles
            output = io.BytesIO()
            with wave.open(output, "wb") as result:
                result.setnchannels(1)
                result.setsampwidth(2)
                result.setframerate(rate)
                result.writeframes(repeated)
            content = output.getvalue()
            with wave.open(io.BytesIO(content), "rb") as result:
                if (
                    result.getnframes() != len(repeated) // 2
                    or result.readframes(result.getnframes()) != repeated
                ):
                    raise AudioLibraryError("The finished ringtone could not be verified.")
            return content
        except (EOFError, OSError, struct.error, wave.Error) as error:
            raise AudioLibraryError(
                "The twin-bell recording could not be read as a complete WAV file."
            ) from error

    def _revision_for(self, asset, revision):
        if revision is None or revision == asset["revision"]:
            current = next(
                (
                    item
                    for item in asset.get("revisions", [])
                    if item.get("revision") == asset["revision"]
                ),
                None,
            )
            if current:
                return current
            return {
                "revision": asset["revision"],
                "content_sha256": asset["content_sha256"],
                "file_reference": asset["file_reference"],
                "telephone_file_reference": asset["telephone_file_reference"],
                "technical_metadata": asset["technical_metadata"],
                "source_provenance": self._source_provenance(asset),
            }
        for item in asset["revisions"]:
            if item["revision"] == revision:
                return item
        return None

    def is_revision_available(self, asset_id, revision):
        """Check that an enabled, validated revision and both local files remain usable."""
        if not isinstance(asset_id, str) or type(revision) is not int or revision < 1:
            return False
        asset = self.get_asset(asset_id)
        if not asset or asset.get("enabled") is not True:
            return False
        selected = self._revision_for(asset, revision)
        if not selected:
            return False
        technical = selected.get("technical_metadata")
        approved = (
            isinstance(technical, dict)
            and technical.get("approval_status") == "approved"
        ) or (
            isinstance(technical, dict)
            and technical.get("approval_status") is None
            and asset.get("owner_supplied") is False
        )
        selected_asset = {
            **asset,
            "technical_metadata": technical,
            "telephone_file_reference": selected.get(
                "telephone_file_reference"
            ),
        }
        if not approved or not self._has_valid_recording(selected_asset):
            return False
        try:
            master = self._safe_path(selected.get("file_reference")).read_bytes()
            telephone_path = self._safe_path(
                selected.get("telephone_file_reference")
            )
            return (
                _sha256(master) == selected.get("content_sha256")
                and telephone_path.is_file()
                and telephone_path.stat().st_size > 44
            )
        except (AudioLibraryError, OSError):
            return False

    def _available_reusable_speech(self, *, text_hash=None, speech_key=None, voice):
        matches = []
        for asset in self.list_assets(include_disabled=False):
            if (
                asset.get("category") != "reusable_speech"
                or asset.get("speech_voice") != voice
                or (
                    text_hash is not None
                    and asset.get("speech_text_sha256") != text_hash
                )
                or (
                    speech_key is not None
                    and asset.get("speech_key") != speech_key
                )
                or not self._has_valid_recording(asset)
            ):
                continue
            try:
                telephone_path = self._safe_path(
                    asset.get("telephone_file_reference")
                )
            except AudioLibraryError:
                continue
            if telephone_path.is_file():
                matches.append(asset)
        return matches

    def find_reusable_speech(self, text, voice="Kore"):
        digest = reusable_speech_text_sha256(text)
        matches = self._available_reusable_speech(
            text_hash=digest,
            voice=voice,
        )
        return matches[0] if matches else None

    def find_reusable_speech_by_key(
        self,
        speech_key,
        voice="Kore",
        deterministic_key=None,
        approved_text_hashes=None,
    ):
        matches = self._available_reusable_speech(
            speech_key=speech_key,
            voice=voice,
        )
        if approved_text_hashes is not None:
            approved = set(approved_text_hashes)
            matches = [
                item for item in matches
                if item.get("speech_text_sha256") in approved
            ]
        if not matches:
            return None
        matches = sorted(
            matches,
            key=lambda item: (-item["selection_weight"], item["id"]),
        )
        if deterministic_key is None:
            return matches[0]
        seed = hashlib.sha256(
            f"{speech_key}:{voice}:{deterministic_key}".encode("utf-8")
        ).digest()
        return random.Random(int.from_bytes(seed[:8], "big")).choices(
            matches,
            weights=[item["selection_weight"] for item in matches],
            k=1,
        )[0]

    def _eligible(self, asset, theme_id, character_ids, interpretation_id):
        if not asset["enabled"]:
            return False
        if asset["themes"] and theme_id not in asset["themes"]:
            return False
        if asset["characters"]:
            asset_characters = {
                creative_resources.canonical_character_picker_id(character)
                for character in asset["characters"]
            }
            selected_characters = {
                creative_resources.canonical_character_picker_id(character)
                for character in character_ids
            }
            if not asset_characters.intersection(selected_characters):
                return False
        if asset["interpretations"] and interpretation_id not in asset["interpretations"]:
            return False
        return True

    def prompt_catalog(
        self,
        theme_id,
        character_ids=(),
        interpretation_id=None,
        theme_tags=(),
        max_assets=MAX_PROMPT_ASSETS,
        categories=None,
        exclude_categories=(),
    ):
        if theme_id not in creative_resources.THEME_PROFILES:
            return []
        max_assets = max(1, min(int(max_assets), MAX_PROMPT_ASSETS))
        category_filter = None
        if categories is not None:
            category_filter = (
                {categories} if isinstance(categories, str) else set(categories)
            )
            if not category_filter or any(
                not isinstance(category, str)
                or not CATEGORY_PATTERN.fullmatch(category)
                for category in category_filter
            ):
                return []
        excluded_categories = (
            {exclude_categories}
            if isinstance(exclude_categories, str)
            else set(exclude_categories or ())
        )
        if any(
            not isinstance(category, str)
            or not CATEGORY_PATTERN.fullmatch(category)
            for category in excluded_categories
        ):
            return []
        character_ids = set(character_ids or ())
        tag_words = {
            word.casefold()
            for tag in theme_tags or ()
            for word in re.findall(r"[a-z0-9]+", str(tag))
            if len(word) > 2
        }
        candidates = [
            asset for asset in self.list_assets(include_disabled=False)
            if self._eligible(asset, theme_id, character_ids, interpretation_id)
            and not is_builtin_ringtone(asset)
            and (
                category_filter is None
                or asset["category"] in category_filter
            )
            and asset["category"] not in excluded_categories
            and self._has_valid_recording(asset)
        ]

        def rank(asset):
            text = " ".join(
                [asset["category"], asset["display_name"], asset["description"], asset["intended_use"]]
            ).casefold()
            matches = sum(word in text for word in tag_words)
            theme_specificity = 0 if theme_id in asset["themes"] else 1
            return (-matches, theme_specificity, asset["category"], asset["id"])

        selected = sorted(candidates, key=rank)[:max_assets]
        return [
            {
                "id": asset["id"],
                "name": asset["display_name"],
                "category": asset["category"],
                "sound": asset["description"][:180],
                "use": asset["intended_use"][:180],
                "themes": asset["themes"],
                "characters": asset["characters"],
                "interpretations": asset["interpretations"],
                "prohibited_uses": asset["prohibited_uses"][:4],
            }
            for asset in selected
        ]

    def resolve_cue(
        self,
        cue,
        theme_id,
        character_ids=(),
        interpretation_id=None,
        deterministic_key="",
        pinned_revision=None,
    ):
        try:
            cue = validate_cue_specification(cue)
        except AudioLibraryError:
            return None
        cue_id = cue["cue_id"]
        asset_id = cue["asset_id"]
        placement = cue["placement"]
        gain_db = cue["gain_db"]
        loop = cue["loop"]
        duration_limit = cue["duration_limit_seconds"]
        segment_index = cue["segment_index"]
        offset_seconds = cue["offset_seconds"]

        asset = self.get_asset(asset_id)
        if not asset or not self._eligible(
            asset, theme_id, set(character_ids or ()), interpretation_id
        ):
            return None
        if not self._has_valid_recording(asset):
            return None
        if pinned_revision:
            selected = self.get_asset(pinned_revision.get("asset_id"))
            if not selected:
                return None
            revision = self._revision_for(selected, pinned_revision.get("revision"))
            if (
                not revision
                or revision["content_sha256"] != pinned_revision.get("content_sha256")
            ):
                return None
        else:
            choices = [asset]
            if asset["alternative_group"]:
                choices = [
                    item for item in self.list_assets(include_disabled=False)
                    if item["alternative_group"] == asset["alternative_group"]
                    and self._has_valid_recording(item)
                    and self._eligible(
                        item, theme_id, set(character_ids or ()), interpretation_id
                    )
                ] or [asset]
            overrides = [
                item for item in self.list_assets(include_disabled=False)
                if asset_id in item["overrides"]
                and self._has_valid_recording(item)
                and self._eligible(
                    item, theme_id, set(character_ids or ()), interpretation_id
                )
            ]
            choices.extend(overrides)
            best_specificity = min(
                0 if item["themes"] and theme_id in item["themes"] else 1
                for item in choices
            )
            choices = [
                item for item in choices
                if (0 if item["themes"] and theme_id in item["themes"] else 1)
                == best_specificity
            ]
            seed = hashlib.sha256(
                f"{deterministic_key}:{cue_id}:{theme_id}".encode("utf-8")
            ).digest()
            selected = random.Random(int.from_bytes(seed[:8], "big")).choices(
                choices,
                weights=[item["selection_weight"] for item in choices],
                k=1,
            )[0]
            revision = self._revision_for(selected, None)
        if not revision:
            return None
        try:
            self._safe_path(revision["telephone_file_reference"])
        except AudioLibraryError:
            return None
        return {
            "cue_id": cue_id,
            "asset_id": selected["id"],
            "revision": revision["revision"],
            "content_sha256": revision["content_sha256"],
            "file_reference": revision["telephone_file_reference"],
            "placement": placement,
            "segment_index": segment_index,
            "offset_seconds": offset_seconds,
            "gain_db": gain_db if gain_db is not None else selected["default_gain_db"],
            "loop": (
                loop
                and selected["loop_suitable"]
                and selected["category"] not in {"music", "musical_transition"}
            ),
            "duration_limit_seconds": min(
                duration_limit or MAX_CUE_DURATION_SECONDS,
                selected["suggested_duration_limits"]["maximum_seconds"],
                selected.get("default_playback_duration_seconds")
                or MAX_CUE_DURATION_SECONDS,
                MAX_CUE_DURATION_SECONDS,
            ),
            "fade_preferences": selected["fade_preferences"],
            "speech_overlap_behavior": selected["speech_overlap_behavior"],
            "category": selected["category"],
            "essential": False,
        }

    def select_cue_by_tags(
        self,
        cue_id,
        tags,
        theme_id,
        character_ids=(),
        interpretation_id=None,
        placement="scene_transition",
        deterministic_key="",
        category=None,
        max_results=1,
        exclude_categories=(),
    ):
        """Select a matching local asset deterministically without calling a provider."""
        if not isinstance(tags, str) or len(tags) > 500:
            return None
        if category is not None and not CATEGORY_PATTERN.fullmatch(str(category)):
            return None
        excluded_categories = (
            {exclude_categories}
            if isinstance(exclude_categories, str)
            else set(exclude_categories or ())
        )
        tag_words = {
            word for word in re.findall(r"[a-z0-9]+", tags.casefold())
            if len(word) > 2
        }
        candidates = [
            asset for asset in self.list_assets(include_disabled=False)
            if (category is None or asset["category"] == category)
            and not is_builtin_ringtone(asset)
            and asset["category"] not in excluded_categories
            and asset["category"] not in {"puzzle_sound", "reusable_speech"}
            and self._has_valid_recording(asset)
            and self._eligible(
                asset,
                theme_id,
                set(character_ids or ()),
                interpretation_id,
            )
        ]
        if not candidates:
            return None

        def rank(asset):
            searchable = " ".join(
                (
                    asset["id"],
                    asset["display_name"],
                    asset["category"],
                    asset["description"],
                    asset["intended_use"],
                )
            ).casefold()
            matches = sum(word in searchable for word in tag_words)
            specificity = 0 if theme_id in asset["themes"] else 1
            return (-matches, specificity, asset["id"])

        ranked = sorted(candidates, key=rank)
        best_matches = -rank(ranked[0])[0]
        if tag_words and best_matches == 0:
            return None
        best_specificity = min(
            0 if theme_id in item["themes"] else 1
            for item in ranked
            if -rank(item)[0] == best_matches
        )
        ranked = [
            item for item in ranked
            if -rank(item)[0] == best_matches
            and (0 if theme_id in item["themes"] else 1) == best_specificity
        ][:max(1, min(int(max_results), 20))]
        if not ranked:
            return None
        seed = hashlib.sha256(
            f"{deterministic_key}:{cue_id}:{theme_id}:{tags}".encode("utf-8")
        ).digest()
        selected = random.Random(int.from_bytes(seed[:8], "big")).choices(
            ranked,
            weights=[asset["selection_weight"] for asset in ranked],
            k=1,
        )[0]
        return self.resolve_cue(
            {
                "cue_id": cue_id,
                "asset_id": selected["id"],
                "placement": placement,
                "loop": (
                    placement == "under_dialogue"
                    and selected["loop_suitable"]
                ),
                "duration_limit_seconds": min(
                    MAX_CUE_DURATION_SECONDS,
                    selected["suggested_duration_limits"]["maximum_seconds"],
                    selected.get("default_playback_duration_seconds")
                    or MAX_CUE_DURATION_SECONDS,
                ),
            },
            theme_id,
            character_ids=character_ids,
            interpretation_id=interpretation_id,
            deterministic_key=deterministic_key,
        )

    def snapshot_asset(
        self,
        asset_id,
        theme_id,
        character_ids=(),
        interpretation_id=None,
        require_enabled=True,
    ):
        asset = self.get_asset(asset_id)
        if not asset:
            return None
        if require_enabled and not self._eligible(
            asset, theme_id, set(character_ids or ()), interpretation_id
        ):
            return None
        if not self._has_valid_recording(asset):
            return None
        revision = self._revision_for(asset, None)
        if not revision:
            return None
        return {
            "asset_id": asset["id"],
            "revision": revision["revision"],
            "content_sha256": revision["content_sha256"],
            "file_reference": revision["telephone_file_reference"],
            "gain_db": asset["default_gain_db"],
            "fade_preferences": asset["fade_preferences"],
            "technical_metadata": revision["technical_metadata"],
            "attribution_manifest": json.loads(
                json.dumps(
                    revision.get(
                        "source_provenance",
                        self._source_provenance(asset),
                    )
                )
            ),
        }

    def read_snapshot(self, snapshot):
        if not isinstance(snapshot, dict):
            raise AudioLibraryError("An audio asset snapshot is invalid.")
        asset = self.get_asset(snapshot.get("asset_id"))
        if not asset:
            raise AudioLibraryError("A retained audio asset revision is missing.")
        revision = self._revision_for(asset, snapshot.get("revision"))
        if (
            not revision
            or revision["content_sha256"] != snapshot.get("content_sha256")
            or revision["telephone_file_reference"] != snapshot.get("file_reference")
        ):
            raise AudioLibraryError("A retained audio asset revision does not match its snapshot.")
        return self._safe_path(snapshot["file_reference"]).read_bytes()

    def available_themes(self):
        return [
            {
                "id": theme_id,
                "name": profile.get("display_name", theme_id.replace("_", " ").title()),
            }
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
        ]

    def selectable_themes(self):
        return [
            {
                "id": theme_id,
                "name": profile.get(
                    "display_name", theme_id.replace("_", " ").title()
                ),
            }
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if profile.get("selectable") is True
        ]


def export_audio_library_bundle(library, destination):
    """Write enabled, technically valid recordings with their full revision history."""
    with library._lock:
        catalog = library._catalog()
        assets = [
            asset for asset in catalog["assets"]
            if asset.get("enabled") is True
            and asset.get("technical_metadata", {}).get("validation_status") == "valid"
        ]
        exported_catalog = {
            "schema_version": CATALOG_SCHEMA_VERSION,
            "assets": assets,
        }
        files = {}
        for asset in assets:
            for revision in asset["revisions"]:
                content_hash = revision["content_sha256"]
                for field in ("file_reference", "telephone_file_reference"):
                    reference = revision[field]
                    expected_reference = (
                        f"masters/{content_hash[:2]}/{content_hash}"
                        f"{Path(reference).suffix.lower()}"
                        if field == "file_reference"
                        else (
                            "telephone/"
                            + hashlib.sha256(
                                (content_hash + ":telephone-v1").encode("ascii")
                            ).hexdigest()[:2]
                            + "/"
                            + hashlib.sha256(
                                (content_hash + ":telephone-v1").encode("ascii")
                            ).hexdigest()
                            + ".wav"
                        )
                    )
                    if reference != expected_reference:
                        raise AudioLibraryError(
                            "An audio revision has an unexpected content-addressed path."
                        )
                    path = library._safe_path(reference)
                    try:
                        content = path.read_bytes()
                    except OSError as error:
                        raise AudioLibraryError(
                            "A validated audio revision is unavailable for export."
                        ) from error
                    if field == "file_reference" and _sha256(content) != content_hash:
                        raise AudioLibraryError(
                            "An audio master failed its content-hash check."
                        )
                    files[reference] = content

    catalog_bytes = (
        json.dumps(
            exported_catalog,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination.with_name(destination.name + ".tmp")
    manifest = {
        "format": "boomyers-audio-library",
        "format_version": 1,
        "catalog_sha256": _sha256(catalog_bytes),
        "asset_count": len(assets),
        "recording_count": sum(len(asset["revisions"]) for asset in assets),
        "contains_game_state": False,
        "contains_generation_responses": False,
    }
    try:
        with zipfile.ZipFile(
            temporary_path, "w", compression=zipfile.ZIP_DEFLATED
        ) as archive:
            archive.writestr(
                "bundle-manifest.json",
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            )
            archive.writestr("catalog.v1.json", catalog_bytes)
            for reference, content in sorted(files.items()):
                archive.writestr(reference, content)
        os.replace(temporary_path, destination)
    finally:
        try:
            temporary_path.unlink()
        except FileNotFoundError:
            pass
    return manifest


def _audio_bundle_identity(asset):
    identity = json.loads(json.dumps(asset))
    identity.pop("created_at", None)
    identity.pop("updated_at", None)
    for revision in identity.get("revisions", []):
        revision.pop("created_at", None)
    return identity


def import_audio_library_bundle(
    library,
    bundle_path,
    *,
    allow_legacy_owner_ids=False,
):
    """Import validated bundle assets without replacing existing IDs or revisions."""
    bundle_path = Path(bundle_path)
    try:
        with zipfile.ZipFile(bundle_path, "r") as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise AudioLibraryError("The audio bundle contains duplicate paths.")
            if any(
                not name
                or "\\" in name
                or Path(name).is_absolute()
                or any(part in {"", ".", ".."} for part in name.split("/"))
                for name in names
            ):
                raise AudioLibraryError("The audio bundle contains an unsafe path.")
            if "bundle-manifest.json" not in names or "catalog.v1.json" not in names:
                raise AudioLibraryError("The audio bundle is missing its manifest.")
            manifest = json.loads(archive.read("bundle-manifest.json"))
            catalog_bytes = archive.read("catalog.v1.json")
            catalog = json.loads(catalog_bytes)
            if (
                not isinstance(manifest, dict)
                or manifest.get("format") != "boomyers-audio-library"
                or manifest.get("format_version") != 1
                or manifest.get("catalog_sha256") != _sha256(catalog_bytes)
                or not isinstance(catalog, dict)
                or catalog.get("schema_version") != CATALOG_SCHEMA_VERSION
                or not isinstance(catalog.get("assets"), list)
                or len(catalog["assets"]) > MAX_ASSET_COUNT
            ):
                raise AudioLibraryError("The audio bundle manifest is invalid.")
            if (
                manifest.get("asset_count") != len(catalog["assets"])
                or manifest.get("recording_count")
                != sum(len(asset.get("revisions", [])) for asset in catalog["assets"])
                or len({asset.get("id") for asset in catalog["assets"]})
                != len(catalog["assets"])
            ):
                raise AudioLibraryError("The audio bundle manifest counts are invalid.")
            referenced = {"bundle-manifest.json", "catalog.v1.json"}
            revisions = {}
            for asset in catalog["assets"]:
                library._validate_catalog_asset(asset)
                for revision in asset["revisions"]:
                    for field in ("file_reference", "telephone_file_reference"):
                        reference = revision[field]
                        content_hash = revision["content_sha256"]
                        expected_reference = (
                            f"masters/{content_hash[:2]}/{content_hash}"
                            f"{Path(reference).suffix.lower()}"
                            if field == "file_reference"
                            else (
                                "telephone/"
                                + hashlib.sha256(
                                    (content_hash + ":telephone-v1").encode("ascii")
                                ).hexdigest()[:2]
                                + "/"
                                + hashlib.sha256(
                                    (content_hash + ":telephone-v1").encode("ascii")
                                ).hexdigest()
                                + ".wav"
                            )
                        )
                        if (
                            reference != expected_reference
                            or field == "file_reference"
                            and Path(reference).suffix.lower() not in SUPPORTED_EXTENSIONS
                        ):
                            raise AudioLibraryError(
                                "An audio bundle revision has an invalid content path."
                            )
                        referenced.add(reference)
                        revisions.setdefault(reference, []).append(
                            (asset, revision, field)
                        )
            if set(names) != referenced:
                raise AudioLibraryError(
                    "The audio bundle has missing or unreferenced files."
                )
            total_uncompressed = sum(
                archive.getinfo(name).file_size for name in names
            )
            if total_uncompressed > library.soft_limit_bytes:
                raise AudioLibraryError(
                    "The audio bundle exceeds the destination storage limit."
                )
            for reference, entries in revisions.items():
                info = archive.getinfo(reference)
                maximum = (
                    library.max_upload_bytes
                    if reference.startswith("masters/")
                    else library.max_duration_seconds
                    * TELEPHONE_FORMAT["sample_rate_hz"]
                    * TELEPHONE_FORMAT["sample_width_bytes"]
                    + 4096
                )
                if info.file_size < 1 or info.file_size > maximum:
                    raise AudioLibraryError(
                        "An audio bundle recording exceeds its safe size limit."
                    )
                content = archive.read(reference)
                for _asset, revision, field in entries:
                    if field == "file_reference":
                        if _sha256(content) != revision["content_sha256"]:
                            raise AudioLibraryError(
                                "An audio bundle master failed its content-hash check."
                            )
                    else:
                        try:
                            with wave.open(io.BytesIO(content), "rb") as wav_file:
                                if (
                                    wav_file.getnchannels() != 1
                                    or wav_file.getsampwidth() != 2
                                    or wav_file.getframerate()
                                    != TELEPHONE_FORMAT["sample_rate_hz"]
                                    or wav_file.getnframes() <= 0
                                ):
                                    raise AudioLibraryError(
                                        "An audio bundle telephone recording is invalid."
                                    )
                        except (OSError, EOFError, wave.Error) as error:
                            raise AudioLibraryError(
                                "An audio bundle telephone recording is invalid."
                            ) from error
    except AudioLibraryError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, zipfile.BadZipFile) as error:
        raise AudioLibraryError("The audio bundle cannot be read.") from error

    with library._lock:
        current = library._catalog()
        current_by_id = {asset["id"]: asset for asset in current["assets"]}
        additions = []
        for asset in catalog["assets"]:
            if asset.get("owner_supplied") is True:
                category = asset.get("category", "")
                canonical_id = is_canonical_custom_asset_id(
                    asset["id"],
                    category,
                )
                if not canonical_id and not allow_legacy_owner_ids:
                    expected = (
                        f"custom.{custom_asset_type(category)}."
                        "<snake_case_name>"
                    )
                    raise AudioLibraryError(
                        "Owner-supplied recording IDs must use the canonical "
                        f"{expected} format; {asset['id']!r} is invalid."
                    )
                if canonical_id:
                    asset["display_name"] = title_case_display_name(
                        asset["display_name"]
                    )
            existing = current_by_id.get(asset["id"])
            if existing is None:
                additions.append(asset)
            elif _audio_bundle_identity(existing) != _audio_bundle_identity(asset):
                raise AudioLibraryConflict(
                    "An imported stable asset ID conflicts with the destination; "
                    "no existing recording was replaced."
                )
        if len(current["assets"]) + len(additions) > MAX_ASSET_COUNT:
            raise AudioLibraryError("The destination audio catalogue is full.")

        references_to_import = set()
        for asset in catalog["assets"]:
            for revision in asset["revisions"]:
                references_to_import.update((
                    revision["file_reference"],
                    revision["telephone_file_reference"],
                ))
        with zipfile.ZipFile(bundle_path, "r") as archive:
            additional_bytes = sum(
                archive.getinfo(reference).file_size
                for reference in references_to_import
                if not library._safe_path(reference).exists()
            )
        library._check_storage(additional_bytes)
        try:
            with zipfile.ZipFile(bundle_path, "r") as archive:
                for reference in references_to_import:
                    path = library._safe_path(reference)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    descriptor, temporary_name = tempfile.mkstemp(
                        prefix=".bundle-import-", dir=path.parent
                    )
                    digest = hashlib.sha256()
                    try:
                        with archive.open(reference, "r") as source, os.fdopen(
                            descriptor, "wb"
                        ) as target:
                            while True:
                                chunk = source.read(1024 * 1024)
                                if not chunk:
                                    break
                                digest.update(chunk)
                                target.write(chunk)
                            target.flush()
                            os.fsync(target.fileno())
                        if reference.startswith("masters/"):
                            expected_hash = Path(reference).stem
                            if digest.hexdigest() != expected_hash:
                                raise AudioLibraryError(
                                    "An audio bundle master changed during import."
                                )
                        if path.exists():
                            if path.read_bytes() != Path(temporary_name).read_bytes():
                                raise AudioLibraryError(
                                    "An existing audio file conflicts with the bundle."
                                )
                        else:
                            os.replace(temporary_name, path)
                    finally:
                        try:
                            os.remove(temporary_name)
                        except FileNotFoundError:
                            pass
        except AudioLibraryError:
            raise
        except (OSError, zipfile.BadZipFile) as error:
            raise AudioLibraryError("The audio bundle could not be installed.") from error

        current["assets"].extend(additions)
        if additions:
            library._write_catalog(current)
    return {
        "imported_asset_count": len(additions),
        "already_present_asset_count": len(catalog["assets"]) - len(additions),
        "imported_revision_count": sum(
            len(asset["revisions"]) for asset in additions
        ),
    }


__all__ = [
    "ASSET_ID_PATTERN",
    "ASSET_ID_PATH_PATTERN",
    "CUSTOM_ASSET_ID_PATTERN",
    "CORE_FOLEY_ASSET_ID_PATTERN",
    "AudioLibrary",
    "AudioLibraryConflict",
    "AudioLibraryDeletionError",
    "AudioLibraryError",
    "AudioStorageLow",
    "CATALOG_SCHEMA_VERSION",
    "MAX_CUES_PER_SCENE",
    "MAX_PROMPT_ASSETS",
    "MAX_ASSET_COUNT",
    "MAX_ASSET_ID_LENGTH",
    "MAX_UPLOAD_BYTES",
    "REUSABLE_SPEECH_KEYS",
    "reusable_speech_text_sha256",
    "custom_asset_type",
    "is_canonical_custom_asset_id",
    "title_case_display_name",
    "export_audio_library_bundle",
    "import_audio_library_bundle",
    "SUPPORTED_EXTENSIONS",
    "TELEPHONE_FORMAT",
    "validate_cue_specification",
]
