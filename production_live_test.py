#!/usr/bin/env python3
"""Owner-confirmed, isolated live test of a selected ordinary-case pipeline."""

import argparse
import getpass
import json
import os
import re
import sys
import time
import urllib.error
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine


MAX_API_REQUESTS = 2
PIPELINE_REQUEST_BUDGETS = {
    "production": MAX_API_REQUESTS,
    "modular_experimental": engine.modular_generation.MAX_REQUESTS,
}
REVIEW_CHECKS = {
    "answer_follows",
    "sufficient_information",
    "unique_solution",
    "explanation_matches",
    "internally_consistent",
    "spoken_only",
    "fair_reasoning",
    "method_discoverable",
    "wording_unambiguous",
    "difficulty_appropriate",
    "hints_progressive",
    "hints_consistent",
    "hints_no_future_information",
    "hints_audio_clear",
    "audio_clear",
    "declared_dependencies_supported",
    "earlier_clues_recoverable",
    "reasoning_pattern_accurate",
    "mechanism_variety_appropriate",
    "explanation_matches",
    "internally_consistent",
    "spoken_only",
    "difficulty_appropriate",
}
TOKEN_FIELDS = {
    "prompt": "promptTokenCount",
    "candidate": "candidatesTokenCount",
    "thoughts": "thoughtsTokenCount",
    "total": "totalTokenCount",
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
    directory_name = f"production-test-{timestamp}"
    suffix = 0
    while True:
        name = directory_name if suffix == 0 else f"{directory_name}-{suffix:02d}"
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


def _validation_category(error):
    if isinstance(error, json.JSONDecodeError):
        return "response_json_invalid"
    if isinstance(error, (KeyError, IndexError, TypeError)):
        return "response_shape_invalid"

    message = str(error).casefold()
    rules = (
        ("the response must be a json object", "case_response_not_object"),
        ("the case must contain between five and ten stages", "case_stage_count_invalid"),
        ("the case must contain exactly", "case_stage_count_mismatch"),
        ("is missing or out of order", "stage_sequence_invalid"),
        ("answer must be a four-digit string", "stage_answer_format_invalid"),
        ("uses a reserved telephone code", "stage_answer_reserved"),
        ("repeats an earlier answer", "stage_answer_duplicate"),
        ("has an invalid number of dialogue turns", "stage_dialogue_turn_count_invalid"),
        ("has an invalid speaker-tagged turn", "stage_dialogue_turn_invalid"),
        ("must use speaker-tagged dialogue", "stage_speaker_dialogue_missing"),
        ("dialogue must contain", "stage_dialogue_word_count"),
        ("proof must show the exact derived answer", "stage_solvability_proof_invalid"),
        ("has an unsupported puzzle style", "stage_puzzle_style_unsupported"),
        ("must have three non-empty hints", "stage_hints_invalid"),
        ("is missing wrong-guess reactions", "stage_wrong_reactions_insufficient"),
        ("must provide at least three failure endings", "case_failure_endings_insufficient"),
        ("must provide three distinct failure endings", "case_failure_endings_not_distinct"),
        ("is missing its non-spoiler summary", "case_summary_missing"),
        ("must list one to six supporting characters", "case_supporting_characters_invalid"),
        ("does not use enough distinct puzzle styles", "case_puzzle_style_variety_insufficient"),
        ("must return a stages list", "puzzle_review_schema_invalid"),
        ("must assess every stage", "puzzle_review_incomplete"),
        ("is missing stage", "puzzle_review_stage_missing"),
        ("disagrees on stage", "puzzle_review_answer_mismatch"),
        ("returned invalid issues", "puzzle_review_issues_invalid"),
    )
    for phrase, category in rules:
        if phrase in message:
            return category
    if re.fullmatch(r"(?:stage|case|puzzle_review)_[a-z0-9_]+", message):
        return message

    required_fields = {
        "case_title",
        "operator_intro",
        "victory_operator",
        "victory_caller",
        "bad_ending_villain",
    }
    if message.startswith("the case is missing "):
        field = message.rsplit(" ", 1)[-1]
        if field in required_fields:
            field_name = field[5:] if field.startswith("case_") else field
            return f"case_{field_name}_missing"
        return "case_required_field_missing"

    if "independent puzzle review rejected stage" in message:
        failed_checks = message.partition("(")[2].partition(")")[0].split(", ")
        if len(failed_checks) == 1 and failed_checks[0] in REVIEW_CHECKS:
            return f"puzzle_review_{failed_checks[0]}_failed"
        return "puzzle_review_checks_failed"
    return "validation_rule_failed"


def _sanitized_error(error):
    if isinstance(
        error, (engine.GeminiRequestError, engine.GeminiGenerationError)
    ):
        sanitized = {"category": error.category}
        if (
            isinstance(error, engine.GeminiRequestError)
            and error.status_code is not None
        ):
            sanitized["status_code"] = error.status_code
        return sanitized
    if isinstance(error, urllib.error.HTTPError):
        return {"category": "http_error", "status_code": error.code}
    if isinstance(error, urllib.error.URLError):
        return {"category": "network_error"}
    if isinstance(error, TimeoutError):
        return {"category": "timeout"}
    if isinstance(error, json.JSONDecodeError):
        return {"category": "response_json_invalid"}
    if isinstance(error, ValueError):
        return {"category": _validation_category(error)}
    if isinstance(error, RuntimeError):
        return {"category": "generation_failed"}
    if isinstance(error, (KeyError, IndexError, TypeError)):
        return {"category": "response_shape_invalid"}
    return {"category": "unexpected_error"}


def _empty_metrics():
    return {
        "request_count": 0,
        "request_purposes": [],
        "request_durations_seconds": [],
        "token_usage": {name: None for name in TOKEN_FIELDS},
        "candidate_finish_reasons": [],
        "validation_failures": [],
        "errors": [],
    }


def _record_response_metadata(metrics, response):
    if not isinstance(response, dict):
        return
    usage = response.get("usageMetadata")
    if isinstance(usage, dict):
        for name, response_field in TOKEN_FIELDS.items():
            count = usage.get(response_field)
            if isinstance(count, int) and not isinstance(count, bool):
                previous = metrics["token_usage"][name] or 0
                metrics["token_usage"][name] = previous + count

    candidates = response.get("candidates")
    if isinstance(candidates, list):
        allowed_finish_reasons = {
            "STOP",
            "MAX_TOKENS",
            "SAFETY",
            "RECITATION",
            "OTHER",
            "BLOCKLIST",
            "PROHIBITED_CONTENT",
            "SPII",
            "MALFORMED_FUNCTION_CALL",
            "UNSPECIFIED",
        }
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            finish_reason = candidate.get("finishReason")
            if (
                isinstance(finish_reason, str)
                and finish_reason in allowed_finish_reasons
                and finish_reason not in metrics["candidate_finish_reasons"]
            ):
                metrics["candidate_finish_reasons"].append(finish_reason)
            if finish_reason == "MAX_TOKENS":
                _record_validation_failure(metrics, "response_output_truncated")


def _record_validation_failure(metrics, error):
    category = (
        error
        if isinstance(error, str)
        else _validation_category(error)
    )
    if category not in metrics["validation_failures"]:
        metrics["validation_failures"].append(category)


def _preserve_candidate(directory, request_number, response):
    if not isinstance(response, dict):
        return
    candidates = response.get("candidates")
    if not isinstance(candidates, list):
        return
    for candidate_number, candidate in enumerate(candidates, start=1):
        content = candidate.get("content") if isinstance(candidate, dict) else None
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list):
            continue
        texts = []
        for part in parts:
            if (
                isinstance(part, dict)
                and isinstance(part.get("text"), str)
                and part.get("thought") is not True
            ):
                texts.append(part["text"])
        if texts:
            suffix = "" if candidate_number == 1 else f"-candidate-{candidate_number}"
            path = Path(directory) / (
                f"model-response-{request_number:02d}{suffix}.txt"
            )
            path.write_text("\n".join(texts), encoding="utf-8")


