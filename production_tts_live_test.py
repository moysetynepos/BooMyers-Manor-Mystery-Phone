#!/usr/bin/env python3
"""Owner-confirmed, one-request-at-a-time Gemini TTS smoke test."""

import argparse
import getpass
import io
import json
import os
import sys
import time
import wave
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine


REQUEST_TIMEOUT_SECONDS = 45
TEST_LINES = {
    "operator": (
        "The Manor exchange is ready. Please hold while I connect your caller.",
        engine.OPERATOR_VOICE,
        engine.OPERATOR_STYLE,
    ),
    "character": (
        "I have found a fresh clue beside the old telephone. Can you hear me clearly?",
        None,
        None,
    ),
}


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
    base_name = f"production-tts-test-{timestamp}"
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


def _test_profile(role):
    line, voice, style = TEST_LINES[role]
    if role == "character":
        profile = engine.voice_profile_for_character("Audio Test Character")
        voice, style = profile["voice"], profile["style"]
    return line, voice, style


def _pricing_summary(today=None):
    today = today or date.today()
    if today <= date(2026, 12, 31):
        return (
            "Google's listed standard rate for this model through 2026-12-31 is "
            "$0.50 per million text-input tokens and $9 per million audio-output "
            "tokens (about $0.00225 per 10 seconds of generated audio). "
            "The listed 2027-01-01 rates are $1 and $18 per million respectively "
            "(about $0.0045 per 10 seconds)."
        )
    return (
        "Google's listed standard rate from 2027-01-01 is $1 per million "
        "text-input tokens and $18 per million audio-output tokens "
        "(about $0.0045 per 10 seconds of generated audio)."
    )


def _sanitized_error(error):
    if isinstance(error, engine.GeminiRequestError):
        result = {"category": error.category}
        if error.status_code is not None:
            result["status_code"] = error.status_code
        return result
    if isinstance(error, TimeoutError):
        return {"category": "timeout"}
    if isinstance(error, OSError):
        return {"category": "network_or_file_error"}
    return {"category": "tts_generation_failed"}


