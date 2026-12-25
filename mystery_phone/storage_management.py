"""On-demand /data usage reporting and guarded owner cleanup actions."""

from contextlib import ExitStack
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import threading
import zipfile

try:
    from . import audio_mixer, batch_producer, prepared_adventures
except ImportError:
    import audio_mixer
    import batch_producer
    import prepared_adventures


LOGGER = logging.getLogger("boomyers_storage")
GB = 1000 ** 3
ACTIVE_STATUSES = {
    "queued",
    "running",
    "pause_requested",
    "paused",
    "billing_uncertain",
    "in_progress",
}
TERMINAL_STATUSES = {
    "cancelled",
    "completed",
    "failed",
    "needs_review",
    "permanent_failure",
}
FINISHED_CACHE_ROOTS = {"cache", "speech_cache", "music_cache"}
JOB_ID_PATTERN = re.compile(r"[a-f0-9]{32}\Z")
ACTION_IDS = {"unused_masters", "imported_packages", "finished_caches"}


class StorageManagementError(ValueError):
    def __init__(self, code, message, *, status=503, next_action=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.next_action = next_action or (
            "Preserve existing files and refresh Storage & Clean-Up before retrying."
        )


def _strict_json(data):
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    return json.loads(data, object_pairs_hook=object_pairs)


def _display_size(size):
    if size >= GB:
        return f"{size / GB:.2f} GB"
    return f"{size / (1000 ** 2):.1f} MB"


class StorageManager:
    def __init__(self, root, store, producer, library):
        self.root = Path(root)
        self.store = store
        self.producer = producer
        self.library = library
        self._operation_lock = threading.RLock()
        self._archive_cache_lock = threading.RLock()
        self._archive_identity_cache = {}

    def _producer_locks(self):
        for name in (
            "_lock",
            "_checkpoint_lock",
            "_phrase_batch_lock",
            "_sfx_batch_lock",
            "_audition_lock",
        ):
            lock = getattr(self.producer, name, None)
            if lock is not None and callable(getattr(lock, "__enter__", None)):
                yield lock

    def _snapshot_jobs(self):
        records = []
        roots = (
            ("story", (self.producer.jobs_root, *self.producer._legacy_jobs_roots)),
            ("phrase", (self.producer.phrase_jobs_root,)),
            ("sfx", (self.producer.sfx_jobs_root,)),
            ("audition", (self.producer.auditions_root,)),
        )
        seen = set()
        try:
            with ExitStack() as stack:
                for lock in self._producer_locks():
                    stack.enter_context(lock)
                for kind, job_roots in roots:
                    for directory in job_roots:
                        if not directory.exists():
                            continue
                        for path in directory.glob("*.json"):
                            identity = (kind, path.stem)
                            if identity in seen:
                                continue
                            seen.add(identity)
                            if path.is_symlink():
                                raise ValueError("unsafe production job metadata path")
                            job = _strict_json(path.read_text(encoding="utf-8"))
                            if not JOB_ID_PATTERN.fullmatch(path.stem):
                                if (
                                    kind == "story"
                                    and path.parent.name == "preparation-progress"
                                    and self._is_preparation_progress_snapshot(
                                        path, job
                                    )
                                ):
                                    continue
                                raise ValueError(
                                    "unsafe production job metadata path"
                                )
                            job_id = (
                                job.get("job_id", job.get("audition_id"))
                                if isinstance(job, dict)
                                else None
                            )
                            status = job.get("status") if isinstance(job, dict) else None
                            if (
                                job_id != path.stem
                                or not isinstance(status, str)
                                or not status
                            ):
                                raise ValueError("invalid production job metadata")
                            items = job.get("items", [])
                            if not isinstance(items, (list, dict)):
                                raise ValueError("invalid production job items")
                            item_values = (
                                items.values() if isinstance(items, dict) else items
                            )
                            has_uncertain_item = any(
                                isinstance(item, dict)
                                and item.get("status")
                                in {
                                    "billing_uncertain",
                                    "audio_ready_for_recovery",
                                    "in_progress",
                                }
                                for item in item_values
                            )
                            failure = (
                                job.get("failure")
                                if isinstance(job, dict)
                                else None
                            )
                            protected = (
                                status not in TERMINAL_STATUSES
                                or status in ACTIVE_STATUSES
                                or job.get("in_flight") is not None
                                or has_uncertain_item
                                or (
                                    isinstance(failure, dict)
                                    and failure.get("billing_uncertain") is True
                                )
                            )
                            records.append({
                                "kind": kind,
                                "job_id": job_id,
                                "job": job,
                                "path": path,
                                "protected": protected,
                            })
                for kind, directory in (
                    ("phrase", self.producer.phrase_jobs_root),
                    ("sfx", self.producer.sfx_jobs_root),
                ):
                    if not directory.exists():
                        continue
                    for path in directory.iterdir():
                        if (
                            path.is_dir()
                            and JOB_ID_PATTERN.fullmatch(path.name)
                            and (kind, path.name) not in seen
                        ):
                            raise ValueError("production artifacts have no readable job record")
        except StorageManagementError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as error:
            raise StorageManagementError(
                "job_metadata_unavailable",
                "Production job details could not be verified, so storage clean-up is paused.",
                next_action=(
                    "Keep all job files and resume caches. Restore the saved job metadata, "
                    "then refresh Storage & Clean-Up."
                ),
            ) from error
        return records

    @staticmethod
    def _is_preparation_progress_snapshot(path, snapshot):
        if not isinstance(snapshot, dict):
            return False
        job_id = snapshot.get("job_id")
        if (
            type(snapshot.get("schema_version")) is not int
            or snapshot["schema_version"] != 1
            or not isinstance(job_id, str)
            or not job_id
            or re.sub(r"[^A-Za-z0-9._-]", "_", job_id)[:100] != path.stem
            or not isinstance(snapshot.get("status"), str)
            or not snapshot["status"]
            or not isinstance(snapshot.get("stage"), str)
            or not snapshot["stage"]
            or type(snapshot.get("deadline_seconds")) is not int
            or type(snapshot.get("elapsed_seconds")) not in {int, float}
            or not isinstance(snapshot.get("updated_at"), str)
        ):
            return False
        return True

    def _walk_files(self):
        try:
            root_info = self.root.lstat()
        except FileNotFoundError:
            return []
        except OSError as error:
            raise StorageManagementError(
                "storage_root_unavailable",
                "BooMyers storage could not be inspected safely.",
            ) from error
        if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
            raise StorageManagementError(
                "storage_root_unsafe",
                "BooMyers storage is not a normal protected directory.",
            )
        files = []

        def onerror(error):
            raise error

        try:
            for current, directories, filenames in os.walk(
                self.root,
                topdown=True,
                followlinks=False,
                onerror=onerror,
            ):
                current_path = Path(current)
                for name in directories:
                    info = (current_path / name).lstat()
                    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                        raise ValueError("unsafe directory in BooMyers storage")
                for name in filenames:
                    path = current_path / name
                    info = path.lstat()
                    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                        raise ValueError("unsafe file in BooMyers storage")
                    files.append((
                        path,
                        path.relative_to(self.root),
                        info.st_size,
                    ))
        except (OSError, ValueError) as error:
            raise StorageManagementError(
                "storage_walk_incomplete",
                "BooMyers storage changed or contains an unreadable item; no clean-up was attempted.",
                next_action=(
                    "Do not remove files manually. Check local storage health and refresh "
                    "the breakdown before trying again."
                ),
            ) from error
        return files

    @staticmethod
    def _regular_file_signature(path):
        try:
            info = Path(path).lstat()
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode):
            return None
        return (
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
            getattr(info, "st_ino", None),
        )

    @staticmethod
    def _is_protected_job(record):
        return record["protected"]

    def _archive_identity(self, path):
        try:
            info = path.stat()
            signature = (
                info.st_mtime_ns,
                info.st_ctime_ns,
                info.st_size,
                getattr(info, "st_ino", None),
            )
        except OSError:
            return None
        with self._archive_cache_lock:
            cached = self._archive_identity_cache.get(os.fspath(path))
            if cached and cached[0] == signature:
                return cached[1]
        try:
            _files, _manifest, adventure, fingerprint = (
                prepared_adventures._read_package(path)
            )
            adventure_id, revision, _metadata = (
                prepared_adventures._validate_metadata(adventure)
            )
            identity = (adventure_id, revision, fingerprint)
        except Exception as error:
            LOGGER.warning(
                "Storage scan kept an unverifiable package error_type=%s.",
                type(error).__name__,
            )
            identity = None
        with self._archive_cache_lock:
            self._archive_identity_cache[os.fspath(path)] = (
                signature,
                identity,
            )
            if len(self._archive_identity_cache) > 256:
                self._archive_identity_cache.pop(
                    next(iter(self._archive_identity_cache))
                )
        return identity

    def _verified_master_candidates(self, files, registry):
        grouped = {}
        backup_files = []
        for path, relative, size in files:
            parts = relative.parts
            if (
                len(parts) >= 6
                and parts[:1] == ("prepared_adventures",)
                and parts[2] == "revisions"
                and parts[4] == "masters"
            ):
                grouped.setdefault((parts[1], parts[3]), []).append(
                    (path, size)
                )
            elif (
                len(parts) >= 7
                and parts[:2]
                == ("prepared_adventures", ".master-prune-backups")
                and prepared_adventures.ID_PATTERN.fullmatch(parts[2])
                and parts[3].isdecimal()
                and re.fullmatch(r"[a-f0-9]{16}", parts[4])
                and parts[5] == "masters"
            ):
                backup_files.append((parts[2], parts[3], path, size))
        eligible = set()
        invalid_revisions = set()
        for adventure_id, revision_text in grouped:
            revision_info = (
                registry.get("adventures", {})
                .get(adventure_id, {})
                .get("revisions", {})
                .get(revision_text)
            )
            if not isinstance(revision_info, dict):
                invalid_revisions.add((adventure_id, revision_text))
                continue
            try:
                revision = int(revision_text)
                revision_root, _manifest, _adventure = (
                    self.store._read_installed_adventure(
                        adventure_id,
                        revision,
                        revision_info,
                    )
                )
                self.store._verify_installed_files(
                    revision_root,
                    revision_info["file_hashes"],
                    adventure_id,
                    revision,
                )
            except (
                prepared_adventures.PreparedAdventureError,
                KeyError,
                OSError,
                TypeError,
                ValueError,
            ):
                invalid_revisions.add((adventure_id, revision_text))
                continue
            eligible.update(path for path, _size in grouped[(adventure_id, revision_text)])
        for adventure_id, revision_text, path, _size in backup_files:
            revision_info = (
                registry.get("adventures", {})
                .get(adventure_id, {})
                .get("revisions", {})
                .get(revision_text)
            )
            if not isinstance(revision_info, dict) or any(
                name.startswith("masters/")
                for name in revision_info.get("file_hashes", {})
            ):
                invalid_revisions.add((adventure_id, revision_text))
                continue
            try:
                revision = int(revision_text)
                revision_root, _manifest, _adventure = (
                    self.store._read_installed_adventure(
                        adventure_id,
                        revision,
                        revision_info,
                    )
                )
                self.store._verify_installed_files(
                    revision_root,
                    revision_info["file_hashes"],
                    adventure_id,
                    revision,
                )
            except (
                prepared_adventures.PreparedAdventureError,
                KeyError,
                OSError,
                TypeError,
                ValueError,
            ):
                invalid_revisions.add((adventure_id, revision_text))
                continue
            eligible.add(path)
        return eligible, len(invalid_revisions)

    def _verified_returned_audio(self, records):
        eligible = {}
        uncertain = 0
        for record in records:
            if (
                record["kind"] not in {"phrase", "sfx"}
                or record["protected"]
            ):
                continue
            job = record["job"]
            job_id = record["job_id"]
            items = job.get("items", [])
            if not isinstance(items, list):
                continue
            for item in items:
                if (
                    not isinstance(item, dict)
                    or item.get("status")
                    not in {"completed", "needs_review"}
                    or not isinstance(item.get("returned_audio_sha256"), str)
                    or not JOB_ID_PATTERN.fullmatch(job_id)
                    or type(item.get("revision")) is not int
                    or not isinstance(item.get("asset_id"), str)
                ):
                    continue
                if record["kind"] == "phrase":
                    index = item.get("phrase_index")
                    suffix = ".audio"
                    field = "phrase_index"
                else:
                    index = item.get("effect_index")
                    suffix = ".mp3"
                    field = "effect_index"
                if type(index) is not int or index < 0:
                    continue
                path = (
                    self.producer.phrase_jobs_root
                    if record["kind"] == "phrase"
                    else self.producer.sfx_jobs_root
                ) / job_id / "returned-audio" / f"{index:02d}{suffix}"
                cleanup_marker = item.get("returned_audio_cleanup")
                if cleanup_marker is not None and (
                    not isinstance(cleanup_marker, dict)
                    or set(cleanup_marker)
                    != {"status", "archived_content_sha256"}
                    or cleanup_marker.get("status") != "archived_and_verified"
                    or not re.fullmatch(
                        r"[a-f0-9]{64}",
                        str(cleanup_marker.get("archived_content_sha256", "")),
                    )
                ):
                    uncertain += 1
                    continue
                if cleanup_marker is not None and not path.exists():
                    try:
                        asset = self.library.get_asset(item["asset_id"])
                        asset_revision = next(
                            (
                                revision
                                for revision in asset.get("revisions", [])
                                if revision.get("revision") == item["revision"]
                            ),
                            None,
                        ) if isinstance(asset, dict) else None
                        archived = self.library.read_audio(
                            item["asset_id"],
                            kind="master",
                            revision=item["revision"],
                        )
                        if (
                            not isinstance(asset_revision, dict)
                            or hashlib.sha256(archived).hexdigest()
                            != cleanup_marker["archived_content_sha256"]
                            or cleanup_marker["archived_content_sha256"]
                            != asset_revision.get("content_sha256")
                        ):
                            uncertain += 1
                    except Exception as error:
                        LOGGER.warning(
                            "Storage scan could not verify a cleaned archived clip error_type=%s.",
                            type(error).__name__,
                        )
                        uncertain += 1
                    continue
                try:
                    info = path.lstat()
                    if not stat.S_ISREG(info.st_mode):
                        uncertain += 1
                        continue
                    raw = path.read_bytes()
                    if hashlib.sha256(raw).hexdigest() != item[
                        "returned_audio_sha256"
                    ]:
                        uncertain += 1
                        continue
                    asset = self.library.get_asset(item["asset_id"])
                    asset_revision = next(
                        (
                            revision
                            for revision in asset.get("revisions", [])
                            if revision.get("revision") == item["revision"]
                        ),
                        None,
                    ) if isinstance(asset, dict) else None
                    if not isinstance(asset_revision, dict):
                        uncertain += 1
                        continue
                    archived = self.library.read_audio(
                        item["asset_id"],
                        kind="master",
                        revision=item["revision"],
                    )
                    if (
                        hashlib.sha256(archived).hexdigest()
                        != asset_revision.get("content_sha256")
                    ):
                        uncertain += 1
                        continue
                    if record["kind"] == "phrase":
                        master = (
                            audio_mixer._master_wav_bytes(
                                audio_mixer._read_master_wav(raw)
                            )
                            if raw.startswith(b"RIFF")
                            else batch_producer._pcm_to_wav(raw)
                        )
                    else:
                        master = self.producer._convert_sfx_mp3_to_master_wav(raw)
                    if master != archived:
                        uncertain += 1
                        continue
                except Exception as error:
                    LOGGER.warning(
                        "Storage scan preserved an unverified returned clip error_type=%s.",
                        type(error).__name__,
                    )
                    uncertain += 1
                    continue
                eligible[path] = {
                    "record": record,
                    "item": item,
                    "archive_sha256": asset_revision["content_sha256"],
                }
        return eligible, uncertain

    def _breakdown(self):
        records = self._snapshot_jobs()
        files = self._walk_files()
        protected_jobs = {
            (record["kind"], record["job_id"])
            for record in records
            if self._is_protected_job(record)
        }
        protected_ids = {job_id for _kind, job_id in protected_jobs}
        protected_plan_hashes = {
            record["job"].get("plan_hash")
            for record in records
            if record["protected"]
            and isinstance(record["job"].get("plan_hash"), str)
        }
        raw_candidates, raw_uncertain = self._verified_returned_audio(records)
        candidate_masters = set()
        invalid_masters = 0
        unreadable_packages = 0
        imported_packages = set()
        package_classes = {}
        cache_cleanup_available = not protected_jobs
        size_by_category = {
            name: 0
            for name in (
                "installed_audio",
                "installed_masters",
                "imported_packages",
                "unimported_packages",
                "sound_archive",
                "active_jobs",
                "finished_artifacts",
                "core_state",
            )
        }
        with self.store._locked():
            registry = self.store._read_registry()
            candidate_masters, invalid_masters = self._verified_master_candidates(
                files,
                registry,
            )
            package_registry = registry.get("adventures", {})
            for path, relative, _size in files:
                parts = relative.parts
                if (
                    len(parts) == 3
                    and parts[:2]
                    == ("batch_production", "packages")
                    and path.suffix.lower() == ".zip"
                ):
                    if path.stem in protected_ids:
                        package_classes[path] = "active_jobs"
                        continue
                    identity = self._archive_identity(path)
                    if identity is None:
                        package_classes[path] = "unimported_packages"
                        unreadable_packages += 1
                        continue
                    adventure_id, revision, fingerprint = identity
                    revision_info = (
                        package_registry.get(adventure_id, {})
                        .get("revisions", {})
                        .get(str(revision))
                    )
                    if (
                        isinstance(revision_info, dict)
                        and revision_info.get("content_sha256") == fingerprint
                    ):
                        package_classes[path] = "imported_packages"
                        imported_packages.add(path)
                    else:
                        package_classes[path] = "unimported_packages"

        for path, relative, size in files:
            parts = relative.parts
            category = "core_state"
            if parts[0] == "prepared_adventures":
                if (
                    len(parts) >= 6
                    and parts[2] == "revisions"
                    and parts[4] == "masters"
                ):
                    category = "installed_masters"
                elif len(parts) >= 2 and parts[1] in {
                    ".master-prune-staging",
                    ".staging",
                }:
                    category = "finished_artifacts"
                elif (
                    len(parts) >= 7
                    and parts[1] == ".master-prune-backups"
                    and parts[5] == "masters"
                ):
                    category = "installed_masters"
                elif len(parts) >= 2 and parts[1] not in {
                    "registry.json",
                    ".registry.lock",
                }:
                    category = "installed_audio"
            elif parts[0] == "audio_library":
                category = "sound_archive"
            elif parts[0] in {
                "preparation-progress",
                "jobs",
                "generation-recovery",
                "test-results",
            }:
                job_id = path.stem
                category = (
                    "active_jobs"
                    if job_id in protected_ids
                    else "finished_artifacts"
                )
            elif parts[0] == "batch_production":
                if len(parts) >= 3 and parts[1] == "packages":
                    category = package_classes.get(path, "finished_artifacts")
                elif len(parts) >= 2 and parts[1] in FINISHED_CACHE_ROOTS:
                    category = (
                        "active_jobs"
                        if not cache_cleanup_available
                        else "finished_artifacts"
                    )
                elif len(parts) >= 2 and parts[1] in {
                    "phrase-jobs",
                    "sfx-jobs",
                    "auditions",
                    "preparation-progress",
                    "jobs",
                }:
                    job_id = (
                        parts[2]
                        if len(parts) > 3
                        else path.stem
                    )
                    category = (
                        "active_jobs"
                        if job_id in protected_ids
                        else "finished_artifacts"
                    )
                elif len(parts) >= 2 and parts[1] in {
                    "plans",
                    "phrase-plans",
                    "sfx-plans",
                }:
                    category = (
                        "active_jobs"
                        if path.stem in protected_plan_hashes
                        else "finished_artifacts"
                    )
                else:
                    category = "finished_artifacts"
            size_by_category[category] += size

        total = sum(size_by_category.values())
        reclaimable_masters = sum(
            size
            for path, _relative, size in files
            if path in candidate_masters
        )
        reclaimable_packages = sum(
            size
            for path, _relative, size in files
            if path in imported_packages
        )
        cache_candidates = {
            path
            for path, relative, _size in files
            if (
                len(relative.parts) >= 2
                and relative.parts[0] == "batch_production"
                and relative.parts[1] in FINISHED_CACHE_ROOTS
                and cache_cleanup_available
            )
        }
        reclaimable_cache_artifacts = cache_candidates | set(raw_candidates)
        reclaimable_caches = sum(
            size
            for path, _relative, size in files
            if path in reclaimable_cache_artifacts
        )
        categories = [
            ("installed_audio", "Installed Stories (Playable Audio)", "Protected",
             "Installed story files other than unused master copies."),
            ("installed_masters", "Installed Stories — Unused Master Copies",
             "Reclaimable", "Installed master files are not used for gameplay."),
            ("imported_packages", "Already-Imported Story ZIPs", "Reclaimable",
             "Only ZIPs whose exact source content is installed and verified."),
            ("unimported_packages", "Unimported Story ZIPs", "Protected",
             "Unimported or unverifiable story packages are never removed."),
            ("sound_archive", "The Sound Archive", "Protected",
             "All recordings, catalogue metadata, and archive temporary files."),
            ("active_jobs", "Active / Paused / Uncertain Production Jobs & Resume Caches",
             "Protected", "Includes checkpoints and all caches while any job may resume."),
            ("finished_artifacts", "Finished Job Caches & Temporary Artefacts",
             "Reclaimable", "Reports and job records remain unless explicitly listed as safe."),
            ("core_state", "History Ledger & Core App State", "Protected",
             "Includes the permanent History Ledger and protected application state."),
        ]
        candidate_sizes = {
            "unused_masters": reclaimable_masters,
            "imported_packages": reclaimable_packages,
            "finished_caches": reclaimable_caches,
        }
        categories_result = []
        for key, title, protection, description in categories:
            size = size_by_category[key]
            eligible = candidate_sizes.get(key, 0)
            if key == "finished_artifacts":
                eligible = reclaimable_caches
            if key == "installed_masters":
                eligible = reclaimable_masters
            categories_result.append({
                "id": key,
                "title": title,
                "bytes": size,
                "size": _display_size(size),
                "protection": protection,
                "description": description,
                "reclaimable_bytes": eligible,
                "reclaimable_size": _display_size(eligible),
            })

        if total > 4 * GB:
            warning = (
                f"Urgent backup warning: BooMyers alone uses {_display_size(total)}. "
                "Home Assistant Cloud full backups have a 5 GB ceiling, and Home "
                "Assistant data and other add-ons also count."
            )
        elif total > int(3.5 * GB):
            warning = (
                f"Backup warning: BooMyers uses {_display_size(total)}. "
                "Home Assistant Cloud full backups have a 5 GB ceiling, including "
                "Home Assistant data and other add-ons."
            )
        else:
            warning = (
                f"BooMyers uses {_display_size(total)}. Home Assistant Cloud full "
                "backups have a 5 GB ceiling shared with Home Assistant data and "
                "other add-ons."
            )
        return {
            "total_bytes": total,
            "total_size": _display_size(total),
            "backup_warning": warning,
            "backup_warning_level": (
                "urgent" if total > 4 * GB
                else "warning" if total > int(3.5 * GB)
                else "normal"
            ),
            "categories": categories_result,
            "cleanup_actions": {
                action: {
                    "reclaimable_bytes": size,
                    "reclaimable_size": _display_size(size),
                }
                for action, size in candidate_sizes.items()
            },
            "unverified_items": (
                unreadable_packages + invalid_masters + raw_uncertain
            ),
        }

    def breakdown(self):
        with self._operation_lock:
            return self._breakdown()

    def _imported_package_candidates(self):
        records = self._snapshot_jobs()
        protected_story_ids = {
            record["job_id"]
            for record in records
            if record["kind"] == "story" and record["protected"]
        }
        with self.store._locked():
            registry = self.store._read_registry()
            files = self._walk_files()
            candidates = []
            for path, relative, size in files:
                if (
                    len(relative.parts) != 3
                    or relative.parts[:2]
                    != ("batch_production", "packages")
                    or path.suffix.lower() != ".zip"
                    or path.stem in protected_story_ids
                ):
                    continue
                identity = self._archive_identity(path)
                if identity is None:
                    continue
                adventure_id, revision, fingerprint = identity
                info = (
                    registry.get("adventures", {})
                    .get(adventure_id, {})
                    .get("revisions", {})
                    .get(str(revision))
                )
                if (
                    isinstance(info, dict)
                    and info.get("content_sha256") == fingerprint
                ):
                    candidates.append((path, size))
            return candidates

    def _cleanup_finished_caches(self, expected_bytes):
        records = self._snapshot_jobs()
        if any(record["protected"] for record in records):
            raise StorageManagementError(
                "resume_work_protected",
                "A production job may still need its saved clips or resume caches.",
                status=409,
                next_action=(
                    "Resume or safely finish the protected jobs first. No cache or "
                    "job audio was removed."
                ),
            )
        files = self._walk_files()
        raw_candidates, _uncertain = self._verified_returned_audio(records)
        cache_candidates = {
            path
            for path, relative, _size in files
            if (
                len(relative.parts) >= 2
                and relative.parts[0] == "batch_production"
                and relative.parts[1] in FINISHED_CACHE_ROOTS
            )
        }
        candidates = cache_candidates | set(raw_candidates)
        actual_size = sum(
            size for path, _relative, size in files if path in candidates
        )
        if actual_size != expected_bytes:
            raise StorageManagementError(
                "storage_changed",
                "The safe cache amount changed after the confirmation was shown.",
                status=409,
                next_action="Refresh Storage & Clean-Up and confirm the new amount.",
            )
        candidate_sizes = {
            path: size
            for path, _relative, size in files
            if path in candidates
        }
        candidate_signatures = {
            path: self._regular_file_signature(path)
            for path in candidates
        }
        if any(
            signature is None
            or signature[0] != candidate_sizes[path]
            for path, signature in candidate_signatures.items()
        ):
            raise StorageManagementError(
                "storage_changed",
                "A cache file changed while clean-up was being prepared; nothing was removed.",
                status=409,
                next_action="Refresh Storage & Clean-Up and confirm the new amount.",
            )
        marked_jobs = {}
        for path, evidence in raw_candidates.items():
            if path not in candidates:
                continue
            evidence["item"]["returned_audio_cleanup"] = {
                "status": "archived_and_verified",
                "archived_content_sha256": evidence["archive_sha256"],
            }
            record = evidence["record"]
            marked_jobs[(record["kind"], record["job_id"])] = record
        for record in marked_jobs.values():
            saver_name = (
                "_save_phrase_batch_job"
                if record["kind"] == "phrase"
                else "_save_sfx_batch_job"
            )
            saver = getattr(self.producer, saver_name, None)
            if not callable(saver):
                raise StorageManagementError(
                    "job_metadata_unavailable",
                    "The archived clip was verified, but its cleanup status could not be saved; no temporary audio was removed.",
                    next_action="Keep the clip and job files, then refresh after production storage is healthy.",
                )
            try:
                saver(record["job"])
            except Exception as error:
                LOGGER.error(
                    "Storage cleanup could not save archived clip status error_type=%s.",
                    type(error).__name__,
                )
                raise StorageManagementError(
                    "job_metadata_unavailable",
                    "The archived clip was verified, but its cleanup status could not be saved; no temporary audio was removed.",
                    next_action="Keep the clip and job files, then refresh after production storage is healthy.",
                ) from error
        removed = 0
        failures = 0
        for path, _relative, size in files:
            if path not in candidates:
                continue
            if self._regular_file_signature(path) != candidate_signatures[path]:
                failures += 1
                continue
            try:
                path.unlink()
            except OSError:
                failures += 1
                continue
            removed += size
        for root in (
            self.producer.cache_root,
            self.producer.speech_cache_root,
            self.producer.music_cache_root,
        ):
            for current, directories, filenames in os.walk(root, topdown=False):
                if filenames:
                    continue
                for name in directories:
                    directory = Path(current) / name
                    try:
                        directory.rmdir()
                    except OSError:
                        pass
            try:
                root.rmdir()
            except OSError:
                pass
        self.producer.invalidate_audio_cache_validation()
        self.producer._invalidate_job_list_cache()
        return removed, failures

    def _cleanup_imported_packages(self, expected_bytes):
        with ExitStack() as stack:
            for lock in self._producer_locks():
                stack.enter_context(lock)
            records = self._snapshot_jobs()
            protected_story_ids = {
                record["job_id"]
                for record in records
                if record["kind"] == "story" and record["protected"]
            }
            with self.store._locked():
                registry = self.store._read_registry()
                files = self._walk_files()
                candidates = []
                for path, relative, size in files:
                    if (
                        len(relative.parts) != 3
                        or relative.parts[:2]
                        != ("batch_production", "packages")
                        or path.suffix.lower() != ".zip"
                        or path.stem in protected_story_ids
                    ):
                        continue
                    identity = self._archive_identity(path)
                    if identity is None:
                        continue
                    adventure_id, revision, fingerprint = identity
                    info = (
                        registry.get("adventures", {})
                        .get(adventure_id, {})
                        .get("revisions", {})
                        .get(str(revision))
                    )
                    if (
                        isinstance(info, dict)
                        and info.get("content_sha256") == fingerprint
                    ):
                        candidates.append((path, size, identity))
                if sum(size for _path, size, _identity in candidates) != expected_bytes:
                    raise StorageManagementError(
                        "storage_changed",
                        "The verified imported-package amount changed after confirmation.",
                        status=409,
                        next_action="Refresh Storage & Clean-Up and confirm the new amount.",
                    )
                signatures = {}
                for path, size, identity in candidates:
                    signature = self._regular_file_signature(path)
                    if (
                        signature is None
                        or signature[0] != size
                        or self._archive_identity(path) != identity
                    ):
                        raise StorageManagementError(
                            "storage_changed",
                            "A story ZIP changed while clean-up was being prepared; no package was removed.",
                            status=409,
                            next_action="Refresh Storage & Clean-Up and confirm the new amount.",
                        )
                    signatures[path] = signature
                removed = 0
                failures = 0
                for path, size, identity in candidates:
                    if (
                        self._regular_file_signature(path) != signatures[path]
                        or self._archive_identity(path) != identity
                    ):
                        failures += 1
                        continue
                    try:
                        path.unlink()
                    except OSError:
                        failures += 1
                        continue
                    removed += size
        self.producer._invalidate_job_list_cache()
        return removed, failures

    def cleanup(self, action, expected_reclaimable_bytes):
        with self._operation_lock:
            return self._cleanup(action, expected_reclaimable_bytes)

    def _cleanup(self, action, expected_reclaimable_bytes):
        if (
            action not in ACTION_IDS
            or isinstance(expected_reclaimable_bytes, bool)
            or not isinstance(expected_reclaimable_bytes, int)
            or expected_reclaimable_bytes < 0
        ):
            raise StorageManagementError(
                "invalid_cleanup_request",
                "Choose a supported clean-up action and refresh its exact size.",
                status=400,
            )
        preview = self._breakdown()
        expected = preview["cleanup_actions"][action]["reclaimable_bytes"]
        if expected != expected_reclaimable_bytes:
            raise StorageManagementError(
                "storage_changed",
                "The safe amount changed after the confirmation was shown.",
                status=409,
                next_action="Refresh Storage & Clean-Up and confirm the new amount.",
            )
        if expected == 0:
            return {
                "status": "nothing_to_remove",
                "bytes_reclaimed": 0,
                "summary": "No verified files are eligible for this action.",
                "breakdown": self._breakdown(),
            }
        failures = 0
        if action == "unused_masters":
            result = self.store.prune_unused_masters(
                expected_bytes=expected,
            )
            if result.get("status") == "stale":
                raise StorageManagementError(
                    "storage_changed",
                    "The verified master-copy amount changed before clean-up; no files were removed.",
                    status=409,
                    next_action="Refresh Storage & Clean-Up and confirm the new amount.",
                )
            removed = result["bytes_reclaimed"]
            failures += result.get("skipped", 0)
        elif action == "imported_packages":
            removed, failures = self._cleanup_imported_packages(expected)
        else:
            with ExitStack() as stack:
                for lock in self._producer_locks():
                    stack.enter_context(lock)
                removed, failures = self._cleanup_finished_caches(expected)
        fresh = self._breakdown()
        status = "completed" if failures == 0 and removed == expected else "partial"
        return {
            "status": status,
            "bytes_reclaimed": removed,
            "reclaimed_size": _display_size(removed),
            "summary": (
                f"Removed {_display_size(removed)} of the {_display_size(expected)} "
                "confirmed safe amount."
                if status == "partial"
                else f"Removed {_display_size(removed)}. Protected stories, archive, jobs, and history were left untouched."
            ),
            "breakdown": fresh,
        }


__all__ = ["StorageManagementError", "StorageManager"]
