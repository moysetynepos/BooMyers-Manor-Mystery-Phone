#!/usr/bin/env python3
"""Owner-controlled comparative testing through the production game engine."""

import copy
from contextlib import ExitStack
import getpass
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import sys
import subprocess
import tempfile
import time
import uuid
import wave
import zipfile
from unittest.mock import patch

from mystery_phone import (
    audio_library,
    audio_mixer,
    audio_preparation,
    audio_puzzles,
    creative_resources,
    engine,
)
import production_live_test


INITIAL_MATRIX = (
    ("save_santa", 1),
    ("victorian_sherlock_holmes", 2),
    ("silent_hill", 3),
)
PIPELINE_BUDGETS = {
    "production": production_live_test.PIPELINE_REQUEST_BUDGETS["production"],
    "modular_experimental": production_live_test.PIPELINE_REQUEST_BUDGETS[
        "modular_experimental"
    ],
}
PIPELINE_RECOVERY_BUDGETS = {
    "production": production_live_test.PIPELINE_RECOVERY_REQUEST_BUDGETS[
        "production"
    ],
    "modular_experimental": production_live_test.PIPELINE_RECOVERY_REQUEST_BUDGETS[
        "modular_experimental"
    ],
}
REQUEST_POLICIES = production_live_test.REQUEST_POLICIES
TEXT_PRICING = {
    "verified_date": production_live_test.TEXT_PRICING_VERIFIED_DATE,
    "valid_through_date": production_live_test.TEXT_PRICING_VALID_THROUGH_DATE,
    "source": production_live_test.TEXT_PRICING_URL,
    "input_usd_per_million_tokens": (
        production_live_test.TEXT_INPUT_PRICE_USD_PER_MILLION
    ),
    "output_usd_per_million_tokens": (
        production_live_test.TEXT_OUTPUT_PRICE_USD_PER_MILLION
    ),
}
TTS_PRICING = {
    "verified_date": "2026-11-27",
    "valid_through_date": "2026-12-31",
    "source": "https://ai.google.dev/gemini-api/docs/pricing",
    "text_input_usd_per_million_tokens": 0.50,
    "audio_output_usd_per_million_tokens": {
        engine.TTS_PRIMARY_MODEL: 9.00,
        engine.TTS_FALLBACK_MODEL: 6.00,
    },
    "audio_tokens_per_second": 25,
    "billing_tier_note": (
        "Verify this model's current availability, the existing AI Studio "
        "project's billing tier, and its available balance before approval."
    ),
}
RUBRIC = (
    ("Puzzle correctness and fairness", 20),
    ("Appropriate puzzle difficulty", 15),
    ("Story engagement", 20),
    ("Character authenticity", 15),
    ("Dialogue and character interaction", 10),
    ("Audio direction and atmosphere", 10),
    ("Ending quality", 5),
    ("Variety and originality", 5),
)
PRIVATE_MARKER = "[PRIVATE DETAIL]"


class ComparativeTestError(ValueError):
    """A safe, owner-visible diagnostic workflow error."""


def _sanitized_local_error(error):
    if isinstance(error, OSError):
        error_code = getattr(error, "winerror", None)
        code_label = "Windows error" if error_code is not None else "errno"
        if error_code is None:
            error_code = error.errno
        detail = (
            error.strerror
            or str(error)
            or "The local file operation failed."
        )
        if error_code is not None:
            detail = f"{code_label} {error_code}: {detail}"
    else:
        detail = str(error) or type(error).__name__
    detail = str(detail)
    home = str(Path.home())
    if home:
        detail = detail.replace(home, "[home]")
    detail = re.sub(
        r"(?i)(?:[a-z]:[\\/]|\\\\)[^\s\"'<>|]+",
        "[path]",
        detail,
    )
    detail = re.sub(
        r"(?<![\w:])/(?:[^\s/]+/)*[^\s/,;\"']+",
        "[path]",
        detail,
    )
    detail = re.sub(r"[\r\n\t]+", " ", detail).strip()
    return f"{type(error).__name__}: {detail[:200]}"


def _pricing_is_current(pricing):
    return (
        time.strftime("%Y-%m-%d", time.gmtime())
        <= pricing["valid_through_date"]
    )


def _confirm_reverified_pricing(pricing, label):
    if _pricing_is_current(pricing):
        return True
    print(
        f"The {label} price validity date has passed. Check the linked official "
        "pricing and model availability before continuing."
    )
    return input("After that check, type PRICES VERIFIED: ").strip() == "PRICES VERIFIED"


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(path.name + ".tmp")
    temporary_path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary_path, path)


def _read_json(path):
    try:
        with Path(path).open("r", encoding="utf-8") as source:
            return json.load(source)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ComparativeTestError(
            "The saved diagnostic file cannot be read."
        ) from error


def default_results_root():
    return (
        production_live_test._desktop_directory()
        / "BooMyers-Test-Results"
        / "Assignment-23"
    )


def _legacy_results_root():
    return Path.home() / "Documents" / "BooMyers-Test-Results" / "Assignment-23"


def diagnostic_audio_library(results_root, library_id="default"):
    root = Path(results_root) / "resources" / "audio-libraries" / library_id
    try:
        is_default_root = Path(results_root).expanduser().resolve() == (
            default_results_root().expanduser().resolve()
        )
    except OSError:
        is_default_root = False
    legacy_root = (
        _legacy_results_root() / "resources" / "audio-libraries" / library_id
    )
    if (
        is_default_root
        and not (root / "catalog.v1.json").is_file()
        and (legacy_root / "catalog.v1.json").is_file()
    ):
        root = legacy_root
    return audio_library.AudioLibrary(root)


def _safe_diagnostic_text(value):
    value = str(value or "")
    value = re.sub(
        r"(?i)(x-goog-api-key|gemini_api_key|api[_-]?key)\s*[:=]\s*[^\s,;]+",
        r"\1=[REDACTED]",
        value,
    )
    value = re.sub(r"\bAIza[0-9A-Za-z_-]{20,}\b", "[REDACTED]", value)
    value = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [REDACTED]", value)
    value = value.replace(str(Path.home()), "[home]")
    return re.sub(r"[\r\n\t]+", " ", value).strip()[:500]


def _write_diagnostic_report(
    results_root,
    operation,
    status,
    *,
    result=None,
    error=None,
    started_at=None,
):
    results_root = Path(results_root)
    report_directory = results_root / "diagnostics"
    timestamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    report_path = report_directory / (
        f"assignment-23-{timestamp}-{uuid.uuid4().hex[:8]}.txt"
    )
    lines = [
        "BooMyers Assignment 23 operation report",
        f"Operation: {_safe_diagnostic_text(operation)}",
        f"Status: {_safe_diagnostic_text(status)}",
        f"Started: {time.strftime('%Y-%m-%d %H:%M:%S %z', time.localtime(started_at or time.time()))}",
        f"Finished: {time.strftime('%Y-%m-%d %H:%M:%S %z', time.localtime())}",
        f"Results folder: {results_root}",
    ]
    if isinstance(result, dict):
        for field in (
            "id",
            "job_id",
            "result_location",
            "adventure_status",
            "saved_response_reuse_count",
            "processing_stage",
            "billing_certainty",
            "actual_provider_requests",
            "provider_requests_previously_submitted",
            "billing_uncertain_previous_requests",
            "actual_attempted_paid_requests",
            "approved_paid_music_requests",
            "actual_attempted_requests",
            "approved_request_budget",
            "successful_recordings",
            "installed_recordings",
            "already_available_recordings",
            "failed_recordings",
            "skipped_recordings",
        ):
            if field in result:
                lines.append(
                    f"{field.replace('_', ' ').title()}: "
                    f"{_safe_diagnostic_text(result[field])}"
                )
        pipeline_results = result.get("pipeline_results")
        if isinstance(pipeline_results, dict):
            lines.append("Pipeline outcomes:")
            for pipeline, pipeline_status in pipeline_results.items():
                lines.append(
                    f"  {_safe_diagnostic_text(pipeline)}: "
                    f"{_safe_diagnostic_text(pipeline_status)}"
                )
        assessments = result.get("offline_assessments")
        if isinstance(assessments, dict):
            for pipeline, assessment in assessments.items():
                if not isinstance(assessment, dict):
                    continue
                lines.append(
                    f"Offline assessment for {_safe_diagnostic_text(pipeline)}:"
                )
                for field in (
                    "offline_assessment_status",
                    "processing_stage",
                    "saved_responses_available",
                    "saved_responses_reused",
                    "provider_requests_previously_submitted",
                    "billing_uncertain_previous_requests",
                    "assessment_artifact_directory",
                ):
                    if field in assessment:
                        lines.append(
                            f"  {field.replace('_', ' ').title()}: "
                            f"{_safe_diagnostic_text(assessment[field])}"
                        )
        message = result.get("message")
        if message:
            lines.append(f"Details: {_safe_diagnostic_text(message)}")
        for copy_error in result.get("listening_copy_errors", []):
            lines.append(
                f"Listening-copy issue: {_safe_diagnostic_text(copy_error)}"
            )
        items = result.get("items")
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                if item.get("status") == "completed":
                    lines.extend((
                        "",
                        f"Successful recording: {_safe_diagnostic_text(item.get('asset_id', 'unknown'))}",
                        f"  Source kind: {_safe_diagnostic_text(item.get('source_kind', 'not recorded'))}",
                        "  Status: completed",
                    ))
                elif item.get("status") in {
                    "failed",
                    "needs_review",
                    "uncertain",
                    "blocked",
                    "cancelled",
                }:
                    lines.extend((
                        "",
                        f"Item: {_safe_diagnostic_text(item.get('asset_id', 'unknown'))}",
                        f"  Stage: {_safe_diagnostic_text(item.get('processing_stage', 'not recorded'))}",
                        f"  Status: {_safe_diagnostic_text(item.get('status'))}",
                        f"  Failure: {_safe_diagnostic_text(item.get('error', 'No failure detail was recorded.'))}",
                    ))
                else:
                    continue
                for field, label in (
                    ("duration_diagnostics", "Duration measurements"),
                    ("source_diagnostics", "Provider diagnostics"),
                ):
                    details = item.get(field)
                    if not isinstance(details, dict):
                        continue
                    lines.append(f"  {label}:")
                    for key, value in details.items():
                        if key in {
                            "network_or_api_error_details",
                            "technical_rejection_details",
                        } and isinstance(value, list):
                            detail_label = (
                                "Provider error"
                                if key == "network_or_api_error_details"
                                else "Technical rejection"
                            )
                            for detail in value:
                                lines.append(
                                    f"    {detail_label}: "
                                    f"{_safe_diagnostic_text(detail)}"
                                )
                        elif isinstance(value, (str, int, float, bool)):
                            lines.append(
                                f"    {key.replace('_', ' ')}: "
                                f"{_safe_diagnostic_text(value)}"
                            )
    if error is not None:
        lines.extend((
            "",
            f"Exception: {type(error).__name__}",
            f"Failure: {_safe_diagnostic_text(_sanitized_local_error(error))}",
        ))
        traceback_frames = []
        current = error.__traceback__
        while current is not None:
            code = current.tb_frame.f_code
            traceback_frames.append(
                f"{Path(code.co_filename).name}:{current.tb_lineno} in {code.co_name}"
            )
            current = current.tb_next
        if traceback_frames:
            lines.append("Failure location:")
            lines.extend(f"  {frame}" for frame in traceback_frames[-8:])
        diagnostics = getattr(error, "diagnostics", None)
        if isinstance(diagnostics, dict):
            lines.append("Technical diagnostics:")
            for key, value in diagnostics.items():
                lines.append(
                    f"  {key.replace('_', ' ')}: {_safe_diagnostic_text(value)}"
                )
    if (
        isinstance(result, dict)
        and result.get("adventure_status") in {"incomplete", "failed"}
    ):
        next_action = (
            "The offline assessment completed, but the adventure is "
            f"{result['adventure_status']}. No provider requests were made. "
            "Review the pipeline outcome, saved-response reuse count, processing "
            "stage, and assessment artifact above. Keep the original run intact; "
            "do not authorize a new paid request until its remaining work and "
            "existing request ceiling have been reviewed."
        )
    elif status in {"failed", "completed_with_errors", "uncertain"}:
        next_action = (
            "Review the failed stage and saved job details. Resume or recover the "
            "existing item where available; authorize a new paid request only when "
            "you intend to pay for another generation."
        )
    elif status == "cancelled":
        next_action = (
            "The operation stopped cleanly. Existing assets and the preparation "
            "journal were retained; resume the existing job if you want to continue."
        )
    elif status == "awaiting_approval":
        next_action = (
            "Review the remaining optional items. No additional paid request will "
            "run without a separate approval."
        )
    else:
        next_action = "No recovery action is currently required."
    lines.extend(("", f"Recommended next action: {next_action}", ""))
    try:
        report_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(report_directory, 0o700)
        temporary_path = report_path.with_name(report_path.name + ".tmp")
        with temporary_path.open("w", encoding="utf-8", newline="\n") as report:
            report.write("\n".join(lines))
            report.flush()
            os.fsync(report.fileno())
        os.replace(temporary_path, report_path)
    except OSError as report_error:
        print(
            "DIAGNOSTIC REPORT COULD NOT BE SAVED at "
            f"{report_path}: {_sanitized_local_error(report_error)}",
            file=sys.stderr,
        )
        return None
    print(f"\nDIAGNOSTIC REPORT: {report_path}")
    print(f"Results folder: {results_root}")
    return report_path


def _open_results_folder(results_root):
    results_root = Path(results_root).resolve()
    if os.name == "nt":
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            raise ComparativeTestError("Windows could not open the results folder.")
        startfile(os.fspath(results_root))
    else:
        command = ["open"] if sys.platform == "darwin" else ["xdg-open"]
        try:
            subprocess.Popen([*command, os.fspath(results_root)])
        except OSError as error:
            raise ComparativeTestError(
                "The results folder could not be opened; use this location: "
                f"{results_root} ({_sanitized_local_error(error)})"
            ) from error


def _theme_code_for_id(theme_id):
    for dial_code, registered_id in creative_resources.THEME_ID_BY_DIAL_CODE.items():
        if registered_id == theme_id:
            return dial_code
    raise ComparativeTestError("The selected theme is not selectable.")


def _available_asset_revisions(library):
    return [
        {
            "asset_id": asset["id"],
            "revision": asset["revision"],
            "metadata_revision": asset["metadata_revision"],
            "category": asset["category"],
        }
        for asset in library.list_assets(include_disabled=False)
        if asset.get("enabled") is True
    ]


