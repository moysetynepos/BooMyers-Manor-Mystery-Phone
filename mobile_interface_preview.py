#!/usr/bin/env python3
"""Run an isolated loopback-only preview of the Home Assistant-only player."""

import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlsplit
import urllib.request
import webbrowser
from unittest.mock import patch

from mystery_phone import (
    audio_library,
    audio_management,
    engine,
    prepared_adventures,
)


INGRESS_PREFIX = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX"


class LocalPreviewHandler(audio_management.AudioLibraryManagementHandler):
    def _ingress_request_path(self):
        path = urlsplit(self.path).path
        if path == INGRESS_PREFIX:
            return "/"
        if path.startswith(INGRESS_PREFIX + "/"):
            return path[len(INGRESS_PREFIX):]
        return path


def _deny_external_http(*_args, **_kwargs):
    raise RuntimeError("External HTTP is disabled in the local preview.")


def _configure_isolated_data(root):
    data = root / "data"
    media = data / "media"
    media.mkdir(parents=True, exist_ok=True)
    assets = Path(__file__).resolve().parent / "mystery_phone" / "assets"
    for name, value in {
        "BASE_DIR": data,
        "STATE_FILE": data / "case_state.json",
        "HISTORY_FILE": data / "case_history.json",
        "MEDIA_DIR": media,
        "OUTPUT_WAV": media / "player-transition.wav",
        "FALLBACK_TXT": data / "last_fallback.txt",
        "DEMO_AUDIO": assets / "demo_message.wav",
        "UNAVAILABLE_AUDIO": assets / "unavailable_message.wav",
    }.items():
        setattr(engine, name, str(value))
    prepared_adventures.PreparedAdventureStore(data / "prepared_adventures")
    return data


def main():
    for name in (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "MYSTERY_GEMINI_API_KEY",
    ):
        os.environ.pop(name, None)
    os.environ["MYSTERY_EXPERIMENTAL_GENERATION_ENABLED"] = "false"

    with tempfile.TemporaryDirectory(prefix="boomyers-a25-preview-") as directory:
        data = _configure_isolated_data(Path(directory))
        library = audio_library.AudioLibrary(data / "audio_library", seed=False)
        server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            LocalPreviewHandler,
            library,
            engine,
            {
                "audio_library_management_enabled": True,
                "gemini_api_key": "",
                "experimental_generation_enabled": False,
                "audio_production_enabled": False,
                "audio_music_enabled": False,
                "audio_ambience_enabled": False,
                "audio_sound_effects_enabled": False,
                "owner_failure_notifications_enabled": False,
                "owner_mobile_notifications_enabled": False,
            },
            trusted_proxy_ip="127.0.0.1",
        )
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.25},
            daemon=True,
        )
        url = (
            f"http://127.0.0.1:{server.server_port}"
            f"{INGRESS_PREFIX}/"
        )
        network_guard = patch(
            "urllib.request.urlopen", side_effect=_deny_external_http
        )
        network_guard.start()
        thread.start()
        print("BooMyers Home Assistant-only player preview (SIMULATION)")
        print(f"Open: {url}")
        print(
            "Bound to 127.0.0.1 only; external HTTP, providers, and telephone "
            "calls are disabled."
        )
        print("Data is temporary and removed when this process stops.")
        print("Press Ctrl+C in this window to close the preview safely.")
        webbrowser.open(url)
        try:
            while thread.is_alive():
                thread.join(0.5)
        except KeyboardInterrupt:
            print("\nStopping the local preview…")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            network_guard.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
