"""Deterministic telephone-format audio mixing using bounded PCM buffers."""

from array import array
import hashlib
import io
import json
import math
import struct
import sys
import wave

if __package__:
    from .audio_library import AudioLibraryError, TELEPHONE_FORMAT
else:
    from audio_library import AudioLibraryError, TELEPHONE_FORMAT


SAMPLE_RATE = TELEPHONE_FORMAT["sample_rate_hz"]
MAX_MIX_DURATION_SECONDS = 900
MAX_MIX_CUES = 12
BLOCK_FRAMES = SAMPLE_RATE // 50
DEFAULT_MIX_SETTINGS = {
    "music_enabled": True,
    "ambience_enabled": True,
    "sound_effects_enabled": True,
    "speech_only": False,
    "overall_background_gain_db": 0.0,
    "music_duck_db": -12.0,
    "ambience_duck_db": -10.0,
    "effects_duck_db": -6.0,
    "speech_activity_threshold_dbfs": -48.0,
    "peak_ceiling_dbfs": -1.0,
}


class AudioMixError(ValueError):
    """A telephone recording could not be mixed or validated."""


def gain_from_db(decibels):
    return 10 ** (float(decibels) / 20.0)


def _read_telephone_wav(content):
    try:
        with wave.open(io.BytesIO(content), "rb") as wav_file:
            if (
                wav_file.getnchannels() != 1
                or wav_file.getsampwidth() != 2
                or wav_file.getframerate() != SAMPLE_RATE
                or wav_file.getcomptype() != "NONE"
            ):
                raise AudioMixError("An audio layer is not telephone-compatible WAV.")
            frames = wav_file.getnframes()
            if frames <= 0 or frames > SAMPLE_RATE * MAX_MIX_DURATION_SECONDS:
                raise AudioMixError("An audio layer has an invalid duration.")
            return array("h", wav_file.readframes(frames))
    except (OSError, EOFError, wave.Error) as error:
        raise AudioMixError("An audio layer is not a valid WAV recording.") from error


def _wav_bytes(samples):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(SAMPLE_RATE)
        if sys.byteorder != "little":
            samples = array("h", samples)
            samples.byteswap()
        wav_file.writeframes(samples.tobytes())
    return output.getvalue()


def _fade(samples, fade_in_seconds, fade_out_seconds):
    total = len(samples)
    fade_in = min(total, max(0, round(fade_in_seconds * SAMPLE_RATE)))
    fade_out = min(total, max(0, round(fade_out_seconds * SAMPLE_RATE)))
    if fade_in:
        for index in range(fade_in):
            samples[index] = int(samples[index] * (index + 1) / fade_in)
    if fade_out:
        start = total - fade_out
        for index in range(fade_out):
            samples[start + index] = int(
                samples[start + index] * (fade_out - index - 1) / fade_out
            )


def _speech_activity(samples, settings):
    threshold = 32768 * gain_from_db(settings["speech_activity_threshold_dbfs"])
    activity = []
    for start in range(0, len(samples), BLOCK_FRAMES):
        block = samples[start:start + BLOCK_FRAMES]
        if not block:
            activity.append(False)
            continue
        rms = math.sqrt(sum(sample * sample for sample in block) / len(block))
        activity.append(rms >= threshold)
    return activity


def _cue_enabled(cue, settings):
    if settings["speech_only"]:
        return False
    category = cue.get("category", "")
    if category in {"music", "musical_transition"}:
        return settings["music_enabled"]
    if category in {"ambience", "weather"}:
        return settings["ambience_enabled"]
    return settings["sound_effects_enabled"]


def _cue_samples(cue, library):
    try:
        content = library.read_snapshot(cue)
        samples = _read_telephone_wav(content)
    except (AudioLibraryError, AudioMixError, OSError) as error:
        if cue.get("essential") is True:
            raise AudioMixError("Required sound evidence is unavailable.") from error
        return None
    duration_limit = min(
        MAX_MIX_DURATION_SECONDS,
        max(0.1, float(cue.get("duration_limit_seconds", 120.0))),
    )
    samples = samples[:round(duration_limit * SAMPLE_RATE)]
    if not samples:
        if cue.get("essential") is True:
            raise AudioMixError("Required sound evidence is empty.")
        return None
    fades = cue.get("fade_preferences") or {}
    _fade(
        samples,
        max(0.0, float(fades.get("in_seconds", 0.0))),
        max(0.0, float(fades.get("out_seconds", 0.0))),
    )
    return samples


def _category_duck_db(cue, settings):
    category = cue.get("category", "")
    if category in {"music", "musical_transition"}:
        return settings["music_duck_db"]
    if category in {"ambience", "weather"}:
        return settings["ambience_duck_db"]
    return settings["effects_duck_db"]


def _safe_mix_length(frames):
    if frames < 1 or frames > SAMPLE_RATE * MAX_MIX_DURATION_SECONDS:
        raise AudioMixError("The mixed recording exceeds the configured duration limit.")


