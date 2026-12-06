#!/usr/bin/env python3
"""Run an isolated loopback-only browser preview of the Assignment 25 UI."""

import argparse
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
    delivery,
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
        "OUTPUT_WAV": media / "mobile-delivery.wav",
        "FALLBACK_TXT": data / "last_fallback.txt",
        "DEMO_AUDIO": assets / "demo_message.wav",
        "UNAVAILABLE_AUDIO": assets / "unavailable_message.wav",
    }.items():
        setattr(engine, name, str(value))
    prepared_adventures.PreparedAdventureStore(data / "prepared_adventures")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--physical-state",
        choices=("unknown", "available", "unavailable"),
        default="unknown",
        help="Simulated physical telephone endpoint state; no device is queried.",
    )
    parser.add_argument(
        "--linphone-state",
        choices=("unknown", "available", "unavailable"),
        default="unknown",
        help="Simulated Linphone endpoint state; no SIP registration is attempted.",
    )
    parser.add_argument(
        "--delivery-outcome",
        choices=("accepted", "origination_failed", "unanswered"),
        default="accepted",
        help="Simulated telephone delivery outcome; no call is attempted.",
    )
    arguments = parser.parse_args()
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
        journal = delivery.DeliveryJournal(data / "delivery_attempts.json")

        def simulate_delivery(attempt):
            journal.record_event(
                attempt["job_id"],
                attempt["attempt_id"],
                attempt["transition_id"],
                "ready_webhook_accepted",
            )
            if arguments.delivery_outcome != "accepted":
                journal.claim_origination(
                    attempt["job_id"],
                    attempt["attempt_id"],
                    attempt["transition_id"],
                )
                journal.record_event(
                    attempt["job_id"],
                    attempt["attempt_id"],
                    attempt["transition_id"],
                    "origination_requested",
                )
                journal.record_event(
                    attempt["job_id"],
                    attempt["attempt_id"],
                    attempt["transition_id"],
                    arguments.delivery_outcome,
                )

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
                "dashboard_telephone_delivery_enabled": True,
                "physical_telephone_extension": "8000",
                "linphone_extension": "8002",
                "delivery_simulation_enabled": True,
                "delivery_simulated_availability": {
                    "physical_telephone": arguments.physical_state,
                    "linphone": arguments.linphone_state,
                },
            },
            trusted_proxy_ip="127.0.0.1",
            delivery_journal=journal,
            delivery_dispatcher=simulate_delivery,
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
        print("BooMyers Assignment 25B local preview")
        print(f"Open: {url}")
        print("Bound to 127.0.0.1 only; external HTTP and provider credentials are disabled.")
        print(
            "Telephone destinations are simulations only; no SIP registration "
            "or telephone call occurs."
        )
        print(
            "Simulated states: physical telephone="
            f"{arguments.physical_state}, Linphone={arguments.linphone_state}."
        )
        print(f"Simulated delivery outcome: {arguments.delivery_outcome}.")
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
