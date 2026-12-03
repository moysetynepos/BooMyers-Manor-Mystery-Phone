#!/usr/bin/env python3
"""HTTP entry point and serialized background worker for the Home Assistant add-on."""

import hmac
import importlib
import json
import logging
import os
import queue
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


OPTIONS_PATH = "/data/options.json"
QUEUE_SIZE = 20
PORT = 8765
HANDSET_RELEASE_GRACE_SECONDS = 1
JOB_AUDIO_RETENTION_SECONDS = 24 * 60 * 60
LOG = logging.getLogger("boomyers_mystery_phone")


def load_options(options_path=OPTIONS_PATH):
    with open(options_path, "r", encoding="utf-8") as options_file:
        options = json.load(options_file)
    token = str(options.get("request_token", ""))
    if not re.fullmatch(r"[A-Za-z0-9]{32,128}", token):
        raise RuntimeError("Set a 32-to-128-character random alphanumeric request token in the add-on options.")
    webhook_id = str(options.get("webhook_id", ""))
    if not re.fullmatch(r"[A-Za-z0-9]{32,128}", webhook_id):
        raise RuntimeError("Set a separate 32-to-128-character random alphanumeric webhook ID in the add-on options.")
    os.environ["GEMINI_API_KEY"] = str(options.get("gemini_api_key", "")).strip()
    os.environ["MYSTERY_BASE_DIR"] = "/data"
    os.environ["MYSTERY_ASTERISK_MEDIA_DIR"] = "/media/asterisk"
    return options, token


OPTIONS = {}
REQUEST_TOKEN = ""
HA_URL = ""
WEBHOOK_ID = ""
engine = None
work_queue = queue.Queue(maxsize=QUEUE_SIZE)
pending_job_ids = set()
job_ids_lock = threading.Lock()
christmas_call_lock = threading.Lock()


def configure(options_path=OPTIONS_PATH):
    global OPTIONS, REQUEST_TOKEN, HA_URL, WEBHOOK_ID, engine
    OPTIONS, REQUEST_TOKEN = load_options(options_path)
    HA_URL = str(OPTIONS.get("home_assistant_url", "http://homeassistant:8123")).rstrip("/")
    parsed_ha_url = urllib.parse.urlsplit(HA_URL)
    if parsed_ha_url.scheme not in ("http", "https") or not parsed_ha_url.hostname:
        raise RuntimeError("Set Home Assistant URL to a reachable http or https address.")
    WEBHOOK_ID = str(OPTIONS["webhook_id"])
    sys.path.insert(0, os.path.dirname(__file__))
    engine = importlib.import_module("engine")
    engine.configure_gemini_request_timeout(
        OPTIONS.get(
            "gemini_request_timeout_seconds",
            engine.DEFAULT_GEMINI_TEXT_CONFIG.request_timeout_seconds,
        )
    )
    LOG.info(
        "Story Gemini configuration model=%s thinking_level=%s "
        "request_timeout_seconds=%s",
        engine.GEMINI_TEXT_CONFIG.model,
        engine.GEMINI_TEXT_CONFIG.thinking_level,
        engine.GEMINI_TEXT_CONFIG.request_timeout_seconds,
    )


def recover_interrupted_christmas_work():
    status = engine.load_christmas_status()
    current_status = status.get("status")
    diagnostic = None
    recovered_status = current_status
    if status.get("scheduled_started") and current_status in {
        "preparing",
        "ringing",
        "ready",
    }:
        recovered_status = "failed"
        diagnostic = "call_interrupted_by_restart"
    elif current_status == "preparing":
        recovered_status = "failed"
        diagnostic = "preparation_interrupted_by_restart"

    rehearsal_status = status.get("rehearsal_status")
    if rehearsal_status in {"queued", "ringing"}:
        rehearsal_status = "failed"
        diagnostic = diagnostic or "rehearsal_interrupted_by_restart"

    if recovered_status != current_status or rehearsal_status != status.get(
        "rehearsal_status"
    ):
        engine.set_christmas_status(
            recovered_status,
            diagnostic=diagnostic,
            rehearsal_status=rehearsal_status,
            call_attempt_active=False,
            call_attempt_job_id="",
            call_attempt_rehearsal=False,
        )


