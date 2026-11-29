"""A standalone, standard-library-only Gemini diagnostic for BooMyers Manor."""

import argparse
import base64
import getpass
import io
import json
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
from datetime import datetime
from pathlib import Path


STORY_MODEL = "gemini-3.8-flash"
FLASH_LITE_STORY_MODEL = "gemini-3.1-flash-lite"
TTS_MODEL = "gemini-3.8-flash-tts"
MIN_TTS_INTERVAL_SECONDS = 22
TELEPHONE_AUDIO_FILTER = (
    "highpass=f=280,lowpass=f=3350,"
    "acompressor=threshold=-18dB:ratio=2.5:attack=10:release=120,"
    "volume=1.15"
)
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
STOP_CATEGORIES = {
    "authentication",
    "billing",
    "quota_exhausted",
    "rate_limit",
    "model_unavailable",
}
OUTPUT_DIRECTORY = Path(__file__).parent / "diagnostic_output"

OPERATOR = {
    "name": "The Operator",
    "voice": "Kore",
    "style": (
        "A female British G.P.O.-style telephone switchboard operator in a 1940s "
        "radio drama. Professional, authoritative and brisk, with crisp British "
        "diction, dry humour and occasional impatience. Usually composed during "
        "supernatural events, but let a subtle unease emerge around unexplained "
        "exchange activity. Never imitate a specific actor or recording."
    ),
}
BRACKENREID = {
    "name": "Inspector Brackenreid",
    "voice": "Algenib",
    "style": (
        "Low, gravelly Scottish-Canadian English, clipped deliberate pacing, "
        "commanding authority and dry impatience. Original characterization only."
    ),
}
OGDEN = {
    "name": "Dr. Ogden",
    "voice": "Leda",
    "style": (
        "Educated Canadian English, clear feminine mid-range pitch, composed "
        "measured pace and precise, reassuring delivery. Original characterization only."
    ),
}

TESTS = (
    {
        "id": "operator",
        "label": "The Operator voice sample",
        "model": TTS_MODEL,
        "kind": "single",
        "profile": OPERATOR,
        "text": (
            "Good evening. BooMyers Manor Exchange. Your connection is ready. "
            "Kindly refrain from disturbing the apparatus. It has been behaving "
            "rather unusually."
        ),
    },
    {
        "id": "brackenreid",
        "label": "Contrasting male character sample",
        "model": TTS_MODEL,
        "kind": "single",
        "profile": BRACKENREID,
        "text": "Right, then. Keep the line clear and tell me precisely what you heard.",
    },
    {
        "id": "ogden",
        "label": "Second contrasting character sample",
        "model": TTS_MODEL,
        "kind": "single",
        "profile": OGDEN,
        "text": "There is no need to rush. Let us examine the evidence carefully.",
    },
    {
        "id": "two_speaker",
        "label": "Two-speaker dialogue test",
        "model": TTS_MODEL,
        "kind": "multi",
        "turns": (
            (OPERATOR, "Inspector, your connection is ready."),
            (BRACKENREID, "Good. Put me through at once."),
        ),
    },
)


class DiagnosticError(Exception):
    """An API or response failure with a safe, reportable category."""

    def __init__(self, category):
        self.category = category
        super().__init__("Gemini diagnostic failed: " + category)


def classify_error(status=None, response_body=b""):
    """Map API failures to fixed, non-sensitive categories."""
    if isinstance(response_body, bytes):
        text = response_body[:65536].decode("utf-8", errors="ignore").casefold()
    else:
        text = str(response_body)[:65536].casefold()

    if any(term in text for term in ("quota", "resource_exhausted")):
        return "quota_exhausted"
    if status == 429 or "rate limit" in text:
        return "rate_limit"
    if status == 402 or any(term in text for term in ("billing", "payment required", "billing account")):
        return "billing"
    if any(term in text for term in (
        "model not found",
        "model is not found",
        "model not available",
        "model is not available",
        "model unavailable",
        "not supported for",
    )):
        return "model_unavailable"
    if status == 401 or status == 403 or any(
        term in text for term in (
            "api key not valid",
            "unauthenticated",
            "permission denied",
            "invalid api key",
        )
    ):
        return "authentication"
    if status == 404:
        return "model_unavailable"
    if status is not None:
        return "http_error"
    return "other"


