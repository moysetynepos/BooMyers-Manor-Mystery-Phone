import hashlib
import json
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from mystery_phone import engine, prepared_adventures
from mystery_phone.mobile_interface import BooMyersApplication
from mystery_phone.prepared_fixture import build_fixture_package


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

    def test_arming_is_automatically_revoked_after_revision_change_or_hash_failure(self):
        self.import_and_publish()
        self.store.mark_christmas_rehearsed("synthetic-special", 1)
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
        self.store.mark_christmas_rehearsed("synthetic-special", 2)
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