def _asset_catalogue_revision(library):
    entries = _available_asset_revisions(library)
    encoded = json.dumps(
        entries, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return {
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "available_asset_count": len(entries),
        "assets": entries,
    }


def _freeze_audio_library(library, run_directory):
    resources_directory = run_directory / "resources"
    snapshot_root = resources_directory / "audio-library"
    bundle_path = resources_directory / "audio-library-snapshot.zip"
    snapshot = audio_library.AudioLibrary(
        snapshot_root,
        soft_limit_bytes=library.soft_limit_bytes,
        low_space_min_bytes=0,
        max_upload_bytes=library.max_upload_bytes,
        max_duration_seconds=library.max_duration_seconds,
        ffmpeg_path=library.ffmpeg_path,
        ffprobe_path=library.ffprobe_path,
        seed=False,
    )
    try:
        audio_library.export_audio_library_bundle(library, bundle_path)
        audio_library.import_audio_library_bundle(
            snapshot,
            bundle_path,
            allow_legacy_owner_ids=True,
        )
    finally:
        try:
            bundle_path.unlink()
        except FileNotFoundError:
            pass
    return snapshot


def load_private_profile(path=None):
    if not path:
        return None
    path = Path(path).expanduser()
    try:
        if path.stat().st_size > engine.PRIVATE_PROFILE_MAX_BYTES:
            raise ComparativeTestError("The selected private profile is too large.")
        return engine.validate_private_profile(_read_json(path))
    except ComparativeTestError:
        raise
    except (OSError, TypeError, ValueError) as error:
        raise ComparativeTestError(
            "The selected private profile is invalid or unreadable."
        ) from error


def _creative_context(theme_code, interpretation_id, private_profile):
    theme_id = creative_resources.resolve_theme_id(theme_code)
    if theme_id == creative_resources.RANDOM_SURPRISE_ID:
        candidates = creative_resources.random_theme_candidates(
            engine.THEMES.keys()
        )
        if not candidates:
            raise ComparativeTestError("Random Surprise has no selectable themes.")
        theme_code = random.SystemRandom().choice(candidates)
        theme_id = creative_resources.resolve_theme_id(theme_code)
    if theme_id not in creative_resources.THEME_PROFILES:
        raise ComparativeTestError("The selected theme is not selectable.")
    if interpretation_id is not None:
        variants = creative_resources.THEME_PROFILES[theme_id]["variants"]
        if interpretation_id not in {
            variant["interpretation_id"] for variant in variants
        }:
            raise ComparativeTestError(
                "The selected interpretation is not available for this theme."
            )
    private_ids = engine._private_profile_character_ids(
        private_profile or engine.DEFAULT_PRIVATE_PROFILE
    )
    selected_variant = (
        next(
            variant for variant in creative_resources.THEME_PROFILES[theme_id][
                "variants"
            ]
            if variant["interpretation_id"] == interpretation_id
        )
        if interpretation_id is not None
        else creative_resources.select_theme_variant(theme_code)
    )
    villain = engine.choose_villain(
        engine.THEMES[theme_code],
        theme_code,
        recent_history=[],
        interpretation_id=selected_variant["interpretation_id"],
    )
    context = creative_resources.select_theme_context(
        theme_code,
        villain_name=villain["name"],
        interpretation_id=selected_variant["interpretation_id"],
        available_private_character_ids=private_ids,
    )
    context["selected_antagonist"] = copy.deepcopy(villain)
    return theme_code, context


def _creative_selection_record(context):
    selection = creative_resources.selection_metadata(context)
    antagonist = context.get("selected_antagonist")
    if isinstance(antagonist, dict) and isinstance(antagonist.get("name"), str):
        selection["selected_antagonist_name"] = antagonist["name"]
    return selection


def creative_context_from_selection(selection):
    if not isinstance(selection, dict):
        raise ComparativeTestError("The saved creative selection is invalid.")
    theme_id = selection.get("theme_id")
    profile = creative_resources.THEME_PROFILES.get(theme_id)
    if not isinstance(profile, dict):
        raise ComparativeTestError("The saved theme selection is unavailable.")
    variant = next(
        (
            item for item in profile["variants"]
            if item["interpretation_id"] == selection.get("interpretation_id")
        ),
        None,
    )
    character_ids = selection.get("character_ids")
    if (
        not isinstance(variant, dict)
        or not isinstance(character_ids, list)
        or not character_ids
        or len(character_ids) != len(set(character_ids))
        or any(character_id not in profile["character_ids"]
               for character_id in character_ids)
        or not set(variant["required_character_ids"]).issubset(character_ids)
    ):
        raise ComparativeTestError("The saved creative selection is invalid.")
    context = {
        "creative_bible_version": creative_resources.CREATIVE_BIBLE_VERSION,
        "schema_version": creative_resources.CREATIVE_BIBLE_SCHEMA_VERSION,
        "theme_id": theme_id,
        "dial_code": profile["dial_code"],
        "display_name": profile["display_name"],
        "interpretation_id": variant["interpretation_id"],
        "continuity_id": variant["continuity_id"],
        "selected_variant": copy.deepcopy(variant),
        "character_ids": list(character_ids),
        "characters": [
            copy.deepcopy(creative_resources.CHARACTER_PROFILES[character_id])
            for character_id in character_ids
        ],
    }
    antagonist_name = selection.get("selected_antagonist_name")
    try:
        context["selected_antagonist"] = engine.choose_villain(
            engine.THEMES[profile["dial_code"]],
            profile["dial_code"],
            recent_history=[],
            interpretation_id=variant["interpretation_id"],
            selected_name=antagonist_name,
        )
    except (KeyError, TypeError, ValueError):
        raise ComparativeTestError(
            "The saved creative selection is invalid."
        ) from None
    return context


def comparison_plan(
    theme_code,
    difficulty,
    pipelines=("production", "modular_experimental"),
    request_policy="strict",
):
    if theme_code == "50":
        theme_name = "Random Surprise (one theme selected before the pair)"
    else:
        theme_name = engine.THEMES.get(theme_code, {}).get("name")
    if not theme_name:
        raise ComparativeTestError("The selected theme code is invalid.")
    if type(difficulty) is not int or difficulty not in engine.DIFFICULTY_PROFILES:
        raise ComparativeTestError("Select an adventure difficulty from 1 to 5.")
    if not pipelines or any(pipeline not in PIPELINE_BUDGETS for pipeline in pipelines):
        raise ComparativeTestError("The selected pipeline set is invalid.")
    if request_policy not in REQUEST_POLICIES:
        raise ComparativeTestError("The selected request policy is invalid.")
    budgets = (
        PIPELINE_BUDGETS
        if request_policy == "strict"
        else PIPELINE_RECOVERY_BUDGETS
    )
    requests = sum(budgets[pipeline] for pipeline in pipelines)
    output_tokens = requests * engine.GEMINI_TEXT_CONFIG.max_output_tokens
    pricing_current = _pricing_is_current(TEXT_PRICING)
    output_token_cost = (
        round(
            output_tokens
            * TEXT_PRICING["output_usd_per_million_tokens"]
            / 1_000_000,
            4,
        )
        if pricing_current
        else None
    )
    return {
        "theme": theme_name,
        "difficulty": difficulty,
        "pipelines": list(pipelines),
        "request_policy": request_policy,
        "planned_generation_actions": [
            {
                "pipeline": pipeline,
                "maximum_text_requests": budgets[pipeline],
                "transient_retry_attempts_per_failure": 1,
                "uncertain_attempt_retries": 0,
                "recovery_requests_allowed": (
                    budgets[pipeline] - PIPELINE_BUDGETS[pipeline]
                ),
            }
            for pipeline in pipelines
        ],
        "expected_text_requests": requests,
        "maximum_authorized_text_requests": requests,
        "model": engine.GEMINI_TEXT_CONFIG.model,
        "thinking_level": engine.GEMINI_TEXT_CONFIG.thinking_level,
        "max_output_tokens_per_request": engine.GEMINI_TEXT_CONFIG.max_output_tokens,
        "maximum_output_token_exposure_usd": output_token_cost,
        "pricing_current": pricing_current,
        "input_token_estimate_usd": None,
        "estimated_total_cost_usd": None,
        "pricing": TEXT_PRICING,
        "cost_note": (
            "The output-token figure is a list-price exposure estimate using the "
            "configured per-request output-token limit. Prompt/input cost is "
            "variable and is not included; it is measured from provider usage "
            "metadata after a response. This request ceiling is not an exact "
            "provider-billing cap. Tax, account tier, free-tier eligibility, and "
            "other project use are not controlled by this tool. Reverify rates "
            "after the pricing validity date."
        ),
        "transient_retry_attempts_per_failure": 1,
        "uncertain_attempt_retries": 0,
        "tts_requests": 0,
        "telephone_or_home_assistant_actions": 0,
    }


def _redact_private_names(value, profile):
    names = []
    if not isinstance(profile, dict):
        return copy.deepcopy(value)
    home = profile.get("home", {})
    if isinstance(home, dict) and isinstance(home.get("name"), str):
        names.append(home["name"])
    for field in ("residents", "cats"):
        entries = profile.get(field, [])
        if isinstance(entries, list):
            names.extend(
                item["name"] for item in entries
                if isinstance(item, dict) and isinstance(item.get("name"), str)
            )
    patterns = [
        re.compile(re.escape(name), re.IGNORECASE)
        for name in sorted(set(names), key=len, reverse=True)
        if name.strip()
    ]

    def redact(item):
        if isinstance(item, str):
            for pattern in patterns:
                item = pattern.sub(PRIVATE_MARKER, item)
            return item
        if isinstance(item, list):
            return [redact(child) for child in item]
        if isinstance(item, dict):
            return {key: redact(child) for key, child in item.items()}
        return copy.deepcopy(item)

    return redact(value)


def _public_player_clues(stage, include_success_transition=False):
    clues = {
        "dialogue_turns": [
            {"speaker": turn.get("speaker"), "text": turn.get("text")}
            for turn in engine._stage_dialogue_turns(stage)
            if isinstance(turn, dict)
        ],
        "recap": stage.get("recap", "") if isinstance(stage.get("recap"), str) else "",
    }
    if include_success_transition:
        clues["success_transition_dialogue"] = [
            {"speaker": turn.get("speaker"), "text": turn.get("text")}
            for turn in stage.get("success_transition", [])
            if isinstance(turn, dict)
        ]
    specification = stage.get("sound_puzzle") or stage.get(
        "countable_audio_clue"
    )
    if isinstance(specification, dict):
        try:
            clues["listening_evidence"] = audio_puzzles.answer_blind_sequence_summary(
                {"groups": specification.get("groups")},
                asset_description=stage.get("audio_evidence_description"),
                spoken_recovery=specification.get("spoken_recovery"),
            )
        except audio_puzzles.SoundPuzzleError:
            clues["listening_evidence"] = {
                "scheduled": True,
                "sound_description": stage.get("audio_evidence_description"),
                "schedule_validity": "Could not be deterministically summarized.",
                "human_audibility": "Not independently verified.",
            }
    return clues


def build_answer_blind_export(case, theme_id, difficulty, label, profile=None):
    stages = case.get("stages", []) if isinstance(case, dict) else []
    exported_stages = []
    for stage_index, stage in enumerate(stages, start=1):
        evidence = [
            {
                "stage": earlier_index,
                "player_available_evidence": _public_player_clues(
                    earlier,
                    include_success_transition=earlier_index < stage_index,
                ),
            }
            for earlier_index, earlier in enumerate(stages[:stage_index], start=1)
        ]
        exported_stages.append({
            "stage": stage_index,
            "intended_difficulty": difficulty,
            "player_available_evidence": evidence,
        })
    output = {
        "export_kind": "answer_blind_independent_puzzle_review",
        "pipeline_label": label,
        "theme_id": theme_id,
        "intended_difficulty": difficulty,
        "telephone_conventions": [
            "Derive and submit a four-digit dial code when prompted.",
            "Treat leading zeroes as significant.",
            "Use only dialogue, recoverable earlier evidence, and the listed "
            "scheduled listening evidence available by that stage.",
        ],
        "stages": exported_stages,
        "hints_file": "SPOILERS/HINTS-OPEN-AFTER-FIRST-SOLVE.json",
        "solution_file": "SPOILERS/SPOILERS-answers-and-proofs.json",
        "review_instruction": (
            "Record an independent answer and proof before opening the separate "
            "solution file. Judge uniqueness, evidence sufficiency, fairness, "
            "difficulty, and hint progression. Do not treat generated validation "
            "as independent human confirmation."
        ),
    }
    return _redact_private_names(output, profile)


def build_answer_blind_markdown(export):
    """Render the portable blind JSON as a readable, individually shareable file."""
    lines = [
        "# Answer-blind puzzle review",
        "",
        f"- Blind comparison identifier: {export['pipeline_label']}",
        f"- Theme: {export['theme_id']}",
        f"- Intended difficulty: Level {export['intended_difficulty']}",
        "",
        "Use only evidence listed before each stage. Derive and record an answer "
        "and proof before consulting separately labelled hints or solutions.",
        "",
        "Telephone conventions: " + " ".join(export["telephone_conventions"]),
        "",
    ]
    for stage in export["stages"]:
        lines.extend((
            f"## Stage {stage['stage']} (Level {stage['intended_difficulty']})",
            "",
        ))
        for item in stage["player_available_evidence"]:
            clues = item["player_available_evidence"]
            lines.append(f"### Evidence available from stage {item['stage']}")
            if clues.get("dialogue_turns"):
                lines.append("")
                for turn in clues["dialogue_turns"]:
                    lines.append(f"- **{turn.get('speaker', 'Caller')}:** {turn.get('text', '')}")
            if clues.get("recap"):
                lines.extend(("", f"**Recoverable recap:** {clues['recap']}"))
            for turn in clues.get("success_transition_dialogue", []):
                lines.append(
                    f"- **Success transition — {turn.get('speaker', 'Caller')}:** "
                    f"{turn.get('text', '')}"
                )
            listening = clues.get("listening_evidence")
            if isinstance(listening, dict):
                lines.extend((
                    "",
                    "**Scheduled listening evidence:**",
                    f"- Sound type: {listening.get('sound_type') or listening.get('sound_description')}",
                    f"- Audible groups, in order: {listening.get('audible_group_counts')}",
                    f"- Pauses: {listening.get('event_gap_seconds')} seconds between events; "
                    f"{listening.get('group_gap_seconds')} seconds between groups.",
                    f"- {listening.get('text_review_limit', 'Human audibility has not been independently verified.')}",
                    "",
                ))
        lines.append("")
    lines.extend((
        "## Reviewer notes",
        "",
        "Check uniqueness, evidence sufficiency, exact zero placement, AM/PM and "
        "time-format assumptions, difficulty, and hint progression. Textual sound "
        "counts establish logical evidence only; they do not prove listening "
        "difficulty or audibility.",
        "",
        "Do not open solution or hint files until independent solves are recorded.",
        "",
    ))
    return "\n".join(lines)


def _redact_private_profile_values(value, profile):
    """Redact exact owner-profile values before making portable review files."""
    excluded = {"profile_id", "schema_version", "status", "voice", "style"}
    private_values = set()

    def collect(item, key=""):
        if isinstance(item, dict):
            for child_key, child in item.items():
                collect(child, child_key)
        elif isinstance(item, list):
            for child in item:
                collect(child, key)
        elif isinstance(item, str) and key not in excluded:
            if item.strip() and (key == "name" or len(item.strip()) >= 4):
                private_values.add(item.strip())

    if isinstance(profile, dict):
        collect(profile)
    if not private_values:
        return copy.deepcopy(value)
    patterns = [
        re.compile(re.escape(item), re.IGNORECASE)
        for item in sorted(private_values, key=len, reverse=True)
    ]

    def redact(item):
        if isinstance(item, str):
            for pattern in patterns:
                item = pattern.sub(PRIVATE_MARKER, item)
            return item
        if isinstance(item, list):
            return [redact(child) for child in item]
        if isinstance(item, dict):
            return {key: redact(child) for key, child in item.items()}
        return copy.deepcopy(item)

    return redact(value)


def recommended_listening_shortlist(case):
    """Return a short, prioritized listening plan without synthesizing audio."""
    candidates = representative_scene_candidates(case)
    if not candidates:
        return []
    ranked = []
    for scene in candidates:
        duration = scene.get("estimated_duration_seconds", 0)
        purposes = scene.get("suggested_purposes", [])
        score = (
            4 * bool(scene.get("listening_puzzle"))
            + 2 * bool(scene.get("audio_cue_count"))
            + 2 * (len(scene.get("speakers", [])) >= 2)
            + 2 * any("character interaction" in item.lower() for item in purposes)
            + 1 * any("resolution" in item.lower() for item in purposes)
        )
        ranked.append((score, duration, scene))
    ranked.sort(
        key=lambda item: (
            item[1] > 150,
            -item[0],
            item[1],
            item[2]["scene_id"],
        )
    )
    selected = []
    for score, duration, scene in ranked:
        if len(selected) >= 3:
            break
        if scene["scene_id"] in {item["scene_id"] for item in selected}:
            continue
        priority = "core" if not selected else "optional"
        selected.append({
            "scene_id": scene["scene_id"],
            "priority": priority,
            "estimated_spoken_duration_seconds": duration,
            "estimated_audio_cue_count": scene.get("audio_cue_count", 0),
            "listening_puzzle": bool(scene.get("listening_puzzle")),
            "suggested_purposes": scene.get("suggested_purposes", []),
            "why_selected": (
                "Representative scene selected for a short first listen; "
                "subjective quality still requires owner listening."
                if priority == "core"
                else (
                    "Optional follow-up only if the core scene does not cover "
                    "this story or audio feature."
                )
            ),
        })
    return selected


def export_android_review_packages(run_directory, private_profile=None):
    """Create three separate portable packages for each available blind case."""
    run_directory = Path(run_directory)
    manifest = _read_json(run_directory / "run-manifest.json")
    if manifest.get("personalisation_selected") and private_profile is None:
        raise ComparativeTestError(
            "This comparison used a private profile. Select the same local "
            "profile before creating portable review packages, so its household "
            "details can be excluded."
        )
    labels = manifest.get("blind_labels", {})
    package_root = run_directory / "ANDROID-REVIEW-PACKAGES"
    package_root.mkdir(mode=0o700, exist_ok=True)
    exported = []
    for label in sorted(labels):
        pipeline = labels[label]
        pipeline_directory = run_directory / "pipelines" / pipeline
        artifact_directory = pipeline_directory
        assessment_reference = (
            manifest.get("offline_assessments", {})
            .get(pipeline, {})
            .get("assessment_artifact_directory")
        )
        if isinstance(assessment_reference, str):
            candidate = (
                run_directory.parent.parent / assessment_reference
            ).resolve()
            try:
                candidate.relative_to(run_directory.parent.parent.resolve())
            except ValueError:
                candidate = pipeline_directory
            if candidate.is_dir():
                artifact_directory = candidate
        state_path = artifact_directory / ".runtime" / "case_state.json"
        if not state_path.is_file():
            state_path = artifact_directory / ".replay-runtime" / "case_state.json"
        if not state_path.is_file():
            continue
        state = _read_json(state_path)
        case = state.get("case")
        if not isinstance(case, dict):
            continue
        blind_directory = run_directory / "BLIND" / label.replace(" ", "-")
        blind_path = blind_directory / "PLAYER-AVAILABLE-PUZZLE-EVIDENCE.json"
        scorecard_path = blind_directory / "SCORECARD.json"
        summary_path = blind_directory / "OWNER-SPOILER-FREE-SUMMARY.json"
        if not all(path.is_file() for path in (blind_path, scorecard_path, summary_path)):
            continue
        blind = _read_json(blind_path)
        scorecard = _read_json(scorecard_path)
        summary = _read_json(summary_path)
        shortlist = recommended_listening_shortlist(case)
        editorial = _redact_private_profile_values(
            build_editorial_export(
                case,
                _read_json(artifact_directory / "report.json"),
                manifest.get("creative_selection", {}),
                profile=private_profile,
            ),
            private_profile,
        )
        solution_path = (
            artifact_directory
            / "SPOILERS"
            / "SPOILERS-answers-and-proofs.json"
        )
        hints_path = (
            artifact_directory
            / "SPOILERS"
            / "HINTS-OPEN-AFTER-FIRST-SOLVE.json"
        )
        if not solution_path.is_file() or not hints_path.is_file():
            continue
        case_directory = package_root / label.replace(" ", "-")
        listening_directory = case_directory / "OWNER-LISTENING"
        answer_directory = case_directory / "ANSWER-BLIND"
        editorial_directory = case_directory / "EDITORIAL-SPOILERS"
        for directory in (listening_directory, answer_directory, editorial_directory):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)

        _write_json(
            listening_directory / "SPOILER-FREE-SUMMARY.json",
            _redact_private_profile_values(summary, private_profile),
        )
        _write_json(
            listening_directory / "AUDIO-LISTENING-SCORECARD.json",
            build_audio_listening_scorecard(),
        )
        (listening_directory / "AUDIO-LISTENING-SCORECARD.md").write_text(
            build_audio_listening_scorecard_markdown(),
            encoding="utf-8",
        )
        _write_json(listening_directory / "RECOMMENDED-LISTENING-SHORTLIST.json", shortlist)
        listening_lines = [
            "# Owner listening pack",
            "",
            "Start with the core scene only; optional scenes are listed if more "
            "listening is useful. Record subjective observations on the scorecard.",
            "Telephone-quality mixed WAV is the default. Speech-only is included "
            "when available. Listening does not verify physical telephone playback.",
            "",
            "## Recommended scenes",
            "",
        ]
        for item in shortlist:
            listening_lines.append(
                f"- {item['scene_id']} ({item['priority']}, about "
                f"{item['estimated_spoken_duration_seconds']} seconds): "
                + ", ".join(item["suggested_purposes"])
            )
            if item["priority"] != "core":
                listening_lines.append(
                    "  - Optional only; not included in the default audio pack."
                )
                continue
            audio_directory = (
                pipeline_directory / "AUDIO" / item["scene_id"]
            )
            attempts = sorted(
                path for path in audio_directory.glob("attempt-*")
                if (path / "audio-report.json").is_file()
                and _read_json(path / "audio-report.json").get("status") == "passed"
            )
            if not attempts:
                listening_lines.append("  - Not synthesized; select it later only if wanted.")
                continue
            attempt = attempts[0]
            audio_report = _read_json(attempt / "audio-report.json")
            for key, filename in (
                ("telephone_mixed", f"{item['scene_id']}-telephone-mixed.wav"),
                ("telephone_speech_only", f"{item['scene_id']}-telephone-speech-only.wav"),
            ):
                output = audio_report.get("output_files", {}).get(key, {})
                source_file = attempt / output.get("filename", "")
                if output.get("filename") and source_file.is_file():
                    shutil.copyfile(source_file, listening_directory / filename)
                    listening_lines.append(f"  - {filename}")
            if item.get("listening_puzzle"):
                listening_lines.append(
                    "  - Includes a listening puzzle; the blind package describes "
                    "scheduled sound evidence."
                )
        (listening_directory / "README.md").write_text(
            "\n".join(listening_lines) + "\n", encoding="utf-8"
        )

        blind_json = _redact_private_profile_values(blind, private_profile)
        _write_json(
            answer_directory / "PLAYER-AVAILABLE-PUZZLE-EVIDENCE.json",
            blind_json,
        )
        (answer_directory / "PLAYER-AVAILABLE-PUZZLE-EVIDENCE.md").write_text(
            build_answer_blind_markdown(blind_json), encoding="utf-8"
        )
        _write_json(answer_directory / "SCORECARD.json", scorecard)
        _write_json(
            answer_directory / "SPOILER-FREE-SUMMARY.json",
            _redact_private_profile_values(summary, private_profile),
        )
        (answer_directory / "README.md").write_text(
            "# Answer-blind review pack\n\n"
            "Upload `PLAYER-AVAILABLE-PUZZLE-EVIDENCE.md` and "
            "`SCORECARD.json` to ChatGPT first. The JSON file is the same "
            "evidence in portable structured form. Do not include any editorial "
            "spoiler package until independent answers and proofs are recorded.\n",
            encoding="utf-8",
        )

        _write_json(editorial_directory / "COMPLETE-EDITORIAL-REVIEW.json", editorial)
        _write_json(
            editorial_directory / "SPOILERS-ANSWERS-AND-PROOFS.json",
            _redact_private_profile_values(_read_json(solution_path), private_profile),
        )
        _write_json(
            editorial_directory / "PROGRESSIVE-HINTS.json",
            _redact_private_profile_values(_read_json(hints_path), private_profile),
        )
        _write_json(editorial_directory / "COMPARISON-SUMMARY.json", {
            "case_identifier": label,
            "theme": manifest.get("theme_name"),
            "difficulty": manifest.get("difficulty"),
            "creative_selection": manifest.get("creative_selection"),
            "audio_catalogue_sha256": manifest.get("audio_catalogue_sha256"),
            "validation_outcomes": editorial.get("validation_outcomes"),
            "note": (
                "This case identifier is blind. Do not map it to a generation "
                "pipeline until independent written review is complete."
            ),
        })
        (editorial_directory / "README-SPOILERS.md").write_text(
            "# SPOILERS — complete editorial review\n\n"
            "Contains the complete adventure, intended answers and proofs, "
            "progressive hints, theme and character references, audio direction, "
            "and validation outcomes. Keep this archive separate from the "
            "answer-blind review until independent solving is complete.\n",
            encoding="utf-8",
        )
        for archive_name, source_directory in (
            (f"{label.replace(' ', '-')}-OWNER-LISTENING.zip", listening_directory),
            (f"{label.replace(' ', '-')}-ANSWER-BLIND.zip", answer_directory),
            (f"{label.replace(' ', '-')}-EDITORIAL-SPOILERS.zip", editorial_directory),
        ):
            archive_path = package_root / archive_name
            with zipfile.ZipFile(
                archive_path, "w", compression=zipfile.ZIP_DEFLATED
            ) as archive:
                for source_file in sorted(source_directory.iterdir()):
                    if source_file.is_file():
                        archive.write(
                            source_file,
                            f"{source_directory.name}/{source_file.name}",
                        )
            exported.append(archive_path)
    return exported


def build_solution_export(case):
    return {
        "export_kind": "spoilers_answers_and_proofs",
        "stages": [
            {
                "stage": stage.get("stage"),
                "answer": stage.get("answer"),
                "solvability_proof": stage.get("solvability_proof"),
                "puzzle_style": stage.get("puzzle_style"),
                "reasoning_pattern": stage.get("reasoning_pattern"),
                "reasoning_mechanism": stage.get("reasoning_mechanism"),
                "earlier_clue_dependencies": stage.get(
                    "earlier_clue_dependencies"
                ),
                "sound_puzzle": stage.get("sound_puzzle"),
                "countable_audio_clue": stage.get("countable_audio_clue"),
            }
            for stage in case.get("stages", [])
            if isinstance(stage, dict)
        ],
    }


def build_hints_export(case):
    return {
        "export_kind": "spoilers_progressive_hints",
        "stages": [
            {"stage": stage.get("stage"), "hints": stage.get("hints", [])}
            for stage in case.get("stages", [])
            if isinstance(stage, dict)
        ],
    }


def _editorial_references(selection):
    theme = creative_resources.THEME_PROFILES[selection["theme_id"]]
    return {
        "creative_bible_version": creative_resources.CREATIVE_BIBLE_VERSION,
        "theme_profile": {
            key: copy.deepcopy(theme.get(key))
            for key in (
                "theme_id",
                "display_name",
                "primary_influences",
                "secondary_influences",
                "preferred_historical_periods",
                "geographical_settings",
                "variants",
                "atmosphere",
                "dramatic_pacing",
                "humour_boundaries",
                "horror_boundaries",
                "explicit_exclusions",
                "character_continuity_rules",
                "sound_design",
            )
        },
        "selected_character_profiles": [
            copy.deepcopy(creative_resources.CHARACTER_PROFILES[character_id])
            for character_id in selection["character_ids"]
            if not creative_resources.CHARACTER_PROFILES[character_id][
                "voice_casting"
            ]["private_profile_required"]
        ],
        "private_profile_note": (
            "Private household profile data is not included in this reference."
        ),
    }


def build_editorial_export(case, report, selection, profile=None):
    return {
        "export_kind": "complete_spoiler_editorial_review",
        "warning": (
            "Contains complete story spoilers, intended answers, proofs, hints, "
            "endings, and validation information. Keep local."
        ),
        "case": copy.deepcopy(case),
        "authoritative_references": _editorial_references(selection),
        "validation_outcomes": {
            "deterministic_case_validation": report.get(
                "case_structure_validated"
            ),
            "pipeline_answer_blind_puzzle_review": report.get(
                "puzzle_review_passed"
            ),
            "pipeline_independent_editor": report.get("story_editor_passed"),
            "validation_failures": report.get("validation_failures", []),
            "generation_error_category": report.get("error_category"),
        },
        "quality_rubric": {
            "scores_require_human_review": True,
            "puzzle_correctness_is_mandatory": True,
            "weights_percent": dict(RUBRIC),
        },
        "private_personalisation": (
            "This private owner export may contain generated household details."
            if profile is not None
            else "No private household profile was selected."
        ),
    }


def build_review_scorecard(label):
    review_dimensions = (
        "Adult-appropriate difficulty",
        "Logical uniqueness",
        "Evidence sufficiency",
        "Natural clue integration",
        "Progressive hints",
        "Mechanism variety",
        "Story depth",
        "Character interaction",
        "Meaningful twists",
        "Narrative consistency",
        "Theme fidelity",
        "Character and interpretation fidelity",
        "Appropriate personalisation",
        "Distinct endings",
        "Appropriate sound direction",
    )
    rehearsal_regressions = (
        "Puzzles far too easy for adults",
        "Exact answer repeatedly stated",
        "Excessively explicit instructions",
        "Boring or shallow storytelling",
        "Insufficient character interaction",
        "Similar-sounding character voices",
        "Missing Christmas atmosphere",
        "Unnatural or inaccurate cat personalisation",
        "Repetitive administrative success announcements",
        "Poor technical fallback voice",
        "Potentially confusing recovery after a failed recording",
    )
    return {
        "pipeline_label": label,
        "scale": "1-5, with written evidence; leave unassessed items null.",
        "scores": [
            {"criterion": criterion, "weight_percent": weight, "score": None, "evidence": ""}
            for criterion, weight in RUBRIC
        ],
        "assessment_checklist": [
            {"criterion": criterion, "finding": "not_assessed", "evidence": ""}
            for criterion in review_dimensions
        ],
        "rehearsal_regression_assessment": {
            "authoritative_record": "DEVELOPMENT_BASELINE.md",
            "historical_cause_note": (
                "Assess observed outcomes. Do not treat suspected historical "
                "causes as confirmed facts."
            ),
            "criteria": [
                {"shortcoming": item, "finding": "not_assessed", "evidence": ""}
                for item in rehearsal_regressions
            ],
        },
        "validation_interpretation": {
            "deterministic_validation_is_not_editorial_acceptance": True,
            "pipeline_self_review_is_not_independent_confirmation": True,
            "puzzle_correctness_and_fair_solvability_are_mandatory": True,
        },
        "puzzle_correctness_gate": {
            "deterministic_validation_passed": None,
            "independent_reviewer_solved_each_stage": None,
            "unique_solution_and_sufficient_evidence": None,
            "mandatory_acceptance": True,
        },
        "overall_recommendation": None,
        "reviewer": "",
    }


def build_audio_listening_scorecard():
    return {
        "title": "Short owner audio listening scorecard",
        "instructions": (
            "Listen only to the core scene first. Around five minutes total per "
            "paired comparison is a target, not a required adventure duration. "
            "Use telephone-quality audio by default. Scores are subjective owner "
            "observations, not automatic acceptance."
        ),
        "scores": [
            {"criterion": criterion, "score_1_to_5": None, "notes": ""}
            for criterion in (
                "Character voices are distinct and recognizable",
                "Dialogue and interaction feel natural",
                "Accents, pronunciation, and speaking styles fit",
                "Emotional and dramatic moments work",
                "Music and sound effects suit the story",
                "Essential spoken clues are intelligible",
                "The listening puzzle is understandable (if present)",
                "I enjoyed listening and would continue playing",
            )
        ],
        "limitation": (
            "Bluetooth headphone playback of an 8 kHz file does not establish "
            "the acoustic experience of the physical rotary telephone."
        ),
    }


def build_audio_listening_scorecard_markdown():
    scorecard = build_audio_listening_scorecard()
    lines = [
        "# Short owner audio listening scorecard",
        "",
        scorecard["instructions"],
        "",
        "| Listening question | Score (1-5) | Notes |",
        "| --- | ---: | --- |",
    ]
    lines.extend(
        f"| {item['criterion']} |  |  |"
        for item in scorecard["scores"]
    )
    lines.extend(("", scorecard["limitation"], ""))
    return "\n".join(lines)


def _case_measurements(case, report):
    stages = case.get("stages", []) if isinstance(case, dict) else []
    words = sum(
        len(engine._stage_spoken_text(stage).split())
        for stage in stages if isinstance(stage, dict)
    )
    turn_count = sum(
        len(engine._stage_dialogue_turns(stage))
        for stage in stages if isinstance(stage, dict)
    )
    speakers = sorted({
        turn.get("speaker")
        for stage in stages if isinstance(stage, dict)
        for turn in engine._stage_dialogue_turns(stage)
        if isinstance(turn, dict) and isinstance(turn.get("speaker"), str)
    })
    cues = [
        cue
        for stage in stages if isinstance(stage, dict)
        for cue in (
            stage.get("audio_cue_snapshots")
            if isinstance(stage.get("audio_cue_snapshots"), list)
            else stage.get("audio_cues", [])
        )
        if isinstance(cue, dict)
    ]
    cue_types = sorted({
        cue.get("category") or cue.get("cue_id", "unspecified")
        for cue in cues
        if isinstance(cue.get("category") or cue.get("cue_id", "unspecified"), str)
    })
    return {
        "generation_pipeline": report.get("generation_path"),
        "theme_code": report.get("theme_code"),
        "difficulty": report.get("difficulty"),
        "model": report.get("model"),
        "total_generation_duration_seconds": report.get(
            "generation_duration_seconds"
        ),
        "provider_request_durations_seconds": report.get(
            "request_durations_seconds", []
        ),
        "request_purposes": report.get("request_purposes", []),
        "attempted_provider_requests": report.get("actual_request_count", 0),
        "successful_provider_requests": report.get(
            "successful_request_count", 0
        ),
        "failed_provider_requests": report.get("failed_request_count", 0),
        "input_tokens": report.get("token_usage", {}).get("prompt"),
        "output_tokens": report.get("token_usage", {}).get("candidate"),
        "reasoning_tokens": report.get("token_usage", {}).get("thoughts"),
        "estimated_text_cost_usd": report.get("estimated_text_cost_usd"),
        "validation_failures": report.get("validation_failures", []),
        "pipeline_review_passed": report.get("puzzle_review_passed"),
        "spoken_word_count": words,
        "dialogue_turn_count": turn_count,
        "speaking_characters": speakers,
        "puzzle_mechanisms": [
            {
                "stage": stage.get("stage"),
                "style": stage.get("puzzle_style"),
                "reasoning_pattern": stage.get("reasoning_pattern"),
            }
            for stage in stages if isinstance(stage, dict)
        ],
        "audio_cue_count": len(cues),
        "audio_cue_types": cue_types,
        "listening_puzzle_count": sum(
            bool(stage.get("sound_puzzle") or stage.get("countable_audio_clue"))
            for stage in stages if isinstance(stage, dict)
        ),
        "estimated_spoken_duration_seconds": round(words / 150 * 60, 1),
        "ordinary_return_call_latency_seconds": None,
        "return_call_note": (
            "No telephone call or Home Assistant callback was performed; "
            "generation duration is not return-call latency."
        ),
    }


