#!/usr/bin/env python3
"""Home Assistant ingress service bootstrap and add-on option validation."""

import importlib
import json
import logging
import math
import os
from pathlib import Path
import re
import sys
import threading

OPTIONS_PATH = "/data/options.json"
AUDIO_LIBRARY_INGRESS_PORT = 8766
RETIRED_SPECIAL_EMBLEM_PATH = Path("/config/www/boomyers-emblem.png")
LOG = logging.getLogger("boomyers_mystery_phone")
SILENT_TEST_LOCK = threading.RLock()
RETIRED_OPTION_KEYS = {
    "owner_mobile_notifications_enabled",
    "owner_mobile_incoming_calls_enabled",
    "owner_mobile_notification_service",
    "owner_mobile_notification_target",
    "partner_mobile_notification_service",
    "owner_mobile_notification_image_url",
    "guest_lock_owner_pin",
    "handset_safety_delay_seconds",
    "dashboard_telephone_delivery_enabled",
    "physical_telephone_extension",
    "linphone_extension",
    "request_token",
    "home_assistant_url",
    "webhook_id",
}

OPTIONS = {}
REQUEST_TOKEN = ""
engine = None
AUDIO_LIBRARY = None
AUDIO_MANAGEMENT_SERVER = None


def load_options(options_path=OPTIONS_PATH):
    with open(options_path, "r", encoding="utf-8") as options_file:
        options = json.load(options_file)
    if not isinstance(options, dict):
        raise RuntimeError("The add-on options must be a JSON object.")
    for key in list(options):
        normalized_key = str(key).lower()
        if key in RETIRED_OPTION_KEYS or re.search(
            r"asterisk|linphone|(?:^|_)sip(?:_|$)|physical_telephone|"
            r"telephone_delivery|handset_safety",
            normalized_key,
        ):
            options.pop(key, None)

    options.setdefault("elevenlabs_api_key", "")
    if options["elevenlabs_api_key"] is None:
        options["elevenlabs_api_key"] = ""
    if not isinstance(options["elevenlabs_api_key"], str):
        raise RuntimeError("ElevenLabs API key must be a string.")
    options.setdefault("gemini_request_timeout_seconds", 180)
    request_timeout = options["gemini_request_timeout_seconds"]
    if type(request_timeout) is not int or not 30 <= request_timeout <= 300:
        raise ValueError("Gemini request timeout must be between 30 and 300 seconds.")

    options.setdefault("generation_pipeline", "production")
    generation_pipeline = options["generation_pipeline"]
    if generation_pipeline not in {"production", "modular_experimental"}:
        raise RuntimeError(
            "Generation pipeline must be 'production' or 'modular_experimental'."
        )
    options.setdefault("experimental_generation_enabled", False)
    if type(options["experimental_generation_enabled"]) is not bool:
        raise RuntimeError("Experimental generation must be enabled or disabled.")
    options.setdefault("preparation_deadline_seconds", 1800)
    preparation_deadline = options["preparation_deadline_seconds"]
    if type(preparation_deadline) is not int or not 900 <= preparation_deadline <= 3600:
        raise RuntimeError(
            "Preparation deadline must be an integer from 900 to 3600 seconds."
        )

    for name, default in (
        ("audio_production_enabled", True),
        ("batch_audio_execution_enabled", False),
        ("audio_music_enabled", True),
        ("audio_ambience_enabled", True),
        ("audio_sound_effects_enabled", True),
        ("audio_library_management_enabled", True),
        ("owner_failure_notifications_enabled", False),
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
        raise RuntimeError("Speech request interval must be from 0 to 30 seconds.")

    options["silent_test_mode"] = False
    options.setdefault("owner_ha_usernames", [])
    usernames = options["owner_ha_usernames"]
    if (
        not isinstance(usernames, list)
        or len(usernames) > 32
        or any(
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 200
            or any(ord(char) < 32 or ord(char) == 127 for char in name)
            for name in usernames
        )
    ):
        raise RuntimeError("Owner Home Assistant usernames must be a list of names.")

    for name, default, minimum, maximum in (
        ("audio_library_soft_limit_mb", 10240, 256, 102400),
        ("audio_low_space_reserve_mb", 1024, 64, 16384),
        ("audio_temporary_retention_days", 7, 1, 90),
        ("audio_library_max_upload_mb", 25, 1, 25),
    ):
        options.setdefault(name, default)
        value = options[name]
        if type(value) is not int or not minimum <= value <= maximum:
            raise RuntimeError(f"{name} must be an integer from {minimum} to {maximum}.")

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
    os.environ["MYSTERY_MEDIA_DIR"] = "/data/media"
    return options, ""


def configure(options_path=OPTIONS_PATH):
    global OPTIONS, REQUEST_TOKEN, engine
    OPTIONS, REQUEST_TOKEN = load_options(options_path)
    OPTIONS["_silent_test_lock"] = SILENT_TEST_LOCK
    sys.path.insert(0, os.path.dirname(__file__))
    engine = importlib.import_module("engine")
    _cleanup_retired_special_state(engine)
    _remove_retired_delivery_journals(engine)
    engine.configure_gemini_request_timeout(
        OPTIONS.get(
            "gemini_request_timeout_seconds",
            engine.DEFAULT_GEMINI_TEXT_CONFIG.request_timeout_seconds,
        )
    )
    prepared_store = engine._prepared_store()
    if prepared_store.registry_path.exists():
        prepared_store.migrate_legacy_specials()
    engine.reconcile_prepared_played_history()
    return OPTIONS


def _cleanup_retired_special_state(engine_module):
    """Remove obsolete special-call artifacts without deleting library games."""
    base_dir_value = getattr(engine_module, "BASE_DIR", None)
    base_dir = None
    if (
        isinstance(base_dir_value, (str, os.PathLike))
        and str(base_dir_value)
    ):
        base_dir = Path(base_dir_value)
        if base_dir.is_absolute():
            for name in (
                "special_event_lock.json",
                "christmas_readiness.json",
                "christmas_prepared.json",
                "christmas_status.json",
            ):
                try:
                    (base_dir / name).unlink(missing_ok=True)
                except OSError as error:
                    LOG.warning(
                        "Retired special artifact %s could not be removed (%s).",
                        name,
                        type(error).__name__,
                    )
    try:
        RETIRED_SPECIAL_EMBLEM_PATH.unlink(missing_ok=True)
    except OSError as error:
        LOG.warning(
            "Retired special emblem could not be removed (%s).",
            type(error).__name__,
        )

    try:
        state = engine_module.load_state()
    except (OSError, RuntimeError, ValueError) as error:
        LOG.warning(
            "Retired special-state cleanup skipped because saved game state "
            "could not be read (%s).",
            type(error).__name__,
        )
        return
    if not isinstance(state, dict):
        return
    is_obsolete_special_session = (
        state.get("game_mode") == "christmas"
        or state.get("special_event_session") is True
        or state.get("private_rehearsal") is True
        or "chained_next_adventure" in state
        or "chained_handoff_from" in state
    )
    if not is_obsolete_special_session:
        return
    state_path_value = getattr(engine_module, "STATE_FILE", None)
    if (
        base_dir is None
        or not base_dir.is_absolute()
        or not isinstance(state_path_value, (str, os.PathLike))
        or not str(state_path_value)
    ):
        LOG.warning(
            "Retired special-state cleanup skipped because the saved-state "
            "path is outside the add-on data directory."
        )
        return
    state_path = Path(state_path_value)
    if not state_path.is_absolute() or state_path.parent != base_dir:
        LOG.warning(
            "Retired special-state cleanup skipped because the saved-state "
            "path is outside the add-on data directory."
        )
        return
    try:
        state_path.unlink(missing_ok=True)
    except OSError as error:
        LOG.warning(
            "Retired special game state could not be removed (%s).",
            type(error).__name__,
        )


def _remove_retired_delivery_journals(engine_module):
    base_dir = getattr(engine_module, "BASE_DIR", None)
    if not isinstance(base_dir, (str, os.PathLike)):
        return
    root = Path(base_dir)
    for name in ("delivery_attempts.json", "delivery_journal.json"):
        try:
            (root / name).unlink(missing_ok=True)
        except OSError as error:
            LOG.warning(
                "Retired delivery journal %s could not be removed (%s).",
                name,
                type(error).__name__,
            )


def start_audio_services():
    """Start local audio storage and the authenticated Home Assistant ingress."""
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
        AUDIO_LIBRARY.cleanup_temporary(OPTIONS["audio_temporary_retention_days"])
    except (audio_library_module.AudioLibraryError, OSError) as error:
        AUDIO_LIBRARY = None
        engine.configure_local_audio(None, OPTIONS)
        LOG.error(
            "Audio catalogue unavailable; prepared local gameplay remains "
            "available (%s).",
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
            silent_test_lock=SILENT_TEST_LOCK,
        )
    except OSError as error:
        AUDIO_MANAGEMENT_SERVER = None
        LOG.error(
            "Audio library is ready but the Home Assistant ingress listener "
            "could not bind (%s).",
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


def main():
    configure()
    if not start_audio_services():
        LOG.error(
            "Audio services failed to start; exiting so Home Assistant Supervisor can restart the add-on."
        )
        raise SystemExit(1)
    engine.recover_pending_gameplay_transition()
    os.makedirs(engine.MEDIA_DIR, exist_ok=True)
    threading.Event().wait()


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
