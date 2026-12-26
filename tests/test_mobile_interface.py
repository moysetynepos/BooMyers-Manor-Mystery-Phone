import hashlib
import io
import json
import os
import struct
import tempfile
import threading
import time
import uuid
import unittest
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from types import SimpleNamespace
from unittest.mock import patch

import mobile_interface_preview

from mystery_phone import (
    audio_library,
    audio_management,
    creative_resources,
    engine,
    prepared_adventures,
)
from mystery_phone.mobile_interface import BooMyersApplication, MobileInterfaceError
from mystery_phone.prepared_fixture import FIXTURE_ID, build_fixture_package
from mystery_phone.batch_producer import BatchProducer, _batch_next_action


def _read_wav(path):
    with wave.open(str(path), "rb") as audio:
        channels = audio.getnchannels()
        sample_width = audio.getsampwidth()
        sample_rate = audio.getframerate()
        frame_count = audio.getnframes()
        pcm = audio.readframes(frame_count)
    return channels, sample_width, sample_rate, frame_count, pcm


class MobilePublicAccessTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared"
        )
        package = build_fixture_package(self.root / "fixture.zip")
        result = self.store.import_packages([package])[0]
        self.assertEqual(result["import_operation_status"], "imported")
        self.revision = result["revision"]

    def test_local_preview_is_a_loopback_only_player_simulation(self):
        source = (
            Path(__file__).resolve().parents[1]
            .joinpath("mobile_interface_preview.py")
            .read_text(encoding="utf-8")
        )
        self.assertTrue(callable(mobile_interface_preview.main))
        self.assertIn('("127.0.0.1", 0)', source)
        self.assertIn("player preview (SIMULATION)", source)
        self.assertIn("calls are disabled", source)
        self.assertNotIn("delivery_journal", source)
        self.assertNotIn("delivery_dispatcher", source)
        self.assertNotIn("--physical-state", source)
        self.assertNotIn("--linphone-state", source)

    def test_legacy_special_adventure_uses_the_standard_library_path(self):
        source = build_fixture_package(
            self.root / "special-fixture.zip",
            adventure_id="private-special-fixture",
            event_kind="special",
        )
        imported = self.store.import_packages([source])[0]
        self.assertEqual(imported["publication_status"], "published")
        self.assertIn(
            "private-special-fixture",
            {item["adventure_id"] for item in self.store.public_adventures()},
        )
        selection = self.store.select(
            adventure_id="private-special-fixture"
        )
        self.assertEqual(selection["event_kind"], "special")
        self.assertNotIn(
            "private-special-fixture",
            {
                entry["adventure_id"]
                for entry in self.store.history_ledger()
            },
        )
        self.store.delete_adventure(
            "private-special-fixture", confirm=True
        )
        self.assertNotIn(
            "private-special-fixture",
            {item["adventure_id"] for item in self.store.public_adventures()},
        )

    def test_disabled_adventure_is_visible_only_to_its_pinned_session(self):
        registry = self.store._read_registry()
        registry["adventures"][FIXTURE_ID]["enabled"] = False
        self.store._write_registry(registry)

        self.assertIsNone(self.store.public_adventure(FIXTURE_ID))
        pinned = self.store.public_adventure(
            FIXTURE_ID, self.revision, allow_pinned=True
        )

        self.assertEqual(pinned["adventure_id"], FIXTURE_ID)
        self.assertEqual(pinned["revision"], self.revision)
        self.assertNotIn("case", pinned)
        self.assertIsNone(
            self.store.public_adventure(
                FIXTURE_ID, self.revision + 1, allow_pinned=True
            )
        )

    def test_puzzle_history_export_is_optional_and_spoiler_free(self):
        source = build_fixture_package(
            self.root / "history-source.zip",
            adventure_id="history-mechanic-reuse",
        )
        with zipfile.ZipFile(source, "r") as archive:
            files = {
                entry.filename: archive.read(entry)
                for entry in archive.infolist()
                if not entry.is_dir()
            }
        adventure = json.loads(files["adventure.json"])
        for stage in adventure["case"]["stages"]:
            stage["puzzle_mechanic_id"] = "counted-details"
        files["adventure.json"] = json.dumps(
            adventure, ensure_ascii=False, sort_keys=True, indent=2
        ).encode("utf-8")
        manifest = json.loads(files["manifest.json"])
        manifest["files"] = {
            name: hashlib.sha256(content).hexdigest()
            for name, content in sorted(files.items())
            if name != "manifest.json"
        }
        files["manifest.json"] = json.dumps(
            manifest, sort_keys=True, indent=2
        ).encode("utf-8")
        package = self.root / "history-with-mechanics.zip"
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, content in sorted(files.items()):
                archive.writestr(name, content)

        imported = self.store.import_packages([package])[0]
        self.assertEqual(imported["import_operation_status"], "imported")
        history = self.store.public_puzzle_history()
        exported = next(
            item for item in history
            if item["adventure_id"] == "history-mechanic-reuse"
        )
        self.assertEqual(
            set(exported),
            {
                "adventure_id",
                "revision",
                "title",
                "theme_id",
                "difficulty",
                "imported_at",
                "played_at",
                "removed_from_library",
                "removed_at",
                "stage_count",
                "length_category",
                "estimated_duration_minutes",
                "play_count",
                "completed_count",
                "last_played_at",
                "last_outcome",
                "last_play_session_id",
                "last_completed_session_id",
                "rating",
                "player_note",
                "speaking_cast_count",
                "voices_used",
                "voices",
                "voice_cast_profile",
                "tts_models_used",
                "tts_model_mix",
                "voice_effects_used",
                "uses_underscore_music",
                "has_custom_operator_opening",
                "puzzle_mechanic_ids",
                "puzzle_families",
                "puzzle_styles",
                "listening_stages",
                "keypad_word_stages",
                "story_dna",
            },
        )
        self.assertEqual(
            exported["puzzle_mechanic_ids"],
            ["counted-details", "counted-details"],
        )
        self.assertNotIn("codes_used", exported)
        serialized = json.dumps(exported)
        for spoiler in ("answer", "hint", "proof", "caller_speech", "text"):
            self.assertNotIn(spoiler, serialized)

    def test_safe_import_result_preserves_exact_playback_event_error_code(self):
        result = BooMyersApplication._safe_result({
            "package_index": 1,
            "package_id": f"{FIXTURE_ID}@1",
            "import_operation_status": "failed",
            "validation_status": "failed",
            "publication_status": "not_published",
            "playback_readiness": "not_ready",
            "failed_condition": {
                "code": "playback_event_missing",
                "field": "playback_events.stage:2",
                "expected": "required event",
                "actual": "missing",
            },
            "existing_content_preserved": True,
            "retry_possible": False,
            "next_action": "review_package",
        })

        self.assertEqual(
            result["failed_condition"]["code"], "playback_event_missing"
        )
        self.assertEqual(
            result["failed_condition"]["field"], "playback_events.stage:2"
        )

    def test_gameplay_archive_and_production_errors_include_recovery_steps(self):
        rate_limit = MobileInterfaceError(
            "provider_rate_limited",
            "Google AI Studio rejected the speech request.",
            status=429,
        )
        self.assertIn("8:00 AM UK time", rate_limit.next_action)
        self.assertIn("midnight Pacific Time", rate_limit.next_action)
        self.assertIn("Resume the saved plan", rate_limit.next_action)
        self.assertIn(
            "8:00 AM UK time",
            _batch_next_action("provider_rate_limited"),
        )
        self.assertIn(
            "Replay Scene",
            MobileInterfaceError(
                "paused_adventure_conflict",
                "The saved adventure is paused.",
                status=409,
            ).next_action,
        )

        response = {}
        handler = SimpleNamespace(
            _path=lambda: "/api/audio-library/recordings",
            _send_json=lambda status, body: response.update(
                status=status,
                body=body,
            ),
        )
        audio_management.AudioLibraryManagementHandler._send_error(
            handler,
            429,
            "The speech request was rate limited.",
            code="provider_rate_limited",
        )
        self.assertEqual(response["status"], 429)
        self.assertIn(
            "8:00 AM UK time",
            response["body"]["next_action"],
        )

        audio_management.AudioLibraryManagementHandler._send_error(
            handler,
            404,
            "The approved recording asset is missing.",
            code="recording_asset_missing",
        )
        self.assertIn(
            "Open the Sound Archive",
            response["body"]["next_action"],
        )


class SoundArchiveIngressTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.library = audio_library.AudioLibrary(
            self.root / "audio_library",
            low_space_min_bytes=0,
        )
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared",
            shared_asset_resolver=self.library.is_revision_available,
        )
        self.producer = BatchProducer(self.library, self.root, store=self.store)
        self.server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            audio_management.AudioLibraryManagementHandler,
            self.library,
            object(),
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
            batch_producer=self.producer,
        )
        self.server_thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True,
        )
        self.server_thread.start()
        self.addCleanup(self._stop_server)
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self.ingress_path = "/api/hassio_ingress/" + ("c" * 24)

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=3)

    def _get(self, path):
        request = Request(
            self.base_url + self.ingress_path + path,
            headers={"X-Ingress-Path": self.ingress_path},
        )
        with urlopen(request, timeout=15) as response:
            body = response.read()
            return response.status, body, response.headers











    def test_ambience_repair_report_endpoint_is_basename_only_and_read_only(self):
        filename = "a" * 32 + ".txt"
        report_path = self.producer.ambience_repair_reports_root / filename
        report_path.write_text("Outcome: SUCCESS\n", encoding="utf-8")

        status, body, headers = self._get(
            f"/api/prepared-adventures/ambience-repair/reports/{filename}"
        )

        self.assertEqual(status, 200)
        self.assertEqual(body, b"Outcome: SUCCESS\n")
        self.assertIn("text/plain", headers.get("Content-Type", ""))
        self.assertTrue(report_path.is_file())

        invalid_path = (
            "/api/prepared-adventures/ambience-repair/reports/"
            f"%2e%2e%2f{filename}"
        )
        with self.assertRaises(HTTPError) as rejected:
            self._get(invalid_path)
        self.assertEqual(rejected.exception.code, 404)

    def test_seeded_ringtone_is_not_implicitly_selected_for_adventures(self):
        theme_id = next(iter(creative_resources.THEME_PROFILES))
        self.assertEqual(
            self.library.prompt_catalog(theme_id, categories="ringtone"),
            [],
        )
        self.assertIsNone(self.library.select_cue_by_tags(
            "call",
            "british twin bell ringtone",
            theme_id,
            category="ringtone",
        ))

    def test_sound_archive_page_load_get_burst_completes_through_ingress(self):
        status, collection_body, _ = self._get(
            "/api/preparations/collections"
        )
        self.assertEqual(status, 200)
        collections = json.loads(collection_body)
        paths = [
            "/sound-archive/",
            "/audio_library.js",
            "/boomyers.css",
            "/favicon.ico",
            "/api/options",
            "/api/diagnostics",
            "/api/audio-library/recordings",
            "/api/preparations/collections",
            "/api/preparations/jobs",
            "/api/speech/batch-plan",
            "/api/audio-library/recordings?character=shared",
            "/api/audio-library/recordings?theme=shared",
            "/api/audio-library/recordings?category=sfx",
        ]
        if collections:
            paths.append(
                "/api/preparations/collections/"
                + collections[0]["id"]
            )

        def fetch(path):
            return path, self._get(path)

        with ThreadPoolExecutor(max_workers=len(paths)) as executor:
            responses = list(executor.map(fetch, paths))

        for path, (status, body, headers) in responses:
            with self.subTest(path=path):
                self.assertEqual(status, 204 if path == "/favicon.ico" else 200)
                if "Content-Length" in headers:
                    self.assertEqual(len(body), int(headers["Content-Length"]))

    def test_shared_filter_and_catalogue_export_are_accurate(self):
        status, body, _ = self._get(
            "/api/audio-library/recordings?character=shared"
        )
        self.assertEqual(status, 200)
        shared_recordings = json.loads(body)
        self.assertTrue(shared_recordings)
        self.assertTrue(all(
            not recording["characters"] for recording in shared_recordings
        ))
        self.assertNotIn(
            "resident_evil.mrx.footsteps",
            {recording["id"] for recording in shared_recordings},
        )
        clock = next(
            recording for recording in shared_recordings
            if recording["id"] == "shared.clock.chime"
        )
        self.assertEqual(clock["display_name"], "Clock Chime")

        status, body, _ = self._get(
            "/api/audio-library/recordings?theme=shared"
        )
        self.assertEqual(status, 200)
        theme_shared = json.loads(body)
        self.assertTrue(theme_shared)
        self.assertTrue(all(not recording["themes"] for recording in theme_shared))

        status, body, headers = self._get(
            "/api/audio-library/catalogue.json"
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            headers["Content-Type"],
            "application/json; charset=utf-8",
        )
        self.assertEqual(
            headers["Content-Disposition"],
            'attachment; filename="boomyers-sound-archive-catalogue.json"',
        )
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        catalogue = json.loads(body)
        self.assertIn("naming_convention", catalogue)
        self.assertTrue(catalogue["recordings"])
        expected_fields = {
            "asset_id",
            "revision",
            "title",
            "category",
            "theme_associations",
            "character_associations",
            "enabled",
            "validation_status",
            "usage_count",
            "duration_seconds",
            "default_gain_db",
            "speech_overlap_behavior",
            "alternative_group",
            "overrides_asset_ids",
        }
        self.assertTrue(
            expected_fields.issubset(catalogue["recordings"][0])
        )
        first = catalogue["recordings"][0]
        self.assertTrue(first["asset_id"])

        status, body, headers = self._get("/api/attributions.csv")
        self.assertEqual(status, 200)
        self.assertEqual(
            headers["Content-Type"],
            "text/csv; charset=utf-8",
        )
        self.assertEqual(
            headers["Content-Disposition"],
            'attachment; filename="audio-library-attributions.csv"',
        )
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertTrue(body.removeprefix(b"\xef\xbb\xbf").startswith(b"asset_id,"))
        asset = self.library.get_asset(first["asset_id"])
        self.assertEqual(first["revision"], asset["revision"])

    def test_production_plan_ingress_preflight_suggests_closest_asset(self):
        source_package = build_fixture_package(
            self.root / "preflight-fixture.zip",
            adventure_id="sound-archive-preflight-fixture",
        )
        with zipfile.ZipFile(source_package) as archive:
            adventure = json.loads(archive.read("adventure.json"))
        provider_setup_calls = []
        self.producer.execute_provider_factory = (
            lambda: provider_setup_calls.append(True)
        )
        payload = {
            "adventure": adventure,
            "production": {
                "sfx_anchors": {
                    "scene_opening": {
                        "asset_id": (
                            "core_foley.sfx.coastal_moorland_gael"
                        ),
                        "revision": 1,
                    },
                },
            },
        }
        request = Request(
            self.base_url + self.ingress_path + "/api/batch-production/plan",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "Content-Type": "application/json",
            },
        )
        with self.assertRaises(HTTPError) as rejected:
            urlopen(request, timeout=15)

        self.assertEqual(rejected.exception.code, 400)
        result = json.loads(rejected.exception.read())
        self.assertEqual(result["code"], "sound_archive_preflight_failed")
        self.assertEqual(result["stage"], "preflight")
        self.assertIn(
            "core_foley.sfx.coastal_moorland_gale (revision 1)",
            result["error"],
        )
        self.assertEqual(provider_setup_calls, [])

    def test_network_free_plan_rejection_returns_field_and_rule(self):
        source_package = build_fixture_package(
            self.root / "invalid-plan-fixture.zip",
            adventure_id="invalid-network-free-plan",
        )
        with zipfile.ZipFile(source_package) as archive:
            adventure = json.loads(archive.read("adventure.json"))
        adventure["case"]["stages"][0]["caller_speech"] = "x" * (
            engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS + 1
        )
        request = Request(
            self.base_url + self.ingress_path + "/api/batch-production/plan",
            data=json.dumps({"adventure": adventure}).encode("utf-8"),
            method="POST",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "Content-Type": "application/json",
            },
        )

        with self.assertRaises(HTTPError) as rejected:
            urlopen(request, timeout=15)

        self.assertEqual(rejected.exception.code, 400)
        result = json.loads(rejected.exception.read())
        self.assertEqual(result["code"], "invalid_puzzle_structure")
        self.assertEqual(result["stage"], "case_validation")
        self.assertEqual(
            result["details"]["field"],
            "case.stages[0].caller_speech",
        )
        self.assertIn("16001 characters", result["error"])
        self.assertIn("case.stages[0].caller_speech", result["details"]["field"])
        self.assertIn("create a fresh network-free plan", result["next_action"])
        self.assertNotIn("download", result["next_action"].lower())

    def test_audio_suitability_rejection_returns_exact_stage_field_and_reason(self):
        source_package = build_fixture_package(
            self.root / "audio-suitability-fixture.zip",
            adventure_id="audio-suitability-plan-fixture",
        )
        with zipfile.ZipFile(source_package) as archive:
            adventure = json.loads(archive.read("adventure.json"))
        stage = adventure["case"]["stages"][1]
        stage.pop("dialogue_turns", None)
        stage["caller_speech"] = (
            "Inspector Rowan: Look at the blue arrow on the map; it identifies "
            "the drawer."
        )
        request = Request(
            self.base_url + self.ingress_path + "/api/batch-production/plan",
            data=json.dumps({"adventure": adventure}).encode("utf-8"),
            method="POST",
            headers={
                "X-Ingress-Path": self.ingress_path,
                "Content-Type": "application/json",
            },
        )

        with self.assertRaises(HTTPError) as rejected:
            urlopen(request, timeout=15)

        self.assertEqual(rejected.exception.code, 400)
        result = json.loads(rejected.exception.read())
        self.assertEqual(result["code"], "stage_audio_suitability_failed")
        self.assertEqual(result["stage"], "case_validation")
        self.assertEqual(result["details"]["stage_number"], 2)
        self.assertEqual(
            result["details"]["field"],
            "case.stages[1].caller_speech",
        )
        self.assertIn("stage 2", result["error"])
        self.assertIn(
            "directs the player to inspect visual material",
            result["error"],
        )
        self.assertIn(
            "spoken dialogue or audio cues",
            result["details"]["expected"],
        )
        self.assertIn("instruction to inspect", result["details"]["actual"])
        self.assertIn("create a fresh network-free plan", result["next_action"])
        self.assertNotIn("download", result["next_action"].lower())


class MobileGameplayIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.media = self.root / "media"
        self.output = self.media / "mobile-playback.wav"
        for name, value in {
            "BASE_DIR": str(self.root),
            "STATE_FILE": str(self.root / "case_state.json"),
            "HISTORY_FILE": str(self.root / "case_history.json"),
            "MEDIA_DIR": str(self.media),
            "OUTPUT_WAV": str(self.output),
            "FALLBACK_TXT": str(self.root / "fallback.txt"),
            "DEMO_AUDIO": str(
                Path(__file__).resolve().parents[1]
                / "mystery_phone" / "assets" / "demo_message.wav"
            ),
            "UNAVAILABLE_AUDIO": str(
                Path(__file__).resolve().parents[1]
                / "mystery_phone" / "assets" / "unavailable_message.wav"
            ),
        }.items():
            patcher = patch.object(engine, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.provider_calls = []
        for name in (
            "get_api_key",
            "gemini_text_json",
            "gemini_text_plain",
            "gemini_tts_pcm24k",
            "gemini_tts_multi_pcm24k",
            "render_call",
            "generate_full_case",
            "_generate_modular_case_state",
            "synthesize_dialogue_pcm24k",
        ):
            def reject_provider(*args, _name=name, **kwargs):
                self.provider_calls.append(_name)
                raise AssertionError(
                    f"Prepared mobile gameplay reached provider boundary {_name}."
                )

            patcher = patch.object(engine, name, side_effect=reject_provider)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures"
        )
        imported = self.store.import_packages([
            build_fixture_package(self.root / "fixture.zip")
        ])
        self.revision = imported[0]["revision"]
        self.application = BooMyersApplication(engine)


    def _complete_ordinary_adventure(self, application):
        state = engine.load_state()
        application.act({
            "action": "start",
            "action_id": uuid.uuid4().hex,
            "state_version": application._state_version(state),
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        while True:
            state = engine.load_state()
            if state.get("terminal_outcome") in {"success", "failure"}:
                return state
            answer = state["case"]["stages"][state["current_stage"]]["answer"]
            application.act({
                "action": "answer",
                "answer": answer,
                "action_id": uuid.uuid4().hex,
                "state_version": application._state_version(state),
            })
























    def test_paid_provider_production_requires_all_explicit_prerequisites(self):
        self.application.options.update({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": False,
            "gemini_api_key": "",
        })
        office = self.application.state()["production_office"]
        self.assertFalse(office["provider_execution_enabled"])

        self.application.options.update({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": False,
            "gemini_api_key": "test-provider-key",
        })
        self.assertFalse(
            self.application.state()["production_office"][
                "provider_execution_enabled"
            ]
        )

        self.application.options["batch_audio_execution_enabled"] = True
        self.assertTrue(
            self.application.state()["production_office"][
                "provider_execution_enabled"
            ]
        )

        for name, value in (
            ("audio_production_enabled", False),
            ("batch_audio_execution_enabled", False),
            ("gemini_api_key", "  "),
            ("silent_test_mode", True),
        ):
            with self.subTest(name=name):
                original = self.application.options.get(name)
                self.application.options[name] = value
                self.assertFalse(
                    self.application.state()["production_office"][
                        "provider_execution_enabled"
                    ]
                )
                self.application.options[name] = original

    def test_sfx_provider_status_exposes_only_key_configuration_boolean(self):
        secret = "test-elevenlabs-secret"
        self.application.options.update({
            "audio_production_enabled": True,
            "batch_audio_execution_enabled": True,
            "elevenlabs_api_key": secret,
            "silent_test_mode": False,
        })
        office = self.application.state()["production_office"]
        self.assertTrue(office["elevenlabs_api_key_configured"])
        self.assertTrue(office["sfx_provider_execution_enabled"])
        self.assertNotIn(secret, json.dumps(office))

        self.application.options["batch_audio_execution_enabled"] = False
        disabled = self.application.state()["production_office"]
        self.assertTrue(disabled["elevenlabs_api_key_configured"])
        self.assertFalse(disabled["sfx_provider_execution_enabled"])

    def test_production_office_lists_spoiler_free_installed_repair_choices(self):
        choices = self.application.state()["production_office"][
            "ambience_repair_adventures"
        ]

        self.assertEqual(
            choices,
            [{
                "adventure_id": FIXTURE_ID,
                "revision": self.revision,
                "title": "The Lantern Keeper's Note",
            }],
        )
        self.assertNotIn("case", json.dumps(choices).lower())







    def test_local_playback_starts_directly_in_the_telephone_player(self):
        before = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "d" * 32,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "allow_replay": False,
        })

        self.assertEqual(started["status"], "completed")
        self.assertEqual(
            started["state"]["active_adventure"]["adventure_id"],
            FIXTURE_ID,
        )
        self.assertTrue(started["audio_url"].startswith("api/boomyers/audio/"))
        self.assertEqual(self.provider_calls, [])

    def test_silent_test_mode_starts_only_verified_fixture_locally(self):
        enabled = self.application.set_silent_test_mode({
            "enabled": True,
            "expected_enabled": False,
        })
        self.assertTrue(enabled["state"]["silent_test_mode"])
        self.assertTrue(enabled["state"]["silent_test_fixture_available"])

        with self.assertRaises(MobileInterfaceError) as non_fixture:
            self.application.act({
                "action": "start",
                "action_id": "e" * 32,
                "state_version": enabled["state"]["state_version"],
                "adventure_id": "not-the-test-fixture",
            })
        self.assertEqual(
            non_fixture.exception.code,
            "silent_test_fixture_required",
        )

        with self.assertRaises(MobileInterfaceError) as random:
            self.application.act({
                "action": "random",
                "action_id": "0" * 32,
                "state_version": enabled["state"]["state_version"],
            })
        self.assertEqual(random.exception.code, "silent_test_fixture_required")

        started = self.application.act({
            "action": "start",
            "action_id": "1" * 32,
            "state_version": enabled["state"]["state_version"],
            "adventure_id": FIXTURE_ID,
            "revision": self.revision,
            "allow_replay": True,
        })
        self.assertEqual(
            started["state"]["active_adventure"]["adventure_id"],
            FIXTURE_ID,
        )
        self.assertEqual(started["state"]["active_adventure"]["revision"], 1)
        self.assertIsNone(started["audio_url"])

        disabled = self.application.set_silent_test_mode({
            "enabled": False,
            "expected_enabled": True,
        })
        self.assertFalse(disabled["state"]["silent_test_mode"])
        self.assertEqual(self.provider_calls, [])

    def test_silent_test_mode_cannot_take_over_an_existing_test_fixture_session(self):
        state = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "0" * 32,
            "state_version": state["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        paused = self.application.act({
            "action": "pause",
            "action_id": "1" * 32,
            "state_version": started["state"]["state_version"],
        })
        case_id = engine.load_state()["case_id"]
        with self.assertRaises(MobileInterfaceError) as protected:
            self.application.set_silent_test_mode({
                "enabled": True,
                "expected_enabled": False,
            })
        self.assertEqual(
            protected.exception.code,
            "active_adventure_protected",
        )

        current = self.application.state()
        self.assertFalse(current["silent_test_mode"])
        self.assertEqual(current["active_adventure"]["status"], "paused")
        self.assertEqual(current["active_adventure"]["adventure_id"], FIXTURE_ID)
        self.assertEqual(engine.load_state()["case_id"], case_id)
        self.assertEqual(paused["state"]["active_adventure"]["status"], "paused")
        self.assertEqual(self.provider_calls, [])







    def test_silent_test_requires_the_verified_fixture_content_hash(self):
        entry = self.store._read_registry()["adventures"][FIXTURE_ID]
        entry["revisions"]["1"]["content_sha256"] = "0" * 64
        registry = self.store._read_registry()
        registry["adventures"][FIXTURE_ID] = entry
        self.store._write_registry(registry)

        with self.assertRaises(MobileInterfaceError) as invalid:
            self.application.set_silent_test_mode({
                "enabled": True,
                "expected_enabled": False,
            })
        self.assertEqual(invalid.exception.code, "silent_test_fixture_unavailable")
        self.assertFalse(self.application.options["silent_test_mode"])

    def test_support_report_redacts_configured_secrets(self):
        self.application.options.update({
            "request_token": "R" * 48,
            "webhook_id": "W" * 48,
            "gemini_api_key": "K" * 48,
        })
        report_path, report = self.application.record_report()

        self.assertTrue(Path(report_path).is_file())
        self.assertIn("Generated local:", report)
        self.assertIn("Generated UTC (technical):", report)
        for secret in ("R" * 48, "W" * 48, "K" * 48):
            self.assertNotIn(secret, report)


    def test_reopened_stores_preserve_adventure_revisions_art_audio_and_paused_state(self):
        budget = engine.GenerationRequestBudget(
            "production",
            maximum_requests=4,
            report_id="c" * 32,
        )
        checkpoint = {
            "schema_version": 1,
            "binding_sha256": "d" * 64,
            "accepted_stages": {"opening": {"validated": True}},
            "last_validated_stage": "opening",
            "remaining_mandatory_stages": ["finale"],
        }
        budget.record_checkpoint(checkpoint)
        saved_budget = json.loads(
            Path(budget.report_path).read_text(encoding="utf-8")
        )
        state = self.application.state()
        first = self.application.act({
            "action": "start",
            "action_id": "6" * 32,
            "state_version": state["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        abandoned = self.application.act({
            "action": "end",
            "action_id": "7" * 32,
            "state_version": first["state"]["state_version"],
        })
        self.assertEqual(
            abandoned["state"]["active_adventure"]["status"],
            "abandoned",
        )
        self.application.set_played_status(FIXTURE_ID, {
            "played": False,
            "expected_played": True,
        })
        replay = self.application.act({
            "action": "start",
            "action_id": "8" * 32,
            "state_version": abandoned["state"]["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        paused = self.application.act({
            "action": "pause",
            "action_id": "9" * 32,
            "state_version": replay["state"]["state_version"],
        })
        pinned_case_id = engine.load_state()["case_id"]

        cover_package = self.root / "cover-source.zip"
        cover_archive = self.root / "cover-adventure.zip"
        build_fixture_package(
            cover_package,
            adventure_id="persisted-test-adventure",
        )
        artwork = b"\x89PNG\r\n\x1a\nassignment-25c-persistent-cover"
        with zipfile.ZipFile(cover_package) as source:
            files = {
                name: source.read(name)
                for name in source.namelist()
                if name != "manifest.json"
            }
        adventure = json.loads(files["adventure.json"])
        adventure["cover_art"] = "artwork/cover.png"
        files["adventure.json"] = json.dumps(
            adventure,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        ).encode("utf-8")
        files["artwork/cover.png"] = artwork
        manifest = {
            "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
            "files": {
                name: hashlib.sha256(content).hexdigest()
                for name, content in sorted(files.items())
            },
        }
        with zipfile.ZipFile(
            cover_archive, "w", compression=zipfile.ZIP_STORED
        ) as output:
            for name, content in sorted(files.items()):
                output.writestr(name, content)
            output.writestr(
                "manifest.json",
                json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"),
            )
        self.assertEqual(
            self.store.import_packages([cover_archive])[0][
                "import_operation_status"
            ],
            "imported",
        )

        audio_library_path = self.root / "audio_library"
        library = audio_library.AudioLibrary(
            audio_library_path,
            seed=False,
            low_space_min_bytes=0,
        )
        source_recording = self.store.resolve_event(FIXTURE_ID, 1, "opening")
        shared_audio = source_recording.read_bytes()
        library.add_recording(
            "assignment25c.restart-audio",
            shared_audio,
            "restart-audio.wav",
            {
                "display_name": "Assignment 25C restart audio",
                "category": "ambience",
                "themes": [],
                "characters": [],
                "description": "A local persistence fixture.",
                "intended_use": "Verify shared audio survives re-opening.",
            },
        )
        newer = build_fixture_package(
            self.root / "fixture-v2.zip",
            adventure_id=FIXTURE_ID,
            revision=2,
        )
        self.assertEqual(
            self.store.import_packages([newer])[0]["revision"],
            2,
        )
        self.assertEqual(
            self.application.state()["active_adventure"]["revision"],
            1,
        )

        settings_path = self.root / "protected_options.json"
        settings = {"owner_ha_usernames": ["owner"]}
        settings_path.write_text(json.dumps(settings), encoding="utf-8")

        reopened_store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures"
        )
        reopened_library = audio_library.AudioLibrary(
            audio_library_path,
            seed=False,
            low_space_min_bytes=0,
        )
        with patch.object(
            engine, "_prepared_store", return_value=reopened_store
        ):
            reopened_app = BooMyersApplication(
                engine,
                options={},
            )
            restored = reopened_app.state()["active_adventure"]
            restored_history = engine.load_case_history()

        self.assertEqual(settings_path.read_text(encoding="utf-8"),
                         json.dumps(settings))

        self.assertEqual(restored["status"], "paused")
        self.assertEqual(engine.load_state()["case_id"], pinned_case_id)
        self.assertEqual(restored["adventure_id"], FIXTURE_ID)
        self.assertEqual(restored["revision"], 1)
        self.assertEqual(
            set(
                reopened_store._read_registry()["adventures"][FIXTURE_ID][
                    "revisions"
                ]
            ),
            {"1", "2"},
        )
        self.assertEqual(
            reopened_store.read_public_cover(
                "persisted-test-adventure", 1
            )[0],
            artwork,
        )
        self.assertEqual(
            reopened_store.resolve_event(FIXTURE_ID, 1, "opening").read_bytes(),
            source_recording.read_bytes(),
        )
        self.assertEqual(
            reopened_library.read_audio(
                "assignment25c.restart-audio", kind="master"
            ),
            shared_audio,
        )
        self.assertTrue(any(
            item.get("terminal_reason") == "abandoned"
            for item in restored_history
        ))
        resumed_budget = engine.GenerationRequestBudget(
            "production",
            maximum_requests=4,
            resume_state=saved_budget,
            additional_request_limit=0,
        )
        self.assertEqual(
            resumed_budget.accepted_checkpoints,
            checkpoint,
        )
        self.assertEqual(resumed_budget.request_count, 0)
        self.assertEqual(resumed_budget.maximum_requests, 4)
        self.assertEqual(self.provider_calls, [])


    def test_mobile_actions_share_engine_and_preserve_duplicate_and_stale_guards(self):
        before = self.application.state()
        action_id = "1" * 32
        start = self.application.act({
            "action": "start",
            "action_id": action_id,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })

        self.assertEqual(start["status"], "completed")
        self.assertEqual(start["state"]["active_adventure"]["status"], "active")
        self.assertTrue(start["audio_url"].startswith("api/boomyers/audio/"))
        audio_token = start["audio_url"].rsplit("/", 1)[-1]
        self.assertIsNotNone(self.application.audio_for_token(audio_token))

        duplicate = self.application.act({
            "action": "start",
            "action_id": action_id,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        self.assertEqual(duplicate["status"], "duplicate")
        with self.assertRaisesRegex(ValueError, "changed before this action"):
            self.application.act({
                "action": "pause",
                "action_id": "2" * 32,
                "state_version": "0" * 32,
            })

        paused = self.application.act({
            "action": "pause",
            "action_id": "3" * 32,
            "state_version": start["state"]["state_version"],
        })
        self.assertEqual(paused["state"]["active_adventure"]["status"], "paused")
        resumed = self.application.act({
            "action": "resume",
            "action_id": "4" * 32,
            "state_version": paused["state"]["state_version"],
        })
        self.assertEqual(resumed["state"]["active_adventure"]["status"], "active")
        abandoned = self.application.act({
            "action": "end",
            "action_id": "5" * 32,
            "state_version": resumed["state"]["state_version"],
        })
        self.assertEqual(
            abandoned["state"]["active_adventure"]["status"], "abandoned"
        )
        self.assertTrue(os.path.isfile(self.output))
        self.assertEqual(self.provider_calls, [])
        self.assertTrue(
            self.application.adventure(FIXTURE_ID)["played"]
        )
        updated = self.application.set_played_status(FIXTURE_ID, {
            "played": False,
            "expected_played": True,
        })
        self.assertEqual(updated["status"], "updated")
        repeated = self.application.set_played_status(FIXTURE_ID, {
            "played": False,
            "expected_played": True,
        })
        self.assertEqual(repeated["status"], "unchanged")
        with self.assertRaisesRegex(ValueError, "changed before this update"):
            self.application.set_played_status(FIXTURE_ID, {
                "played": True,
                "expected_played": True,
            })
        self.assertFalse(self.application.adventure(FIXTURE_ID)["played"])

    def test_mobile_start_scene_and_stage_scoped_hint_replay_controls(self):
        started = self.application.act({
            "action": "start",
            "action_id": "1" * 32,
            "state_version": self.application.state()["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        self.assertEqual(
            started["state"]["active_adventure"]["hints_used_on_stage"], 0
        )
        opening = _read_wav(self.store.resolve_event(FIXTURE_ID, 1, "opening"))
        stage_one = _read_wav(self.store.resolve_event(FIXTURE_ID, 1, "stage:1"))
        expected_opening_pcm = opening[4] + (b"\0" * (5600 * 2)) + stage_one[4]
        start_audio = self.application.audio_for_token(
            started["audio_url"].rsplit("/", 1)[-1]
        )
        self.assertIsNotNone(start_audio)
        self.assertEqual(_read_wav(start_audio)[4], expected_opening_pcm)

        before_locked_replay = self.application.engine.load_state()
        with self.assertRaises(MobileInterfaceError) as locked:
            self.application.act({
                "action": "replay_hint",
                "hint_number": 1,
                "action_id": "1" * 32,
                "state_version": started["state"]["state_version"],
            })
        self.assertEqual(locked.exception.status, 409)
        self.assertEqual(locked.exception.code, "hint_not_unlocked")
        self.assertEqual(
            self.application.engine.load_state(), before_locked_replay
        )

        hint_one = self.application.act({
            "action": "hint",
            "action_id": "3" * 32,
            "state_version": started["state"]["state_version"],
        })
        self.assertEqual(
            hint_one["state"]["active_adventure"]["hints_used_on_stage"], 1
        )
        after_hint_one = self.application.engine.load_state()
        self.assertEqual(after_hint_one["hint_index"], 1)
        self.assertEqual(after_hint_one["lives_left"], 5)
        with self.assertRaises(MobileInterfaceError) as locked_second_hint:
            self.application.act({
                "action": "replay_hint",
                "hint_number": 2,
                "action_id": "3" * 32,
                "state_version": hint_one["state"]["state_version"],
            })
        self.assertEqual(locked_second_hint.exception.status, 409)
        self.assertEqual(
            locked_second_hint.exception.code, "hint_not_unlocked"
        )
        self.assertEqual(self.application.engine.load_state(), after_hint_one)

        replay_one = self.application.act({
            "action": "replay_hint",
            "hint_number": 1,
            "action_id": "5" * 32,
            "state_version": hint_one["state"]["state_version"],
        })
        replay_one_audio = self.application.audio_for_token(
            replay_one["audio_url"].rsplit("/", 1)[-1]
        )
        hint_one_audio = self.store.resolve_event(FIXTURE_ID, 1, "hint:1:1")
        self.assertEqual(_read_wav(replay_one_audio)[4], _read_wav(hint_one_audio)[4])
        self.assertEqual(self.application.engine.load_state(), after_hint_one)

        hint_two = self.application.act({
            "action": "hint",
            "action_id": "6" * 32,
            "state_version": hint_one["state"]["state_version"],
        })
        self.assertEqual(
            hint_two["state"]["active_adventure"]["hints_used_on_stage"], 2
        )
        after_hint_two = self.application.engine.load_state()
        replay_two = self.application.act({
            "action": "replay_hint",
            "hint_number": 2,
            "action_id": "7" * 32,
            "state_version": hint_two["state"]["state_version"],
        })
        replay_two_audio = self.application.audio_for_token(
            replay_two["audio_url"].rsplit("/", 1)[-1]
        )
        hint_two_audio = self.store.resolve_event(FIXTURE_ID, 1, "hint:1:2")
        self.assertEqual(_read_wav(replay_two_audio)[4], _read_wav(hint_two_audio)[4])
        self.assertEqual(self.application.engine.load_state(), after_hint_two)

        replay_all = self.application.act({
            "action": "replay_hint",
            "hint_number": "all",
            "action_id": "8" * 32,
            "state_version": hint_two["state"]["state_version"],
        })
        replay_all_audio = self.application.audio_for_token(
            replay_all["audio_url"].rsplit("/", 1)[-1]
        )
        expected_all_pcm = (
            _read_wav(hint_one_audio)[4]
            + (b"\0" * (5600 * 2))
            + _read_wav(hint_two_audio)[4]
        )
        all_audio = _read_wav(replay_all_audio)
        self.assertEqual(all_audio[:3], (1, 2, 8000))
        self.assertEqual(all_audio[4], expected_all_pcm)
        self.assertEqual(self.application.engine.load_state(), after_hint_two)
        self.assertEqual(
            replay_all["state"]["state_version"],
            hint_two["state"]["state_version"],
        )

        hint_three = self.application.act({
            "action": "hint",
            "action_id": "a" * 32,
            "state_version": replay_all["state"]["state_version"],
        })
        self.assertEqual(
            hint_three["state"]["active_adventure"]["hints_used_on_stage"], 3
        )
        after_hint_three = self.application.engine.load_state()
        self.assertEqual(after_hint_three["hint_index"], 2)
        replay_three = self.application.act({
            "action": "replay_hint",
            "hint_number": 3,
            "action_id": "b" * 32,
            "state_version": hint_three["state"]["state_version"],
        })
        replay_three_audio = self.application.audio_for_token(
            replay_three["audio_url"].rsplit("/", 1)[-1]
        )
        hint_three_audio = self.store.resolve_event(FIXTURE_ID, 1, "hint:1:3")
        self.assertEqual(
            _read_wav(replay_three_audio)[4], _read_wav(hint_three_audio)[4]
        )
        self.assertEqual(self.application.engine.load_state(), after_hint_three)
        replay_all_three = self.application.act({
            "action": "replay_hint",
            "hint_number": "all",
            "action_id": "c" * 32,
            "state_version": hint_three["state"]["state_version"],
        })
        replay_all_three_audio = self.application.audio_for_token(
            replay_all_three["audio_url"].rsplit("/", 1)[-1]
        )
        expected_all_three_pcm = (
            _read_wav(hint_one_audio)[4]
            + (b"\0" * (5600 * 2))
            + _read_wav(hint_two_audio)[4]
            + (b"\0" * (5600 * 2))
            + _read_wav(hint_three_audio)[4]
        )
        self.assertEqual(
            _read_wav(replay_all_three_audio)[4], expected_all_three_pcm
        )
        self.assertEqual(self.application.engine.load_state(), after_hint_three)

        advanced = self.application.act({
            "action": "answer",
            "answer": "2846",
            "action_id": "d" * 32,
            "state_version": replay_all_three["state"]["state_version"],
        })
        self.assertEqual(
            advanced["state"]["active_adventure"]["hints_used_on_stage"], 0
        )
        advanced_state = self.application.engine.load_state()
        self.assertEqual(advanced_state["current_stage"], 1)
        self.assertEqual(advanced_state["hint_index"], 0)
        self.assertEqual(advanced_state["hints_used_on_stage"], 0)
        self.assertEqual(advanced_state["lives_left"], 5)
        self.assertEqual(self.provider_calls, [])

    def test_retired_codes_import_and_solve_as_answers_without_running_controls(self):
        released_codes = (
            "0000",
            "0001",
            "0101",
            "0202",
            "0303",
            "0404",
            "0505",
            "9999",
            "0666",
            "1939",
            "1895",
            "1940",
            "1999",
            "6369",
            "1101",
            "1405",
            "8000",
            "8002",
            "8123",
            "8765",
            "8766",
            "5555",
            "9998",
        )
        for index, answer in enumerate(released_codes):
            adventure_id = f"released-answer-{index:02d}"
            package = build_fixture_package(
                self.root / f"{adventure_id}.zip",
                adventure_id=adventure_id,
                answer_codes=(answer, "7319"),
            )
            imported = self.store.import_packages([package])[0]
            self.assertEqual(
                imported["import_operation_status"],
                "imported",
                msg=answer,
            )
            self.assertEqual(imported["playback_readiness"], "ready")

            before = self.application.state()
            started = self.application.act({
                "action": "start",
                "action_id": uuid.uuid4().hex,
                "state_version": before["state_version"],
                "adventure_id": adventure_id,
                "allow_replay": False,
            })
            submitted = self.application.act({
                "action": "answer",
                "action_id": uuid.uuid4().hex,
                "state_version": started["state"]["state_version"],
                "answer": answer,
            })
            self.assertEqual(
                submitted["state"]["active_adventure"]["status"],
                "active",
                msg=answer,
            )
            state = self.application.engine.load_state()
            self.assertEqual(state["current_stage"], 1, msg=answer)
            self.assertEqual(state["lives_left"], state["max_lives"])
            self.assertEqual(state["hint_index"], 0)
            self.assertEqual(state["hints_used_on_stage"], 0)
            self.assertEqual(self.provider_calls, [])

            self.application.act({
                "action": "answer",
                "action_id": uuid.uuid4().hex,
                "state_version": submitted["state"]["state_version"],
                "answer": "7319",
            })

    def test_named_controls_remain_independent_on_retired_control_answers(self):
        for index, answer in enumerate(("0101", "0303", "1939")):
            adventure_id = f"control-stage-{index:02d}"
            package = build_fixture_package(
                self.root / f"{adventure_id}.zip",
                adventure_id=adventure_id,
                answer_codes=(answer, "7319"),
            )
            self.store.import_packages([package])

            def act(action, **extra):
                current = self.application.state()
                return self.application.act({
                    "action": action,
                    "action_id": uuid.uuid4().hex,
                    "state_version": current["state_version"],
                    **extra,
                })

            act("start", adventure_id=adventure_id, allow_replay=False)
            initial = self.application.engine.load_state()
            self.assertEqual(initial["current_stage"], 0)
            self.assertEqual(initial["case"]["stages"][0]["answer"], answer)

            with self.subTest(answer=answer, action="hint"):
                hinted = act("hint")
                self.assertEqual(
                    hinted["state"]["active_adventure"]["hints_used_on_stage"],
                    1,
                )
                self.assertEqual(
                    self.application.engine.load_state()["current_stage"], 0
                )
            act("replay")
            act("recap")
            act("replay_hint", hint_number=1)
            paused = act("pause")
            self.assertEqual(
                paused["state"]["active_adventure"]["status"], "paused"
            )
            with self.assertRaises(MobileInterfaceError) as raised:
                act("answer", answer=answer)
            self.assertEqual(raised.exception.code, "adventure_paused")
            resumed = act("resume")
            self.assertEqual(
                resumed["state"]["active_adventure"]["status"], "active"
            )
            ended = act("end")
            self.assertEqual(
                ended["state"]["active_adventure"]["status"], "abandoned"
            )
            final_state = self.application.engine.load_state()
            self.assertEqual(final_state["current_stage"], 0)
            self.assertEqual(final_state["case"]["stages"][0]["answer"], answer)
        self.assertEqual(self.provider_calls, [])

    def test_wrong_answers_still_consume_one_life(self):
        before = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "6" * 32,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        wrong = self.application.act({
            "action": "answer",
            "action_id": "8" * 32,
            "state_version": started["state"]["state_version"],
            "answer": "1111",
        })
        self.assertEqual(wrong["state"]["active_adventure"]["status"], "active")
        self.assertEqual(wrong["state"]["active_adventure"]["lives_left"], 4)
        self.assertEqual(wrong["message"], "That answer was not accepted. 4 lives remain.")
        self.assertEqual(self.provider_calls, [])

    def test_lost_gameplay_response_retry_does_not_consume_another_life(self):
        before = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "5" * 32,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        wrong_answer = {
            "action": "answer",
            "action_id": "4" * 32,
            "state_version": started["state"]["state_version"],
            "answer": "1111",
        }

        committed = self.application.act(wrong_answer)
        committed_engine_state = self.application.engine.load_state()
        retried = self.application.act(wrong_answer)

        self.assertEqual(committed["state"]["active_adventure"]["lives_left"], 4)
        self.assertEqual(retried["status"], "duplicate")
        self.assertEqual(
            retried["state"]["state_version"],
            committed["state"]["state_version"],
        )
        self.assertEqual(
            self.application.engine.load_state(),
            committed_engine_state,
        )
        self.assertEqual(self.application.engine.load_state()["lives_left"], 4)
        self.assertEqual(self.provider_calls, [])

    def test_theme_navigation_lists_all_active_themes_and_marks_empty_themes(self):
        catalog = self.application.catalog({"status": "all"})
        selectable = {
            theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if profile.get("selectable") is True
        }

        themes_by_id = {theme["id"]: theme for theme in catalog["themes"]}
        self.assertEqual(len(themes_by_id), 19)
        self.assertEqual(set(themes_by_id), selectable)
        self.assertEqual(
            themes_by_id["village_that_vanished"]["ready_count"], 1
        )
        self.assertEqual(
            themes_by_id["village_that_vanished"]["unplayed_count"], 1
        )
        empty_themes = [
            theme for theme in catalog["themes"] if theme["ready_count"] == 0
        ]
        self.assertTrue(empty_themes)
        self.assertTrue(all(theme["unplayed_count"] == 0 for theme in empty_themes))
        self.assertNotIn(
            "classic_pirates",
            themes_by_id,
        )
        self.assertFalse(
            set(creative_resources.RETIRED_THEME_IDS) & set(themes_by_id)
        )
        self.assertNotIn("inside_no_9", themes_by_id)
        empty_catalog = self.application.catalog({
            "status": "all",
            "theme": empty_themes[0]["id"],
        })
        self.assertEqual(empty_catalog["adventures"], [])
        self.assertEqual(empty_catalog["filters"]["theme"], empty_themes[0]["id"])

    def test_mobile_state_is_home_assistant_only_without_destination_payloads(self):
        state = self.application.state()

        self.assertEqual(state["transport"], "home_assistant")
        self.assertFalse({
            "physical_telephone",
            "delivery_destinations",
            "delivery_simulation",
            "current_delivery",
        } & state.keys())


    def test_retired_endpoint_preview_options_do_not_change_local_player_state(self):
        application = BooMyersApplication(
            engine,
            options={
                "dashboard_telephone_delivery_enabled": True,
                "physical_telephone_extension": "8000",
                "linphone_extension": "8002",
                "delivery_simulation_enabled": True,
                "delivery_simulated_availability": {
                    "physical_telephone": "available",
                    "linphone": "unavailable",
                },
            },
        )
        state = application.state()

        self.assertEqual(state["transport"], "home_assistant")
        self.assertFalse({
            "physical_telephone",
            "delivery_destinations",
            "delivery_simulation",
        } & state.keys())
        self.assertEqual(self.provider_calls, [])




    def test_ingress_rejects_unauthorised_and_cross_site_actions_and_serves_ranges(self):
        library = audio_library.AudioLibrary(self.root / "audio_library", seed=False)
        server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            audio_management.AudioLibraryManagementHandler,
            library,
            engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

        base_url = (
            f"http://127.0.0.1:{server.server_port}"
            "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX"
        )
        ingress_path = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        with self.assertRaises(HTTPError) as unauthorised:
            urlopen(f"{base_url}/api/boomyers/state", timeout=5)
        self.assertEqual(unauthorised.exception.code, 403)

        headers = {"X-Ingress-Path": ingress_path}
        with urlopen(
            Request(f"{base_url}/sound-archive/", headers=headers), timeout=5
        ) as response:
            archive_html = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertIn('src="../audio_library.js"', archive_html)
        with urlopen(
            Request(f"{base_url}/audio_library.js", headers=headers), timeout=5
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("function ingressUrl(path)", response.read().decode("utf-8"))
        with urlopen(
            Request(f"{base_url}/boomyers.css", headers=headers), timeout=5
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("text/css", response.headers["Content-Type"])
        with urlopen(
            Request(f"{base_url}/favicon.ico", headers=headers), timeout=5
        ) as response:
            self.assertEqual(response.status, 204)
        with urlopen(
            Request(
                f"{base_url}/api/boomyers/state",
                headers=headers,
            ),
            timeout=5,
        ) as response:
            before = json.loads(response.read())
        self.assertEqual(before["library"]["ready"], 1)

        for method, path, body in (
            ("GET", "/api/boomyers/christmas/readiness", None),
            (
                "POST",
                "/api/boomyers/christmas/start-direct",
                {"adventure_id": FIXTURE_ID},
            ),
        ):
            with self.subTest(path=path):
                with self.assertRaises(HTTPError) as retired_route:
                    urlopen(
                        Request(
                            f"{base_url}{path}",
                            data=(
                                json.dumps(body).encode()
                                if body is not None
                                else None
                            ),
                            headers={
                                **headers,
                                "Content-Type": "application/json",
                                "X-BooMyers-Request": "same-origin",
                            },
                            method=method,
                        ),
                        timeout=5,
                    )
                self.assertEqual(retired_route.exception.code, 404)

        cross_site_headers = {
            **headers,
            "Sec-Fetch-Site": "cross-site",
            "X-BooMyers-Request": "same-origin",
            "Content-Type": "application/json",
        }
        with self.assertRaises(HTTPError) as cross_site:
            urlopen(
                Request(
                    f"{base_url}/api/boomyers/actions",
                    data=json.dumps({
                        "action": "start",
                        "action_id": "a" * 32,
                        "state_version": before["state_version"],
                        "adventure_id": FIXTURE_ID,
                        "allow_replay": False,
                    }).encode(),
                    headers=cross_site_headers,
                    method="POST",
                ),
                timeout=5,
            )
        self.assertEqual(cross_site.exception.code, 403)

        action_headers = {
            **headers,
            "X-BooMyers-Request": "same-origin",
            "Content-Type": "application/json",
        }
        with urlopen(
            Request(
                f"{base_url}/api/boomyers/actions",
                data=json.dumps({
                    "action": "start",
                    "action_id": "b" * 32,
                    "state_version": before["state_version"],
                    "adventure_id": FIXTURE_ID,
                    "allow_replay": False,
                }).encode(),
                headers=action_headers,
                method="POST",
            ),
            timeout=10,
        ) as response:
            started = json.loads(response.read())
        with self.assertRaises(HTTPError) as locked_hint:
            urlopen(
                Request(
                    f"{base_url}/api/boomyers/actions",
                    data=json.dumps({
                        "action": "replay_hint",
                        "hint_number": 1,
                        "action_id": "b" * 32,
                        "state_version": started["state"]["state_version"],
                    }).encode(),
                    headers=action_headers,
                    method="POST",
                ),
                timeout=5,
            )
        self.assertEqual(locked_hint.exception.code, 409)
        self.assertEqual(
            json.loads(locked_hint.exception.read())["code"],
            "hint_not_unlocked",
        )
        with self.assertRaises(HTTPError) as active_delete:
            urlopen(
                Request(
                    f"{base_url}/api/boomyers/library/delete",
                    data=json.dumps({
                        "adventure_id": FIXTURE_ID,
                        "confirm": True,
                    }).encode(),
                    headers=action_headers,
                    method="POST",
                ),
                timeout=5,
            )
        self.assertEqual(active_delete.exception.code, 409)
        self.assertEqual(
            json.loads(active_delete.exception.read())["code"],
            "adventure_in_use",
        )
        audio_url = f"{base_url}/{started['audio_url']}"
        with urlopen(
            Request(audio_url, headers={**headers, "Range": "bytes=0-63"}),
            timeout=5,
        ) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(len(response.read()), 64)
            self.assertRegex(response.headers["Content-Range"], r"^bytes 0-63/\d+$")

        with self.assertRaises(HTTPError) as invalid_range:
            urlopen(
                Request(
                    audio_url,
                    headers={**headers, "Range": "bytes=0-1,4-5"},
                ),
                timeout=5,
            )
        self.assertEqual(invalid_range.exception.code, 416)
        self.assertEqual(self.provider_calls, [])

    def _start_mobile_ingress(self):
        library = audio_library.AudioLibrary(
            self.root / "audio_library",
            seed=False,
            low_space_min_bytes=0,
        )
        producer = BatchProducer(library, self.root, store=self.store)
        server = audio_management.AudioLibraryManagementServer(
            ("127.0.0.1", 0),
            audio_management.AudioLibraryManagementHandler,
            library,
            engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
            batch_producer=producer,
        )
        server.mobile_application = self.application
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        ingress_path = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        base_url = f"http://127.0.0.1:{server.server_port}" + ingress_path[:-1]
        return server, base_url, ingress_path

    @staticmethod
    def _request_mobile_ingress(base_url, ingress_path, method, path, body=None):
        headers = {
            "X-Ingress-Path": ingress_path,
            "X-BooMyers-Request": "same-origin",
        }
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        request = Request(
            base_url + path,
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def test_history_feedback_ingress_redacts_and_survives_adventure_deletion(self):
        self._complete_ordinary_adventure(self.application)
        raw_entry = self.store._read_history_ledger()["entries"][FIXTURE_ID]
        answer = raw_entry["codes_used"][0]
        server, base_url, ingress_path = self._start_mobile_ingress()
        request = self._request_mobile_ingress
        feedback_path = "/api/prepared-adventures/history/feedback"
        status, saved = request(
            base_url,
            ingress_path,
            "POST",
            feedback_path,
            {
                "adventure_id": FIXTURE_ID,
                "revision": self.revision,
                "rating": 5,
                "player_note": f"  Answer {answer} was an obvious clue  ",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(saved["entry"]["rating"], 5)
        self.assertEqual(
            saved["entry"]["player_note"],
            "Answer [answer withheld] was an obvious clue",
        )
        self.assertNotIn(answer, json.dumps(saved))
        status, rating_only = request(
            base_url,
            ingress_path,
            "POST",
            feedback_path,
            {
                "adventure_id": FIXTURE_ID,
                "revision": self.revision,
                "rating": 5,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            rating_only["entry"]["player_note"],
            "Answer [answer withheld] was an obvious clue",
        )
        status, normalized_note = request(
            base_url,
            ingress_path,
            "POST",
            feedback_path,
            {
                "adventure_id": FIXTURE_ID,
                "revision": self.revision,
                "rating": 5,
                "player_note": f"Answer {answer}\r\n clue\tfor later",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            normalized_note["entry"]["player_note"],
            "Answer [answer withheld] clue for later",
        )

        for invalid in (
            {"rating": True, "player_note": None},
            {"rating": 6, "player_note": None},
            {"rating": None, "player_note": "x" * 241},
            {"rating": None, "player_note": 1},
            {"rating": None, "player_note": "Unsafe\x01note"},
            {"rating": 4, "player_note": None, "revision": True},
        ):
            body = {
                "adventure_id": FIXTURE_ID,
                "revision": self.revision,
                "rating": 4,
                "player_note": None,
                **invalid,
            }
            with self.subTest(payload=invalid):
                error_status, _error = request(
                    base_url,
                    ingress_path,
                    "POST",
                    feedback_path,
                    body,
                )
                self.assertNotEqual(error_status, 200)

        status, missing_entry = request(
            base_url,
            ingress_path,
            "POST",
            feedback_path,
            {
                "adventure_id": "unknown-story",
                "revision": self.revision,
                "rating": 4,
                "player_note": None,
            },
        )
        self.assertEqual(status, 404, missing_entry)
        status, missing_revision = request(
            base_url,
            ingress_path,
            "POST",
            feedback_path,
            {
                "adventure_id": FIXTURE_ID,
                "revision": self.revision + 1,
                "rating": 4,
                "player_note": None,
            },
        )
        self.assertEqual(status, 404, missing_revision)

        _, brief_response = request(
            base_url,
            ingress_path,
            "GET",
            "/api/prepared-adventures/showrunner-brief",
        )
        self.assertIn("rating=5", brief_response["brief"])
        self.assertIn("[answer withheld]", brief_response["brief"])
        self.assertNotIn(answer, brief_response["brief"])

        self.store.delete_adventure(FIXTURE_ID, confirm=True)
        _, ledger_response = request(
            base_url,
            ingress_path,
            "GET",
            "/api/prepared-adventures/history-ledger",
        )
        persisted = next(
            entry for entry in ledger_response["entries"]
            if entry["adventure_id"] == FIXTURE_ID
        )
        self.assertEqual(persisted["rating"], 5)
        self.assertNotIn(answer, persisted["player_note"])
        self.assertIsNotNone(server.mobile_application)

    def test_studio_pack_ingress_includes_only_verified_enabled_recordings(self):
        server, base_url, ingress_path = self._start_mobile_ingress()
        valid_asset = {
            "id": "enabled-recording",
            "revision": 2,
            "display_name": "A quiet door knock",
            "category": "foley",
            "enabled": True,
            "technical_metadata": {
                "validation_status": "valid",
                "duration_seconds": 1.25,
            },
            "theme_scope": ["psychoville"],
            "role": "narrator",
            "phrase_slot": "opening",
            "character_id": "mara",
            "voice_id": "Orus",
            "binary_data": "must never be exported",
        }
        assets = [
            valid_asset,
            {
                **valid_asset,
                "id": "no-duration-recording",
                "theme_scope": ["gothic_haunted_mansion"],
                "role": "character",
                "phrase_slot": "farewell",
                "voice_id": "Orus",
                "technical_metadata": {"validation_status": "valid"},
            },
            {
                **valid_asset,
                "id": "disabled-recording",
                "enabled": False,
            },
            {
                **valid_asset,
                "id": "invalid-recording",
                "technical_metadata": {
                    "validation_status": "invalid",
                    "duration_seconds": 2,
                },
            },
            {
                **valid_asset,
                "id": "unavailable-recording",
            },
        ]

        def file_health(asset):
            return {
                "status": (
                    "missing"
                    if asset["id"] == "unavailable-recording"
                    else "available"
                ),
            }

        with (
            patch.object(server.library, "list_assets", return_value=assets),
            patch.object(
                server.library,
                "recording_file_health",
                side_effect=file_health,
            ),
        ):
            status, pack = self._request_mobile_ingress(
                base_url,
                ingress_path,
                "GET",
                "/api/production/studio-pack",
            )

        self.assertEqual(status, 200)
        self.assertEqual(pack["schema_version"], 1)
        self.assertEqual(pack["application_version"], "0.1.63")
        self.assertIsInstance(pack["generated_at"], str)
        self.assertIsInstance(pack["showrunner_brief"], str)
        self.assertIsInstance(pack["history_summary"], dict)
        self.assertEqual(
            pack["enabled_sound_archive"],
            [
                {
                    "asset_id": "enabled-recording",
                    "revision": 2,
                    "title": "A quiet door knock",
                    "category": "foley",
                    "duration_seconds": 1.25,
                    "validation_status": "valid",
                    "theme_scope": ["psychoville"],
                    "role": "narrator",
                    "phrase_slot": "opening",
                    "character_id": "mara",
                    "voice_id": "Orus",
                },
                {
                    "asset_id": "no-duration-recording",
                    "revision": 2,
                    "title": "A quiet door knock",
                    "category": "foley",
                    "duration_seconds": None,
                    "validation_status": "valid",
                    "theme_scope": ["gothic_haunted_mansion"],
                    "role": "character",
                    "phrase_slot": "farewell",
                    "character_id": "mara",
                    "voice_id": "Orus",
                },
            ],
        )
        self.assertIn(pack["showrunner_brief"], pack["studio_pack_text"])
        self.assertIn("A quiet door knock", pack["studio_pack_text"])
        self.assertIn("theme_scope=['psychoville']", pack["studio_pack_text"])
        self.assertIn("role=narrator", pack["studio_pack_text"])
        self.assertIn("phrase_slot=opening", pack["studio_pack_text"])
        self.assertIn("voice_id", json.dumps(pack["enabled_sound_archive"]))
        self.assertIn("duration unavailable", pack["studio_pack_text"])
        self.assertNotIn("Nones", pack["studio_pack_text"])
        self.assertNotIn("disabled-recording", json.dumps(pack))
        self.assertNotIn("invalid-recording", json.dumps(pack))
        self.assertNotIn("unavailable-recording", json.dumps(pack))
        self.assertNotIn("binary_data", json.dumps(pack))
        self.assertIsNotNone(server.mobile_application)

    def test_studio_pack_returns_503_when_mobile_application_is_unavailable(self):
        server, base_url, ingress_path = self._start_mobile_ingress()
        server.mobile_application = None

        status, response = self._request_mobile_ingress(
            base_url,
            ingress_path,
            "GET",
            "/api/production/studio-pack",
        )

        self.assertEqual(status, 503)
        self.assertEqual(response["code"], "studio_pack_unavailable")
