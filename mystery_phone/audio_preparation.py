"""Owner-initiated, resumable preparation of local audio collections."""

import copy
import html
import io
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave

if __package__:
    from .audio_collections import collection_manifest, operator_phrase_manifest
    from .audio_library import (
        ASSET_ID_PATTERN,
        AudioLibraryError,
        AudioStorageLow,
        MAX_UPLOAD_BYTES,
        _pcm_wav_bytes,
        _procedural_samples,
        reusable_speech_text_sha256,
    )
else:
    from audio_collections import collection_manifest, operator_phrase_manifest
    from audio_library import (
        ASSET_ID_PATTERN,
        AudioLibraryError,
        AudioStorageLow,
        MAX_UPLOAD_BYTES,
        _pcm_wav_bytes,
        _procedural_samples,
        reusable_speech_text_sha256,
    )


LOG = logging.getLogger("boomyers_audio_preparation")
JOB_SCHEMA_VERSION = 1
TTS_MAX_ATTEMPTS = 4
MAX_COLLECTION_ITEMS = 300
MAX_SPEECH_REQUEST_BUDGET = 1000
MAX_SOURCE_CANDIDATES = 5
SOURCE_TIMEOUT_SECONDS = 20
SOURCE_USER_AGENT = (
    "BooMyersManorMysteryPhone/1.0 "
    "(owner-initiated local audio preparation; Wikimedia Commons API)"
)
WIKIMEDIA_API_URL = "https://commons.wikimedia.org/w/api.php"
WIKIMEDIA_API_HOST = "commons.wikimedia.org"
WIKIMEDIA_FILE_HOST = "upload.wikimedia.org"
_REDIRECT_CODES = {301, 302, 303, 307, 308}
_UNSUPPORTED_MEDIA_TERMS = re.compile(
    r"\b(?:soundtrack|official\s+theme|theme\s+song|ost|resident\s+evil|"
    r"silent\s+hill|murdoch\s+mysteries|save\s+santa|commercial\s+theme|"
    r"game\s+audio|film\s+audio|movie\s+audio|television\s+theme)\b",
    re.IGNORECASE,
)


class AudioPreparationError(ValueError):
    """A safe, user-visible audio preparation error."""


