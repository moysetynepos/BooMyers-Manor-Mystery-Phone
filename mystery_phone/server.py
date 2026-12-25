#!/usr/bin/env python3
"""Home Assistant ingress service bootstrap and add-on option validation."""

import importlib
import json
import logging
import math
import os
import re
import sys
import threading

OPTIONS_PATH = "/data/options.json"
AUDIO_LIBRARY_INGRESS_PORT = 8766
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
    start_audio_services()
    engine.recover_pending_gameplay_transition()
    os.makedirs(engine.MEDIA_DIR, exist_ok=True)
    threading.Event().wait()


if __name__ == "__main__":
    import logging
    import sys

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    try:
        main()
    except KeyboardInterrupt:
        pass
