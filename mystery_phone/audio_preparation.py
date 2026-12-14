"""Owner-initiated, resumable preparation of local audio collections."""

import copy
import base64
from email.utils import parsedate_to_datetime
import hashlib
import html
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave

if __package__:
    from .audio_collections import (
        LYRIA_3_CLIP_MODEL,
        LYRIA_3_PRO_MODEL,
        LYRIA_MODEL_PRICES_USD,
        collection_manifest,
        operator_phrase_manifest,
        select_lyria_model,
    )
    from .audio_library import (
        ASSET_ID_PATTERN,
        AudioLibraryError,
        AudioQualityError,
        AudioStorageLow,
        MAX_ASSET_COUNT,
        MAX_CUE_DURATION_SECONDS,
        MAX_UPLOAD_BYTES,
        _pcm_wav_bytes,
        _procedural_samples,
        is_builtin_ringtone,
        reusable_speech_text_sha256,
    )
else:
    from audio_collections import (
        LYRIA_3_CLIP_MODEL,
        LYRIA_3_PRO_MODEL,
        LYRIA_MODEL_PRICES_USD,
        collection_manifest,
        operator_phrase_manifest,
        select_lyria_model,
    )
    from audio_library import (
        ASSET_ID_PATTERN,
        AudioLibraryError,
        AudioQualityError,
        AudioStorageLow,
        MAX_ASSET_COUNT,
        MAX_CUE_DURATION_SECONDS,
        MAX_UPLOAD_BYTES,
        _pcm_wav_bytes,
        _procedural_samples,
        is_builtin_ringtone,
        reusable_speech_text_sha256,
    )


LOG = logging.getLogger("boomyers_audio_preparation")
JOB_SCHEMA_VERSION = 1
TTS_MAX_ATTEMPTS = 4
MAX_COLLECTION_ITEMS = 300
MAX_SPEECH_REQUEST_BUDGET = 1000
MAX_MUSIC_REQUEST_BUDGET = 20
MAX_SOURCE_CANDIDATES = 20
MAX_SOURCE_QUERY_VARIANTS = 3
MAX_SOURCE_DOWNLOAD_ATTEMPTS = 5
MAX_SOURCE_CATEGORIES = 20
MAX_SOURCE_RATE_LIMIT_RETRIES = 3
MAX_SOURCE_RETRY_DELAY_SECONDS = 60.0
SOURCE_AUDIO_EXTENSIONS = frozenset(
    {".wav", ".mp3", ".ogg", ".oga", ".flac", ".m4a"}
)
SOURCE_AUDIO_MIME_EXTENSIONS = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/vnd.wave": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/ogg": ".ogg",
    "application/ogg": ".ogg",
    "application/x-ogg": ".ogg",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
}
SOURCE_TIMEOUT_SECONDS = 20
LYRIA_TIMEOUT_SECONDS = 180
LYRIA_MAX_RESPONSE_BYTES = 16 * 1024 * 1024
LYRIA_MODEL = LYRIA_3_CLIP_MODEL
LYRIA_API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
LYRIA_DOCUMENTATION_URL = "https://ai.google.dev/gemini-api/docs/music-generation"
LYRIA_TERMS_URL = "https://ai.google.dev/gemini-api/terms"
LYRIA_PRICING_URL = "https://ai.google.dev/gemini-api/docs/pricing"
LYRIA_PRICE_PER_CLIP_USD = LYRIA_MODEL_PRICES_USD[LYRIA_3_CLIP_MODEL]
LYRIA_PRICE_PER_PRO_SONG_USD = LYRIA_MODEL_PRICES_USD[LYRIA_3_PRO_MODEL]
LYRIA_PRICING_VERIFIED_DATE = "2026-12-05"
LYRIA_PRICING_VALID_THROUGH_DATE = "2026-12-05"
LYRIA_MODEL_DOCUMENTATION_URLS = {
    LYRIA_3_CLIP_MODEL: "https://ai.google.dev/gemini-api/docs/models/lyria-3-clip-preview",
    LYRIA_3_PRO_MODEL: "https://ai.google.dev/gemini-api/docs/models/lyria-3-pro-preview",
}
SOURCE_USER_AGENT = (
    "BooMyersManorMysteryPhone/1.0 "
    "(owner-initiated local audio preparation; Wikimedia Commons API)"
)
WIKIMEDIA_API_URL = "https://commons.wikimedia.org/w/api.php"
WIKIMEDIA_API_HOST = "commons.wikimedia.org"
WIKIMEDIA_FILE_HOST = "upload.wikimedia.org"
_REDIRECT_CODES = {301, 302, 303, 307, 308}
_USAGE_TOKEN_FIELDS = frozenset({
    "promptTokenCount",
    "candidatesTokenCount",
    "totalTokenCount",
    "cachedContentTokenCount",
    "thoughtsTokenCount",
})
_UNSUPPORTED_MEDIA_TERMS = re.compile(
    r"\b(?:soundtrack|official\s+theme|theme\s+song|ost|resident\s+evil|"
    r"silent\s+hill|murdoch\s+mysteries|save\s+santa|commercial\s+theme|"
    r"game\s+audio|film\s+audio|movie\s+audio|television\s+theme)\b",
    re.IGNORECASE,
)


def _provider_usage_summary(response_data):
    if not isinstance(response_data, dict):
        return None
    usage = response_data.get("usageMetadata")
    if not isinstance(usage, dict):
        usage = response_data.get("usage")
    if not isinstance(usage, dict):
        return None
    summary = {
        key: value
        for key, value in usage.items()
        if key in _USAGE_TOKEN_FIELDS
        and type(value) is int
        and value >= 0
    }
    for field in ("promptTokensDetails", "candidatesTokensDetails"):
        details = usage.get(field)
        if not isinstance(details, list):
            continue
        safe_details = [
            {"modality": item["modality"], "tokenCount": item["tokenCount"]}
            for item in details
            if isinstance(item, dict)
            and isinstance(item.get("modality"), str)
            and type(item.get("tokenCount")) is int
            and item["tokenCount"] >= 0
        ]
        if safe_details:
            summary[field] = safe_details
    return summary or None


class AudioPreparationError(ValueError):
    """A safe, user-visible audio preparation error."""


def _local_gemini_api_key(engine):
    try:
        api_key = engine.get_api_key()
    except (OSError, RuntimeError, ValueError) as error:
        detail = _sanitized_error_message(error, maximum=160)
        raise AudioPreparationError(
            "Gemini API credential lookup failed locally before provider "
            "submission "
            f"({detail or type(error).__name__}). Configure GEMINI_API_KEY "
            "or the local Gemini secret, then retry; no paid request was sent."
        ) from None
    if not isinstance(api_key, str) or not api_key.strip():
        raise AudioPreparationError(
            "The configured Gemini API key is unavailable locally; no paid "
            "request was sent. Configure the local Gemini credential, then retry."
        )
    return api_key


class SourceAcquisitionError(AudioPreparationError):
    """A curated source could not provide a usable, properly licensed file."""

    def __init__(self, message, diagnostics=None):
        self.diagnostics = copy.deepcopy(diagnostics)
        if isinstance(diagnostics, dict):
            message = (
                f"{message} "
                f"[{self._format_diagnostics(diagnostics)}]"
            )
        super().__init__(message)

    @staticmethod
    def _format_diagnostics(diagnostics):
        labels = (
            ("search_results_returned", "search results"),
            (
                "search_results_without_audio_metadata",
                "results without audio metadata",
            ),
            ("audio_candidates_found", "audio candidates"),
            ("candidates_rejected_for_licensing", "licence rejections"),
            ("candidates_rejected_for_relevance", "relevance rejections"),
            (
                "candidates_rejected_for_technical_reasons",
                "technical rejections",
            ),
            ("network_or_api_failures", "network/API failures"),
            ("rate_limit_retries", "rate-limit retries"),
            ("search_cache_hits", "cached searches"),
        )
        summary = "; ".join(
            f"{label}: {diagnostics.get(field, 0)}"
            for field, label in labels
        )
        technical_details = diagnostics.get("technical_rejection_details")
        if isinstance(technical_details, list) and technical_details:
            summary += "; technical rejection details: " + " | ".join(
                str(detail)[:180] for detail in technical_details[:3]
            )
        return summary


class PaidRequestUncertain(SourceAcquisitionError):
    """A paid provider request may have completed but its recording was not retained."""


