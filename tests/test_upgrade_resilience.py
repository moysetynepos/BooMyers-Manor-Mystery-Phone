import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mystery_phone import server


class UpgradeResilienceTests(unittest.TestCase):
    def test_startup_ignores_retired_phone_options_and_preserves_saved_state(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            data_root = root / "data"
            data_root.mkdir()
            options_path = root / "options.json"
            options_path.write_text(
                json.dumps({
                    "gemini_api_key": "",
                    "request_token": "legacy-token",
                    "home_assistant_url": "http://old-host:8123",
                    "webhook_id": "legacy-webhook",
                    "physical_telephone_extension": "8000",
                    "linphone_extension": "8002",
                    "sip_destination": "PJSIP/8000",
                    "dashboard_telephone_delivery_enabled": True,
                    "guest_lock_owner_pin": 2468,
                }),
                encoding="utf-8",
            )

            state_files = {
                "case_state.json": {
                    "game_mode": "prepared",
                    "prepared_adventure_id": "paused-story",
                    "prepared_revision": 2,
                    "active": False,
                },
                "special_event_lock.json": {"locked": True},
                "christmas_readiness.json": {
                    "status": "awaiting_explicit_publication",
                    "initial_state": False,
                },
                "christmas_prepared.json": {"revision": 4},
                "christmas_status.json": {"state": "inactive"},
            }
            original_state = {}
            for name, content in state_files.items():
                path = data_root / name
                original_state[name] = json.dumps(content).encode("utf-8")
                path.write_bytes(original_state[name])
            retired_delivery_files = (
                data_root / "delivery_attempts.json",
                data_root / "delivery_journal.json",
            )
            for path in retired_delivery_files:
                path.write_text("{}", encoding="utf-8")
            emblem_path = root / "boomyers-emblem.png"
            emblem_path.write_bytes(b"retired emblem")

            store = SimpleNamespace(registry_path=root / "missing-registry.json")
            engine_stub = SimpleNamespace(
                BASE_DIR=str(data_root),
                STATE_FILE=str(data_root / "case_state.json"),
                DEFAULT_GEMINI_TEXT_CONFIG=SimpleNamespace(
                    request_timeout_seconds=180,
                ),
                configure_gemini_request_timeout=lambda _timeout: None,
                _prepared_store=lambda: store,
                load_state=lambda: json.loads(
                    (data_root / "case_state.json").read_text(encoding="utf-8")
                ),
                reconcile_prepared_played_history=lambda: None,
            )
            old_path = list(server.sys.path)
            try:
                with (
                    patch.dict(os.environ),
                    patch.object(
                        server.importlib,
                        "import_module",
                        return_value=engine_stub,
                    ),
                    patch.object(server, "engine", None),
                    patch.object(server, "OPTIONS", {}),
                    patch.object(server, "RETIRED_SPECIAL_EMBLEM_PATH", emblem_path),
                ):
                    server.configure(str(options_path))
                    self.assertFalse({
                        "request_token",
                        "home_assistant_url",
                        "webhook_id",
                        "physical_telephone_extension",
                        "linphone_extension",
                        "sip_destination",
                        "dashboard_telephone_delivery_enabled",
                        "guest_lock_owner_pin",
                    } & server.OPTIONS.keys())
                    self.assertEqual(
                        (data_root / "case_state.json").read_bytes(),
                        original_state["case_state.json"],
                    )
                    for name in set(state_files) - {"case_state.json"}:
                        self.assertFalse((data_root / name).exists())
                    self.assertFalse(emblem_path.exists())
                    for path in retired_delivery_files:
                        self.assertFalse(path.exists())
            finally:
                server.sys.path[:] = old_path


if __name__ == "__main__":
    unittest.main()
