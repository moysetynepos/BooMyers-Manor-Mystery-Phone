#!/usr/bin/env python3
"""HTTP entry point and serialized background worker for the Home Assistant add-on."""

import hmac
import importlib
import json
import logging
import math
import os
import queue
import re
import secrets
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if __package__:
    from .delivery import (
        DeliveryConflict,
        DeliveryCoordinator,
        DeliveryJournal,
        EVENT_STATES,
        MAX_CALLBACK_SECONDS,
    )
else:
    from delivery import (
        DeliveryConflict,
        DeliveryCoordinator,
        DeliveryJournal,
        EVENT_STATES,
        MAX_CALLBACK_SECONDS,
    )


OPTIONS_PATH = "/data/options.json"
QUEUE_SIZE = 20
PORT = 8765
AUDIO_LIBRARY_INGRESS_PORT = 8766
DEFAULT_HANDSET_SAFETY_DELAY_SECONDS = 5
CHRISTMAS_READY_GRACE_SECONDS = 1
ORIGINATION_CLAIM_TIMEOUT_SECONDS = 30
ORIGIN_CALL_TIMEOUT_SECONDS = 180
JOB_AUDIO_RETENTION_SECONDS = 24 * 60 * 60
CALLBACK_FAILURE_EVENTS = {
    "origination_failed",
    "busy",
    "unanswered",
    "declined",
    "unavailable",
    "unregistered",
    "unreachable",
    "playback_failed",
}
LOG = logging.getLogger("boomyers_mystery_phone")
SILENT_TEST_LOCK = threading.RLock()


def load_options(options_path=OPTIONS_PATH):
    with open(options_path, "r", encoding="utf-8") as options_file:
        options = json.load(options_file)
    token = str(options.get("request_token", ""))
    if not re.fullmatch(r"[A-Za-z0-9]{32,128}", token):
        raise RuntimeError("Set a 32-to-128-character random alphanumeric request token in the add-on options.")
    options.setdefault("elevenlabs_api_key", "")
    if options["elevenlabs_api_key"] is None:
        options["elevenlabs_api_key"] = ""
    if not isinstance(options["elevenlabs_api_key"], str):
        raise RuntimeError("ElevenLabs API key must be a string.")
    options.setdefault("gemini_request_timeout_seconds", 180)
    request_timeout = options["gemini_request_timeout_seconds"]
    if type(request_timeout) is not int or not 30 <= request_timeout <= 300:
        raise ValueError(
            "Gemini request timeout must be between 30 and 300 seconds."
        )
    webhook_id = str(options.get("webhook_id", ""))
    if not re.fullmatch(r"[A-Za-z0-9]{32,128}", webhook_id):
        raise RuntimeError("Set a separate 32-to-128-character random alphanumeric webhook ID in the add-on options.")
    options.setdefault("generation_pipeline", "production")
    generation_pipeline = options.get("generation_pipeline")
    if not isinstance(generation_pipeline, str) or generation_pipeline not in {
        "production",
        "modular_experimental",
    }:
        raise RuntimeError(
            "Generation pipeline must be 'production' or 'modular_experimental'."
        )
    options.setdefault("experimental_generation_enabled", False)
    if type(options["experimental_generation_enabled"]) is not bool:
        raise RuntimeError("Experimental generation must be enabled or disabled.")
    options.setdefault("preparation_deadline_seconds", 1800)
    preparation_deadline = options["preparation_deadline_seconds"]
    if (
        type(preparation_deadline) is not int
        or not 900 <= preparation_deadline <= 3600
    ):
        raise RuntimeError(
            "Preparation deadline must be an integer from 900 to 3600 seconds."
        )
    options.setdefault(
        "handset_safety_delay_seconds", DEFAULT_HANDSET_SAFETY_DELAY_SECONDS
    )
    safety_delay = options.get(
        "handset_safety_delay_seconds", DEFAULT_HANDSET_SAFETY_DELAY_SECONDS
    )
    if isinstance(safety_delay, bool) or not isinstance(safety_delay, int) or not (
        5 <= safety_delay <= 120
    ):
        raise RuntimeError(
            "Handset safety delay must be an integer from 5 to 120 seconds "
            "(at least five seconds)."
        )
    for name, default in (
        ("audio_production_enabled", True),
        ("batch_audio_execution_enabled", False),
        ("audio_music_enabled", True),
        ("audio_ambience_enabled", True),
        ("audio_sound_effects_enabled", True),
        ("audio_library_management_enabled", True),
        ("owner_failure_notifications_enabled", False),
        ("owner_mobile_notifications_enabled", False),
        ("owner_mobile_incoming_calls_enabled", False),
        ("dashboard_telephone_delivery_enabled", False),
    ):
        options.setdefault(name, default)
        if type(options[name]) is not bool:
            raise RuntimeError(f"{name} must be enabled or disabled.")
    supported_tts_models = {
        "gemini-3.8-flash-tts",
        "gemini-3.8-flash-lite-tts",
    }
    for name, default in (
        ("character_tts_model", "gemini-3.8-flash-tts"),
        ("operator_tts_model", "gemini-3.8-flash-tts"),
    ):
        options.setdefault(name, default)
        if not isinstance(options[name], str) or options[name] not in supported_tts_models:
            raise RuntimeError(
                f"{name} must be one of the supported Gemini 3.8 speech models."
            )
    options.setdefault("tts_request_interval_seconds", 6.5)
    tts_interval = options["tts_request_interval_seconds"]
    if (
        isinstance(tts_interval, bool)
        or not isinstance(tts_interval, (int, float))
        or not math.isfinite(tts_interval)
        or not 0 <= tts_interval <= 30
    ):
        raise RuntimeError(
            "Speech request interval must be from 0 to 30 seconds."
        )
    options["silent_test_mode"] = False
    options.setdefault("owner_ha_usernames", [])
    if (
        not isinstance(options["owner_ha_usernames"], list)
        or len(options["owner_ha_usernames"]) > 32
        or any(
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 200
            or any(ord(char) < 32 or ord(char) == 127 for char in name)
            for name in options["owner_ha_usernames"]
        )
    ):
        raise RuntimeError("Owner Home Assistant usernames must be a list of names.")
    options.setdefault("guest_lock_owner_pin", "")
    if options["guest_lock_owner_pin"] is None:
        options["guest_lock_owner_pin"] = ""
    if (
        not isinstance(options["guest_lock_owner_pin"], str)
        or len(options["guest_lock_owner_pin"]) > 128
    ):
        raise RuntimeError("The guest lock owner PIN must be text of at most 128 characters.")
    for name in (
        "owner_mobile_notification_service",
        "owner_mobile_notification_target",
        "partner_mobile_notification_service",
    ):
        options.setdefault(name, "")
        if not isinstance(options[name], str):
            raise RuntimeError(f"{name} must be a string.")
    options.setdefault("owner_mobile_notification_image_url", "")
    emblem_url = options["owner_mobile_notification_image_url"]
    if not isinstance(emblem_url, str) or (
        emblem_url
        and (
            not re.fullmatch(
                r"/local/[A-Za-z0-9._/-]{1,160}\.(?:png|jpg|jpeg|webp)",
                emblem_url,
                re.IGNORECASE,
            )
            or any(part in {".", ".."} for part in emblem_url.split("/"))
        )
    ):
        raise RuntimeError(
            "The Android notification emblem must be a valid /local image path."
        )
    options.setdefault("physical_telephone_extension", "8000")
    options.setdefault("linphone_extension", "")
    physical_extension = options["physical_telephone_extension"]
    linphone_extension = options["linphone_extension"]
    if not isinstance(physical_extension, str) or not re.fullmatch(
        r"\d{3,5}", physical_extension
    ):
        raise RuntimeError("Physical telephone extension must be 3 to 5 digits.")
    if not isinstance(linphone_extension, str) or (
        linphone_extension
        and not re.fullmatch(r"\d{3,5}", linphone_extension)
    ):
        raise RuntimeError("Linphone extension must be blank or 3 to 5 digits.")
    if linphone_extension and linphone_extension == physical_extension:
        raise RuntimeError("Linphone must use an extension distinct from the physical telephone.")
    mobile_service = options["owner_mobile_notification_service"].strip()
    partner_mobile_service = options[
        "partner_mobile_notification_service"
    ].strip()
    mobile_target = options["owner_mobile_notification_target"].strip()
    if mobile_service and not re.fullmatch(
        r"notify\.mobile_app_[A-Za-z0-9_]{1,80}", mobile_service
    ):
        raise RuntimeError(
            "Set the Companion App notification service to a notify.mobile_app_* service."
        )
    if mobile_target and not re.fullmatch(
        r"[A-Za-z0-9_.@:-]{1,200}", mobile_target
    ):
        raise RuntimeError("The Companion App notification target is invalid.")
    if partner_mobile_service and not re.fullmatch(
        r"notify\.mobile_app_[A-Za-z0-9_]{1,80}",
        partner_mobile_service,
    ):
        raise RuntimeError(
            "Set the partner Companion App service to a notify.mobile_app_* service."
        )
    if options["owner_mobile_notifications_enabled"] and (
        not options["owner_failure_notifications_enabled"] or not mobile_service
    ):
        raise RuntimeError(
            "Enable persistent owner failure notifications and configure the "
            "Companion App notify.mobile_app_* service before enabling mobile notifications."
        )
    if (
        options["owner_mobile_incoming_calls_enabled"]
        and not (mobile_service or partner_mobile_service)
    ):
        raise RuntimeError(
            "Configure an explicitly selected owner or partner notify.mobile_app_* "
            "service before enabling incoming-call notifications."
        )
    for name, default, minimum, maximum in (
        ("audio_library_soft_limit_mb", 10240, 256, 102400),
        ("audio_low_space_reserve_mb", 1024, 64, 16384),
        ("audio_temporary_retention_days", 7, 1, 90),
        ("audio_library_max_upload_mb", 25, 1, 25),
    ):
        options.setdefault(name, default)
        value = options[name]
        if type(value) is not int or not minimum <= value <= maximum:
            raise RuntimeError(
                f"{name} must be an integer from {minimum} to {maximum}."
            )
    options.setdefault("audio_background_gain_db", 0.0)
    background_gain = options["audio_background_gain_db"]
    if (
        isinstance(background_gain, bool)
        or not isinstance(background_gain, (int, float))
        or not math.isfinite(background_gain)
        or not -24 <= background_gain <= 6
    ):
        raise RuntimeError("Audio background gain must be from -24 to 6 dB.")
    os.environ["GEMINI_API_KEY"] = str(options.get("gemini_api_key", "")).strip()
    os.environ["GEMINI_REQUEST_TIMEOUT_SECONDS"] = str(request_timeout)
    os.environ["MYSTERY_GENERATION_PIPELINE"] = generation_pipeline
    os.environ["MYSTERY_EXPERIMENTAL_GENERATION_ENABLED"] = (
        "true" if options["experimental_generation_enabled"] else "false"
    )
    os.environ["MYSTERY_BASE_DIR"] = "/data"
    os.environ["MYSTERY_ASTERISK_MEDIA_DIR"] = "/media/asterisk"
    return options, token


