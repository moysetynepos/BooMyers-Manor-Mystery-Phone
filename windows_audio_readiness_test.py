#!/usr/bin/env python3
"""Offline production-audio readiness check; never contacts Gemini or Home Assistant."""

import argparse
import base64
import hashlib
import io
import json
import os
import tempfile
import wave
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine


class AudioReadinessError(RuntimeError):
    def __init__(self, category):
        self.category = category
        super().__init__(category)


def _desktop_directory():
    if os.name == "nt":
        import ctypes

        desktop_path = ctypes.create_unicode_buffer(32768)
        result = ctypes.windll.shell32.SHGetFolderPathW(
            None, 0x0010, None, 0, desktop_path
        )
        if result != 0:
            raise OSError("Could not locate the current user's Desktop folder")
        return Path(desktop_path.value)
    return Path.home() / "Desktop"


def _create_artifact_directory():
    results_root = _desktop_directory() / "BooMyers-Test-Results"
    results_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(results_root, 0o700)

    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    base_name = f"audio-readiness-{timestamp}"
    suffix = 0
    while True:
        name = base_name if suffix == 0 else f"{base_name}-{suffix:02d}"
        artifact_directory = results_root / name
        try:
            artifact_directory.mkdir(mode=0o700)
        except FileExistsError:
            suffix += 1
            continue
        break
    if os.name == "posix":
        os.chmod(artifact_directory, 0o700)
    return artifact_directory


def _is_within(path, directory):
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def _audio_only_state(saved_state):
    case = saved_state.get("case") if isinstance(saved_state, dict) else None
    stages = case.get("stages") if isinstance(case, dict) else None
    if not isinstance(stages, list) or len(stages) != 5:
        raise AudioReadinessError("fixture_must_have_five_stages")

    audio_stages = []
    speaker_names = set()
    total_turns = 0
    for stage in stages:
        turns = stage.get("dialogue_turns") if isinstance(stage, dict) else None
        if not isinstance(turns, list) or not 1 <= len(turns) <= engine.MAX_DIALOGUE_TURNS:
            raise AudioReadinessError("fixture_dialogue_invalid")
        audio_turns = []
        for turn in turns:
            if (
                not isinstance(turn, dict)
                or not isinstance(turn.get("speaker"), str)
                or not turn["speaker"].strip()
                or not isinstance(turn.get("text"), str)
                or not turn["text"].strip()
                or len(turn["text"]) > 800
            ):
                raise AudioReadinessError("fixture_dialogue_invalid")
            audio_turns.append(
                {"speaker": turn["speaker"], "text": turn["text"]}
            )
            speaker_names.add(turn["speaker"])
            total_turns += 1

        spoken_words = len(
            " ".join(turn["text"] for turn in audio_turns).split()
        )
        if not (
            engine.PRODUCTION_DIALOGUE_MIN_WORDS
            <= spoken_words
            <= engine.PRODUCTION_DIALOGUE_MAX_WORDS
        ):
            raise AudioReadinessError("fixture_dialogue_word_count_invalid")
        audio_stages.append({"dialogue_turns": audio_turns})

    stored_profiles = case.get("voice_profiles", {})
    profiles = {
        speaker: stored_profiles[speaker]
        for speaker in speaker_names
        if isinstance(stored_profiles, dict)
        and speaker in stored_profiles
        and isinstance(stored_profiles[speaker], dict)
    }
    return {
        "active": True,
        "theme_code": "11",
        "theme_name": engine.THEMES["11"]["name"],
        "difficulty": 1,
        "difficulty_name": engine.DIFFICULTY_PROFILES[1]["name"],
        "stage_count": 5,
        "case_id": "offline-audio-fixture",
        "current_stage": 0,
        "villain_name": "The audio fixture caller",
        "case": {"stages": audio_stages, "voice_profiles": profiles},
    }, total_turns