def mix_telephone_wav(
    speech_wav,
    cues,
    library,
    settings=None,
    segment_boundaries=(),
    segment_gaps=(),
    essential_sequence_pcm=None,
):
    """Mix optional cues around validated speech, preserving a safe speech-only fallback."""
    settings = {**DEFAULT_MIX_SETTINGS, **(settings or {})}
    speech = _read_telephone_wav(speech_wav)
    cues = list(cues or ())
    if len(cues) > MAX_MIX_CUES:
        raise AudioMixError("Too many audio cues were supplied for one recording.")
    if settings["speech_only"]:
        cues = []

    active = _speech_activity(speech, settings)
    prefix = []
    overlays = []
    suffix = []
    boundaries = sorted(
        int(item) for item in segment_boundaries
        if isinstance(item, int) and 0 <= item <= len(speech)
    )
    gaps = [
        (int(start), int(duration))
        for start, duration in segment_gaps
        if isinstance(start, int)
        and isinstance(duration, int)
        and 0 <= start <= len(speech)
        and 0 < duration <= SAMPLE_RATE * 2
    ]
    cue_frame_budget = SAMPLE_RATE * 120
    used_cue_frames = 0

    def add_to_gap(cue, samples, gain):
        if not gaps:
            return False
        requested_index = cue.get("segment_index")
        gap_index = requested_index if isinstance(requested_index, int) else 0
        if gap_index < 0 or gap_index >= len(gaps):
            return False
        start, duration = gaps[gap_index]
        if len(samples) > duration:
            samples = array("h", samples[:duration])
            _fade(samples, 0.0, min(0.1, duration / SAMPLE_RATE))
        if not samples:
            return False
        overlays.append({
            "start": start,
            "samples": samples,
            "gain": gain,
            "cue": cue,
            "mode": "event",
        })
        return True

    for cue in cues:
        if not _cue_enabled(cue, settings):
            if cue.get("essential") is True:
                raise AudioMixError("Required sound evidence is disabled.")
            continue
        samples = _cue_samples(cue, library)
        if samples is None:
            continue
        used_before = used_cue_frames
        available_cue_frames = cue_frame_budget - used_cue_frames
        if len(samples) > available_cue_frames:
            if cue.get("essential") is True:
                raise AudioMixError("Required sound evidence exceeds the cue-duration budget.")
            samples = samples[:max(0, available_cue_frames)]
            _fade(samples, 0.0, min(0.1, len(samples) / SAMPLE_RATE))
        if not samples:
            continue
        used_cue_frames += len(samples)
        gain_db = float(cue.get("gain_db", -18.0)) + float(
            settings["overall_background_gain_db"]
        )
        gain = gain_from_db(gain_db)
        behavior = cue.get("speech_overlap_behavior", "between_dialogue_only")
        placement = cue.get("placement")
        if placement in {"scene_opening", "before_dialogue"}:
            if cue.get("category") == "puzzle_sound":
                raise AudioMixError("Puzzle evidence cannot be treated as an optional opening cue.")
            for sample in samples:
                prefix.append(int(sample * gain))
            prefix.extend([0] * int(0.12 * SAMPLE_RATE))
        elif placement in {
            "after_dialogue",
            "scene_transition",
            "scene_ending",
            "dramatic_interruption",
        }:
            suffix.extend(int(sample * gain) for sample in samples)
            suffix.extend([0] * int(0.12 * SAMPLE_RATE))
        elif placement == "between_segments":
            if not add_to_gap(cue, samples, gain):
                suffix.extend(int(sample * gain) for sample in samples)
                suffix.extend([0] * int(0.12 * SAMPLE_RATE))
        elif placement == "character_arrival":
            boundary_index = cue.get("segment_index")
            boundary_index = boundary_index if isinstance(boundary_index, int) else 0
            start = boundaries[boundary_index] if boundary_index < len(boundaries) else 0
            overlays.append({
                "start": start,
                "samples": samples,
                "gain": gain,
                "cue": cue,
                "mode": "event",
            })
        elif placement in {"under_dialogue", "gradual_approach"}:
            if behavior in {"never_overlap_dialogue", "between_dialogue_only"}:
                if not add_to_gap(cue, samples, gain):
                    suffix.extend(int(sample * gain) for sample in samples)
                    suffix.extend([0] * int(0.12 * SAMPLE_RATE))
                continue
            if cue.get("loop") is True and cue.get("category") not in {
                "music",
                "puzzle_sound",
            }:
                target_length = min(
                    len(speech),
                    round(float(cue.get("duration_limit_seconds", 120.0)) * SAMPLE_RATE),
                    cue_frame_budget - used_before,
                )
                if samples and target_length:
                    repeats = (target_length + len(samples) - 1) // len(samples)
                    samples = (samples * repeats)[:target_length]
                    used_cue_frames = used_before + len(samples)
            overlays.append({
                "start": round(float(cue.get("offset_seconds", 0.0)) * SAMPLE_RATE),
                "samples": samples,
                "gain": gain,
                "cue": cue,
                "mode": (
                    "approach" if placement == "gradual_approach"
                    else "background" if behavior == "duck_under_dialogue"
                    else "event"
                ),
            })
        else:
            if cue.get("essential") is True:
                raise AudioMixError("Required sound evidence has an unsupported placement.")

    prefix_frames = len(prefix)
    base = array("d", [0.0]) * (prefix_frames + len(speech) + len(suffix))
    for index, sample in enumerate(prefix):
        base[index] = sample
    speech_offset = prefix_frames
    for index, sample in enumerate(speech):
        base[speech_offset + index] = sample
    for index, sample in enumerate(suffix):
        base[speech_offset + len(speech) + index] += sample

    for overlay in overlays:
        samples = overlay["samples"]
        start = speech_offset + overlay["start"]
        if overlay["mode"] == "approach":
            end_gain = overlay["gain"]
            start_gain = end_gain * gain_from_db(-18.0)
            for index, sample in enumerate(samples):
                position = index / max(1, len(samples) - 1)
                base_index = start + index
                if base_index < len(base):
                    gain = start_gain + (end_gain - start_gain) * position
                    base[base_index] += sample * gain
        else:
            duck_db = _category_duck_db(overlay["cue"], settings)
            for index, sample in enumerate(samples):
                base_index = start + index
                if base_index >= len(base):
                    break
                speech_index = base_index - speech_offset
                block_index = speech_index // BLOCK_FRAMES
                speaking = (
                    0 <= speech_index < len(speech)
                    and block_index < len(active)
                    and active[block_index]
                )
                duck = gain_from_db(duck_db) if (
                    speaking
                    and overlay["cue"].get("speech_overlap_behavior")
                    == "duck_under_dialogue"
                ) else 1.0
                base[base_index] += sample * overlay["gain"] * duck

    if essential_sequence_pcm is not None:
        if not isinstance(essential_sequence_pcm, bytes) or len(essential_sequence_pcm) % 2:
            raise AudioMixError("Required sound evidence could not be constructed.")
        sequence = array("h")
        sequence.frombytes(essential_sequence_pcm)
        if not sequence:
            raise AudioMixError("Required sound evidence is empty.")
        base.extend([0.0] * int(0.35 * SAMPLE_RATE))
        base.extend(float(sample) for sample in sequence)

    _safe_mix_length(len(base))
    maximum = max((abs(sample) for sample in base), default=0.0)
    peak_limit = 32768 * gain_from_db(settings["peak_ceiling_dbfs"])
    master_gain = min(1.0, peak_limit / maximum) if maximum else 1.0
    result = array(
        "h",
        (
            max(-32768, min(32767, int(round(sample * master_gain))))
            for sample in base
        ),
    )
    output = _wav_bytes(result)
    _validate_final_wav(output)
    return output


