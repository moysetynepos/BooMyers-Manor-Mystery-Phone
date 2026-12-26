import hashlib
import io
import json
import shutil
import tempfile
import threading
import unittest
import wave
import zipfile
from pathlib import Path

from mystery_phone import (
    audio_library,
    audio_mixer,
    batch_producer,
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
        self.plans_root = self.batch_root / "plans"
        self.cache_root = self.batch_root / "cache"
        self.speech_cache_root = self.batch_root / "speech_cache"
        self.music_cache_root = self.batch_root / "music_cache"
        self.packages_root = self.batch_root / "packages"
        for directory in (
            self.jobs_root,
            *self._legacy_jobs_roots,
            self.phrase_jobs_root,
            self.sfx_jobs_root,
            self.auditions_root,
            self.plans_root,
            self.cache_root,
            self.speech_cache_root,
            self.music_cache_root,
            self.packages_root,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._checkpoint_lock = threading.RLock()
        self._phrase_batch_lock = threading.RLock()
        self._sfx_batch_lock = threading.RLock()
        self._audition_lock = threading.RLock()
        self._worker = None
        self._phrase_batch_worker = None
        self._sfx_batch_worker = None
        self._audition_worker = None
        self.invalidated_jobs = 0
        self.invalidated_audio = 0

    def _save_job(self, job):
        (self.jobs_root / f"{job['job_id']}.json").write_text(
            json.dumps(job),
            encoding="utf-8",
        )
        self._invalidate_job_list_cache()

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

    def _save_operator_audition(self, state):
        (self.auditions_root / f"{state['audition_id']}.json").write_text(
            json.dumps(state),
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

    def _package(self, name, adventure_id, *, event_kind="ordinary"):
        path = self.root.parent / f"{self.root.name}-{name}"
        self.addCleanup(path.unlink, missing_ok=True)
        return build_fixture_package(
            path,
            adventure_id=adventure_id,
            event_kind=event_kind,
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

    def _save_story_plan(self, job_id, status, plan=None, **fields):
        plan = dict(plan or {
            "speech_cache": {},
            "music_cache_by_cue": {},
            "reusable": {},
            "tts_models": {},
            "script": {},
            "music": [],
        })
        content = batch_producer._canonical_json(plan)
        plan_hash = batch_producer._sha256(content)
        (self.producer.plans_root / f"{plan_hash}.json").write_bytes(
            batch_producer._canonical_json({**plan, "plan_hash": plan_hash})
        )
        job = {
            "job_id": job_id,
            "status": status,
            "items": {},
            "plan_hash": plan_hash,
            **fields,
        }
        self.producer._save_job(job)
        return job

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

    def test_import_cleanup_removes_only_its_package_and_unprotected_caches(self):
        package = self._package("cleanup", "storage-import-cleanup")
        self.store.import_packages([package])
        playable_path, master_path = self._add_installed_master(
            "storage-import-cleanup",
            b"installed original master",
        )
        playable_before = playable_path.read_bytes()
        master_before = master_path.read_bytes()
        ledger_path = self.store.history_ledger_path
        ledger_before = ledger_path.read_bytes()
        archive_file = (
            self.root
            / "audio_library"
            / "recordings"
            / "kept-sound-archive.wav"
        )
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"sound archive recording")

        shared_key = "c" * 64
        target_only_key = "d" * 64

        def plan_for(*cache_keys):
            return {
                "speech_cache": {
                    f"stage:1\0{index}": {
                        "key_sha256": key,
                        "master_sha256": "e" * 64,
                        "telephone_sha256": "f" * 64,
                    }
                    for index, key in enumerate(cache_keys)
                },
                "music_cache_by_cue": {},
                "reusable": {},
                "tts_models": {},
                "script": {},
                "music": [],
                "multi_speaker_groups": {},
            }

        target_id = "1" * 32
        other_id = "2" * 32
        target = self._save_story_plan(
            target_id,
            "completed",
            plan_for(shared_key, target_only_key),
            import_status="ready",
            paths={"import_status": "ready"},
        )
        target["status"] = "completed"
        self.producer._save_job(target)
        other = self._save_story_plan(
            other_id,
            "paused",
            plan_for(shared_key),
        )
        other["status"] = "paused"
        self.producer._save_job(other)

        for key in (shared_key, target_only_key):
            for suffix in (".json", ".master.wav", ".telephone.wav"):
                (
                    self.producer.speech_cache_root
                    / f"{key}{suffix}"
                ).write_bytes(f"{key}{suffix}".encode("ascii"))
        package_path = self.producer.packages_root / f"{target_id}.zip"
        shutil.copyfile(package, package_path)
        cache_files = {
            path.name: path.read_bytes()
            for path in self.producer.speech_cache_root.iterdir()
        }

        cleanup = self.manager.cleanup_imported_story_job(target_id)

        self.assertTrue(cleanup["attempted"])
        self.assertTrue(cleanup["zip_deleted"])
        self.assertFalse(cleanup["caches_cleaned"])
        self.assertGreater(cleanup["bytes_freed"], 0)
        self.assertIn("another active or paused job", cleanup["deferred_reason"])
        self.assertFalse(package_path.exists())
        for suffix in (".json", ".master.wav", ".telephone.wav"):
            self.assertTrue(
                (
                    self.producer.speech_cache_root
                    / f"{shared_key}{suffix}"
                ).is_file()
            )
            self.assertFalse(
                (
                    self.producer.speech_cache_root
                    / f"{target_only_key}{suffix}"
                ).exists()
            )
        self.assertEqual(playable_path.read_bytes(), playable_before)
        self.assertEqual(master_path.read_bytes(), master_before)
        self.assertEqual(archive_file.read_bytes(), b"sound archive recording")
        self.assertEqual(ledger_path.read_bytes(), ledger_before)
        self.assertTrue(all(
            self.producer.speech_cache_root.joinpath(name).read_bytes() == content
            for name, content in cache_files.items()
            if name.startswith(shared_key)
        ))

    def test_import_cleanup_defers_when_install_status_is_not_ready(self):
        package = self._package("cleanup-not-ready", "storage-not-ready")
        self.store.import_packages([package])
        job_id = "3" * 32
        self._save_story_plan(
            job_id,
            "completed",
            paths={"import_status": "revision_conflict"},
        )
        package_path = self.producer.packages_root / f"{job_id}.zip"
        shutil.copyfile(package, package_path)

        cleanup = self.manager.cleanup_imported_story_job(job_id)

        self.assertTrue(cleanup["attempted"])
        self.assertFalse(cleanup["zip_deleted"])
        self.assertFalse(cleanup["caches_cleaned"])
        self.assertTrue(package_path.is_file())
        self.assertIn("not confirmed", cleanup["deferred_reason"])

    def test_cleanup_protects_and_then_removes_multi_speaker_cache_keys(self):
        turns = [
            {
                "speaker_id": "mara",
                "voice_id": "Achernar",
                "voice_effect": "none",
                "text": "The north gate is open.",
                "performance_direction": "Calm and precise.",
            },
            {
                "speaker_id": "inspector",
                "voice_id": "Puck",
                "voice_effect": "none",
                "text": "Then the road is clear.",
                "performance_direction": "Quietly urgent.",
            },
        ]
        model = "gemini-3.8-flash-tts"
        voices = {"mara": "Achernar", "inspector": "Puck"}
        group_key = batch_producer._multi_speech_cache_key(turns, model)
        group = {
            "turn_indices": [0, 1],
            "turn_count": 2,
            "model": model,
            "voice_effect": "none",
            "speakers": [
                {
                    "speaker_id": speaker_id,
                    "voice_id": voice_id,
                    "voice_effect": "none",
                    "tts_model": model,
                }
                for speaker_id, voice_id in voices.items()
            ],
            "speaker_voices": voices,
            "cache_key_sha256": group_key,
            "speech_cache": None,
        }
        plan = {
            "speech_cache": {},
            "music_cache_by_cue": {},
            "reusable": {},
            "tts_models": {
                "stage:1\0" + str(index): model
                for index in range(2)
            },
            "script": {"stage:1": turns},
            "music": [],
            "multi_speaker_groups": {"stage:1": [group]},
        }
        first_job_id = "4" * 32
        target = self._save_story_plan(
            first_job_id,
            "completed",
            plan,
            mode="mock",
            import_status="ready",
            paths={"import_status": "ready"},
            items={},
        )
        item_key = "speech-batch:stage:1:0-1"
        provider_turns = [
            {
                "speaker_id": turn["speaker_id"],
                "text": turn["text"],
                "direction": batch_producer._turn_tts_direction(turn),
            }
            for turn in turns
        ]
        generated_signature = batch_producer._sha256(
            batch_producer._canonical_json({
                "plan_hash": target["plan_hash"],
                "provider_kind": "mock",
                "item_key": item_key,
                "model": model,
                "text": " ".join(turn["text"] for turn in turns),
                "voice": batch_producer._canonical_json(
                    voices
                ).decode("utf-8"),
                "direction": "",
                "duration": None,
                "synthesis_kind": "multi_speaker_v1",
                "speaker_voice_map": voices,
                "turns": provider_turns,
            })
        )
        audio_content = b"generated mock synthesis cache"
        audio_digest = batch_producer._sha256(audio_content)
        target["items"] = {
            generated_signature: {
                "content_sha256": audio_digest,
                "status": "completed",
            }
        }
        self.producer._save_job(target)
        index_path = self.producer.cache_root / f"{generated_signature}.json"
        index_path.write_text(json.dumps({
            "content_sha256": audio_digest,
            "filename": f"{audio_digest}.audio",
        }), encoding="utf-8")
        audio_path = self.producer.cache_root / f"{audio_digest}.audio"
        audio_path.write_bytes(audio_content)
        speech_paths = [
            self.producer.speech_cache_root / f"{group_key}{suffix}"
            for suffix in (".json", ".master.wav", ".telephone.wav")
        ]
        for path in speech_paths:
            path.write_bytes(b"multi-speaker cached audio")

        package = self._package("multi-cache", "storage-multi-cache")
        self.store.import_packages([package])
        first_zip = self.producer.packages_root / f"{first_job_id}.zip"
        shutil.copyfile(package, first_zip)
        paused_id = "5" * 32
        paused = self._save_story_plan(
            paused_id,
            "paused",
            plan,
            mode="mock",
            import_status="not_ready",
            paths={"import_status": "not_ready"},
        )
        self.assertTrue(paused)

        deferred = self.manager.cleanup_imported_story_job(first_job_id)

        self.assertTrue(deferred["zip_deleted"])
        self.assertFalse(deferred["caches_cleaned"])
        self.assertTrue(index_path.is_file())
        self.assertTrue(audio_path.is_file())
        self.assertTrue(all(path.is_file() for path in speech_paths))

        paused["status"] = "completed"
        paused["import_status"] = "ready"
        paused["paths"] = {"import_status": "ready"}
        self.producer._save_job(paused)
        second_id = "6" * 32
        self._save_story_plan(
            second_id,
            "completed",
            plan,
            mode="mock",
            import_status="ready",
            paths={"import_status": "ready"},
            items=target["items"],
        )
        second_zip = self.producer.packages_root / f"{second_id}.zip"
        shutil.copyfile(package, second_zip)

        cleaned = self.manager.cleanup_imported_story_job(second_id)

        self.assertTrue(cleaned["zip_deleted"])
        self.assertTrue(cleaned["caches_cleaned"])
        self.assertFalse(index_path.exists())
        self.assertFalse(audio_path.exists())
        self.assertTrue(all(not path.exists() for path in speech_paths))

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

    def test_protected_phrase_and_sfx_jobs_do_not_lock_story_cache_roots(self):
        for kind, job_id in (("phrase", "5" * 32), ("sfx", "6" * 32)):
            self._save_job(job_id, "paused", kind=kind)
        caches = []
        for root, name, content in (
            (self.producer.cache_root, "completed.audio", b"mix"),
            (self.producer.speech_cache_root, "completed.master.wav", b"speech"),
            (self.producer.music_cache_root, "completed.wav", b"music"),
        ):
            path = root / name
            path.write_bytes(content)
            caches.append((path, len(content)))
        retained_report = self.producer.batch_root / "reports" / "retained.txt"
        retained_report.parent.mkdir()
        retained_report.write_bytes(b"history report")

        report = self.manager.breakdown()
        expected = sum(size for _path, size in caches)
        self.assertEqual(
            report["cleanup_actions"]["finished_caches"]["reclaimable_bytes"],
            expected,
        )
        self.assertEqual(
            self._category(report, "finished_artifacts")["bytes"],
            expected,
        )
        self.assertGreater(self._category(report, "job_history")["bytes"], 0)

        result = self.manager.cleanup("finished_caches", expected)

        self.assertEqual(result["status"], "completed")
        self.assertTrue(all(not path.exists() for path, _size in caches))
        self.assertTrue(
            (self.producer.phrase_jobs_root / f"{'5' * 32}.json").is_file()
        )
        self.assertTrue(
            (self.producer.sfx_jobs_root / f"{'6' * 32}.json").is_file()
        )

    def test_protected_story_job_only_locks_its_referenced_resume_caches(self):
        speech_key = "1" * 64
        music_key = "2" * 64
        cache_key = "3" * 64
        content_digest = "4" * 64
        speech_digest = "5" * 64
        music_digest = "6" * 64
        music_reference = {
            "key_sha256": music_key,
            "content_sha256": music_digest,
        }
        plan = {
            "speech_cache": {
                "correct:1\0turn": {
                    "key_sha256": speech_key,
                    "master_sha256": speech_digest,
                    "telephone_sha256": "7" * 64,
                },
            },
            "music_cache_by_cue": {"0": music_reference},
            "reusable": {},
            "tts_models": {},
            "script": {},
            "music": [{"music_cache": music_reference}],
        }
        self._save_story_plan(
            "a" * 32,
            "paused",
            plan,
            items={
                cache_key: {
                    "status": "completed",
                    "content_sha256": content_digest,
                },
            },
            adventure_title="A Safe Story Title",
        )
        protected_files = [
            self.producer.speech_cache_root / f"{speech_key}.json",
            self.producer.speech_cache_root / f"{speech_key}.master.wav",
            self.producer.speech_cache_root / f"{speech_key}.telephone.wav",
            self.producer.music_cache_root / f"{music_key}.json",
            self.producer.music_cache_root / f"{music_key}.wav",
            self.producer.cache_root / f"{cache_key}.json",
            self.producer.cache_root / f"{content_digest}.audio",
        ]
        for path in protected_files:
            path.write_bytes(b"protected")
        (self.producer.cache_root / f"{cache_key}.json").write_bytes(
            batch_producer._canonical_json({
                "content_sha256": content_digest,
                "filename": f"{content_digest}.audio",
            })
        )
        unrelated_files = []
        for root, name, content in (
            (self.producer.cache_root, "old-finished.audio", b"old mix"),
            (self.producer.speech_cache_root, "old-finished.wav", b"old speech"),
            (self.producer.music_cache_root, "old-finished.wav", b"old music"),
        ):
            path = root / name
            path.write_bytes(content)
            unrelated_files.append((path, len(content)))

        report = self.manager.breakdown()
        expected = sum(size for _path, size in unrelated_files)
        self.assertEqual(
            report["cleanup_actions"]["finished_caches"]["reclaimable_bytes"],
            expected,
        )
        self.assertEqual(
            self._category(report, "finished_artifacts")["bytes"],
            expected,
        )
        self.assertEqual(
            report["protected_jobs"][0]["title"],
            "A Safe Story Title",
        )
        self.assertTrue(report["protected_jobs"][0]["can_dismiss"])

        result = self.manager.cleanup("finished_caches", expected)

        self.assertEqual(result["status"], "completed")
        self.assertTrue(all(path.is_file() for path in protected_files))
        self.assertTrue(all(not path.exists() for path, _size in unrelated_files))

    def test_unreadable_protected_story_plan_fails_closed_over_all_cache_roots(self):
        self._save_job("b" * 32, "paused")
        cache_files = []
        for root, name in (
            (self.producer.cache_root, "resume.audio"),
            (self.producer.speech_cache_root, "resume.master.wav"),
            (self.producer.music_cache_root, "resume.wav"),
        ):
            path = root / name
            path.write_bytes(b"must stay")
            cache_files.append(path)

        report = self.manager.breakdown()

        self.assertEqual(
            report["cleanup_actions"]["finished_caches"]["reclaimable_bytes"],
            0,
        )
        self.assertEqual(
            self._category(report, "active_jobs")["bytes"],
            sum(path.stat().st_size for path in cache_files)
            + (self.producer.jobs_root / f"{'b' * 32}.json").stat().st_size,
        )
        self.assertTrue(all(path.exists() for path in cache_files))

    def test_continuable_interrupted_failed_job_keeps_all_referenced_caches_protected(self):
        job_id = "f" * 32
        limit_job_id = "e" * 32
        speech_key = "1" * 64
        music_key = "2" * 64
        music_digest = "3" * 64
        generated_key = "4" * 64
        generated_digest = "5" * 64
        plan = {
            "speech_cache": {
                "opening\0turn": {
                    "key_sha256": speech_key,
                    "master_sha256": "6" * 64,
                    "telephone_sha256": "7" * 64,
                },
            },
            "music_cache_by_cue": {
                "0": {
                    "key_sha256": music_key,
                    "content_sha256": music_digest,
                },
            },
            "reusable": {},
            "tts_models": {},
            "script": {},
            "music": [],
        }
        self._save_story_plan(
            job_id,
            "failed",
            plan,
            mode="execute",
            stop_reason_code="provider_timeout",
            items={
                generated_key: {"content_sha256": generated_digest},
            },
        )
        self._save_story_plan(
            limit_job_id,
            "failed",
            plan,
            mode="execute",
            stop_reason_code="request_limit_reached",
        )
        cache_files = [
            (
                self.producer.speech_cache_root
                / f"{speech_key}.master.wav"
            ),
            self.producer.music_cache_root / f"{music_key}.wav",
            self.producer.cache_root / f"{generated_digest}.audio",
        ]
        for path in cache_files:
            path.write_bytes(b"saved production cache")
        (self.producer.cache_root / f"{generated_key}.json").write_text(
            json.dumps({
                "content_sha256": generated_digest,
                "filename": f"{generated_digest}.audio",
            }),
            encoding="utf-8",
        )

        report = self.manager.breakdown()
        protected_jobs = {
            item["job_id"]: item for item in report["protected_jobs"]
        }
        for protected_job_id in (job_id, limit_job_id):
            with self.subTest(job_id=protected_job_id):
                protected = protected_jobs[protected_job_id]
                self.assertEqual(protected["status"], "failed")
                self.assertTrue(protected["can_dismiss"])
        self.assertEqual(
            report["cleanup_actions"]["finished_caches"]["reclaimable_bytes"],
            0,
        )
        self.assertTrue(all(path.is_file() for path in cache_files))

    def test_dismiss_stale_uncertain_story_unlocks_caches_without_touching_core_data(self):
        package = self._package("dismiss-installed.zip", "dismiss-installed")
        self.store.import_packages([package])
        playable = self.store.resolve_event("dismiss-installed", 1, "opening")
        archive_file = self.root / "audio_library" / "recordings" / "kept.wav"
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"permanent sound archive")
        history = self.store.history_ledger_path
        preserved = {
            playable: playable.read_bytes(),
            archive_file: archive_file.read_bytes(),
            history: history.read_bytes(),
        }
        speech_key = "8" * 64
        plan = {
            "speech_cache": {
                "correct:1\0turn": {
                    "key_sha256": speech_key,
                    "master_sha256": "9" * 64,
                    "telephone_sha256": "a" * 64,
                },
            },
            "music_cache_by_cue": {},
            "reusable": {},
            "tts_models": {},
            "script": {},
            "music": [],
        }
        job_id = "c" * 32
        self._save_story_plan(
            job_id,
            "billing_uncertain",
            plan,
            in_flight={"item_key_sha256": "d" * 64},
            items={
                "e" * 64: {"status": "billing_uncertain"},
                "f" * 64: {"status": "audio_ready_for_recovery"},
                "0" * 64: {"status": "in_progress"},
            },
        )
        protected_cache = self.producer.speech_cache_root / f"{speech_key}.master.wav"
        protected_cache.write_bytes(b"saved speech cache")

        before = self.manager.breakdown()
        self.assertEqual(
            before["protected_jobs"][0]["reason"],
            "Contains an uncertain provider item",
        )
        self.assertTrue(before["protected_jobs"][0]["can_dismiss"])

        result = self.manager.dismiss_job("story", job_id)

        dismissed = json.loads(
            (self.producer.jobs_root / f"{job_id}.json").read_text("utf-8")
        )
        self.assertEqual(dismissed["status"], "cancelled")
        self.assertIsNone(dismissed["in_flight"])
        self.assertTrue(dismissed["dismissed_by_owner"])
        self.assertTrue(all(
            item["status"] == "cancelled" and item["dismissed_by_owner"]
            for item in dismissed["items"].values()
        ))
        self.assertEqual(result["breakdown"]["protected_jobs"], [])
        expected = result["breakdown"]["cleanup_actions"]["finished_caches"][
            "reclaimable_bytes"
        ]
        self.assertEqual(expected, protected_cache.stat().st_size)

        cleanup = self.manager.cleanup("finished_caches", expected)

        self.assertEqual(cleanup["status"], "completed")
        self.assertFalse(protected_cache.exists())
        for path, content in preserved.items():
            self.assertEqual(path.read_bytes(), content)

    def test_dismiss_continuable_failed_execute_job_unlocks_its_cache(self):
        job_id = "d" * 32
        speech_key = "b" * 64
        self._save_story_plan(
            job_id,
            "failed",
            {
                "speech_cache": {
                    "opening\0turn": {
                        "key_sha256": speech_key,
                        "master_sha256": "c" * 64,
                        "telephone_sha256": "e" * 64,
                    },
                },
                "music_cache_by_cue": {},
                "reusable": {},
                "tts_models": {},
                "script": {},
                "music": [],
            },
            mode="execute",
            stop_reason_code="provider_timeout",
        )
        cache_file = (
            self.producer.speech_cache_root / f"{speech_key}.master.wav"
        )
        cache_file.write_bytes(b"recoverable paid cache")

        result = self.manager.dismiss_job("story", job_id)

        self.assertEqual(result["status"], "dismissed")
        self.assertEqual(result["breakdown"]["protected_jobs"], [])
        self.assertEqual(
            result["breakdown"]["cleanup_actions"]["finished_caches"][
                "reclaimable_bytes"
            ],
            cache_file.stat().st_size,
        )
        self.assertTrue(cache_file.exists())

    def test_dismiss_refuses_a_job_with_a_live_worker(self):
        job_id = "7" * 32
        self._save_job(job_id, "paused", kind="phrase")
        stop_worker = threading.Event()

        def wait_for_stop(_job_id):
            stop_worker.wait(5)

        worker = threading.Thread(target=wait_for_stop, args=(job_id,))
        self.producer._phrase_batch_worker = worker
        worker.start()
        self.addCleanup(stop_worker.set)
        self.addCleanup(worker.join, 5)

        report = self.manager.breakdown()
        protected = next(
            item for item in report["protected_jobs"]
            if item["job_id"] == job_id
        )
        self.assertFalse(protected["can_dismiss"])
        with self.assertRaises(storage_management.StorageManagementError) as error:
            self.manager.dismiss_job("phrase", job_id)
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(error.exception.code, "job_currently_running")
        stop_worker.set()
        worker.join(timeout=2)

    def test_dismissed_record_stays_protected_while_its_worker_is_live(self):
        job_id = "8" * 32
        self.producer._save_phrase_batch_job({
            "job_id": job_id,
            "status": "cancelled",
            "items": [],
            "dismissed_by_owner": True,
        })
        stop_worker = threading.Event()

        def wait_for_stop(_job_id):
            stop_worker.wait(5)

        worker = threading.Thread(target=wait_for_stop, args=(job_id,))
        self.producer._phrase_batch_worker = worker
        worker.start()
        self.addCleanup(stop_worker.set)
        self.addCleanup(worker.join, 5)

        protected = next(
            item for item in self.manager.breakdown()["protected_jobs"]
            if item["job_id"] == job_id
        )

        self.assertEqual(protected["reason"], "Currently running")
        self.assertFalse(protected["can_dismiss"])

    def test_protected_operator_audition_can_be_listed_and_dismissed(self):
        audition_id = "9" * 32
        self.producer._save_operator_audition({
            "audition_id": audition_id,
            "status": "billing_uncertain",
            "items": [{"status": "in_progress"}],
            "in_flight": {"item_index": 0},
        })

        report = self.manager.breakdown()
        audition = next(
            item for item in report["protected_jobs"]
            if item["kind"] == "audition"
        )
        self.assertEqual(audition["title"], "Operator voice audition")
        self.assertEqual(
            audition["reason"],
            "Contains an uncertain provider item",
        )
        self.assertTrue(audition["can_dismiss"])

        result = self.manager.dismiss_job("audition", audition_id)

        saved = json.loads(
            (self.producer.auditions_root / f"{audition_id}.json").read_text("utf-8")
        )
        self.assertEqual(saved["status"], "cancelled")
        self.assertTrue(saved["items"][0]["dismissed_by_owner"])
        self.assertEqual(result["breakdown"]["protected_jobs"], [])

    def test_unimported_package_listing_uses_history_and_special_metadata(self):
        removed_source = self._package("removed-source.zip", "removed-story")
        self.store.import_packages([removed_source])
        self.store.delete_adventure("removed-story", confirm=True)
        removed_zip = self.producer.packages_root / f"{'a' * 32}.zip"
        shutil.copyfile(removed_source, removed_zip)
        special_source = self._package(
            "legacy-special.zip",
            "legacy-special-story",
            event_kind="special",
        )
        special_zip = self.producer.packages_root / f"{'b' * 32}.zip"
        shutil.copyfile(special_source, special_zip)
        unreadable_zip = self.producer.packages_root / f"{'c' * 32}.zip"
        unreadable_zip.write_bytes(b"not a zip archive")

        report = self.manager.breakdown()
        packages = {
            item["filename"]: item for item in report["unimported_packages"]
        }

        self.assertEqual(len(packages), 3)
        self.assertEqual(
            packages[removed_zip.name]["status_note"],
            "Previously imported and removed from Adventure Library (kept in History Ledger)",
        )
        self.assertEqual(
            packages[special_zip.name]["status_note"],
            "Legacy special package (not currently in Adventure Library)",
        )
        self.assertEqual(
            packages[unreadable_zip.name]["title"],
            "Unreadable story ZIP",
        )
        self.assertEqual(
            packages[unreadable_zip.name]["status_note"],
            "Unreadable or incomplete ZIP archive",
        )
        self.assertEqual(
            packages[removed_zip.name]["title"],
            prepared_adventures._read_package(removed_source)[2]["metadata"]["title"],
        )

    def test_delete_unimported_zip_checks_identity_size_and_preserves_core_data(self):
        installed_source = self._package("still-installed.zip", "zip-still-installed")
        self.store.import_packages([installed_source])
        playable = self.store.resolve_event("zip-still-installed", 1, "opening")
        archive_file = self.root / "audio_library" / "kept.wav"
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"archive remains")
        history = self.store.history_ledger_path
        preserved = {
            playable: playable.read_bytes(),
            archive_file: archive_file.read_bytes(),
            history: history.read_bytes(),
        }
        unimported_source = self._package("unimported-source.zip", "not-installed")
        package_path = self.producer.packages_root / f"{'d' * 32}.zip"
        shutil.copyfile(unimported_source, package_path)
        expected = package_path.stat().st_size

        with self.assertRaises(storage_management.StorageManagementError) as mismatch:
            self.manager.delete_package(package_path.name, expected + 1)
        self.assertEqual(mismatch.exception.status, 409)
        with self.assertRaises(storage_management.StorageManagementError) as traversal:
            self.manager.delete_package("../escape.zip", expected)
        self.assertEqual(traversal.exception.status, 400)
        self.assertTrue(package_path.is_file())

        result = self.manager.delete_package(package_path.name, expected)

        self.assertEqual(result["status"], "deleted")
        self.assertEqual(result["bytes_deleted"], expected)
        self.assertFalse(package_path.exists())
        self.assertEqual(result["breakdown"]["unimported_packages"], [])
        self.assertGreater(self.producer.invalidated_jobs, 0)
        for path, content in preserved.items():
            self.assertEqual(path.read_bytes(), content)

    def test_delete_rejects_symlink_and_protected_job_package(self):
        target = self.root / "external.zip"
        target.write_bytes(b"external package")
        symlink = self.producer.packages_root / f"{'e' * 32}.zip"
        symlink.symlink_to(target)
        with self.assertRaises(storage_management.StorageManagementError):
            self.manager.delete_package(symlink.name, target.stat().st_size)
        self.assertTrue(target.is_file())
        symlink.unlink()

        job_id = "f" * 32
        protected_package = self.producer.packages_root / f"{job_id}.zip"
        shutil.copyfile(
            self._package("protected-package.zip", "protected-package"),
            protected_package,
        )
        self._save_job(job_id, "paused")
        with self.assertRaises(storage_management.StorageManagementError) as protected:
            self.manager.delete_package(
                protected_package.name,
                protected_package.stat().st_size,
            )
        self.assertEqual(protected.exception.status, 409)
        self.assertTrue(protected_package.is_file())

    def test_cleanup_cancelled_jobs_removes_only_safe_job_files(self):
        shared_plan = {
            "speech_cache": {},
            "music_cache_by_cue": {},
            "reusable": {},
            "tts_models": {},
            "script": {"source": "shared"},
            "music": [],
        }
        orphan_plan = {
            "speech_cache": {},
            "music_cache_by_cue": {},
            "reusable": {},
            "tts_models": {},
            "script": {"source": "orphan"},
            "music": [],
        }
        cancelled_id = "1" * 32
        dismissed_id = "2" * 32
        paused_id = "3" * 32
        completed_id = "4" * 32
        self._save_story_plan(
            cancelled_id,
            "cancelled",
            shared_plan,
        )
        self._save_story_plan(
            dismissed_id,
            "failed",
            orphan_plan,
            dismissed_by_owner=True,
        )
        self._save_story_plan(paused_id, "paused", shared_plan)
        self._save_story_plan(completed_id, "completed")

        reports_root = self.producer.batch_root / "reports"
        reports_root.mkdir(parents=True)
        reports = {
            reports_root / f"report-{job_id}.json": job_id.encode("ascii")
            for job_id in (cancelled_id, dismissed_id, paused_id, completed_id)
        }
        for path, content in reports.items():
            path.write_bytes(content)

        source = self._package("cancelled-cleanup-installed.zip", "kept-story")
        self.store.import_packages([source])
        playable = self.store.resolve_event("kept-story", 1, "opening")
        archive_file = self.root / "audio_library" / "kept.wav"
        archive_file.parent.mkdir(parents=True)
        archive_file.write_bytes(b"Sound Archive remains")
        active_game = self.root / "case_state.json"
        active_game.write_bytes(b"active gameplay remains")
        history = self.store.history_ledger_path
        protected_files = {
            path: path.read_bytes()
            for path in (playable, archive_file, active_game, history)
        }
        cancelled_jobs = {
            self.producer.jobs_root / f"{job_id}.json"
            for job_id in (cancelled_id, dismissed_id)
        }
        protected_jobs = {
            self.producer.jobs_root / f"{job_id}.json"
            for job_id in (paused_id, completed_id)
        }
        shared_plan_path = self.producer.plans_root / (
            batch_producer._sha256(batch_producer._canonical_json(shared_plan))
            + ".json"
        )
        orphan_plan_path = self.producer.plans_root / (
            batch_producer._sha256(batch_producer._canonical_json(orphan_plan))
            + ".json"
        )

        preview = self.manager.breakdown()
        expected = preview["cleanup_actions"]["cancelled_jobs"][
            "reclaimable_bytes"
        ]
        self.assertGreater(expected, 0)

        result = self.manager.cleanup("cancelled_jobs", expected)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["bytes_reclaimed"], expected)
        self.assertTrue(all(not path.exists() for path in cancelled_jobs))
        self.assertTrue(all(path.exists() for path in protected_jobs))
        self.assertFalse(orphan_plan_path.exists())
        self.assertTrue(shared_plan_path.exists())
        for job_id in (cancelled_id, dismissed_id):
            self.assertFalse((reports_root / f"report-{job_id}.json").exists())
        for job_id in (paused_id, completed_id):
            self.assertTrue((reports_root / f"report-{job_id}.json").exists())
        for path, content in protected_files.items():
            self.assertEqual(path.read_bytes(), content)

    def test_cleanup_cancelled_jobs_refuses_live_worker_and_changed_size(self):
        job_id = "5" * 32
        job = self._save_story_plan(
            job_id,
            "cancelled",
            dismissed_by_owner=True,
        )
        report_path = self.producer.batch_root / "reports" / f"{job_id}-report.json"
        report_path.parent.mkdir(parents=True)
        report_path.write_bytes(b"original report")
        job_path = self.producer.jobs_root / f"{job_id}.json"
        plan_path = self.producer.plans_root / f"{job['plan_hash']}.json"

        class _LiveWorker:
            @staticmethod
            def is_alive():
                return True

        self.producer._worker = _LiveWorker()
        with self.assertRaises(storage_management.StorageManagementError) as running:
            self.manager.cleanup("cancelled_jobs", 0)
        self.assertEqual(running.exception.status, 409)
        self.assertTrue(job_path.exists())
        self.assertTrue(report_path.exists())
        self.assertTrue(plan_path.exists())

        self.producer._worker = None
        expected = self.manager.breakdown()["cleanup_actions"]["cancelled_jobs"][
            "reclaimable_bytes"
        ]
        self.assertGreater(expected, 0)
        report_path.write_bytes(b"changed report size")
        with self.assertRaises(storage_management.StorageManagementError) as changed:
            self.manager.cleanup("cancelled_jobs", expected)
        self.assertEqual(changed.exception.status, 409)
        self.assertEqual(changed.exception.code, "storage_changed")
        self.assertTrue(job_path.exists())
        self.assertTrue(report_path.exists())
        self.assertTrue(plan_path.exists())

    def _create_real_plan_producer(self):
        library = audio_library.AudioLibrary(
            self.root / "audio_library",
            seed=False,
            low_space_min_bytes=0,
        )
        producer = batch_producer.BatchProducer(
            library,
            self.root,
            store=self.store,
        )
        package = self._package("cancelled-real-plan", "cancelled-real-plan")
        with zipfile.ZipFile(package) as source:
            adventure = json.loads(source.read("adventure.json"))
        plan = producer.create_plan(adventure)
        plan_path = producer.plans_root / f"{plan['plan_hash']}.json"
        descriptor = json.loads(plan_path.read_text(encoding="utf-8"))
        self.assertEqual(descriptor.get("plan_hash"), plan["plan_hash"])
        return library, producer, plan, plan_path

    def test_cancelled_cleanup_reclaims_real_unreferenced_plan_descriptor(self):
        library, producer, plan, plan_path = self._create_real_plan_producer()
        job_id = "9" * 32
        producer._save_job({
            "job_id": job_id,
            "status": "cancelled",
            "dismissed_by_owner": True,
            "plan_hash": plan["plan_hash"],
            "items": {},
        })
        manager = storage_management.StorageManager(
            self.root,
            self.store,
            producer,
            library=library,
        )

        expected = manager.breakdown()["cleanup_actions"]["cancelled_jobs"][
            "reclaimable_bytes"
        ]
        self.assertGreater(expected, plan_path.stat().st_size)
        result = manager.cleanup("cancelled_jobs", expected)

        self.assertEqual(result["status"], "completed")
        self.assertFalse(plan_path.exists())
        self.assertFalse((producer.jobs_root / f"{job_id}.json").exists())

    def test_cancelled_cleanup_reclaims_legacy_plan_without_embedded_hash(self):
        library, producer, plan, plan_path = self._create_real_plan_producer()
        descriptor = json.loads(plan_path.read_text(encoding="utf-8"))
        legacy_plan = {
            key: value
            for key, value in descriptor.items()
            if key != "plan_hash"
        }
        plan_path.write_bytes(batch_producer._canonical_json(legacy_plan))
        job_id = "6" * 32
        producer._save_job({
            "job_id": job_id,
            "status": "cancelled",
            "dismissed_by_owner": True,
            "plan_hash": plan["plan_hash"],
            "items": {},
        })
        manager = storage_management.StorageManager(
            self.root,
            self.store,
            producer,
            library=library,
        )

        expected = manager.breakdown()["cleanup_actions"]["cancelled_jobs"][
            "reclaimable_bytes"
        ]
        self.assertGreater(expected, plan_path.stat().st_size)
        result = manager.cleanup("cancelled_jobs", expected)

        self.assertEqual(result["status"], "completed")
        self.assertFalse(plan_path.exists())
        self.assertFalse((producer.jobs_root / f"{job_id}.json").exists())

    def test_cancelled_cleanup_preserves_real_plan_referenced_by_surviving_job(self):
        library, producer, plan, plan_path = self._create_real_plan_producer()
        cancelled_id = "8" * 32
        surviving_id = "7" * 32
        producer._save_job({
            "job_id": cancelled_id,
            "status": "cancelled",
            "dismissed_by_owner": True,
            "plan_hash": plan["plan_hash"],
            "items": {},
        })
        producer._save_job({
            "job_id": surviving_id,
            "status": "paused",
            "plan_hash": plan["plan_hash"],
            "items": {},
        })
        manager = storage_management.StorageManager(
            self.root,
            self.store,
            producer,
            library=library,
        )

        expected = manager.breakdown()["cleanup_actions"]["cancelled_jobs"][
            "reclaimable_bytes"
        ]
        manager.cleanup("cancelled_jobs", expected)

        self.assertTrue(plan_path.exists())
        self.assertFalse((producer.jobs_root / f"{cancelled_id}.json").exists())
        self.assertTrue((producer.jobs_root / f"{surviving_id}.json").exists())

    def test_local_gameplay_audio_is_protected_from_all_cleanup_actions(self):
        media_root = self.root / "media"
        media_root.mkdir()
        playback = media_root / "last_call.wav"
        playback.write_bytes(self._wav_bytes())

        report = self.manager.breakdown()
        core_state = self._category(report, "core_state")
        self.assertEqual(core_state["protection"], "Protected")
        self.assertGreaterEqual(core_state["bytes"], playback.stat().st_size)

        for action in storage_management.ACTION_IDS:
            with self.subTest(action=action):
                report = self.manager.breakdown()
                expected = report["cleanup_actions"][action]["reclaimable_bytes"]
                self.manager.cleanup(action, expected)
                self.assertTrue(playback.is_file())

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
