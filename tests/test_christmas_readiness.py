import copy
import hashlib
import json
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from mystery_phone import audio_library, engine, prepared_adventures
from mystery_phone.batch_producer import BatchProducer
from mystery_phone.mobile_interface import BooMyersApplication, MobileInterfaceError
from mystery_phone.delivery import DeliveryJournal
from mystery_phone.prepared_fixture import (
    build_fixture_package,
    operator_soundcheck_wav,
)


def _read_package(path):
    with zipfile.ZipFile(path, "r") as archive:
        return {
            entry.filename: archive.read(entry)
            for entry in archive.infolist()
            if not entry.is_dir()
        }


def _write_package(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, content in sorted(files.items()):
            archive.writestr(name, content)
    return Path(path)


def _synthetic_special(path, *, adventure_id="synthetic-special", revision=1, needs_review=False):
    source = build_fixture_package(
        path,
        adventure_id=adventure_id,
        revision=revision,
        event_kind="special",
    )
    files = _read_package(source)
    adventure = json.loads(files["adventure.json"])
    adventure["metadata"]["theme_id"] = "save_santa"
    adventure["season"] = "synthetic Christmas test"
    files["adventure.json"] = json.dumps(
        adventure, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    if needs_review:
        files["sources/production-review-report.json"] = json.dumps({
            "schema_version": 1,
            "outcome": "needs_review",
            "activation_blocked": True,
            "quality_measurements": {},
        }, sort_keys=True).encode("utf-8")
    files["manifest.json"] = json.dumps({
        "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
        "files": {
            name: hashlib.sha256(content).hexdigest()
            for name, content in sorted(files.items())
            if name != "manifest.json"
        },
    }, sort_keys=True).encode("utf-8")
    return _write_package(path, files)


def _synthetic_long_special(
    path,
    *,
    adventure_id="synthetic-long-special",
    stage_count=6,
    original_master_count=None,
):
    source = _synthetic_special(path, adventure_id=adventure_id)
    files = _read_package(source)
    adventure = json.loads(files["adventure.json"])
    case = adventure["case"]
    original_stages = case["stages"]
    answers = (
        "2846", "7319", "1438", "2567", "3698",
        "4729", "5843", "6957", "8174", "9286",
    )
    stages = [copy.deepcopy(stage) for stage in original_stages]
    while len(stages) < stage_count:
        stage_number = len(stages) + 1
        stage = copy.deepcopy(original_stages[(stage_number - 1) % 2])
        previous_answer = stage["answer"]
        answer = answers[stage_number - 1]
        stage["stage"] = stage_number
        stage["answer"] = answer
        for field in ("caller_speech", "solvability_proof"):
            stage[field] = stage[field].replace(previous_answer, answer)
        stages.append(stage)
    for stage_number, stage in enumerate(stages, start=1):
        stage["puzzle_style"] = engine.PUZZLE_STYLES[
            (stage_number - 1) % len(engine.PUZZLE_STYLES)
        ]
    case["stages"] = stages

    events = prepared_adventures.required_playback_events(case)
    audio_source = files["audio/opening.wav"]
    for event_id in events:
        if event_id in adventure["playback_events"]:
            continue
        audio_name = f"audio/{event_id.replace(':', '-')}.wav"
        files[audio_name] = audio_source
        adventure["playback_events"][event_id] = {
            "file": audio_name,
            "content_refs": [],
        }

    master_count = (
        len(events)
        if original_master_count is None
        else original_master_count
    )
    masters = []
    for index in range(master_count):
        master_name = f"masters/track-{index + 1:03d}.wav"
        files[master_name] = audio_source
        masters.append(master_name)
    adventure["original_masters"] = masters
    files["adventure.json"] = json.dumps(
        adventure, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    files["manifest.json"] = json.dumps({
        "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
        "files": {
            name: hashlib.sha256(content).hexdigest()
            for name, content in sorted(files.items())
            if name != "manifest.json"
        },
    }, sort_keys=True).encode("utf-8")
    return _write_package(path, files)


class ChristmasReadinessTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        previous_readiness_options = engine.CHRISTMAS_READINESS_OPTIONS.copy()
        self.addCleanup(
            setattr,
            engine,
            "CHRISTMAS_READINESS_OPTIONS",
            previous_readiness_options,
        )
        self.root = Path(self.temporary_directory.name)
        for name, value in {
            "BASE_DIR": str(self.root),
            "STATE_FILE": str(self.root / "case_state.json"),
            "HISTORY_FILE": str(self.root / "case_history.json"),
            "MEDIA_DIR": str(self.root / "media"),
            "OUTPUT_WAV": str(self.root / "mobile-delivery.wav"),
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
                    f"Readiness or prepared rehearsal reached provider boundary {_name}."
                )

            patcher = patch.object(engine, name, side_effect=reject_provider)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures"
        )
        self.options = {
            "handset_safety_delay_seconds": 5,
            "physical_telephone_extension": "8000",
            "dashboard_telephone_delivery_enabled": True,
        }

    def package(self, *, revision=1, needs_review=False):
        return _synthetic_special(
            self.root / f"special-{revision}.zip",
            revision=revision,
            needs_review=needs_review,
        )

    def import_and_publish(self, *, revision=1):
        result = self.store.import_packages([self.package(revision=revision)])[0]
        self.assertEqual(result["import_operation_status"], "imported")
        return self.store.publish_christmas_special(
            "synthetic-special",
            revision,
            confirm=True,
            options=self.options,
        )

    def test_missing_store_inspection_fails_closed_without_creating_data(self):
        store = prepared_adventures.PreparedAdventureStore(
            self.root / "not-created"
        )
        readiness = store.inspect_christmas_readiness(options=self.options)

        self.assertFalse(readiness["ready"])
        self.assertFalse(readiness["armed"])
        self.assertTrue(all(value is False for value in readiness["checks"].values()))
        self.assertEqual(
            readiness["diagnostic_code"],
            "prepared_adventure_store_missing",
        )
        self.assertFalse(store.root.exists())

    def test_missing_package_and_invalid_safety_fail_closed(self):
        empty = self.store.inspect_christmas_readiness(options=self.options)
        self.assertFalse(empty["ready"])
        self.assertFalse(empty["armed"])
        self.assertTrue(all(value is False for value in empty["checks"].values()))

        self.store.import_packages([self.package()])[0]
        invalid = self.store.inspect_christmas_readiness(
            options={
                **self.options,
                "handset_safety_delay_seconds": 4,
                "dashboard_telephone_delivery_enabled": False,
            },
        )
        self.assertTrue(invalid["checks"]["package_present"])
        self.assertFalse(invalid["checks"]["transport_safety_ready"])
        self.assertFalse(invalid["ready"])

    def test_christmas_discovery_ignores_other_themes_and_prefers_revision_safely(self):
        non_christmas = {
            "event_kind": "special",
            "season": "Christmas test content",
            "metadata": {"theme_id": "village_that_vanished"},
        }
        retired = {
            "event_kind": "special",
            "metadata": {"theme_id": "christmas_murder_mystery"},
        }
        self.assertFalse(
            prepared_adventures._is_christmas_special(
                non_christmas,
                {"event_kind": "special", "theme_id": "village_that_vanished"},
            )
        )
        self.assertFalse(
            prepared_adventures._is_christmas_special(
                retired,
                {
                    "event_kind": "special",
                    "theme_id": "christmas_murder_mystery",
                },
            )
        )
        self.assertTrue(
            prepared_adventures._is_christmas_special(
                {
                    "event_kind": "special",
                    "metadata": {"theme_id": "christmas_ghost_story"},
                },
                {
                    "event_kind": "special",
                    "theme_id": "christmas_ghost_story",
                },
            )
        )
        self.assertTrue(
            prepared_adventures._is_christmas_theme({
                "theme_id": "christmas_murder_mystery",
            })
        )

        candidates = [
            {
                "adventure_id": "save-santa-special",
                "revision": 1,
                "publication_status": "awaiting_explicit_publication",
                "validation_status": "ready",
                "imported_at": "2026-01-01T00:00:00Z",
                "enabled": False,
                "active": False,
            },
            {
                "adventure_id": "save-santa-special",
                "revision": 2,
                "publication_status": "awaiting_explicit_publication",
                "validation_status": "ready",
                "imported_at": "2026-01-02T00:00:00Z",
                "enabled": False,
                "active": False,
            },
        ]
        self.assertEqual(
            self.store._christmas_target(candidates)["revision"],
            2,
        )
        candidates[0]["imported_at"] = "2026-01-03T00:00:00Z"
        self.assertEqual(
            self.store._christmas_target(candidates)["revision"],
            1,
        )
        candidates[0]["imported_at"] = "2026-01-01T00:00:00Z"
        candidates[0]["publication_status"] = "published"
        candidates[0]["active"] = True
        self.assertEqual(
            self.store._christmas_target(candidates)["revision"],
            1,
        )
        self.assertEqual(
            self.store._christmas_target(
                candidates,
                control_state={
                    "armed_adventure_id": "save-santa-special",
                    "armed_revision": 2,
                },
            )["revision"],
            2,
        )

    def test_mobile_transport_readiness_is_independent_of_telephone_origination(self):
        self.store.import_packages([self.package()])[0]
        mobile = self.store.inspect_christmas_readiness(
            "synthetic-special",
            1,
            options={
                **self.options,
                "dashboard_telephone_delivery_enabled": False,
                "physical_telephone_extension": "",
            },
            transport="home_assistant",
            mobile_transport_ready=True,
        )
        self.assertTrue(mobile["checks"]["transport_safety_ready"])

        telephone_options = {
            **self.options,
            "dashboard_telephone_delivery_enabled": False,
        }
        telephone = self.store.inspect_christmas_readiness(
            "synthetic-special",
            1,
            options=telephone_options,
            transport="physical_telephone",
            mobile_transport_ready=True,
        )
        self.assertFalse(telephone["checks"]["transport_safety_ready"])

        linphone = self.store.inspect_christmas_readiness(
            "synthetic-special",
            1,
            options={
                **self.options,
                "linphone_extension": "",
            },
            transport="linphone",
        )
        self.assertFalse(linphone["checks"]["transport_safety_ready"])
        linphone_ready = self.store.inspect_christmas_readiness(
            "synthetic-special",
            1,
            options={
                **self.options,
                "linphone_extension": "8002",
            },
            transport="linphone",
        )
        self.assertTrue(linphone_ready["checks"]["transport_safety_ready"])

        blocked_mobile = self.store.inspect_christmas_readiness(
            "synthetic-special",
            1,
            options={
                **self.options,
                "dashboard_telephone_delivery_enabled": False,
                "silent_test_mode": True,
            },
            transport="home_assistant",
            mobile_transport_ready=True,
        )
        self.assertFalse(blocked_mobile["checks"]["transport_safety_ready"])
        scheduled_mobile = self.store.inspect_christmas_readiness(
            "synthetic-special",
            1,
            options={
                **self.options,
                "dashboard_telephone_delivery_enabled": False,
                "scheduled_christmas_delivery_enabled": True,
            },
            transport="home_assistant",
            mobile_transport_ready=True,
        )
        self.assertFalse(scheduled_mobile["checks"]["transport_safety_ready"])
        self.assertFalse(
            prepared_adventures.CHRISTMAS_SCHEDULED_DELIVERY_ENABLED
        )
        active_mobile = self.store.inspect_christmas_readiness(
            "synthetic-special",
            1,
            options={
                **self.options,
                "dashboard_telephone_delivery_enabled": False,
            },
            gameplay_state={
                "prepared_adventure_id": "another-adventure",
                "terminal_outcome": None,
            },
            transport="home_assistant",
            mobile_transport_ready=True,
        )
        self.assertFalse(active_mobile["checks"]["transport_safety_ready"])

    def test_package_hash_audio_review_and_publication_checks_are_individual(self):
        self.store.import_packages([self.package()])[0]
        readiness = self.store.inspect_christmas_readiness(options=self.options)
        self.assertEqual(
            set(readiness["checks"]),
            set(prepared_adventures.CHRISTMAS_CHECK_IDS),
        )
        self.assertTrue(readiness["checks"]["package_present"])
        self.assertTrue(readiness["checks"]["integrity_valid"])
        self.assertTrue(readiness["checks"]["audio_ready"])
        self.assertTrue(readiness["checks"]["reviews_approved"])
        self.assertFalse(readiness["checks"]["published_enabled"])
        self.assertEqual(readiness["event_count"], 27)
        self.assertEqual(readiness["needs_review_count"], 0)

        source = self.package(revision=2, needs_review=True)
        self.store.import_packages([source])
        review_pending = self.store.inspect_christmas_readiness(
            "synthetic-special", 2, options=self.options
        )
        self.assertFalse(review_pending["checks"]["package_present"])
        self.assertFalse(review_pending["checks"]["audio_ready"])
        self.assertEqual(review_pending["needs_review_count"], 1)
        with self.assertRaisesRegex(
            prepared_adventures.PreparedAdventureError,
            "not passed validation",
        ):
            self.store.publish_christmas_special(
                "synthetic-special",
                2,
                confirm=True,
                options=self.options,
            )

    def test_six_stage_special_import_soundcheck_and_arming_with_mobile_only(self):
        tutorial_id = "operator-welcome-tutorial"
        tutorial_source = build_fixture_package(
            self.root / "tutorial-special.zip",
            adventure_id=tutorial_id,
            event_kind="special",
        )
        tutorial_import = self.store.import_packages([tutorial_source])[0]
        self.assertEqual(tutorial_import["import_operation_status"], "imported")
        self.store.publish_special(tutorial_id, 1, confirm=True)
        self.store.activate_special(tutorial_id, 1, confirm=True)

        package = _synthetic_long_special(
            self.root / "special-six-stage.zip",
        )
        with zipfile.ZipFile(package) as archive:
            package_adventure = json.loads(archive.read("adventure.json"))
        self.assertEqual(len(package_adventure["playback_events"]), 67)
        self.assertEqual(len(package_adventure["original_masters"]), 67)
        library = audio_library.AudioLibrary(
            self.root / "audio_library",
            seed=False,
        )
        producer = BatchProducer(
            library,
            self.root / "batch",
            store=self.store,
        )
        job_id = "7" * 32
        saved_package = producer.packages_root / f"{job_id}.zip"
        saved_package.write_bytes(package.read_bytes())
        producer._save_job({
            "job_id": job_id,
            "status": "needs_review",
            "stage": "review",
            "completed_items": 67,
            "total_items": 67,
            "updated_at": 1.0,
            "paths": {"import_status": "needs_review"},
            "package_available": True,
            "import_summary": "Awaiting package import.",
        })

        imported = producer.import_saved_package(job_id)

        self.assertEqual(imported["status"], "completed")
        self.assertEqual(imported["paths"]["import_status"], "ready")
        record = self.store._read_registry()["adventures"][
            "synthetic-long-special"
        ]
        self.assertEqual(
            record["revisions"]["1"]["publication_status"],
            "awaiting_explicit_publication",
        )
        self.assertFalse(record["enabled"])

        options = {
            **self.options,
            "dashboard_telephone_delivery_enabled": False,
        }
        journal = DeliveryJournal(self.root / "delivery_attempts.json")
        application = BooMyersApplication(
            engine,
            journal,
            options=options,
        )
        dashboard_readiness = application.state()["christmas_readiness"]
        readiness = application.christmas_readiness()
        self.assertEqual(
            (dashboard_readiness["adventure_id"], dashboard_readiness["revision"]),
            ("synthetic-long-special", 1),
        )
        self.assertEqual(readiness, dashboard_readiness)
        for check in (
            "package_present",
            "integrity_valid",
            "audio_ready",
            "reviews_approved",
        ):
            self.assertTrue(readiness["checks"][check], check)
        self.assertFalse(readiness["checks"]["published_enabled"])
        self.assertFalse(readiness["checks"]["rehearsal_complete"])
        self.assertEqual(readiness["event_count"], 67)
        self.assertNotIn("case", readiness)
        self.assertIsNone(
            self.store.select(adventure_id="synthetic-long-special")
        )
        self.assertIsNone(self.store.select(random_surprise=True))
        self.assertEqual(application.catalog()["adventures"], [])
        self.assertEqual(
            {
                item["adventure_id"]
                for item in application.special_dispatch_adventures()
            },
            {tutorial_id},
        )
        self.assertEqual(
            {
                item["adventure_id"]
                for item in self.store.special_event_packages()
            },
            {tutorial_id},
        )
        self.assertEqual(
            {
                item["adventure_id"]
                for item in application.special_dispatch_adventures()
            },
            {tutorial_id},
        )
        published = application.publish_christmas_special({
            "adventure_id": readiness["adventure_id"],
            "revision": readiness["revision"],
            "confirm": True,
            "transport": "home_assistant",
        })
        self.assertEqual(published["status"], "published")
        self.assertTrue(
            published["readiness"]["checks"]["published_enabled"]
        )

        state = engine.load_state()
        request = {
            "action_id": "a" * 32,
            "state_version": application._state_version(state),
            "adventure_id": readiness["adventure_id"],
            "revision": readiness["revision"],
            "transport": "home_assistant",
        }
        started = application.start_christmas_soundcheck(request)
        audio_token = started["audio_url"].rsplit("/", 1)[-1]
        audio_path = Path(application._audio_tokens[audio_token]["path"])
        self.assertEqual(audio_path.read_bytes(), operator_soundcheck_wav(8000))
        attempt = journal.get(started["soundcheck_id"])
        journal.record_event(
            attempt["job_id"],
            attempt["attempt_id"],
            attempt["transition_id"],
            "playback_started",
        )
        completed, changed = journal.record_event(
            attempt["job_id"],
            attempt["attempt_id"],
            attempt["transition_id"],
            "playback_completed",
        )
        self.assertTrue(changed)
        application.record_christmas_soundcheck_delivery_outcome(completed)

        readiness = application.christmas_readiness()
        self.assertEqual(readiness["event_count"], 67)
        self.assertTrue(readiness["checks"]["audio_ready"])
        self.assertTrue(readiness["checks"]["rehearsal_complete"])
        armed = application.arm_christmas({
            "adventure_id": readiness["adventure_id"],
            "revision": readiness["revision"],
            "confirm": True,
            "transport": "home_assistant",
        })
        self.assertEqual(armed["status"], "armed")
        self.assertTrue(armed["readiness"]["armed"])
        self.assertEqual(
            {
                item["adventure_id"]
                for item in application.special_dispatch_adventures()
            },
            {tutorial_id, "synthetic-long-special"},
        )
        self.assertEqual(
            {
                item["adventure_id"]
                for item in self.store.special_event_packages()
            },
            {tutorial_id},
        )

        dispatched = engine.start_prepared_special_adventure(
            "synthetic-long-special",
            1,
            output_wav=str(self.root / "special-dispatch.wav"),
            action_id="b" * 32,
        )
        self.assertTrue(dispatched)
        active = engine.load_state()
        self.assertEqual(
            active["prepared_adventure_id"],
            "synthetic-long-special",
        )
        self.assertEqual(active["prepared_revision"], 1)
        self.assertEqual(len(active["case"]["stages"]), 6)
        self.assertEqual(options["dashboard_telephone_delivery_enabled"], False)
        self.assertEqual(self.provider_calls, [])

    def test_ten_stage_107_event_special_package_imports_within_archive_limits(self):
        package = _synthetic_long_special(
            self.root / "special-ten-stage.zip",
            adventure_id="synthetic-ten-stage",
            stage_count=10,
        )

        imported = self.store.import_packages([package])[0]

        self.assertEqual(imported["import_operation_status"], "imported")
        self.assertEqual(imported["validation_status"], "ready")
        self.assertEqual(
            imported["publication_status"],
            "awaiting_explicit_publication",
        )
        self.assertEqual(imported["playback_readiness"], "ready")
        with zipfile.ZipFile(package) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            adventure = json.loads(archive.read("adventure.json"))
            self.assertEqual(len(archive.namelist()), 216)
        self.assertEqual(len(adventure["playback_events"]), 107)
        self.assertEqual(len(adventure["original_masters"]), 107)
        self.assertEqual(len(manifest["files"]), 215)

    def test_original_masters_above_128_fail_closed(self):
        package = _synthetic_long_special(
            self.root / "special-too-many-masters.zip",
            original_master_count=129,
        )

        failed = self.store.import_packages([package])[0]

        self.assertEqual(failed["import_operation_status"], "failed")
        self.assertEqual(
            failed["failed_condition"]["code"],
            "original_masters_invalid",
        )
        self.assertEqual(failed["failed_condition"]["field"], "original_masters")
        self.assertEqual(
            failed["failed_condition"]["expected"],
            "at most 128 package-relative master paths",
        )
        schema = json.loads(
            (
                Path(__file__).parents[1]
                / "schemas"
                / "prepared-adventure-v1.schema.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            schema["properties"]["original_masters"]["maxItems"],
            128,
        )

    def test_explicit_publication_requires_confirmation_and_enables_exact_revision(self):
        self.store.import_packages([self.package()])
        with self.assertRaisesRegex(
            prepared_adventures.PreparedAdventureError,
            "explicit confirmation",
        ):
            self.store.publish_christmas_special(
                "synthetic-special", 1, options=self.options
            )

        published = BooMyersApplication(
            engine,
            options=self.options,
        ).publish_christmas_special(
            {
                "adventure_id": "synthetic-special",
                "revision": 1,
                "confirm": True,
            }
        )
        self.assertEqual(published["status"], "published")
        self.assertTrue(
            published["readiness"]["checks"]["published_enabled"]
        )
        report = (self.root / "boomyers-support-report.txt").read_text(
            encoding="utf-8"
        )
        self.assertIn("Christmas Eve readiness booleans:", report)
        self.assertNotIn("synthetic Christmas test", report)
        self.assertNotIn("case.stages", report)
        readiness = self.store.inspect_christmas_readiness(options=self.options)
        self.assertTrue(readiness["checks"]["published_enabled"])
        self.assertFalse(readiness["checks"]["rehearsal_complete"])

    def test_rehearsal_completion_is_required_before_arm_and_schedule(self):
        state_file = self.root / "case_state.json"
        output_file = self.root / "rehearsal.wav"
        patches = (
            patch.object(engine, "BASE_DIR", str(self.root)),
            patch.object(engine, "STATE_FILE", str(state_file)),
            patch.object(engine, "MEDIA_DIR", str(self.root / "media")),
            patch.object(engine, "OUTPUT_WAV", str(output_file)),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.store = engine._prepared_store()
        self.store.import_packages([self.package()])
        engine.configure_christmas_readiness(self.options)
        with self.assertRaisesRegex(
            prepared_adventures.PreparedAdventureError,
            "not published",
        ):
            engine.start_private_christmas_rehearsal(
                "synthetic-special", 1, output_wav=str(output_file)
            )
        self.store.publish_christmas_special(
            "synthetic-special",
            1,
            confirm=True,
            options=self.options,
        )

        self.assertTrue(engine.start_private_christmas_rehearsal(
            "synthetic-special",
            1,
            output_wav=str(output_file),
            action_id="a" * 32,
        ))
        state = engine.load_state()
        self.assertTrue(state["private_rehearsal"])
        self.assertEqual(state["prepared_revision"], 1)
        with self.assertRaisesRegex(
            prepared_adventures.PreparedAdventureError,
            "not ready to arm",
        ):
            self.store.arm_christmas(
                "synthetic-special",
                1,
                confirm=True,
                options=self.options,
                gameplay_state=state,
            )

        while engine.load_state().get("terminal_outcome") not in {"success", "failure"}:
            state = engine.load_state()
            stage = state["case"]["stages"][state["current_stage"]]
            engine.handle_dial(stage["answer"], str(output_file))

        completed = engine.load_state()
        self.assertEqual(completed["terminal_outcome"], "success")
        self.assertTrue(
            engine.inspect_christmas_readiness(
                "synthetic-special",
                1,
                options=self.options,
                gameplay_state=completed,
            )["checks"]["rehearsal_complete"]
        )
        readiness = self.store.arm_christmas(
            "synthetic-special",
            1,
            confirm=True,
            options=self.options,
            gameplay_state=completed,
        )
        self.assertTrue(readiness["armed"])
        restarted_store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures"
        )
        self.assertTrue(
            restarted_store.inspect_christmas_readiness(
                options=self.options,
                gameplay_state=completed,
            )["armed"]
        )
        london = ZoneInfo("Europe/London")
        for game_status in ("active", "paused"):
            ordinary_game = {
                **completed,
                "terminal_outcome": None,
                "active": game_status == "active",
                "paused": game_status == "paused",
                "private_rehearsal": False,
            }
            temporarily_blocked = self.store.inspect_christmas_readiness(
                "synthetic-special",
                1,
                options=self.options,
                gameplay_state=ordinary_game,
            )
            self.assertFalse(temporarily_blocked["ready"])
            self.assertFalse(
                temporarily_blocked["checks"]["transport_safety_ready"]
            )
            self.assertTrue(
                temporarily_blocked["packages"][0]["armed"],
                temporarily_blocked,
            )
            with self.assertRaisesRegex(
                prepared_adventures.PreparedAdventureError,
                "not ready to arm",
            ):
                self.store.arm_christmas(
                    "synthetic-special",
                    1,
                    confirm=True,
                    options=self.options,
                    gameplay_state=ordinary_game,
                )
            with patch.object(engine, "load_state", return_value=ordinary_game):
                self.assertFalse(engine.christmas_schedule_authorized(
                    datetime(2026, 12, 24, 20, 30, tzinfo=london),
                    options=self.options,
                ))
            after_blocked_attempts = self.store.inspect_christmas_readiness(
                "synthetic-special",
                1,
                options=self.options,
                gameplay_state=ordinary_game,
            )
            self.assertTrue(after_blocked_attempts["packages"][0]["armed"])

        restored = self.store.inspect_christmas_readiness(
            "synthetic-special",
            1,
            options=self.options,
            gameplay_state=completed,
        )
        self.assertTrue(restored["ready"])
        self.assertTrue(restored["armed"])
        self.assertTrue(engine.christmas_schedule_authorized(
            datetime(2026, 12, 24, 20, 59, tzinfo=london),
            options=self.options,
        ))
        self.assertFalse(engine.christmas_schedule_authorized(
            datetime(2026, 12, 24, 19, 59, tzinfo=london),
            options=self.options,
        ))
        self.assertFalse(engine.christmas_schedule_authorized(
            datetime(2026, 12, 24, 21, 0, tzinfo=london),
            options=self.options,
        ))
        self.assertFalse(engine.christmas_schedule_authorized(
            datetime(2026, 12, 23, 20, 30, tzinfo=london),
            options=self.options,
        ))
        before_scheduled_attempt = engine.load_state()
        with self.assertRaisesRegex(
            prepared_adventures.PreparedAdventureError,
            "disabled in this release",
        ):
            engine.start_scheduled_christmas(
                str(output_file),
                now=datetime(2026, 12, 24, 20, 30, tzinfo=london),
                options=self.options,
            )
        self.assertEqual(engine.load_state(), before_scheduled_attempt)
        self.assertEqual(self.provider_calls, [])

        self.store.disarm_christmas()
        self.assertFalse(
            self.store.inspect_christmas_readiness(
                options=self.options
            )["armed"]
        )

    def test_spoiler_free_soundcheck_completes_readiness_without_reading_package_files(self):
        self.import_and_publish()
        journal = DeliveryJournal(self.root / "delivery_attempts.json")
        application = BooMyersApplication(
            engine,
            journal,
            options=self.options,
        )
        state = engine.load_state()
        revision_directory = self.store._revision_directory(
            "synthetic-special", 1
        )
        request = {
            "action_id": "a" * 32,
            "state_version": application._state_version(state),
            "adventure_id": "synthetic-special",
            "revision": 1,
            "transport": "home_assistant",
        }
        application.options["silent_test_mode"] = True
        with self.assertRaises(MobileInterfaceError) as suppressed:
            application.start_christmas_soundcheck(request)
        self.assertEqual(suppressed.exception.code, "silent_test_mode_active")
        self.assertEqual(journal.all_attempts(), [])
        application.options["silent_test_mode"] = False

        original_read_bytes = Path.read_bytes
        original_read_text = Path.read_text
        original_open = Path.open

        def guard_package_access(method):
            def guarded(path, *args, **kwargs):
                if path == revision_directory or revision_directory in path.parents:
                    raise AssertionError(
                        f"Soundcheck accessed a Christmas package file: {path}"
                    )
                return method(path, *args, **kwargs)
            return guarded

        with (
            patch.object(Path, "read_bytes", guard_package_access(original_read_bytes)),
            patch.object(Path, "read_text", guard_package_access(original_read_text)),
            patch.object(Path, "open", guard_package_access(original_open)),
        ):
            started = application.start_christmas_soundcheck(request)
            audio_token = started["audio_url"].rsplit("/", 1)[-1]
            audio_path = Path(application._audio_tokens[audio_token]["path"])
            self.assertEqual(audio_path.read_bytes(), operator_soundcheck_wav(8000))
            attempt = journal.get(started["soundcheck_id"])
            journal.record_event(
                attempt["job_id"],
                attempt["attempt_id"],
                attempt["transition_id"],
                "playback_started",
            )
            completed, changed = journal.record_event(
                attempt["job_id"],
                attempt["attempt_id"],
                attempt["transition_id"],
                "playback_completed",
            )
            self.assertTrue(changed)
            application.record_christmas_soundcheck_delivery_outcome(completed)

        readiness = self.store.inspect_christmas_readiness(
            "synthetic-special", 1, options=self.options
        )
        self.assertTrue(readiness["checks"]["rehearsal_complete"])
        self.assertFalse(readiness["armed"])
        armed = self.store.arm_christmas(
            "synthetic-special",
            1,
            confirm=True,
            options=self.options,
        )
        self.assertTrue(armed["armed"])
        self.assertEqual(self.provider_calls, [])
        report = (self.root / "christmas-soundcheck-report.txt").read_text(
            encoding="utf-8"
        )
        self.assertIn("Status: completed", report)
        self.assertIn(
            "Christmas package story text/audio accessed by this operation: no",
            report,
        )
        self.assertNotIn("synthetic Christmas test", report)
        self.assertNotIn("case.stages", report)

    def test_uncertain_telephone_soundcheck_handoff_is_not_rewritten_as_preparation_failure(self):
        self.import_and_publish()
        journal = DeliveryJournal(self.root / "telephone-delivery.json")
        dispatched = []

        def uncertain_handoff(attempt):
            dispatched.append(attempt)
            raise TimeoutError("simulated handoff timeout")

        application = BooMyersApplication(
            engine,
            journal,
            options=self.options,
            delivery_dispatcher=uncertain_handoff,
        )
        state = engine.load_state()
        with self.assertRaises(MobileInterfaceError) as uncertain:
            application.start_christmas_soundcheck({
                "action_id": "b" * 32,
                "state_version": application._state_version(state),
                "adventure_id": "synthetic-special",
                "revision": 1,
                "transport": "physical_telephone",
            })

        self.assertEqual(uncertain.exception.code, "soundcheck_dispatch_uncertain")
        self.assertEqual(len(dispatched), 1)
        self.assertEqual(dispatched[0]["destination_extension"], "8000")
        self.assertTrue(dispatched[0]["audio_prepared"])
        attempt = journal.get(dispatched[0]["job_id"])
        self.assertEqual(attempt["status"], "ready_webhook_dispatching")
        self.assertNotEqual(attempt["status"], "audio_preparation_failed")
        status = application.delivery_status({
            "delivery_id": attempt["job_id"],
            "attempt_id": attempt["attempt_id"],
        })
        self.assertTrue(status["soundcheck"])
        self.assertEqual(
            status["delivery"]["status"],
            "ready_webhook_dispatching",
        )
        self.assertEqual(
            journal.get(attempt["job_id"])["status"],
            "ready_webhook_dispatching",
        )
        report = (self.root / "christmas-soundcheck-report.txt").read_text(
            encoding="utf-8"
        )
        self.assertIn("Status: uncertain", report)
        self.assertEqual(self.provider_calls, [])

    def test_arming_is_automatically_revoked_after_revision_change_or_hash_failure(self):
        self.import_and_publish()
        identity = self.store.christmas_soundcheck_identity(
            "synthetic-special", 1
        )
        self.store.mark_christmas_soundcheck_complete(
            "synthetic-special", 1, identity["content_sha256"]
        )
        armed = self.store.arm_christmas(
            "synthetic-special",
            1,
            confirm=True,
            options=self.options,
        )
        self.assertTrue(armed["armed"])

        self.store.import_packages([self.package(revision=2)])
        after_revision = self.store.inspect_christmas_readiness(
            "synthetic-special", 1, options=self.options
        )
        self.assertFalse(after_revision["armed"])

        self.store.publish_christmas_special(
            "synthetic-special",
            2,
            confirm=True,
            options=self.options,
        )
        identity = self.store.christmas_soundcheck_identity(
            "synthetic-special", 2
        )
        self.store.mark_christmas_soundcheck_complete(
            "synthetic-special", 2, identity["content_sha256"]
        )
        self.store.arm_christmas(
            "synthetic-special",
            2,
            confirm=True,
            options=self.options,
        )
        registry = self.store._read_registry()
        registry["adventures"]["synthetic-special"]["enabled"] = False
        registry["adventures"]["synthetic-special"]["revisions"]["2"][
            "enabled"
        ] = False
        self.store._write_registry(registry)
        disabled = self.store.inspect_christmas_readiness(options=self.options)
        self.assertFalse(disabled["checks"]["published_enabled"])
        self.assertFalse(disabled["armed"])

        self.store.publish_christmas_special(
            "synthetic-special",
            2,
            confirm=True,
            options=self.options,
        )
        self.store.arm_christmas(
            "synthetic-special",
            2,
            confirm=True,
            options=self.options,
        )
        revision_root = self.store._revision_directory("synthetic-special", 2)
        wav_path = next((revision_root / "audio").glob("*.wav"))
        wav_path.write_bytes(wav_path.read_bytes() + b"tampered")
        integrity_failure = self.store.inspect_christmas_readiness(
            options=self.options
        )
        self.assertFalse(integrity_failure["checks"]["integrity_valid"])
        self.assertFalse(integrity_failure["checks"]["rehearsal_complete"])
        self.assertFalse(integrity_failure["armed"])

    def test_same_reviewer_and_active_game_cannot_satisfy_readiness(self):
        package = self.package()
        files = _read_package(package)
        adventure = json.loads(files["adventure.json"])
        adventure["reviews"]["puzzle"]["reviewer_id"] = (
            adventure["reviews"]["editorial"]["reviewer_id"]
        )
        files["adventure.json"] = json.dumps(
            adventure, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        files["manifest.json"] = json.dumps({
            "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
            "files": {
                name: hashlib.sha256(content).hexdigest()
                for name, content in sorted(files.items())
                if name != "manifest.json"
            },
        }, sort_keys=True).encode("utf-8")
        invalid_path = _write_package(self.root / "same-reviewer.zip", files)
        result = self.store.import_packages([invalid_path])[0]
        self.assertEqual(
            result["failed_condition"]["code"],
            "reviews_not_independent",
        )
        self.store.import_packages([self.package(revision=2)])
        readiness = self.store.inspect_christmas_readiness(
            "synthetic-special",
            2,
            options=self.options,
            gameplay_state={"active": True, "terminal_outcome": None},
        )
        self.assertFalse(readiness["checks"]["transport_safety_ready"])


if __name__ == "__main__":
    unittest.main()