def _owner_comparison_report(run_manifest, reports):
    lines = [
        "# Assignment 23 owner comparison report",
        "",
        "No pipeline is recommended from synthetic fixtures or self-review alone.",
        "Complete the independent scorecards and assess real audio and gameplay.",
        "",
        f"- Theme: {run_manifest['theme_name']}",
        f"- Difficulty: {run_manifest['difficulty']}",
        f"- Interpretation: {run_manifest['creative_selection']['interpretation_id']}",
        f"- Maximum authorized text requests: {run_manifest['maximum_authorized_text_requests']}",
        f"- Model: {run_manifest['model']}",
        f"- Text pricing verified: {TEXT_PRICING['verified_date']} (USD list price)",
        "",
        "| Blind label | Pipeline | Status | Requests attempted | Generation seconds | Estimated USD | Puzzle gate |",
        "| --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for label, pipeline in sorted(
        run_manifest["blind_labels"].items(), key=lambda item: item[0]
    ):
        report = reports.get(pipeline, {})
        lines.append(
            "| "
            + " | ".join(str(value) for value in (
                label,
                pipeline,
                report.get("status", "not run"),
                report.get("actual_request_count", 0),
                report.get("generation_duration_seconds", ""),
                report.get("estimated_text_cost_usd", ""),
                report.get("puzzle_review_passed", ""),
            ))
            + " |"
        )
    lines.extend((
        "",
        "Text cost is a token-based estimate, not the provider invoice. Missing usage",
        "metadata means cost is unknown. The application request ceiling does not",
        "guarantee an exact monetary billing cap.",
        "",
        "## Deterministic validation versus editorial judgement",
        "",
        "Structural and puzzle-quality validators are deterministic checks. The",
        "pipeline's own answer-blind review and editor are recorded separately, but",
        "they are not independent human acceptance. Fill out the blind scorecards;",
        "puzzle correctness and fair solvability are mandatory regardless of total score.",
        "",
        "## Weighted review rubric",
        "",
    ))
    lines.extend(
        f"- {criterion}: {weight}%"
        for criterion, weight in RUBRIC
    )
    return "\n".join(lines) + "\n"


def export_pipeline_artifacts(
    pipeline_directory,
    report,
    selection,
    label,
    private_profile=None,
):
    pipeline_directory = Path(pipeline_directory)
    runtime_state_paths = (
        pipeline_directory / ".runtime" / "case_state.json",
        pipeline_directory / ".replay-runtime" / "case_state.json",
    )
    state_path = next((path for path in runtime_state_paths if path.exists()), None)
    if state_path is None:
        return None
    state = _read_json(state_path)
    case = state.get("case")
    if not isinstance(case, dict):
        raise ComparativeTestError("The isolated generated case is invalid.")
    spoilers = pipeline_directory / "SPOILERS"
    spoilers.mkdir(parents=True, exist_ok=True)
    _write_json(spoilers / "OWNER-PRIVATE-COMPLETE-ADVENTURE.json", case)
    _write_json(
        spoilers / "SPOILERS-answers-and-proofs.json",
        build_solution_export(case),
    )
    _write_json(
        spoilers / "HINTS-OPEN-AFTER-FIRST-SOLVE.json",
        build_hints_export(case),
    )
    editorial = build_editorial_export(
        case, report, selection, profile=private_profile
    )
    _write_json(spoilers / "OWNER-PRIVATE-EDITORIAL-REVIEW.json", editorial)
    _write_json(
        spoilers / "REDACTED-EDITORIAL-REVIEW.json",
        _redact_private_names(editorial, private_profile),
    )
    _write_json(spoilers / f"BLIND-SCORECARD-{label.replace(' ', '-')}.json",
                build_review_scorecard(label))

    review_directory = pipeline_directory.parent.parent / "BLIND" / label.replace(" ", "-")
    review_directory.mkdir(parents=True, exist_ok=True)
    blind_export = build_answer_blind_export(
        case,
        selection["theme_id"],
        report["difficulty"],
        label,
        private_profile,
    )
    _write_json(review_directory / "PLAYER-AVAILABLE-PUZZLE-EVIDENCE.json",
                blind_export)
    _write_json(review_directory / "SCORECARD.json",
                build_review_scorecard(label))
    spoiler_free_summary = {
        "pipeline_label": label,
        "theme": report["creative_selection"]["theme_id"],
        "difficulty": report["difficulty"],
        "stage_count": len(case.get("stages", [])),
        "spoiler_free_summary": case.get("case_summary", ""),
        "personalisation_profile_selected": report.get(
            "personalisation_profile_selected", False
        ),
        "review_files": [
            "PLAYER-AVAILABLE-PUZZLE-EVIDENCE.json",
            "SCORECARD.json",
        ],
        "spoilers_are_separate": True,
    }
    _write_json(
        review_directory / "OWNER-SPOILER-FREE-SUMMARY.json",
        _redact_private_names(spoiler_free_summary, private_profile),
    )
    return state


def _new_run_id():
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    return f"a23-{stamp}-{uuid.uuid4().hex[:6]}"


def run_comparison(
    *,
    theme_code,
    difficulty,
    pipelines,
    api_key,
    results_root,
    library,
    interpretation_id=None,
    private_profile=None,
    confirmation=None,
    continue_after_failure=None,
    run_id=None,
    requested_theme_code=None,
    progress_callback=None,
    creative_context=None,
    request_policy="strict",
):
    if confirmation != "RUN":
        raise PermissionError("Explicit RUN confirmation is required.")
    if not isinstance(api_key, str) or not api_key.strip():
        raise ComparativeTestError("A Gemini API key is required.")
    pipelines = tuple(pipelines)
    if not pipelines or any(pipeline not in PIPELINE_BUDGETS for pipeline in pipelines):
        raise ComparativeTestError("Select production, modular, or both pipelines.")
    if len(set(pipelines)) != len(pipelines):
        raise ComparativeTestError("The pipeline list contains duplicates.")
    if progress_callback is not None and not callable(progress_callback):
        raise ComparativeTestError("Progress callback must be callable.")
    if request_policy not in REQUEST_POLICIES:
        raise ComparativeTestError("Select the strict or recovery-enabled request policy.")
    if creative_context is None:
        resolved_theme_code, context = _creative_context(
            theme_code, interpretation_id, private_profile
        )
    else:
        if not isinstance(creative_context, dict):
            raise ComparativeTestError(
                "The approved creative selection is invalid."
            )
        resolved_theme_code = creative_context.get("dial_code")
        requested_theme_id = creative_resources.resolve_theme_id(theme_code)
        if (
            not isinstance(resolved_theme_code, str)
            or (
                str(theme_code) != resolved_theme_code
                and requested_theme_id != creative_resources.RANDOM_SURPRISE_ID
            )
        ):
            raise ComparativeTestError(
                "The approved creative selection does not match the selected theme."
            )
        try:
            context = engine._validate_comparison_creative_context(
                resolved_theme_code, creative_context
            )
        except ValueError as error:
            raise ComparativeTestError(
                "The approved creative selection is invalid."
            ) from error
        selected_interpretation = context["selected_variant"]["interpretation_id"]
        if (
            interpretation_id is not None
            and interpretation_id != selected_interpretation
        ):
            raise ComparativeTestError(
                "The approved creative selection does not match the selected interpretation."
            )
        available_private_ids = engine._private_profile_character_ids(
            private_profile or engine.DEFAULT_PRIVATE_PROFILE
        )
        if any(
            character["voice_casting"]["private_profile_required"]
            and character["character_id"] not in available_private_ids
            for character in context["characters"]
        ):
            raise ComparativeTestError(
                "The approved creative selection requires a different private profile."
            )
    theme_id = context["theme_id"]
    plan = comparison_plan(
        resolved_theme_code, difficulty, pipelines, request_policy=request_policy
    )
    results_root = Path(results_root).expanduser().resolve()
    run_id = run_id or _new_run_id()
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", run_id):
        raise ComparativeTestError("The comparison identifier is invalid.")
    run_directory = results_root / "comparisons" / run_id
    try:
        run_directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError as error:
        raise ComparativeTestError(
            "That comparison already exists. Reopen or resume it; do not regenerate it."
        ) from error
    if os.name == "posix":
        os.chmod(run_directory, 0o700)

    execution_order = list(pipelines)
    if len(execution_order) == 2:
        random.SystemRandom().shuffle(execution_order)
    labels = {
        f"Case {chr(ord('A') + index)}": pipeline
        for index, pipeline in enumerate(execution_order)
    }
    reverse_labels = {pipeline: label for label, pipeline in labels.items()}
    selection = _creative_selection_record(context)
    catalogue = _asset_catalogue_revision(library)
    _write_json(run_directory / "audio-catalogue-revisions.json", catalogue)
    frozen_library = _freeze_audio_library(library, run_directory)
    frozen_catalogue = _asset_catalogue_revision(frozen_library)
    if frozen_catalogue != catalogue:
        raise ComparativeTestError(
            "The audio catalogue changed while the comparison snapshot was being "
            "created. No provider request was made; review the library and start "
            "a new comparison."
        )
    audio_root = Path(frozen_library.root)
    try:
        audio_root_relative = Path(
            os.path.relpath(audio_root, results_root)
        ).as_posix()
    except ValueError as error:
        raise ComparativeTestError(
            "The saved audio library is on a different drive and cannot be "
            "referenced from this results folder."
        ) from error

    run_manifest = {
        "schema_version": 1,
        "run_id": run_id,
        "status": "authorized",
        "theme_name": creative_resources.THEME_PROFILES[theme_id]["display_name"],
        "requested_theme_code": requested_theme_code or theme_code,
        "resolved_theme_code": resolved_theme_code,
        "difficulty": difficulty,
        "request_policy": request_policy,
        "creative_selection": selection,
        "personalisation_selected": private_profile is not None,
        "audio_catalogue_sha256": catalogue["sha256"],
        "audio_catalogue_asset_count": catalogue["available_asset_count"],
        "audio_library_relative_path": audio_root_relative,
        "pipelines": list(pipelines),
        "execution_order": execution_order,
        "blind_labels": labels,
        "model": engine.GEMINI_TEXT_CONFIG.model,
        "thinking_level": engine.GEMINI_TEXT_CONFIG.thinking_level,
        "planned_generation_actions": plan["planned_generation_actions"],
        "expected_text_requests": plan["expected_text_requests"],
        "maximum_authorized_text_requests": plan[
            "maximum_authorized_text_requests"
        ],
        "text_pricing": TEXT_PRICING,
        "output_token_exposure_estimate_usd": plan[
            "maximum_output_token_exposure_usd"
        ],
        "estimated_total_cost_usd": None,
        "authorization": {
            "owner_confirmation": "RUN",
            "approved_request_policy": request_policy,
            "approved_maximum_authorized_text_requests": plan[
                "maximum_authorized_text_requests"
            ],
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "transient_retry_attempts_per_failure": 1,
            "uncertain_attempt_retries": 0,
            "tts_requests": 0,
            "telephone_calls": 0,
            "home_assistant_webhooks": 0,
        },
        "pipeline_results": {pipeline: "not_started" for pipeline in pipelines},
    }
    _write_json(run_directory / "run-manifest.json", run_manifest)
    _write_json(
        run_directory / "SPOILERS" / "BLIND-KEY.json",
        {
            "warning": "Keep separate until blind written review is complete.",
            "labels": labels,
            "execution_order": execution_order,
        },
    )
    reports = {}
    for index, pipeline in enumerate(execution_order):
        if index and any(
            reports[item].get("status") != "passed"
            for item in execution_order[:index]
            if item in reports
        ):
            if not callable(continue_after_failure) or not continue_after_failure(
                reports
            ):
                run_manifest["status"] = "stopped_after_failure"
                _write_json(run_directory / "run-manifest.json", run_manifest)
                break
        pipeline_directory = run_directory / "pipelines" / pipeline
        pipeline_directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        run_manifest["pipeline_results"][pipeline] = "running"
        _write_json(run_directory / "run-manifest.json", run_manifest)
        live_test_options = {
            "confirmation": "RUN",
            "generation_path": pipeline,
            "request_policy": request_policy,
            "theme_code": resolved_theme_code,
            "difficulty": difficulty,
            "creative_context": context,
            "private_profile": private_profile,
            "audio_library": frozen_library,
            "artifact_directory": pipeline_directory,
        }
        if progress_callback is not None:
            live_test_options["progress_callback"] = progress_callback
        report, _ = production_live_test.run_confirmed_live_test(
            api_key,
            **live_test_options,
        )
        reports[pipeline] = report
        run_manifest["pipeline_results"][pipeline] = report["status"]
        if report["status"] == "passed":
            export_pipeline_artifacts(
                pipeline_directory,
                report,
                selection,
                reverse_labels[pipeline],
                private_profile=private_profile,
            )
        _write_json(run_directory / "run-manifest.json", run_manifest)

    run_manifest["status"] = (
        "completed"
        if reports and all(item.get("status") == "passed" for item in reports.values())
        else run_manifest["status"]
        if run_manifest["status"] == "stopped_after_failure"
        else "completed_with_failures"
    )
    _write_json(run_directory / "run-manifest.json", run_manifest)
    _write_json(
        run_directory / "OWNER-COMPARISON-REPORT.json",
        {
            "run_id": run_id,
            "theme": run_manifest["theme_name"],
            "difficulty": difficulty,
            "interpretation_id": selection["interpretation_id"],
            "character_ids": selection["character_ids"],
            "maximum_authorized_text_requests": run_manifest[
                "maximum_authorized_text_requests"
            ],
            "pipeline_metrics": {
                pipeline: _case_measurements(
                    _read_json(
                        run_directory / "pipelines" / pipeline
                        / ".runtime" / "case_state.json"
                    ).get("case", {}),
                    report,
                )
                if (run_directory / "pipelines" / pipeline
                    / ".runtime" / "case_state.json").exists()
                else {"status": report.get("status"),
                      "error_category": report.get("error_category")}
                for pipeline, report in reports.items()
            },
            "quality_scores": "Not assigned; use blind scorecards.",
            "cost_note": plan["cost_note"],
        },
    )
    (run_directory / "OWNER-COMPARISON-REPORT.md").write_text(
        _owner_comparison_report(run_manifest, reports),
        encoding="utf-8",
    )
    export_android_review_packages(run_directory, private_profile)
    return run_directory, reports, run_manifest


def _saved_responses_for_replay(pipeline_directory, journal):
    if not isinstance(journal, dict):
        return []
    responses = []
    attempts = sorted(
        journal.get("attempts", []),
        key=lambda item: item.get("request_number", 0),
    )
    for attempt in attempts:
        if attempt.get("status") != "succeeded":
            continue
        response_path = (
            Path(pipeline_directory)
            / "SPOILERS"
            / f"model-response-{attempt['request_number']:02d}.txt"
        )
        if not response_path.is_file():
            continue
        response = {
            "candidates": [{
                "content": {
                    "parts": [{
                        "text": response_path.read_text(encoding="utf-8")
                    }]
                }
            }]
        }
        if isinstance(attempt.get("usage"), dict):
            response["usageMetadata"] = attempt["usage"]
        responses.append(response)
    return responses


def _resolve_frozen_audio_library(run_directory, results_root, manifest):
    configured_path = manifest.get("audio_library_relative_path")
    if not isinstance(configured_path, str) or not configured_path.strip():
        if (run_directory / "audio-catalogue-revisions.json").is_file():
            raise ComparativeTestError(
                "This legacy comparison records catalogue revisions but has no "
                "frozen audio-library location. Revision metadata is not a "
                "restorable audio snapshot, so saved responses cannot be "
                "revalidated safely. Preserve the comparison and restore its "
                "original frozen audio library if available."
            )
        raise ComparativeTestError(
            "The frozen audio catalogue location is missing; no provider request "
            "was made."
        )

    raw_path = configured_path.strip()
    normalized_path = raw_path.replace("\\", "/")
    relative_path = Path(normalized_path)
    candidates = []
    if relative_path.is_absolute():
        candidates.append(relative_path)
    else:
        candidates.extend((
            results_root / relative_path,
            run_directory / relative_path,
        ))

    components = [part for part in re.split(r"[\\/]+", raw_path) if part]
    for index, component in enumerate(components):
        if component.casefold() == run_directory.name.casefold():
            suffix = components[index + 1:]
            if suffix:
                candidates.append(run_directory.joinpath(*suffix))
            break

    resolved_results_root = results_root.resolve()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            resolved.relative_to(resolved_results_root)
        except (OSError, ValueError):
            continue
        if (resolved / "catalog.v1.json").is_file():
            return resolved

    if (run_directory / "audio-catalogue-revisions.json").is_file():
        reason = (
            "The saved archive has catalogue revision metadata, but no complete "
            "frozen catalogue with catalog.v1.json and its local assets was found."
        )
    else:
        reason = (
            "The configured frozen catalogue could not be resolved inside the "
            "current results folder. A relocated absolute path is usable only "
            "when the matching snapshot still exists within this comparison."
        )
    raise ComparativeTestError(
        f"{reason} No saved response was revalidated and no provider request "
        "was made. Restore the original comparison folder and its "
        "resources/audio-library snapshot, then retry."
    )


def resume_saved_comparison(run_directory, private_profile=None):
    """Revalidate received model responses offline; never retry a paid request."""
    run_directory = Path(run_directory).expanduser().resolve()
    manifest_path = run_directory / "run-manifest.json"
    manifest = _read_json(manifest_path)
    context = creative_context_from_selection(manifest.get("creative_selection"))
    try:
        context = engine._validate_comparison_creative_context(
            manifest.get("resolved_theme_code"), context
        )
    except ValueError as error:
        raise ComparativeTestError(
            "The saved creative selection is invalid; no provider request was made."
        ) from error
    if manifest.get("personalisation_selected") and private_profile is None:
        raise ComparativeTestError(
            "This interrupted run used a private profile. Select the same local "
            "profile; no provider request was made."
        )
    available_private_ids = engine._private_profile_character_ids(
        private_profile or engine.DEFAULT_PRIVATE_PROFILE
    )
    if any(
        character["voice_casting"]["private_profile_required"]
        and character["character_id"] not in available_private_ids
        for character in context["characters"]
    ):
        raise ComparativeTestError(
            "The saved creative selection requires a different private profile; "
            "no provider request was made."
        )
    results_root = run_directory.parent.parent.resolve()
    audio_root = _resolve_frozen_audio_library(
        run_directory, results_root, manifest
    )
    library = audio_library.AudioLibrary(audio_root, seed=False)
    catalogue = _asset_catalogue_revision(library)
    if (
        catalogue["sha256"] != manifest.get("audio_catalogue_sha256")
        or catalogue["available_asset_count"]
        != manifest.get("audio_catalogue_asset_count")
    ):
        raise ComparativeTestError(
            "The frozen audio catalogue changed or is incomplete; no saved response "
            "was revalidated. Restore the saved run folder or its original audio "
            "catalogue before resuming."
        )
    reports = {}
    assessment_records = {}
    for pipeline in manifest.get("execution_order", []):
        pipeline_directory = run_directory / "pipelines" / pipeline
        report_path = pipeline_directory / "report.json"
        previous_report = (
            _read_json(report_path) if report_path.is_file() else None
        )
        journal_path = pipeline_directory / "request-journal.json"
        if not journal_path.exists():
            previous_status = (
                previous_report.get("status")
                if isinstance(previous_report, dict)
                else manifest.get("pipeline_results", {}).get(
                    pipeline, "not_started_no_retry"
                )
            )
            reports[pipeline] = previous_report or {
                "status": previous_status,
                "error_category": "no_saved_request_journal",
                "reused_saved_response_count": 0,
            }
            manifest.setdefault("pipeline_results", {})[pipeline] = previous_status
            assessment_records[pipeline] = {
                "previous_report_status": previous_status,
                "saved_responses_available": 0,
                "offline_assessment_status": "not_revalidated_no_request_journal",
                "provider_requests_previously_submitted": 0,
                "billing_uncertain_previous_requests": 0,
            }
            continue
        journal = _read_json(journal_path)
        responses = _saved_responses_for_replay(pipeline_directory, journal)
        attempts = journal.get("attempts", []) if isinstance(journal, dict) else []
        if not isinstance(attempts, list):
            attempts = []
        previous_request_count = sum(
            1 for attempt in attempts if isinstance(attempt, dict)
        )
        uncertain_request_count = sum(
            1 for attempt in attempts
            if isinstance(attempt, dict)
            and (
                attempt.get("billing_status") in {
                    "uncertain",
                    "uncertain_until_response",
                    "unknown",
                }
                or attempt.get("status") == "in_progress"
            )
        )
        if not responses:
            prior_status = (
                previous_report.get("status")
                if isinstance(previous_report, dict)
                else manifest.get("pipeline_results", {}).get(
                    pipeline, "incomplete"
                )
            )
            reports[pipeline] = previous_report or {
                "status": prior_status,
                "error_category": "saved_responses_unavailable",
                "processing_stage": (
                    attempts[-1].get("purpose")
                    if attempts and isinstance(attempts[-1], dict)
                    else "unknown"
                ),
                "reused_saved_response_count": 0,
            }
            manifest.setdefault("pipeline_results", {})[pipeline] = prior_status
            assessment_records[pipeline] = {
                "previous_report_status": prior_status,
                "saved_responses_available": 0,
                "offline_assessment_status": "saved_responses_unavailable_no_retry",
                "provider_requests_previously_submitted": previous_request_count,
                "billing_uncertain_previous_requests": uncertain_request_count,
                "processing_stage": reports[pipeline].get(
                    "processing_stage", "not recorded"
                ),
            }
            continue
        assessment_directory = pipeline_directory.with_name(
            f"{pipeline_directory.name}-offline-assessment-"
            f"{time.strftime('%Y%m%d-%H%M%S', time.localtime())}-"
            f"{uuid.uuid4().hex[:8]}"
        )
        report, _ = production_live_test.run_confirmed_live_test(
            "",
            confirmation="RUN",
            generation_path=pipeline,
            theme_code=manifest["resolved_theme_code"],
            difficulty=manifest["difficulty"],
            creative_context=context,
            private_profile=private_profile,
            audio_library=library,
            artifact_directory=assessment_directory,
            saved_responses=responses,
        )
        report["offline_assessment"] = True
        report["original_report_preserved"] = previous_report is not None
        report["assessment_artifact_directory"] = os.path.relpath(
            assessment_directory, results_root
        ).replace(os.sep, "/")
        reports[pipeline] = report
        manifest.setdefault("pipeline_results", {})[pipeline] = report["status"]
        assessment_records[pipeline] = {
            "previous_report_status": (
                previous_report.get("status")
                if isinstance(previous_report, dict)
                else None
            ),
            "saved_responses_available": len(responses),
            "saved_responses_reused": report.get(
                "reused_saved_response_count", 0
            ),
            "offline_assessment_status": report.get("status"),
            "provider_requests_previously_submitted": previous_request_count,
            "billing_uncertain_previous_requests": uncertain_request_count,
            "processing_stage": report.get("processing_stage"),
            "validation_failures": report.get("validation_failures", []),
            "assessment_artifact_directory": report[
                "assessment_artifact_directory"
            ],
        }
        if (
            report["status"] == "passed"
            and not (
                isinstance(previous_report, dict)
                and previous_report.get("status") == "passed"
            )
        ):
            label = next(
                key for key, value in manifest["blind_labels"].items()
                if value == pipeline
            )
            export_pipeline_artifacts(
                assessment_directory,
                report,
                manifest["creative_selection"],
                label,
                private_profile=private_profile,
            )
    pipeline_statuses = [
        manifest.get("pipeline_results", {}).get(pipeline)
        for pipeline in manifest.get("execution_order", [])
    ]
    manifest["adventure_status"] = (
        "ready"
        if pipeline_statuses and all(status == "passed" for status in pipeline_statuses)
        else "failed"
        if pipeline_statuses and all(
            status in {"failed", "cancelled"}
            for status in pipeline_statuses
        )
        else "incomplete"
    )
    manifest["offline_assessments"] = assessment_records
    manifest["status"] = "resumed_offline_no_paid_requests"
    response_reuse_count = sum(
        assessment.get("saved_responses_reused", 0)
        for assessment in assessment_records.values()
        if isinstance(assessment.get("saved_responses_reused", 0), int)
    )
    _write_json(manifest_path, manifest)
    _write_json(
        run_directory / "OWNER-COMPARISON-REPORT.json",
        {
            "run_id": manifest["run_id"],
            "pipeline_metrics": {
                pipeline: report for pipeline, report in reports.items()
            },
            "adventure_status": manifest["adventure_status"],
            "pipeline_results": manifest.get("pipeline_results", {}),
            "offline_assessments": assessment_records,
            "saved_response_reuse_count": response_reuse_count,
            "resumption": (
                "Offline assessment completed; no API requests were made. "
                f"Saved responses reused: {response_reuse_count}."
            ),
        },
    )
    export_android_review_packages(run_directory, private_profile)
    return reports, manifest


def _read_generation_budget_state(
    run_directory, pipeline, report, *, runtime_directory=None
):
    reference = report.get("generation_recovery_archive_reference")
    if not isinstance(reference, str):
        reference = next(
            (
                error.get("report_reference")
                for error in reversed(report.get("errors", []))
                if isinstance(error, dict)
                and isinstance(error.get("report_reference"), str)
            ),
            None,
        )
    if not isinstance(reference, str):
        raise ComparativeTestError(
            "The failed modular run has no saved generation-budget archive. "
            "Its request history and accepted checkpoints cannot be verified; "
            "preserve the run and do not continue it."
        )
    normalized_reference = reference.replace("\\", "/")
    if re.fullmatch(
        r"generation-recovery/[a-f0-9]{32}\.json",
        normalized_reference,
    ) is None:
        raise ComparativeTestError(
            "The saved generation-budget reference is invalid; continuation "
            "was stopped without a provider request."
        )
    runtime_directory = Path(
        runtime_directory
        if runtime_directory is not None
        else Path(run_directory) / "pipelines" / pipeline / ".runtime"
    ).resolve()
    budget_path = runtime_directory.joinpath(
        *normalized_reference.split("/")
    )
    try:
        budget_path.resolve().relative_to(runtime_directory)
    except ValueError as error:
        raise ComparativeTestError(
            "The generation-budget archive is outside the saved run."
        ) from error
    if not budget_path.is_file():
        raise ComparativeTestError(
            "The generation-budget archive is missing. Existing responses and "
            "the request ceiling are preserved, but safe continuation cannot "
            "be established."
        )
    return _read_json(budget_path)