def run_confirmed_live_test(
    api_key, *, confirmation=None, role="operator", artifact_directory=None
):
    if confirmation != "RUN":
        raise PermissionError("Explicit RUN confirmation is required")
    if role not in TEST_LINES:
        raise ValueError("Unsupported TTS test line")

    line, voice, style = _test_profile(role)
    artifact_directory = Path(
        artifact_directory or _create_artifact_directory()
    ).resolve()
    output_path = artifact_directory / f"{role}.wav"
    report_path = artifact_directory / "report.json"
    metrics = {
        "request_count": 0,
        "request_duration_seconds": None,
        "error": None,
    }
    original_api_post = engine.api_post
    pcm = None
    started_at = time.monotonic()

    def bounded_api_post(model, payload, request_key, timeout=55):
        if metrics["request_count"] >= 1:
            raise RuntimeError("The one-request test limit was reached")
        if (
            model != engine.TTS_PRIMARY_MODEL
            or timeout != REQUEST_TIMEOUT_SECONDS
            or payload.get("generationConfig", {}).get("responseModalities")
            != ["AUDIO"]
        ):
            raise RuntimeError("Unexpected TTS request configuration")

        metrics["request_count"] += 1
        request_started_at = time.monotonic()
        try:
            return original_api_post(
                model, payload, request_key, timeout=timeout
            )
        except Exception as error:
            metrics["error"] = _sanitized_error(error)
            raise
        finally:
            metrics["request_duration_seconds"] = round(
                time.monotonic() - request_started_at, 3
            )

    try:
        with (
            patch.object(engine, "api_post", side_effect=bounded_api_post),
            patch.object(engine, "BASE_DIR", str(artifact_directory)),
            patch.object(engine, "MEDIA_DIR", str(artifact_directory)),
            patch.object(
                engine, "SFX_DIR", str(artifact_directory / "sfx")
            ),
            patch.object(
                engine,
                "OUTPUT_WAV",
                str(artifact_directory / "last_call.wav"),
            ),
            patch.object(
                engine,
                "FALLBACK_TXT",
                str(artifact_directory / "last_fallback.txt"),
            ),
        ):
            pcm = engine.gemini_tts_pcm24k(
                line,
                voice,
                style,
                api_key,
                max_attempts=1,
            )
            engine.build_final_call_wav(
                [(pcm, False)], output_wav=str(output_path)
            )
            if not engine._validate_asterisk_wav(str(output_path)):
                raise RuntimeError("Generated WAV failed format validation")
    except Exception as error:
        if metrics["error"] is None:
            metrics["error"] = _sanitized_error(error)

    audio_duration_seconds = None
    if output_path.is_file():
        try:
            with wave.open(str(output_path), "rb") as audio_file:
                audio_duration_seconds = round(
                    audio_file.getnframes() / audio_file.getframerate(), 3
                )
        except (OSError, wave.Error):
            metrics["error"] = {"category": "wav_conversion_failed"}

    report = {
        "status": "passed" if metrics["error"] is None else "failed",
        "test_line": role,
        "model": engine.TTS_PRIMARY_MODEL,
        "voice": voice,
        "request_timeout_seconds": REQUEST_TIMEOUT_SECONDS,
        "maximum_request_count": 1,
        "actual_request_count": metrics["request_count"],
        "request_duration_seconds": metrics["request_duration_seconds"],
        "audio_duration_seconds": audio_duration_seconds,
        "wav_file": output_path.name if output_path.is_file() else None,
        "wav_format": {
            "sample_rate_hz": 8000,
            "channels": 1,
            "sample_width_bits": 16,
        } if output_path.is_file() else None,
        "automatic_retries": False,
        "model_fallback": False,
        "home_assistant_requests": 0,
        "asterisk_requests": 0,
        "error": metrics["error"],
        "elapsed_seconds": round(time.monotonic() - started_at, 3),
    }
    report_path.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report, report_path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Generate one short owner-confirmed TTS sample using the production "
            "primary model. No story, Home Assistant, or Asterisk requests."
        )
    )
    parser.add_argument(
        "--character",
        action="store_true",
        help="test one short character line instead of the Operator line",
    )
    args = parser.parse_args(argv)
    role = "character" if args.character else "operator"
    _, voice, _ = _test_profile(role)

    print("Optional live Gemini TTS smoke test")
    print(f"Model: {engine.TTS_PRIMARY_MODEL}")
    print(f"Voice: {voice}")
    print(f"Maximum requests: 1 Gemini TTS request; 45-second timeout.")
    print("No retries, model switching, case generation, or extra recordings.")
    print(f"Billing: {_pricing_summary()}")
    print(
        "The audio-output estimate is per 10 seconds; text input is billed "
        "separately. Actual cost and quota depend on your Google project, and "
        "a timed-out provider request may still be billable."
    )
    print(
        "A WAV and sanitized report will be saved in a new timestamped folder "
        "under Desktop\\BooMyers-Test-Results."
    )
    if input("Type RUN to confirm this single request, or anything else to cancel: ").strip() != "RUN":
        print("Cancelled; no credentials were read and no request was made.")
        return 0

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        api_key = getpass.getpass(
            "Gemini API key (hidden; used only for this one request): "
        ).strip()
    if not api_key:
        print("No API key supplied; no request was made.")
        return 1

    try:
        report, report_path = run_confirmed_live_test(
            api_key, confirmation="RUN", role=role
        )
    except OSError:
        print("TTS test could not create its private results folder.")
        return 1
    print("Sanitized TTS test report:")
    print(json.dumps(report, indent=2))
    print(f"Report saved to: {report_path}")
    if report["wav_file"]:
        print(f"Listen to the WAV before any further test: {report_path.parent / report['wav_file']}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