def _network_error_category(error):
    """Return a fixed category without including exception or request details."""
    if isinstance(error, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(error, urllib.error.URLError):
        reason = error.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return "timeout"
        return "connection_failure"
    if isinstance(error, (ConnectionError, OSError)):
        return "connection_failure"
    return "other"


def safe_to_continue(category):
    """Known quota, credential, billing, and model errors stop further requests."""
    return category not in STOP_CATEGORIES


class GeminiClient:
    """Makes sequential Gemini requests without putting credentials in URLs."""

    def __init__(self, api_key, opener=None, clock=None, sleeper=None):
        self._api_key = api_key
        self._opener = opener or urllib.request.urlopen
        self._clock = clock or time.monotonic
        self._sleep = sleeper or time.sleep
        self.request_count = 0
        self._last_tts_request = None
        self.last_request_duration = None
        self.last_response_status = None

    def _pace_tts(self):
        if self._last_tts_request is not None:
            elapsed = self._clock() - self._last_tts_request
            remaining = MIN_TTS_INTERVAL_SECONDS - elapsed
            if remaining > 0:
                self._sleep(remaining)

    def generate(self, model, payload, is_tts=False, timeout=60):
        if is_tts:
            self._pace_tts()
            self._last_tts_request = self._clock()

        self.last_response_status = None
        request = urllib.request.Request(
            API_URL.format(model=model),
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
            method="POST",
        )
        self.request_count += 1
        started = self._clock()
        try:
            with self._opener(request, timeout=timeout) as response:
                self.last_response_status = getattr(response, "status", None)
                if self.last_response_status is None:
                    getcode = getattr(response, "getcode", None)
                    if callable(getcode):
                        self.last_response_status = getcode()
                raw_response = response.read()
            return json.loads(raw_response.decode("utf-8"))
        except urllib.error.HTTPError as error:
            self.last_response_status = error.code
            try:
                body = error.read(65536)
            except Exception:
                body = b""
            raise DiagnosticError(classify_error(error.code, body)) from None
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, OSError) as error:
            raise DiagnosticError(_network_error_category(error)) from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise DiagnosticError("invalid_response") from None
        except DiagnosticError:
            raise
        except Exception:
            raise DiagnosticError("other") from None
        finally:
            self.last_request_duration = max(0.0, self._clock() - started)


def _response_parts(response):
    try:
        parts = response["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        raise DiagnosticError("invalid_response") from None
    if not isinstance(parts, list):
        raise DiagnosticError("invalid_response")
    return parts


def _extract_text(response):
    for part in _response_parts(response):
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            return part["text"].strip()
    raise DiagnosticError("invalid_response")


def _extract_pcm(response):
    for part in _response_parts(response):
        if not isinstance(part, dict):
            continue
        inline = part.get("inlineData") or part.get("inline_data")
        if not isinstance(inline, dict) or not inline.get("data"):
            continue
        try:
            audio_data = base64.b64decode(inline["data"], validate=True)
            if audio_data[:4] == b"RIFF":
                with wave.open(io.BytesIO(audio_data), "rb") as audio_file:
                    if (
                        audio_file.getnchannels() != 1
                        or audio_file.getsampwidth() != 2
                        or audio_file.getframerate() != 24000
                        or audio_file.getnframes() == 0
                    ):
                        raise DiagnosticError("invalid_response")
                    audio_data = audio_file.readframes(audio_file.getnframes())
            if not audio_data or len(audio_data) % 2:
                raise DiagnosticError("invalid_response")
            return audio_data
        except DiagnosticError:
            raise
        except Exception:
            raise DiagnosticError("invalid_response") from None
    raise DiagnosticError("invalid_response")


def _single_tts_payload(text, profile):
    return {
        "contents": [{"role": "user", "parts": [{
            "text": text,
            "speechMetadata": {"style": profile["style"]},
        }]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": profile["voice"]}
                }
            },
        },
    }


def _speaker_configs(turns):
    speakers = []
    seen = set()
    for profile, _ in turns:
        if profile["name"] not in seen:
            speakers.append(profile)
            seen.add(profile["name"])
    if len(speakers) != 2:
        raise ValueError("The multi-speaker test requires exactly two profiles.")
    return speakers


def multi_tts_payload(turns):
    speakers = _speaker_configs(turns)
    aliases = {profile["name"]: f"Speaker{index}" for index, profile in enumerate(speakers, 1)}
    return {
        "contents": [{"role": "user", "parts": [
            {
                "text": text,
                "speechMetadata": {
                    "speaker": aliases[profile["name"]],
                    "style": profile["style"],
                },
            }
            for profile, text in turns
        ]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "multiSpeakerVoiceConfig": {
                    "speakerVoiceConfigs": [
                        {
                            "speaker": aliases[profile["name"]],
                            "voiceConfig": {
                                "prebuiltVoiceConfig": {"voiceName": profile["voice"]}
                            },
                        }
                        for profile in speakers
                    ]
                }
            },
        },
    }