def _sanitized_error_message(error, maximum=300):
    detail = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(detail, OSError):
        error_code = getattr(detail, "winerror", None)
        code_label = "Windows error" if error_code is not None else "errno"
        if error_code is None:
            error_code = detail.errno
        message = detail.strerror or str(detail) or type(detail).__name__
        if error_code is not None:
            message = f"{code_label} {error_code}: {message}"
    else:
        message = str(detail) or type(error).__name__
    message = re.sub(
        r"(?i)(x-goog-api-key|gemini_api_key|api[_-]?key)\s*[:=]\s*[^\s,;]+",
        r"\1=[REDACTED]",
        message,
    )
    message = re.sub(r"\bAIza[0-9A-Za-z_-]{20,}\b", "[REDACTED]", message)
    message = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [REDACTED]", message)
    home = str(Path.home())
    if home:
        message = message.replace(home, "[home]")
    message = re.sub(
        r"(?i)(?:[a-z]:[\\/]|\\\\)[^\s\"'<>|]+",
        "[path]",
        message,
    )
    message = re.sub(
        r"(?<![\w:])/(?:[^\s/]+/)*[^\s/,;\"']+",
        "[path]",
        message,
    )
    message = re.sub(r"[\r\n\t]+", " ", message).strip()
    return message[:maximum]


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
        self._search_cache = {}
        self._metrics = {"rate_limit_retries": 0, "search_cache_hits": 0}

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

    @staticmethod
    def _retry_after_seconds(headers, fallback):
        value = headers.get("Retry-After") if headers else None
        if not value:
            return fallback
        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            try:
                retry_at = parsedate_to_datetime(value)
                return max(0.0, retry_at.timestamp() - time.time())
            except (TypeError, ValueError, OverflowError):
                return fallback

    def _get_bytes(self, url, allowed_host, maximum_bytes):
        current_url = url
        for _ in range(4):
            self._validate_url(current_url, allowed_host)
            rate_limit_attempt = 0
            response = None
            while True:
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
                    if error.code in _REDIRECT_CODES:
                        location = error.headers.get("Location")
                        error.close()
                        if not location:
                            raise SourceAcquisitionError(
                                "The audio source returned an invalid redirect."
                            ) from None
                        current_url = urllib.parse.urljoin(current_url, location)
                        self._validate_url(current_url, allowed_host)
                        break
                    if (
                        error.code in {429, 503}
                        and rate_limit_attempt < MAX_SOURCE_RATE_LIMIT_RETRIES
                    ):
                        delay = self._retry_after_seconds(
                            error.headers,
                            min(2 ** (rate_limit_attempt + 1), 30),
                        )
                        error.close()
                        if delay > MAX_SOURCE_RETRY_DELAY_SECONDS:
                            raise SourceAcquisitionError(
                                "The audio source requested a long rate-limit wait; "
                                "try this search again later."
                            ) from None
                        self._metrics["rate_limit_retries"] += 1
                        rate_limit_attempt += 1
                        time.sleep(max(delay, self.request_interval))
                        continue
                    status = error.code
                    error.close()
                    raise SourceAcquisitionError(
                        f"The audio source returned HTTP {status}."
                    ) from None
                except (OSError, urllib.error.URLError, TimeoutError) as error:
                    detail = _sanitized_error_message(error, maximum=120)
                    raise SourceAcquisitionError(
                        "The audio source could not be reached "
                        f"({detail or type(error).__name__})."
                    ) from None
                break
            if response is None:
                continue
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
                del response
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
        normalized_query = " ".join(query.split())
        cache_key = normalized_query.casefold()
        if cache_key in self._search_cache:
            self._metrics["search_cache_hits"] += 1
            return copy.deepcopy(self._search_cache[cache_key])
        parameters = urllib.parse.urlencode(
            {
                "action": "query",
                "format": "json",
                "formatversion": 2,
                "generator": "search",
                "gsrsearch": normalized_query,
                "gsrnamespace": 6,
                "gsrlimit": MAX_SOURCE_CANDIDATES,
                "prop": "imageinfo|categories",
                "cllimit": MAX_SOURCE_CATEGORIES,
                "clshow": "!hidden",
                "iiprop": "url|extmetadata|mime|mediatype|size",
            }
        )
        for rate_limit_attempt in range(MAX_SOURCE_RATE_LIMIT_RETRIES + 1):
            response = self._get_bytes(
                f"{WIKIMEDIA_API_URL}?{parameters}",
                WIKIMEDIA_API_HOST,
                2 * 1024 * 1024,
            )
            try:
                data = json.loads(response.decode("utf-8"))
                if isinstance(data, dict) and isinstance(data.get("error"), dict):
                    error_code = data["error"].get("code", "unknown")
                    if (
                        error_code in {"ratelimited", "maxlag"}
                        and rate_limit_attempt < MAX_SOURCE_RATE_LIMIT_RETRIES
                    ):
                        self._metrics["rate_limit_retries"] += 1
                        time.sleep(
                            min(2 ** (rate_limit_attempt + 1), 30)
                        )
                        continue
                    raise SourceAcquisitionError(
                        f"The audio source API returned {error_code}."
                    )
                pages = data.get("query", {}).get("pages", [])
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                raise SourceAcquisitionError(
                    "The audio source returned invalid catalogue metadata."
                ) from None
            if not isinstance(pages, list):
                raise SourceAcquisitionError(
                    "The audio source returned invalid catalogue metadata."
                )
            self._search_cache[cache_key] = copy.deepcopy(pages)
            return pages
        raise SourceAcquisitionError(
            "The audio source remained rate limited after bounded retries."
        )

    @staticmethod
    def _candidate_queries(asset):
        primary = asset.get("source_query")
        if not isinstance(primary, str) or not primary.strip() or len(primary) > 200:
            raise SourceAcquisitionError("The curated source query is invalid.")
        alternatives = asset.get("source_query_alternatives", [])
        if (
            not isinstance(alternatives, (list, tuple))
            or len(alternatives) > MAX_SOURCE_QUERY_VARIANTS - 1
            or any(
                not isinstance(query, str)
                or not query.strip()
                or len(query) > 200
                for query in alternatives
            )
        ):
            raise SourceAcquisitionError(
                "The curated alternative source queries are invalid."
            )
        queries = []
        seen = set()
        for query in (primary, *alternatives):
            normalized = " ".join(query.split())
            if normalized.casefold() in seen:
                continue
            seen.add(normalized.casefold())
            queries.append(normalized)
            if len(queries) >= MAX_SOURCE_QUERY_VARIANTS:
                break
        return queries

    @staticmethod
    def _new_diagnostics():
        return {
            "search_queries_attempted": 0,
            "file_download_attempts": 0,
            "search_results_returned": 0,
            "search_results_without_audio_metadata": 0,
            "audio_candidates_found": 0,
            "candidates_rejected_for_licensing": 0,
            "candidates_rejected_for_relevance": 0,
            "candidates_rejected_for_technical_reasons": 0,
            "network_or_api_failures": 0,
            "network_or_api_error_details": [],
            "technical_rejection_details": [],
            "search_cache_hits": 0,
            "rate_limit_retries": 0,
        }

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

    @staticmethod
    def _relevance_assessment(asset, page, info, licence):
        source_relevance = asset.get("source_relevance", {})
        if not isinstance(source_relevance, dict):
            source_relevance = {}

        def concept_groups(value):
            if isinstance(value, str):
                return [value]
            return list(value) if isinstance(value, (list, tuple)) else []

        required = concept_groups(source_relevance.get("required_concepts", []))
        preferred = concept_groups(source_relevance.get("preferred_concepts", []))
        incompatible = concept_groups(source_relevance.get("incompatible_concepts", []))
        metadata = info.get("extmetadata", {})

        def metadata_value(key, maximum=700):
            entry = metadata.get(key)
            if not isinstance(entry, dict):
                return ""
            return _plain_metadata(entry.get("value", ""), maximum)

        categories = []
        for item in page.get("categories", []):
            title = item.get("title") if isinstance(item, dict) else None
            if isinstance(title, str):
                categories.append(_plain_metadata(title, 160))
        category_text = " ".join(categories)
        fields = {
            "title": _plain_metadata(page.get("title", ""), 240),
            "description": " ".join(
                (
                    metadata_value("ImageDescription"),
                    metadata_value("ObjectName", 200),
                )
            ).strip(),
            "categories": category_text,
        }

        def matched_terms(concept):
            if isinstance(concept, str):
                terms = [concept]
            elif isinstance(concept, (list, tuple)):
                terms = [
                    term for term in concept
                    if isinstance(term, str) and term.strip()
                ]
            else:
                return []
            matches = []
            for term in terms:
                term = " ".join(term.casefold().split())
                expression = (
                    r"(?<![a-z0-9])"
                    + re.escape(term).replace(r"\ ", r"[\s_-]+")
                    + r"s?(?![a-z0-9])"
                )
                matched_fields = [
                    field_name
                    for field_name, text in fields.items()
                    if re.search(expression, text.casefold())
                ]
                if matched_fields:
                    matches.append(
                        {"term": term, "fields": matched_fields}
                    )
            return matches

        required_matches = []
        missing_required = []
        matched_required_count = 0
        for concept in required:
            matches = matched_terms(concept)
            if matches:
                matched_required_count += 1
                required_matches.extend(
                    f"{match['term']} ({', '.join(match['fields'])})"
                    for match in matches
                )
            else:
                missing_required.append(
                    " / ".join(
                        concept if isinstance(concept, (list, tuple))
                        else [str(concept)]
                    )
                )
        preferred_matches = []
        matched_preferred_count = 0
        for concept in preferred:
            matches = matched_terms(concept)
            if matches:
                matched_preferred_count += 1
                preferred_matches.extend(
                    f"{match['term']} ({', '.join(match['fields'])})"
                    for match in matches
                )
        incompatible_matches = []
        for term in incompatible:
            matches = matched_terms(term)
            if matches:
                incompatible_matches.extend(
                    f"{match['term']} ({', '.join(match['fields'])})"
                    for match in matches
                )

        required_score = (
            matched_required_count / len(required) if required else 0.0
        )
        preferred_score = (
            matched_preferred_count / len(preferred) if preferred else 0.0
        )
        score = min(
            1.0,
            required_score * 0.8
            + preferred_score * 0.15
            + (0.05 if required_matches else 0.0),
        )
        try:
            minimum_score = float(source_relevance.get("minimum_score", 0.65))
        except (TypeError, ValueError):
            minimum_score = 0.65
        suitable = (
            not missing_required
            and not incompatible_matches
            and required_matches
            and score >= minimum_score
        )
        return {
            "status": "metadata_match" if suitable else (
                "incompatible_metadata" if incompatible_matches
                else "insufficient_metadata"
            ),
            "score": round(score, 3),
            "matched_required_concepts": required_matches,
            "matched_required_concept_count": matched_required_count,
            "missing_required_concepts": missing_required,
            "matched_preferred_concepts": preferred_matches,
            "matched_preferred_concept_count": matched_preferred_count,
            "incompatible_concepts": incompatible_matches,
            "metadata_fields_considered": [
                key for key, value in fields.items() if value
            ],
            "uncertainty": (
                "Metadata matching ranks source descriptions; it does not verify "
                "the audible contents of a recording."
            ),
        }, fields, categories

    def acquire(self, asset, library):
        if asset.get("category") in {"music", "musical_transition"}:
            raise SourceAcquisitionError(
                "Music requires separate composition and recording rights review."
            )
        diagnostics = self._new_diagnostics()
        starting_metrics = dict(self._metrics)
        seen_pages = set()
        successful_searches = 0
        downloads_attempted = 0

        def reject_technical(title, reason):
            diagnostics["candidates_rejected_for_technical_reasons"] += 1
            if len(diagnostics["technical_rejection_details"]) < 5:
                safe_title = _plain_metadata(title, 100) or "Unnamed Commons file"
                safe_reason = _sanitized_error_message(reason, maximum=160)
                diagnostics["technical_rejection_details"].append(
                    f"{safe_title}: {safe_reason or 'audio validation failed'}"
                )

        for query in self._candidate_queries(asset):
            diagnostics["search_queries_attempted"] += 1
            try:
                pages = self._search_candidates(query)
            except SourceAcquisitionError as error:
                diagnostics["network_or_api_failures"] += 1
                if len(diagnostics["network_or_api_error_details"]) < 3:
                    diagnostics["network_or_api_error_details"].append(
                        _sanitized_error_message(error, maximum=120)
                    )
                continue
            diagnostics["search_cache_hits"] = (
                self._metrics["search_cache_hits"]
                - starting_metrics["search_cache_hits"]
            )
            diagnostics["rate_limit_retries"] = (
                self._metrics["rate_limit_retries"]
                - starting_metrics["rate_limit_retries"]
            )
            successful_searches += 1
            diagnostics["search_results_returned"] += len(pages)
            eligible = []
            for page in pages:
                if not isinstance(page, dict):
                    continue
                title = page.get("title", "")
                imageinfo = page.get("imageinfo")
                if not isinstance(title, str) or not isinstance(imageinfo, list) or not imageinfo:
                    diagnostics["search_results_without_audio_metadata"] += 1
                    continue
                info = imageinfo[0]
                if not isinstance(info, dict):
                    diagnostics["search_results_without_audio_metadata"] += 1
                    continue
                file_url = info.get("url")
                mime = str(info.get("mime", "")).split(";", 1)[0].strip().lower()
                media_type = str(info.get("mediatype", "")).strip().casefold()
                try:
                    filename = (
                        Path(
                            urllib.parse.unquote(
                                urllib.parse.urlsplit(file_url).path
                            )
                        ).name
                        if isinstance(file_url, str)
                        else ""
                    )
                except ValueError:
                    filename = ""
                extension = Path(filename).suffix.lower()
                if not (
                    extension in SOURCE_AUDIO_EXTENSIONS
                    or mime.startswith("audio/")
                    or media_type == "audio"
                ):
                    diagnostics["search_results_without_audio_metadata"] += 1
                    continue
                page_id = page.get("pageid")
                identity = (
                    ("pageid", page_id)
                    if type(page_id) is int and page_id > 0
                    else ("title", title.casefold())
                )
                if identity in seen_pages:
                    continue
                seen_pages.add(identity)
                diagnostics["audio_candidates_found"] += 1
                inferred_extension = SOURCE_AUDIO_MIME_EXTENSIONS.get(mime)
                if extension not in {".wav", ".mp3", ".ogg", ".oga", ".flac", ".m4a"}:
                    if inferred_extension:
                        extension = inferred_extension
                        filename = (
                            f"{Path(filename).stem or 'commons-audio'}{extension}"
                        )
                    else:
                        reject_technical(
                            title,
                            f"Unsupported audio file format {extension or '(no extension)'}; "
                            "supported formats are WAV, MP3, OGG, FLAC, and M4A.",
                        )
                        continue
                if extension == ".oga":
                    extension = ".ogg"
                    filename = f"{Path(filename).stem}.ogg"
                if media_type in {
                    "bitmap",
                    "drawing",
                    "video",
                    "office",
                    "text",
                    "unknown",
                }:
                    reject_technical(
                        title,
                        f"Commons identifies this file as media type {media_type}, not audio.",
                    )
                    continue
                if mime.startswith(("image/", "video/")):
                    reject_technical(
                        title,
                        f"Commons reports a non-audio MIME type ({mime}).",
                    )
                    continue
                try:
                    self._validate_url(file_url, WIKIMEDIA_FILE_HOST)
                except SourceAcquisitionError as error:
                    reject_technical(title, error)
                    continue

                metadata = info.get("extmetadata", {})
                if not isinstance(metadata, dict):
                    metadata = {}

                def metadata_value(key, maximum):
                    entry = metadata.get(key)
                    return _plain_metadata(
                        entry.get("value", "") if isinstance(entry, dict) else "",
                        maximum,
                    )

                descriptive_text = " ".join(
                    [
                        title,
                        metadata_value("ImageDescription", 500),
                        metadata_value("ObjectName", 200),
                    ]
                )
                if _UNSUPPORTED_MEDIA_TERMS.search(descriptive_text):
                    diagnostics["candidates_rejected_for_relevance"] += 1
                    continue
                licence = self._license_metadata(metadata)
                if not licence:
                    diagnostics["candidates_rejected_for_licensing"] += 1
                    continue
                relevance, source_fields, categories = self._relevance_assessment(
                    asset, page, info, licence
                )
                if relevance["status"] != "metadata_match":
                    diagnostics["candidates_rejected_for_relevance"] += 1
                    continue
                licence_priority = (
                    2 if licence["license_kind"] == "public domain / CC0" else 1
                )
                eligible.append(
                    (
                        relevance["score"],
                        licence_priority,
                        page,
                        info,
                        filename,
                        licence,
                        relevance,
                        source_fields,
                        categories,
                    )
                )

            for (
                relevance_score,
                licence_priority,
                page,
                info,
                filename,
                licence,
                relevance,
                source_fields,
                categories,
            ) in sorted(eligible, key=lambda item: (-item[0], -item[1])):
                if downloads_attempted >= MAX_SOURCE_DOWNLOAD_ATTEMPTS:
                    break
                downloads_attempted += 1
                diagnostics["file_download_attempts"] = downloads_attempted
                try:
                    content = self._get_bytes(
                        info["url"], WIKIMEDIA_FILE_HOST, MAX_UPLOAD_BYTES
                    )
                except SourceAcquisitionError as error:
                    diagnostics["network_or_api_failures"] += 1
                    if len(diagnostics["network_or_api_error_details"]) < 3:
                        diagnostics["network_or_api_error_details"].append(
                            _sanitized_error_message(error, maximum=120)
                        )
                    continue
                try:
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
                except (AudioLibraryError, TypeError, ValueError) as error:
                    reject_technical(title, error)
                    continue
                source_url = self._page_url(page)
                if len(source_url) > 176:
                    page_id = page.get("pageid")
                    source_url = (
                        f"https://commons.wikimedia.org/?curid={page_id}"
                        if isinstance(page_id, int) and page_id > 0
                        else "https://commons.wikimedia.org/"
                    )
                attribution = licence["attribution"]
                return {
                    "content": content,
                    "filename": filename,
                    "source": f"Wikimedia Commons: {source_url}"[:200],
                    "source_url": source_url,
                    "source_title": source_fields["title"],
                    "source_description": source_fields["description"],
                    "source_categories": categories[:MAX_SOURCE_CATEGORIES],
                    "source_creator": attribution,
                    "source_licence": licence["licence"],
                    "source_relevance": relevance,
                    "acquisition_diagnostics": copy.deepcopy(diagnostics),
                    "modification_notice": (
                        "Converted to mono 8 kHz 16-bit PCM for telephone delivery; "
                        "the source master is retained unchanged."
                    ),
                    "attribution": attribution,
                    "licence": licence["licence"],
                    "technical_validation_status": "valid",
                    "technical_metadata": technical,
                }
            if downloads_attempted >= MAX_SOURCE_DOWNLOAD_ATTEMPTS:
                break

        if successful_searches == 0:
            message = "Wikimedia Commons search failed before returning search results."
        elif diagnostics["candidates_rejected_for_technical_reasons"]:
            message = "No licensed candidate passed technical audio validation."
        else:
            message = (
                "No candidate matched the curated queries, relevance requirements, "
                "and approved licence allowlist."
            )
        if diagnostics["network_or_api_error_details"]:
            message = (
                f"{message} Network/API detail: "
                f"{diagnostics['network_or_api_error_details'][0]}"
            )
        diagnostics["search_cache_hits"] = (
            self._metrics["search_cache_hits"]
            - starting_metrics["search_cache_hits"]
        )
        diagnostics["rate_limit_retries"] = (
            self._metrics["rate_limit_retries"]
            - starting_metrics["rate_limit_retries"]
        )
        raise SourceAcquisitionError(message, diagnostics=diagnostics)


