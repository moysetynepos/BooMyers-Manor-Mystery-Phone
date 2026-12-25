import hashlib
import io
import json
import shutil
import tempfile
import threading
import unittest
import wave
from pathlib import Path

from mystery_phone import (
    audio_library,
    audio_mixer,
    prepared_adventures,
    storage_management,
)
from mystery_phone.prepared_fixture import build_fixture_package


class _Producer:
    def __init__(self, root):
        self.root = Path(root)
        self.batch_root = self.root / "batch_production"
        self.jobs_root = self.root / "preparation-progress"
        self._legacy_jobs_roots = (
            self.root / "jobs",
            self.batch_root / "jobs",
            self.batch_root / "preparation-progress",
        )
        self.phrase_jobs_root = self.batch_root / "phrase-jobs"
        self.sfx_jobs_root = self.batch_root / "sfx-jobs"
        self.auditions_root = self.batch_root / "auditions"
        self.cache_root = self.batch_root / "cache"
        self.speech_cache_root = self.batch_root / "speech_cache"
        self.music_cache_root = self.batch_root / "music_cache"
        for directory in (
            self.jobs_root,
            *self._legacy_jobs_roots,
            self.phrase_jobs_root,
            self.sfx_jobs_root,
            self.auditions_root,
            self.cache_root,
            self.speech_cache_root,
            self.music_cache_root,
            self.batch_root / "packages",
        ):
            directory.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._checkpoint_lock = threading.RLock()
        self._phrase_batch_lock = threading.RLock()
        self._sfx_batch_lock = threading.RLock()
        self._audition_lock = threading.RLock()
        self.invalidated_jobs = 0
        self.invalidated_audio = 0

    def _invalidate_job_list_cache(self):
        self.invalidated_jobs += 1

    def _save_phrase_batch_job(self, job):
        (self.phrase_jobs_root / f"{job['job_id']}.json").write_text(
            json.dumps(job),
            encoding="utf-8",
        )
        self._invalidate_job_list_cache()

    def _save_sfx_batch_job(self, job):
        (self.sfx_jobs_root / f"{job['job_id']}.json").write_text(
            json.dumps(job),
            encoding="utf-8",
        )
        self._invalidate_job_list_cache()

    def invalidate_audio_cache_validation(self):
        self.invalidated_audio += 1

    def _convert_sfx_mp3_to_master_wav(self, _content):
        raise AssertionError("No SFX conversion is expected in these tests.")


class StorageManagementTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(
            prefix="storage-management-test-"
        )
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = prepared_adventures.PreparedAdventureStore(
            self.root / "prepared_adventures"
        )
        self.producer = _Producer(self.root)
        self.manager = storage_management.StorageManager(
            self.root,
            self.store,
            self.producer,
            library=object(),
        )

    def _package(self, name, adventure_id):
        path = self.root.parent / f"{self.root.name}-{name}"
        self.addCleanup(path.unlink, missing_ok=True)
        return build_fixture_package(
            path,
            adventure_id=adventure_id,
        )

    def _add_installed_master(self, adventure_id, content=b"legacy master bytes"):
        with self.store._locked():
            registry = self.store._read_registry()
            revision_info = registry["adventures"][adventure_id]["revisions"]["1"]
            revision_root = (
                self.store.root / adventure_id / "revisions" / "1"
            )
            adventure_path = revision_root / "adventure.json"
            adventure = json.loads(adventure_path.read_text("utf-8"))
            adventure["original_masters"] = ["masters/original.wav"]
            adventure_path.write_text(
                json.dumps(
                    adventure,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
            master_path = revision_root / "masters" / "original.wav"
            master_path.parent.mkdir()
            master_path.write_bytes(content)
            installed_files = {
                path.relative_to(revision_root).as_posix(): path.read_bytes()
                for path in revision_root.rglob("*")
                if path.is_file() and path.name != "manifest.json"
            }
            manifest = {
                "package_schema_version": prepared_adventures.PACKAGE_SCHEMA_VERSION,
                "files": {
                    name: hashlib.sha256(data).hexdigest()
                    for name, data in sorted(installed_files.items())
                },
            }
            manifest_bytes = json.dumps(
                manifest,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            (revision_root / "manifest.json").write_bytes(manifest_bytes)
            revision_info["file_hashes"] = {
                path.relative_to(revision_root).as_posix():
                hashlib.sha256(path.read_bytes()).hexdigest()
                for path in revision_root.rglob("*")
                if path.is_file()
            }
            revision_info["installed_manifest_sha256"] = hashlib.sha256(
                manifest_bytes
            ).hexdigest()
            self.store._write_registry(registry)
        return revision_root / "audio" / "opening.wav", master_path

    def _save_job(self, job_id, status, *, kind="story"):
        directory = {
            "story": self.producer.jobs_root,
            "phrase": self.producer.phrase_jobs_root,
            "sfx": self.producer.sfx_jobs_root,
        }[kind]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{job_id}.json").write_text(
            json.dumps({
                "job_id": job_id,
                "status": status,
                "items": [],
                "plan_hash": "a" * 64,
            }),
            encoding="utf-8",
        )

    @staticmethod
    def _wav_bytes():
        stream = io.BytesIO()
        with wave.open(stream, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(24000)
            output.writeframes(b"\x00\x00" * 2400)
        return stream.getvalue()

    @staticmethod
    def _category(report, category_id):
        return next(
            item for item in report["categories"]
            if item["id"] == category_id
        )

    def test_breakdown_classifies_files_and_warns_at_backup_thresholds(self):
        package = self._package("installed.zip", "storage-installed")
        installed_result = self.store.import_packages([package])[0]
        self.assertEqual(installed_result["import_operation_status"], "imported")
        package_copy = self.producer.batch_root / "packages" / f"{'a' * 32}.zip"
        shutil.copyfile(package, package_copy)
        unimported = self._package("unimported.zip", "storage-unimported")
        shutil.copyfile(
            unimported,
            self.producer.batch_root / "packages" / f"{'b' * 32}.zip",
        )
        archive_file = self.root / "audio_library" / "recordings" / "local.wav"
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"archive")
        history = self.root / "adventure_history_ledger.json"
        history.write_bytes(b"history ledger")

        report = self.manager.breakdown()
        self.assertEqual(report["total_bytes"], sum(
            item["bytes"] for item in report["categories"]
        ))
        self.assertEqual(
            self._category(report, "installed_audio")["protection"],
            "Protected",
        )
        self.assertEqual(
            self._category(report, "imported_packages")["bytes"],
            package_copy.stat().st_size,
        )
        self.assertEqual(
            self._category(report, "unimported_packages")["bytes"],
            (self.producer.batch_root / "packages" / f"{'b' * 32}.zip").stat().st_size,
        )
        self.assertEqual(
            self._category(report, "sound_archive")["bytes"],
            archive_file.stat().st_size,
        )
        self.assertEqual(
            self._category(report, "core_state")["bytes"],
            history.stat().st_size
            + self.store.registry_path.stat().st_size
            + self.store.lock_path.stat().st_size,
        )

        filler = self.root / "test-results" / "sparse-backup-fixture.bin"
        filler.parent.mkdir(parents=True)
        with filler.open("wb") as output:
            output.truncate(int(3.6 * storage_management.GB))
        report = self.manager.breakdown()
        self.assertEqual(report["backup_warning_level"], "warning")
        with filler.open("wb") as output:
            output.truncate(int(4.1 * storage_management.GB))
        report = self.manager.breakdown()
        self.assertEqual(report["backup_warning_level"], "urgent")

    def test_unused_master_cleanup_preserves_playable_audio_archive_and_history(self):
        package = self._package("master-source.zip", "storage-masters")
        self.store.import_packages([package])
        playable, _master = self._add_installed_master("storage-masters")
        archive_file = self.root / "audio_library" / "clip.wav"
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"sound archive")
        history = self.root / "adventure_history_ledger.json"
        history.write_bytes(b"permanent history")
        preserved = {
            playable: playable.read_bytes(),
            archive_file: archive_file.read_bytes(),
            history: history.read_bytes(),
        }
        before = self.manager.breakdown()
        expected = before["cleanup_actions"]["unused_masters"]["reclaimable_bytes"]
        self.assertGreater(expected, 0)

        result = self.manager.cleanup("unused_masters", expected)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["bytes_reclaimed"], expected)
        revision_root = (
            self.store.root / "storage-masters" / "revisions" / "1"
        )
        self.assertFalse((revision_root / "masters").exists())
        adventure = json.loads(
            (revision_root / "adventure.json").read_text("utf-8")
        )
        self.assertEqual(adventure["original_masters"], [])
        revision_info = self.store._read_registry()["adventures"][
            "storage-masters"
        ]["revisions"]["1"]
        self.store._verify_installed_files(
            revision_root,
            revision_info["file_hashes"],
            "storage-masters",
            1,
        )
        self.assertEqual(
            self.store.resolve_event(
                "storage-masters", 1, "opening"
            ).read_bytes(),
            preserved[playable],
        )
        for path, content in preserved.items():
            self.assertEqual(path.read_bytes(), content)

    def test_legacy_registry_upgrade_prunes_masters_and_keeps_source_reimport_idempotent(self):
        package = self._package(
            "legacy-registry-source.zip",
            "storage-legacy-registry",
        )
        self.store.import_packages([package])
        playable, _master = self._add_installed_master(
            "storage-legacy-registry"
        )
        archive_file = self.root / "audio_library" / "recordings" / "legacy.wav"
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"sound archive")
        history = self.root / "adventure_history_ledger.json"
        self.assertTrue(history.is_file())
        preserved = {
            playable: playable.read_bytes(),
            archive_file: archive_file.read_bytes(),
            history: history.read_bytes(),
        }

        registry = json.loads(self.store.registry_path.read_text("utf-8"))
        revision_info = registry["adventures"]["storage-legacy-registry"][
            "revisions"
        ]["1"]
        legacy_revision_fields = {
            "content_sha256",
            "file_hashes",
            "validation_status",
            "publication_status",
            "imported_at",
            "required_event_count",
            "enabled",
        }
        registry["adventures"]["storage-legacy-registry"]["revisions"]["1"] = {
            key: value
            for key, value in revision_info.items()
            if key in legacy_revision_fields
        }
        self.assertEqual(
            set(
                registry["adventures"]["storage-legacy-registry"]["revisions"][
                    "1"
                ]
            ),
            legacy_revision_fields,
        )
        self.store.registry_path.write_text(
            json.dumps(registry, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        old_manifest_bytes = (
            self.store.root
            / "storage-legacy-registry"
            / "revisions"
            / "1"
            / "manifest.json"
        ).read_bytes()

        self.assertIsInstance(self.store.public_adventures(), list)
        self.assertTrue(
            self.store.resolve_event(
                "storage-legacy-registry",
                1,
                "opening",
            ).is_file()
        )

        before = self.manager.breakdown()
        expected = before["cleanup_actions"]["unused_masters"][
            "reclaimable_bytes"
        ]
        self.assertGreater(expected, 0)
        self.assertEqual(
            before["cleanup_actions"]["unused_masters"]["reclaimable_bytes"],
            _master.stat().st_size,
        )

        result = self.manager.cleanup("unused_masters", expected)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["bytes_reclaimed"], expected)
        revision_root = (
            self.store.root
            / "storage-legacy-registry"
            / "revisions"
            / "1"
        )
        self.assertFalse((revision_root / "masters").exists())
        self.assertEqual(
            json.loads((revision_root / "adventure.json").read_text("utf-8"))[
                "original_masters"
            ],
            [],
        )
        updated_manifest = json.loads(
            (revision_root / "manifest.json").read_text("utf-8")
        )
        self.assertNotIn("masters/original.wav", updated_manifest["files"])
        upgraded_revision_info = self.store._read_registry()["adventures"][
            "storage-legacy-registry"
        ]["revisions"]["1"]
        self.assertEqual(
            upgraded_revision_info["source_manifest_sha256"],
            hashlib.sha256(old_manifest_bytes).hexdigest(),
        )
        self.assertEqual(
            upgraded_revision_info["installed_manifest_sha256"],
            hashlib.sha256(
                (revision_root / "manifest.json").read_bytes()
            ).hexdigest(),
        )
        self.store._verify_installed_files(
            revision_root,
            upgraded_revision_info["file_hashes"],
            "storage-legacy-registry",
            1,
        )
        self.assertEqual(
            self.store.resolve_event(
                "storage-legacy-registry",
                1,
                "opening",
            ).read_bytes(),
            preserved[playable],
        )
        for path, content in preserved.items():
            self.assertEqual(path.read_bytes(), content)

        reimported = self.store.import_packages([package])[0]
        self.assertEqual(
            reimported["import_operation_status"],
            "already_available",
        )

    def test_preparation_progress_reports_do_not_block_job_snapshots(self):
        report_path = self.producer.jobs_root / "123456789012.json"
        report_path.write_text(
            json.dumps({
                "schema_version": 1,
                "job_id": "123456789012",
                "status": "in_progress",
                "stage": "queued",
                "elapsed_seconds": 0.0,
                "deadline_seconds": 1800,
                "updated_at": "2026-12-25T00:00:00+00:00",
            }),
            encoding="utf-8",
        )

        report = self.manager.breakdown()

        self.assertIn("cleanup_actions", report)
        report_path.write_text('{"schema_version": 1}', encoding="utf-8")
        with self.assertRaises(storage_management.StorageManagementError) as error:
            self.manager.breakdown()
        self.assertEqual(error.exception.code, "job_metadata_unavailable")

    def test_imported_zip_cleanup_keeps_unimported_and_paused_job_packages(self):
        package = self._package("source-imported.zip", "storage-package")
        self.store.import_packages([package])
        package_dir = self.producer.batch_root / "packages"
        removable = package_dir / f"{'c' * 32}.zip"
        protected = package_dir / f"{'d' * 32}.zip"
        unimported = package_dir / f"{'e' * 32}.zip"
        shutil.copyfile(package, removable)
        shutil.copyfile(package, protected)
        missing = self._package("source-unimported.zip", "not-installed")
        shutil.copyfile(missing, unimported)
        self._save_job(protected.stem, "paused")

        report = self.manager.breakdown()
        expected = report["cleanup_actions"]["imported_packages"]["reclaimable_bytes"]
        self.assertEqual(expected, removable.stat().st_size)
        self.assertEqual(
            self._category(report, "active_jobs")["protection"],
            "Protected",
        )

        result = self.manager.cleanup("imported_packages", expected)

        self.assertEqual(result["status"], "completed")
        self.assertFalse(removable.exists())
        self.assertTrue(protected.exists())
        self.assertTrue(unimported.exists())
        self.assertEqual(protected.read_bytes(), package.read_bytes())
        self.assertEqual(unimported.read_bytes(), missing.read_bytes())
        self.assertGreater(self.producer.invalidated_jobs, 0)

    def test_finished_cache_cleanup_preserves_active_paused_and_uncertain_resume_data(self):
        for status in ("queued", "paused", "billing_uncertain"):
            with self.subTest(status=status):
                temporary = tempfile.TemporaryDirectory()
                self.addCleanup(temporary.cleanup)
                root = Path(temporary.name)
                store = prepared_adventures.PreparedAdventureStore(
                    root / "prepared_adventures"
                )
                producer = _Producer(root)
                manager = storage_management.StorageManager(
                    root, store, producer, library=object()
                )
                cache = producer.cache_root / "clip.audio"
                cache.write_bytes(b"resume clip")
                self._save_job_in(root, producer, "f" * 32, status)
                before = manager.breakdown()
                self.assertEqual(
                    before["cleanup_actions"]["finished_caches"]["reclaimable_bytes"],
                    0,
                )
                result = manager.cleanup("finished_caches", 0)
                self.assertEqual(result["status"], "nothing_to_remove")
                self.assertEqual(cache.read_bytes(), b"resume clip")

        cache = self.producer.cache_root / "finished.audio"
        cache.write_bytes(b"finished cache clip")
        story = self._package("cache-preserve.zip", "cache-preserve-story")
        self.store.import_packages([story])
        playable = (
            self.store.root / "cache-preserve-story" / "revisions" / "1"
            / "audio" / "opening.wav"
        )
        archive_file = self.root / "audio_library" / "must-stay.wav"
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"must stay archive")
        history = self.root / "adventure_history_ledger.json"
        history.write_bytes(b"must stay history")
        protected_bytes = (playable.read_bytes(), archive_file.read_bytes(), history.read_bytes())
        report = self.manager.breakdown()
        expected = report["cleanup_actions"]["finished_caches"]["reclaimable_bytes"]
        result = self.manager.cleanup("finished_caches", expected)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(cache.exists())
        self.assertEqual(
            (playable.read_bytes(), archive_file.read_bytes(), history.read_bytes()),
            protected_bytes,
        )
        self.assertGreater(self.producer.invalidated_audio, 0)
        self.assertGreater(self.producer.invalidated_jobs, 0)

    def test_finished_phrase_temporary_clip_is_removed_only_after_archive_match(self):
        library = audio_library.AudioLibrary(
            self.root / "audio_library",
            low_space_min_bytes=0,
            seed=False,
        )
        manager = storage_management.StorageManager(
            self.root,
            self.store,
            self.producer,
            library,
        )
        content = self._wav_bytes()
        asset = library.add_recording(
            "phrase.archive-match",
            content,
            "phrase.wav",
            {
                "display_name": "Archived phrase",
                "category": "ambience",
                "themes": [],
                "characters": [],
                "description": "A locally archived phrase.",
                "intended_use": "Safe storage cleanup test.",
            },
        )
        job_id = "9" * 32
        temporary_clip = (
            self.producer.phrase_jobs_root
            / job_id
            / "returned-audio"
            / "00.audio"
        )
        temporary_clip.parent.mkdir(parents=True)
        temporary_clip.write_bytes(content)
        (self.producer.phrase_jobs_root / f"{job_id}.json").write_text(
            json.dumps({
                "job_id": job_id,
                "status": "completed",
                "items": [{
                    "status": "completed",
                    "returned_audio_sha256": hashlib.sha256(content).hexdigest(),
                    "asset_id": asset["id"],
                    "revision": asset["revision"],
                    "phrase_index": 0,
                }],
            }),
            encoding="utf-8",
        )
        archived = library.read_audio(
            asset["id"],
            kind="master",
            revision=asset["revision"],
        )
        self.assertEqual(
            audio_mixer._master_wav_bytes(
                audio_mixer._read_master_wav(content)
            ),
            archived,
        )

        report = manager.breakdown()
        expected = report["cleanup_actions"]["finished_caches"]["reclaimable_bytes"]
        self.assertEqual(expected, len(content))
        result = manager.cleanup("finished_caches", expected)

        self.assertEqual(result["status"], "completed")
        self.assertFalse(temporary_clip.exists())
        self.assertEqual(
            library.read_audio(
                asset["id"],
                kind="master",
                revision=asset["revision"],
            ),
            archived,
        )

    def test_finished_sfx_temporary_mp3_requires_exact_archived_conversion(self):
        library = audio_library.AudioLibrary(
            self.root / "audio_library",
            low_space_min_bytes=0,
            seed=False,
        )
        manager = storage_management.StorageManager(
            self.root,
            self.store,
            self.producer,
            library,
        )
        archived_source = self._wav_bytes()
        asset = library.add_recording(
            "sfx.archive-match",
            archived_source,
            "effect.wav",
            {
                "display_name": "Archived effect",
                "category": "ambience",
                "themes": [],
                "characters": [],
                "description": "A locally archived effect.",
                "intended_use": "Safe storage cleanup test.",
            },
        )
        archived = library.read_audio(
            asset["id"],
            kind="master",
            revision=asset["revision"],
        )
        raw_mp3 = b"locally saved MP3"
        self.producer._convert_sfx_mp3_to_master_wav = (
            lambda _raw: archived
        )
        job_id = "8" * 32
        temporary_clip = (
            self.producer.sfx_jobs_root
            / job_id
            / "returned-audio"
            / "00.mp3"
        )
        temporary_clip.parent.mkdir(parents=True)
        temporary_clip.write_bytes(raw_mp3)
        (self.producer.sfx_jobs_root / f"{job_id}.json").write_text(
            json.dumps({
                "job_id": job_id,
                "status": "completed",
                "items": [{
                    "status": "completed",
                    "returned_audio_sha256": hashlib.sha256(raw_mp3).hexdigest(),
                    "asset_id": asset["id"],
                    "revision": asset["revision"],
                    "effect_index": 0,
                }],
            }),
            encoding="utf-8",
        )

        report = manager.breakdown()
        expected = report["cleanup_actions"]["finished_caches"]["reclaimable_bytes"]
        self.assertEqual(expected, len(raw_mp3))
        result = manager.cleanup("finished_caches", expected)

        self.assertEqual(result["status"], "completed")
        self.assertFalse(temporary_clip.exists())
        self.assertEqual(
            library.read_audio(
                asset["id"],
                kind="master",
                revision=asset["revision"],
            ),
            archived,
        )

    @staticmethod
    def _save_job_in(root, producer, job_id, status):
        path = producer.jobs_root / f"{job_id}.json"
        path.write_text(
            json.dumps({
                "job_id": job_id,
                "status": status,
                "items": [],
                "plan_hash": "b" * 64,
            }),
            encoding="utf-8",
        )


if __name__ == "__main__":
    unittest.main()
