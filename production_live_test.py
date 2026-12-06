#!/usr/bin/env python3
"""Owner-confirmed, isolated live test of a selected ordinary-case pipeline."""

import argparse
import copy
from contextlib import ExitStack
import getpass
import json
import os
import re
import sys
import threading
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
PIPELINE_RECOVERY_REQUEST_BUDGETS = {
    "production": 4,
    "modular_experimental": 7,
}
REQUEST_POLICIES = ("strict", "recovery-enabled")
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
TEXT_INPUT_PRICE_USD_PER_MILLION = 0.75
TEXT_OUTPUT_PRICE_USD_PER_MILLION = 3.75
TEXT_PRICING_VERIFIED_DATE = "2026-12-05"
TEXT_PRICING_VALID_THROUGH_DATE = "2026-12-31"
TEXT_PRICING_URL = "https://ai.google.dev/gemini-api/docs/pricing"
PROGRESS_INTERVAL_SECONDS = 10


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
        sanitized = {
            "category": error.category,
            "exception_type": type(error).__name__,
        }
        if (
            isinstance(error, engine.GeminiRequestError)
            and error.status_code is not None
        ):
            sanitized["status_code"] = error.status_code
            if error.provider_reason:
                sanitized["provider_reason"] = error.provider_reason
            sanitized["billing_status_uncertain"] = (
                engine._billing_status_uncertain(error)
            )
        if isinstance(error, engine.GeminiGenerationError):
            for name in (
                "processing_stage",
                "request_count",
                "request_ceiling",
                "recovery_attempted",
                "report_reference",
            ):
                value = getattr(error, name, None)
                if value is not None:
                    sanitized[name] = value
        return sanitized
    if isinstance(error, urllib.error.HTTPError):
        return {
            "category": "http_error",
            "exception_type": type(error).__name__,
            "status_code": error.code,
        }
    if isinstance(error, urllib.error.URLError):
        reason = getattr(error, "reason", None)
        sanitized = {
            "category": "network_error",
            "exception_type": type(error).__name__,
        }
        if reason is not None:
            sanitized["reason_type"] = type(reason).__name__
        return sanitized
    if isinstance(error, TimeoutError):
        return {"category": "timeout", "exception_type": type(error).__name__}
    if isinstance(error, json.JSONDecodeError):
        return {
            "category": "response_json_invalid",
            "exception_type": type(error).__name__,
            "line": error.lineno,
            "column": error.colno,
        }
    if isinstance(error, ValueError):
        return {
            "category": _validation_category(error),
            "exception_type": type(error).__name__,
        }
    if isinstance(error, RuntimeError):
        return {
            "category": "generation_failed",
            "exception_type": type(error).__name__,
        }
    if isinstance(error, OSError):
        sanitized = {
            "category": "filesystem_or_process_error",
            "exception_type": type(error).__name__,
        }
        if isinstance(error.errno, int):
            sanitized["errno"] = error.errno
        return sanitized
    if isinstance(error, (KeyError, IndexError, TypeError)):
        return {
            "category": "response_shape_invalid",
            "exception_type": type(error).__name__,
        }
    return {
        "category": "unexpected_error",
        "exception_type": type(error).__name__,
    }


def _provider_failure_progress(error):
    status_code = (
        error.code
        if isinstance(error, urllib.error.HTTPError)
        else getattr(error, "status_code", None)
    )
    if status_code in {400, 401, 403}:
        return {
            "provider_request_active": False,
            "provider_request_status": "permanent_rejection",
            "billing_status": "provider_error_response_received_unverified",
            "outcome": "provider_permanently_rejected_request",
            "next_action": (
                "Correct the rejected request, credential, or model access; "
                "do not retry it unchanged. Review provider usage before any "
                "new explicitly authorized run."
            ),
        }
    if status_code == 429:
        return {
            "provider_request_active": False,
            "provider_request_status": "rate_limited_or_quota_rejected",
            "billing_status": "provider_error_response_received_unverified",
            "outcome": "provider_returned_rate_limit_or_quota_rejection",
            "next_action": (
                "Wait for quota or rate limits to reset and review provider "
                "usage. Do not retry automatically or increase the request ceiling."
            ),
        }
    if status_code in {408, 504}:
        return {
            "provider_request_active": False,
            "provider_request_status": "timeout_response_billing_uncertain",
            "billing_status": "uncertain_after_timeout_response",
            "outcome": "provider_timeout_response_received_billing_uncertain",
            "next_action": (
                "Check provider usage and the saved request journal before "
                "authorizing another run; do not repeat this request automatically."
            ),
        }
    if status_code is not None:
        return {
            "provider_request_active": False,
            "provider_request_status": "provider_error_response_received",
            "billing_status": "provider_error_response_received_unverified",
            "outcome": "provider_error_response_received",
            "next_action": (
                "Review the provider error and usage before any new explicitly "
                "authorized run; automatic retries are disabled."
            ),
        }
    return {
        "provider_request_active": None,
        "provider_request_status": "uncertain_until_response",
        "billing_status": "uncertain_until_response",
        "outcome": "provider_request_failed_or_response_not_observed",
        "next_action": (
            "Review the request journal and saved responses. Do not retry an "
            "attempt whose provider response or billing status is uncertain."
        ),
    }


