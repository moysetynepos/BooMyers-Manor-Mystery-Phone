"""Versioned, provider-independent prepared-adventure packages and registry."""

from contextlib import contextmanager
import copy
import hashlib
import hmac
import json
import logging
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat
import tempfile
import threading
import time
import unicodedata
import wave
import zipfile
from datetime import datetime, timezone


PACKAGE_SCHEMA_VERSION = 1
REGISTRY_VERSION = 1
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
MAX_MEMBER_BYTES = MAX_UNCOMPRESSED_BYTES
MAX_MEMBERS = 256
MAX_COMPRESSION_RATIO = 100
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_COVER_BYTES = 10 * 1024 * 1024
ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{1,63}\Z")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
EVENT_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9:_-]{0,95}\Z")
VOICE_EFFECTS = ("none", "tannoy", "intercom", "radio")
TTS_MODELS = (
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
)
LOGGER = logging.getLogger(__name__)


def _format_package_size(size):
    return f"{size / (1024 * 1024):.1f} MB ({size:,} bytes)"


_REQUIRED_TOP_LEVEL = {
    "adventure_id",
    "revision",
    "event_kind",
    "metadata",
    "characters",
    "case",
    "playback_events",
    "reviews",
}
_OPTIONAL_TOP_LEVEL = {
    "written_only",
    "shared_assets",
    "cover_art",
    "original_masters",
    "season",
    "episode",
    "collection",
}
_ALLOWED_ROOT_FILES = {"manifest.json", "adventure.json"}
_ALLOWED_DIRECTORIES = {"audio", "artwork", "sources", "masters"}
_ALLOWED_SOURCE_SUFFIXES = {".csv", ".json", ".md", ".txt"}
_ALLOWED_MASTER_SUFFIXES = {
    ".flac", ".m4a", ".mp3", ".ogg", ".wav", ".webm"
}
_LOCK_TIMEOUT_SECONDS = 30


def _normalize_history_player_note(value):
    return re.sub(r"[ \r\n\t]+", " ", value).strip()


def _has_forbidden_history_control(value):
    return any(
        ord(character) < 32 and character not in "\r\n\t"
        or ord(character) == 127
        for character in value
    )


class PreparedAdventureError(ValueError):
    """A safe, actionable package, registry, or playback failure."""

    def __init__(
        self,
        code,
        message,
        *,
        field=None,
        expected=None,
        actual=None,
        next_action="Correct the package and retry the import.",
        package_id=None,
        adventure_id=None,
        revision=None,
        affected_file=None,
        stage="validation",
        stage_number=None,
        retry_possible=True,
    ):
        super().__init__(message)
        self.code = code
        self.field = field
        self.expected = expected
        self.actual = actual
        self.next_action = next_action
        self.package_id = package_id
        self.adventure_id = adventure_id
        self.revision = revision
        self.affected_file = affected_file
        self.stage = stage
        self.stage_number = stage_number
        self.retry_possible = retry_possible

    def as_result(self, package_index):
        reason = str(self)
        for label, value in (
            ("Field", self.field),
            ("Expected", self.expected),
            ("Actual", self.actual),
        ):
            if value and str(value) not in reason:
                reason += f" {label}: {value}."
        failed_condition = {
            "code": self.code,
            "stage": self.stage,
            "field": self.field,
            "affected_file": self.affected_file,
            "expected": self.expected,
            "actual": self.actual,
            "reason": reason,
        }
        if self.stage_number is not None:
            failed_condition["stage_number"] = self.stage_number
        return {
            "package_index": package_index,
            "package_id": self.package_id or "unknown",
            "adventure_id": self.adventure_id,
            "revision": self.revision,
            "import_operation_status": (
                "conflicting" if self.code in {
                    "revision_conflict",
                    "identity_conflict",
                } else "failed"
            ),
            "validation_status": "failed",
            "publication_status": "not_published",
            "playback_readiness": "not_ready",
            "failed_condition": failed_condition,
            "existing_content_preserved": True,
            "retry_possible": self.retry_possible,
            "next_action": self.next_action,
        }