def _validate_final_wav(content):
    try:
        with wave.open(io.BytesIO(content), "rb") as wav_file:
            if (
                wav_file.getnchannels() != 1
                or wav_file.getsampwidth() != 2
                or wav_file.getframerate() != SAMPLE_RATE
                or wav_file.getnframes() <= 0
                or wav_file.getnframes() > SAMPLE_RATE * MAX_MIX_DURATION_SECONDS
            ):
                raise AudioMixError("The final recording is not Asterisk-compatible WAV.")
            frames = array("h", wav_file.readframes(wav_file.getnframes()))
    except (OSError, wave.Error) as error:
        raise AudioMixError("The final recording is not a valid WAV.") from error
    peak = max((abs(sample) for sample in frames), default=0)
    ceiling = round(32768 * gain_from_db(-1.0))
    if peak > ceiling + 1:
        raise AudioMixError("The final recording exceeds its peak ceiling.")
    return {
        "sample_rate_hz": SAMPLE_RATE,
        "channels": 1,
        "sample_width_bytes": 2,
        "duration_seconds": round(len(frames) / SAMPLE_RATE, 3),
        "peak_sample": peak,
        "peak_ceiling_sample": ceiling,
        "file_size_bytes": len(content),
        "valid": True,
    }


def mix_cache_key(
    spoken_content,
    speaker_profiles,
    performance_directions,
    cue_snapshots,
    settings,
):
    descriptor = {
        "spoken_content": spoken_content,
        "speaker_profiles": speaker_profiles,
        "performance_directions": performance_directions,
        "cue_snapshots": cue_snapshots,
        "settings": settings,
        "output_format": TELEPHONE_FORMAT,
    }
    return hashlib.sha256(
        json.dumps(
            descriptor, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()


__all__ = [
    "AudioMixError",
    "BLOCK_FRAMES",
    "DEFAULT_MIX_SETTINGS",
    "MAX_MIX_CUES",
    "MAX_MIX_DURATION_SECONDS",
    "gain_from_db",
    "mix_cache_key",
    "mix_telephone_wav",
]