def _empty_metrics():
    return {
        "request_count": 0,
        "successful_request_count": 0,
        "failed_request_count": 0,
        "request_purposes": [],
        "request_durations_seconds": [],
        "token_usage": {name: None for name in TOKEN_FIELDS},
        "candidate_finish_reasons": [],
        "validation_failures": [],
        "errors": [],
        "request_attempts": [],
    }


def _write_json_atomically(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(path.name + ".tmp")
    temporary_path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary_path, path)


def _print_progress_update(progress):
    status = progress.get("status")
    stage = " ".join(
        str(progress.get("current_stage") or "setup")
        .replace("_", " ")
        .split()
    )
    elapsed = progress.get("elapsed_seconds", 0)
    if status == "provider_request_in_progress":
        active_elapsed = progress.get("active_request_elapsed_seconds", 0)
        print(
            f"Progress: {stage}; provider request "
            f"{progress.get('step_number')}/{progress.get('maximum_authorized_requests')} "
            f"is active ({active_elapsed:.0f}s waiting, {elapsed:.0f}s total).",
            flush=True,
        )
    elif status == "provider_response_received":
        print(
            f"Progress: {stage}; provider response received, local validation "
            f"is in progress ({elapsed:.0f}s total).",
            flush=True,
        )
    elif status == "saved_response_replayed":
        print(
            f"Progress: {stage}; saved response replayed locally, no provider "
            f"request made ({elapsed:.0f}s total).",
            flush=True,
        )
    elif status == "completed":
        print(
            f"Progress: generation, validation, and required reviews passed "
            f"({elapsed:.0f}s total).",
            flush=True,
        )
    elif status in {
        "failed",
        "cancelled",
        "provider_request_failed",
        "local_validation_rejected",
    }:
        category = progress.get("error_category") or status
        outcome = progress.get("outcome") or "operation did not complete"
        print(
            f"Progress: {stage}; {outcome} ({category}; {elapsed:.0f}s total). "
            f"{progress.get('next_action') or ''}".strip(),
            flush=True,
        )


def _token_cost_estimate(token_usage):
    if datetime.now().date().isoformat() > TEXT_PRICING_VALID_THROUGH_DATE:
        return None
    if not isinstance(token_usage, dict):
        return None
    prompt_tokens = token_usage.get("prompt")
    candidate_tokens = token_usage.get("candidate")
    thoughts_tokens = token_usage.get("thoughts")
    if (
        not isinstance(prompt_tokens, int)
        or isinstance(prompt_tokens, bool)
        or not isinstance(candidate_tokens, int)
        or isinstance(candidate_tokens, bool)
        or not isinstance(thoughts_tokens, int)
        or isinstance(thoughts_tokens, bool)
    ):
        return None
    return round(
        prompt_tokens * TEXT_INPUT_PRICE_USD_PER_MILLION / 1_000_000
        + (candidate_tokens + thoughts_tokens)
        * TEXT_OUTPUT_PRICE_USD_PER_MILLION
        / 1_000_000,
        6,
    )


