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


def send_ready_webhook(job_id, used_fallback):
    target = f"{HA_URL}/api/webhook/{urllib.parse.quote(WEBHOOK_ID, safe='')}"
    payload = json.dumps(
        {"job_id": job_id, "fallback": used_fallback}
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


def process_queue():
    while True:
        job_id, code = work_queue.get()
        audio_path = os.path.join(engine.MEDIA_DIR, f"{job_id}.wav")
        used_fallback = False
        try:
            cleanup_old_job_audio()
            engine.handle_dial(code, audio_path)
        except Exception as err:
            message = str(err)[:240]
            api_key = os.environ.get("GEMINI_API_KEY", "")
            if api_key:
                message = message.replace(api_key, "[redacted]")
            LOG.error(
                "Could not prepare dialled code %s (%s: %s); using the offline message.",
                code,
                type(err).__name__,
                message,
            )
            try:
                engine.copy_audio(engine.UNAVAILABLE_AUDIO, audio_path)
                engine.copy_audio(audio_path, engine.OUTPUT_WAV)
                used_fallback = True
            except OSError as fallback_error:
                LOG.error(
                    "Could not prepare offline audio (%s); this call cannot be returned.",
                    type(fallback_error).__name__,
                )
                release_job_id(job_id)
                work_queue.task_done()
                continue
        try:
            time.sleep(HANDSET_RELEASE_GRACE_SECONDS)
            send_ready_webhook(job_id, used_fallback)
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

    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
            return
        self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/dial":
            self.send_json(404, {"error": "not found"})
            return
        authorization = self.headers.get("Authorization", "")
        if not hmac.compare_digest(authorization, f"Bearer {REQUEST_TOKEN}"):
            self.send_json(401, {"error": "unauthorized"})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if not 0 < content_length <= 1024:
                raise ValueError("invalid request size")
            body = json.loads(self.rfile.read(content_length))
            code = body.get("code") if isinstance(body, dict) else None
            if not isinstance(code, str) or not (
                re.fullmatch(r"\d{4}", code) or code == "SURPRISE_CHRISTMAS"
            ):
                raise ValueError("invalid dialled code")
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            self.send_json(400, {"error": "invalid request"})
            return

        job_id = allocate_job_id()
        try:
            work_queue.put_nowait((job_id, code))
        except queue.Full:
            release_job_id(job_id)
            self.send_json(503, {"error": "telephone queue is full"})
            return
        self.send_json(202, {"job_id": job_id, "status": "queued"})

    def log_error(self, format_string, *args):
        LOG.error("HTTP request failed: %s", format_string % args)


def main():
    configure()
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