def _resolve_run_artifact(run_directory, reference):
    if not isinstance(reference, str) or not reference.strip():
        raise ComparativeTestError(
            "The checkpoint assessment report reference is missing."
        )
    normalized_reference = reference.replace("\\", "/")
    if normalized_reference.startswith("/") or re.match(
        r"^[a-zA-Z]:", normalized_reference
    ):
        raise ComparativeTestError(
            "The checkpoint assessment report reference is invalid."
        )
    run_directory = Path(run_directory).resolve()
    artifact_path = run_directory.joinpath(
        *normalized_reference.split("/")
    )
    try:
        artifact_path.resolve().relative_to(run_directory)
    except ValueError as error:
        raise ComparativeTestError(
            "The checkpoint assessment report is outside the saved run."
        ) from error
    return artifact_path


def _previous_usage_summary(budget_state, submitted_request_count):
    attempts = budget_state.get("attempts")
    if (
        not isinstance(attempts, list)
        or type(submitted_request_count) is not int
        or submitted_request_count < 0
        or len(attempts) != submitted_request_count
        or not all(isinstance(attempt, dict) for attempt in attempts)
    ):
        return {
            "previous_usage_status": "unverifiable",
            "previous_usage_requests_with_token_metadata": 0,
            "previous_usage_requests_without_token_metadata": (
                max(0, submitted_request_count)
                if type(submitted_request_count) is int
                else None
            ),
            "previous_known_usage_estimated_text_cost_usd": None,
        }

    token_usage = {"prompt": 0, "candidate": 0, "thoughts": 0}
    complete_usage_count = 0
    for attempt in attempts:
        response = attempt.get("response")
        usage = (
            response.get("usageMetadata")
            if isinstance(response, dict)
            else None
        )
        values = {
            name: usage.get(response_field)
            for name, response_field in production_live_test.TOKEN_FIELDS.items()
            if name in token_usage
        } if isinstance(usage, dict) else {}
        if len(values) != len(token_usage) or any(
            type(value) is not int or value < 0
            for value in values.values()
        ):
            continue
        complete_usage_count += 1
        for name, value in values.items():
            token_usage[name] += value

    unknown_usage_count = submitted_request_count - complete_usage_count
    estimate = (
        production_live_test._token_cost_estimate(token_usage)
        if complete_usage_count or submitted_request_count == 0
        else None
    )
    return {
        "previous_usage_status": (
            "complete"
            if unknown_usage_count == 0
            else "partial"
            if complete_usage_count
            else "unknown"
        ),
        "previous_usage_requests_with_token_metadata": complete_usage_count,
        "previous_usage_requests_without_token_metadata": unknown_usage_count,
        "previous_known_usage_estimated_text_cost_usd": estimate,
    }


