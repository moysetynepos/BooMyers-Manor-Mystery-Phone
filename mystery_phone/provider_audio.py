"""Single-attempt audio provider adapters for advance production only."""

import base64
import hashlib
import http.client
import json
import math
import os
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

if __package__:
    from . import audio_collections, engine
else:
    import audio_collections
    import engine


TTS_MODELS = frozenset({
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
})
LYRIA_MODELS = frozenset({
    audio_collections.LYRIA_3_CLIP_MODEL,
    audio_collections.LYRIA_3_PRO_MODEL,
})
SUPPORTED_MODELS = TTS_MODELS | LYRIA_MODELS
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
DEFAULT_REQUEST_TIMEOUT_SECONDS = 180
CONNECT_TIMEOUT_SECONDS = 15
MIN_REQUEST_TIMEOUT_SECONDS = 30
MAX_REQUEST_TIMEOUT_SECONDS = 300
MAX_RENDERED_TTS_DIRECTION_CHARS = 4096


def _is_positive_finite_timeout(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and value > 0
    except OverflowError:
        return False


def render_tts_prompt(spoken_text, direction=""):
    transcript = spoken_text.strip()
    acting_direction = direction.strip()
    if not acting_direction:
        acting_direction = "No additional accent or acting direction is supplied."
    style = (
        "STRICT ACTING DIRECTION (NOT SPOKEN):\n"
        "Treat the direction below as strict guidance for accent, regional "
        "pronunciation, pitch, cadence, vocal texture, age, and emotion. Commit "
        "fully to the specified performance; do not neutralize or standardize it.\n"
        f"{acting_direction}\n\n"
        "TRANSCRIPT RULE (NOT SPOKEN):\n"
        "Speak only the supplied transcript verbatim. Preserve its punctuation, "
        "contractions, and dialect spellings. Never read labels, acting directions, "
        "stage directions, or commentary aloud."
    )
    return {"spoken_text": transcript, "style": style}


class ProviderAudioError(RuntimeError):
    """A provider request failed without exposing request or credential data."""

    def __init__(
        self,
        code,
        message,
        *,
        billing_uncertain=False,
        status_code=None,
        timeout_seconds=None,
    ):
        super().__init__(message)
        self.code = code
        self.billing_uncertain = bool(billing_uncertain)
        self.status_code = status_code
        self.timeout_seconds = timeout_seconds


class BillingUncertainTimeoutError(ProviderAudioError):
    """A provider timed out after a request may already have been billed."""

    def __init__(
        self,
        message,
        *,
        status_code=None,
        code="billing_uncertain_timeout",
        timeout_seconds=None,
    ):
        super().__init__(
            code,
            message,
            billing_uncertain=True,
            status_code=status_code,
            timeout_seconds=timeout_seconds,
        )


class _ProviderTLSHandshakeError(OSError):
    """A TLS handshake failed before the HTTP request body was sent."""


class _ProviderPreSendTimeout(TimeoutError):
    """A connection timeout occurred before the HTTP request body was sent."""


class _ProviderPreSendConnectionError(OSError):
    """A connection setup failure occurred before the HTTP request was sent."""


class _ProviderHTTPSConnection(http.client.HTTPSConnection):
    def __init__(
        self,
        *args,
        timing_callback=None,
        response_timeout=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._timing_callback = timing_callback
        self._provider_connection_ready = False
        self._provider_request_sent = False
        self._response_timeout = (
            response_timeout
            if _is_positive_finite_timeout(response_timeout)
            else self.timeout
        )

    def _notify_timing(self, event):
        if callable(self._timing_callback):
            try:
                self._timing_callback(event, time.time(), error_code=None)
            except Exception:
                pass

    def connect(self):
        response_timeout = self._response_timeout
        connect_timeout = CONNECT_TIMEOUT_SECONDS
        if _is_positive_finite_timeout(response_timeout):
            connect_timeout = min(connect_timeout, response_timeout)
        self.timeout = connect_timeout
        try:
            self._notify_timing("connect_attempt")
            super().connect()
        except ssl.SSLError as error:
            self.close()
            raise _ProviderTLSHandshakeError(
                "TLS handshake failed before the request was sent."
            ) from error
        except TimeoutError as error:
            self.close()
            raise _ProviderPreSendTimeout(
                "The connection timed out before the request was sent."
            ) from error
        except OSError as error:
            self.close()
            raise _ProviderPreSendConnectionError(
                "The provider connection failed before the request was sent."
            ) from error
        except Exception:
            self.close()
            raise
        finally:
            self.timeout = response_timeout
        self._provider_connection_ready = True
        try:
            if self.sock is not None:
                self._enable_keepalive(self.sock)
                if _is_positive_finite_timeout(response_timeout):
                    self.sock.settimeout(response_timeout)
        except OSError as error:
            self.close()
            raise _ProviderPreSendConnectionError(
                "The provider connection setup failed before the request was sent."
            ) from error

    @staticmethod
    def _enable_keepalive(sock):
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            return
        if not sys.platform.startswith("linux"):
            return
        for option_name, value in (
            ("TCP_KEEPIDLE", 30),
            ("TCP_KEEPINTVL", 10),
            ("TCP_KEEPCNT", 6),
        ):
            option = getattr(socket, option_name, None)
            if option is not None:
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, option, value)
                except OSError:
                    continue

    def send(self, data):
        if self.sock is None:
            if self.auto_open:
                self.connect()
            else:
                raise http.client.NotConnected()
        if data and not self._provider_request_sent:
            self._provider_request_sent = True
            self._notify_timing("request_sent")
        return super().send(data)

    def getresponse(self, *args, **kwargs):
        try:
            return super().getresponse(*args, **kwargs)
        except Exception:
            self.close()
            raise


class _ProviderHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        kwargs = {"context": self._context}
        if hasattr(self, "_check_hostname"):
            kwargs["check_hostname"] = self._check_hostname
        timing_callback = getattr(
            request,
            "_provider_timing_callback",
            None,
        )
        if callable(timing_callback):
            kwargs["timing_callback"] = timing_callback
        response_timeout = getattr(
            request,
            "_provider_response_timeout",
            None,
        )
        if response_timeout is not None:
            kwargs["response_timeout"] = response_timeout
        return self.do_open(_ProviderHTTPSConnection, request, **kwargs)


def _notify_request_timing(callback, event, error_code=None):
    if callable(callback):
        try:
            callback(event, time.time(), error_code=error_code)
        except Exception:
            pass


def _definite_pre_send_failure(error):
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    return isinstance(
        reason,
        (
            socket.gaierror,
            ConnectionRefusedError,
            _ProviderTLSHandshakeError,
            _ProviderPreSendTimeout,
            _ProviderPreSendConnectionError,
        ),
    )


def _network_failure(error, *, timeout_seconds):
    if _definite_pre_send_failure(error):
        return ProviderAudioError(
            "provider_connection_failed",
            "The provider connection could not be established; no request was sent.",
        )
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return BillingUncertainTimeoutError(
            "The provider request timed out or its response was incomplete; do not retry.",
            code="billing_uncertain_timeout",
            timeout_seconds=timeout_seconds,
        )
    return BillingUncertainTimeoutError(
        "The provider connection ended before a complete response arrived; do not retry.",
        code="connection_lost",
        timeout_seconds=timeout_seconds,
    )


class AudioProviderClient:
    """Hard-capped provider facade that checkpoints each request before dispatch."""

    def __init__(
        self,
        provider=None,
        *,
        max_requests=0,
        request_count=0,
        on_request_start=None,
    ):
        if (
            type(max_requests) is not int
            or max_requests < 0
            or type(request_count) is not int
            or request_count < 0
            or request_count > max_requests
        ):
            raise ValueError("The provider request ceiling is invalid.")
        self.provider = provider or GeminiAudioProvider()
        self.max_requests = max_requests
        self.request_count = request_count
        self.on_request_start = on_request_start
        self._lock = threading.Lock()

    def _before_send(self):
        with self._lock:
            if self.request_count >= self.max_requests:
                raise ProviderAudioError(
                    "hard_request_limit_reached",
                    "The approved provider request ceiling has been reached; no request was sent.",
                )
            next_count = self.request_count + 1
            if self.on_request_start is not None:
                try:
                    self.on_request_start(next_count)
                except ProviderAudioError:
                    raise
                except Exception:
                    raise ProviderAudioError(
                        "request_checkpoint_failed",
                        "The request counter could not be saved; no provider request was sent.",
                    ) from None
            self.request_count = next_count

    def _record_provider_error(self, error):
        if (
            (
                error.code == "rate_limited"
                and error.status_code == 429
                or error.code == "provider_connection_failed"
            )
            and not error.billing_uncertain
        ):
            with self._lock:
                if self.request_count > 0:
                    self.request_count -= 1

    def synthesize_speech(self, *args, **kwargs):
        self._before_send()
        try:
            return self.provider.synthesize_speech(*args, **kwargs)
        except ProviderAudioError as error:
            self._record_provider_error(error)
            raise

    def synthesize_multi_speaker_speech(self, *args, **kwargs):
        self._before_send()
        try:
            return self.provider.synthesize_multi_speaker_speech(
                *args,
                **kwargs,
            )
        except ProviderAudioError as error:
            self._record_provider_error(error)
            raise

    def generate_music(self, *args, **kwargs):
        self._before_send()
        try:
            return self.provider.generate_music(*args, **kwargs)
        except ProviderAudioError as error:
            self._record_provider_error(error)
            raise

    def generate_sound_effect(self, *args, **kwargs):
        self._before_send()
        try:
            return self.provider.generate_sound_effect(*args, **kwargs)
        except ProviderAudioError as error:
            self._record_provider_error(error)
            raise


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class ElevenLabsSfxProvider:
    """Single-attempt ElevenLabs Sound Effects v3 client for advance production."""

    ENDPOINT = (
        "https://api.elevenlabs.io/v1/sound-generation"
        "?output_format=mp3_44100_128"
    )
    MODEL_ID = "eleven_text_to_sound_v3"

    def __init__(
        self,
        opener=None,
        timeout_seconds=None,
        api_key_provider=None,
        options=None,
    ):
        if api_key_provider is not None and not callable(api_key_provider):
            raise TypeError("The provider credential source must be callable.")
        self.opener = opener or urllib.request.build_opener(
            _ProviderHTTPSHandler(),
            _NoRedirect(),
        )
        configured_timeout = timeout_seconds
        if configured_timeout is None:
            configured_timeout = (
                options.get("gemini_request_timeout_seconds")
                if isinstance(options, dict)
                else None
            )
        if configured_timeout is None:
            configured_timeout = os.environ.get(
                "GEMINI_REQUEST_TIMEOUT_SECONDS"
            )
        self.timeout_seconds = _request_timeout_seconds(configured_timeout)
        self.api_key_provider = api_key_provider

    def generate_sound_effect(
        self,
        prompt,
        *,
        duration_seconds=None,
        loop=False,
        prompt_influence=0.35,
    ):
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or len(prompt.strip()) > 450
        ):
            raise ProviderAudioError(
                "invalid_prompt",
                "The sound-effect prompt must contain 1 to 450 characters.",
            )
        if type(loop) is not bool:
            raise ProviderAudioError(
                "invalid_loop",
                "The sound-effect loop setting must be enabled or disabled.",
            )
        if (
            isinstance(prompt_influence, bool)
            or not isinstance(prompt_influence, (int, float))
            or not math.isfinite(prompt_influence)
            or not 0.0 <= prompt_influence <= 1.0
        ):
            raise ProviderAudioError(
                "invalid_prompt_influence",
                "Prompt influence must be from 0.0 to 1.0.",
            )
        payload = {
            "text": prompt.strip(),
            "model_id": self.MODEL_ID,
            "loop": loop,
            "prompt_influence": float(prompt_influence),
        }
        if duration_seconds is not None:
            if (
                isinstance(duration_seconds, bool)
                or not isinstance(duration_seconds, (int, float))
                or not math.isfinite(duration_seconds)
                or not 0.5 <= duration_seconds <= 30.0
            ):
                raise ProviderAudioError(
                    "invalid_duration",
                    "Sound-effect duration must be from 0.5 to 30.0 seconds.",
                )
            payload["duration_seconds"] = float(duration_seconds)
        request = urllib.request.Request(
            self.ENDPOINT,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "xi-api-key": self._api_key(),
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
                "Connection": "close",
            },
            method="POST",
        )
        return self._open(request)

    def _api_key(self):
        try:
            value = (
                self.api_key_provider()
                if self.api_key_provider is not None
                else None
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            value = None
        if isinstance(value, str):
            value = value.strip()
        if not isinstance(value, str) or not value:
            value = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        if not value:
            raise ProviderAudioError(
                "credential_unavailable",
                "The ElevenLabs API key is not configured; no request was sent.",
            )
        return value

    @staticmethod
    def _http_error(error):
        if error.code == 429:
            return ProviderAudioError(
                "rate_limited",
                "ElevenLabs rate-limited the request (HTTP 429). No retry was made.",
                status_code=error.code,
            )
        if error.code == 401:
            return ProviderAudioError(
                "api_key_rejected",
                "ElevenLabs rejected the API key (HTTP 401). Check the add-on Configuration.",
                status_code=error.code,
            )
        if error.code == 403:
            return ProviderAudioError(
                "permission_denied",
                "The ElevenLabs account does not have permission for Sound Effects v3 (HTTP 403).",
                status_code=error.code,
            )
        if error.code == 408 or error.code >= 500:
            return BillingUncertainTimeoutError(
                f"ElevenLabs returned HTTP {error.code}; do not repeat this request.",
                status_code=error.code,
                code="provider_rejected",
            )
        return ProviderAudioError(
            "provider_rejected",
            f"ElevenLabs rejected the sound-effect request (HTTP {error.code}).",
            status_code=error.code,
        )

    def _open(self, request):
        try:
            with self.opener.open(
                request,
                timeout=self.timeout_seconds,
            ) as response:
                final = urllib.parse.urlsplit(response.geturl())
                if (
                    final.scheme != "https"
                    or final.hostname != "api.elevenlabs.io"
                    or final.port not in (None, 443)
                ):
                    raise BillingUncertainTimeoutError(
                        "ElevenLabs redirected outside its approved HTTPS endpoint.",
                        code="unsafe_redirect",
                    )
                status_code = response.getcode()
                if status_code < 200 or status_code >= 300:
                    error = urllib.error.HTTPError(
                        request.full_url,
                        status_code,
                        "Provider rejected request",
                        response.headers,
                        None,
                    )
                    raise self._http_error(error)
                content_length = response.headers.get("Content-Length")
                expected_length = None
                if content_length is not None:
                    try:
                        expected_length = int(content_length)
                    except (TypeError, ValueError):
                        raise BillingUncertainTimeoutError(
                            "ElevenLabs returned an invalid audio length; do not retry.",
                            code="incomplete_stream",
                        ) from None
                    if expected_length < 1 or expected_length > MAX_RESPONSE_BYTES:
                        raise BillingUncertainTimeoutError(
                            "ElevenLabs returned an invalid or oversized audio response; do not retry.",
                            code="incomplete_stream",
                        )
                content = response.read(MAX_RESPONSE_BYTES + 1)
                if expected_length is not None and len(content) != expected_length:
                    raise BillingUncertainTimeoutError(
                        "The ElevenLabs audio response was truncated; do not repeat this request.",
                        code="incomplete_stream",
                    )
        except urllib.error.HTTPError as error:
            try:
                provider_error = self._http_error(error)
            finally:
                error.close()
            raise provider_error from None
        except (TimeoutError, socket.timeout) as error:
            if _definite_pre_send_failure(error):
                raise ProviderAudioError(
                    "provider_connection_failed",
                    "The provider connection timed out before the request was sent.",
                ) from None
            raise BillingUncertainTimeoutError(
                "The ElevenLabs request timed out or its response was incomplete; do not retry.",
                timeout_seconds=self.timeout_seconds,
            ) from None
        except (http.client.HTTPException, OSError, urllib.error.URLError) as error:
            raise _network_failure(
                error,
                timeout_seconds=self.timeout_seconds,
            ) from None
        if len(content) > MAX_RESPONSE_BYTES:
            raise BillingUncertainTimeoutError(
                "The ElevenLabs audio response exceeded the safe size limit; do not retry.",
                code="incomplete_stream",
            )
        if not content:
            raise BillingUncertainTimeoutError(
                "ElevenLabs returned no usable sound-effect audio; do not retry.",
                code="incomplete_stream",
            )
        return content


class MockAudioProvider:
    """Deterministic, provider-free audio for tests and offline rehearsal."""

    def synthesize_speech(self, text, voice, direction="", model=None):
        return engine._tts_pcm_from_response({
            "candidates": [{
                "content": {
                    "parts": [{
                        "inlineData": {
                            "data": base64.b64encode(
                                _mock_pcm(text, voice, direction, model)
                            ).decode("ascii")
                        }
                    }]
                }
            }]
        })

    def synthesize_multi_speaker_speech(self, turns, speaker_voices, model):
        text = " ".join(turn["text"] for turn in turns)
        direction = "\n".join(turn.get("direction", "") for turn in turns)
        voices = "\0".join(speaker_voices.values())
        duration = max(1.2, min(90.0, len(text.split()) / 2.5))
        return _mock_pcm(
            text,
            voices,
            direction,
            model,
            duration=duration,
        )

    def generate_music(self, prompt, model, duration_seconds):
        if model not in LYRIA_MODELS:
            raise ProviderAudioError("unsupported_model", "The selected music model is unsupported.")
        return _mock_pcm(prompt, model, str(duration_seconds), model, duration=duration_seconds)


class GeminiAudioProvider:
    """One HTTP request per item; uncertain outcomes are never retried."""

    def __init__(
        self,
        provider_engine=None,
        opener=None,
        timeout_seconds=None,
        api_key_provider=None,
        options=None,
    ):
        if api_key_provider is not None and not callable(api_key_provider):
            raise TypeError("The provider credential source must be callable.")
        self.engine = provider_engine or engine
        self.opener = opener or urllib.request.build_opener(
            _ProviderHTTPSHandler(),
            _NoRedirect(),
        )
        configured_timeout = timeout_seconds
        if configured_timeout is None:
            configured_timeout = (
                options.get("gemini_request_timeout_seconds")
                if isinstance(options, dict)
                else None
            )
        if configured_timeout is None:
            configured_timeout = os.environ.get("GEMINI_REQUEST_TIMEOUT_SECONDS")
        self.timeout_seconds = _request_timeout_seconds(configured_timeout)
        self.api_key_provider = api_key_provider

    def synthesize_speech(
        self,
        text,
        voice,
        direction="",
        model="gemini-3.8-flash-tts",
        request_timing_callback=None,
    ):
        if model not in TTS_MODELS:
            raise ProviderAudioError("unsupported_model", "The selected speech model is unsupported.")
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ProviderAudioError("invalid_speech", "The authored speech item is invalid.")
        if not isinstance(voice, str) or not voice.strip() or len(voice) > 120:
            raise ProviderAudioError("invalid_voice", "The selected voice is invalid.")
        if (
            not isinstance(direction, str)
            or len(direction) > MAX_RENDERED_TTS_DIRECTION_CHARS
        ):
            raise ProviderAudioError(
                "invalid_direction",
                "The acting direction exceeds the supported prompt length.",
            )
        prompt = render_tts_prompt(text, direction)
        part = {
            "text": prompt["spoken_text"],
            "speechMetadata": {"style": prompt["style"]},
        }
        payload = {
            "contents": [{"role": "user", "parts": [part]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice}
                    }
                },
            },
        }
        response = self._post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            payload,
            request_timing_callback=request_timing_callback,
        )
        try:
            pcm = engine._tts_pcm_from_response(response)
        except Exception:
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "incomplete_stream",
            )
            raise BillingUncertainTimeoutError(
                "The provider response did not contain complete usable speech audio.",
                code="incomplete_stream",
                timeout_seconds=self.timeout_seconds,
            ) from None
        if not pcm or len(pcm) % 2:
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "invalid_audio",
            )
            raise BillingUncertainTimeoutError(
                "The provider response contained incomplete speech audio.",
                code="invalid_audio",
            )
        return pcm

    def synthesize_multi_speaker_speech(
        self,
        turns,
        speaker_voices,
        model,
        request_timing_callback=None,
    ):
        if model not in TTS_MODELS:
            raise ProviderAudioError(
                "unsupported_model",
                "The selected speech model is unsupported.",
            )
        if (
            not isinstance(turns, list)
            or not 2 <= len(turns) <= 6
            or not isinstance(speaker_voices, dict)
            or len(speaker_voices) != 2
        ):
            raise ProviderAudioError(
                "invalid_multi_speaker_request",
                "A multi-speaker speech request needs two speakers and two to six turns.",
            )
        if any(
            not isinstance(speaker_id, str)
            or not speaker_id
            or not isinstance(voice, str)
            or not voice.strip()
            or len(voice) > 120
            for speaker_id, voice in speaker_voices.items()
        ):
            raise ProviderAudioError(
                "invalid_multi_speaker_request",
                "The multi-speaker voice mapping is invalid.",
            )
        labels = {
            speaker_id: f"Speaker{index}"
            for index, speaker_id in enumerate(speaker_voices, start=1)
        }
        parts = []
        for turn in turns:
            if (
                not isinstance(turn, dict)
                or turn.get("speaker_id") not in labels
                or not isinstance(turn.get("text"), str)
                or not turn["text"].strip()
                or len(turn["text"]) > 4000
                or not isinstance(turn.get("direction", ""), str)
                or len(turn.get("direction", ""))
                > MAX_RENDERED_TTS_DIRECTION_CHARS
            ):
                raise ProviderAudioError(
                    "invalid_multi_speaker_request",
                    "A multi-speaker dialogue turn is invalid.",
                )
            prompt = render_tts_prompt(
                turn["text"],
                turn.get("direction", ""),
            )
            speech_metadata = {"speaker": labels[turn["speaker_id"]]}
            if prompt["style"]:
                speech_metadata["style"] = prompt["style"]
            parts.append({
                "text": prompt["spoken_text"],
                "speechMetadata": speech_metadata,
            })
        speaker_voice_configs = [
            {
                "speaker": labels[speaker_id],
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice}
                },
            }
            for speaker_id, voice in speaker_voices.items()
        ]
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "multiSpeakerVoiceConfig": {
                        "speakerVoiceConfigs": speaker_voice_configs,
                    }
                },
            },
        }
        response = self._post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            payload,
            request_timing_callback=request_timing_callback,
        )
        try:
            pcm = engine._tts_pcm_from_response(response)
        except Exception:
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "incomplete_stream",
            )
            raise BillingUncertainTimeoutError(
                "The provider response did not contain complete usable multi-speaker audio.",
                code="incomplete_stream",
                timeout_seconds=self.timeout_seconds,
            ) from None
        if not pcm or len(pcm) % 2:
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "invalid_audio",
            )
            raise BillingUncertainTimeoutError(
                "The provider response contained incomplete multi-speaker audio.",
                code="invalid_audio",
            )
        return pcm

    def generate_music(
        self,
        prompt,
        model,
        duration_seconds,
        request_timing_callback=None,
    ):
        if model not in LYRIA_MODELS:
            raise ProviderAudioError("unsupported_model", "The selected music model is unsupported.")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
            raise ProviderAudioError("invalid_prompt", "The authored music direction is invalid.")
        payload = json.dumps(
            {"model": model, "input": prompt.strip()},
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "x-goog-api-key": self._api_key(),
                "Connection": "close",
            },
            method="POST",
        )
        response_body = self._open(
            request,
            request_timing_callback=request_timing_callback,
        )
        try:
            data = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "incomplete_stream",
            )
            raise BillingUncertainTimeoutError(
                "The provider response was incomplete or invalid.",
                code="incomplete_stream",
                timeout_seconds=self.timeout_seconds,
            ) from None
        output = data.get("output_audio") if isinstance(data, dict) else None
        encoded = output.get("data") if isinstance(output, dict) else None
        if not isinstance(encoded, str):
            for step in data.get("steps", []) if isinstance(data, dict) else []:
                if not isinstance(step, dict) or step.get("type") != "model_output":
                    continue
                for block in step.get("content", []):
                    if (
                        isinstance(block, dict)
                        and block.get("type") == "audio"
                        and isinstance(block.get("data"), str)
                    ):
                        encoded = block["data"]
                        break
                if encoded:
                    break
        try:
            audio = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "incomplete_stream",
            )
            raise BillingUncertainTimeoutError(
                "The provider response contained incomplete music audio.",
                code="incomplete_stream",
                timeout_seconds=self.timeout_seconds,
            ) from None
        if not audio:
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "invalid_audio",
            )
            raise BillingUncertainTimeoutError(
                "The provider response contained no usable music audio.",
                code="invalid_audio",
                timeout_seconds=self.timeout_seconds,
            )
        return audio

    def _api_key(self):
        try:
            value = (
                self.api_key_provider()
                if self.api_key_provider is not None
                else self.engine.get_api_key()
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            raise ProviderAudioError(
                "credential_unavailable",
                "The local provider credential could not be read; no request was sent.",
            ) from None
        if isinstance(value, str):
            value = value.strip()
        if not isinstance(value, str) or not value.strip():
            raise ProviderAudioError(
                "credential_unavailable",
                "The local provider credential is not configured; no request was sent.",
            )
        return value

    def _post_json(
        self,
        url,
        payload,
        *,
        request_timing_callback=None,
    ):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key(),
                "Connection": "close",
            },
            method="POST",
        )
        response_body = self._open(
            request,
            request_timing_callback=request_timing_callback,
        )
        try:
            return json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "incomplete_stream",
            )
            raise BillingUncertainTimeoutError(
                "The provider response was incomplete or invalid.",
                code="incomplete_stream",
                timeout_seconds=self.timeout_seconds,
            ) from None

    def _open(self, request, *, request_timing_callback=None):
        if callable(request_timing_callback):
            request._provider_timing_callback = request_timing_callback
        request._provider_response_timeout = self.timeout_seconds
        try:
            with self.opener.open(request, timeout=self.timeout_seconds) as response:
                final = urllib.parse.urlsplit(response.geturl())
                if (
                    final.scheme != "https"
                    or final.hostname != "generativelanguage.googleapis.com"
                    or final.port not in (None, 443)
                ):
                    raise BillingUncertainTimeoutError(
                        "The provider redirected outside its approved HTTPS endpoint.",
                        code="unsafe_redirect",
                    )
                if response.getcode() < 200 or response.getcode() >= 300:
                    status_code = response.getcode()
                    if status_code == 429:
                        raise ProviderAudioError(
                            "rate_limited",
                            "The provider rejected the request due to rate limiting.",
                            status_code=status_code,
                        )
                    if status_code == 408 or status_code >= 500:
                        raise BillingUncertainTimeoutError(
                            f"The provider returned HTTP {status_code}; do not retry.",
                            status_code=status_code,
                            code="provider_rejected",
                        )
                    raise ProviderAudioError(
                        "provider_rejected",
                        f"The provider returned HTTP {status_code}.",
                        status_code=status_code,
                    )
                content = response.read(MAX_RESPONSE_BYTES + 1)
        except ProviderAudioError as error:
            _notify_request_timing(
                request_timing_callback,
                "failed",
                error.code,
            )
            raise
        except urllib.error.HTTPError as error:
            error.close()
            if error.code == 429:
                provider_error = ProviderAudioError(
                    "rate_limited",
                    "The provider rejected the request due to rate limiting.",
                    status_code=error.code,
                )
            elif error.code == 408 or error.code >= 500:
                provider_error = BillingUncertainTimeoutError(
                    f"The provider returned HTTP {error.code}; do not retry.",
                    status_code=error.code,
                    code="provider_rejected",
                    timeout_seconds=self.timeout_seconds,
                )
            else:
                provider_error = ProviderAudioError(
                    "provider_rejected",
                    f"The provider returned HTTP {error.code}.",
                    status_code=error.code,
                )
            _notify_request_timing(
                request_timing_callback,
                "failed",
                provider_error.code,
            )
            raise provider_error from None
        except (TimeoutError, socket.timeout) as error:
            pre_send = _definite_pre_send_failure(error)
            if pre_send:
                provider_error = ProviderAudioError(
                    "provider_connection_failed",
                    "The provider connection timed out before the request was sent.",
                )
                timing_error_code = "provider_connect_timeout"
            else:
                provider_error = BillingUncertainTimeoutError(
                    "The provider request timed out or its response was incomplete; do not retry.",
                    timeout_seconds=self.timeout_seconds,
                )
                timing_error_code = provider_error.code
            _notify_request_timing(
                request_timing_callback,
                "failed",
                timing_error_code,
            )
            raise provider_error from None
        except (http.client.HTTPException, OSError, urllib.error.URLError) as error:
            provider_error = _network_failure(
                error,
                timeout_seconds=self.timeout_seconds,
            )
            reason = (
                error.reason
                if isinstance(error, urllib.error.URLError)
                else error
            )
            timing_error_code = (
                "provider_connect_timeout"
                if isinstance(reason, _ProviderPreSendTimeout)
                else "provider_tls_handshake_failed"
                if isinstance(reason, _ProviderTLSHandshakeError)
                else "provider_connect_failed"
                if _definite_pre_send_failure(error)
                else provider_error.code
            )
            _notify_request_timing(
                request_timing_callback,
                "failed",
                timing_error_code,
            )
            raise provider_error from None
        if len(content) > MAX_RESPONSE_BYTES:
            _notify_request_timing(
                request_timing_callback,
                "failed",
                "incomplete_stream",
            )
            raise BillingUncertainTimeoutError(
                "The provider response exceeded the safe size limit.",
                code="incomplete_stream",
            )
        return content


