"""Home Assistant ingress-only audio library browser and management API."""

import email.policy
from email.parser import BytesParser
import csv
import errno
import hashlib
import http.cookies
import io
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if __package__:
    from . import creative_resources
    from . import mobile_interface
    from . import prepared_fixture
    from . import special_event_lock
    from . import supervisor_notifications
    from .mobile_interface import (
        APPLICATION_VERSION,
        BooMyersApplication,
        MobileInterfaceError,
        provider_execution_enabled,
        sfx_provider_execution_enabled,
    )
    from . import prepared_adventures
    from .audio_collections import (
        LYRIA_3_CLIP_MODEL,
        LYRIA_FOLEY_PRESETS,
        LYRIA_MODEL_PRICES_USD,
        OPERATOR_SPEECH_MESSAGES,
    )
    from .audio_library import (
        ASSET_ID_PATH_PATTERN,
        ASSET_ID_PATTERN,
        CUSTOM_ASSET_ID_PATTERN,
        AudioLibraryConflict,
        AudioLibraryDeletionError,
        AudioLibraryError,
        AudioQualityError,
        AudioStorageLow,
        MAX_ASSET_COUNT,
        MAX_UPLOAD_BYTES,
        REUSABLE_SPEECH_KEYS,
        custom_asset_type,
        is_canonical_custom_asset_id,
        import_audio_library_bundle,
        reusable_speech_text_sha256,
    )
    from .audio_preparation import AudioPreparationError, AudioPreparationManager
    from .batch_producer import (
        MAX_VOICE_PHRASES_PER_BATCH,
        MAX_SOUND_EFFECTS_PER_BATCH,
        MAX_SOUND_EFFECT_BATCH_BYTES,
        BatchProducer,
        BatchProductionError,
        _atomic_replace,
    )
    from .provider_audio import (
        AudioProviderClient,
        BillingUncertainTimeoutError,
        GeminiAudioProvider,
        ElevenLabsSfxProvider,
        ProviderAudioError,
    )
else:
    import creative_resources
    import mobile_interface
    import prepared_fixture
    import special_event_lock
    import supervisor_notifications
    from mobile_interface import (
        APPLICATION_VERSION,
        BooMyersApplication,
        MobileInterfaceError,
        provider_execution_enabled,
        sfx_provider_execution_enabled,
    )
    import prepared_adventures
    from audio_collections import (
        LYRIA_3_CLIP_MODEL,
        LYRIA_FOLEY_PRESETS,
        LYRIA_MODEL_PRICES_USD,
        OPERATOR_SPEECH_MESSAGES,
    )
    from audio_library import (
        ASSET_ID_PATH_PATTERN,
        ASSET_ID_PATTERN,
        CUSTOM_ASSET_ID_PATTERN,
        AudioLibraryConflict,
        AudioLibraryDeletionError,
        AudioLibraryError,
        AudioQualityError,
        AudioStorageLow,
        MAX_ASSET_COUNT,
        MAX_UPLOAD_BYTES,
        REUSABLE_SPEECH_KEYS,
        custom_asset_type,
        is_canonical_custom_asset_id,
        import_audio_library_bundle,
        reusable_speech_text_sha256,
    )
    from audio_preparation import AudioPreparationError, AudioPreparationManager
    from batch_producer import (
        MAX_VOICE_PHRASES_PER_BATCH,
        MAX_SOUND_EFFECTS_PER_BATCH,
        MAX_SOUND_EFFECT_BATCH_BYTES,
        BatchProducer,
        BatchProductionError,
        _atomic_replace,
    )
    from provider_audio import (
        AudioProviderClient,
        BillingUncertainTimeoutError,
        GeminiAudioProvider,
        ElevenLabsSfxProvider,
        ProviderAudioError,
    )


LOG = logging.getLogger("boomyers_audio_library")
INGRESS_PATH_PATTERN = re.compile(
    r"/api/hassio_ingress/[A-Za-z0-9_-]{16,128}/?\Z"
)
MAX_FORM_BYTES_OVERHEAD = 64 * 1024
MAX_JSON_BYTES = 64 * 1024
MAX_VOICE_PHRASE_BATCH_BYTES = 256 * 1024
MAX_SEARCH_LENGTH = 120
MAX_CONCURRENT_MANAGEMENT_REQUESTS = 16
MANAGEMENT_SOCKET_TIMEOUT_SECONDS = 30
LYRIA_PRESET_BY_ID = {
    preset["id"]: preset for preset in LYRIA_FOLEY_PRESETS
}
LYRIA_PRESET_PACKS = {
    "ringtone_and_christmas": tuple(
        preset["id"]
        for preset in LYRIA_FOLEY_PRESETS
        if preset["pack"] in {"ringtone", "christmas"}
    ),
    "core_foley": tuple(
        preset["id"]
        for preset in LYRIA_FOLEY_PRESETS
        if preset["pack"] == "core_foley"
    ),
}
SUPERVISOR_INGRESS_IP = "172.30.32.2"
EDITABLE_FIELDS = {
    "display_name",
    "category",
    "themes",
    "characters",
    "interpretations",
    "description",
    "intended_use",
    "prohibited_uses",
    "default_gain_db",
    "loop_suitable",
    "fade_preferences",
    "speech_overlap_behavior",
    "puzzle_safety",
    "suggested_duration_limits",
    "default_playback_duration_seconds",
    "alternative_group",
    "selection_weight",
    "enabled",
    "source",
    "source_url",
    "source_title",
    "source_description",
    "source_categories",
    "source_creator",
    "source_licence",
    "modification_notice",
    "attribution",
    "licence",
    "owner_supplied",
    "overrides",
    "speech_key",
}


def _jsonable_asset(asset):
    result = {
        key: value
        for key, value in asset.items()
        if key not in {"file_reference", "telephone_file_reference", "speech_text_sha256"}
    }
    result["revisions"] = [
        {
            key: value
            for key, value in revision.items()
            if key not in {"file_reference", "telephone_file_reference"}
        }
        for revision in asset.get("revisions", [])
    ]
    return result


def _attribution_csv(library):
    output = io.StringIO(newline="")
    fields = (
        "asset_id",
        "display_name",
        "revision",
        "is_current_revision",
        "enabled",
        "category",
        "source",
        "source_title",
        "source_description",
        "source_categories",
        "source_url",
        "source_creator",
        "attribution",
        "source_licence",
        "licence",
        "modification_notice",
        "source_relevance",
        "technical_validation_status",
        "source_prompt",
        "source_prompt_sha256",
        "content_sha256",
    )
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for asset in sorted(
        library.list_assets(include_disabled=True),
        key=lambda item: item.get("id", ""),
    ):
        revisions = asset.get("revisions", [])
        if not isinstance(revisions, list) or not revisions:
            revisions = [asset]
        for revision in revisions:
            revision_number = revision.get("revision", asset.get("revision", 1))
            provenance = revision.get("source_provenance")
            if not isinstance(provenance, dict):
                provenance = (
                    asset
                    if revision_number == asset.get("revision")
                    else {}
                )
            row = {
                **asset,
                **provenance,
                "revision": revision_number,
                "is_current_revision": revision_number == asset.get("revision"),
                "content_sha256": revision.get(
                    "content_sha256", asset.get("content_sha256", "")
                ),
            }
            row["source_relevance"] = json.dumps(
                row.get("source_relevance", {}),
                ensure_ascii=False,
                sort_keys=True,
            )
            row["source_categories"] = json.dumps(
                row.get("source_categories", []),
                ensure_ascii=False,
            )
            writer.writerow(row)
    return output.getvalue().encode("utf-8-sig")


def _read_multipart(handler, maximum_bytes):
    content_type = handler.headers.get("Content-Type", "")
    if (
        len(content_type) > 500
        or "\r" in content_type
        or "\n" in content_type
        or not content_type.lower().startswith("multipart/form-data;")
    ):
        raise ValueError("Use a multipart audio upload.")
    try:
        content_length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        raise ValueError("Upload size is invalid.") from None
    if content_length <= 0 or content_length > maximum_bytes + MAX_FORM_BYTES_OVERHEAD:
        raise ValueError("The upload exceeds the configured size limit.")
    body = handler.rfile.read(content_length)
    if len(body) != content_length:
        raise ValueError("The upload ended before its declared length.")
    try:
        headers = (
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii")
            + body
        )
        message = BytesParser(policy=email.policy.default).parsebytes(headers)
    except (UnicodeEncodeError, ValueError):
        raise ValueError("The multipart upload headers are invalid.") from None
    if not message.is_multipart():
        raise ValueError("The upload is not a valid multipart form.")
    fields = {}
    audio = None
    for part in message.iter_parts():
        if part.is_multipart():
            raise ValueError("Nested multipart forms are not supported.")
        name = part.get_param("name", header="content-disposition")
        if not isinstance(name, str) or name in fields and name != "audio":
            raise ValueError("The upload contains duplicate or invalid fields.")
        payload = part.get_payload(decode=True) or b""
        filename = part.get_filename()
        if name == "audio":
            if audio is not None or not filename:
                raise ValueError("Provide exactly one audio file.")
            if len(payload) > maximum_bytes:
                raise ValueError("The audio file exceeds the configured size limit.")
            audio = (filename, payload)
        else:
            if len(payload) > 8000:
                raise ValueError("A metadata field is too long.")
            charset = part.get_content_charset() or "utf-8"
            try:
                fields[name] = payload.decode(charset)
            except (LookupError, UnicodeDecodeError):
                raise ValueError("A metadata field is not valid text.") from None
    if audio is None:
        raise ValueError("An audio file is required.")
    return fields, audio


def _json_form_list(fields, name):
    value = fields.get(name, "[]")
    try:
        decoded = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        raise ValueError(f"{name} must be a list.") from None
    if not isinstance(decoded, list):
        raise ValueError(f"{name} must be a list.")
    return decoded


def _asset_identifier(library, display_name, category, themes):
    normalized = re.sub(
        r"[^a-z0-9]+", "_", display_name.casefold()
    ).strip("_")
    normalized = normalized[:80].strip("_") or "recording"
    base = f"custom.{custom_asset_type(category)}.{normalized}"
    existing = {asset["id"] for asset in library.list_assets()}
    candidate = base
    suffix = 2
    while candidate in existing:
        candidate = f"{base}_{suffix}"
        suffix += 1
    if not CUSTOM_ASSET_ID_PATTERN.fullmatch(candidate) or not (
        is_canonical_custom_asset_id(candidate, category)
    ):
        raise ValueError(
            "A canonical custom asset ID could not be created; use a Title Case "
            "recording name and a supported category."
        )
    return candidate


def _technical_failure_audio(library, engine):
    approved_hashes = {
        reusable_speech_text_sha256(phrase)
        for phrase in OPERATOR_SPEECH_MESSAGES["technical_failure"]
    }
    asset = library.find_reusable_speech_by_key(
        "technical_failure",
        voice="Kore",
        approved_text_hashes=approved_hashes,
    )
    if not asset:
        return engine.UNAVAILABLE_AUDIO, False
    try:
        content = library.read_audio(asset["id"], kind="telephone")
        with wave.open(__import__("io").BytesIO(content), "rb") as wav_file:
            if (
                wav_file.getnchannels() != 1
                or wav_file.getsampwidth() != 2
                or wav_file.getframerate() != 8000
                or wav_file.getnframes() <= 0
            ):
                return engine.UNAVAILABLE_AUDIO, False
        return content, True
    except (AudioLibraryError, OSError, wave.Error):
        LOG.warning("Validated Kore technical fallback could not be loaded.")
        return engine.UNAVAILABLE_AUDIO, False


def _library_io_error(handler, error):
    LOG.warning("Audio library storage operation failed (%s).", type(error).__name__)
    status = 507 if error.errno in {errno.ENOSPC, errno.EDQUOT} else 500
    handler._send_error(
        status, "The audio library could not safely complete that operation."
    )


class LyriaPresetError(ValueError):
    def __init__(self, code, message, *, status=400, stage="request", next_action=None):
        self.code = code
        self.status = status
        self.stage = stage
        self.next_action = next_action
        super().__init__(message)


def _atomic_write_bytes(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}-", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        if os.name == "posix":
            os.chmod(temporary_name, 0o600)
        _atomic_replace(temporary_name, path)
    finally:
        try:
            os.remove(temporary_name)
        except FileNotFoundError:
            pass


