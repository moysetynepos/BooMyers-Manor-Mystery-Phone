import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from mystery_phone import (
    audio_library,
    audio_management,
    creative_resources,
    engine,
    prepared_adventures,
)
from mystery_phone.mobile_interface import BooMyersApplication, MobileInterfaceError
from mystery_phone.prepared_fixture import FIXTURE_ID, build_fixture_package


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


class MobileGameplayIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.media = self.root / "media"
        self.output = self.media / "mobile-delivery.wav"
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
        self.store.import_packages([
            build_fixture_package(self.root / "fixture.zip")
        ])
        self.application = BooMyersApplication(engine)

    def test_mobile_actions_share_engine_and_preserve_duplicate_and_stale_guards(self):
        before = self.application.state()
        with self.assertRaisesRegex(ValueError, "changed before this action"):
            self.application.direct_dial({
                "code": "2701",
                "action_id": "0" * 32,
                "state_version": "0" * 32,
            })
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

    def test_reserved_keypad_codes_cannot_dispatch_controls_and_wrong_answers_cost_a_life(self):
        before = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "6" * 32,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        saved = self.application.engine.load_state()

        with self.assertRaises(MobileInterfaceError) as raised:
            self.application.act({
                "action": "answer",
                "action_id": "7" * 32,
                "state_version": started["state"]["state_version"],
                "answer": "0000",
            })
        self.assertEqual(raised.exception.code, "reserved_answer_code")
        self.assertEqual(self.application.engine.load_state(), saved)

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

    def test_theme_navigation_lists_all_active_themes_and_marks_empty_themes(self):
        catalog = self.application.catalog({"status": "all"})
        selectable = {
            theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if profile.get("selectable") is True
        }

        themes_by_id = {theme["id"]: theme for theme in catalog["themes"]}
        self.assertEqual(len(themes_by_id), 24)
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
        self.assertNotIn("inside_no_9", themes_by_id)
        empty_catalog = self.application.catalog({
            "status": "all",
            "theme": empty_themes[0]["id"],
        })
        self.assertEqual(empty_catalog["adventures"], [])
        self.assertEqual(empty_catalog["filters"]["theme"], empty_themes[0]["id"])

    def test_mobile_state_reports_physical_origination_as_unimplemented(self):
        state = self.application.state()

        self.assertFalse(state["physical_telephone"]["available"])
        self.assertIn(
            "Mobile-initiated physical delivery is not implemented",
            state["physical_telephone"]["reason"],
        )
        self.assertIn(
            "correlated channel",
            state["physical_telephone"]["reason"],
        )

    def test_safe_direct_dial_starts_pinned_fixture_once_without_provider_fallback(self):
        before = self.application.state()
        request = {
            "code": "2701",
            "action_id": "a" * 32,
            "state_version": before["state_version"],
        }

        result = self.application.direct_dial(request)

        self.assertEqual(result["status"], "completed")
        active = result["state"]["active_adventure"]
        self.assertEqual(active["adventure_id"], FIXTURE_ID)
        self.assertEqual(active["revision"], 1)
        self.assertEqual(active["lives_left"], 5)
        self.assertTrue(result["audio_url"].startswith("api/boomyers/audio/"))
        audio_token = result["audio_url"].rsplit("/", 1)[-1]
        self.assertIsNotNone(self.application.audio_for_token(audio_token))

        duplicate = self.application.direct_dial(request)
        self.assertEqual(duplicate["status"], "duplicate")
        self.assertEqual(
            duplicate["state"]["active_adventure"]["lives_left"], 5
        )
        with self.assertRaisesRegex(ValueError, "not available"):
            self.application.direct_dial({
                **request,
                "code": "9999",
                "action_id": "b" * 32,
                "state_version": duplicate["state"]["state_version"],
            })
        self.assertEqual(self.provider_calls, [])

    def test_physical_delivery_in_flight_blocks_mobile_resume_without_state_change(self):
        before = self.application.state()
        started = self.application.act({
            "action": "start",
            "action_id": "c" * 32,
            "state_version": before["state_version"],
            "adventure_id": FIXTURE_ID,
            "allow_replay": False,
        })
        paused = self.application.act({
            "action": "pause",
            "action_id": "d" * 32,
            "state_version": started["state"]["state_version"],
        })
        saved = self.application.engine.load_state()
        preserved = (
            saved["prepared_adventure_id"],
            saved["prepared_revision"],
            saved["current_stage"],
            saved["lives_left"],
        )
        state_with_delivery = {
            **saved,
            "pending_transition": {"job_id": "123456789012"},
        }

        class InFlightJournal:
            def get(self, job_id):
                if job_id != "123456789012":
                    raise AssertionError("Unexpected physical delivery identity.")
                return {"status": "queued"}

        self.application.delivery_journal = InFlightJournal()
        with patch.object(
            self.application.engine,
            "load_state",
            return_value=state_with_delivery,
        ):
            transport_state = self.application.state()
            self.assertEqual(
                transport_state["transport"], "physical_in_flight"
            )
            with self.assertRaises(MobileInterfaceError) as raised:
                self.application.act({
                    "action": "resume",
                    "action_id": "e" * 32,
                    "state_version": transport_state["state_version"],
                })
            self.assertEqual(
                raised.exception.code, "physical_delivery_in_flight"
            )
            self.assertEqual(
                (
                    state_with_delivery["prepared_adventure_id"],
                    state_with_delivery["prepared_revision"],
                    state_with_delivery["current_stage"],
                    state_with_delivery["lives_left"],
                ),
                preserved,
            )

        self.assertEqual(self.application.engine.load_state(), saved)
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
