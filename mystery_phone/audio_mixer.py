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
MAX_AUTHORED_EVENT_DURATION_SECONDS = 360
MUSIC_TAIL_SECONDS = 1.8
SPEECH_SILENCE_TAIL_SECONDS = 0.65
VOICE_EFFECTS = ("none", "tannoy", "intercom", "radio")
DEFAULT_MIX_SETTINGS = {
    "music_enabled": True,
    "ambience_enabled": True,
    "sound_effects_enabled": True,
    "speech_only": False,
    "overall_background_gain_db": 0.0,
    "music_duck_db": -2.0,
    "ambience_duck_db": -16.0,
    "effects_duck_db": -6.0,
    "speech_activity_threshold_dbfs": -48.0,
    "peak_ceiling_dbfs": -1.0,
}


class AudioMixError(ValueError):
    """A telephone recording could not be mixed or validated."""


class EssentialSFXError(AudioMixError):
    """An essential authored sound-effect cue could not be validated."""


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


def _default_cue_gain_db(cue):
    category = cue.get("category", "")
    if category in {"music", "musical_transition"}:
        return -16.0
    if category in {"ambience", "weather"}:
        return -2.0
    return -10.0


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
    diagnostics=None,
):
    """Mix optional cues around validated speech, preserving a safe speech-only fallback."""
    settings = {**DEFAULT_MIX_SETTINGS, **(settings or {})}
    speech = _read_telephone_wav(speech_wav)
    cues = list(cues or ())
    if len(cues) > MAX_MIX_CUES:
        raise AudioMixError("Too many audio cues were supplied for one recording.")
    if diagnostics is not None and not isinstance(diagnostics, dict):
        raise AudioMixError("Mix diagnostics must be a dictionary.")
    mix_mode = (
        "speech_only_with_required_sequence"
        if settings["speech_only"] and essential_sequence_pcm is not None
        else "speech_only"
        if settings["speech_only"]
        else "full_mix"
    )
    cue_diagnostics = []
    if settings["speech_only"]:
        cue_diagnostics = [
            {
                "asset_id": cue.get("asset_id"),
                "revision": cue.get("revision"),
                "category": cue.get("category"),
                "placement": cue.get("placement"),
                "status": "disabled_speech_only",
                "source_frames": 0,
                "applied_frames": 0,
            }
            for cue in cues
        ]
        cues = []

    active = _speech_activity(speech, settings)
    prefix = []
    overlays = []
    suffix = []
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

    def add_to_gap(cue, samples, gain, diagnostic_index):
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
            "diagnostic_index": diagnostic_index,
        })
        return True

    for cue_index, cue in enumerate(cues):
        record = {
            "asset_id": cue.get("asset_id"),
            "revision": cue.get("revision"),
            "category": cue.get("category"),
            "placement": cue.get("placement"),
            "status": "pending",
            "source_frames": 0,
            "applied_frames": 0,
            "contribution_peak_sample": 0.0,
            "contribution_sum_squares": 0.0,
        }
        if diagnostics is not None:
            cue_diagnostics.append(record)
        if not _cue_enabled(cue, settings):
            if diagnostics is not None:
                record["status"] = "disabled_by_mix_settings"
            if cue.get("essential") is True:
                raise AudioMixError("Required sound evidence is disabled.")
            continue
        samples = _cue_samples(cue, library)
        if samples is None:
            if diagnostics is not None:
                record["status"] = "missing_or_invalid_optional_asset"
            continue
        used_before = used_cue_frames
        available_cue_frames = cue_frame_budget - used_cue_frames
        if len(samples) > available_cue_frames:
            if cue.get("essential") is True:
                raise AudioMixError("Required sound evidence exceeds the cue-duration budget.")
            samples = samples[:max(0, available_cue_frames)]
            _fade(samples, 0.0, min(0.1, len(samples) / SAMPLE_RATE))
        if not samples:
            if diagnostics is not None:
                record["status"] = "skipped_duration_budget"
            continue
        used_cue_frames += len(samples)
        if diagnostics is not None:
            record["source_frames"] = len(samples)
            record["configured_gain_db"] = float(
                cue.get("gain_db", _default_cue_gain_db(cue))
            )
            record["status"] = "scheduled"
        gain_db = float(cue.get("gain_db", _default_cue_gain_db(cue))) + float(
            settings["overall_background_gain_db"]
        )
        gain = gain_from_db(gain_db)
        if diagnostics is not None:
            record["effective_gain_db_before_ducking"] = gain_db
            if cue.get("speech_overlap_behavior") == "duck_under_dialogue":
                record["duck_db_under_speech"] = _category_duck_db(
                    cue, settings
                )
        behavior = cue.get("speech_overlap_behavior", "between_dialogue_only")
        placement = cue.get("placement")
        if placement in {"scene_opening", "before_dialogue"}:
            if cue.get("category") == "puzzle_sound":
                raise AudioMixError("Puzzle evidence cannot be treated as an optional opening cue.")
            for sample in samples:
                contribution = sample * gain
                prefix.append(int(contribution))
                if diagnostics is not None:
                    record["applied_frames"] += 1
                    record["contribution_peak_sample"] = max(
                        record["contribution_peak_sample"],
                        abs(contribution),
                    )
                    record["contribution_sum_squares"] += contribution ** 2
            prefix.extend([0] * int(0.12 * SAMPLE_RATE))
        elif placement in {
            "after_dialogue",
            "scene_transition",
            "scene_ending",
            "dramatic_interruption",
        }:
            for sample in samples:
                contribution = sample * gain
                suffix.append(int(contribution))
                if diagnostics is not None:
                    record["applied_frames"] += 1
                    record["contribution_peak_sample"] = max(
                        record["contribution_peak_sample"],
                        abs(contribution),
                    )
                    record["contribution_sum_squares"] += contribution ** 2
            suffix.extend([0] * int(0.12 * SAMPLE_RATE))
        elif placement == "between_segments":
            if not add_to_gap(cue, samples, gain, cue_index):
                for sample in samples:
                    contribution = sample * gain
                    suffix.append(int(contribution))
                    if diagnostics is not None:
                        record["applied_frames"] += 1
                        record["contribution_peak_sample"] = max(
                            record["contribution_peak_sample"],
                            abs(contribution),
                        )
                        record["contribution_sum_squares"] += contribution ** 2
                suffix.extend([0] * int(0.12 * SAMPLE_RATE))
        elif placement == "character_arrival":
            boundary_index = cue.get("segment_index")
            boundary_index = (
                boundary_index if isinstance(boundary_index, int) else 1
            )
            gap_index = boundary_index - 1
            if gap_index >= 0 and add_to_gap(
                {**cue, "segment_index": gap_index},
                samples,
                gain,
                cue_index,
            ):
                continue
            used_cue_frames = used_before
            if diagnostics is not None:
                record["status"] = "skipped_no_matching_segment_gap"
        elif placement in {"under_dialogue", "gradual_approach"}:
            if behavior in {"never_overlap_dialogue", "between_dialogue_only"}:
                if not add_to_gap(cue, samples, gain, cue_index):
                    for sample in samples:
                        contribution = sample * gain
                        suffix.append(int(contribution))
                        if diagnostics is not None:
                            record["applied_frames"] += 1
                            record["contribution_peak_sample"] = max(
                                record["contribution_peak_sample"],
                                abs(contribution),
                            )
                            record["contribution_sum_squares"] += contribution ** 2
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
                "diagnostic_index": cue_index,
            })
        else:
            if cue.get("essential") is True:
                raise AudioMixError("Required sound evidence has an unsupported placement.")
            if diagnostics is not None:
                record["status"] = "skipped_unsupported_placement"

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
                    contribution = sample * gain
                    base[base_index] += contribution
                    if diagnostics is not None:
                        record = cue_diagnostics[
                            overlay["diagnostic_index"]
                        ]
                        record["applied_frames"] += 1
                        record["contribution_peak_sample"] = max(
                            record["contribution_peak_sample"],
                            abs(contribution),
                        )
                        record["contribution_sum_squares"] += (
                            contribution ** 2
                        )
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
                contribution = sample * overlay["gain"] * duck
                base[base_index] += contribution
                if diagnostics is not None:
                    record = cue_diagnostics[overlay["diagnostic_index"]]
                    record["applied_frames"] += 1
                    record["contribution_peak_sample"] = max(
                        record["contribution_peak_sample"],
                        abs(contribution),
                    )
                    record["contribution_sum_squares"] += contribution ** 2

    essential_sequence = None
    if essential_sequence_pcm is not None:
        if not isinstance(essential_sequence_pcm, bytes) or len(essential_sequence_pcm) % 2:
            raise AudioMixError("Required sound evidence could not be constructed.")
        essential_sequence = array("h")
        essential_sequence.frombytes(essential_sequence_pcm)
        if not essential_sequence or not any(essential_sequence):
            raise AudioMixError(
                "Required sound evidence is empty or silent."
            )
        base.extend([0.0] * int(0.35 * SAMPLE_RATE))
        base.extend(float(sample) for sample in essential_sequence)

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
    essential_sequence_diagnostics = None
    if essential_sequence is not None:
        sequence_start = len(result) - len(essential_sequence)
        rendered_sequence_peak = max(
            (abs(sample) for sample in result[sequence_start:]),
            default=0,
        )
        if rendered_sequence_peak == 0:
            raise AudioMixError(
                "Required sound evidence disappeared during telephone mixing."
            )
        essential_sequence_diagnostics = {
            "frames": len(essential_sequence),
            "source_peak_sample": max(
                abs(sample) for sample in essential_sequence
            ),
            "rendered_peak_sample": rendered_sequence_peak,
            "status": "present_in_final_mix",
        }
    output = _wav_bytes(result)
    final_metadata = _validate_final_wav(output)
    if diagnostics is not None:
        for record in cue_diagnostics:
            if record["applied_frames"]:
                record["status"] = (
                    "mixed"
                    if record["contribution_peak_sample"] > 0
                    else "mixed_silent"
                )
                rms = math.sqrt(
                    record["contribution_sum_squares"]
                    / record["applied_frames"]
                ) * master_gain
                contribution_peak = (
                    record["contribution_peak_sample"] * master_gain
                )
                record["contribution_peak_sample"] = round(
                    contribution_peak, 2
                )
                record["contribution_rms_dbfs"] = (
                    round(20 * math.log10(rms / 32768), 2)
                    if rms > 0
                    else None
                )
                record["contribution_peak_dbfs"] = (
                    round(
                        20
                        * math.log10(
                            contribution_peak / 32768
                        ),
                        2,
                    )
                    if contribution_peak > 0
                    else None
                )
            elif record["status"] == "scheduled":
                record["status"] = "not_mixed_no_output_frames"
            record.pop("contribution_sum_squares", None)
        diagnostics.clear()
        diagnostics.update({
            "status": "mixed",
            "mode": mix_mode,
            "speech_peak_sample": max((abs(sample) for sample in speech), default=0),
            "mixed_peak_sample": final_metadata["peak_sample"],
            "final_wav": final_metadata,
            "master_gain_db": (
                round(20 * math.log10(master_gain), 2)
                if master_gain > 0
                else None
            ),
            "contribution_level_method": (
                "Isolated cue contribution after master headroom gain; "
                "does not establish perceived audibility."
            ),
            "cues": cue_diagnostics,
            "essential_sequence": essential_sequence_diagnostics,
        })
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
                raise AudioMixError("The final recording is not valid telephone-player WAV.")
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


