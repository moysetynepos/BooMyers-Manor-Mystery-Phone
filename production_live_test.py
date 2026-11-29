#!/usr/bin/env python3
"""Owner-confirmed, isolated live test of the production story generator."""

import getpass
import json
import os
import tempfile
import time
import urllib.error
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine


MAX_API_REQUESTS = 2
TOKEN_FIELDS = {
    "prompt": "promptTokenCount",
    "candidate": "candidatesTokenCount",
    "thoughts": "thoughtsTokenCount",
    "total": "totalTokenCount",
}


def _sanitized_error(error):
    if isinstance(error, urllib.error.HTTPError):
        return {"category": "http_error", "status_code": error.code}
    if isinstance(error, urllib.error.URLError):
        return {"category": "network_error"}
    if isinstance(error, TimeoutError):
        return {"category": "timeout"}
    if isinstance(error, json.JSONDecodeError):
        return {"category": "invalid_json"}
    if isinstance(error, ValueError):
        return {"category": "validation_error"}
    if isinstance(error, RuntimeError):
        return {"category": "generation_failed"}
    return {"category": type(error).__name__}


def _empty_metrics():
    return {
        "request_count": 0,
        "token_usage": {name: None for name in TOKEN_FIELDS},
        "errors": [],
    }


def _record_usage(metrics, response):
    usage = response.get("usageMetadata")
    if not isinstance(usage, dict):
        return
    for name, response_field in TOKEN_FIELDS.items():
        count = usage.get(response_field)
        if isinstance(count, int) and not isinstance(count, bool):
            previous = metrics["token_usage"][name] or 0
            metrics["token_usage"][name] = previous + count


def _preserve_candidate(directory, request_number, response):
    candidates = response.get("candidates")
    if not isinstance(candidates, list):
        return
    for candidate in candidates:
        content = candidate.get("content") if isinstance(candidate, dict) else None
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list):
            continue
        for part in parts:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                path = Path(directory) / f"model-response-{request_number:02d}.txt"
                path.write_text(part["text"], encoding="utf-8")
                return


def run_confirmed_live_test(api_key, *, confirmation=None):
    if confirmation != "RUN":
        raise PermissionError("Explicit RUN confirmation is required")

    artifact_directory = tempfile.mkdtemp(prefix="boomy-production-test-")
    if os.name == "posix":
        os.chmod(artifact_directory, 0o700)
    metrics = _empty_metrics()
    started_at = time.monotonic()
    failure = None
    state = None
    real_api_post = engine.api_post

    def measured_api_post(model, payload, request_key, timeout=55):
        if model != engine.STORY_MODEL:
            metrics["errors"].append({"category": "unexpected_model"})
            raise RuntimeError("Unexpected model selection")
        if metrics["request_count"] >= MAX_API_REQUESTS:
            metrics["errors"].append({"category": "request_limit_exceeded"})
            raise RuntimeError("The live request limit was reached")

        metrics["request_count"] += 1
        try:
            response = real_api_post(model, payload, request_key, timeout=timeout)
        except Exception as error:
            metrics["errors"].append(_sanitized_error(error))
            raise

        _record_usage(metrics, response)
        _preserve_candidate(
            artifact_directory, metrics["request_count"], response
        )
        return response

    try:
        with (
            patch.object(engine, "api_post", side_effect=measured_api_post),
            patch.object(engine, "BASE_DIR", artifact_directory),
            patch.object(
                engine, "STATE_FILE",
                str(Path(artifact_directory) / "case_state.json"),
            ),
            patch.object(
                engine, "HISTORY_FILE",
                str(Path(artifact_directory) / "case_history.json"),
            ),
            patch.object(engine, "MAX_CASE_GENERATION_ATTEMPTS", 1),
        ):
            state = engine.generate_full_case(
                "11", 1, api_key, stage_count=5, persist_active=True
            )
            saved_state = engine.load_state()
            if not saved_state or saved_state.get("case_id") != state.get("case_id"):
                raise RuntimeError("The isolated game state could not be reloaded")
    except Exception as error:
        failure = _sanitized_error(error)

    errors = list(metrics["errors"])
    if failure and failure not in errors:
        errors.append(failure)
    report = {
        "status": "passed" if failure is None else "failed",
        "model": engine.STORY_MODEL,
        "thinking_level": engine.STORY_THINKING_LEVEL,
        "maximum_request_count": MAX_API_REQUESTS,
        "actual_request_count": metrics["request_count"],
        "token_usage": metrics["token_usage"],
        "elapsed_seconds": round(time.monotonic() - started_at, 3),
        "tts_request_count": 0,
        "case_structure_validated": failure is None,
        "puzzle_review_passed": failure is None,
        "isolated_game_state_saved": failure is None,
        "stage_count": state.get("stage_count") if failure is None else None,
        "errors": errors,
        "private_artifact_directory": artifact_directory,
    }
    report_path = Path(artifact_directory) / "report.json"
    report_path.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report, report_path


def main():
    print("Optional live validation of the production story generator")
    print(f"Model: {engine.STORY_MODEL} (thinking: {engine.STORY_THINKING_LEVEL})")
    print(
        f"Maximum requests: {MAX_API_REQUESTS} Gemini text requests "
        "(one case generation and one puzzle review; one attempt, no retries)."
    )
    print("No TTS, Home Assistant, Asterisk, or telephone actions are used.")
    print("Generated text and the isolated save are kept in a private local temp directory.")
    if input("Type RUN to confirm these requests, or anything else to cancel: ").strip() != "RUN":
        print("Cancelled; no API requests were made.")
        return 0

    try:
        api_key = engine.get_api_key()
    except RuntimeError:
        api_key = getpass.getpass(
            "Gemini API key (hidden; used only for this run): "
        ).strip()
    if not api_key:
        print("No API key supplied; no requests were made.")
        return 1

    report, report_path = run_confirmed_live_test(api_key, confirmation="RUN")
    print("Spoiler-free live validation report:")
    print(json.dumps(report, indent=2))
    print(f"Report saved to: {report_path}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