def _load_saved_case(path):
    results_root = _desktop_directory() / "BooMyers-Test-Results"
    try:
        fixture_path = Path(path).resolve(strict=True)
    except OSError:
        raise AudioReadinessError("fixture_unreadable") from None
    if (
        fixture_path.name != "case_state.json"
        or not _is_within(fixture_path, results_root)
        or not fixture_path.is_file()
    ):
        raise AudioReadinessError("fixture_path_not_allowed")
    try:
        raw_data = fixture_path.read_bytes()
    except OSError:
        raise AudioReadinessError("fixture_unreadable") from None
    if len(raw_data) > 5 * 1024 * 1024:
        raise AudioReadinessError("fixture_size_invalid")
    try:
        saved_state = json.loads(raw_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AudioReadinessError("fixture_json_invalid") from None
    state, turn_count = _audio_only_state(saved_state)
    return state, turn_count, fixture_path, hashlib.sha256(raw_data).hexdigest()


def _synthetic_state():
    turns = [
        {
            "speaker": "The Caller",
            "text": (
                "The caller heard the old bell ring once, then watched the quiet "
                "hallway settle in the evening."
            ),
        },
        {
            "speaker": "The Witness",
            "text": (
                "Each measured detail remained clear across the telephone line, "
                "and the witness remembered the sequence without hesitation."
            ),
        },
        {
            "speaker": "The Caller",
            "text": (
                "No outside knowledge is needed; listen closely and follow each "
                "description in the order that it was given."
            ),
        },
    ]
    case = {
        "supporting_characters": ["The Caller", "The Witness"],
        "stages": [
            {"dialogue_turns": [dict(turn) for turn in turns]}
            for _ in range(5)
        ],
    }
    case["voice_profiles"] = engine._case_voice_profiles(case, "The Caller")
    state, turn_count = _audio_only_state({"case": case})
    return state, turn_count


def _tts_response(pcm_frames):
    response_audio = io.BytesIO()
    with wave.open(response_audio, "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(24000)
        audio_file.writeframes(pcm_frames)
    encoded_audio = base64.b64encode(response_audio.getvalue()).decode("ascii")
    return {
        "candidates": [{
            "content": {
                "parts": [{"inlineData": {"data": encoded_audio}}]
            }
        }]
    }


def _verify_tts_configuration_and_failure_guards():
    pcm = engine.synth_tone_pcm24k(440, 0.12)
    calls = []

    def fake_api_post(model, payload, api_key, timeout=55):
        calls.append((model, payload, timeout))
        return _tts_response(pcm)

    two_turns = [
        {"speaker": "Operator", "text": "Offline request check."},
        {"speaker": "Caller", "text": "Offline response check."},
    ]
    profiles = {
        "Operator": {"voice": engine.OPERATOR_VOICE, "style": engine.OPERATOR_STYLE},
        "Caller": engine.voice_profile_for_character("Caller"),
    }
    with patch.object(engine, "api_post", side_effect=fake_api_post):
        engine.gemini_tts_pcm24k(
            "Offline Operator request check.",
            engine.OPERATOR_VOICE,
            engine.OPERATOR_STYLE,
            "offline-only",
            max_attempts=1,
        )
        engine.gemini_tts_multi_pcm24k(
            two_turns, profiles, "offline-only"
        )

    if len(calls) != 2:
        raise AudioReadinessError("tts_configuration_probe_failed")
    single_model, single_payload, single_timeout = calls[0]
    multi_model, multi_payload, multi_timeout = calls[1]
    single_config = single_payload["generationConfig"]
    if (
        single_model != engine.TTS_PRIMARY_MODEL
        or single_timeout != 45
        or single_config.get("responseModalities") != ["AUDIO"]
        or single_payload["contents"][0]["parts"][0]
        .get("speechMetadata", {})
        .get("style") != engine.OPERATOR_STYLE
        or single_config.get("speechConfig", {})
        .get("voiceConfig", {})
        .get("prebuiltVoiceConfig", {})
        .get("voiceName") != engine.OPERATOR_VOICE
    ):
        raise AudioReadinessError("tts_configuration_probe_failed")
    multi_turn_parts = multi_payload["contents"][0]["parts"]
    multi_speech_config = (
        multi_payload["generationConfig"]["speechConfig"]
        .get("multiSpeakerVoiceConfig", {})
    )
    multi_voice_configs = {
        config["speaker"]: config["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"]
        for config in multi_speech_config.get("speakerVoiceConfigs", [])
    }
    multi_speaker_aliases = {
        turn["speaker"]: part["speechMetadata"]["speaker"]
        for turn, part in zip(two_turns, multi_turn_parts)
    }
    if (
        multi_model != engine.TTS_PRIMARY_MODEL
        or multi_timeout != 60
        or [part["text"] for part in multi_turn_parts]
        != [turn["text"] for turn in two_turns]
        or len(multi_turn_parts) != len(two_turns)
        or len(multi_voice_configs) != 2
        or any(
            multi_voice_configs.get(multi_speaker_aliases[turn["speaker"]])
            != profiles[turn["speaker"]]["voice"]
            or part["speechMetadata"].get("style")
            != profiles[turn["speaker"]]["style"]
            for turn, part in zip(two_turns, multi_turn_parts)
        )
    ):
        raise AudioReadinessError("tts_configuration_probe_failed")

    fallback_calls = []

    def primary_then_fallback(model, payload, api_key, timeout=55):
        fallback_calls.append(model)
        if model == engine.TTS_PRIMARY_MODEL:
            raise engine.GeminiRequestError(
                "provider_error", status_code=503
            )
        return _tts_response(pcm)

    with patch.object(engine, "api_post", side_effect=primary_then_fallback):
        engine.gemini_tts_pcm24k(
            "Offline fallback configuration check.",
            engine.OPERATOR_VOICE,
            engine.OPERATOR_STYLE,
            "offline-only",
            max_attempts=2,
        )
    if fallback_calls != [
        engine.TTS_PRIMARY_MODEL,
        engine.TTS_FALLBACK_MODEL,
    ]:
        raise AudioReadinessError("tts_fallback_configuration_failed")

    for failure in (
        engine.GeminiRequestError("quota_limit", status_code=429),
        engine.GeminiRequestError("timeout"),
    ):
        failed_calls = []

        def fail_once(model, payload, api_key, timeout=55):
            failed_calls.append(model)
            raise failure

        with patch.object(engine, "api_post", side_effect=fail_once):
            try:
                engine.gemini_tts_pcm24k(
                    "Offline failure check.",
                    engine.OPERATOR_VOICE,
                    engine.OPERATOR_STYLE,
                    "offline-only",
                )
            except engine.GeminiRequestError:
                pass
            else:
                raise AudioReadinessError("tts_failure_guard_failed")
        if failed_calls != [engine.TTS_PRIMARY_MODEL]:
            raise AudioReadinessError("tts_failure_guard_failed")

    with (
        patch.object(
            engine,
            "gemini_tts_multi_pcm24k",
            side_effect=engine.GeminiRequestError(
                "quota_limit", status_code=429
            ),
        ),
        patch.object(engine, "gemini_tts_pcm24k") as single_speaker,
    ):
        try:
            engine.synthesize_dialogue_pcm24k(
                two_turns, profiles, "Gacrux", "", "offline-only"
            )
        except engine.GeminiRequestError:
            pass
        else:
            raise AudioReadinessError("tts_failure_guard_failed")
        single_speaker.assert_not_called()

    return {
        "primary_model": engine.TTS_PRIMARY_MODEL,
        "fallback_model": engine.TTS_FALLBACK_MODEL,
        "single_speaker_timeout_seconds": single_timeout,
        "multi_speaker_timeout_seconds": multi_timeout,
        "mocked_request_configurations_checked": len(calls),
        "fallback_model_verified": True,
    }


def _verify_wav_and_missing_audio_checks(temp_root):
    missing_path = temp_root / "missing.wav"
    invalid_path = temp_root / "invalid.wav"
    invalid_path.write_bytes(b"not a wav")
    if engine._validate_asterisk_wav(str(missing_path)):
        raise AudioReadinessError("missing_audio_check_failed")
    if engine._validate_asterisk_wav(str(invalid_path)):
        raise AudioReadinessError("invalid_audio_check_failed")


def _verify_fixture_rendering(state, temp_root):
    data_directory = temp_root / "data"
    media_directory = temp_root / "media"
    data_directory.mkdir()
    media_directory.mkdir()
    pcm = engine.synth_tone_pcm24k(440, 0.12)
    current_stage = {"turns": [], "operator_line": "", "single_index": 0}
    voices_by_speaker = {}
    stage_voices = []
    tts_call_count = 0

    def record_voice(speaker, voice):
        previous = voices_by_speaker.setdefault(speaker, voice)
        if previous != voice:
            raise AudioReadinessError("voice_assignment_changed_between_scenes")
        current_voices[speaker] = voice

    def fake_single_speaker(text, voice_name, style_prompt, api_key, max_attempts=4):
        nonlocal tts_call_count
        tts_call_count += 1
        if text == current_stage["operator_line"]:
            if voice_name != engine.OPERATOR_VOICE:
                raise AudioReadinessError("operator_voice_assignment_invalid")
            return pcm
        index = current_stage["single_index"]
        if index >= len(current_stage["turns"]):
            raise AudioReadinessError("dialogue_segmentation_invalid")
        turn = current_stage["turns"][index]
        if text != turn["text"]:
            raise AudioReadinessError("dialogue_segmentation_invalid")
        current_stage["single_index"] += 1
        record_voice(turn["speaker"], voice_name)
        return pcm

    def fake_multi_speaker(turns, speaker_profiles, api_key):
        nonlocal tts_call_count
        tts_call_count += 1
        if turns != current_stage["turns"]:
            raise AudioReadinessError("dialogue_segmentation_invalid")
        for turn in turns:
            record_voice(
                turn["speaker"], speaker_profiles[turn["speaker"]]["voice"]
            )
        return pcm

    theme = dict(engine.THEMES["11"])
    theme["sfx_tag"] = None
    cache_paths = (
        data_directory / "active_stage_dialogue.pcm",
        data_directory / "active_stage_operator.pcm",
        data_directory / "active_stage_dialogue.json",
        data_directory / "active_stage_operator.json",
    )

    with (
        patch.object(engine, "BASE_DIR", str(data_directory)),
        patch.object(engine, "STATE_FILE", str(data_directory / "case_state.json")),
        patch.object(engine, "HISTORY_FILE", str(data_directory / "case_history.json")),
        patch.object(
            engine,
            "CHRISTMAS_PREPARED_FILE",
            str(data_directory / "christmas_prepared.json"),
        ),
        patch.object(
            engine,
            "CHRISTMAS_STATUS_FILE",
            str(data_directory / "christmas_status.json"),
        ),
        patch.object(engine, "MEDIA_DIR", str(media_directory)),
        patch.object(engine, "SFX_DIR", str(media_directory / "sfx")),
        patch.object(engine, "OUTPUT_WAV", str(media_directory / "last_call.wav")),
        patch.object(
            engine,
            "FALLBACK_TXT",
            str(media_directory / "last_fallback.txt"),
        ),
        patch.object(engine, "gemini_tts_pcm24k", side_effect=fake_single_speaker),
        patch.object(
            engine,
            "gemini_tts_multi_pcm24k",
            side_effect=fake_multi_speaker,
        ),
        patch.object(engine.shutil, "which", return_value=None),
    ):
        for index, stage in enumerate(state["case"]["stages"]):
            state["current_stage"] = index
            current_stage["turns"] = stage["dialogue_turns"]
            current_stage["operator_line"] = (
                f"Audio readiness check for stage {index + 1}."
            )
            current_stage["single_index"] = 0
            current_voices = {}
            output_path = media_directory / f"stage-{index + 1:02d}.wav"
            engine._render_case_stage(
                state,
                "offline-only",
                current_stage["operator_line"],
                theme,
                str(output_path),
                write_fallback=False,
            )
            if not engine._validate_asterisk_wav(str(output_path)):
                raise AudioReadinessError("converted_wav_invalid")
            with wave.open(str(output_path), "rb") as audio_file:
                if (
                    audio_file.getnchannels(),
                    audio_file.getsampwidth(),
                    audio_file.getframerate(),
                ) != (1, 2, 8000) or audio_file.getnframes() <= 0:
                    raise AudioReadinessError("converted_wav_invalid")

            expected_speakers = {
                turn["speaker"] for turn in current_stage["turns"]
            }
            if set(current_voices) != expected_speakers:
                raise AudioReadinessError("voice_assignment_invalid")
            if len(set(current_voices.values())) != len(current_voices):
                raise AudioReadinessError("voice_assignment_not_distinct")
            stage_voices.append(dict(current_voices))

        calls_before_cache_reuse = tts_call_count
        last_index = len(state["case"]["stages"]) - 1
        state["current_stage"] = last_index
        current_stage["turns"] = state["case"]["stages"][last_index][
            "dialogue_turns"
        ]
        current_stage["operator_line"] = (
            f"Audio readiness check for stage {last_index + 1}."
        )
        current_stage["single_index"] = 0
        current_voices = {}
        engine._render_case_stage(
            state,
            "offline-only",
            current_stage["operator_line"],
            theme,
            str(media_directory / f"stage-{last_index + 1:02d}.wav"),
            write_fallback=False,
        )
        if tts_call_count != calls_before_cache_reuse:
            raise AudioReadinessError("cache_reuse_failed")

        replay_path = media_directory / "replay.wav"
        engine.handle_dial("0202", str(replay_path))
        if (
            tts_call_count != calls_before_cache_reuse
            or replay_path.read_bytes()
            != (media_directory / "last_call.wav").read_bytes()
            or not engine._validate_asterisk_wav(str(replay_path))
        ):
            raise AudioReadinessError("replay_check_failed")

    allowed_paths = [
        data_directory,
        media_directory,
        temp_root / "invalid.wav",
        *(path for path in media_directory.iterdir()),
        *(path for path in data_directory.iterdir()),
        *cache_paths,
    ]
    if not all(_is_within(path, temp_root) for path in allowed_paths):
        raise AudioReadinessError("isolated_path_check_failed")
    return {
        "stages_rendered": len(state["case"]["stages"]),
        "dialogue_turns_rendered": sum(
            len(stage["dialogue_turns"]) for stage in state["case"]["stages"]
        ),
        "voice_assignments_consistent": True,
        "cache_reuse_verified": True,
        "replay_verified": True,
        "wav_format": {
            "sample_rate_hz": 8000,
            "channels": 1,
            "sample_width_bits": 16,
        },
        "isolated_paths_verified": True,
    }


def run_offline_checks(case_state_path=None):
    source_fixture = None
    source_digest = None
    if case_state_path:
        state, turn_count, source_fixture, source_digest = _load_saved_case(
            case_state_path
        )
        fixture_kind = "owner_saved_case_state"
    else:
        state, turn_count = _synthetic_state()
        fixture_kind = "synthetic"

    with tempfile.TemporaryDirectory(prefix="boomyers-audio-readiness-") as raw_root:
        temp_root = Path(raw_root).resolve()
        request_config = _verify_tts_configuration_and_failure_guards()
        _verify_wav_and_missing_audio_checks(temp_root)
        rendering = _verify_fixture_rendering(state, temp_root)
    if source_fixture is not None:
        try:
            current_digest = hashlib.sha256(
                source_fixture.read_bytes()
            ).hexdigest()
        except OSError:
            raise AudioReadinessError("fixture_changed_or_unreadable") from None
        if current_digest != source_digest:
            raise AudioReadinessError("fixture_changed_during_test")
    return {
        "status": "passed",
        "mode": "offline",
        "fixture_kind": fixture_kind,
        "stage_count": rendering["stages_rendered"],
        "dialogue_turn_count": turn_count,
        "production_tts_configuration": request_config,
        "rendering": rendering,
        "failure_and_missing_audio_guards": "passed",
        "saved_fixture_unchanged": source_fixture is not None,
        "live_gemini_requests": 0,
        "home_assistant_requests": 0,
        "asterisk_requests": 0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Run isolated offline production-audio checks with synthetic speech. "
            "No Gemini, Home Assistant, or Asterisk requests are made."
        )
    )
    parser.add_argument(
        "--case-state",
        metavar="PATH",
        help=(
            "read a private five-stage case_state.json from "
            "Desktop\\BooMyers-Test-Results without modifying it"
        ),
    )
    args = parser.parse_args(argv)
    try:
        report = run_offline_checks(args.case_state)
    except AudioReadinessError as error:
        report = {
            "status": "failed",
            "mode": "offline",
            "error_category": error.category,
            "live_gemini_requests": 0,
            "home_assistant_requests": 0,
            "asterisk_requests": 0,
        }
    except Exception:
        report = {
            "status": "failed",
            "mode": "offline",
            "error_category": "unexpected_offline_test_error",
            "live_gemini_requests": 0,
            "home_assistant_requests": 0,
            "asterisk_requests": 0,
        }

    try:
        artifact_directory = _create_artifact_directory()
        report_path = artifact_directory / "report.json"
        report_path.write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        print("Offline audio test could not save its sanitized report.")
        return 1
    print("Sanitized offline audio-readiness report:")
    print(json.dumps(report, indent=2))
    print(f"Report saved to: {report_path}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
