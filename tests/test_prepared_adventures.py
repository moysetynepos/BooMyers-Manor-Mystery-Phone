import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
import warnings
import wave
import zipfile
from unittest.mock import patch

from mystery_phone import engine, prepared_adventures
from mystery_phone import server
from mystery_phone.prepared_fixture import (
    FIXTURE_ID,
    build_fixture_package,
)


def _read_package_files(path):
    with zipfile.ZipFile(path, "r") as archive:
        return {
            entry.filename: archive.read(entry)
            for entry in archive.infolist()
            if not entry.is_dir()
        }


def _write_package(path, files, extra_entries=()):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o100600 << 16
            archive.writestr(info, content)
        for name, content in extra_entries:
            archive.writestr(name, content)
    return Path(path)


def _read_wav(path):
    with wave.open(str(path), "rb") as audio:
        channels = audio.getnchannels()
        sample_width = audio.getsampwidth()
        sample_rate = audio.getframerate()
        frame_count = audio.getnframes()
        pcm = audio.readframes(frame_count)
    return channels, sample_width, sample_rate, frame_count, pcm


def _rewrite_adventure(source, destination, change):
    files = _read_package_files(source)
    adventure = json.loads(files["adventure.json"])
    change(adventure)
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
    return _write_package(destination, files)


class PreparedAdventurePackageTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "store"
        )

    def package(self, name="fixture.zip", **options):
        return build_fixture_package(self.root / name, **options)

    @staticmethod
    def failure_code(result):
        condition = result.get("failed_condition")
        return condition.get("code") if isinstance(condition, dict) else None

    def test_import_batch_isolates_valid_and_invalid_packages(self):
        valid = self.package("valid.zip")
        invalid = self.package("invalid.zip", missing_event="stage:2")

        valid_result, invalid_result = self.store.import_packages(
            [valid, invalid]
        )

        self.assertEqual(valid_result["import_operation_status"], "imported")
        self.assertEqual(valid_result["playback_readiness"], "ready")
        self.assertEqual(invalid_result["import_operation_status"], "failed")
        self.assertEqual(
            self.failure_code(invalid_result), "playback_event_missing"
        )
        self.assertIsNotNone(self.store.select(adventure_id=FIXTURE_ID))

    def test_incomplete_written_only_source_is_unavailable(self):
        package = self.package("written-only.zip", written_only=True)

        result = self.store.import_packages([package])[0]

        self.assertEqual(result["import_operation_status"], "incomplete")
        self.assertEqual(result["validation_status"], "incomplete")
        self.assertEqual(result["publication_status"], "not_published")
        self.assertEqual(result["playback_readiness"], "not_ready")
        self.assertIsNone(self.store.select(adventure_id=FIXTURE_ID))

    def test_invalid_audio_puzzle_review_and_reserved_answer_are_rejected(self):
        variants = (
            ("missing-event.zip", {"missing_event": "stage:2"},
             "playback_event_missing"),
            ("corrupt-audio.zip", {"corrupt_event": "opening"},
             "playback_audio_format_invalid"),
            ("wrong-format.zip", {"wrong_format_event": "opening"},
             "playback_audio_format_invalid"),
            ("reserved-answer.zip", {"reserved_answer": True},
             "reserved_answer_collision"),
            ("missing-review.zip", {"missing_review": True},
             "review_requirement_missing"),
        )
        for name, options, expected in variants:
            with self.subTest(package=name):
                result = self.store.import_packages(
                    [self.package(name, **options)]
                )[0]
                self.assertEqual(self.failure_code(result), expected)
                self.assertEqual(result["publication_status"], "not_published")

        malformed = self.package("malformed-case-source.zip")
        malformed = _rewrite_adventure(
            malformed,
            self.root / "malformed-case.zip",
            lambda adventure: adventure["case"]["stages"][0].update(
                answer="not-four-digits"
            ),
        )
        result = self.store.import_packages([malformed])[0]
        self.assertEqual(
            self.failure_code(result), "invalid_puzzle_structure"
        )

    def test_long_prepared_stage_dialogue_is_structurally_validated(self):
        source = self.package(
            "long-dialogue-source.zip",
            adventure_id="long-dialogue-valid",
        )
        long_dialogue = "A complete, reviewed radio-drama line. " * 180
        package = _rewrite_adventure(
            source,
            self.root / "long-dialogue.zip",
            lambda adventure: adventure["case"]["stages"][0].update(
                caller_speech=long_dialogue
            ),
        )

        result = self.store.import_packages([package])[0]

        self.assertEqual(result["validation_status"], "ready")
        self.assertEqual(result["import_operation_status"], "imported")
        schema = json.loads(
            (
                Path(__file__).parents[1]
                / "schemas"
                / "prepared-adventure-v1.schema.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            schema["$defs"]["stage"]["properties"]["caller_speech"]["maxLength"],
            engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS,
        )

        invalid_source = self.package(
            "overlong-dialogue-source.zip",
            adventure_id="long-dialogue-invalid",
        )
        overlong_package = _rewrite_adventure(
            invalid_source,
            self.root / "overlong-dialogue.zip",
            lambda adventure: adventure["case"]["stages"][0].update(
                caller_speech="x" * (
                    engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS + 1
                )
            ),
        )
        failed = self.store.import_packages([overlong_package])[0]
        condition = failed["failed_condition"]
        self.assertEqual(condition["field"], "case.stages[0].caller_speech")
        self.assertEqual(condition["stage"], "case_validation")
        self.assertIn("exceeding the 16000-character limit", condition["reason"])
        self.assertEqual(condition["actual"], "16001 characters")
        self.assertIn("create a fresh network-free plan", failed["next_action"])
        self.assertNotIn("download", failed["next_action"].lower())

    def test_prepared_voice_directions_accept_2000_and_reject_2001_characters(self):
        direction_prefix = (
            "Voice Profile:\n"
            "A strongly regional voice with a distinct local cadence.\n"
            "Delivery & Pacing:\n"
            "Keep the vowels open and let the final phrase fall naturally.\n"
            "Vocal Texture:\n"
        )
        direction = direction_prefix + "x" * (2000 - len(direction_prefix))
        self.assertEqual(len(direction), 2000)

        valid_source = self.package(
            "voice-direction-valid-source.zip",
            adventure_id="voice-direction-valid",
        )
        valid_package = _rewrite_adventure(
            valid_source,
            self.root / "voice-direction-valid.zip",
            lambda adventure: (
                next(
                    character
                    for character in adventure["characters"]
                    if character["id"] == "mara_vale"
                ).update(performance_direction=direction),
                adventure["case"].update(
                    character_voice_directions=[{
                        "speaker": "Mara Vale",
                        "direction": direction,
                    }]
                ),
            ),
        )
        result = self.store.import_packages([valid_package])[0]
        self.assertEqual(result["import_operation_status"], "imported")
        self.assertEqual(result["validation_status"], "ready")

        schema = json.loads(
            (
                Path(__file__).parents[1]
                / "schemas"
                / "prepared-adventure-v1.schema.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            schema["properties"]["characters"]["items"]["properties"][
                "performance_direction"
            ]["maxLength"],
            2000,
        )
        self.assertEqual(
            schema["$defs"]["case"]["properties"][
                "character_voice_directions"
            ]["items"]["properties"]["direction"]["maxLength"],
            2000,
        )

        invalid_character_source = self.package(
            "voice-direction-character-overlong-source.zip",
            adventure_id="voice-direction-character-overlong",
        )
        invalid_character = _rewrite_adventure(
            invalid_character_source,
            self.root / "voice-direction-character-overlong.zip",
            lambda adventure: next(
                character
                for character in adventure["characters"]
                if character["id"] == "mara_vale"
            ).update(performance_direction=direction + "x"),
        )
        failed_character = self.store.import_packages(
            [invalid_character]
        )[0]
        character_condition = failed_character["failed_condition"]
        self.assertEqual(
            character_condition["code"],
            "invalid_character_record",
        )
        self.assertEqual(character_condition["field"], "characters.2")
        self.assertIn("2,000-character limit", character_condition["reason"])
        self.assertIn("Correct", failed_character["next_action"])

        invalid_case_source = self.package(
            "voice-direction-case-overlong-source.zip",
            adventure_id="voice-direction-case-overlong",
        )
        invalid_case = _rewrite_adventure(
            invalid_case_source,
            self.root / "voice-direction-case-overlong.zip",
            lambda adventure: adventure["case"].update(
                character_voice_directions=[{
                    "speaker": "Mara Vale",
                    "direction": direction + "x",
                }]
            ),
        )
        failed_case = self.store.import_packages([invalid_case])[0]
        case_condition = failed_case["failed_condition"]
        self.assertEqual(case_condition["stage"], "case_validation")
        self.assertIn("2,000 characters", case_condition["reason"])
        self.assertIn("Correct the field", failed_case["next_action"])

    def test_voice_effects_validate_and_import_from_all_prepared_sources(self):
        def build_voice_effect_package(name, invalid_field=None):
            source = self.package(
                f"{name}-source.zip",
                adventure_id=f"voice-effect-{name}",
            )
            files = _read_package_files(source)
            adventure = json.loads(files["adventure.json"])
            caller = next(
                character
                for character in adventure["characters"]
                if character["role"] != "operator"
            )
            caller["voice_effect"] = "tannoy"
            adventure["case"]["character_voice_directions"] = [{
                "speaker": "Mara Vale",
                "direction": "A calm, clearly articulated delivery.",
                "voice_effect": "intercom",
            }]
            audio_script = {
                "schema_version": 1,
                "events": {
                    "wrong:1": [{
                        "speaker": "Mara Vale",
                        "text": "The caller speaks through a radio.",
                        "voice_effect": "radio",
                    }]
                },
            }
            if invalid_field == "character":
                caller["voice_effect"] = "megaphone"
            elif invalid_field == "direction":
                adventure["case"]["character_voice_directions"][0][
                    "voice_effect"
                ] = "megaphone"
            elif invalid_field == "turn":
                audio_script["events"]["wrong:1"][0][
                    "voice_effect"
                ] = "megaphone"
            files["adventure.json"] = json.dumps(
                adventure, ensure_ascii=False, sort_keys=True, indent=2
            ).encode("utf-8")
            files["sources/audio_script.json"] = json.dumps(
                audio_script, ensure_ascii=False, sort_keys=True, indent=2
            ).encode("utf-8")
            manifest = json.loads(files["manifest.json"])
            manifest["files"] = {
                filename: hashlib.sha256(content).hexdigest()
                for filename, content in sorted(files.items())
                if filename != "manifest.json"
            }
            files["manifest.json"] = json.dumps(
                manifest, sort_keys=True, indent=2
            ).encode("utf-8")
            return _write_package(
                self.root / f"{name}.zip",
                files,
            )

        valid = self.store.import_packages([
            build_voice_effect_package("voice-effect-valid")
        ])[0]
        self.assertEqual(valid["validation_status"], "ready")
        self.assertEqual(valid["import_operation_status"], "imported")

        for invalid_field in ("character", "direction", "turn"):
            with self.subTest(invalid_field=invalid_field):
                result = self.store.import_packages([
                    build_voice_effect_package(
                        f"voice-effect-invalid-{invalid_field}",
                        invalid_field=invalid_field,
                    )
                ])[0]
                self.assertEqual(
                    self.failure_code(result),
                    "voice_effect_invalid",
                )
                self.assertIn(
                    "none, tannoy, intercom, radio",
                    result["failed_condition"]["reason"],
                )

        schema = json.loads(
            (
                Path(__file__).parents[1]
                / "schemas"
                / "prepared-adventure-v1.schema.json"
            ).read_text(encoding="utf-8")
        )
        self.assertIn(
            "voice_effect",
            schema["$defs"]["case"]["properties"][
                "character_voice_directions"
            ]["items"]["properties"],
        )

    def test_archive_path_duplicate_hash_and_schema_versions_fail_closed(self):
        valid = self.package()
        files = _read_package_files(valid)
        unsafe = _write_package(
            self.root / "unsafe.zip",
            files,
            extra_entries=(("../outside.txt", b"no"),),
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            duplicate = _write_package(
                self.root / "duplicate.zip",
                files,
                extra_entries=(("audio/opening.wav", b"duplicate"),),
            )
        hash_files = dict(files)
        audio_name = next(name for name in hash_files if name.startswith("audio/"))
        hash_files[audio_name] = b"changed without updating its hash"
        bad_hash = _write_package(self.root / "bad-hash.zip", hash_files)
        unsupported_files = dict(files)
        manifest = json.loads(unsupported_files["manifest.json"])
        manifest["package_schema_version"] = 99
        unsupported_files["manifest.json"] = json.dumps(
            manifest, sort_keys=True
        ).encode("utf-8")
        unsupported = _write_package(
            self.root / "unsupported.zip", unsupported_files
        )

        results = self.store.import_packages(
            [unsafe, duplicate, bad_hash, unsupported]
        )

        self.assertEqual(self.failure_code(results[0]), "unsafe_archive_path")
        self.assertEqual(
            self.failure_code(results[1]), "duplicate_archive_entry"
        )
        self.assertEqual(self.failure_code(results[2]), "hash_mismatch")
        self.assertEqual(
            self.failure_code(results[3]), "unsupported_package_version"
        )

    def test_windows_unsafe_paths_and_case_collisions_are_rejected(self):
        files = _read_package_files(self.package())
        variants = (
            ("parent-path.zip", "../outside.wav"),
            ("nested-parent-path.zip", "audio/../outside.wav"),
            ("drive-path.zip", "C:/outside.wav"),
            ("windows-device-path.zip", "audio/CON.wav"),
            ("trailing-dot-path.zip", "audio/folder./outside.wav"),
            ("case-collision.zip", "AUDIO/OPENING.WAV"),
        )
        for name, entry in variants:
            with self.subTest(entry=entry):
                archive = _write_package(
                    self.root / name,
                    files,
                    extra_entries=((entry, b"unsafe"),),
                )
                result = self.store.import_packages([archive])[0]
                self.assertIn(
                    self.failure_code(result),
                    {"unsafe_archive_path", "duplicate_archive_entry"},
                )

    def test_directory_packages_and_linked_roots(self):
        package = self.package()
        directory = self.root / "folder-package"
        directory.mkdir()
        with zipfile.ZipFile(package) as archive:
            archive.extractall(directory)
        imported = self.store.import_packages([directory])[0]
        self.assertEqual(imported["import_operation_status"], "imported")

        linked_root = self.root / "linked-package"
        try:
            linked_root.symlink_to(directory, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("The current user cannot create a directory symlink.")
        rejected = self.store.import_packages([linked_root])[0]
        self.assertEqual(self.failure_code(rejected), "unsafe_package_root")

    def test_archive_size_and_entry_limits_are_reported(self):
        package = self.package()
        archive_size = package.stat().st_size
        with patch.object(
            prepared_adventures,
            "MAX_ARCHIVE_BYTES",
            archive_size - 1,
        ):
            archive_result = self.store.import_packages([package])[0]
        self.assertEqual(self.failure_code(archive_result), "archive_size_limit")
        self.assertEqual(
            archive_result["failed_condition"]["actual"],
            prepared_adventures._format_package_size(archive_size),
        )
        self.assertEqual(
            prepared_adventures._format_package_size(566_440_755),
            "540.2 MB (566,440,755 bytes)",
        )

        with patch.object(prepared_adventures, "MAX_UNCOMPRESSED_BYTES", 1):
            extraction_result = self.store.import_packages([package])[0]
        self.assertEqual(
            self.failure_code(extraction_result), "package_size_limit"
        )
        self.assertIn("bytes", extraction_result["failed_condition"]["actual"])

        with patch.object(prepared_adventures, "MAX_MEMBERS", 1):
            entry_result = self.store.import_packages([package])[0]
        self.assertEqual(self.failure_code(entry_result), "archive_entry_limit")

        with patch.object(prepared_adventures, "MAX_MEMBER_BYTES", 10):
            member_result = self.store.import_packages([package])[0]
        self.assertEqual(self.failure_code(member_result), "package_size_limit")

        with patch.object(prepared_adventures, "MAX_COMPRESSION_RATIO", 0):
            ratio_result = self.store.import_packages([package])[0]
        self.assertEqual(self.failure_code(ratio_result), "compression_ratio_limit")

    def test_imports_valid_archive_larger_than_64_mib(self):
        package = self.package("large-source.zip")
        files = _read_package_files(package)
        large_source = b"x" * (64 * 1024 * 1024)
        files["sources/full-length-radio-drama.txt"] = large_source
        manifest = json.loads(files["manifest.json"])
        manifest["files"] = {
            name: hashlib.sha256(content).hexdigest()
            for name, content in sorted(files.items())
            if name != "manifest.json"
        }
        files["manifest.json"] = json.dumps(
            manifest,
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        package = _write_package(self.root / "full-length-radio-drama.zip", files)

        self.assertGreater(package.stat().st_size, 64 * 1024 * 1024)
        imported = self.store.import_packages([package])[0]

        self.assertEqual(imported["import_operation_status"], "imported")
        self.assertNotEqual(
            self.failure_code(imported),
            "archive_size_limit",
        )

    def test_corrupt_registry_fails_closed_without_creating_a_fresh_one(self):
        package = self.package()
        self.store.root.mkdir(parents=True, exist_ok=True)
        corrupt_contents = b"not-json"
        self.store.registry_path.write_bytes(corrupt_contents)

        result = self.store.import_packages([package])[0]

        self.assertEqual(self.failure_code(result), "registry_corrupt")
        self.assertEqual(self.store.registry_path.read_bytes(), corrupt_contents)
        with self.assertRaises(
            prepared_adventures.PreparedAdventureError
        ) as raised:
            self.store.select(adventure_id=FIXTURE_ID)
        self.assertEqual(raised.exception.code, "registry_corrupt")

    def test_reimport_conflict_revision_rollback_and_restart_persistence(self):
        first = self.package("revision-1.zip", adventure_id="revision-test")
        first_result = self.store.import_packages([first])[0]
        self.assertEqual(first_result["import_operation_status"], "imported")
        self.assertEqual(
            self.store.import_packages([first])[0]["import_operation_status"],
            "already_available",
        )

        conflict = _rewrite_adventure(
            first,
            self.root / "same-revision-conflict.zip",
            lambda adventure: adventure["metadata"].update(
                description="Changed content with the same revision."
            ),
        )
        conflict_result = self.store.import_packages([conflict])[0]
        self.assertEqual(self.failure_code(conflict_result), "revision_conflict")
        self.assertEqual(
            self.store.select(adventure_id="revision-test")["revision"], 1
        )

        second = self.package(
            "revision-2.zip", adventure_id="revision-test", revision=2
        )
        second_result = self.store.import_packages([second])[0]
        self.assertEqual(second_result["publication_status"], "published")
        self.assertEqual(
            self.store.select(adventure_id="revision-test")["revision"], 2
        )
        rollback = self.store.rollback("revision-test", 1)
        self.assertEqual(rollback["active_revision"], 1)

        restarted_store = prepared_adventures.PreparedAdventureStore(
            self.root / "store"
        )
        selected = restarted_store.select(adventure_id="revision-test")
        self.assertEqual(selected["revision"], 1)

    def test_import_prunes_original_masters_and_keeps_source_reimport_idempotent(self):
        source = self.package(
            "with-master-source.zip",
            adventure_id="master-prune-test",
        )
        files = _read_package_files(source)
        master_name = "masters/original.wav"
        files[master_name] = b"legacy source master" * 256
        adventure = json.loads(files["adventure.json"])
        adventure["original_masters"] = [master_name]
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
        source = _write_package(self.root / "with-master.zip", files)
        source_fingerprint = prepared_adventures._read_package(source)[3]

        imported = self.store.import_packages([source])[0]

        self.assertEqual(imported["import_operation_status"], "imported")
        revision_root = (
            self.store.root / "master-prune-test" / "revisions" / "1"
        )
        self.assertFalse((revision_root / "masters").exists())
        installed_adventure = json.loads(
            (revision_root / "adventure.json").read_text(encoding="utf-8")
        )
        self.assertEqual(installed_adventure["original_masters"], [])
        installed_manifest = json.loads(
            (revision_root / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertNotIn(master_name, installed_manifest["files"])
        registry_revision = self.store._read_registry()["adventures"][
            "master-prune-test"
        ]["revisions"]["1"]
        self.assertEqual(registry_revision["content_sha256"], source_fingerprint)
        self.assertEqual(
            registry_revision["installed_manifest_sha256"],
            hashlib.sha256((revision_root / "manifest.json").read_bytes()).hexdigest(),
        )
        self.store._verify_installed_files(
            revision_root,
            registry_revision["file_hashes"],
            "master-prune-test",
            1,
        )
        playback = self.store.resolve_event("master-prune-test", 1, "opening")
        self.assertTrue(playback.is_file())

        repeated = self.store.import_packages([source])[0]

        self.assertEqual(repeated["import_operation_status"], "already_available")
        changed = _rewrite_adventure(
            source,
            self.root / "with-master-conflict.zip",
            lambda value: value["metadata"].update(
                description="Changed under the same immutable revision."
            ),
        )
        conflict = self.store.import_packages([changed])[0]
        self.assertEqual(self.failure_code(conflict), "revision_conflict")

    def test_external_package_original_masters_limit_remains_128(self):
        source = self.package(
            "over-limit-master-source.zip",
            adventure_id="over-limit-masters",
        )
        package = _rewrite_adventure(
            source,
            self.root / "over-limit-masters.zip",
            lambda adventure: adventure.update({
                "original_masters": ["masters/legacy.wav"] * 129,
            }),
        )

        result = self.store.import_packages([package])[0]

        self.assertEqual(
            self.failure_code(result),
            "original_masters_invalid",
        )

    def test_public_adventure_cache_is_reused_and_invalidated_on_import_and_delete(self):
        package = self.package(
            "catalog-cache.zip",
            adventure_id="catalog-cache-test",
        )
        with patch.object(
            self.store,
            "_build_public_adventures",
            wraps=self.store._build_public_adventures,
        ) as build_catalog:
            self.assertEqual(self.store.public_adventures(), [])
            self.assertEqual(self.store.public_adventures(), [])
            self.assertEqual(build_catalog.call_count, 1)

            self.store.import_packages([package])
            self.assertEqual(
                [item["adventure_id"] for item in self.store.public_adventures()],
                ["catalog-cache-test"],
            )
            self.assertEqual(build_catalog.call_count, 2)

            self.store.delete_adventure("catalog-cache-test", confirm=True)
            self.assertEqual(self.store.public_adventures(), [])
            self.assertEqual(build_catalog.call_count, 3)

    def test_history_ledger_import_play_delete_and_remove_lifecycle(self):
        source = self.package(
            "history-lifecycle-source.zip",
            adventure_id="history-lifecycle",
        )

        def add_history_metadata(adventure):
            adventure["metadata"]["story_dna"] = {
                "story_format": "letters across a village exchange",
                "antagonists": [
                    {"archetype": "false ally", "delivery": "by post"}
                ],
                "opening_hook": "A message arrives at dusk.",
                "tone": "measured suspense",
                "victory_flavour": "a careful reunion",
                "failure_flavour": "a quiet retreat",
                "twist": "The second message was sent earlier.",
            }
            caller = adventure["characters"][1]
            caller["voice_id"] = "Achernar"
            caller["voice_effect"] = "radio"
            adventure["case"]["character_voice_directions"] = [
                {
                    "speaker": "Mara Vale",
                    "direction": "The caller speaks across a small room.",
                    "voice_effect": "intercom",
                }
            ]
            adventure["case"]["stages"][0].update(
                puzzle_family=2,
                puzzle_mechanic_id="listening-recall",
                puzzle_style="sound_or_earlier_detail",
            )
            adventure["case"]["stages"][1].update(
                puzzle_family=1,
                puzzle_mechanic_id="keypad-word",
            )

        package = _rewrite_adventure(
            source,
            self.root / "history-lifecycle.zip",
            add_history_metadata,
        )

        result = self.store.import_packages([package])[0]

        self.assertEqual(result["import_operation_status"], "imported", result)
        entry = self.store.history_ledger()[0]
        self.assertEqual(entry["revision"], 1)
        self.assertNotIn("codes_used", entry)
        self.assertEqual(entry["puzzle_families"], [2, 1])
        self.assertEqual(entry["listening_stages"], [1])
        self.assertEqual(entry["keypad_word_stages"], [2])
        self.assertEqual(
            entry["voices"],
            [{"voice_id": "Achernar", "voice_effects": ["intercom"]}],
        )
        self.assertNotIn("twist", entry["story_dna"])
        self.assertTrue(entry["story_dna"]["twist_hidden"])

        self.store.mark_started(
            "history-lifecycle",
            1,
            "2026-12-01T12:00:00+00:00",
            "a" * 32,
        )
        self.store.mark_started(
            "history-lifecycle",
            1,
            "2026-12-01T12:00:01+00:00",
            "a" * 32,
        )
        self.store.mark_played(
            "history-lifecycle",
            1,
            outcome="success",
            session_id="a" * 32,
        )
        self.store.mark_played(
            "history-lifecycle",
            1,
            outcome="success",
            session_id="a" * 32,
        )
        played = self.store.history_ledger()[0]
        self.assertIsNotNone(played["played_at"])
        self.assertEqual(played["play_count"], 1)
        self.assertEqual(played["completed_count"], 1)
        self.assertEqual(played["last_outcome"], "success")
        self.assertEqual(played["rating"], None)
        self.assertEqual(played["player_note"], None)
        brief = self.store.showrunner_brief()
        self.assertIn("The second message was sent earlier.", brief)
        self.assertNotIn("2846", brief)
        self.assertNotIn("7319", brief)

        first_completion = played["played_at"]
        with self.store._locked():
            self.store._set_history_completed_unlocked(
                "history-lifecycle",
                1,
                "9999-12-31T23:59:59+00:00",
                "success",
                "b" * 32,
            )
        replayed = self.store.history_ledger()[0]
        self.assertEqual(replayed["played_at"], first_completion)
        self.assertEqual(
            replayed["last_played_at"],
            "9999-12-31T23:59:59+00:00",
        )
        self.assertEqual(replayed["completed_count"], 2)

        self.store.delete_adventure("history-lifecycle", confirm=True)
        removed = self.store.history_ledger()[0]
        self.assertTrue(removed["removed_from_library"])
        self.assertIsNotNone(removed["removed_at"])
        self.assertEqual(removed["completed_count"], 2)

        result = self.store.remove_history_entry("history-lifecycle", 1)

        self.assertEqual(result["status"], "removed")
        self.assertFalse(result["dismissed_from_backfill"])
        self.assertEqual(self.store.history_ledger(), [])

    def test_engine_play_completion_and_deletion_preserve_permanent_history(self):
        self.store.import_packages([self.package("engine-history-play.zip")])
        output_wav = self.root / "engine-playback.wav"
        state_path = self.root / "engine-state.json"
        history_path = self.root / "engine-case-history.json"
        original_prepared_state = engine._prepared_state

        def prepared_state_with_engine_session(selection):
            state = original_prepared_state(selection)
            state["case_id"] = "engine:prepared:session-1"
            state["started_at"] = None
            return state

        with (
            patch.object(engine, "_prepared_store", return_value=self.store),
            patch.object(
                engine,
                "_prepared_state",
                side_effect=prepared_state_with_engine_session,
            ),
            patch.object(engine, "STATE_FILE", str(state_path)),
            patch.object(engine, "HISTORY_FILE", str(history_path)),
            patch.object(engine, "MEDIA_DIR", str(self.root / "engine-media")),
            patch.object(engine, "OUTPUT_WAV", str(output_wav)),
        ):
            self.assertTrue(
                engine.start_prepared_adventure(
                    FIXTURE_ID,
                    output_wav=str(output_wav),
                )
            )
            started = self.store.history_ledger()[0]
            self.assertEqual(started["play_count"], 1)
            self.assertEqual(
                started["last_play_session_id"],
                "engine:prepared:session-1",
            )
            self.assertIsNotNone(started["last_played_at"])

            state = engine.load_state()
            for stage in state["case"]["stages"]:
                self.assertTrue(
                    engine.handle_dial(
                        stage["answer"],
                        output_wav=str(output_wav),
                    )
                )

            completed_state = engine.load_state()
            self.assertEqual(completed_state["terminal_outcome"], "success")
            completed = self.store.history_ledger()[0]
            self.assertEqual(completed["play_count"], 1)
            self.assertEqual(completed["completed_count"], 1)
            self.assertEqual(completed["last_outcome"], "success")
            self.assertEqual(
                completed["last_play_session_id"],
                "engine:prepared:session-1",
            )
            self.assertEqual(
                completed["last_completed_session_id"],
                "engine:prepared:session-1",
            )
            self.store.delete_adventure(FIXTURE_ID, confirm=True)

            removed = self.store.history_ledger()[0]
            self.assertTrue(removed["removed_from_library"])
            self.assertEqual(removed["play_count"], 1)
            self.assertEqual(removed["completed_count"], 1)
            self.assertEqual(removed["last_outcome"], "success")

    def test_history_ledger_backfill_dismissal_and_new_revision(self):
        ordinary = self.package(
            "history-backfill.zip",
            adventure_id="history-backfill",
        )
        special = self.package(
            "history-special.zip",
            adventure_id="history-special",
            event_kind="special",
        )
        self.store.import_packages([ordinary, special])
        original_entry = self.store.history_ledger()[0]
        original_imported_at = original_entry["imported_at"]
        self.store.mark_played("history-backfill", 1)
        self.store.history_ledger_path.unlink()

        backfilled = self.store.history_ledger()

        self.assertEqual(
            [entry["adventure_id"] for entry in backfilled],
            ["history-backfill"],
        )
        self.assertEqual(backfilled[0]["imported_at"], original_imported_at)
        self.assertIsNotNone(backfilled[0]["played_at"])
        self.assertNotIn("codes_used", backfilled[0])

        result = self.store.remove_history_entry("history-backfill", 1)

        self.assertTrue(result["dismissed_from_backfill"])
        self.assertTrue((self.store.root / "history-backfill").is_dir())
        self.assertEqual(self.store.history_ledger(), [])

        newer = self.package(
            "history-backfill-v2.zip",
            adventure_id="history-backfill",
            revision=2,
        )
        imported = self.store.import_packages([newer])[0]

        self.assertEqual(imported["import_operation_status"], "imported")
        entries = self.store.history_ledger()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["revision"], 2)
        self.assertFalse(entries[0]["removed_from_library"])
        self.assertIsNotNone(entries[0]["played_at"])
        ledger = json.loads(self.store.history_ledger_path.read_text("utf-8"))
        self.assertEqual(ledger["dismissed_entries"], [])

    def test_legacy_history_entry_migrates_and_feedback_survives_reimport(self):
        package = self.package(
            "legacy-history-entry.zip",
            adventure_id="legacy-history-entry",
        )
        self.store.import_packages([package])
        ledger = json.loads(self.store.history_ledger_path.read_text("utf-8"))
        legacy_fields = {
            "adventure_id",
            "revision",
            "title",
            "theme_id",
            "difficulty",
            "imported_at",
            "played_at",
            "removed_from_library",
            "removed_at",
            "voices",
            "puzzle_mechanic_ids",
            "puzzle_families",
            "listening_stages",
            "keypad_word_stages",
            "codes_used",
            "story_dna",
        }
        ledger["entries"]["legacy-history-entry"] = {
            key: value
            for key, value in ledger["entries"]["legacy-history-entry"].items()
            if key in legacy_fields
        }
        self.store.history_ledger_path.write_text(
            json.dumps(ledger),
            encoding="utf-8",
        )

        migrated = self.store.history_ledger()[0]
        self.assertGreater(migrated["stage_count"], 0)
        self.assertIn("puzzle_styles", migrated)
        self.assertEqual(migrated["rating"], None)
        self.assertEqual(migrated["player_note"], None)

        ledger = json.loads(self.store.history_ledger_path.read_text("utf-8"))
        ledger["entries"]["legacy-history-entry"]["rating"] = 5
        ledger["entries"]["legacy-history-entry"]["player_note"] = "A useful note."
        self.store.history_ledger_path.write_text(
            json.dumps(ledger),
            encoding="utf-8",
        )
        imported = self.store.import_packages([package])[0]

        self.assertEqual(imported["import_operation_status"], "already_available")
        retained = self.store.history_ledger()[0]
        self.assertEqual(retained["rating"], 5)
        self.assertEqual(retained["player_note"], "A useful note.")

    def test_play_completion_survives_history_ledger_write_failure(self):
        package = self.package(
            "history-ledger-write-failure.zip",
            adventure_id="history-ledger-write-failure",
        )
        self.store.import_packages([package])

        with patch.object(
            self.store,
            "_set_history_completed_unlocked",
            side_effect=OSError("simulated local ledger failure"),
        ):
            self.store.mark_played(
                "history-ledger-write-failure",
                1,
                outcome="failure",
                session_id="b" * 32,
            )

        registry = self.store._read_registry()
        self.assertIsNotNone(
            registry["adventures"]["history-ledger-write-failure"]["played_at"]
        )

    def test_corrupt_history_ledger_fails_closed_without_replacement(self):
        package = self.package(
            "history-corrupt.zip",
            adventure_id="history-corrupt",
        )
        self.store.import_packages([package])
        corrupt_content = b'{"version":'
        self.store.history_ledger_path.write_bytes(corrupt_content)

        with self.assertRaises(
            prepared_adventures.PreparedAdventureError
        ) as raised:
            self.store.history_ledger()

        self.assertEqual(raised.exception.code, "history_ledger_corrupt")
        self.assertEqual(self.store.history_ledger_path.read_bytes(), corrupt_content)

    def test_failed_new_revision_preserves_previous_valid_revision(self):
        first = self.package("safe-v1.zip", adventure_id="safe-revision")
        self.store.import_packages([first])
        invalid_second = self.package(
            "invalid-v2.zip",
            adventure_id="safe-revision",
            revision=2,
            missing_event="stage:2",
        )

        result = self.store.import_packages([invalid_second])[0]

        self.assertEqual(self.failure_code(result), "playback_event_missing")
        selected = self.store.select(adventure_id="safe-revision")
        self.assertEqual(selected["revision"], 1)

    def test_played_status_survives_revision_import_and_excludes_random(self):
        first = self.package("played-v1.zip", adventure_id="played-ep")
        self.store.import_packages([first])
        self.store.mark_played("played-ep", 1)
        second = self.package(
            "played-v2.zip", adventure_id="played-ep", revision=2
        )

        self.store.import_packages([second])

        self.assertIsNone(self.store.select(adventure_id="played-ep"))
        replay = self.store.select(
            adventure_id="played-ep", allow_played=True
        )
        self.assertEqual(replay["revision"], 2)

    def test_legacy_special_package_is_a_normal_explicit_library_entry(self):
        special = self.package(
            "special.zip",
            adventure_id="special-test",
            event_kind="special",
        )
        result = self.store.import_packages([special])[0]
        registry = json.loads(self.store.registry_path.read_text("utf-8"))
        record = registry["adventures"]["special-test"]
        record["obsolete_special_call"] = {"locked": True}
        record["revisions"]["1"]["soundcheck_content_sha256"] = "retired"
        record["revisions"]["1"]["notification_target"] = "retired"
        self.store.registry_path.write_text(
            json.dumps(registry), encoding="utf-8"
        )
        self.store.migrate_legacy_specials()

        selected = self.store.select(adventure_id="special-test")
        self.assertEqual(result["import_operation_status"], "imported")
        self.assertEqual(result["publication_status"], "published")
        self.assertEqual(selected["event_kind"], "special")
        self.assertIn(
            "special-test",
            {item["adventure_id"] for item in self.store.public_adventures()},
        )
        self.assertEqual(self.store.history_ledger(), [])
        self.assertNotIn("special-test", self.store.showrunner_brief())
        migrated_registry = json.loads(
            self.store.registry_path.read_text("utf-8")
        )
        migrated_record = migrated_registry["adventures"]["special-test"]
        self.assertNotIn("obsolete_special_call", migrated_record)
        self.assertNotIn(
            "soundcheck_content_sha256",
            migrated_record["revisions"]["1"],
        )
        self.assertNotIn(
            "notification_target",
            migrated_record["revisions"]["1"],
        )

        installed = (
            self.store.root
            / "special-test"
            / "revisions"
            / "1"
        )
        revision_info = migrated_record["revisions"]["1"]
        installed_hashes = {
            path.relative_to(installed).as_posix():
            hashlib.sha256(path.read_bytes()).hexdigest()
            for path in installed.rglob("*")
            if path.is_file()
        }
        self.assertEqual(
            installed_hashes,
            revision_info["file_hashes"],
        )
        self.assertFalse((installed / "masters").exists())
        installed_adventure = json.loads(
            (installed / "adventure.json").read_text("utf-8")
        )
        self.assertEqual(installed_adventure.get("original_masters", []), [])
        self.store.delete_adventure("special-test", confirm=True)
        self.assertIsNone(self.store.public_adventure("special-test"))

        retired = self.package("retired.zip", adventure_id="retired-test")
        retired = _rewrite_adventure(
            retired,
            self.root / "retired-theme.zip",
            lambda adventure: adventure["metadata"].update(
                theme_id="murdoch_mysteries"
            ),
        )
        retired_result = self.store.import_packages([retired])[0]
        self.assertEqual(self.failure_code(retired_result), "theme_not_selectable")

    def test_legacy_special_awaiting_publication_stays_disabled(self):
        special = self.package(
            "awaiting-special.zip",
            adventure_id="awaiting-special",
            event_kind="special",
        )
        self.store.import_packages([special])
        registry = json.loads(self.store.registry_path.read_text("utf-8"))
        record = registry["adventures"]["awaiting-special"]
        record["enabled"] = False
        record["revisions"]["1"]["publication_status"] = (
            "awaiting_explicit_publication"
        )
        record["revisions"]["1"]["enabled"] = False
        self.store.registry_path.write_text(
            json.dumps(registry), encoding="utf-8"
        )

        self.store.migrate_legacy_specials()

        migrated = json.loads(self.store.registry_path.read_text("utf-8"))
        revision = migrated["adventures"]["awaiting-special"]["revisions"]["1"]
        self.assertEqual(
            revision["publication_status"],
            "awaiting_explicit_publication",
        )
        self.assertFalse(revision["enabled"])
        self.assertIsNone(self.store.public_adventure("awaiting-special"))
        self.assertIsNone(self.store.select(adventure_id="awaiting-special"))

    def test_random_surprise_excludes_legacy_special_and_played_entries(self):
        ordinary = self.package("ordinary.zip", adventure_id="ordinary-ready")
        special = self.package(
            "special-random.zip",
            adventure_id="special-random",
            event_kind="special",
        )
        self.store.import_packages([ordinary, special])

        selection = self.store.select(random_surprise=True)

        self.assertEqual(selection["adventure_id"], "ordinary-ready")
        self.store.mark_played("ordinary-ready", 1)
        self.assertIsNone(self.store.select(random_surprise=True))

    def test_atomic_replace_closes_handles_and_cleans_temporary_files(self):
        destination = self.root / "atomic.json"
        destination.write_bytes(b"old")
        replacement_error = None
        with destination.open("rb") as held_open:
            try:
                prepared_adventures._write_atomic(destination, b"new")
            except OSError as error:
                replacement_error = error
                self.assertEqual(held_open.read(), b"old")
        if replacement_error is None:
            self.assertEqual(destination.read_bytes(), b"new")
        else:
            self.assertEqual(destination.read_bytes(), b"old")
        self.assertEqual(list(self.root.glob(".atomic.json.*.tmp")), [])

    def test_local_service_options_do_not_require_a_gemini_key(self):
        options_path = self.root / "options.json"
        options_path.write_text(
            json.dumps({
                "request_token": "a" * 32,
                "webhook_id": "b" * 32,
            }),
            encoding="utf-8",
        )
        with patch.dict(os.environ, {}, clear=False):
            options, _ = server.load_options(options_path)
            self.assertEqual(options["generation_pipeline"], "production")
            self.assertFalse(options["experimental_generation_enabled"])
            self.assertEqual(os.environ["GEMINI_API_KEY"], "")
            self.assertEqual(
                os.environ["MYSTERY_EXPERIMENTAL_GENERATION_ENABLED"], "false"
            )

    def test_delete_adventure_blocks_active_paused_and_preserves_shared_assets(self):
        self.store.import_packages([self.package()])
        adventure_directory = self.store.root / FIXTURE_ID
        state_path = self.store.root.parent / "case_state.json"
        shared_asset = self.root / "audio_library" / "shared.wav"
        shared_asset.parent.mkdir()
        shared_asset.write_bytes(b"shared recording")

        with self.assertRaisesRegex(
            prepared_adventures.PreparedAdventureError,
            "explicit confirmation",
        ):
            self.store.delete_adventure(FIXTURE_ID)

        for active in (True, False):
            with self.subTest(active=active):
                state_path.write_text(json.dumps({
                    "prepared_adventure_id": FIXTURE_ID,
                    "active": active,
                    "terminal_outcome": None,
                }), encoding="utf-8")
                with self.assertRaisesRegex(
                    prepared_adventures.PreparedAdventureError,
                    "active or paused",
                ) as blocked:
                    self.store.delete_adventure(FIXTURE_ID, confirm=True)
                self.assertEqual(blocked.exception.code, "adventure_in_use")
                self.assertTrue(adventure_directory.is_dir())

        state_path.unlink()
        deleted = self.store.delete_adventure(FIXTURE_ID, confirm=True)
        self.assertEqual(deleted["status"], "deleted")
        self.assertFalse(adventure_directory.exists())
        self.assertNotIn(FIXTURE_ID, self.store._read_registry()["adventures"])
        self.assertEqual(shared_asset.read_bytes(), b"shared recording")


class PreparedGameplayIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.media = self.root / "media"
        self.output = self.media / "last_call.wav"
        self.provider_calls = 0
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
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures"
        )

    def _provider_failure(self, *args, **kwargs):
        self.provider_calls += 1
        self.fail("Normal prepared gameplay called an external provider.")

    def _provider_boundaries(self):
        return [
            patch.object(engine, name, side_effect=self._provider_failure)
            for name in (
                "get_api_key", "gemini_text_json", "gemini_text_plain",
                "gemini_tts_pcm24k", "gemini_tts_multi_pcm24k", "render_call",
                "generate_full_case", "_generate_modular_case_state",
                "synthesize_dialogue_pcm24k",
            )
        ] + [
            patch.object(
                engine.urllib.request,
                "urlopen",
                side_effect=self._provider_failure,
            )
        ]

    def test_full_gameplay_is_local_and_pins_revision_through_rollback_and_restart(self):
        first = build_fixture_package(
            self.root / "game-v1.zip", adventure_id=FIXTURE_ID
        )
        second = build_fixture_package(
            self.root / "game-v2.zip", adventure_id=FIXTURE_ID, revision=2
        )
        other = build_fixture_package(
            self.root / "other.zip", adventure_id="a24-second-test"
        )
        self.assertEqual(
            [result["import_operation_status"] for result in
             self.store.import_packages([first, second, other])],
            ["imported", "imported", "imported"],
        )
        provider_patches = self._provider_boundaries()
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            for provider_patch in provider_patches:
                provider_patch.start()
                self.addCleanup(provider_patch.stop)

            self.assertTrue(engine.handle_dial("2701", str(self.output)))
            initial = engine.load_state()
            pinned_id = initial["prepared_adventure_id"]
            pinned_revision = initial["prepared_revision"]
            self.assertIn(pinned_id, {FIXTURE_ID, "a24-second-test"})
            self.assertEqual(pinned_revision, 2 if pinned_id == FIXTURE_ID else 1)
            remaining_id = (
                "a24-second-test" if pinned_id == FIXTURE_ID else FIXTURE_ID
            )

            self.assertFalse(
                engine.start_prepared_adventure(
                    remaining_id, output_wav=str(self.output)
                )
            )
            self.assertEqual(
                engine.load_state()["prepared_adventure_id"], pinned_id
            )
            before_conflict = dict(initial)
            self.assertFalse(engine.handle_dial("2701", str(self.output)))
            after_conflict = engine.load_state()
            self.assertEqual(after_conflict["prepared_adventure_id"], pinned_id)
            self.assertEqual(after_conflict["prepared_revision"], pinned_revision)
            self.assertEqual(after_conflict["lives_left"], before_conflict["lives_left"])

            duplicate_job_audio = self.media / "123456789012.wav"
            self.assertTrue(
                engine.handle_dial("5555", str(duplicate_job_audio))
            )
            self.assertEqual(engine.load_state()["lives_left"], 4)
            self.assertTrue(
                engine.handle_dial("5555", str(duplicate_job_audio))
            )
            self.assertEqual(engine.load_state()["lives_left"], 4)
            for expected_hint in (1, 2, 2):
                self.assertTrue(engine.handle_dial("0101", str(self.output)))
                self.assertEqual(engine.load_state()["hint_index"], expected_hint)
            self.assertTrue(engine.handle_dial("0202", str(self.output)))
            self.assertTrue(engine.handle_dial("0303", str(self.output)))
            self.assertTrue(engine.handle_dial("0404", str(self.output)))
            self.assertFalse(engine.load_state()["active"])
            self.assertTrue(engine.handle_dial("0505", str(self.output)))
            self.assertTrue(engine.handle_dial("2846", str(self.output)))
            state = engine.load_state()
            self.assertEqual(state["prepared_revision"], pinned_revision)
            self.assertEqual(state["current_stage"], 1)
            self.assertEqual(state["lives_left"], 5)
            self.assertTrue(engine.handle_dial("7319", str(self.output)))
            self.assertEqual(engine.load_state()["terminal_outcome"], "success")

            second_selection = engine.select_prepared_adventure(
                random_surprise=True
            )
            self.assertEqual(second_selection["adventure_id"], remaining_id)
            self.assertTrue(engine.handle_dial("5001", str(self.output)))
            self.assertEqual(
                engine.load_state()["prepared_adventure_id"], remaining_id
            )
            self.assertTrue(engine.handle_dial("9999", str(self.output)))
            self.assertEqual(engine.load_state()["terminal_outcome"], "failure")

            replay = engine.start_prepared_adventure(
                FIXTURE_ID, output_wav=str(self.output), allow_replay=True
            )
            self.assertTrue(replay)
            self.assertEqual(
                engine.load_state()["prepared_adventure_id"], FIXTURE_ID
            )
            self.assertEqual(
                engine.load_state()["prepared_revision"],
                self.store.select(
                    adventure_id=FIXTURE_ID, allow_played=True
                )["revision"],
            )
            self.assertTrue(engine.handle_dial("9999", str(self.output)))
            self.assertEqual(engine.load_state()["terminal_outcome"], "failure")

        self.assertEqual(engine.load_state()["max_lives"], 5)
        self.assertIsNone(engine.select_prepared_adventure(random_surprise=True))
        self.assertEqual(self.provider_calls, 0)

    def test_prepared_opening_includes_stage_one_and_replay_scene_ignores_hint_audio(self):
        package = build_fixture_package(self.root / "opening.zip")
        self.store.import_packages([package])
        for provider_patch in self._provider_boundaries():
            provider_patch.start()
            self.addCleanup(provider_patch.stop)

        self.assertTrue(engine.handle_dial("2701", str(self.output)))
        opening = _read_wav(
            self.store.resolve_event(FIXTURE_ID, 1, "opening")
        )
        stage_one = _read_wav(
            self.store.resolve_event(FIXTURE_ID, 1, "stage:1")
        )
        expected_pcm = opening[4] + (b"\0" * (5600 * 2)) + stage_one[4]
        initial = _read_wav(self.output)
        self.assertEqual(initial[:3], (1, 2, 8000))
        self.assertEqual(initial[3], opening[3] + 5600 + stage_one[3])
        self.assertEqual(initial[4], expected_pcm)

        state = engine.load_state()
        self.assertEqual(state["current_stage"], 0)
        self.assertEqual(state["lives_left"], 5)
        self.assertEqual(state["hints_used_on_stage"], 0)
        self.assertTrue(engine.handle_dial("0101", str(self.output)))
        after_hint = engine.load_state()
        self.assertEqual(after_hint["hint_index"], 1)
        self.assertEqual(after_hint["hints_used_on_stage"], 1)
        hint_recording = _read_wav(
            self.store.resolve_event(FIXTURE_ID, 1, "hint:1:1")
        )
        self.assertNotEqual(hint_recording[4], expected_pcm)

        self.assertTrue(engine.handle_dial("0202", str(self.output)))
        replayed_scene = _read_wav(self.output)
        state_after_replay = engine.load_state()
        self.assertEqual(replayed_scene, initial)
        self.assertEqual(state_after_replay["current_stage"], 0)
        self.assertEqual(state_after_replay["hint_index"], 1)
        self.assertEqual(state_after_replay["hints_used_on_stage"], 1)
        self.assertEqual(state_after_replay["lives_left"], 5)

        self.assertTrue(engine.handle_dial("1111", str(self.output)))
        after_wrong_answer = engine.load_state()
        self.assertEqual(after_wrong_answer["lives_left"], 4)
        self.assertTrue(engine.handle_dial("0202", str(self.output)))
        self.assertEqual(_read_wav(self.output), initial)
        after_wrong_replay = engine.load_state()
        self.assertEqual(after_wrong_replay["lives_left"], 4)
        self.assertEqual(after_wrong_replay["hint_index"], 1)
        self.assertEqual(after_wrong_replay["current_stage"], 0)
        self.assertEqual(self.provider_calls, 0)

    def test_five_life_wrong_answers_play_reactions_in_attempt_order_then_failure(self):
        package = build_fixture_package(self.root / "wrong-order.zip")
        package_files = _read_package_files(package)
        adventure = json.loads(package_files["adventure.json"])
        self.store.import_packages([package])
        for provider_patch in self._provider_boundaries():
            provider_patch.start()
            self.addCleanup(provider_patch.stop)

        self.assertTrue(engine.handle_dial("2701", str(self.output)))
        self.assertEqual(engine.load_state()["max_lives"], 5)

        for attempt_number in range(1, 5):
            event_id = f"wrong:{attempt_number}"
            mapped_file = adventure["playback_events"][event_id]["file"]
            self.assertEqual(mapped_file, f"audio/wrong-{attempt_number}.wav")
            self.assertTrue(engine.handle_dial("1111", str(self.output)))
            self.assertEqual(
                self.output.read_bytes(),
                package_files[mapped_file],
            )
            self.assertEqual(
                engine.load_state()["lives_left"], 5 - attempt_number
            )

        failure_file = adventure["playback_events"]["ending:failure:1"]["file"]
        self.assertTrue(engine.handle_dial("1111", str(self.output)))
        final_state = engine.load_state()
        self.assertEqual(self.output.read_bytes(), package_files[failure_file])
        self.assertEqual(final_state["lives_left"], 0)
        self.assertFalse(final_state["active"])
        self.assertEqual(final_state["terminal_outcome"], "failure")
        self.assertEqual(self.provider_calls, 0)

    def test_saved_prepared_transition_recovers_locally_after_restart(self):
        package = build_fixture_package(self.root / "restart.zip")
        self.store.import_packages([package])
        providers = self._provider_boundaries()
        for provider in providers:
            provider.start()
            self.addCleanup(provider.stop)
        self.assertTrue(engine.handle_dial("2701", str(self.output)))
        state = engine.load_state()
        transition_id = "a" * 32
        pending = dict(state)
        pending.pop("hints_used_on_stage", None)
        pending["pending_transition"] = {
            "transition_id": transition_id,
            "action": "correct_answer",
            "action_code": "2846",
            "case_id": state["case_id"],
            "source_stage": 0,
            "updates": {
                "current_stage": 1,
                "lives_left": 5,
                "hint_index": 0,
            },
            "audio": {"kind": "prepared", "event_id": "correct:1"},
            "recording_file": f"transition-{transition_id}.wav",
            "phase": "audio_prepared",
            "preparation_failures": 0,
        }
        source = self.store.resolve_event(FIXTURE_ID, 1, "correct:1")
        target = self.media / pending["pending_transition"]["recording_file"]
        shutil.copyfile(source, target)
        engine.save_state(pending)

        self.assertTrue(engine.handle_dial("7319", str(self.output)))
        recovered = engine.load_state()
        self.assertNotIn("pending_transition", recovered)
        self.assertEqual(recovered["current_stage"], 1)
        self.assertEqual(recovered["lives_left"], 5)
        self.assertEqual(
            recovered["last_transition"]["action"], "correct_answer"
        )
        self.assertEqual(self.provider_calls, 0)

    def test_prepared_correct_answer_plays_transition_then_next_stage(self):
        package = build_fixture_package(self.root / "stage-transition.zip")
        self.store.import_packages([package])
        for provider_patch in self._provider_boundaries():
            provider_patch.start()
            self.addCleanup(provider_patch.stop)

        self.assertTrue(engine.handle_dial("2701", str(self.output)))
        state = engine.load_state()
        answer = state["case"]["stages"][0]["answer"]
        correct = _read_wav(
            self.store.resolve_event(FIXTURE_ID, 1, "correct:1")
        )
        next_stage = _read_wav(
            self.store.resolve_event(FIXTURE_ID, 1, "stage:2")
        )

        self.assertTrue(engine.handle_dial(answer, str(self.output)))

        delivered = _read_wav(self.output)
        expected_pcm = correct[4] + (b"\0" * (5600 * 2)) + next_stage[4]
        self.assertEqual(delivered[:3], (1, 2, 8000))
        self.assertEqual(delivered[3], correct[3] + 5600 + next_stage[3])
        self.assertEqual(delivered[4], expected_pcm)
        self.assertEqual(engine.load_state()["current_stage"], 1)
        self.assertEqual(self.provider_calls, 0)

    def test_prepared_pending_transition_validator_accepts_each_action(self):
        package = build_fixture_package(self.root / "action-validation.zip")
        self.store.import_packages([package])
        self.assertTrue(engine.handle_dial("2701", str(self.output)))
        base_state = engine.load_state()
        answer = base_state["case"]["stages"][0]["answer"]
        cases = (
            ("case_opening", "1101", "opening", {"active": True}, {}),
            (
                "correct_answer",
                answer,
                "correct:1",
                {
                    "current_stage": 1,
                    "lives_left": base_state["max_lives"],
                    "hint_index": 0,
                    "hints_used_on_stage": 0,
                },
                {},
            ),
            ("incorrect_answer", "0000", "wrong:1", {"lives_left": 4}, {}),
            (
                "hint",
                "0000",
                "hint:1:1",
                {"hint_index": 1, "hints_used_on_stage": 1},
                {},
            ),
            ("pause", "0000", "pause", {"active": False}, {"active": True}),
            ("resume", "0000", "resume:1", {"active": True}, {"active": False}),
            (
                "give_up",
                "9999",
                "give_up:1",
                {
                    "active": False,
                    "terminal_outcome": "failure",
                    "terminal_reason": "abandoned",
                    "terminal_completed_at": "2026-01-01T00:00:00Z",
                },
                {},
            ),
            ("directory", "0001", "directory", {"active": False}, {}),
        )
        for index, (action, code, event_id, updates, state_overrides) in enumerate(cases, 1):
            with self.subTest(action=action):
                state = {**base_state, **state_overrides}
                transition_id = f"{index:032x}"
                pending = {
                    "action": action,
                    "action_code": code,
                    "case_id": state["case_id"],
                    "source_stage": state["current_stage"],
                    "transition_id": transition_id,
                    "recording_file": f"transition-{transition_id}.wav",
                    "updates": updates,
                    "audio": {"kind": "prepared", "event_id": event_id},
                }

                engine._validate_prepared_pending_transition(state, pending)

        self.assertEqual(self.provider_calls, 0)

    def test_active_session_stays_pinned_when_a_new_revision_is_published(self):
        first = build_fixture_package(
            self.root / "pinned-v1.zip", adventure_id=FIXTURE_ID
        )
        second = build_fixture_package(
            self.root / "pinned-v2.zip", adventure_id=FIXTURE_ID, revision=2
        )
        self.store.import_packages([first])
        self.assertTrue(
            engine.start_prepared_adventure(
                FIXTURE_ID, output_wav=str(self.output)
            )
        )
        self.assertEqual(self.store.import_packages([second])[0][
            "publication_status"
        ], "published")

        self.assertEqual(engine.load_state()["prepared_revision"], 1)
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            providers = self._provider_boundaries()
            for provider in providers:
                provider.start()
                self.addCleanup(provider.stop)
            self.assertTrue(engine.handle_dial("2846", str(self.output)))
        self.assertEqual(engine.load_state()["prepared_revision"], 1)
        self.assertEqual(engine.load_state()["current_stage"], 1)
        self.assertEqual(self.provider_calls, 0)

    def test_missing_content_special_event_and_retired_theme_fail_locally(self):
        package = build_fixture_package(self.root / "one.zip")
        self.store.import_packages([package])
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            for provider_patch in self._provider_boundaries():
                provider_patch.start()
                self.addCleanup(provider_patch.stop)
            self.assertFalse(engine.handle_dial("4705", str(self.output)))
            report = (
                self.root / "prepared-adventure-support-report.txt"
            ).read_text(encoding="utf-8")
            self.assertIn("no_eligible_adventure", report)
            self.assertTrue(engine.handle_dial("0001", str(self.output)))
            self.assertFalse(
                engine.handle_dial("SURPRISE_CHRISTMAS", str(self.output))
            )
            self.assertFalse(engine.handle_dial("2101", str(self.output)))
        self.assertEqual(self.provider_calls, 0)

    def test_missing_or_corrupt_active_recording_preserves_game_state_and_lives(self):
        package = build_fixture_package(self.root / "one.zip")
        self.store.import_packages([package])
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            providers = self._provider_boundaries()
            for provider in providers:
                provider.start()
                self.addCleanup(provider.stop)
            self.assertTrue(engine.handle_dial("2701", str(self.output)))
            state_before = engine.load_state()
            pinned_audio = (
                self.root / "prepared_adventures" / FIXTURE_ID / "revisions"
                / str(state_before["prepared_revision"]) / "audio" / "wrong-1.wav"
            )
            pinned_audio.write_bytes(b"corrupt")

            self.assertFalse(engine.handle_dial("5555", str(self.output)))

        state_after = engine.load_state()
        self.assertEqual(state_after["current_stage"], state_before["current_stage"])
        self.assertEqual(state_after["lives_left"], state_before["lives_left"])
        report = (self.root / "prepared-adventure-support-report.txt").read_text(
            encoding="utf-8"
        )
        self.assertIn("playback_hash_mismatch", report)
        self.assertIn("Gameplay state: active", report)
        self.assertEqual(self.provider_calls, 0)

    def test_pending_transition_tampering_cannot_route_to_live_audio(self):
        package = build_fixture_package(self.root / "one.zip")
        self.store.import_packages([package])
        self.assertTrue(engine.handle_dial("2701", str(self.output)))
        state = engine.load_state()
        state["pending_transition"] = {
            "audio": {"kind": "call", "event_id": "opening"},
            "updates": {"active": False},
            "recording_file": "transition-" + "0" * 32 + ".wav",
            "transition_id": "0" * 32,
            "action": "pause",
            "action_code": "0404",
            "case_id": state["case_id"],
            "source_stage": state["current_stage"],
        }
        engine.save_state(state)
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            providers = self._provider_boundaries()
            for provider in providers:
                provider.start()
                self.addCleanup(provider.stop)
            self.assertFalse(engine.handle_dial("0404", str(self.output)))
        final_state = engine.load_state()
        self.assertTrue(final_state["active"])
        self.assertEqual(final_state["current_stage"], 0)
        self.assertEqual(final_state["lives_left"], 5)
        self.assertEqual(self.provider_calls, 0)


if __name__ == "__main__":
    unittest.main()