def send_ready_webhook(job_id, used_fallback, christmas=False, rehearsal=False):
    target = f"{HA_URL}/api/webhook/{urllib.parse.quote(WEBHOOK_ID, safe='')}"
    payload = json.dumps(
        {
            "job_id": job_id,
            "fallback": used_fallback,
            "christmas": christmas,
            "rehearsal": rehearsal,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        target,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                if 200 <= response.status < 300:
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt < 2:
                time.sleep(2**attempt)
    LOG.error("Could not notify Home Assistant that call audio is ready.")
    return False


def allocate_job_id():
    with job_ids_lock:
        while True:
            job_id = f"{secrets.randbelow(10**12):012d}"
            audio_path = os.path.join(engine.MEDIA_DIR, f"{job_id}.wav")
            if job_id not in pending_job_ids and not os.path.exists(audio_path):
                pending_job_ids.add(job_id)
                return job_id


def release_job_id(job_id):
    with job_ids_lock:
        pending_job_ids.discard(job_id)


def cleanup_old_job_audio():
    cutoff = time.time() - JOB_AUDIO_RETENTION_SECONDS
    with job_ids_lock:
        pending = set(pending_job_ids)
    for filename in os.listdir(engine.MEDIA_DIR):
        match = re.fullmatch(r"(\d{12})\.wav", filename)
        if not match or match.group(1) in pending:
            continue
        path = os.path.join(engine.MEDIA_DIR, filename)
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except FileNotFoundError:
            continue
        except OSError as err:
            LOG.warning("Could not remove expired call audio (%s).", type(err).__name__)


def ensure_regular_job_audio(audio_path, used_fallback):
    if engine._validate_asterisk_wav(audio_path):
        if used_fallback:
            try:
                engine.copy_audio(audio_path, engine.LAST_NOTIFICATION_WAV)
            except OSError as err:
                LOG.error(
                    "Could not retain technical notification audio (%s).",
                    type(err).__name__,
                )
                return False, used_fallback
        return True, used_fallback

    LOG.error(
        "Prepared telephone audio is missing or invalid; using the offline message."
    )
    try:
        engine.copy_audio(engine.UNAVAILABLE_AUDIO, audio_path)
    except OSError as err:
        LOG.error(
            "Could not prepare offline audio (%s); this call cannot be returned.",
            type(err).__name__,
        )
        return False, used_fallback

    if not engine._validate_asterisk_wav(audio_path):
        LOG.error("Offline message WAV is missing or invalid; this call cannot be returned.")
        return False, used_fallback
    try:
        engine.copy_audio(audio_path, engine.LAST_NOTIFICATION_WAV)
    except OSError as err:
        LOG.error(
            "Could not retain technical notification audio (%s).",
            type(err).__name__,
        )
        return False, used_fallback
    return True, True


def prepare_rehearsal_audio(job_id, audio_path):
    with christmas_call_lock:
        status = engine.load_christmas_status()
        if (
            status.get("status") != "ready"
            or status.get("scheduled_started")
            or status.get("rehearsal_status") != "queued"
            or status.get("rehearsal_job_id") != job_id
        ):
            return False

    engine.copy_christmas_opening(audio_path)

    with christmas_call_lock:
        status = engine.load_christmas_status()
        if (
            status.get("status") != "ready"
            or status.get("scheduled_started")
            or status.get("rehearsal_status") != "queued"
            or status.get("rehearsal_job_id") != job_id
        ):
            return False
        engine.set_christmas_status(
            "ready",
            rehearsal_status="queued",
            rehearsal_job_id=job_id,
        )
    return True


def scheduled_call_is_queued(job_id):
    status = engine.load_christmas_status()
    return (
        status.get("status") == "preparing"
        and status.get("scheduled_started")
        and status.get("job_id") == job_id
    )


def process_queue():
    while True:
        job_id, code = work_queue.get()
        audio_path = (
            os.path.join(engine.MEDIA_DIR, f"{job_id}.wav") if job_id else None
        )
        used_fallback = False
        christmas = code == "SURPRISE_CHRISTMAS"
        rehearsal = code == "CHRISTMAS_REHEARSAL"
        try:
            if code in {"CHRISTMAS_PREPARE", "CHRISTMAS_PREPARE_FORCE"}:
                engine.prepare_christmas_case(
                    force=code == "CHRISTMAS_PREPARE_FORCE"
                )
                work_queue.task_done()
                continue
            if rehearsal:
                if not prepare_rehearsal_audio(job_id, audio_path):
                    LOG.info("Cancelled or stale Christmas rehearsal was not rung.")
                    release_job_id(job_id)
                    work_queue.task_done()
                    continue
                try:
                    send_ready_webhook(
                        job_id, False, christmas=True, rehearsal=True
                    )
                finally:
                    release_job_id(job_id)
                    work_queue.task_done()
                continue
            if christmas and not scheduled_call_is_queued(job_id):
                LOG.info("Cancelled or stale Christmas call was not started.")
                release_job_id(job_id)
                work_queue.task_done()
                continue
            cleanup_old_job_audio()
            engine.handle_dial(code, audio_path)
        except Exception as err:
            failure_category = (
                err.category
                if isinstance(
                    err,
                    (engine.GeminiRequestError, engine.GeminiGenerationError),
                )
                else type(err).__name__
            )
            if code in {"CHRISTMAS_PREPARE", "CHRISTMAS_PREPARE_FORCE"}:
                LOG.error(
                    "Christmas preparation failed (category=%s).",
                    failure_category,
                )
                work_queue.task_done()
                continue
            if christmas:
                LOG.error(
                    "Could not load the prepared Christmas call (%s).",
                    failure_category,
                )
                with christmas_call_lock:
                    status = engine.load_christmas_status()
                    if status.get("status") != "cancelled":
                        engine.set_christmas_status(
                            "failed", diagnostic=failure_category
                        )
                release_job_id(job_id)
                work_queue.task_done()
                continue
            if rehearsal:
                LOG.error(
                    "Could not load rehearsal audio (%s).", type(err).__name__
                )
                engine.set_christmas_status("ready", rehearsal_status="failed")
                release_job_id(job_id)
                work_queue.task_done()
                continue
            LOG.error(
                "Could not prepare regular job_id=%s (%s); using the offline message.",
                job_id,
                failure_category,
            )
            try:
                engine.copy_audio(engine.UNAVAILABLE_AUDIO, audio_path)
                used_fallback = True
            except OSError as fallback_error:
                LOG.error(
                    "Could not prepare offline audio (%s); this call cannot be returned.",
                    type(fallback_error).__name__,
                )
                release_job_id(job_id)
                work_queue.task_done()
                continue
        if not christmas and not rehearsal:
            audio_ready, used_fallback = ensure_regular_job_audio(
                audio_path, used_fallback
            )
            if not audio_ready:
                release_job_id(job_id)
                work_queue.task_done()
                continue
        try:
            time.sleep(HANDSET_RELEASE_GRACE_SECONDS)
            if christmas:
                with christmas_call_lock:
                    status = engine.load_christmas_status()
                    notify_ha = (
                        status.get("status") == "preparing"
                        and status.get("job_id") == job_id
                    )
                    if notify_ha:
                        engine.set_christmas_status("ready", job_id=job_id)
                if notify_ha:
                    send_ready_webhook(job_id, used_fallback, christmas=True)
                else:
                    LOG.info("Prepared Christmas call was cancelled or became stale.")
            else:
                notified = send_ready_webhook(job_id, used_fallback)
                try:
                    engine.record_gameplay_notification(
                        job_id,
                        "webhook_accepted" if notified else "webhook_failed",
                        used_fallback=used_fallback,
                    )
                except (OSError, RuntimeError, ValueError) as err:
                    LOG.warning(
                        "Could not persist gameplay notification metadata "
                        "job_id=%s category=%s.",
                        job_id,
                        type(err).__name__,
                    )
                LOG.info(
                    "Regular audio ready job_id=%s fallback=%s "
                    "webhook_outcome=%s handset_acknowledged=false",
                    job_id,
                    used_fallback,
                    "accepted" if notified else "failed",
                )
        finally:
            release_job_id(job_id)
            work_queue.task_done()


class MysteryPhoneHandler(BaseHTTPRequestHandler):
    server_version = "BooMyersMysteryPhone/1"

    def log_message(self, format_string, *args):
        LOG.info("HTTP %s - %s", self.address_string(), format_string % args)

    def send_json(self, status, body):
        response_body = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()
        self.wfile.write(response_body)

    def queue_scheduled_christmas_call(self):
        with christmas_call_lock:
            # The UK is on GMT on 24 December, so UTC is the local event time.
            now = datetime.now(timezone.utc)
            status = engine.load_christmas_status()
            if (
                now.year != 2026
                or now.month != 12
                or now.day != 24
                or now.hour != 20
            ):
                self.send_json(403, {"error": "Christmas call is outside its window"})
                return
            if status.get("status") != "ready" or status.get(
                "scheduled_started", False
            ):
                self.send_json(409, {"error": "Christmas preparation is not ready"})
                return
            try:
                engine.load_christmas_prepared()
            except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
                engine.set_christmas_status(
                    "failed", diagnostic="prepared_audio_unavailable"
                )
                self.send_json(409, {"error": "Christmas preparation is not ready"})
                return

            job_id = allocate_job_id()
            engine.set_christmas_status(
                "preparing",
                job_id=job_id,
                scheduled_started=True,
                call_attempt_active=False,
                call_attempt_job_id="",
                call_attempt_rehearsal=False,
            )
            try:
                work_queue.put_nowait((job_id, "SURPRISE_CHRISTMAS"))
            except queue.Full:
                release_job_id(job_id)
                engine.set_christmas_status(
                    "failed", diagnostic="worker_queue_full"
                )
                self.send_json(503, {"error": "telephone queue is full"})
                return
        self.send_json(202, {"job_id": job_id, "status": "queued"})

    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
            return
        if self.path == "/christmas/status":
            authorization = self.headers.get("Authorization", "")
            if not hmac.compare_digest(
                authorization, f"Bearer {REQUEST_TOKEN}"
            ):
                self.send_json(401, {"error": "unauthorized"})
                return
            self.send_json(200, engine.load_christmas_status())
            return
        self.send_json(404, {"error": "not found"})

    def update_christmas_status(self, body):
        event = body.get("event")
        with christmas_call_lock:
            status = engine.load_christmas_status()
            if event == "ringing":
                if (
                    body.get("job_id") != status.get("job_id")
                    or status.get("status") != "ready"
                    or status.get("call_attempt_active")
                ):
                    self.send_json(409, {"error": "stale Christmas call request"})
                    return
                engine.set_christmas_status(
                    "ringing", job_id=status.get("job_id")
                )
            elif event == "timeout":
                if (
                    body.get("job_id") != status.get("job_id")
                    or status.get("status") != "ringing"
                ):
                    self.send_json(409, {"error": "stale Christmas call request"})
                    return
                engine.set_christmas_status(
                    "ready",
                    job_id=status.get("job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "exhausted":
                if (
                    body.get("job_id") != status.get("job_id")
                    or status.get("status") not in {"ready", "ringing"}
                    or status.get("call_attempt_active")
                ):
                    self.send_json(409, {"error": "stale Christmas call request"})
                    return
                engine.set_christmas_status(
                    "failed",
                    diagnostic="no_answer_before_window_closed",
                    job_id=status.get("job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "rehearsal_ringing":
                if (
                    body.get("job_id") != status.get("rehearsal_job_id")
                    or status.get("rehearsal_status") not in {"queued", "ready"}
                    or status.get("call_attempt_active")
                    or status.get("scheduled_started")
                ):
                    self.send_json(409, {"error": "stale rehearsal call request"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status="ringing",
                    rehearsal_job_id=status.get("rehearsal_job_id"),
                )
            elif event == "rehearsal_timeout":
                if (
                    body.get("job_id") != status.get("rehearsal_job_id")
                    or status.get("rehearsal_status") != "ringing"
                ):
                    self.send_json(409, {"error": "stale rehearsal call request"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status="ready",
                    rehearsal_job_id=status.get("rehearsal_job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "rehearsal_exhausted":
                if (
                    body.get("job_id") != status.get("rehearsal_job_id")
                    or status.get("rehearsal_status")
                    not in {"queued", "ready", "ringing"}
                    or status.get("call_attempt_active")
                ):
                    self.send_json(409, {"error": "stale rehearsal call request"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status="no_answer",
                    rehearsal_job_id=status.get("rehearsal_job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "cancel":
                if status.get("status") in {"answered", "completed"}:
                    self.send_json(409, {"error": "Christmas call already answered"})
                    return
                engine.set_christmas_status(
                    "cancelled",
                    job_id=status.get("job_id"),
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            elif event == "rehearsal_cancel":
                if status.get("rehearsal_status") == "answered":
                    self.send_json(409, {"error": "Christmas rehearsal already answered"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status="cancelled",
                    call_attempt_active=False,
                    call_attempt_job_id="",
                    call_attempt_rehearsal=False,
                )
            else:
                self.send_json(400, {"error": "invalid status event"})
                return
        self.send_json(200, {"status": "ok"})

    def do_POST(self):
        if self.path not in {
            "/dial",
            "/christmas/prepare",
            "/christmas/rehearse",
            "/christmas/status",
            "/christmas/claim-call",
            "/christmas/answered",
            "/christmas/cancel",
        }:
            self.send_json(404, {"error": "not found"})
            return
        authorization = self.headers.get("Authorization", "")
        if not hmac.compare_digest(authorization, f"Bearer {REQUEST_TOKEN}"):
            self.send_json(401, {"error": "unauthorized"})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length < 0 or content_length > 1024:
                raise ValueError("invalid request size")
            body = json.loads(self.rfile.read(content_length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("invalid request")
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            self.send_json(400, {"error": "invalid request"})
            return

        if self.path == "/christmas/prepare":
            with christmas_call_lock:
                status = engine.load_christmas_status()
                if (
                    status.get("status") in {"answered", "completed", "cancelled"}
                    or status.get("scheduled_started")
                ):
                    self.send_json(
                        409,
                        {"error": "The one-time Christmas preparation is no longer available"},
                    )
                    return
                if status.get("rehearsal_status") in {"queued", "ringing"}:
                    self.send_json(409, {"error": "Christmas rehearsal is in progress"})
                    return
                if status.get("status") == "preparing":
                    self.send_json(409, {"error": "Christmas preparation is already in progress"})
                    return
                try:
                    force = str(body.get("force", "")).lower() in {"true", "1"}
                    code = "CHRISTMAS_PREPARE_FORCE" if force else "CHRISTMAS_PREPARE"
                    engine.set_christmas_status("preparing")
                    work_queue.put_nowait((None, code))
                except queue.Full:
                    engine.set_christmas_status(
                        "failed", diagnostic="worker_queue_full"
                    )
                    self.send_json(503, {"error": "preparation queue is full"})
                    return
            self.send_json(202, {"status": "preparing"})
            return

        if self.path == "/christmas/rehearse":
            with christmas_call_lock:
                status = engine.load_christmas_status()
                try:
                    engine.load_christmas_prepared()
                except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
                    self.send_json(409, {"error": "Christmas preparation is not ready"})
                    return
                if (
                    status.get("status") != "ready"
                    or status.get("scheduled_started")
                    or status.get("rehearsal_status") in {"queued", "ringing"}
                ):
                    self.send_json(409, {"error": "Christmas rehearsal is unavailable"})
                    return
                job_id = allocate_job_id()
                engine.set_christmas_status(
                    "ready", rehearsal_status="queued", rehearsal_job_id=job_id
                )
                try:
                    work_queue.put_nowait((job_id, "CHRISTMAS_REHEARSAL"))
                except queue.Full:
                    release_job_id(job_id)
                    engine.set_christmas_status(
                        "ready", rehearsal_status="failed"
                    )
                    self.send_json(503, {"error": "telephone queue is full"})
                    return
            self.send_json(202, {"status": "rehearsal_queued"})
            return

        if self.path == "/christmas/status":
            self.update_christmas_status(body)
            return

        if self.path == "/christmas/claim-call":
            job_id = body.get("job_id")
            if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
                self.send_json(400, {"error": "invalid call identifier"})
                return
            rehearsal = str(body.get("rehearsal", "")).lower() in {"true", "1"}
            with christmas_call_lock:
                status = engine.load_christmas_status()
                if rehearsal:
                    allowed = (
                        status.get("status") == "ready"
                        and not status.get("scheduled_started")
                        and status.get("rehearsal_status") == "ringing"
                        and status.get("rehearsal_job_id") == job_id
                        and not status.get("call_attempt_active")
                    )
                else:
                    now = datetime.now(timezone.utc)
                    allowed = (
                        now.year == 2026
                        and now.month == 12
                        and now.day == 24
                        and now.hour == 20
                        and status.get("status") == "ringing"
                        and status.get("scheduled_started")
                        and status.get("job_id") == job_id
                        and not status.get("call_attempt_active")
                    )
                if not allowed:
                    self.send_json(409, {"error": "call attempt is not authorized"})
                    return
                engine.set_christmas_status(
                    status.get("status", "ready"),
                    rehearsal_status=(
                        status.get("rehearsal_status") if rehearsal else None
                    ),
                    call_attempt_active=True,
                    call_attempt_job_id=job_id,
                    call_attempt_rehearsal=rehearsal,
                )
            self.send_json(200, {"status": "claimed"})
            return

        if self.path == "/christmas/answered":
            job_id = body.get("job_id")
            if not isinstance(job_id, str) or not re.fullmatch(r"\d{12}", job_id):
                self.send_json(400, {"error": "invalid call identifier"})
                return
            rehearsal = str(body.get("rehearsal", "")).lower() in {"true", "1"}
            with christmas_call_lock:
                status = engine.load_christmas_status()
                if (
                    not status.get("call_attempt_active")
                    or status.get("call_attempt_job_id") != job_id
                    or status.get("call_attempt_rehearsal") != rehearsal
                ):
                    self.send_json(409, {"error": "stale call attempt"})
                    return
                if rehearsal:
                    if status.get("rehearsal_status") != "ringing":
                        self.send_json(409, {"error": "stale rehearsal call"})
                        return
                    engine.set_christmas_status(
                        status.get("status", "ready"),
                        rehearsal_status="answered",
                        rehearsal_job_id=job_id,
                        call_attempt_active=False,
                        call_attempt_job_id="",
                        call_attempt_rehearsal=False,
                    )
                else:
                    if status.get("status") != "ringing":
                        self.send_json(409, {"error": "stale Christmas call"})
                        return
                    engine.set_christmas_status(
                        "answered",
                        job_id=job_id,
                        call_attempt_active=False,
                        call_attempt_job_id="",
                        call_attempt_rehearsal=False,
                    )
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
            return

        if self.path == "/christmas/cancel":
            with christmas_call_lock:
                status = engine.load_christmas_status()
                if str(body.get("rehearsal", "")).lower() in {"true", "1"}:
                    if status.get("rehearsal_status") == "answered":
                        self.send_json(409, {"error": "Christmas rehearsal already answered"})
                        return
                    engine.set_christmas_status(
                        status.get("status", "ready"),
                        rehearsal_status="cancelled",
                        call_attempt_active=False,
                        call_attempt_job_id="",
                        call_attempt_rehearsal=False,
                    )
                    self.send_json(200, {"status": "rehearsal_cancelled"})
                elif status.get("status") in {"answered", "completed"}:
                    self.send_json(409, {"error": "Christmas call already answered"})
                else:
                    engine.set_christmas_status(
                        "cancelled",
                        job_id=status.get("job_id"),
                        call_attempt_active=False,
                        call_attempt_job_id="",
                        call_attempt_rehearsal=False,
                    )
                    self.send_json(200, {"status": "cancelled"})
            return

        code = body.get("code")
        if not isinstance(code, str) or not (
            re.fullmatch(r"\d{4}", code) or code == "SURPRISE_CHRISTMAS"
        ):
            self.send_json(400, {"error": "invalid dialled code"})
            return
        if code == "SURPRISE_CHRISTMAS":
            self.queue_scheduled_christmas_call()
            return

        job_id = allocate_job_id()
        try:
            work_queue.put_nowait((job_id, code))
        except queue.Full:
            release_job_id(job_id)
            if code == "SURPRISE_CHRISTMAS":
                engine.set_christmas_status(
                    "failed", diagnostic="worker_queue_full"
                )
            self.send_json(503, {"error": "telephone queue is full"})
            return
        self.send_json(202, {"job_id": job_id, "status": "queued"})

    def log_error(self, format_string, *args):
        LOG.error("HTTP request failed: %s", format_string % args)


def main():
    configure()
    recover_interrupted_christmas_work()
    engine.recover_pending_gameplay_transition()
    os.makedirs(engine.MEDIA_DIR, exist_ok=True)
    threading.Thread(target=process_queue, name="mystery-phone-worker", daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), MysteryPhoneHandler)
    LOG.info("Mystery Phone worker listening on port %s.", PORT)
    server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    try:
        main()
    except KeyboardInterrupt:
        pass