def _replay_json_response(response):
    if isinstance(response, dict) and "candidates" not in response:
        return copy.deepcopy(response)
    if not isinstance(response, dict):
        raise ValueError("A saved model response is not a JSON object.")
    raw = engine._candidate_text(response).strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S)
    return json.loads(raw)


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
    request_policy="strict",
    theme_code="11",
    difficulty=1,
    creative_context=None,
    private_profile=None,
    audio_library=None,
    artifact_directory=None,
    saved_responses=None,
    progress_callback=None,
    continuation_budget_state=None,
    approved_additional_requests=None,
):
    checkpoint_assessment = (
        continuation_budget_state is not None and confirmation == "ASSESS"
    )
    continuing = (
        continuation_budget_state is not None and not checkpoint_assessment
    )
    expected_confirmation = (
        "ASSESS"
        if checkpoint_assessment
        else "CONTINUE"
        if continuing
        else "RUN"
    )
    if confirmation != expected_confirmation:
        raise PermissionError(
            f"Explicit {expected_confirmation} confirmation is required"
        )
    if (
        not isinstance(generation_path, str)
        or generation_path not in PIPELINE_REQUEST_BUDGETS
    ):
        raise ValueError("Unsupported generation pipeline.")
    if request_policy not in REQUEST_POLICIES:
        raise ValueError("Unsupported request ceiling policy.")
    if (
        not isinstance(theme_code, str)
        or theme_code != "50" and theme_code not in engine.THEMES
    ):
        raise ValueError("Unsupported ordinary adventure theme.")
    if type(difficulty) is not int or difficulty not in engine.DIFFICULTY_PROFILES:
        raise ValueError("Unsupported adventure difficulty.")
    if progress_callback is not None and not callable(progress_callback):
        raise ValueError("Progress callback must be callable.")
    request_limits = (
        PIPELINE_REQUEST_BUDGETS
        if request_policy == "strict"
        else PIPELINE_RECOVERY_REQUEST_BUDGETS
    )
    maximum_request_count = request_limits[generation_path]
    prior_provider_request_count = 0
    prior_uncertain_request_count = 0
    if continuation_budget_state is not None:
        if generation_path != "modular_experimental":
            raise ValueError(
                "Checkpoint continuation is available only for modular generation."
            )
        if saved_responses is not None:
            raise ValueError(
                "Checkpoint continuation cannot combine replay and new requests."
            )
        if (
            not isinstance(continuation_budget_state, dict)
            or continuation_budget_state.get("pipeline") != "modular"
            or continuation_budget_state.get(
                "maximum_authorized_requests"
            ) != maximum_request_count
            or type(continuation_budget_state.get(
                "submitted_request_count"
            )) is not int
            or type(approved_additional_requests) is not int
            or approved_additional_requests < (0 if checkpoint_assessment else 1)
        ):
            raise ValueError(
                "The saved request budget or additional authorization is invalid."
            )
        prior_provider_request_count = continuation_budget_state[
            "submitted_request_count"
        ]
        if (
            prior_provider_request_count > maximum_request_count
            or (
                not checkpoint_assessment
                and prior_provider_request_count >= maximum_request_count
            )
            or approved_additional_requests
            > maximum_request_count - prior_provider_request_count
            or not isinstance(
                continuation_budget_state.get("approved_context"), dict
            )
            or not isinstance(
                continuation_budget_state.get("accepted_checkpoints"), dict
            )
            or not continuation_budget_state["accepted_checkpoints"].get(
                "accepted_stages"
            )
        ):
            raise ValueError(
                "No compatible request authority or validated checkpoint remains."
            )
        prior_uncertain_request_count = sum(
            1
            for attempt in continuation_budget_state.get("attempts", [])
            if isinstance(attempt, dict)
            and (
                attempt.get("billing_status_uncertain") is True
                or attempt.get("status") == "in_progress"
                or attempt.get("billing_status") in {
                    "uncertain",
                    "uncertain_until_response",
                    "unknown",
                }
            )
        )
        if checkpoint_assessment and approved_additional_requests != 0:
            raise ValueError(
                "Offline checkpoint assessment cannot authorize provider requests."
            )
    elif approved_additional_requests is not None:
        raise ValueError(
            "Additional request authorization is only valid for continuation."
        )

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
    artifact_directory = (
        Path(artifact_directory)
        if artifact_directory is not None
        else _create_artifact_directory()
    )
    artifact_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if saved_responses is None and (
        (artifact_directory / "request-journal.json").exists()
        or (artifact_directory / "report.json").exists()
    ):
        raise ValueError(
            "A live comparison cannot reuse an existing attempt directory."
        )
    spoiler_directory = artifact_directory / "SPOILERS"
    spoiler_directory.mkdir(mode=0o700, exist_ok=True)
    runtime_directory = artifact_directory / (
        ".replay-runtime" if saved_responses is not None else ".runtime"
    )
    runtime_directory.mkdir(mode=0o700, exist_ok=True)
    journal_path = artifact_directory / "request-journal.json"
    progress_path = artifact_directory / "progress.json"
    metrics = _empty_metrics()
    started_at = time.monotonic()
    progress_lock = threading.Lock()

    def update_progress(
        status,
        *,
        current_stage,
        step_number,
        request_number,
        provider_request_active,
        provider_request_status,
        active_request_elapsed_seconds=None,
        outcome,
        error_category=None,
        next_action=None,
    ):
        snapshot = {
            "schema_version": 1,
            "status": status,
            "generation_path": generation_path,
            "current_stage": current_stage,
            "step_number": step_number,
            "request_number": request_number,
            "maximum_authorized_requests": maximum_request_count,
            "provider_request_active": provider_request_active,
            "provider_request_status": provider_request_status,
            "active_request_elapsed_seconds": (
                round(active_request_elapsed_seconds, 1)
                if active_request_elapsed_seconds is not None
                else None
            ),
            "elapsed_seconds": round(time.monotonic() - started_at, 1),
            "outcome": outcome,
            "error_category": error_category,
            "next_action": next_action,
        }
        with progress_lock:
            _write_json_atomically(progress_path, snapshot)
        if progress_callback is not None:
            progress_callback(copy.deepcopy(snapshot))

    generation_duration = None
    failure = None
    state = None
    replay_queue = (
        list(saved_responses) if saved_responses is not None else None
    )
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

    def save_request_journal():
        _write_json_atomically(
            journal_path,
            {
                "schema_version": 1,
                "pipeline": generation_path,
                "request_policy": request_policy,
                "model": config.model,
                "maximum_authorized_requests": maximum_request_count,
                "attempted_provider_requests": metrics["request_count"],
                "prior_cumulative_provider_requests": (
                    prior_provider_request_count
                ),
                "cumulative_provider_requests": (
                    prior_provider_request_count + metrics["request_count"]
                ),
                "approved_additional_requests": (
                    approved_additional_requests
                ),
                "successful_provider_requests": metrics[
                    "successful_request_count"
                ],
                "failed_provider_requests": metrics["failed_request_count"],
                "attempts": metrics["request_attempts"],
                "billing_note": (
                    "A request marked in_progress when the process stopped may "
                    "have been billed; do not retry it without separate approval."
                ),
            },
        )

    def measured_api_post(model, payload, request_key, timeout=None):
        if checkpoint_assessment:
            raise RuntimeError(
                "offline_checkpoint_assessment_blocked_provider_request"
            )
        if model != config.model:
            metrics["errors"].append({"category": "unexpected_model"})
            raise RuntimeError("Unexpected model selection")
        if (
            prior_provider_request_count + metrics["request_count"]
            >= maximum_request_count
            or (
                continuing
                and metrics["request_count"] >= approved_additional_requests
            )
        ):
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
        purpose = (
            metrics["request_purposes"][-1]
            if metrics["request_purposes"]
            else "unknown"
        )
        attempt = {
            "request_number": metrics["request_count"],
            "purpose": purpose,
            "model": model,
            "status": "in_progress",
            "billing_status": "uncertain_until_response",
            "started_at": datetime.now().astimezone().isoformat(),
            "duration_seconds": None,
            "usage": None,
            "error": None,
        }
        metrics["request_attempts"].append(attempt)
        save_request_journal()
        request_started_at = time.monotonic()
        step_number = metrics["request_count"]
        update_progress(
            "provider_request_in_progress",
            current_stage=purpose,
            step_number=step_number,
            request_number=metrics["request_count"],
            provider_request_active=True,
            provider_request_status="active",
            active_request_elapsed_seconds=0,
            outcome="provider_request_started",
            next_action="Wait for this response; do not start a duplicate request.",
        )
        stop_progress = threading.Event()

        def report_active_provider_request():
            while not stop_progress.wait(PROGRESS_INTERVAL_SECONDS):
                elapsed = time.monotonic() - request_started_at
                update_progress(
                    "provider_request_in_progress",
                    current_stage=purpose,
                    step_number=step_number,
                    request_number=metrics["request_count"],
                    provider_request_active=True,
                    provider_request_status="active",
                    active_request_elapsed_seconds=elapsed,
                    outcome="provider_request_still_active",
                    next_action=(
                        "Wait for this response; do not start a duplicate request."
                    ),
                )

        progress_thread = threading.Thread(
            target=report_active_provider_request,
            name="mystery-provider-progress",
            daemon=True,
        )
        progress_thread.start()
        provider_error = None
        try:
            response = real_api_post(model, payload, request_key, timeout=timeout)
        except Exception as error:
            provider_error = error
        finally:
            stop_progress.set()
            progress_thread.join(timeout=PROGRESS_INTERVAL_SECONDS + 1)

        if provider_error is not None:
            elapsed = round(time.monotonic() - request_started_at, 3)
            metrics["request_durations_seconds"].append(elapsed)
            metrics["failed_request_count"] += 1
            sanitized = _sanitized_error(provider_error)
            provider_failure = _provider_failure_progress(provider_error)
            attempt.update({
                "status": "failed",
                "billing_status": provider_failure["billing_status"],
                "provider_request_status": provider_failure[
                    "provider_request_status"
                ],
                "outcome": provider_failure["outcome"],
                "next_action": provider_failure["next_action"],
                "duration_seconds": elapsed,
                "error": sanitized,
            })
            metrics["errors"].append(sanitized)
            save_request_journal()
            update_progress(
                "provider_request_failed",
                current_stage=purpose,
                step_number=step_number,
                request_number=metrics["request_count"],
                provider_request_active=provider_failure[
                    "provider_request_active"
                ],
                provider_request_status=provider_failure[
                    "provider_request_status"
                ],
                active_request_elapsed_seconds=elapsed,
                outcome=provider_failure["outcome"],
                error_category=sanitized.get("category"),
                next_action=provider_failure["next_action"],
            )
            raise provider_error

        elapsed = round(time.monotonic() - request_started_at, 3)
        metrics["request_durations_seconds"].append(elapsed)
        metrics["successful_request_count"] += 1
        _record_response_metadata(metrics, response)
        attempt.update({
            "status": "succeeded",
            "billing_status": "provider_response_received",
            "duration_seconds": elapsed,
            "usage": (
                copy.deepcopy(response.get("usageMetadata"))
                if isinstance(response, dict)
                and isinstance(response.get("usageMetadata"), dict)
                else None
            ),
        })
        _preserve_candidate(
            spoiler_directory, metrics["request_count"], response
        )
        save_request_journal()
        update_progress(
            "provider_response_received",
            current_stage=purpose,
            step_number=step_number,
            request_number=metrics["request_count"],
            provider_request_active=False,
            provider_request_status="response_received",
            active_request_elapsed_seconds=elapsed,
            outcome="provider_response_saved_local_validation_pending",
            next_action=(
                "Wait for local validation; the saved response will be reused "
                "for any authorized offline recovery."
            ),
        )
        return response

    def deny_replay_provider_request(*_args, **_kwargs):
        raise RuntimeError("saved_response_replay_provider_call_blocked")

    def measured_gemini_text_json(
        prompt,
        request_key,
        request_purpose="story_generation",
        request_timeout_seconds=None,
    ):
        metrics["request_purposes"].append(request_purpose)
        if replay_queue is not None:
            if not replay_queue:
                raise RuntimeError("saved_response_sequence_exhausted")
            step_number = len(saved_responses) - len(replay_queue) + 1
            response = replay_queue.pop(0)
            _record_response_metadata(metrics, response)
            try:
                parsed = _replay_json_response(response)
            except (KeyError, IndexError, TypeError, ValueError) as error:
                _record_validation_failure(metrics, error)
                update_progress(
                    "local_validation_rejected",
                    current_stage=request_purpose,
                    step_number=step_number,
                    request_number=metrics["request_count"],
                    provider_request_active=False,
                    provider_request_status="not_used_saved_response",
                    outcome="saved_response_rejected_during_local_processing",
                    error_category=_validation_category(error),
                    next_action=(
                        "Keep the original response and correct the local "
                        "validation cause before authorizing any new request."
                    ),
                )
                raise
            update_progress(
                "saved_response_replayed",
                current_stage=request_purpose,
                step_number=step_number,
                request_number=metrics["request_count"],
                provider_request_active=False,
                provider_request_status="not_used_saved_response",
                outcome="saved_response_loaded_for_local_processing",
                next_action="Continue local validation; no provider request was made.",
            )
            return parsed
        if (
            request_timeout_seconds is not None
            and request_timeout_seconds != config.request_timeout_seconds
        ):
            metrics["errors"].append({"category": "unexpected_timeout"})
            raise RuntimeError("Unexpected Gemini request timeout")
        try:
            parsed = real_gemini_text_json(
                prompt,
                request_key,
                request_purpose=request_purpose,
                request_timeout_seconds=request_timeout_seconds,
            )
        except (KeyError, IndexError, TypeError, ValueError) as error:
            _record_validation_failure(metrics, error)
            update_progress(
                "local_validation_rejected",
                current_stage=request_purpose,
                step_number=metrics["request_count"],
                request_number=metrics["request_count"],
                provider_request_active=False,
                provider_request_status="response_received",
                outcome="provider_response_received_local_validation_rejected",
                error_category=_validation_category(error),
                next_action=(
                    "Use the saved response for offline recovery; do not repeat "
                    "the successful provider request."
                ),
            )
            raise
        return parsed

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
    generation_started_at = started_at
    try:
        update_progress(
            "preparing",
            current_stage="isolated_setup",
            step_number=0,
            request_number=0,
            provider_request_active=False,
            provider_request_status="not_started",
            outcome="preparing_isolated_run",
            next_action="No provider request is active.",
        )
        engine_config = {
            "BASE_DIR": str(runtime_directory),
            "STATE_FILE": str(runtime_directory / "case_state.json"),
            "HISTORY_FILE": str(runtime_directory / "case_history.json"),
            "CHRISTMAS_PREPARED_FILE": str(
                runtime_directory / "christmas_prepared.json"
            ),
            "CHRISTMAS_STATUS_FILE": str(
                runtime_directory / "christmas_status.json"
            ),
            "ASTERISK_MEDIA_DIR": str(isolated_media_directory),
            "MEDIA_DIR": str(isolated_media_directory),
            "SFX_DIR": str(isolated_media_directory / "sfx"),
            "OUTPUT_WAV": str(isolated_media_directory / "last_call.wav"),
            "FALLBACK_TXT": str(isolated_media_directory / "last_fallback.txt"),
            "LAST_NOTIFICATION_WAV": str(
                isolated_media_directory / "last_notification.wav"
            ),
            "AUDIO_LIBRARY": audio_library,
            "AUDIO_PRODUCTION_ENABLED": True,
            "AUDIO_MIX_SETTINGS": {
                "music_enabled": True,
                "ambience_enabled": True,
                "sound_effects_enabled": True,
                "speech_only": False,
                "overall_background_gain_db": 0.0,
            },
        }
        generation_started_at = time.monotonic()
        with ExitStack() as patch_stack:
            patch_stack.enter_context(patch.object(
                engine,
                "api_post",
                side_effect=(
                    measured_api_post
                    if replay_queue is None
                    else deny_replay_provider_request
                ),
            ))
            patch_stack.enter_context(
                patch.object(engine, "gemini_text_json", side_effect=measured_gemini_text_json)
            )
            patch_stack.enter_context(
                patch.object(engine, "validate_case_data", side_effect=measured_validate_case_data)
            )
            patch_stack.enter_context(patch.object(
                engine,
                "validate_puzzle_review",
                side_effect=measured_validate_puzzle_review,
            ))
            patch_stack.enter_context(patch.object(engine, "GEMINI_TEXT_CONFIG", config))
            for name, value in engine_config.items():
                patch_stack.enter_context(patch.object(engine, name, value))
            state = engine.generate_full_case(
                theme_code,
                difficulty,
                api_key,
                stage_count=5,
                persist_active=True,
                generation_path=generation_path,
                creative_context=creative_context,
                private_profile=private_profile,
                max_text_requests=maximum_request_count,
                generation_budget_state=continuation_budget_state,
                additional_request_limit=approved_additional_requests,
            )
            generation_duration = round(
                time.monotonic() - generation_started_at, 3
            )
            if generation_path == "modular_experimental":
                validation_status["puzzle_review_passed"] = True
                validation_status["story_editor_passed"] = True
            saved_state = engine.load_state()
            if not saved_state or saved_state.get("case_id") != state.get("case_id"):
                raise RuntimeError("The isolated game state could not be reloaded")
            validation_status["isolated_game_state_saved"] = True
    except KeyboardInterrupt:
        failure = {"category": "cancelled"}
    except Exception as error:
        failure = _sanitized_error(error)
    if generation_duration is None:
        generation_duration = round(time.monotonic() - generation_started_at, 3)

    errors = list(metrics["errors"])
    if failure:
        matching_error = next(
            (
                error
                for error in reversed(errors)
                if error.get("category") == failure.get("category")
            ),
            None,
        )
        if matching_error is None:
            errors.append(failure)
        elif matching_error != failure:
            matching_error["generation_failure"] = failure
    error_category = (
        metrics["validation_failures"][0]
        if metrics["validation_failures"]
        else failure.get("category") if failure else None
    )
    accepted_checkpoint = (
        continuation_budget_state.get("accepted_checkpoints")
        if checkpoint_assessment
        and isinstance(continuation_budget_state, dict)
        else None
    )
    checkpoint_remaining_stages = (
        accepted_checkpoint.get("remaining_mandatory_stages", [])
        if isinstance(accepted_checkpoint, dict)
        else []
    )
    checkpoint_assessment_valid_prefix = (
        checkpoint_assessment
        and failure is not None
        and failure.get("category") == "request_budget_exhausted"
        and metrics["request_count"] == 0
        and isinstance(checkpoint_remaining_stages, list)
        and bool(checkpoint_remaining_stages)
    )
    assessment_stop_reason = (
        failure.get("category")
        if checkpoint_assessment_valid_prefix
        else None
    )
    if checkpoint_assessment_valid_prefix:
        error_category = None
    recovery_archive_reference = next(
        (
            error.get("report_reference")
            for error in reversed(errors)
            if isinstance(error, dict)
            and isinstance(error.get("report_reference"), str)
        ),
        (
            state.get("generation_recovery_report")
            if isinstance(state, dict)
            and isinstance(state.get("generation_recovery_report"), str)
            else None
        ),
    )
    last_attempt = (
        metrics["request_attempts"][-1]
        if metrics["request_attempts"]
        else None
    )
    current_stage = (
        "complete"
        if failure is None
        else last_attempt.get("purpose")
        if isinstance(last_attempt, dict)
        else failure.get("processing_stage")
        if isinstance(failure.get("processing_stage"), str)
        else failure.get("category")
        if checkpoint_assessment_valid_prefix
        else metrics["request_purposes"][-1]
        if metrics["request_purposes"]
        else "isolated_setup"
    )
    if failure is None:
        final_progress = {
            "status": "completed",
            "provider_request_active": False,
            "provider_request_status": "response_received"
            if metrics["successful_request_count"]
            else "not_used_saved_responses",
            "outcome": "generation_validation_and_required_reviews_passed",
            "next_action": "The validated case was saved in the isolated runtime.",
        }
    elif failure.get("category") == "cancelled":
        final_progress = {
            "status": "cancelled",
            "provider_request_active": None
            if last_attempt and last_attempt.get("status") == "in_progress"
            else False,
            "provider_request_status": "uncertain_after_interruption"
            if last_attempt and last_attempt.get("status") == "in_progress"
            else "not_active",
            "outcome": "owner_cancelled_the_run",
            "next_action": (
                "Check the request journal and saved responses. Treat an "
                "interrupted request as billing-uncertain and do not repeat it."
            ),
        }
    elif checkpoint_assessment_valid_prefix:
        remaining_budget = max(
            0,
            maximum_request_count - prior_provider_request_count,
        )
        final_progress = {
            "status": "completed",
            "provider_request_active": False,
            "provider_request_status": "not_started",
            "outcome": "valid_checkpoint_assessed_adventure_incomplete",
            "next_action": (
                "Offline checkpoint assessment completed; the adventure "
                "remains incomplete. Outstanding mandatory stages: "
                f"{', '.join(checkpoint_remaining_stages)}. No provider "
                f"request was made. Review the cumulative request count "
                f"({prior_provider_request_count}/{maximum_request_count}) "
                f"and billing uncertainty ({prior_uncertain_request_count}); "
                "a separate bounded CONTINUE authorization is required."
                if remaining_budget
                else (
                    "Offline checkpoint assessment completed; the adventure "
                    "remains incomplete and the original request ceiling is "
                    f"exhausted. Outstanding mandatory stages: "
                    f"{', '.join(checkpoint_remaining_stages)}. No provider "
                    "request was made; do not increase the ceiling."
                )
            ),
        }
    elif last_attempt and last_attempt.get("status") == "succeeded":
        final_progress = {
            "status": "failed",
            "provider_request_active": False,
            "provider_request_status": "response_received",
            "outcome": "provider_succeeded_but_local_processing_rejected_or_failed",
            "next_action": (
                "Use the saved response for offline validation or local recovery "
                "before authorizing another provider request."
            ),
        }
    elif last_attempt and last_attempt.get("status") == "failed":
        final_progress = {
            "status": "failed",
            "provider_request_active": (
                None
                if last_attempt.get("billing_status") == "uncertain_until_response"
                else False
            ),
            "provider_request_status": last_attempt.get(
                "provider_request_status",
                "uncertain_until_response",
            ),
            "outcome": last_attempt.get(
                "outcome",
                "provider_request_failed_or_response_not_observed",
            ),
            "next_action": last_attempt.get(
                "next_action",
                "Review the request journal before authorizing a new run.",
            ),
        }
    elif replay_queue is not None and metrics["request_purposes"]:
        final_progress = {
            "status": "failed",
            "provider_request_active": False,
            "provider_request_status": "not_used_saved_response",
            "outcome": "saved_response_local_processing_failed",
            "next_action": (
                "Keep the original response and correct the local validation "
                "cause before authorizing any new request."
            ),
        }
    else:
        final_progress = {
            "status": "failed",
            "provider_request_active": False,
            "provider_request_status": "not_started",
            "outcome": "run_failed_before_provider_response",
            "next_action": (
                "Review the safe error category and processing stage; no "
                "provider response is available for this stage."
            ),
        }
    update_progress(
        final_progress["status"],
        current_stage=current_stage,
        step_number=(
            len(saved_responses) - len(replay_queue)
            if replay_queue is not None
            else metrics["request_count"]
        ),
        request_number=metrics["request_count"],
        provider_request_active=final_progress["provider_request_active"],
        provider_request_status=final_progress["provider_request_status"],
        active_request_elapsed_seconds=None,
        outcome=final_progress["outcome"],
        error_category=error_category,
        next_action=final_progress["next_action"],
    )
    report = {
        "status": "passed"
        if failure is None
        else "assessed"
        if checkpoint_assessment_valid_prefix
        else "cancelled"
        if failure.get("category") == "cancelled"
        else "failed",
        "operation_status": (
            "completed"
            if failure is None or checkpoint_assessment_valid_prefix
            else "cancelled"
            if failure.get("category") == "cancelled"
            else "failed"
        ),
        "adventure_status": (
            "ready"
            if failure is None
            else "incomplete"
            if checkpoint_assessment_valid_prefix
            else "failed"
        ),
        "checkpoint_assessment_status": (
            "complete"
            if checkpoint_assessment and failure is None
            else "valid_prefix"
            if checkpoint_assessment_valid_prefix
            else "failed"
            if checkpoint_assessment
            else None
        ),
        "checkpoint_assessment_stop_reason": assessment_stop_reason,
        "generation_path": generation_path,
        "request_policy": request_policy,
        "theme_code": theme_code,
        "difficulty": difficulty,
        "creative_selection": (
            engine.creative_resources.selection_metadata(creative_context)
            if creative_context is not None
            else None
        ),
        "personalisation_profile_selected": private_profile is not None,
        "model": config.model,
        "thinking_level": config.thinking_level,
        "request_timeout_seconds": config.request_timeout_seconds,
        "maximum_request_count": maximum_request_count,
        "continuation": continuing,
        "checkpoint_assessment": checkpoint_assessment,
        "last_validated_stage": (
            accepted_checkpoint.get("last_validated_stage")
            if isinstance(accepted_checkpoint, dict)
            else None
        ),
        "remaining_mandatory_stages": (
            list(checkpoint_remaining_stages)
            if isinstance(checkpoint_remaining_stages, list)
            else []
        ),
        "prior_cumulative_provider_requests": prior_provider_request_count,
        "prior_billing_uncertain_request_count": (
            prior_uncertain_request_count
        ),
        "approved_additional_requests": approved_additional_requests,
        "cumulative_provider_requests": (
            prior_provider_request_count + metrics["request_count"]
        ),
        "remaining_request_budget": max(
            0,
            maximum_request_count
            - prior_provider_request_count
            - metrics["request_count"],
        ),
        "recovery_request_allowance": (
            maximum_request_count - PIPELINE_REQUEST_BUDGETS[generation_path]
        ),
        "generation_recovery_archive_reference": recovery_archive_reference,
        "actual_request_count": metrics["request_count"],
        "successful_request_count": metrics["successful_request_count"],
        "failed_request_count": metrics["failed_request_count"],
        "reused_saved_response_count": (
            len(saved_responses) - len(replay_queue)
            if replay_queue is not None
            else 0
        ),
        "request_purposes": metrics["request_purposes"],
        "request_durations_seconds": metrics["request_durations_seconds"],
        "generation_duration_seconds": generation_duration,
        "token_usage": metrics["token_usage"],
        "estimated_text_cost_usd": _token_cost_estimate(
            metrics["token_usage"]
        ),
        "text_pricing": {
            "verified_date": TEXT_PRICING_VERIFIED_DATE,
            "valid_through_date": TEXT_PRICING_VALID_THROUGH_DATE,
            "source": TEXT_PRICING_URL,
            "input_usd_per_million_tokens": TEXT_INPUT_PRICE_USD_PER_MILLION,
            "output_usd_per_million_tokens": TEXT_OUTPUT_PRICE_USD_PER_MILLION,
            "estimate_note": (
                "List-price token estimate only; actual provider billing, free "
                "tier eligibility, taxes, and project terms may differ. Reverify "
                "pricing if running after the listed validity date."
            ),
        },
        "candidate_finish_reasons": metrics["candidate_finish_reasons"],
        "elapsed_seconds": round(time.monotonic() - started_at, 3),
        "processing_stage": current_stage,
        "provider_request_active": final_progress["provider_request_active"],
        "provider_request_status": final_progress["provider_request_status"],
        "local_outcome": final_progress["outcome"],
        "next_action": final_progress["next_action"],
        "progress_file": "progress.json",
        "tts_request_count": 0,
        "case_structure_validated": validation_status["case_structure_validated"],
        "puzzle_review_passed": validation_status["puzzle_review_passed"],
        "story_editor_passed": validation_status["story_editor_passed"],
        "isolated_game_state_saved": validation_status["isolated_game_state_saved"],
        "stage_count": state.get("stage_count") if state else None,
        "error_category": error_category,
        "validation_failures": metrics["validation_failures"],
        "errors": errors,
        "request_attempts": metrics["request_attempts"],
        "artifact_directory_name": artifact_directory.name,
    }
    report_path = artifact_directory / "report.json"
    _write_json_atomically(report_path, report)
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
            "select production or the modular experimental path"
        ),
    )
    parser.add_argument(
        "--request-policy",
        choices=REQUEST_POLICIES,
        default="strict",
        help=(
            "strict keeps the existing 2/5-request ceiling; recovery-enabled "
            "allows up to 4/7 requests for targeted recovery"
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
    request_limits = (
        PIPELINE_REQUEST_BUDGETS
        if args.request_policy == "strict"
        else PIPELINE_RECOVERY_REQUEST_BUDGETS
    )
    maximum_request_count = request_limits[args.pipeline]
    print(f"Generation pipeline: {args.pipeline}")
    print(f"Request policy: {args.request_policy}")
    print(
        f"Maximum requests: {maximum_request_count} Gemini text requests "
        "including failed and billing-uncertain submitted attempts."
    )
    print(
        "Targeted recovery allowance: "
        f"{maximum_request_count - PIPELINE_REQUEST_BUDGETS[args.pipeline]}"
    )
    print(
        "Eligible confirmed HTTP 500/502/503 failures may receive one retry "
        "within this ceiling; billing-uncertain requests and unchanged "
        "validation failures are never repeated."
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
        request_policy=args.request_policy,
        progress_callback=_print_progress_update,
    )
    print("Spoiler-free live validation report:")
    print(json.dumps(report, indent=2))
    print(f"Report saved to: {report_path}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
