"""Versioned, provider-independent prepared-adventure packages and registry."""

from contextlib import contextmanager
import copy
import hashlib
import hmac
import json
import logging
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


PACKAGE_SCHEMA_VERSION = 1
REGISTRY_VERSION = 1
CHRISTMAS_READINESS_VERSION = 1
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
CHRISTMAS_CHECK_IDS = (
    "package_present",
    "integrity_valid",
    "audio_ready",
    "reviews_approved",
    "published_enabled",
    "transport_safety_ready",
    "rehearsal_complete",
)
CHRISTMAS_SPECIAL_THEME_IDS = frozenset({
    "save_santa",
    "christmas_ghost_story",
})
CHRISTMAS_THEME_IDS = frozenset({
    "save_santa",
    "christmas_ghost_story",
    "christmas_murder_mystery",
})
CHRISTMAS_PERSISTENT_CHECK_IDS = (
    "package_present",
    "integrity_valid",
    "audio_ready",
    "reviews_approved",
    "published_enabled",
    "rehearsal_complete",
)
CHRISTMAS_SCHEDULED_DELIVERY_ENABLED = False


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


def _is_christmas_special(adventure, record):
    if not isinstance(adventure, dict) or not isinstance(record, dict):
        return False
    metadata = adventure.get("metadata")
    theme_id = record.get("theme_id")
    return bool(
        record.get("event_kind") == "special"
        and adventure.get("event_kind") == "special"
        and isinstance(metadata, dict)
        and isinstance(theme_id, str)
        and theme_id in CHRISTMAS_SPECIAL_THEME_IDS
        and metadata.get("theme_id") == theme_id
    )