def assess_saved_modular_continuation(run_directory, private_profile=None):
    """Revalidate saved responses offline and report safe checkpoint options."""
    run_directory = Path(run_directory).expanduser().resolve()
    reports, manifest = resume_saved_comparison(
        run_directory, private_profile
    )
    pipeline = "modular_experimental"
    if pipeline not in manifest.get("pipelines", []):
        raise ComparativeTestError(
            "This comparison did not include the modular pipeline."
        )
    offline_report = reports.get(pipeline, {})
    summary = {
        "run_id": manifest.get("run_id"),
        "pipeline": pipeline,
        "offline_assessment_status": offline_report.get(
            "status", "not_assessed"
        ),
        "offline_provider_requests": 0,
        "continuation_available": False,
        "provider_requests_previously_submitted": None,
        "billing_uncertain_previous_requests": None,
        "previous_usage_status": "unverifiable",
        "previous_usage_requests_with_token_metadata": 0,
        "previous_usage_requests_without_token_metadata": None,
        "previous_known_usage_estimated_text_cost_usd": None,
        "maximum_authorized_requests": manifest.get(
            "maximum_authorized_text_requests"
        ),
        "additional_requests_permitted": 0,
        "minimum_requests_for_remaining_mandatory_stages": None,
        "last_validated_stage": None,
        "remaining_mandatory_stages": [],
        "adventure_status": manifest.get("adventure_status", "unknown"),
        "checkpoint_assessment_status": "not_started",
        "checkpoint_assessment_report": None,
        "checkpoint_assessment_processing_stage": None,
        "checkpoint_source": None,
        "checkpoint_source_report": None,
        "checkpoint_source_artifact_directory": None,
        "recommended_next_action": (
            "Review the offline assessment; no provider request was made."
        ),
    }
    offline_history = manifest.get("offline_assessments", {})
    if isinstance(offline_history, dict):
        offline_history = offline_history.get(pipeline, {})
        if isinstance(offline_history, dict):
            previous_count = offline_history.get(
                "provider_requests_previously_submitted"
            )
            uncertain_count = offline_history.get(
                "billing_uncertain_previous_requests"
            )
            if type(previous_count) is int and previous_count >= 0:
                summary["provider_requests_previously_submitted"] = (
                    previous_count
                )
                summary["previous_usage_requests_without_token_metadata"] = (
                    previous_count
                )
            if type(uncertain_count) is int and uncertain_count >= 0:
                summary["billing_uncertain_previous_requests"] = (
                    uncertain_count
                )
    if offline_report.get("status") == "passed":
        summary.update({
            "continuation_available": False,
            "recommended_next_action": (
                "The saved responses passed offline validation. Review the "
                "prepared artifacts; no new generation request is required."
            ),
        })
        return summary, reports, manifest

    pipeline_directory = run_directory / "pipelines" / pipeline
    continuation_attempts = manifest.get("continuation_attempts", [])
    if not isinstance(continuation_attempts, list):
        summary["recommended_next_action"] = (
            "The saved continuation history is malformed. Preserve the run and "
            "restore its operation history before considering any new request."
        )
        return summary, reports, manifest
    source_runtime_directory = None
    source_report_path = pipeline_directory / "report.json"
    latest_attempt = None
    if continuation_attempts:
        latest_attempt = continuation_attempts[-1]
        if (
            not isinstance(latest_attempt, dict)
            or latest_attempt.get("pipeline") != pipeline
            or not isinstance(latest_attempt.get("artifact_directory"), str)
        ):
            summary["recommended_next_action"] = (
                "The latest continuation attempt cannot be identified safely. "
                "Preserve all attempts; do not fall back to an older request "
                "budget."
            )
            return summary, reports, manifest
        try:
            latest_directory = _resolve_run_artifact(
                run_directory, latest_attempt["artifact_directory"]
            )
        except ComparativeTestError as error:
            summary["recommended_next_action"] = (
                f"{error} Preserve the run; do not fall back to an older "
                "request budget."
            )
            return summary, reports, manifest
        source_report_path = latest_directory / "report.json"
        source_runtime_directory = latest_directory / ".runtime"
        if source_report_path.is_file():
            summary["checkpoint_source"] = "latest_continuation"
        elif latest_attempt.get("status") in {"in_progress", "interrupted"}:
            recovery_directory = (
                source_runtime_directory / "generation-recovery"
            )
            archives = (
                sorted(recovery_directory.glob("*.json"))
                if recovery_directory.is_dir()
                else []
            )
            if len(archives) != 1:
                summary["checkpoint_source"] = "interrupted_continuation"
                summary["recommended_next_action"] = (
                    "The latest continuation was interrupted before a unique "
                    "request-budget archive could be verified. Preserve all "
                    "artifacts, check provider usage for the authorized attempt, "
                    "and do not fall back to an older budget or repeat a request."
                )
                return summary, reports, manifest
            source_report = {
                "status": "in_progress",
                "generation_path": pipeline,
                "generation_recovery_archive_reference": (
                    "generation-recovery/" + archives[0].name
                ),
            }
            summary["checkpoint_source"] = "interrupted_continuation"
        else:
            summary["recommended_next_action"] = (
                "The latest continuation report is missing. Earlier responses "
                "and request counts are preserved; do not fall back to the "
                "original run or repeat any request."
            )
            return summary, reports, manifest
    else:
        summary["checkpoint_source"] = "original_run"
    if latest_attempt is None and not source_report_path.is_file():
        summary["recommended_next_action"] = (
            "The saved modular report is missing. Preserve this run and restore "
            "its report before considering continuation."
        )
        return summary, reports, manifest
    try:
        if latest_attempt is None or source_report_path.is_file():
            source_report = _read_json(source_report_path)
        budget_state = _read_generation_budget_state(
            run_directory,
            pipeline,
            source_report,
            runtime_directory=source_runtime_directory,
        )
    except (ComparativeTestError, OSError, json.JSONDecodeError) as error:
        summary["recommended_next_action"] = (
            "The latest saved request budget or report could not be verified: "
            f"{error} Preserve the original and continuation artifacts; do not "
            "fall back to an older budget or repeat a request."
        )
        return summary, reports, manifest
    if source_report_path.is_file():
        summary["checkpoint_source_report"] = os.path.relpath(
            source_report_path, run_directory
        ).replace(os.sep, "/")
    if source_runtime_directory is not None:
        summary["checkpoint_source_artifact_directory"] = os.path.relpath(
            source_runtime_directory.parent, run_directory
        ).replace(os.sep, "/")
    latest_is_interrupted = (
        latest_attempt is not None
        and latest_attempt.get("status") in {"in_progress", "interrupted"}
    )
    latest_prior_count = (
        latest_attempt.get("prior_cumulative_provider_requests")
        if latest_attempt is not None
        else None
    )
    approved_limit = (
        latest_attempt.get("approved_additional_requests")
        if latest_attempt is not None
        else None
    )
    saved_request_count = budget_state.get("submitted_request_count")
    latest_attempt_inconsistent = (
        source_report.get("generation_path") != pipeline
        or (
            latest_is_interrupted
            and (
                type(latest_prior_count) is not int
                or type(approved_limit) is not int
                or type(saved_request_count) is not int
                or saved_request_count < latest_prior_count
                or saved_request_count > latest_prior_count + approved_limit
            )
        )
        or (
            latest_attempt is not None
            and not latest_is_interrupted
            and (
                source_report.get("cumulative_provider_requests")
                != saved_request_count
                or latest_attempt.get("cumulative_provider_requests")
                != saved_request_count
                or latest_attempt.get("status") != source_report.get("status")
            )
        )
    )
    if latest_attempt_inconsistent:
        summary["recommended_next_action"] = (
            "The latest continuation report and cumulative request archive do "
            "not agree. Preserve the run and do not continue from an older "
            "budget."
        )
        return summary, reports, manifest
    checkpoint = budget_state.get("accepted_checkpoints")
    accepted_stages = (
        checkpoint.get("accepted_stages")
        if isinstance(checkpoint, dict)
        else None
    )
    if (
        budget_state.get("pipeline") != "modular"
        or budget_state.get("maximum_authorized_requests")
        != summary["maximum_authorized_requests"]
        or not isinstance(budget_state.get("approved_context"), dict)
        or not isinstance(accepted_stages, dict)
        or not accepted_stages
    ):
        summary["recommended_next_action"] = (
            "No compatible accepted checkpoint and cumulative request budget "
            "were found. Preserve this legacy run; continuation is unavailable."
        )
        return summary, reports, manifest
    attempts = budget_state.get("attempts", [])
    if not isinstance(attempts, list):
        raise ComparativeTestError(
            "The saved provider request history is malformed; continuation "
            "was stopped."
        )
    uncertain_count = sum(
        1
        for attempt in attempts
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
    prior_count = budget_state.get("submitted_request_count")
    ceiling = summary["maximum_authorized_requests"]
    if (
        type(prior_count) is not int
        or type(ceiling) is not int
        or prior_count < 0
        or prior_count > ceiling
    ):
        raise ComparativeTestError(
            "The saved cumulative request count is invalid; continuation was "
            "stopped."
        )
    summary["provider_requests_previously_submitted"] = prior_count
    summary["billing_uncertain_previous_requests"] = uncertain_count
    usage_summary = _previous_usage_summary(budget_state, prior_count)
    summary.update(usage_summary)
    if len(attempts) != prior_count or not all(
        isinstance(attempt, dict) for attempt in attempts
    ):
        summary["recommended_next_action"] = (
            "The saved provider request history does not match the cumulative "
            "request count. Preserve the run and check provider usage; no "
            "additional request authority is available until the history can "
            "be verified."
        )
        return summary, reports, manifest
    remaining = checkpoint.get("remaining_mandatory_stages", [])
    if not isinstance(remaining, list) or not all(
        isinstance(stage, str) for stage in remaining
    ):
        raise ComparativeTestError(
            "The saved stage checkpoint is malformed; continuation was stopped."
        )
    assessment_root = (
        run_directory
        / "pipelines"
        / pipeline
        / "CONTINUATION-ASSESSMENTS"
    )
    assessment_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(assessment_root, 0o700)
    attempt_id = (
        f"{time.strftime('%Y%m%d-%H%M%S', time.localtime())}-"
        f"{uuid.uuid4().hex[:8]}"
    )
    assessment_directory = assessment_root / attempt_id
    assessment_directory.mkdir(mode=0o700, exist_ok=False)
    if os.name == "posix":
        os.chmod(assessment_directory, 0o700)
    checkpoint_report, checkpoint_report_path = (
        production_live_test.run_confirmed_live_test(
            "",
            confirmation="ASSESS",
            generation_path=pipeline,
            request_policy=manifest.get("request_policy", "strict"),
            theme_code=manifest.get("resolved_theme_code"),
            difficulty=manifest.get("difficulty"),
            creative_context=creative_context_from_selection(
                manifest.get("creative_selection")
            ),
            private_profile=private_profile,
            audio_library=audio_library.AudioLibrary(
                _resolve_frozen_audio_library(
                    run_directory,
                    run_directory.parent.parent,
                    manifest,
                ),
                seed=False,
            ),
            artifact_directory=assessment_directory,
            continuation_budget_state=budget_state,
            approved_additional_requests=0,
        )
    )
    checkpoint_report_reference = os.path.relpath(
        checkpoint_report_path, run_directory
    ).replace(os.sep, "/")
    summary["checkpoint_assessment_report"] = checkpoint_report_reference
    summary["checkpoint_assessment_status"] = checkpoint_report.get(
        "checkpoint_assessment_status", "failed"
    )
    summary["checkpoint_assessment_processing_stage"] = (
        checkpoint_report.get("processing_stage")
    )
    summary["checkpoint_assessment_next_action"] = checkpoint_report.get(
        "next_action"
    )
    summary["adventure_status"] = checkpoint_report.get(
        "adventure_status", "failed"
    )
    if checkpoint_report.get("checkpoint_assessment_status") == "complete":
        summary.update({
            "last_validated_stage": checkpoint_report.get(
                "last_validated_stage"
            ),
            "remaining_mandatory_stages": [],
            "provider_requests_previously_submitted": prior_count,
            "billing_uncertain_previous_requests": uncertain_count,
            "additional_requests_permitted": ceiling - prior_count,
            "recommended_next_action": (
                "All checkpointed stages passed offline revalidation. Review "
                "the assessment artifacts; no new provider request is needed."
            ),
        })
        return summary, reports, manifest

    if checkpoint_report.get("checkpoint_assessment_status") != "valid_prefix":
        summary.update({
            "provider_requests_previously_submitted": prior_count,
            "billing_uncertain_previous_requests": uncertain_count,
            "additional_requests_permitted": ceiling - prior_count,
            "recommended_next_action": (
                checkpoint_report.get("next_action")
                or "Offline checkpoint assessment failed. Preserve the original "
                "responses and review the checkpoint assessment report; no "
                "provider request was made."
            ),
        })
        return summary, reports, manifest

    validated_budget_state = _read_generation_budget_state(
        run_directory,
        pipeline,
        checkpoint_report,
        runtime_directory=assessment_directory / ".runtime",
    )
    validated_checkpoint = validated_budget_state.get("accepted_checkpoints")
    if not isinstance(validated_checkpoint, dict):
        summary["recommended_next_action"] = (
            "The offline checkpoint assessment did not preserve a compatible "
            "checkpoint archive. Preserve the run and do not continue."
        )
        return summary, reports, manifest
    validated_remaining = validated_checkpoint.get(
        "remaining_mandatory_stages"
    )
    validated_prior_count = validated_budget_state.get(
        "submitted_request_count"
    )
    if (
        not isinstance(validated_remaining, list)
        or not all(isinstance(stage, str) for stage in validated_remaining)
        or type(validated_prior_count) is not int
        or validated_prior_count != prior_count
    ):
        summary["recommended_next_action"] = (
            "The offline checkpoint assessment produced inconsistent stage or "
            "request accounting. Preserve the run and do not continue."
        )
        return summary, reports, manifest
    remaining_budget = max(0, ceiling - validated_prior_count)
    minimum_requests = len(validated_remaining)
    continuation_available = bool(
        validated_remaining
        and minimum_requests <= remaining_budget
    )
    summary.update({
        "continuation_available": continuation_available,
        "provider_requests_previously_submitted": validated_prior_count,
        "billing_uncertain_previous_requests": uncertain_count,
        "additional_requests_permitted": remaining_budget,
        "minimum_requests_for_remaining_mandatory_stages": minimum_requests,
        "last_validated_stage": validated_checkpoint.get(
            "last_validated_stage"
        ),
        "remaining_mandatory_stages": list(validated_remaining),
        "recommended_next_action": (
            "The saved checkpoint was revalidated offline. Review the "
            "cumulative request count, billing-uncertain requests, and "
            "remaining ceiling. A separate explicit CONTINUE authorization is "
            "required before any new provider request."
            if continuation_available
            else "The existing request ceiling cannot cover the remaining "
            "mandatory stages. Preserve the checkpoint; no provider request "
            "was made and the ceiling was not increased."
        ),
    })
    return summary, reports, manifest


def continue_saved_modular_comparison(
    run_directory,
    assessment,
    *,
    api_key,
    approved_additional_requests,
    confirmation,
    private_profile=None,
):
    """Continue from accepted checkpoints after a separate bounded approval."""
    run_directory = Path(run_directory).expanduser().resolve()
    manifest_path = run_directory / "run-manifest.json"
    manifest = _read_json(manifest_path)
    pipeline = "modular_experimental"
    if (
        not isinstance(assessment, dict)
        or assessment.get("run_id") != manifest.get("run_id")
        or assessment.get("pipeline") != pipeline
        or assessment.get("offline_provider_requests") != 0
    ):
        raise ComparativeTestError(
            "A matching offline assessment is required before continuation."
        )
    if confirmation != "CONTINUE":
        raise PermissionError(
            "Separate CONTINUE authorization is required."
        )
    if not isinstance(api_key, str) or not api_key.strip():
        raise ComparativeTestError(
            "The local Gemini credential is unavailable; no provider request "
            "was made."
        )
    if (
        assessment.get("offline_assessment_status") == "passed"
        or assessment.get("checkpoint_assessment_status") == "complete"
    ):
        return {
            "status": "already_validated_offline",
            "provider_requests_made": 0,
            "recommended_next_action": (
                "No continuation request is necessary; use the validated "
                "offline assessment artifacts."
            ),
        }

    if assessment.get("checkpoint_assessment_status") != "valid_prefix":
        raise ComparativeTestError(
            "The offline checkpoint assessment did not confirm a reusable "
            "valid prefix. No provider request was made."
        )
    checkpoint_report_path = _resolve_run_artifact(
        run_directory,
        assessment.get("checkpoint_assessment_report"),
    )
    if not checkpoint_report_path.is_file():
        raise ComparativeTestError(
            "The offline checkpoint assessment report is missing. No provider "
            "request was made."
        )
    checkpoint_report = _read_json(checkpoint_report_path)
    if (
        checkpoint_report.get("checkpoint_assessment_status") != "valid_prefix"
        or checkpoint_report.get("actual_request_count") != 0
        or checkpoint_report.get("operation_status") != "completed"
    ):
        raise ComparativeTestError(
            "The saved checkpoint assessment is incomplete or inconsistent. "
            "No provider request was made."
        )
    budget_state = _read_generation_budget_state(
        run_directory,
        pipeline,
        checkpoint_report,
        runtime_directory=checkpoint_report_path.parent / ".runtime",
    )
    current_remaining = (
        budget_state.get("maximum_authorized_requests", 0)
        - budget_state.get("submitted_request_count", 0)
    )
    if (
        type(approved_additional_requests) is not int
        or approved_additional_requests < 1
        or approved_additional_requests
        < assessment.get(
            "minimum_requests_for_remaining_mandatory_stages", 1
        )
        or approved_additional_requests > current_remaining
        or approved_additional_requests
        > assessment.get("additional_requests_permitted", 0)
    ):
        raise ComparativeTestError(
            "The separately approved request count exceeds the existing "
            "per-adventure ceiling. No request was made."
        )
    if not assessment.get("continuation_available"):
        raise ComparativeTestError(
            "The offline assessment found no compatible checkpoint or remaining "
            "request authority. No provider request was made."
        )
    continuation_attempts = manifest.setdefault(
        "continuation_attempts", []
    )
    if not isinstance(continuation_attempts, list):
        raise ComparativeTestError(
            "The saved continuation history is malformed. No provider request "
            "was made."
        )

    continuation_root = pipeline_directory / "CONTINUATIONS"
    continuation_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(continuation_root, 0o700)
    attempt_id = (
        f"{time.strftime('%Y%m%d-%H%M%S', time.localtime())}-"
        f"{uuid.uuid4().hex[:8]}"
    )
    continuation_directory = continuation_root / attempt_id
    continuation_directory.mkdir(mode=0o700, exist_ok=False)
    if os.name == "posix":
        os.chmod(continuation_directory, 0o700)
    authorization = {
        "run_id": manifest["run_id"],
        "pipeline": pipeline,
        "confirmation": "CONTINUE",
        "approved_additional_requests": approved_additional_requests,
        "prior_cumulative_provider_requests": budget_state[
            "submitted_request_count"
        ],
        "existing_maximum_authorized_requests": budget_state[
            "maximum_authorized_requests"
        ],
        "billing_uncertain_previous_requests": assessment.get(
            "billing_uncertain_previous_requests"
        ),
        "authorized_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _write_json(
        continuation_directory / "continuation-authorization.json",
        authorization,
    )
    attempt_record = {
        "attempt_id": attempt_id,
        "pipeline": pipeline,
        "status": "in_progress",
        "artifact_directory": os.path.relpath(
            continuation_directory, run_directory
        ).replace(os.sep, "/"),
        "prior_cumulative_provider_requests": budget_state[
            "submitted_request_count"
        ],
        "cumulative_provider_requests": budget_state[
            "submitted_request_count"
        ],
        "remaining_request_budget": current_remaining,
        "approved_additional_requests": approved_additional_requests,
    }
    continuation_attempts.append(attempt_record)
    manifest["status"] = "continuation_in_progress"
    _write_json(manifest_path, manifest)

    report, report_path = production_live_test.run_confirmed_live_test(
        api_key,
        confirmation="CONTINUE",
        generation_path=pipeline,
        request_policy=manifest["request_policy"],
        theme_code=manifest["resolved_theme_code"],
        difficulty=manifest["difficulty"],
        creative_context=creative_context_from_selection(
            manifest.get("creative_selection")
        ),
        private_profile=private_profile,
        audio_library=audio_library.AudioLibrary(
            _resolve_frozen_audio_library(
                run_directory,
                run_directory.parent.parent,
                manifest,
            ),
            seed=False,
        ),
        artifact_directory=continuation_directory,
        continuation_budget_state=budget_state,
        approved_additional_requests=approved_additional_requests,
    )
    report["previous_pipeline_report_preserved"] = True
    report["previous_pipeline_report"] = os.path.relpath(
        pipeline_directory / "report.json", run_directory
    ).replace(os.sep, "/")
    _write_json(report_path, report)
    if report.get("status") == "passed":
        label = next(
            key for key, value in manifest.get("blind_labels", {}).items()
            if value == pipeline
        )
        export_pipeline_artifacts(
            continuation_directory,
            report,
            manifest["creative_selection"],
            label,
            private_profile=private_profile,
        )
    pipeline_results = manifest.setdefault("pipeline_results", {})
    pipeline_results[pipeline] = report.get("status", "failed")
    statuses = [
        pipeline_results.get(name)
        for name in manifest.get("execution_order", [])
    ]
    manifest["adventure_status"] = (
        "ready"
        if statuses and all(status == "passed" for status in statuses)
        else "failed"
        if statuses and all(status in {"failed", "cancelled"} for status in statuses)
        else "incomplete"
    )
    attempt_record.update({
        "status": report.get("status"),
        "cumulative_provider_requests": report[
            "cumulative_provider_requests"
        ],
        "remaining_request_budget": report["remaining_request_budget"],
        "approved_additional_requests": approved_additional_requests,
    })
    manifest["status"] = (
        "completed"
        if manifest["adventure_status"] == "ready"
        else "continued_with_failures"
        if report.get("status") != "passed"
        else "continued_incomplete"
    )
    _write_json(manifest_path, manifest)
    _write_json(
        run_directory / "OWNER-COMPARISON-REPORT.json",
        {
            "run_id": manifest["run_id"],
            "adventure_status": manifest["adventure_status"],
            "pipeline_results": pipeline_results,
            "continuation_report": report,
            "continuation_assessment": assessment,
            "continuation_attempts": continuation_attempts,
            "recommended_next_action": report.get("next_action"),
        },
    )
    export_android_review_packages(run_directory, private_profile)
    return report, manifest


def representative_scene_candidates(case):
    scenes = []
    theme_id = (case.get("creative_selection") or {}).get("theme_id")
    for index, stage in enumerate(case.get("stages", []), start=1):
        turns = engine._stage_dialogue_turns(stage)
        speakers = sorted({
            turn["speaker"] for turn in turns
            if isinstance(turn, dict) and isinstance(turn.get("speaker"), str)
        })
        purposes = []
        folded = " ".join(speakers).casefold()
        if theme_id == "save_santa" and "santa" in folded and "elf" in folded:
            purposes.append("Christmas character interaction")
        if theme_id == "murdoch_mysteries" and all(
            name in folded for name in ("murdoch", "brackenreid", "crabtree")
        ):
            purposes.append("Murdoch, Brackenreid, and Crabtree")
        if theme_id == "silent_hill":
            purposes.append("Silent Hill suspense and atmosphere")
        if stage.get("sound_puzzle") or stage.get("countable_audio_clue"):
            purposes.append("Listening puzzle and spoken recovery")
        scenes.append({
            "scene_id": f"stage-{index:02d}",
            "speakers": speakers,
            "suggested_purposes": purposes,
            "estimated_duration_seconds": round(
                len(engine._stage_spoken_text(stage).split()) / 150 * 60
            ),
            "audio_cue_count": len(
                stage.get("audio_cue_snapshots")
                if isinstance(stage.get("audio_cue_snapshots"), list)
                else stage.get("audio_cues", [])
            ),
            "listening_puzzle": bool(
                stage.get("sound_puzzle") or stage.get("countable_audio_clue")
            ),
        })
    if isinstance(case.get("success_ending_dialogue"), list):
        scenes.append({
            "scene_id": "successful-ending",
            "speakers": sorted({
                turn.get("speaker")
                for turn in case["success_ending_dialogue"]
                if isinstance(turn, dict) and isinstance(turn.get("speaker"), str)
            }),
            "suggested_purposes": ["Multi-character resolution and closing music"],
            "estimated_duration_seconds": round(
                len(" ".join(
                    turn.get("text", "")
                    for turn in case["success_ending_dialogue"]
                    if isinstance(turn, dict)
                    and isinstance(turn.get("text"), str)
                ).split()) / 150 * 60
            ),
            "audio_cue_count": len(case.get("success_audio_cues", [])),
            "listening_puzzle": False,
        })
    return scenes


def _load_state_for_pipeline(pipeline_directory):
    for path in (
        Path(pipeline_directory) / ".runtime" / "case_state.json",
        Path(pipeline_directory) / ".replay-runtime" / "case_state.json",
    ):
        if path.exists():
            return _read_json(path), path.parent
    raise ComparativeTestError("The completed isolated adventure is unavailable.")


def _scene_tts_request_limit(turns, has_listening_puzzle=False):
    unique_speakers = {
        turn.get("speaker") for turn in turns
        if isinstance(turn, dict) and isinstance(turn.get("speaker"), str)
    }
    if not turns:
        raise ComparativeTestError("The selected scene has no generated dialogue.")
    request_limit = len(turns) * 4 + 8
    if len(unique_speakers) == 2:
        request_limit += 2
    if has_listening_puzzle:
        request_limit += 4
    return request_limit


def _write_audio_comparison_report(run_directory):
    run_directory = Path(run_directory)
    manifest_path = run_directory / "run-manifest.json"
    manifest = _read_json(manifest_path)
    label_for_pipeline = {
        pipeline: label
        for label, pipeline in manifest.get("blind_labels", {}).items()
    }
    reports = []
    for path in sorted(run_directory.glob("pipelines/*/AUDIO/*/*/audio-report.json")):
        report = _read_json(path)
        pipeline = report.get("pipeline", "")
        audio_root = path.parent
        files = [
            f"[{name}](pipelines/{pipeline}/AUDIO/{report['scene_id']}/"
            f"{audio_root.name}/{details['filename']})"
            for name, details in report.get("output_files", {}).items()
        ]
        reports.append({
            "label": label_for_pipeline.get(pipeline, pipeline),
            "pipeline": pipeline,
            "scene_id": report.get("scene_id", ""),
            "attempt": audio_root.name,
            "status": (
                f"{report.get('status', 'unknown')}: "
                f"{report['error_category']}"
                if report.get("error_category")
                else report.get("status", "unknown")
            ),
            "tts_requests": report.get("actual_tts_request_count", ""),
            "estimated_cost": report.get("cost_estimate_usd"),
            "files": ", ".join(files),
            "audibility": report.get("listening_puzzle_audibility") or "",
        })
    lines = [
        "# Selective audio comparison",
        "",
        "Only owner-selected scenes appear here. Listening and subjective ratings",
        "are intentionally left to the owner; generated files are not treated as",
        "proof of speech clarity, character distinction, or clue audibility.",
        "",
        "| Blind label | Scene | Status / failure | TTS requests | Estimated USD | Recordings |",
        "| --- | --- | --- | ---: | ---: | --- |",
    ]
    for item in reports:
        lines.append(
            "| "
            + " | ".join(str(item[key] if item[key] is not None else "unknown")
                         for key in (
                             "label", "scene_id", "status", "tts_requests",
                             "estimated_cost", "files",
                         ))
            + " |"
        )
    lines.extend((
        "",
        "Failed attempts are listed with a sanitized category and remain in the",
        "journal; do not infer that a failed attempt was unbilled.",
        "",
        "## Owner listening notes",
        "",
        "| Blind label / scene | Clarity | Pace | Voice distinction | Character interaction |",
        "| --- | --- | --- | --- | --- |",
    ))
    for item in reports:
        lines.append(
            f"| {item['label']} / {item['scene_id']} |  |  |  |  |"
        )
    lines.extend((
        "",
        "| Blind label / scene | Music and effects | Clue intelligibility |",
        "| --- | --- | --- |",
    ))
    for item in reports:
        lines.append(f"| {item['label']} / {item['scene_id']} |  |  |")
    lines.extend((
        "",
        "A listening puzzle's sound order is shown in the answer-blind review",
        "export. Its audibility is not verified unless the owner listens to the",
        "speech-only and telephone-mixed recordings.",
        "",
        "Pricing uses provider-reported text/audio modality token counts and the",
        "listed Gemini API preview rates. It is an estimate, not the provider invoice;",
        "missing usage metadata, account tier, eligibility, and taxes can affect cost.",
        "Verify rates and existing project billing eligibility before authorization.",
        "",
    ))
    target = run_directory / "AUDIO-COMPARISON-REPORT.md"
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def _record_audio_attempt(path, attempt):
    _write_json(path, copy.deepcopy(attempt))


def _audio_usage_cost(journal):
    attempts = journal.get("attempts", []) if isinstance(journal, dict) else []
    current = _pricing_is_current(TTS_PRICING)
    estimate = 0.0
    priced_attempts = 0
    unpriced_attempts = 0
    for attempt in attempts if isinstance(attempts, list) else []:
        if not isinstance(attempt, dict):
            unpriced_attempts += 1
            continue
        usage = attempt.get("usage")
        model = attempt.get("model")
        if (
            not current
            or model not in TTS_PRICING["audio_output_usd_per_million_tokens"]
            or not isinstance(usage, dict)
        ):
            unpriced_attempts += 1
            continue

        def modality_tokens(field, modality):
            details = usage.get(field)
            if not isinstance(details, list):
                return None
            matching = [
                detail.get("tokenCount")
                for detail in details
                if isinstance(detail, dict) and detail.get("modality") == modality
            ]
            if not matching or any(
                type(value) is not int or value < 0 for value in matching
            ):
                return None
            return sum(matching)

        text_input_tokens = modality_tokens("promptTokensDetails", "TEXT")
        audio_output_tokens = modality_tokens("candidatesTokensDetails", "AUDIO")
        if text_input_tokens is None or audio_output_tokens is None:
            unpriced_attempts += 1
            continue
        estimate += (
            text_input_tokens
            * TTS_PRICING["text_input_usd_per_million_tokens"]
            + audio_output_tokens
            * TTS_PRICING["audio_output_usd_per_million_tokens"][model]
        ) / 1_000_000
        priced_attempts += 1
    return {
        "estimated_usd": (
            round(estimate, 6)
            if priced_attempts and unpriced_attempts == 0
            else None
        ),
        "partial_estimate_usd": round(estimate, 6) if priced_attempts else None,
        "priced_attempts": priced_attempts,
        "unpriced_attempts": unpriced_attempts,
        "pricing_current": current,
    }


def _saved_audio_report(audio_directory, scene, pipeline, manifest):
    files = {
        "dialogue_original_24khz": (
            audio_directory / "dialogue-original-24khz.wav", 24000
        ),
        "telephone_speech_only": (
            audio_directory / "telephone-speech-only.wav", 8000
        ),
        "telephone_mixed": (
            audio_directory / "telephone-mixed.wav", 8000
        ),
    }
    if not all(path.is_file() for path, _rate in files.values()):
        raise ComparativeTestError(
            "This audio attempt is incomplete and may have incurred charges. "
            "Keep its files and journal; only a separately authorized attempt "
            "may make further provider requests."
        )
    durations = {}
    output_files = {}
    for name, (path, sample_rate) in files.items():
        try:
            with wave.open(str(path), "rb") as wav_file:
                if (
                    wav_file.getnchannels() != 1
                    or wav_file.getsampwidth() != 2
                    or wav_file.getframerate() != sample_rate
                    or wav_file.getnframes() <= 0
                ):
                    raise ComparativeTestError(
                        "A saved audio recording failed format validation."
                    )
                durations[name] = round(
                    wav_file.getnframes() / sample_rate, 3
                )
        except (OSError, EOFError, wave.Error) as error:
            raise ComparativeTestError(
                "A saved audio recording cannot be validated."
            ) from error
        output_files[name] = {
            "filename": path.name,
            "size_bytes": path.stat().st_size,
        }
    journal_path = audio_directory / "tts-request-journal.json"
    journal = _read_json(journal_path) if journal_path.exists() else {}
    attempts = journal.get("attempts", [])
    attempts = attempts if isinstance(attempts, list) else []
    cost = _audio_usage_cost(journal)
    return {
        "status": "passed",
        "resumed_from_saved_recordings": True,
        "scene_id": scene["scene_id"],
        "pipeline": pipeline,
        "maximum_authorized_requests": journal.get(
            "maximum_authorized_requests"
        ),
        "actual_tts_request_count": len(attempts),
        "successful_tts_requests": sum(
            item.get("status") == "succeeded"
            for item in attempts if isinstance(item, dict)
        ),
        "failed_tts_requests": sum(
            item.get("status") == "failed"
            for item in attempts if isinstance(item, dict)
        ),
        "uncertain_tts_requests": sum(
            item.get("status") == "in_progress"
            for item in attempts if isinstance(item, dict)
        ),
        "actual_audio_durations_seconds": durations,
        "output_files": output_files,
        "output_file_size_bytes": sum(
            item["size_bytes"] for item in output_files.values()
        ),
        "audio_cue_count": scene.get("audio_cue_count", 0),
        "listening_puzzle": scene.get("listening_puzzle", False),
        "listening_puzzle_audibility": (
            "Scheduled evidence was rendered but human audibility is not "
            "independently verified."
            if scene.get("listening_puzzle")
            else None
        ),
        "cost_estimate_usd": cost["estimated_usd"],
        "partial_cost_estimate_usd": cost["partial_estimate_usd"],
        "cost_priced_attempts": cost["priced_attempts"],
        "cost_unpriced_attempts": cost["unpriced_attempts"],
        "tts_pricing": TTS_PRICING,
        "cost_note": (
            "Token-based estimate using the listed Gemini API preview rates and "
            "provider-reported text/audio modality tokens. It is not the invoice; "
            "billing tier, account eligibility, taxes, and other usage can differ. "
            "An absent usage detail leaves that attempt unpriced."
        ),
        "audio_catalogue_sha256": manifest.get(
            "audio_catalogue_sha256"
        ),
    }


def remix_saved_scene_offline(
    *,
    run_directory,
    pipeline,
    scene_id,
    attempt_id,
    results_root,
):
    """Create a new local mix from saved telephone speech without provider calls."""
    run_directory = Path(run_directory).expanduser().resolve()
    results_root = Path(results_root).expanduser().resolve()
    try:
        run_directory.relative_to(results_root)
    except ValueError:
        raise ComparativeTestError(
            "The selected comparison is outside the configured results folder."
        ) from None

    manifest = _read_json(run_directory / "run-manifest.json")
    if (
        not isinstance(pipeline, str)
        or not re.fullmatch(r"[a-z0-9_-]{1,48}", pipeline)
        or pipeline not in manifest.get("pipelines", [])
    ):
        raise ComparativeTestError(
            "The selected pipeline is not part of this comparison."
        )
    match = re.fullmatch(r"stage-(\d{2})", scene_id)
    if match is None:
        raise ComparativeTestError(
            "Offline remixing is available only for saved investigation stages."
        )
    stage_index = int(match.group(1)) - 1
    pipeline_directory = run_directory / "pipelines" / pipeline
    try:
        pipeline_directory.resolve().relative_to(run_directory)
    except ValueError:
        raise ComparativeTestError(
            "The selected pipeline artifacts are outside this comparison."
        ) from None
    state, _runtime_directory = _load_state_for_pipeline(pipeline_directory)
    stages = state.get("case", {}).get("stages", [])
    if not isinstance(stages, list) or not 0 <= stage_index < len(stages):
        raise ComparativeTestError(
            "The selected saved stage is unavailable; its source data was preserved."
        )

    audio_directory = (
        pipeline_directory / "AUDIO" / scene_id / attempt_id
    ).resolve()
    try:
        audio_directory.relative_to(run_directory)
    except ValueError:
        raise ComparativeTestError(
            "The selected saved audio is outside this comparison."
        ) from None
    speech_path = audio_directory / "telephone-speech-only.wav"
    if not speech_path.is_file():
        raise ComparativeTestError(
            "The saved telephone speech-only WAV is unavailable. No speech was "
            "regenerated and no source recording was changed."
        )
    try:
        speech_path.resolve(strict=True).relative_to(run_directory)
    except (OSError, ValueError):
        raise ComparativeTestError(
            "The saved speech WAV is outside this comparison or unavailable."
        ) from None
    try:
        with wave.open(str(speech_path), "rb") as wav_file:
            if (
                wav_file.getnchannels() != 1
                or wav_file.getsampwidth() != 2
                or wav_file.getframerate() != audio_mixer.SAMPLE_RATE
                or wav_file.getnframes() <= 0
                or wav_file.getnframes()
                > audio_mixer.SAMPLE_RATE * audio_mixer.MAX_MIX_DURATION_SECONDS
            ):
                raise ComparativeTestError(
                    "The saved speech WAV is not valid, bounded mono 8 kHz, "
                    "16-bit audio."
                )
    except (OSError, EOFError, wave.Error) as error:
        raise ComparativeTestError(
            "The saved speech WAV could not be read; it was preserved."
        ) from error

    library_root = _resolve_frozen_audio_library(
        run_directory, results_root, manifest
    )
    catalogue_path = library_root / "catalog.v1.json"
    catalogue_sha256 = hashlib.sha256(catalogue_path.read_bytes()).hexdigest()
    expected_catalogue_sha256 = manifest.get("audio_catalogue_sha256")
    if (
        not isinstance(expected_catalogue_sha256, str)
        or catalogue_sha256 != expected_catalogue_sha256
    ):
        raise ComparativeTestError(
            "The saved audio catalogue does not match the comparison's frozen "
            "catalogue fingerprint. Preserve the source and restore the original "
            "comparison snapshot before remixing."
        )

    library = audio_library.AudioLibrary(library_root, seed=False)
    stage = stages[stage_index]
    with (
        patch.object(engine, "AUDIO_LIBRARY", library),
        patch.object(engine, "AUDIO_PRODUCTION_ENABLED", True),
    ):
        cues = engine._snapshot_stage_audio_cues(
            state, stage, stage_index, "offline-remix"
        )

    settings = {
        "music_enabled": True,
        "ambience_enabled": True,
        "sound_effects_enabled": True,
        "speech_only": False,
        "overall_background_gain_db": 0.0,
    }
    source_bytes = speech_path.read_bytes()
    diagnostics = {}
    mixed_bytes = audio_mixer.mix_telephone_wav(
        source_bytes,
        cues,
        library,
        settings=settings,
        diagnostics=diagnostics,
    )
    journal_path = audio_directory / "tts-request-journal.json"
    previous_requests_known = journal_path.is_file()
    previous_journal = (
        _read_json(journal_path) if previous_requests_known else {}
    )
    previous_attempts = previous_journal.get("attempts", [])
    if not isinstance(previous_attempts, list):
        raise ComparativeTestError(
            "The saved TTS request journal is malformed; preserve the audio "
            "attempt and review its billing history before continuing."
        )
    confirmed_previous_requests = sum(
        isinstance(attempt, dict)
        and attempt.get("status") in {"succeeded", "failed"}
        for attempt in previous_attempts
    )
    uncertain_previous_submissions = sum(
        isinstance(attempt, dict)
        and attempt.get("status") == "in_progress"
        for attempt in previous_attempts
    )
    uncertain_previous_requests = sum(
        isinstance(attempt, dict)
        and (
            attempt.get("status") == "in_progress"
            or attempt.get("billing_status") == "uncertain_until_response"
        )
        for attempt in previous_attempts
    )
    saved_audio_report_path = audio_directory / "audio-report.json"
    saved_audio_report = {}
    saved_audio_report_status = "not_saved"
    if saved_audio_report_path.is_file():
        try:
            saved_audio_report = _read_json(saved_audio_report_path)
            saved_audio_report_status = "available"
        except ComparativeTestError:
            saved_audio_report_status = "unreadable; estimate unavailable"
    prior_estimate = saved_audio_report.get("partial_cost_estimate_usd")
    if (
        isinstance(prior_estimate, bool)
        or not isinstance(prior_estimate, (int, float))
        or prior_estimate < 0
    ):
        prior_estimate = None
    remix_root = audio_directory / "OFFLINE-REMIX"
    remix_root.mkdir(parents=True, exist_ok=True)
    try:
        remix_root.resolve().relative_to(run_directory)
    except ValueError:
        raise ComparativeTestError(
            "The offline remix output folder is outside this comparison."
        ) from None
    remix_directory = remix_root / (
        time.strftime("%Y%m%d-%H%M%S", time.localtime())
        + "-"
        + uuid.uuid4().hex[:8]
    )
    remix_directory.mkdir()
    output_path = remix_directory / "telephone-remixed-local.wav"
    temporary_path = output_path.with_name(output_path.name + ".tmp")
    report_path = remix_directory / "offline-remix-report.json"
    report_text_path = remix_directory / "offline-remix-report.txt"
    try:
        temporary_path.write_bytes(mixed_bytes)
        os.replace(temporary_path, output_path)
        with wave.open(str(output_path), "rb") as wav_file:
            duration_seconds = round(
                wav_file.getnframes() / wav_file.getframerate(), 3
            )
        report = {
            "operation_status": "completed",
            "asset_status": "remixed_locally",
            "operation": "offline_saved_speech_remix",
            "run_id": manifest.get("run_id"),
            "pipeline": pipeline,
            "scene_id": scene_id,
            "attempt_id": attempt_id,
            "provider_requests": 0,
            "previous_submitted_tts_requests": (
                confirmed_previous_requests if previous_requests_known else None
            ),
            "previous_journaled_tts_attempts": (
                len(previous_attempts) if previous_requests_known else None
            ),
            "previous_submission_uncertain_attempts": (
                uncertain_previous_submissions
                if previous_requests_known
                else None
            ),
            "previous_billing_uncertain_requests": (
                uncertain_previous_requests if previous_requests_known else None
            ),
            "previous_known_list_price_estimate_usd": (
                prior_estimate
            ),
            "previous_audio_report_status": saved_audio_report_status,
            "previous_billing_certainty": (
                "uncertain"
                if uncertain_previous_requests
                else "provider responses recorded; provider invoice not verified"
                if previous_requests_known
                else "unknown; no request journal was saved"
            ),
            "speech_regenerated": False,
            "source_path": str(speech_path),
            "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
            "source_preserved": True,
            "audio_catalogue_sha256": catalogue_sha256,
            "selected_cues": [
                {
                    "asset_id": cue.get("asset_id"),
                    "revision": cue.get("revision"),
                    "category": cue.get("category"),
                    "placement": cue.get("placement"),
                }
                for cue in cues
            ],
            "mix_diagnostics": diagnostics,
            "output_path": str(output_path),
            "output_sha256": hashlib.sha256(mixed_bytes).hexdigest(),
            "duration_seconds": duration_seconds,
            "next_action": (
                "Listen to the local derivative. The original speech-only WAV "
                "and saved audio attempts remain unchanged."
            ),
            "report_path": str(report_text_path),
        }
        report_text_path.write_text(
            "\n".join((
                "BooMyers offline audio remix report",
                "Operation status: completed",
                "Asset status: remixed locally",
                f"Run: {manifest.get('run_id', 'unknown')}",
                f"Pipeline: {pipeline}",
                f"Stage: {scene_id}",
                f"Provider requests: 0",
                "Prior submitted TTS requests: "
                f"{report['previous_submitted_tts_requests']}",
                "Prior journaled TTS attempts: "
                f"{report['previous_journaled_tts_attempts']}",
                "Prior submission-uncertain attempts: "
                f"{report['previous_submission_uncertain_attempts']}",
                "Prior billing-uncertain requests: "
                f"{report['previous_billing_uncertain_requests']}",
                "Prior known list-price estimate (not an invoice): "
                f"{report['previous_known_list_price_estimate_usd']}",
                f"Prior billing certainty: {report['previous_billing_certainty']}",
                "Prior audio report: "
                f"{report['previous_audio_report_status']}",
                "Speech regenerated: no",
                f"Source preserved: {speech_path}",
                f"Local derivative: {output_path}",
                f"Duration: {duration_seconds} seconds",
                f"Next action: {report['next_action']}",
                "",
            )),
            encoding="utf-8",
        )
        _write_json(report_path, report)
        return report
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def synthesize_representative_scene(
    *,
    run_directory,
    pipeline,
    scene_id,
    api_key,
    results_root,
    confirmation=None,
    review_confirmation=None,
    attempt_id="attempt-01",
    maximum_authorized_requests=None,
):
    run_directory = Path(run_directory)
    manifest = _read_json(run_directory / "run-manifest.json")
    if pipeline not in manifest.get("pipelines", []):
        raise ComparativeTestError("That pipeline is not part of this comparison.")
    pipeline_directory = run_directory / "pipelines" / pipeline
    generation_report = _read_json(pipeline_directory / "report.json")
    if generation_report.get("status") != "passed":
        raise ComparativeTestError(
            "Only a successfully generated and validated adventure can be synthesized."
        )
    state, runtime_directory = _load_state_for_pipeline(pipeline_directory)
    case = state.get("case", {})
    scene = next(
        (
            candidate for candidate in representative_scene_candidates(case)
            if candidate["scene_id"] == scene_id
        ),
        None,
    )
    if scene is None:
        raise ComparativeTestError("The selected representative scene is unavailable.")
    stage_index = (
        int(scene_id.partition("-")[2]) - 1
        if scene_id.startswith("stage-")
        else None
    )
    stage = (
        case["stages"][stage_index]
        if stage_index is not None and 0 <= stage_index < len(case["stages"])
        else None
    )
    ending_options = (
        engine._terminal_ending_dialogue_options(state, "success")
        if stage is None
        else {}
    )
    turns = (
        engine._stage_dialogue_turns(stage, state.get("villain_name"))
        if stage is not None
        else ending_options.get("dialogue_turns")
        or case.get("success_ending_dialogue", [])
    )
    if not isinstance(turns, list) or not turns:
        if stage is None and isinstance(case.get("victory_caller"), str):
            turns = [{
                "speaker": case.get("villain_name", "The caller"),
                "text": case["victory_caller"],
            }]
        else:
            raise ComparativeTestError("The selected scene has no usable dialogue.")
    has_listening_puzzle = bool(
        stage and (stage.get("sound_puzzle") or stage.get("countable_audio_clue"))
    )
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,48}", attempt_id):
        raise ComparativeTestError("The audio attempt identifier is invalid.")
    audio_directory = pipeline_directory / "AUDIO" / scene_id / attempt_id
    saved_report = audio_directory / "audio-report.json"
    if saved_report.exists():
        existing = _read_json(saved_report)
        if existing.get("status") == "passed":
            existing.update(
                _saved_audio_report(audio_directory, scene, pipeline, manifest)
            )
            _write_json(saved_report, existing)
            _write_audio_comparison_report(run_directory)
            return existing
        raise ComparativeTestError(
            "This audio attempt is incomplete and may have incurred charges. "
            "Do not repeat it automatically; use a separately authorized attempt."
        )
    if audio_directory.exists():
        recovered = _saved_audio_report(
            audio_directory, scene, pipeline, manifest
        )
        _write_json(saved_report, recovered)
        _write_audio_comparison_report(run_directory)
        return recovered
    if review_confirmation != "REVIEWED":
        raise PermissionError(
            "Review the written materials first and enter REVIEWED."
        )
    if confirmation != "RUN AUDIO":
        raise PermissionError("Explicit RUN AUDIO confirmation is required.")
    if not isinstance(api_key, str) or not api_key.strip():
        raise ComparativeTestError("A Gemini API key is required.")
    request_limit = _scene_tts_request_limit(turns, has_listening_puzzle)
    if (
        type(maximum_authorized_requests) is not int
        or not 1 <= maximum_authorized_requests <= request_limit
    ):
        raise ComparativeTestError(
            f"Review the scene plan and authorize between 1 and {request_limit} "
            "provider attempts."
        )
    request_limit = maximum_authorized_requests
    audio_directory.mkdir(mode=0o700, parents=True)
    if os.name == "posix":
        os.chmod(audio_directory, 0o700)
    report_path = audio_directory / "audio-report.json"
    journal_path = audio_directory / "tts-request-journal.json"
    attempts = []
    request_started = 0
    request_succeeded = 0
    request_failed = 0
    request_durations = []
    real_api_post = engine.api_post
    real_apply_local_audio_mix = engine._apply_local_audio_mix
    real_build_final_call_wav = engine.build_final_call_wav
    library_root = Path(results_root) / manifest["audio_library_relative_path"]
    library = audio_library.AudioLibrary(library_root, seed=False)
    runtime_directory = audio_directory / "render-runtime"
    media_directory = audio_directory / "render-media"
    runtime_directory.mkdir(mode=0o700)
    media_directory.mkdir(mode=0o700)
    if os.name == "posix":
        os.chmod(runtime_directory, 0o700)
        os.chmod(media_directory, 0o700)

    def measured_tts_api_post(model, payload, request_key, **kwargs):
        nonlocal request_started, request_succeeded, request_failed
        if model not in {engine.TTS_PRIMARY_MODEL, engine.TTS_FALLBACK_MODEL}:
            raise RuntimeError("The representative scene selected an unexpected TTS model.")
        if request_started >= request_limit:
            raise RuntimeError("The approved representative scene request ceiling was reached.")
        request_started += 1
        attempt = {
            "request_number": request_started,
            "model": model,
            "status": "in_progress",
            "billing_status": "uncertain_until_response",
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        attempts.append(attempt)
        _record_audio_attempt(journal_path, {
            "schema_version": 1,
            "maximum_authorized_requests": request_limit,
            "attempts": attempts,
        })
        started = time.monotonic()
        try:
            response = real_api_post(model, payload, request_key, **kwargs)
        except Exception as error:
            duration = round(time.monotonic() - started, 3)
            request_durations.append(duration)
            request_failed += 1
            attempt.update({
                "status": "failed",
                "duration_seconds": duration,
                "error_category": production_live_test._sanitized_error(error).get(
                    "category", "unexpected_error"
                ),
            })
            _record_audio_attempt(journal_path, {
                "schema_version": 1,
                "maximum_authorized_requests": request_limit,
                "attempts": attempts,
            })
            raise
        duration = round(time.monotonic() - started, 3)
        request_durations.append(duration)
        request_succeeded += 1
        usage = (
            response.get("usageMetadata")
            if isinstance(response, dict)
            and isinstance(response.get("usageMetadata"), dict)
            else None
        )
        attempt.update({
            "status": "succeeded",
            "billing_status": "provider_response_received",
            "duration_seconds": duration,
            "usage": usage,
        })
        _record_audio_attempt(journal_path, {
            "schema_version": 1,
            "maximum_authorized_requests": request_limit,
            "attempts": attempts,
        })
        return response

    speech_only_mix_durations = []
    local_mix_durations = []
    speech_only_mix_diagnostics = []
    local_mix_diagnostics = []
    mix_diagnostics = {}
    captured_segments = []
    output_speech = audio_directory / "telephone-speech-only.wav"
    output_mixed = audio_directory / "telephone-mixed.wav"
    output_original = audio_directory / "dialogue-original-24khz.wav"
    active_library = library

    def capture_source_segments(segments, *args, **kwargs):
        if not captured_segments:
            captured_segments.extend(
                (bytes(pcm), bool(add_patch))
                for pcm, add_patch in segments
            )
        return real_build_final_call_wav(segments, *args, **kwargs)

    def measured_local_mix(
        output_wav,
        audio_cues,
        settings,
        essential_sequence_pcm=None,
        segment_boundaries=(),
        segment_gaps=(),
        diagnostics=None,
    ):
        speech_wav = Path(output_wav).read_bytes()
        speech_started = time.monotonic()
        if essential_sequence_pcm is None and not audio_cues:
            speech_only_wav = speech_wav
            speech_only_diagnostic = {
                "status": "reused_speech_without_local_remix",
                "reason": "No cues or required sound sequence were supplied.",
                "cues": [],
            }
        else:
            speech_only_diagnostic = {}
            speech_only_wav = audio_mixer.mix_telephone_wav(
                speech_wav,
                [],
                active_library,
                settings={**settings, "speech_only": True},
                segment_boundaries=segment_boundaries,
                segment_gaps=segment_gaps,
                essential_sequence_pcm=essential_sequence_pcm,
                diagnostics=speech_only_diagnostic,
            )
        speech_only_mix_diagnostics.append(speech_only_diagnostic)
        output_speech.write_bytes(speech_only_wav)
        speech_only_mix_durations.append(
            round(time.monotonic() - speech_started, 3)
        )

        mix_started = time.monotonic()
        result = real_apply_local_audio_mix(
            output_wav,
            audio_cues,
            settings,
            essential_sequence_pcm=essential_sequence_pcm,
            segment_boundaries=segment_boundaries,
            segment_gaps=segment_gaps,
            diagnostics=diagnostics,
        )
        local_mix_diagnostics.append(copy.deepcopy(diagnostics or {}))
        local_mix_durations.append(round(time.monotonic() - mix_started, 3))
        return result

    def write_original_dialogue():
        if not captured_segments:
            raise ComparativeTestError(
                "The production renderer did not retain the selected scene speech."
            )
        silence = lambda seconds: b"\x00\x00" * round(24000 * seconds)
        pcm_parts = [silence(0.45)]
        for index, (pcm, add_patch) in enumerate(captured_segments):
            if index:
                pcm_parts.append(
                    engine.synth_switchboard_patch_pcm24k()
                    if add_patch
                    else silence(0.35)
                )
            pcm_parts.append(pcm)
        engine.write_wav_24k(str(output_original), b"".join(pcm_parts))

    def render_scene():
        theme = engine.THEMES[state["theme_code"]]
        mix_settings = {
            "music_enabled": True,
            "ambience_enabled": True,
            "sound_effects_enabled": True,
            "speech_only": False,
            "overall_background_gain_db": 0.0,
        }
        if stage is not None:
            scene_state = copy.deepcopy(state)
            scene_state["current_stage"] = stage_index
            operator_line = (
                case.get("operator_intro")
                if stage_index == 0
                else (
                    f"Clue {stage_index + 1} of {len(case.get('stages', []))}. "
                    "Listen carefully, and take your time."
                )
            )
            engine._render_case_stage(
                scene_state,
                api_key,
                operator_line,
                theme,
                str(output_mixed),
                update_latest=False,
                write_fallback=False,
                mix_settings=mix_settings,
                mix_diagnostics=mix_diagnostics,
            )
            return

        cue_snapshots = engine._snapshot_ending_audio_cues(
            state, "success", uuid.uuid4().hex
        )
        dialogue_options = {}
        structured_options = engine._terminal_ending_dialogue_options(
            state, "success"
        )
        if structured_options:
            dialogue_options["dialogue_turns"] = structured_options[
                "dialogue_turns"
            ]
            dialogue_options["speaker_profiles"] = structured_options[
                "speaker_profiles"
            ]
        engine.render_call(
            api_key,
            op_text=case.get("victory_operator"),
            caller_text=(
                None if structured_options else case.get("victory_caller")
            ),
            caller_voice=theme["voice"],
            caller_style=theme["voice_style"],
            sfx_tag=theme.get("sfx_tag"),
            output_wav=str(output_mixed),
            update_latest=False,
            write_fallback=False,
            audio_cues=cue_snapshots,
            performance_directions=case.get(
                "success_ending_production_directions", []
            ),
            mix_settings=mix_settings,
            mix_diagnostics=mix_diagnostics,
            **dialogue_options,
        )

    audio_started_at = time.monotonic()
    failure = None
    report = {
        "status": "in_progress",
        "scene_id": scene_id,
        "pipeline": pipeline,
        "maximum_authorized_requests": request_limit,
        "tts_models": [engine.TTS_PRIMARY_MODEL, engine.TTS_FALLBACK_MODEL],
        "cost_estimate_usd": None,
        "cost_note": (
            "No verified account-specific TTS price is available in this report; "
            "provider request counts are not a monetary billing estimate."
        ),
    }

    def record_journal():
        _record_audio_attempt(
            journal_path,
            {
                "schema_version": 1,
                "run_id": manifest["run_id"],
                "pipeline": pipeline,
                "scene_id": scene_id,
                "attempt_id": attempt_id,
                "maximum_authorized_requests": request_limit,
                "attempts": attempts,
            },
        )

    record_journal()
    engine_config = {
        "BASE_DIR": str(runtime_directory),
        "MEDIA_DIR": str(media_directory),
        "OUTPUT_WAV": str(media_directory / "last_call.wav"),
        "FALLBACK_TXT": str(media_directory / "last_fallback.txt"),
        "AUDIO_LIBRARY": library,
        "AUDIO_PRODUCTION_ENABLED": True,
        "AUDIO_MIX_SETTINGS": {
            "music_enabled": True,
            "ambience_enabled": True,
            "sound_effects_enabled": True,
            "speech_only": False,
            "overall_background_gain_db": 0.0,
        },
    }
    try:
        with ExitStack() as patch_stack:
            patch_stack.enter_context(
                patch.object(engine, "api_post", side_effect=measured_tts_api_post)
            )
            patch_stack.enter_context(
                patch.object(
                    engine, "_apply_local_audio_mix", side_effect=measured_local_mix
                )
            )
            patch_stack.enter_context(
                patch.object(
                    engine,
                    "build_final_call_wav",
                    side_effect=capture_source_segments,
                )
            )
            for name, value in engine_config.items():
                patch_stack.enter_context(patch.object(engine, name, value))
            render_scene()
            write_original_dialogue()
    except Exception as error:
        failure = production_live_test._sanitized_error(error)
    report.update({
        "status": "failed" if failure else "passed",
        "error_category": failure.get("category") if failure else None,
        "actual_tts_request_count": request_started,
        "successful_tts_requests": request_succeeded,
        "failed_tts_requests": request_failed,
        "tts_request_durations_seconds": request_durations,
        "generation_and_render_duration_seconds": round(
            time.monotonic() - audio_started_at, 3
        ),
        "speech_only_local_mix_duration_seconds": speech_only_mix_durations,
        "local_mix_duration_seconds": local_mix_durations,
        "speech_only_mix_diagnostics": speech_only_mix_diagnostics,
        "local_mix_diagnostics": local_mix_diagnostics,
        "mix_diagnostics": mix_diagnostics,
        "mix_contribution_note": (
            "Measured cue contributions are isolated post-headroom sample levels; "
            "they do not establish perceptual audibility. Owner listening remains "
            "required."
        ),
        "actual_audio_durations_seconds": {},
        "output_files": {},
        "audio_cue_count": scene.get("audio_cue_count", 0),
        "listening_puzzle": scene.get("listening_puzzle", False),
        "listening_puzzle_audibility": (
            "Scheduled evidence was rendered but human audibility is not "
            "independently verified."
            if scene.get("listening_puzzle")
            else None
        ),
    })
    if not failure:
        for name, path in (
            ("dialogue_original_24khz", output_original),
            ("telephone_speech_only", output_speech),
            ("telephone_mixed", output_mixed),
        ):
            if not path.is_file():
                report["status"] = "failed"
                report["error_category"] = "rendered_audio_missing"
                break
            with wave.open(str(path), "rb") as wav_file:
                report["actual_audio_durations_seconds"][name] = round(
                    wav_file.getnframes() / wav_file.getframerate(), 3
                )
            report["output_files"][name] = {
                "filename": path.name,
                "size_bytes": path.stat().st_size,
            }
    report["output_file_size_bytes"] = sum(
        item["size_bytes"] for item in report["output_files"].values()
    )
    report["audio_catalogue_sha256"] = manifest.get(
        "audio_catalogue_sha256"
    )
    cost = _audio_usage_cost({"attempts": attempts})
    report.update({
        "cost_estimate_usd": cost["estimated_usd"],
        "partial_cost_estimate_usd": cost["partial_estimate_usd"],
        "cost_priced_attempts": cost["priced_attempts"],
        "cost_unpriced_attempts": cost["unpriced_attempts"],
        "tts_pricing": TTS_PRICING,
        "cost_note": (
            "Token-based estimate using the listed Gemini API preview rates and "
            "provider-reported text/audio modality tokens. It is not the invoice; "
            "billing tier, account eligibility, taxes, and other usage can differ. "
            "An absent usage detail leaves that attempt unpriced."
        ),
    })
    report["generated_at"] = time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
    )
    _write_json(saved_report, report)
    record_journal()
    _write_audio_comparison_report(run_directory)
    if report["status"] != "passed":
        raise ComparativeTestError(
            "Representative audio did not complete successfully "
            f"({report.get('error_category') or 'audio_output_invalid'}). "
            "The journal records the attempt; use a new separately approved "
            "attempt identifier if another request is appropriate."
        )
    return report