OPTIONS = {}
REQUEST_TOKEN = ""
HA_URL = ""
WEBHOOK_ID = ""
HANDSET_SAFETY_DELAY_SECONDS = DEFAULT_HANDSET_SAFETY_DELAY_SECONDS
engine = None
work_queue = queue.Queue(maxsize=QUEUE_SIZE)
pending_job_ids = set()
job_ids_lock = threading.Lock()
christmas_call_lock = threading.Lock()
DELIVERY_JOURNAL = None
DELIVERY_COORDINATOR = None
AUDIO_LIBRARY = None
AUDIO_MANAGEMENT_SERVER = None


def configure(options_path=OPTIONS_PATH):
    global OPTIONS, REQUEST_TOKEN, HA_URL, WEBHOOK_ID
    global HANDSET_SAFETY_DELAY_SECONDS
    global DELIVERY_JOURNAL, DELIVERY_COORDINATOR, engine
    OPTIONS, REQUEST_TOKEN = load_options(options_path)
    OPTIONS["_silent_test_lock"] = SILENT_TEST_LOCK
    HA_URL = str(OPTIONS.get("home_assistant_url", "http://homeassistant:8123")).rstrip("/")
    HANDSET_SAFETY_DELAY_SECONDS = OPTIONS.get(
        "handset_safety_delay_seconds", DEFAULT_HANDSET_SAFETY_DELAY_SECONDS
    )
    parsed_ha_url = urllib.parse.urlsplit(HA_URL)
    if parsed_ha_url.scheme not in ("http", "https") or not parsed_ha_url.hostname:
        raise RuntimeError("Set Home Assistant URL to a reachable http or https address.")
    WEBHOOK_ID = str(OPTIONS["webhook_id"])
    sys.path.insert(0, os.path.dirname(__file__))
    engine = importlib.import_module("engine")
    engine.configure_gemini_request_timeout(
        OPTIONS.get(
            "gemini_request_timeout_seconds",
            engine.DEFAULT_GEMINI_TEXT_CONFIG.request_timeout_seconds,
        )
    )
    DELIVERY_JOURNAL = DeliveryJournal(
        os.path.join(engine.BASE_DIR, "delivery_attempts.json")
    )
    DELIVERY_COORDINATOR = DeliveryCoordinator(
        DELIVERY_JOURNAL,
        HANDSET_SAFETY_DELAY_SECONDS,
        on_eligible=dispatch_ready_webhook,
        is_current=_attempt_is_current,
    )
    engine.reconcile_prepared_played_history()
    readiness = engine.configure_christmas_readiness(OPTIONS)
    LOG.info(
        "Christmas special readiness checked armed=%s; provider-free prepared packages only.",
        readiness.get("armed") is True,
    )
    LOG.info(
        "Experimental story-generation configuration model=%s thinking_level=%s "
        "request_timeout_seconds=%s; normal gameplay uses prepared local adventures.",
        engine.GEMINI_TEXT_CONFIG.model,
        engine.GEMINI_TEXT_CONFIG.thinking_level,
        engine.GEMINI_TEXT_CONFIG.request_timeout_seconds,
    )


def start_audio_services():
    """Start local audio storage and the unexposed Home Assistant ingress listener."""
    global AUDIO_LIBRARY, AUDIO_MANAGEMENT_SERVER
    audio_library_module = importlib.import_module("audio_library")
    audio_management_module = importlib.import_module("audio_management")
    try:
        AUDIO_LIBRARY = audio_library_module.AudioLibrary(
            os.path.join(engine.BASE_DIR, "audio_library"),
            soft_limit_bytes=OPTIONS["audio_library_soft_limit_mb"] * 1024**2,
            low_space_min_bytes=OPTIONS["audio_low_space_reserve_mb"] * 1024**2,
            max_upload_bytes=OPTIONS["audio_library_max_upload_mb"] * 1024**2,
        )
        AUDIO_LIBRARY.cleanup_temporary(
            OPTIONS["audio_temporary_retention_days"]
        )
    except (audio_library_module.AudioLibraryError, OSError) as error:
        AUDIO_LIBRARY = None
        engine.configure_local_audio(None, OPTIONS)
        LOG.error(
            "Audio catalogue unavailable; telephone production remains on its "
            "existing speech path (%s).",
            type(error).__name__,
        )
        return False

    engine.configure_local_audio(AUDIO_LIBRARY, OPTIONS)
    try:
        AUDIO_MANAGEMENT_SERVER = audio_management_module.create_server(
            ("0.0.0.0", AUDIO_LIBRARY_INGRESS_PORT),
            AUDIO_LIBRARY,
            engine,
            OPTIONS,
            max_upload_bytes=OPTIONS["audio_library_max_upload_mb"] * 1024**2,
            delivery_journal=DELIVERY_JOURNAL,
            delivery_dispatcher=dispatch_ready_webhook,
            mobile_notification_dispatcher=dispatch_mobile_incoming_notification,
            silent_test_lock=SILENT_TEST_LOCK,
            silent_test_delivery_active=has_pending_jobs,
        )
    except OSError as error:
        AUDIO_MANAGEMENT_SERVER = None
        LOG.error(
            "Audio library is ready but the ingress management listener could "
            "not bind (%s).",
            type(error).__name__,
        )
        return False
    threading.Thread(
        target=AUDIO_MANAGEMENT_SERVER.serve_forever,
        name="audio-library-ingress",
        daemon=True,
    ).start()
    LOG.info(
        "Audio library ready at %s; authenticated Home Assistant ingress is %s.",
        AUDIO_LIBRARY.root,
        "enabled" if OPTIONS["audio_library_management_enabled"] else "disabled",
    )
    return True


def recover_interrupted_christmas_work():
    status = engine.load_christmas_status()
    current_status = status.get("status")
    diagnostic = None
    recovered_status = current_status
    if status.get("scheduled_started") and current_status in {
        "preparing",
        "ringing",
        "ready",
    }:
        recovered_status = "failed"
        diagnostic = "call_interrupted_by_restart"
    elif current_status == "preparing":
        recovered_status = "failed"
        diagnostic = "preparation_interrupted_by_restart"

    rehearsal_status = status.get("rehearsal_status")
    if rehearsal_status in {"queued", "ringing"}:
        rehearsal_status = "failed"
        diagnostic = diagnostic or "rehearsal_interrupted_by_restart"

    if recovered_status != current_status or rehearsal_status != status.get(
        "rehearsal_status"
    ):
        engine.set_christmas_status(
            recovered_status,
            diagnostic=diagnostic,
            rehearsal_status=rehearsal_status,
            call_attempt_active=False,
            call_attempt_job_id="",
            call_attempt_rehearsal=False,
        )


def recover_interrupted_delivery_work():
    if not DELIVERY_JOURNAL:
        return
    if DELIVERY_COORDINATOR:
        DELIVERY_COORDINATOR.cancel_all()
    for attempt in DELIVERY_JOURNAL.recover_after_restart():
        if attempt.get("purpose") == "special_ring_test":
            application = getattr(AUDIO_MANAGEMENT_SERVER, "mobile_application", None)
            result = dict(attempt.get("special_notification_result") or {})
            clear = attempt.get("special_notification_clear")
            if isinstance(clear, dict):
                result["notification_clear"] = clear.get("status")
                result["notification_clear_diagnostic"] = clear.get("diagnostic")
            if application is None or not application._record_special_ring_test_report(
                "cancelled_after_restart", result=result
            ):
                LOG.error(
                    "Interrupted special ring test report could not be saved stage=restart_recovery."
                )
        if attempt.get("transition_id") and engine.gameplay_delivery_is_current(
            attempt
        ) and engine.gameplay_delivery_attempt_is_current(
            attempt.get("job_id"), attempt["transition_id"]
        ):
            engine.record_gameplay_delivery(
                attempt["job_id"],
                attempt["transition_id"],
                attempt["status"],
            )