class LyriaPresetGenerationManager:
    """Disabled legacy state reader; new Foley generation is offline-only."""

    def __init__(
        self,
        library,
        options,
        *,
        data_root,
        provider_factory,
        batch_producer,
    ):
        self.library = library
        self.options = options
        self.provider_factory = provider_factory
        self.batch_producer = batch_producer
        self.data_root = Path(data_root)
        self.state_root = self.data_root / "lyria_preset_state"
        self.pending_root = self.library.root / "lyria-generation" / "pending"
        self.report_root = self.data_root / "test-results" / "lyria-presets"
        self.journal_path = self.state_root / "journal.v1.json"
        self.ffmpeg_path = (
            getattr(batch_producer, "ffmpeg_path", None)
            or self.library.ffmpeg_path
            or shutil.which("ffmpeg")
        )
        self._lock = threading.RLock()
        self._jobs = {}
        self._active_job_id = None

    def _pending_path(self, preset_id):
        if preset_id not in LYRIA_PRESET_BY_ID:
            raise LyriaPresetError(
                "preset_id_invalid",
                "The requested sound preset is not in the built-in catalogue.",
            )
        return self.pending_root / f"{preset_id}.audio"

    def _load_journal(self):
        try:
            content = self.journal_path.read_bytes()
        except FileNotFoundError:
            return {"schema_version": 1, "presets": {}}
        except OSError as error:
            raise LyriaPresetError(
                "generation_journal_unreadable",
                "The Lyria recovery journal could not be read.",
                status=503,
                stage="recovery",
                next_action="Preserve the audio-library data and support report before attempting generation.",
            ) from error
        try:
            journal = json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LyriaPresetError(
                "generation_journal_corrupt",
                "The Lyria recovery journal is corrupt; generation is disabled.",
                status=503,
                stage="recovery",
                next_action="Preserve the journal and support report; do not retry an uncertain provider request.",
            ) from error
        if (
            not isinstance(journal, dict)
            or set(journal) != {"schema_version", "presets"}
            or journal.get("schema_version") != 1
            or not isinstance(journal.get("presets"), dict)
            or any(
                preset_id not in LYRIA_PRESET_BY_ID
                or not isinstance(entry, dict)
                or entry.get("status")
                not in {"in_flight", "billing_uncertain", "audio_saved"}
                or not re.fullmatch(r"[a-f0-9]{32}", str(entry.get("job_id", "")))
                for preset_id, entry in journal["presets"].items()
            )
        ):
            raise LyriaPresetError(
                "generation_journal_invalid",
                "The Lyria recovery journal has an unsupported structure.",
                status=503,
                stage="recovery",
                next_action="Preserve the journal and support report; do not reset billing-uncertain request history.",
            )
        return journal

    def _save_journal(self, journal):
        content = json.dumps(
            journal, ensure_ascii=False, sort_keys=True, indent=2
        ).encode("utf-8")
        _atomic_write_bytes(self.journal_path, content + b"\n")

    def _job_report_path(self, job_id):
        return self.report_root / f"{job_id}.txt"

    def _write_report(self, job):
        failure = job.get("failure") or {}
        lines = [
            "BooMyers Lyria Foley Preparation Report",
            f"Operation identity: {job['job_id']}",
            f"Status: {job.get('status', 'unknown')}",
            f"Stage: {job.get('stage', 'unknown')}",
            f"Model: {LYRIA_3_CLIP_MODEL}",
            f"Requested presets: {job.get('total', 0)}",
            f"Generated and approved: {job.get('generated_count', 0)}",
            (
                f"Provider requests started: {job.get('request_count', 0)} "
                f"of approved maximum {job.get('max_requests', 0)}"
            ),
            f"Estimated approved spend: ${job.get('estimated_cost_usd', 0):.2f}",
            "Preset IDs: " + ", ".join(job.get("preset_ids", [])),
        ]
        if failure:
            lines.extend(
                [
                    f"Failure code: {failure.get('code', 'unknown')}",
                    f"Failure stage: {failure.get('stage', 'unknown')}",
                    f"Failure detail: {failure.get('message', 'No further detail available.')}",
                    f"Billing uncertain: {'yes' if failure.get('billing_uncertain') else 'no'}",
                    f"Next action: {failure.get('next_action') or 'Review the local report before continuing.'}",
                ]
            )
        _atomic_write_bytes(
            self._job_report_path(job["job_id"]),
            ("\n".join(lines) + "\n").encode("utf-8"),
        )

    def _recover_interrupted_requests(self):
        with self._lock:
            return self._recover_interrupted_requests_locked()

    def _recover_interrupted_requests_locked(self):
        journal = self._load_journal()
        changed = False
        active = self._jobs.get(self._active_job_id or "", {})
        active_job_id = (
            self._active_job_id
            if active.get("status") in {"queued", "running"}
            else None
        )
        for preset_id, entry in journal["presets"].items():
            if active_job_id and entry.get("job_id") == active_job_id:
                continue
            entry_changed = False
            if entry["status"] == "in_flight":
                if self._pending_path(preset_id).is_file():
                    entry["status"] = "audio_saved"
                    entry["failure_code"] = "local_processing_interrupted"
                else:
                    entry["status"] = "billing_uncertain"
                    entry["failure_code"] = "orphan_in_flight"
                entry_changed = True
            elif (
                entry["status"] == "audio_saved"
                and not self._pending_path(preset_id).is_file()
            ):
                entry["status"] = "billing_uncertain"
                entry["failure_code"] = "saved_audio_missing"
                entry_changed = True
            if entry_changed:
                changed = True
                status = entry["status"]
                recovered = {
                    "job_id": entry["job_id"],
                    "status": status,
                    "stage": "restart_recovery",
                    "total": 1,
                    "generated_count": 0,
                    "request_count": entry.get("request_count", 1),
                    "max_requests": entry.get("max_requests", 1),
                    "estimated_cost_usd": LYRIA_MODEL_PRICES_USD[LYRIA_3_CLIP_MODEL],
                    "preset_ids": [preset_id],
                    "failure": {
                        "code": entry.get("failure_code", "orphan_in_flight"),
                        "stage": "restart_recovery",
                        "message": (
                            "A provider result was not confirmed before the service restarted."
                            if status == "billing_uncertain"
                            else "A paid audio result was saved and needs local processing."
                        ),
                        "billing_uncertain": status == "billing_uncertain",
                        "next_action": (
                            "Check provider billing before authorizing any separate new request."
                            if status == "billing_uncertain"
                            else "Start this preset again to process the saved audio without another provider request."
                        ),
                    },
                }
                try:
                    self._write_report(recovered)
                except OSError:
                    LOG.error(
                        "Lyria recovery report save failed operation=%s stage=restart_recovery.",
                        entry["job_id"],
                    )
        if changed:
            try:
                self._save_journal(journal)
            except OSError as error:
                raise LyriaPresetError(
                    "recovery_journal_write_failed",
                    "Recovered billing and audio state could not be saved; new requests are blocked.",
                    status=503,
                    stage="restart_recovery",
                    next_action="Restore writable local state storage and preserve all pending audio before continuing.",
                ) from error
        return journal

    def _usage_counts(self):
        store_factory = getattr(self.batch_producer, "store", None)
        store = store_factory
        if store is None:
            return {}
        if not callable(getattr(store, "asset_usage_counts", None)):
            raise LyriaPresetError(
                "asset_usage_unavailable",
                "Prepared-adventure audio usage could not be verified.",
                status=503,
                stage="asset_usage",
                next_action="Restore the prepared-adventure registry and retry the archive refresh.",
            )
        try:
            return store.asset_usage_counts()
        except prepared_adventures.PreparedAdventureError:
            raise

    def catalog(self, usage_counts=None):
        usage_counts = usage_counts if usage_counts is not None else self._usage_counts()
        journal = self._recover_interrupted_requests()
        packs = {}
        overall_requests = 0
        for preset in LYRIA_FOLEY_PRESETS:
            pack_name = preset["pack"]
            pack = packs.setdefault(
                pack_name,
                {"presets": [], "estimated_request_count": 0, "estimated_cost_usd": 0.0},
            )
            asset = self.library.get_asset(preset["id"])
            technical = asset.get("technical_metadata", {}) if asset else {}
            quality = technical.get("quality", {}) if isinstance(technical, dict) else {}
            approval_status = technical.get("approval_status") if isinstance(technical, dict) else None
            valid_approved = (
                bool(asset)
                and technical.get("validation_status") == "valid"
                and quality.get("status") == "valid"
                and approval_status == "approved"
            )
            recovery = journal["presets"].get(preset["id"])
            recoverable = bool(
                recovery
                and recovery.get("status") == "audio_saved"
                and self._pending_path(preset["id"]).is_file()
            )
            uncertain = bool(
                recovery and recovery.get("status") == "billing_uncertain"
            )
            usage = usage_counts.get(preset["id"], {})
            item = {
                "preset_id": preset["id"],
                "pack": pack_name,
                "category": preset["category"],
                "display_name": preset["display_name"],
                "duration_seconds": preset["duration_seconds"],
                "generated": asset is not None,
                "approved": valid_approved,
                "approval_status": approval_status,
                "revision": asset.get("revision") if asset else None,
                "usage_count": usage.get("usage_count", 0),
                "used_in_adventures": list(
                    usage.get("used_in_adventures", [])
                ),
                "recoverable_audio": recoverable,
                "billing_uncertain": uncertain,
                "estimated_request_count": (
                    0 if asset is not None or recoverable else 1
                ),
                "estimated_cost_usd": (
                    0.0
                    if asset is not None or recoverable
                    else LYRIA_MODEL_PRICES_USD[LYRIA_3_CLIP_MODEL]
                ),
            }
            pack["presets"].append(item)
            pack["estimated_request_count"] += item["estimated_request_count"]
            pack["estimated_cost_usd"] += item["estimated_cost_usd"]
            overall_requests += item["estimated_request_count"]
        for pack in packs.values():
            pack["estimated_cost_usd"] = round(pack["estimated_cost_usd"], 2)
        return {
            "model": LYRIA_3_CLIP_MODEL,
            "cost_per_request_usd": LYRIA_MODEL_PRICES_USD[LYRIA_3_CLIP_MODEL],
            "estimated_request_count": overall_requests,
            "estimated_cost_usd": round(
                overall_requests * LYRIA_MODEL_PRICES_USD[LYRIA_3_CLIP_MODEL], 2
            ),
            "packs": packs,
        }

    @staticmethod
    def _select_targets(body):
        selector_fields = [
            key for key in ("pack", "preset_id", "preset_ids") if key in body
        ]
        if len(selector_fields) != 1:
            raise LyriaPresetError(
                "preset_selection_invalid",
                "Choose one preset, a preset list, or one supported preset pack.",
            )
        selector = selector_fields[0]
        if selector == "pack":
            pack = body["pack"]
            if not isinstance(pack, str) or pack not in LYRIA_PRESET_PACKS:
                raise LyriaPresetError(
                    "preset_pack_invalid",
                    "Choose the ringtone_and_christmas or core_foley preset pack.",
                )
            return list(LYRIA_PRESET_PACKS[pack])
        if selector == "preset_id":
            selected = body["preset_id"]
            if not isinstance(selected, str) or selected not in LYRIA_PRESET_BY_ID:
                raise LyriaPresetError(
                    "preset_id_invalid",
                    "The requested sound preset is not in the built-in catalogue.",
                )
            return [selected]
        selected = body["preset_ids"]
        if (
            not isinstance(selected, list)
            or not selected
            or len(selected) > len(LYRIA_FOLEY_PRESETS)
            or any(
                not isinstance(preset_id, str)
                or preset_id not in LYRIA_PRESET_BY_ID
                for preset_id in selected
            )
            or len(set(selected)) != len(selected)
        ):
            raise LyriaPresetError(
                "preset_selection_invalid",
                "Select one or more distinct presets from the built-in catalogue.",
            )
        return selected

    def start(self, body):
        raise LyriaPresetError(
            "paid_foley_generation_removed",
            "Paid Lyria Foley generation has been removed; use the offline Foley archive.",
            status=410,
            stage="disabled",
            next_action="Select a locally generated Foley asset from the Sound Archive.",
        )
        allowed = {
            "pack",
            "preset_id",
            "preset_ids",
            "approve_paid_spend",
            "max_requests",
            "regenerate",
            "retry_billing_uncertain",
        }
        if set(body) - allowed:
            raise LyriaPresetError(
                "request_fields_invalid",
                "The preset generation request contains unsupported fields.",
            )
        if body.get("approve_paid_spend") is not True:
            raise LyriaPresetError(
                "spend_approval_required",
                "Explicit paid-spend approval is required before Lyria requests can start.",
                status=409,
                next_action="Review the request count and estimated cost, then explicitly approve spend.",
            )
        if not provider_execution_enabled(self.options):
            raise LyriaPresetError(
                "provider_execution_disabled",
                "Live audio production is disabled in this installation.",
                status=409,
                next_action="Enable both approved audio production settings and configure the provider key before preparing clips.",
            )
        if self.batch_producer is None or not callable(
            getattr(self.batch_producer, "_telephone_derivative", None)
        ):
            raise LyriaPresetError(
                "audio_conversion_unavailable",
                "The existing telephone audio preparation pipeline is unavailable.",
                status=503,
                stage="preflight",
                next_action="Restore the audio production service before authorizing provider requests.",
            )
        if not self.ffmpeg_path:
            raise LyriaPresetError(
                "ffmpeg_unavailable",
                "FFmpeg is required before paid audio generation can start.",
                status=503,
                stage="preflight",
                next_action="Install or restore the add-on's bundled FFmpeg executable before approving a request.",
            )
        selected_ids = self._select_targets(body)
        max_requests = body.get("max_requests")
        if (
            type(max_requests) is not int
            or not 1 <= max_requests <= len(LYRIA_FOLEY_PRESETS)
        ):
            raise LyriaPresetError(
                "max_requests_invalid",
                "Set a positive provider request ceiling no greater than 39.",
            )
        regenerate = body.get("regenerate", False)
        retry_uncertain = body.get("retry_billing_uncertain", False)
        if type(regenerate) is not bool or type(retry_uncertain) is not bool:
            raise LyriaPresetError(
                "request_fields_invalid",
                "Regeneration and billing-uncertain acknowledgements must be true or false.",
            )

        with self._lock:
            if self._active_job_id:
                active = self._jobs.get(self._active_job_id, {})
                if active.get("status") in {"queued", "running"}:
                    raise LyriaPresetError(
                        "worker_busy",
                        "A Lyria preset batch is already running.",
                        status=409,
                        next_action="Wait for the current batch report before starting another operation.",
                    )
            journal = self._recover_interrupted_requests()
            selected = []
            skipped = []
            pending_ids = []
            provider_ids = []
            for preset_id in selected_ids:
                asset = self.library.get_asset(preset_id)
                recovery = journal["presets"].get(preset_id)
                if recovery and recovery.get("status") == "billing_uncertain":
                    if not retry_uncertain:
                        raise LyriaPresetError(
                            "billing_uncertain",
                            f"Billing is uncertain for preset {preset_id}; no request was repeated.",
                            status=409,
                            stage="billing_uncertain",
                            next_action="Check provider billing first. Only then select the explicit billing-uncertain retry acknowledgement.",
                        )
                if asset is not None and not regenerate:
                    skipped.append(preset_id)
                else:
                    selected.append(preset_id)
                    if (
                        recovery
                        and recovery.get("status") == "audio_saved"
                        and self._pending_path(preset_id).is_file()
                    ):
                        pending_ids.append(preset_id)
                    else:
                        provider_ids.append(preset_id)
            if len(provider_ids) > max_requests:
                raise LyriaPresetError(
                    "max_requests_exceeded",
                    f"{len(provider_ids)} provider requests are needed but the approved maximum is {max_requests}.",
                    status=400,
                    stage="request_validation",
                    next_action="Raise the explicit request ceiling or select fewer ungenerated presets.",
                )
            job_id = secrets.token_hex(16)
            job = {
                "job_id": job_id,
                "status": "queued" if selected else "completed",
                "stage": "queued" if selected else "complete",
                "total": len(selected_ids),
                "completed_count": len(skipped),
                "generated_count": len(skipped),
                "request_count": 0,
                "max_requests": max_requests,
                "estimated_cost_usd": round(
                    len(provider_ids) * LYRIA_MODEL_PRICES_USD[LYRIA_3_CLIP_MODEL],
                    2,
                ),
                "preset_ids": selected_ids,
                "items": [
                    {
                        "preset_id": preset_id,
                        "status": (
                            "skipped_existing"
                            if preset_id in skipped
                            else "pending"
                        ),
                    }
                    for preset_id in selected_ids
                ],
                "failure": None,
                "report_endpoint": (
                    f"api/audio-library/generate-presets/jobs/{job_id}/report"
                ),
            }
            self._jobs[job_id] = job
            if selected:
                self._active_job_id = job_id
            try:
                self._write_report(job)
            except OSError as error:
                self._jobs.pop(job_id, None)
                if self._active_job_id == job_id:
                    self._active_job_id = None
                LOG.error(
                    "Lyria preparation could not save its initial report "
                    "operation=%s error_type=%s.",
                    job_id,
                    type(error).__name__,
                )
                raise LyriaPresetError(
                    "preparation_report_unavailable",
                    "A local preparation report could not be saved, so no provider request was started.",
                    status=503,
                    stage="preflight",
                    next_action="Restore writable local report storage before starting a paid request.",
                ) from error
            if not selected:
                return self._public_job(job)
            worker = threading.Thread(
                target=self._run_job,
                args=(job_id, provider_ids, pending_ids, regenerate, retry_uncertain),
                name=f"lyria-presets-{job_id[:8]}",
                daemon=True,
            )
            worker.start()
            return self._public_job(job)

    @staticmethod
    def _public_job(job):
        return json.loads(json.dumps(job))

    def get_job(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            return self._public_job(job) if job else None

    def report(self, job_id):
        path = self._job_report_path(job_id)
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None

    def _save_provider_result(self, preset_id, content):
        if not isinstance(content, bytes) or not content:
            raise LyriaPresetError(
                "provider_audio_invalid",
                "The provider returned no usable audio bytes.",
                status=502,
                stage="provider_response",
                next_action="The request outcome may be billable; check the saved report before authorizing another request.",
            )
        self.pending_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        _atomic_write_bytes(self._pending_path(preset_id), content)

    def _normalize_clip(self, preset_id, content, preset):
        if len(content) > 16 * 1024 * 1024:
            raise LyriaPresetError(
                "provider_audio_too_large",
                "The generated clip exceeded the safe local audio size limit.",
                status=413,
                stage="audio_decode",
                next_action="The paid result was retained locally; inspect the saved report before deciding whether to continue.",
            )
        temporary_root = self.library.root / "temporary"
        temporary_root.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(
                prefix="lyria-", dir=temporary_root
            ) as directory:
                source = Path(directory) / "provider.audio"
                destination = Path(directory) / "telephone.wav"
                source.write_bytes(content)
                result = subprocess.run(
                    [
                        self.ffmpeg_path,
                        "-v", "error",
                        "-nostdin",
                        "-y",
                        "-threads", "1",
                        "-i", os.fspath(source),
                        "-t", str(preset["duration_seconds"]),
                        "-map", "0:a:0",
                        "-vn",
                        "-threads", "1",
                        "-ac", "1",
                        "-ar", "8000",
                        "-af", "highpass=f=280,lowpass=f=3400",
                        "-c:a", "pcm_s16le",
                        os.fspath(destination),
                    ],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )
                if result.returncode != 0:
                    raise LyriaPresetError(
                        "ffmpeg_conversion_failed",
                        "FFmpeg could not create the telephone-format Lyria clip.",
                        status=422,
                        stage="telephone_conversion",
                        next_action="The paid source audio was preserved; restore FFmpeg and run local recovery without another provider request.",
                    )
                normalized = destination.read_bytes()
        except LyriaPresetError:
            raise
        except (OSError, subprocess.TimeoutExpired) as error:
            raise LyriaPresetError(
                "ffmpeg_conversion_failed",
                f"FFmpeg could not finish within its local processing limit ({type(error).__name__}).",
                status=422,
                stage="telephone_conversion",
                next_action="The paid source audio was preserved; restore FFmpeg and run local recovery without another provider request.",
            ) from error
        try:
            with wave.open(io.BytesIO(normalized), "rb") as wav_file:
                sample_rate = wav_file.getframerate()
                duration = (
                    wav_file.getnframes() / sample_rate
                    if sample_rate > 0
                    else 0
                )
                if (
                    wav_file.getnchannels() != 1
                    or wav_file.getsampwidth() != 2
                    or sample_rate != 8000
                    or wav_file.getcomptype() != "NONE"
                    or wav_file.getnframes() <= 0
                    or not 2.5 <= duration <= preset["duration_seconds"] + 0.5
                ):
                    raise ValueError("the normalized WAV does not meet the preset format")
        except (OSError, ValueError, wave.Error) as error:
            raise LyriaPresetError(
                "telephone_format_invalid",
                "The generated clip did not validate as a 3–6 second 8 kHz mono 16-bit PCM WAV.",
                status=422,
                stage="telephone_validation",
                next_action="The paid source audio was preserved; inspect FFmpeg and the local preparation report.",
            ) from error
        try:
            telephone_wav, quality = self.batch_producer._telephone_derivative(
                normalized
            )
        except (
            AudioLibraryError,
            BatchProductionError,
            OSError,
            ValueError,
        ) as error:
            raise LyriaPresetError(
                "telephone_quality_unavailable",
                f"The telephone quality envelope could not be verified ({type(error).__name__}).",
                status=422,
                stage="telephone_quality",
                next_action="The paid source audio was preserved; restore local audio conversion and run local recovery.",
            ) from error
        if not isinstance(quality, dict) or quality.get("status") != "valid":
            raise LyriaPresetError(
                "telephone_quality_review",
                "The generated clip did not pass the BooMyers telephone loudness and clipping envelope.",
                status=422,
                stage="telephone_quality",
                next_action="Review the saved audio before using it; no automatic provider retry was made.",
            )
        return (
            telephone_wav
            if isinstance(telephone_wav, bytes) and telephone_wav
            else normalized
        ), quality

    @staticmethod
    def _asset_metadata(preset):
        prompt = preset["prompt"]
        prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        licence = "Generated via Google Lyria 3 for private BooMyers Manor playback"
        return {
            "display_name": preset["display_name"],
            "category": preset["category"],
            "themes": [],
            "characters": [],
            "description": (
                f"Owner-authorized Lyria 3 Foley recording: {preset['display_name']}."
            ),
            "intended_use": "Prepared-adventure sound-effects and local ringtone playback.",
            "prohibited_uses": [],
            "default_gain_db": -18.0,
            "loop_suitable": False,
            "speech_overlap_behavior": "between_dialogue_only",
            "puzzle_safety": "not_verified",
            "suggested_duration_limits": {
                "minimum_seconds": 2.0,
                "maximum_seconds": float(preset["duration_seconds"]) + 1.0,
            },
            "source": "Google Lyria 3",
            "source_title": "BooMyers curated Lyria 3 Foley preset",
            "source_description": "Locally prepared, owner-authorized Foley asset.",
            "source_creator": "Google Lyria 3",
            "source_licence": licence,
            "source_prompt": prompt,
            "source_prompt_sha256": prompt_hash,
            "technical_validation_status": "valid",
            "attribution": "Generated via Google Lyria 3 for private BooMyers Manor playback",
            "licence": licence,
            "owner_supplied": False,
            "enabled": True,
        }

    def _save_asset(
        self, preset_id, content, preset, quality, telephone_gain_db=0.0
    ):
        existing = self.library.get_asset(preset_id)
        metadata = self._asset_metadata(preset)
        try:
            if existing is None:
                asset = self.library.add_recording(
                    preset_id,
                    content,
                    f"{preset_id}.wav",
                    metadata,
                    telephone_gain_db=telephone_gain_db,
                    approval_status="approved",
                )
            else:
                asset = self.library.replace_recording(
                    preset_id,
                    content,
                    f"{preset_id}.wav",
                    expected_metadata_revision=existing["metadata_revision"],
                    telephone_gain_db=telephone_gain_db,
                    approval_status="approved",
                    replacement_metadata=metadata,
                )
        except AudioQualityError as error:
            raise LyriaPresetError(
                "telephone_quality_review",
                str(error),
                status=422,
                stage="asset_storage",
                next_action="The paid source audio was retained; review the local quality report before another attempt.",
            ) from error
        except (AudioLibraryError, OSError) as error:
            raise LyriaPresetError(
                "asset_storage_failed",
                f"The validated recording could not be stored locally ({type(error).__name__}): {error}",
                status=503,
                stage="asset_storage",
                next_action="Preserve the pending paid audio and local report; resolve Sound Archive storage before retrying local preparation.",
            ) from error
        technical = asset.get("technical_metadata", {})
        if (
            technical.get("validation_status") != "valid"
            or technical.get("quality", {}).get("status") != "valid"
            or technical.get("approval_status") != "approved"
        ):
            raise LyriaPresetError(
                "asset_approval_failed",
                "The saved recording did not retain approved telephone-quality metadata.",
                status=422,
                stage="asset_validation",
                next_action="The saved recording is preserved in the Sound Archive for review.",
            )
        return asset

    def _run_job(self, job_id, provider_ids, pending_ids, regenerate, retry_uncertain):
        try:
            with self._lock:
                job = self._jobs[job_id]
                job["status"] = "running"
                job["stage"] = "provider_preparation"
                self._write_report(job)
            journal = self._recover_interrupted_requests()
            pending_set = set(pending_ids)
            provider_set = set(provider_ids)
            for item in job["items"]:
                preset_id = item["preset_id"]
                if item["status"] == "skipped_existing":
                    continue
                preset = LYRIA_PRESET_BY_ID[preset_id]
                if preset_id in provider_set:
                    def checkpoint_request(count, selected_id=preset_id):
                        with self._lock:
                            job["request_count"] = count
                            journal["presets"][selected_id] = {
                                "status": "in_flight",
                                "job_id": job_id,
                                "request_count": count,
                                "max_requests": job["max_requests"],
                            }
                            self._save_journal(journal)
                            self._write_report(job)

                    provider = self.provider_factory()
                    client = AudioProviderClient(
                        provider,
                        max_requests=job["max_requests"],
                        request_count=job["request_count"],
                        on_request_start=checkpoint_request,
                    )
                    with self._lock:
                        item["status"] = "generating"
                        job["stage"] = "provider_request"
                        self._write_report(job)
                    try:
                        raw = client.generate_music(
                            preset["prompt"],
                            LYRIA_3_CLIP_MODEL,
                            preset["duration_seconds"],
                        )
                    except ProviderAudioError as error:
                        uncertain = error.billing_uncertain or isinstance(
                            error, BillingUncertainTimeoutError
                        )
                        if uncertain:
                            journal["presets"][preset_id] = {
                                "status": "billing_uncertain",
                                "job_id": job_id,
                                "request_count": job["request_count"],
                                "max_requests": job["max_requests"],
                                "failure_code": error.code,
                            }
                        else:
                            journal["presets"].pop(preset_id, None)
                        try:
                            self._save_journal(journal)
                        except OSError as journal_error:
                            LOG.error(
                                "Lyria provider outcome journal save failed "
                                "operation=%s preset=%s error_type=%s.",
                                job_id,
                                preset_id,
                                type(journal_error).__name__,
                            )
                        self._fail_job(
                            job,
                            code=error.code,
                            stage="provider_request",
                            message=str(error),
                            billing_uncertain=uncertain,
                            next_action=(
                                "Check provider billing before authorizing any separate request."
                                if uncertain
                                else "Resolve the provider rejection before starting a new explicitly approved operation."
                            ),
                        )
                        return
                    except Exception as error:
                        journal["presets"][preset_id] = {
                            "status": "billing_uncertain",
                            "job_id": job_id,
                            "request_count": job["request_count"],
                            "max_requests": job["max_requests"],
                            "failure_code": "provider_exception",
                        }
                        try:
                            self._save_journal(journal)
                        except OSError as journal_error:
                            LOG.error(
                                "Lyria uncertainty journal save failed operation=%s "
                                "preset=%s error_type=%s.",
                                job_id,
                                preset_id,
                                type(journal_error).__name__,
                            )
                        self._fail_job(
                            job,
                            code="provider_exception",
                            stage="provider_request",
                            message=(
                                "The provider adapter raised "
                                f"{type(error).__name__}; billing is uncertain."
                            ),
                            billing_uncertain=True,
                            next_action="Check provider billing before authorizing any separate request.",
                        )
                        LOG.error(
                            "Lyria preset provider failed operation=%s preset=%s "
                            "error_type=%s billing_uncertain=true.",
                            job_id,
                            preset_id,
                            type(error).__name__,
                        )
                        return
                    try:
                        self._save_provider_result(preset_id, raw)
                    except (LyriaPresetError, OSError) as error:
                        journal["presets"][preset_id] = {
                            "status": "billing_uncertain",
                            "job_id": job_id,
                            "request_count": job["request_count"],
                            "max_requests": job["max_requests"],
                            "failure_code": "provider_audio_checkpoint_failed",
                        }
                        try:
                            self._save_journal(journal)
                        except OSError as journal_error:
                            LOG.error(
                                "Lyria checkpoint uncertainty journal save failed "
                                "operation=%s preset=%s error_type=%s.",
                                job_id,
                                preset_id,
                                type(journal_error).__name__,
                            )
                        self._fail_job(
                            job,
                            code="provider_audio_checkpoint_failed",
                            stage="provider_result_persistence",
                            message=(
                                "Provider audio could not be preserved locally "
                                f"({type(error).__name__}); billing is uncertain."
                            ),
                            billing_uncertain=True,
                            next_action="Check provider billing and local storage before authorizing any separate request.",
                        )
                        return
                    journal["presets"][preset_id] = {
                        "status": "audio_saved",
                        "job_id": job_id,
                        "request_count": job["request_count"],
                        "max_requests": job["max_requests"],
                    }
                    try:
                        self._save_journal(journal)
                    except OSError as error:
                        self._fail_job(
                            job,
                            code="generation_journal_write_failed",
                            stage="recovery",
                            message=(
                                "The paid audio was preserved locally, but its "
                                f"recovery journal could not be saved ({type(error).__name__})."
                            ),
                            billing_uncertain=False,
                            next_action="Keep the pending audio in place and restore local storage before continuing; it will not be requested again.",
                            status="recoverable",
                        )
                        return
                elif preset_id not in pending_set:
                    continue

                with self._lock:
                    item["status"] = "processing_saved_audio"
                    job["stage"] = "telephone_conversion"
                    self._write_report(job)
                try:
                    raw = self._pending_path(preset_id).read_bytes()
                    telephone_wav, quality = self._normalize_clip(
                        preset_id, raw, preset
                    )
                    with self._lock:
                        job["stage"] = "asset_storage"
                        self._write_report(job)
                    asset = self._save_asset(
                        preset_id,
                        telephone_wav,
                        preset,
                        quality,
                        telephone_gain_db=0.0,
                    )
                    self._pending_path(preset_id).unlink(missing_ok=True)
                    journal["presets"].pop(preset_id, None)
                    self._save_journal(journal)
                except LyriaPresetError as error:
                    if self._pending_path(preset_id).is_file():
                        journal["presets"][preset_id] = {
                            "status": "audio_saved",
                            "job_id": job_id,
                            "request_count": job["request_count"],
                            "max_requests": job["max_requests"],
                        }
                        try:
                            self._save_journal(journal)
                        except OSError as journal_error:
                            error = LyriaPresetError(
                                "generation_journal_write_failed",
                                "The paid clip is preserved but its recovery journal could not be saved.",
                                status=503,
                                stage="recovery",
                                next_action="Preserve the pending audio and report; do not request the preset again.",
                            )
                            LOG.error(
                                "Lyria recovery journal save failed operation=%s "
                                "preset=%s error_type=%s.",
                                job_id,
                                preset_id,
                                type(journal_error).__name__,
                            )
                    self._fail_job(
                        job,
                        code=error.code,
                        stage=error.stage,
                        message=str(error),
                        billing_uncertain=False,
                        next_action=error.next_action,
                        status="recoverable" if self._pending_path(preset_id).is_file() else "failed",
                    )
                    return
                with self._lock:
                    item["status"] = "generated"
                    item["revision"] = asset["revision"]
                    job["completed_count"] += 1
                    job["generated_count"] += 1
                    self._write_report(job)
            with self._lock:
                job["status"] = "completed"
                job["stage"] = "complete"
                job["completed_count"] = job["total"]
                self._write_report(job)
        except Exception as error:
            with self._lock:
                current = self._jobs.get(job_id)
                if current is not None and current["status"] in {"queued", "running"}:
                    self._fail_job(
                        current,
                        code="local_processing_failure",
                        stage=current.get("stage", "local_processing"),
                        message=f"Local processing failed ({type(error).__name__}).",
                        billing_uncertain=False,
                        next_action="Review the saved local report and preserved audio before continuing.",
                        status="recoverable",
                    )
            LOG.error(
                "Lyria preset operation failed operation=%s error_type=%s.",
                job_id,
                type(error).__name__,
            )
        finally:
            with self._lock:
                if self._active_job_id == job_id:
                    self._active_job_id = None

    def _fail_job(
        self,
        job,
        *,
        code,
        stage,
        message,
        billing_uncertain,
        next_action,
        status="failed",
    ):
        with self._lock:
            job["status"] = status
            job["stage"] = stage
            job["failure"] = {
                "code": code,
                "stage": stage,
                "message": message,
                "billing_uncertain": bool(billing_uncertain),
                "next_action": next_action,
            }
            self._write_report(job)


class AudioLibraryManagementServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address,
        handler_class,
        library,
        engine,
        options,
        max_upload_bytes=MAX_UPLOAD_BYTES,
        trusted_proxy_ip=SUPERVISOR_INGRESS_IP,
        preparation_manager=None,
        delivery_journal=None,
        delivery_dispatcher=None,
        mobile_notification_dispatcher=None,
        silent_test_lock=None,
        silent_test_delivery_active=None,
        batch_producer=None,
    ):
        super().__init__(address, handler_class)
        self.library = library
        self.engine = engine
        self.options = options
        self.special_event_lock = special_event_lock.SpecialEventLock(
            Path(getattr(engine, "BASE_DIR", library.root.parent))
            / "special_event_lock.json"
        )
        self.special_owner_sessions = special_event_lock.OwnerSessions()
        try:
            self.special_event_lock.state()
        except special_event_lock.SpecialEventLockError as error:
            LOG.error(
                "Guest lock startup check failed stage=lock_state error_type=%s.",
                type(error).__name__,
            )
        self.max_upload_bytes = max_upload_bytes
        self.trusted_proxy_ip = trusted_proxy_ip
        self.enabled = options.get("audio_library_management_enabled", True)
        self.delivery_dispatcher = delivery_dispatcher
        self.preparation = preparation_manager or AudioPreparationManager(
            library, engine
        )
        self.batch_producer = batch_producer
        if self.batch_producer is None and hasattr(engine, "BASE_DIR"):
            store_factory = getattr(engine, "_prepared_store", None)
            self.batch_producer = BatchProducer(
                library,
                Path(engine.BASE_DIR),
                store=(
                    store_factory(
                        shared_asset_resolver=library.is_revision_available
                    )
                    if callable(store_factory)
                    else None
                ),
                execute_provider_factory=self._create_execute_provider,
                sfx_execute_provider_factory=self._create_sfx_execute_provider,
                options=options,
            )
        elif isinstance(self.batch_producer, BatchProducer):
            self.batch_producer.execute_provider_factory = (
                self._create_execute_provider
            )
            self.batch_producer.sfx_execute_provider_factory = (
                self._create_sfx_execute_provider
            )
            self.batch_producer.configure_options(options)
            if isinstance(
                self.batch_producer.store,
                prepared_adventures.PreparedAdventureStore,
            ):
                self.batch_producer.store.shared_asset_resolver = (
                    library.is_revision_available
                )
        self.lyria_presets = LyriaPresetGenerationManager(
            library,
            options,
            data_root=getattr(engine, "BASE_DIR", library.root),
            provider_factory=self._create_execute_provider,
            batch_producer=self.batch_producer,
        )
        self.mobile_application = (
            BooMyersApplication(
                engine,
                delivery_journal,
                options=options,
                delivery_dispatcher=delivery_dispatcher,
                mobile_notification_dispatcher=mobile_notification_dispatcher,
                silent_test_lock=silent_test_lock,
                silent_test_delivery_active=silent_test_delivery_active,
                shared_asset_resolver=library.is_revision_available,
            )
            if hasattr(engine, "BASE_DIR")
            and callable(getattr(engine, "_prepared_store", None))
            else None
        )
        self._request_slots = threading.BoundedSemaphore(
            MAX_CONCURRENT_MANAGEMENT_REQUESTS
        )

    def _create_execute_provider(self):
        return GeminiAudioProvider(
            api_key_provider=lambda: self.options.get("gemini_api_key"),
            options=self.options,
        )

    def _create_sfx_execute_provider(self):
        return ElevenLabsSfxProvider(
            api_key_provider=lambda: self.options.get("elevenlabs_api_key"),
            options=self.options,
        )

    def verify_request(self, request, client_address):
        if client_address[0] != self.trusted_proxy_ip:
            LOG.warning(
                "Rejected audio library connection outside Supervisor ingress."
            )
            return False
        return super().verify_request(request, client_address)

    def process_request(self, request, client_address):
        if not self._request_slots.acquire(blocking=False):
            body = b'{"error":"Audio library is busy; retry this request."}'
            response = (
                b"HTTP/1.1 503 Service Unavailable\r\n"
                b"Content-Type: application/json; charset=utf-8\r\n"
                b"Content-Length: "
                + str(len(body)).encode("ascii")
                + b"\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n"
                + body
            )
            try:
                request.sendall(response)
            except OSError as error:
                LOG.debug(
                    "Busy ingress client disconnected before response (%s).",
                    type(error).__name__,
                )
            finally:
                request.close()
            LOG.warning(
                "Audio library ingress capacity exhausted; returned HTTP 503."
            )
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