def _owner_api_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        key = getpass.getpass("Gemini API key (hidden; not saved): ").strip()
    if not key:
        raise ComparativeTestError("No Gemini API key was supplied.")
    return key


def export_audio_library_bundle(library, destination):
    return audio_library.export_audio_library_bundle(library, destination)


def import_audio_library_bundle(library, source):
    return audio_library.import_audio_library_bundle(library, source)


def _choose(prompt, options):
    print(prompt)
    for index, option in enumerate(options, start=1):
        print(f"  {index}. {option}")
    while True:
        response = input("Choose a number: ").strip()
        if response.isdigit() and 1 <= int(response) <= len(options):
            return int(response) - 1
        print("Enter one of the listed numbers.")


def _ask_theme_and_difficulty():
    matrix = [
        ("11", 1, "Save Santa — Level 1"),
        ("31", 2, "Sherlock Holmes — Level 2"),
        ("28", 3, "Silent Hill — Level 3"),
    ]
    choices = [item[2] for item in matrix] + [
        "Choose any theme and difficulty",
        "Random Surprise and choose difficulty",
    ]
    selected = _choose("Select one independent comparison:", choices)
    if selected < len(matrix):
        return matrix[selected][0], matrix[selected][1]
    if selected == len(matrix) + 1:
        theme_code = "50"
    else:
        theme_codes = sorted(
            (
                code
                for code in engine.THEMES
                if code in creative_resources.THEME_ID_BY_DIAL_CODE
                and creative_resources.THEME_PROFILES[
                    creative_resources.THEME_ID_BY_DIAL_CODE[code]
                ].get("selectable") is True
            ),
            key=lambda code: creative_resources.THEME_ID_BY_DIAL_CODE.get(
                code, ""
            ),
        )
        theme_options = [
            f"{creative_resources.THEME_PROFILES[creative_resources.THEME_ID_BY_DIAL_CODE[code]]['display_name']} "
            f"(dial code {code})"
            for code in theme_codes
        ]
        theme_options.append("Random Surprise")
        theme_choice = _choose("Select one of the available themes:", theme_options)
        theme_code = (
            "50" if theme_choice == len(theme_codes) else theme_codes[theme_choice]
        )
    difficulty = _choose(
        "Select adult puzzle difficulty:",
        [
            f"Level {level} — {profile['name']}"
            for level, profile in engine.DIFFICULTY_PROFILES.items()
        ],
    ) + 1
    return theme_code, difficulty


def _choose_private_profile():
    path = input(
        "Private profile JSON path (Enter to use no private household details): "
    ).strip()
    if not path:
        return None
    return load_private_profile(path)


def _choose_interpretation(theme_code, private_profile):
    resolved_code, context = _creative_context(theme_code, None, private_profile)
    theme_id = context["theme_id"]
    variants = creative_resources.THEME_PROFILES[theme_id]["variants"]
    options = [
        f"{item['label']} [{item['interpretation_id']}]"
        for item in variants
    ]
    options.insert(0, f"Keep selected: {context['selected_variant']['label']}")
    selected = _choose("Select a fair shared interpretation:", options)
    if selected:
        interpretation_id = variants[selected - 1]["interpretation_id"]
        resolved_code, context = _creative_context(
            resolved_code, interpretation_id, private_profile
        )
    return resolved_code, context


def _print_selected_creative_context(context, private_profile):
    print(
        "Shared interpretation: "
        f"{context['selected_variant']['label']} "
        f"({context['selected_variant']['interpretation_id']})"
    )
    print(
        "Shared opposing force: "
        f"{context['selected_antagonist']['name']}"
    )
    print("Selected character profiles:")
    for character in context["characters"]:
        speaker = character["display_name"]
        voice = engine.voice_profile_for_character(
            speaker, context, private_profile
        )
        print(f"  - {speaker}: {voice['voice']} — {voice['style']}")


def _run_text_comparison(results_root):
    requested_theme_code, difficulty = _ask_theme_and_difficulty()
    private_profile = _choose_private_profile()
    theme_code, context = _choose_interpretation(
        requested_theme_code, private_profile
    )
    pipeline_choice = _choose(
        "Select generation pipeline(s):",
        [
            "Both, as a fair blind comparison",
            "Production only",
            "Modular experimental only",
        ],
    )
    pipelines = (
        ("production", "modular_experimental"),
        ("production",),
        ("modular_experimental",),
    )[pipeline_choice]
    request_policy_choice = _choose(
        "Select the request ceiling for this comparison:",
        [
            "Strict standard ceilings: production 2, modular 5",
            "Recovery-enabled ceilings: production 4, modular 7",
        ],
    )
    request_policy = (
        "strict" if request_policy_choice == 0 else "recovery-enabled"
    )
    _print_selected_creative_context(context, private_profile)
    plan = comparison_plan(
        theme_code,
        difficulty,
        pipelines,
        request_policy=request_policy,
    )
    library = diagnostic_audio_library(results_root)
    catalogue = _asset_catalogue_revision(library)
    print("\nFreeze the shared audio catalogue before paired text generation")
    print(
        f"  Available assets: {catalogue['available_asset_count']}; "
        f"catalogue SHA-256: {catalogue['sha256']}"
    )
    print(
        "  Prepare relevant procedural and free recordings first. Optional "
        "music is separate; only explicitly approved music already present in "
        "this catalogue will be shared with both pipelines."
    )
    if input(
        "After reviewing the catalogue, type AUDIO FROZEN to continue: "
    ).strip() != "AUDIO FROZEN":
        print("No provider request was made.")
        return {"status": "cancelled", "message": "Audio catalogue review was not confirmed."}
    print("\nPaid text-generation plan")
    print(f"  Theme: {plan['theme']} (requested dial code {requested_theme_code})")
    print(f"  Difficulty: {difficulty}")
    print(f"  Model: {plan['model']} / thinking {plan['thinking_level']}")
    print(f"  Request policy: {plan['request_policy']}")
    for action in plan["planned_generation_actions"]:
        print(
            f"  {action['pipeline']}: maximum "
            f"{action['maximum_text_requests']} submitted requests; "
            f"{action['recovery_requests_allowed']} recovery requests allowed"
        )
    print(
        f"  Total authorized ceiling: "
        f"{plan['maximum_authorized_text_requests']} submitted requests"
    )
    print(
        "  Recovery uses targeted corrections and may retry one confirmed "
        "HTTP 500/502/503 failure; billing-uncertain requests and unchanged "
        "validation failures are never repeated."
    )
    if plan["maximum_output_token_exposure_usd"] is None:
        print(
            "  Output-token list-price exposure estimate: unavailable; "
            "the pricing validity date has passed and rates must be reverified."
        )
    else:
        print(
            "  Output-token list-price exposure estimate: "
            f"US${plan['maximum_output_token_exposure_usd']:.4f}; prompt/input "
            "cost is unknown until provider usage is returned."
        )
    print(f"  Pricing source: {TEXT_PRICING['source']}")
    print(
        f"  Pricing checked {TEXT_PRICING['verified_date']}; valid through "
        f"{TEXT_PRICING['valid_through_date']}."
    )
    print("  Figures are USD, not converted to GBP; check the project's own billing.")
    print(
        "  No external project, billing, or API credential will be created or "
        "enabled by this tool."
    )
    print(
        "  Recommended first step: run one Save Santa / Level 1 paired "
        "comparison, then stop and check provider usage and actual billing "
        "before approving another pair."
    )
    print(f"  {plan['cost_note']}")
    if not _confirm_reverified_pricing(TEXT_PRICING, "text-generation"):
        print("No provider request was made.")
        return {"status": "cancelled", "message": "Pricing was not reverified."}
    if input(
        "\nTo authorize only this selected comparison, type RUN: "
    ).strip() != "RUN":
        print("No provider request was made.")
        return {"status": "cancelled", "message": "Paid comparison was not authorized."}
    api_key = _owner_api_key()

    def continue_after_failure(reports):
        failures = [
            f"{pipeline}: {report.get('error_category') or 'failed'}"
            for pipeline, report in reports.items()
            if report.get("status") != "passed"
        ]
        print("A pipeline failed: " + "; ".join(failures))
        return input(
            "Continue with the independent other pipeline? Type CONTINUE: "
        ).strip() == "CONTINUE"

    run_directory, reports, manifest = run_comparison(
        theme_code=theme_code,
        requested_theme_code=requested_theme_code,
        difficulty=difficulty,
        pipelines=pipelines,
        api_key=api_key,
        results_root=results_root,
        library=library,
        interpretation_id=context["selected_variant"]["interpretation_id"],
        private_profile=private_profile,
        confirmation="RUN",
        continue_after_failure=continue_after_failure,
        progress_callback=production_live_test._print_progress_update,
        creative_context=context,
        request_policy=request_policy,
    )
    print(f"\nComparison saved locally: {run_directory}")
    for pipeline, report in reports.items():
        print(
            f"  {pipeline}: {report['status']}; "
            f"{report['actual_request_count']} of "
            f"{report['maximum_request_count']} text requests"
        )
    print(
        "Spoiler-free summary and blind review exports are in the BLIND folder. "
        "Complete answers and editorial materials are in SPOILERS."
    )
    print(
        "Manifest status: "
        f"{manifest['status']}. Reopening results does not regenerate responses."
    )
    return {
        "status": manifest["status"],
        "result_location": str(run_directory),
        "pipeline_results": manifest.get("pipeline_results", {}),
    }