def _validate_saved_response(response_path):
    report = {
        "status": "failed",
        "case_structure_validated": False,
        "error_category": None,
        "validation_failures": [],
    }
    try:
        case_data = json.loads(
            Path(response_path).read_text(encoding="utf-8")
        )
        engine.validate_case_data(
            case_data,
            max_lives=engine.DIFFICULTY_PROFILES[1]["lives"],
            expected_stage_count=5,
            require_speaker_dialogue=True,
            min_dialogue_words=engine.PRODUCTION_DIALOGUE_MIN_WORDS,
            max_dialogue_words=engine.PRODUCTION_DIALOGUE_MAX_WORDS,
            difficulty=1,
            require_puzzle_metadata=True,
        )
    except (OSError, UnicodeError):
        report["error_category"] = "saved_response_unreadable"
    except (KeyError, IndexError, TypeError, ValueError) as error:
        category = _validation_category(error)
        report["error_category"] = category
        report["validation_failures"] = [category]
    else:
        report["status"] = "passed"
        report["case_structure_validated"] = True
    return report


def run_confirmed_live_test(
    api_key,
    *,
    confirmation=None,
    request_timeout_seconds=None,
    generation_path="production",
):
    if confirmation != "RUN":
        raise PermissionError("Explicit RUN confirmation is required")
    if (
        not isinstance(generation_path, str)
        or generation_path not in PIPELINE_REQUEST_BUDGETS
    ):
        raise ValueError("Unsupported generation pipeline.")
    maximum_request_count = PIPELINE_REQUEST_BUDGETS[generation_path]

    base_config = engine.GEMINI_TEXT_CONFIG
    config = engine.GeminiTextConfig(
        model=base_config.model,
        thinking_level=base_config.thinking_level,
        request_timeout_seconds=(
            base_config.request_timeout_seconds
            if request_timeout_seconds is None
            else request_timeout_seconds
        ),
        max_output_tokens=base_config.max_output_tokens,
    )
    artifact_directory = _create_artifact_directory()
    metrics = _empty_metrics()
    started_at = time.monotonic()
    failure = None
    state = None
    validation_status = {
        "case_structure_validated": False,
        "puzzle_review_passed": False,
        "story_editor_passed": False,
        "isolated_game_state_saved": False,
    }
    real_api_post = engine.api_post
    real_gemini_text_json = engine.gemini_text_json
    real_validate_case_data = engine.validate_case_data
    real_validate_puzzle_review = engine.validate_puzzle_review

    def measured_api_post(model, payload, request_key, timeout=None):
        if model != config.model:
            metrics["errors"].append({"category": "unexpected_model"})
            raise RuntimeError("Unexpected model selection")
        if metrics["request_count"] >= maximum_request_count:
            metrics["errors"].append({"category": "request_limit_exceeded"})
            raise RuntimeError("The live request limit was reached")

        generation_config = (
            payload.get("generationConfig")
            if isinstance(payload, dict)
            else None
        )
        if (
            not isinstance(generation_config, dict)
            or generation_config.get("thinkingConfig")
            != {"thinkingLevel": config.thinking_level}
            or generation_config.get("maxOutputTokens")
            != config.max_output_tokens
            or generation_config.get("responseMimeType") != "application/json"
        ):
            metrics["errors"].append({"category": "unexpected_request_config"})
            raise RuntimeError("Unexpected Gemini request configuration")
        if timeout != config.request_timeout_seconds:
            metrics["errors"].append({"category": "unexpected_timeout"})
            raise RuntimeError("Unexpected Gemini request timeout")

        metrics["request_count"] += 1
        request_started_at = time.monotonic()
        try:
            response = real_api_post(model, payload, request_key, timeout=timeout)
        except Exception as error:
            metrics["request_durations_seconds"].append(
                round(time.monotonic() - request_started_at, 3)
            )
            metrics["errors"].append(_sanitized_error(error))
            raise

        metrics["request_durations_seconds"].append(
            round(time.monotonic() - request_started_at, 3)
        )
        _record_response_metadata(metrics, response)
        _preserve_candidate(
            artifact_directory, metrics["request_count"], response
        )
        return response

    def measured_gemini_text_json(
        prompt, request_key, request_purpose="story_generation"
    ):
        metrics["request_purposes"].append(request_purpose)
        try:
            return real_gemini_text_json(
                prompt, request_key, request_purpose=request_purpose
            )
        except (KeyError, IndexError, TypeError, ValueError) as error:
            _record_validation_failure(metrics, error)
            raise

    def measured_validate_case_data(*args, **kwargs):
        try:
            result = real_validate_case_data(*args, **kwargs)
        except (KeyError, TypeError, ValueError) as error:
            _record_validation_failure(metrics, error)
            raise
        validation_status["case_structure_validated"] = True
        return result

    def measured_validate_puzzle_review(*args, **kwargs):
        try:
            result = real_validate_puzzle_review(*args, **kwargs)
        except (KeyError, TypeError, ValueError) as error:
            _record_validation_failure(metrics, error)
            raise
        validation_status["puzzle_review_passed"] = True
        return result

    isolated_media_directory = artifact_directory / "media"
    try:
        with (
            patch.object(engine, "api_post", side_effect=measured_api_post),
            patch.object(engine, "gemini_text_json", side_effect=measured_gemini_text_json),
            patch.object(engine, "validate_case_data", side_effect=measured_validate_case_data),
            patch.object(
                engine,
                "validate_puzzle_review",
                side_effect=measured_validate_puzzle_review,
            ),
            patch.object(engine, "BASE_DIR", str(artifact_directory)),
            patch.object(engine, "GEMINI_TEXT_CONFIG", config),
            patch.object(
                engine, "STATE_FILE",
                str(artifact_directory / "case_state.json"),
            ),
            patch.object(
                engine, "HISTORY_FILE",
                str(artifact_directory / "case_history.json"),
            ),
            patch.object(
                engine,
                "CHRISTMAS_PREPARED_FILE",
                str(artifact_directory / "christmas_prepared.json"),
            ),
            patch.object(
                engine,
                "CHRISTMAS_STATUS_FILE",
                str(artifact_directory / "christmas_status.json"),
            ),
            patch.object(engine, "ASTERISK_MEDIA_DIR", str(isolated_media_directory)),
            patch.object(engine, "MEDIA_DIR", str(isolated_media_directory)),
            patch.object(engine, "SFX_DIR", str(isolated_media_directory / "sfx")),
            patch.object(
                engine,
                "OUTPUT_WAV",
                str(isolated_media_directory / "last_call.wav"),
            ),
            patch.object(
                engine,
                "FALLBACK_TXT",
                str(isolated_media_directory / "last_fallback.txt"),
            ),
        ):
            state = engine.generate_full_case(
                "11",
                1,
                api_key,
                stage_count=5,
                persist_active=True,
                generation_path=generation_path,
            )
            if generation_path == "modular_experimental":
                validation_status["puzzle_review_passed"] = True
                validation_status["story_editor_passed"] = True
            saved_state = engine.load_state()
            if not saved_state or saved_state.get("case_id") != state.get("case_id"):
                raise RuntimeError("The isolated game state could not be reloaded")
            validation_status["isolated_game_state_saved"] = True
    except Exception as error:
        failure = _sanitized_error(error)

    errors = list(metrics["errors"])
    if failure and failure not in errors:
        errors.append(failure)
    error_category = (
        metrics["validation_failures"][0]
        if metrics["validation_failures"]
        else failure.get("category") if failure else None
    )
    report = {
        "status": "passed" if failure is None else "failed",
        "generation_path": generation_path,
        "model": config.model,
        "thinking_level": config.thinking_level,
        "request_timeout_seconds": config.request_timeout_seconds,
        "maximum_request_count": maximum_request_count,
        "actual_request_count": metrics["request_count"],
        "request_purposes": metrics["request_purposes"],
        "request_durations_seconds": metrics["request_durations_seconds"],
        "token_usage": metrics["token_usage"],
        "candidate_finish_reasons": metrics["candidate_finish_reasons"],
        "elapsed_seconds": round(time.monotonic() - started_at, 3),
        "tts_request_count": 0,
        "case_structure_validated": validation_status["case_structure_validated"],
        "puzzle_review_passed": validation_status["puzzle_review_passed"],
        "story_editor_passed": validation_status["story_editor_passed"],
        "isolated_game_state_saved": validation_status["isolated_game_state_saved"],
        "stage_count": state.get("stage_count") if state else None,
        "error_category": error_category,
        "validation_failures": metrics["validation_failures"],
        "errors": errors,
        "artifact_directory_name": artifact_directory.name,
    }
    report_path = artifact_directory / "report.json"
    report_path.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report, report_path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run an owner-confirmed production test or validate a saved response offline."
    )
    parser.add_argument(
        "--validate-response",
        metavar="PATH",
        help="validate a saved model-response-01.txt without making API requests",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        help=(
            "override the bounded Gemini request timeout "
            f"({engine.MIN_GEMINI_REQUEST_TIMEOUT_SECONDS}-"
            f"{engine.MAX_GEMINI_REQUEST_TIMEOUT_SECONDS} seconds)"
        ),
    )
    parser.add_argument(
        "--pipeline",
        choices=tuple(PIPELINE_REQUEST_BUDGETS),
        default="production",
        help=(
            "select production (2-request default) or the explicitly experimental "
            "modular path (up to 5 requests)"
        ),
    )
    args = parser.parse_args([] if argv is None else argv)
    if args.validate_response:
        report = _validate_saved_response(args.validate_response)
        print("Spoiler-free offline validation report:")
        print(json.dumps(report, indent=2))
        print("No API requests were made.")
        return 0 if report["status"] == "passed" else 1

    print("Optional owner-confirmed live validation of an ordinary story pipeline")
    try:
        request_config = engine.GeminiTextConfig(
            model=engine.GEMINI_TEXT_CONFIG.model,
            thinking_level=engine.GEMINI_TEXT_CONFIG.thinking_level,
            request_timeout_seconds=(
                engine.GEMINI_TEXT_CONFIG.request_timeout_seconds
                if args.timeout_seconds is None
                else args.timeout_seconds
            ),
            max_output_tokens=engine.GEMINI_TEXT_CONFIG.max_output_tokens,
        )
    except ValueError as error:
        parser.error(str(error))
    print(f"Model: {request_config.model}")
    print(f"Thinking level: {request_config.thinking_level}")
    print(f"Request timeout: {request_config.request_timeout_seconds} seconds")
    maximum_request_count = PIPELINE_REQUEST_BUDGETS[args.pipeline]
    print(f"Generation pipeline: {args.pipeline}")
    print(
        f"Maximum requests: {maximum_request_count} Gemini text requests "
        "(one request per pipeline step; no retries or model fallback)."
    )
    print("No TTS, Home Assistant, Asterisk, or telephone actions are used.")
    print(
        "Generated text and the isolated save are kept privately under "
        "Desktop\\BooMyers-Test-Results."
    )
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

    report, report_path = run_confirmed_live_test(
        api_key,
        confirmation="RUN",
        request_timeout_seconds=request_config.request_timeout_seconds,
        generation_path=args.pipeline,
    )
    print("Spoiler-free live validation report:")
    print(json.dumps(report, indent=2))
    print(f"Report saved to: {report_path}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