class GoogleLyriaMusicSource:
    """Single-request, explicitly approved Lyria music generation adapter."""

    def __init__(self, opener=None, timeout=LYRIA_TIMEOUT_SECONDS):
        self.opener = opener or urllib.request.build_opener(_NoRedirect)
        self.timeout = float(timeout)

    def generate(self, asset, engine, before_request, after_response):
        if asset.get("source_kind") != "google_lyria":
            raise SourceAcquisitionError("This item is not an approved Lyria music prompt.")
        prompt = asset.get("prompt")
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or len(prompt) > 4000
            or not isinstance(asset.get("id"), str)
            or not ASSET_ID_PATTERN.fullmatch(asset["id"])
        ):
            raise SourceAcquisitionError("The curated Lyria preparation prompt is invalid.")
        model = asset.get("model", LYRIA_3_CLIP_MODEL)
        if model not in LYRIA_MODEL_PRICES_USD:
            raise SourceAcquisitionError("The selected Lyria model is unsupported.")
        api_key = _local_gemini_api_key(engine)

        payload = json.dumps(
            {"model": model, "input": prompt.strip()},
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            LYRIA_API_URL,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "x-goog-api-key": api_key,
            },
            method="POST",
        )
        slot = getattr(engine, "GEMINI_REQUEST_SLOT", None)
        if slot is not None and not slot.acquire(blocking=False):
            raise AudioPreparationError(
                "Another Gemini request is active; retry this music item later."
            )
        try:
            before_request()
            try:
                response = self.opener.open(
                    request, timeout=self.timeout
                )
            except urllib.error.HTTPError as error:
                if error.code >= 500 or error.code in {408, 429}:
                    raise PaidRequestUncertain(
                        f"The Lyria provider returned HTTP {error.code}; "
                        "billing or result completion is uncertain."
                    ) from None
                raise SourceAcquisitionError(
                    f"The Lyria provider rejected the request (HTTP {error.code})."
                ) from None
            except (OSError, urllib.error.URLError, TimeoutError) as error:
                raise PaidRequestUncertain(
                    "The Lyria request did not return a result "
                    f"({type(error).__name__}); provider billing is uncertain."
                ) from None
            try:
                url = urllib.parse.urlsplit(response.geturl())
                if (
                    url.scheme != "https"
                    or url.hostname != "generativelanguage.googleapis.com"
                    or url.port not in (None, 443)
                ):
                    raise PaidRequestUncertain(
                        "The Lyria provider redirected outside its approved host."
                    )
                if response.getcode() < 200 or response.getcode() >= 300:
                    raise PaidRequestUncertain(
                        f"The Lyria provider returned HTTP {response.getcode()}."
                    )
                response_body = response.read(LYRIA_MAX_RESPONSE_BYTES + 1)
            except OSError as error:
                raise PaidRequestUncertain(
                    "The Lyria response could not be read; provider billing is uncertain."
                ) from None
            finally:
                response.close()
        finally:
            if slot is not None:
                slot.release()

        if len(response_body) > LYRIA_MAX_RESPONSE_BYTES:
            raise SourceAcquisitionError("The Lyria response exceeds its size limit.")
        try:
            data = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise PaidRequestUncertain(
                "The Lyria provider returned invalid JSON; provider billing is uncertain."
            ) from None
        audio_data = None
        output_audio = data.get("output_audio") if isinstance(data, dict) else None
        if isinstance(output_audio, dict) and isinstance(
            output_audio.get("data"), str
        ):
            try:
                audio_data = base64.b64decode(
                    output_audio["data"], validate=True
                )
            except (ValueError, base64.binascii.Error):
                raise PaidRequestUncertain(
                    "The Lyria provider returned invalid encoded audio."
                ) from None
        for step in data.get("steps", []) if isinstance(data, dict) else []:
            if audio_data is not None:
                break
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            for block in step.get("content", []):
                if (
                    isinstance(block, dict)
                    and block.get("type") == "audio"
                    and isinstance(block.get("data"), str)
                ):
                    try:
                        audio_data = base64.b64decode(
                            block["data"], validate=True
                        )
                    except (ValueError, base64.binascii.Error):
                        raise PaidRequestUncertain(
                            "The Lyria provider returned invalid encoded audio."
                        ) from None
                    break
            if audio_data is not None:
                break
        if not audio_data:
            raise PaidRequestUncertain(
                "The Lyria provider returned no audio; provider billing is uncertain."
            )
        if len(audio_data) > MAX_UPLOAD_BYTES:
            raise SourceAcquisitionError("The generated music exceeds the audio size limit.")
        provider_usage = _provider_usage_summary(data)
        try:
            after_response(provider_usage, audio_data)
        except Exception as error:
            detail = _sanitized_error_message(error, maximum=120)
            raise PaidRequestUncertain(
                "The Lyria provider returned audio, but it could not be safely "
                "saved locally before processing "
                f"({detail or type(error).__name__}). Do not repeat this paid "
                "request automatically."
            ) from None

        return self.recover_response(asset, audio_data)

    @staticmethod
    def recover_response(asset, audio_data):
        prompt = asset.get("prompt", "")
        model = asset.get("model", LYRIA_3_CLIP_MODEL)
        if (
            not isinstance(prompt, str)
            or model not in LYRIA_MODEL_PRICES_USD
            or not isinstance(audio_data, bytes)
            or not audio_data
        ):
            raise AudioPreparationError(
                "The saved Lyria response cannot be matched to its approved asset."
            )
        prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        provider_name = (
            "Google Gemini API — Lyria 3 Clip Preview"
            if model == LYRIA_3_CLIP_MODEL
            else "Google Gemini API — Lyria 3 Pro Preview"
        )
        return {
            "content": audio_data,
            "filename": f"{asset['id']}.mp3",
            "source": provider_name,
            "source_url": LYRIA_MODEL_DOCUMENTATION_URLS[model],
            "source_title": f"Original generated music — {asset['display_name']}",
            "source_description": (
                "Generated from an owner-approved original prompt using the "
                f"{model} model; the output may vary between requests."
            ),
            "source_categories": [],
            "source_creator": f"Generated using Google {model}",
            "source_licence": (
                "Gemini API Additional Terms of Service; not a Creative Commons "
                f"licence. Review {LYRIA_TERMS_URL} and {LYRIA_PRICING_URL} "
                "before redistribution or paid preparation."
            ),
            "source_relevance": {
                "status": "not_assessed",
                "score": 0.0,
                "matched_required_concepts": [],
                "missing_required_concepts": [],
                "matched_preferred_concepts": [],
                "incompatible_concepts": [],
                "metadata_fields_considered": ["approved_prompt"],
                "uncertainty": (
                    "No automated or human audio-content analysis was performed."
                ),
            },
            "source_prompt": prompt,
            "source_prompt_sha256": prompt_hash,
            "technical_validation_status": "pending",
            "modification_notice": (
                "Provider MP3 is retained as the full master and converted to mono "
                "8 kHz 16-bit PCM for telephone compatibility. The default playback "
                "excerpt remains independently bounded."
            ),
            "attribution": f"Generated using Google {model}.",
            "licence": "Gemini API terms; review before redistribution.",
        }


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
        "suggested_duration_limits": source.get(
            "suggested_duration_limits",
            asset.get(
                "suggested_duration_limits",
                {"minimum_seconds": 0.0, "maximum_seconds": 600.0},
            ),
        ),
        "default_playback_duration_seconds": asset.get(
            "default_playback_duration_seconds"
        ),
        "alternative_group": asset.get("alternative_group", ""),
        "selection_weight": asset.get("selection_weight", 1.0),
        "source": source.get("source", "Original local procedural audio"),
        "source_url": source.get("source_url", ""),
        "source_title": source.get("source_title", ""),
        "source_description": source.get("source_description", ""),
        "source_categories": source.get("source_categories", []),
        "source_creator": source.get("source_creator", ""),
        "source_licence": source.get("source_licence", ""),
        "source_prompt": source.get("source_prompt", ""),
        "source_prompt_sha256": source.get("source_prompt_sha256", ""),
        "source_relevance": source.get(
            "source_relevance",
            {
                "status": "not_assessed",
                "score": 0.0,
                "matched_required_concepts": [],
                "missing_required_concepts": [],
                "matched_preferred_concepts": [],
                "incompatible_concepts": [],
                "metadata_fields_considered": [],
                "uncertainty": "",
            },
        ),
        "technical_validation_status": source.get(
            "technical_validation_status", "valid"
        ),
        "modification_notice": source.get("modification_notice", ""),
        "attribution": source.get(
            "attribution",
            "Generated by BooMyers Mystery Phone's original procedural renderer.",
        ),
        "licence": source.get(
            "licence", "Original procedural audio; no third-party recording or composition."
        ),
        "owner_supplied": False,
    }