class AudioLibraryManagementHandler(BaseHTTPRequestHandler):
    server_version = "BooMyersAudioLibrary/1"

    def handle_one_request(self):
        with self.server.special_event_lock.request_scope():
            return super().handle_one_request()

    def setup(self):
        self.request.settimeout(MANAGEMENT_SOCKET_TIMEOUT_SECONDS)
        super().setup()

    def log_message(self, format_string, *args):
        LOG.info("Audio library ingress method=%s", self.command)

    def _ingress_request_path(self):
        ingress_path = self.headers.get("X-Ingress-Path", "").rstrip("/")
        if not INGRESS_PATH_PATTERN.fullmatch(ingress_path + "/"):
            return None
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith(ingress_path):
            path = path[len(ingress_path):] or "/"
        if not path.startswith("/"):
            path = "/" + path
        return path

    def _headers(self, content_type, length):
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "media-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'self'",
        )
        self.send_header("X-Frame-Options", "SAMEORIGIN")

    def _send_bytes(self, status, content, content_type):
        self.send_response(status)
        self._headers(content_type, len(content))
        self.end_headers()
        self._write_response_body(content)

    def _send_download(self, content, content_type, filename):
        self.send_response(200)
        self._headers(content_type, len(content))
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{filename}"',
        )
        self.end_headers()
        self._write_response_body(content)

    def _write_response_body(self, content):
        try:
            self.wfile.write(content)
        except (
            BrokenPipeError,
            ConnectionAbortedError,
            ConnectionResetError,
            TimeoutError,
        ) as error:
            self.close_connection = True
            LOG.debug(
                "Client disconnected during response transfer (%s).",
                type(error).__name__,
            )

    def _send_json(self, status, value):
        content = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, content, "application/json; charset=utf-8")

    def _send_special_cookie_json(self, value, cookies):
        content = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self._headers("application/json; charset=utf-8", len(content))
        path = self.headers["X-Ingress-Path"].rstrip("/") + "/"
        secure = (
            "; Secure"
            if self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
            == "https"
            else ""
        )
        for name, token, lifetime in cookies:
            self.send_header(
                "Set-Cookie",
                f"{name}={token}; Path={path}; Max-Age={lifetime}; HttpOnly; SameSite=Strict{secure}",
            )
        self.end_headers()
        self._write_response_body(content)

    def _send_error(
        self,
        status,
        message,
        *,
        code=None,
        next_action=None,
        stage=None,
    ):
        lowered = f"{self._path()} {message}".casefold()
        if next_action is None:
            if status == 429:
                next_action = (
                    "Google AI Studio daily limits reset at 8:00 AM UK time / "
                    "midnight Pacific Time. Resume a saved production plan after "
                    "then; completed clips stay cached and reuse costs £0.00."
                )
            elif any(term in lowered for term in ("asset", "recording", "audio file")):
                next_action = (
                    "Open the Sound Archive, refresh the recording, and enable a "
                    "valid approved asset or choose a replacement."
                )
            elif status in {401, 403}:
                next_action = (
                    "Open BooMyers through the authenticated Home Assistant ingress "
                    "panel and check the matching add-on Configuration setting."
                )
            elif status == 404:
                next_action = (
                    "Refresh the page and select a recording or saved job that is "
                    "still available."
                )
            elif status == 409:
                next_action = (
                    "Refresh the page and review the saved state before trying again; "
                    "existing recordings and adventures are unchanged."
                )
            elif status == 507:
                next_action = (
                    "Free space in the add-on data storage or archive, then retry "
                    "only after checking the relevant report."
                )
            elif status >= 500:
                next_action = (
                    "Download the Support Report and check that the add-on is healthy. "
                    "Do not repeat a provider request if it may already have been sent."
                )
            else:
                next_action = (
                    "Check the selected values and correct the highlighted item "
                    "using the validation details shown here before retrying."
                )
        result = {"error": message, "next_action": next_action}
        if isinstance(code, str):
            result["code"] = code
        if isinstance(stage, str):
            result["stage"] = stage
        self._send_json(status, result)

    def _authorize(self):
        if len(self.path) > 2048:
            self._send_error(414, "Request path is too long.")
            return False
        if self._ingress_request_path() is None:
            self._send_error(403, "Use the authenticated Home Assistant ingress panel.")
            return False
        if not self.server.enabled:
            self._send_error(403, "Audio library management is disabled.")
            return False
        if self.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
            self._send_error(403, "Cross-site management requests are not allowed.")
            return False
        try:
            lock_state = self.server.special_event_lock.state()
        except special_event_lock.SpecialEventLockError as error:
            LOG.error(
                "Guest lock check failed stage=lock_state error_type=%s.",
                type(error).__name__,
            )
            self._send_error(
                503,
                "The private-call screen could not be checked safely.",
                code="guest_lock_unavailable",
                next_action="Keep the saved files unchanged and ask the owner to check the add-on.",
            )
            return False
        self._guest_lock_state = lock_state
        self._owner_authorized = False
        self._guest_locked = False
        owners = self.server.options.get("owner_ha_usernames", [])
        current_ha_username = self.headers.get("X-Remote-User-Name")
        owner_names = {
            name.strip().casefold()
            for name in owners
            if isinstance(name, str) and name.strip()
        } if isinstance(owners, list) else set()
        owner_by_name = bool(
            isinstance(current_ha_username, str)
            and current_ha_username.strip().casefold() in owner_names
        )
        self._owner_authorized = owner_by_name
        if lock_state["active"]:
            cookie = http.cookies.SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except http.cookies.CookieError:
                cookie = http.cookies.SimpleCookie()
            identity = self.headers.get("X-Remote-User-Id") or None
            token = cookie.get("boomyers_owner")
            owner_by_pin = self.server.special_owner_sessions.authorized(
                token.value if token else None, lock_state["lock_id"], identity
            )
            self._owner_authorized = bool(owner_by_name or owner_by_pin)
        special_events_path = self._path() in {
            "/api/boomyers/special-events",
            "/api/boomyers/special-events/activate",
            "/api/boomyers/special-events/deactivate",
            "/api/boomyers/christmas/start-direct",
        }
        if special_events_path and not lock_state["active"]:
            if not self._owner_authorized:
                self._send_error(
                    403,
                    "Only an owner can manage special events.",
                    code="owner_access_required",
                    next_action="Open BooMyers with an owner Home Assistant account.",
                )
                return False
        if lock_state["active"]:
            preview = cookie.get("boomyers_guest_preview")
            self._guest_locked = not self._owner_authorized or bool(
                preview and preview.value == "1"
            )
            if special_events_path and self._owner_authorized:
                self._send_error(
                    403,
                    "Special-event controls are unavailable during Guest Lockdown.",
                    code="guest_lockdown_active",
                    next_action="Turn off Guest Lockdown after the private call has ended.",
                )
                return False
            if self._guest_locked:
                path = self._path()
                guest_gets = {
                    "/", "/index.html", "/special-guest.js", "/special-guest.css",
                    "/special-call-emblem.png", "/favicon.ico",
                    "/api/boomyers/guest-state",
                    "/api/boomyers/guest-lock-state",
                    "/api/boomyers/ringtone.wav",
                }
                guest_posts = {
                    "/api/boomyers/guest-unlock",
                    "/api/boomyers/guest-answer",
                    "/api/boomyers/guest-decline",
                    "/api/boomyers/guest-action",
                    "/api/boomyers/guest-playback-event",
                }
                if self._owner_authorized:
                    guest_posts.add("/api/boomyers/guest-preview")
                guest_audio = re.fullmatch(
                    r"/api/boomyers/audio/([0-9a-f]{32})", path
                )
                if self.command == "GET" and guest_audio:
                    application = self.server.mobile_application
                    if (
                        application is not None
                        and application.guest_audio_token_allowed(
                            guest_audio.group(1),
                            lock_activated_at=lock_state.get("activated_at"),
                        )
                    ):
                        return True
                if (
                    self.command == "GET" and path in guest_gets
                    or self.command == "POST" and path in guest_posts
                ):
                    return True
                if self.command == "GET" and not path.startswith("/api/"):
                    self.send_response(303)
                    self._headers("text/plain; charset=utf-8", 0)
                    self.send_header(
                        "Location", self.headers["X-Ingress-Path"].rstrip("/") + "/"
                    )
                    self.end_headers()
                else:
                    self._send_error(
                        403,
                        "This page is unavailable while the call is private.",
                        code="guest_locked",
                        next_action="Keep this screen open, or ask the owner for help.",
                    )
                return False
        return True

    def _path(self):
        return self._ingress_request_path() or "/"

    def _json_body(self, maximum=MAX_JSON_BYTES):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Request size is invalid.") from None
        if length <= 0 or length > maximum:
            raise ValueError("Request body is empty or too large.")
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("Request body ended before its declared length.")
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Request body is not valid JSON.") from None
        if not isinstance(value, dict):
            raise ValueError("Request body must be an object.")
        return value

    def _expected_metadata_revision(self, value=None):
        if value is None:
            value = self.headers.get("If-Match", "").strip().strip('"')
        if type(value) is int and 1 <= value <= 1_000_000_000:
            return value
        if not isinstance(value, str) or not re.fullmatch(r"[1-9]\d{0,9}", value):
            raise ValueError("Reload the recording before saving concurrent edits.")
        return int(value)

    def _query(self):
        return urllib.parse.parse_qs(
            urllib.parse.urlsplit(self.path).query, keep_blank_values=True
        )

    def _deletion_usage_store(self):
        producer = getattr(self.server, "batch_producer", None)
        store = getattr(producer, "store", None)
        if (
            not callable(getattr(store, "asset_usage_counts", None))
            or not callable(getattr(store, "_locked", None))
        ):
            raise ValueError("Prepared-adventure audio usage could not be verified.")
        return store

    def _checked_deletion_usage_counts(self, store=None):
        store = store if store is not None else self._deletion_usage_store()
        usage_counts = store.asset_usage_counts()
        if not isinstance(usage_counts, dict):
            raise ValueError("Prepared-adventure audio usage could not be verified.")
        for asset_id, usage in usage_counts.items():
            if (
                not isinstance(asset_id, str)
                or not isinstance(usage, dict)
                or type(usage.get("usage_count", 0)) is not int
                or usage.get("usage_count", 0) < 0
                or not isinstance(usage.get("used_in_adventures", []), list)
                or any(
                    not isinstance(adventure_id, str)
                    for adventure_id in usage.get("used_in_adventures", [])
                )
            ):
                raise ValueError("Prepared-adventure audio usage could not be verified.")
        return usage_counts

    @staticmethod
    def _usage_for_asset(usage_counts, asset_id):
        usage = usage_counts.get(asset_id, {})
        adventure_ids = sorted(set(usage.get("used_in_adventures", [])))
        usage_count = usage.get("usage_count", 0)
        if usage_count and not adventure_ids:
            adventure_ids = ["an installed adventure"]
        return adventure_ids, usage_count

    @staticmethod
    def _delete_eligible_assets(assets, usage_counts):
        return [
            asset
            for asset in assets
            if asset.get("enabled") is False
            and not asset["id"].startswith("core_foley.")
            and not any(
                AudioLibraryManagementHandler._usage_for_asset(
                    usage_counts, asset["id"]
                )
            )
        ]

    def _filtered_assets(self):
        query = self._query()
        search = (query.get("q", [""])[0] or "").strip().casefold()
        if len(search) > MAX_SEARCH_LENGTH:
            raise ValueError("Search text is too long.")
        category = query.get("category", [""])[0]
        theme = query.get("theme", [""])[0]
        character = query.get("character", [""])[0]
        enabled_filter = query.get("enabled", [""])[0]
        status_filter = query.get("status", [""])[0]
        if enabled_filter not in {"", "true", "false"}:
            raise ValueError("Enabled-state filter is invalid.")
        if status_filter not in {"", "all", "enabled", "disabled", "needs_review"}:
            raise ValueError("Recording status filter is invalid.")
        if enabled_filter and status_filter not in {"", "all"}:
            raise ValueError("Choose only one recording status filter.")
        valid_themes = {
            item["id"] for item in self.server.library.available_themes()
        }
        valid_characters = {
            creative_resources.canonical_character_picker_id(item["id"])
            for item in creative_resources.character_picker_options(
                include_retired=True
            )
        }
        character_key = (
            creative_resources.canonical_character_picker_id(character)
            if character and character != "shared"
            else character
        )
        if theme and theme != "shared" and theme not in valid_themes:
            raise ValueError("Theme filter is invalid.")
        if (
            character_key
            and character_key != "shared"
            and character_key not in valid_characters
        ):
            raise ValueError("Character filter is invalid.")
        usage_counts = self.server.lyria_presets._usage_counts()
        results = []
        for asset in self.server.library.list_assets():
            approval_status = asset.get("technical_metadata", {}).get(
                "approval_status"
            )
            if status_filter == "needs_review" and approval_status != "needs_review":
                continue
            if status_filter == "enabled" and (
                asset["enabled"] is not True
                or approval_status == "needs_review"
            ):
                continue
            if status_filter == "disabled" and (
                asset["enabled"] is not False
                or approval_status == "needs_review"
            ):
                continue
            if enabled_filter and asset["enabled"] is not (enabled_filter == "true"):
                continue
            if category and asset["category"] != category:
                continue
            if theme == "shared" and asset["themes"]:
                continue
            if theme and theme != "shared" and theme not in asset["themes"]:
                continue
            if character == "shared" and asset["characters"]:
                continue
            if (
                character_key
                and character_key != "shared"
                and character_key not in {
                    creative_resources.canonical_character_picker_id(item)
                    for item in asset["characters"]
                }
            ):
                continue
            searchable = " ".join(
                [
                    asset["id"],
                    asset["display_name"],
                    asset["category"],
                    " ".join(asset["themes"]),
                    " ".join(asset["characters"]),
                    asset["description"],
                    asset["intended_use"],
                    " ".join(asset["prohibited_uses"]),
                    asset.get("phrase_slot", ""),
                    asset.get("theme_scope", ""),
                    asset.get("role", ""),
                    asset.get("character_id", ""),
                    asset.get("voice_id", ""),
                    asset.get("spoken_text", ""),
                ]
            ).casefold()
            if search and search not in searchable:
                continue
            results.append(self._recording_json(asset, usage_counts))
            if len(results) >= MAX_ASSET_COUNT:
                break
        return results

    def _recording_json(
        self, asset, usage_counts=None, *, include_file_health=False
    ):
        result = _jsonable_asset(asset)
        result["asset_id"] = asset["id"]
        usage = (usage_counts or {}).get(asset["id"], {})
        result["used_in_adventures"] = list(
            usage.get("used_in_adventures", [])
        )
        result["usage_count"] = usage.get("usage_count", 0)
        if include_file_health:
            result["recording_file_health"] = (
                self.server.library.recording_file_health(asset)
            )
        return result

    def _catalogue_export(self):
        usage_counts = self.server.lyria_presets._usage_counts()
        recordings = []
        for asset in sorted(
            self.server.library.list_assets(),
            key=lambda item: item["id"],
        ):
            technical = asset.get("technical_metadata", {})
            usage = usage_counts.get(asset["id"], {})
            recordings.append({
                "asset_id": asset["id"],
                "revision": asset["revision"],
                "title": asset["display_name"],
                "category": asset["category"],
                "theme_associations": list(asset.get("themes", [])),
                "character_associations": list(asset.get("characters", [])),
                "enabled": asset["enabled"],
                "validation_status": technical.get(
                    "validation_status",
                    asset.get("technical_validation_status", "unknown"),
                ),
                "usage_count": usage.get("usage_count", 0),
                "duration_seconds": technical.get("duration_seconds"),
                "default_gain_db": asset.get("default_gain_db"),
                "speech_overlap_behavior": asset.get(
                    "speech_overlap_behavior"
                ),
                "phrase_slot": asset.get("phrase_slot", ""),
                "theme_scope": asset.get("theme_scope", ""),
                "role": asset.get("role", ""),
                "character_id": asset.get("character_id", ""),
                "voice_id": asset.get("voice_id", ""),
                "tts_model": asset.get("tts_model", ""),
                "spoken_text": asset.get("spoken_text", ""),
                "performance_direction": asset.get(
                    "performance_direction", ""
                ),
                "alternative_group": asset.get("alternative_group", ""),
                "overrides_asset_ids": list(asset.get("overrides", [])),
            })
        catalogue = {
            "schema_version": 1,
            "naming_convention": {
                "built_in_procedural_foley": (
                    "core_foley.sfx.<snake_case_name>"
                ),
                "owner_supplied": (
                    "custom.<type>.<snake_case_name>"
                ),
                "custom_types": {
                    "sfx": "Sound effects, ambience, and Foley",
                    "music": "Music and musical transitions",
                    "speech": "Reusable speech recordings",
                },
                "display_names": "Title Case",
                "compatibility": (
                    "Existing built-in asset IDs, including legacy aliases, "
                    "are retained."
                ),
            },
            "recordings": recordings,
        }
        return (
            json.dumps(catalogue, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")

    def _options(self):
        library = self.server.library
        categories = sorted({asset["category"] for asset in library.list_assets()})
        characters = creative_resources.character_picker_options()
        return {
            "themes": library.selectable_themes(),
            "archive_themes": library.available_themes(),
            "characters": characters,
            "archive_characters": creative_resources.character_picker_options(
                include_retired=True
            ),
            "categories": categories,
        }

    def _mobile_application(self):
        application = self.server.mobile_application
        if application is None:
            self._send_error(
                503,
                "The prepared-adventure interface is unavailable because its game engine did not initialize.",
            )
            return None
        return application

    def _mobile_error(self, error, diagnostic_warning=None):
        body = {
            "error": str(error),
            "code": getattr(error, "code", "mobile_interface_failure"),
            "next_action": getattr(error, "next_action", None),
        }
        details = getattr(error, "details", None)
        if isinstance(details, dict):
            body["details"] = details
        if diagnostic_warning:
            body["diagnostic_warning"] = diagnostic_warning
        self._send_json(getattr(error, "status", 400), body)

    def _save_delivery_report(self, application, failure=None):
        try:
            application.record_report(failure=failure)
        except (OSError, RuntimeError, ValueError) as error:
            LOG.error(
                "Delivery diagnostic report save failed stage=dashboard_delivery "
                "error_type=%s.",
                type(error).__name__,
            )
            return False
        return True

    def _delivery_response(self, application, operation, *, persist_success=True):
        try:
            result = operation()
        except MobileInterfaceError as error:
            saved = self._save_delivery_report(application, error)
            warning = (
                None
                if saved
                else "Automatic diagnostics could not be saved; use Export Delivery Report."
            )
            return self._mobile_error(error, diagnostic_warning=warning)
        except (OSError, RuntimeError, ValueError) as error:
            self._save_delivery_report(application, error)
            raise
        if (
            isinstance(result, dict)
            and isinstance(result.get("state"), dict)
        ):
            result["state"]["owner_controls_available"] = (
                self._owner_authorized
                and not self._guest_lock_state["active"]
            )
        if persist_success and not self._save_delivery_report(application):
            result["diagnostic_warning"] = (
                "The delivery operation succeeded, but its automatic report "
                "could not be saved. Export a support report."
            )
        return self._send_json(200, result)

    def _read_prepared_uploads(self):
        content_type = self.headers.get("Content-Type", "")
        if (
            len(content_type) > 500
            or "\r" in content_type
            or "\n" in content_type
            or not content_type.lower().startswith("multipart/form-data;")
        ):
            raise MobileInterfaceError(
                "invalid_upload_form",
                "Choose one or more prepared adventure ZIP packages.",
                next_action="Use the operating-system file picker to select complete ZIP packages.",
            )
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise MobileInterfaceError(
                "invalid_upload_size",
                "The package upload size is invalid.",
                next_action="Select the package again and retry the import.",
            ) from None
        maximum = prepared_adventures.MAX_ARCHIVE_BYTES + MAX_FORM_BYTES_OVERHEAD
        if content_length <= 0 or content_length > maximum:
            raise MobileInterfaceError(
                "upload_too_large",
                "The combined prepared-package upload exceeds 512 MiB.",
                status=413,
                details={
                    "expected": f"at most {maximum} bytes including form data",
                    "actual": prepared_adventures._format_package_size(
                        content_length
                    ),
                },
                next_action="Import a smaller batch; package outcomes are processed independently.",
            )
        body = self.rfile.read(content_length)
        if len(body) != content_length:
            raise MobileInterfaceError(
                "incomplete_upload",
                "The package upload ended before its declared length.",
                status=400,
                next_action="Check the connection and select the package again.",
            )
        try:
            message = BytesParser(policy=email.policy.default).parsebytes(
                f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode(
                    "ascii"
                )
                + body
            )
        except (UnicodeEncodeError, ValueError):
            raise MobileInterfaceError(
                "invalid_upload_form",
                "The package upload form is invalid.",
                next_action="Select the ZIP packages again and retry.",
            ) from None
        if not message.is_multipart():
            raise MobileInterfaceError(
                "invalid_upload_form",
                "The package upload must be a multipart form.",
                next_action="Select the ZIP packages again and retry.",
            )
        uploads = []
        total_size = 0
        for part in message.iter_parts():
            if part.is_multipart():
                raise MobileInterfaceError(
                    "nested_upload_form",
                    "Nested package upload forms are not supported.",
                    next_action="Select ZIP files directly from the file picker.",
                )
            name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if name != "packages" or not filename:
                raise MobileInterfaceError(
                    "unexpected_upload_field",
                    "Only prepared ZIP packages may be uploaded here.",
                    next_action="Remove other fields and select only complete ZIP packages.",
                )
            if len(uploads) >= 8:
                raise MobileInterfaceError(
                    "too_many_packages",
                    "A single import can contain at most eight packages.",
                    status=413,
                    next_action="Import the remaining packages in a separate batch.",
                )
            if not filename.lower().endswith(".zip") or not payload:
                raise MobileInterfaceError(
                    "invalid_package_upload",
                    "Every selected file must be a non-empty ZIP package.",
                    next_action="Choose complete prepared adventure ZIP files.",
                )
            if len(payload) > prepared_adventures.MAX_ARCHIVE_BYTES:
                raise MobileInterfaceError(
                    "package_too_large",
                    "A prepared package exceeds the 512 MiB package limit.",
                    status=413,
                    details={
                        "expected": (
                            f"at most {prepared_adventures.MAX_ARCHIVE_BYTES} bytes"
                        ),
                        "actual": prepared_adventures._format_package_size(
                            len(payload)
                        ),
                    },
                    next_action="Select a package within the documented size limit.",
                )
            total_size += len(payload)
            if total_size > prepared_adventures.MAX_ARCHIVE_BYTES:
                raise MobileInterfaceError(
                    "batch_too_large",
                    "The combined package upload exceeds 512 MiB.",
                    status=413,
                    details={
                        "expected": (
                            f"at most {prepared_adventures.MAX_ARCHIVE_BYTES} bytes total"
                        ),
                        "actual": prepared_adventures._format_package_size(
                            total_size
                        ),
                    },
                    next_action="Import fewer packages in each batch.",
                )
            uploads.append((filename, payload))
        if not uploads:
            raise MobileInterfaceError(
                "no_packages_selected",
                "Select at least one prepared adventure ZIP.",
                next_action="Choose one or more complete packages.",
            )
        return uploads

    def _serve_mobile_audio(self, application, token):
        path = application.audio_for_token(token)
        if path is None:
            return self._send_error(
                404,
                "The local recording is no longer available to this adventure.",
            )
        try:
            resolved = path.resolve(strict=True)
            allowed_roots = [
                Path(self.server.engine.BASE_DIR).resolve(strict=True),
                Path(self.server.engine.MEDIA_DIR).resolve(strict=True),
            ]
            if not any(
                resolved.is_relative_to(root) for root in allowed_roots
            ):
                return self._send_error(404, "The local recording is unavailable.")
            size = resolved.stat().st_size
            if size <= 0 or size > prepared_adventures.MAX_MEMBER_BYTES:
                return self._send_error(404, "The local recording is unavailable.")
            range_header = self.headers.get("Range")
            start = 0
            end = size - 1
            status = 200
            if range_header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
                if not match or "," in range_header:
                    self.send_response(416)
                    self._headers("text/plain; charset=utf-8", 0)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                first, last = match.groups()
                if not first:
                    suffix = int(last) if last else 0
                    if suffix <= 0:
                        start = size
                    else:
                        start = max(0, size - suffix)
                else:
                    start = int(first)
                if last and first:
                    end = min(int(last), size - 1)
                if start >= size or end < start:
                    self.send_response(416)
                    self._headers("text/plain; charset=utf-8", 0)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                status = 206
            length = end - start + 1
            with resolved.open("rb") as audio_file:
                audio_file.seek(start)
                content = audio_file.read(length)
            if len(content) != length:
                return self._send_error(
                    503,
                    "The local recording changed during playback delivery.",
                )
        except (OSError, RuntimeError, ValueError):
            LOG.warning("Mobile recording delivery failed stage=local_audio.")
            return self._send_error(
                503,
                "The prepared local recording could not be served.",
            )
        self.send_response(status)
        self._headers("audio/wav", len(content))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition", 'inline; filename="transmission.wav"')
        if status == 206:
            self.send_header(
                "Content-Range", f"bytes {start}-{end}/{size}"
            )
        self.end_headers()
        self.wfile.write(content)

    def _serve_boomyers_get(self, path):
        if path == "/api/boomyers/guest-state":
            if not self._guest_lock_state["active"]:
                return self._send_error(
                    409,
                    "The private-call screen is not active.",
                    next_action="Refresh BooMyers to return to the usual screen.",
                )
            application = self.server.mobile_application
            call = (
                application.guest_call_state(
                    lock_activated_at=self._guest_lock_state.get("activated_at")
                )
                if application is not None
                else {"status": "waiting"}
            )
            return self._send_json(200, {
                "title": self._guest_lock_state["title"],
                "status": call.get("status", "waiting"),
                "preview": self._guest_locked and self._owner_authorized,
                "call": call,
                "next_action": call.get(
                    "next_action",
                    "Keep this screen open while you wait for the call.",
                ),
            })
        if path == "/api/boomyers/guest-lock-state":
            if not self._owner_authorized:
                return self._send_json(403, {
                    "error": "Only an owner can view these private-call settings.",
                    "next_action": "Add the exact Home Assistant login username shown here to the owner list, then reload BooMyers.",
                    "current_ha_username": (
                        self.headers.get("X-Remote-User-Name") or None
                    ),
                })
            return self._send_json(200, {
                "active": self._guest_lock_state["active"],
                "title": self._guest_lock_state["title"],
                "auto_unlock_at": self._guest_lock_state["auto_unlock_at"],
                "active_session_only": self._guest_lock_state["active_session_only"],
                "lock_id": self._guest_lock_state["lock_id"],
            })
        if path in {"/special-guest.js", "/special-guest.css"}:
            asset_path = Path(__file__).with_name(path[1:])
            content_type = (
                "text/javascript; charset=utf-8"
                if path.endswith(".js")
                else "text/css; charset=utf-8"
            )
            return self._send_bytes(200, asset_path.read_bytes(), content_type)
        if path == "/api/boomyers/mobile-notification-services":
            return self._send_json(
                200, supervisor_notifications.discover_mobile_services()
            )
        if path == "/api/boomyers/mobile-panel-info":
            return self._send_json(
                200, supervisor_notifications.discover_addon_ingress_base()
            )
        if path == "/api/boomyers/special-dispatch/adventures":
            if not self._owner_authorized:
                return self._send_error(
                    403,
                    "Only an owner can review special-call choices.",
                    code="owner_access_required",
                    next_action="Open BooMyers with an owner Home Assistant account.",
                )
            application = self._mobile_application()
            if application is None:
                return
            try:
                return self._send_json(
                    200, {"adventures": application.special_dispatch_adventures()}
                )
            except mobile_interface.MobileInterfaceError as error:
                return self._send_error(
                    error.status,
                    str(error),
                    code=error.code,
                    next_action=error.next_action,
                )
        if path == "/api/boomyers/special-events":
            if not self._owner_authorized:
                return self._send_error(
                    403,
                    "Only an owner can manage non-Christmas special events.",
                    code="owner_access_required",
                    next_action="Open BooMyers with an owner Home Assistant account.",
                )
            if self._guest_lock_state["active"]:
                return self._send_error(
                    403,
                    "Special-event controls are unavailable during Guest Lockdown.",
                    code="guest_lockdown_active",
                    next_action="Turn off Guest Lockdown after the private call has ended.",
                )
            application = self._mobile_application()
            if application is None:
                return
            try:
                return self._send_json(200, application.special_events())
            except mobile_interface.MobileInterfaceError as error:
                return self._send_error(
                    error.status,
                    str(error),
                    code=error.code,
                    next_action=error.next_action,
                )
        if path == "/api/boomyers/mobile-call-emblem.png":
            asset_path = Path(__file__).with_name("icon.png")
            try:
                content = asset_path.read_bytes()
            except OSError as error:
                LOG.warning(
                    "Mobile call emblem could not be read stage=local_asset error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "The call emblem could not be downloaded.",
                    next_action="Restore the add-on image file and try the download again.",
                )
            return self._send_download(
                content, "image/png", "boomyers-emblem.png"
            )
        if path == "/api/boomyers/special-ring-test/report":
            report = Path(
                getattr(self.server.engine, "BASE_DIR", self.server.library.root.parent)
            ) / "test-results" / "special-mobile-dispatch" / "latest.txt"
            try:
                content = report.read_bytes()
            except OSError:
                return self._send_error(
                    404,
                    "The ring-test report is not available.",
                    next_action="Run a ring test first, then download its report.",
                )
            return self._send_download(
                content, "text/plain; charset=utf-8", "boomyers-special-ring-test.txt"
            )
        if path == "/special-call-emblem.png":
            asset_path = Path(__file__).with_name("icon.png")
            return self._send_bytes(200, asset_path.read_bytes(), "image/png")
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            return
        if path in {"/", "/index.html"}:
            asset_path = Path(__file__).with_name(
                "special-guest.html" if self._guest_locked else "boomyers.html"
            )
            return self._send_bytes(
                200, asset_path.read_bytes(), "text/html; charset=utf-8"
            )
        if path == "/boomyers.css":
            asset_path = Path(__file__).with_name("boomyers.css")
            return self._send_bytes(
                200, asset_path.read_bytes(), "text/css; charset=utf-8"
            )
        if path == "/boomyers.js":
            asset_path = Path(__file__).with_name("boomyers.js")
            return self._send_bytes(
                200, asset_path.read_bytes(), "text/javascript; charset=utf-8"
            )
        if path in {"/sound-archive", "/sound-archive/"}:
            asset_path = Path(__file__).with_name("audio_library.html")
            return self._send_bytes(
                200, asset_path.read_bytes(), "text/html; charset=utf-8"
            )
        if path == "/audio_library.js":
            asset_path = Path(__file__).with_name("audio_library.js")
            return self._send_bytes(
                200, asset_path.read_bytes(), "text/javascript; charset=utf-8"
            )
        if path == "/api/boomyers/state":
            application = self._mobile_application()
            if application is None:
                return
            try:
                state = application.state()
                state["current_ha_username"] = (
                    self.headers.get("X-Remote-User-Name") or None
                )
                state["owner_controls_available"] = (
                    self._owner_authorized
                    and not self._guest_lock_state["active"]
                )
                return self._send_json(200, state)
            except (OSError, RuntimeError, ValueError) as error:
                LOG.error(
                    "Mobile state read failed stage=registry error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "Prepared adventure state could not be read safely.",
                )
        if path == "/api/boomyers/ringtone.wav":
            try:
                content = prepared_fixture.rotary_twin_bell_wav()
                with wave.open(io.BytesIO(content), "rb") as wav_file:
                    if (
                        wav_file.getnchannels() != 1
                        or wav_file.getsampwidth() != 2
                        or wav_file.getframerate() != 8000
                        or wav_file.getcomptype() != "NONE"
                        or wav_file.getnframes() != 24000
                    ):
                        raise ValueError("The synthesized ringtone failed WAV validation.")
            except (ArithmeticError, OSError, ValueError, wave.Error) as error:
                LOG.warning(
                    "Local ringtone synthesis failed stage=render error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503, "The local telephone ringtone could not be synthesized."
                )
            return self._send_bytes(200, content, "audio/wav")
        if path == "/api/boomyers/mobile-ringtone.wav":
            report_path = (
                Path(
                    getattr(
                        self.server.engine,
                        "BASE_DIR",
                        self.server.library.root.parent,
                    )
                )
                / "test-results" / "mobile-ringtone" / "latest.txt"
            )
            timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            try:
                content = self.server.library.mobile_ringtone_wav()
            except (AudioLibraryError, OSError, ValueError) as error:
                LOG.warning(
                    "Mobile ringtone preparation failed stage=local_audio error_type=%s.",
                    type(error).__name__,
                )
                report_saved = False
                try:
                    prepared_adventures._write_atomic(
                        report_path,
                        (
                            "Mobile ringtone preparation: failed\n"
                            f"Time (UTC): {timestamp}\n"
                            "Stage: local recording validation\n"
                            "Expected: enabled, approved, complete twin-bell audio\n"
                            f"Actual: {str(error) if isinstance(error, AudioLibraryError) else 'local processing error'}\n"
                            f"Failure type: {type(error).__name__}\n"
                            "What to do next: Check that the twin-bell recording "
                            "in the Sound Archive is enabled and approved, or replace "
                            "a damaged recording, then try again.\n"
                        ).encode("utf-8"),
                    )
                    report_saved = True
                except OSError as report_error:
                    LOG.error(
                        "Mobile ringtone report could not be saved error_type=%s.",
                        type(report_error).__name__,
                    )
                return self._send_error(
                    503,
                    (
                        "The mobile ringtone could not be prepared."
                        if report_saved
                        else "The mobile ringtone and its local report could not be prepared."
                    ),
                    code="mobile_ringtone_unavailable",
                    next_action=(
                        "Check the twin-bell recording in the Sound Archive is enabled "
                        "and approved, or replace a damaged recording, then try again."
                    ),
                    stage="local_audio",
                )
            try:
                prepared_adventures._write_atomic(
                    report_path,
                    (
                        "Mobile ringtone preparation: successful\n"
                        f"Time (UTC): {timestamp}\n"
                        "Stage: WAV rendering and validation\n"
                        "Source: enabled, approved local twin-bell recording\n"
                        "What to do next: Copy the downloaded file to the phone "
                        "and choose it in Android notification settings.\n"
                    ).encode("utf-8"),
                )
            except OSError as error:
                LOG.error(
                    "Mobile ringtone report could not be saved error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "The ringtone was prepared, but its local report could not be saved.",
                    code="mobile_ringtone_report_unavailable",
                    next_action="Check the add-on's storage and try the download again.",
                )
            return self._send_download(
                content, "audio/wav", "boomyers-mobile-ringtone.wav"
            )
        if path == "/api/boomyers/mobile-ringtone/report":
            report_path = (
                Path(
                    getattr(
                        self.server.engine,
                        "BASE_DIR",
                        self.server.library.root.parent,
                    )
                )
                / "test-results" / "mobile-ringtone" / "latest.txt"
            )
            try:
                report = report_path.read_bytes()
            except FileNotFoundError:
                return self._send_error(
                    404,
                    "There is no ringtone report yet.",
                    next_action="Try Download Mobile Ringtone first.",
                )
            except OSError:
                return self._send_error(
                    503,
                    "The ringtone report could not be read.",
                    next_action="Check the add-on's storage and try again.",
                )
            return self._send_download(
                report, "text/plain; charset=utf-8", "boomyers-ringtone-report.txt"
            )
        if path == "/api/boomyers/christmas/readiness":
            application = self._mobile_application()
            if application is None:
                return
            query = urllib.parse.parse_qs(
                urllib.parse.urlsplit(self.path).query, keep_blank_values=True
            )
            adventure_id = query.get("adventure_id", [""])[0] or None
            transport = query.get("transport", ["home_assistant"])[0]
            revision_text = query.get("revision", [""])[0]
            revision = None
            if revision_text:
                if not re.fullmatch(r"[1-9]\d{0,5}", revision_text):
                    return self._send_error(400, "The special revision is invalid.")
                revision = int(revision_text)
            try:
                return self._send_json(
                    200,
                    {
                        "readiness": application.christmas_readiness(
                            adventure_id, revision, transport
                        )
                    },
                )
            except mobile_interface.MobileInterfaceError as error:
                return self._send_error(
                    error.status,
                    str(error),
                    code=error.code,
                    next_action=error.next_action,
                )
            except (OSError, RuntimeError, ValueError) as error:
                LOG.error(
                    "Christmas readiness read failed stage=revision_integrity "
                    "error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "Christmas readiness could not be verified safely.",
                )
        if path == "/api/boomyers/library":
            application = self._mobile_application()
            if application is None:
                return
            query = urllib.parse.parse_qs(
                urllib.parse.urlsplit(self.path).query, keep_blank_values=True
            )
            filters = {
                name: (query.get(name, [""])[0] or "")
                for name in ("q", "status", "theme", "difficulty", "length")
            }
            try:
                return self._send_json(200, application.catalog(filters))
            except MobileInterfaceError as error:
                return self._mobile_error(error)
            except (OSError, RuntimeError, ValueError) as error:
                LOG.error(
                    "Prepared library read failed stage=registry error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "The prepared library could not be read safely.",
                )
        if path == "/api/boomyers/support-report":
            application = self._mobile_application()
            if application is None:
                return
            try:
                _, report = application.record_report()
            except (OSError, RuntimeError, ValueError) as error:
                LOG.error(
                    "Support report export failed error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    500,
                    "The support report could not be saved.",
                )
            content = report.encode("utf-8")
            return self._send_download(
                content,
                "text/plain; charset=utf-8",
                "boomyers-support-report.txt",
            )
        if path == "/api/boomyers/import/report":
            application = self._mobile_application()
            if application is None:
                return
            report_path = (
                Path(application.engine.BASE_DIR)
                / "prepared-adventure-support-report.txt"
            )
            try:
                content = report_path.read_bytes()
            except FileNotFoundError:
                return self._send_error(
                    404,
                    "No package import report is available yet.",
                )
            except OSError:
                return self._send_error(
                    500,
                    "The package import report could not be read.",
                )
            return self._send_download(
                content,
                "text/plain; charset=utf-8",
                "prepared-adventure-support-report.txt",
            )
        fixture_match = re.fullmatch(r"/api/boomyers/fixture\.zip", path)
        if fixture_match:
            self._mobile_application()
            if self.server.mobile_application is None:
                return
            try:
                if __package__:
                    from .prepared_fixture import build_fixture_package
                else:
                    from prepared_fixture import build_fixture_package
                with tempfile.TemporaryDirectory(
                    prefix="boomyers-fixture-"
                ) as temporary_directory:
                    fixture_path = Path(temporary_directory) / "fixture.zip"
                    build_fixture_package(fixture_path)
                    content = fixture_path.read_bytes()
            except (ImportError, OSError, RuntimeError, ValueError) as error:
                LOG.error(
                    "Technical fixture export failed stage=package_generation "
                    "error_type=%s.",
                    type(error).__name__,
                )
                return self._send_json(
                    500,
                    {
                        "error": (
                            "The deterministic test package could not be prepared "
                            "by the installed add-on."
                        ),
                        "code": "fixture_export_failed",
                        "next_action": (
                            "No package was downloaded. Export the support report "
                            "and retry after the add-on is updated."
                        ),
                    },
                )
            return self._send_download(
                content,
                "application/zip",
                "BooMyers-Prepared-Test-Fixture.zip",
            )
        adventure_match = re.fullmatch(
            r"/api/boomyers/adventures/([a-z0-9][a-z0-9_-]{1,63})",
            path,
        )
        if adventure_match:
            application = self._mobile_application()
            if application is None:
                return
            adventure = application.adventure(adventure_match.group(1))
            if adventure is None:
                return self._send_error(
                    404,
                    "That adventure is not available in the ordinary library.",
                )
            return self._send_json(200, adventure)
        cover_match = re.fullmatch(
            r"/api/boomyers/adventures/([a-z0-9][a-z0-9_-]{1,63})/cover",
            path,
        )
        if cover_match:
            application = self._mobile_application()
            if application is None:
                return
            query = urllib.parse.parse_qs(
                urllib.parse.urlsplit(self.path).query, keep_blank_values=True
            )
            revision_text = query.get("revision", [""])[0]
            revision = None
            if revision_text:
                if not re.fullmatch(r"[1-9]\d{0,5}", revision_text):
                    return self._send_error(400, "The artwork revision is invalid.")
                revision = int(revision_text)
            cover = application.cover(cover_match.group(1), revision)
            if cover is None:
                return self._send_error(404, "No published adventure artwork is available.")
            return self._send_bytes(200, cover[0], cover[1])
        audio_match = re.fullmatch(r"/api/boomyers/audio/([0-9a-f]{32})", path)
        if audio_match:
            application = self._mobile_application()
            if application is None:
                return
            return self._serve_mobile_audio(application, audio_match.group(1))
        return False

    def _serve_boomyers_post(self, path):
        if not path.startswith("/api/boomyers/"):
            return False
        if self.headers.get("X-BooMyers-Request") != "same-origin":
            return self._send_error(
                403,
                "A same-origin BooMyers action header is required.",
            )
        if path == "/api/boomyers/guest-unlock":
            if not self._guest_lock_state["active"]:
                return self._send_error(
                    409,
                    "The private-call screen is not active.",
                    next_action="Refresh BooMyers to return to the usual screen.",
                )
            try:
                body = self._json_body(maximum=1024)
            except ValueError:
                return self._send_error(
                    400,
                    "The unlock request could not be read.",
                    next_action="Close this window and try again.",
                )
            if set(body) != {"pin"}:
                return self._send_error(
                    400,
                    "The unlock request could not be read.",
                    next_action="Close this window and try again.",
                )
            token, error = self.server.special_owner_sessions.grant(
                self.server.options.get("guest_lock_owner_pin", ""),
                body["pin"],
                self._guest_lock_state["lock_id"],
                self.headers.get("X-Remote-User-Id") or None,
            )
            if token is None:
                return self._send_error(
                    429 if error == "rate_limited" else 403,
                    "The owner unlock could not be accepted.",
                    code=error,
                    next_action=(
                        "Wait five minutes before trying again, or use an owner account."
                        if error == "rate_limited"
                        else "Wait for an owner session to expire, or use an owner account."
                        if error == "session_limit"
                        else "Check the owner PIN, or use an owner account."
                    ),
                )
            return self._send_special_cookie_json(
                {"message": "Owner access is ready.", "next_action": "The usual screen will reopen."},
                [
                    ("boomyers_owner", token, 3600),
                    ("boomyers_guest_preview", "", 0),
                ],
            )
        if path == "/api/boomyers/guest-lock":
            if not self._owner_authorized:
                return self._send_error(
                    403,
                    "Only an owner can change the private-call screen.",
                    next_action="Open BooMyers with an owner account.",
                )
            try:
                body = self._json_body(maximum=2048)
                if not isinstance(body, dict):
                    raise ValueError("The private-call choice is invalid.")
                if body.get("enabled") is True:
                    if set(body) - {"enabled", "title", "auto_unlock_at", "active_session_only"}:
                        raise ValueError("Unsupported private-call setting.")
                    title = body.get("title")
                    if not isinstance(title, str) or not title.strip():
                        title = "BooMyers Manor Exchange"
                    lock_state = self.server.special_event_lock.activate(
                        title,
                        auto_unlock_at=body.get("auto_unlock_at"),
                        active_session_only=body.get("active_session_only", False),
                    )
                elif body.get("enabled") is False:
                    if set(body) != {"enabled", "lock_id"}:
                        raise ValueError("Unsupported private-call setting.")
                    lock_state = self.server.special_event_lock.clear(body["lock_id"])
                else:
                    raise ValueError("The private-call choice is invalid.")
            except (ValueError, special_event_lock.SpecialEventLockError) as error:
                return self._send_error(
                    409,
                    str(error) or "The private-call setting could not be changed.",
                    next_action="Refresh the Control Room and try again.",
                )
            return self._send_json(200, {
                "active": lock_state["active"],
                "title": lock_state["title"],
                "auto_unlock_at": lock_state["auto_unlock_at"],
                "active_session_only": lock_state["active_session_only"],
                "lock_id": lock_state["lock_id"],
            })
        if path == "/api/boomyers/guest-preview":
            if not self._guest_lock_state["active"] or not self._owner_authorized:
                return self._send_error(
                    403,
                    "Only an owner can change the private-screen preview.",
                    next_action="Open BooMyers with an owner account.",
                )
            try:
                body = self._json_body(maximum=1024)
            except ValueError:
                body = {}
            if set(body) != {"enabled"} or type(body.get("enabled")) is not bool:
                return self._send_error(
                    400,
                    "The private-screen preview choice is invalid.",
                    next_action="Refresh and choose the preview again.",
                )
            return self._send_special_cookie_json(
                {"message": "The private-screen preview was changed.", "next_action": "The screen will refresh."},
                [("boomyers_guest_preview", "1" if body["enabled"] else "", 3600 if body["enabled"] else 0)],
            )
        if path in {
            "/api/boomyers/guest-answer",
            "/api/boomyers/guest-decline",
            "/api/boomyers/guest-action",
            "/api/boomyers/guest-playback-event",
        }:
            if not self._guest_lock_state["active"]:
                return self._send_error(
                    409,
                    "The private-call screen is not active.",
                    next_action="Refresh BooMyers to return to the usual screen.",
                )
            application = self._mobile_application()
            if application is None:
                return self._send_error(
                    503,
                    "The private call is not available.",
                    next_action="Keep the screen open and ask the owner to check the add-on.",
                )
            try:
                body = self._json_body(maximum=1024)
                if path == "/api/boomyers/guest-decline":
                    result = application.guest_decline_call(body)
                    safe = {
                        "status": result["status"],
                        "message": result["message"],
                        "next_action": result["next_action"],
                    }
                elif path == "/api/boomyers/guest-answer":
                    result = application.guest_answer_call(body)
                    safe = {
                        "status": result["status"],
                        "message": result.get("message"),
                        "audio_url": result.get("audio_url"),
                        "next_action": result.get("next_action"),
                    }
                elif path == "/api/boomyers/guest-action":
                    safe = application.guest_call_action(body)
                else:
                    if (
                        not isinstance(body, dict)
                        or set(body) != {"token", "event"}
                    ):
                        raise mobile_interface.MobileInterfaceError(
                            "guest_playback_event_invalid",
                            "The call playback status is invalid.",
                            status=400,
                            next_action="Refresh the private call screen and try again.",
                        )
                    result = application.record_playback_event(
                        body["token"], body["event"]
                    )
                    safe = {
                        "status": result.get("status"),
                        "chained_handoff": result.get("chained_handoff") is True,
                        "audio_url": result.get("audio_url"),
                    }
                return self._send_json(200, safe)
            except mobile_interface.MobileInterfaceError as error:
                return self._send_error(
                    error.status,
                    str(error),
                    code=error.code,
                    next_action=error.next_action,
                )
            except (OSError, RuntimeError, ValueError) as error:
                LOG.warning(
                    "Private call action failed stage=guest_player error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "The private call action could not be completed.",
                    next_action="Keep the saved call unchanged and ask the owner to check the local report.",
                )
        if path == "/api/boomyers/special-dispatch" and not self._owner_authorized:
            return self._send_error(
                403,
                "Only an owner can send a special call.",
                code="owner_access_required",
                next_action="Open BooMyers with an owner Home Assistant account.",
            )
        application = self._mobile_application()
        if application is None:
            return
        try:
            if path in {
                "/api/boomyers/special-events/activate",
                "/api/boomyers/special-events/deactivate",
            }:
                if not self._owner_authorized:
                    return self._send_error(
                        403,
                        "Only an owner can manage non-Christmas special events.",
                        code="owner_access_required",
                        next_action="Open BooMyers with an owner Home Assistant account.",
                    )
                if self._guest_lock_state["active"]:
                    return self._send_error(
                        403,
                        "Special-event controls are unavailable during Guest Lockdown.",
                        code="guest_lockdown_active",
                        next_action="Turn off Guest Lockdown after the private call has ended.",
                    )
                body = self._json_body(maximum=1024)
                if path.endswith("/activate"):
                    return self._send_json(
                        200,
                        application.activate_special_event(body),
                    )
                return self._send_json(
                    200,
                    application.deactivate_special_event(body),
                )
            if path == "/api/boomyers/special-dispatch":
                body = self._json_body()
                if not self._owner_authorized:
                    return self._send_error(
                        403,
                        "Only an owner can send a special call.",
                        code="owner_access_required",
                        next_action="Open BooMyers with an owner Home Assistant account.",
                    )
                if not isinstance(body, dict):
                    return self._send_error(
                        400,
                        "The special-call request is invalid.",
                        next_action="Refresh the Control Room and choose the call again.",
                    )

                def dispatch_special_call():
                    live_mode = body.get("mode") == "live_special"
                    if not live_mode and any(
                        key in body
                        for key in ("guest_lock", "guest_lock_title", "auto_unlock_at")
                    ):
                        raise mobile_interface.MobileInterfaceError(
                            "invalid_guest_lock_choice",
                            "Guest Lockdown settings apply only to a live special call.",
                            status=400,
                            next_action="Remove the Guest Lockdown choices or select a live special call.",
                        )
                    lock_requested = body.get("guest_lock", live_mode)
                    if lock_requested is not False and lock_requested is not True:
                        raise mobile_interface.MobileInterfaceError(
                            "invalid_guest_lock_choice",
                            "The Guest Lockdown choice is invalid.",
                            status=400,
                            next_action="Choose whether to use Guest Lockdown and try again.",
                        )
                    dispatch_body = {
                        key: value
                        for key, value in body.items()
                        if key not in {
                            "guest_lock", "guest_lock_title", "auto_unlock_at"
                        }
                    }
                    new_lock_id = None
                    try:
                        if live_mode and lock_requested:
                            lock_state = self.server.special_event_lock.state()
                            if not lock_state["active"]:
                                current = application.engine.load_state()
                                if (
                                    isinstance(current, dict)
                                    and current.get("terminal_outcome")
                                    not in {"success", "failure"}
                                ):
                                    raise mobile_interface.MobileInterfaceError(
                                        "active_adventure_conflict",
                                        "Another call is active or paused.",
                                        status=409,
                                        next_action="Resume or deliberately end the existing call before dispatching a special call.",
                                    )
                                lock_state = self.server.special_event_lock.activate(
                                    (
                                        body["guest_lock_title"].strip()
                                        if isinstance(body.get("guest_lock_title"), str)
                                        and body["guest_lock_title"].strip()
                                        else "BooMyers Manor Exchange"
                                    ),
                                    auto_unlock_at=body.get("auto_unlock_at"),
                                )
                                new_lock_id = lock_state["lock_id"]
                        return application.dispatch_special_ring_test(
                            dispatch_body
                        )
                    except special_event_lock.SpecialEventLockError as error:
                        raise mobile_interface.MobileInterfaceError(
                            "guest_lock_activation_failed",
                            "Guest Lockdown could not be saved safely.",
                            status=503,
                            next_action="No new call was sent. Check the private-call settings before trying again.",
                        ) from error
                    except (
                        mobile_interface.MobileInterfaceError,
                        OSError,
                        RuntimeError,
                        ValueError,
                    ) as error:
                        if new_lock_id:
                            attempts = (
                                application.delivery_journal.all_attempts()
                                if application.delivery_journal
                                else []
                            )
                            staged = any(
                                item.get("request_id")
                                == dispatch_body.get("action_id")
                                and item.get("status")
                                in {
                                    "visual_pending",
                                    "answer_claimed",
                                    "answered",
                                    "playback_started",
                                }
                                for item in attempts
                            )
                            if not staged:
                                try:
                                    self.server.special_event_lock.clear(
                                        new_lock_id
                                    )
                                except special_event_lock.SpecialEventLockError as clear_error:
                                    if isinstance(
                                        error, mobile_interface.MobileInterfaceError
                                    ):
                                        error.next_action += (
                                            " Guest Lockdown could not be rolled back; "
                                            "ask the owner to unlock it."
                                        )
                                    else:
                                        raise mobile_interface.MobileInterfaceError(
                                            "guest_lock_rollback_failed",
                                            "The special call failed and Guest Lockdown could not be cleared.",
                                            status=503,
                                            next_action="Ask the owner to open BooMyers and turn Guest Lockdown off.",
                                        ) from clear_error
                        raise

                return self._delivery_response(application, dispatch_special_call)
            if path == "/api/boomyers/actions":
                body = self._json_body()
                return self._send_json(200, application.act(body))
            if path == "/api/boomyers/deliveries":
                body = self._json_body()
                if body.get("destination") == "home_assistant":
                    return self._delivery_response(
                        application,
                        lambda: application.reserve_visual_delivery(body),
                    )
                return self._delivery_response(
                    application,
                    lambda: application.initiate_telephone_delivery(body),
                )
            if path == "/api/boomyers/silent-test":
                body = self._json_body()
                return self._send_json(
                    200,
                    application.set_silent_test_mode(body),
                )
            if path == "/api/boomyers/christmas/publish":
                body = self._json_body()
                return self._send_json(
                    200,
                    application.publish_christmas_special(body),
                )
            if path == "/api/boomyers/christmas/start-direct":
                body = self._json_body()
                result = application.start_published_christmas_direct(body)
                if isinstance(result.get("state"), dict):
                    result["state"]["owner_controls_available"] = (
                        self._owner_authorized
                        and not self._guest_lock_state["active"]
                    )
                return self._send_json(200, result)
            if path == "/api/boomyers/christmas/rehearse":
                body = self._json_body()
                return self._send_json(
                    200,
                    application.start_private_christmas_rehearsal(body),
                )
            if path == "/api/boomyers/christmas/soundcheck":
                body = self._json_body()
                return self._send_json(
                    200,
                    application.start_christmas_soundcheck(body),
                )
            if path == "/api/boomyers/christmas/arm":
                body = self._json_body()
                return self._send_json(
                    200,
                    application.arm_christmas(body),
                )
            if path == "/api/boomyers/christmas/disarm":
                body = self._json_body()
                return self._send_json(
                    200,
                    application.disarm_christmas(body),
                )
            if path == "/api/boomyers/deliveries/answer":
                body = self._json_body()
                return self._delivery_response(
                    application,
                    lambda: application.answer_visual_delivery(body),
                )
            if path == "/api/boomyers/deliveries/decline":
                body = self._json_body()
                return self._delivery_response(
                    application,
                    lambda: application.decline_visual_delivery(body),
                )
            if path == "/api/boomyers/notifications/open":
                body = self._json_body()
                return self._delivery_response(
                    application,
                    lambda: application.open_incoming_notification(body),
                    persist_success=False,
                )
            if path == "/api/boomyers/deliveries/status":
                body = self._json_body()
                return self._delivery_response(
                    application,
                    lambda: application.delivery_status(body),
                    persist_success=False,
                )
            if path == "/api/boomyers/deliveries/cancel":
                body = self._json_body()
                return self._delivery_response(
                    application,
                    lambda: application.cancel_telephone_delivery(body),
                )
            if path == "/api/boomyers/test-dial":
                body = self._json_body()
                return self._send_json(200, application.direct_dial(body))
            if path == "/api/boomyers/import":
                uploads = self._read_prepared_uploads()
                return self._send_json(200, application.import_packages(uploads))
            if path == "/api/boomyers/library/delete":
                body = self._json_body()
                return self._send_json(
                    200,
                    application.delete_adventure(body),
                )
            if path == "/api/prepared-adventures/history/remove":
                body = self._json_body()
                return self._send_json(
                    200,
                    application.remove_history_entry(body),
                )
            if path == "/api/boomyers/playback-event":
                body = self._json_body()
                result = application.record_playback_event(
                    body.get("token"), body.get("event")
                )
                return self._send_json(200, result)
            played_match = re.fullmatch(
                r"/api/boomyers/adventures/([a-z0-9][a-z0-9_-]{1,63})/played",
                path,
            )
            if played_match:
                body = self._json_body()
                return self._send_json(
                    200,
                    application.set_played_status(
                        played_match.group(1), body
                    ),
                )
            return self._send_error(404, "Not found.")
        except MobileInterfaceError as error:
            return self._mobile_error(error)
        except prepared_adventures.PreparedAdventureError as error:
            LOG.warning(
                "Mobile prepared operation failed code=%s stage=%s.",
                error.code,
                error.stage,
            )
            return self._send_json(error.status if hasattr(error, "status") else 409, {
                "error": "The prepared adventure operation could not be completed.",
                "code": prepared_adventures._report_value(error.code),
                "field": prepared_adventures._report_field(error.field),
                "next_action": prepared_adventures._report_value(error.next_action),
            })
        except (OSError, RuntimeError, ValueError) as error:
            LOG.error(
                "Mobile operation failed stage=local_processing error_type=%s.",
                type(error).__name__,
            )
            return self._send_error(
                503,
                "The local operation could not be completed. Existing content and gameplay state were preserved.",
            )

    def _speech_metadata(self, body):
        text = self.server.engine.clean_spoken(body.get("text", ""))
        if not text or len(text) > 800:
            raise ValueError("Enter reusable Operator wording of up to 800 characters.")
        speech_key = body.get("speech_key")
        if speech_key not in REUSABLE_SPEECH_KEYS:
            raise ValueError("Choose a supported reusable Operator message.")
        display_name = str(body.get("display_name", "")).strip()
        if not display_name or len(display_name) > 120:
            raise ValueError("A display name of up to 120 characters is required.")
        if body.get("confirm_paid_synthesis") is not True:
            raise ValueError("Explicit confirmation is required before paid TTS preparation.")
        existing = self.server.library.find_reusable_speech(
            text, voice=self.server.engine.OPERATOR_VOICE
        )
        if existing:
            return existing
        api_key = self.server.engine.get_api_key()
        pcm = self.server.engine.gemini_tts_pcm24k(
            text,
            self.server.engine.OPERATOR_VOICE,
            self.server.engine.OPERATOR_STYLE,
            api_key,
            max_attempts=4,
        )
        if not pcm or len(pcm) % 2:
            raise AudioLibraryError("The Operator voice did not produce valid speech audio.")
        audio_stream = __import__("io").BytesIO()
        with wave.open(audio_stream, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(24000)
            wav_file.writeframes(pcm)
        content = audio_stream.getvalue()
        metadata = {
            "display_name": display_name,
            "category": "reusable_speech",
            "themes": [],
            "characters": [],
            "description": "Reusable spoken message in The Operator's exclusive Kore voice.",
            "intended_use": f"Use only for the {speech_key.replace('_', ' ')} message when wording matches.",
            "speech_overlap_behavior": "never_overlap_dialogue",
            "default_gain_db": -3.0,
            "loop_suitable": False,
            "source": "Gemini TTS, prepared only by an explicit owner action",
            "attribution": "Generated using the configured Gemini TTS model.",
            "licence": "Owner-managed generated recording; review applicable provider terms.",
            "owner_supplied": False,
            "speech_key": speech_key,
            "speech_text_sha256": reusable_speech_text_sha256(text),
            "speech_text": text,
            "speech_voice": self.server.engine.OPERATOR_VOICE,
        }
        asset_id = _asset_identifier(
            self.server.library, display_name, "operator_speech", []
        )
        return self.server.library.add_recording(
            asset_id, content, f"{asset_id}.wav", metadata
        )

    def do_GET(self):
        if not self._authorize():
            return
        path = self._path()
        if self._serve_boomyers_get(path) is not False:
            return
        if path == "/api/options":
            return self._send_json(200, self._options())
        if path in {
            "/api/prepared-adventures/history-ledger",
            "/api/prepared-adventures/showrunner-brief",
        }:
            application = self._mobile_application()
            if application is None:
                return
            try:
                result = (
                    application.history_ledger()
                    if path.endswith("/history-ledger")
                    else application.showrunner_brief()
                )
            except prepared_adventures.PreparedAdventureError as error:
                LOG.error(
                    "History ledger request failed code=%s stage=%s.",
                    error.code,
                    error.stage,
                )
                return self._send_error(
                    503,
                    "The local spoiler-safe history could not be verified.",
                    code=error.code,
                    next_action=error.next_action,
                    stage=error.stage,
                )
            except (OSError, RuntimeError, ValueError) as error:
                LOG.error(
                    "History ledger request failed stage=history_ledger error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "The local spoiler-safe history could not be loaded.",
                    code="history_ledger_unavailable",
                    next_action="Preserve the ledger and support report, then retry after local storage is healthy.",
                    stage="history_ledger",
                )
            return self._send_json(200, result)
        if path == "/api/prepared-adventures/history-export.json":
            application = self._mobile_application()
            if application is None:
                return
            try:
                history = application.puzzle_history_export()
                content = json.dumps(
                    history,
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8")
            except prepared_adventures.PreparedAdventureError as error:
                LOG.error(
                    "Puzzle history export failed code=%s stage=%s.",
                    error.code,
                    error.stage,
                )
                return self._send_error(
                    503,
                    "Spoiler-free puzzle history could not be verified.",
                    code=error.code,
                    next_action=error.next_action,
                    stage=error.stage,
                )
            except (OSError, RuntimeError, ValueError) as error:
                LOG.error(
                    "Puzzle history export failed stage=history_export error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "Spoiler-free puzzle history could not be exported.",
                    code="history_export_failed",
                    next_action="Preserve the prepared library and support report, then retry after it is healthy.",
                    stage="history_export",
                )
            return self._send_download(
                content,
                "application/json; charset=utf-8",
                "boomyers-adventure-puzzle-history.json",
            )
        if path == "/api/batch-production/latest":
            if self.server.batch_producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            return self._send_json(
                200,
                {
                    "job": self.server.batch_producer.latest_job(),
                    "recent_jobs": self.server.batch_producer.recent_jobs(limit=10),
                },
            )
        if path == "/api/batch-production/phrase-batches/jobs":
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            return self._send_json(200, producer.list_phrase_batch_jobs())
        phrase_batch_report = re.fullmatch(
            r"/api/batch-production/phrase-batches/jobs/([a-f0-9]{32})/report",
            path,
        )
        if phrase_batch_report:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            report = producer.get_phrase_batch_report(
                phrase_batch_report.group(1)
            )
            if report is None:
                return self._send_error(
                    404,
                    "No reusable phrase batch report is available.",
                )
            return self._send_download(
                report,
                "text/plain; charset=utf-8",
                f"voice-phrase-batch-{phrase_batch_report.group(1)}-report.txt",
            )
        phrase_plan_report = re.fullmatch(
            r"/api/batch-production/phrase-batches/plans/([a-f0-9]{64})/report",
            path,
        )
        if phrase_plan_report:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            report = producer.get_phrase_plan_report(
                phrase_plan_report.group(1)
            )
            if report is None:
                return self._send_error(
                    404,
                    "No reusable phrase plan report is available.",
                )
            return self._send_download(
                report,
                "text/plain; charset=utf-8",
                f"voice-phrase-plan-{phrase_plan_report.group(1)[:12]}.txt",
            )
        phrase_batch_status = re.fullmatch(
            r"/api/batch-production/phrase-batches/jobs/([a-f0-9]{32})",
            path,
        )
        if phrase_batch_status:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            job = producer.get_phrase_batch_job(phrase_batch_status.group(1))
            if job is None:
                return self._send_error(404, "Reusable phrase batch not found.")
            return self._send_json(200, job)
        if path == "/api/batch-production/sfx-batches/jobs":
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            return self._send_json(200, producer.list_sfx_batch_jobs())
        sfx_batch_report = re.fullmatch(
            r"/api/batch-production/sfx-batches/jobs/([a-f0-9]{32})/report",
            path,
        )
        if sfx_batch_report:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            report = producer.get_sfx_batch_report(sfx_batch_report.group(1))
            if report is None:
                return self._send_error(
                    404,
                    "No sound-effects batch report is available.",
                )
            return self._send_download(
                report,
                "text/plain; charset=utf-8",
                f"sound-effects-batch-{sfx_batch_report.group(1)}-report.txt",
            )
        sfx_plan_report = re.fullmatch(
            r"/api/batch-production/sfx-batches/plans/([a-f0-9]{64})/report",
            path,
        )
        if sfx_plan_report:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            report = producer.get_sfx_plan_report(sfx_plan_report.group(1))
            if report is None:
                return self._send_error(
                    404,
                    "No sound-effects plan report is available.",
                )
            return self._send_download(
                report,
                "text/plain; charset=utf-8",
                f"sound-effects-plan-{sfx_plan_report.group(1)[:12]}.txt",
            )
        sfx_batch_status = re.fullmatch(
            r"/api/batch-production/sfx-batches/jobs/([a-f0-9]{32})",
            path,
        )
        if sfx_batch_status:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            job = producer.get_sfx_batch_job(sfx_batch_status.group(1))
            if job is None:
                return self._send_error(404, "Sound-effects batch not found.")
            return self._send_json(200, job)
        audition_audio = re.fullmatch(
            r"/api/batch-production/operator-auditions/"
            r"([a-f0-9]{32})/audio/([0-5])",
            path,
        )
        if audition_audio:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            content = producer.get_operator_audition_audio(
                audition_audio.group(1),
                int(audition_audio.group(2)),
            )
            if content is None:
                return self._send_error(
                    404,
                    "The validated Operator audition recording is not available.",
                    code="audition_audio_unavailable",
                )
            self.send_response(200)
            self._headers("audio/wav", len(content))
            self.send_header(
                "Content-Disposition",
                'inline; filename="operator-audition.wav"',
            )
            self.end_headers()
            return self._write_response_body(content)
        audition_report = re.fullmatch(
            r"/api/batch-production/operator-auditions/"
            r"([a-f0-9]{32})/report",
            path,
        )
        if audition_report:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            report = producer.get_operator_audition_report(
                audition_report.group(1)
            )
            if report is None:
                return self._send_error(
                    404,
                    "No Operator audition report is available.",
                    code="audition_report_unavailable",
                )
            return self._send_download(
                report,
                "text/plain; charset=utf-8",
                f"operator-audition-{audition_report.group(1)}-report.txt",
            )
        audition_status = re.fullmatch(
            r"/api/batch-production/operator-auditions/([a-f0-9]{32})",
            path,
        )
        if audition_status:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            audition = producer.get_operator_audition(
                audition_status.group(1)
            )
            if audition is None:
                return self._send_error(
                    404,
                    "The saved Operator audition could not be found.",
                    code="audition_unavailable",
                )
            return self._send_json(200, audition)
        batch_plan_report = re.fullmatch(
            r"/api/batch-production/plans/([a-f0-9]{64})/report",
            path,
        )
        if batch_plan_report:
            if self.server.batch_producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            report = self.server.batch_producer.get_plan_report(
                batch_plan_report.group(1)
            )
            if report is None:
                return self._send_error(404, "No spoiler-free plan report is available.")
            return self._send_download(
                report,
                "text/plain; charset=utf-8",
                f"audio-production-plan-{batch_plan_report.group(1)[:12]}.txt",
            )
        batch_job_match = re.fullmatch(
            r"/api/batch-production/jobs/([a-f0-9]{32})(?:/(report|import-report|package|progress|production-review-report))?",
            path,
        )
        if batch_job_match:
            if self.server.batch_producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            job_id, resource = batch_job_match.groups()
            if resource == "report":
                report = self.server.batch_producer.get_report(job_id)
                if report is None:
                    return self._send_error(404, "No spoiler-free batch report is available.")
                return self._send_download(
                    report,
                    "text/plain; charset=utf-8",
                    f"audio-production-{job_id}-report.txt",
                )
            if resource == "import-report":
                report = self.server.batch_producer.get_import_report(job_id)
                if report is None:
                    return self._send_error(
                        404,
                        "No package import report is available.",
                    )
                return self._send_download(
                    report,
                    "text/plain; charset=utf-8",
                    f"package-import-{job_id}-report.txt",
                )
            if resource == "package":
                package = self.server.batch_producer.get_package(job_id)
                if package is None:
                    return self._send_error(404, "No reviewed batch package is available.")
                return self._send_download(
                    package,
                    "application/zip",
                    f"prepared-adventure-{job_id}.zip",
                )
            if resource == "production-review-report":
                report = self.server.batch_producer.get_production_review_report(
                    job_id
                )
                if report is None:
                    return self._send_error(
                        404,
                        "No packaged spoiler-free production review report is available.",
                    )
                return self._send_download(
                    report,
                    "application/json; charset=utf-8",
                    f"production-review-report-{job_id}.json",
                )
            progress = self.server.batch_producer.get_job(job_id)
            if progress is None:
                return self._send_error(404, "Batch production job not found.")
            return self._send_json(200, progress)
        if path == "/api/batch-production/jobs":
            if self.server.batch_producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            return self._send_json(
                200,
                self.server.batch_producer.list_jobs(),
            )
        if path == "/api/diagnostics":
            return self._send_json(200, self.server.library.storage_usage())
        if path == "/api/audio-library/recordings/unused-disabled":
            try:
                store = self._deletion_usage_store()
                with store._locked():
                    with self.server.library._lock:
                        usage_counts = self._checked_deletion_usage_counts(store)
                        eligible = self._delete_eligible_assets(
                            self.server.library.list_assets(),
                            usage_counts,
                        )
                        storage = self.server.library.storage_usage()
            except (
                prepared_adventures.PreparedAdventureError,
                ValueError,
            ) as error:
                LOG.error(
                    "Unused-recording eligibility scan failed stage=asset_usage error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "Saved-adventure recording use could not be verified, so deletion is unavailable.",
                    code="asset_usage_unavailable",
                    next_action="Restore the prepared-adventure registry, then refresh the Sound Archive before deleting recordings.",
                    stage="asset_usage",
                )
            return self._send_json(200, {
                "eligible_count": len(eligible),
                "eligible_recordings": [
                    {
                        "asset_id": asset["id"],
                        "title": asset["display_name"],
                        "revision": asset["revision"],
                        "status": (
                            "needs_review"
                            if asset.get("technical_metadata", {}).get(
                                "approval_status"
                            ) == "needs_review"
                            else "disabled"
                        ),
                    }
                    for asset in eligible
                ],
                "storage_usage": storage,
            })
        if path == "/api/audio-library/catalogue.json":
            try:
                content = self._catalogue_export()
            except LyriaPresetError as error:
                return self._send_json(error.status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "next_action": error.next_action,
                })
            except prepared_adventures.PreparedAdventureError as error:
                LOG.error(
                    "Audio catalogue export usage scan failed code=%s stage=%s.",
                    error.code,
                    error.stage,
                )
                return self._send_error(
                    503,
                    "Prepared-adventure audio usage could not be verified; retry after restoring the prepared library.",
                )
            except (AudioLibraryError, OSError):
                return self._send_error(
                    503,
                    "The Sound Archive catalogue could not be exported; preserve the audio library and retry.",
                )
            return self._send_download(
                content,
                "application/json; charset=utf-8",
                "boomyers-sound-archive-catalogue.json",
            )
        if path == "/api/attributions.csv":
            try:
                content = _attribution_csv(self.server.library)
            except AudioLibraryError:
                return self._send_error(503, "The audio catalogue is unavailable.")
            except OSError as error:
                return _library_io_error(self, error)
            return self._send_download(
                content,
                "text/csv; charset=utf-8",
                "audio-library-attributions.csv",
            )
        if path == "/api/preparations/collections":
            try:
                return self._send_json(
                    200, self.server.preparation.collection_plans()
                )
            except AudioPreparationError as error:
                return self._send_error(503, str(error))
            except AudioLibraryError:
                return self._send_error(503, "The audio catalogue is unavailable.")
            except OSError as error:
                return _library_io_error(self, error)
        if path == "/api/preparations/jobs":
            try:
                return self._send_json(200, self.server.preparation.list_jobs())
            except AudioPreparationError as error:
                return self._send_error(503, str(error))
            except OSError as error:
                return _library_io_error(self, error)
        if path == "/api/speech/batch-plan":
            try:
                return self._send_json(
                    200, self.server.preparation.speech_batch_plan()
                )
            except AudioPreparationError as error:
                return self._send_error(503, str(error))
            except AudioLibraryError:
                return self._send_error(503, "The audio catalogue is unavailable.")
            except OSError as error:
                return _library_io_error(self, error)
        collection_match = re.fullmatch(
            r"/api/preparations/collections/([a-z0-9._-]{1,100})",
            path,
        )
        if collection_match:
            try:
                return self._send_json(
                    200,
                    self.server.preparation.collection_plan(
                        collection_match.group(1)
                    ),
                )
            except AudioPreparationError as error:
                return self._send_error(404, str(error))
            except AudioLibraryError:
                return self._send_error(503, "The audio catalogue is unavailable.")
            except OSError as error:
                return _library_io_error(self, error)
        job_match = re.fullmatch(
            r"/api/preparations/jobs/([a-f0-9]{32})",
            path,
        )
        if job_match:
            job = self.server.preparation.get_job(job_match.group(1))
            if not job:
                return self._send_error(404, "Audio preparation job not found.")
            return self._send_json(200, job)
        jobs_speech_match = re.fullmatch(
            r"/api/speech/batches/([a-f0-9]{32})",
            path,
        )
        if jobs_speech_match:
            job = self.server.preparation.get_job(jobs_speech_match.group(1))
            if not job or job.get("kind") != "operator_speech":
                return self._send_error(404, "Operator speech batch not found.")
            return self._send_json(200, job)
        if path in {"/api/assets", "/api/audio-library/recordings"}:
            try:
                return self._send_json(200, self._filtered_assets())
            except LyriaPresetError as error:
                return self._send_json(error.status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "next_action": error.next_action,
                })
            except ValueError as error:
                return self._send_error(400, str(error))
            except AudioLibraryError:
                return self._send_error(503, "The audio catalogue is unavailable.")
            except prepared_adventures.PreparedAdventureError as error:
                LOG.error(
                    "Audio usage scan failed code=%s stage=%s.",
                    error.code,
                    error.stage,
                )
                return self._send_error(
                    503,
                    "Prepared-adventure audio usage could not be verified.",
                )
        match = re.fullmatch(
            rf"/api/assets/({ASSET_ID_PATH_PATTERN})(?:/(master|telephone))?",
            path,
        )
        if match:
            asset_id, audio_kind = match.groups()
            asset = self.server.library.get_asset(asset_id)
            if not asset:
                return self._send_error(404, "Recording not found.")
            if not audio_kind:
                try:
                    return self._send_json(
                        200,
                        self._recording_json(
                            asset,
                            self.server.lyria_presets._usage_counts(),
                            include_file_health=True,
                        ),
                    )
                except LyriaPresetError as error:
                    return self._send_json(error.status, {
                        "error": str(error),
                        "code": error.code,
                        "stage": error.stage,
                        "next_action": error.next_action,
                    })
                except prepared_adventures.PreparedAdventureError as error:
                    LOG.error(
                        "Audio detail usage scan failed code=%s stage=%s.",
                        error.code,
                        error.stage,
                    )
                    return self._send_error(
                        503,
                        "Prepared-adventure audio usage could not be verified.",
                    )
            revision_text = self._query().get("revision", [str(asset["revision"])])[0]
            if not revision_text.isdigit():
                return self._send_error(400, "Asset revision is invalid.")
            try:
                content = self.server.library.read_audio(
                    asset_id, kind="master" if audio_kind == "master" else "telephone",
                    revision=int(revision_text),
                )
            except AudioLibraryError as error:
                return self._send_error(404, str(error))
            except OSError as error:
                LOG.warning("Stored audio preview is unavailable (%s).", type(error).__name__)
                return self._send_error(503, "The stored recording is unavailable.")
            if audio_kind == "telephone":
                content_type = "audio/wav"
            else:
                reference = asset["file_reference"]
                content_type = mimetypes.guess_type(reference)[0] or "application/octet-stream"
            self.send_response(200)
            self._headers(content_type, len(content))
            self.send_header(
                "Content-Disposition",
                f'inline; filename="{asset_id}.{ "wav" if audio_kind == "telephone" else Path(asset["file_reference"]).suffix.lstrip(".") }"',
            )
            self.end_headers()
            self.wfile.write(content)
            return
        return self._send_error(404, "Not found.")

    def do_POST(self):
        if not self._authorize():
            return
        path = self._path()
        if self._serve_boomyers_post(path) is not False:
            return
        if path == "/api/audio-library/generate-presets":
            return self._send_json(410, {
                "error": (
                    "Paid Lyria Foley preset generation has been removed. "
                    "The built-in offline Foley archive is used instead."
                ),
                "code": "paid_foley_generation_removed",
                "next_action": "Select an existing locally prepared Foley recording.",
            })
        if path == "/api/batch-production/plan":
            if self.server.batch_producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body(
                    maximum=prepared_adventures.MAX_JSON_BYTES
                )
                if set(body) - {"adventure", "production"}:
                    raise BatchProductionError(
                        "request_fields_invalid",
                        "The batch plan request contains unsupported fields.",
                    )
                if not isinstance(body.get("adventure"), dict):
                    raise BatchProductionError(
                        "authored_source_invalid",
                        "An authored adventure object is required.",
                    )
                plan = self.server.batch_producer.create_plan(
                    body["adventure"],
                    body.get("production"),
                )
            except BatchProductionError as error:
                return self._send_json(400, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except ValueError as error:
                return self._send_json(400, {
                    "error": str(error),
                    "code": "plan_request_invalid",
                    "stage": "request",
                    "details": {"field": "request body"},
                    "next_action": (
                        "Correct the request JSON using this validation detail, "
                        "then submit a fresh network-free plan."
                    ),
                })
            except OSError:
                return self._send_json(400, {
                    "error": "The batch plan request body could not be read.",
                    "code": "plan_request_unreadable",
                    "stage": "request",
                    "details": {"field": "request body"},
                    "next_action": (
                        "Reselect the JSON files and submit a fresh network-free "
                        "plan after confirming the request can be read."
                    ),
                })
            return self._send_json(200, plan)
        if path == "/api/batch-production/phrase-batches/plan":
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body(
                    maximum=MAX_VOICE_PHRASE_BATCH_BYTES
                )
                if set(body) - {"phrases", "tts_model"}:
                    raise BatchProductionError(
                        "phrase_batch_request_invalid",
                        "The phrase plan request contains unsupported fields.",
                    )
                plan = producer.create_phrase_plan(
                    body.get("phrases"),
                    body.get("tts_model"),
                )
            except BatchProductionError as error:
                return self._send_json(400, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except (OSError, ValueError):
                return self._send_error(
                    400,
                    "The reusable phrase plan could not be validated.",
                )
            return self._send_json(200, plan)
        if path == "/api/batch-production/phrase-batches/jobs":
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body(maximum=16 * 1024)
                if set(body) != {
                    "plan_hash",
                    "approve_paid_spend",
                    "max_provider_requests",
                }:
                    raise BatchProductionError(
                        "phrase_job_request_invalid",
                        "The phrase batch needs an exact plan hash, spend approval, and request ceiling.",
                    )
                if not provider_execution_enabled(self.server.options):
                    raise BatchProductionError(
                        "provider_execution_disabled",
                        "Live phrase generation is disabled in this installation.",
                        stage="preflight",
                    )
                job = producer.start_phrase_batch_job(
                    body.get("plan_hash"),
                    confirm_spend=body.get("approve_paid_spend"),
                    approved_plan_hash=body.get("plan_hash"),
                    hard_request_limit=body.get("max_provider_requests"),
                )
            except BatchProductionError as error:
                status = (
                    409
                    if error.code
                    in {
                        "worker_busy",
                        "spend_approval_required",
                        "provider_execution_disabled",
                        "provider_unavailable",
                    }
                    else 400
                )
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except (OSError, ValueError):
                return self._send_error(
                    400,
                    "The reusable phrase batch could not be started.",
                )
            return self._send_json(202, job)
        phrase_batch_review = re.fullmatch(
            r"/api/batch-production/phrase-batches/jobs/"
            r"([a-f0-9]{32})/review",
            path,
        )
        if phrase_batch_review:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body(maximum=16 * 1024)
                if set(body) != {
                    "action",
                    "asset_ids",
                    "expected_metadata_revisions",
                }:
                    raise BatchProductionError(
                        "review_request_invalid",
                        "The phrase review action needs an action, selected recording IDs, and current metadata revisions.",
                        stage="review_queue",
                    )
                result = producer.review_phrase_batch_assets(
                    phrase_batch_review.group(1),
                    body.get("asset_ids"),
                    action=body.get("action"),
                    expected_metadata_revisions=body.get(
                        "expected_metadata_revisions"
                    ),
                )
            except BatchProductionError as error:
                status = (
                    503
                    if error.code
                    in {
                        "review_archive_unavailable",
                        "review_queue_checkpoint_invalid",
                    }
                    else
                    404
                    if error.code
                    in {"phrase_job_id_invalid", "phrase_job_unavailable"}
                    else 409
                    if error.code
                    in {"review_asset_not_in_job", "review_revisions_invalid"}
                    else 400
                )
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except (OSError, audio_library.AudioLibraryError):
                return self._send_error(
                    503,
                    "The phrase review action could not be completed safely.",
                    code="review_queue_unavailable",
                    next_action=(
                        "Keep the Sound Archive unchanged, refresh the batch, "
                        "and check the Support Report before retrying."
                    ),
                    stage="review_queue",
                )
            except (TypeError, ValueError):
                return self._send_error(
                    400,
                    "The phrase review request could not be validated.",
                    code="review_request_invalid",
                    next_action="Refresh the phrase batch and select recordings from its review list.",
                    stage="review_queue",
                )
            return self._send_json(200, result)
        phrase_batch_action = re.fullmatch(
            r"/api/batch-production/phrase-batches/jobs/([a-f0-9]{32})/(cancel|recover)",
            path,
        )
        if phrase_batch_action:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            job_id, action = phrase_batch_action.groups()
            try:
                result = (
                    producer.cancel_phrase_batch_job(job_id)
                    if action == "cancel"
                    else producer.recover_phrase_batch_job(job_id)
                )
            except BatchProductionError as error:
                status = (
                    404
                    if error.code in {
                        "phrase_job_id_invalid",
                        "phrase_job_unavailable",
                    }
                    else 409
                    if error.code
                    in {
                        "worker_busy",
                        "phrase_job_not_cancellable",
                        "phrase_audio_not_recoverable",
                    }
                    else 503
                )
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except OSError:
                return self._send_error(
                    503,
                    "The phrase batch action could not be completed safely.",
                )
            return self._send_json(202, result)
        if path == "/api/batch-production/sfx-batches/plan":
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body(
                    maximum=MAX_SOUND_EFFECT_BATCH_BYTES
                )
                if set(body) != {"effects"}:
                    raise BatchProductionError(
                        "sfx_batch_request_invalid",
                        "The sound-effects JSON must contain only an effects array.",
                        stage="validation",
                    )
                plan = producer.create_sfx_plan(body.get("effects"))
            except BatchProductionError as error:
                return self._send_json(400, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except (OSError, ValueError):
                return self._send_error(
                    400,
                    "The sound-effects plan could not be validated.",
                )
            return self._send_json(200, plan)
        if path == "/api/batch-production/sfx-batches/jobs":
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body(maximum=16 * 1024)
                if set(body) != {
                    "plan_hash",
                    "approve_paid_spend",
                    "max_provider_requests",
                }:
                    raise BatchProductionError(
                        "sfx_job_request_invalid",
                        "The sound-effects batch needs an exact plan hash, spend approval, and request ceiling.",
                        stage="preflight",
                    )
                if not sfx_provider_execution_enabled(self.server.options):
                    raise BatchProductionError(
                        "sfx_provider_unavailable",
                        "Sound Effects v3 generation is disabled or its ElevenLabs API key is not configured.",
                        stage="preflight",
                    )
                job = producer.start_sfx_batch_job(
                    body.get("plan_hash"),
                    confirm_spend=body.get("approve_paid_spend"),
                    approved_plan_hash=body.get("plan_hash"),
                    hard_request_limit=body.get("max_provider_requests"),
                )
            except BatchProductionError as error:
                status = (
                    409
                    if error.code
                    in {
                        "worker_busy",
                        "spend_approval_required",
                        "provider_execution_disabled",
                        "sfx_provider_unavailable",
                        "sfx_no_requests",
                    }
                    else 400
                )
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except (OSError, ValueError):
                return self._send_error(
                    400,
                    "The sound-effects batch could not be started.",
                )
            return self._send_json(202, job)
        sfx_batch_review = re.fullmatch(
            r"/api/batch-production/sfx-batches/jobs/"
            r"([a-f0-9]{32})/review",
            path,
        )
        if sfx_batch_review:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body(maximum=16 * 1024)
                if set(body) != {
                    "action",
                    "asset_ids",
                    "expected_metadata_revisions",
                }:
                    raise BatchProductionError(
                        "review_request_invalid",
                        "The sound-effects review action needs an action, selected recording IDs, and current metadata revisions.",
                        stage="review_queue",
                    )
                result = producer.review_sfx_batch_assets(
                    sfx_batch_review.group(1),
                    body.get("asset_ids"),
                    action=body.get("action"),
                    expected_metadata_revisions=body.get(
                        "expected_metadata_revisions"
                    ),
                )
            except BatchProductionError as error:
                status = (
                    503
                    if error.code
                    in {
                        "review_archive_unavailable",
                        "review_queue_checkpoint_invalid",
                    }
                    else
                    404
                    if error.code in {"sfx_job_id_invalid", "sfx_job_unavailable"}
                    else 409
                    if error.code
                    in {"review_asset_not_in_job", "review_revisions_invalid"}
                    else 400
                )
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except (OSError, audio_library.AudioLibraryError):
                return self._send_error(
                    503,
                    "The sound-effects review action could not be completed safely.",
                    code="review_queue_unavailable",
                    next_action=(
                        "Keep the Sound Archive unchanged, refresh the batch, "
                        "and check the Support Report before retrying."
                    ),
                    stage="review_queue",
                )
            except (TypeError, ValueError):
                return self._send_error(
                    400,
                    "The sound-effects review request could not be validated.",
                    code="review_request_invalid",
                    next_action="Refresh the sound-effects batch and select recordings from its review list.",
                    stage="review_queue",
                )
            return self._send_json(200, result)
        sfx_batch_action = re.fullmatch(
            r"/api/batch-production/sfx-batches/jobs/([a-f0-9]{32})/(cancel|recover)",
            path,
        )
        if sfx_batch_action:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            job_id, action = sfx_batch_action.groups()
            try:
                result = (
                    producer.cancel_sfx_batch_job(job_id)
                    if action == "cancel"
                    else producer.recover_sfx_batch_job(job_id)
                )
            except BatchProductionError as error:
                status = (
                    404
                    if error.code
                    in {"sfx_job_id_invalid", "sfx_job_unavailable"}
                    else 409
                    if error.code
                    in {
                        "worker_busy",
                        "sfx_job_not_cancellable",
                        "sfx_audio_not_recoverable",
                    }
                    else 503
                )
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "details": error.details,
                    "next_action": error.next_action,
                })
            except OSError:
                return self._send_error(
                    503,
                    "The sound-effects batch action could not be completed safely.",
                )
            return self._send_json(202, result)
        if path == "/api/batch-production/operator-auditions":
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body(maximum=16 * 1024)
                if set(body) != {"mode", "confirm_paid_spend"}:
                    raise BatchProductionError(
                        "audition_request_invalid",
                        "Choose an audition mode and confirm paid spend.",
                    )
                if not provider_execution_enabled(self.server.options):
                    raise BatchProductionError(
                        "provider_execution_disabled",
                        "Paid audio production is turned off in this installation.",
                        stage="preflight",
                    )
                audition = producer.start_operator_audition(
                    body.get("mode"),
                    confirm_paid_spend=body.get("confirm_paid_spend"),
                )
            except BatchProductionError as error:
                status = (
                    409
                    if error.code in {
                        "worker_busy",
                        "provider_execution_disabled",
                        "audition_confirmation_required",
                    }
                    else 400
                )
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "next_action": error.next_action,
                })
            except (OSError, ValueError):
                return self._send_error(
                    400,
                    "The Operator voice audition could not be prepared.",
                    code="audition_request_invalid",
                )
            return self._send_json(202, audition)
        if path == "/api/batch-production/jobs":
            if self.server.batch_producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                body = self._json_body()
                if set(body) - {
                    "plan_hash",
                    "mode",
                    "confirm_spend",
                    "approved_plan_hash",
                    "hard_request_limit",
                    "approve_paid_spend",
                    "max_requests",
                    "max_provider_requests",
                }:
                    raise BatchProductionError(
                        "request_fields_invalid",
                        "The batch job request contains unsupported fields.",
                    )
                if (
                    body.get("mode") == "execute"
                    and not provider_execution_enabled(self.server.options)
                ):
                    raise BatchProductionError(
                        "provider_execution_disabled",
                        "Live provider execution is disabled in this installation.",
                    )
                job = self.server.batch_producer.start_job(
                    body.get("plan_hash"),
                    mode=body.get("mode", "plan"),
                    confirm_spend=(
                        body.get("approve_paid_spend") is True
                        or body.get("confirm_spend") is True
                    ),
                    approved_plan_hash=(
                        body.get("approved_plan_hash")
                        or body.get("plan_hash")
                    ),
                    hard_request_limit=body.get(
                        "max_provider_requests",
                        body.get(
                            "max_requests",
                            body.get("hard_request_limit"),
                        ),
                    ),
                )
            except BatchProductionError as error:
                status = 409 if error.code in {"worker_busy", "spend_approval_required"} else 400
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "next_action": error.next_action,
                })
            except (OSError, ValueError):
                return self._send_error(400, "The batch job could not be started.")
            return self._send_json(202, job)
        saved_package_import = re.fullmatch(
            r"/api/batch-production/jobs/([^/]+)/import",
            path,
        )
        if saved_package_import:
            if self.server.batch_producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            job_id = saved_package_import.group(1)
            if re.fullmatch(r"[a-f0-9]{32}", job_id) is None:
                return self._send_error(400, "The batch job identifier is invalid.")
            try:
                job = self.server.batch_producer.import_saved_package(job_id)
            except BatchProductionError as error:
                if error.code in {"job_unavailable", "package_unavailable"}:
                    status = 404
                elif error.code == "worker_busy":
                    status = 409
                elif error.code == "import_report_write_failed":
                    status = 500
                else:
                    status = 503
                return self._send_json(status, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "next_action": error.next_action,
                })
            except OSError:
                return self._send_error(
                    503,
                    "The saved package import could not be completed safely.",
                )
            if job is None:
                return self._send_error(404, "Batch production job not found.")
            return self._send_json(200, {"job": job})
        audition_cancel = re.fullmatch(
            r"/api/batch-production/operator-auditions/"
            r"([a-f0-9]{32})/cancel",
            path,
        )
        if audition_cancel:
            producer = self.server.batch_producer
            if producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            try:
                audition = producer.cancel_operator_audition(
                    audition_cancel.group(1)
                )
            except BatchProductionError as error:
                return self._send_json(409, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "next_action": error.next_action,
                })
            if audition is None:
                return self._send_error(
                    404,
                    "The saved Operator audition could not be found.",
                    code="audition_unavailable",
                )
            return self._send_json(202, audition)
        batch_action_match = re.fullmatch(
            r"/api/batch-production/jobs/([a-f0-9]{32})/(pause|resume|cancel)",
            path,
        )
        if batch_action_match:
            if self.server.batch_producer is None:
                return self._send_error(503, "Batch production is unavailable.")
            job_id, action = batch_action_match.groups()
            try:
                if action == "pause":
                    result = self.server.batch_producer.pause_job(job_id)
                elif action == "cancel":
                    result = self.server.batch_producer.cancel_job(job_id)
                else:
                    job = self.server.batch_producer.get_job(job_id)
                    if (
                        job
                        and job.get("mode") == "execute"
                        and not provider_execution_enabled(self.server.options)
                    ):
                        raise BatchProductionError(
                            "provider_execution_disabled",
                            "Live provider execution is disabled in this installation.",
                        )
                    body = self._json_body()
                    if set(body) - {
                        "confirm_spend",
                        "approved_plan_hash",
                        "hard_request_limit",
                        "approve_paid_spend",
                        "plan_hash",
                        "max_requests",
                        "max_provider_requests",
                    }:
                        raise BatchProductionError(
                            "request_fields_invalid",
                            "The resume request contains unsupported fields.",
                        )
                    result = self.server.batch_producer.resume_job(
                        job_id,
                        confirm_spend=(
                            body.get("approve_paid_spend") is True
                            or body.get("confirm_spend") is True
                        ),
                        approved_plan_hash=(
                            body.get("plan_hash")
                            or body.get("approved_plan_hash")
                        ),
                        hard_request_limit=body.get(
                            "max_provider_requests",
                            body.get(
                                "max_requests",
                                body.get("hard_request_limit"),
                            ),
                        ),
                    )
            except BatchProductionError as error:
                return self._send_json(409, {
                    "error": str(error),
                    "code": error.code,
                    "stage": error.stage,
                    "next_action": error.next_action,
                })
            except (OSError, ValueError):
                return self._send_error(503, "The batch action could not be completed safely.")
            return self._send_json(202, result)
        if path == "/api/library/import":
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type not in {
                "application/zip",
                "application/x-zip-compressed",
                "application/octet-stream",
            }:
                return self._send_json(415, {
                    "error": "Choose the existing BooMyers audio-library ZIP bundle.",
                    "stage": "upload_validation",
                    "next_action": (
                        "Export a validated ZIP with the Windows BooMyers "
                        "diagnostic, then select that file here."
                    ),
                })
            try:
                expected_bytes = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self._send_json(400, {
                    "error": "The bundle upload length is invalid.",
                    "stage": "upload_validation",
                    "next_action": "Select the ZIP again and retry the import.",
                })
            maximum_bytes = self.server.library.soft_limit_bytes
            if expected_bytes <= 0 or expected_bytes > maximum_bytes:
                return self._send_json(413, {
                    "error": (
                        f"The bundle size is {expected_bytes} bytes; the "
                        f"destination accepts at most {maximum_bytes} bytes."
                    ),
                    "stage": "upload_validation",
                    "expected_bytes": expected_bytes,
                    "maximum_bytes": maximum_bytes,
                    "next_action": (
                        "Check destination storage and export a smaller "
                        "validated collection if necessary."
                    ),
                })

            temporary_path = None
            received_bytes = 0
            imported = None
            import_failure = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    prefix=".audio-bundle-upload-",
                    suffix=".zip",
                    dir=self.server.library.root,
                    delete=False,
                ) as bundle_file:
                    temporary_path = Path(bundle_file.name)
                    remaining = expected_bytes
                    while remaining:
                        chunk = self.rfile.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError(
                                "The bundle upload ended early: expected "
                                f"{expected_bytes} bytes and received "
                                f"{received_bytes}."
                            )
                        bundle_file.write(chunk)
                        received_bytes += len(chunk)
                        remaining -= len(chunk)
                    bundle_file.flush()
                    os.fsync(bundle_file.fileno())
                imported = import_audio_library_bundle(
                    self.server.library,
                    temporary_path,
                )
            except AudioStorageLow as error:
                import_failure = (
                    507,
                    "destination_storage",
                    str(error),
                    "Free or expand the configured audio-library storage before retrying.",
                )
            except AudioLibraryConflict as error:
                import_failure = (
                    409,
                    "destination_conflict",
                    str(error),
                    "Resolve the stable-ID conflict before importing; no existing asset was replaced.",
                )
            except AudioLibraryError as error:
                import_failure = (
                    400,
                    "bundle_validation_or_install",
                    str(error),
                    "Keep the source bundle unchanged, review this message, then retry only after correcting the reported cause.",
                )
            except ValueError as error:
                import_failure = (
                    400,
                    "bundle_transfer",
                    str(error),
                    "Check the selected file and repeat the upload with the same validated bundle.",
                )
            except OSError as error:
                LOG.error(
                    "Audio bundle import failed stage=transfer_or_install "
                    "errno=%s category=%s.",
                    error.errno,
                    type(error).__name__,
                )
                import_failure = (
                    507 if error.errno == errno.ENOSPC else 500,
                    "transfer_or_install",
                    (
                        f"Audio bundle processing failed (OS error "
                        f"{error.errno or 'unknown'}: "
                        f"{error.strerror or type(error).__name__})."
                    ),
                    "Check add-on storage and file access; existing assets were not intentionally replaced.",
                )
            finally:
                if temporary_path is not None:
                    try:
                        temporary_path.unlink()
                    except FileNotFoundError:
                        cleanup_failure = None
                    except OSError as error:
                        LOG.error(
                            "Audio bundle temporary cleanup failed "
                            "stage=temporary_file_cleanup category=%s.",
                            type(error).__name__,
                        )
                        cleanup_failure = error
                    else:
                        cleanup_failure = None
                else:
                    cleanup_failure = None

            if cleanup_failure is not None:
                response = {
                    "error": (
                        "The temporary bundle could not be removed after "
                        "processing; do not repeat the import until its result "
                        "is checked."
                    ),
                    "stage": "temporary_file_cleanup",
                    "temporary_file": temporary_path.name,
                    "next_action": (
                        "Check the import result and add-on storage before "
                        "retrying; existing recordings remain preserved."
                    ),
                }
                if imported is not None:
                    response["import_result"] = imported
                    response["import_status"] = "completed"
                elif import_failure is not None:
                    response["import_status"] = "failed"
                    response["failure_stage"] = import_failure[1]
                return self._send_json(500, response)
            if import_failure is not None:
                status, stage, message, next_action = import_failure
                return self._send_json(status, {
                    "error": message,
                    "stage": stage,
                    "expected_bytes": expected_bytes,
                    "actual_bytes": received_bytes,
                    "next_action": next_action,
                    "approval_state_changed": False,
                    "existing_assets_replaced": 0,
                })
            return self._send_json(200, {
                **imported,
                "stage": "validated_bundle_import",
                "approval_state_changed": False,
                "existing_assets_replaced": 0,
                "message": (
                    "The validated bundle was imported. Review and eligibility "
                    "states were preserved; import does not approve recordings."
                ),
            })
        if path == "/api/speech/prepare":
            try:
                asset = self._speech_metadata(self._json_body())
            except AudioStorageLow as error:
                return self._send_error(507, str(error))
            except (ValueError, AudioLibraryError) as error:
                return self._send_error(400, str(error))
            except OSError as error:
                return _library_io_error(self, error)
            except RuntimeError as error:
                LOG.warning("Operator speech preparation failed (%s).", type(error).__name__)
                return self._send_error(502, "Operator speech could not be prepared.")
            return self._send_json(200, _jsonable_asset(asset))
        collection_match = re.fullmatch(
            r"/api/preparations/collections/([a-z0-9._-]{1,100})",
            path,
        )
        if collection_match:
            try:
                body = (
                    self._json_body()
                    if self.headers.get("Content-Length", "0") != "0"
                    else {}
                )
                if set(body) - {
                    "max_approved_music_requests",
                    "confirm_paid_music",
                    "selected_asset_ids",
                }:
                    raise AudioPreparationError(
                        "Unknown collection preparation options were supplied."
                    )
                job = self.server.preparation.start_collection(
                    collection_match.group(1),
                    max_approved_music_requests=body.get(
                        "max_approved_music_requests", 0
                    ),
                    confirm_paid_music=body.get("confirm_paid_music") is True,
                    selected_asset_ids=body.get("selected_asset_ids"),
                )
            except AudioPreparationError as error:
                return self._send_error(400, str(error))
            except AudioLibraryError:
                return self._send_error(503, "The audio catalogue is unavailable.")
            except OSError as error:
                return _library_io_error(self, error)
            return self._send_json(202, job)
        if path == "/api/speech/batches":
            try:
                body = self._json_body()
                if set(body) - {
                    "max_approved_requests",
                    "confirm_paid_synthesis",
                }:
                    raise AudioPreparationError(
                        "Unknown speech batch options were supplied."
                    )
                if body.get("confirm_paid_synthesis") is not True:
                    raise AudioPreparationError(
                        "Explicit confirmation is required before paid speech preparation."
                    )
                job = self.server.preparation.start_speech_batch(
                    body.get("max_approved_requests"),
                    confirm_paid_synthesis=(
                        body.get("confirm_paid_synthesis") is True
                    ),
                )
            except AudioPreparationError as error:
                return self._send_error(400, str(error))
            except AudioLibraryError:
                return self._send_error(503, "The audio catalogue is unavailable.")
            except ValueError as error:
                return self._send_error(400, str(error))
            except OSError as error:
                return _library_io_error(self, error)
            return self._send_json(202, job)
        resume_match = re.fullmatch(
            r"/api/preparations/jobs/([a-f0-9]{32})/resume",
            path,
        )
        if resume_match:
            try:
                body = self._json_body()
                unknown = set(body) - {
                    "additional_max_requests",
                    "confirm_paid_synthesis",
                    "additional_max_music_requests",
                    "confirm_paid_music",
                    "selected_asset_ids",
                }
                if unknown:
                    raise AudioPreparationError("Unknown resume options were supplied.")
                job = self.server.preparation.resume_job(
                    resume_match.group(1),
                    additional_max_requests=body.get(
                        "additional_max_requests", 0
                    ),
                    confirm_paid_synthesis=(
                        body.get("confirm_paid_synthesis") is True
                    ),
                    additional_max_music_requests=body.get(
                        "additional_max_music_requests", 0
                    ),
                    confirm_paid_music=body.get("confirm_paid_music") is True,
                    selected_asset_ids=body.get("selected_asset_ids"),
                )
            except AudioPreparationError as error:
                return self._send_error(400, str(error))
            except ValueError as error:
                return self._send_error(400, str(error))
            except OSError as error:
                return _library_io_error(self, error)
            return self._send_json(202, job)
        cancel_match = re.fullmatch(
            r"/api/preparations/jobs/([a-f0-9]{32})/cancel",
            path,
        )
        if cancel_match:
            try:
                job = self.server.preparation.cancel_job(cancel_match.group(1))
            except AudioPreparationError as error:
                return self._send_error(400, str(error))
            return self._send_json(202, job)
        retry_match = re.fullmatch(
            r"/api/preparations/jobs/([a-f0-9]{32})/retry",
            path,
        )
        if retry_match:
            try:
                body = self._json_body()
                unknown = set(body) - {
                    "asset_id",
                    "additional_max_requests",
                    "confirm_paid_synthesis",
                    "additional_max_music_requests",
                    "confirm_paid_music",
                }
                if unknown:
                    raise AudioPreparationError("Unknown retry options were supplied.")
                job = self.server.preparation.retry_job_item(
                    retry_match.group(1),
                    body.get("asset_id"),
                    additional_max_requests=body.get(
                        "additional_max_requests", 0
                    ),
                    confirm_paid_synthesis=(
                        body.get("confirm_paid_synthesis") is True
                    ),
                    additional_max_music_requests=body.get(
                        "additional_max_music_requests", 0
                    ),
                    confirm_paid_music=body.get("confirm_paid_music") is True,
                )
            except AudioPreparationError as error:
                return self._send_error(400, str(error))
            except ValueError as error:
                return self._send_error(400, str(error))
            except OSError as error:
                return _library_io_error(self, error)
            return self._send_json(202, job)
        approve_match = re.fullmatch(
            rf"/api/assets/({ASSET_ID_PATH_PATTERN})/approve",
            path,
        )
        if approve_match:
            asset_id = approve_match.group(1)
            try:
                expected_revision = self._expected_metadata_revision()
            except ValueError as error:
                return self._send_error(428, str(error))
            try:
                if self.server.library.get_asset(asset_id) is None:
                    return self._send_error(404, "Recording not found.")
                asset = self.server.library.approve_asset(
                    asset_id,
                    expected_metadata_revision=expected_revision,
                )
            except AudioLibraryConflict as error:
                return self._send_error(
                    409,
                    str(error),
                    code="recording_changed",
                    next_action="Refresh the recording and review its current status before approving it.",
                )
            except AudioLibraryError as error:
                return self._send_error(
                    409,
                    str(error),
                    code="recording_not_approvable",
                    next_action="Replace the recording or review its telephone-quality details before approving it.",
                )
            return self._send_json(200, _jsonable_asset(asset))

        enable_match = re.fullmatch(
            rf"/api/assets/({ASSET_ID_PATH_PATTERN})/enable",
            path,
        )
        if enable_match:
            try:
                expected_revision = self._expected_metadata_revision()
            except ValueError as error:
                return self._send_error(428, str(error))
            asset_id = enable_match.group(1)
            try:
                current = self.server.library.get_asset(asset_id)
                if current is None:
                    return self._send_error(404, "Recording not found.")
                technical = current.get("technical_metadata", {})
                if (
                    current.get("enabled") is not False
                    or not isinstance(technical, dict)
                    or technical.get("approval_status") != "approved"
                ):
                    return self._send_error(
                        409,
                        "Only previously approved, disabled recordings can be enabled here.",
                        code="recording_not_reenableable",
                        next_action="Refresh the recording and verify it is approved and disabled before enabling it.",
                    )
                asset = self.server.library.update_metadata(
                    asset_id,
                    {"enabled": True},
                    expected_metadata_revision=expected_revision,
                )
            except AudioLibraryConflict as error:
                return self._send_error(
                    409,
                    str(error),
                    code="recording_changed",
                    next_action="Refresh the recording and review its current status before enabling it.",
                )
            except AudioLibraryError as error:
                return self._send_error(404, str(error))
            return self._send_json(200, _jsonable_asset(asset))

        disable_match = re.fullmatch(
            rf"/api/assets/({ASSET_ID_PATH_PATTERN})/disable", path
        )
        if disable_match:
            try:
                expected_revision = self._expected_metadata_revision()
            except ValueError as error:
                return self._send_error(428, str(error))
            try:
                asset = self.server.library.disable_asset(
                    disable_match.group(1),
                    expected_metadata_revision=expected_revision,
                )
            except AudioLibraryConflict as error:
                return self._send_error(409, str(error))
            except AudioLibraryError as error:
                return self._send_error(404, str(error))
            return self._send_json(200, _jsonable_asset(asset))
        if path == "/api/assets":
            try:
                fields, (filename, content) = _read_multipart(
                    self, self.server.max_upload_bytes
                )
                metadata = {
                    "display_name": fields.get("display_name", ""),
                    "category": fields.get("category", ""),
                    "themes": _json_form_list(fields, "themes"),
                    "characters": _json_form_list(fields, "characters"),
                    "description": fields.get("description", ""),
                    "intended_use": fields.get("intended_use", ""),
                    "source": fields.get("source", "Owner supplied"),
                    "attribution": fields.get("attribution", ""),
                    "licence": fields.get("licence", "Owner supplied"),
                    "owner_supplied": fields.get(
                        "owner_supplied", "false"
                    ).lower() in {"true", "on", "1"},
                    "speech_overlap_behavior": fields.get(
                        "speech_overlap_behavior", "duck_under_dialogue"
                    ),
                    "puzzle_safety": fields.get(
                        "puzzle_safety", "not_verified"
                    ),
                }
                if metadata["category"] == "reusable_speech":
                    text = self.server.engine.clean_spoken(fields.get("speech_text", ""))
                    if not text or fields.get("speech_voice", "Kore") != "Kore":
                        raise ValueError(
                            "Reusable speech requires its exact wording and The Operator's Kore voice."
                        )
                    speech_key = fields.get("speech_key", "")
                    if speech_key not in REUSABLE_SPEECH_KEYS:
                        raise ValueError("Choose a supported reusable Operator message.")
                    metadata.update({
                        "speech_key": speech_key,
                        "speech_text_sha256": reusable_speech_text_sha256(text),
                        "speech_text": text,
                        "speech_voice": "Kore",
                    })
                asset_id = _asset_identifier(
                    self.server.library,
                    metadata["display_name"],
                    metadata["category"],
                    metadata["themes"],
                )
                asset = self.server.library.add_recording(
                    asset_id, content, filename, metadata
                )
            except AudioStorageLow as error:
                return self._send_error(507, str(error))
            except (ValueError, AudioLibraryError) as error:
                return self._send_error(400, str(error))
            except OSError as error:
                return _library_io_error(self, error)
            return self._send_json(201, _jsonable_asset(asset))
        return self._send_error(404, "Not found.")

    def do_PATCH(self):
        if not self._authorize():
            return
        match = re.fullmatch(
            rf"/api/assets/({ASSET_ID_PATH_PATTERN})", self._path()
        )
        if not match:
            return self._send_error(404, "Not found.")
        try:
            metadata = self._json_body()
            expected_revision = self._expected_metadata_revision(
                metadata.pop("expected_metadata_revision", None)
            )
        except ValueError as error:
            return self._send_error(428, str(error))
        try:
            unknown = set(metadata) - EDITABLE_FIELDS - {"speech_text"}
            if unknown:
                raise ValueError("Unknown metadata fields were supplied.")
            speech_text = metadata.pop("speech_text", None)
            if speech_text is not None:
                text = self.server.engine.clean_spoken(speech_text)
                existing = self.server.library.get_asset(match.group(1))
                category = metadata.get(
                    "category", existing.get("category") if existing else None
                )
                if category == "reusable_speech":
                    if not text:
                        raise ValueError("Reusable speech wording is required.")
                    metadata["speech_text_sha256"] = reusable_speech_text_sha256(text)
                    metadata["speech_text"] = text
                else:
                    metadata["speech_text"] = ""
                    metadata["speech_voice"] = "Kore"
            asset = self.server.library.update_metadata(
                match.group(1),
                metadata,
                expected_metadata_revision=expected_revision,
            )
        except AudioLibraryConflict as error:
            return self._send_error(409, str(error))
        except AudioLibraryError as error:
            return self._send_error(400, str(error))
        except ValueError as error:
            return self._send_error(400, str(error))
        except OSError as error:
            return _library_io_error(self, error)
        return self._send_json(200, _jsonable_asset(asset))

    def do_PUT(self):
        if not self._authorize():
            return
        match = re.fullmatch(
            rf"/api/assets/({ASSET_ID_PATH_PATTERN})/recording", self._path()
        )
        if not match:
            return self._send_error(404, "Not found.")
        try:
            expected_revision = self._expected_metadata_revision()
        except ValueError as error:
            return self._send_error(428, str(error))
        try:
            fields, (filename, content) = _read_multipart(
                self, self.server.max_upload_bytes
            )
            if set(fields) - {"audio"}:
                raise ValueError("Recording replacement accepts only an audio file.")
            asset = self.server.library.replace_recording(
                match.group(1),
                content,
                filename,
                expected_metadata_revision=expected_revision,
            )
        except AudioLibraryConflict as error:
            return self._send_error(409, str(error))
        except ValueError as error:
            return self._send_error(400, str(error))
        except AudioStorageLow as error:
            return self._send_error(507, str(error))
        except AudioLibraryError as error:
            return self._send_error(400, str(error))
        except OSError as error:
            return _library_io_error(self, error)
        return self._send_json(200, _jsonable_asset(asset))

    def do_DELETE(self):
        if not self._authorize():
            return
        path = self._path()
        if path == "/api/audio-library/recordings/unused-disabled":
            expected_counts = self._query().get("expected_count", [])
            if (
                len(expected_counts) != 1
                or not re.fullmatch(r"(?:0|[1-9]\d{0,8})", expected_counts[0])
            ):
                return self._send_error(
                    428,
                    "The eligible recording count is required before bulk deletion.",
                    code="deletion_count_required",
                    next_action="Refresh the Sound Archive, then confirm the current disabled-recording count.",
                )
            expected_count = int(expected_counts[0])
            try:
                store = self._deletion_usage_store()
                with store._locked():
                    with self.server.library._lock:
                        usage_counts = self._checked_deletion_usage_counts(store)
                        assets = self.server.library.list_assets()
                        eligible = self._delete_eligible_assets(assets, usage_counts)
                        if len(eligible) != expected_count:
                            return self._send_error(
                                409,
                                "The eligible disabled-recording count changed; no recordings were deleted.",
                                code="deletion_eligibility_changed",
                                next_action="Close this confirmation, refresh the Sound Archive, and review the updated count before trying again.",
                            )
                        eligible_ids = {asset["id"] for asset in eligible}
                        skipped = []
                        deleted = []
                        failures = []
                        cleanup_warnings = []

                        for asset in assets:
                            if asset.get("enabled") is not False:
                                continue
                            row = {
                                "asset_id": asset["id"],
                                "title": asset["display_name"],
                                "revision": asset["revision"],
                            }
                            if asset["id"].startswith("core_foley."):
                                skipped.append({
                                    **row,
                                    "reason": "Built-in sound effects can be disabled but not permanently deleted.",
                                })
                                continue
                            if asset["id"] not in eligible_ids:
                                adventure_ids, _ = self._usage_for_asset(
                                    usage_counts, asset["id"]
                                )
                                skipped.append({
                                    **row,
                                    "reason": (
                                        "Used by saved adventure(s): "
                                        + ", ".join(adventure_ids)
                                        if adventure_ids
                                        else "This recording is in use by a saved adventure."
                                    ),
                                })
                                continue
                            try:
                                self.server.library.delete_asset(
                                    asset["id"],
                                    expected_revision=asset["revision"],
                                )
                                deleted.append(row)
                            except AudioLibraryDeletionError as error:
                                if error.committed:
                                    LOG.warning(
                                        "Bulk recording deletion committed with cleanup warning "
                                        "stage=post_commit_cleanup error_type=%s.",
                                        type(error).__name__,
                                    )
                                    deleted.append(row)
                                    cleanup_warnings.append({
                                        **row,
                                        "message": str(error),
                                    })
                                else:
                                    LOG.error(
                                        "Bulk recording deletion failed stage=transaction "
                                        "error_type=%s cause_type=%s.",
                                        type(error).__name__,
                                        type(error.__cause__).__name__
                                        if error.__cause__ is not None
                                        else "none",
                                    )
                                    failures.append({
                                        **row,
                                        "message": str(error),
                                        "next_action": "Keep the remaining recordings unchanged, restart the BooMyers add-on, and check the Support Report.",
                                    })
                            except AudioLibraryConflict as error:
                                failures.append({
                                    **row,
                                    "message": str(error),
                                    "next_action": "Refresh the Sound Archive and review this recording before trying again.",
                                })
                            except AudioLibraryError as error:
                                failures.append({
                                    **row,
                                    "message": str(error),
                                    "next_action": "Keep the recording unchanged and check the Support Report before retrying.",
                                })
                            except OSError as error:
                                LOG.error(
                                    "Bulk recording deletion failed stage=file_cleanup error_type=%s errno=%s.",
                                    type(error).__name__,
                                    error.errno,
                                )
                                failures.append({
                                    **row,
                                    "message": f"Local audio cleanup failed ({type(error).__name__}).",
                                    "next_action": "Restart the BooMyers add-on and check the Support Report before retrying.",
                                })
                        storage = self.server.library.storage_usage()
            except (
                prepared_adventures.PreparedAdventureError,
                ValueError,
            ) as error:
                LOG.error(
                    "Bulk recording deletion stopped before changes stage=asset_usage error_type=%s.",
                    type(error).__name__,
                )
                return self._send_error(
                    503,
                    "Saved-adventure recording use could not be verified, so no recordings were deleted.",
                    code="asset_usage_unavailable",
                    next_action="Restore the prepared-adventure registry, then refresh the Sound Archive before deleting recordings.",
                    stage="asset_usage",
                )
            return self._send_json(200, {
                "complete": not failures and not cleanup_warnings,
                "deleted_count": len(deleted),
                "deleted_recordings": deleted,
                "skipped_count": len(skipped),
                "skipped_recordings": skipped,
                "failed_count": len(failures),
                "failures": failures,
                "cleanup_warnings": cleanup_warnings,
                "storage_usage": storage,
            })

        match = re.fullmatch(rf"/api/assets/({ASSET_ID_PATH_PATTERN})", path)
        if not match:
            return self._send_error(404, "Not found.")
        revision_values = self._query().get("revision", [])
        if (
            len(revision_values) != 1
            or not re.fullmatch(r"[1-9]\d{0,9}", revision_values[0])
        ):
            return self._send_error(
                428,
                "The recording revision is required before permanent deletion.",
                code="recording_revision_required",
                next_action="Refresh the recording details, then confirm deletion of the displayed revision.",
            )
        asset_id = match.group(1)
        expected_revision = int(revision_values[0])
        asset = self.server.library.get_asset(asset_id)
        if asset is None:
            return self._send_error(404, "Recording not found.")
        if asset["revision"] != expected_revision:
            return self._send_error(
                409,
                "This recording changed in another session. Reload it before deleting.",
                code="recording_changed",
                next_action="Refresh the recording and review its current revision before deleting it.",
            )
        if asset_id.startswith("core_foley."):
            return self._send_error(
                409,
                "Built-in sound effects can be disabled but not permanently deleted.",
                code="protected_core_recording",
                next_action="Disable this built-in sound effect instead; it is protected from permanent deletion.",
            )
        try:
            store = self._deletion_usage_store()
            with store._locked():
                with self.server.library._lock:
                    asset = self.server.library.get_asset(asset_id)
                    if asset is None:
                        return self._send_error(404, "Recording not found.")
                    if asset["revision"] != expected_revision:
                        return self._send_error(
                            409,
                            "This recording changed in another session. Reload it before deleting.",
                            code="recording_changed",
                            next_action="Refresh the recording and review its current revision before deleting it.",
                        )
                    if asset_id.startswith("core_foley."):
                        return self._send_error(
                            409,
                            "Built-in sound effects can be disabled but not permanently deleted.",
                            code="protected_core_recording",
                            next_action="Disable this built-in sound effect instead; it is protected from permanent deletion.",
                        )
                    usage_counts = self._checked_deletion_usage_counts(store)
                    adventure_ids, usage_count = self._usage_for_asset(
                        usage_counts, asset_id
                    )
                    if usage_count or adventure_ids:
                        named_adventures = ", ".join(adventure_ids)
                        return self._send_error(
                            409,
                            (
                                "This recording is in use by saved adventure(s): "
                                + named_adventures
                                + "."
                            ),
                            code="recording_in_use",
                            next_action=(
                                "Remove or replace this recording in saved adventure(s) "
                                + named_adventures
                                + ", re-import those adventures, then refresh the Sound Archive."
                            ),
                        )
                    try:
                        deleted_asset = self.server.library.delete_asset(
                            asset_id,
                            expected_revision=expected_revision,
                        )
                        cleanup_warning = ""
                    except AudioLibraryDeletionError as error:
                        if error.committed:
                            LOG.warning(
                                "Recording deletion committed with cleanup warning "
                                "stage=post_commit_cleanup error_type=%s.",
                                type(error).__name__,
                            )
                        else:
                            LOG.error(
                                "Recording deletion failed stage=transaction "
                                "error_type=%s cause_type=%s.",
                                type(error).__name__,
                                type(error.__cause__).__name__
                                if error.__cause__ is not None
                                else "none",
                            )
                        if not error.committed:
                            return self._send_error(
                                500,
                                str(error),
                                code="recording_delete_failed",
                                next_action="The recording was not removed. Preserve the audio library, restart the BooMyers add-on, and check the Support Report before retrying.",
                            )
                        deleted_asset = asset
                        cleanup_warning = str(error)
                    except AudioLibraryConflict as error:
                        return self._send_error(
                            409,
                            str(error),
                            code="recording_changed",
                            next_action="Refresh the recording details before confirming deletion again.",
                        )
                    except AudioLibraryError as error:
                        return self._send_error(
                            503,
                            "The recording could not be safely removed from the catalogue.",
                            code="recording_delete_failed",
                            next_action="Keep the audio library unchanged and check the Support Report before retrying.",
                        )
                    except OSError as error:
                        return _library_io_error(self, error)
        except (
            prepared_adventures.PreparedAdventureError,
            ValueError,
            OSError,
        ) as error:
            LOG.error(
                "Recording deletion stopped before changes stage=asset_usage error_type=%s.",
                type(error).__name__,
            )
            return self._send_error(
                503,
                "Saved-adventure recording use could not be verified, so this recording was not deleted.",
                code="asset_usage_unavailable",
                next_action="Restore the prepared-adventure registry, then refresh the Sound Archive before deleting recordings.",
                stage="asset_usage",
            )
        result = {
            "deleted": True,
            "asset_id": deleted_asset["id"],
            "title": deleted_asset["display_name"],
            "revision": deleted_asset["revision"],
            "storage_usage": self.server.library.storage_usage(),
        }
        if cleanup_warning:
            result["cleanup_warning"] = cleanup_warning
            result["next_action"] = "The recording is no longer in the catalogue. Restart the BooMyers add-on and check the Support Report for remaining temporary files."
        return self._send_json(200, result)


def create_server(
    address,
    library,
    engine,
    options,
    max_upload_bytes=MAX_UPLOAD_BYTES,
    trusted_proxy_ip=SUPERVISOR_INGRESS_IP,
    preparation_manager=None,
    delivery_journal=None,
    delivery_dispatcher=None,
    mobile_notification_dispatcher=None,
    silent_test_lock=None,
    silent_test_delivery_active=None,
    batch_producer=None,
):
    return AudioLibraryManagementServer(
        address,
        AudioLibraryManagementHandler,
        library=library,
        engine=engine,
        options=options,
        max_upload_bytes=max_upload_bytes,
        trusted_proxy_ip=trusted_proxy_ip,
        preparation_manager=preparation_manager,
        delivery_journal=delivery_journal,
        delivery_dispatcher=delivery_dispatcher,
        mobile_notification_dispatcher=mobile_notification_dispatcher,
        silent_test_lock=silent_test_lock,
        silent_test_delivery_active=silent_test_delivery_active,
        batch_producer=batch_producer,
    )


__all__ = [
    "AudioLibraryManagementHandler",
    "AudioLibraryManagementServer",
    "create_server",
]