MASTER_SAMPLE_RATE = 24000
MAX_AUTHORED_TURNS = 128
MAX_AUTHORED_CUES = 32
SFX_ANCHORS = (
    "scene_opening",
    "before_dialogue",
    "between_segments",
    "character_arrival",
    "after_dialogue",
    "scene_ending",
    "dramatic_interruption",
)


def _read_master_wav(content, sample_rate=MASTER_SAMPLE_RATE):
    try:
        with wave.open(io.BytesIO(content), "rb") as wav_file:
            channels = wav_file.getnchannels()
            width = wav_file.getsampwidth()
            source_rate = wav_file.getframerate()
            frames = wav_file.getnframes()
            if (
                wav_file.getcomptype() != "NONE"
                or channels not in {1, 2}
                or width != 2
                or not 8000 <= source_rate <= 96000
                or frames <= 0
                or frames > source_rate * MAX_MIX_DURATION_SECONDS
            ):
                raise AudioMixError("An authored master has an unsupported PCM format.")
            raw = wav_file.readframes(frames)
    except (OSError, EOFError, wave.Error) as error:
        raise AudioMixError("An authored master is not a valid WAV recording.") from error
    decoded = array("h")
    decoded.frombytes(raw)
    if sys.byteorder != "little":
        decoded.byteswap()
    if channels == 2:
        mono = array("h")
        mono.extend(
            max(-32768, min(32767, (decoded[index] + decoded[index + 1]) // 2))
            for index in range(0, len(decoded), 2)
        )
        decoded = mono
    if source_rate == sample_rate:
        return decoded
    output_count = round(len(decoded) * sample_rate / source_rate)
    resampled = array("h")
    for output_index in range(output_count):
        position = output_index * source_rate / sample_rate
        left = min(len(decoded) - 1, int(position))
        right = min(len(decoded) - 1, left + 1)
        fraction = position - left
        resampled.append(
            max(-32768, min(32767, round(
                decoded[left] * (1 - fraction) + decoded[right] * fraction
            )))
        )
    return resampled


def _master_wav_bytes(samples, sample_rate=MASTER_SAMPLE_RATE):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        if sys.byteorder == "little":
            wav_file.writeframes(samples.tobytes())
        else:
            copied = array("h", samples)
            copied.byteswap()
            wav_file.writeframes(copied.tobytes())
    return output.getvalue()


def _equal_power_loop(samples, target_frames, crossfade_frames):
    if not samples or target_frames <= 0:
        return array("h")
    overlap = min(
        max(0, crossfade_frames),
        max(0, len(samples) // 2),
    )
    if overlap == 0:
        repeats = (target_frames + len(samples) - 1) // len(samples)
        return array("h", (samples * repeats)[:target_frames])
    output = array("d", samples)
    step = len(samples) - overlap
    while len(output) < target_frames:
        start = len(output) - overlap
        for index in range(overlap):
            position = (index + 1) / (overlap + 1)
            old_gain = math.cos(position * math.pi / 2)
            new_gain = math.sin(position * math.pi / 2)
            output[start + index] = (
                output[start + index] * old_gain
                + samples[index] * new_gain
            )
        output.extend(array("d", samples[overlap:]))
        if step <= 0:
            break
    return array("h", (
        max(-32768, min(32767, round(sample)))
        for sample in output[:target_frames]
    ))


def _fade_music(
    samples,
    fade_in_seconds,
    fade_out_seconds,
    *,
    sample_rate=MASTER_SAMPLE_RATE,
):
    faded = array("h", samples)
    total = len(faded)
    fade_in = min(total, max(0, round(fade_in_seconds * sample_rate)))
    fade_out = min(total, max(0, round(fade_out_seconds * sample_rate)))
    for index in range(fade_in):
        envelope = math.sin((index + 1) / max(1, fade_in) * math.pi / 2)
        faded[index] = round(faded[index] * envelope)
    for index in range(fade_out):
        envelope = math.cos((index + 1) / max(1, fade_out) * math.pi / 2)
        sample_index = total - fade_out + index
        faded[sample_index] = round(faded[sample_index] * envelope)
    return faded


def _faded_loop_samples(
    samples,
    target_frames,
    *,
    sample_rate,
    fade_in_seconds=0.15,
    fade_out_seconds=0.65,
):
    loop = _equal_power_loop(
        samples,
        target_frames,
        round(0.150 * sample_rate),
    )
    return _fade_music(
        loop,
        fade_in_seconds,
        fade_out_seconds,
        sample_rate=sample_rate,
    )


def mix_looping_cues_into_telephone_wav(telephone_wav, cues):
    """Layer validated looping beds onto an installed 8 kHz event in memory."""
    samples = _read_telephone_wav(telephone_wav)
    cues = list(cues or ())
    if not cues or len(cues) > MAX_AUTHORED_CUES:
        raise AudioMixError("An installed repair requires 1 to 32 looping cues.")
    mixed = array("d", (float(sample) for sample in samples))
    for cue in cues:
        if not isinstance(cue, dict) or cue.get("loop") is not True:
            raise AudioMixError("An installed ambience repair accepts looping cues only.")
        if cue.get("speech_overlap_behavior") == "avoid_speech":
            raise AudioMixError(
                "Speech-avoiding ambience cannot be repaired without authored dialogue boundaries."
            )
        audio = cue.get("audio")
        start_seconds = cue.get("start_seconds", 0.0)
        duration_seconds = cue.get("duration_seconds")
        gain_db = cue.get("gain_db", -10.0)
        if (
            not isinstance(audio, bytes)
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
                    or duration_seconds <= 0
                )
            )
            or isinstance(gain_db, bool)
            or not isinstance(gain_db, (int, float))
            or not math.isfinite(gain_db)
            or not -60 <= gain_db <= 24
        ):
            raise AudioMixError("An installed looping ambience cue is invalid.")
        cue_samples = _read_telephone_wav(audio)
        start = round(float(start_seconds) * SAMPLE_RATE)
        available_frames = max(0, len(samples) - start)
        count = (
            min(
                available_frames,
                round(float(duration_seconds) * SAMPLE_RATE),
            )
            if duration_seconds is not None
            else available_frames
        )
        if count <= 0:
            raise AudioMixError(
                "An installed looping ambience cue starts outside its event."
            )
        cue_samples = _faded_loop_samples(
            cue_samples,
            count,
            sample_rate=SAMPLE_RATE,
        )
        gain = gain_from_db(gain_db)
        for index, sample in enumerate(cue_samples):
            mixed[start + index] += sample * gain
    max_abs = max((abs(sample) for sample in mixed), default=0.0)
    peak_limit = 32767 * gain_from_db(-1.5)
    if max_abs > peak_limit:
        scale = peak_limit / max_abs
        mixed = array("d", (sample * scale for sample in mixed))
    return _wav_bytes(array("h", (
        max(-32768, min(32767, round(sample)))
        for sample in mixed
    )))


def _one_pole(samples, cutoff_hz, *, highpass):
    alpha = math.exp(
        -2.0 * math.pi * cutoff_hz / MASTER_SAMPLE_RATE
    )
    output = array("d")
    previous_input = 0.0
    previous_output = 0.0
    for sample in samples:
        value = float(sample)
        if highpass:
            result = alpha * (previous_output + value - previous_input)
            previous_input = value
        else:
            result = (1.0 - alpha) * value + alpha * previous_output
        previous_output = result
        output.append(result)
    return output


def _bandpass(samples, low_hz, high_hz):
    return _one_pole(
        _one_pole(samples, low_hz, highpass=True),
        high_hz,
        highpass=False,
    )


def _radio_static_samples(frame_count):
    low_alpha = math.exp(
        -2.0 * math.pi * 350 / MASTER_SAMPLE_RATE
    )
    high_alpha = math.exp(
        -2.0 * math.pi * 3000 / MASTER_SAMPLE_RATE
    )
    noise_state = 0x5EED
    previous_input = 0.0
    previous_highpass = 0.0
    previous_lowpass = 0.0
    for _ in range(frame_count):
        noise_state = (1664525 * noise_state + 1013904223) & 0xFFFFFFFF
        value = float(((noise_state >> 16) & 0x7FFF) - 16384)
        highpass = low_alpha * (
            previous_highpass + value - previous_input
        )
        previous_input = value
        previous_highpass = highpass
        lowpass = (1.0 - high_alpha) * highpass + high_alpha * previous_lowpass
        previous_lowpass = lowpass
        yield lowpass


def _apply_voice_effect(samples, effect):
    if not isinstance(effect, str) or effect not in VOICE_EFFECTS:
        raise AudioMixError(
            "Voice effect must be one of: none, tannoy, intercom, radio."
        )
    if effect == "none":
        return samples
    if effect == "tannoy":
        filtered = _bandpass(samples, 300, 3600)
        cabinet = _bandpass(filtered, 900, 1750)
        filtered = array(
            "d",
            (
                sample + resonance * 0.08
                for sample, resonance in zip(filtered, cabinet)
            ),
        )
        echo_delay = round(0.035 * MASTER_SAMPLE_RATE)
        output = array("d", filtered)
        output.extend([0.0] * echo_delay)
        for index, sample in enumerate(filtered):
            output[index + echo_delay] += sample * 0.08
        drive = 1.2
        normalization = math.tanh(drive)
        return array("h", (
            max(-30000, min(
                30000,
                round(
                    math.tanh(sample / 32768.0 * drive)
                    / normalization * 32768
                ),
            ))
            for sample in output
        ))
    if effect == "intercom":
        filtered = _bandpass(samples, 480, 2900)
        drive = 1.5
        normalization = math.tanh(drive)
        return array("h", (
            max(-30000, min(
                30000,
                round(
                    math.tanh(sample / 32768.0 * drive)
                    / normalization * 32768
                ),
            ))
            for sample in filtered
        ))

    filtered = _bandpass(samples, 350, 3000)
    static_rms = math.sqrt(
        sum(sample * sample for sample in _radio_static_samples(len(filtered)))
        / max(1, len(filtered))
    )
    static_gain = 260.0 / static_rms if static_rms else 0.0
    edge_fade_frames = round(0.010 * MASTER_SAMPLE_RATE)
    output = array("h")
    drive = 1.1
    normalization = math.tanh(drive)
    for index, (sample, static) in enumerate(
        zip(filtered, _radio_static_samples(len(filtered)))
    ):
        envelope = min(
            1.0,
            (index + 1) / max(1, edge_fade_frames),
            (len(filtered) - index) / max(1, edge_fade_frames),
        )
        mixed = sample + static * static_gain * envelope
        compressed = (
            math.tanh(mixed / 32768.0 * drive) / normalization * 32768
        )
        output.append(max(-30000, min(30000, round(compressed))))
    return output


def mix_authored_script(
    turns,
    *,
    ambience=None,
    sound_effects=(),
    music_cues=(),
    music_enabled=True,
    turn_gap_ms=300,
    turn_pause_ms=None,
    ambience_crossfade_ms=150,
    ambience_gain_db=-2.0,
    ambience_mode="under_dialogue",
    ambience_duck_db=-16.0,
    diagnostics=None,
):
    """Render one authored event to an unfiltered full-bandwidth PCM WAV master."""
    turns = list(turns or ())
    sound_effects = list(sound_effects or ())
    music_cues = list(music_cues or ())
    if type(music_enabled) is not bool:
        raise AudioMixError("The music-enabled setting must be true or false.")
    if not music_enabled:
        music_cues = []
    if not turns or len(turns) > MAX_AUTHORED_TURNS:
        raise AudioMixError("An authored event must contain 1 to 128 speech turns.")
    if len(sound_effects) > MAX_AUTHORED_CUES or len(music_cues) > MAX_AUTHORED_CUES:
        raise AudioMixError("An authored event contains too many audio cues.")
    if turn_pause_ms is not None:
        if turn_gap_ms != 300 and turn_gap_ms != turn_pause_ms:
            raise AudioMixError("Only one dialogue-turn pause value may be supplied.")
        turn_gap_ms = turn_pause_ms
    if type(turn_gap_ms) is not int or not 0 <= turn_gap_ms <= 2000:
        raise AudioMixError("Authored dialogue turn pauses must be between 0 and 2000 milliseconds.")
    if type(ambience_crossfade_ms) is not int or ambience_crossfade_ms != 150:
        raise AudioMixError("Looped ambience must use a 150-millisecond crossfade.")
    if ambience_mode not in {"under_dialogue", "between_dialogue_only"}:
        raise AudioMixError("The ambience mode is not supported.")
    if (
        isinstance(ambience_duck_db, bool)
        or not isinstance(ambience_duck_db, (int, float))
        or not math.isfinite(ambience_duck_db)
        or not -18.0 <= ambience_duck_db <= -14.0
    ):
        raise AudioMixError("Under-dialogue ambience ducking must be between -14 and -18 dB.")
    samples = array("h")
    dialogue_intervals = []
    speaker_trace = []
    cue_statuses = []
    inline_overlays = []
    gap_frames = round(turn_gap_ms * MASTER_SAMPLE_RATE / 1000)
    gap_required = False
    has_spoken = False
    pending_underlays = []
    for turn in turns:
        if not isinstance(turn, dict):
            raise AudioMixError("Every authored turn must be an object.")
        if turn.get("type") == "sfx":
            mode = turn.get("overlap_mode", "insert_beat")
            audio = turn.get("audio")
            essential = turn.get("essential") is True
            pause_before = turn.get("pause_before_ms", 0)
            pause_after = turn.get("pause_after_ms", 0)
            gain_db = turn.get("gain_db", -10.0)
            duck_db = turn.get("duck_db", -8.0)
            if (
                not isinstance(mode, str)
                or mode not in {"insert_beat", "under_next_turn"}
                or type(pause_before) is not int
                or not 0 <= pause_before <= 5000
                or type(pause_after) is not int
                or not 0 <= pause_after <= 5000
                or isinstance(gain_db, bool)
                or not isinstance(gain_db, (int, float))
                or not math.isfinite(gain_db)
                or not -60 <= gain_db <= 24
                or isinstance(duck_db, bool)
                or not isinstance(duck_db, (int, float))
                or not math.isfinite(duck_db)
                or not -24 <= duck_db <= 0
            ):
                raise AudioMixError("An inline sound-effect beat is invalid.")
            if not isinstance(audio, bytes):
                if essential:
                    raise EssentialSFXError("A required inline sound effect is unavailable.")
                cue_statuses.append({
                    "kind": "sound_effect",
                    "type": "sfx",
                    "asset_id": turn.get("asset_id"),
                    "revision": turn.get("revision"),
                    "status": "optional_missing",
                    "overlap_mode": mode,
                })
                continue
            try:
                effect = _read_master_wav(audio)
            except AudioMixError:
                if essential:
                    raise EssentialSFXError("A required inline sound effect is corrupt.") from None
                cue_statuses.append({
                    "kind": "sound_effect",
                    "type": "sfx",
                    "asset_id": turn.get("asset_id"),
                    "revision": turn.get("revision"),
                    "status": "optional_corrupt",
                    "overlap_mode": mode,
                })
                continue
            if not effect:
                if essential:
                    raise EssentialSFXError("A required inline sound effect is empty.")
                continue
            peak = max((abs(sample) for sample in effect), default=0)
            rms = math.sqrt(
                sum(sample * sample for sample in effect) / max(1, len(effect))
            )
            if peak < 64 or rms < 16:
                if essential:
                    raise EssentialSFXError("A required inline sound effect is silent.")
                cue_statuses.append({
                    "kind": "sound_effect",
                    "type": "sfx",
                    "asset_id": turn.get("asset_id"),
                    "revision": turn.get("revision"),
                    "status": "optional_silent",
                    "overlap_mode": mode,
                })
                continue
            if mode == "insert_beat":
                gap_required = False
                pause_before_frames = round(
                    pause_before * MASTER_SAMPLE_RATE / 1000
                )
                if (
                    len(samples) + pause_before_frames + len(effect)
                    + round(pause_after * MASTER_SAMPLE_RATE / 1000)
                    > MASTER_SAMPLE_RATE * MAX_AUTHORED_EVENT_DURATION_SECONDS
                ):
                    raise AudioMixError("The authored event exceeds the duration limit.")
                samples.extend([0] * pause_before_frames)
                start = len(samples)
                gain = gain_from_db(gain_db)
                samples.extend(
                    max(-32768, min(32767, round(sample * gain)))
                    for sample in effect
                )
                samples.extend([0] * round(pause_after * MASTER_SAMPLE_RATE / 1000))
                cue_statuses.append({
                    "kind": "sound_effect",
                    "type": "sfx",
                    "asset_id": turn.get("asset_id"),
                    "revision": turn.get("revision"),
                    "status": "inserted_beat",
                    "overlap_mode": mode,
                    "start_frame": start,
                    "duration_seconds": round(len(effect) / MASTER_SAMPLE_RATE, 3),
                    "gain_db": round(float(gain_db), 2),
                    "essential": essential,
                })
            else:
                pending_underlays.append((turn, pause_before))
                gap_required = has_spoken
            continue
        if not isinstance(turn.get("audio"), bytes):
            raise AudioMixError("Every authored speech turn must include its local audio.")
        if gap_required:
            samples.extend([0] * gap_frames)
        if pending_underlays:
            pause_before = max(
                (pause for _, pause in pending_underlays),
                default=0,
            )
            samples.extend([0] * round(pause_before * MASTER_SAMPLE_RATE / 1000))
        rendered = _read_master_wav(turn["audio"])
        if not rendered:
            raise AudioMixError("An authored speech turn is empty.")
        voice_effect = turn.get("voice_effect", "none")
        rendered = _apply_voice_effect(rendered, voice_effect)
        if (
            len(samples) + len(rendered)
            > MASTER_SAMPLE_RATE * MAX_AUTHORED_EVENT_DURATION_SECONDS
        ):
            raise AudioMixError("The authored event exceeds the duration limit.")
        start = len(samples)
        samples.extend(rendered)
        dialogue_intervals.append((start, len(samples)))
        speaker_trace.append({
            "speaker_id": str(turn.get("speaker_id", ""))[:80],
            "role": str(turn.get("role", ""))[:32],
            "voice_id": str(turn.get("voice_id", ""))[:80],
            "performance_direction": str(turn.get("performance_direction", ""))[:2000],
            "voice_effect": voice_effect,
        })
        if pending_underlays:
            for item, _ in pending_underlays:
                inline_overlays.append({
                    "audio": item["audio"],
                    "asset_id": item.get("asset_id"),
                    "revision": item.get("revision"),
                    "anchor_id": "between_segments",
                    "start_seconds": start / MASTER_SAMPLE_RATE,
                    "gain_db": item.get("gain_db", -10.0),
                    "duck_db": item.get("duck_db", -8.0),
                    "speech_overlap_behavior": "duck_under_dialogue",
                    "essential": item.get("essential") is True,
                    "overlap_mode": "under_next_turn",
                })
            pause_after = max(
                (item.get("pause_after_ms", 0) for item, _ in pending_underlays),
                default=0,
            )
            if pause_after:
                if (
                    len(samples) + round(pause_after * MASTER_SAMPLE_RATE / 1000)
                    > MASTER_SAMPLE_RATE * MAX_AUTHORED_EVENT_DURATION_SECONDS
                ):
                    raise AudioMixError("The authored event exceeds the duration limit.")
                samples.extend([0] * round(pause_after * MASTER_SAMPLE_RATE / 1000))
        pending_underlays = []
        gap_required = True
        has_spoken = True
    if pending_underlays:
        raise AudioMixError("An inline under-next sound effect has no following speech turn.")
    if len(samples) > MASTER_SAMPLE_RATE * MAX_AUTHORED_EVENT_DURATION_SECONDS:
        raise AudioMixError("The authored event exceeds the duration limit.")
    pre_dialogue_anchors = {
        "opening_signature",
        "scene_opening",
        "before_dialogue",
    }
    post_dialogue_anchors = {
        "after_dialogue",
        "scene_ending",
        "success_closing",
        "failure_closing",
    }
    pre_dialogue_end = 0
    post_music_end = 0
    post_sfx_end = 0
    for kind, cues in (("sound_effect", sound_effects), ("music", music_cues)):
        for cue in cues:
            if not isinstance(cue, dict):
                continue
            anchor = str(cue.get("anchor_id") or cue.get("placement") or "")
            if anchor not in pre_dialogue_anchors | post_dialogue_anchors:
                continue
            audio = cue.get("audio")
            if not isinstance(audio, bytes):
                continue
            try:
                cue_length = len(_read_master_wav(audio))
            except AudioMixError:
                continue
            offset = cue.get("start_seconds", 0.0)
            duration = cue.get("duration_seconds")
            if (
                isinstance(offset, bool)
                or not isinstance(offset, (int, float))
                or not math.isfinite(offset)
                or offset < 0
                or isinstance(duration, bool)
                or (duration is not None and (
                    not isinstance(duration, (int, float))
                    or not math.isfinite(duration)
                    or duration <= 0
                ))
            ):
                continue
            cue_frames = cue_length
            if duration is not None:
                cue_frames = min(
                    cue_frames,
                    round(float(duration) * MASTER_SAMPLE_RATE),
                )
            cue_end = round(float(offset) * MASTER_SAMPLE_RATE) + cue_frames
            if anchor in pre_dialogue_anchors:
                pre_dialogue_end = max(pre_dialogue_end, cue_end)
            elif kind == "music":
                post_music_end = max(post_music_end, cue_end)
            else:
                post_sfx_end = max(post_sfx_end, cue_end)
    post_sfx_start_offset = post_music_end + (
        round(0.120 * MASTER_SAMPLE_RATE)
        if post_music_end and post_sfx_end
        else 0
    )
    post_dialogue_end = max(
        post_music_end,
        post_sfx_start_offset + post_sfx_end,
    )
    pre_dialogue_frames = (
        pre_dialogue_end + round(0.120 * MASTER_SAMPLE_RATE)
        if pre_dialogue_end
        else 0
    )
    post_dialogue_start = (
        pre_dialogue_frames
        + len(samples)
        + (round(0.120 * MASTER_SAMPLE_RATE) if post_dialogue_end else 0)
    )
    post_dialogue_frames = (
        post_dialogue_end + round(0.120 * MASTER_SAMPLE_RATE)
        if post_dialogue_end
        else 0
    )
    dialogue_timeline_end = pre_dialogue_frames + len(samples)
    has_post_dialogue_closing_music = False
    for cue in music_cues:
        if (
            not isinstance(cue, dict)
            or str(cue.get("anchor_id") or cue.get("placement") or "")
            not in {"success_closing", "failure_closing"}
            or not isinstance(cue.get("audio"), bytes)
        ):
            continue
        try:
            if _read_master_wav(cue["audio"]):
                has_post_dialogue_closing_music = True
                break
        except AudioMixError:
            continue
    music_tail_cue_ids = set()
    for cue in music_cues:
        if not isinstance(cue, dict) or not isinstance(cue.get("audio"), bytes):
            continue
        anchor = str(cue.get("anchor_id") or cue.get("placement") or "")
        cover_scene = cue.get("cover_scene") is True
        if (
            (anchor != "underscore" and not cover_scene)
            or has_post_dialogue_closing_music
        ):
            continue
        try:
            cue_samples = _read_master_wav(cue["audio"])
        except AudioMixError:
            continue
        if not cue_samples:
            continue
        offset = cue.get("start_seconds", 0.0)
        duration = cue.get("duration_seconds")
        if (
            isinstance(offset, bool)
            or not isinstance(offset, (int, float))
            or not math.isfinite(offset)
            or offset < 0
            or isinstance(duration, bool)
            or (duration is not None and (
                not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration <= 0
            ))
        ):
            continue
        cue_offset = round(float(offset) * MASTER_SAMPLE_RATE)
        if anchor in pre_dialogue_anchors:
            cue_start = cue_offset
        elif anchor in post_dialogue_anchors:
            cue_start = post_dialogue_start + cue_offset
        else:
            cue_start = pre_dialogue_frames + cue_offset
        if cue_start > dialogue_timeline_end:
            continue
        cue_end = (
            cue_start + round(float(duration) * MASTER_SAMPLE_RATE)
            if duration is not None
            else cue_start + len(cue_samples)
        )
        reaches_dialogue_end = (
            cue.get("loop") is True
            and (duration is None or cue_end >= dialogue_timeline_end)
        ) or (
            anchor == "underscore"
            and cue_end >= dialogue_timeline_end
        )
        if cover_scene or (anchor == "underscore" and reaches_dialogue_end):
            music_tail_cue_ids.add(id(cue))
    tail_kind = "music_fade_out" if music_tail_cue_ids else "silence"
    tail_seconds = (
        MUSIC_TAIL_SECONDS
        if music_tail_cue_ids
        else SPEECH_SILENCE_TAIL_SECONDS
    )
    tail_frames = round(tail_seconds * MASTER_SAMPLE_RATE)
    post_dialogue_frames += tail_frames
    if (
        pre_dialogue_frames
        + len(samples)
        + post_dialogue_frames
        > MASTER_SAMPLE_RATE * MAX_AUTHORED_EVENT_DURATION_SECONDS
    ):
        raise AudioMixError("The authored event exceeds the duration limit.")
    for cue_status in cue_statuses:
        if isinstance(cue_status.get("start_frame"), int):
            cue_status["start_frame"] += pre_dialogue_frames
            cue_status["start_seconds"] = round(
                cue_status["start_frame"] / MASTER_SAMPLE_RATE, 3
            )
    dialogue_intervals = [
        (start + pre_dialogue_frames, end + pre_dialogue_frames)
        for start, end in dialogue_intervals
    ]
    mixed = array("d", [0.0]) * pre_dialogue_frames
    mixed.extend(float(sample) for sample in samples)
    mixed.extend([0.0] * post_dialogue_frames)
    if ambience is not None:
        ambience_essential = (
            isinstance(ambience, dict) and ambience.get("essential") is True
        )
        ambience_warning = "optional_missing"
        try:
            if not isinstance(ambience, dict):
                raise AudioMixError("The ambience instruction is invalid.")
            ambience_samples = _read_master_wav(ambience["audio"])
        except KeyError:
            if ambience_essential:
                raise AudioMixError("Required ambience is unavailable.") from None
            ambience_samples = None
            ambience_warning = "optional_missing"
        except (TypeError, AudioMixError):
            if ambience_essential:
                raise AudioMixError("Required ambience is unavailable.") from None
            ambience_samples = None
            ambience_warning = "optional_corrupt"
        if ambience_samples:
            peak = max((abs(sample) for sample in ambience_samples), default=0)
            rms = math.sqrt(
                sum(sample * sample for sample in ambience_samples)
                / max(1, len(ambience_samples))
            )
            if peak < 64 or rms < 16:
                if ambience_essential:
                    raise AudioMixError("Required ambience is silent or invalid.")
                ambience_samples = None
                ambience_warning = "optional_silent"
        if ambience_samples:
            loop = _equal_power_loop(
                ambience_samples,
                len(mixed),
                round(ambience_crossfade_ms * MASTER_SAMPLE_RATE / 1000),
            )
            quiet_gain = gain_from_db(float(ambience_gain_db))
            if ambience_mode == "under_dialogue":
                duck_ratio = gain_from_db(float(ambience_duck_db))
                duck_envelope = array("d", [1.0]) * len(mixed)
                attack_frames = round(0.080 * MASTER_SAMPLE_RATE)
                release_frames = round(0.250 * MASTER_SAMPLE_RATE)
                for start, end in dialogue_intervals:
                    attack = min(attack_frames, end - start)
                    for frame in range(attack):
                        duck_envelope[start + frame] = min(
                            duck_envelope[start + frame],
                            1.0 + (duck_ratio - 1.0) * (frame + 1) / max(1, attack),
                        )
                    for frame in range(start + attack, end):
                        duck_envelope[frame] = min(
                            duck_envelope[frame], duck_ratio
                        )
                    release_end = min(len(mixed), end + release_frames)
                    for frame in range(end, release_end):
                        position = (frame - end + 1) / max(1, release_frames)
                        duck_envelope[frame] = min(
                            duck_envelope[frame],
                            duck_ratio + (1.0 - duck_ratio) * position,
                        )
                tail_start = len(mixed) - tail_frames
                for sample_index, sample in enumerate(loop):
                    if sample_index >= tail_start:
                        tail_position = (
                            sample_index - tail_start + 1
                        ) / max(1, tail_frames)
                        tail_gain = math.cos(
                            min(1.0, tail_position) * math.pi / 2
                        )
                    else:
                        tail_gain = 1.0
                    mixed[sample_index] += (
                        sample
                        * quiet_gain
                        * duck_envelope[sample_index]
                        * tail_gain
                    )
                ambience_details = {
                    "mode": ambience_mode,
                    "duck_db": float(ambience_duck_db),
                    "attack_ms": 80,
                    "release_ms": 250,
                    "active_gaps": 0,
                }
            else:
                fade_frames = round(0.200 * MASTER_SAMPLE_RATE)
                active_gaps = 0
                for index in range(len(dialogue_intervals) - 1):
                    gap_start = dialogue_intervals[index][1]
                    gap_end = dialogue_intervals[index + 1][0]
                    gap_length = gap_end - gap_start
                    if gap_length <= round(0.600 * MASTER_SAMPLE_RATE):
                        continue
                    active_gaps += 1
                    fade = min(fade_frames, gap_length // 2)
                    for frame in range(gap_start, gap_end):
                        envelope = 1.0
                        if fade:
                            envelope = min(
                                envelope,
                                (frame - gap_start + 1) / fade,
                                (gap_end - frame) / fade,
                            )
                        mixed[frame] += (
                            loop[frame] * quiet_gain * max(0.0, envelope)
                        )
                ambience_details = {
                    "mode": ambience_mode,
                    "duck_db": None,
                    "attack_ms": 0,
                    "release_ms": 0,
                    "fade_ms": 200,
                    "minimum_gap_ms": 600,
                    "active_gaps": active_gaps,
                }
            cue_statuses.append({
                "kind": "ambience",
                "status": "mixed_with_equal_power_loop",
                "crossfade_ms": ambience_crossfade_ms,
                **ambience_details,
            })
        else:
            cue_statuses.append({
                "kind": "ambience",
                "status": ambience_warning,
            })

    reserved_sfx_intervals = []

    def place_cue(cue, kind):
        if not isinstance(cue, dict):
            raise AudioMixError(f"The {kind} cue is invalid.")
        audio = cue.get("audio")
        essential = cue.get("essential") is True
        anchor = str(cue.get("anchor_id") or cue.get("placement") or "")
        if kind == "sound_effect":
            groups = cue.get("countable_groups")
            expected_count = cue.get("expected_count")
            expected_event_groups = cue.get("expected_event_groups")
            groups_valid = (
                groups is None
                or (
                    isinstance(groups, list)
                    and 1 <= len(groups) <= 32
                    and all(type(group) is int and 1 <= group <= 99 for group in groups)
                )
            )
            event_groups_valid = (
                expected_event_groups is None
                or (
                    isinstance(expected_event_groups, list)
                    and 1 <= len(expected_event_groups) <= 32
                    and all(
                        type(group) is int and 1 <= group <= 99
                        for group in expected_event_groups
                    )
                )
            )
            count_valid = (
                expected_count is None
                or (
                    type(expected_count) is int
                    and expected_count > 0
                    and groups is not None
                    and groups_valid
                    and sum(groups) == expected_count
                )
            )
            event_match_valid = (
                groups is None
                and expected_count is None
                or (
                    event_groups_valid
                    and expected_event_groups is not None
                    and groups == expected_event_groups
                    and expected_count == sum(expected_event_groups)
                )
            )
            if (
                anchor not in SFX_ANCHORS
                or not groups_valid
                or not event_groups_valid
                or not count_valid
                or not event_match_valid
            ):
                if essential:
                    raise EssentialSFXError(
                        "An essential sound-effect anchor or countable group is invalid."
                    )
                cue_statuses.append({
                    "kind": kind,
                    "anchor": anchor[:80],
                    "status": "optional_invalid_anchor_or_groups",
                })
                return
        if not isinstance(audio, bytes):
            if essential:
                if kind == "sound_effect":
                    raise EssentialSFXError(
                        f"Required sound-effect anchor {anchor} is unavailable."
                    )
                raise AudioMixError(f"Required {kind} anchor is unavailable.")
            cue_statuses.append({
                "kind": kind,
                "anchor": anchor[:80],
                "status": "optional_missing",
            })
            return
        try:
            cue_samples = _read_master_wav(audio)
        except AudioMixError:
            if essential:
                if kind == "sound_effect":
                    raise EssentialSFXError(
                        f"Required sound-effect anchor {anchor} is corrupt."
                    ) from None
                raise
            cue_statuses.append({
                "kind": kind,
                "anchor": anchor[:80],
                "status": "optional_corrupt",
            })
            return
        if not cue_samples:
            if essential:
                if kind == "sound_effect":
                    raise EssentialSFXError(
                        f"Required sound-effect anchor {anchor} is empty."
                    )
                raise AudioMixError(f"Required {kind} anchor is empty.")
            cue_statuses.append({
                "kind": kind,
                "anchor": anchor[:80],
                "status": "optional_empty",
            })
            return
        if kind == "sound_effect":
            peak = max((abs(sample) for sample in cue_samples), default=0)
            rms = math.sqrt(
                sum(sample * sample for sample in cue_samples)
                / max(1, len(cue_samples))
            )
            if peak < 64 or rms < 16:
                if essential:
                    raise EssentialSFXError(
                        f"Required sound-effect anchor {anchor} is silent."
                    )
                cue_statuses.append({
                    "kind": kind,
                    "anchor": anchor[:80],
                    "status": "optional_silent",
                })
                return
        offset = cue.get("start_seconds", 0.0)
        duration = cue.get("duration_seconds")
        if (
            isinstance(offset, bool)
            or not isinstance(offset, (int, float))
            or not math.isfinite(offset)
            or offset < 0
            or isinstance(duration, bool)
            or (duration is not None and (
                not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration <= 0
            ))
            or (
                "loop" in cue
                and type(cue.get("loop")) is not bool
            )
        ):
            if essential and kind == "sound_effect":
                raise EssentialSFXError(
                    f"Required sound-effect anchor {anchor} has invalid timing."
                )
            raise AudioMixError(f"The {kind} cue timing is invalid.")
        anchor_start = round(float(offset) * MASTER_SAMPLE_RATE)
        if anchor in pre_dialogue_anchors:
            start = anchor_start
        elif anchor in post_dialogue_anchors:
            start = post_dialogue_start + anchor_start
            if kind == "sound_effect":
                start += post_sfx_start_offset
        else:
            start = pre_dialogue_frames + anchor_start
        raw_cue_frames = len(cue_samples)
        requested_frames = (
            round(float(duration) * MASTER_SAMPLE_RATE)
            if duration is not None
            else raw_cue_frames
        )
        looped = False
        fade_in_seconds = 0.15
        fade_out_seconds = 0.65
        crossfade_ms = 400
        if kind == "music":
            fade_in_seconds = cue.get("fade_in_seconds", 0.15)
            fade_out_seconds = cue.get("fade_out_seconds", 0.65)
            crossfade_ms = cue.get("crossfade_ms", 400)
            if (
                isinstance(fade_in_seconds, bool)
                or not isinstance(fade_in_seconds, (int, float))
                or not math.isfinite(fade_in_seconds)
                or not 0 <= fade_in_seconds <= 10
                or isinstance(fade_out_seconds, bool)
                or not isinstance(fade_out_seconds, (int, float))
                or not math.isfinite(fade_out_seconds)
                or not 0 <= fade_out_seconds <= 10
                or type(crossfade_ms) is not int
                or not 0 <= crossfade_ms <= 2000
                or type(cue.get("loop", False)) is not bool
                or type(cue.get("cover_scene", False)) is not bool
            ):
                raise AudioMixError("Music fade and loop settings are invalid.")
            is_underscore = anchor == "underscore"
            cover_scene = cue.get("cover_scene") is True
            extends_through_tail = id(cue) in music_tail_cue_ids
            should_loop = (is_underscore or cover_scene) and (
                cue.get("loop") is True
                or cover_scene
                or extends_through_tail
                or (
                    cue.get("loop") is not False
                    and requested_frames > len(cue_samples)
                )
            )
            available_frames = max(0, len(mixed) - start)
            if extends_through_tail:
                requested_frames = available_frames
                fade_out_seconds = MUSIC_TAIL_SECONDS
            elif has_post_dialogue_closing_music and (
                is_underscore or cover_scene
            ):
                dialogue_frames = min(
                    available_frames,
                    max(0, dialogue_timeline_end - start),
                )
                requested_frames = (
                    dialogue_frames
                    if cue.get("loop") is True or cover_scene
                    else min(requested_frames, dialogue_frames)
                )
            elif cover_scene or (
                is_underscore and cue.get("loop") is True and duration is None
            ):
                requested_frames = available_frames
            count = min(requested_frames, available_frames)
            if should_loop and count > 0:
                cue_samples = _equal_power_loop(
                    cue_samples,
                    count,
                    round(crossfade_ms * MASTER_SAMPLE_RATE / 1000),
                )
                looped = count > raw_cue_frames
            else:
                cue_samples = cue_samples[:count]
            cue_samples = _fade_music(
                cue_samples,
                float(fade_in_seconds),
                float(fade_out_seconds),
            )
            count = len(cue_samples)
        elif cue.get("loop") is True:
            scene_end = min(len(mixed), dialogue_timeline_end)
            available_frames = max(0, scene_end - start)
            loop_target = (
                min(requested_frames, available_frames)
                if duration is not None
                else available_frames
            )
            count = min(loop_target, available_frames)
            crossfade_ms = 150
            looped = True
            cue_samples = _faded_loop_samples(
                cue_samples,
                count,
                sample_rate=MASTER_SAMPLE_RATE,
                fade_in_seconds=fade_in_seconds,
                fade_out_seconds=fade_out_seconds,
            )
        else:
            count = min(len(cue_samples), requested_frames)
            cue_samples = cue_samples[:count]
        if count <= 0:
            if essential and kind == "sound_effect":
                raise EssentialSFXError(
                    f"Required sound-effect anchor {anchor} is outside its authored event."
                )
            cue_statuses.append({
                "kind": kind,
                "anchor": anchor[:80],
                "status": "optional_timing_out_of_range",
            })
            return
        end = start + count
        overlap_behavior = cue.get("speech_overlap_behavior")
        if kind == "sound_effect" and cue.get("loop") is True:
            overlap_behavior = (
                "avoid_speech" if overlap_behavior == "avoid_speech"
                else "allow_overlap"
            )
        elif overlap_behavior is None:
            overlap_behavior = "between_dialogue_only"
        requested_start = start
        safe_gap_required = (
            kind == "sound_effect"
            and (
                overlap_behavior in {
                    "between_dialogue_only",
                    "never_overlap_dialogue",
                }
                or (
                    cue.get("loop") is True
                    and overlap_behavior == "avoid_speech"
                )
            )
            and anchor not in pre_dialogue_anchors | post_dialogue_anchors
        )
        if safe_gap_required:
            safe_end = len(mixed) - tail_frames
            if post_music_end:
                safe_end = min(safe_end, post_dialogue_start)
            safe_gaps = []
            gap_start = pre_dialogue_frames
            for dialogue_start, dialogue_end in dialogue_intervals:
                if gap_start < dialogue_start:
                    safe_gaps.append((gap_start, min(dialogue_start, safe_end)))
                gap_start = max(gap_start, dialogue_end)
                if gap_start >= safe_end:
                    break
            if gap_start < safe_end:
                safe_gaps.append((gap_start, safe_end))
            scheduled_start = None
            for gap_start, gap_end in safe_gaps:
                candidate = max(start, gap_start)
                if candidate >= gap_end:
                    continue
                for occupied_start, occupied_end in reserved_sfx_intervals:
                    if candidate + count <= occupied_start:
                        break
                    if candidate < occupied_end and candidate + count > occupied_start:
                        candidate = occupied_end
                if candidate + count <= gap_end:
                    scheduled_start = candidate
                    break
            if scheduled_start is None:
                if essential:
                    raise EssentialSFXError(
                        f"Required sound-effect anchor {anchor} has no safe dialogue gap."
                    )
                cue_statuses.append({
                    "kind": kind,
                    "anchor": anchor[:80],
                    "status": "optional_no_safe_dialogue_gap",
                    "requested_start_seconds": round(
                        requested_start / MASTER_SAMPLE_RATE, 3
                    ),
                })
                return
            start = scheduled_start
            end = start + count
            reserved_sfx_intervals.append((start, end))
            reserved_sfx_intervals.sort()
        if end > len(mixed):
            if essential:
                if kind == "sound_effect":
                    raise EssentialSFXError(
                        f"Required sound-effect anchor {anchor} is outside its authored event."
                    )
                raise AudioMixError(f"Required {kind} cue is outside its authored event.")
            cue_statuses.append({
                "kind": kind,
                "anchor": anchor[:80],
                "status": "optional_timing_out_of_range",
            })
            return
        speech_overlap = any(
            start < dialogue_end and end > dialogue_start
            for dialogue_start, dialogue_end in dialogue_intervals
        )
        if kind == "music" and overlap_behavior == "between_dialogue_only" and speech_overlap:
            if cue.get("essential") is True:
                raise AudioMixError("Required music is timed under dialogue.")
            cue_statuses.append({
                "kind": kind,
                "anchor": anchor[:80],
                "status": "optional_music_skipped_under_dialogue",
            })
            return
        is_underscore = kind == "music" and anchor == "underscore"
        default_gain_db = (
            -14.0
            if is_underscore
            else -16.0
            if kind == "music"
            else -10.0
        )
        gain_db = float(cue.get("gain_db", default_gain_db))
        default_duck_db = (
            -4.0
            if is_underscore
            else -2.0
            if kind == "music"
            else -8.0
        )
        duck_db = float(cue.get("duck_db", default_duck_db))
        gain = gain_from_db(gain_db)
        duck_gain = gain_from_db(duck_db)
        duck_release_frames = round(0.250 * MASTER_SAMPLE_RATE)
        duck_attack_frames = round(0.080 * MASTER_SAMPLE_RATE)
        duck_intervals = []
        if overlap_behavior == "duck_under_dialogue":
            for dialogue_start, dialogue_end in dialogue_intervals:
                if (
                    duck_intervals
                    and dialogue_start
                    <= duck_intervals[-1][1] + duck_release_frames
                ):
                    duck_intervals[-1] = (
                        duck_intervals[-1][0],
                        max(duck_intervals[-1][1], dialogue_end),
                    )
                else:
                    duck_intervals.append((dialogue_start, dialogue_end))
        interval_index = 0
        for offset_index in range(count):
            sample_index = start + offset_index
            while (
                interval_index < len(duck_intervals)
                and sample_index
                >= duck_intervals[interval_index][1] + duck_release_frames
            ):
                interval_index += 1
            scale = 1.0
            if interval_index < len(duck_intervals):
                dialogue_start, dialogue_end = duck_intervals[interval_index]
                if sample_index < dialogue_start:
                    scale = 1.0
                elif sample_index < dialogue_end:
                    attack = min(
                        duck_attack_frames,
                        dialogue_end - dialogue_start,
                    )
                    if sample_index < dialogue_start + attack:
                        position = (
                            sample_index - dialogue_start + 1
                        ) / max(1, attack)
                        scale = 1.0 + (duck_gain - 1.0) * position
                    else:
                        scale = duck_gain
                elif sample_index < dialogue_end + duck_release_frames:
                    position = (
                        sample_index - dialogue_end + 1
                    ) / duck_release_frames
                    scale = duck_gain + (1.0 - duck_gain) * position
            mixed[sample_index] += cue_samples[offset_index] * gain * scale
        cue_statuses.append({
            "kind": kind,
            "type": "sfx" if kind == "sound_effect" and cue.get("overlap_mode") else None,
            "anchor": anchor[:80],
            "status": "mixed",
            "overlap_mode": cue.get("overlap_mode"),
            "asset_id": cue.get("asset_id"),
            "revision": cue.get("revision"),
            "gain_db": round(gain_db, 2),
            "duck_db_under_speech": (
                round(duck_db, 2)
                if overlap_behavior == "duck_under_dialogue"
                else None
            ),
            "effective_gain_db_under_speech": (
                round(gain_db + duck_db, 2)
                if overlap_behavior == "duck_under_dialogue"
                else None
            ),
            "requested_start_seconds": round(
                requested_start / MASTER_SAMPLE_RATE, 3
            ),
            "start_seconds": round(start / MASTER_SAMPLE_RATE, 3),
            "duration_seconds": round(count / MASTER_SAMPLE_RATE, 3),
            "fade_in_seconds": (
                round(float(fade_in_seconds), 3)
                if kind == "music" or looped
                else None
            ),
            "fade_out_seconds": (
                round(float(fade_out_seconds), 3)
                if kind == "music" or looped
                else None
            ),
            "looped": looped,
            "crossfade_ms": crossfade_ms if looped else None,
        })

    sound_effects = [*sound_effects, *inline_overlays]
    if len(sound_effects) > MAX_AUTHORED_CUES + MAX_AUTHORED_TURNS:
        raise AudioMixError("An authored event contains too many audio cues.")
    for cue in sound_effects:
        place_cue(cue, "sound_effect")
    for cue in music_cues:
        place_cue(cue, "music")

    peak = max((abs(value) for value in mixed), default=0.0)
    output_gain = min(1.0, 30000 / peak) if peak else 1.0
    rendered = array("h", (
        max(-32768, min(32767, round(value * output_gain)))
        for value in mixed
    ))
    result = _master_wav_bytes(rendered)
    if diagnostics is not None:
        diagnostics.clear()
        diagnostics.update({
            "sample_rate_hz": MASTER_SAMPLE_RATE,
            "channels": 1,
            "sample_width_bytes": 2,
            "duration_seconds": round(len(rendered) / MASTER_SAMPLE_RATE, 3),
            "trailing_tail_seconds": tail_seconds,
            "trailing_tail_kind": tail_kind,
            "turn_gap_ms": turn_gap_ms,
            "ambience_crossfade_ms": ambience_crossfade_ms,
            "ambience_mode": ambience_mode,
            "speakers": speaker_trace,
            "cues": cue_statuses,
            "master_filtering": "none",
            "master_headroom_gain_db": round(
                20 * math.log10(output_gain), 2
            ) if output_gain else None,
        })
    return result


__all__ = [
    "AudioMixError",
    "BLOCK_FRAMES",
    "DEFAULT_MIX_SETTINGS",
    "EssentialSFXError",
    "MAX_MIX_CUES",
    "MAX_MIX_DURATION_SECONDS",
    "MAX_AUTHORED_EVENT_DURATION_SECONDS",
    "MASTER_SAMPLE_RATE",
    "SFX_ANCHORS",
    "VOICE_EFFECTS",
    "gain_from_db",
    "mix_authored_script",
    "mix_cache_key",
    "mix_telephone_wav",
]