def _recording_origin(asset):
    source = str(asset.get("source", "")).casefold()
    if "lyria" in source or "lyria" in str(asset.get("source_creator", "")).casefold():
        return "optional_paid_music"
    if asset.get("owner_supplied") is True:
        return "owner_supplied"
    if "procedural" in source:
        return "local_procedural"
    if asset.get("source_url"):
        return "external_recording"
    return "other_existing"


def _audio_is_usable(asset, library=None):
    technical = asset.get("technical_metadata", {})
    if not isinstance(technical, dict):
        return False
    approval_status = technical.get("approval_status")
    if (
        technical.get("validation_status") != "valid"
        or technical.get("telephone_conversion_status") != "valid"
        or approval_status in ("needs_review", "rejected")
    ):
        return False
    quality_data = technical.get("quality")
    quality = (
        quality_data.get("status")
        if isinstance(quality_data, dict)
        else None
    )
    if quality not in {None, "valid"}:
        return False
    if library is None:
        return True
    try:
        path = library._safe_path(asset["telephone_file_reference"])
        return path.is_file() and path.stat().st_size > 44
    except (AudioLibraryError, OSError, KeyError, TypeError):
        return False


def _audio_review_reason(asset, library=None):
    technical = asset.get("technical_metadata", {})
    if not isinstance(technical, dict):
        return "Technical recording validation metadata is missing."
    if technical.get("validation_status") != "valid":
        return "The master recording has not passed technical validation."
    if technical.get("telephone_conversion_status") != "valid":
        return "The telephone derivative has not passed WAV conversion validation."
    quality = technical.get("quality")
    if isinstance(quality, dict) and quality.get("status") not in {None, "valid"}:
        return (
            "Telephone audio quality needs review: "
            f"{quality.get('status')}; peak {quality.get('peak_dbfs')} dBFS, "
            f"RMS {quality.get('rms_dbfs')} dBFS, clipped fraction "
            f"{quality.get('clipped_fraction')}. Expected peak at least "
            "-54.19 and below -0.46 dBFS, RMS at least -66.23 and below "
            "-6.23 dBFS, and clipped fraction at most 0.001."
        )
    approval_status = technical.get("approval_status")
    if approval_status in ("needs_review", "rejected"):
        reason = technical.get("quality_review_reason")
        if isinstance(reason, str) and reason.strip():
            return f"Owner review required: {reason.strip()}"
        return (
            "This recording is marked as needing owner approval. Review the "
            "saved telephone derivative, then replace it with an approved "
            "recording before it can enter the playable catalogue."
        )
    if library is not None:
        try:
            path = library._safe_path(asset["telephone_file_reference"])
            if not path.is_file() or path.stat().st_size <= 44:
                return "The saved telephone derivative is missing or empty."
        except (AudioLibraryError, OSError, KeyError, TypeError):
            return "The saved telephone derivative cannot be safely read."
    return "The recording is not approved for telephone playback."