def _strict_json(data, *, field, maximum=MAX_JSON_BYTES):
    if not isinstance(data, bytes) or len(data) > maximum:
        raise PreparedAdventureError(
            "json_size_limit",
            "A package JSON document exceeds its size limit.",
            field=field,
            expected=f"at most {maximum} bytes",
            actual="over limit",
            affected_file=field,
            stage="package_read",
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PreparedAdventureError(
            "invalid_utf8",
            "A package JSON document is not valid UTF-8.",
            field=field,
            expected="UTF-8",
            actual="invalid byte sequence",
            affected_file=field,
            stage="package_read",
        ) from error

    def reject_duplicate_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object key")
            result[key] = value
        return result

    try:
        return json.loads(text, object_pairs_hook=reject_duplicate_keys)
    except (json.JSONDecodeError, ValueError) as error:
        raise PreparedAdventureError(
            "invalid_json",
            "A package JSON document is invalid or contains duplicate keys.",
            field=field,
            expected="one valid UTF-8 JSON object",
            actual="invalid JSON",
            affected_file=field,
            stage="package_read",
        ) from error


def _safe_package_path(value, *, directory=False):
    if (
        not isinstance(value, str)
        or not value
        or "\x00" in value
        or "\\" in value
        or value.startswith("/")
        or (directory and value.endswith("//"))
    ):
        return None
    normalized = unicodedata.normalize("NFC", value)
    candidate = normalized.rstrip("/") if directory else normalized
    raw_parts = candidate.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        return None
    posix = PurePosixPath(candidate)
    windows = PureWindowsPath(candidate)
    if (
        not candidate
        or len(candidate) > 240
        or posix.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or any(part in {"", ".", ".."} for part in posix.parts)
        or any(not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", part) for part in posix.parts)
        or any(part.endswith((".", " ")) for part in posix.parts)
        or any(
            part.split(".", 1)[0].upper() in {
                "CON", "PRN", "AUX", "NUL",
                *(f"COM{index}" for index in range(1, 10)),
                *(f"LPT{index}" for index in range(1, 10)),
            }
            for part in posix.parts
        )
    ):
        return None
    if directory and candidate in _ALLOWED_DIRECTORIES:
        return candidate
    if directory:
        parts = posix.parts
        return candidate if parts and parts[0] in _ALLOWED_DIRECTORIES else None
    if candidate not in _ALLOWED_ROOT_FILES:
        parts = posix.parts
        if (
            len(parts) < 2
            or parts[0] not in _ALLOWED_DIRECTORIES
            or (parts[0] == "audio" and Path(parts[-1]).suffix.lower() != ".wav")
            or (
                parts[0] == "artwork"
                and Path(parts[-1]).suffix.lower()
                not in {".jpg", ".jpeg", ".png", ".webp"}
            )
            or (
                parts[0] == "sources"
                and Path(parts[-1]).suffix.lower() not in _ALLOWED_SOURCE_SUFFIXES
            )
            or (
                parts[0] == "masters"
                and Path(parts[-1]).suffix.lower() not in _ALLOWED_MASTER_SUFFIXES
            )
        ):
            return None
    return candidate


def _is_link_or_reparse_point(path):
    try:
        if path.is_symlink():
            return True
        attributes = getattr(
            path.stat(follow_symlinks=False), "st_file_attributes", 0
        )
        return bool(attributes & 0x400)
    except OSError:
        return True


def _package_files_from_directory(source):
    source_path = Path(source)
    try:
        source_path.lstat()
    except FileNotFoundError as error:
        raise PreparedAdventureError(
            "package_source_missing",
            "The selected package folder does not exist.",
            expected="an existing package folder",
            actual="not found",
            stage="package_read",
            next_action="Choose an existing package folder and retry the import.",
        ) from error
    except OSError as error:
        raise PreparedAdventureError(
            "package_source_unreadable",
            "The selected package folder could not be inspected.",
            expected="an accessible package folder",
            actual=type(error).__name__,
            stage="package_read",
            next_action="Check folder permissions and close applications holding the folder.",
        ) from error
    if _is_link_or_reparse_point(source_path):
        raise PreparedAdventureError(
            "unsafe_package_root",
            "A package folder cannot be a symbolic link or reparse point.",
            expected="a direct package folder",
            actual="linked or redirected package root",
            stage="package_read",
            retry_possible=False,
            next_action="Copy the package to a normal folder and retry the import.",
        )
    try:
        root = source_path.resolve(strict=True)
    except OSError as error:
        raise PreparedAdventureError(
            "package_source_unreadable",
            "The selected package folder could not be resolved.",
            expected="an accessible package folder",
            actual=type(error).__name__,
            stage="package_read",
            next_action="Check folder permissions and retry from a local folder.",
        ) from error
    if not root.is_dir():
        raise PreparedAdventureError(
            "package_source_invalid",
            "The package folder is not a directory.",
            expected="a package directory",
            actual="not a directory",
            stage="package_read",
        )
    files = {}
    normalized_names = set()
    total = 0
    member_count = 0
    for path in root.rglob("*"):
        member_count += 1
        if member_count > MAX_MEMBERS:
            raise PreparedAdventureError(
                "package_entry_limit",
                "The package directory contains too many files or folders.",
                expected=f"at most {MAX_MEMBERS} entries",
                actual="over limit",
                stage="package_read",
            )
        if _is_link_or_reparse_point(path):
            raise PreparedAdventureError(
                "unsafe_package_path",
                "The package contains a symbolic link.",
                affected_file=path.name,
                expected="regular package files only",
                actual="symbolic link",
                stage="package_read",
            )
        resolved = path.resolve(strict=True)
        try:
            relative = resolved.relative_to(root).as_posix()
        except ValueError as error:
            raise PreparedAdventureError(
                "unsafe_package_path",
                "The package contains a path outside its root.",
                expected="package-root containment",
                actual="path escape",
                stage="package_read",
            ) from error
        if path.is_dir():
            continue
        name = _safe_package_path(relative)
        if name is None or name.casefold() in normalized_names:
            raise PreparedAdventureError(
                "unsafe_package_path",
                "The package contains an unsafe or duplicate file path.",
                affected_file=relative[:160],
                expected="a unique package-relative path",
                actual="unsafe or duplicate path",
                stage="package_read",
            )
        size = path.stat().st_size
        normalized_names.add(name.casefold())
        total += size
        if size > MAX_MEMBER_BYTES or total > MAX_UNCOMPRESSED_BYTES:
            actual = (
                f"file size {_format_package_size(size)}"
                if size > MAX_MEMBER_BYTES
                else f"extracted total {_format_package_size(total)}"
            )
            raise PreparedAdventureError(
                "package_size_limit",
                "The package exceeds its uncompressed size limit.",
                affected_file=name,
                expected=f"at most {MAX_MEMBER_BYTES} bytes per file and "
                f"{MAX_UNCOMPRESSED_BYTES} bytes total",
                actual=actual,
                stage="package_read",
            )
        files[name] = path.read_bytes()
    return files


def _package_files_from_zip(source):
    source_path = Path(source)
    archive_size = source_path.stat().st_size
    if archive_size > MAX_ARCHIVE_BYTES:
        raise PreparedAdventureError(
            "archive_size_limit",
            "The package archive exceeds its compressed size limit.",
            expected=f"at most {MAX_ARCHIVE_BYTES} bytes",
            actual=_format_package_size(archive_size),
            stage="package_read",
        )
    files = {}
    normalized_names = set()
    total = 0
    try:
        with zipfile.ZipFile(source_path, "r") as archive:
            entries = archive.infolist()
            if len(entries) > MAX_MEMBERS:
                raise PreparedAdventureError(
                    "archive_entry_limit",
                    "The package contains too many archive entries.",
                    expected=f"at most {MAX_MEMBERS} entries",
                    actual=f"{len(entries)} entries",
                    stage="package_read",
                )
            for entry in entries:
                name = _safe_package_path(entry.filename, directory=entry.is_dir())
                if name is None:
                    raise PreparedAdventureError(
                        "unsafe_archive_path",
                        "The archive contains an unsafe path.",
                        affected_file=entry.filename[:160],
                        expected="a contained package-relative path",
                        actual="unsafe path",
                        stage="package_read",
                    )
                folded = name.casefold()
                if folded in normalized_names:
                    raise PreparedAdventureError(
                        "duplicate_archive_entry",
                        "The archive contains duplicate paths.",
                        affected_file=name,
                        expected="unique paths, including Windows case variants",
                        actual="duplicate entry",
                        stage="package_read",
                    )
                normalized_names.add(folded)
                mode = (entry.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise PreparedAdventureError(
                        "unsafe_archive_entry",
                        "The archive contains a symbolic link.",
                        affected_file=name,
                        expected="regular files and directories only",
                        actual="symbolic link",
                        stage="package_read",
                    )
                if entry.flag_bits & 0x1:
                    raise PreparedAdventureError(
                        "encrypted_archive_entry",
                        "Encrypted package entries are not supported.",
                        affected_file=name,
                        expected="unencrypted package files",
                        actual="encrypted entry",
                        stage="package_read",
                    )
                if entry.is_dir():
                    continue
                if entry.compress_type not in {
                    zipfile.ZIP_STORED,
                    zipfile.ZIP_DEFLATED,
                }:
                    raise PreparedAdventureError(
                        "unsupported_compression",
                        "The archive uses an unsupported compression method.",
                        affected_file=name,
                        expected="stored or deflated entries",
                        actual="unsupported compression",
                        stage="package_read",
                    )
                if entry.file_size > MAX_MEMBER_BYTES:
                    raise PreparedAdventureError(
                        "package_size_limit",
                        "A package file exceeds its size limit.",
                        affected_file=name,
                        expected=f"at most {MAX_MEMBER_BYTES} bytes",
                        actual=_format_package_size(entry.file_size),
                        stage="package_read",
                    )
                if entry.file_size and (
                    not entry.compress_size
                    or entry.file_size / entry.compress_size > MAX_COMPRESSION_RATIO
                ):
                    raise PreparedAdventureError(
                        "compression_ratio_limit",
                        "An archive entry has a suspicious compression ratio.",
                        affected_file=name,
                        expected=f"at most {MAX_COMPRESSION_RATIO}:1",
                        actual="over limit",
                        stage="package_read",
                    )
                total += entry.file_size
                if total > MAX_UNCOMPRESSED_BYTES:
                    raise PreparedAdventureError(
                        "package_size_limit",
                        "The package exceeds its uncompressed size limit.",
                        expected=f"at most {MAX_UNCOMPRESSED_BYTES} bytes total",
                        actual=_format_package_size(total),
                        stage="package_read",
                    )
                try:
                    content = archive.read(entry)
                except (OSError, RuntimeError, zipfile.BadZipFile) as error:
                    raise PreparedAdventureError(
                        "archive_entry_corrupt",
                        "An archive entry failed integrity checking.",
                        affected_file=name,
                        expected="valid archive data and CRC",
                        actual="corrupt entry",
                        stage="package_read",
                    ) from error
                if len(content) != entry.file_size:
                    raise PreparedAdventureError(
                        "archive_entry_size_mismatch",
                        "An archive entry has an unexpected extracted size.",
                        affected_file=name,
                        expected=str(entry.file_size),
                        actual=str(len(content)),
                        stage="package_read",
                    )
                files[name] = content
    except zipfile.BadZipFile as error:
        raise PreparedAdventureError(
            "invalid_archive",
            "The package is not a readable ZIP archive.",
            expected="a valid ZIP package",
            actual="invalid archive",
            stage="package_read",
        ) from error
    return files


def _validate_wav_bytes(content):
    try:
        with wave.open(__import__("io").BytesIO(content), "rb") as audio_file:
            actual = {
                "channels": audio_file.getnchannels(),
                "sample_width_bytes": audio_file.getsampwidth(),
                "sample_rate_hz": audio_file.getframerate(),
                "frames": audio_file.getnframes(),
                "compression": audio_file.getcomptype(),
            }
    except (OSError, wave.Error, EOFError):
        return None
    if (
        actual["channels"] != 1
        or actual["sample_width_bytes"] != 2
        or actual["sample_rate_hz"] != 8000
        or actual["frames"] <= 0
        or actual["compression"] != "NONE"
    ):
        return actual
    return actual






def _read_package(source):
    source_path = Path(source)
    try:
        files = (
            _package_files_from_directory(source_path)
            if source_path.is_dir()
            else _package_files_from_zip(source_path)
        )
    except FileNotFoundError as error:
        raise PreparedAdventureError(
            "package_not_found",
            "The prepared-adventure package could not be found.",
            expected="an existing package file or directory",
            actual="not found",
            stage="package_read",
        ) from error
    if "manifest.json" not in files:
        raise PreparedAdventureError(
            "manifest_missing",
            "The package manifest is missing.",
            field="manifest.json",
            expected="manifest.json",
            actual="missing",
            affected_file="manifest.json",
            stage="package_read",
        )
    if "adventure.json" not in files:
        raise PreparedAdventureError(
            "adventure_source_missing",
            "The authored adventure source is missing.",
            field="adventure.json",
            expected="adventure.json",
            actual="missing",
            affected_file="adventure.json",
            stage="package_read",
        )
    manifest = _strict_json(files["manifest.json"], field="manifest.json")
    if not isinstance(manifest, dict) or set(manifest) != {
        "package_schema_version", "files"
    }:
        raise PreparedAdventureError(
            "invalid_manifest",
            "The package manifest has an unsupported structure.",
            field="manifest.json",
            expected="package_schema_version and files",
            actual="invalid manifest",
            affected_file="manifest.json",
            stage="package_read",
        )
    if manifest.get("package_schema_version") != PACKAGE_SCHEMA_VERSION:
        raise PreparedAdventureError(
            "unsupported_package_version",
            "The prepared-adventure package version is not supported.",
            field="package_schema_version",
            expected=str(PACKAGE_SCHEMA_VERSION),
            actual="unsupported package schema version",
            affected_file="manifest.json",
            stage="package_read",
            retry_possible=False,
            next_action="Export the adventure using package schema version 1.",
        )
    declared_files = manifest.get("files")
    actual_files = set(files) - {"manifest.json"}
    if (
        not isinstance(declared_files, dict)
        or set(declared_files) != actual_files
        or any(
            _safe_package_path(name) != name
            or not isinstance(digest, str)
            or not SHA256_PATTERN.fullmatch(digest)
            for name, digest in declared_files.items()
        )
    ):
        raise PreparedAdventureError(
            "manifest_file_set_mismatch",
            "The manifest file list does not exactly match the package contents.",
            field="manifest.json.files",
            expected="one hash for every package file except manifest.json",
            actual="missing, unexpected, or invalid file entry",
            affected_file="manifest.json",
            stage="integrity",
        )
    for name, expected_hash in declared_files.items():
        actual_hash = hashlib.sha256(files[name]).hexdigest()
        if not hmac.compare_digest(expected_hash, actual_hash):
            raise PreparedAdventureError(
                "hash_mismatch",
                "A package file does not match its declared SHA-256 hash.",
                field=f"manifest.json.files.{name}",
                expected=expected_hash,
                actual=actual_hash,
                affected_file=name,
                stage="integrity",
            )
    adventure = _strict_json(files["adventure.json"], field="adventure.json")
    if not isinstance(adventure, dict):
        raise PreparedAdventureError(
            "invalid_adventure_source",
            "The adventure source must be a JSON object.",
            field="adventure.json",
            expected="JSON object",
            actual="other JSON value",
            affected_file="adventure.json",
            stage="package_read",
        )
    fingerprint = hashlib.sha256()
    for name in sorted(actual_files):
        content = files[name]
        fingerprint.update(name.encode("ascii"))
        fingerprint.update(b"\0")
        fingerprint.update(len(content).to_bytes(8, "big"))
        fingerprint.update(hashlib.sha256(content).digest())
    return files, manifest, adventure, fingerprint.hexdigest()


def _validate_case(adventure, adventure_id, revision):
    case = adventure.get("case")
    if not isinstance(case, dict):
        raise PreparedAdventureError(
            "case_missing",
            "The package does not contain a canonical gameplay case.",
            field="case",
            expected="engine-compatible case object",
            actual="missing or invalid",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    stages = case.get("stages")
    if isinstance(stages, list):
        for index, stage in enumerate(stages, start=1):
            if (
                isinstance(stage, dict)
                and "puzzle_family" in stage
                and (
                    type(stage["puzzle_family"]) is not int
                    or not 1 <= stage["puzzle_family"] <= 11
                )
            ):
                raise PreparedAdventureError(
                    "puzzle_family_invalid",
                    "A puzzle family must be an integer from 1 through 11.",
                    field=f"case.stages[{index}].puzzle_family",
                    expected="integer 1 through 11",
                    actual="invalid puzzle family",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file="adventure.json",
                )
    voice_directions = case.get("character_voice_directions", [])
    for index, direction in enumerate(
        voice_directions if isinstance(voice_directions, list) else [],
        start=1,
    ):
        if (
            isinstance(direction, dict)
            and "tts_model" in direction
            and direction["tts_model"] not in TTS_MODELS
        ):
            raise PreparedAdventureError(
                "tts_model_invalid",
                "A character voice direction uses an unsupported speech model.",
                field=f"case.character_voice_directions.{index}.tts_model",
                expected=", ".join(TTS_MODELS),
                actual="unsupported speech model",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        if (
            isinstance(direction, dict)
            and "voice_effect" in direction
            and (
                not isinstance(direction["voice_effect"], str)
                or direction["voice_effect"] not in VOICE_EFFECTS
            )
        ):
            raise PreparedAdventureError(
                "voice_effect_invalid",
                (
                    "A character voice effect must be one of: "
                    "none, tannoy, intercom, radio."
                ),
                field=f"case.character_voice_directions.{index}.voice_effect",
                expected="none, tannoy, intercom, or radio",
                actual="unsupported voice effect",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
    metadata = adventure.get("metadata")
    try:
        from . import engine
    except ImportError:
        import engine

    try:
        engine.validate_case_data(
            case,
            max_lives=5,
            difficulty=metadata["difficulty"],
            prepared=True,
        )
    except engine.AudioSuitabilityError as error:
        raise PreparedAdventureError(
            "stage_audio_suitability_failed",
            (
                "The canonical gameplay case failed local audio-suitability "
                f"validation: {error}."
            ),
            field=error.field,
            expected=error.expected,
            actual=error.actual,
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
            stage="case_validation",
            stage_number=error.stage_number,
            next_action=(
                f"Rewrite stage {error.stage_number} so every required clue is "
                "available in spoken dialogue or audio cues, then create a fresh "
                "network-free plan. No plan or report exists yet."
            ),
        ) from error
    except (KeyError, TypeError, ValueError) as error:
        message = str(error)
        code = "invalid_puzzle_structure"
        field = "case"
        match = re.match(r"stage (\d+)", message)
        if match:
            stage_number = int(match.group(1))
            field = f"case.stages[{stage_number - 1}]"
            if "speaker-tagged turn" in message:
                field += ".dialogue_turns"
            elif "dialogue" in message:
                field += ".caller_speech"
        if "reserved telephone code" in message:
            code = "reserved_answer_collision"
            field += ".answer"
        elif "repeats an earlier answer" in message:
            code = "duplicate_answer"
            field += ".answer"
        elif "proof" in message:
            code = "invalid_puzzle_proof"
            field += ".solvability_proof"
        expected = "a valid four-digit puzzle and engine-compatible case"
        if "dialogue" in message:
            expected = (
                "non-empty dialogue up to "
                f"{engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS} characters"
            )
        raise PreparedAdventureError(
            code,
            (
                "The canonical gameplay case failed local structural "
                f"validation: {message}."
            ),
            field=field,
            expected=expected,
            actual=(
                f"{len(case['stages'][stage_number - 1].get('caller_speech', ''))} "
                "characters"
                if match
                and "dialogue has " in message
                and isinstance(case.get("stages"), list)
                and stage_number - 1 < len(case["stages"])
                and isinstance(case["stages"][stage_number - 1], dict)
                and isinstance(
                    case["stages"][stage_number - 1].get("caller_speech"), str
                )
                else "rejected by local case validation"
            ),
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
            stage="case_validation",
            next_action=(
                "Correct the field and rule shown here, then create a fresh "
                "network-free plan. Validation must pass before a plan can be created."
            ),
        ) from error
    scenes = case.get("narrative_scenes", [])
    if not isinstance(scenes, list) or len(scenes) > 32:
        raise PreparedAdventureError(
            "narrative_scenes_invalid",
            "Narrative-only scene material exceeds its structural limits.",
            field="case.narrative_scenes",
            expected="at most 32 narrative-only scenes",
            actual="invalid scene list",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    scene_ids = set()
    total_scene_text = 0
    for index, scene in enumerate(scenes, start=1):
        if (
            not isinstance(scene, dict)
            or set(scene) != {"id", "position", "dialogue_turns"}
            or not isinstance(scene.get("id"), str)
            or not ID_PATTERN.fullmatch(scene["id"])
            or scene["id"] in scene_ids
            or not isinstance(scene.get("position"), str)
            or not scene["position"].strip()
            or len(scene["position"]) > 120
            or not isinstance(scene.get("dialogue_turns"), list)
            or not 1 <= len(scene["dialogue_turns"]) <= 12
        ):
            raise PreparedAdventureError(
                "narrative_scene_invalid",
                "A narrative-only scene is structurally invalid.",
                field=f"case.narrative_scenes.{index}",
                expected="unique ID, placement, and bounded speaker-tagged dialogue",
                actual="invalid narrative-only scene",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        scene_ids.add(scene["id"])
        for turn in scene["dialogue_turns"]:
            if (
                not isinstance(turn, dict)
                or set(turn) != {"speaker", "text"}
                or not isinstance(turn.get("speaker"), str)
                or not turn["speaker"].strip()
                or len(turn["speaker"]) > 120
                or not isinstance(turn.get("text"), str)
                or not turn["text"].strip()
                or len(turn["text"]) > 800
            ):
                raise PreparedAdventureError(
                    "narrative_scene_dialogue_invalid",
                    "Narrative-only dialogue is invalid or too large.",
                    field=f"case.narrative_scenes.{scene['id']}.dialogue_turns",
                    expected="speaker and non-empty text up to 800 characters",
                    actual="invalid dialogue turn",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file="adventure.json",
                )
            total_scene_text += len(turn["text"])
            if total_scene_text > 64000:
                raise PreparedAdventureError(
                    "narrative_scene_size_limit",
                    "Narrative-only material exceeds the total text limit.",
                    field="case.narrative_scenes",
                    expected="at most 64000 characters total",
                    actual="over limit",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file="adventure.json",
                )
    return case


def required_playback_events(case):
    """Derive mandatory recording events from the engine's case/action model."""
    stages = case.get("stages")
    if not isinstance(stages, list) or not stages:
        return []
    events = {"opening", "directory", "pause", "ending:success"}
    lives = 5
    try:
        from . import engine
        lives = engine.DIFFICULTY_PROFILES[1]["lives"]
    except (ImportError, KeyError):
        pass
    for index, stage in enumerate(stages, start=1):
        hints = stage.get("hints", []) if isinstance(stage, dict) else []
        events.update({
            f"stage:{index}",
            f"recap:{index}",
            f"replay:{index}",
            f"resume:{index}",
            f"ending:failure:{index}",
            f"give_up:{index}",
        })
        if index < len(stages):
            events.add(f"correct:{index}")
        for hint_index in range(1, len(hints) + 1):
            events.add(f"hint:{index}:{hint_index}")
    events.update(f"wrong:{remaining}" for remaining in range(1, lives))
    return sorted(events)


def _validate_metadata(adventure):
    unknown = set(adventure) - _REQUIRED_TOP_LEVEL - _OPTIONAL_TOP_LEVEL
    missing = _REQUIRED_TOP_LEVEL - set(adventure)
    if missing or unknown:
        raise PreparedAdventureError(
            "adventure_fields_invalid",
            "The adventure source is missing required fields or has unknown top-level fields.",
            field="adventure.json",
            expected=", ".join(sorted(_REQUIRED_TOP_LEVEL)),
            actual="missing or unexpected fields",
            affected_file="adventure.json",
        )
    adventure_id = adventure.get("adventure_id")
    revision = adventure.get("revision")
    if not isinstance(adventure_id, str) or not ID_PATTERN.fullmatch(adventure_id):
        raise PreparedAdventureError(
            "invalid_adventure_id",
            "The permanent adventure ID is invalid.",
            field="adventure_id",
            expected="lowercase ID using letters, digits, underscore, or hyphen",
            actual="invalid ID",
            adventure_id=None,
            affected_file="adventure.json",
        )
    if type(revision) is not int or not 1 <= revision <= 999999:
        raise PreparedAdventureError(
            "invalid_revision",
            "The immutable adventure revision is invalid.",
            field="revision",
            expected="integer from 1 to 999999",
            actual="invalid revision",
            adventure_id=adventure_id,
            affected_file="adventure.json",
        )
    if not isinstance(adventure.get("event_kind"), str) or adventure.get(
        "event_kind"
    ) not in {"ordinary", "special"}:
        raise PreparedAdventureError(
            "invalid_event_kind",
            "The event kind must be ordinary or special.",
            field="event_kind",
            expected="ordinary or special",
            actual="invalid event kind",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    metadata = adventure.get("metadata")
    required_metadata = {
        "title", "description", "theme_id", "difficulty", "length_category",
        "estimated_duration_minutes",
    }
    if not isinstance(metadata, dict) or not required_metadata.issubset(metadata):
        raise PreparedAdventureError(
            "required_metadata_missing",
            "Required adventure metadata is missing.",
            field="metadata",
            expected=", ".join(sorted(required_metadata)),
            actual="missing or invalid metadata",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    story_dna = metadata.get("story_dna")
    if story_dna is not None:
        allowed_story_dna = {
            "story_format",
            "antagonists",
            "opening_hook",
            "tone",
            "victory_flavour",
            "failure_flavour",
            "twist",
        }
        if not isinstance(story_dna, dict) or set(story_dna) - allowed_story_dna:
            raise PreparedAdventureError(
                "story_dna_invalid",
                "Optional story DNA must be an object containing supported descriptive fields.",
                field="metadata.story_dna",
                expected="freeform story DNA fields only",
                actual="invalid object or unknown field",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        for field in (
            "story_format",
            "opening_hook",
            "tone",
            "victory_flavour",
            "failure_flavour",
            "twist",
        ):
            if field in story_dna and (
                not isinstance(story_dna[field], str)
                or len(story_dna[field]) > 120
            ):
                raise PreparedAdventureError(
                    "story_dna_invalid",
                    "Optional story DNA text must be at most 120 characters.",
                    field=f"metadata.story_dna.{field}",
                    expected="freeform string up to 120 characters",
                    actual="invalid or overlong text",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file="adventure.json",
                )
        antagonists = story_dna.get("antagonists")
        if antagonists is not None and (
            not isinstance(antagonists, list)
            or not 1 <= len(antagonists) <= 3
            or any(
                not isinstance(item, dict)
                or set(item) != {"archetype", "delivery"}
                or any(
                    not isinstance(item.get(field), str)
                    or len(item[field]) > 120
                    for field in ("archetype", "delivery")
                )
                for item in antagonists
            )
        ):
            raise PreparedAdventureError(
                "story_dna_invalid",
                "Story DNA antagonists must contain one to three descriptive archetype and delivery pairs.",
                field="metadata.story_dna.antagonists",
                expected="1 to 3 objects with freeform archetype and delivery strings",
                actual="invalid antagonist list",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
    if (
        not isinstance(metadata["title"], str)
        or not metadata["title"].strip()
        or len(metadata["title"]) > 120
        or not isinstance(metadata["description"], str)
        or not metadata["description"].strip()
        or len(metadata["description"]) > 500
    ):
        raise PreparedAdventureError(
            "invalid_title_or_description",
            "The title or spoiler-free description is invalid.",
            field="metadata.title",
            expected="title up to 120 and description up to 500 characters",
            actual="empty or over limit",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    if (
        not isinstance(metadata["theme_id"], str)
        or type(metadata["difficulty"]) is not int
        or not 1 <= metadata["difficulty"] <= 5
    ):
        raise PreparedAdventureError(
            "invalid_theme_or_difficulty",
            "The canonical theme or fixed difficulty is invalid.",
            field="metadata",
            expected="canonical theme ID and difficulty 1 through 5",
            actual="invalid theme or difficulty",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    if not isinstance(metadata["length_category"], str) or metadata[
        "length_category"
    ] not in {
        "short", "standard", "extended", "feature_special"
    }:
        raise PreparedAdventureError(
            "invalid_length_category",
            "The adventure length category is invalid.",
            field="metadata.length_category",
            expected="short, standard, extended, or feature_special",
            actual="invalid category",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    duration = metadata["estimated_duration_minutes"]
    if type(duration) is not int or not 1 <= duration <= 180:
        raise PreparedAdventureError(
            "invalid_duration",
            "The estimated adventure duration is invalid.",
            field="metadata.estimated_duration_minutes",
            expected="integer from 1 to 180 minutes",
            actual="invalid duration",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    try:
        from . import creative_resources
    except ImportError:
        import creative_resources
    profile = creative_resources.THEME_PROFILES.get(metadata["theme_id"])
    if not isinstance(profile, dict) or not profile.get("selectable"):
        raise PreparedAdventureError(
            "theme_not_selectable",
            "The package references an unknown or retired canonical theme.",
            field="metadata.theme_id",
            expected="active canonical theme ID",
            actual="unknown or retired theme",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    if adventure.get("written_only", False) is not True and adventure.get(
        "written_only", False
    ) is not False:
        raise PreparedAdventureError(
            "invalid_written_only_flag",
            "The written_only flag must be a boolean.",
            field="written_only",
            expected="boolean",
            actual="invalid value",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    for field, maximum in (("season", 80), ("collection", 120)):
        if field in adventure and (
            not isinstance(adventure[field], str)
            or not adventure[field].strip()
            or len(adventure[field]) > maximum
        ):
            raise PreparedAdventureError(
                "optional_metadata_invalid",
                "Optional collection metadata is invalid.",
                field=field,
                expected=f"non-empty text up to {maximum} characters",
                actual="invalid optional metadata",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
    if "episode" in adventure and (
        type(adventure["episode"]) is not int or adventure["episode"] < 1
    ):
        raise PreparedAdventureError(
            "optional_metadata_invalid",
            "Optional episode metadata is invalid.",
            field="episode",
            expected="positive integer",
            actual="invalid optional metadata",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    return adventure_id, revision, metadata


def _validate_characters(adventure, adventure_id, revision):
    characters = adventure.get("characters")
    if not isinstance(characters, list) or not 1 <= len(characters) <= 16:
        raise PreparedAdventureError(
            "invalid_character_list",
            "The character list is missing or outside its technical limits.",
            field="characters",
            expected="1 to 16 character records",
            actual="invalid list",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    ids = set()
    operator_count = 0
    for index, character in enumerate(characters):
        if (
            isinstance(character, dict)
            and "tts_model" in character
            and character["tts_model"] not in TTS_MODELS
        ):
            raise PreparedAdventureError(
                "tts_model_invalid",
                "A character uses an unsupported speech model.",
                field=f"characters.{index + 1}.tts_model",
                expected=", ".join(TTS_MODELS),
                actual="unsupported speech model",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        if (
            isinstance(character, dict)
            and "voice_effect" in character
            and (
                not isinstance(character["voice_effect"], str)
                or character["voice_effect"] not in VOICE_EFFECTS
            )
        ):
            raise PreparedAdventureError(
                "voice_effect_invalid",
                (
                    "A character voice effect must be one of: "
                    "none, tannoy, intercom, radio."
                ),
                field=f"characters.{index + 1}.voice_effect",
                expected="none, tannoy, intercom, or radio",
                actual="unsupported voice effect",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        if (
            not isinstance(character, dict)
            or set(character) - {
                "id", "name", "role", "performance_direction", "voice_id",
                "voice_effect", "tts_model",
            }
            or not {"id", "name", "role", "performance_direction"}.issubset(character)
            or not isinstance(character.get("id"), str)
            or not ID_PATTERN.fullmatch(character["id"])
            or character["id"] in ids
            or not isinstance(character.get("name"), str)
            or not character["name"].strip()
            or len(character["name"]) > 120
            or not isinstance(character.get("role"), str)
            or character["role"] not in {"operator", "narrator", "character"}
            or not isinstance(character.get("performance_direction"), str)
            or len(character["performance_direction"]) > 2000
        ):
            raise PreparedAdventureError(
                "invalid_character_record",
                (
                    "A character identity is invalid, or its performance "
                    "direction exceeds the 2,000-character limit."
                ),
                field=f"characters.{index + 1}",
                expected=(
                    "unique identity, role, name, and performance direction "
                    "of at most 2,000 characters"
                ),
                actual="invalid character record",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        ids.add(character["id"])
        if character["role"] == "operator":
            operator_count += 1
            if character.get("voice_id") != "Kore":
                raise PreparedAdventureError(
                    "operator_voice_invalid",
                    "The Operator must retain the exclusive Kore voice identity.",
                    field=f"characters.{index + 1}.voice_id",
                    expected="Kore",
                    actual="different or missing voice",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file="adventure.json",
                )
        elif character.get("voice_id") == "Kore":
            raise PreparedAdventureError(
                "operator_voice_collision",
                "Kore is reserved exclusively for The Operator.",
                field=f"characters.{index + 1}.voice_id",
                expected="a non-Kore character voice",
                actual="Kore",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
    if operator_count != 1:
        raise PreparedAdventureError(
            "operator_identity_missing",
            "A prepared adventure must identify exactly one Operator.",
            field="characters",
            expected="exactly one operator record",
            actual=f"{operator_count} operator records",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )


def _validate_source_audio_script(files, adventure_id, revision):
    source_name = "sources/audio_script.json"
    content = files.get(source_name)
    if content is None:
        return
    script = _strict_json(content, field=source_name)
    events = script.get("events") if isinstance(script, dict) else None
    if (
        not isinstance(script, dict)
        or type(script.get("schema_version", 1)) is not int
        or script.get("schema_version", 1) != 1
        or not isinstance(events, dict)
    ):
        raise PreparedAdventureError(
            "audio_script_invalid",
            "The authored audio script has an unsupported structure.",
            field=source_name,
            expected="schema version 1 with an events object",
            actual="invalid audio script",
            adventure_id=adventure_id,
            revision=revision,
            affected_file=source_name,
        )
    for turns in events.values():
        if not isinstance(turns, list):
            raise PreparedAdventureError(
                "audio_script_invalid",
                "An authored audio-script event must contain a list of turns.",
                field=f"{source_name}.events",
                expected="a list of authored turns",
                actual="invalid event",
                adventure_id=adventure_id,
                revision=revision,
                affected_file=source_name,
            )
        for index, turn in enumerate(turns, start=1):
            if not isinstance(turn, dict):
                raise PreparedAdventureError(
                    "audio_script_invalid",
                    "An authored audio-script turn must be an object.",
                    field=f"{source_name}.events[].{index}",
                    expected="a dialogue or inline sound-effect object",
                    actual="invalid turn",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file=source_name,
                )
            if (
                "voice_effect" in turn
                and (
                    not {"speaker", "text"}.issubset(turn)
                    or not isinstance(turn["voice_effect"], str)
                    or turn["voice_effect"] not in VOICE_EFFECTS
                )
            ):
                raise PreparedAdventureError(
                    "voice_effect_invalid",
                    (
                        "A spoken-turn voice effect must be one of: "
                        "none, tannoy, intercom, radio."
                    ),
                    field=f"{source_name}.events[].{index}.voice_effect",
                    expected="none, tannoy, intercom, or radio",
                    actual="unsupported voice effect",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file=source_name,
                )
            if (
                "tts_model" in turn
                and (
                    not {"speaker", "text"}.issubset(turn)
                    or turn["tts_model"] not in TTS_MODELS
                )
            ):
                raise PreparedAdventureError(
                    "tts_model_invalid",
                    "A spoken turn uses an unsupported speech model.",
                    field=f"{source_name}.events[].{index}.tts_model",
                    expected=", ".join(TTS_MODELS),
                    actual="unsupported speech model",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file=source_name,
                )


def _validate_reviews(adventure, adventure_id, revision):
    reviews = adventure.get("reviews")
    if not isinstance(reviews, dict) or set(reviews) != {"editorial", "puzzle"}:
        raise PreparedAdventureError(
            "review_requirement_missing",
            "Independent editorial and puzzle-review records are required.",
            field="reviews",
            expected="editorial and puzzle records",
            actual="missing or invalid review records",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    reviewer_ids = []
    for review_kind in ("editorial", "puzzle"):
        review = reviews.get(review_kind)
        if (
            not isinstance(review, dict)
            or not {"status", "reviewer_id", "reviewed_at", "scope"}.issubset(review)
            or review.get("status") != "approved"
            or not isinstance(review.get("reviewer_id"), str)
            or not review["reviewer_id"].strip()
            or len(review["reviewer_id"]) > 120
            or not isinstance(review.get("reviewed_at"), str)
            or not isinstance(review.get("scope"), str)
            or not review["scope"].strip()
            or len(review["scope"]) > 300
        ):
            raise PreparedAdventureError(
                "review_not_approved",
                "A required independent review record is missing or not approved.",
                field=f"reviews.{review_kind}.status",
                expected="approved with reviewer, time, and scope",
                actual="missing, invalid, or not approved",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        try:
            from datetime import datetime

            reviewed_at = datetime.fromisoformat(
                review["reviewed_at"].replace("Z", "+00:00")
            )
            if reviewed_at.tzinfo is None or reviewed_at.utcoffset() is None:
                raise ValueError("review timestamp must include a timezone")
        except ValueError as error:
            raise PreparedAdventureError(
                "review_timestamp_invalid",
                "A review timestamp is not valid ISO 8601.",
                field=f"reviews.{review_kind}.reviewed_at",
                expected="ISO 8601 timestamp",
                actual="invalid timestamp",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            ) from error
        reviewer_ids.append(review["reviewer_id"].casefold())
    if reviewer_ids[0] == reviewer_ids[1]:
        raise PreparedAdventureError(
            "reviews_not_independent",
            "Editorial and puzzle review records must identify different reviewers.",
            field="reviews",
            expected="two distinct reviewer IDs",
            actual="same reviewer ID",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )


def _resolve_content_reference(case, reference):
    if not isinstance(reference, str) or len(reference) > 200:
        return False
    parts = reference.split(".")
    if len(parts) < 2 or parts[0] != "case":
        return False
    current = case
    for part in parts[1:]:
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        if part.isdigit() and isinstance(current, list):
            index = int(part) - 1
            if 0 <= index < len(current):
                current = current[index]
                continue
        if isinstance(current, list):
            matches = [
                item for item in current
                if isinstance(item, dict) and item.get("id") == part
            ]
            if len(matches) == 1:
                current = matches[0]
                continue
        return False
    return current is not None


def _validate_playback_events(adventure, files, adventure_id, revision):
    events = adventure.get("playback_events")
    if not isinstance(events, dict):
        raise PreparedAdventureError(
            "playback_events_missing",
            "A playable package must map all required playback events.",
            field="playback_events",
            expected="event ID to local audio mapping",
            actual="missing or invalid event map",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    case = adventure["case"]
    required = required_playback_events(case)
    missing = sorted(set(required) - set(events))
    if missing:
        raise PreparedAdventureError(
            "playback_event_missing",
            "A required gameplay branch has no local recording.",
            field=f"playback_events.{missing[0]}",
            expected="a complete local playback event",
            actual="missing event",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
            next_action="Add the named event recording and export a new revision.",
        )
    invalid_events = sorted(set(events) - set(required))
    if invalid_events:
        raise PreparedAdventureError(
            "unexpected_playback_event",
            "The package maps an event that is not reachable in this case structure.",
            field="playback_events",
            expected="events derived from the canonical case",
            actual="unreachable event mapping",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    referenced_scenes = set()
    for event_id, event in events.items():
        if not EVENT_ID_PATTERN.fullmatch(event_id):
            raise PreparedAdventureError(
                "invalid_playback_event_id",
                "A playback event ID is invalid.",
                field="playback_events",
                expected="bounded lowercase event ID",
                actual="invalid ID",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        if (
            not isinstance(event, dict)
            or set(event) - {"file", "content_refs"}
            or not isinstance(event.get("file"), str)
        ):
            raise PreparedAdventureError(
                "invalid_playback_event",
                "A playback event does not contain a valid local file reference.",
                field=f"playback_events.{event_id}",
                expected="file path and optional content_refs",
                actual="invalid event mapping",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        name = _safe_package_path(event["file"])
        if (
            name is None
            or not name.startswith("audio/")
            or name not in files
        ):
            raise PreparedAdventureError(
                "playback_audio_missing",
                "A required local recording is missing or unsafe.",
                field=f"playback_events.{event_id}.file",
                expected="an existing audio/*.wav file",
                actual="missing or unsafe file",
                adventure_id=adventure_id,
                revision=revision,
                affected_file=name or "invalid package path",
            )
        actual_format = _validate_wav_bytes(files[name])
        if actual_format is None or (
            actual_format["channels"] != 1
            or actual_format["sample_width_bytes"] != 2
            or actual_format["sample_rate_hz"] != 8000
            or actual_format["frames"] <= 0
            or actual_format["compression"] != "NONE"
        ):
            raise PreparedAdventureError(
                "playback_audio_format_invalid",
                "A required recording is corrupt or not telephone-compatible PCM WAV.",
                field=f"playback_events.{event_id}.file",
                expected="mono, 16-bit PCM, 8000 Hz, non-empty WAV",
                actual="corrupt WAV" if actual_format is None else str({
                    key: actual_format[key]
                    for key in ("channels", "sample_width_bytes", "sample_rate_hz", "frames")
                }),
                adventure_id=adventure_id,
                revision=revision,
                affected_file=name,
                next_action="Replace the recording with validated local telephone audio and export a new revision.",
            )
        content_refs = event.get("content_refs", [])
        if (
            not isinstance(content_refs, list)
            or len(content_refs) > 32
            or not all(_resolve_content_reference(case, ref) for ref in content_refs)
        ):
            raise PreparedAdventureError(
                "invalid_content_reference",
                "A playback event references content absent from the canonical case.",
                field=f"playback_events.{event_id}.content_refs",
                expected="existing canonical case fields",
                actual="invalid content reference",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        referenced_scenes.update(
            ref for ref in content_refs
            if ref.startswith("case.narrative_scenes.")
        )
    for scene in case.get("narrative_scenes", []):
        if isinstance(scene, dict) and isinstance(scene.get("id"), str):
            expected_ref = f"case.narrative_scenes.{scene['id']}"
            if expected_ref not in referenced_scenes:
                raise PreparedAdventureError(
                    "narrative_scene_unmapped",
                    "Narrative-only material is not connected to a playback event.",
                    field=f"case.narrative_scenes.{scene['id']}",
                    expected="a reference from at least one playback event",
                    actual="unmapped narrative scene",
                    adventure_id=adventure_id,
                    revision=revision,
                    affected_file="adventure.json",
                )


def _validate_cover(adventure, files, adventure_id, revision):
    cover = adventure.get("cover_art")
    if cover is None:
        return
    name = _safe_package_path(cover)
    if (
        name is None
        or not name.startswith("artwork/")
        or name not in files
        or len(files[name]) > MAX_COVER_BYTES
    ):
        raise PreparedAdventureError(
            "cover_art_invalid",
            "Optional cover artwork is missing, unsafe, or too large.",
            field="cover_art",
            expected=f"an artwork image up to {MAX_COVER_BYTES} bytes",
            actual="invalid or missing artwork",
            adventure_id=adventure_id,
            revision=revision,
            affected_file=name or "invalid package path",
        )
    content = files[name]
    valid_image = (
        content.startswith(b"\x89PNG\r\n\x1a\n")
        or content.startswith(b"\xff\xd8\xff")
        or (
            len(content) >= 12
            and content[:4] == b"RIFF"
            and content[8:12] == b"WEBP"
        )
    )
    if not valid_image:
        raise PreparedAdventureError(
            "cover_art_invalid",
            "Optional cover artwork is not a recognized image.",
            field="cover_art",
            expected="PNG, JPEG, or WebP image",
            actual="invalid image data",
            adventure_id=adventure_id,
            revision=revision,
            affected_file=name,
        )


def _validate_original_masters(adventure, files, adventure_id, revision):
    masters = adventure.get("original_masters", [])
    if not isinstance(masters, list) or len(masters) > 128:
        raise PreparedAdventureError(
            "original_masters_invalid",
            "The original-master reference list is invalid or too large.",
            field="original_masters",
            expected="at most 128 package-relative master paths",
            actual="invalid reference list",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    seen = set()
    for index, value in enumerate(masters):
        name = _safe_package_path(value)
        if (
            name is None
            or not name.startswith("masters/")
            or name not in files
            or name in seen
        ):
            raise PreparedAdventureError(
                "original_master_unavailable",
                "An original-master reference is missing, duplicated, or unsafe.",
                field=f"original_masters.{index + 1}",
                expected="existing unique masters/* file",
                actual="invalid reference",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        seen.add(name)


def _validate_shared_assets(adventure, resolver, adventure_id, revision):
    references = adventure.get("shared_assets", [])
    if not isinstance(references, list) or len(references) > 64:
        raise PreparedAdventureError(
            "shared_asset_reference_invalid",
            "Shared audio references are invalid or exceed the limit.",
            field="shared_assets",
            expected="at most 64 pinned references",
            actual="invalid reference list",
            adventure_id=adventure_id,
            revision=revision,
            affected_file="adventure.json",
        )
    seen = set()
    for index, reference in enumerate(references):
        if (
            not isinstance(reference, dict)
            or set(reference) != {"asset_id", "revision", "purpose"}
            or not isinstance(reference["asset_id"], str)
            or not isinstance(reference["purpose"], str)
            or not reference["purpose"].strip()
            or type(reference["revision"]) is not int
            or reference["revision"] < 1
            or (reference["asset_id"], reference["revision"]) in seen
        ):
            raise PreparedAdventureError(
                "shared_asset_reference_invalid",
                "A shared asset reference is invalid or duplicated.",
                field=f"shared_assets.{index + 1}",
                expected="asset ID, positive pinned revision, and purpose",
                actual="invalid reference",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
            )
        seen.add((reference["asset_id"], reference["revision"]))
        if resolver is None or not resolver(reference["asset_id"], reference["revision"]):
            raise PreparedAdventureError(
                "shared_asset_unavailable",
                "A pinned shared audio asset revision is unavailable.",
                field=f"shared_assets.{index + 1}",
                expected=str(reference["revision"]),
                actual="missing or different revision",
                adventure_id=adventure_id,
                revision=revision,
                affected_file="adventure.json",
                next_action="Restore the pinned shared audio revision or correct the package reference.",
            )


def _write_atomic(path, content):
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "wb",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, destination)
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


class PreparedAdventureStore:
    """Protected immutable revisions with an atomically replaced registry."""

    def __init__(self, root, shared_asset_resolver=None):
        self.root = Path(root)
        self.registry_path = self.root / "registry.json"
        self.lock_path = self.root / ".registry.lock"
        self.history_ledger_path = self.root.parent / "adventure_history_ledger.json"
        self.shared_asset_resolver = shared_asset_resolver
        self._thread_lock = threading.RLock()
        self._catalog_cache_lock = threading.RLock()
        self._public_adventures_cache_signature = None
        self._public_adventures_cache = None

    @contextmanager
    def _locked(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with self._thread_lock:
            descriptor = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                if os.fstat(descriptor).st_size == 0:
                    os.write(descriptor, b"0")
                deadline = time.monotonic() + _LOCK_TIMEOUT_SECONDS
                acquired = False
                if os.name == "nt":
                    import msvcrt

                    while time.monotonic() < deadline:
                        try:
                            os.lseek(descriptor, 0, os.SEEK_SET)
                            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                            acquired = True
                            break
                        except OSError:
                            time.sleep(0.05)
                    unlock = lambda: (
                        os.lseek(descriptor, 0, os.SEEK_SET),
                        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1),
                    )
                else:
                    import fcntl

                    while time.monotonic() < deadline:
                        try:
                            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            acquired = True
                            break
                        except BlockingIOError:
                            time.sleep(0.05)
                    unlock = lambda: fcntl.flock(descriptor, fcntl.LOCK_UN)
                if not acquired:
                    raise PreparedAdventureError(
                        "registry_busy",
                        "Another package operation still holds the registry lock.",
                        expected=f"lock available within {_LOCK_TIMEOUT_SECONDS} seconds",
                        actual="registry remained busy",
                        stage="registry",
                        next_action="Wait for the other import to finish; do not delete registry files.",
                    )
                try:
                    yield
                finally:
                    unlock()
            finally:
                os.close(descriptor)

    @staticmethod
    def _history_module():
        try:
            from . import history_ledger
        except ImportError:
            import history_ledger
        return history_ledger

    def _read_history_ledger(self):
        try:
            self.history_ledger_path.lstat()
        except FileNotFoundError:
            pass
        except OSError as error:
            raise PreparedAdventureError(
                "history_ledger_unreadable",
                "The local adventure history ledger could not be inspected.",
                affected_file=self.history_ledger_path.name,
                expected="inspectable local history ledger",
                actual=type(error).__name__,
                stage="history_ledger",
                retry_possible=False,
                next_action="Preserve the ledger and support report, then restore readable local storage.",
            ) from error
        else:
            if _is_link_or_reparse_point(self.history_ledger_path):
                raise PreparedAdventureError(
                    "history_ledger_unsafe",
                    "The local adventure history ledger is a link or reparse point.",
                    affected_file=self.history_ledger_path.name,
                    expected="a regular local ledger file",
                    actual="link or reparse point",
                    stage="history_ledger",
                    retry_possible=False,
                    next_action="Preserve the ledger target and support report; restore a regular local ledger file.",
                )
        try:
            content = self.history_ledger_path.read_bytes()
        except FileNotFoundError:
            return {"version": 1, "entries": {}, "dismissed_entries": []}
        except OSError as error:
            raise PreparedAdventureError(
                "history_ledger_unreadable",
                "The local adventure history ledger could not be read.",
                affected_file=self.history_ledger_path.name,
                expected="readable local history ledger",
                actual=type(error).__name__,
                stage="history_ledger",
                retry_possible=False,
                next_action="Preserve the ledger and support report, then restore readable local storage.",
            ) from error
        try:
            ledger = _strict_json(content, field=self.history_ledger_path.name)
        except PreparedAdventureError as error:
            raise PreparedAdventureError(
                "history_ledger_corrupt",
                "The local adventure history ledger is corrupt; no empty ledger was substituted.",
                affected_file=self.history_ledger_path.name,
                expected="history ledger version 1 with validated metadata",
                actual="invalid JSON",
                stage="history_ledger",
                retry_possible=False,
                next_action="Preserve the file and support report; restore the ledger from a known-good backup.",
            ) from error
        if (
            not isinstance(ledger, dict)
            or set(ledger) != {"version", "entries", "dismissed_entries"}
            or ledger.get("version") != 1
            or not isinstance(ledger.get("entries"), dict)
            or not isinstance(ledger.get("dismissed_entries"), list)
        ):
            raise PreparedAdventureError(
                "history_ledger_unsupported",
                "The local adventure history ledger format is unsupported.",
                affected_file=self.history_ledger_path.name,
                expected="history ledger version 1",
                actual="invalid or unsupported format",
                stage="history_ledger",
                retry_possible=False,
                next_action="Preserve the file and support report; upgrade from a compatible ledger version.",
            )
        self._history_ledger_requires_upgrade = False
        history = self._history_module()
        required_entry_fields = {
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
        optional_entry_fields = {
            "stage_count",
            "length_category",
            "estimated_duration_minutes",
            "play_count",
            "completed_count",
            "last_played_at",
            "last_outcome",
            "last_play_session_id",
            "last_completed_session_id",
            "voices_used",
            "voice_cast_profile",
            "tts_models_used",
            "tts_model_mix",
            "voice_effects_used",
            "speaking_cast_count",
            "uses_underscore_music",
            "has_custom_operator_opening",
            "puzzle_styles",
            "code_hashes",
            "rating",
            "player_note",
        }
        allowed_entry_fields = required_entry_fields | optional_entry_fields
        for adventure_id, entry in ledger["entries"].items():
            original_note = (
                entry.get("player_note")
                if isinstance(entry, dict)
                else None
            )
            if (
                isinstance(original_note, str)
                and not _has_forbidden_history_control(original_note)
            ):
                normalized_note = _normalize_history_player_note(original_note) or None
                if normalized_note != original_note:
                    entry["player_note"] = normalized_note
                    self._history_ledger_requires_upgrade = True
            if (
                not isinstance(adventure_id, str)
                or not ID_PATTERN.fullmatch(adventure_id)
                or not isinstance(entry, dict)
                or not required_entry_fields.issubset(entry)
                or not set(entry).issubset(allowed_entry_fields)
                or entry.get("adventure_id") != adventure_id
                or type(entry.get("revision")) is not int
                or entry["revision"] < 1
                or not isinstance(entry.get("title"), str)
                or not isinstance(entry.get("theme_id"), str)
                or type(entry.get("difficulty")) is not int
                or not 1 <= entry["difficulty"] <= 5
                or not isinstance(entry.get("imported_at"), str)
                or (
                    entry.get("played_at") is not None
                    and not isinstance(entry["played_at"], str)
                )
                or type(entry.get("removed_from_library")) is not bool
                or (
                    entry.get("removed_at") is not None
                    and not isinstance(entry["removed_at"], str)
                )
                or not isinstance(entry.get("voices"), list)
                or any(
                    not isinstance(voice, dict)
                    or set(voice) != {"voice_id", "voice_effects"}
                    or not isinstance(voice.get("voice_id"), str)
                    or voice["voice_id"] == "Kore"
                    or not isinstance(voice.get("voice_effects"), list)
                    or any(
                        effect not in VOICE_EFFECTS
                        for effect in voice["voice_effects"]
                    )
                    for voice in entry["voices"]
                )
                or not isinstance(entry.get("puzzle_mechanic_ids"), list)
                or any(
                    not isinstance(value, str)
                    for value in entry["puzzle_mechanic_ids"]
                )
                or not isinstance(entry.get("puzzle_families"), list)
                or any(
                    type(value) is not int or not 1 <= value <= 11
                    for value in entry["puzzle_families"]
                )
                or not isinstance(entry.get("listening_stages"), list)
                or not isinstance(entry.get("keypad_word_stages"), list)
                or any(
                    type(value) is not int or value < 1
                    for value in (
                        entry["listening_stages"] + entry["keypad_word_stages"]
                    )
                )
                or not isinstance(entry.get("codes_used"), list)
                or any(
                    not isinstance(code, str)
                    or not re.fullmatch(r"[0-9]{4}", code)
                    for code in entry["codes_used"]
                )
                or (
                    entry.get("story_dna") is not None
                    and not isinstance(entry.get("story_dna"), dict)
                )
            ):
                raise PreparedAdventureError(
                    "history_ledger_corrupt",
                    "The local adventure history ledger contains invalid entry metadata.",
                    adventure_id=adventure_id if isinstance(adventure_id, str) else None,
                    affected_file=self.history_ledger_path.name,
                    expected="typed, spoiler-safe ordinary adventure entries",
                    actual="invalid entry metadata",
                    stage="history_ledger",
                    retry_possible=False,
                    next_action="Preserve the ledger and support report; restore valid metadata from a backup.",
                )
            legacy_fields = optional_entry_fields - set(entry)
            if legacy_fields:
                self._history_ledger_requires_upgrade = True
            defaults = {
                "stage_count": 0,
                "length_category": "",
                "estimated_duration_minutes": None,
                "play_count": 1 if entry.get("played_at") else 0,
                "completed_count": 1 if entry.get("played_at") else 0,
                "last_played_at": entry.get("played_at"),
                "last_outcome": None,
                "last_play_session_id": None,
                "last_completed_session_id": None,
                "voices_used": sorted({
                    voice["voice_id"]
                    for voice in entry["voices"]
                    if isinstance(voice, dict)
                    and isinstance(voice.get("voice_id"), str)
                }),
                "voice_cast_profile": [
                    {
                        "voice_id": voice["voice_id"],
                        "voice_effect": effect,
                        "tts_model": "gemini-3.8-flash-tts",
                    }
                    for voice in entry["voices"]
                    if isinstance(voice, dict)
                    for effect in voice.get("voice_effects", [])
                ],
                "tts_models_used": [],
                "tts_model_mix": {
                    "flash_turns": 0,
                    "flash_lite_turns": 0,
                    "flash_roles": 0,
                    "flash_lite_roles": 0,
                    "two_speaker_batched_calls": 0,
                },
                "voice_effects_used": sorted({
                    effect
                    for voice in entry["voices"]
                    if isinstance(voice, dict)
                    for effect in voice.get("voice_effects", [])
                    if effect != "none"
                }),
                "speaking_cast_count": len(entry["voices"]),
                "uses_underscore_music": False,
                "has_custom_operator_opening": False,
                "puzzle_styles": [],
                "code_hashes": sorted({
                    hashlib.sha256(
                        ("boo-history-code:" + code).encode("ascii")
                    ).hexdigest()
                    for code in entry["codes_used"]
                    if isinstance(code, str)
                }),
                "rating": None,
                "player_note": None,
            }
            for field in legacy_fields:
                entry[field] = defaults[field]
            model_mix = entry.get("tts_model_mix")
            if (
                type(entry.get("stage_count")) is not int
                or entry["stage_count"] < 0
                or not isinstance(entry.get("length_category"), str)
                or (
                    entry.get("estimated_duration_minutes") is not None
                    and (
                        isinstance(
                            entry["estimated_duration_minutes"],
                            bool,
                        )
                        or not isinstance(
                            entry["estimated_duration_minutes"],
                            (int, float),
                        )
                        or (
                            isinstance(
                                entry["estimated_duration_minutes"], float
                            )
                            and not math.isfinite(
                                entry["estimated_duration_minutes"]
                            )
                        )
                        or entry["estimated_duration_minutes"] < 0
                    )
                )
                or any(
                    type(entry.get(field)) is not int or entry[field] < 0
                    for field in ("play_count", "completed_count", "speaking_cast_count")
                )
                or (
                    entry.get("last_played_at") is not None
                    and not isinstance(entry["last_played_at"], str)
                )
                or (
                    entry.get("rating") is not None
                    and (
                        type(entry["rating"]) is not int
                        or not 1 <= entry["rating"] <= 5
                    )
                )
                or (
                    entry.get("player_note") is not None
                    and (
                        not isinstance(entry["player_note"], str)
                        or entry["player_note"] != entry["player_note"].strip()
                        or len(entry["player_note"]) > 240
                        or _has_forbidden_history_control(entry["player_note"])
                    )
                )
                or entry.get("last_outcome") not in (None, "success", "failure")
                or any(
                    entry.get(field) is not None
                    and not isinstance(entry[field], str)
                    for field in (
                        "last_play_session_id",
                        "last_completed_session_id",
                    )
                )
                or not isinstance(entry.get("voices_used"), list)
                or any(
                    not isinstance(value, str) or not value or value == "Kore"
                    for value in entry["voices_used"]
                )
                or not isinstance(entry.get("voice_cast_profile"), list)
                or any(
                    not isinstance(value, dict)
                    or set(value) != {"voice_id", "voice_effect", "tts_model"}
                    or not isinstance(value.get("voice_id"), str)
                    or not value["voice_id"]
                    or value["voice_id"] == "Kore"
                    or value.get("voice_effect") not in VOICE_EFFECTS
                    or value.get("tts_model") not in history.TTS_MODELS
                    for value in entry["voice_cast_profile"]
                )
                or not isinstance(entry.get("tts_models_used"), list)
                or any(
                    model not in history.TTS_MODELS
                    for model in entry["tts_models_used"]
                )
                or not isinstance(model_mix, dict)
                or set(model_mix) != {
                    "flash_turns",
                    "flash_lite_turns",
                    "flash_roles",
                    "flash_lite_roles",
                    "two_speaker_batched_calls",
                }
                or any(type(value) is not int or value < 0 for value in model_mix.values())
                or not isinstance(entry.get("voice_effects_used"), list)
                or any(
                    effect not in VOICE_EFFECTS or effect == "none"
                    for effect in entry["voice_effects_used"]
                )
                or type(entry.get("uses_underscore_music")) is not bool
                or type(entry.get("has_custom_operator_opening")) is not bool
                or not isinstance(entry.get("puzzle_styles"), list)
                or any(style not in history.PUZZLE_STYLES for style in entry["puzzle_styles"])
                or not isinstance(entry.get("code_hashes"), list)
                or any(
                    not isinstance(value, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", value)
                    for value in entry["code_hashes"]
                )
            ):
                raise PreparedAdventureError(
                    "history_ledger_corrupt",
                    "The local history ledger contains invalid production or feedback metadata.",
                    adventure_id=adventure_id,
                    affected_file=self.history_ledger_path.name,
                    expected="validated spoiler-free history metrics and bounded feedback",
                    actual="invalid extended entry metadata",
                    stage="history_ledger",
                    retry_possible=False,
                    next_action="Preserve the ledger and support report; restore valid metadata from a backup.",
                )
        dismissed = set()
        for item in ledger["dismissed_entries"]:
            if (
                not isinstance(item, dict)
                or set(item) != {"adventure_id", "revision"}
                or not isinstance(item.get("adventure_id"), str)
                or not ID_PATTERN.fullmatch(item["adventure_id"])
                or type(item.get("revision")) is not int
                or item["revision"] < 1
            ):
                raise PreparedAdventureError(
                    "history_ledger_corrupt",
                    "The local adventure history ledger contains an invalid removal marker.",
                    affected_file=self.history_ledger_path.name,
                    expected="dismissed adventure ID and revision pairs",
                    actual="invalid removal marker",
                    stage="history_ledger",
                    retry_possible=False,
                    next_action="Preserve the ledger and support report; restore valid metadata from a backup.",
                )
            identity = (item["adventure_id"], item["revision"])
            if identity in dismissed:
                raise PreparedAdventureError(
                    "history_ledger_corrupt",
                    "The local adventure history ledger contains duplicate removal markers.",
                    affected_file=self.history_ledger_path.name,
                    expected="unique dismissed adventure revisions",
                    actual="duplicate removal marker",
                    stage="history_ledger",
                    retry_possible=False,
                    next_action="Preserve the ledger and support report; restore valid metadata from a backup.",
                )
            dismissed.add(identity)
        return ledger

    def _write_history_ledger(self, ledger):
        content = json.dumps(
            ledger,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        _write_atomic(self.history_ledger_path, content)

    def _installed_history_script(self, revision_root, manifest):
        name = "sources/audio_script.json"
        expected = manifest.get("files", {}).get(name)
        if not isinstance(expected, str):
            return None
        try:
            content = (revision_root / name).read_bytes()
        except OSError as error:
            raise PreparedAdventureError(
                "history_source_unreadable",
                "An installed authored audio script could not be read for history metadata.",
                affected_file=name,
                expected="readable validated script metadata",
                actual=type(error).__name__,
                stage="history_ledger",
                retry_possible=False,
                next_action="Preserve the package and report; restore its validated source file before retrying.",
            ) from error
        if not hmac.compare_digest(hashlib.sha256(content).hexdigest(), expected):
            raise PreparedAdventureError(
                "history_source_hash_mismatch",
                "An installed authored audio script no longer matches its package manifest.",
                affected_file=name,
                expected="registered SHA-256",
                actual="hash mismatch",
                stage="history_ledger",
                retry_possible=False,
                next_action="Restore the exact validated package source from backup.",
            )
        return _strict_json(content, field=name)

    def _installed_history_production(self, revision_root, manifest):
        name = "sources/audio-production.json"
        expected = manifest.get("files", {}).get(name)
        if not isinstance(expected, str):
            return None
        try:
            content = (revision_root / name).read_bytes()
        except OSError as error:
            raise PreparedAdventureError(
                "history_source_unreadable",
                "Installed production metadata could not be read for history.",
                affected_file=name,
                expected="readable validated production metadata",
                actual=type(error).__name__,
                stage="history_ledger",
                retry_possible=False,
                next_action="Preserve the package and report; restore its validated source file before retrying.",
            ) from error
        if not hmac.compare_digest(hashlib.sha256(content).hexdigest(), expected):
            raise PreparedAdventureError(
                "history_source_hash_mismatch",
                "Installed production metadata no longer matches its package manifest.",
                affected_file=name,
                expected="registered SHA-256",
                actual="hash mismatch",
                stage="history_ledger",
                retry_possible=False,
                next_action="Restore the exact validated package source from backup.",
            )
        value = _strict_json(content, field=name)
        return value if isinstance(value, dict) else None

    def _ensure_history_ledger_unlocked(self, registry=None):
        history = self._history_module()
        ledger = self._read_history_ledger()
        missing_file = not self.history_ledger_path.exists()
        registry = registry if registry is not None else self._read_registry()
        dismissed = {
            (item["adventure_id"], item["revision"])
            for item in ledger["dismissed_entries"]
        }
        changed = missing_file or getattr(
            self,
            "_history_ledger_requires_upgrade",
            False,
        )
        for adventure_id, record in registry["adventures"].items():
            if (
                not isinstance(record, dict)
                or record.get("event_kind") != "ordinary"
            ):
                continue
            existing = ledger["entries"].get(adventure_id)
            if existing is not None and (
                not isinstance(existing, dict)
                or (
                    existing.get("stage_count", 0) > 0
                    and "puzzle_styles" in existing
                )
            ):
                continue
            revision = (
                existing.get("revision")
                if isinstance(existing, dict)
                else record.get("active_revision")
            )
            if type(revision) is not int:
                available_revisions = [
                    int(value)
                    for value in record.get("revisions", {})
                    if isinstance(value, str) and value.isdecimal()
                ]
                revision = max(available_revisions, default=None)
            if type(revision) is not int:
                continue
            revision_info = record.get("revisions", {}).get(str(revision))
            if not isinstance(revision_info, dict):
                continue
            if (adventure_id, revision) in dismissed:
                continue
            revision_root, manifest, adventure = self._read_installed_adventure(
                adventure_id, revision, revision_info
            )
            if adventure.get("event_kind") != "ordinary":
                continue
            audio_script = self._installed_history_script(revision_root, manifest)
            production_metadata = self._installed_history_production(
                revision_root,
                manifest,
            )
            entry = history.entry_from_adventure(
                adventure,
                revision_info.get("imported_at"),
                (
                    existing.get("played_at")
                    if isinstance(existing, dict)
                    else record.get("played_at")
                ),
                audio_script,
                production_metadata,
            )
            if entry is not None:
                if isinstance(existing, dict):
                    for field in (
                        "imported_at",
                        "played_at",
                        "play_count",
                        "completed_count",
                        "last_played_at",
                        "last_outcome",
                        "last_play_session_id",
                        "last_completed_session_id",
                        "rating",
                        "player_note",
                        "removed_from_library",
                        "removed_at",
                    ):
                        if field in existing:
                            entry[field] = existing[field]
                ledger["entries"][adventure_id] = entry
                changed = True
        if changed:
            self._write_history_ledger(ledger)
        return ledger

    def _record_history_import_unlocked(
        self,
        adventure,
        revision_info,
        registry_record,
        audio_script=None,
        production_metadata=None,
    ):
        if not isinstance(adventure, dict) or adventure.get("event_kind") != "ordinary":
            return "excluded"
        history = self._history_module()
        ledger = self._ensure_history_ledger_unlocked()
        adventure_id = adventure.get("adventure_id")
        revision = adventure.get("revision")
        if not isinstance(adventure_id, str) or type(revision) is not int:
            return "excluded"
        existing = ledger["entries"].get(adventure_id)
        if isinstance(existing, dict) and existing["revision"] > revision:
            return "preserved_newer_revision"
        dismissed = ledger["dismissed_entries"]
        if any(
            item["adventure_id"] == adventure_id
            and item["revision"] >= revision
            for item in dismissed
        ):
            return "dismissed"
        ledger["dismissed_entries"] = [
            item for item in dismissed
            if not (
                item["adventure_id"] == adventure_id
                and item["revision"] < revision
            )
        ]
        entry = history.entry_from_adventure(
            adventure,
            revision_info.get("imported_at"),
            (
                existing.get("played_at")
                if isinstance(existing, dict) and existing.get("played_at")
                else registry_record.get("played_at")
            ),
            audio_script,
            production_metadata,
        )
        if entry is None:
            return "excluded"
        if isinstance(existing, dict):
            for field in (
                "play_count",
                "completed_count",
                "last_played_at",
                "last_outcome",
                "last_play_session_id",
                "last_completed_session_id",
                "rating",
                "player_note",
            ):
                if field in existing:
                    entry[field] = existing[field]
        ledger["entries"][adventure_id] = entry
        self._write_history_ledger(ledger)
        return "recorded"

    def _record_history_import_safely(
        self,
        adventure,
        revision_info,
        registry_record,
        audio_script=None,
        production_metadata=None,
    ):
        try:
            return self._record_history_import_unlocked(
                adventure,
                revision_info,
                registry_record,
                audio_script,
                production_metadata,
            ), None
        except (OSError, RuntimeError, ValueError) as error:
            LOGGER.error(
                "Prepared adventure imported but its history ledger update failed "
                "adventure_id=%s revision=%s error_type=%s.",
                adventure.get("adventure_id") if isinstance(adventure, dict) else None,
                adventure.get("revision") if isinstance(adventure, dict) else None,
                type(error).__name__,
            )
            return "unavailable", type(error).__name__

    def _set_history_played_unlocked(self, adventure_id, revision, played_at):
        registry = self._read_registry()
        ledger = self._ensure_history_ledger_unlocked(registry)
        entry = ledger["entries"].get(adventure_id)
        record = registry.get("adventures", {}).get(adventure_id)
        if (
            not isinstance(entry, dict)
            or not isinstance(record, dict)
            or record.get("event_kind") != "ordinary"
        ):
            return
        entry["played_at"] = played_at
        self._write_history_ledger(ledger)

    def mark_started(self, adventure_id, revision, started_at, session_id):
        if (
            not isinstance(adventure_id, str)
            or not ID_PATTERN.fullmatch(adventure_id)
            or type(revision) is not int
            or revision < 1
            or not isinstance(session_id, str)
            or not re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", session_id)
        ):
            return
        if not isinstance(started_at, str) or not started_at:
            started_at = datetime.now(timezone.utc).isoformat(
                timespec="seconds"
            )
        with self._locked():
            registry = self._read_registry()
            record = registry.get("adventures", {}).get(adventure_id)
            if (
                not isinstance(record, dict)
                or record.get("event_kind") != "ordinary"
                or str(revision) not in record.get("revisions", {})
            ):
                return
            ledger = self._ensure_history_ledger_unlocked(registry)
            entry = ledger["entries"].get(adventure_id)
            if not isinstance(entry, dict):
                return
            if entry.get("last_play_session_id") != session_id:
                entry["play_count"] += 1
            entry["last_play_session_id"] = session_id
            entry["last_played_at"] = started_at
            self._write_history_ledger(ledger)

    def _set_history_completed_unlocked(
        self,
        adventure_id,
        revision,
        completed_at,
        outcome,
        session_id,
    ):
        registry = self._read_registry()
        record = registry.get("adventures", {}).get(adventure_id)
        if (
            not isinstance(record, dict)
            or record.get("event_kind") != "ordinary"
        ):
            return
        ledger = self._ensure_history_ledger_unlocked(registry)
        entry = ledger["entries"].get(adventure_id)
        if not isinstance(entry, dict):
            return
        if not isinstance(session_id, str) or not session_id:
            session_id = f"completed:{revision}:{completed_at}"
        if entry.get("last_completed_session_id") != session_id:
            entry["completed_count"] += 1
        if entry["play_count"] == 0:
            entry["play_count"] = 1
        entry["last_completed_session_id"] = session_id
        entry["last_played_at"] = completed_at
        entry["last_outcome"] = (
            outcome if outcome in ("success", "failure") else None
        )
        entry["played_at"] = entry.get("played_at") or completed_at
        self._write_history_ledger(ledger)

    def history_ledger(self):
        history = self._history_module()
        with self._locked():
            ledger = self._ensure_history_ledger_unlocked()
            return [
                history.public_entry(entry)
                for entry in sorted(
                    ledger["entries"].values(),
                    key=history.entry_date,
                    reverse=True,
                )
            ]

    def save_history_feedback(
        self,
        adventure_id,
        revision,
        rating,
        player_note,
        *,
        preserve_player_note=False,
    ):
        if (
            not isinstance(adventure_id, str)
            or not ID_PATTERN.fullmatch(adventure_id)
            or type(revision) is not int
            or revision < 1
            or (
                rating is not None
                and (type(rating) is not int or not 1 <= rating <= 5)
            )
            or (
                not preserve_player_note
                and player_note is not None
                and not isinstance(player_note, str)
            )
            or type(preserve_player_note) is not bool
            or (preserve_player_note and player_note is not None)
        ):
            raise PreparedAdventureError(
                "invalid_history_feedback",
                "Feedback must identify a story and include a rating from 1 to 5 or a short note.",
                stage="history_ledger",
                retry_possible=False,
                next_action="Refresh the story history and enter a valid rating or note.",
            )
        note = (
            None
            if preserve_player_note
            else player_note.strip()
            if player_note is not None
            else None
        )
        if note == "":
            note = None
        if note is not None:
            if _has_forbidden_history_control(note):
                raise PreparedAdventureError(
                    "invalid_history_feedback",
                    "The player note cannot contain control characters.",
                    stage="history_ledger",
                    retry_possible=False,
                    next_action="Remove control characters and save the note again.",
                )
            note = _normalize_history_player_note(note)
            if note == "":
                note = None
        if note is not None and len(note) > 240:
            raise PreparedAdventureError(
                "invalid_history_feedback",
                "The player note must be 240 characters or fewer.",
                stage="history_ledger",
                retry_possible=False,
                next_action="Shorten the note and save it again.",
            )
        with self._locked():
            ledger = self._ensure_history_ledger_unlocked()
            entry = ledger["entries"].get(adventure_id)
            if not isinstance(entry, dict) or entry.get("revision") != revision:
                raise PreparedAdventureError(
                    "history_entry_not_found",
                    "That story is no longer present in the permanent history ledger.",
                    adventure_id=adventure_id,
                    stage="history_ledger",
                    retry_possible=False,
                    next_action="Refresh View / Copy History and choose an existing ordinary story.",
                )
            if entry.get("event_kind", "ordinary") != "ordinary":
                raise PreparedAdventureError(
                    "special_history_feedback_forbidden",
                    "Feedback is available only for ordinary adventures.",
                    adventure_id=adventure_id,
                    stage="history_ledger",
                    retry_possible=False,
                    next_action="Choose an ordinary adventure from the permanent history ledger.",
                )
            if preserve_player_note:
                note = entry.get("player_note")
            entry["rating"] = rating
            entry["player_note"] = note
            self._write_history_ledger(ledger)
            return self._history_module().public_entry(entry)

    def history_entries_for_preflight(self):
        with self._locked():
            ledger = self._ensure_history_ledger_unlocked()
            return copy.deepcopy(list(ledger["entries"].values()))

    def history_summary(self):
        history = self._history_module()
        try:
            from . import creative_resources
        except ImportError:
            import creative_resources
        with self._locked():
            ledger = self._ensure_history_ledger_unlocked()
            return history.history_summary(
                list(ledger["entries"].values()),
                theme_profiles=creative_resources.THEME_PROFILES,
            )

    def showrunner_brief(self):
        history = self._history_module()
        try:
            from . import creative_resources
        except ImportError:
            import creative_resources
        with self._locked():
            ledger = self._ensure_history_ledger_unlocked()
            return history.build_showrunner_brief(
                list(ledger["entries"].values()),
                theme_profiles=creative_resources.THEME_PROFILES,
            )

    def remove_history_entry(self, adventure_id, revision):
        if (
            not isinstance(adventure_id, str)
            or not ID_PATTERN.fullmatch(adventure_id)
            or type(revision) is not int
            or revision < 1
        ):
            raise PreparedAdventureError(
                "invalid_history_identity",
                "Select a valid adventure history entry.",
                stage="history_ledger",
                retry_possible=False,
                next_action="Refresh the history list and select a valid entry.",
            )
        with self._locked():
            ledger = self._ensure_history_ledger_unlocked()
            entry = ledger["entries"].get(adventure_id)
            if not isinstance(entry, dict) or entry.get("revision") != revision:
                return {
                    "adventure_id": adventure_id,
                    "revision": revision,
                    "status": "not_found",
                    "dismissed_from_backfill": False,
                }
            registry = self._read_registry()
            record = registry["adventures"].get(adventure_id)
            installed = (
                isinstance(record, dict)
                and record.get("event_kind") == "ordinary"
                and str(revision) in record.get("revisions", {})
            )
            del ledger["entries"][adventure_id]
            if installed:
                identity = {"adventure_id": adventure_id, "revision": revision}
                if identity not in ledger["dismissed_entries"]:
                    ledger["dismissed_entries"].append(identity)
            self._write_history_ledger(ledger)
            return {
                "adventure_id": adventure_id,
                "revision": revision,
                "status": "removed",
                "dismissed_from_backfill": installed,
            }

    def _read_registry(self):
        try:
            data = self.registry_path.read_bytes()
        except FileNotFoundError:
            return {"version": REGISTRY_VERSION, "adventures": {}}
        except OSError as error:
            raise PreparedAdventureError(
                "registry_unreadable",
                "The prepared-adventure registry could not be read.",
                affected_file="registry.json",
                expected="readable protected registry",
                actual=type(error).__name__,
                stage="registry",
                retry_possible=False,
                next_action="Preserve the registry file and support report; restore it from a known-good backup.",
            ) from error
        try:
            registry = _strict_json(data, field="registry.json")
        except PreparedAdventureError as error:
            raise PreparedAdventureError(
                "registry_corrupt",
                "The prepared-adventure registry is corrupt; no fresh registry was created.",
                affected_file="registry.json",
                expected=f"valid registry version {REGISTRY_VERSION}",
                actual="invalid JSON",
                stage="registry",
                retry_possible=False,
                next_action="Preserve existing adventure revisions and restore the registry from backup.",
            ) from error
        if (
            not isinstance(registry, dict)
            or registry.get("version") != REGISTRY_VERSION
            or not isinstance(registry.get("adventures"), dict)
        ):
            raise PreparedAdventureError(
                "registry_unsupported",
                "The prepared-adventure registry format is unsupported.",
                affected_file="registry.json",
                expected=f"registry version {REGISTRY_VERSION}",
                actual="invalid or unsupported format",
                stage="registry",
                retry_possible=False,
                next_action="Do not reset the registry; preserve revisions and restore a compatible registry backup.",
            )
        record_fields = {
            "event_kind", "theme_id", "difficulty", "title", "description",
            "enabled", "active_revision", "played_at", "played_revisions",
            "revisions",
        }
        required_revision_fields = {
            "content_sha256", "file_hashes", "validation_status",
            "publication_status", "imported_at", "required_event_count",
            "enabled",
        }
        optional_revision_fields = {
            "source_manifest_sha256",
            "installed_manifest_sha256",
        }
        revision_fields = required_revision_fields | optional_revision_fields
        registry = {
            "version": registry["version"],
            "adventures": {
                adventure_id: (
                    {
                        key: value
                        for key, value in record.items()
                        if key in record_fields and key != "revisions"
                    }
                    | {
                        "revisions": {
                            revision: (
                                {
                                    key: value
                                    for key, value in revision_info.items()
                                    if key in revision_fields
                                }
                                if isinstance(revision_info, dict)
                                else revision_info
                            )
                            for revision, revision_info in record.get(
                                "revisions", {}
                            ).items()
                        }
                        if isinstance(record.get("revisions"), dict)
                        else record.get("revisions")
                    }
                    if isinstance(record, dict)
                    else record
                )
                for adventure_id, record in registry["adventures"].items()
            },
        }
        for adventure_id, record in registry["adventures"].items():
            if (
                not isinstance(adventure_id, str)
                or not ID_PATTERN.fullmatch(adventure_id)
                or not isinstance(record, dict)
                or not record_fields.issubset(record)
                or not isinstance(record.get("event_kind"), str)
                or record["event_kind"] not in {"ordinary", "special"}
                or not isinstance(record.get("theme_id"), str)
                or type(record.get("difficulty")) is not int
                or not 1 <= record["difficulty"] <= 5
                or not isinstance(record.get("title"), str)
                or not isinstance(record.get("description"), str)
                or type(record.get("enabled")) is not bool
                or (
                    record.get("active_revision") is not None
                    and (
                        type(record["active_revision"]) is not int
                        or record["active_revision"] < 1
                    )
                )
                or (
                    record.get("played_at") is not None
                    and not isinstance(record["played_at"], str)
                )
                or not isinstance(record.get("played_revisions"), list)
                or not isinstance(record.get("revisions"), dict)
                or not record["revisions"]
            ):
                raise PreparedAdventureError(
                    "registry_corrupt",
                    "The prepared-adventure registry contains an invalid adventure record.",
                    affected_file="registry.json",
                    expected="complete, typed adventure records",
                    actual="invalid record",
                    stage="registry",
                    retry_possible=False,
                    next_action="Preserve the registry and revisions; restore a known-good registry backup.",
                )
            revision_keys = set(record["revisions"])
            if (
                any(
                    not isinstance(key, str)
                    or not key.isdecimal()
                    or len(key) > 6
                    or str(int(key)) != key
                    or int(key) < 1
                    or not isinstance(info, dict)
                    or not required_revision_fields.issubset(info)
                    or not isinstance(info.get("content_sha256"), str)
                    or not SHA256_PATTERN.fullmatch(info["content_sha256"])
                    or any(
                        field in info
                        and (
                            not isinstance(info[field], str)
                            or not SHA256_PATTERN.fullmatch(info[field])
                        )
                        for field in (
                            "source_manifest_sha256",
                            "installed_manifest_sha256",
                        )
                    )
                    or not isinstance(info.get("file_hashes"), dict)
                    or not info["file_hashes"]
                    or info.get("validation_status") not in {"ready", "needs_review"}
                    or (
                        info.get("validation_status") == "needs_review"
                        and info.get("enabled") is not False
                    )
                    or not isinstance(info.get("publication_status"), str)
                    or info["publication_status"] not in {
                        "published", "awaiting_explicit_publication",
                    }
                    or type(info.get("required_event_count")) is not int
                    or info["required_event_count"] < 1
                    or type(info.get("enabled")) is not bool
                    for key, info in record["revisions"].items()
                )
                or any(
                    not isinstance(name, str)
                    or _safe_package_path(name) != name
                    or not isinstance(digest, str)
                    or not SHA256_PATTERN.fullmatch(digest)
                    for info in record["revisions"].values()
                    for name, digest in info["file_hashes"].items()
                )
                or any(
                    type(revision) is not int
                    or str(revision) not in revision_keys
                    for revision in record["played_revisions"]
                )
                or len(record["played_revisions"])
                != len(set(record["played_revisions"]))
                or (
                    record["active_revision"] is not None
                    and str(record["active_revision"]) not in revision_keys
                )
                or (
                    record["active_revision"] is not None
                    and record["revisions"][str(record["active_revision"])][
                        "validation_status"
                    ] != "ready"
                )
            ):
                raise PreparedAdventureError(
                    "registry_corrupt",
                    "The prepared-adventure registry contains an invalid revision record.",
                    affected_file="registry.json",
                    expected="immutable revisions with valid hashes and publication state",
                    actual="invalid revision metadata",
                    stage="registry",
                    retry_possible=False,
                    next_action="Preserve existing adventure revisions and restore the registry from backup.",
                )
        for record in registry["adventures"].values():
            if record.get("event_kind") != "special":
                continue
            ready_revisions = []
            for revision_text, revision_info in record["revisions"].items():
                if revision_info.get("validation_status") != "ready":
                    continue
                if (
                    revision_info.get("publication_status")
                    == "awaiting_explicit_publication"
                ):
                    revision_info["enabled"] = False
                    continue
                revision_info["publication_status"] = "published"
                revision_info["enabled"] = True
                ready_revisions.append(int(revision_text))
            active_revision = record.get("active_revision")
            if active_revision not in ready_revisions:
                active_revision = max(ready_revisions, default=None)
            record["active_revision"] = active_revision
            record["enabled"] = active_revision is not None
        return registry

    def _write_registry(self, registry):
        registry = {
            "version": registry["version"],
            "adventures": {
                adventure_id: {
                    key: value
                    for key, value in record.items()
                    if key in {
                        "event_kind", "theme_id", "difficulty", "title",
                        "description", "enabled", "active_revision",
                        "played_at", "played_revisions", "revisions",
                    }
                }
                | {
                    "revisions": {
                        revision: {
                            key: value
                            for key, value in revision_info.items()
                            if key in {
                                "content_sha256", "file_hashes",
                                "validation_status", "publication_status",
                                "imported_at", "required_event_count", "enabled",
                                "source_manifest_sha256",
                                "installed_manifest_sha256",
                            }
                        }
                        for revision, revision_info in record["revisions"].items()
                    }
                }
                for adventure_id, record in registry["adventures"].items()
            },
        }
        serialized = json.dumps(
            registry, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        _write_atomic(self.registry_path, serialized)
        with self._catalog_cache_lock:
            self._public_adventures_cache_signature = None
            self._public_adventures_cache = None

    def migrate_legacy_specials(self):
        """Normalize saved special metadata without changing immutable package files."""
        with self._locked():
            registry = self._read_registry()
            self._write_registry(registry)

    def _verify_installed_files(
        self, revision_root, file_hashes, adventure_id, revision
    ):
        actual_files = {}
        try:
            for path in revision_root.rglob("*"):
                if path.is_symlink():
                    raise ValueError("symbolic link in installed revision")
                if path.is_dir():
                    continue
                relative = path.relative_to(revision_root).as_posix()
                if _safe_package_path(relative) != relative:
                    raise ValueError("unsafe path in installed revision")
                actual_files[relative] = path.read_bytes()
        except (OSError, ValueError) as error:
            raise PreparedAdventureError(
                "published_revision_corrupt",
                "An installed adventure revision could not be safely verified.",
                adventure_id=adventure_id,
                revision=revision,
                expected="the complete immutable package file set",
                actual=type(error).__name__,
                stage="revision_integrity",
                retry_possible=False,
                next_action="Preserve the revision and restore its exact files from backup.",
            ) from error
        if set(actual_files) != set(file_hashes):
            raise PreparedAdventureError(
                "published_revision_file_set_mismatch",
                "An installed adventure revision has missing or unexpected files.",
                adventure_id=adventure_id,
                revision=revision,
                expected="the registered immutable file set",
                actual="missing or unexpected file",
                stage="revision_integrity",
                retry_possible=False,
                next_action="Preserve the revision and restore its exact files from backup.",
            )
        for name, content in actual_files.items():
            actual_hash = hashlib.sha256(content).hexdigest()
            if not hmac.compare_digest(file_hashes[name], actual_hash):
                raise PreparedAdventureError(
                    "published_revision_hash_mismatch",
                    "An installed adventure file no longer matches its registry hash.",
                    field=name,
                    adventure_id=adventure_id,
                    revision=revision,
                    expected=file_hashes[name],
                    actual=actual_hash,
                    affected_file=name,
                    stage="revision_integrity",
                    retry_possible=False,
                    next_action="Restore the exact immutable revision from backup.",
                )

    def _verified_master_backup_files(self, registry):
        backup_root = self.root / ".master-prune-backups"
        if not backup_root.is_dir():
            return []
        grouped = {}
        try:
            for path in backup_root.rglob("*"):
                if path.is_symlink():
                    continue
                if not path.is_file():
                    continue
                relative = path.relative_to(backup_root)
                if (
                    len(relative.parts) < 5
                    or not ID_PATTERN.fullmatch(relative.parts[0])
                    or not relative.parts[1].isdecimal()
                    or not re.fullmatch(r"[a-f0-9]{16}", relative.parts[2])
                    or relative.parts[3] != "masters"
                ):
                    continue
                grouped.setdefault(
                    (relative.parts[0], relative.parts[1]), []
                ).append(path)
        except OSError:
            return []
        eligible = []
        for (adventure_id, revision_text), paths in grouped.items():
            revision_info = (
                registry.get("adventures", {})
                .get(adventure_id, {})
                .get("revisions", {})
                .get(revision_text)
            )
            if (
                not isinstance(revision_info, dict)
                or any(
                    name.startswith("masters/")
                    for name in revision_info.get("file_hashes", {})
                )
            ):
                continue
            try:
                revision = int(revision_text)
                revision_root, _manifest, _adventure = (
                    self._read_installed_adventure(
                        adventure_id,
                        revision,
                        revision_info,
                    )
                )
                self._verify_installed_files(
                    revision_root,
                    revision_info["file_hashes"],
                    adventure_id,
                    revision,
                )
                eligible.extend((path, path.stat().st_size) for path in paths)
            except (
                PreparedAdventureError,
                OSError,
                TypeError,
                ValueError,
                KeyError,
            ):
                continue
        return eligible

    def prune_unused_masters(self, *, expected_bytes=None):
        """Remove verified installed master copies while preserving playable bytes."""
        summary = {
            "status": "completed",
            "revisions_pruned": 0,
            "bytes_reclaimed": 0,
            "bytes_available": 0,
            "skipped": 0,
            "warnings": [],
        }
        with self._locked():
            registry = self._read_registry()
            for adventure_id, record in registry["adventures"].items():
                if not isinstance(record, dict):
                    continue
                revisions = record.get("revisions")
                if not isinstance(revisions, dict):
                    continue
                for revision_text, revision_info in revisions.items():
                    if not isinstance(revision_info, dict):
                        continue
                    revision_root = (
                        self.root / adventure_id / "revisions" / revision_text
                    )
                    if not (revision_root / "masters").exists():
                        continue
                    try:
                        revision = int(revision_text)
                        revision_root, _manifest, _adventure = (
                            self._read_installed_adventure(
                                adventure_id,
                                revision,
                                revision_info,
                            )
                        )
                        self._verify_installed_files(
                            revision_root,
                            revision_info["file_hashes"],
                            adventure_id,
                            revision,
                        )
                        summary["bytes_available"] += sum(
                            (revision_root / name).stat().st_size
                            for name in revision_info["file_hashes"]
                            if name.startswith("masters/")
                        )
                    except (
                        PreparedAdventureError,
                        OSError,
                        TypeError,
                        ValueError,
                        KeyError,
                    ):
                        continue
            backup_files = self._verified_master_backup_files(registry)
            summary["bytes_available"] += sum(
                size for _path, size in backup_files
            )
            if (
                expected_bytes is not None
                and summary["bytes_available"] != expected_bytes
            ):
                summary["status"] = "stale"
                return summary
            for adventure_id, record in registry["adventures"].items():
                if not isinstance(record, dict):
                    continue
                revisions = record.get("revisions")
                if not isinstance(revisions, dict):
                    continue
                for revision_text, revision_info in revisions.items():
                    if not isinstance(revision_info, dict):
                        continue
                    try:
                        revision = int(revision_text)
                    except (TypeError, ValueError):
                        continue
                    revision_root = (
                        self.root / adventure_id / "revisions" / revision_text
                    )
                    masters_root = revision_root / "masters"
                    if not masters_root.exists():
                        continue
                    label = f"{adventure_id}@{revision}"
                    try:
                        revision_root, manifest, adventure = (
                            self._read_installed_adventure(
                                adventure_id,
                                revision,
                                revision_info,
                            )
                        )
                        self._verify_installed_files(
                            revision_root,
                            revision_info["file_hashes"],
                            adventure_id,
                            revision,
                        )
                        old_adventure_bytes = (
                            revision_root / "adventure.json"
                        ).read_bytes()
                        old_manifest_bytes = (
                            revision_root / "manifest.json"
                        ).read_bytes()
                        masters = [
                            name
                            for name in revision_info["file_hashes"]
                            if name.startswith("masters/")
                        ]
                        reclaimable_bytes = sum(
                            (revision_root / name).stat().st_size
                            for name in masters
                        )
                        installed_adventure = copy.deepcopy(adventure)
                        installed_adventure["original_masters"] = []
                        new_adventure_bytes = json.dumps(
                            installed_adventure,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode("utf-8")
                        new_file_hashes = {
                            name: digest
                            for name, digest in revision_info[
                                "file_hashes"
                            ].items()
                            if not name.startswith("masters/")
                            and name not in {"adventure.json", "manifest.json"}
                        }
                        new_file_hashes["adventure.json"] = hashlib.sha256(
                            new_adventure_bytes
                        ).hexdigest()
                        new_manifest = {
                            "package_schema_version": PACKAGE_SCHEMA_VERSION,
                            "files": dict(sorted(new_file_hashes.items())),
                        }
                        new_manifest_bytes = json.dumps(
                            new_manifest,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode("utf-8")
                        new_file_hashes["manifest.json"] = hashlib.sha256(
                            new_manifest_bytes
                        ).hexdigest()
                    except (
                        PreparedAdventureError,
                        OSError,
                        TypeError,
                        ValueError,
                        KeyError,
                    ) as error:
                        summary["skipped"] += 1
                        summary["warnings"].append({
                            "revision": label,
                            "code": (
                                error.code
                                if isinstance(error, PreparedAdventureError)
                                else "revision_preverification_failed"
                            ),
                            "stage": "revision_preverification",
                        })
                        continue

                    operation_id = os.urandom(8).hex()
                    staging_root = self.root / ".master-prune-staging" / operation_id
                    backup_root = (
                        self.root
                        / ".master-prune-backups"
                        / adventure_id
                        / revision_text
                        / operation_id
                        / "masters"
                    )
                    staging_root.mkdir(parents=True, exist_ok=False)
                    try:
                        _write_atomic(
                            staging_root / "adventure.json",
                            new_adventure_bytes,
                        )
                        _write_atomic(
                            staging_root / "manifest.json",
                            new_manifest_bytes,
                        )
                    except OSError as error:
                        shutil.rmtree(staging_root, ignore_errors=True)
                        summary["skipped"] += 1
                        summary["warnings"].append({
                            "revision": label,
                            "code": "revision_staging_failed",
                            "stage": "revision_staging",
                            "error_type": type(error).__name__,
                        })
                        continue

                    old_revision_info = copy.deepcopy(revision_info)
                    backup_moved = False
                    adventure_replaced = False
                    manifest_replaced = False
                    metadata_updated = False
                    try:
                        backup_root.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(masters_root, backup_root)
                        backup_moved = True
                        os.replace(
                            staging_root / "adventure.json",
                            revision_root / "adventure.json",
                        )
                        adventure_replaced = True
                        os.replace(
                            staging_root / "manifest.json",
                            revision_root / "manifest.json",
                        )
                        manifest_replaced = True
                        revision_info["file_hashes"] = new_file_hashes
                        revision_info["installed_manifest_sha256"] = (
                            new_file_hashes["manifest.json"]
                        )
                        revision_info.setdefault(
                            "source_manifest_sha256",
                            hashlib.sha256(old_manifest_bytes).hexdigest(),
                        )
                        metadata_updated = True
                        self._write_registry(registry)
                        self._verify_installed_files(
                            revision_root,
                            new_file_hashes,
                            adventure_id,
                            revision,
                        )
                        self._read_installed_adventure(
                            adventure_id,
                            revision,
                            revision_info,
                        )
                    except Exception as error:
                        rollback_error = None
                        try:
                            if adventure_replaced:
                                _write_atomic(
                                    revision_root / "adventure.json",
                                    old_adventure_bytes,
                                )
                            if manifest_replaced:
                                _write_atomic(
                                    revision_root / "manifest.json",
                                    old_manifest_bytes,
                                )
                            if backup_moved and backup_root.exists():
                                os.replace(backup_root, masters_root)
                            if metadata_updated:
                                revision_info.clear()
                                revision_info.update(old_revision_info)
                                self._write_registry(registry)
                        except (OSError, RuntimeError, ValueError) as restore_error:
                            rollback_error = restore_error
                        if rollback_error is not None:
                            raise PreparedAdventureError(
                                "master_prune_rollback_failed",
                                "Master-copy clean-up could not be rolled back safely; the revision and backup were preserved.",
                                adventure_id=adventure_id,
                                revision=revision,
                                expected="the original installed revision and registry",
                                actual=type(rollback_error).__name__,
                                stage="cleanup_rollback",
                                retry_possible=False,
                                next_action="Do not remove the preserved master backup. Restore the revision and registry from the support report.",
                            ) from error
                        summary["skipped"] += 1
                        summary["warnings"].append({
                            "revision": label,
                            "code": "revision_update_failed",
                            "stage": "revision_update",
                            "error_type": type(error).__name__,
                        })
                        continue
                    finally:
                        if staging_root.exists():
                            shutil.rmtree(staging_root, ignore_errors=True)

                    try:
                        shutil.rmtree(backup_root)
                    except OSError as error:
                        summary["skipped"] += 1
                        summary["warnings"].append({
                            "revision": label,
                            "code": "master_backup_cleanup_failed",
                            "stage": "backup_cleanup",
                            "error_type": type(error).__name__,
                        })
                    else:
                        summary["revisions_pruned"] += 1
                        summary["bytes_reclaimed"] += reclaimable_bytes
            backup_root = self.root / ".master-prune-backups"
            for path, size in backup_files:
                try:
                    path.unlink()
                except OSError as error:
                    summary["skipped"] += 1
                    summary["warnings"].append({
                        "revision": "master-backup",
                        "code": "master_backup_cleanup_failed",
                        "stage": "backup_cleanup",
                        "error_type": type(error).__name__,
                    })
                    continue
                summary["bytes_reclaimed"] += size
                parent = path.parent
                while parent != backup_root and backup_root in parent.parents:
                    try:
                        parent.rmdir()
                    except OSError:
                        break
                    parent = parent.parent
        if summary["skipped"]:
            summary["status"] = (
                "partial" if summary["revisions_pruned"] else "failed"
            )
        return summary

    def _validate(self, files, adventure, adventure_id, revision):
        _, _, metadata = _validate_metadata(adventure)
        _validate_characters(adventure, adventure_id, revision)
        _validate_case(adventure, adventure_id, revision)
        _validate_source_audio_script(files, adventure_id, revision)
        _validate_original_masters(
            adventure, files, adventure_id, revision
        )
        if adventure.get("written_only") is True:
            return "incomplete", [
                {
                    "code": "written_only_not_playable",
                    "field": "written_only",
                    "expected": "complete local playback events",
                    "actual": "authored source only",
                }
            ]
        _validate_reviews(adventure, adventure_id, revision)
        _validate_playback_events(adventure, files, adventure_id, revision)
        _validate_cover(adventure, files, adventure_id, revision)
        _validate_shared_assets(
            adventure,
            self.shared_asset_resolver,
            adventure_id,
            revision,
        )
        return "ready", []

    def import_packages(self, sources):
        results = []
        for index, source in enumerate(sources, start=1):
            try:
                result = self._import_one(source, index)
            except PreparedAdventureError as error:
                result = error.as_result(index)
            except Exception as error:
                LOGGER.exception(
                    "Prepared adventure import failed package_index=%s error_type=%s",
                    index,
                    type(error).__name__,
                )
                result = PreparedAdventureError(
                    "unexpected_import_failure",
                    "The package import failed unexpectedly; other batch items were still processed.",
                    expected="package import completes or returns a specific validation outcome",
                    actual=type(error).__name__,
                    stage="import",
                    retry_possible=False,
                    next_action="Preserve the package and report; inspect the protected diagnostic before retrying.",
                ).as_result(index)
            results.append(result)
        return results

    def _import_one(self, source, package_index):
        files, manifest, adventure, fingerprint = _read_package(source)
        adventure_id, revision, metadata = _validate_metadata(adventure)
        package_id = f"{adventure_id}@{revision}"
        try:
            validation_status, validation_issues = self._validate(
                files, adventure, adventure_id, revision
            )
        except PreparedAdventureError as error:
            error.package_id = package_id
            error.adventure_id = adventure_id
            error.revision = revision
            raise
        history_script = None
        if "sources/audio_script.json" in files:
            history_script = _strict_json(
                files["sources/audio_script.json"],
                field="sources/audio_script.json",
            )
        history_production = None
        if "sources/audio-production.json" in files:
            parsed_production = _strict_json(
                files["sources/audio-production.json"],
                field="sources/audio-production.json",
            )
            if isinstance(parsed_production, dict):
                history_production = parsed_production

        if validation_status == "incomplete":
            return {
                "package_index": package_index,
                "package_id": package_id,
                "adventure_id": adventure_id,
                "revision": revision,
                "import_operation_status": "incomplete",
                "validation_status": "incomplete",
                "publication_status": "not_published",
                "playback_readiness": "not_ready",
                "failed_condition": validation_issues[0],
                "existing_content_preserved": True,
                "retry_possible": True,
                "next_action": "Complete the authored-script preparation pipeline and export a new package.",
            }
        readiness_status = "ready"
        review_document = files.get("sources/production-review-report.json")
        if review_document is not None:
            review_report = _strict_json(
                review_document,
                field="sources/production-review-report.json",
            )
            if (
                not isinstance(review_report, dict)
                or type(review_report.get("schema_version")) is not int
                or review_report.get("schema_version") != 1
                or not isinstance(review_report.get("outcome"), str)
                or review_report.get("outcome")
                not in {"ready_for_import", "needs_review"}
                or type(review_report.get("activation_blocked")) is not bool
                or (
                    review_report.get("outcome") == "needs_review"
                    and review_report.get("activation_blocked") is not True
                )
                or (
                    review_report.get("outcome") == "ready_for_import"
                    and review_report.get("activation_blocked") is not False
                )
            ):
                raise PreparedAdventureError(
                    "production_review_report_invalid",
                    "The production review report has an invalid or contradictory readiness state.",
                    affected_file="sources/production-review-report.json",
                    expected="schema version 1 with matching outcome and activation guard",
                    actual="invalid readiness metadata",
                    stage="review",
                    next_action="Preserve the package and regenerate its production review report.",
                )
            if review_report["outcome"] == "needs_review":
                readiness_status = "needs_review"

        source_manifest_sha256 = hashlib.sha256(files["manifest.json"]).hexdigest()
        installed_files = dict(files)
        for name in tuple(installed_files):
            if name.startswith("masters/"):
                del installed_files[name]
        installed_adventure = copy.deepcopy(adventure)
        if "original_masters" in installed_adventure:
            installed_adventure["original_masters"] = []
        installed_files["adventure.json"] = json.dumps(
            installed_adventure,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        installed_manifest = {
            "package_schema_version": PACKAGE_SCHEMA_VERSION,
            "files": {
                name: hashlib.sha256(content).hexdigest()
                for name, content in sorted(installed_files.items())
                if name != "manifest.json"
            },
        }
        installed_files["manifest.json"] = json.dumps(
            installed_manifest,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        installed_manifest_sha256 = hashlib.sha256(
            installed_files["manifest.json"]
        ).hexdigest()

        self.root.mkdir(parents=True, exist_ok=True)
        with self._locked():
            _validate_shared_assets(
                adventure,
                self.shared_asset_resolver,
                adventure_id,
                revision,
            )
            registry = self._read_registry()
            existing = registry["adventures"].get(adventure_id)
            if existing is not None:
                if (
                    existing.get("event_kind") != adventure["event_kind"]
                    or existing.get("theme_id") != metadata["theme_id"]
                    or existing.get("difficulty") != metadata["difficulty"]
                ):
                    raise PreparedAdventureError(
                        "identity_conflict",
                        "A permanent adventure identity cannot change its event kind, canonical theme, or fixed difficulty.",
                        field="metadata",
                        expected="unchanged identity metadata across revisions",
                        actual="identity metadata differs",
                        package_id=package_id,
                        adventure_id=adventure_id,
                        revision=revision,
                        affected_file="adventure.json",
                        stage="revision_check",
                        next_action="Keep the permanent identity metadata unchanged or assign a new adventure ID.",
                    )
                old_revision = existing.get("revisions", {}).get(str(revision))
                if old_revision is not None:
                    if hmac.compare_digest(
                        old_revision.get("content_sha256", ""), fingerprint
                    ):
                        revision_root = (
                            self.root / adventure_id / "revisions" / str(revision)
                        )
                        self._verify_installed_files(
                            revision_root,
                            old_revision.get("file_hashes", {}),
                            adventure_id,
                            revision,
                        )
                        history_status, history_error = (
                            self._record_history_import_safely(
                                adventure,
                                old_revision,
                                existing,
                                history_script,
                                history_production,
                            )
                        )
                        result = {
                            "package_index": package_index,
                            "package_id": package_id,
                            "adventure_id": adventure_id,
                            "revision": revision,
                            "import_operation_status": "already_available",
                            "validation_status": old_revision.get(
                                "validation_status", "ready"
                            ),
                            "publication_status": old_revision.get(
                                "publication_status", "not_published"
                            ),
                            "playback_readiness": old_revision.get(
                                "validation_status", "ready"
                            ),
                            "failed_condition": None,
                            "existing_content_preserved": True,
                            "retry_possible": False,
                            "next_action": "No action is required.",
                        }
                        if adventure.get("event_kind") == "ordinary":
                            result["history_ledger_status"] = history_status
                            if history_error:
                                result["history_ledger_warning"] = (
                                    "The package remains installed, but history metadata "
                                    "could not be recorded. Refresh History after storage "
                                    "is healthy to run backfill."
                                )
                        return result
                    raise PreparedAdventureError(
                        "revision_conflict",
                        "This adventure ID and revision already contain different content.",
                        field="revision",
                        expected=old_revision.get("content_sha256"),
                        actual=fingerprint,
                        package_id=package_id,
                        adventure_id=adventure_id,
                        revision=revision,
                        stage="revision_check",
                        next_action="Export the changed adventure as a new immutable revision.",
                    )
            revision_root = (
                self.root / adventure_id / "revisions" / str(revision)
            )
            file_hashes = {
                name: hashlib.sha256(content).hexdigest()
                for name, content in sorted(installed_files.items())
            }
            orphan_revision = revision_root.exists()
            if orphan_revision:
                try:
                    self._verify_installed_files(
                        revision_root, file_hashes, adventure_id, revision
                    )
                except PreparedAdventureError as error:
                    raise PreparedAdventureError(
                        "orphan_revision_conflict",
                        "An unregistered revision directory contains different or incomplete content.",
                        field="revision",
                        expected="the exact validated package bytes",
                        actual="unregistered revision differs from this package",
                        package_id=package_id,
                        adventure_id=adventure_id,
                        revision=revision,
                        stage="publication_recovery",
                        retry_possible=False,
                        next_action="Preserve the directory and registry; recover it only from a matching verified package.",
                    ) from error
            stage_root = self.root / ".staging" / f"{adventure_id}-{revision}-{os.urandom(8).hex()}"
            try:
                if not orphan_revision:
                    for name, content in installed_files.items():
                        destination = stage_root.joinpath(*PurePosixPath(name).parts)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        with destination.open("xb") as output_file:
                            output_file.write(content)
                            output_file.flush()
                            os.fsync(output_file.fileno())
                    revision_root.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(stage_root, revision_root)
                publication_status = (
                    "published"
                    if readiness_status == "ready"
                    else "awaiting_explicit_publication"
                )
                revisions = (
                    existing["revisions"] if isinstance(existing, dict) else {}
                )
                highest_existing_revision = max(
                    (int(value) for value in existing["revisions"]),
                    default=0,
                ) if existing else 0
                revisions[str(revision)] = {
                    "content_sha256": fingerprint,
                    "file_hashes": file_hashes,
                    "source_manifest_sha256": source_manifest_sha256,
                    "installed_manifest_sha256": installed_manifest_sha256,
                    "validation_status": readiness_status,
                    "publication_status": publication_status,
                    "imported_at": _now_utc(),
                    "required_event_count": len(
                        required_playback_events(adventure["case"])
                    ),
                    "enabled": readiness_status == "ready",
                }
                active_revision = (
                    existing.get("active_revision") if existing else None
                )
                if (
                    readiness_status == "ready"
                    and (
                        active_revision is None
                        or revision > highest_existing_revision
                    )
                ):
                    active_revision = revision
                registry["adventures"][adventure_id] = {
                    "event_kind": adventure["event_kind"],
                    "theme_id": metadata["theme_id"],
                    "difficulty": metadata["difficulty"],
                    "title": metadata["title"],
                    "description": metadata["description"],
                    "enabled": readiness_status == "ready" or bool(
                        existing and existing.get("enabled")
                    ),
                    "active_revision": active_revision,
                    "played_at": existing.get("played_at") if existing else None,
                    "played_revisions": (
                        existing.get("played_revisions", []) if existing else []
                    ),
                    "revisions": revisions,
                }
                self._write_registry(registry)
                history_status, history_error = (
                    self._record_history_import_safely(
                        adventure,
                        revisions[str(revision)],
                        registry["adventures"][adventure_id],
                        history_script,
                        history_production,
                    )
                )
            except Exception:
                if stage_root.exists():
                    shutil.rmtree(stage_root, ignore_errors=True)
                raise
        result = {
            "package_index": package_index,
            "package_id": package_id,
            "adventure_id": adventure_id,
            "revision": revision,
            "import_operation_status": "imported",
            "validation_status": readiness_status,
            "publication_status": publication_status,
            "playback_readiness": readiness_status,
            "failed_condition": None,
            "existing_content_preserved": True,
            "retry_possible": False,
            "next_action": (
                "The production report requires a local quality review; this revision was stored inactive."
                if readiness_status == "needs_review"
                else "No action is required."
            ),
        }
        if adventure.get("event_kind") == "ordinary":
            result["history_ledger_status"] = history_status
            if history_error:
                result["history_ledger_warning"] = (
                    "The package remains installed, but history metadata could not "
                    "be recorded. Refresh History after storage is healthy to run backfill."
                )
        return result

    def _revision_directory(self, adventure_id, revision):
        if (
            not isinstance(adventure_id, str)
            or not ID_PATTERN.fullmatch(adventure_id)
            or type(revision) is not int
            or revision < 1
        ):
            raise PreparedAdventureError(
                "invalid_revision_reference",
                "The requested adventure revision is invalid.",
                expected="known permanent ID and positive revision",
                actual="invalid identity",
                stage="registry",
            )
        adventure_directory = self.root / adventure_id
        revisions_directory = adventure_directory / "revisions"
        candidate = revisions_directory / str(revision)
        try:
            if any(
                _is_link_or_reparse_point(path)
                for path in (adventure_directory, revisions_directory, candidate)
            ):
                raise ValueError("revision path contains a link or reparse point")
            resolved_root = self.root.resolve(strict=True)
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(resolved_root)
        except (OSError, ValueError) as error:
            raise PreparedAdventureError(
                "revision_unavailable",
                "The pinned adventure revision is unavailable or outside protected storage.",
                adventure_id=adventure_id,
                revision=revision,
                expected="published revision contained by the protected store",
                actual="missing or escaped revision path",
                stage="playback_resolution",
                next_action="Restore the exact revision from backup; do not substitute another revision.",
            ) from error
        return resolved

    def _read_installed_adventure(self, adventure_id, revision, revision_info):
        revision_root = self._revision_directory(adventure_id, revision)
        try:
            manifest_bytes = (revision_root / "manifest.json").read_bytes()
            adventure_bytes = (revision_root / "adventure.json").read_bytes()
            file_hashes = revision_info["file_hashes"]
            for name, content in (
                ("manifest.json", manifest_bytes),
                ("adventure.json", adventure_bytes),
            ):
                digest = file_hashes.get(name)
                if (
                    not isinstance(digest, str)
                    or not hmac.compare_digest(
                        hashlib.sha256(content).hexdigest(), digest
                    )
                ):
                    raise PreparedAdventureError(
                        "published_revision_hash_mismatch",
                        "A published adventure control file no longer matches its registry hash.",
                        field=name,
                        adventure_id=adventure_id,
                        revision=revision,
                        expected="registered SHA-256",
                        actual="hash mismatch",
                        affected_file=name,
                        stage="revision_integrity",
                        retry_possible=False,
                        next_action="Restore the exact immutable revision from backup.",
                    )
            manifest = _strict_json(
                manifest_bytes,
                field="manifest.json",
            )
            adventure = _strict_json(
                adventure_bytes,
                field="adventure.json",
            )
            if (
                not isinstance(manifest, dict)
                or set(manifest) - {
                    "package_schema_version",
                    "files",
                    "ambience_repairs",
                }
                or not {"package_schema_version", "files"}.issubset(manifest)
                or manifest.get("package_schema_version") != PACKAGE_SCHEMA_VERSION
                or not isinstance(manifest.get("files"), dict)
                or (
                    "ambience_repairs" in manifest
                    and not isinstance(manifest.get("ambience_repairs"), dict)
                )
                or set(manifest["files"]) != set(file_hashes) - {"manifest.json"}
                or any(
                    manifest["files"].get(name) != digest
                    for name, digest in file_hashes.items()
                    if name != "manifest.json"
                )
                or not isinstance(adventure, dict)
                or adventure.get("adventure_id") != adventure_id
                or adventure.get("revision") != revision
            ):
                raise PreparedAdventureError(
                    "revision_identity_mismatch",
                    "The stored package or manifest does not match its registry pin.",
                    adventure_id=adventure_id,
                    revision=revision,
                    expected=f"{adventure_id}@{revision}",
                    actual="different stored identity",
                    stage="playback_resolution",
                    next_action="Restore the exact published revision from backup.",
                )
            return revision_root, manifest, adventure
        except PreparedAdventureError:
            raise
        except (OSError, AttributeError, TypeError, ValueError) as error:
            raise PreparedAdventureError(
                "revision_unreadable",
                "A published adventure revision could not be read.",
                adventure_id=adventure_id,
                revision=revision,
                expected="readable manifest and adventure source",
                actual=type(error).__name__,
                stage="playback_resolution",
                retry_possible=False,
                next_action="Preserve the revision and support report; restore from backup before retrying.",
            ) from error

    def resolve_event(self, adventure_id, revision, event_id):
        registry = self._read_registry()
        record = registry["adventures"].get(adventure_id)
        version = (
            record.get("revisions", {}).get(str(revision))
            if isinstance(record, dict)
            else None
        )
        if (
            not isinstance(version, dict)
            or version.get("validation_status") != "ready"
            or version.get("publication_status") != "published"
        ):
            raise PreparedAdventureError(
                "revision_not_playable",
                "The pinned adventure revision is not published and ready.",
                adventure_id=adventure_id,
                revision=revision,
                expected="published and ready revision",
                actual="unavailable revision",
                stage="playback_resolution",
                next_action="Import and validate the pinned revision; do not fall back to live generation.",
            )
        revision_root, manifest, adventure = self._read_installed_adventure(
            adventure_id, revision, version
        )
        event = adventure.get("playback_events", {}).get(event_id)
        if not isinstance(event, dict):
            raise PreparedAdventureError(
                "playback_event_missing",
                "The pinned adventure revision is missing a required local event.",
                field=f"playback_events.{event_id}",
                expected="validated playback event",
                actual="missing event",
                adventure_id=adventure_id,
                revision=revision,
                stage="playback_resolution",
                retry_possible=False,
                next_action="Restore the published revision from backup; do not consume a life or substitute generated audio.",
            )
        name = _safe_package_path(event.get("file"))
        digest = manifest.get("files", {}).get(name) if name else None
        path = revision_root.joinpath(*PurePosixPath(name).parts) if name else None
        try:
            resolved = path.resolve(strict=True)
            resolved.relative_to(revision_root.resolve(strict=True))
            content = resolved.read_bytes()
        except (OSError, ValueError, AttributeError) as error:
            raise PreparedAdventureError(
                "playback_audio_missing",
                "A required local recording is missing or escaped its revision.",
                field=f"playback_events.{event_id}.file",
                expected="existing audio in the pinned revision",
                actual="missing or unsafe file",
                adventure_id=adventure_id,
                revision=revision,
                affected_file=name,
                stage="playback_resolution",
                retry_possible=False,
                next_action="Restore the pinned recording from backup; gameplay state remains unchanged.",
            ) from error
        if (
            not isinstance(digest, str)
            or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), digest)
        ):
            raise PreparedAdventureError(
                "playback_hash_mismatch",
                "A local recording no longer matches the published content hash.",
                field=f"playback_events.{event_id}.file",
                expected=digest if isinstance(digest, str) else "declared SHA-256",
                actual=hashlib.sha256(content).hexdigest(),
                adventure_id=adventure_id,
                revision=revision,
                affected_file=name,
                stage="playback_resolution",
                retry_possible=False,
                next_action="Restore the exact published recording from backup; do not republish modified bytes as the same revision.",
            )
        actual = _validate_wav_bytes(content)
        if actual is None or (
            actual["channels"] != 1
            or actual["sample_width_bytes"] != 2
            or actual["sample_rate_hz"] != 8000
            or actual["frames"] <= 0
            or actual["compression"] != "NONE"
        ):
            raise PreparedAdventureError(
                "playback_audio_format_invalid",
                "A required local recording is corrupt or no longer telephone-compatible.",
                field=f"playback_events.{event_id}.file",
                expected="mono, 16-bit PCM, 8000 Hz, non-empty WAV",
                actual="invalid stored WAV",
                adventure_id=adventure_id,
                revision=revision,
                affected_file=name,
                stage="playback_resolution",
                retry_possible=False,
                next_action="Restore the exact published recording from backup; the pending game transition is preserved.",
            )
        return resolved

    def update_installed_event_audio(
        self,
        adventure_id,
        revision,
        *,
        expected_manifest_sha256,
        event_updates,
    ):
        with self._locked():
            return self._update_installed_event_audio_under_lock(
                adventure_id,
                revision,
                expected_manifest_sha256=expected_manifest_sha256,
                event_updates=event_updates,
            )

    def _update_installed_event_audio_under_lock(
        self,
        adventure_id,
        revision,
        *,
        expected_manifest_sha256,
        event_updates,
    ):
        """Replace repaired event WAVs and their installed integrity metadata."""
        if (
            not isinstance(adventure_id, str)
            or not ID_PATTERN.fullmatch(adventure_id)
            or type(revision) is not int
            or revision < 1
            or not isinstance(expected_manifest_sha256, str)
            or not SHA256_PATTERN.fullmatch(expected_manifest_sha256)
            or not isinstance(event_updates, dict)
            or not event_updates
        ):
            raise PreparedAdventureError(
                "ambience_repair_request_invalid",
                "The installed ambience repair request is incomplete.",
                stage="ambience_repair",
                next_action="Run a new dry-run preview for the selected installed adventure.",
            )
        staging_root = None
        committed = []
        registry_write_started = False
        previous_registry = None
        previous_files = {}
        try:
            with self._thread_lock:
                registry = self._read_registry()
                record = registry["adventures"].get(adventure_id)
                revision_info = (
                    record.get("revisions", {}).get(str(revision))
                    if isinstance(record, dict)
                    else None
                )
                if (
                    not isinstance(revision_info, dict)
                    or revision_info.get("validation_status") != "ready"
                    or revision_info.get("publication_status") != "published"
                ):
                    raise PreparedAdventureError(
                        "ambience_repair_adventure_unavailable",
                        "The selected installed adventure revision is not published and ready.",
                        adventure_id=adventure_id,
                        revision=revision,
                        stage="ambience_repair",
                        next_action="Select an enabled, validated installed revision and preview again.",
                    )
                revision_root, manifest, adventure = self._read_installed_adventure(
                    adventure_id,
                    revision,
                    revision_info,
                )
                manifest_path = revision_root / "manifest.json"
                manifest_bytes = manifest_path.read_bytes()
                actual_manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
                pinned_manifest_sha256 = (
                    revision_info.get("installed_manifest_sha256")
                    or revision_info.get("file_hashes", {}).get("manifest.json")
                )
                if (
                    not hmac.compare_digest(
                        actual_manifest_sha256,
                        expected_manifest_sha256,
                    )
                    or not isinstance(pinned_manifest_sha256, str)
                    or not SHA256_PATTERN.fullmatch(pinned_manifest_sha256)
                    or not hmac.compare_digest(
                        actual_manifest_sha256, pinned_manifest_sha256
                    )
                ):
                    raise PreparedAdventureError(
                        "ambience_repair_preview_stale",
                        "The installed adventure changed after its dry-run preview.",
                        adventure_id=adventure_id,
                        revision=revision,
                        expected=expected_manifest_sha256,
                        actual=actual_manifest_sha256,
                        stage="ambience_repair",
                        next_action="Run a fresh dry-run preview before repairing this revision.",
                    )
                self._verify_installed_files(
                    revision_root,
                    revision_info["file_hashes"],
                    adventure_id,
                    revision,
                )
                playback_events = adventure.get("playback_events", {})
                replacement_paths = {}
                for event_id, update in event_updates.items():
                    event = (
                        playback_events.get(event_id)
                        if isinstance(playback_events, dict)
                        else None
                    )
                    if (
                        not isinstance(event_id, str)
                        or not isinstance(event, dict)
                        or not isinstance(update, dict)
                        or not isinstance(update.get("audio"), bytes)
                        or not isinstance(update.get("expected_sha256"), str)
                        or not SHA256_PATTERN.fullmatch(
                            update["expected_sha256"]
                        )
                    ):
                        raise PreparedAdventureError(
                            "ambience_repair_event_invalid",
                            "A selected installed playback event could not be safely updated.",
                            adventure_id=adventure_id,
                            revision=revision,
                            stage="ambience_repair",
                            next_action="Keep the installed revision unchanged and run a fresh preview.",
                        )
                    name = _safe_package_path(event.get("file"))
                    if (
                        not name
                        or name not in revision_info["file_hashes"]
                        or name in {"manifest.json", "adventure.json"}
                        or not name.casefold().endswith(".wav")
                    ):
                        raise PreparedAdventureError(
                            "ambience_repair_event_invalid",
                            "A selected event does not reference a safe installed WAV file.",
                            field=f"playback_events.{event_id}.file",
                            adventure_id=adventure_id,
                            revision=revision,
                            stage="ambience_repair",
                            next_action="Keep the installed revision unchanged and check its playback-event mapping.",
                        )
                    path = revision_root.joinpath(*PurePosixPath(name).parts)
                    try:
                        resolved = path.resolve(strict=True)
                        resolved.relative_to(revision_root.resolve(strict=True))
                    except (OSError, ValueError) as error:
                        raise PreparedAdventureError(
                            "ambience_repair_event_invalid",
                            "A selected event WAV is missing or escaped its installed revision.",
                            field=f"playback_events.{event_id}.file",
                            adventure_id=adventure_id,
                            revision=revision,
                            affected_file=name,
                            stage="ambience_repair",
                            next_action="Restore the exact installed revision before retrying.",
                        ) from error
                    existing_bytes = resolved.read_bytes()
                    existing_sha256 = hashlib.sha256(existing_bytes).hexdigest()
                    if (
                        not hmac.compare_digest(
                            existing_sha256,
                            update["expected_sha256"],
                        )
                        or name in replacement_paths.values()
                    ):
                        raise PreparedAdventureError(
                            "ambience_repair_preview_stale",
                            "An installed event WAV changed or is shared by multiple playback events.",
                            adventure_id=adventure_id,
                            revision=revision,
                            affected_file=name,
                            expected=update["expected_sha256"],
                            actual=existing_sha256,
                            stage="ambience_repair",
                            next_action="Run a fresh preview; do not repair a changed or shared event file.",
                        )
                    replacement_paths[event_id] = name
                    previous_files[name] = existing_bytes
                new_file_hashes = dict(revision_info["file_hashes"])
                for event_id, name in replacement_paths.items():
                    new_file_hashes[name] = hashlib.sha256(
                        event_updates[event_id]["audio"]
                    ).hexdigest()
                manifest["files"] = {
                    name: digest
                    for name, digest in sorted(new_file_hashes.items())
                    if name != "manifest.json"
                }
                repairs = manifest.setdefault("ambience_repairs", {})
                for event_id, update in event_updates.items():
                    prior = repairs.get(event_id)
                    history = (
                        prior.get("history", [])
                        if isinstance(prior, dict)
                        and isinstance(prior.get("history"), list)
                        else []
                    )
                    history = [
                        *history,
                        {
                            "input_sha256": update["expected_sha256"],
                            "output_sha256": new_file_hashes[
                                replacement_paths[event_id]
                            ],
                            "cues": update.get("cues", []),
                        },
                    ][-8:]
                    repairs[event_id] = {
                        "status": "repaired",
                        "output_sha256": new_file_hashes[
                            replacement_paths[event_id]
                        ],
                        "cues": update.get("cues", []),
                        "history": history,
                    }
                new_manifest_bytes = json.dumps(
                    manifest,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
                new_manifest_sha256 = hashlib.sha256(
                    new_manifest_bytes
                ).hexdigest()
                new_file_hashes["manifest.json"] = new_manifest_sha256
                previous_files["manifest.json"] = manifest_bytes
                staging_root = Path(tempfile.mkdtemp(
                    prefix=f"ambience-repair-{adventure_id}-{revision}-",
                    dir=self.root,
                ))
                backup_root = staging_root / "backup"
                backup_root.mkdir()
                for name, content in previous_files.items():
                    backup = backup_root / (
                        hashlib.sha256(name.encode("utf-8")).hexdigest()
                        + ".bak"
                    )
                    with backup.open("xb") as backup_file:
                        backup_file.write(content)
                        backup_file.flush()
                        os.fsync(backup_file.fileno())
                staged_paths = {}
                for event_id, name in replacement_paths.items():
                    staged = staging_root / (
                        hashlib.sha256(event_id.encode("utf-8")).hexdigest()
                        + ".wav"
                    )
                    with staged.open("xb") as staged_file:
                        staged_file.write(event_updates[event_id]["audio"])
                        staged_file.flush()
                        os.fsync(staged_file.fileno())
                    staged_paths[name] = staged
                staged_manifest = staging_root / "manifest.json"
                with staged_manifest.open("xb") as staged_file:
                    staged_file.write(new_manifest_bytes)
                    staged_file.flush()
                    os.fsync(staged_file.fileno())
                staged_paths["manifest.json"] = staged_manifest
                previous_registry = self.registry_path.read_bytes()
                for name, staged in staged_paths.items():
                    target = revision_root.joinpath(
                        *PurePosixPath(name).parts
                    )
                    os.replace(staged, target)
                    committed.append(target)
                revision_info["file_hashes"] = new_file_hashes
                revision_info["installed_manifest_sha256"] = (
                    new_manifest_sha256
                )
                registry_write_started = True
                self._write_registry(registry)
                return {
                    "adventure_id": adventure_id,
                    "revision": revision,
                    "updated_events": sorted(event_updates),
                    "installed_manifest_sha256": new_manifest_sha256,
                }
        except Exception as error:
            rollback_errors = []
            for target in reversed(committed):
                name = target.relative_to(
                    self._revision_directory(adventure_id, revision)
                ).as_posix()
                content = (
                    previous_registry
                    if name == "registry.json"
                    else previous_files.get(name)
                )
                if content is None:
                    continue
                try:
                    if name == "registry.json":
                        _write_atomic(self.registry_path, content)
                    else:
                        _write_atomic(target, content)
                except OSError as rollback_error:
                    rollback_errors.append(type(rollback_error).__name__)
            if registry_write_started and previous_registry is not None:
                try:
                    _write_atomic(self.registry_path, previous_registry)
                except OSError as rollback_error:
                    rollback_errors.append(type(rollback_error).__name__)
            if isinstance(error, PreparedAdventureError) and not rollback_errors:
                raise
            raise PreparedAdventureError(
                "ambience_repair_commit_failed",
                "The installed ambience repair did not complete; rollback was attempted.",
                adventure_id=adventure_id,
                revision=revision,
                expected="all selected event WAVs, manifest, and registry updated",
                actual=(
                    f"{type(error).__name__}; rollback errors: "
                    + (", ".join(rollback_errors) if rollback_errors else "none")
                ),
                stage="ambience_repair_commit",
                retry_possible=not rollback_errors,
                next_action=(
                    "Download the repair report. If rollback errors are listed, "
                    "preserve the adventure directory and restore it from a verified backup."
                    if rollback_errors
                    else "Run a new dry-run preview and retry only after the report confirms the original revision is intact."
                ),
            ) from error
        finally:
            if staging_root is not None:
                shutil.rmtree(staging_root, ignore_errors=True)
            with self._catalog_cache_lock:
                self._public_adventures_cache_signature = None
                self._public_adventures_cache = None

    def select(
        self,
        *,
        adventure_id=None,
        theme_id=None,
        difficulty=None,
        random_surprise=False,
        allow_played=False,
    ):
        registry = self._read_registry()
        try:
            from . import creative_resources
        except ImportError:
            import creative_resources
        if theme_id is not None:
            requested_profile = creative_resources.THEME_PROFILES.get(theme_id)
            if not isinstance(requested_profile, dict) or not requested_profile.get(
                "selectable"
            ):
                return None
        candidates = []
        for candidate_id, record in registry["adventures"].items():
            if not isinstance(record, dict):
                continue
            if adventure_id is not None and candidate_id != adventure_id:
                continue
            if theme_id is not None and record.get("theme_id") != theme_id:
                continue
            if difficulty is not None and record.get("difficulty") != difficulty:
                continue
            legacy_special_selection = (
                record.get("event_kind") == "special"
                and adventure_id is not None
                and candidate_id == adventure_id
            )
            if (
                record.get("event_kind") != "ordinary"
                and not legacy_special_selection
            ):
                continue
            if random_surprise and record.get("event_kind") != "ordinary":
                continue
            profile = creative_resources.THEME_PROFILES.get(record.get("theme_id"))
            if not isinstance(profile, dict) or (
                not profile.get("selectable")
            ):
                continue
            if not record.get("enabled"):
                continue
            if not allow_played and record.get("played_at"):
                continue
            active_revision = record.get("active_revision")
            if type(active_revision) is not int:
                continue
            revision_info = record.get("revisions", {}).get(str(active_revision))
            if (
                not isinstance(revision_info, dict)
                or revision_info.get("validation_status") != "ready"
                or revision_info.get("publication_status") != "published"
            ):
                continue
            candidates.append((candidate_id, active_revision, record))
        if random_surprise:
            candidates.sort(key=lambda item: (item[0], item[1]))
        if not candidates:
            return None
        import random

        adventure_id, revision, record = random.choice(candidates)
        revision_info = record["revisions"][str(revision)]
        _, _, adventure = self._read_installed_adventure(
            adventure_id, revision, revision_info
        )
        return {
            "adventure_id": adventure_id,
            "revision": revision,
            "event_kind": record["event_kind"],
            "theme_id": record["theme_id"],
            "difficulty": record["difficulty"],
            "title": record["title"],
            "description": record["description"],
            "case": adventure["case"],
        }

    def asset_usage_counts(self):
        """Return validated reference counts and adventure IDs for shared audio."""
        registry = self._read_registry()
        asset_usage = {}

        def collect_references(value, references):
            if isinstance(value, dict):
                asset_id = value.get("asset_id")
                if (
                    isinstance(asset_id, str)
                    and re.fullmatch(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", asset_id)
                ):
                    references.add(asset_id)
                for child in value.values():
                    collect_references(child, references)
            elif isinstance(value, list):
                for child in value:
                    collect_references(child, references)

        for adventure_id, record in sorted(registry["adventures"].items()):
            for revision_text, revision_info in sorted(
                record.get("revisions", {}).items(),
                key=lambda item: int(item[0]),
            ):
                if revision_info.get("validation_status") != "ready":
                    continue
                revision = int(revision_text)
                revision_root, _, _ = self._read_installed_adventure(
                    adventure_id, revision, revision_info
                )
                references = set()
                for filename, digest in sorted(
                    revision_info["file_hashes"].items()
                ):
                    if not filename.lower().endswith(".json"):
                        continue
                    safe_name = _safe_package_path(filename)
                    path_parts = PurePosixPath(safe_name).parts
                    candidate = revision_root.joinpath(*path_parts)
                    try:
                        current = revision_root
                        for part in path_parts:
                            current = current / part
                            if _is_link_or_reparse_point(current):
                                raise ValueError(
                                    "JSON reference path contains a link or reparse point"
                                )
                        resolved = candidate.resolve(strict=True)
                        resolved.relative_to(revision_root.resolve(strict=True))
                        content = resolved.read_bytes()
                    except (OSError, ValueError) as error:
                        raise PreparedAdventureError(
                            "asset_usage_revision_unavailable",
                            "A validated adventure reference file is unavailable.",
                            adventure_id=adventure_id,
                            revision=revision,
                            affected_file=safe_name,
                            expected="a readable file inside the validated revision",
                            actual="missing or unsafe file",
                            stage="asset_usage",
                            retry_possible=False,
                            next_action="Restore the exact prepared revision from backup before refreshing audio usage.",
                        ) from error
                    actual_digest = hashlib.sha256(content).hexdigest()
                    if not hmac.compare_digest(actual_digest, digest):
                        raise PreparedAdventureError(
                            "asset_usage_hash_mismatch",
                            "A validated adventure reference file no longer matches its registry hash.",
                            adventure_id=adventure_id,
                            revision=revision,
                            affected_file=safe_name,
                            expected="the registered SHA-256 digest",
                            actual="a different file hash",
                            stage="asset_usage",
                            retry_possible=False,
                            next_action="Restore the exact prepared revision from backup before refreshing audio usage.",
                        )
                    document = _strict_json(content, field=safe_name)
                    collect_references(document, references)
                for asset_id in references:
                    usage = asset_usage.setdefault(
                        asset_id,
                        {"used_in_adventures": set()},
                    )
                    usage["used_in_adventures"].add(adventure_id)

        return {
            asset_id: {
                "usage_count": len(usage["used_in_adventures"]),
                "used_in_adventures": sorted(usage["used_in_adventures"]),
            }
            for asset_id, usage in asset_usage.items()
        }

    def _registry_file_signature(self):
        try:
            info = self.registry_path.stat()
        except FileNotFoundError:
            return None
        except OSError:
            return object()
        return (
            info.st_mtime_ns,
            info.st_ctime_ns,
            info.st_size,
            getattr(info, "st_ino", None),
        )

    def public_adventures(self):
        """Return cached spoiler-safe metadata, invalidated by registry changes."""
        with self._catalog_cache_lock:
            signature = self._registry_file_signature()
            if (
                self._public_adventures_cache is not None
                and signature == self._public_adventures_cache_signature
            ):
                return copy.deepcopy(self._public_adventures_cache)
            result = self._build_public_adventures()
            current_signature = self._registry_file_signature()
            if signature == current_signature:
                self._public_adventures_cache_signature = current_signature
                self._public_adventures_cache = copy.deepcopy(result)
            return result

    def _build_public_adventures(self):
        """Return spoiler-safe metadata for every ready adventure revision."""
        registry = self._read_registry()
        try:
            from . import creative_resources
        except ImportError:
            import creative_resources

        result = []
        for adventure_id, record in sorted(registry["adventures"].items()):
            if (
                not isinstance(record, dict)
                or record.get("event_kind") not in {"ordinary", "special"}
                or record.get("enabled") is not True
            ):
                continue
            profile = creative_resources.THEME_PROFILES.get(record.get("theme_id"))
            revision = record.get("active_revision")
            revision_info = (
                record.get("revisions", {}).get(str(revision))
                if type(revision) is int
                else None
            )
            if (
                not isinstance(profile, dict)
                or profile.get("selectable") is not True
                or not isinstance(revision_info, dict)
                or revision_info.get("validation_status") != "ready"
                or revision_info.get("publication_status") != "published"
                or revision_info.get("enabled") is not True
            ):
                continue
            _, _, adventure = self._read_installed_adventure(
                adventure_id, revision, revision_info
            )
            metadata = adventure.get("metadata")
            if (
                not isinstance(metadata, dict)
                or adventure.get("event_kind") != record.get("event_kind")
                or metadata.get("title") != record.get("title")
                or metadata.get("description") != record.get("description")
                or metadata.get("theme_id") != record.get("theme_id")
                or metadata.get("difficulty") != record.get("difficulty")
                or adventure.get("revision") != revision
            ):
                raise PreparedAdventureError(
                    "published_metadata_mismatch",
                    "The published adventure metadata does not match its registry identity.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="revision_integrity",
                    retry_possible=False,
                    next_action="Preserve the revision and registry; restore a matching validated package from backup.",
                )
            result.append({
                "adventure_id": adventure_id,
                "revision": revision,
                "title": metadata["title"],
                "description": metadata["description"],
                "theme_id": metadata["theme_id"],
                "theme_name": profile["display_name"],
                "difficulty": metadata["difficulty"],
                "length_category": metadata["length_category"],
                "estimated_duration_minutes": metadata[
                    "estimated_duration_minutes"
                ],
                "played": bool(record.get("played_at")),
                "cover_available": isinstance(adventure.get("cover_art"), str),
            })
        return result







    def public_puzzle_history(self):
        """Return the permanent, ordinary-only spoiler-safe local history ledger."""
        return self.history_ledger()

    def public_adventure(self, adventure_id, revision=None, *, allow_pinned=False):
        """Read one published adventure without returning its case content."""
        if not isinstance(adventure_id, str) or not ID_PATTERN.fullmatch(adventure_id):
            return None
        registry = self._read_registry()
        record = registry["adventures"].get(adventure_id)
        if (
            not isinstance(record, dict)
            or record.get("event_kind") not in {"ordinary", "special"}
            or (
                record.get("enabled") is not True
                and not (allow_pinned is True and revision is not None)
            )
        ):
            return None
        if revision is None:
            revision = record.get("active_revision")
        if type(revision) is not int or revision < 1:
            return None
        revision_info = record.get("revisions", {}).get(str(revision))
        if (
            not isinstance(revision_info, dict)
            or revision_info.get("validation_status") != "ready"
            or revision_info.get("publication_status") != "published"
        ):
            return None
        try:
            from . import creative_resources
        except ImportError:
            import creative_resources
        profile = creative_resources.THEME_PROFILES.get(record.get("theme_id"))
        if not isinstance(profile, dict) or (
            profile.get("selectable") is not True
            and not (allow_pinned is True and revision is not None)
        ):
            return None
        _, _, adventure = self._read_installed_adventure(
            adventure_id, revision, revision_info
        )
        metadata = adventure.get("metadata")
        if (
            not isinstance(metadata, dict)
            or adventure.get("event_kind") != record.get("event_kind")
            or adventure.get("adventure_id") != adventure_id
            or adventure.get("revision") != revision
            or metadata.get("title") != record.get("title")
            or metadata.get("description") != record.get("description")
            or metadata.get("theme_id") != record.get("theme_id")
            or metadata.get("difficulty") != record.get("difficulty")
        ):
            raise PreparedAdventureError(
                "published_metadata_mismatch",
                "The published adventure metadata does not match its registry identity.",
                adventure_id=adventure_id,
                revision=revision,
                stage="revision_integrity",
                retry_possible=False,
                next_action="Preserve the revision and registry; restore a matching validated package from backup.",
            )
        return {
            "adventure_id": adventure_id,
            "revision": revision,
            "event_kind": record["event_kind"],
            "title": metadata["title"],
            "description": metadata["description"],
            "theme_id": metadata["theme_id"],
            "theme_name": profile["display_name"],
            "difficulty": metadata["difficulty"],
            "length_category": metadata["length_category"],
            "estimated_duration_minutes": metadata[
                "estimated_duration_minutes"
            ],
            "played": bool(record.get("played_at")),
            "cover_available": isinstance(adventure.get("cover_art"), str),
        }

    def read_public_cover(self, adventure_id, revision=None):
        """Read validated artwork belonging to a published adventure revision."""
        if not isinstance(adventure_id, str) or not ID_PATTERN.fullmatch(adventure_id):
            return None
        registry = self._read_registry()
        record = registry["adventures"].get(adventure_id)
        if (
            not isinstance(record, dict)
            or record.get("event_kind") not in {"ordinary", "special"}
            or record.get("enabled") is not True
        ):
            return None
        revision = record.get("active_revision") if revision is None else revision
        revision_info = (
            record.get("revisions", {}).get(str(revision))
            if type(revision) is int
            else None
        )
        if (
            not isinstance(revision_info, dict)
            or revision_info.get("validation_status") != "ready"
            or revision_info.get("publication_status") != "published"
        ):
            return None
        revision_root, manifest, adventure = self._read_installed_adventure(
            adventure_id, revision, revision_info
        )
        name = _safe_package_path(adventure.get("cover_art"))
        if not name or not name.startswith("artwork/"):
            return None
        digest = manifest.get("files", {}).get(name)
        try:
            path = revision_root.joinpath(*PurePosixPath(name).parts)
            resolved = path.resolve(strict=True)
            resolved.relative_to(revision_root.resolve(strict=True))
            content = resolved.read_bytes()
        except (OSError, ValueError):
            return None
        if (
            len(content) > MAX_COVER_BYTES
            or not isinstance(digest, str)
            or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), digest)
        ):
            return None
        if content.startswith(b"\x89PNG\r\n\x1a\n"):
            content_type = "image/png"
        elif content.startswith(b"\xff\xd8\xff"):
            content_type = "image/jpeg"
        elif len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
            content_type = "image/webp"
        else:
            return None
        return content, content_type

    def set_played_status(
        self, adventure_id, played, *, expected_played=None
    ):
        """Set the ordinary adventure's visible played marker without altering revision history."""
        if type(played) is not bool:
            raise ValueError("Played status must be true or false.")
        if expected_played is not None and type(expected_played) is not bool:
            raise ValueError("Expected played status must be true or false.")
        with self._locked():
            registry = self._read_registry()
            record = registry["adventures"].get(adventure_id)
            if (
                not isinstance(record, dict)
                or record.get("event_kind") not in {"ordinary", "special"}
                or record.get("enabled") is not True
            ):
                raise PreparedAdventureError(
                    "adventure_not_eligible",
                    "Played status can only be changed for a published adventure.",
                    adventure_id=adventure_id,
                    stage="played_history",
                    next_action="Choose a ready ordinary adventure from the library.",
                )
            actual_played = record.get("played_at") is not None
            if expected_played is not None and actual_played is not expected_played:
                if actual_played is played:
                    return {
                        "adventure_id": adventure_id,
                        "played": actual_played,
                        "status": "unchanged",
                    }
                raise PreparedAdventureError(
                    "stale_played_status",
                    "Played status changed before this update was applied.",
                    field="played",
                    expected=expected_played,
                    actual=actual_played,
                    next_action="Refresh the adventure and confirm the current played status before changing it again.",
                    adventure_id=adventure_id,
                    stage="played_history",
                )
            if actual_played is played:
                return {
                    "adventure_id": adventure_id,
                    "played": actual_played,
                    "status": "unchanged",
                }
            if played:
                record["played_at"] = record.get("played_at") or _now_utc()
            else:
                record["played_at"] = None
            previous_registry = self.registry_path.read_bytes()
            self._write_registry(registry)
            if record.get("event_kind") == "ordinary":
                try:
                    self._set_history_played_unlocked(
                        adventure_id,
                        record.get("active_revision"),
                        record.get("played_at"),
                    )
                except (OSError, RuntimeError, ValueError):
                    _write_atomic(self.registry_path, previous_registry)
                    raise
        return {
            "adventure_id": adventure_id,
            "played": played,
            "status": "updated",
        }

    def mark_played(
        self,
        adventure_id,
        revision,
        *,
        outcome=None,
        session_id=None,
    ):
        with self._locked():
            registry = self._read_registry()
            record = registry["adventures"].get(adventure_id)
            revision_record = (
                record.get("revisions", {}).get(str(revision))
                if isinstance(record, dict)
                else None
            )
            if not isinstance(revision_record, dict):
                raise PreparedAdventureError(
                    "played_revision_missing",
                    "The completed game references an unknown prepared revision.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="played_history",
                    retry_possible=False,
                    next_action="Preserve the active save and restore its pinned revision before changing history.",
                )
            from datetime import datetime, timezone

            completed_at = datetime.now(timezone.utc).isoformat(
                timespec="seconds"
            )
            record["played_at"] = record.get("played_at") or completed_at
            revisions = record.setdefault("played_revisions", [])
            if revision not in revisions:
                revisions.append(revision)
                revisions.sort()
            self._write_registry(registry)
            if record.get("event_kind") == "ordinary":
                try:
                    self._set_history_completed_unlocked(
                        adventure_id,
                        revision,
                        completed_at,
                        outcome,
                        session_id,
                    )
                except (OSError, RuntimeError, TypeError, ValueError) as error:
                    LOGGER.error(
                        "Prepared adventure completed but its history ledger "
                        "completion counters could not be updated adventure_id=%s "
                        "revision=%s error_type=%s.",
                        adventure_id,
                        revision,
                        type(error).__name__,
                    )

    def rollback(self, adventure_id, revision):
        with self._locked():
            registry = self._read_registry()
            record = registry["adventures"].get(adventure_id)
            target = (
                record.get("revisions", {}).get(str(revision))
                if isinstance(record, dict)
                else None
            )
            if (
                not isinstance(target, dict)
                or target.get("validation_status") != "ready"
                or target.get("publication_status") != "published"
                or record.get("event_kind") != "ordinary"
            ):
                raise PreparedAdventureError(
                    "rollback_target_unavailable",
                    "The requested rollback revision is not a published ordinary adventure.",
                    adventure_id=adventure_id,
                    revision=revision,
                    expected="published, ready ordinary revision",
                    actual="unavailable rollback target",
                    stage="rollback",
                    next_action="Select an existing published revision; no active revision was changed.",
                )
            self._read_installed_adventure(adventure_id, revision, target)
            previous_revision = record.get("active_revision")
            record["active_revision"] = revision
            self._write_registry(registry)
        return {
            "adventure_id": adventure_id,
            "previous_revision": previous_revision,
            "active_revision": revision,
            "publication_status": "published",
            "existing_content_preserved": True,
        }


















    def delete_adventure(self, adventure_id, *, confirm=False):
        if confirm is not True:
            raise PreparedAdventureError(
                "explicit_delete_confirmation_required",
                "Deleting a prepared adventure requires explicit confirmation.",
                adventure_id=adventure_id if isinstance(adventure_id, str) else None,
                stage="adventure_delete",
                retry_possible=False,
                next_action="Confirm deletion in the protected BooMyers interface.",
            )
        if (
            not isinstance(adventure_id, str)
            or not ID_PATTERN.fullmatch(adventure_id)
        ):
            raise PreparedAdventureError(
                "invalid_adventure_identity",
                "The adventure identity is invalid.",
                stage="adventure_delete",
                retry_possible=False,
                next_action="Refresh the library and select a valid adventure.",
            )
        with self._locked():
            registry = self._read_registry()
            if adventure_id not in registry["adventures"]:
                raise PreparedAdventureError(
                    "adventure_not_found",
                    "The prepared adventure is not in the local registry.",
                    adventure_id=adventure_id,
                    stage="adventure_delete",
                    retry_possible=False,
                    next_action="Refresh the library; no files were removed.",
                )
            record = registry["adventures"][adventure_id]

            state_path = self.root.parent / "case_state.json"
            try:
                state_bytes = state_path.read_bytes()
            except FileNotFoundError:
                gameplay_state = None
            except OSError as error:
                raise PreparedAdventureError(
                    "gameplay_state_unreadable",
                    "The current adventure state could not be checked safely.",
                    adventure_id=adventure_id,
                    affected_file="case_state.json",
                    stage="adventure_delete",
                    retry_possible=False,
                    next_action="Keep the adventure and restore readable gameplay state before deleting.",
                ) from error
            else:
                try:
                    gameplay_state = _strict_json(
                        state_bytes, field="case_state.json"
                    )
                except PreparedAdventureError as error:
                    raise PreparedAdventureError(
                        "gameplay_state_corrupt",
                        "The current adventure state could not be checked safely.",
                        adventure_id=adventure_id,
                        affected_file="case_state.json",
                        stage="adventure_delete",
                        retry_possible=False,
                        next_action="Keep the adventure and restore valid gameplay state before deleting.",
                    ) from error
                if not isinstance(gameplay_state, dict):
                    raise PreparedAdventureError(
                        "gameplay_state_corrupt",
                        "The current adventure state could not be checked safely.",
                        adventure_id=adventure_id,
                        affected_file="case_state.json",
                        stage="adventure_delete",
                        retry_possible=False,
                        next_action="Keep the adventure and restore valid gameplay state before deleting.",
                    )

            if (
                isinstance(gameplay_state, dict)
                and gameplay_state.get("prepared_adventure_id") == adventure_id
                and (
                    gameplay_state.get("active") is True
                    or gameplay_state.get("terminal_outcome")
                    not in {"success", "failure"}
                )
            ):
                raise PreparedAdventureError(
                    "adventure_in_use",
                    "This adventure is active or paused and cannot be deleted.",
                    adventure_id=adventure_id,
                    stage="adventure_delete",
                    retry_possible=False,
                    next_action="Finish or explicitly end the active adventure, then retry deletion.",
                )

            adventure_directory = self.root / adventure_id
            try:
                if (
                    _is_link_or_reparse_point(adventure_directory)
                    or not adventure_directory.is_dir()
                ):
                    raise ValueError("adventure directory is missing or unsafe")
                resolved_root = self.root.resolve(strict=True)
                resolved_directory = adventure_directory.resolve(strict=True)
                resolved_directory.relative_to(resolved_root)
                for path in adventure_directory.rglob("*"):
                    if _is_link_or_reparse_point(path):
                        raise ValueError("adventure directory contains a link")
            except (OSError, ValueError) as error:
                raise PreparedAdventureError(
                    "adventure_directory_unsafe",
                    "The adventure directory is missing or unsafe to remove.",
                    adventure_id=adventure_id,
                    stage="adventure_delete",
                    retry_possible=False,
                    next_action="Preserve the directory and registry; review the protected store before retrying.",
                ) from error

            quarantine = self.root / (
                f".delete-{adventure_id}-{os.urandom(8).hex()}"
            )
            previous_registry = self.registry_path.read_bytes()
            revised_registry = json.loads(previous_registry.decode("utf-8"))
            revised_registry["adventures"].pop(adventure_id)
            previous_history = None
            history_changed = False
            if record.get("event_kind") == "ordinary":
                ledger = self._ensure_history_ledger_unlocked(registry)
                previous_history = self.history_ledger_path.read_bytes()
                history_entry = ledger["entries"].get(adventure_id)
                if isinstance(history_entry, dict):
                    from datetime import datetime, timezone

                    history_entry["removed_from_library"] = True
                    history_entry["removed_at"] = datetime.now(
                        timezone.utc
                    ).isoformat(timespec="seconds")
                    self._write_history_ledger(ledger)
                    history_changed = True

            try:
                os.replace(adventure_directory, quarantine)
                self._write_registry(revised_registry)
            except (OSError, RuntimeError, ValueError) as error:
                rollback_error = None
                try:
                    _write_atomic(self.registry_path, previous_registry)
                    if history_changed and previous_history is not None:
                        _write_atomic(
                            self.history_ledger_path, previous_history
                        )
                    if quarantine.exists() and not adventure_directory.exists():
                        os.replace(quarantine, adventure_directory)
                except OSError as rollback_failure:
                    rollback_error = rollback_failure
                raise PreparedAdventureError(
                    (
                        "adventure_delete_rollback_failed"
                        if rollback_error
                        else "adventure_delete_failed"
                    ),
                    "The adventure could not be removed atomically; the registry was restored where possible.",
                    adventure_id=adventure_id,
                    stage="adventure_delete",
                    retry_possible=rollback_error is None,
                    next_action=(
                        "Preserve the protected store and export a support report before attempting recovery."
                        if rollback_error
                        else "No adventure was removed; resolve the local storage error and retry."
                    ),
                ) from (rollback_error or error)

            try:
                shutil.rmtree(quarantine)
            except OSError as error:
                LOGGER.error(
                    "Prepared adventure quarantine cleanup failed adventure_id=%s error_type=%s.",
                    adventure_id,
                    type(error).__name__,
                )
                raise PreparedAdventureError(
                    "adventure_delete_cleanup_failed",
                    "The adventure was removed from the registry, but its quarantined files could not be fully cleaned up.",
                    adventure_id=adventure_id,
                    stage="adventure_delete",
                    retry_possible=False,
                    next_action="Keep the adventure out of use and export a support report for safe cleanup.",
                ) from error

        return {"status": "deleted", "adventure_id": adventure_id}




def _now_utc():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _report_field(value):
    if not isinstance(value, str):
        return "not identified"
    if value.startswith("case.stages."):
        match = re.match(r"case\.stages\.\d+", value)
        return match.group(0) if match else "case.stages"
    if value.startswith("case.narrative_scenes"):
        return "case.narrative_scenes"
    playback_event = re.fullmatch(
        r"playback_events\.([a-z0-9][a-z0-9:_-]{0,95})", value
    )
    if playback_event:
        return f"playback_events.{playback_event.group(1)}"
    if value.startswith("playback_events"):
        return "playback_events"
    if value.startswith("manifest.json.files"):
        return "manifest.json.files"
    if value.startswith("shared_assets"):
        return "shared_assets"
    if len(value) <= 80 and re.fullmatch(r"[A-Za-z0-9_.-]+", value):
        return value
    return "not identified"


def _report_value(value):
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if not isinstance(value, str):
        return "not included"
    if len(value) > 120 or re.search(r"(?<!\d)\d{4}(?!\d)", value):
        return "not included"
    if not re.fullmatch(r"[A-Za-z0-9 _.,:;()/_-]{1,120}", value):
        return "not included"
    return value


def _report_file(value):
    if value in {"manifest.json", "adventure.json", "registry.json"}:
        return value
    if isinstance(value, str):
        parts = PurePosixPath(value).parts
        if parts and parts[0] in _ALLOWED_DIRECTORIES:
            return f"{parts[0]}/[filename omitted]"
    return "not identified"


def support_report(results, destination, *, operation="package import"):
    """Write one readable spoiler-free report and return its path."""
    destination = Path(destination)
    lines = [
        "BooMyers Prepared Adventure Support Report",
        f"Operation: {operation}",
        f"Generated: {_now_utc()}",
        "",
    ]
    for result in results:
        lines.extend([
            f"Package {result.get('package_index', '?')}: {result.get('package_id', 'unknown')}",
            f"  Import: {result.get('import_operation_status', 'unknown')}",
            f"  Validation: {result.get('validation_status', 'unknown')}",
            f"  Publication: {result.get('publication_status', 'unknown')}",
            f"  Playback readiness: {result.get('playback_readiness', 'unknown')}",
            f"  Gameplay state: {result.get('gameplay_state', 'not_started')}",
            f"  Existing content preserved: {'yes' if result.get('existing_content_preserved') else 'no'}",
        ])
        failure = result.get("failed_condition")
        if isinstance(failure, dict):
            lines.extend([
                f"  Failed condition: {failure.get('code', 'unknown')}",
                f"  Stage: {failure.get('stage', 'validation')}",
                f"  Field/event: {_report_field(failure.get('field'))}",
                f"  File: {_report_file(failure.get('affected_file'))}",
                f"  Expected: {_report_value(failure.get('expected'))}",
                f"  Actual: {_report_value(failure.get('actual'))}",
            ])
        lines.append(
            f"  Retry possible: {'yes' if result.get('retry_possible') else 'no'}"
        )
        lines.append(
            "  What to do next: "
            f"{result.get('next_action', 'Review the package and retry.')}"
        )
        lines.append("")
    lines.extend([
        "Story text, puzzle answers, review notes, credentials, and private profile data are not included.",
        "",
    ])
    try:
        _write_atomic(destination, "\n".join(lines).encode("utf-8"))
    except OSError as error:
        LOGGER.exception(
            "Could not write prepared-adventure support report path=%s error_type=%s",
            destination.name,
            type(error).__name__,
        )
        raise
    return destination


__all__ = [
    "PACKAGE_SCHEMA_VERSION",
    "PreparedAdventureError",
    "PreparedAdventureStore",
    "required_playback_events",
    "support_report",
]
