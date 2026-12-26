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
from datetime import datetime, timezone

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
SHA256_PATTERN = re.compile(r"[a-f0-9]{64}\Z")
PACKAGE_FILENAME_PATTERN = re.compile(
    r"(?=.{5,254}\Z)[^/\\\x00-\x1f\x7f]+\.zip\Z"
)
ACTION_IDS = {
    "unused_masters",
    "imported_packages",
    "finished_caches",
    "cancelled_jobs",
}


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
                                not (
                                    status == "cancelled"
                                    and job.get("dismissed_by_owner") is True
                                )
                                and (
                                    status not in TERMINAL_STATUSES
                                    or status in ACTIVE_STATUSES
                                    or job.get("in_flight") is not None
                                    or has_uncertain_item
                                    or (
                                        status == "failed"
                                        and job.get("mode") == "execute"
                                        and job.get("stop_reason_code")
                                        in batch_producer.CONTINUABLE_STOP_REASON_CODES
                                    )
                                    or (
                                        isinstance(failure, dict)
                                        and failure.get("billing_uncertain") is True
                                    )
                                )
                            )
                            record = {
                                "kind": kind,
                                "job_id": job_id,
                                "job": job,
                                "path": path,
                                "protected": protected,
                            }
                            if (
                                status == "cancelled"
                                and job.get("dismissed_by_owner") is True
                                and self._worker_activity(record) is not False
                            ):
                                record["protected"] = True
                            records.append(record)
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

    def _worker_activity(self, record):
        worker_name = {
            "story": "_worker",
            "phrase": "_phrase_batch_worker",
            "sfx": "_sfx_batch_worker",
            "audition": "_audition_worker",
        }[record["kind"]]
        worker = getattr(self.producer, worker_name, None)
        if worker is None:
            return False
        try:
            if not worker.is_alive():
                return False
        except Exception:
            return None
        args = getattr(worker, "_args", None)
        if isinstance(args, tuple) and args:
            return args[0] == record["job_id"]
        return None

    @staticmethod
    def _updated_at(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                return datetime.fromtimestamp(
                    value,
                    tz=timezone.utc,
                ).isoformat(timespec="seconds")
            except (OverflowError, OSError, ValueError):
                return None
        if isinstance(value, str):
            value = " ".join(value.split())
            return value[:80] or None
        return None

    def _public_protected_job(self, record):
        job = record["job"]
        status = job["status"]
        worker_activity = self._worker_activity(record)
        items = job.get("items", [])
        item_values = items.values() if isinstance(items, dict) else items
        uncertain = (
            status == "billing_uncertain"
            or job.get("in_flight") is not None
            or any(
                isinstance(item, dict)
                and item.get("status")
                in {"billing_uncertain", "audio_ready_for_recovery", "in_progress"}
                for item in item_values
            )
            or (
                isinstance(job.get("failure"), dict)
                and job["failure"].get("billing_uncertain") is True
            )
        )
        if worker_activity is True:
            reason = "Currently running"
        elif uncertain:
            reason = "Contains an uncertain provider item"
        elif status in {"paused", "pause_requested"}:
            reason = "Paused waiting to resume"
        else:
            reason = "Interrupted / incomplete"

        title = {
            "story": job.get("adventure_title"),
            "phrase": "Reusable voice phrase batch",
            "sfx": "Sound-effects batch",
            "audition": "Operator voice audition",
        }[record["kind"]]
        if not isinstance(title, str) or not title.strip():
            title = {
                "story": "Story production job",
                "phrase": "Reusable voice phrase batch",
                "sfx": "Sound-effects batch",
                "audition": "Operator voice audition",
            }[record["kind"]]
        title = " ".join(title.split())[:120]
        return {
            "kind": record["kind"],
            "job_id": record["job_id"],
            "title": title,
            "status": status,
            "updated_at": self._updated_at(job.get("updated_at")),
            "reason": reason,
            "can_dismiss": worker_activity is False,
        }

    def _protected_cache_files(self, records, files):
        protected_story_jobs = [
            record
            for record in records
            if record["kind"] == "story" and record["protected"]
        ]
        files_by_relative = {
            relative.as_posix(): path.resolve()
            for path, relative, _size in files
        }
        all_cache_files = {
            path.resolve()
            for path, relative, _size in files
            if (
                len(relative.parts) >= 2
                and relative.parts[0] == "batch_production"
                and relative.parts[1] in FINISHED_CACHE_ROOTS
            )
        }
        if not protected_story_jobs:
            return set()

        protected = set()
        try:
            for record in protected_story_jobs:
                protected.update(self._story_cache_files(record, files_by_relative))
        except Exception as error:
            LOGGER.warning(
                "Storage scan protected all story caches because resume references "
                "could not be verified error_type=%s.",
                type(error).__name__,
            )
            return all_cache_files
        return protected

    def _story_cache_files(self, record, files_by_relative):
        job = record["job"]
        plan_hash = job.get("plan_hash")
        if not isinstance(plan_hash, str) or not SHA256_PATTERN.fullmatch(plan_hash):
            raise ValueError("invalid story plan hash")
        plans_root = getattr(self.producer, "plans_root", None)
        if not isinstance(plans_root, (str, os.PathLike)):
            raise ValueError("story plan directory is unavailable")
        expected_batch_root = (self.root / "batch_production").resolve()
        if Path(self.producer.batch_root).resolve() != expected_batch_root:
            raise ValueError("production and storage roots do not match")
        if Path(plans_root).resolve() != expected_batch_root / "plans":
            raise ValueError("story plan directory is outside production storage")
        cache_roots = {}
        for name in ("cache", "speech_cache", "music_cache"):
            cache_root = Path(
                getattr(self.producer, f"{name}_root")
            ).resolve()
            if cache_root.resolve() != expected_batch_root / name:
                raise ValueError("story cache directory is outside production storage")
            cache_roots[name] = cache_root
        plan_path = Path(plans_root) / f"{plan_hash}.json"
        plan_info = plan_path.lstat()
        if not stat.S_ISREG(plan_info.st_mode):
            raise ValueError("story plan is not a regular file")
        plan = _strict_json(plan_path.read_text(encoding="utf-8"))
        if not batch_producer._plan_descriptor_matches_hash(plan, plan_hash):
            raise ValueError("story plan could not be validated")

        job_items = job.get("items", {})
        if not isinstance(job_items, dict):
            raise ValueError("story checkpoint cache items are invalid")
        cache_keys = set()

        def add_generated_cache_keys(item_key, model, text, voice, direction, duration):
            cache_keys.add(self._generated_cache_signature(
                job,
                item_key,
                model,
                text,
                voice,
                direction,
                duration,
            ))
            if job.get("mode") != "mock":
                cache_keys.add(self._generated_cache_signature(
                    job,
                    item_key,
                    model,
                    text,
                    voice,
                    direction,
                    duration,
                    provider_kind="provider",
                ))

        cached_digests = {}
        for key, item in job_items.items():
            if (
                not isinstance(key, str)
                or not SHA256_PATTERN.fullmatch(key)
                or not isinstance(item, dict)
            ):
                raise ValueError("story checkpoint cache key is invalid")
            cache_keys.add(key)
            digest = item.get("content_sha256")
            if digest is not None:
                if not isinstance(digest, str) or not SHA256_PATTERN.fullmatch(digest):
                    raise ValueError("story checkpoint cache digest is invalid")
                cached_digests[key] = digest

        speech_cache = plan.get("speech_cache", {})
        music_cache_by_cue = plan.get("music_cache_by_cue", {})
        reusable = plan.get("reusable", {})
        tts_models = plan.get("tts_models", {})
        scripts = plan.get("script")
        music = plan.get("music")
        multi_speaker_groups = plan.get("multi_speaker_groups", {})
        if (
            not isinstance(speech_cache, dict)
            or not isinstance(music_cache_by_cue, dict)
            or not isinstance(reusable, dict)
            or not isinstance(tts_models, dict)
            or not isinstance(scripts, dict)
            or not isinstance(music, list)
            or not isinstance(multi_speaker_groups, dict)
        ):
            raise ValueError("story plan cache references are incomplete")

        speech_keys = set()
        for turn_key, reference in speech_cache.items():
            cache_hashes_valid = all(
                isinstance(reference.get(field), str)
                and SHA256_PATTERN.fullmatch(reference[field])
                for field in ("master_sha256", "telephone_sha256")
            ) if isinstance(reference, dict) else False
            in_plan_cache_hit = (
                isinstance(reference, dict)
                and reference.get("in_plan_cache_hit") is True
            )
            if (
                not isinstance(turn_key, str)
                or not isinstance(reference, dict)
                or not isinstance(reference.get("key_sha256"), str)
                or not SHA256_PATTERN.fullmatch(reference["key_sha256"])
                or not (
                    cache_hashes_valid
                    or (
                        in_plan_cache_hit
                        and not {
                            "master_sha256",
                            "telephone_sha256",
                        }.intersection(reference)
                    )
                )
            ):
                raise ValueError("story speech cache reference is invalid")
            speech_keys.add(reference["key_sha256"])

        music_keys = set()
        for reference in music_cache_by_cue.values():
            if (
                not isinstance(reference, dict)
                or not isinstance(reference.get("key_sha256"), str)
                or not SHA256_PATTERN.fullmatch(reference["key_sha256"])
                or not isinstance(reference.get("content_sha256"), str)
                or not SHA256_PATTERN.fullmatch(reference["content_sha256"])
            ):
                raise ValueError("story music cache reference is invalid")
            music_keys.add(reference["key_sha256"])

        for cue_index, cue in enumerate(music):
            if not isinstance(cue, dict):
                raise ValueError("story music cue is invalid")
            reference = cue.get("music_cache")
            if reference is not None:
                if (
                    not isinstance(reference, dict)
                    or not isinstance(reference.get("key_sha256"), str)
                    or not SHA256_PATTERN.fullmatch(reference["key_sha256"])
                    or not isinstance(reference.get("content_sha256"), str)
                    or not SHA256_PATTERN.fullmatch(reference["content_sha256"])
                ):
                    raise ValueError("story music cache reference is invalid")
                music_keys.add(reference["key_sha256"])
            elif not cue.get("reuse"):
                model = cue.get("model")
                prompt = cue.get("prompt")
                duration = cue.get(
                    "synthesis_duration_seconds",
                    cue.get("duration_seconds"),
                )
                if (
                    not isinstance(model, str)
                    or not isinstance(prompt, str)
                    or not isinstance(duration, (int, float))
                    or isinstance(duration, bool)
                ):
                    raise ValueError("story music cache key cannot be determined")
                add_generated_cache_keys(
                    f"music:{cue_index}",
                    model,
                    prompt,
                    None,
                    "",
                    duration,
                )

        for event_id, turns in scripts.items():
            if not isinstance(event_id, str) or not isinstance(turns, list):
                raise ValueError("story script cache keys are invalid")
            for turn_index, turn in enumerate(turns):
                if not isinstance(turn, dict):
                    raise ValueError("story script turn is invalid")
                if turn.get("type") == "sfx":
                    continue
                turn_key = f"{event_id}\0{turn_index}"
                if reusable.get(turn_key):
                    continue
                model = tts_models.get(turn_key)
                if (
                    not isinstance(model, str)
                    or not isinstance(turn.get("text"), str)
                    or not isinstance(turn.get("voice_id"), str)
                ):
                    raise ValueError("story speech cache key cannot be determined")
                direction = batch_producer._turn_tts_direction(turn)
                speech_keys.add(
                    batch_producer.BatchProducer._speech_cache_key(turn, model)
                )
                add_generated_cache_keys(
                    f"speech:{event_id}:{turn_index}",
                    model,
                    turn["text"],
                    turn["voice_id"],
                    direction,
                    None,
                )

        for event_id, groups in multi_speaker_groups.items():
            turns = scripts.get(event_id)
            if not isinstance(event_id, str) or not isinstance(turns, list) or not isinstance(groups, list):
                raise ValueError("story multi-speaker cache references are invalid")
            for group in groups:
                indices = group.get("turn_indices") if isinstance(group, dict) else None
                model = group.get("model") if isinstance(group, dict) else None
                cache_key = group.get("cache_key_sha256") if isinstance(group, dict) else None
                speaker_voices = group.get("speaker_voices") if isinstance(group, dict) else None
                if (
                    not isinstance(indices, list)
                    or len(indices) < 2
                    or any(type(index) is not int or not 0 <= index < len(turns) for index in indices)
                    or indices != list(range(indices[0], indices[0] + len(indices)))
                    or not isinstance(model, str)
                    or not isinstance(cache_key, str)
                    or not SHA256_PATTERN.fullmatch(cache_key)
                    or not isinstance(speaker_voices, dict)
                    or len(speaker_voices) != 2
                    or any(not isinstance(key, str) or not isinstance(value, str) for key, value in speaker_voices.items())
                ):
                    raise ValueError("story multi-speaker cache references are invalid")
                speech_keys.add(cache_key)
                reference = group.get("speech_cache")
                if reference is not None:
                    if (
                        not isinstance(reference, dict)
                        or reference.get("key_sha256") != cache_key
                        or not all(
                            isinstance(reference.get(field), str)
                            and SHA256_PATTERN.fullmatch(reference[field])
                            for field in ("master_sha256", "telephone_sha256")
                        )
                    ):
                        raise ValueError("story multi-speaker speech cache reference is invalid")
                grouped_turns = [turns[index] for index in indices]
                if any(not isinstance(turn, dict) for turn in grouped_turns):
                    raise ValueError("story multi-speaker turns are invalid")
                item_key = (
                    f"speech-batch:{event_id}:"
                    f"{indices[0]}-{indices[-1]}"
                )
                provider_turns = [
                    {
                        "speaker_id": turn["speaker_id"],
                        "text": turn["text"],
                        "direction": batch_producer._turn_tts_direction(turn),
                    }
                    for turn in grouped_turns
                ]
                signature_fields = {
                    "plan_hash": plan_hash,
                    "provider_kind": (
                        "mock"
                        if job.get("mode") == "mock"
                        else "gemini-v1"
                    ),
                    "item_key": item_key,
                    "model": model,
                    "text": " ".join(
                        turn["text"] for turn in grouped_turns
                    ),
                    "voice": batch_producer._canonical_json(
                        speaker_voices
                    ).decode("utf-8"),
                    "direction": "",
                    "duration": None,
                    "synthesis_kind": "multi_speaker_v1",
                    "speaker_voice_map": speaker_voices,
                    "turns": provider_turns,
                }
                cache_keys.add(
                    batch_producer._sha256(
                        batch_producer._canonical_json(signature_fields)
                    )
                )

        protected = set()
        for key in speech_keys:
            protected.update({
                cache_roots["speech_cache"] / f"{key}.json",
                cache_roots["speech_cache"] / f"{key}.master.wav",
                cache_roots["speech_cache"] / f"{key}.telephone.wav",
            })
        for key in music_keys:
            protected.update({
                cache_roots["music_cache"] / f"{key}.json",
                cache_roots["music_cache"] / f"{key}.wav",
            })
        for key in cache_keys:
            index_relative = f"batch_production/cache/{key}.json"
            index_path = files_by_relative.get(index_relative)
            digest = cached_digests.get(key)
            if index_path is not None:
                index = _strict_json(index_path.read_text(encoding="utf-8"))
                if (
                    not isinstance(index, dict)
                    or not isinstance(index.get("content_sha256"), str)
                    or not SHA256_PATTERN.fullmatch(index["content_sha256"])
                    or index.get("filename") != f"{index['content_sha256']}.audio"
                    or (digest is not None and digest != index["content_sha256"])
                ):
                    raise ValueError("story generated cache index is invalid")
                digest = index["content_sha256"]
            protected.add(cache_roots["cache"] / f"{key}.json")
            if digest is not None:
                protected.add(cache_roots["cache"] / f"{digest}.audio")
        return protected

    @staticmethod
    def _generated_cache_signature(
        job,
        item_key,
        model,
        text,
        voice,
        direction,
        duration,
        *,
        provider_kind=None,
    ):
        return batch_producer._sha256(batch_producer._canonical_json({
            "plan_hash": job["plan_hash"],
            "provider_kind": (
                provider_kind
                or ("mock" if job.get("mode") == "mock" else "gemini-v1")
            ),
            "item_key": item_key,
            "model": model,
            "text": text,
            "voice": voice,
            "direction": direction,
            "duration": duration,
        }))

    def _history_ledger_ids(self):
        path = getattr(
            self.store,
            "history_ledger_path",
            self.root / "adventure_history_ledger.json",
        )
        try:
            info = Path(path).lstat()
            if not stat.S_ISREG(info.st_mode):
                return set(), set()
            ledger = _strict_json(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return set(), set()
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as error:
            LOGGER.warning(
                "Storage scan could not inspect the History Ledger error_type=%s.",
                type(error).__name__,
            )
            return set(), set()
        if not isinstance(ledger, dict):
            return set(), set()
        entries = ledger.get("entries")
        ids = set(entries) if isinstance(entries, dict) else set()
        revisions = set()
        dismissed = ledger.get("dismissed_entries", [])
        if isinstance(dismissed, list):
            revisions.update(
                (item["adventure_id"], item["revision"])
                for item in dismissed
                if (
                    isinstance(item, dict)
                    and isinstance(item.get("adventure_id"), str)
                    and type(item.get("revision")) is int
                )
            )
        return ids, revisions

    @staticmethod
    def _valid_package_filename(filename):
        return (
            isinstance(filename, str)
            and filename not in {".zip", "..zip"}
            and Path(filename).name == filename
            and "/" not in filename
            and "\\" not in filename
            and PACKAGE_FILENAME_PATTERN.fullmatch(filename) is not None
        )

    def _unimported_package_details(self, files, package_classes):
        ledger_ids, ledger_revisions = self._history_ledger_ids()
        result = []
        for path, _relative, size in files:
            if package_classes.get(path) != "unimported_packages":
                continue
            filename = path.name
            if not self._valid_package_filename(filename):
                raise StorageManagementError(
                    "package_name_unsafe",
                    "A retained story ZIP has a filename that cannot be safely presented or removed.",
                    next_action="Keep the ZIP untouched and rename it to a plain basename ending in .zip before refreshing.",
                )
            details = self._archive_details(path)
            readable = details is not None
            adventure_id = details.get("adventure_id") if readable else None
            revision = details.get("revision") if readable else None
            if (
                readable
                and (
                    adventure_id in ledger_ids
                    or (adventure_id, revision) in ledger_revisions
                )
            ):
                status_note = (
                    "Previously imported and removed from Adventure Library "
                    "(kept in History Ledger)"
                )
            elif readable and details.get("event_kind") == "special":
                status_note = "Legacy special package (not currently in Adventure Library)"
            elif readable:
                status_note = "Not currently in Adventure Library"
            else:
                status_note = "Unreadable or incomplete ZIP archive"
            entry = {
                "filename": filename,
                "bytes": size,
                "size": _display_size(size),
                "title": (
                    details.get("title")
                    if readable and details.get("title")
                    else "Unreadable story ZIP"
                ),
                "status_note": status_note,
            }
            if readable:
                entry["adventure_id"] = adventure_id
                entry["revision"] = revision
            result.append(entry)
        return sorted(result, key=lambda entry: entry["filename"])

    def _archive_identity(self, path):
        details = self._archive_details(path)
        if details is None:
            return None
        return (
            details["adventure_id"],
            details["revision"],
            details["fingerprint"],
        )

    def _archive_details(self, path):
        try:
            info = path.lstat()
            signature = (
                info.st_mtime_ns,
                info.st_ctime_ns,
                info.st_size,
                getattr(info, "st_ino", None),
            )
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode):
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
            metadata = adventure.get("metadata", {})
            title = metadata.get("title") if isinstance(metadata, dict) else None
            if not isinstance(title, str) or not title.strip():
                title = None
            details = {
                "adventure_id": adventure_id,
                "revision": revision,
                "fingerprint": fingerprint,
                "event_kind": adventure.get("event_kind"),
                "title": " ".join(title.split())[:120] if title else None,
            }
        except Exception as error:
            LOGGER.warning(
                "Storage scan kept an unverifiable package error_type=%s.",
                type(error).__name__,
            )
            details = None
        with self._archive_cache_lock:
            self._archive_identity_cache[os.fspath(path)] = (
                signature,
                details,
            )
            if len(self._archive_identity_cache) > 256:
                self._archive_identity_cache.pop(
                    next(iter(self._archive_identity_cache))
                )
        return details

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

    def _cancelled_job_files(self, records, files):
        file_paths = {path for path, _relative, _size in files}
        cancelled = []
        cancelled_ids = set()
        for record in records:
            job = record["job"]
            status = job.get("status")
            if (
                record["kind"] != "story"
                or status in {"running", "paused", "completed"}
                or not (
                    status == "cancelled"
                    or job.get("dismissed_by_owner") is True
                )
                or record["protected"]
                or self._worker_activity(record) is not False
            ):
                continue
            path = record["path"]
            if path not in file_paths:
                continue
            cancelled.append(record)
            cancelled_ids.add(record["job_id"])

        candidates = {
            record["path"]
            for record in cancelled
        }
        if not cancelled:
            return candidates

        expected_reports_root = self.root / "batch_production" / "reports"
        reports_root = Path(
            getattr(self.producer, "reports_root", expected_reports_root)
        )
        if reports_root.resolve() != expected_reports_root.resolve():
            raise StorageManagementError(
                "storage_root_unsafe",
                "The story-job reports are outside their protected BooMyers storage directory.",
            )
        for path, relative, _size in files:
            if (
                len(relative.parts) == 3
                and relative.parts[:2] == ("batch_production", "reports")
                and any(job_id in path.name for job_id in cancelled_ids)
            ):
                candidates.add(path)

        remaining_plan_hashes = {
            record["job"].get("plan_hash")
            for record in records
            if record["job_id"] not in cancelled_ids
        }
        expected_plans_root = self.root / "batch_production" / "plans"
        plans_root = Path(
            getattr(self.producer, "plans_root", expected_plans_root)
        )
        if plans_root.resolve() != expected_plans_root.resolve():
            raise StorageManagementError(
                "storage_root_unsafe",
                "The story-job plans are outside their protected BooMyers storage directory.",
            )
        plans_root = expected_plans_root
        for record in cancelled:
            plan_hash = record["job"].get("plan_hash")
            if (
                not isinstance(plan_hash, str)
                or not SHA256_PATTERN.fullmatch(plan_hash)
                or plan_hash in remaining_plan_hashes
            ):
                continue
            plan_path = plans_root / f"{plan_hash}.json"
            if plan_path not in file_paths:
                continue
            try:
                plan = _strict_json(plan_path.read_text(encoding="utf-8"))
                if not batch_producer._plan_descriptor_matches_hash(plan, plan_hash):
                    continue
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as error:
                LOGGER.warning(
                    "Cancelled job cleanup preserved an unverified plan error_type=%s.",
                    type(error).__name__,
                )
                continue
            candidates.add(plan_path)
        return candidates

    def _production_worker_running(self):
        for name in (
            "_worker",
            "_phrase_batch_worker",
            "_sfx_batch_worker",
            "_audition_worker",
        ):
            worker = getattr(self.producer, name, None)
            if worker is None:
                continue
            try:
                if worker.is_alive():
                    return True
            except Exception as error:
                raise StorageManagementError(
                    "worker_status_unavailable",
                    "A production worker's status could not be verified, so cancelled-job cleanup was refused.",
                    status=409,
                    next_action="Wait for production activity to finish, then refresh Storage & Clean-Up.",
                ) from error
        return False

    def _breakdown(self):
        records = self._snapshot_jobs()
        files = self._walk_files()
        cancelled_job_candidates = self._cancelled_job_files(records, files)
        protected_records = [
            record for record in records if self._is_protected_job(record)
        ]
        protected_ids = {record["job_id"] for record in protected_records}
        protected_story_ids = {
            record["job_id"]
            for record in protected_records
            if record["kind"] == "story"
        }
        protected_plan_hashes = {
            record["job"].get("plan_hash")
            for record in records
            if record["protected"]
            and isinstance(record["job"].get("plan_hash"), str)
        }
        protected_cache_files = self._protected_cache_files(records, files)
        raw_candidates, raw_uncertain = self._verified_returned_audio(records)
        candidate_masters = set()
        invalid_masters = 0
        unreadable_packages = 0
        imported_packages = set()
        package_classes = {}
        reclaimable_cache_artifacts = set(raw_candidates)
        reclaimable_cache_artifacts.update(
            path
            for path, relative, _size in files
            if (
                len(relative.parts) >= 2
                and relative.parts[0] == "batch_production"
                and relative.parts[1] in FINISHED_CACHE_ROOTS
                and path not in protected_cache_files
            )
        )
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
                "job_history",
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
                    if path.stem in protected_story_ids:
                        package_classes[path] = "active_jobs"
                        continue
                    details = self._archive_details(path)
                    if details is None:
                        package_classes[path] = "unimported_packages"
                        unreadable_packages += 1
                        continue
                    adventure_id = details["adventure_id"]
                    revision = details["revision"]
                    fingerprint = details["fingerprint"]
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
        unimported_packages = self._unimported_package_details(
            files,
            package_classes,
        )

        for path, relative, size in files:
            parts = relative.parts
            if path in reclaimable_cache_artifacts:
                category = "finished_artifacts"
            elif path in protected_cache_files:
                category = "active_jobs"
            elif parts[0] == "prepared_adventures":
                if (
                    len(parts) >= 6
                    and parts[2] == "revisions"
                    and parts[4] == "masters"
                ):
                    category = "installed_masters"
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
                else:
                    category = "core_state"
            elif parts[0] == "media":
                category = "core_state"
            elif parts[0] == "audio_library":
                category = "sound_archive"
            elif parts[0] in {
                "preparation-progress",
                "jobs",
                "generation-recovery",
                "test-results",
            }:
                category = (
                    "active_jobs" if path.stem in protected_ids else "job_history"
                )
            elif parts[0] == "batch_production":
                if len(parts) >= 3 and parts[1] == "packages":
                    category = package_classes.get(path, "job_history")
                elif len(parts) >= 2 and parts[1] in FINISHED_CACHE_ROOTS:
                    category = "finished_artifacts"
                elif len(parts) >= 2 and parts[1] in {
                    "phrase-jobs",
                    "sfx-jobs",
                    "auditions",
                    "preparation-progress",
                    "jobs",
                }:
                    job_id = parts[2] if len(parts) > 3 else path.stem
                    category = (
                        "active_jobs" if job_id in protected_ids else "job_history"
                    )
                elif len(parts) >= 2 and parts[1] in {
                    "plans",
                    "phrase-plans",
                    "sfx-plans",
                }:
                    category = (
                        "active_jobs"
                        if path.stem in protected_plan_hashes
                        else "job_history"
                    )
                else:
                    category = "job_history"
            else:
                category = "core_state"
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
        reclaimable_caches = sum(
            size
            for path, _relative, size in files
            if path in reclaimable_cache_artifacts
        )
        reclaimable_cancelled_jobs = sum(
            size for path, _relative, size in files
            if path in cancelled_job_candidates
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
             "Protected", "Includes protected checkpoints, packages, and only their required resume caches."),
            ("finished_artifacts", "Finished Job Caches & Temporary Artefacts",
             "Reclaimable", "Only verified finished caches and duplicate clips already verified in The Sound Archive."),
            ("job_history", "Job History, Plans & Reports", "Protected",
             "Production records, plans, and reports are retained and are not included in clean-up totals."),
            ("core_state", "History Ledger & Core App State", "Protected",
             "Includes the permanent History Ledger, protected application state, and local gameplay audio."),
        ]
        candidate_sizes = {
            "unused_masters": reclaimable_masters,
            "imported_packages": reclaimable_packages,
            "finished_caches": reclaimable_caches,
            "cancelled_jobs": reclaimable_cancelled_jobs,
        }
        categories_result = []
        for key, title, protection, description in categories:
            size = size_by_category[key]
            eligible = candidate_sizes.get(key, 0)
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
            "protected_jobs": [
                self._public_protected_job(record)
                for record in sorted(
                    protected_records,
                    key=lambda item: (item["kind"], item["job_id"]),
                )
            ],
            "unimported_packages": unimported_packages,
            "unverified_items": (
                unreadable_packages + invalid_masters + raw_uncertain
            ),
        }

    def breakdown(self):
        with self._operation_lock:
            return self._breakdown()

    def dismiss_job(self, kind, job_id):
        if (
            not isinstance(kind, str)
            or kind not in {"story", "phrase", "sfx", "audition"}
            or not isinstance(job_id, str)
            or not JOB_ID_PATTERN.fullmatch(job_id)
        ):
            raise StorageManagementError(
                "invalid_job_dismissal",
                "Choose a valid production job before dismissing it.",
                status=400,
            )
        with self._operation_lock:
            with ExitStack() as stack:
                for lock in self._producer_locks():
                    stack.enter_context(lock)
                records = self._snapshot_jobs()
                record = next(
                    (
                        item for item in records
                        if item["kind"] == kind and item["job_id"] == job_id
                    ),
                    None,
                )
                if record is None:
                    raise StorageManagementError(
                        "job_not_found",
                        "The saved production job could not be found.",
                        status=404,
                        next_action="Refresh Storage & Clean-Up and select a job that is still protected.",
                    )
                if not record["protected"]:
                    raise StorageManagementError(
                        "job_not_protected",
                        "This production job is no longer protected and was not changed.",
                        status=409,
                        next_action="Refresh Storage & Clean-Up before choosing another action.",
                    )
                if self._worker_activity(record) is not False:
                    raise StorageManagementError(
                        "job_currently_running",
                        "This job may still be executing in a live worker and cannot be dismissed yet.",
                        status=409,
                        next_action="Wait for its worker to stop, refresh Storage & Clean-Up, and try again.",
                    )
                job = record["job"]
                job["status"] = "cancelled"
                job["stage"] = "cancelled"
                job["outcome"] = "cancelled"
                job["in_flight"] = None
                job["cancel_requested"] = True
                job["dismissed_by_owner"] = True
                job["next_action"] = (
                    "Dismissed by the owner. This job will not resume; installed "
                    "stories, The Sound Archive, and the History Ledger are unchanged."
                )
                items = job.get("items", [])
                item_values = items.values() if isinstance(items, dict) else items
                for item in item_values:
                    if (
                        isinstance(item, dict)
                        and item.get("status") in {
                            "queued",
                            "pending",
                            "in_progress",
                            "billing_uncertain",
                            "audio_ready_for_recovery",
                        }
                    ):
                        item["status"] = "cancelled"
                        item["dismissed_by_owner"] = True
                saver_name = {
                    "story": "_save_job",
                    "phrase": "_save_phrase_batch_job",
                    "sfx": "_save_sfx_batch_job",
                    "audition": "_save_operator_audition",
                }[kind]
                saver = getattr(self.producer, saver_name, None)
                if not callable(saver):
                    raise StorageManagementError(
                        "job_save_unavailable",
                        "The job was not dismissed because its atomic save helper is unavailable.",
                        next_action="Keep all files and restore the production service before retrying.",
                    )
                try:
                    saver(job)
                    invalidate = getattr(
                        self.producer,
                        "_invalidate_job_list_cache",
                        None,
                    )
                    if callable(invalidate):
                        invalidate()
                except Exception as error:
                    LOGGER.error(
                        "Storage could not save owner job dismissal kind=%s error_type=%s.",
                        kind,
                        type(error).__name__,
                    )
                    raise StorageManagementError(
                        "job_save_failed",
                        "The job dismissal could not be saved; its files were left untouched.",
                        next_action="Refresh Storage & Clean-Up. If the job remains protected, restore local storage and retry.",
                    ) from error
                return {
                    "status": "dismissed",
                    "job_id": job_id,
                    "breakdown": self._breakdown(),
                }

    def delete_package(self, filename, expected_bytes):
        if (
            not self._valid_package_filename(filename)
            or isinstance(expected_bytes, bool)
            or not isinstance(expected_bytes, int)
            or expected_bytes < 0
        ):
            raise StorageManagementError(
                "invalid_package_deletion",
                "Choose a safe .zip basename and its exact measured size.",
                status=400,
            )
        with self._operation_lock:
            with ExitStack() as stack:
                for lock in self._producer_locks():
                    stack.enter_context(lock)
                packages_root = Path(self.producer.packages_root)
                expected_batch_root = (self.root / "batch_production").resolve()
                if (
                    Path(self.producer.batch_root).resolve() != expected_batch_root
                    or packages_root.resolve() != expected_batch_root / "packages"
                ):
                    raise StorageManagementError(
                        "package_path_unsafe",
                        "The configured story package directory is outside BooMyers production storage.",
                        status=400,
                    )
                path = packages_root / filename
                try:
                    root_info = packages_root.lstat()
                except OSError as error:
                    raise StorageManagementError(
                        "package_directory_unavailable",
                        "The story package directory could not be verified.",
                        next_action="Keep all ZIPs and restore readable production storage before retrying.",
                    ) from error
                if (
                    stat.S_ISLNK(root_info.st_mode)
                    or not stat.S_ISDIR(root_info.st_mode)
                    or path.parent != packages_root
                ):
                    raise StorageManagementError(
                        "package_path_unsafe",
                        "The requested ZIP is not in the protected package directory.",
                        status=400,
                    )
                records = self._snapshot_jobs()
                if any(
                    record["job_id"] == path.stem
                    and (
                        record["protected"]
                        or self._worker_activity(record) is not False
                    )
                    for record in records
                ):
                    raise StorageManagementError(
                        "package_job_protected",
                        "This ZIP belongs to a protected production job and was not deleted.",
                        status=409,
                        next_action="Dismiss the stale job first, or wait for its live worker to stop.",
                    )
                preview = self._breakdown()
                entry = next(
                    (
                        item
                        for item in preview["unimported_packages"]
                        if item["filename"] == filename
                    ),
                    None,
                )
                if entry is None:
                    raise StorageManagementError(
                        "package_not_unimported",
                        "This ZIP is no longer classified as an unimported story package.",
                        status=409,
                        next_action="Refresh Storage & Clean-Up and confirm the ZIP's current status.",
                    )
                signature = self._regular_file_signature(path)
                if (
                    signature is None
                    or signature[0] != expected_bytes
                    or entry["bytes"] != expected_bytes
                ):
                    raise StorageManagementError(
                        "storage_changed",
                        "The story ZIP changed after its size was shown; nothing was deleted.",
                        status=409,
                        next_action="Refresh Storage & Clean-Up and confirm the new exact size.",
                    )
                if self._regular_file_signature(path) != signature:
                    raise StorageManagementError(
                        "storage_changed",
                        "The story ZIP changed while deletion was being prepared; nothing was deleted.",
                        status=409,
                        next_action="Refresh Storage & Clean-Up and confirm the current package.",
                    )
                try:
                    path.unlink()
                except OSError as error:
                    raise StorageManagementError(
                        "package_delete_failed",
                        "The story ZIP could not be deleted; installed stories and permanent records were left untouched.",
                        next_action="Keep the ZIP and check local storage permissions before retrying.",
                    ) from error
                with self._archive_cache_lock:
                    self._archive_identity_cache.pop(os.fspath(path), None)
                invalidate = getattr(
                    self.producer,
                    "_invalidate_job_list_cache",
                    None,
                )
                if callable(invalidate):
                    invalidate()
                return {
                    "status": "deleted",
                    "bytes_deleted": expected_bytes,
                    "breakdown": self._breakdown(),
                }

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

    def cleanup_imported_story_job(self, job_id):
        result = {
            "attempted": True,
            "zip_deleted": False,
            "caches_cleaned": False,
            "bytes_freed": 0,
            "deferred_reason": None,
        }
        if not isinstance(job_id, str) or not JOB_ID_PATTERN.fullmatch(job_id):
            result["deferred_reason"] = "The saved job identifier could not be verified."
            return result
        with self._operation_lock:
            with ExitStack() as stack:
                for lock in self._producer_locks():
                    stack.enter_context(lock)
                worker = getattr(self.producer, "_worker", None)
                if worker is not None and worker.is_alive():
                    result["deferred_reason"] = (
                        "Temporary files were kept while production is running."
                    )
                    return result
                try:
                    records = self._snapshot_jobs()
                except StorageManagementError:
                    result["deferred_reason"] = (
                        "Saved job details could not be verified; temporary files were kept."
                    )
                    return result
                target = next(
                    (
                        record for record in records
                        if record["kind"] == "story"
                        and record["job_id"] == job_id
                    ),
                    None,
                )
                if target is None:
                    result["deferred_reason"] = (
                        "The completed production job could not be verified."
                    )
                    return result
                job = target["job"]
                paths = job.get("paths", {})
                installed_statuses = {
                    "ready",
                    "already_available",
                    "published",
                }
                if (
                    target["protected"]
                    or job.get("status") != "completed"
                    or not isinstance(paths, dict)
                    or job.get("import_status") not in installed_statuses
                    or paths.get("import_status") not in installed_statuses
                ):
                    result["deferred_reason"] = (
                        "The package is not confirmed as safely installed; temporary files were kept."
                    )
                    return result

                try:
                    files = self._walk_files()
                    files_by_relative = {
                        relative.as_posix(): path.resolve()
                        for path, relative, _size in files
                    }
                    own_cache_paths = self._story_cache_files(
                        target,
                        files_by_relative,
                    )
                    protected_cache_paths = self._protected_cache_files(
                        records,
                        files,
                    )
                except (StorageManagementError, OSError, ValueError, TypeError):
                    own_cache_paths = set()
                    protected_cache_paths = set()
                    result["deferred_reason"] = (
                        "Some build caches could not be checked against saved jobs."
                    )
                    cache_scan_failed = True
                else:
                    cache_scan_failed = False

                cache_root = (self.root / "batch_production").resolve()
                eligible_cache_paths = set()
                if not cache_scan_failed:
                    for path in own_cache_paths:
                        try:
                            relative = path.relative_to(cache_root)
                        except ValueError:
                            continue
                        if (
                            len(relative.parts) >= 2
                            and relative.parts[0] in FINISHED_CACHE_ROOTS
                            and path not in protected_cache_paths
                            and path in files_by_relative.values()
                        ):
                            eligible_cache_paths.add(path)

                removed_cache_paths = set()
                for path in eligible_cache_paths:
                    signature = self._regular_file_signature(path)
                    if signature is None:
                        result["deferred_reason"] = (
                            "A build cache changed during clean-up and was left in place."
                        )
                        continue
                    try:
                        path.unlink()
                    except FileNotFoundError:
                        continue
                    except OSError:
                        result["deferred_reason"] = (
                            "Some build caches could not be removed."
                        )
                        continue
                    result["bytes_freed"] += signature[0]
                    removed_cache_paths.add(path)

                protected_owned = own_cache_paths & protected_cache_paths
                if (
                    protected_owned
                    and result["deferred_reason"] is None
                ):
                    result["deferred_reason"] = (
                        "Some build caches are still referenced by another active or paused job."
                    )
                if not cache_scan_failed:
                    result["caches_cleaned"] = not (
                        protected_owned
                        or eligible_cache_paths - removed_cache_paths
                    )

                package_path = self.producer.packages_root / f"{job_id}.zip"
                try:
                    package_relative = package_path.relative_to(
                        self.root / "batch_production"
                    )
                    package_signature = self._regular_file_signature(package_path)
                except ValueError:
                    package_signature = None
                    package_relative = None
                if (
                    package_relative
                    != Path("packages") / f"{job_id}.zip"
                    or package_signature is None
                ):
                    if result["deferred_reason"] is None:
                        result["deferred_reason"] = (
                            "The saved package could not be safely verified for clean-up."
                        )
                    return result
                preserve_report = getattr(
                    self.producer,
                    "preserve_production_review_report",
                    None,
                )
                if callable(preserve_report) and not preserve_report(job_id):
                    result["deferred_reason"] = (
                        "The review report could not be preserved, so the package ZIP was kept."
                    )
                    return result
                try:
                    package_path.unlink()
                except OSError:
                    if result["deferred_reason"] is None:
                        result["deferred_reason"] = (
                            "The package ZIP could not be removed."
                        )
                    return result
                result["zip_deleted"] = True
                result["bytes_freed"] += package_signature[0]
                if result["deferred_reason"] is None:
                    result["caches_cleaned"] = True
                self.producer._invalidate_job_list_cache()
                return result

    def _cleanup_finished_caches(self, expected_bytes):
        records = self._snapshot_jobs()
        files = self._walk_files()
        protected_cache_files = self._protected_cache_files(records, files)
        raw_candidates, _uncertain = self._verified_returned_audio(records)
        cache_candidates = {
            path
            for path, relative, _size in files
            if (
                len(relative.parts) >= 2
                and relative.parts[0] == "batch_production"
                and relative.parts[1] in FINISHED_CACHE_ROOTS
                and path not in protected_cache_files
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

    def _cleanup_cancelled_jobs(self, expected_reclaimable_bytes):
        with ExitStack() as stack:
            for lock in self._producer_locks():
                stack.enter_context(lock)
            if self._production_worker_running():
                raise StorageManagementError(
                    "production_worker_running",
                    "Cancelled-job cleanup was refused because a production worker is still running.",
                    status=409,
                    next_action="Wait for the production worker to finish, then refresh Storage & Clean-Up.",
                )
            preview = self._breakdown()
            expected = preview["cleanup_actions"]["cancelled_jobs"][
                "reclaimable_bytes"
            ]
            if expected != expected_reclaimable_bytes:
                raise StorageManagementError(
                    "storage_changed",
                    "The cancelled-job clean-up amount changed after confirmation.",
                    status=409,
                    next_action="Refresh Storage & Clean-Up and confirm the new amount.",
                )
            if expected == 0:
                return {
                    "status": "nothing_to_remove",
                    "bytes_reclaimed": 0,
                    "summary": "No verified cancelled story job files are eligible for clean-up.",
                    "breakdown": preview,
                }

            records = self._snapshot_jobs()
            files = self._walk_files()
            candidates = self._cancelled_job_files(records, files)
            sizes = {
                path: size for path, _relative, size in files
                if path in candidates
            }
            signatures = {
                path: self._regular_file_signature(path)
                for path in candidates
            }
            if (
                sum(sizes.values()) != expected
                or any(
                    signatures[path] is None
                    or signatures[path][0] != sizes[path]
                    for path in candidates
                )
            ):
                raise StorageManagementError(
                    "storage_changed",
                    "Cancelled-job files changed while clean-up was being prepared; nothing was removed.",
                    status=409,
                    next_action="Refresh Storage & Clean-Up and confirm the new amount.",
                )
            removed = 0
            failures = 0
            for path in sorted(candidates):
                if self._regular_file_signature(path) != signatures[path]:
                    failures += 1
                    continue
                try:
                    path.unlink()
                except OSError:
                    failures += 1
                    continue
                removed += sizes[path]
            self.producer._invalidate_job_list_cache()
            breakdown = self._breakdown()
        status = "completed" if failures == 0 and removed == expected else "partial"
        return {
            "status": status,
            "bytes_reclaimed": removed,
            "reclaimed_size": _display_size(removed),
            "summary": (
                f"Removed {_display_size(removed)} of the {_display_size(expected)} "
                "confirmed cancelled-job files."
                if status == "partial"
                else "Cancelled job records were removed. Active and paused jobs, installed audio, The Sound Archive, and the History Ledger were left untouched."
            ),
            "breakdown": breakdown,
        }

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
        if action == "cancelled_jobs":
            return self._cleanup_cancelled_jobs(expected_reclaimable_bytes)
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