def prepare_operator_phrase(
    library,
    engine,
    phrase,
    max_attempts=TTS_MAX_ATTEMPTS,
    before_provider_request=None,
):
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

    api_key = _local_gemini_api_key(engine)
    kwargs = {"max_attempts": max_attempts}
    if before_provider_request is not None:
        kwargs["before_provider_request"] = before_provider_request
    pcm = engine.gemini_tts_pcm24k(
        text,
        engine.OPERATOR_VOICE,
        engine.OPERATOR_STYLE,
        api_key,
        **kwargs,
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
        music_source=None,
        request_interval=1.0,
    ):
        self.library = library
        self.engine = engine
        self.source = source or WikimediaCommonsSource(
            request_interval=request_interval
        )
        self.music_source = music_source or GoogleLyriaMusicSource()
        self.root = library.root / "preparation"
        self.root.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(self.root, 0o700)
        self.jobs_path = self.root / "jobs.v1.json"
        self._lock = threading.RLock()
        self._active_job_id = None
        self._jobs = self._load_jobs()
        changed = False
        for job in self._jobs.values():
            if job.get("kind") == "operator_speech" and (
                "actual_attempted_requests" not in job
            ):
                legacy_reserved = max(
                    0, int(job.get("reserved_request_upper_bound", 0))
                )
                job["actual_attempted_requests"] = legacy_reserved
                if legacy_reserved:
                    job["legacy_accounting_note"] = (
                        "This job predates per-request accounting; its prior "
                        "reserved maximum is retained conservatively as uncertain."
                    )
                changed = True
            for item in job.get("items", []):
                if (
                    item.get("spec", {}).get("source_kind") == "google_lyria"
                    and self._discover_saved_response(job["id"], item)
                ):
                    item["paid_response_received"] = True
                    item["paid_request_state"] = "response_received"
                    changed = True
                if item.get("status") == "running":
                    has_paid_attempt = (
                        job.get("kind") == "operator_speech"
                        and (
                            item.get("provider_attempt_count", 0) > 0
                            or "provider_attempt_count" not in item
                            and job.get("reserved_request_upper_bound", 0) > 0
                        )
                    ) or (
                        item.get("spec", {}).get("source_kind") == "google_lyria"
                        and item.get("paid_request_attempt_count", 0) > 0
                    )
                    if self.library.get_asset(item.get("asset_id")):
                        item["status"] = "already_present"
                        item["error"] = None
                    elif has_paid_attempt and item.get("paid_response_file"):
                        item["status"] = "failed"
                        item["error"] = (
                            "The paid response is saved locally; retrying this item "
                            "will resume validation without another provider request."
                        )
                    else:
                        item["status"] = "uncertain" if has_paid_attempt else "pending"
                        item["error"] = (
                            "A paid provider attempt was journalled before restart; "
                            "its result and billing are uncertain. Authorise a retry "
                            "explicitly if needed."
                            if has_paid_attempt
                            else "The item was interrupted before a paid request; it remains resumable."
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
            if os.name != "nt":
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

    def _response_filename(self, job_id, item, attempt=None):
        attempt = attempt or item.get("paid_request_attempt_count", 0)
        if (
            not re.fullmatch(r"[a-f0-9]{32}", str(job_id))
            or not ASSET_ID_PATTERN.fullmatch(str(item.get("asset_id", "")))
            or type(attempt) is not int
            or attempt < 1
        ):
            raise AudioPreparationError(
                "The saved Lyria response has invalid recovery identifiers."
            )
        return f"{job_id}-{item['asset_id']}-{attempt}.mp3"

    def _response_path(self, item):
        relative = item.get("paid_response_file")
        if not isinstance(relative, str) or not relative:
            return None
        relative_path = Path(relative)
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise AudioPreparationError(
                "The saved Lyria response has an invalid recovery path."
            )
        path = (self.root / relative_path).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise AudioPreparationError(
                "The saved Lyria response is outside preparation storage."
            )
        return path if path.is_file() else None

    def _discover_saved_response(self, job_id, item):
        attempt_count = item.get("paid_request_attempt_count", 0)
        if type(attempt_count) is not int or attempt_count < 1:
            return False
        latest = self.root / "responses" / self._response_filename(
            job_id, item, attempt_count
        )
        candidates = [latest]
        current_path = self._response_path(item)
        if current_path is not None and current_path not in candidates:
            candidates.append(current_path)
        for path in candidates:
            if not path.is_file():
                continue
            content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            saved_hash = (
                item.get("paid_response_sha256")
                if path == current_path
                else None
            )
            if saved_hash and saved_hash != content_hash:
                continue
            item["paid_response_file"] = path.relative_to(self.root).as_posix()
            item["paid_response_sha256"] = content_hash
            return True
        return False

    def _save_paid_response(self, job_id, item_index, provider_usage, content):
        if not isinstance(content, bytes) or not content:
            raise AudioPreparationError("The Lyria provider returned empty audio.")
        if len(content) > MAX_UPLOAD_BYTES:
            raise AudioPreparationError(
                "The Lyria response exceeds the local recovery size limit."
            )
        with self._lock:
            job = self._jobs[job_id]
            item = job["items"][item_index]
            filename = self._response_filename(job_id, item)
            response_directory = self.root / "responses"
            response_directory.mkdir(parents=True, exist_ok=True)
            if os.name == "posix":
                os.chmod(response_directory, 0o700)
            destination = response_directory / filename
            content_hash = hashlib.sha256(content).hexdigest()
            if destination.exists():
                if (
                    destination.stat().st_size != len(content)
                    or hashlib.sha256(destination.read_bytes()).hexdigest()
                    != content_hash
                ):
                    raise AudioPreparationError(
                        "A different Lyria response already occupies its recovery file."
                    )
            else:
                descriptor, temporary_name = tempfile.mkstemp(
                    prefix=".response-", suffix=".tmp", dir=response_directory
                )
                try:
                    with os.fdopen(descriptor, "wb") as response_file:
                        response_file.write(content)
                        response_file.flush()
                        os.fsync(response_file.fileno())
                    os.replace(temporary_name, destination)
                    if os.name != "nt":
                        directory_fd = os.open(response_directory, os.O_RDONLY)
                        try:
                            os.fsync(directory_fd)
                        finally:
                            os.close(directory_fd)
                finally:
                    try:
                        os.remove(temporary_name)
                    except FileNotFoundError:
                        pass
            item["paid_response_received"] = True
            item["paid_request_state"] = "response_received"
            item["paid_response_file"] = destination.relative_to(
                self.root
            ).as_posix()
            item["paid_response_sha256"] = content_hash
            item["processing_stage"] = "provider_response_saved"
            if isinstance(provider_usage, dict):
                item["provider_usage"] = copy.deepcopy(provider_usage)
            job["updated_at"] = self._now()
            self._save_jobs()

    def _load_paid_response(self, item):
        path = self._response_path(item)
        if path is None:
            return None
        content = path.read_bytes()
        expected_hash = item.get("paid_response_sha256")
        if (
            len(content) > MAX_UPLOAD_BYTES
            or expected_hash
            and hashlib.sha256(content).hexdigest() != expected_hash
        ):
            raise AudioPreparationError(
                "The saved Lyria response failed its integrity check; the paid "
                "provider request will not be repeated."
            )
        return content

    def _discard_paid_response(self, job_id, item_index):
        with self._lock:
            item = self._jobs[job_id]["items"][item_index]
            path = self._response_path(item)
            if path is not None:
                path.unlink()
            item.pop("paid_response_file", None)
            item.pop("paid_response_sha256", None)
            item["recovery_available"] = False
            self._jobs[job_id]["updated_at"] = self._now()
            self._save_jobs()

    @staticmethod
    def _valid_existing_ids(library):
        return {
            asset["id"]: asset
            for asset in library.list_assets(include_disabled=True)
        }

    def create_music_derivative(
        self,
        source_asset_id,
        derivative_asset_id,
        display_name,
        *,
        start_seconds,
        duration_seconds,
        fade_in_seconds=0.15,
        fade_out_seconds=0.6,
        gain_db=-6.0,
        expected_source_revision,
    ):
        """Create a new, locally edited music asset without replacing its source."""
        source = self.library.get_asset(source_asset_id)
        if (
            source is None
            or source.get("category") not in {"music", "musical_transition"}
            or source.get("technical_metadata", {}).get("validation_status")
            != "valid"
        ):
            raise AudioPreparationError(
                "Choose an existing, validated music master recording."
            )
        if (
            type(expected_source_revision) is not int
            or source.get("revision") != expected_source_revision
        ):
            raise AudioPreparationError(
                "The source music changed; reload its current revision before editing."
            )
        if not isinstance(derivative_asset_id, str) or not ASSET_ID_PATTERN.fullmatch(
            derivative_asset_id
        ):
            raise AudioPreparationError("The derivative needs a stable asset ID.")
        if any(
            asset["id"] == derivative_asset_id
            for asset in self.library.list_assets(include_disabled=True)
        ):
            raise AudioPreparationError(
                "That derivative ID already exists; existing assets are never overwritten."
            )
        numeric_values = (
            start_seconds,
            duration_seconds,
            fade_in_seconds,
            fade_out_seconds,
            gain_db,
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            for value in numeric_values
        ):
            raise AudioPreparationError("Music edit values must be finite numbers.")
        start_seconds = float(start_seconds)
        duration_seconds = float(duration_seconds)
        fade_in_seconds = float(fade_in_seconds)
        fade_out_seconds = float(fade_out_seconds)
        gain_db = float(gain_db)
        source_duration = float(
            source.get("technical_metadata", {}).get("duration_seconds", 0)
        )
        if (
            start_seconds < 0
            or duration_seconds < 0.1
            or duration_seconds > 120
            or start_seconds + duration_seconds > source_duration + 0.05
            or fade_in_seconds < 0
            or fade_out_seconds < 0
            or fade_in_seconds + fade_out_seconds > duration_seconds
            or gain_db < -36
            or gain_db > 6
        ):
            raise AudioPreparationError(
                "The trim, fade, or gain settings exceed the supported audio limits."
            )
        if not self.library.ffmpeg_path:
            raise AudioPreparationError(
                "FFmpeg is required for local music editing. Install FFmpeg for "
                "your user and add its bin folder to PATH."
            )
        source_path = self.library._safe_path(source["file_reference"])
        self.library._check_storage(MAX_UPLOAD_BYTES)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix="music-derivative-", suffix=".mp3",
            dir=self.library.root / "temporary",
        )
        os.close(descriptor)
        filters = [
            f"atrim=start={start_seconds:.3f}:duration={duration_seconds:.3f}",
            "asetpts=PTS-STARTPTS",
        ]
        if fade_in_seconds:
            filters.append(f"afade=t=in:st=0:d={fade_in_seconds:.3f}")
        if fade_out_seconds:
            fade_start = max(0.0, duration_seconds - fade_out_seconds)
            filters.append(
                f"afade=t=out:st={fade_start:.3f}:d={fade_out_seconds:.3f}"
            )
        filters.extend((f"volume={gain_db:.2f}dB", "alimiter=limit=0.95"))
        try:
            try:
                result = subprocess.run(
                    [
                        self.library.ffmpeg_path,
                        "-v", "error",
                        "-nostdin",
                        "-y",
                        "-i", os.fspath(source_path),
                        "-map", "0:a:0",
                        "-vn",
                        "-af", ",".join(filters),
                        "-t", f"{duration_seconds:.3f}",
                        "-ar", "44100",
                        "-ac", "2",
                        "-b:a", "192k",
                        temporary_name,
                    ],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=90,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                raise AudioPreparationError(
                    "FFmpeg could not create the local music derivative."
                ) from error
            if result.returncode != 0:
                raise AudioPreparationError(
                    "FFmpeg could not create the local music derivative."
                )
            content = Path(temporary_name).read_bytes()
            self.library.validate_audio_candidate(
                content, f"{derivative_asset_id}.mp3"
            )
            metadata = copy.deepcopy(source)
            metadata.update({
                "display_name": str(display_name).strip(),
                "description": (
                    f"Local edit of {source['display_name']}; "
                    "trimmed, faded, gain-adjusted and peak-limited."
                ),
                "intended_use": source["intended_use"],
                "source": "Local derivative of an existing audio-library master",
                "source_description": (
                    f"Derived locally from {source_asset_id} revision "
                    f"{source['revision']} (SHA-256 {source['content_sha256']}); "
                    f"trim {start_seconds:.3f}s for {duration_seconds:.3f}s, "
                    f"fades {fade_in_seconds:.3f}s/{fade_out_seconds:.3f}s, "
                    f"gain {gain_db:.2f} dB, peak limited."
                ),
                "source_prompt": "",
                "source_prompt_sha256": "",
                "default_playback_duration_seconds": min(
                    duration_seconds, MAX_CUE_DURATION_SECONDS
                ),
                "suggested_duration_limits": {
                    "minimum_seconds": 0.1,
                    "maximum_seconds": duration_seconds + 0.1,
                },
                "owner_supplied": False,
            })
            metadata.pop("id", None)
            metadata.pop("revision", None)
            metadata.pop("metadata_revision", None)
            metadata.pop("content_sha256", None)
            metadata.pop("file_reference", None)
            metadata.pop("telephone_file_reference", None)
            metadata.pop("technical_metadata", None)
            metadata.pop("created_at", None)
            metadata.pop("updated_at", None)
            metadata.pop("revisions", None)
            return self.library.add_recording(
                derivative_asset_id,
                content,
                f"{derivative_asset_id}.mp3",
                metadata,
            )
        finally:
            try:
                os.remove(temporary_name)
            except FileNotFoundError:
                pass

    def collection_plan(self, collection_id):
        collections = collection_manifest()
        collection = collections.get(collection_id)
        if not collection:
            raise AudioPreparationError("The requested audio collection does not exist.")
        lyria_pricing_current = (
            time.strftime("%Y-%m-%d", time.gmtime())
            <= LYRIA_PRICING_VALID_THROUGH_DATE
        )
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
            elif spec.get("source_kind") == "google_lyria":
                state = "optional_paid_generation"
                reason = (
                    "One original music generation is available only after "
                    "explicit approval; no request is made during preview."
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
                    "prompt": spec.get("prompt", ""),
                    "model": spec.get("model"),
                    "intended_duration_seconds": spec.get(
                        "intended_duration_seconds"
                    ),
                    "model_selection_policy": spec.get(
                        "model_selection_policy", ""
                    ),
                    "estimated_cost_usd_per_request": spec.get(
                        "estimated_cost_usd_per_request"
                    ) if lyria_pricing_current else None,
                    "themes": spec.get("themes", []),
                    "characters": spec.get("characters", []),
                    "installed_origin": (
                        _recording_origin(installed) if installed else None
                    ),
                    "installed_source": (
                        installed.get("source", "") if installed else ""
                    ),
                    "installed_attribution": (
                        installed.get("attribution", "") if installed else ""
                    ),
                    "installed_source_url": (
                        installed.get("source_url", "") if installed else ""
                    ),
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
            if is_builtin_ringtone(asset) and asset["id"] not in explicit_ids:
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
                        "origin": _recording_origin(asset),
                        "source": asset.get("source", ""),
                        "attribution": asset.get("attribution", ""),
                        "source_url": asset.get("source_url", ""),
                        "revision": asset.get("revision", 1),
                    }
                )
        origins = [asset["origin"] for asset in eligible_existing]
        counts = {
            "manifest_assets": len(items),
            "existing_valid_assets": sum(
                item["state"] == "already_present" for item in items
            ),
            "eligible_existing_recordings": len(eligible_existing),
            "installed_procedural_recordings": origins.count("local_procedural"),
            "external_recordings_obtained": origins.count("external_recording"),
            "optional_paid_music_installed": origins.count("optional_paid_music"),
            "owner_supplied_recordings": origins.count("owner_supplied"),
            "missing_recordings": sum(
                item["state"] in {
                    "ready_procedural",
                    "source_pending",
                    "optional_paid_generation",
                }
                for item in items
            ),
            "procedural_ready": sum(
                item["state"] == "ready_procedural" for item in items
            ),
            "awaiting_source_verification": sum(
                item["state"] == "source_pending" for item in items
            ),
            "automatically_obtainable_candidates": sum(
                item["state"] == "source_pending" for item in items
            ),
            "optional_paid_music_clips": sum(
                item["state"] == "optional_paid_generation" for item in items
            ),
            "optional_paid_music_by_model": {
                model: sum(
                    item["state"] == "optional_paid_generation"
                    and item.get("model") == model
                    for item in items
                )
                for model in LYRIA_MODEL_PRICES_USD
            },
            "estimated_optional_music_cost_usd": (
                round(
                    sum(
                        float(item.get("estimated_cost_usd_per_request") or 0)
                        for item in items
                        if item["state"] == "optional_paid_generation"
                    ),
                    2,
                )
                if lyria_pricing_current
                else None
            ),
            "estimated_optional_music_cost_by_model_usd": (
                {
                    model: round(
                        sum(
                            float(item.get("estimated_cost_usd_per_request") or 0)
                            for item in items
                            if item["state"] == "optional_paid_generation"
                            and item.get("model") == model
                        ),
                        2,
                    )
                    for model in LYRIA_MODEL_PRICES_USD
                }
                if lyria_pricing_current
                else None
            ),
            "local_offline_preparable": sum(
                item["state"] == "ready_procedural" for item in items
            ),
            "not_yet_obtained": sum(
                item["state"] in {
                    "ready_procedural",
                    "source_pending",
                    "optional_paid_generation",
                    "rights_review_required",
                    "unsupported_source",
                    "existing_needs_review",
                }
                for item in items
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
            "music_price_per_clip_usd": (
                LYRIA_PRICE_PER_CLIP_USD if lyria_pricing_current else None
            ),
            "music_prices_usd_per_generation": (
                dict(LYRIA_MODEL_PRICES_USD) if lyria_pricing_current else None
            ),
            "music_pricing_verified_date": LYRIA_PRICING_VERIFIED_DATE,
            "music_pricing_valid_through_date": (
                LYRIA_PRICING_VALID_THROUGH_DATE
            ),
            "music_pricing_source": LYRIA_PRICING_URL,
            "music_cost_note": (
                (
                    "The last checked list prices are US$0.04 per Lyria 3 Clip "
                    "generation and US$0.08 per Lyria 3 Pro generation, before "
                    f"tax (checked {LYRIA_PRICING_VERIFIED_DATE}; this estimate "
                    "expires after that date). Verify current price, model "
                    "availability and project eligibility in official provider "
                    "information before each paid request. Promotional credit "
                    "eligibility is account- and model-specific and remains "
                    "unverified. Provider errors and final charges can differ; "
                    "the application request cap is not a billing cap."
                )
                if lyria_pricing_current
                else (
                    "The recorded Lyria pricing check has expired. Reverify "
                    "model availability, project eligibility, and current pricing "
                    "before any paid request; estimates are intentionally hidden."
                )
            ),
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
                    "music_price_per_clip_usd": plan["music_price_per_clip_usd"],
                    "music_prices_usd_per_generation": plan[
                        "music_prices_usd_per_generation"
                    ],
                    "music_pricing_verified_date": plan[
                        "music_pricing_verified_date"
                    ],
                    "music_pricing_valid_through_date": plan[
                        "music_pricing_valid_through_date"
                    ],
                    "music_pricing_source": plan["music_pricing_source"],
                    "music_cost_note": plan["music_cost_note"],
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
                    "review_reason": (
                        _audio_review_reason(needs_review, self.library)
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
            "maximum_provider_requests": missing,
            "maximum_attempts_per_phrase": 1,
            "cost_estimate": None,
            "cost_estimate_note": (
                "No verified unit price is available for the configured Gemini TTS "
                "model and project. Check current provider pricing before approval; "
                "this preview makes no paid requests. The batch makes one initial "
                "attempt per phrase; failed phrases require a separately approved retry."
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

    def _public_job(self, job):
        result = copy.deepcopy(job)
        items = result.get("items", [])
        result["installed_recordings"] = sum(
            item.get("status") == "completed" for item in items
        )
        result["already_available_recordings"] = sum(
            item.get("status") in {"existing", "already_present"}
            for item in items
        )
        result["successful_recordings"] = sum(
            item.get("status") == "completed"
            for item in items
        )
        result["failed_recordings"] = sum(
            item.get("status") in {"failed", "needs_review"}
            for item in items
        )
        result["skipped_recordings"] = sum(
            item.get("status") in {"blocked", "skipped"} for item in items
        )
        result["awaiting_paid_approval_recordings"] = sum(
            item.get("status") == "awaiting_approval"
            and item.get("spec", {}).get("source_kind") == "google_lyria"
            for item in items
        )
        result["uncertain_results"] = sum(
            item.get("status") == "uncertain" for item in items
        )
        if result.get("kind") == "operator_speech":
            actual = result.get("actual_attempted_requests", 0)
            approved = result.get("approved_request_budget", 0)
            result["actual_attempted_requests"] = actual
            result["reserved_retry_requests"] = result.get(
                "reserved_retry_requests", 0
            )
            result["remaining_authorization"] = max(
                0,
                approved
                - actual
                - result["reserved_retry_requests"],
            )
            result["attempt_accounting"] = (
                "Per-request journal; legacy jobs may report a conservative "
                "reserved upper bound as uncertain."
            )
        elif result.get("kind") == "collection":
            actual = result.get("actual_attempted_paid_requests", 0)
            approved = result.get("approved_paid_music_requests", 0)
            expected = result.get("expected_paid_music_requests")
            if type(expected) is not int:
                expected = sum(
                    item.get("spec", {}).get("source_kind") == "google_lyria"
                    and item.get("status") != "existing"
                    for item in items
                )
            result["expected_paid_music_requests"] = expected
            result["actual_attempted_paid_requests"] = actual
            result["reserved_paid_music_retries"] = result.get(
                "reserved_paid_music_retries", 0
            )
            result["remaining_paid_music_authorization"] = max(
                0,
                approved
                - actual
                - result["reserved_paid_music_retries"],
            )
        for item in result.get("items", []):
            item["recovery_available"] = (
                self._response_path(item) is not None
                if item.get("paid_response_file")
                else False
            )
            spec = item.get("spec")
            if isinstance(spec, dict):
                item["source_kind"] = spec.get("source_kind", "")
                if spec.get("source_kind") == "google_lyria":
                    item["model"] = spec.get("model")
                    item["estimated_cost_usd_per_request"] = (
                        spec.get("estimated_cost_usd_per_request")
                    )
                    item["intended_duration_seconds"] = spec.get(
                        "intended_duration_seconds"
                    )
            item.pop("spec", None)
            item.pop("phrase", None)
            item.pop("paid_response_file", None)
            item.pop("paid_response_sha256", None)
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
        if self._active_jobs():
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

    def start_collection(
        self,
        collection_id,
        max_approved_music_requests=0,
        confirm_paid_music=False,
        model_overrides=None,
        selected_asset_ids=None,
    ):
        collection = collection_manifest().get(collection_id)
        if not collection:
            raise AudioPreparationError("The requested audio collection does not exist.")
        collection_assets = collection.get("assets", [])
        if not isinstance(collection_assets, (list, tuple)):
            raise AudioPreparationError("The audio collection entries are invalid.")
        if len(collection_assets) > MAX_COLLECTION_ITEMS:
            raise AudioPreparationError("The audio collection exceeds its preparation limit.")
        if any(
            not isinstance(spec, dict)
            or not isinstance(spec.get("id"), str)
            or not ASSET_ID_PATTERN.fullmatch(spec["id"])
            for spec in collection_assets
        ):
            raise AudioPreparationError(
                "The audio collection contains an invalid asset ID."
            )
        if selected_asset_ids is None:
            selected_assets = collection_assets
        elif (
            not isinstance(selected_asset_ids, (list, tuple, set, frozenset))
            or not selected_asset_ids
            or any(not isinstance(asset_id, str) for asset_id in selected_asset_ids)
            or len(set(selected_asset_ids)) != len(selected_asset_ids)
        ):
            raise AudioPreparationError(
                "The explicitly selected collection asset IDs are invalid."
            )
        else:
            selected_ids = set(selected_asset_ids)
            available_ids = {
                spec["id"] for spec in collection_assets
            }
            if not selected_ids.issubset(available_ids):
                raise AudioPreparationError(
                    "A selected asset is not in the requested audio collection."
                )
            selected_assets = [
                spec for spec in collection_assets
                if spec.get("id") in selected_ids
            ]
            if any(
                spec.get("source_kind") != "google_lyria"
                for spec in selected_assets
            ):
                raise AudioPreparationError(
                    "An explicitly selected paid batch may contain only approved "
                    "Lyria music assets; prepare free assets separately."
                )
        existing = self._valid_existing_ids(self.library)
        missing_music = [
            spec
            for spec in selected_assets
            if spec.get("source_kind") == "google_lyria"
            and spec.get("id") not in existing
        ]
        recovery_ids = {
            item.get("asset_id")
            for saved_job in self._jobs.values()
            for item in saved_job.get("items", [])
            if item.get("spec", {}).get("source_kind") == "google_lyria"
            and self._response_path(item) is not None
        }
        if any(spec["id"] in recovery_ids for spec in missing_music):
            raise AudioPreparationError(
                "A previous Lyria response for this asset is already saved locally. "
                "Recover it from its existing preparation job instead of generating "
                "another paid response."
            )
        if (
            type(max_approved_music_requests) is not int
            or max_approved_music_requests < 0
            or max_approved_music_requests > MAX_MUSIC_REQUEST_BUDGET
            or max_approved_music_requests > len(missing_music)
        ):
            raise AudioPreparationError(
                "The approved Lyria request count exceeds this collection's "
                f"missing clips or the {MAX_MUSIC_REQUEST_BUDGET}-request safety limit."
            )
        if max_approved_music_requests and confirm_paid_music is not True:
            raise AudioPreparationError(
                "Explicit confirmation is required before paid music preparation."
            )
        if confirm_paid_music is True and not max_approved_music_requests:
            raise AudioPreparationError(
                "Approve at least one Lyria request when confirming paid music preparation."
            )
        if max_approved_music_requests and selected_asset_ids is None:
            raise AudioPreparationError(
                "Paid music preparation requires explicit Lyria asset selection; "
                "prepare free assets separately."
            )
        if model_overrides is None:
            model_overrides = {}
        if (
            not isinstance(model_overrides, dict)
            or any(not isinstance(key, str) for key in model_overrides)
        ):
            raise AudioPreparationError("The Lyria model overrides are invalid.")
        approved_asset_ids = {
            spec["id"] for spec in missing_music[:max_approved_music_requests]
        }
        if not set(model_overrides).issubset(approved_asset_ids):
            raise AudioPreparationError(
                "A Lyria model override must target a missing asset included in "
                "this batch's approved request count."
            )
        for asset_id, model in model_overrides.items():
            spec = next(item for item in missing_music if item["id"] == asset_id)
            try:
                select_lyria_model(
                    spec.get("intended_duration_seconds", 8),
                    model_override=model,
                )
            except ValueError as error:
                raise AudioPreparationError(
                    "A Lyria model override is unsupported."
                ) from error
        if max_approved_music_requests:
            _local_gemini_api_key(self.engine)
        remaining_approved_music = max_approved_music_requests
        items = []
        for original_spec in selected_assets:
            spec = copy.deepcopy(original_spec)
            if spec.get("id") in model_overrides:
                spec["model"] = model_overrides[spec["id"]]
                spec["model_override"] = model_overrides[spec["id"]]
                spec["estimated_cost_usd_per_request"] = LYRIA_MODEL_PRICES_USD[
                    model_overrides[spec["id"]]
                ]
            if spec["id"] in existing:
                state = "existing"
                reason = "Existing stable asset IDs are never overwritten."
            elif spec.get("source_kind") == "local_procedural":
                state, reason = "pending", ""
            elif spec.get("source_kind") == "manual_rights_review":
                state = "blocked"
                reason = "Composition and recording rights must be verified separately."
            elif spec.get("source_kind") == "wikimedia_commons":
                if spec.get("category") in {"music", "musical_transition"}:
                    state = "blocked"
                    reason = (
                        "Composition and recording rights must be verified separately."
                    )
                else:
                    state, reason = "pending", ""
            elif spec.get("source_kind") == "google_lyria":
                if remaining_approved_music:
                    state, reason = "pending", ""
                    remaining_approved_music -= 1
                else:
                    state = "awaiting_approval"
                    reason = "No paid provider request has been approved for this clip."
            else:
                state = "blocked"
                reason = "Separate composition and recording rights review is required."
            items.append(
                {
                    "asset_id": spec["id"],
                    "status": state,
                    "attempt_count": 0,
                    "paid_request_attempt_count": 0,
                    "retry_paid_request_budget": 0,
                    "paid_response_received": False,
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
            "expected_paid_music_requests": len(missing_music),
            "approved_paid_music_requests": max_approved_music_requests,
            "actual_attempted_paid_requests": 0,
            "reserved_paid_music_retries": 0,
            "uncertain_paid_requests": 0,
            "items": items,
            "eligible_item_count": sum(
                item["status"] == "pending" for item in items
            ),
        }
        with self._lock:
            has_pending = any(item["status"] == "pending" for item in items)
            if has_pending:
                self._ensure_idle()
            self._jobs[job_id] = job
            self._save_jobs()
            if has_pending:
                self._launch(job_id)
            elif any(item["status"] == "awaiting_approval" for item in items):
                job["status"] = "awaiting_approval"
                job["message"] = (
                    "The local and free preparation is complete; optional music "
                    "requires separate paid-request approval."
                )
                self._save_jobs()
            else:
                job["status"] = "completed"
                self._save_jobs()
        return self.get_job(job_id)

    def start_speech_batch(
        self,
        max_approved_requests,
        confirm_paid_synthesis=False,
        phrase_ids=None,
    ):
        if confirm_paid_synthesis is not True:
            raise AudioPreparationError(
                "Explicit confirmation is required before paid speech preparation."
            )
        if (
            type(max_approved_requests) is not int
            or max_approved_requests < 1
            or max_approved_requests > MAX_SPEECH_REQUEST_BUDGET
        ):
            raise AudioPreparationError(
                f"Approve between 1 and "
                f"{MAX_SPEECH_REQUEST_BUDGET} maximum provider attempts."
            )
        plan = self.speech_batch_plan()
        if phrase_ids is None:
            selected_phrase_ids = {
                item["id"] for item in plan["items"]
                if item["state"] == "missing"
            }
        elif (
            not isinstance(phrase_ids, (list, tuple, set, frozenset))
            or not phrase_ids
            or any(not isinstance(item, str) for item in phrase_ids)
            or len(set(phrase_ids)) != len(phrase_ids)
        ):
            raise AudioPreparationError("The selected Operator phrase list is invalid.")
        else:
            available_ids = {item["id"] for item in plan["items"]}
            if not set(phrase_ids).issubset(available_ids):
                raise AudioPreparationError("An Operator phrase is not in the approved manifest.")
            missing_ids = {
                item["id"] for item in plan["items"]
                if item["state"] == "missing"
            }
            selected_phrase_ids = set(phrase_ids).intersection(missing_ids)
        if not selected_phrase_ids:
            raise AudioPreparationError("All enabled built-in Operator phrases are already available.")
        _local_gemini_api_key(self.engine)
        items = []
        for phrase in plan["items"]:
            if phrase["id"] not in selected_phrase_ids:
                continue
            if phrase["state"] != "missing":
                continue
            state = "pending"
            items.append(
                {
                    "asset_id": phrase["id"],
                    "status": state,
                    "attempt_count": 0,
                    "provider_attempt_count": 0,
                    "retry_request_budget": 0,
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
            "actual_attempted_requests": 0,
            "reserved_retry_requests": 0,
            "uncertain_provider_attempts": 0,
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
        additional_max_music_requests=0,
        confirm_paid_music=False,
        selected_asset_ids=None,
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
            elif job.get("kind") == "collection":
                if (
                    type(additional_max_music_requests) is not int
                    or additional_max_music_requests < 0
                ):
                    raise AudioPreparationError(
                        "Additional approved Lyria request count is invalid."
                    )
                if selected_asset_ids is None:
                    selected_music_ids = []
                elif (
                    not isinstance(selected_asset_ids, (list, tuple, set, frozenset))
                    or any(
                        not isinstance(asset_id, str)
                        or not ASSET_ID_PATTERN.fullmatch(asset_id)
                        for asset_id in selected_asset_ids
                    )
                    or len(set(selected_asset_ids)) != len(selected_asset_ids)
                ):
                    raise AudioPreparationError(
                        "The explicitly selected Lyria asset IDs are invalid."
                    )
                else:
                    selected_music_ids = list(selected_asset_ids)
                waiting_music = {
                    item.get("asset_id"): item
                    for item in job["items"]
                    if item.get("status") == "awaiting_approval"
                    and item.get("spec", {}).get("source_kind") == "google_lyria"
                }
                if not set(selected_music_ids).issubset(waiting_music):
                    raise AudioPreparationError(
                        "Select only Lyria clips currently awaiting paid approval."
                    )
                if additional_max_music_requests > len(selected_music_ids):
                    raise AudioPreparationError(
                        "The additional paid request limit cannot exceed the number "
                        "of explicitly selected Lyria clips."
                    )
                if additional_max_music_requests:
                    if confirm_paid_music is not True:
                        raise AudioPreparationError(
                            "Explicit confirmation is required before approving more paid music requests."
                        )
                    if (
                        job.get("approved_paid_music_requests", 0)
                        + additional_max_music_requests
                        > MAX_MUSIC_REQUEST_BUDGET
                    ):
                        raise AudioPreparationError(
                            "The collection exceeds the maximum approved music request budget."
                        )
                approved_remaining = max(
                    0,
                    job.get("approved_paid_music_requests", 0)
                    + additional_max_music_requests
                    - job.get("actual_attempted_paid_requests", 0)
                    - job.get("reserved_paid_music_retries", 0),
                )
                if len(selected_music_ids) > approved_remaining:
                    raise AudioPreparationError(
                        "Approve enough paid requests for every selected Lyria clip."
                    )
                if selected_music_ids:
                    _local_gemini_api_key(self.engine)
                if additional_max_music_requests:
                    job["approved_paid_music_requests"] += additional_max_music_requests
                for asset_id in selected_music_ids:
                    waiting_music[asset_id]["status"] = "pending"
                    waiting_music[asset_id]["error"] = None
                if not any(item["status"] == "pending" for item in job["items"]):
                    if waiting_music and not selected_music_ids:
                        raise AudioPreparationError(
                            "Select one or more Lyria clips before resuming paid music."
                        )
                    raise AudioPreparationError(
                        "This job has no pending recordings or unused approved music requests."
                    )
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
        additional_max_music_requests=0,
        confirm_paid_music=False,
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
                    and current.get("status") in {"failed", "uncertain"}
                ),
                None,
            )
            if not item:
                raise AudioPreparationError(
                    "That failed or uncertain item is not available for retry."
                )
            if job.get("kind") == "operator_speech":
                existing_retry_budget = item.get("retry_request_budget", 0)
                if existing_retry_budget:
                    if additional_max_requests != 0:
                        raise AudioPreparationError(
                            "This phrase already has an unused, explicitly approved retry request."
                        )
                    _local_gemini_api_key(self.engine)
                else:
                    if (
                        type(additional_max_requests) is not int
                        or additional_max_requests != 1
                        or confirm_paid_synthesis is not True
                    ):
                        raise AudioPreparationError(
                            "Retrying a speech phrase requires approval for exactly "
                            "one additional provider attempt."
                        )
                    if (
                        job["approved_request_budget"] + 1
                        > MAX_SPEECH_REQUEST_BUDGET
                    ):
                        raise AudioPreparationError(
                            "The speech batch exceeds the maximum approved request budget."
                        )
                    _local_gemini_api_key(self.engine)
                    job["approved_request_budget"] += 1
                    job["reserved_retry_requests"] = (
                        job.get("reserved_retry_requests", 0) + 1
                    )
                    item["retry_request_budget"] = 1
            elif (
                job.get("kind") == "collection"
                and item.get("spec", {}).get("source_kind") == "google_lyria"
            ):
                recovery_available = self._response_path(item) is not None
                existing_retry_budget = item.get("retry_paid_request_budget", 0)
                if recovery_available:
                    if additional_max_music_requests != 0 or confirm_paid_music:
                        raise AudioPreparationError(
                            "A locally saved Lyria response needs no additional "
                            "paid request authorization."
                        )
                    item["retry_paid_request_budget"] = 0
                    job["reserved_paid_music_retries"] = max(
                        0, job.get("reserved_paid_music_retries", 0) - 1
                    )
                elif existing_retry_budget:
                    if additional_max_music_requests != 0:
                        raise AudioPreparationError(
                            "This music item already has an unused, explicitly approved retry request."
                        )
                    _local_gemini_api_key(self.engine)
                else:
                    if (
                        type(additional_max_music_requests) is not int
                        or additional_max_music_requests != 1
                        or confirm_paid_music is not True
                    ):
                        raise AudioPreparationError(
                            "Retrying generated music requires approval for exactly "
                            "one additional paid request."
                        )
                    if (
                        job.get("approved_paid_music_requests", 0) + 1
                        > MAX_MUSIC_REQUEST_BUDGET
                    ):
                        raise AudioPreparationError(
                            "The collection exceeds the maximum approved music request budget."
                        )
                    _local_gemini_api_key(self.engine)
                    job["approved_paid_music_requests"] += 1
                    job["reserved_paid_music_retries"] = (
                        job.get("reserved_paid_music_retries", 0) + 1
                    )
                    item["retry_paid_request_budget"] = 1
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

    def _build_asset(
        self,
        spec,
        before_paid_request=None,
        after_paid_response=None,
        acquisition_diagnostics_callback=None,
        recovered_paid_response=None,
        job_id=None,
        item_index=None,
    ):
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
            acquisition_diagnostics = source.pop(
                "acquisition_diagnostics", None
            )
            if (
                acquisition_diagnostics is not None
                and acquisition_diagnostics_callback is not None
            ):
                acquisition_diagnostics_callback(acquisition_diagnostics)
            relevance = source.get("source_relevance", {})
            if not isinstance(relevance, dict) or relevance.get("status") != "metadata_match":
                raise SourceAcquisitionError(
                    "The source metadata did not meet the asset relevance threshold."
                )
            content = source.pop("content")
            filename = source.pop("filename")
        elif spec.get("source_kind") == "google_lyria":
            if recovered_paid_response is None:
                source = self.music_source.generate(
                    spec,
                    self.engine,
                    before_paid_request,
                    after_paid_response,
                )
            else:
                source = self.music_source.recover_response(
                    spec, recovered_paid_response
                )
            content = source.pop("content")
            filename = source.pop("filename")
        else:
            raise AudioPreparationError(
                "The manifest entry has no automatic preparation adapter."
            )
        technical = self.library.validate_audio_candidate(content, filename)
        telephone_gain_db = 0.0
        initial_quality = technical.get("quality", {})
        quality_status = initial_quality.get("status")
        if quality_status in {"high_level_review", "silent_or_near_silent"}:
            peak_dbfs = float(initial_quality.get("peak_dbfs", -120.0))
            rms_dbfs = float(initial_quality.get("rms_dbfs", -120.0))
            if quality_status == "high_level_review":
                telephone_gain_db = min(
                    -2.0 - peak_dbfs,
                    -12.0 - rms_dbfs,
                )
            else:
                telephone_gain_db = min(
                    18.0,
                    -26.0 - rms_dbfs,
                    -3.0 - peak_dbfs,
                )
            telephone_gain_db = round(
                max(-24.0, min(24.0, telephone_gain_db)), 3
            )
            if telephone_gain_db:
                recovered_technical = self.library.validate_audio_candidate(
                    content,
                    filename,
                    telephone_gain_db=telephone_gain_db,
                )
                technical = recovered_technical
                source["telephone_quality_local_recovery"] = {
                    "method": "deterministic_telephone_gain_adjustment",
                    "gain_db": telephone_gain_db,
                    "original_quality": initial_quality,
                    "recovered_quality": technical.get("quality", {}),
                    "provider_request_made": False,
                }
        limits = spec.get("suggested_duration_limits", {})
        duration = technical["duration_seconds"]
        minimum_duration = float(limits.get("minimum_seconds", 0.0))
        maximum_duration = float(limits.get("maximum_seconds", 600.0))
        intended_playback_duration = spec.get(
            "default_playback_duration_seconds"
        )
        item = None
        with self._lock:
            if job_id is not None and item_index is not None:
                item = self._jobs[job_id]["items"][item_index]
            if item is not None:
                item["processing_stage"] = "master_duration_validation"
                item["duration_diagnostics"] = {
                    "actual_master_duration_seconds": duration,
                    "curated_minimum_seconds": minimum_duration,
                    "curated_maximum_seconds": maximum_duration,
                    "intended_playback_duration_seconds": intended_playback_duration,
                }
                self._save_jobs()
        if duration < minimum_duration:
            raise AudioLibraryError(
                "The recording is shorter than the curated minimum "
                f"({duration:.3f}s measured; {minimum_duration:.3f}s expected)."
            )
        if spec.get("source_kind") == "google_lyria":
            maximum_library_duration = float(
                getattr(self.library, "max_duration_seconds", 600)
            )
            if duration > maximum_library_duration:
                raise AudioLibraryError(
                    "The Lyria master exceeds the library safety limit "
                    f"({duration:.3f}s measured; {maximum_library_duration:.3f}s maximum)."
                )
            source["suggested_duration_limits"] = {
                "minimum_seconds": minimum_duration,
                "maximum_seconds": max(maximum_duration, duration),
            }
            if intended_playback_duration is not None:
                source["source_description"] = (
                    f"Full master duration: {duration:.3f}s. "
                    f"Default playback excerpt: "
                    f"{float(intended_playback_duration):.3f}s."
                )
        elif duration > maximum_duration:
            raise AudioLibraryError(
                "The recording exceeds the curated maximum "
                f"({duration:.3f}s measured; {maximum_duration:.3f}s expected)."
            )
        quality = technical.get("quality", {})
        with self._lock:
            if item is not None:
                item["processing_stage"] = "telephone_quality_validation"
                item["telephone_quality_diagnostics"] = {
                    "quality_status": quality.get("status"),
                    "peak_dbfs": quality.get("peak_dbfs"),
                    "rms_dbfs": quality.get("rms_dbfs"),
                    "clipped_fraction": quality.get("clipped_fraction"),
                    "sample_count": quality.get("sample_count"),
                    "acceptable_ranges": {
                        "peak_dbfs": "at least -54.19 dBFS and below -0.46 dBFS",
                        "rms_dbfs": "at least -66.23 dBFS and below -6.23 dBFS",
                        "clipped_fraction": "at most 0.001",
                    },
                    "quality_measurement": quality.get("measurement"),
                    "local_gain_recovery_db": telephone_gain_db,
                }
                self._save_jobs()
        if quality.get("status") != "valid":
            master_reference = None
            if item is not None:
                saved_response = self._response_path(item)
                if saved_response is not None:
                    master_reference = saved_response.relative_to(
                        self.root
                    ).as_posix()
            diagnostic = {
                "processing_stage": "telephone_quality_validation",
                "failed_quality_check": quality.get("status", "quality_measurement_missing"),
                "measured": {
                    "peak_dbfs": quality.get("peak_dbfs"),
                    "rms_dbfs": quality.get("rms_dbfs"),
                    "clipped_fraction": quality.get("clipped_fraction"),
                    "sample_count": quality.get("sample_count"),
                },
                "expected": {
                    "peak_dbfs": "at least -54.19 dBFS and below -0.46 dBFS",
                    "rms_dbfs": "at least -66.23 dBFS and below -6.23 dBFS",
                    "clipped_fraction": "at most 0.001",
                },
                "master_duration_seconds": duration,
                "master_reference": master_reference,
                "deterministic_local_recovery_possible": False,
                "local_gain_recovery_attempted": telephone_gain_db != 0.0,
                "local_gain_recovery_db": telephone_gain_db,
                "human_listening_review_required": True,
                "provider_request_made_for_recovery": False,
            }
            message = (
                "The telephone derivative failed quality check "
                f"{quality.get('status', 'unknown')} "
                f"(peak {quality.get('peak_dbfs')} dBFS, RMS "
                f"{quality.get('rms_dbfs')} dBFS, clipped fraction "
                f"{quality.get('clipped_fraction')}; expected peak "
                "-54.19 to below -0.46 dBFS, RMS -66.23 to below -6.23 "
                "dBFS, and clipped fraction at most 0.001). "
            )
            if master_reference:
                message += f"Saved master recovery reference: {master_reference}. "
            message += (
                "A safe local gain adjustment was attempted; "
                if telephone_gain_db != 0.0
                else "No safe local correction is available; "
            )
            message += "human listening review is required."
            raise AudioQualityError(message, diagnostics=diagnostic)
        with self._lock:
            if item is not None:
                item["processing_stage"] = "asset_registration"
                self._save_jobs()
        source["technical_validation_status"] = "valid"
        metadata = _asset_metadata(spec, source)
        asset = self.library.add_recording(
            spec["id"],
            content,
            filename,
            metadata,
            telephone_gain_db=telephone_gain_db,
        )
        with self._lock:
            if item is not None:
                item["processing_stage"] = "asset_registered"
                self._save_jobs()
        return asset

    def _journal_speech_request(self, job_id, item_index):
        with self._lock:
            job = self._jobs[job_id]
            item = job["items"][item_index]
            retry_budget = item.get("retry_request_budget", 0)
            if retry_budget:
                if (
                    job.get("reserved_retry_requests", 0) < 1
                    or job.get("actual_attempted_requests", 0)
                    >= job.get("approved_request_budget", 0)
                ):
                    raise AudioPreparationError(
                        "The reserved speech retry request is no longer available."
                    )
                item["retry_request_budget"] = retry_budget - 1
                job["reserved_retry_requests"] -= 1
            elif (
                job["actual_attempted_requests"]
                + job.get("reserved_retry_requests", 0)
                >= job["approved_request_budget"]
            ):
                raise AudioPreparationError(
                    "The approved speech request budget is exhausted."
                )
            job["actual_attempted_requests"] += 1
            job["reserved_request_upper_bound"] = job["actual_attempted_requests"]
            item["provider_attempt_count"] = item.get("provider_attempt_count", 0) + 1
            item["provider_request_state"] = "reserved_before_request"
            job["updated_at"] = self._now()
            self._save_jobs()

    def _journal_music_request(self, job_id, item_index):
        with self._lock:
            job = self._jobs[job_id]
            item = job["items"][item_index]
            if self._response_path(item) is not None:
                raise AudioPreparationError(
                    "A saved Lyria response must be recovered locally before "
                    "another paid request can be considered."
                )
            if len(self.library.list_assets(include_disabled=True)) >= MAX_ASSET_COUNT:
                raise AudioLibraryError(
                    "The audio library has reached its recording limit."
                )
            if (
                not getattr(self.library, "ffmpeg_path", None)
                or not getattr(self.library, "ffprobe_path", None)
            ):
                raise AudioPreparationError(
                    "FFmpeg and ffprobe are required to validate and convert "
                    "the generated MP3 before any paid request."
                )
            maximum_duration = getattr(
                self.library, "max_duration_seconds", 600
            )
            estimated_storage = (
                MAX_UPLOAD_BYTES
                + maximum_duration
                * 8000
                * 2
            )
            self.library._check_storage(estimated_storage)
            retry_budget = item.get("retry_paid_request_budget", 0)
            if retry_budget:
                if (
                    job.get("reserved_paid_music_retries", 0) < 1
                    or job.get("actual_attempted_paid_requests", 0)
                    >= job.get("approved_paid_music_requests", 0)
                ):
                    raise AudioPreparationError(
                        "The reserved Lyria retry request is no longer available."
                    )
                item["retry_paid_request_budget"] = retry_budget - 1
                job["reserved_paid_music_retries"] -= 1
            elif (
                job.get("actual_attempted_paid_requests", 0)
                + job.get("reserved_paid_music_retries", 0)
                >= job.get("approved_paid_music_requests", 0)
            ):
                raise AudioPreparationError(
                    "The approved Lyria music request budget is exhausted."
                )
            job["actual_attempted_paid_requests"] += 1
            item["paid_request_attempt_count"] += 1
            item["paid_request_state"] = "reserved_before_request"
            job["updated_at"] = self._now()
            self._save_jobs()

    def _journal_music_response(
        self, job_id, item_index, provider_usage=None, content=None
    ):
        self._save_paid_response(
            job_id, item_index, provider_usage, content
        )

    def _process_item(self, job_id, item_index):
        with self._lock:
            item = self._jobs[job_id]["items"][item_index]
            spec = copy.deepcopy(item.get("spec"))
            phrase = copy.deepcopy(item.get("phrase"))
            asset_id = item["asset_id"]
            recovered_paid_response = self._load_paid_response(item)
        existing_asset = self.library.get_asset(asset_id)
        if existing_asset:
            if recovered_paid_response is not None:
                if _audio_is_usable(existing_asset, self.library):
                    self._discard_paid_response(job_id, item_index)
            if (
                existing_asset.get("enabled", True) is True
                and _audio_is_usable(existing_asset, self.library)
            ):
                return "already_present"
            review_reason = _audio_review_reason(
                existing_asset, self.library
            )
            diagnostics = {
                "processing_stage": "existing_asset_review",
                "asset_id": asset_id,
                "approval_status": existing_asset.get("technical_metadata", {}).get(
                    "approval_status", "not_approved"
                ),
                "review_reason": review_reason,
                "deterministic_local_recovery_possible": False,
                "human_listening_review_required": True,
            }
            return "needs_review", review_reason, diagnostics
        if phrase:
            asset = prepare_operator_phrase(
                self.library,
                self.engine,
                phrase,
                max_attempts=1,
                before_provider_request=lambda: self._journal_speech_request(
                    job_id, item_index
                ),
            )
        else:
            asset = self._build_asset(
                spec,
                before_paid_request=lambda: self._journal_music_request(
                    job_id, item_index
                ),
                after_paid_response=lambda provider_usage=None, content=None: (
                    self._journal_music_response(
                        job_id, item_index, provider_usage, content
                    )
                ),
                acquisition_diagnostics_callback=lambda diagnostics: (
                    self._save_source_diagnostics(
                        job_id, item_index, diagnostics
                    )
                ),
                recovered_paid_response=recovered_paid_response,
                job_id=job_id,
                item_index=item_index,
            )
            if spec.get("source_kind") == "google_lyria":
                self._discard_paid_response(job_id, item_index)
        if asset.get("enabled", True) is True and _audio_is_usable(
            asset, self.library
        ):
            return "completed"
        review_reason = _audio_review_reason(asset, self.library)
        diagnostics = {
            "processing_stage": "asset_eligibility_review",
            "asset_id": asset_id,
            "approval_status": asset.get("technical_metadata", {}).get(
                "approval_status", "not_approved"
            ),
            "review_reason": review_reason,
            "deterministic_local_recovery_possible": False,
            "human_listening_review_required": True,
        }
        return "needs_review", review_reason, diagnostics

    def _save_source_diagnostics(self, job_id, item_index, diagnostics):
        with self._lock:
            job = self._jobs[job_id]
            job["items"][item_index]["source_diagnostics"] = copy.deepcopy(
                diagnostics
            )
            job["updated_at"] = self._now()
            self._save_jobs()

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
                    pending_items = [
                        (index, item)
                        for index, item in enumerate(job["items"])
                        if item.get("status") == "pending"
                    ]
                    pending_index = None
                    if job.get("kind") == "operator_speech":
                        pending_index = next(
                            (
                                index
                                for index, item in pending_items
                                if item.get("retry_request_budget", 0) > 0
                            ),
                            None,
                        )
                        if (
                            pending_index is None
                            and job.get("actual_attempted_requests", 0)
                            + job.get("reserved_retry_requests", 0)
                            < job.get("approved_request_budget", 0)
                        ):
                            pending_index = next(
                                (
                                    index
                                    for index, item in pending_items
                                    if item.get("retry_request_budget", 0) <= 0
                                ),
                                None,
                            )
                    elif job.get("kind") == "collection":
                        pending_index = next(
                            (
                                index
                                for index, item in pending_items
                                if item.get("spec", {}).get("source_kind")
                                != "google_lyria"
                            ),
                            None,
                        )
                        if pending_index is None:
                            pending_index = next(
                                (
                                    index
                                    for index, item in pending_items
                                    if item.get("spec", {}).get("source_kind")
                                    == "google_lyria"
                                    and self._response_path(item) is not None
                                ),
                                None,
                            )
                        if pending_index is None:
                            pending_index = next(
                                (
                                    index
                                    for index, item in pending_items
                                    if item.get("spec", {}).get("source_kind")
                                    == "google_lyria"
                                    and item.get("retry_paid_request_budget", 0) > 0
                                ),
                                None,
                            )
                        if pending_index is None and (
                            job.get("actual_attempted_paid_requests", 0)
                            + job.get("reserved_paid_music_retries", 0)
                            < job.get("approved_paid_music_requests", 0)
                        ):
                            pending_index = next(
                                (
                                    index
                                    for index, item in pending_items
                                    if item.get("spec", {}).get("source_kind")
                                    == "google_lyria"
                                    and item.get("retry_paid_request_budget", 0) <= 0
                                ),
                                None,
                            )
                    else:
                        pending_index = (
                            pending_items[0][0] if pending_items else None
                        )
                    if pending_index is None:
                        break
                    item = job["items"][pending_index]
                    item["status"] = "running"
                    item["attempt_count"] = item.get("attempt_count", 0) + 1
                    item["error"] = None
                    item["source_diagnostics"] = None
                    job["status"] = "running"
                    if job.get("kind") == "collection":
                        eligible_count = sum(
                            current.get("status")
                            not in {"blocked", "skipped", "awaiting_approval"}
                            for current in job["items"]
                        )
                        processed_count = sum(
                            current.get("status")
                            in {
                                "already_present",
                                "completed",
                                "failed",
                                "needs_review",
                                "uncertain",
                            }
                            for current in job["items"]
                        )
                        display_name = item.get("spec", {}).get(
                            "display_name", item["asset_id"]
                        )
                        job["message"] = (
                            f"Preparing recording {processed_count + 1} of "
                            f"{job.get('eligible_item_count', eligible_count)}: "
                            f"{display_name}."
                        )
                    job["updated_at"] = self._now()
                    self._save_jobs()
                try:
                    result = self._process_item(job_id, pending_index)
                    if isinstance(result, tuple) and len(result) == 3:
                        status, error_message, source_diagnostics = result
                    else:
                        status = result
                        error_message = None
                        source_diagnostics = None
                except PaidRequestUncertain as error:
                    status = "uncertain"
                    error_message = _sanitized_error_message(error) or (
                        "The paid request result and billing are uncertain."
                    )
                    source_diagnostics = getattr(error, "diagnostics", None)
                except AudioQualityError as error:
                    status = "needs_review"
                    source_diagnostics = getattr(error, "diagnostics", None)
                    error_message = _sanitized_error_message(error) or (
                        "The telephone derivative failed an audio-quality check."
                    )
                except (
                    AudioLibraryError,
                    AudioStorageLow,
                    AudioPreparationError,
                    OSError,
                    RuntimeError,
                    ValueError,
                ) as error:
                    status = "failed"
                    source_diagnostics = getattr(error, "diagnostics", None)
                    if job.get("kind") == "operator_speech":
                        with self._lock:
                            failed_item = self._jobs[job_id]["items"][pending_index]
                            if failed_item.get("provider_attempt_count", 0):
                                status = "uncertain"
                                self._jobs[job_id]["uncertain_provider_attempts"] += 1
                                error_message = (
                                    "A provider request was attempted but no valid "
                                    "recording was retained; billing or result status "
                                    f"is uncertain ({type(error).__name__})."
                                )
                            else:
                                detail = _sanitized_error_message(
                                    error, maximum=180
                                )
                                error_message = (
                                    "Operator phrase preparation failed locally "
                                    "before provider submission "
                                    f"({detail or type(error).__name__}); "
                                    "no paid request was sent. Check the local "
                                    "Gemini credential and retry."
                                )
                    else:
                        error_message = (
                            _sanitized_error_message(error) or type(error).__name__
                        )
                except Exception as error:
                    LOG.error(
                        "Unexpected audio preparation failure job=%s item=%s type=%s",
                        job_id,
                        self._jobs[job_id]["items"][pending_index]["asset_id"],
                        type(error).__name__,
                    )
                    status = "failed"
                    source_diagnostics = None
                    error_message = (
                        "Unexpected local preparation error: "
                        f"{type(error).__name__}."
                    )
                with self._lock:
                    job = self._jobs[job_id]
                    item = job["items"][pending_index]
                    item["status"] = status
                    item["error"] = error_message
                    if source_diagnostics is not None:
                        item["source_diagnostics"] = copy.deepcopy(
                            source_diagnostics
                        )
                    if status == "completed":
                        item["provider_request_state"] = (
                            "recording_saved"
                            if job.get("kind") == "operator_speech"
                            else item.get("provider_request_state")
                        )
                        if item.get("spec", {}).get("source_kind") == "google_lyria":
                            item["paid_request_state"] = "recording_saved"
                    elif status == "uncertain":
                        if item.get("spec", {}).get("source_kind") == "google_lyria":
                            item["paid_request_state"] = "uncertain"
                            job["uncertain_paid_requests"] = (
                                job.get("uncertain_paid_requests", 0) + 1
                            )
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
                    item["status"] in {"failed", "needs_review", "uncertain"}
                    for item in job["items"]
                ):
                    job["status"] = "completed_with_errors"
                    job["message"] = (
                        "Some items failed or need review; failed items may be retried "
                        "individually."
                    )
                    awaiting_paid = sum(
                        item["status"] == "awaiting_approval"
                        and item.get("spec", {}).get("source_kind") == "google_lyria"
                        for item in job["items"]
                    )
                    if awaiting_paid:
                        job["message"] += (
                            f" {awaiting_paid} optional music clip(s) remain "
                            "awaiting separate paid approval."
                        )
                elif any(
                    item["status"] == "awaiting_approval" for item in job["items"]
                ):
                    awaiting_paid = sum(
                        item["status"] == "awaiting_approval"
                        and item.get("spec", {}).get("source_kind") == "google_lyria"
                        for item in job["items"]
                    )
                    job["status"] = "awaiting_approval"
                    job["message"] = (
                        "Free/local preparation is complete; "
                        f"{awaiting_paid} optional music clip(s) require "
                        "separate paid-request approval."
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