def _mock_pcm(text, voice, direction, model, duration=1.2):
    """Return a stable, short 24 kHz WAV without touching the network."""
    import io
    import math
    import struct
    import wave

    seed = hashlib.sha256(
        "\0".join((str(text), str(voice), str(direction), str(model))).encode("utf-8")
    ).digest()
    frequency = 180 + int.from_bytes(seed[:2], "big") % 520
    frame_count = max(1, min(24000 * 30, round(24000 * float(duration))))
    pcm = bytearray(frame_count * 2)
    for index in range(frame_count):
        envelope = min(1.0, index / 240, (frame_count - index) / 480)
        sample = int(2600 * envelope * math.sin(2 * math.pi * frequency * index / 24000))
        struct.pack_into("<h", pcm, index * 2, sample)
    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(24000)
        target.writeframes(pcm)
    return stream.getvalue()


def _request_timeout_seconds(value):
    if isinstance(value, bool):
        return float(DEFAULT_REQUEST_TIMEOUT_SECONDS)
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except (OverflowError, ValueError):
            return float(DEFAULT_REQUEST_TIMEOUT_SECONDS)
    if not isinstance(value, (int, float)):
        return float(DEFAULT_REQUEST_TIMEOUT_SECONDS)
    try:
        value = float(value)
    except OverflowError:
        return float(MAX_REQUEST_TIMEOUT_SECONDS)
    if not math.isfinite(value):
        return float(DEFAULT_REQUEST_TIMEOUT_SECONDS)
    return float(
        min(
            MAX_REQUEST_TIMEOUT_SECONDS,
            max(MIN_REQUEST_TIMEOUT_SECONDS, value),
        )
    )


__all__ = [
    "AudioProviderClient",
    "BillingUncertainTimeoutError",
    "DEFAULT_REQUEST_TIMEOUT_SECONDS",
    "ElevenLabsSfxProvider",
    "GeminiAudioProvider",
    "LYRIA_MODELS",
    "MockAudioProvider",
    "ProviderAudioError",
    "SUPPORTED_MODELS",
    "TTS_MODELS",
]