def write_wav(path, pcm_data, sample_rate):
    with wave.open(str(path), "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(sample_rate)
        audio_file.writeframes(pcm_data)


def wav_format(path):
    try:
        with wave.open(str(path), "rb") as audio_file:
            return {
                "sample_rate_hz": audio_file.getframerate(),
                "channels": audio_file.getnchannels(),
                "sample_width_bits": audio_file.getsampwidth() * 8,
                "frames": audio_file.getnframes(),
            }
    except (OSError, wave.Error):
        return None


def validate_wav(path, sample_rate):
    audio_format = wav_format(path)
    return bool(
        audio_format
        and audio_format["sample_rate_hz"] == sample_rate
        and audio_format["channels"] == 1
        and audio_format["sample_width_bits"] == 16
        and audio_format["frames"] > 0
    )


def convert_to_telephone_wav(pcm_24k, output_path):
    """Use the engine's FFmpeg chain when present, otherwise its standard-library fallback."""
    if not pcm_24k or len(pcm_24k) % 2:
        raise ValueError("Source PCM must contain complete 16-bit samples.")

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        try:
            with tempfile.TemporaryDirectory() as directory:
                input_path = Path(directory) / "input.wav"
                converted_path = Path(directory) / "telephone.wav"
                write_wav(input_path, pcm_24k, 24000)
                subprocess.run(
                    [
                        ffmpeg_bin, "-y", "-i", str(input_path),
                        "-af", TELEPHONE_AUDIO_FILTER, "-ar", "8000", "-ac", "1",
                        "-c:a", "pcm_s16le", str(converted_path),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if validate_wav(converted_path, 8000):
                    shutil.copyfile(converted_path, output_path)
                    return
        except (OSError, subprocess.SubprocessError):
            pass

    samples = [sample[0] for sample in struct.iter_unpack("<h", pcm_24k)]
    downsampled = [
        max(-32768, min(32767, sum(samples[index:index + 3]) // 3))
        for index in range(0, len(samples) - 2, 3)
    ]
    if not downsampled:
        raise ValueError("Source audio is too short to convert.")
    write_wav(output_path, struct.pack(f"<{len(downsampled)}h", *downsampled), 8000)
    if not validate_wav(output_path, 8000):
        raise ValueError("Telephone WAV format validation failed.")


def _audio_duration(path):
    audio_format = wav_format(path)
    if not audio_format or not audio_format["sample_rate_hz"]:
        return None
    return round(audio_format["frames"] / audio_format["sample_rate_hz"], 2)


def _format_label(audio_format):
    if not audio_format:
        return None
    return (
        f"{audio_format['sample_rate_hz']} Hz, {audio_format['channels']} channel, "
        f"{audio_format['sample_width_bits']}-bit PCM WAV"
    )


def _story_payload():
    return {
        "contents": [{
            "role": "user",
            "parts": [{
                "text": (
                    "For a completely fictional manor mystery, return one small JSON "
                    'object with keys "title" and "opening". Use a fictional title and '
                    "one sentence of atmospheric opening text. Do not use real people "
                    "or locations."
                )
            }],
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingLevel": "low"},
        },
    }


def _record_result(
    test_id, label, model, status, category=None, duration=None, response_status=None
):
    return {
        "test": test_id,
        "label": label,
        "model": model,
        "status": status,
        "response_status": response_status,
        "error_category": category,
        "request_duration_seconds": round(duration, 2) if duration is not None else None,
        "audio_duration_seconds": None,
        "audio_format": None,
        "telephone_conversion_succeeded": None,
    }


def run_diagnostics(
    client,
    output_directory,
    confirm,
    say=print,
    story_only=False,
    story_model=STORY_MODEL,
    story_timeout=None,
):
    """Run only individually confirmed tests; never retries or silently falls back."""
    output_directory = Path(output_directory)
    output_directory.mkdir(parents=True, exist_ok=True)
    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    results = []
    stop = False

    story_label = "Small fictional story-model JSON test"
    if story_only:
        story_label += " (story only; one request; no TTS or retries)"
    say(f"{story_label} ({story_model})")
    if confirm(story_label):
        try:
            response = client.generate(
                story_model,
                _story_payload(),
                timeout=(
                    story_timeout
                    if story_timeout is not None
                    else (120 if story_only else 60)
                ),
            )
            text = _extract_text(response)
            story = json.loads(text)
            if (
                not isinstance(story, dict)
                or not isinstance(story.get("title"), str)
                or not isinstance(story.get("opening"), str)
            ):
                raise DiagnosticError("invalid_response")
            results.append(_record_result(
                "story", story_label, story_model, "success",
                duration=client.last_request_duration,
                response_status=client.last_response_status,
            ))
        except DiagnosticError as error:
            results.append(_record_result(
                "story", story_label, story_model, "failure", error.category,
                client.last_request_duration, client.last_response_status,
            ))
            stop = not safe_to_continue(error.category)
        except (ValueError, TypeError):
            results.append(_record_result(
                "story", story_label, story_model, "failure", "invalid_response",
                client.last_request_duration, client.last_response_status,
            ))
    else:
        results.append(_record_result("story", story_label, story_model, "skipped"))

    if not stop and not story_only:
        for test in TESTS:
            say(f"{test['label']} ({test['model']})")
            if not confirm(test["label"]):
                results.append(_record_result(
                    test["id"], test["label"], test["model"], "skipped"
                ))
                continue
            filename = test["id"]
            original_name = f"{filename}_{run_stamp}_original.wav"
            telephone_name = f"{filename}_{run_stamp}_telephone_8khz.wav"
            original_path = output_directory / original_name
            telephone_path = output_directory / telephone_name
            try:
                if test["kind"] == "single":
                    payload = _single_tts_payload(test["text"], test["profile"])
                else:
                    payload = multi_tts_payload(test["turns"])
                response = client.generate(test["model"], payload, is_tts=True)
                pcm = _extract_pcm(response)
                write_wav(original_path, pcm, 24000)
                if not validate_wav(original_path, 24000):
                    raise DiagnosticError("invalid_response")
                try:
                    convert_to_telephone_wav(pcm, telephone_path)
                    telephone_ok = True
                except (OSError, ValueError, wave.Error):
                    telephone_ok = False
                original_format = wav_format(original_path)
                telephone_format = wav_format(telephone_path) if telephone_ok else None
                record = _record_result(
                    test["id"], test["label"], test["model"], "success",
                    duration=client.last_request_duration,
                    response_status=client.last_response_status,
                )
                record.update({
                    "audio_duration_seconds": _audio_duration(original_path),
                    "audio_file": original_name,
                    "telephone_audio_file": telephone_name if telephone_ok else None,
                    "audio_format": {
                        "original": _format_label(original_format),
                        "telephone": _format_label(telephone_format),
                    },
                    "telephone_conversion_succeeded": telephone_ok,
                })
                results.append(record)
            except DiagnosticError as error:
                results.append(_record_result(
                    test["id"], test["label"], test["model"], "failure",
                    error.category, client.last_request_duration, client.last_response_status,
                ))
                if not safe_to_continue(error.category):
                    stop = True
                    break
            except (OSError, ValueError, wave.Error):
                results.append(_record_result(
                    test["id"], test["label"], test["model"], "failure",
                    "audio_processing", client.last_request_duration,
                    client.last_response_status,
                ))

    report = {
        "test_date_time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "requests_made": client.request_count,
        "tests": results,
    }
    report_path = output_directory / "test_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    say(f"Requests made: {client.request_count}")
    say(f"Local report: {report_path}")
    return report


def _confirm_from_console(label):
    answer = input(f"Make this request? {label} [y/N]: ").strip().casefold()
    return answer == "y"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the standalone BooMyers Gemini diagnostic.")
    story_mode = parser.add_mutually_exclusive_group()
    story_mode.add_argument(
        "--story-only",
        action="store_true",
        help="offer exactly one confirmed story JSON request and skip all TTS tests",
    )
    story_mode.add_argument(
        "--flash-lite-story-only",
        action="store_true",
        help=(
            "offer exactly one confirmed Gemini 3.1 Flash Lite JSON request "
            "with no TTS tests"
        ),
    )
    args = parser.parse_args(argv)
    print("BooMyers Manor - standalone Gemini diagnostic")
    print("No Home Assistant files are read or changed. API requests are never retried.")
    if args.story_only:
        print("Story-only mode: at most one confirmed story request; no TTS requests.")
    if args.flash_lite_story_only:
        print(
            "Gemini 3.1 Flash Lite comparison mode: at most one confirmed story "
            "request; no TTS requests."
        )
    print("Output folder: diagnostic_output (inside this utility folder)")
    if sys.version_info < (3, 8):
        print("Python 3.8 or newer is required. Install a current Python 3 release.")
        return
    api_key = getpass.getpass("Gemini API key (input hidden; not saved): ").strip()
    if not api_key:
        print("No API key entered. No requests were made.")
        return
    client = GeminiClient(api_key)
    try:
        report = run_diagnostics(
            client,
            OUTPUT_DIRECTORY,
            _confirm_from_console,
            story_only=args.story_only or args.flash_lite_story_only,
            story_model=(
                FLASH_LITE_STORY_MODEL
                if args.flash_lite_story_only
                else STORY_MODEL
            ),
            story_timeout=60 if args.flash_lite_story_only else None,
        )
        failures = [
            item for item in report["tests"]
            if item["status"] == "failure"
        ]
        if failures:
            categories = ", ".join(sorted({
                item["error_category"] or "unknown" for item in failures
            }))
            print(f"Some tests did not complete successfully. Sanitised category: {categories}")
        print("Listen to the WAV files in diagnostic_output using Windows Media Player.")
    except Exception:
        print("The diagnostic stopped unexpectedly. No sensitive error details were displayed.")


if __name__ == "__main__":
    main()