class SourceAcquisitionError(AudioPreparationError):
    """A curated source could not provide a usable, properly licensed file."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _plain_metadata(value, maximum=300):
    if not isinstance(value, str):
        return ""
    value = re.sub(r"<[^>]*>", " ", html.unescape(value))
    value = " ".join(value.split())
    return value[:maximum]


def _license_kind(short_name):
    normalized = re.sub(r"[^a-z0-9]+", " ", str(short_name or "").casefold()).split()
    tokens = set(normalized)
    if tokens.intersection({"nc", "nd", "sa", "noncommercial", "noderivatives"}):
        return None
    if "cc0" in tokens or {"public", "domain"}.issubset(tokens) or tokens in (
        {"pd"},
        {"pdm"},
    ):
        return "public domain / CC0"
    if len(normalized) >= 2 and normalized[:2] == ["cc", "by"]:
        return str(short_name).strip()
    return None


class WikimediaCommonsSource:
    """Bounded Commons API adapter; never follows redirects outside its allowlist."""

    def __init__(self, opener=None, timeout=SOURCE_TIMEOUT_SECONDS, request_interval=1.0):
        self.opener = opener or urllib.request.build_opener(_NoRedirect)
        self.timeout = float(timeout)
        self.request_interval = max(0.0, float(request_interval))
        self._request_lock = threading.Lock()
        self._last_request = 0.0

    @staticmethod
    def _validate_url(url, allowed_host):
        try:
            parts = urllib.parse.urlsplit(url)
            port = parts.port
        except (TypeError, ValueError):
            raise SourceAcquisitionError("The audio source returned an invalid URL.") from None
        if (
            parts.scheme != "https"
            or parts.hostname != allowed_host
            or parts.username is not None
            or parts.password is not None
            or port not in (None, 443)
            or parts.fragment
        ):
            raise SourceAcquisitionError("The audio source URL is outside the approved host.")
        return parts

    def _rate_limit(self):
        with self._request_lock:
            delay = self.request_interval - (time.monotonic() - self._last_request)
            if delay > 0:
                time.sleep(delay)
            self._last_request = time.monotonic()

    def _get_bytes(self, url, allowed_host, maximum_bytes):
        current_url = url
        for _ in range(4):
            self._validate_url(current_url, allowed_host)
            self._rate_limit()
            request = urllib.request.Request(
                current_url,
                headers={
                    "Accept": "application/json, audio/*;q=0.9, */*;q=0.1",
                    "User-Agent": SOURCE_USER_AGENT,
                },
                method="GET",
            )
            try:
                response = self.opener.open(request, timeout=self.timeout)
            except urllib.error.HTTPError as error:
                if error.code not in _REDIRECT_CODES:
                    raise SourceAcquisitionError(
                        f"The audio source returned HTTP {error.code}."
                    ) from None
                location = error.headers.get("Location")
                if not location:
                    raise SourceAcquisitionError(
                        "The audio source returned an invalid redirect."
                    ) from None
                current_url = urllib.parse.urljoin(current_url, location)
                self._validate_url(current_url, allowed_host)
                continue
            except (OSError, urllib.error.URLError, TimeoutError) as error:
                raise SourceAcquisitionError(
                    f"The audio source could not be reached ({type(error).__name__})."
                ) from None
            try:
                self._validate_url(response.geturl(), allowed_host)
                status = response.getcode()
                if status < 200 or status >= 300:
                    raise SourceAcquisitionError(
                        f"The audio source returned HTTP {status}."
                    )
                content = response.read(maximum_bytes + 1)
            finally:
                response.close()
            if len(content) > maximum_bytes:
                raise SourceAcquisitionError("The source file exceeds the audio size limit.")
            if not content:
                raise SourceAcquisitionError("The audio source returned an empty file.")
            return content
        raise SourceAcquisitionError("The audio source redirected too many times.")

    @staticmethod
    def _license_metadata(extmetadata):
        if not isinstance(extmetadata, dict):
            return None

        def metadata_value(key, maximum=300):
            entry = extmetadata.get(key)
            if not isinstance(entry, dict):
                return ""
            return _plain_metadata(entry.get("value", ""), maximum)

        short_name = metadata_value("LicenseShortName", 80)
        license_kind = _license_kind(short_name)
        if not license_kind:
            return None
        license_url = metadata_value("LicenseUrl", 180)
        licence = short_name or license_kind
        if license_url.startswith("https://") and len(licence) + len(license_url) + 3 <= 200:
            licence = f"{licence} ({license_url})"
        artist = metadata_value("Artist", 200)
        credit = metadata_value("Credit", 200)
        if license_kind != "public domain / CC0" and not (artist or credit):
            return None
        return {
            "licence": licence[:200],
            "attribution": (
                artist or credit or "Public-domain Wikimedia Commons recording"
            )[:300],
            "license_kind": license_kind,
        }

    def _search_candidates(self, query):
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise SourceAcquisitionError("The curated source query is invalid.")
        parameters = urllib.parse.urlencode(
            {
                "action": "query",
                "format": "json",
                "formatversion": 2,
                "generator": "search",
                "gsrsearch": f"filetype:audio {query.strip()}",
                "gsrnamespace": 6,
                "gsrlimit": MAX_SOURCE_CANDIDATES,
                "prop": "imageinfo",
                "iiprop": "url|extmetadata|mime|size",
            }
        )
        response = self._get_bytes(
            f"{WIKIMEDIA_API_URL}?{parameters}",
            WIKIMEDIA_API_HOST,
            2 * 1024 * 1024,
        )
        try:
            data = json.loads(response.decode("utf-8"))
            pages = data.get("query", {}).get("pages", [])
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            raise SourceAcquisitionError(
                "The audio source returned invalid catalogue metadata."
            ) from None
        if not isinstance(pages, list):
            raise SourceAcquisitionError(
                "The audio source returned invalid catalogue metadata."
            )
        return pages

    @staticmethod
    def _page_url(page):
        title = page.get("title", "")
        if isinstance(title, str) and title.startswith("File:"):
            slug = urllib.parse.quote(title.replace(" ", "_"), safe=":_().,")
            return f"https://commons.wikimedia.org/wiki/{slug}"
        page_id = page.get("pageid")
        if isinstance(page_id, int) and page_id > 0:
            return f"https://commons.wikimedia.org/?curid={page_id}"
        return "https://commons.wikimedia.org/"

    def acquire(self, asset, library):
        if asset.get("category") in {"music", "musical_transition"}:
            raise SourceAcquisitionError(
                "Music requires separate composition and recording rights review."
            )
        pages = self._search_candidates(asset.get("source_query"))
        eligible = []
        for page in pages:
            if not isinstance(page, dict):
                continue
            title = page.get("title", "")
            if not isinstance(title, str) or _UNSUPPORTED_MEDIA_TERMS.search(title):
                continue
            imageinfo = page.get("imageinfo")
            if not isinstance(imageinfo, list) or not imageinfo:
                continue
            info = imageinfo[0]
            if not isinstance(info, dict):
                continue
            metadata = info.get("extmetadata", {})
            if not isinstance(metadata, dict):
                metadata = {}
            descriptive_text = " ".join(
                [
                    title,
                    _plain_metadata(
                        (metadata.get("ImageDescription") or {}).get("value", ""),
                        500,
                    ),
                    _plain_metadata(
                        (metadata.get("ObjectName") or {}).get("value", ""),
                        200,
                    ),
                ]
            )
            if _UNSUPPORTED_MEDIA_TERMS.search(descriptive_text):
                continue
            mime = str(info.get("mime", "")).lower()
            file_url = info.get("url")
            if not isinstance(file_url, str):
                continue
            url_parts = self._validate_url(file_url, WIKIMEDIA_FILE_HOST)
            filename = Path(urllib.parse.unquote(url_parts.path)).name
            extension = Path(filename).suffix.lower()
            if extension == ".oga":
                extension = ".ogg"
                filename = f"{Path(filename).stem}.ogg"
            if extension not in {".wav", ".mp3", ".ogg", ".flac", ".m4a"}:
                continue
            if mime and not mime.startswith("audio/"):
                continue
            licence = self._license_metadata(info.get("extmetadata", {}))
            if not licence:
                continue
            eligible.append((page, info, filename, licence))
        if not eligible:
            raise SourceAcquisitionError(
                "No candidate matched the curated query and approved licence allowlist."
            )

        rejected = 0
        for page, info, filename, licence in eligible:
            try:
                content = self._get_bytes(
                    info["url"], WIKIMEDIA_FILE_HOST, MAX_UPLOAD_BYTES
                )
                technical = library.validate_audio_candidate(content, filename)
                limits = asset.get("suggested_duration_limits", {})
                duration = technical["duration_seconds"]
                if (
                    duration < float(limits.get("minimum_seconds", 0.0))
                    or duration > float(limits.get("maximum_seconds", 600.0))
                ):
                    raise AudioLibraryError(
                        "The recording is outside the curated duration limits."
                    )
                if technical.get("quality", {}).get("status") != "valid":
                    raise AudioLibraryError(
                        "The telephone derivative needs audio-quality review."
                    )
            except (AudioLibraryError, SourceAcquisitionError):
                rejected += 1
                continue
            source_url = self._page_url(page)
            if len(source_url) > 176:
                page_id = page.get("pageid")
                source_url = (
                    f"https://commons.wikimedia.org/?curid={page_id}"
                    if isinstance(page_id, int) and page_id > 0
                    else "https://commons.wikimedia.org/"
                )
            source = f"Wikimedia Commons: {source_url}"
            attribution = licence["attribution"]
            return {
                "content": content,
                "filename": filename,
                "source": source[:200],
                "attribution": attribution,
                "licence": licence["licence"],
                "technical_metadata": technical,
            }
        raise SourceAcquisitionError(
            f"No licensed candidate passed audio validation ({rejected} rejected)."
        )


def _asset_metadata(asset, source=None):
    source = source or {}
    return {
        "display_name": asset["display_name"],
        "category": asset["category"],
        "themes": asset.get("themes", []),
        "characters": asset.get("characters", []),
        "interpretations": asset.get("interpretations", []),
        "description": asset["description"],
        "intended_use": asset["intended_use"],
        "prohibited_uses": asset.get("prohibited_uses", []),
        "default_gain_db": asset.get("default_gain_db", -18.0),
        "loop_suitable": asset.get("loop_suitable", False),
        "fade_preferences": asset.get(
            "fade_preferences", {"in_seconds": 0.05, "out_seconds": 0.1}
        ),
        "speech_overlap_behavior": asset.get(
            "speech_overlap_behavior", "between_dialogue_only"
        ),
        "puzzle_safety": asset.get("puzzle_safety", "not_verified"),
        "suggested_duration_limits": asset.get(
            "suggested_duration_limits", {"minimum_seconds": 0.0, "maximum_seconds": 600.0}
        ),
        "alternative_group": asset.get("alternative_group", ""),
        "selection_weight": asset.get("selection_weight", 1.0),
        "source": source.get("source", "Original local procedural audio"),
        "attribution": source.get(
            "attribution",
            "Generated by BooMyers Mystery Phone's original procedural renderer.",
        ),
        "licence": source.get(
            "licence", "Original procedural audio; no third-party recording or composition."
        ),
        "owner_supplied": False,
    }


def _audio_is_usable(asset, library=None):
    technical = asset.get("technical_metadata", {})
    if (
        technical.get("validation_status") != "valid"
        or technical.get("telephone_conversion_status") != "valid"
    ):
        return False
    quality = technical.get("quality", {}).get("status")
    if quality not in {None, "valid"}:
        return False
    if library is None:
        return True
    try:
        path = library._safe_path(asset["telephone_file_reference"])
        return path.is_file() and path.stat().st_size > 44
    except (AudioLibraryError, OSError, KeyError, TypeError):
        return False


def prepare_operator_phrase(library, engine, phrase):
    """Synthesize and persist one exact, stable Operator phrase."""
    text = engine.clean_spoken(phrase["text"])
    if text != phrase["text"]:
        raise AudioPreparationError(
            "A built-in Operator phrase changed during speech validation."
        )
    asset_id = phrase["id"]
    if not ASSET_ID_PATTERN.fullmatch(asset_id):
        raise AudioPreparationError("The Operator phrase manifest has an invalid asset ID.")
    existing = library.get_asset(asset_id)
    if existing:
        expected_hash = reusable_speech_text_sha256(text)
        if (
            existing.get("speech_text_sha256") == expected_hash
            and existing.get("speech_voice") == "Kore"
            and _audio_is_usable(existing, library)
        ):
            return existing
        raise AudioPreparationError(
            "An existing recording uses this stable phrase ID; it was not overwritten."
        )
    matching = library.find_reusable_speech(text, voice="Kore")
    if matching and _audio_is_usable(matching, library):
        return matching

    api_key = engine.get_api_key()
    pcm = engine.gemini_tts_pcm24k(
        text,
        engine.OPERATOR_VOICE,
        engine.OPERATOR_STYLE,
        api_key,
        max_attempts=TTS_MAX_ATTEMPTS,
    )
    if not pcm or len(pcm) % 2:
        raise AudioPreparationError(
            "The Operator voice did not produce valid speech audio."
        )
    audio_stream = io.BytesIO()
    with wave.open(audio_stream, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(24000)
        wav_file.writeframes(pcm)
    speech_text_hash = reusable_speech_text_sha256(text)
    metadata = {
        "display_name": phrase["display_name"],
        "category": "reusable_speech",
        "themes": [],
        "characters": [],
        "description": "Original reusable Operator wording in the exclusive Kore voice.",
        "intended_use": (
            f"Use only for {phrase['speech_key'].replace('_', ' ')} "
            "when the exact wording is appropriate."
        ),
        "speech_overlap_behavior": "never_overlap_dialogue",
        "default_gain_db": -3.0,
        "loop_suitable": False,
        "source": "Gemini TTS, prepared only by an explicitly approved local batch",
        "attribution": "Generated using the configured Gemini TTS model.",
        "licence": "Owner-managed generated recording; review applicable provider terms.",
        "owner_supplied": False,
        "speech_key": phrase["speech_key"],
        "speech_text_sha256": speech_text_hash,
        "speech_text": text,
        "speech_voice": engine.OPERATOR_VOICE,
    }
    return library.add_recording(
        asset_id, audio_stream.getvalue(), f"{asset_id}.wav", metadata
    )


class AudioPreparationManager:
    """Persist and execute explicitly requested collection and speech batches."""

    def __init__(
        self,
        library,
        engine,
        source=None,
        request_interval=1.0,
    ):
        self.library = library
        self.engine = engine
        self.source = source or WikimediaCommonsSource(
            request_interval=request_interval
        )
        self.root = library.root / "preparation"
        self.root.mkdir(parents=True, exist_ok=True)
        self.jobs_path = self.root / "jobs.v1.json"
        self._lock = threading.RLock()
        self._active_job_id = None
        self._jobs = self._load_jobs()
        changed = False
        for job in self._jobs.values():
            for item in job.get("items", []):
                if item.get("status") == "running":
                    item["status"] = "pending"
                    item["error"] = (
                        "The item was interrupted by a restart; it remains resumable."
                    )
                    changed = True
            if job.get("status") in {"queued", "running"}:
                job["status"] = "paused"
                job["updated_at"] = self._now()
                job["message"] = "Preparation was interrupted; resume it explicitly."
                changed = True
        if changed:
            self._save_jobs()

    @staticmethod
    def _now():
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def _load_jobs(self):
        if not self.jobs_path.exists():
            return {}
        try:
            with self.jobs_path.open("r", encoding="utf-8") as source_file:
                data = json.load(source_file)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AudioPreparationError("Saved audio preparation jobs cannot be read.") from error
        if (
            not isinstance(data, dict)
            or data.get("schema_version") != JOB_SCHEMA_VERSION
            or not isinstance(data.get("jobs"), list)
        ):
            raise AudioPreparationError("Saved audio preparation jobs have an unsupported schema.")
        jobs = {}
        for job in data["jobs"]:
            if not isinstance(job, dict) or not re.fullmatch(
                r"[a-f0-9]{32}", str(job.get("id", ""))
            ):
                raise AudioPreparationError("Saved audio preparation job data is invalid.")
            if not isinstance(job.get("items"), list) or any(
                not isinstance(item, dict) for item in job["items"]
            ):
                raise AudioPreparationError("Saved audio preparation job items are invalid.")
            if job["id"] in jobs:
                raise AudioPreparationError("Saved audio preparation jobs contain duplicate IDs.")
            jobs[job["id"]] = job
        return jobs

    def _save_jobs(self):
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".jobs-", suffix=".tmp", dir=self.root
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as job_file:
                json.dump(
                    {
                        "schema_version": JOB_SCHEMA_VERSION,
                        "jobs": list(self._jobs.values()),
                    },
                    job_file,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                job_file.write("\n")
                job_file.flush()
                os.fsync(job_file.fileno())
            os.replace(temporary_name, self.jobs_path)
            directory_fd = os.open(self.root, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            try:
                os.remove(temporary_name)
            except FileNotFoundError:
                pass

    @staticmethod
    def _valid_existing_ids(library):
        return {
            asset["id"]: asset
            for asset in library.list_assets(include_disabled=True)
        }

    def collection_plan(self, collection_id):
        collections = collection_manifest()
        collection = collections.get(collection_id)
        if not collection:
            raise AudioPreparationError("The requested audio collection does not exist.")
        existing = self._valid_existing_ids(self.library)
        items = []
        for spec in collection.get("assets", []):
            asset_id = spec.get("id")
            if not isinstance(asset_id, str) or not ASSET_ID_PATTERN.fullmatch(asset_id):
                raise AudioPreparationError("The audio collection contains an invalid asset ID.")
            installed = existing.get(asset_id)
            if installed:
                usable = _audio_is_usable(installed, self.library)
                state = "already_present" if usable and installed["enabled"] else (
                    "disabled_existing" if usable else "existing_needs_review"
                )
                reason = "The stable asset ID already exists and will not be overwritten."
            elif spec.get("source_kind") == "local_procedural":
                state = "ready_procedural"
                reason = ""
            elif spec.get("source_kind") == "manual_rights_review":
                state = "rights_review_required"
                reason = (
                    "Composition and recording rights must be verified separately; "
                    "automatic acquisition is disabled."
                )
            elif spec.get("category") in {"music", "musical_transition"}:
                state = "rights_review_required"
                reason = (
                    "Music is not downloaded from recording-only licences; "
                    "composition rights require separate verification."
                )
            elif spec.get("source_kind") == "wikimedia_commons":
                state = "source_pending"
                reason = "The individual file and licence are verified during owner-initiated preparation."
            else:
                state = "unsupported_source"
                reason = "No approved preparation adapter is configured for this source."
            items.append(
                {
                    "id": asset_id,
                    "display_name": spec.get("display_name", asset_id),
                    "category": spec.get("category", "ambience"),
                    "source_kind": spec.get("source_kind", "unknown"),
                    "source_status": spec.get("source_status", ""),
                    "source_query": spec.get("source_query", ""),
                    "description": spec.get("description", ""),
                    "intended_use": spec.get("intended_use", ""),
                    "licence_requirement": spec.get("licence_requirement", ""),
                    "themes": spec.get("themes", []),
                    "characters": spec.get("characters", []),
                    "state": state,
                    "reason": reason,
                }
            )
        theme_ids = set(collection.get("theme_ids", []))
        explicit_ids = set(collection.get("existing_asset_ids", []))
        eligible_existing = []
        for asset in existing.values():
            if not asset.get("enabled") or not _audio_is_usable(asset, self.library):
                continue
            if asset["id"] in explicit_ids or (
                theme_ids
                and (
                    not asset.get("themes")
                    or theme_ids.intersection(asset.get("themes", []))
                )
            ):
                eligible_existing.append(
                    {
                        "id": asset["id"],
                        "display_name": asset["display_name"],
                        "category": asset["category"],
                        "themes": asset["themes"],
                    }
                )
        counts = {
            "manifest_assets": len(items),
            "existing_valid_assets": sum(
                item["state"] == "already_present" for item in items
            ),
            "eligible_existing_recordings": len(eligible_existing),
            "missing_recordings": sum(
                item["state"] in {"ready_procedural", "source_pending"}
                for item in items
            ),
            "procedural_ready": sum(
                item["state"] == "ready_procedural" for item in items
            ),
            "awaiting_source_verification": sum(
                item["state"] == "source_pending" for item in items
            ),
            "rights_review_required": sum(
                item["state"] == "rights_review_required" for item in items
            ),
            "disabled_existing": sum(
                item["state"] == "disabled_existing" for item in items
            ),
            "existing_needs_review": sum(
                item["state"] == "existing_needs_review" for item in items
            ),
        }
        return {
            "id": collection["id"],
            "name": collection["name"],
            "description": collection["description"],
            "manifest_version": collection.get("manifest_version", 1),
            "counts": counts,
            "eligible_existing_recordings": eligible_existing,
            "assets": items,
        }

    def collection_plans(self):
        collections = collection_manifest()
        ordered = sorted(
            collections.values(),
            key=lambda item: (item.get("priority", 99), item["id"]),
        )
        result = []
        for collection in ordered:
            plan = self.collection_plan(collection["id"])
            result.append(
                {
                    "id": plan["id"],
                    "name": plan["name"],
                    "description": plan["description"],
                    "manifest_version": plan["manifest_version"],
                    "counts": plan["counts"],
                    "priority": collection.get("priority", 99),
                }
            )
        return result

    def speech_batch_plan(self):
        existing = self._valid_existing_ids(self.library)
        by_phrase = {}
        for asset in existing.values():
            if (
                asset.get("category") == "reusable_speech"
                and asset.get("speech_voice") == "Kore"
            ):
                by_phrase.setdefault(asset.get("speech_text_sha256"), []).append(asset)
        items = []
        for phrase in operator_phrase_manifest():
            digest = reusable_speech_text_sha256(phrase["text"])
            matches = by_phrase.get(digest, [])
            valid = next(
                (
                    asset for asset in matches
                    if asset.get("enabled") and _audio_is_usable(asset, self.library)
                ),
                None,
            )
            disabled = next(
                (
                    asset for asset in matches
                    if not asset.get("enabled") and _audio_is_usable(asset, self.library)
                ),
                None,
            )
            needs_review = next(
                (asset for asset in matches if not _audio_is_usable(asset, self.library)),
                None,
            )
            items.append(
                {
                    **phrase,
                    "state": (
                        "already_present"
                        if valid
                        else "disabled_existing"
                        if disabled
                        else "existing_needs_review"
                        if needs_review
                        else "missing"
                    ),
                    "existing_asset_id": (
                        valid["id"]
                        if valid
                        else disabled["id"]
                        if disabled
                        else needs_review["id"]
                        if needs_review
                        else None
                    ),
                }
            )
        missing = sum(item["state"] == "missing" for item in items)
        return {
            "total_phrases": len(items),
            "existing_valid": sum(
                item["state"] == "already_present" for item in items
            ),
            "disabled_existing": sum(
                item["state"] == "disabled_existing" for item in items
            ),
            "existing_needs_review": sum(
                item["state"] == "existing_needs_review" for item in items
            ),
            "missing": missing,
            "expected_provider_requests": missing,
            "maximum_provider_requests": missing * TTS_MAX_ATTEMPTS,
            "maximum_attempts_per_phrase": TTS_MAX_ATTEMPTS,
            "cost_estimate": None,
            "cost_estimate_note": (
                "No verified unit price is available for the configured Gemini TTS "
                "model and project. Check current provider pricing before approval; "
                "this preview makes no paid requests."
            ),
            "items": items,
        }

    def list_jobs(self):
        with self._lock:
            return [
                self._public_job(job)
                for job in sorted(
                    self._jobs.values(),
                    key=lambda item: item.get("created_at", ""),
                    reverse=True,
                )
            ]

    @staticmethod
    def _public_job(job):
        result = copy.deepcopy(job)
        for item in result.get("items", []):
            item.pop("spec", None)
            item.pop("phrase", None)
        return result

    def get_job(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r"[a-f0-9]{32}", job_id):
            return None
        with self._lock:
            job = self._jobs.get(job_id)
            return self._public_job(job) if job else None

    def _active_jobs(self):
        return any(
            job.get("status") in {"queued", "running"}
            for job in self._jobs.values()
        )

    def _ensure_idle(self):
        if self._active_job_id or self._active_jobs():
            raise AudioPreparationError(
                "Another audio preparation job is active; resume this job later."
            )

    def _launch(self, job_id):
        with self._lock:
            self._ensure_idle()
            job = self._jobs[job_id]
            job["status"] = "queued"
            job["cancel_requested"] = False
            job["updated_at"] = self._now()
            job["message"] = "Waiting for the local audio preparation worker."
            self._active_job_id = job_id
            self._save_jobs()
        worker = threading.Thread(
            target=self._run_job,
            args=(job_id,),
            name=f"audio-preparation-{job_id[:8]}",
            daemon=True,
        )
        try:
            worker.start()
        except RuntimeError as error:
            with self._lock:
                self._active_job_id = None
                self._jobs[job_id]["status"] = "paused"
                self._jobs[job_id]["message"] = "The background worker could not start."
                self._save_jobs()
            raise AudioPreparationError("The audio preparation worker could not start.") from error

    def start_collection(self, collection_id):
        collection = collection_manifest().get(collection_id)
        if not collection:
            raise AudioPreparationError("The requested audio collection does not exist.")
        if len(collection.get("assets", [])) > MAX_COLLECTION_ITEMS:
            raise AudioPreparationError("The audio collection exceeds its preparation limit.")
        existing = self._valid_existing_ids(self.library)
        items = []
        for spec in collection.get("assets", []):
            state = "existing" if spec["id"] in existing else (
                "blocked"
                if spec.get("source_kind") == "manual_rights_review"
                or spec.get("category") in {"music", "musical_transition"}
                else "pending"
            )
            reason = (
                "Existing stable asset IDs are never overwritten."
                if state == "existing"
                else "Separate composition and recording rights review is required."
                if state == "blocked"
                else ""
            )
            items.append(
                {
                    "asset_id": spec["id"],
                    "status": state,
                    "attempt_count": 0,
                    "error": reason or None,
                    "spec": copy.deepcopy(spec),
                }
            )
        job_id = uuid.uuid4().hex
        job = {
            "id": job_id,
            "kind": "collection",
            "collection_id": collection_id,
            "collection_name": collection["name"],
            "manifest_version": collection.get("manifest_version", 1),
            "status": "created",
            "created_at": self._now(),
            "updated_at": self._now(),
            "cancel_requested": False,
            "message": "",
            "items": items,
        }
        with self._lock:
            if any(item["status"] == "pending" for item in items):
                self._ensure_idle()
            self._jobs[job_id] = job
            self._save_jobs()
            if any(item["status"] == "pending" for item in items):
                self._launch(job_id)
            else:
                job["status"] = "completed"
                self._save_jobs()
        return self.get_job(job_id)

    def start_speech_batch(
        self, max_approved_requests, confirm_paid_synthesis=False
    ):
        if confirm_paid_synthesis is not True:
            raise AudioPreparationError(
                "Explicit confirmation is required before paid speech preparation."
            )
        if (
            type(max_approved_requests) is not int
            or max_approved_requests < TTS_MAX_ATTEMPTS
            or max_approved_requests > MAX_SPEECH_REQUEST_BUDGET
        ):
            raise AudioPreparationError(
                f"Approve between {TTS_MAX_ATTEMPTS} and "
                f"{MAX_SPEECH_REQUEST_BUDGET} maximum provider attempts."
            )
        plan = self.speech_batch_plan()
        if not plan["missing"]:
            raise AudioPreparationError("All enabled built-in Operator phrases are already available.")
        try:
            api_key = self.engine.get_api_key()
            if not api_key:
                raise AudioPreparationError("The configured Gemini API key is unavailable.")
        except (RuntimeError, ValueError) as error:
            raise AudioPreparationError("The configured Gemini API key is unavailable.") from error
        items = []
        for phrase in plan["items"]:
            state = "pending" if phrase["state"] == "missing" else phrase["state"]
            items.append(
                {
                    "asset_id": phrase["id"],
                    "status": state,
                    "attempt_count": 0,
                    "error": None,
                    "phrase": {
                        key: phrase[key]
                        for key in ("id", "speech_key", "display_name", "text", "voice")
                    },
                }
            )
        job_id = uuid.uuid4().hex
        job = {
            "id": job_id,
            "kind": "operator_speech",
            "status": "created",
            "created_at": self._now(),
            "updated_at": self._now(),
            "cancel_requested": False,
            "message": "",
            "approved_request_budget": max_approved_requests,
            "reserved_request_upper_bound": 0,
            "expected_provider_requests": plan["missing"],
            "maximum_provider_requests": plan["maximum_provider_requests"],
            "items": items,
        }
        with self._lock:
            self._ensure_idle()
            self._jobs[job_id] = job
            self._save_jobs()
            self._launch(job_id)
        return self.get_job(job_id)

    def resume_job(
        self,
        job_id,
        additional_max_requests=0,
        confirm_paid_synthesis=False,
    ):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise AudioPreparationError("The requested preparation job does not exist.")
            if job.get("status") in {"queued", "running"}:
                return self._public_job(job)
            if job.get("status") in {"completed", "cancelled"}:
                raise AudioPreparationError("This preparation job cannot be resumed.")
            self._ensure_idle()
            if job.get("kind") == "operator_speech":
                if type(additional_max_requests) is not int or additional_max_requests < 0:
                    raise AudioPreparationError("Additional approved request count is invalid.")
                if additional_max_requests:
                    if confirm_paid_synthesis is not True:
                        raise AudioPreparationError(
                            "Explicit confirmation is required before approving more paid requests."
                        )
                    if (
                        job["approved_request_budget"] + additional_max_requests
                        > MAX_SPEECH_REQUEST_BUDGET
                    ):
                        raise AudioPreparationError(
                            "The speech batch exceeds the maximum approved request budget."
                        )
                    job["approved_request_budget"] += additional_max_requests
                if not any(item["status"] == "pending" for item in job["items"]):
                    raise AudioPreparationError("This job has no pending phrases to resume.")
            elif not any(item["status"] == "pending" for item in job["items"]):
                raise AudioPreparationError("This job has no pending recordings to resume.")
            self._save_jobs()
            self._launch(job_id)
        return self.get_job(job_id)

    def retry_job_item(
        self,
        job_id,
        asset_id,
        additional_max_requests=0,
        confirm_paid_synthesis=False,
    ):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise AudioPreparationError("The requested preparation job does not exist.")
            if job.get("status") in {"queued", "running", "completed", "cancelled"}:
                raise AudioPreparationError("This preparation job cannot retry an item now.")
            self._ensure_idle()
            item = next(
                (
                    current
                    for current in job.get("items", [])
                    if current.get("asset_id") == asset_id
                    and current.get("status") == "failed"
                ),
                None,
            )
            if not item:
                raise AudioPreparationError("That failed item is not available for retry.")
            if job.get("kind") == "operator_speech":
                if (
                    type(additional_max_requests) is not int
                    or additional_max_requests < TTS_MAX_ATTEMPTS
                    or confirm_paid_synthesis is not True
                ):
                    raise AudioPreparationError(
                        f"Retrying speech requires explicit approval for at least "
                        f"{TTS_MAX_ATTEMPTS} additional provider attempts."
                    )
                if (
                    job["approved_request_budget"] + additional_max_requests
                    > MAX_SPEECH_REQUEST_BUDGET
                ):
                    raise AudioPreparationError(
                        "The speech batch exceeds the maximum approved request budget."
                    )
                job["approved_request_budget"] += additional_max_requests
            item["status"] = "pending"
            item["error"] = None
            self._save_jobs()
            self._launch(job_id)
        return self.get_job(job_id)

    def cancel_job(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise AudioPreparationError("The requested preparation job does not exist.")
            if job.get("status") not in {"queued", "running"}:
                raise AudioPreparationError("This preparation job is not active.")
            job["cancel_requested"] = True
            job["updated_at"] = self._now()
            job["message"] = "Cancellation requested; the current item will finish safely."
            self._save_jobs()
            return self._public_job(job)

    def _build_asset(self, spec):
        if spec.get("source_kind") == "local_procedural":
            content = _pcm_wav_bytes(_procedural_samples(spec["id"]))
            source = {
                "source": "Original local procedural recording",
                "attribution": (
                    "Generated by BooMyers Mystery Phone's original procedural renderer."
                ),
                "licence": "Original procedural audio; no third-party recording or composition.",
            }
            filename = f"{spec['id']}.wav"
        elif spec.get("source_kind") == "wikimedia_commons":
            if spec.get("category") in {"music", "musical_transition"}:
                raise SourceAcquisitionError(
                    "Music requires separate composition and recording rights review."
                )
            source = self.source.acquire(spec, self.library)
            content = source.pop("content")
            filename = source.pop("filename")
        else:
            raise AudioPreparationError(
                "The manifest entry has no automatic preparation adapter."
            )
        technical = self.library.validate_audio_candidate(content, filename)
        limits = spec.get("suggested_duration_limits", {})
        if (
            technical["duration_seconds"] < float(limits.get("minimum_seconds", 0.0))
            or technical["duration_seconds"] > float(limits.get("maximum_seconds", 600.0))
        ):
            raise AudioLibraryError("The recording is outside the curated duration limits.")
        if technical.get("quality", {}).get("status") != "valid":
            raise AudioLibraryError("The telephone derivative needs audio-quality review.")
        metadata = _asset_metadata(spec, source)
        return self.library.add_recording(spec["id"], content, filename, metadata)

    def _process_item(self, job_id, item_index):
        with self._lock:
            item = self._jobs[job_id]["items"][item_index]
            spec = copy.deepcopy(item.get("spec"))
            phrase = copy.deepcopy(item.get("phrase"))
            asset_id = item["asset_id"]
        if self.library.get_asset(asset_id):
            return "already_present"
        if phrase:
            asset = prepare_operator_phrase(self.library, self.engine, phrase)
        else:
            asset = self._build_asset(spec)
        return "completed" if _audio_is_usable(asset, self.library) else "needs_review"

    def _run_job(self, job_id):
        try:
            while True:
                with self._lock:
                    job = self._jobs[job_id]
                    if job.get("cancel_requested"):
                        job["status"] = "cancelled"
                        job["updated_at"] = self._now()
                        job["message"] = "Preparation was cancelled between items."
                        self._save_jobs()
                        return
                    pending_index = next(
                        (
                            index
                            for index, item in enumerate(job["items"])
                            if item.get("status") == "pending"
                        ),
                        None,
                    )
                    if pending_index is None:
                        break
                    item = job["items"][pending_index]
                    if job.get("kind") == "operator_speech":
                        reserve = TTS_MAX_ATTEMPTS
                        if (
                            job["reserved_request_upper_bound"] + reserve
                            > job["approved_request_budget"]
                        ):
                            job["status"] = "awaiting_approval"
                            job["updated_at"] = self._now()
                            job["message"] = (
                                "The approved request budget is exhausted; approve more "
                                "attempts before continuing."
                            )
                            self._save_jobs()
                            return
                        job["reserved_request_upper_bound"] += reserve
                    item["status"] = "running"
                    item["attempt_count"] = item.get("attempt_count", 0) + 1
                    item["error"] = None
                    job["status"] = "running"
                    job["updated_at"] = self._now()
                    self._save_jobs()
                try:
                    result = self._process_item(job_id, pending_index)
                    status = result
                    error_message = None
                except (
                    AudioLibraryError,
                    AudioStorageLow,
                    AudioPreparationError,
                    OSError,
                    RuntimeError,
                    ValueError,
                ) as error:
                    status = "failed"
                    if job.get("kind") == "operator_speech":
                        error_message = (
                            "Operator phrase preparation failed "
                            f"({type(error).__name__})."
                        )
                    else:
                        error_message = str(error)[:300] or type(error).__name__
                except Exception as error:
                    LOG.error(
                        "Unexpected audio preparation failure job=%s item=%s type=%s",
                        job_id,
                        self._jobs[job_id]["items"][pending_index]["asset_id"],
                        type(error).__name__,
                    )
                    status = "failed"
                    error_message = (
                        "Unexpected local preparation error: "
                        f"{type(error).__name__}."
                    )
                with self._lock:
                    job = self._jobs[job_id]
                    item = job["items"][pending_index]
                    item["status"] = status
                    item["error"] = error_message
                    job["updated_at"] = self._now()
                    self._save_jobs()
            with self._lock:
                job = self._jobs[job_id]
                if job.get("cancel_requested"):
                    job["status"] = "cancelled"
                    job["message"] = "Preparation was cancelled between items."
                elif any(item["status"] == "pending" for item in job["items"]):
                    job["status"] = "awaiting_approval"
                    job["message"] = "Additional approved requests are required to continue."
                elif any(
                    item["status"] in {"failed", "needs_review"}
                    for item in job["items"]
                ):
                    job["status"] = "completed_with_errors"
                    job["message"] = (
                        "Some items failed or need review; failed items may be retried "
                        "individually."
                    )
                else:
                    job["status"] = "completed"
                    job["message"] = "All eligible preparation items are complete."
                job["updated_at"] = self._now()
                self._save_jobs()
        finally:
            with self._lock:
                if self._active_job_id == job_id:
                    self._active_job_id = None


__all__ = [
    "AudioPreparationError",
    "AudioPreparationManager",
    "SourceAcquisitionError",
    "TTS_MAX_ATTEMPTS",
    "WikimediaCommonsSource",
    "prepare_operator_phrase",
]
