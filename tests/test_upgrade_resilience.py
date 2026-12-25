import hashlib
import json
import os
import tempfile
import uuid
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mystery_phone import engine, prepared_adventures, prepared_fixture, server
from mystery_phone.mobile_interface import BooMyersApplication


class UpgradeResilienceTests(unittest.TestCase):
    def test_0_1_55_data_migrates_without_changing_packages_or_ordinary_pause(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            data_root = root / "data"
            data_root.mkdir()
            store = prepared_adventures.PreparedAdventureStore(
                data_root / "prepared_adventures"
            )
            legacy_zip = prepared_fixture.build_fixture_package(
                root / "legacy-special.zip",
                adventure_id="legacy-special",
                event_kind="special",
            )
            store.import_packages([legacy_zip])
            registry = json.loads(store.registry_path.read_text("utf-8"))
            registry["adventures"]["legacy-special"]["obsolete_special_call"] = {
                "active": True,
            }
            registry["adventures"]["legacy-special"]["revisions"]["1"][
                "notification_reference_hash"
            ] = "retired"
            store.registry_path.write_text(json.dumps(registry), encoding="utf-8")

            installed = (
                store.root / "legacy-special" / "revisions" / "1"
            )
            original_hashes = {
                path.relative_to(installed).as_posix():
                hashlib.sha256(path.read_bytes()).hexdigest()
                for path in installed.rglob("*")
                if path.is_file()
            }
            for filename in (
                "special_event_lock.json",
                "christmas_readiness.json",
            ):
                (data_root / filename).write_text('{"active":true}', "utf-8")

            state_path = data_root / "case_state.json"
            state_path.write_text(
                json.dumps({
                    "game_mode": "christmas",
                    "special_event_session": True,
                    "paused": True,
                }),
                encoding="utf-8",
            )
            journal_path = data_root / "delivery_journal.json"
            journal_path.write_text(
                json.dumps({
                    "version": 1,
                    "pending_origin_hangups": {},
                    "attempts": {
                        "123456789012": {
                            "job_id": "123456789012",
                            "attempt_id": "a" * 32,
                            "purpose": "special_ring_test",
                            "status": "visual_pending",
                            "special_call_mode": "ring_test",
                            "events": [],
                        },
                        "123456789013": {
                            "job_id": "123456789013",
                            "attempt_id": "b" * 32,
                            "status": "playback_completed",
                            "events": [],
                        },
                    },
                }),
                encoding="utf-8",
            )
            options_path = root / "options.json"
            options_path.write_text(
                json.dumps({
                    "request_token": "A" * 48,
                    "webhook_id": "B" * 48,
                    "home_assistant_url": "http://homeassistant:8123",
                    "owner_mobile_notifications_enabled": "legacy",
                    "owner_mobile_notification_service": "notify.old_target",
                    "owner_mobile_notification_target": "legacy",
                    "guest_lock_owner_pin": 2468,
                }),
                encoding="utf-8",
            )

            engine_stub = SimpleNamespace(
                BASE_DIR=str(data_root),
                STATE_FILE=str(state_path),
                DEFAULT_GEMINI_TEXT_CONFIG=SimpleNamespace(
                    request_timeout_seconds=180,
                ),
                GEMINI_TEXT_CONFIG=SimpleNamespace(
                    model="offline", thinking_level="low",
                    request_timeout_seconds=180,
                ),
                configure_gemini_request_timeout=lambda _timeout: None,
                _prepared_store=lambda: store,
                load_state=lambda: (
                    json.loads(state_path.read_text("utf-8"))
                    if state_path.exists()
                    else None
                ),
                reconcile_prepared_played_history=lambda: None,
            )
            real_remove = os.remove

            def remove_with_unwritable_emblem(path):
                if os.fspath(path) == "/config/www/boomyers-emblem.png":
                    raise PermissionError("read-only Home Assistant config")
                return real_remove(path)

            with (
                patch.dict(os.environ),
                patch.object(
                    server.importlib,
                    "import_module",
                    return_value=engine_stub,
                ),
                patch.object(
                    server.os,
                    "remove",
                    side_effect=remove_with_unwritable_emblem,
                ),
            ):
                server.configure(str(options_path))
                self.assertFalse((data_root / "special_event_lock.json").exists())
                self.assertFalse((data_root / "christmas_readiness.json").exists())
                self.assertFalse(state_path.exists())
                self.assertEqual(server.DELIVERY_JOURNAL.path, str(journal_path))
                self.assertFalse(
                    set(server.RETIRED_OPTION_KEYS) & server.OPTIONS.keys()
                )

                server.recover_interrupted_delivery_work()
                attempts = {
                    attempt["job_id"]: attempt
                    for attempt in server.DELIVERY_JOURNAL.all_attempts()
                }
                self.assertEqual(set(attempts), {"123456789013"})
                self.assertEqual(
                    attempts["123456789013"]["status"],
                    "playback_completed",
                )

                migrated = json.loads(store.registry_path.read_text("utf-8"))
                migrated_record = migrated["adventures"]["legacy-special"]
                self.assertNotIn("obsolete_special_call", migrated_record)
                self.assertNotIn(
                    "notification_reference_hash",
                    migrated_record["revisions"]["1"],
                )
                self.assertEqual(
                    {
                        path.relative_to(installed).as_posix():
                        hashlib.sha256(path.read_bytes()).hexdigest()
                        for path in installed.rglob("*")
                        if path.is_file()
                    },
                    original_hashes,
                )
                selected = store.select(adventure_id="legacy-special")
                self.assertEqual(selected["event_kind"], "special")
                self.assertIn(
                    "legacy-special",
                    {
                        item["adventure_id"]
                        for item in store.public_adventures()
                    },
                )
                self.assertEqual(store.history_ledger(), [])
                self.assertNotIn("legacy-special", store.showrunner_brief())

                paused_state = {
                    "game_mode": "ordinary",
                    "paused": True,
                    "prepared_adventure_id": "ordinary-adventure",
                    "prepared_revision": 1,
                }
                paused_bytes = json.dumps(paused_state).encode("utf-8")
                state_path.write_bytes(paused_bytes)
                server.configure(str(options_path))
                self.assertEqual(state_path.read_bytes(), paused_bytes)

                player_state_path = data_root / "legacy-special-player.json"
                player_media_path = data_root / "legacy-special-media"
                player_media_path.mkdir()
                with (
                    patch.object(engine, "BASE_DIR", str(data_root)),
                    patch.object(engine, "STATE_FILE", str(player_state_path)),
                    patch.object(
                        engine,
                        "HISTORY_FILE",
                        str(data_root / "legacy-special-history.json"),
                    ),
                    patch.object(
                        engine,
                        "OUTPUT_WAV",
                        str(data_root / "legacy-special-output.wav"),
                    ),
                    patch.object(engine, "MEDIA_DIR", str(player_media_path)),
                    patch.object(
                        engine,
                        "_prepared_store",
                        return_value=store,
                    ),
                ):
                    application = BooMyersApplication(engine)
                    catalog = application.catalog({"status": "all"})
                    self.assertIn(
                        "legacy-special",
                        {
                            item["adventure_id"]
                            for item in catalog["adventures"]
                        },
                    )
                    before_start = application.state()
                    started = application.act({
                        "action": "start",
                        "action_id": uuid.uuid4().hex,
                        "state_version": before_start["state_version"],
                        "adventure_id": "legacy-special",
                        "allow_replay": False,
                    })
                    active = started["state"]["active_adventure"]
                    self.assertEqual(started["status"], "completed")
                    self.assertEqual(
                        active["adventure_id"], "legacy-special"
                    )
                    self.assertEqual(active["status"], "active")

                    before_end = application.state()
                    ended = application.act({
                        "action": "end",
                        "action_id": uuid.uuid4().hex,
                        "state_version": before_end["state_version"],
                    })
                    self.assertEqual(
                        ended["state"]["active_adventure"]["status"],
                        "abandoned",
                    )
                    application.delete_adventure({
                        "adventure_id": "legacy-special",
                        "confirm": True,
                    })
                    self.assertNotIn(
                        "legacy-special",
                        {
                            item["adventure_id"]
                            for item in application.catalog(
                                {"status": "all"}
                            )["adventures"]
                        },
                    )

                self.assertEqual(state_path.read_bytes(), paused_bytes)
                self.assertIsNone(store.public_adventure("legacy-special"))