def _is_christmas_theme(record):
    theme_id = record.get("theme_id") if isinstance(record, dict) else None
    return isinstance(theme_id, str) and theme_id in CHRISTMAS_THEME_IDS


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
                "voice_effect",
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
        for adventure_id, entry in ledger["entries"].items():
            if (
                not isinstance(adventure_id, str)
                or not ID_PATTERN.fullmatch(adventure_id)
                or not isinstance(entry, dict)
                or set(entry) != required_entry_fields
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

    def _ensure_history_ledger_unlocked(self, registry=None):
        history = self._history_module()
        ledger = self._read_history_ledger()
        missing_file = not self.history_ledger_path.exists()
        registry = registry if registry is not None else self._read_registry()
        dismissed = {
            (item["adventure_id"], item["revision"])
            for item in ledger["dismissed_entries"]
        }
        changed = missing_file
        for adventure_id, record in registry["adventures"].items():
            if (
                not isinstance(record, dict)
                or record.get("event_kind") != "ordinary"
                or adventure_id in ledger["entries"]
            ):
                continue
            revision = record.get("active_revision")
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
            entry = history.entry_from_adventure(
                adventure,
                revision_info.get("imported_at"),
                record.get("played_at"),
                audio_script,
            )
            if entry is not None:
                ledger["entries"][adventure_id] = entry
                changed = True
        if changed:
            self._write_history_ledger(ledger)
        return ledger

    def _record_history_import_unlocked(
        self, adventure, revision_info, registry_record, audio_script=None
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
        )
        if entry is None:
            return "excluded"
        ledger["entries"][adventure_id] = entry
        self._write_history_ledger(ledger)
        return "recorded"

    def _record_history_import_safely(
        self, adventure, revision_info, registry_record, audio_script=None
    ):
        try:
            return self._record_history_import_unlocked(
                adventure,
                revision_info,
                registry_record,
                audio_script,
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
        if not isinstance(entry, dict):
            return
        entry["played_at"] = played_at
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

    def history_entries_for_preflight(self):
        with self._locked():
            ledger = self._ensure_history_ledger_unlocked()
            return copy.deepcopy(list(ledger["entries"].values()))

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
        for adventure_id, record in registry["adventures"].items():
            if (
                not isinstance(adventure_id, str)
                or not ID_PATTERN.fullmatch(adventure_id)
                or not isinstance(record, dict)
                or set(record) != {
                    "event_kind", "theme_id", "difficulty", "title",
                    "description", "enabled", "active_revision", "played_at",
                    "played_revisions", "revisions",
                }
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
                    or set(info) != {
                        "content_sha256", "file_hashes", "validation_status",
                        "publication_status", "imported_at",
                        "required_event_count", "enabled",
                    }
                    or not isinstance(info.get("content_sha256"), str)
                    or not SHA256_PATTERN.fullmatch(info["content_sha256"])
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
        return registry

    def _write_registry(self, registry):
        serialized = json.dumps(
            registry, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        _write_atomic(self.registry_path, serialized)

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
                for name, content in sorted(files.items())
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
                    for name, content in files.items():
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
                    if adventure["event_kind"] == "ordinary"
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
                    "validation_status": readiness_status,
                    "publication_status": publication_status,
                    "imported_at": _now_utc(),
                    "required_event_count": len(
                        required_playback_events(adventure["case"])
                    ),
                    "enabled": (
                        adventure["event_kind"] == "ordinary"
                        and readiness_status == "ready"
                    ),
                }
                active_revision = (
                    existing.get("active_revision") if existing else None
                )
                if (
                    adventure["event_kind"] == "ordinary"
                    and readiness_status == "ready"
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
                    "enabled": (
                        adventure["event_kind"] == "ordinary"
                        and (
                            readiness_status == "ready"
                            or bool(existing and existing.get("enabled"))
                        )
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
                if publication_status == "published"
                else "An administrator must explicitly publish and separately activate this special event."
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
                or set(manifest) != {"package_schema_version", "files"}
                or manifest.get("package_schema_version") != PACKAGE_SCHEMA_VERSION
                or not isinstance(manifest.get("files"), dict)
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

    def select(
        self,
        *,
        adventure_id=None,
        theme_id=None,
        difficulty=None,
        random_surprise=False,
        allow_played=False,
        allow_special=False,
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
            if record.get("event_kind") != "ordinary" and not allow_special:
                continue
            if random_surprise and record.get("event_kind") != "ordinary":
                continue
            profile = creative_resources.THEME_PROFILES.get(record.get("theme_id"))
            if not isinstance(profile, dict) or not profile.get("selectable"):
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

    def public_adventures(self):
        """Return spoiler-safe metadata for ready, published ordinary adventures."""
        registry = self._read_registry()
        try:
            from . import creative_resources
        except ImportError:
            import creative_resources

        result = []
        for adventure_id, record in sorted(registry["adventures"].items()):
            if (
                not isinstance(record, dict)
                or record.get("event_kind") != "ordinary"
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
                or adventure.get("event_kind") != "ordinary"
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

    def _validated_special_revision(self, registry, adventure_id, revision):
        if (
            not isinstance(adventure_id, str)
            or not ID_PATTERN.fullmatch(adventure_id)
            or type(revision) is not int
            or revision < 1
        ):
            raise PreparedAdventureError(
                "invalid_special_identity",
                "Select a valid prepared special revision.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_revision_integrity",
                next_action="Refresh the special-event list and select a validated revision.",
            )
        record = registry["adventures"].get(adventure_id)
        revision_info = (
            record.get("revisions", {}).get(str(revision))
            if isinstance(record, dict)
            else None
        )
        if (
            not isinstance(record, dict)
            or record.get("event_kind") != "special"
            or not isinstance(revision_info, dict)
            or revision_info.get("validation_status") != "ready"
        ):
            raise PreparedAdventureError(
                "special_revision_unavailable",
                "The requested special revision is not locally validated and ready.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_revision_integrity",
                next_action="Import and validate the exact special revision before changing its status.",
            )
        self._verify_installed_files(
            self._revision_directory(adventure_id, revision),
            revision_info["file_hashes"],
            adventure_id,
            revision,
        )
        _, _, adventure = self._read_installed_adventure(
            adventure_id, revision, revision_info
        )
        metadata = adventure.get("metadata")
        try:
            from . import creative_resources
        except ImportError:
            import creative_resources
        profile = (
            creative_resources.THEME_PROFILES.get(record.get("theme_id"))
            if isinstance(record.get("theme_id"), str)
            else None
        )
        if (
            not isinstance(metadata, dict)
            or adventure.get("event_kind") != "special"
            or adventure.get("adventure_id") != adventure_id
            or adventure.get("revision") != revision
            or metadata.get("theme_id") != record.get("theme_id")
            or not isinstance(profile, dict)
            or profile.get("selectable") is not True
            or (
                record.get("active_revision") == revision
                and (
                    metadata.get("title") != record.get("title")
                    or metadata.get("difficulty") != record.get("difficulty")
                )
            )
        ):
            raise PreparedAdventureError(
                "published_metadata_mismatch",
                "The special revision does not match its registry identity.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_revision_integrity",
                retry_possible=False,
                next_action="Preserve the revision and restore matching validated package files from backup.",
            )
        return record, revision_info, adventure, metadata

    def inspect_special_revision(self, adventure_id, revision):
        """Return validated, spoiler-safe status for one explicitly imported special."""
        with self._locked():
            registry = self._read_registry()
            record, revision_info, adventure, metadata = (
                self._validated_special_revision(
                    registry, adventure_id, revision
                )
            )
            return {
                "adventure_id": adventure_id,
                "revision": revision,
                "title": metadata["title"],
                "difficulty": metadata["difficulty"],
                "publication_status": revision_info.get(
                    "publication_status",
                    "awaiting_explicit_publication",
                ),
                "enabled": (
                    revision_info.get("enabled") is True
                    and record.get("enabled") is True
                    and record.get("active_revision") == revision
                ),
                "active_for_dispatch": (
                    not _is_christmas_special(adventure, record)
                    and self.active_special_selection(
                        adventure_id, revision
                    ) is not None
                ),
                "is_christmas": _is_christmas_special(adventure, record),
            }

    def published_christmas_selection(self, adventure_id, revision=None):
        """Return a published Christmas package for direct owner gameplay."""
        with self._locked():
            registry = self._read_registry()
            record = registry["adventures"].get(adventure_id)
            if revision is None and isinstance(record, dict):
                revision = record.get("active_revision")
            record, revision_info, adventure, metadata = (
                self._validated_special_revision(
                    registry, adventure_id, revision
                )
            )
            if not _is_christmas_special(adventure, record):
                raise PreparedAdventureError(
                    "christmas_direct_start_unavailable",
                    "The selected package is not a Christmas special.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="christmas_direct_start",
                    next_action="Select an explicitly published Christmas special from the owner controls.",
                )
            checks, _, _ = self._christmas_package_checks(
                registry,
                self._read_christmas_state(),
                adventure_id,
                revision,
                None,
                None,
            )
            required_checks = (
                "package_present",
                "integrity_valid",
                "audio_ready",
                "reviews_approved",
                "published_enabled",
            )
            if not all(checks[name] for name in required_checks):
                raise PreparedAdventureError(
                    "christmas_direct_start_unavailable",
                    "The selected Christmas special is not published and ready for direct play.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="christmas_direct_start",
                    details={
                        "failed_checks": [
                            name for name in required_checks if not checks[name]
                        ]
                    },
                    next_action="Keep the package unchanged and resolve its publication, integrity, audio, or review checks in Christmas Eve.",
                )
            try:
                from . import creative_resources
            except ImportError:
                import creative_resources
            profile = creative_resources.THEME_PROFILES.get(
                record.get("theme_id")
            )
            if not isinstance(profile, dict) or profile.get("selectable") is not True:
                raise PreparedAdventureError(
                    "christmas_direct_start_unavailable",
                    "The selected Christmas special has no supported gameplay profile.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="christmas_direct_start",
                    next_action="Preserve the package and restore a supported theme profile before starting it.",
                )
            return {
                "adventure_id": adventure_id,
                "revision": revision,
                "title": metadata["title"],
                "theme_id": metadata["theme_id"],
                "theme_name": profile["display_name"],
                "difficulty": metadata["difficulty"],
                "case": copy.deepcopy(adventure.get("case")),
            }

    def special_event_packages(self):
        """List only validated, spoiler-safe, non-Christmas special revisions."""
        with self._locked():
            registry = self._read_registry()
            result = []
            for adventure_id, record in sorted(registry["adventures"].items()):
                if (
                    not isinstance(record, dict)
                    or record.get("event_kind") != "special"
                    or _is_christmas_theme(record)
                ):
                    continue
                revisions = record.get("revisions")
                if not isinstance(revisions, dict):
                    continue
                for revision_text in sorted(
                    revisions,
                    key=lambda value: int(value) if value.isdecimal() else 0,
                ):
                    if not revision_text.isdecimal():
                        continue
                    revision = int(revision_text)
                    revision_info = revisions[revision_text]
                    if (
                        not isinstance(revision_info, dict)
                        or revision_info.get("validation_status") != "ready"
                    ):
                        continue
                    checked_record, checked_revision, adventure, metadata = (
                        self._validated_special_revision(
                            registry, adventure_id, revision
                        )
                    )
                    result.append({
                        "adventure_id": adventure_id,
                        "revision": revision,
                        "title": metadata["title"],
                        "difficulty": metadata["difficulty"],
                        "publication_status": checked_revision.get(
                            "publication_status",
                            "awaiting_explicit_publication",
                        ),
                        "enabled": (
                            checked_revision.get("enabled") is True
                            and checked_record.get("enabled") is True
                            and checked_record.get("active_revision") == revision
                        ),
                        "active_for_dispatch": (
                            self.active_special_selection(
                                adventure_id, revision
                            )
                            is not None
                        ),
                    })
            return result

    def active_special_selection(self, adventure_id, revision=None):
        """Return an explicitly active special with its separate readiness gates."""
        if not isinstance(adventure_id, str) or not ID_PATTERN.fullmatch(adventure_id):
            return None
        registry = self._read_registry()
        record = registry["adventures"].get(adventure_id)
        if (
            not isinstance(record, dict)
            or record.get("event_kind") != "special"
            or record.get("enabled") is not True
        ):
            return None
        active_revision = record.get("active_revision")
        if revision is None:
            revision = active_revision
        if type(revision) is not int or revision < 1 or revision != active_revision:
            return None
        revision_info = record.get("revisions", {}).get(str(revision))
        if (
            not isinstance(revision_info, dict)
            or revision_info.get("validation_status") != "ready"
            or revision_info.get("publication_status") != "published"
            or revision_info.get("enabled") is not True
        ):
            return None
        _, _, adventure = self._read_installed_adventure(
            adventure_id, revision, revision_info
        )
        metadata = adventure.get("metadata")
        if (
            not isinstance(metadata, dict)
            or adventure.get("event_kind") != "special"
            or adventure.get("adventure_id") != adventure_id
            or adventure.get("revision") != revision
            or metadata.get("title") != record.get("title")
            or metadata.get("description") != record.get("description")
            or metadata.get("theme_id") != record.get("theme_id")
            or metadata.get("difficulty") != record.get("difficulty")
        ):
            raise PreparedAdventureError(
                "published_metadata_mismatch",
                "The active special revision does not match its registry identity.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_revision_integrity",
                retry_possible=False,
                next_action="Preserve the active revision and restore a matching validated package from backup.",
            )
        if _is_christmas_special(adventure, record):
            control_state = self._read_christmas_state()
            if (
                control_state.get("armed_adventure_id") != adventure_id
                or control_state.get("armed_revision") != revision
            ):
                return None
            checks, _, _ = self._christmas_package_checks(
                registry,
                control_state,
                adventure_id,
                revision,
                None,
                None,
            )
            if not all(
                checks[name] for name in CHRISTMAS_PERSISTENT_CHECK_IDS
            ):
                return None
        try:
            from . import creative_resources
        except ImportError:
            import creative_resources
        profile = creative_resources.THEME_PROFILES.get(record.get("theme_id"))
        if not isinstance(profile, dict) or not profile.get("selectable"):
            return None
        return {
            "adventure_id": adventure_id,
            "revision": revision,
            "title": metadata["title"],
            "theme_id": metadata["theme_id"],
            "theme_name": profile["display_name"],
            "difficulty": metadata["difficulty"],
            "case": copy.deepcopy(adventure.get("case")),
        }

    def active_special_adventures(self):
        """List only explicitly active specials; ordinary menus remain unchanged."""
        registry = self._read_registry()
        result = []
        for adventure_id, record in sorted(registry["adventures"].items()):
            if not isinstance(record, dict) or record.get("event_kind") != "special":
                continue
            selection = self.active_special_selection(adventure_id)
            if selection is None:
                continue
            result.append({
                key: selection[key]
                for key in ("adventure_id", "revision", "title", "difficulty")
            } | {"status": "Active special"})
        return result

    def public_puzzle_history(self):
        """Return the permanent, ordinary-only spoiler-safe local history ledger."""
        return self.history_ledger()

    def public_adventure(self, adventure_id, revision=None, *, allow_pinned=False):
        """Read one published ordinary adventure without returning its case content."""
        if not isinstance(adventure_id, str) or not ID_PATTERN.fullmatch(adventure_id):
            return None
        registry = self._read_registry()
        record = registry["adventures"].get(adventure_id)
        if (
            not isinstance(record, dict)
            or record.get("event_kind") != "ordinary"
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
            or adventure.get("event_kind") != "ordinary"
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
        """Read only validated artwork belonging to a published ordinary revision."""
        if not isinstance(adventure_id, str) or not ID_PATTERN.fullmatch(adventure_id):
            return None
        registry = self._read_registry()
        record = registry["adventures"].get(adventure_id)
        if (
            not isinstance(record, dict)
            or record.get("event_kind") != "ordinary"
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
                or record.get("event_kind") != "ordinary"
                or record.get("enabled") is not True
            ):
                raise PreparedAdventureError(
                    "adventure_not_eligible",
                    "Played status can only be changed for a published ordinary adventure.",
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

    def mark_played(self, adventure_id, revision):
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

            record["played_at"] = record.get("played_at") or datetime.now(
                timezone.utc
            ).isoformat(timespec="seconds")
            revisions = record.setdefault("played_revisions", [])
            if revision not in revisions:
                revisions.append(revision)
                revisions.sort()
            self._write_registry(registry)
            if record.get("event_kind") == "ordinary":
                try:
                    self._set_history_played_unlocked(
                        adventure_id, revision, record["played_at"]
                    )
                except (OSError, RuntimeError, ValueError) as error:
                    LOGGER.error(
                        "Prepared adventure completed but its history ledger "
                        "play marker could not be updated adventure_id=%s "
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

    def publish_special(self, adventure_id, revision, *, confirm=False):
        if confirm is not True:
            raise PreparedAdventureError(
                "explicit_publication_required",
                "Publishing a special event requires explicit confirmation.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_publication",
                next_action="Use the separately authorized special-event publication workflow.",
            )
        with self._locked():
            registry = self._read_registry()
            record, target, adventure, _ = self._validated_special_revision(
                registry, adventure_id, revision
            )
            christmas_special = _is_christmas_special(adventure, record)
            if christmas_special:
                raise PreparedAdventureError(
                    "christmas_control_room_required",
                    "Christmas specials can only be published through the Christmas Control Room.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_publication",
                    next_action="Use the Christmas Control Room, complete the spoiler-free soundcheck, and follow its explicit readiness steps.",
                )
            target["publication_status"] = "published"
            self._write_registry(registry)
        return {
            "adventure_id": adventure_id,
            "revision": revision,
            "publication_status": "published",
            "enabled": (
                target.get("enabled") is True
                and record.get("enabled") is True
                and record.get("active_revision") == revision
            ),
        }

    def activate_special(self, adventure_id, revision, *, confirm=False):
        if confirm is not True:
            raise PreparedAdventureError(
                "explicit_activation_required",
                "Activating a special event requires a separate explicit confirmation.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_activation",
                next_action="Keep the special event inactive until the dedicated readiness phase authorizes activation.",
            )
        with self._locked():
            registry = self._read_registry()
            record, target, adventure, metadata = (
                self._validated_special_revision(
                    registry, adventure_id, revision
                )
            )
            if target.get("publication_status") != "published":
                raise PreparedAdventureError(
                    "special_activation_unavailable",
                    "The requested special event is not published and ready.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_activation",
                    next_action="Publish and validate the special event first.",
                )
            if _is_christmas_special(adventure, record):
                raise PreparedAdventureError(
                    "christmas_control_room_required",
                    "Christmas specials can only be activated through the Christmas Control Room.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_activation",
                    next_action="Use the Christmas Control Room, complete the spoiler-free soundcheck, and follow its explicit readiness steps.",
                )
            record["active_revision"] = revision
            record["enabled"] = True
            record["title"] = metadata["title"]
            record["description"] = metadata["description"]
            record["difficulty"] = metadata["difficulty"]
            target["enabled"] = True
            self._write_registry(registry)
        return {"adventure_id": adventure_id, "revision": revision, "activation_status": "active"}

    def deactivate_special(
        self, adventure_id, revision, *, confirm=False, gameplay_state=None
    ):
        if confirm is not True:
            raise PreparedAdventureError(
                "explicit_deactivation_required",
                "Deactivating a special event requires explicit confirmation.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_deactivation",
                next_action="Confirm deactivation in the owner Control Room.",
            )
        with self._locked():
            registry = self._read_registry()
            record, target, adventure, _ = self._validated_special_revision(
                registry, adventure_id, revision
            )
            if _is_christmas_special(adventure, record):
                raise PreparedAdventureError(
                    "christmas_control_room_required",
                    "Christmas specials can only be deactivated through the Christmas Control Room.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_deactivation",
                    next_action="Use the Christmas Control Room to disarm the selected revision.",
                )
            active_game = (
                isinstance(gameplay_state, dict)
                and gameplay_state.get("terminal_outcome")
                not in {"success", "failure"}
            )
            chained_next = (
                gameplay_state.get("chained_next_adventure")
                if active_game
                else None
            )
            if active_game and (
                gameplay_state.get("prepared_adventure_id") == adventure_id
                or isinstance(chained_next, dict)
                and chained_next.get("adventure_id") == adventure_id
            ):
                raise PreparedAdventureError(
                    "special_adventure_in_progress",
                    "A special cannot be deactivated while its game is active or paused.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_deactivation",
                    next_action="Finish or deliberately end the active or paused special before deactivating it.",
                )
            target["enabled"] = False
            if record.get("active_revision") == revision:
                record["enabled"] = False
            self._write_registry(registry)
        return {
            "adventure_id": adventure_id,
            "revision": revision,
            "activation_status": "inactive",
            "enabled": False,
        }

    def _christmas_state_path(self):
        return self.root.parent / "christmas_readiness.json"

    @staticmethod
    def _empty_christmas_state():
        return {
            "version": CHRISTMAS_READINESS_VERSION,
            "armed_adventure_id": None,
            "armed_revision": None,
            "rehearsed": [],
        }

    def _read_christmas_state(self):
        path = self._christmas_state_path()
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return self._empty_christmas_state()
        except OSError as error:
            raise PreparedAdventureError(
                "christmas_state_unreadable",
                "The protected special-event readiness state could not be read.",
                affected_file="christmas_readiness.json",
                expected="readable local readiness state",
                actual=type(error).__name__,
                stage="special_readiness",
                retry_possible=False,
                next_action="Keep the special disarmed and restore the readiness state from a known-good backup.",
            ) from error
        try:
            value = _strict_json(data, field="christmas_readiness.json")
        except PreparedAdventureError as error:
            raise PreparedAdventureError(
                "christmas_state_corrupt",
                "The protected special-event readiness state is corrupt; the special remains disarmed.",
                affected_file="christmas_readiness.json",
                expected="valid versioned local readiness state",
                actual="invalid JSON",
                stage="special_readiness",
                retry_possible=False,
                next_action="Keep the special disarmed and restore the readiness state from a known-good backup.",
            ) from error
        if (
            not isinstance(value, dict)
            or set(value)
            != {
                "version",
                "armed_adventure_id",
                "armed_revision",
                "rehearsed",
            }
            or value.get("version") != CHRISTMAS_READINESS_VERSION
            or (
                value.get("armed_adventure_id") is None
                and value.get("armed_revision") is not None
            )
            or (
                value.get("armed_adventure_id") is not None
                and (
                    not isinstance(value.get("armed_adventure_id"), str)
                    or not ID_PATTERN.fullmatch(value["armed_adventure_id"])
                    or type(value.get("armed_revision")) is not int
                    or value["armed_revision"] < 1
                )
            )
            or not isinstance(value.get("rehearsed"), list)
        ):
            raise PreparedAdventureError(
                "christmas_state_corrupt",
                "The protected special-event readiness state is invalid; the special remains disarmed.",
                affected_file="christmas_readiness.json",
                expected="valid typed readiness fields",
                actual="invalid readiness state",
                stage="special_readiness",
                retry_possible=False,
                next_action="Keep the special disarmed and restore the readiness state from a known-good backup.",
            )
        seen = set()
        for item in value["rehearsed"]:
            if (
                not isinstance(item, dict)
                or set(item)
                not in (
                    {"adventure_id", "revision", "completed_at"},
                    {
                        "adventure_id",
                        "revision",
                        "completed_at",
                        "content_sha256",
                    },
                )
                or not isinstance(item.get("adventure_id"), str)
                or not ID_PATTERN.fullmatch(item["adventure_id"])
                or type(item.get("revision")) is not int
                or item["revision"] < 1
                or not isinstance(item.get("completed_at"), str)
                or (
                    "content_sha256" in item
                    and (
                        not isinstance(item["content_sha256"], str)
                        or not SHA256_PATTERN.fullmatch(item["content_sha256"])
                    )
                )
            ):
                raise PreparedAdventureError(
                    "christmas_state_corrupt",
                    "The protected special-event rehearsal record is invalid; the special remains disarmed.",
                    affected_file="christmas_readiness.json",
                    expected="exact package identity and completion timestamp",
                    actual="invalid rehearsal record",
                    stage="special_readiness",
                    retry_possible=False,
                    next_action="Keep the special disarmed and restore the readiness state from a known-good backup.",
                )
            key = (item["adventure_id"], item["revision"])
            if key in seen:
                raise PreparedAdventureError(
                    "christmas_state_corrupt",
                    "The protected special-event rehearsal record is duplicated; the special remains disarmed.",
                    affected_file="christmas_readiness.json",
                    expected="one rehearsal record per package revision",
                    actual="duplicate package identity",
                    stage="special_readiness",
                    retry_possible=False,
                    next_action="Keep the special disarmed and restore the readiness state from a known-good backup.",
                )
            seen.add(key)
        return value

    def _write_christmas_state(self, value):
        serialized = json.dumps(
            value, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        _write_atomic(self._christmas_state_path(), serialized)

    def _christmas_package_candidates(self, registry):
        candidates = []
        for adventure_id, record in registry["adventures"].items():
            if (
                not isinstance(record, dict)
                or record.get("event_kind") != "special"
                or not isinstance(record.get("revisions"), dict)
            ):
                continue
            for revision_text in sorted(
                record["revisions"], key=lambda item: int(item), reverse=True
            ):
                revision_root = self._revision_directory(
                    adventure_id, int(revision_text)
                )
                adventure = None
                try:
                    adventure = _strict_json(
                        (revision_root / "adventure.json").read_bytes(),
                        field="adventure.json",
                    )
                except (OSError, PreparedAdventureError):
                    pass
                if _is_christmas_special(adventure, record):
                    info = record["revisions"][revision_text]
                    if not isinstance(info, dict):
                        continue
                    publication_status = info.get("publication_status")
                    if publication_status not in {
                        "awaiting_explicit_publication",
                        "published",
                    }:
                        continue
                    candidates.append({
                        "adventure_id": adventure_id,
                        "revision": int(revision_text),
                        "publication_status": publication_status,
                        "validation_status": info.get("validation_status"),
                        "imported_at": info.get("imported_at"),
                        "enabled": (
                            record.get("enabled") is True
                            and info.get("enabled") is True
                        ),
                        "active": record.get("active_revision")
                        == int(revision_text),
                    })
        return candidates

    def _christmas_target(
        self,
        candidates,
        adventure_id=None,
        revision=None,
        control_state=None,
    ):
        def preferred(items):
            if not items:
                return None

            control = control_state if isinstance(control_state, dict) else {}
            armed = [
                item
                for item in items
                if item["adventure_id"] == control.get("armed_adventure_id")
                and item["revision"] == control.get("armed_revision")
            ]
            if armed:
                items = armed
            else:
                published = [
                    item
                    for item in items
                    if item["publication_status"] == "published"
                    and item["active"]
                ]
                if published:
                    items = published
                else:
                    ready = [
                        item
                        for item in items
                        if item["validation_status"] == "ready"
                    ]
                    if ready:
                        items = ready

            return max(
                items,
                key=lambda item: (
                    item["imported_at"]
                    if isinstance(item["imported_at"], str)
                    else "",
                    item["revision"],
                    item["adventure_id"],
                ),
            )

        if adventure_id is not None:
            if (
                not isinstance(adventure_id, str)
                or not ID_PATTERN.fullmatch(adventure_id)
            ):
                return None
            matches = [
                item for item in candidates
                if item["adventure_id"] == adventure_id
                and (revision is None or item["revision"] == revision)
            ]
            if revision is not None:
                return matches[0] if len(matches) == 1 else None
            return preferred(matches)
        return preferred(candidates)

    def _christmas_package_checks(
        self,
        registry,
        control_state,
        adventure_id,
        revision,
        options,
        gameplay_state,
        transport="telephone",
        mobile_transport_ready=False,
    ):
        checks = {name: False for name in CHRISTMAS_CHECK_IDS}
        event_count = 0
        needs_review_count = 0
        record = registry["adventures"].get(adventure_id)
        revision_info = (
            record.get("revisions", {}).get(str(revision))
            if isinstance(record, dict)
            else None
        )
        if (
            not isinstance(record, dict)
            or record.get("event_kind") != "special"
            or not isinstance(revision_info, dict)
        ):
            return checks, event_count, needs_review_count

        revision_root = self._revision_directory(adventure_id, revision)
        adventure = None
        files = {}
        identity_is_christmas = False
        try:
            self._verify_installed_files(
                revision_root,
                revision_info["file_hashes"],
                adventure_id,
                revision,
            )
            _, _, adventure = self._read_installed_adventure(
                adventure_id, revision, revision_info
            )
            for path in revision_root.rglob("*"):
                if path.is_symlink():
                    raise ValueError("symbolic link in installed revision")
                if path.is_file():
                    name = path.relative_to(revision_root).as_posix()
                    files[name] = path.read_bytes()
            identity_is_christmas = (
                adventure.get("adventure_id") == adventure_id
                and adventure.get("revision") == revision
                and adventure.get("event_kind") == "special"
                and _is_christmas_special(adventure, record)
            )
            checks["integrity_valid"] = identity_is_christmas
        except (OSError, ValueError, PreparedAdventureError, KeyError, TypeError):
            return checks, event_count, needs_review_count

        if not identity_is_christmas:
            return checks, event_count, needs_review_count

        try:
            current_validation, _ = self._validate(
                files, adventure, adventure_id, revision
            )
            checks["package_present"] = (
                current_validation == "ready"
                and revision_info.get("validation_status") == "ready"
            )
        except (PreparedAdventureError, KeyError, TypeError, ValueError):
            checks["package_present"] = False

        reviews = adventure.get("reviews")
        editorial = reviews.get("editorial") if isinstance(reviews, dict) else None
        puzzle = reviews.get("puzzle") if isinstance(reviews, dict) else None
        checks["reviews_approved"] = bool(
            isinstance(editorial, dict)
            and isinstance(puzzle, dict)
            and editorial.get("status") == "approved"
            and puzzle.get("status") == "approved"
            and isinstance(editorial.get("reviewer_id"), str)
            and isinstance(puzzle.get("reviewer_id"), str)
            and editorial["reviewer_id"].strip()
            and puzzle["reviewer_id"].strip()
            and editorial["reviewer_id"].strip().casefold()
            != puzzle["reviewer_id"].strip().casefold()
        )

        case = adventure.get("case")
        events = adventure.get("playback_events")
        required_events = required_playback_events(case) if isinstance(case, dict) else []
        stages = case.get("stages") if isinstance(case, dict) else None
        expected_event_count = (
            7 + 10 * len(stages) if isinstance(stages, list) else 0
        )
        event_count = len(events) if isinstance(events, dict) else 0
        event_audio_ready = (
            isinstance(events, dict)
            and len(required_events) == expected_event_count
            and event_count == expected_event_count
            and set(events) == set(required_events)
        )
        if event_audio_ready:
            for event in events.values():
                name = _safe_package_path(
                    event.get("file") if isinstance(event, dict) else None
                )
                content = files.get(name) if name else None
                actual = _validate_wav_bytes(content) if content else None
                if actual is None or (
                    actual["channels"] != 1
                    or actual["sample_width_bytes"] != 2
                    or actual["sample_rate_hz"] != 8000
                    or actual["frames"] <= 0
                    or actual["compression"] != "NONE"
                ):
                    event_audio_ready = False
                    needs_review_count += 1

        review_document = files.get("sources/production-review-report.json")
        if review_document is not None:
            try:
                review_report = _strict_json(
                    review_document,
                    field="sources/production-review-report.json",
                )
            except PreparedAdventureError:
                review_report = None
            if (
                not isinstance(review_report, dict)
                or review_report.get("outcome") == "needs_review"
                or revision_info.get("validation_status") == "needs_review"
            ):
                needs_review_count += 1
        elif revision_info.get("validation_status") == "needs_review":
            needs_review_count += 1
        checks["audio_ready"] = (
            event_audio_ready and needs_review_count == 0
        )

        publication_status = revision_info.get("publication_status")
        checks["published_enabled"] = bool(
            publication_status == "published"
            and revision_info.get("enabled") is True
            and record.get("enabled") is True
            and record.get("active_revision") == revision
        )

        options = options if isinstance(options, dict) else {}
        delay = options.get("handset_safety_delay_seconds")
        if transport in {"telephone", "physical_telephone", "linphone"}:
            extension = options.get(
                "linphone_extension"
                if transport == "linphone"
                else "physical_telephone_extension"
            )
            transport_ready = bool(
                type(delay) is int
                and 5 <= delay <= 120
                and isinstance(extension, str)
                and re.fullmatch(r"\d{3,5}", extension)
                and options.get("dashboard_telephone_delivery_enabled") is True
            )
        elif transport == "home_assistant":
            transport_ready = bool(
                mobile_transport_ready is True
                and options.get("silent_test_mode") is not True
                and options.get("scheduled_christmas_delivery_enabled") is not True
                and CHRISTMAS_SCHEDULED_DELIVERY_ENABLED is False
            )
        else:
            transport_ready = False
        no_conflicting_game = (
            gameplay_state is None
            or (
                isinstance(gameplay_state, dict)
                and gameplay_state.get("terminal_outcome")
                in {"success", "failure"}
            )
        )
        checks["transport_safety_ready"] = (
            transport_ready and no_conflicting_game
        )
        checks["rehearsal_complete"] = any(
            item.get("adventure_id") == adventure_id
            and item.get("revision") == revision
            and item.get("content_sha256")
            == revision_info.get("content_sha256")
            for item in control_state.get("rehearsed", [])
        ) and all(
            checks[name]
            for name in (
                "package_present",
                "integrity_valid",
                "published_enabled",
            )
        )
        return checks, event_count, needs_review_count

    def _inspect_christmas_unlocked(
        self,
        registry,
        control_state,
        adventure_id,
        revision,
        options,
        gameplay_state,
        transport,
        mobile_transport_ready,
    ):
        candidates = self._christmas_package_candidates(registry)
        target = self._christmas_target(
            candidates,
            adventure_id,
            revision,
            control_state,
        )
        if target is None:
            checks = {name: False for name in CHRISTMAS_CHECK_IDS}
            target_id = None
            target_revision = None
            event_count = 0
            needs_review_count = 0
        else:
            target_id = target["adventure_id"]
            target_revision = target["revision"]
            checks, event_count, needs_review_count = self._christmas_package_checks(
                registry,
                control_state,
                target_id,
                target_revision,
                options,
                gameplay_state,
                transport,
                mobile_transport_ready,
            )
        return {
            "adventure_id": target_id,
            "revision": target_revision,
            "checks": checks,
            "ready": all(checks.values()),
            "armed": (
                target_id is not None
                and control_state.get("armed_adventure_id") == target_id
                and control_state.get("armed_revision") == target_revision
                and all(checks.values())
            ),
            "event_count": event_count,
            "needs_review_count": needs_review_count,
            "packages": [
                {
                    "adventure_id": item["adventure_id"],
                    "revision": item["revision"],
                    "publication_status": item["publication_status"],
                    "enabled": item["enabled"],
                    "armed": (
                        control_state.get("armed_adventure_id")
                        == item["adventure_id"]
                        and control_state.get("armed_revision")
                        == item["revision"]
                    ),
                }
                for item in candidates
            ],
        }

    def inspect_christmas_readiness(
        self,
        adventure_id=None,
        revision=None,
        *,
        options=None,
        gameplay_state=None,
        transport="telephone",
        mobile_transport_ready=False,
    ):
        if not self.root.is_dir():
            return {
                "adventure_id": None,
                "revision": None,
                "checks": {name: False for name in CHRISTMAS_CHECK_IDS},
                "ready": False,
                "armed": False,
                "event_count": 0,
                "needs_review_count": 0,
                "packages": [],
                "diagnostic_code": "prepared_adventure_store_missing",
            }
        with self._locked():
            try:
                registry = self._read_registry()
                control_state = self._read_christmas_state()
            except PreparedAdventureError as error:
                try:
                    control_state = self._read_christmas_state()
                    if control_state.get("armed_adventure_id") is not None:
                        control_state["armed_adventure_id"] = None
                        control_state["armed_revision"] = None
                        self._write_christmas_state(control_state)
                except PreparedAdventureError:
                    pass
                return {
                    "adventure_id": None,
                    "revision": None,
                    "checks": {name: False for name in CHRISTMAS_CHECK_IDS},
                    "ready": False,
                    "armed": False,
                    "event_count": 0,
                    "needs_review_count": 0,
                    "packages": [],
                    "diagnostic_code": error.code,
                }

            armed_id = control_state.get("armed_adventure_id")
            armed_revision = control_state.get("armed_revision")
            if armed_id is not None:
                armed_checks, _, _ = self._christmas_package_checks(
                    registry,
                    control_state,
                    armed_id,
                    armed_revision,
                    options,
                    gameplay_state,
                    transport,
                    mobile_transport_ready,
                )
                if not all(
                    armed_checks[name] for name in CHRISTMAS_PERSISTENT_CHECK_IDS
                ):
                    control_state["armed_adventure_id"] = None
                    control_state["armed_revision"] = None
                    self._write_christmas_state(control_state)
            return self._inspect_christmas_unlocked(
                registry,
                control_state,
                adventure_id,
                revision,
                options,
                gameplay_state,
                transport,
                mobile_transport_ready,
            )

    def publish_christmas_special(
        self,
        adventure_id,
        revision,
        *,
        confirm=False,
        options=None,
        gameplay_state=None,
        transport="telephone",
        mobile_transport_ready=False,
    ):
        if confirm is not True:
            raise PreparedAdventureError(
                "explicit_publication_required",
                "Publishing a special event requires explicit confirmation.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_publication",
                next_action="Confirm publication in the protected owner interface.",
            )
        with self._locked():
            registry = self._read_registry()
            control_state = self._read_christmas_state()
            checks, _, _ = self._christmas_package_checks(
                registry,
                control_state,
                adventure_id,
                revision,
                options,
                gameplay_state,
                transport,
                mobile_transport_ready,
            )
            package_checks_pass = all(
                checks[name]
                for name in (
                    "package_present",
                    "integrity_valid",
                    "audio_ready",
                    "reviews_approved",
                )
            )
            if (
                control_state.get("armed_adventure_id") == adventure_id
                and control_state.get("armed_revision") == revision
                and not package_checks_pass
            ):
                control_state["armed_adventure_id"] = None
                control_state["armed_revision"] = None
                self._write_christmas_state(control_state)
            if not package_checks_pass:
                raise PreparedAdventureError(
                    "special_publication_unavailable",
                    "The special package has not passed validation, integrity, audio, and independent-review checks.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_publication",
                    next_action="Resolve every failed package, audio, and review check before publishing.",
                )
            if control_state.get("armed_adventure_id") is not None and (
                control_state.get("armed_adventure_id") != adventure_id
                or control_state.get("armed_revision") != revision
                or not all(checks.values())
            ):
                control_state["armed_adventure_id"] = None
                control_state["armed_revision"] = None
                self._write_christmas_state(control_state)
            record = registry["adventures"][adventure_id]
            target = record["revisions"][str(revision)]
            target["publication_status"] = "published"
            target["enabled"] = True
            record["active_revision"] = revision
            record["enabled"] = True
            self._write_registry(registry)
        return self.inspect_christmas_readiness(
            adventure_id,
            revision,
            options=options,
            gameplay_state=gameplay_state,
            transport=transport,
            mobile_transport_ready=mobile_transport_ready,
        )

    def mark_christmas_rehearsed(self, adventure_id, revision):
        with self._locked():
            state = self._read_christmas_state()
            registry = self._read_registry()
            record = registry["adventures"].get(adventure_id)
            revision_info = (
                record.get("revisions", {}).get(str(revision))
                if isinstance(record, dict)
                else None
            )
            if not isinstance(revision_info, dict):
                raise PreparedAdventureError(
                    "special_rehearsal_record_unavailable",
                    "The completed rehearsal no longer matches an enabled, validated special revision.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_rehearsal",
                    next_action="Preserve the completed game state, restore or republish the exact revision, and rehearse it again.",
                )
            content_sha256 = revision_info.get("content_sha256")
            already_rehearsed = any(
                item["adventure_id"] == adventure_id
                and item["revision"] == revision
                and item.get("content_sha256") == content_sha256
                for item in state["rehearsed"]
            )
            if not already_rehearsed:
                checks, _, _ = self._christmas_package_checks(
                    registry,
                    state,
                    adventure_id,
                    revision,
                    None,
                    None,
                )
                if (
                    not isinstance(record, dict)
                    or record.get("active_revision") != revision
                    or not all(
                        checks[name]
                        for name in (
                            "package_present",
                            "integrity_valid",
                            "audio_ready",
                            "reviews_approved",
                            "published_enabled",
                        )
                    )
                ):
                    raise PreparedAdventureError(
                        "special_rehearsal_record_unavailable",
                        "The completed rehearsal no longer matches an enabled, validated special revision.",
                        adventure_id=adventure_id,
                        revision=revision,
                        stage="special_rehearsal",
                        next_action="Preserve the completed game state, restore or republish the exact revision, and rehearse it again.",
                    )
            if not already_rehearsed:
                state["rehearsed"] = [
                    item
                    for item in state["rehearsed"]
                    if not (
                        item["adventure_id"] == adventure_id
                        and item["revision"] == revision
                    )
                ]
                state["rehearsed"].append({
                    "adventure_id": adventure_id,
                    "revision": revision,
                    "completed_at": _now_utc(),
                    "content_sha256": content_sha256,
                })
                self._write_christmas_state(state)

    def christmas_soundcheck_identity(self, adventure_id, revision):
        """Return the published special identity without opening package files."""
        if (
            not isinstance(adventure_id, str)
            or not ID_PATTERN.fullmatch(adventure_id)
            or type(revision) is not int
            or revision < 1
        ):
            raise PreparedAdventureError(
                "invalid_special_identity",
                "Select a valid prepared special revision.",
                adventure_id=adventure_id if isinstance(adventure_id, str) else None,
                revision=revision if type(revision) is int else None,
                stage="special_soundcheck",
                retry_possible=False,
                next_action="Refresh Christmas readiness and select an available revision.",
            )
        if not self.root.is_dir():
            raise PreparedAdventureError(
                "special_soundcheck_unavailable",
                "The selected special package is not present in the local prepared store.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_soundcheck",
                retry_possible=False,
                next_action="Restore or import the exact published revision before soundchecking.",
            )
        with self._locked():
            identity = self._christmas_soundcheck_identity_unlocked(
                self._read_registry(), adventure_id, revision
            )
            revision_directory = self._revision_directory(
                adventure_id, revision
            )
            if (
                _is_link_or_reparse_point(revision_directory)
                or not revision_directory.is_dir()
            ):
                raise PreparedAdventureError(
                    "special_soundcheck_unavailable",
                    "The selected special package directory is not safely available.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_soundcheck",
                    retry_possible=False,
                    next_action="Restore the exact published package directory before soundchecking.",
                )
            return identity

    @staticmethod
    def _christmas_soundcheck_identity_unlocked(
        registry, adventure_id, revision
    ):
        record = registry["adventures"].get(adventure_id)
        revision_info = (
            record.get("revisions", {}).get(str(revision))
            if isinstance(record, dict)
            else None
        )
        content_sha256 = (
            revision_info.get("content_sha256")
            if isinstance(revision_info, dict)
            else None
        )
        if (
            not isinstance(record, dict)
            or record.get("event_kind") != "special"
            or record.get("active_revision") != revision
            or record.get("enabled") is not True
            or not isinstance(revision_info, dict)
            or revision_info.get("validation_status") != "ready"
            or revision_info.get("publication_status") != "published"
            or revision_info.get("enabled") is not True
            or not isinstance(content_sha256, str)
            or not SHA256_PATTERN.fullmatch(content_sha256)
        ):
            raise PreparedAdventureError(
                "special_soundcheck_unavailable",
                "The selected special is not the currently published, enabled revision.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_soundcheck",
                retry_possible=False,
                next_action="Refresh readiness and publish the exact validated revision before soundchecking.",
            )
        return {
            "adventure_id": adventure_id,
            "revision": revision,
            "content_sha256": content_sha256,
        }

    def mark_christmas_soundcheck_complete(
        self, adventure_id, revision, expected_content_sha256
    ):
        """Record a completed generic soundcheck without reading special content."""
        if (
            not isinstance(expected_content_sha256, str)
            or not SHA256_PATTERN.fullmatch(expected_content_sha256)
        ):
            raise PreparedAdventureError(
                "special_soundcheck_identity_invalid",
                "The soundcheck did not retain a valid revision identity.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_soundcheck",
                retry_possible=False,
                next_action="Refresh Christmas readiness and start one new soundcheck.",
            )
        with self._locked():
            registry = self._read_registry()
            identity = self._christmas_soundcheck_identity_unlocked(
                registry, adventure_id, revision
            )
            if not hmac.compare_digest(
                identity["content_sha256"], expected_content_sha256
            ):
                raise PreparedAdventureError(
                    "special_soundcheck_revision_changed",
                    "The selected special revision changed during soundcheck.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_soundcheck",
                    retry_possible=False,
                    next_action="Refresh readiness and soundcheck the currently published revision.",
                )
            state = self._read_christmas_state()
            state["rehearsed"] = [
                item
                for item in state["rehearsed"]
                if not (
                    item["adventure_id"] == adventure_id
                    and item["revision"] == revision
                )
            ]
            state["rehearsed"].append({
                "adventure_id": adventure_id,
                "revision": revision,
                "completed_at": _now_utc(),
                "content_sha256": identity["content_sha256"],
            })
            self._write_christmas_state(state)
        return {"status": "recorded", **identity}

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

            control_state = self._read_christmas_state()
            if control_state.get("armed_adventure_id") == adventure_id:
                raise PreparedAdventureError(
                    "armed_adventure_cannot_be_deleted",
                    "This adventure is currently armed for a special event.",
                    adventure_id=adventure_id,
                    revision=control_state.get("armed_revision"),
                    stage="adventure_delete",
                    retry_possible=False,
                    next_action="Disarm the exact special revision before deleting it.",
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
            readiness_path = self._christmas_state_path()
            try:
                previous_readiness = readiness_path.read_bytes()
            except FileNotFoundError:
                previous_readiness = None
            revised_registry = json.loads(previous_registry.decode("utf-8"))
            revised_registry["adventures"].pop(adventure_id)
            revised_readiness = dict(control_state)
            revised_readiness["rehearsed"] = [
                item
                for item in control_state["rehearsed"]
                if item["adventure_id"] != adventure_id
            ]
            readiness_changed = (
                revised_readiness["rehearsed"] != control_state["rehearsed"]
            )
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
                if readiness_changed:
                    self._write_christmas_state(revised_readiness)
            except (OSError, RuntimeError, ValueError) as error:
                rollback_error = None
                try:
                    _write_atomic(self.registry_path, previous_registry)
                    if readiness_changed:
                        if previous_readiness is None:
                            readiness_path.unlink(missing_ok=True)
                        else:
                            _write_atomic(readiness_path, previous_readiness)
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

    def arm_christmas(
        self,
        adventure_id,
        revision,
        *,
        confirm=False,
        options=None,
        gameplay_state=None,
        transport="telephone",
        mobile_transport_ready=False,
    ):
        if confirm is not True:
            raise PreparedAdventureError(
                "explicit_arming_required",
                "Arming the special requires explicit owner confirmation.",
                adventure_id=adventure_id,
                revision=revision,
                stage="special_arming",
                next_action="Confirm arming in the protected owner interface.",
            )
        with self._locked():
            registry = self._read_registry()
            state = self._read_christmas_state()
            if (
                state.get("armed_adventure_id") is not None
                and (
                    state.get("armed_adventure_id") != adventure_id
                    or state.get("armed_revision") != revision
                )
            ):
                raise PreparedAdventureError(
                    "another_special_revision_armed",
                    "A different special revision is already armed.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_arming",
                    next_action="Explicitly disarm the currently armed revision before arming another one.",
                )
            checks, _, _ = self._christmas_package_checks(
                registry,
                state,
                adventure_id,
                revision,
                options,
                gameplay_state,
                transport,
                mobile_transport_ready,
            )
            if not all(checks.values()):
                if (
                    state.get("armed_adventure_id") == adventure_id
                    and state.get("armed_revision") == revision
                    and not all(
                        checks[name] for name in CHRISTMAS_PERSISTENT_CHECK_IDS
                    )
                ):
                    state["armed_adventure_id"] = None
                    state["armed_revision"] = None
                    self._write_christmas_state(state)
                raise PreparedAdventureError(
                    "special_readiness_incomplete",
                    "The special is not ready to arm; every readiness check must pass.",
                    adventure_id=adventure_id,
                    revision=revision,
                    stage="special_arming",
                    next_action="Resolve every failed readiness check, complete the exact-revision rehearsal, then arm explicitly.",
                )
            state["armed_adventure_id"] = adventure_id
            state["armed_revision"] = revision
            self._write_christmas_state(state)
        return self.inspect_christmas_readiness(
            adventure_id,
            revision,
            options=options,
            gameplay_state=gameplay_state,
            transport=transport,
            mobile_transport_ready=mobile_transport_ready,
        )

    def disarm_christmas(self):
        with self._locked():
            try:
                state = self._read_christmas_state()
            except PreparedAdventureError:
                state = self._empty_christmas_state()
            state["armed_adventure_id"] = None
            state["armed_revision"] = None
            self._write_christmas_state(state)
        return {"armed": False}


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