def send_ready_webhook(
    job_id,
    used_fallback,
    christmas=False,
    rehearsal=False,
    attempt_id=None,
    transition_id=None,
    operational_failure=None,
    callback_requested=True,
    initiation_type=None,
    destination=None,
    destination_extension=None,
):
    target = f"{HA_URL}/api/webhook/{urllib.parse.quote(WEBHOOK_ID, safe='')}"
    payload_data = {
        "job_id": job_id,
        "fallback": used_fallback,
        "christmas": christmas,
        "rehearsal": rehearsal,
    }
    failure_notice_enabled = (
        OPTIONS.get("owner_failure_notifications_enabled") is True
        and operational_failure is not None
    )
    if not christmas and not rehearsal:
        payload_data.update(
            {
                "attempt_id": attempt_id,
                "transition_id": transition_id or "",
                "initiation_type": initiation_type or "telephone_originated",
                "destination": destination or "physical_telephone",
                "destination_extension": destination_extension or "",
            }
        )
    if failure_notice_enabled:
        failure_context = _validated_operational_failure(
            operational_failure, job_id=job_id
        )
        payload_data.update(
            {
                "operational_failure": True,
                "failure_stage": failure_context["processing_stage"],
                "failure_category": failure_context["failure_category"],
                "callback_requested": callback_requested is True,
                "recovery_attempted": failure_context["recovery_attempted"],
                "diagnostic_reference": failure_context["diagnostic_reference"],
            }
        )
        if OPTIONS.get("owner_mobile_notifications_enabled") is True:
            mobile_service = OPTIONS.get(
                "owner_mobile_notification_service", ""
            ).strip()
            mobile_target = OPTIONS.get(
                "owner_mobile_notification_target", ""
            ).strip()
            if mobile_service and re.fullmatch(
                r"notify\.mobile_app_[A-Za-z0-9_]{1,80}", mobile_service
            ):
                payload_data["mobile_notification_service"] = mobile_service
                if mobile_target:
                    payload_data["mobile_notification_target"] = mobile_target
    payload = json.dumps(payload_data).encode("utf-8")
    request = urllib.request.Request(
        target,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                if 200 <= response.status < 300:
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt < 2:
                time.sleep(2**attempt)
    if failure_notice_enabled:
        LOG.error(
            "Home Assistant handoff failed job_id=%s callback_requested=%s.",
            job_id,
            callback_requested is True,
        )
    else:
        LOG.error("Could not notify Home Assistant that call audio is ready.")
    return False


def dispatch_mobile_incoming_notification(
    attempt,
    reference,
    clear=False,
):
    if OPTIONS.get("owner_mobile_incoming_calls_enabled") is not True:
        return False
    target = (
        attempt.get("notification_target")
        if isinstance(attempt, dict)
        else None
    )
    if target is None:
        target = "owner"
    if target not in {"owner", "partner"}:
        LOG.info(
            "Incoming mobile notification suppressed stage=target_selection "
            "category=screen_only."
        )
        return False
    service_key = (
        "owner_mobile_notification_service"
        if target == "owner"
        else "partner_mobile_notification_service"
    )
    service = str(
        OPTIONS.get(service_key, "")
    ).strip()
    if not re.fullmatch(r"notify\.mobile_app_[A-Za-z0-9_]{1,80}", service):
        LOG.error(
            "Incoming mobile notification rejected stage=configuration "
            "category=%s_device_service_unavailable.",
            target,
        )
        return False
    job_id = attempt.get("job_id") if isinstance(attempt, dict) else None
    attempt_id = attempt.get("attempt_id") if isinstance(attempt, dict) else None
    if (
        not isinstance(job_id, str)
        or not re.fullmatch(r"\d{12}", job_id)
        or not isinstance(attempt_id, str)
        or not re.fullmatch(r"[0-9a-f]{32}", attempt_id)
    ):
        LOG.error(
            "Incoming mobile notification rejected stage=payload_validation "
            "category=delivery_identity_invalid."
        )
        return False
    payload_data = {
        "incoming_visual_call": not clear,
        "cancel_visual_notification": clear,
        "callback_requested": False,
        "mobile_notification_service": service,
        "notification_tag": f"boomyers_delivery_{job_id}",
    }
    if not clear:
        if (
            not isinstance(reference, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", reference)
            or attempt.get("destination") != "home_assistant"
            or attempt.get("status") != "visual_pending"
        ):
            LOG.error(
                "Incoming mobile notification rejected stage=payload_validation "
                "category=delivery_reference_invalid."
            )
            return False
        notification_path = (
            "/hassio/ingress/boomyers_mystery_phone/"
            f"?notification_ref={urllib.parse.quote(reference, safe='')}"
        )
        payload_data.update(
            {
                "notification_url": notification_path,
                "silent_test": attempt.get("silent_test") is True,
            }
        )
    payload = json.dumps(payload_data).encode("utf-8")
    target = f"{HA_URL}/api/webhook/{urllib.parse.quote(WEBHOOK_ID, safe='')}"
    request = urllib.request.Request(
        target,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            accepted = 200 <= response.status < 300
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        LOG.error(
            "Incoming mobile notification handoff failed job_id=%s "
            "stage=home_assistant_webhook category=%s.",
            job_id,
            type(error).__name__,
        )
        return False
    if not accepted:
        LOG.error(
            "Incoming mobile notification handoff rejected job_id=%s "
            "stage=home_assistant_webhook status_code=%s.",
            job_id,
            response.status,
        )
    return accepted


def _validated_operational_failure(value, job_id=None):
    if not isinstance(value, dict) or set(value) not in (
        {"processing_stage", "failure_category"},
        {
            "processing_stage",
            "failure_category",
            "recovery_attempted",
            "diagnostic_reference",
        },
    ):
        raise ValueError("Invalid operational failure context.")
    return _operational_failure_context(
        value["processing_stage"],
        value["failure_category"],
        recovery_attempted=value.get("recovery_attempted", False),
        diagnostic_reference=value.get("diagnostic_reference"),
        job_id=job_id,
    )


def _operational_failure_context(
    processing_stage,
    failure_category,
    *,
    recovery_attempted=False,
    diagnostic_reference=None,
    job_id=None,
):
    if not isinstance(processing_stage, str) or not re.fullmatch(
        r"[a-z][a-z0-9_]{0,63}", processing_stage
    ):
        raise ValueError("Invalid operational processing stage.")
    if not isinstance(failure_category, str):
        failure_category = "processing_error"
    failure_category = failure_category.casefold()
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", failure_category):
        failure_category = "processing_error"
    if type(recovery_attempted) is not bool:
        recovery_attempted = False
    if not isinstance(diagnostic_reference, str) or not re.fullmatch(
        r"(?:generation-recovery|preparation-progress)/[A-Za-z0-9._-]{1,120}\.json",
        diagnostic_reference,
    ):
        safe_job_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(job_id or "unknown"))[:100]
        diagnostic_reference = f"preparation-progress/{safe_job_id}.json"
    return {
        "processing_stage": processing_stage,
        "failure_category": failure_category,
        "recovery_attempted": recovery_attempted,
        "diagnostic_reference": diagnostic_reference,
    }


def _handoff_operational_failure(
    job_id,
    failure_context,
    *,
    callback_pending,
    used_fallback,
):
    if OPTIONS.get("owner_failure_notifications_enabled") is not True:
        return False
    accepted = send_ready_webhook(
        job_id,
        used_fallback,
        operational_failure=failure_context,
        callback_requested=callback_pending,
    )
    if accepted:
        LOG.warning(
            "Operational failure handoff accepted job_id=%s stage=%s "
            "category=%s callback_pending=%s.",
            job_id,
            failure_context["processing_stage"],
            failure_context["failure_category"],
            callback_pending,
        )
    return accepted


def _handoff_callback_failure(job_id, failure_category):
    failure_context = _operational_failure_context(
        "callback_delivery",
        failure_category,
        job_id=job_id,
    )
    return _handoff_operational_failure(
        job_id,
        failure_context,
        callback_pending=False,
        used_fallback=False,
    )


def _recording_type_for(code, context, used_fallback):
    if used_fallback:
        return "technical_notification"
    if code == "0202":
        return "explicit_replay_0202"
    if code == "0505":
        return "current_stage_recovery_0505"
    action = context.get("action")
    if action == "case_opening":
        return "opening_scene"
    if action in {"give_up"} or context.get("terminal_outcome"):
        return "ending_scene"
    if action == "correct_answer":
        return "correct_answer_response"
    if action == "incorrect_answer":
        return "incorrect_answer_response"
    if action == "hint":
        return "hint"
    if code == "0001" or context.get("case_id") is None:
        return "technical_notification"
    return "original_narrative"


def _attempt_is_current(attempt):
    if (
        isinstance(attempt, dict)
        and attempt.get("purpose") == "christmas_soundcheck"
    ):
        if OPTIONS.get("silent_test_mode") is True:
            return False
        state = engine.load_state()
        if (
            isinstance(state, dict)
            and state.get("terminal_outcome") not in {"success", "failure"}
        ):
            return False
        try:
            identity = engine.christmas_soundcheck_identity(
                attempt.get("adventure_id"), attempt.get("revision")
            )
        except (OSError, RuntimeError, ValueError):
            return False
        return secrets.compare_digest(
            identity["content_sha256"],
            attempt.get("soundcheck_content_sha256", ""),
        )
    if not engine.gameplay_delivery_is_current(attempt):
        return False
    transition_id = attempt.get("transition_id")
    return not transition_id or engine.gameplay_delivery_attempt_is_current(
        attempt.get("job_id"), transition_id
    )


def _record_engine_delivery_status(attempt, event):
    if (
        isinstance(attempt, dict)
        and attempt.get("purpose") == "christmas_soundcheck"
    ):
        return True
    transition_id = attempt.get("transition_id")
    if transition_id:
        return engine.record_gameplay_delivery(
            attempt["job_id"], transition_id, event
        )
    return True


def _record_soundcheck_delivery_outcome(attempt):
    management_server = AUDIO_MANAGEMENT_SERVER
    application = getattr(management_server, "mobile_application", None)
    if application is None:
        LOG.error(
            "Soundcheck outcome could not be recorded job_id=%s "
            "stage=readiness_persistence category=interface_unavailable.",
            attempt.get("job_id", "unknown"),
        )
        return False
    try:
        application.record_christmas_soundcheck_delivery_outcome(attempt)
    except (OSError, RuntimeError, ValueError) as error:
        LOG.error(
            "Soundcheck outcome could not be recorded job_id=%s "
            "stage=readiness_persistence category=%s.",
            attempt.get("job_id", "unknown"),
            type(error).__name__,
        )
        return False
    return True


def dispatch_ready_webhook(attempt):
    if not _attempt_is_current(attempt):
        try:
            DELIVERY_JOURNAL.cancel(
                attempt["job_id"],
                attempt["attempt_id"],
                attempt.get("transition_id"),
            )
        except DeliveryConflict:
            pass
        return
    expiry_timer = threading.Timer(
        max(0, attempt.get("callback_expires_at", time.time()) - time.time()),
        _expire_unclaimed_callback,
        args=(
            attempt["job_id"],
            attempt["attempt_id"],
            attempt.get("transition_id"),
        ),
    )
    expiry_timer.daemon = True
    expiry_timer.start()
    accepted = send_ready_webhook(
        attempt["job_id"],
        attempt.get("fallback", False),
        attempt_id=attempt["attempt_id"],
        transition_id=attempt.get("transition_id"),
        operational_failure=attempt.get("operational_failure"),
        initiation_type=attempt.get(
            "initiation_type", "telephone_originated"
        ),
        destination=attempt.get("destination", "physical_telephone"),
        destination_extension=attempt.get("destination_extension"),
    )
    event = "ready_webhook_accepted" if accepted else "ready_webhook_failed"
    try:
        updated, applied = DELIVERY_JOURNAL.record_event(
            attempt["job_id"],
            attempt["attempt_id"],
            attempt.get("transition_id"),
            event,
        )
    except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
        LOG.warning(
            "Could not persist ready webhook outcome job_id=%s category=%s.",
            attempt["job_id"],
            type(error).__name__,
        )
        return
    if applied:
        if not _record_engine_delivery_status(updated, event):
            LOG.info(
                "Stale gameplay delivery status ignored job_id=%s event=%s.",
                attempt["job_id"],
                event,
            )
        if attempt.get("purpose") == "christmas_soundcheck":
            if not accepted:
                _record_soundcheck_delivery_outcome(updated)
        else:
            engine.record_gameplay_notification(
                attempt["job_id"],
                "webhook_accepted" if accepted else "webhook_failed",
                used_fallback=attempt.get("fallback", False),
            )
    LOG.info(
        "Regular ready notification job_id=%s initiation_type=%s destination=%s "
        "outcome=%s caller_disconnect_observed=%s handset_state=unconfirmed",
        attempt["job_id"],
        attempt.get("initiation_type", "telephone_originated"),
        attempt.get("destination", "physical_telephone"),
        "accepted" if accepted else "failed",
        attempt.get("origin_hung_up_at") is not None,
    )


def _expire_delivery_claim(job_id, attempt_id, transition_id):
    attempt = DELIVERY_JOURNAL.get(job_id)
    if (
        not attempt
        or attempt.get("attempt_id") != attempt_id
        or attempt.get("status") != "origination_claimed"
        or attempt.get("claim_expires_at", 0) > time.time()
    ):
        return
    try:
        updated, applied = DELIVERY_JOURNAL.record_event(
            job_id, attempt_id, transition_id, "origination_failed"
        )
    except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
        LOG.warning(
            "Could not expire callback claim job_id=%s category=%s.",
            job_id,
            type(error).__name__,
        )
        return
    if applied:
        if _record_engine_delivery_status(updated, "origination_failed"):
            _handoff_callback_failure(job_id, "origination_claim_expired")


def _expire_unclaimed_callback(job_id, attempt_id, transition_id):
    try:
        attempt = DELIVERY_JOURNAL.expire_unclaimed_callback(
            job_id, attempt_id, transition_id
        )
    except (OSError, RuntimeError) as error:
        LOG.warning(
            "Could not expire unclaimed callback job_id=%s category=%s.",
            job_id,
            type(error).__name__,
        )
        return
    if attempt:
        if _record_engine_delivery_status(attempt, "expired"):
            _handoff_callback_failure(job_id, "callback_expired")


def _expire_ordinary_call(job_id, attempt_id, transition_id):
    try:
        attempt = DELIVERY_JOURNAL.expire_active_call(
            job_id, attempt_id, transition_id
        )
    except (OSError, RuntimeError) as error:
        LOG.warning(
            "Could not expire ordinary callback job_id=%s category=%s.",
            job_id,
            type(error).__name__,
        )
        return
    if attempt:
        if _record_engine_delivery_status(attempt, "expired"):
            _handoff_callback_failure(job_id, "callback_timed_out")


def _expire_origin_wait(job_id, origin_channel_id):
    try:
        attempt = DELIVERY_JOURNAL.expire_origin(job_id, origin_channel_id)
    except DeliveryConflict:
        return
    except (OSError, RuntimeError) as error:
        LOG.warning(
            "Could not expire originating call job_id=%s category=%s.",
            job_id,
            type(error).__name__,
        )
        return
    if not attempt.get("origin_expired"):
        return
    if attempt.get("transition_id") and _attempt_is_current(attempt):
        _record_engine_delivery_status(attempt, "expired")
    if DELIVERY_COORDINATOR:
        DELIVERY_COORDINATOR.cancel(job_id)


def _handle_origin_event(body):
    job_id = body.get("job_id")
    origin_channel_id = body.get("origin_channel_id")
    if (
        not isinstance(origin_channel_id, str)
        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", origin_channel_id)
    ):
        return 400, {"error": "invalid originating channel identifier"}
    event = body.get("event")
    try:
        if event == "origin_hangup":
            if job_id is not None and (
                not isinstance(job_id, str)
                or not re.fullmatch(r"\d{12}", job_id)
            ):
                return 400, {"error": "invalid delivery identifier"}
            attempt = DELIVERY_JOURNAL.caller_hung_up_by_origin(
                origin_channel_id, job_id
            )
            if attempt:
                DELIVERY_COORDINATOR.consider(attempt["job_id"])
                return 200, {"status": "recorded"}
            return 200, {"status": "pending"}
        if event == "origin_expired":
            if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
                return 400, {"error": "invalid delivery identifier"}
            attempt = DELIVERY_JOURNAL.expire_origin(job_id, origin_channel_id)
            if attempt.get("transition_id") and _attempt_is_current(attempt):
                _record_engine_delivery_status(attempt, "expired")
            if DELIVERY_COORDINATOR:
                DELIVERY_COORDINATOR.cancel(job_id)
            return 200, {"status": "expired"}
    except DeliveryConflict:
        return 409, {"error": "stale originating call event"}
    except (OSError, RuntimeError) as error:
        LOG.error(
            "Could not persist originating call event job_id=%s category=%s.",
            job_id,
            type(error).__name__,
        )
        return 500, {"error": "delivery event could not be saved"}
    return 400, {"error": "invalid delivery event"}


def allocate_job_id():
    with job_ids_lock:
        while True:
            job_id = f"{secrets.randbelow(10**12):012d}"
            audio_path = os.path.join(engine.MEDIA_DIR, f"{job_id}.wav")
            journal_has_job = bool(
                DELIVERY_JOURNAL and DELIVERY_JOURNAL.get(job_id)
            )
            if (
                job_id not in pending_job_ids
                and not journal_has_job
                and not os.path.exists(audio_path)
            ):
                pending_job_ids.add(job_id)
                return job_id


def release_job_id(job_id):
    with job_ids_lock:
        pending_job_ids.discard(job_id)


def has_pending_jobs():
    with job_ids_lock:
        return bool(pending_job_ids) or not work_queue.empty()


def cleanup_old_job_audio():
    cutoff = time.time() - JOB_AUDIO_RETENTION_SECONDS
    with job_ids_lock:
        pending = set(pending_job_ids)
    for filename in os.listdir(engine.MEDIA_DIR):
        match = re.fullmatch(r"(\d{12})\.wav", filename)
        if not match or match.group(1) in pending:
            continue
        path = os.path.join(engine.MEDIA_DIR, filename)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except FileNotFoundError:
            continue
        except OSError as err:
            LOG.warning("Could not remove expired call audio (%s).", type(err).__name__)


def ensure_regular_job_audio(audio_path, used_fallback):
    if engine._validate_asterisk_wav(audio_path):
        if used_fallback:
            try:
                engine.copy_audio(audio_path, engine.LAST_NOTIFICATION_WAV)
            except OSError as err:
                LOG.error(
                    "Could not retain technical notification audio (%s).",
                    type(err).__name__,
                )
                return False, used_fallback
        return True, used_fallback

    LOG.error(
        "Prepared telephone audio is missing or invalid; using the offline message."
    )
    try:
        engine.copy_audio(engine.UNAVAILABLE_AUDIO, audio_path)
    except OSError as err:
        LOG.error(
            "Could not prepare offline audio (%s); this call cannot be returned.",
            type(err).__name__,
        )
        return False, used_fallback

    if not engine._validate_asterisk_wav(audio_path):
        LOG.error("Offline message WAV is missing or invalid; this call cannot be returned.")
        return False, used_fallback
    try:
        engine.copy_audio(audio_path, engine.LAST_NOTIFICATION_WAV)
    except OSError as err:
        LOG.error(
            "Could not retain technical notification audio (%s).",
            type(err).__name__,
        )
        return False, used_fallback
    return True, True


def prepare_rehearsal_audio(job_id, audio_path):
    with christmas_call_lock:
        status = engine.load_christmas_status()
        if (
            status.get("status") != "ready"
            or status.get("scheduled_started")
            or status.get("rehearsal_status") != "queued"
            or status.get("rehearsal_job_id") != job_id
        ):
            return False

    engine.copy_christmas_opening(audio_path)

    with christmas_call_lock:
        status = engine.load_christmas_status()
        if (
            status.get("status") != "ready"
            or status.get("scheduled_started")
            or status.get("rehearsal_status") != "queued"
            or status.get("rehearsal_job_id") != job_id
        ):
            return False
        engine.set_christmas_status(
            "ready",
            rehearsal_status="queued",
            rehearsal_job_id=job_id,
        )
    return True


def scheduled_call_is_queued(job_id):
    status = engine.load_christmas_status()
    return (
        status.get("status") == "preparing"
        and status.get("scheduled_started")
        and status.get("job_id") == job_id
    )


def _record_audio_preparation_failure(job_id):
    try:
        recorded = DELIVERY_JOURNAL.fail_audio_preparation(job_id)
    except (AttributeError, DeliveryConflict, OSError, RuntimeError, ValueError) as error:
        LOG.warning(
            "Could not persist audio preparation failure job_id=%s category=%s.",
            job_id,
            type(error).__name__,
        )
        return False
    if not recorded:
        LOG.warning(
            "Audio preparation failure was stale or already terminal job_id=%s.",
            job_id,
        )
    return recorded


def process_queue():
    while True:
        job_id, code = work_queue.get()
        audio_path = (
            os.path.join(engine.MEDIA_DIR, f"{job_id}.wav") if job_id else None
        )
        if code in {
            "CHRISTMAS_PREPARE",
            "CHRISTMAS_PREPARE_FORCE",
            "CHRISTMAS_REHEARSAL",
            "SURPRISE_CHRISTMAS",
        }:
            LOG.warning(
                "Legacy Christmas worker request rejected code=%s; no provider, "
                "playback, or telephone delivery was started.",
                code,
            )
            if job_id:
                release_job_id(job_id)
            work_queue.task_done()
            continue
        used_fallback = False
        failure_context = None
        christmas = code == "SURPRISE_CHRISTMAS"
        rehearsal = code == "CHRISTMAS_REHEARSAL"
        try:
            if code in {"CHRISTMAS_PREPARE", "CHRISTMAS_PREPARE_FORCE"}:
                engine.prepare_christmas_case(
                    force=code == "CHRISTMAS_PREPARE_FORCE"
                )
                work_queue.task_done()
                continue
            if rehearsal:
                if not prepare_rehearsal_audio(job_id, audio_path):
                    LOG.info("Cancelled or stale Christmas rehearsal was not rung.")
                    release_job_id(job_id)
                    work_queue.task_done()
                    continue
                try:
                    send_ready_webhook(
                        job_id, False, christmas=True, rehearsal=True
                    )
                finally:
                    release_job_id(job_id)
                    work_queue.task_done()
                continue
            if christmas and not scheduled_call_is_queued(job_id):
                LOG.info("Cancelled or stale Christmas call was not started.")
                release_job_id(job_id)
                work_queue.task_done()
                continue
            if christmas and not engine.christmas_schedule_authorized(
                options=OPTIONS
            ):
                engine.set_christmas_status(
                    "failed", diagnostic="scheduled_readiness_not_authorized"
                )
                LOG.warning(
                    "Scheduled special failed its trigger-time readiness check; "
                    "no playback or callback was started."
                )
                release_job_id(job_id)
                work_queue.task_done()
                continue
            cleanup_old_job_audio()
            def progress_callback(snapshot):
                LOG.info(
                    "Preparation progress job_id=%s status=%s stage=%s "
                    "elapsed_seconds=%s requests=%s/%s recovery_attempted=%s.",
                    snapshot.get("job_id"),
                    snapshot.get("status"),
                    snapshot.get("stage"),
                    snapshot.get("elapsed_seconds"),
                    snapshot.get("request_count"),
                    snapshot.get("request_ceiling"),
                    snapshot.get("recovery_attempted", False),
                )

            with engine.preparation_operation(
                job_id,
                OPTIONS.get("preparation_deadline_seconds", 1800),
                progress_callback=progress_callback,
            ):
                playback_ready = engine.handle_dial(code, audio_path)
                if christmas and not playback_ready:
                    engine.set_christmas_status(
                        "failed", diagnostic="prepared_special_unavailable"
                    )
                    LOG.warning(
                        "Scheduled special did not prepare a validated local opening; "
                        "no callback was started."
                    )
                    release_job_id(job_id)
                    work_queue.task_done()
                    continue
                engine.emit_preparation_progress(
                    "callback_audio_ready", status="completed"
                )
        except Exception as err:
            failure_category = (
                err.category
                if isinstance(
                    err,
                    (engine.GeminiRequestError, engine.GeminiGenerationError),
                )
                else type(err).__name__
            )
            failure_context = _operational_failure_context(
                getattr(err, "processing_stage", None)
                or "adventure_preparation",
                str(failure_category),
                recovery_attempted=getattr(
                    err, "recovery_attempted", False
                ),
                diagnostic_reference=getattr(
                    err, "report_reference", None
                ),
                job_id=job_id,
            )
            if code in {"CHRISTMAS_PREPARE", "CHRISTMAS_PREPARE_FORCE"}:
                LOG.error(
                    "Christmas preparation failed (category=%s).",
                    failure_category,
                )
                work_queue.task_done()
                continue
            if christmas:
                LOG.error(
                    "Could not load the prepared Christmas call (%s).",
                    failure_category,
                )
                with christmas_call_lock:
                    status = engine.load_christmas_status()
                    if status.get("status") != "cancelled":
                        engine.set_christmas_status(
                            "failed", diagnostic=failure_category
                        )
                release_job_id(job_id)
                work_queue.task_done()
                continue
            if rehearsal:
                LOG.error(
                    "Could not load rehearsal audio (%s).", type(err).__name__
                )
                engine.set_christmas_status("ready", rehearsal_status="failed")
                release_job_id(job_id)
                work_queue.task_done()
                continue
            LOG.error(
                "Could not prepare regular job_id=%s (%s); using the offline message.",
                job_id,
                failure_category,
            )
            try:
                engine.copy_audio(engine.UNAVAILABLE_AUDIO, audio_path)
                used_fallback = True
            except OSError as fallback_error:
                LOG.error(
                    "Could not prepare offline audio (%s); this call cannot be returned.",
                    type(fallback_error).__name__,
                )
                failure_context = _operational_failure_context(
                    "fallback_audio_preparation",
                    type(fallback_error).__name__,
                    job_id=job_id,
                )
                _record_audio_preparation_failure(job_id)
                _handoff_operational_failure(
                    job_id,
                    failure_context,
                    callback_pending=False,
                    used_fallback=False,
                )
                release_job_id(job_id)
                work_queue.task_done()
                continue
        if not christmas and not rehearsal:
            audio_ready, used_fallback = ensure_regular_job_audio(
                audio_path, used_fallback
            )
            if not audio_ready:
                prior_failure = (
                    f"_after_{failure_context['failure_category']}"
                    if failure_context
                    else ""
                )
                failure_context = _operational_failure_context(
                    "fallback_audio_preparation",
                    f"offline_fallback_unavailable{prior_failure}",
                    job_id=job_id,
                )
                _record_audio_preparation_failure(job_id)
                _handoff_operational_failure(
                    job_id,
                    failure_context,
                    callback_pending=False,
                    used_fallback=False,
                )
                release_job_id(job_id)
                work_queue.task_done()
                continue
            if used_fallback and failure_context is None:
                failure_context = _operational_failure_context(
                    "telephone_audio_validation",
                    "prepared_audio_invalid",
                    job_id=job_id,
                )
        try:
            if christmas:
                time.sleep(CHRISTMAS_READY_GRACE_SECONDS)
                with christmas_call_lock:
                    status = engine.load_christmas_status()
                    notify_ha = (
                        status.get("status") == "preparing"
                        and status.get("job_id") == job_id
                    )
                    if notify_ha:
                        engine.set_christmas_status("ready", job_id=job_id)
                if notify_ha:
                    send_ready_webhook(job_id, used_fallback, christmas=True)
                else:
                    LOG.info("Prepared Christmas call was cancelled or became stale.")
            else:
                try:
                    context = engine.gameplay_delivery_context(job_id, code)
                    attempt = DELIVERY_JOURNAL.prepare_audio(
                        job_id,
                        DELIVERY_JOURNAL.get(job_id)["attempt_id"],
                        context,
                        _recording_type_for(code, context, used_fallback),
                        used_fallback,
                        operational_failure=(
                            failure_context if used_fallback else None
                        ),
                    )
                    if attempt.get("transition_id"):
                        registered = engine.register_gameplay_delivery_attempt(
                            job_id, attempt["transition_id"]
                        )
                        if not registered:
                            DELIVERY_JOURNAL.cancel(
                                job_id,
                                attempt["attempt_id"],
                                attempt.get("transition_id"),
                            )
                            LOG.info(
                                "Stale regular recording retained without "
                                "callback job_id=%s.",
                                job_id,
                            )
                            continue
                    if not attempt.get("origin_channel_id"):
                        DELIVERY_JOURNAL.cancel(
                            job_id,
                            attempt["attempt_id"],
                            attempt.get("transition_id"),
                        )
                        if attempt.get("transition_id"):
                            engine.record_gameplay_delivery(
                                job_id,
                                attempt["transition_id"],
                                "cancelled",
                            )
                        LOG.warning(
                            "Regular callback withheld job_id=%s "
                            "reason=origin_hangup_tracking_unavailable.",
                            job_id,
                        )
                    else:
                        DELIVERY_COORDINATOR.consider(job_id)
                        LOG.info(
                            "Regular audio prepared job_id=%s type=%s "
                            "fallback=%s caller_hangup_pending=true",
                            job_id,
                            attempt["recording_type"],
                            used_fallback,
                        )
                except (AttributeError, DeliveryConflict, OSError, RuntimeError, ValueError) as err:
                    LOG.error(
                        "Could not register prepared delivery job_id=%s "
                        "category=%s; no callback will be sent.",
                        job_id,
                        type(err).__name__,
                    )
        finally:
            release_job_id(job_id)
            work_queue.task_done()


class MysteryPhoneHandler(BaseHTTPRequestHandler):
    server_version = "BooMyersMysteryPhone/1"

    def log_message(self, format_string, *args):
        LOG.info("HTTP %s - %s", self.address_string(), format_string % args)

    def send_json(self, status, body):
        response_body = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()
        self.wfile.write(response_body)

    def send_text(self, status, body):
        response_body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()
        self.wfile.write(response_body)

    def queue_scheduled_christmas_call(self):
        self.send_json(
            410,
            {
                "error": (
                    "Scheduled Christmas delivery is disabled in this release."
                )
            },
        )

    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
            return
        if self.path == "/christmas/status":
            authorization = self.headers.get("Authorization", "")
            if not hmac.compare_digest(
                authorization, f"Bearer {REQUEST_TOKEN}"
            ):
                self.send_json(401, {"error": "unauthorized"})
                return
            self.send_json(200, engine.load_christmas_status())
            return
        self.send_json(404, {"error": "not found"})

    def claim_ordinary_delivery(self, body):
        if OPTIONS.get("silent_test_mode") is True:
            self.send_json(
                409,
                {
                    "error": (
                        "Telephone origination is disabled while Silent Test "
                        "Mode is active."
                    )
                },
            )
            return
        job_id = body.get("job_id")
        attempt_id = body.get("attempt_id")
        transition_id = body.get("transition_id") or None
        if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
            self.send_json(400, {"error": "invalid delivery identifier"})
            return
        if not isinstance(attempt_id, str) or not re.fullmatch(
            r"[0-9a-f]{32}", attempt_id
        ):
            self.send_json(400, {"error": "invalid delivery attempt"})
            return
        if transition_id is not None and (
            not isinstance(transition_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", transition_id)
        ):
            self.send_json(400, {"error": "invalid transition identifier"})
            return
        attempt = DELIVERY_JOURNAL.get(job_id)
        if (
            not attempt
            or attempt.get("attempt_id") != attempt_id
            or attempt.get("transition_id") != transition_id
        ):
            self.send_json(409, {"error": "stale delivery request"})
            return
        configured_extensions = {
            "physical_telephone": OPTIONS["physical_telephone_extension"],
        }
        if OPTIONS.get("linphone_extension"):
            configured_extensions["linphone"] = OPTIONS["linphone_extension"]
        if (
            attempt.get("destination") not in configured_extensions
            or attempt.get("destination_extension")
            != configured_extensions[attempt.get("destination")]
        ):
            self.send_json(409, {"error": "delivery destination is not configured"})
            return
        initiation_type = attempt.get(
            "initiation_type", "telephone_originated"
        )
        if initiation_type == "dashboard_originated":
            if (
                not OPTIONS.get("dashboard_telephone_delivery_enabled", False)
                or attempt.get("origin_channel_id") is not None
                or not isinstance(attempt.get("request_id"), str)
                or not re.fullmatch(r"[0-9a-f]{32}", attempt["request_id"])
            ):
                self.send_json(
                    403,
                    {"error": "dashboard delivery initiation is not authorized"},
                )
                return
        elif initiation_type in {
            "telephone_originated",
            "linphone_originated",
        }:
            origin_hung_up_at = attempt.get("origin_hung_up_at")
            if (
                attempt.get("origin_channel_id") is None
                or not isinstance(origin_hung_up_at, (int, float))
                or isinstance(origin_hung_up_at, bool)
                or time.time()
                < origin_hung_up_at + HANDSET_SAFETY_DELAY_SECONDS
            ):
                self.send_json(409, {"error": "handset safety interval has not elapsed"})
                return
        elif initiation_type == "scheduled_authorized":
            self.send_json(
                403,
                {"error": "scheduled delivery is disabled in this release"},
            )
            return
        else:
            self.send_json(403, {"error": "delivery initiation type is disabled"})
            return
        if not _attempt_is_current(attempt):
            try:
                DELIVERY_JOURNAL.cancel(job_id, attempt_id, transition_id)
            except DeliveryConflict:
                pass
            self.send_json(409, {"error": "stale delivery request"})
            return
        try:
            DELIVERY_JOURNAL.claim_origination(
                job_id, attempt_id, transition_id
            )
        except DeliveryConflict:
            self.send_json(409, {"error": "delivery is already claimed or unavailable"})
            return
        timer = threading.Timer(
            ORIGINATION_CLAIM_TIMEOUT_SECONDS,
            _expire_delivery_claim,
            args=(job_id, attempt_id, transition_id),
        )
        timer.daemon = True
        timer.start()
        try:
            if not _record_engine_delivery_status(
                attempt, "origination_claimed"
            ):
                self.send_json(409, {"error": "stale gameplay delivery"})
                return
        except (OSError, RuntimeError, ValueError) as error:
            LOG.error(
                "Could not persist origination claim job_id=%s category=%s.",
                job_id,
                type(error).__name__,
            )
            self.send_json(500, {"error": "delivery claim could not be saved"})
            return
        self.send_json(200, {"status": "claimed"})

    def validate_ordinary_delivery(self, body):
        job_id = body.get("job_id")
        attempt_id = body.get("attempt_id")
        transition_id = body.get("transition_id") or None
        if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
            self.send_text(400, "invalid")
            return
        if not isinstance(attempt_id, str) or not re.fullmatch(
            r"[0-9a-f]{32}", attempt_id
        ):
            self.send_text(400, "invalid")
            return
        if transition_id is not None and (
            not isinstance(transition_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", transition_id)
        ):
            self.send_text(400, "invalid")
            return
        attempt = DELIVERY_JOURNAL.get(job_id)
        if (
            not attempt
            or attempt.get("attempt_id") != attempt_id
            or attempt.get("transition_id") != transition_id
            or attempt.get("status")
            not in {"origination_requested", "ringing", "answered"}
        ):
            self.send_text(409, "stale")
            return
        if not _attempt_is_current(attempt):
            try:
                updated = DELIVERY_JOURNAL.cancel_unstarted(
                    job_id, attempt_id, transition_id
                )
            except DeliveryConflict:
                pass
            except (OSError, RuntimeError, ValueError) as error:
                LOG.error(
                    "Could not cancel stale delivery job_id=%s category=%s.",
                    job_id,
                    type(error).__name__,
                )
                self.send_text(500, "delivery state could not be saved")
                return
            else:
                try:
                    _record_engine_delivery_status(updated, "cancelled")
                except (OSError, RuntimeError, ValueError) as error:
                    LOG.error(
                        "Could not persist stale delivery state job_id=%s "
                        "category=%s.",
                        job_id,
                        type(error).__name__,
                    )
                    self.send_text(500, "delivery state could not be saved")
                    return
            self.send_text(409, "stale")
            return
        self.send_text(200, "current")

    def record_ordinary_delivery_event(self, body):
        job_id = body.get("job_id")
        attempt_id = body.get("attempt_id")
        transition_id = body.get("transition_id") or None
        event = body.get("event")
        public_events = EVENT_STATES - {
            "audio_preparation_failed",
            "ready_webhook_dispatching",
            "ready_webhook_accepted",
            "ready_webhook_failed",
            "origination_claimed",
        }
        if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
            self.send_json(400, {"error": "invalid delivery identifier"})
            return
        if not isinstance(attempt_id, str) or not re.fullmatch(
            r"[0-9a-f]{32}", attempt_id
        ):
            self.send_json(400, {"error": "invalid delivery attempt"})
            return
        if transition_id is not None and (
            not isinstance(transition_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", transition_id)
        ):
            self.send_json(400, {"error": "invalid transition identifier"})
            return
        if event not in public_events:
            self.send_json(400, {"error": "invalid delivery event"})
            return
        attempt = DELIVERY_JOURNAL.get(job_id)
        if (
            not attempt
            or attempt.get("attempt_id") != attempt_id
            or attempt.get("transition_id") != transition_id
        ):
            self.send_json(409, {"error": "stale delivery event"})
            return
        if not _attempt_is_current(attempt):
            self.send_json(409, {"error": "stale delivery event"})
            return
        try:
            updated, applied = DELIVERY_JOURNAL.record_event(
                job_id, attempt_id, transition_id, event
            )
        except DeliveryConflict:
            self.send_json(409, {"error": "delivery event is out of order"})
            return
        except (OSError, RuntimeError, ValueError) as error:
            LOG.error(
                "Could not persist delivery event job_id=%s category=%s.",
                job_id,
                type(error).__name__,
            )
            self.send_json(500, {"error": "delivery event could not be saved"})
            return
        if applied and event == "origination_requested":
            timer = threading.Timer(
                MAX_CALLBACK_SECONDS,
                _expire_ordinary_call,
                args=(job_id, attempt_id, transition_id),
            )
            timer.daemon = True
            timer.start()
        try:
            gameplay_state_updated = _record_engine_delivery_status(
                updated, event
            )
        except (OSError, RuntimeError, ValueError) as error:
            LOG.error(
                "Could not persist gameplay delivery event job_id=%s "
                "category=%s.",
                job_id,
                type(error).__name__,
            )
            self.send_json(500, {"error": "gameplay delivery state could not be saved"})
            return
        if not gameplay_state_updated:
            if applied and event == "origination_requested":
                try:
                    DELIVERY_JOURNAL.record_event(
                        job_id,
                        attempt_id,
                        transition_id,
                        "origination_failed",
                    )
                except (DeliveryConflict, OSError, RuntimeError, ValueError) as error:
                    LOG.error(
                        "Could not fail stale origination job_id=%s "
                        "category=%s.",
                        job_id,
                        type(error).__name__,
                    )
            self.send_json(409, {"error": "stale gameplay delivery event"})
            return
        if updated.get("purpose") == "christmas_soundcheck":
            if event == "playback_completed":
                if not _record_soundcheck_delivery_outcome(updated):
                    self.send_json(
                        503,
                        {"error": "soundcheck readiness could not be saved"},
                    )
                    return
            elif event in CALLBACK_FAILURE_EVENTS:
                _record_soundcheck_delivery_outcome(updated)
        if not applied and (
            event == "origination_requested"
            and updated.get("status") != "origination_requested"
        ):
            self.send_json(409, {"error": "origination request is stale"})
            return
        if applied and event in CALLBACK_FAILURE_EVENTS:
            _handoff_callback_failure(job_id, event)
        self.send_json(200, {"status": updated["status"]})

    def cancel_ordinary_delivery(self, body):
        job_id = body.get("job_id")
        attempt_id = body.get("attempt_id")
        transition_id = body.get("transition_id") or None
        if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
            self.send_json(400, {"error": "invalid delivery identifier"})
            return
        if not isinstance(attempt_id, str) or not re.fullmatch(
            r"[0-9a-f]{32}", attempt_id
        ):
            self.send_json(400, {"error": "invalid delivery attempt"})
            return
        if transition_id is not None and (
            not isinstance(transition_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", transition_id)
        ):
            self.send_json(400, {"error": "invalid transition identifier"})
            return
        attempt = DELIVERY_JOURNAL.get(job_id)
        if not attempt or not _attempt_is_current(attempt):
            self.send_json(409, {"error": "stale delivery request"})
            return
        try:
            if attempt.get("initiation_type") == "dashboard_originated":
                updated, changed = DELIVERY_JOURNAL.cancel_dashboard(
                    job_id, attempt_id, transition_id
                )
                was_in_flight = updated.get("call_may_still_ring", False)
            else:
                was_in_flight = False
                updated, changed = DELIVERY_JOURNAL.cancel(
                    job_id, attempt_id, transition_id
                )
        except DeliveryConflict:
            self.send_json(409, {"error": "delivery cannot be cancelled"})
            return
        except (OSError, RuntimeError, ValueError) as error:
            LOG.error(
                "Could not cancel delivery job_id=%s category=%s.",
                job_id,
                type(error).__name__,
            )
            self.send_json(500, {"error": "delivery could not be cancelled"})
            return
        if DELIVERY_COORDINATOR:
            DELIVERY_COORDINATOR.cancel(job_id)
        try:
            if not _record_engine_delivery_status(updated, "cancelled"):
                self.send_json(409, {"error": "stale gameplay delivery"})
                return
        except (OSError, RuntimeError, ValueError) as error:
            LOG.error(
                "Could not persist cancelled gameplay delivery job_id=%s "
                "category=%s.",
                job_id,
                type(error).__name__,
            )
            self.send_json(500, {"error": "delivery state could not be saved"})
            return
        self.send_json(
            200,
            {
                "status": "cancelled",
                "changed": changed,
                "call_may_still_ring": was_in_flight,
            },
        )

    def update_christmas_status(self, body):
        event = body.get("event")
        with christmas_call_lock:
            status = engine.load_christmas_status()
            if event == "ringing":
                if (
                    body.get("job_id") != status.get("job_id")
                    or status.get("status") != "ready"
                    or status.get("call_attempt_active")
                ):
                    self.send_json(409, {"error": "stale Christmas call request"})
                    return
                engine.set_christmas_status(
                    "ringing", job_id=status.get("job_id")
                )
            elif event == "timeout":
                if (
                    body.get("job_id") != status.get("job_id")
                    or status.get("status") != "ringing"
                ):
                    self.send_json(409, {"error": "stale Christmas call request"})
                    return
                engine.set_christmas_status(
                    "ready",
                    job_id=status.get("job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "exhausted":
                if (
                    body.get("job_id") != status.get("job_id")
                    or status.get("status") not in {"ready", "ringing"}
                    or status.get("call_attempt_active")
                ):
                    self.send_json(409, {"error": "stale Christmas call request"})
                    return
                engine.set_christmas_status(
                    "failed",
                    diagnostic="no_answer_before_window_closed",
                    job_id=status.get("job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "rehearsal_ringing":
                if (
                    body.get("job_id") != status.get("rehearsal_job_id")
                    or status.get("rehearsal_status") not in {"queued", "ready"}
                    or status.get("call_attempt_active")
                    or status.get("scheduled_started")
                ):
                    self.send_json(409, {"error": "stale rehearsal call request"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status="ringing",
                    rehearsal_job_id=status.get("rehearsal_job_id"),
                )
            elif event == "rehearsal_timeout":
                if (
                    body.get("job_id") != status.get("rehearsal_job_id")
                    or status.get("rehearsal_status") != "ringing"
                ):
                    self.send_json(409, {"error": "stale rehearsal call request"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status="ready",
                    rehearsal_job_id=status.get("rehearsal_job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "rehearsal_exhausted":
                if (
                    body.get("job_id") != status.get("rehearsal_job_id")
                    or status.get("rehearsal_status")
                    not in {"queued", "ready", "ringing"}
                    or status.get("call_attempt_active")
                ):
                    self.send_json(409, {"error": "stale rehearsal call request"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status="no_answer",
                    rehearsal_job_id=status.get("rehearsal_job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "cancel":
                if status.get("status") in {"answered", "completed"}:
                    self.send_json(409, {"error": "Christmas call already answered"})
                    return
                engine.set_christmas_status(
                    "cancelled",
                    job_id=status.get("job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "rehearsal_cancel":
                if status.get("rehearsal_status") == "answered":
                    self.send_json(409, {"error": "Christmas rehearsal already answered"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status="cancelled",
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            else:
                self.send_json(400, {"error": "invalid status event"})
                return
        self.send_json(200, {"status": "ok"})

    def do_POST(self):
        with SILENT_TEST_LOCK:
            return self._do_post_locked()

    def _do_post_locked(self):
        if self.path not in {
            "/dial",
            "/delivery/claim",
            "/delivery/validate",
            "/delivery/event",
            "/delivery/cancel",
            "/christmas/prepare",
            "/christmas/rehearse",
            "/christmas/status",
            "/christmas/claim-call",
            "/christmas/answered",
            "/christmas/cancel",
        }:
            self.send_json(404, {"error": "not found"})
            return
        authorization = self.headers.get("Authorization", "")
        if not hmac.compare_digest(authorization, f"Bearer {REQUEST_TOKEN}"):
            self.send_json(401, {"error": "unauthorized"})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length < 0 or content_length > 1024:
                raise ValueError("invalid request size")
            body = json.loads(self.rfile.read(content_length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("invalid request")
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            self.send_json(400, {"error": "invalid request"})
            return

        if self.path in {
            "/christmas/prepare",
            "/christmas/rehearse",
            "/christmas/status",
            "/christmas/claim-call",
            "/christmas/answered",
            "/christmas/cancel",
        }:
            self.send_json(
                410,
                {
                    "error": (
                        "Legacy Christmas operations are disabled. Use the "
                        "authenticated prepared-special workflow."
                    )
                },
            )
            return

        if OPTIONS.get("silent_test_mode") is True and self.path in {
            "/dial",
            "/delivery/claim",
            "/christmas/prepare",
            "/christmas/rehearse",
            "/christmas/claim-call",
        }:
            self.send_json(
                409,
                {
                    "error": (
                        "Telephone delivery and Christmas operations are blocked "
                        "while Silent Test Mode is active."
                    )
                },
            )
            return
        if (
            OPTIONS.get("silent_test_mode") is True
            and self.path == "/christmas/status"
            and body.get("event") in {"ringing", "rehearsal_ringing"}
        ):
            self.send_json(
                409,
                {"error": "Christmas call delivery is blocked in Silent Test Mode."},
            )
            return

        if self.path == "/delivery/claim":
            self.claim_ordinary_delivery(body)
            return

        if self.path == "/delivery/validate":
            self.validate_ordinary_delivery(body)
            return

        if self.path == "/delivery/event":
            if body.get("event") in {"origin_hangup", "origin_expired"}:
                status, result = _handle_origin_event(body)
                if status == 200:
                    self.send_text(status, result["status"])
                else:
                    self.send_json(status, result)
            else:
                self.record_ordinary_delivery_event(body)
            return

        if self.path == "/delivery/cancel":
            self.cancel_ordinary_delivery(body)
            return

        if self.path == "/christmas/prepare":
            with christmas_call_lock:
                status = engine.load_christmas_status()
                if (
                    status.get("status") in {"answered", "completed", "cancelled"}
                    or status.get("scheduled_started")
                ):
                    self.send_json(
                        409,
                        {"error": "The one-time Christmas preparation is no longer available"},
                    )
                    return
                if status.get("rehearsal_status") in {"queued", "ringing"}:
                    self.send_json(409, {"error": "Christmas rehearsal is in progress"})
                    return
                if status.get("status") == "preparing":
                    self.send_json(409, {"error": "Christmas preparation is already in progress"})
                    return
                try:
                    force = str(body.get("force", "")).lower() in {"true", "1"}
                    code = "CHRISTMAS_PREPARE_FORCE" if force else "CHRISTMAS_PREPARE"
                    engine.set_christmas_status("preparing")
                    work_queue.put_nowait((None, code))
                except queue.Full:
                    engine.set_christmas_status(
                        "failed", diagnostic="worker_queue_full"
                    )
                    self.send_json(503, {"error": "preparation queue is full"})
                    return
            self.send_json(202, {"status": "preparing"})
            return

        if self.path == "/christmas/rehearse":
            with christmas_call_lock:
                status = engine.load_christmas_status()
                try:
                    engine.load_christmas_prepared()
                except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
                    self.send_json(409, {"error": "Christmas preparation is not ready"})
                    return
                if (
                    status.get("status") != "ready"
                    or status.get("scheduled_started")
                    or status.get("rehearsal_status") in {"queued", "ringing"}
                ):
                    self.send_json(409, {"error": "Christmas rehearsal is unavailable"})
                    return
                job_id = allocate_job_id()
                engine.set_christmas_status(
                    "ready", rehearsal_status="queued", rehearsal_job_id=job_id
                )
                try:
                    work_queue.put_nowait((job_id, "CHRISTMAS_REHEARSAL"))
                except queue.Full:
                    release_job_id(job_id)
                    engine.set_christmas_status(
                        "ready", rehearsal_status="failed"
                    )
                    self.send_json(503, {"error": "telephone queue is full"})
                    return
            self.send_json(202, {"status": "rehearsal_queued"})
            return

        if self.path == "/christmas/status":
            self.update_christmas_status(body)
            return

        if self.path == "/christmas/claim-call":
            job_id = body.get("job_id")
            if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
                self.send_json(400, {"error": "invalid call identifier"})
                return
            rehearsal = str(body.get("rehearsal", "")).lower() in {"true", "1"}
            with christmas_call_lock:
                status = engine.load_christmas_status()
                if rehearsal:
                    allowed = (
                        status.get("status") == "ready"
                        and not status.get("scheduled_started")
                        and status.get("rehearsal_status") == "ringing"
                        and status.get("rehearsal_job_id") == job_id
                        and not status.get("call_attempt_active")
                    )
                else:
                    now = datetime.now(timezone.utc)
                    allowed = (
                        engine.christmas_schedule_authorized(
                            now, options=OPTIONS
                        )
                        and status.get("status") == "ringing"
                        and status.get("scheduled_started")
                        and status.get("job_id") == job_id
                        and not status.get("call_attempt_active")
                    )
                if not allowed:
                    self.send_json(409, {"error": "call attempt is not authorized"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status=(
                        status.get("rehearsal_status") if rehearsal else None
                    ),
                    call_attempt_active=True,
                    call_attempt_job_id=job_id,
                    call_attempt_rehearsal=rehearsal,
                )
            self.send_json(200, {"status": "claimed"})
            return

        if self.path == "/christmas/answered":
            job_id = body.get("job_id")
            if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
                self.send_json(400, {"error": "invalid call identifier"})
                return
            rehearsal = str(body.get("rehearsal", "")).lower() in {"true", "1"}
            with christmas_call_lock:
                status = engine.load_christmas_status()
                if (
                    not status.get("call_attempt_active")
                    or status.get("call_attempt_job_id") != job_id
                    or status.get("call_attempt_rehearsal") != rehearsal
                ):
                    self.send_json(409, {"error": "stale call attempt"})
                    return
                if rehearsal:
                    if status.get("rehearsal_status") != "ringing":
                        self.send_json(409, {"error": "stale rehearsal call"})
                        return
                    engine.set_christmas_status(
                        status.get("status", "ready"),
                        rehearsal_status="answered",
                        rehearsal_job_id=job_id,
                        call_attempt_active=False,
                        call_attempt_job_id="",
                        call_attempt_rehearsal=False,
                    )
                else:
                    if status.get("status") != "ringing":
                        self.send_json(409, {"error": "stale Christmas call"})
                        return
                    engine.set_christmas_status(
                        "answered",
                        job_id=job_id,
                        call_attempt_active=False,
                        call_attempt_job_id="",
                        call_attempt_rehearsal=False,
                    )
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
            return

        if self.path == "/christmas/cancel":
            with christmas_call_lock:
                status = engine.load_christmas_status()
                if str(body.get("rehearsal", "")).lower() in {"true", "1"}:
                    if status.get("rehearsal_status") == "answered":
                        self.send_json(409, {"error": "Christmas rehearsal already answered"})
                        return
                    engine.set_christmas_status(
                        status.get("status", "ready"),
                        rehearsal_status="cancelled",
                        call_attempt_active=False,
                        call_attempt_job_id="",
                        call_attempt_rehearsal=False,
                    )
                    self.send_json(200, {"status": "rehearsal_cancelled"})
                elif status.get("status") in {"answered", "completed"}:
                    self.send_json(409, {"error": "Christmas call already answered"})
                else:
                    engine.set_christmas_status(
                        "cancelled",
                        job_id=status.get("job_id"),
                        call_attempt_active=False,
                        call_attempt_job_id="",
                        call_attempt_rehearsal=False,
                    )
                    self.send_json(200, {"status": "cancelled"})
            return

        code = body.get("code")
        if not isinstance(code, str) or not (
            re.fullmatch(r"\d{4}", code) or code == "SURPRISE_CHRISTMAS"
        ):
            self.send_json(400, {"error": "invalid dialled code"})
            return
        if code == "SURPRISE_CHRISTMAS":
            self.queue_scheduled_christmas_call()
            return

        origin_channel_id = body.get("origin_channel_id")
        if (
            not isinstance(origin_channel_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", origin_channel_id)
        ):
            self.send_json(
                409,
                {"error": "originating call tracking is required for ordinary delivery"},
            )
            return
        configured_extensions = {
            OPTIONS["physical_telephone_extension"]: (
                "telephone_originated",
                "physical_telephone",
            ),
        }
        if OPTIONS.get("linphone_extension"):
            configured_extensions[OPTIONS["linphone_extension"]] = (
                "linphone_originated",
                "linphone",
            )
        origin_extension = body.get(
            "origin_extension", OPTIONS["physical_telephone_extension"]
        )
        if (
            not isinstance(origin_extension, str)
            or origin_extension not in configured_extensions
        ):
            self.send_json(403, {"error": "originating SIP endpoint is not configured"})
            return
        initiation_type, destination = configured_extensions[origin_extension]

        job_id = allocate_job_id()
        attempt_id = uuid.uuid4().hex
        try:
            attempt, created = DELIVERY_JOURNAL.create(
                job_id,
                attempt_id,
                origin_channel_id,
                initiation_type=initiation_type,
                destination=destination,
                destination_extension=origin_extension,
            )
        except (OSError, RuntimeError, ValueError) as error:
            release_job_id(job_id)
            LOG.error(
                "Could not create delivery attempt job_id=%s category=%s.",
                job_id,
                type(error).__name__,
            )
            self.send_json(500, {"error": "delivery could not be recorded"})
            return
        if not created:
            release_job_id(job_id)
            self.send_json(
                202,
                {
                    "job_id": attempt["job_id"],
                    "status": "already_queued",
                },
            )
            return
        try:
            work_queue.put_nowait((job_id, code))
        except queue.Full:
            release_job_id(job_id)
            try:
                DELIVERY_JOURNAL.cancel(job_id, attempt_id, None)
            except DeliveryConflict:
                pass
            if code == "SURPRISE_CHRISTMAS":
                engine.set_christmas_status(
                    "failed", diagnostic="worker_queue_full"
                )
            self.send_json(503, {"error": "telephone queue is full"})
            return
        origin_expiry_timer = threading.Timer(
            ORIGIN_CALL_TIMEOUT_SECONDS,
            _expire_origin_wait,
            args=(job_id, origin_channel_id),
        )
        origin_expiry_timer.daemon = True
        origin_expiry_timer.start()
        self.send_json(
            202,
            {"job_id": job_id, "status": "queued"},
        )

    def log_error(self, format_string, *args):
        LOG.error("HTTP request failed: %s", format_string % args)


def main():
    configure()
    start_audio_services()
    recover_interrupted_christmas_work()
    recover_interrupted_delivery_work()
    engine.recover_pending_gameplay_transition()
    os.makedirs(engine.MEDIA_DIR, exist_ok=True)
    threading.Thread(target=process_queue, name="mystery-phone-worker", daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), MysteryPhoneHandler)
    LOG.info("Mystery Phone worker listening on port %s.", PORT)
    server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    try:
        main()
    except KeyboardInterrupt:
        pass