def _existing_comparison_directories(results_root):
    comparison_root = Path(results_root) / "comparisons"
    if not comparison_root.is_dir():
        return []
    return sorted(
        (
            path for path in comparison_root.iterdir()
            if path.is_dir() and (path / "run-manifest.json").is_file()
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )


def _choose_comparison_directory(results_root, prompt):
    directories = _existing_comparison_directories(results_root)
    if not directories:
        raise ComparativeTestError(
            "No saved comparison runs were found in the selected results folder."
        )
    labels = []
    for path in directories:
        try:
            manifest = _read_json(path / "run-manifest.json")
            labels.append(
                f"{path.name} — {manifest.get('theme_name', 'unknown theme')}, "
                f"difficulty {manifest.get('difficulty', '?')}, "
                f"{manifest.get('status', 'unknown status')}"
            )
        except (OSError, ValueError):
            labels.append(f"{path.name} — manifest needs review")
    labels.append("Enter a different comparison folder")
    selected = _choose(prompt, labels)
    if selected == len(directories):
        explicit = input(
            "Comparison folder to open (Enter to cancel): "
        ).strip()
        if not explicit:
            return None
        directory = Path(explicit).expanduser().resolve()
    else:
        directory = directories[selected].resolve()
    if not (directory / "run-manifest.json").is_file():
        raise ComparativeTestError(
            "The selected comparison folder has no valid run manifest."
        )
    return directory


def _offline_remix_saved_audio_action(results_root):
    run_directory = _choose_comparison_directory(
        results_root,
        "Select a comparison containing saved speech-only audio:",
    )
    if run_directory is None:
        return {
            "status": "cancelled",
            "message": "No comparison was selected.",
        }
    manifest = _read_json(run_directory / "run-manifest.json")
    pipelines = [
        pipeline
        for pipeline in manifest.get("pipelines", [])
        if (
            run_directory / "pipelines" / pipeline / "report.json"
        ).is_file()
    ]
    if not pipelines:
        raise ComparativeTestError(
            "No saved pipeline artifacts are available for offline remixing."
        )
    pipeline = pipelines[_choose("Select the saved pipeline:", pipelines)]
    pipeline_directory = run_directory / "pipelines" / pipeline
    state, _runtime_directory = _load_state_for_pipeline(pipeline_directory)
    scenes = representative_scene_candidates(state.get("case", {}))
    audio_root = pipeline_directory / "AUDIO"
    available_scenes = [
        scene for scene in scenes
        if scene["scene_id"].startswith("stage-")
        and any(
            path.is_dir()
            and (path / "telephone-speech-only.wav").is_file()
            for path in (audio_root / scene["scene_id"]).glob("*")
        )
    ]
    if not available_scenes:
        raise ComparativeTestError(
            "No saved investigation-stage speech-only WAVs were found. "
            "No TTS request was made."
        )
    scene = available_scenes[_choose(
        "Select the saved investigation stage to remix locally:",
        [
            f"{item['scene_id']} — {', '.join(item['speakers']) or 'saved dialogue'}"
            for item in available_scenes
        ],
    )]
    attempt_directories = sorted(
        (
            path for path in (audio_root / scene["scene_id"]).glob("*")
            if path.is_dir() and (path / "telephone-speech-only.wav").is_file()
        ),
        key=lambda path: path.name,
    )
    attempt_directory = attempt_directories[_choose(
        "Select the saved speech attempt; its source will remain unchanged:",
        [path.name for path in attempt_directories],
    )]
    report = remix_saved_scene_offline(
        run_directory=run_directory,
        pipeline=pipeline,
        scene_id=scene["scene_id"],
        attempt_id=attempt_directory.name,
        results_root=results_root,
    )
    print("Offline remix completed; no provider request was made.")
    print(f"Saved speech preserved: {report['source_path']}")
    print(f"Local remix: {report['output_path']}")
    print(f"Readable report: {report['report_path']}")
    return {
        "status": report["operation_status"],
        "asset_status": report["asset_status"],
        "actual_provider_requests": report["provider_requests"],
        "result_location": report["output_path"],
        "report_path": report["report_path"],
    }


def _resume_text_comparison(results_root):
    directory = _choose_comparison_directory(
        results_root,
        "Select a saved comparison for offline response validation:",
    )
    if directory is None:
        return {
            "status": "cancelled",
            "message": "No comparison was selected.",
        }
    manifest = _read_json(directory / "run-manifest.json")
    private_profile = None
    if manifest.get("personalisation_selected"):
        private_profile = _choose_private_profile()
        if private_profile is None:
            raise ComparativeTestError(
                "Select the same local private profile before resuming this run."
            )
    reports, manifest = resume_saved_comparison(directory, private_profile)
    saved_response_reuse_count = sum(
        item.get("saved_responses_reused", 0)
        for item in manifest.get("offline_assessments", {}).values()
        if isinstance(item, dict)
        and isinstance(item.get("saved_responses_reused", 0), int)
    )
    provider_requests_previously_submitted = sum(
        item.get("provider_requests_previously_submitted", 0)
        for item in manifest.get("offline_assessments", {}).values()
        if isinstance(item, dict)
        and isinstance(
            item.get("provider_requests_previously_submitted", 0), int
        )
    )
    billing_uncertain_previous_requests = sum(
        item.get("billing_uncertain_previous_requests", 0)
        for item in manifest.get("offline_assessments", {}).values()
        if isinstance(item, dict)
        and isinstance(
            item.get("billing_uncertain_previous_requests", 0), int
        )
    )
    print("Offline assessment completed; no provider request was made.")
    print(f"Saved responses reused offline: {saved_response_reuse_count}")
    print(f"Operation status: {manifest.get('status')}")
    print(f"Adventure status: {manifest.get('adventure_status', 'unknown')}")
    for pipeline in manifest.get("execution_order", []):
        report = reports.get(pipeline, {})
        assessment = manifest.get("offline_assessments", {}).get(pipeline, {})
        status = manifest.get("pipeline_results", {}).get(
            pipeline, report.get("status", "not recorded")
        )
        print(f"  {pipeline}: {status}")
        if assessment.get("processing_stage"):
            print(f"    Processing stage: {assessment['processing_stage']}")
        if "saved_responses_reused" in assessment:
            print(
                "    Saved responses reused offline: "
                f"{assessment['saved_responses_reused']}"
            )
        if assessment.get("assessment_artifact_directory"):
            print(
                "    Assessment artifacts: "
                f"{assessment['assessment_artifact_directory']}"
            )
    return {
        "status": manifest.get("status", "completed"),
        "adventure_status": manifest.get("adventure_status", "unknown"),
        "result_location": str(directory.resolve()),
        "saved_response_reuse_count": saved_response_reuse_count,
        "actual_provider_requests": 0,
        "provider_requests_previously_submitted": (
            provider_requests_previously_submitted
        ),
        "billing_uncertain_previous_requests": (
            billing_uncertain_previous_requests
        ),
        "billing_certainty": (
            "uncertain"
            if billing_uncertain_previous_requests
            else "prior requests journaled; provider invoice not verified"
        ),
        "pipeline_results": manifest.get("pipeline_results", {}),
        "offline_assessments": manifest.get("offline_assessments", {}),
        "items": [],
    }


def _export_android_review_action():
    run_directory = Path(
        input("Comparison folder to export: ").strip()
    ).expanduser()
    manifest = _read_json(run_directory / "run-manifest.json")
    private_profile = None
    if manifest.get("personalisation_selected"):
        private_profile = _choose_private_profile()
        if private_profile is None:
            print(
                "No packages were exported. The same local private profile is "
                "needed to remove its exact details from portable files."
            )
            return {"status": "cancelled", "message": "The required private profile was not selected."}
    packages = export_android_review_packages(run_directory, private_profile)
    if not packages:
        print("No completed case was ready for export.")
        return {"status": "not_needed", "message": "No completed case was ready for export."}
    print("Created three separate portable packages for each completed case:")
    for package in packages:
        print(f"  {package}")
    return {"status": "completed", "result_location": str(run_directory)}
    print(
        "Upload the ANSWER-BLIND package's Markdown evidence and scorecard "
        "to ChatGPT first. Keep EDITORIAL-SPOILERS separate until the independent "
        "written review is complete."
    )


def _select_scene(run_directory):
    manifest = _read_json(Path(run_directory) / "run-manifest.json")
    completed = []
    for pipeline in manifest.get("pipelines", []):
        report_path = (
            Path(run_directory) / "pipelines" / pipeline / "report.json"
        )
        if report_path.is_file() and _read_json(report_path).get("status") == "passed":
            completed.append(pipeline)
    if not completed:
        raise ComparativeTestError(
            "This comparison has no successfully generated adventure."
        )
    pipeline = completed[_choose("Select a completed pipeline:", completed)]
    state, _runtime = _load_state_for_pipeline(
        Path(run_directory) / "pipelines" / pipeline
    )
    scenes = representative_scene_candidates(state.get("case", {}))
    shortlist = recommended_listening_shortlist(state.get("case", {}))
    short_ids = [item["scene_id"] for item in shortlist]
    recommended = [scene for scene in scenes if scene["scene_id"] in short_ids]
    other_scenes = [scene for scene in scenes if scene["scene_id"] not in short_ids]
    scene_index = _choose(
        "Recommended listening shortlist (no other scenes are required):",
        [
            f"{scene['scene_id']} ({next(item['priority'] for item in shortlist if item['scene_id'] == scene['scene_id'])}, about "
            f"{scene['estimated_duration_seconds']} sec): "
            f"{', '.join(scene.get('suggested_purposes', [])) or 'story scene'} "
            f"— {', '.join(scene.get('speakers', []))}"
            for scene in recommended
        ] + (["Choose a different scene"] if other_scenes else []),
    )
    if scene_index == len(recommended):
        extra_index = _choose(
            "Choose one additional scene only if useful:",
            [
                f"{scene['scene_id']} (about {scene['estimated_duration_seconds']} sec): "
                f"{', '.join(scene.get('suggested_purposes', [])) or 'story scene'}"
                for scene in other_scenes
            ],
        )
        return manifest, pipeline, other_scenes[extra_index]
    return manifest, pipeline, recommended[scene_index]


def _run_audio_scene(results_root):
    run_directory = Path(
        input("Comparison folder containing the generated case: ").strip()
    ).expanduser()
    manifest, pipeline, scene = _select_scene(run_directory)
    scene_directory = (
        run_directory / "pipelines" / pipeline / "AUDIO" / scene["scene_id"]
    )
    existing_attempts = sorted(
        (
            path for path in scene_directory.iterdir()
            if path.is_dir() and re.fullmatch(r"attempt-[0-9]{2,3}", path.name)
        ),
        key=lambda path: path.name,
    ) if scene_directory.exists() else []
    successful_attempts = [
        path for path in existing_attempts
        if (path / "audio-report.json").is_file()
        and _read_json(path / "audio-report.json").get("status") == "passed"
    ]
    if successful_attempts:
        selected_attempt = successful_attempts[
            _choose(
                "A successful recording already exists; choose one to reopen "
                "without another provider request:",
                [path.name for path in successful_attempts],
            )
        ]
        report = synthesize_representative_scene(
            run_directory=run_directory,
            pipeline=pipeline,
            scene_id=scene["scene_id"],
            api_key="",
            results_root=results_root,
            attempt_id=selected_attempt.name,
        )
        print(
            f"Reopened {selected_attempt.name}; no audio was regenerated."
        )
        for item in report["output_files"].values():
            print(f"  {item['filename']} — {item['size_bytes']} bytes")
        if not manifest.get("personalisation_selected"):
            packages = export_android_review_packages(run_directory)
            print(f"Updated {len(packages)} Android review packages.")
        else:
            print(
                "The run used a private profile. Use the Android export action "
                "and select the same local profile to refresh review packages safely."
            )
        return {
            "status": "completed",
            "result_location": str(selected_attempt),
        }


    turns = []
    state, _runtime = _load_state_for_pipeline(
        run_directory / "pipelines" / pipeline
    )
    stage_index = (
        int(scene["scene_id"].partition("-")[2]) - 1
        if scene["scene_id"].startswith("stage-")
        else None
    )
    case = state.get("case", {})
    if stage_index is not None:
        turns = engine._stage_dialogue_turns(case["stages"][stage_index])
    else:
        turns = case.get("success_ending_dialogue", [])
    theoretical_maximum = _scene_tts_request_limit(
        turns or [{"speaker": "The caller", "text": "The successful ending."}],
        scene.get("listening_puzzle", False),
    )
    print(
        f"Selected scene: {scene['scene_id']} ({pipeline}); up to "
        f"{theoretical_maximum} TTS provider attempts may be needed."
    )
    print(
        f"Gemini TTS rates checked {TTS_PRICING['verified_date']} (valid through "
        f"{TTS_PRICING['valid_through_date']}): output-only list-price exposure "
        f"per 10 seconds is about US${25 * 10 * 9 / 1_000_000:.5f} on "
        f"{engine.TTS_PRIMARY_MODEL} or "
        f"US${25 * 10 * 6 / 1_000_000:.5f} on {engine.TTS_FALLBACK_MODEL}, "
        "plus unestimated text input."
    )
    print(
        "This is not a monetary cap or an invoice. Confirm current model "
        "availability, paid-tier eligibility, and project balance first. "
        "The figures are USD, not GBP; speech-only and mixed playback reuse "
        "the same synthesized speech."
    )
    if time.strftime("%Y-%m-%d", time.gmtime()) > TTS_PRICING["valid_through_date"]:
        if not _confirm_reverified_pricing(TTS_PRICING, "TTS"):
            print("No provider request was made.")
            return {"status": "cancelled", "message": "Pricing was not reverified."}
    if existing_attempts:
        print(
            "Previous incomplete attempts: "
            + ", ".join(path.name for path in existing_attempts)
            + ". They are preserved and will not be retried."
        )
    next_attempt_number = max(
        (
            int(path.name.partition("-")[2])
            for path in existing_attempts
        ),
        default=0,
    ) + 1
    attempt_id = f"attempt-{next_attempt_number:02d}"
    requested_attempt_id = input(
        f"New separately authorized attempt ID [{attempt_id}]: "
    ).strip()
    if requested_attempt_id:
        attempt_id = requested_attempt_id
    budget_text = input(
        f"Maximum provider attempts to authorize (1-{theoretical_maximum}): "
    ).strip()
    if not budget_text.isdigit():
        print("No provider request was made.")
        return {"status": "cancelled", "message": "No valid provider attempt budget was entered."}
    budget = int(budget_text)
    if not 1 <= budget <= theoretical_maximum:
        print("No provider request was made; the approved count is out of range.")
        return {"status": "cancelled", "message": "The requested attempt budget was outside the allowed range."}
    print(
        f"Authorizing at most {budget} TTS provider attempts for this scene. "
        "This application-level count is not an exact monetary billing cap; "
        "failed or interrupted attempts may still be billable."
    )
    if input(
        "Confirm the written adventure was reviewed first; type REVIEWED: "
    ).strip() != "REVIEWED":
        print("No provider request was made.")
        return {"status": "cancelled", "message": "The written adventure review was not confirmed."}
    if input(
        "To authorize this separate paid audio attempt, type RUN AUDIO: "
    ).strip() != "RUN AUDIO":
        print("No provider request was made.")
        return {"status": "cancelled", "message": "Paid audio was not authorized."}
    api_key = _owner_api_key()
    report = synthesize_representative_scene(
        run_directory=run_directory,
        pipeline=pipeline,
        scene_id=scene["scene_id"],
        api_key=api_key,
        results_root=results_root,
        confirmation="RUN AUDIO",
        review_confirmation="REVIEWED",
        maximum_authorized_requests=budget,
        attempt_id=attempt_id,
    )
    print("Audio files saved for playback:")
    for item in report["output_files"].values():
        print(f"  {item['filename']} — {item['size_bytes']} bytes")
    print(
        "The original 24 kHz dialogue, telephone speech-only mix, and telephone "
        "full mix are in the selected pipeline's AUDIO folder."
    )
    if not manifest.get("personalisation_selected"):
        packages = export_android_review_packages(run_directory)
        print(f"Updated {len(packages)} Android review packages.")
    else:
        print(
            "The run used a private profile. Use the Android export action "
            "and select the same local profile to refresh review packages safely."
        )
    return {
        "status": report.get("status", "completed"),
        "result_location": str(report.get("attempt_directory", scene_directory)),
    }


def _continue_modular_comparison_action(results_root):
    directory = _choose_comparison_directory(
        results_root,
        "Select an existing comparison for offline checkpoint assessment:",
    )
    if directory is None:
        return {
            "status": "cancelled",
            "message": "No comparison was selected.",
        }
    manifest = _read_json(directory / "run-manifest.json")
    if manifest.get("personalisation_selected"):
        private_profile = _choose_private_profile()
        if private_profile is None:
            raise ComparativeTestError(
                "Select the same local private profile before assessing this run."
            )
    else:
        private_profile = None

    assessment, reports, manifest = assess_saved_modular_continuation(
        directory, private_profile
    )
    print("Offline assessment completed; no provider request was made.")
    print(
        "Saved-response offline validation: "
        f"{assessment['offline_assessment_status']}."
    )
    print(
        "Checkpoint assessment: "
        f"{assessment['checkpoint_assessment_status']}; adventure status: "
        f"{assessment['adventure_status']}."
    )
    if assessment.get("checkpoint_assessment_processing_stage"):
        print(
            "Checkpoint assessment stopped at: "
            f"{assessment['checkpoint_assessment_processing_stage']}."
        )
    if assessment.get("last_validated_stage"):
        print(
            "Last accepted checkpoint: "
            f"{assessment['last_validated_stage']}."
        )
    if assessment.get("remaining_mandatory_stages"):
        print(
            "Mandatory stages remaining: "
            + ", ".join(assessment["remaining_mandatory_stages"])
            + "."
        )
    if assessment.get("provider_requests_previously_submitted") is not None:
        authorized_limit = assessment["maximum_authorized_requests"]
        authorized_display = (
            str(authorized_limit)
            if type(authorized_limit) is int
            else "unknown ceiling"
        )
        uncertain_count = assessment["billing_uncertain_previous_requests"]
        uncertain_display = (
            str(uncertain_count)
            if type(uncertain_count) is int
            else "unknown count"
        )
        print(
            "Provider requests: "
            f"{assessment['provider_requests_previously_submitted']} submitted "
            f"of {authorized_display} authorized; "
            f"{uncertain_display} billing-uncertain; "
            f"{assessment['additional_requests_permitted']} remain available."
        )
        known_usage = assessment[
            "previous_usage_requests_with_token_metadata"
        ]
        unknown_usage = assessment[
            "previous_usage_requests_without_token_metadata"
        ]
        estimated_cost = assessment[
            "previous_known_usage_estimated_text_cost_usd"
        ]
        if estimated_cost is None:
            cost_detail = "no current list-price estimate is available"
        else:
            cost_detail = (
                f"known list-price usage estimate is "
                f"US${estimated_cost:.6f}"
            )
        unknown_usage_detail = (
            f"token usage is unavailable for {unknown_usage} request(s)"
            if type(unknown_usage) is int
            else "the number of requests with unavailable token usage is unknown"
        )
        print(
            "Previous provider usage: complete token metadata for "
            f"{known_usage} request(s); {cost_detail}; {unknown_usage_detail}. "
            "The estimate is not a provider invoice."
        )
        minimum_requests = assessment.get(
            "minimum_requests_for_remaining_mandatory_stages"
        )
        if minimum_requests is not None:
            print(
                "Minimum requests for the remaining mandatory stages: "
                f"{minimum_requests}."
            )
    print(assessment["recommended_next_action"])

    result = {
        "status": "offline_assessment_completed",
        "adventure_status": assessment.get(
            "adventure_status", manifest.get("adventure_status", "unknown")
        ),
        "result_location": str(directory),
        "continuation_assessment": assessment,
        "provider_requests_made": 0,
        "recommended_next_action": assessment.get(
            "recommended_next_action"
        ),
    }
    if not assessment.get("continuation_available"):
        return result
    choice = _choose(
        "Paid continuation is optional and requires separate approval:",
        [
            "Stop after offline assessment",
            "Authorize bounded continuation",
        ],
    )
    if choice == 0:
        return result
    if assessment["billing_uncertain_previous_requests"]:
        print(
            "At least one previous request may already have been billed. "
            "This continuation will not repeat it, but new authorized requests "
            "may incur additional cost."
        )
    api_key = _owner_api_key()
    maximum_additional = assessment["additional_requests_permitted"]
    try:
        approved_additional = int(input(
            "Number of additional requests to authorize "
            f"({assessment['minimum_requests_for_remaining_mandatory_stages']}"
            f"-{maximum_additional}): "
        ).strip())
    except ValueError as error:
        raise ComparativeTestError(
            "Enter a whole-number request authorization."
        ) from error
    if input(
        "Confirm the cumulative budget above and type CONTINUE: "
    ).strip() != "CONTINUE":
        print("Continuation was not authorized; no provider request was made.")
        return result
    report, continued_manifest = continue_saved_modular_comparison(
        directory,
        assessment,
        api_key=api_key,
        approved_additional_requests=approved_additional,
        confirmation="CONTINUE",
        private_profile=private_profile,
    )
    print(
        f"Continuation status: {report['status']}; cumulative provider requests: "
        f"{report['cumulative_provider_requests']}/"
        f"{report['maximum_request_count']}; "
        f"{report['remaining_request_budget']} remain."
    )
    return {
        "status": "continuation_completed",
        "adventure_status": continued_manifest.get(
            "adventure_status", "unknown"
        ),
        "result_location": str(directory),
        "continuation_report": report,
        "provider_requests_made": report["actual_request_count"],
    }


def _wait_for_preparation_job(manager, job_id):
    try:
        while True:
            job = manager.get_job(job_id)
            print(
                f"\rPreparation: {job['status']} — "
                f"{job.get('message', '')[:160]}",
                end="",
                flush=True,
            )
            if job["status"] not in {"created", "queued", "running"}:
                print()
                return job
            time.sleep(0.5)
    except KeyboardInterrupt:
        try:
            manager.cancel_job(job_id)
        except audio_preparation.AudioPreparationError:
            current = manager.get_job(job_id)
            if current is None or current["status"] in {
                "created",
                "queued",
                "running",
            }:
                raise
        print("\nCancellation requested. The job journal is retained.")
        while True:
            job = manager.get_job(job_id)
            if job["status"] not in {"created", "queued", "running"}:
                return job
            time.sleep(0.5)


def _create_music_listening_copies(library, results_root, items):
    successful = [
        item for item in items
        if isinstance(item, dict)
        and item.get("status") == "completed"
        and item.get("source_kind") == "google_lyria"
    ]
    if not successful:
        return [], []
    results_directory = Path(results_root).resolve()
    destination_directory = results_directory / "listening-copies"
    try:
        destination_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(destination_directory, 0o700)
        if not destination_directory.resolve().is_relative_to(results_directory):
            raise OSError("Listening copies must remain inside the results folder.")
    except OSError as error:
        return [], [
            "Could not create the listening-copies folder "
            f"({_sanitized_local_error(error)}); the installed library masters "
            "remain unchanged."
        ]

    copies = []
    errors = []
    for item in successful:
        asset_id = item.get("asset_id", "")
        asset = library.get_asset(asset_id)
        if not asset:
            errors.append(
                f"Installed asset {asset_id} could not be opened for listening copies; "
                "the preparation job remains saved."
            )
            continue
        display_slug = re.sub(
            r"[^A-Za-z0-9]+", "-", asset.get("display_name", "")
        ).strip("-")[:48] or "Audio"
        asset_slug = re.sub(
            r"[^A-Za-z0-9]+", "-", asset_id
        ).strip("-")[:48] or "Asset"
        for kind, label, reference_field, default_suffix in (
            ("master", "original-master", "file_reference", ".mp3"),
            (
                "telephone",
                "telephone-recording",
                "telephone_file_reference",
                ".wav",
            ),
        ):
            suffix = Path(asset.get(reference_field, "")).suffix.lower()
            if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
                suffix = default_suffix
            destination = destination_directory / (
                f"{display_slug}--{asset_slug}--{label}{suffix}"
            )
            temporary_name = None
            try:
                content = library.read_audio(asset_id, kind=kind)
                descriptor, temporary_name = tempfile.mkstemp(
                    prefix=".listening-copy-",
                    suffix=suffix,
                    dir=destination_directory,
                )
                with os.fdopen(descriptor, "wb") as audio_file:
                    audio_file.write(content)
                    audio_file.flush()
                    os.fsync(audio_file.fileno())
                os.replace(temporary_name, destination)
                temporary_name = None
                copies.append(destination)
            except (OSError, audio_library.AudioLibraryError) as error:
                errors.append(
                    f"Could not create {destination.name} "
                    f"({_sanitized_local_error(error)}); the hash-named library "
                    "recording remains unchanged."
                )
            finally:
                if temporary_name:
                    try:
                        os.remove(temporary_name)
                    except FileNotFoundError:
                        pass
    return copies, errors


def _print_audio_failure_details(item, label="Previous failure"):
    error = item.get("error")
    if error:
        print(f"{label}: {_safe_diagnostic_text(error)}")
    stage = item.get("processing_stage")
    if stage:
        print(f"  Processing stage: {_safe_diagnostic_text(stage)}")
    diagnostics = item.get("source_diagnostics")
    if not isinstance(diagnostics, dict):
        return
    counts = (
        ("search_results_returned", "search results"),
        ("search_results_without_audio_metadata", "results without audio metadata"),
        ("audio_candidates_found", "audio candidates"),
        ("candidates_rejected_for_licensing", "licence rejections"),
        ("candidates_rejected_for_relevance", "relevance rejections"),
        ("candidates_rejected_for_technical_reasons", "technical rejections"),
        ("network_or_api_failures", "network/API failures"),
        ("rate_limit_retries", "rate-limit retries"),
    )
    details = [
        f"{name}: {diagnostics.get(field, 0)}"
        for field, name in counts
        if field in diagnostics
    ]
    if details:
        print("  Source diagnostics: " + "; ".join(details))
    for detail in diagnostics.get("technical_rejection_details", [])[:5]:
        print(f"  Technical rejection: {_safe_diagnostic_text(detail)}")
    for detail in diagnostics.get("network_or_api_error_details", [])[:3]:
        print(f"  Network/API detail: {_safe_diagnostic_text(detail)}")


def _prepare_free_audio(results_root):
    library = diagnostic_audio_library(results_root)
    manager = audio_preparation.AudioPreparationManager(library, engine)
    if not library.ffmpeg_path or not library.ffprobe_path:
        missing = [
            name for name, path in (
                ("ffmpeg", library.ffmpeg_path),
                ("ffprobe", library.ffprobe_path),
            )
            if not path
        ]
        print(
            "Audio-conversion tools missing from PATH: "
            + ", ".join(missing)
            + ". Procedural WAV preparation remains available; importing some "
            "Commons formats may require these tools."
        )
    plans = manager.collection_plans()
    if not plans:
        return {"status": "not_needed", "message": "No curated audio collections are available."}
    selected = _choose(
        "Select a curated audio collection (free/procedural and Commons only):",
        [
            f"{plan['name']} — {plan['counts']['missing_recordings']} missing "
            f"({plan['counts']['local_offline_preparable']} procedural, "
            f"{plan['counts']['automatically_obtainable_candidates']} Commons)"
            for plan in plans
        ],
    )
    plan = plans[selected]
    print(
        f"No paid music requests are approved. Manifest version "
        f"{plan['manifest_version']}; existing assets will not be overwritten."
    )
    if input("Start this free/local preparation? Type PREPARE: ").strip() != "PREPARE":
        print("No audio preparation was started.")
        return {"status": "cancelled", "message": "Free audio preparation was not started."}
    job = manager.start_collection(
        plan["id"], max_approved_music_requests=0, confirm_paid_music=False
    )
    print(f"Preparation job: {job['id']}")
    result = _wait_for_preparation_job(manager, job["id"])
    print(
        f"Preparation finished: {result['status']}. "
        f"Assets remain in the isolated diagnostic library."
    )
    print(
        "Recordings: "
        f"installed {result.get('installed_recordings', 0)}; "
        f"already available {result.get('already_available_recordings', 0)}; "
        f"failed {result.get('failed_recordings', 0)}; "
        f"skipped {result.get('skipped_recordings', 0)}; "
        "awaiting separate paid approval "
        f"{result.get('awaiting_paid_approval_recordings', 0)}; "
        f"uncertain {result.get('uncertain_results', 0)}."
    )
    for item in result.get("items", []):
        if item.get("status") == "completed":
            print(f"  Successfully installed: {item['asset_id']}")
        elif item.get("status") in {"failed", "needs_review", "uncertain"}:
            print(f"  {item['asset_id']}: {item['status']}")
            _print_audio_failure_details(item)
    return result


def _prepare_paid_music(results_root):
    library = diagnostic_audio_library(results_root)
    if not library.ffmpeg_path or not library.ffprobe_path:
        missing = [
            name for name, path in (
                ("ffmpeg", library.ffmpeg_path),
                ("ffprobe", library.ffprobe_path),
            )
            if not path
        ]
        print(
            "Paid Lyria preparation is unavailable because the MP3 validation "
            "tools are missing from PATH: "
            + ", ".join(missing)
            + ". Install FFmpeg/ffprobe for your Windows user and restart this "
            "tool. No provider request was made."
        )
        return {"status": "blocked", "message": "FFmpeg/ffprobe are unavailable."}
    manager = audio_preparation.AudioPreparationManager(library, engine)
    plans = [
        plan for plan in manager.collection_plans()
        if plan["counts"]["optional_paid_music_clips"] > 0
    ]
    if not plans:
        print("No missing optional Lyria clips are available to prepare.")
        return {"status": "not_needed", "message": "No missing optional Lyria clips are available."}
    selected = _choose(
        "Select a curated collection for optional paid music preparation:",
        [
            f"{plan['name']} — "
            f"{plan['counts']['optional_paid_music_clips']} missing clips"
            for plan in plans
        ],
    )
    plan = manager.collection_plan(plans[selected]["id"])
    prices = plan["music_prices_usd_per_generation"]
    if not prices:
        print(
            "The recorded pricing check has expired. Recheck current "
            "model availability, project eligibility, and pricing first."
        )
        return {"status": "blocked", "message": "Lyria pricing must be reverified."}
    print(
        f"Last checked {plan['music_pricing_verified_date']}: "
        + "; ".join(
            f"{model} US${price:.2f}/generation"
            for model, price in prices.items()
        )
        + "."
    )
    print(
        "Current model assignment, duration and price estimate for missing assets:"
    )
    existing_specs = [
        item for item in plan["assets"] if item["state"] == "already_present"
    ]
    print(f"Existing valid recordings: {len(existing_specs)}")
    for asset in existing_specs:
        print(f"  - {asset['display_name']} (retained; not regenerated)")
    missing_specs = [
        item for item in plan["assets"]
        if item["state"] == "optional_paid_generation"
    ]
    if not missing_specs:
        print("No missing optional Lyria clips are available to prepare.")
        return {
            "status": "not_needed",
            "message": "No missing optional Lyria clips are available.",
        }
    for index, asset in enumerate(missing_specs, start=1):
        model = asset["model"]
        print(
            f"  {index}. {asset['display_name']} — {model}; "
            f"intended usable duration {asset['intended_duration_seconds']}s; "
            f"purpose: {asset['intended_use']}; US${prices[model]:.2f}; "
            f"{asset['model_selection_policy']}"
        )
    print(
        "Clip is selected below 20 seconds; Pro at 20 seconds or longer. "
        "Lyria 3.5 is intentionally unsupported. Availability, API execution "
        "and promotional-credit eligibility are account/model-specific and "
        "not verified by this tool. Check the existing project's dashboard, "
        "current official model/pricing documentation and current billing "
        "before each request. No project, billing, or credentials are changed."
    )
    selection_text = input(
        "Enter the numbers of the specific missing music assets to authorize "
        "(comma-separated, for example 1,3): "
    ).strip()
    selection_parts = [
        part.strip() for part in selection_text.split(",")
    ] if selection_text else []
    if (
        not selection_parts
        or any(not part.isdigit() for part in selection_parts)
        or len(set(selection_parts)) != len(selection_parts)
        or any(not 1 <= int(part) <= len(missing_specs) for part in selection_parts)
    ):
        print("No provider request was made.")
        return {
            "status": "cancelled",
            "message": "No valid, explicit music asset selection was entered.",
        }
    selected_specs = [missing_specs[int(part) - 1] for part in selection_parts]
    request_count = len(selected_specs)
    print("This batch will attempt each selected asset at most once:")
    for index, asset in enumerate(selected_specs, start=1):
        print(
            f"  {index}. {asset['id']} — {asset['model']} — "
            f"{asset['intended_duration_seconds']}s usable; "
            f"purpose: {asset['intended_use']}; "
            f"estimate US${prices[asset['model']]:.2f}"
        )
    model_overrides = {}
    if input(
        "Explicitly override one selected asset's model? Type OVERRIDE; "
        "press Enter to keep all recommended models: "
    ).strip() == "OVERRIDE":
        override_index = _choose(
            "Choose one selected asset to override:",
            [
                f"{item['display_name']} ({item['model']})"
                for item in selected_specs
            ],
        )
        override_model = _choose(
            "Choose the explicit model (no automatic substitution):",
            list(prices),
        )
        model_overrides[selected_specs[override_index]["id"]] = list(prices)[
            override_model
        ]
    estimate = sum(
        prices.get(model_overrides.get(item["id"], item["model"]), 0)
        for item in selected_specs
    )
    print(
        f"Maximum authorized generation requests: {request_count}; "
        f"list-price estimate US${estimate:.2f} before tax. "
        "An uncertain or failed paid attempt is not automatically retried."
    )
    if input(
        "After checking the official model/pricing page and existing project's "
        "eligibility, type PRICES VERIFIED: "
    ).strip() != "PRICES VERIFIED":
        print("No provider request was made.")
        return {"status": "cancelled", "message": "Lyria pricing was not reverified."}
    if input(
        "To explicitly authorize this optional music batch, type "
        "RUN MUSIC to approve this batch: "
    ).strip() != "RUN MUSIC":
        print("No provider request was made.")
        return {"status": "cancelled", "message": "Lyria generation was not authorized."}
    api_key = _owner_api_key()
    prior_key = os.environ.get("GEMINI_API_KEY")
    os.environ["GEMINI_API_KEY"] = api_key
    try:
        job = manager.start_collection(
            plan["id"],
            max_approved_music_requests=request_count,
            confirm_paid_music=True,
            model_overrides=model_overrides,
            selected_asset_ids=[asset["id"] for asset in selected_specs],
        )
        print(f"Optional music preparation job: {job['id']}")
        result = _wait_for_preparation_job(manager, job["id"])
    finally:
        if prior_key is None:
            os.environ.pop("GEMINI_API_KEY", None)
        else:
            os.environ["GEMINI_API_KEY"] = prior_key
    print(
        f"Preparation finished: {result['status']}; "
        f"{result.get('actual_attempted_paid_requests', 0)} paid provider "
        "attempts recorded. Successful masters remain in the isolated "
        "diagnostic library; failed attempts require separate approval."
    )
    print(
        "Recordings: "
        f"successfully installed {result.get('successful_recordings', result.get('installed_recordings', 0))}; "
        f"already available {result.get('already_available_recordings', 0)}; "
        f"failed {result.get('failed_recordings', 0)}; "
        f"awaiting approval {result.get('awaiting_paid_approval_recordings', 0)}; "
        f"uncertain {result.get('uncertain_results', 0)}."
    )
    display_names = {
        asset["id"]: asset["display_name"] for asset in plan["assets"]
    }
    for item in result.get("items", []):
        if item.get("status") == "completed":
            print(
                f"  Successfully installed: "
                f"{display_names.get(item['asset_id'], item['asset_id'])} "
                f"({item['asset_id']})"
            )
        elif item.get("status") in {"failed", "needs_review", "uncertain"}:
            print(f"  {item['asset_id']}: {item['status']}")
            _print_audio_failure_details(item)
    listening_copies, copy_errors = _create_music_listening_copies(
        library, results_root, result.get("items", [])
    )
    result["listening_copies"] = [str(path) for path in listening_copies]
    result["listening_copy_errors"] = copy_errors
    for path in listening_copies:
        print(f"  Listening copy: {path}")
    for copy_error in copy_errors:
        print(f"Listening-copy issue: {copy_error}")
        print(
            "The installed hash-named library recording remains intact; "
            "use the Audio Library preview or retry the local copy operation."
        )
    usage_records = [
        item["provider_usage"]
        for item in result.get("items", [])
        if isinstance(item, dict)
        and isinstance(item.get("provider_usage"), dict)
    ]
    if usage_records:
        print(
            "Provider-reported usage metadata: "
            + json.dumps(usage_records, sort_keys=True)
        )
    else:
        print("The provider did not return token-usage metadata for this batch.")
    return result


def _prepare_operator_sample(results_root):
    library = diagnostic_audio_library(results_root)
    manager = audio_preparation.AudioPreparationManager(library, engine)
    plan = manager.speech_batch_plan()
    missing = [
        item for item in plan["items"] if item.get("state") == "missing"
    ]
    if not missing:
        print("All built-in Operator phrases are already available.")
        return {"status": "not_needed", "message": "All Operator phrases are already available."}
    phrase_count = input(
        f"How many of the {len(missing)} missing phrases to prepare? "
    ).strip()
    if not phrase_count.isdigit() or not 1 <= int(phrase_count) <= len(missing):
        print("No provider request was made.")
        return {"status": "cancelled", "message": "No valid Operator phrase count was selected."}
    selected = missing[:int(phrase_count)]
    print(
        f"Selected {len(selected)} missing Operator phrases. Maximum initial "
        "requests equals the phrase count; retries require separate approval."
    )
    if _pricing_is_current(TTS_PRICING):
        primary_per_10_seconds = (
            10 * TTS_PRICING["audio_tokens_per_second"]
            * TTS_PRICING["audio_output_usd_per_million_tokens"][
                engine.TTS_PRIMARY_MODEL
            ] / 1_000_000
        )
        fallback_per_10_seconds = (
            10 * TTS_PRICING["audio_tokens_per_second"]
            * TTS_PRICING["audio_output_usd_per_million_tokens"][
                engine.TTS_FALLBACK_MODEL
            ] / 1_000_000
        )
        print(
            f"TTS output-only list-price exposure per 10 seconds is about "
            f"US${primary_per_10_seconds:.5f} on the primary model and "
            f"US${fallback_per_10_seconds:.5f} on fallback, plus text input. "
            "The total cost cannot be estimated reliably before response usage."
        )
    elif not _confirm_reverified_pricing(TTS_PRICING, "TTS"):
        print("No provider request was made.")
        return {"status": "cancelled", "message": "TTS pricing was not reverified."}
    print(
        f"Pricing source: {TTS_PRICING['source']}. Confirm current model "
        "availability, paid-tier eligibility, and existing project balance."
    )
    if input(
        "To approve this separate paid preparation batch, type RUN OPERATOR: "
    ).strip() != "RUN OPERATOR":
        print("No provider request was made.")
        return {"status": "cancelled", "message": "Operator synthesis was not authorized."}
    api_key = _owner_api_key()
    prior_key = os.environ.get("GEMINI_API_KEY")
    os.environ["GEMINI_API_KEY"] = api_key
    try:
        job = manager.start_speech_batch(
            len(selected),
            confirm_paid_synthesis=True,
            phrase_ids=[item["id"] for item in selected],
        )
        print(f"Operator preparation job: {job['id']}")
        result = _wait_for_preparation_job(manager, job["id"])
    finally:
        if prior_key is None:
            os.environ.pop("GEMINI_API_KEY", None)
        else:
            os.environ["GEMINI_API_KEY"] = prior_key
    print(
        f"Operator batch finished: {result['status']}; "
        f"{result.get('actual_attempted_requests', 0)} provider attempts recorded."
    )
    return result


def _retry_audio_preparation_item(results_root):
    library = diagnostic_audio_library(results_root)
    manager = audio_preparation.AudioPreparationManager(library, engine)
    eligible_jobs = []
    for job in manager.list_jobs():
        if job.get("kind") not in {"operator_speech", "collection"}:
            continue
        eligible_items = [
            item for item in job.get("items", [])
            if item.get("status") in {"failed", "uncertain"}
        ]
        if eligible_items:
            eligible_jobs.append((job, eligible_items))
    if not eligible_jobs:
        print("No failed or uncertain audio items are available to retry.")
        return {"status": "not_needed", "message": "No retryable audio items are available."}
    job_index = _choose(
        "Select the preparation job containing an uncertain or failed item:",
        [
            f"{job['id']} — {job['kind']}, "
            f"{len(items)} retryable item(s), status {job['status']}"
            for job, items in eligible_jobs
        ],
    )
    job, items = eligible_jobs[job_index]
    item_index = _choose(
        "Select exactly one item to retry:",
        [
            f"{item['asset_id']} — {item['status']}, "
            f"{item.get('attempt_count', item.get('provider_attempt_count', 0))} "
            "previous attempt(s)"
            for item in items
        ],
    )
    item = items[item_index]
    _print_audio_failure_details(item)
    recover_saved_response = (
        item.get("source_kind") == "google_lyria"
        and item.get("recovery_available") is True
    )
    paid_retry = not recover_saved_response and (
        job["kind"] == "operator_speech"
        or item.get("source_kind") == "google_lyria"
    )
    if recover_saved_response:
        print(
            "The paid Lyria response is already saved locally. This recovery "
            "retries only local validation and conversion; no provider request "
            "or additional approval is needed."
        )
        confirmation = "RECOVER LOCAL"
    elif not paid_retry:
        print(
            "This procedural/Commons retry makes no paid provider request and "
            "will not regenerate successful items."
        )
        confirmation = "RETRY FREE"
    else:
        print(
            "A previous failed or interrupted provider attempt may have incurred "
            "charges. It is not repeated unless you explicitly authorize this new "
            "single attempt."
        )
    if job["kind"] == "operator_speech":
        if not _pricing_is_current(TTS_PRICING) and not _confirm_reverified_pricing(
            TTS_PRICING, "TTS"
        ):
            print("No provider request was made.")
            return {"status": "cancelled", "message": "TTS pricing was not reverified."}
        confirmation = "RUN OPERATOR RETRY"
    elif item.get("source_kind") == "google_lyria":
        if not library.ffmpeg_path or not library.ffprobe_path:
            print(
                "Lyria retry is unavailable because ffmpeg/ffprobe are missing "
                "from PATH. No provider request was made."
            )
            return {"status": "blocked", "message": "FFmpeg/ffprobe are unavailable."}
        if not recover_saved_response:
            plan = audio_preparation.AudioPreparationManager(
                library, engine
            ).collection_plan(job["collection_id"])
            if not plan["music_prices_usd_per_generation"]:
                print(
                    "The Lyria pricing check has expired. Reverify model "
                    "availability and pricing before retrying."
                )
                return {"status": "blocked", "message": "Lyria pricing must be reverified."}
            model = item.get("model")
            if model not in plan["music_prices_usd_per_generation"]:
                print("The retry's approved model and price could not be verified.")
                return {"status": "blocked", "message": "The original Lyria model price could not be verified."}
            unit_price = plan["music_prices_usd_per_generation"][model]
            print(
                f"One optional Lyria retry uses {model}; estimate "
                f"US${unit_price:.2f} per generation before tax. Verify the "
                "existing project's eligibility and current pricing."
            )
            confirmation = "RUN MUSIC RETRY"
    if input(
        (
            f"To authorize this one separate paid attempt, type {confirmation}: "
            if paid_retry
            else f"To start this free retry, type {confirmation}: "
        )
    ).strip() != confirmation:
        print("No provider request was made.")
        return {"status": "cancelled", "message": "The retry was not confirmed."}
    if paid_retry:
        api_key = _owner_api_key()
        prior_key = os.environ.get("GEMINI_API_KEY")
        os.environ["GEMINI_API_KEY"] = api_key
        try:
            kwargs = (
                {
                    "additional_max_requests": 1,
                    "confirm_paid_synthesis": True,
                }
                if job["kind"] == "operator_speech"
                else {
                    "additional_max_music_requests": 1,
                    "confirm_paid_music": True,
                }
            )
            retried_job = manager.retry_job_item(
                job["id"], item["asset_id"], **kwargs
            )
            result = _wait_for_preparation_job(manager, retried_job["id"])
        finally:
            if prior_key is None:
                os.environ.pop("GEMINI_API_KEY", None)
            else:
                os.environ["GEMINI_API_KEY"] = prior_key
    else:
        retried_job = manager.retry_job_item(
            job["id"], item["asset_id"]
        )
        result = _wait_for_preparation_job(manager, retried_job["id"])
    print(
        f"Retry batch finished: {result['status']}; "
        f"{result.get('actual_attempted_requests', result.get('actual_attempted_paid_requests', 0))} "
        "attempts recorded."
    )
    return result


def _create_music_derivative(results_root):
    library = diagnostic_audio_library(results_root, library_id="default")
    manager = audio_preparation.AudioPreparationManager(library, engine)
    masters = [
        asset for asset in library.list_assets()
        if asset.get("category") in {"music", "musical_transition"}
        and asset.get("technical_metadata", {}).get("validation_status") == "valid"
    ]
    if not masters:
        print("No validated music masters are available for local editing.")
        return {"status": "not_needed", "message": "No validated music masters are available."}
    source = masters[_choose(
        "Choose an existing master; it will remain unchanged:",
        [
            f"{asset['display_name']} — "
            f"{asset['technical_metadata']['duration_seconds']:.1f} sec, "
            f"revision {asset['revision']}"
            for asset in masters
        ],
    )]
    source_duration = float(source["technical_metadata"]["duration_seconds"])
    duration_options = [
        seconds for seconds in (8, 12, 18, 30)
        if seconds <= source_duration
    ]
    if not duration_options:
        print("The selected recording is too short for a useful derivative.")
        return {"status": "cancelled", "message": "The selected master is too short."}
    duration = duration_options[_choose(
        "Choose a local telephone cue length; no provider request is made:",
        [f"{seconds} seconds" for seconds in duration_options],
    )]
    maximum_start = max(0.0, source_duration - duration)
    start_text = input(
        f"Start time in seconds [0; maximum {maximum_start:.1f}]: "
    ).strip() or "0"
    try:
        start = float(start_text)
    except ValueError:
        print("No derivative was created; enter a number of seconds.")
        return {"status": "cancelled", "message": "An invalid edit start time was entered."}
    suffix = input(
        "Short stable suffix for the new asset ID (for example opening): "
    ).strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", suffix):
        print("No derivative was created; the asset ID suffix is invalid.")
        return {"status": "cancelled", "message": "An invalid derivative ID suffix was entered."}
    asset_id = f"{source['id']}.edit.{suffix}"
    result = manager.create_music_derivative(
        source["id"],
        asset_id,
        f"{source['display_name']} — {duration}s {suffix}",
        start_seconds=start,
        duration_seconds=duration,
        fade_in_seconds=min(0.2, duration / 10),
        fade_out_seconds=min(0.8, duration / 8),
        gain_db=-6.0,
        expected_source_revision=source["revision"],
    )
    print(
        f"Created local derivative {result['id']} revision {result['revision']}; "
        "the source master remains unchanged and telephone WAV was validated."
    )
    return {"status": "completed", "result_location": str(library.root)}


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Owner-controlled production/modular adventure comparison."
    )
    parser.add_argument(
        "--results-root",
        type=Path,
        default=default_results_root(),
        help=(
            "Isolated local results directory "
            "(default: Desktop/BooMyers-Test-Results/Assignment-23)."
        ),
    )
    arguments = parser.parse_args(argv)
    results_root = arguments.results_root.expanduser().resolve()
    actions = (
        "Run one approved text comparison",
        "Resume interrupted text-response validation offline",
        "Selectively synthesize a reviewed representative scene",
        "Prepare a curated free/procedural or Commons audio collection",
        "Prepare selected optional Lyria music",
        "Prepare a small paid Kore Operator sample",
        "Retry one failed/uncertain audio item (paid retries require approval)",
        "Export Android review packages",
        "Create a local music derivative",
        "Export validated diagnostic audio assets for later transfer",
        "Import a validated audio bundle into isolated test storage",
        "Open the results folder",
        "Assess and continue an incomplete modular adventure",
        "Remix saved Stage audio offline without regenerating speech",
        "Exit",
    )
    operation = "Starting diagnostic"
    operation_result = None
    error = None
    status = "failed"
    return_code = 0
    started_at = time.time()
    write_report = True
    try:
        results_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(results_root, 0o700)
        print(f"Results folder: {results_root}")
        legacy_catalog = (
            _legacy_results_root()
            / "resources"
            / "audio-libraries"
            / "default"
            / "catalog.v1.json"
        )
        current_catalog = (
            results_root
            / "resources"
            / "audio-libraries"
            / "default"
            / "catalog.v1.json"
        )
        if (
            results_root == default_results_root().expanduser().resolve()
            and legacy_catalog.is_file()
            and not current_catalog.is_file()
        ):
            print(
                "Existing Documents audio assets and preparation history will "
                "be reused in place; no files are copied or overwritten."
            )
        action = _choose("BooMyers Assignment 23 diagnostic:", actions)
        operation = actions[action]
        if action == 0:
            operation_result = _run_text_comparison(results_root)
        elif action == 1:
            operation_result = _resume_text_comparison(results_root)
        elif action == 2:
            operation_result = _run_audio_scene(results_root)
        elif action == 3:
            operation_result = _prepare_free_audio(results_root)
        elif action == 4:
            operation_result = _prepare_paid_music(results_root)
        elif action == 5:
            operation_result = _prepare_operator_sample(results_root)
        elif action == 6:
            operation_result = _retry_audio_preparation_item(results_root)
        elif action == 7:
            operation_result = _export_android_review_action()
        elif action == 8:
            operation_result = _create_music_derivative(results_root)
        elif action == 9:
            library = diagnostic_audio_library(results_root, library_id="default")
            destination = results_root / "transfer" / "audio-library-a23.zip"
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            bundle = export_audio_library_bundle(library, destination)
            print(
                f"Exported {bundle['asset_count']} validated assets and "
                f"{bundle['recording_count']} recordings to {destination}."
            )
            print(
                "The archive includes stable IDs, revisions, source rights, and "
                "attribution; it contains no generated cases or game state."
            )
            operation_result = {
                "status": "completed",
                "result_location": str(destination),
            }
        elif action == 10:
            library = diagnostic_audio_library(results_root, library_id="default")
            source = Path(
                input("Path to validated audio-library ZIP bundle: ").strip()
            ).expanduser()
            if not source.is_file():
                raise ComparativeTestError(
                    "The selected audio bundle does not exist."
                )
            if input(
                "Import only into isolated Assignment 23 test storage? Type IMPORT: "
            ).strip() != "IMPORT":
                print("No bundle was imported.")
                operation_result = {
                    "status": "cancelled",
                    "message": "Audio bundle import was not confirmed.",
                }
            else:
                imported = import_audio_library_bundle(library, source)
                print(
                    f"Imported {imported['imported_asset_count']} assets and "
                    f"{imported['imported_revision_count']} recordings/revisions into "
                    "isolated test storage. Existing IDs were not overwritten."
                )
                operation_result = {
                    "status": "completed",
                    **imported,
                    "result_location": str(library.root),
                }
        elif action == 11:
            _open_results_folder(results_root)
            operation_result = {
                "status": "completed",
                "result_location": str(results_root),
            }
        elif action == 12:
            operation_result = _continue_modular_comparison_action(
                results_root
            )
        elif action == 13:
            operation_result = _offline_remix_saved_audio_action(
                results_root
            )
        else:
            status = "completed"
            write_report = False
        if write_report:
            result_status = (
                operation_result.get("status")
                if isinstance(operation_result, dict)
                else None
            )
            status = result_status or "completed"
            if status == "completed_with_failures":
                status = "completed_with_errors"
            elif status == "resumed_offline_no_paid_requests":
                status = "completed"
    except (ComparativeTestError, audio_preparation.AudioPreparationError) as caught:
        error = caught
        status = "failed"
        return_code = 1
        print(f"Assignment 23 diagnostic error: {caught}", file=sys.stderr)
    except (OSError, ValueError) as caught:
        error = caught
        status = "failed"
        return_code = 1
        print(
            "Assignment 23 could not complete the selected local action "
            f"({_sanitized_local_error(caught)}).",
            file=sys.stderr,
        )
    except (KeyboardInterrupt, EOFError) as caught:
        error = caught if isinstance(caught, KeyboardInterrupt) else None
        status = "cancelled"
        return_code = 130 if isinstance(caught, KeyboardInterrupt) else 0
        print("\nAssignment 23 operation cancelled; existing work was retained.")
    except Exception as caught:
        error = caught
        status = "failed"
        return_code = 1
        print(
            "Assignment 23 encountered an unexpected local failure "
            f"({_sanitized_local_error(caught)}).",
            file=sys.stderr,
        )
    finally:
        if write_report:
            _write_diagnostic_report(
                results_root,
                operation,
                status,
                result=operation_result,
                error=error,
                started_at=started_at,
            )
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
