import json
import os
import queue
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from mystery_phone import server


class MysteryPhoneServerTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.token = "A" * 48
        self.webhook_id = "B" * 48
        options_path = Path(self.temporary_directory.name) / "options.json"
        options_path.write_text(json.dumps({
            "request_token": self.token,
            "gemini_api_key": "",
            "home_assistant_url": "http://homeassistant:8123",
            "webhook_id": self.webhook_id,
        }), encoding="utf-8")
        server.configure(str(options_path))
        server.work_queue = queue.Queue(maxsize=server.QUEUE_SIZE)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.MysteryPhoneHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_port}"

    def test_persistent_addon_data_is_used_for_private_profile(self):
        self.assertEqual(os.environ["MYSTERY_BASE_DIR"], "/data")
        self.assertEqual(server.engine.BASE_DIR, "/data")
        self.assertEqual(
            os.path.join(server.engine.BASE_DIR, "private_profile.json"),
            "/data/private_profile.json",
        )

    def tearDown(self):
        self.httpd.shutdown()
        self.thread.join()
        self.httpd.server_close()
        self.temporary_directory.cleanup()

    def post(self, payload, token=None):
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            f"{self.base_url}/dial", data=body, headers=headers, method="POST"
        )
        try:
            return urllib.request.urlopen(request, timeout=2)
        except urllib.error.HTTPError as error:
            return error

    def test_dial_endpoint_requires_token_and_queues_valid_codes(self):
        self.assertEqual(self.post({"code": "0001"}).status, 401)
        response = self.post({"code": "0001"}, self.token)
        self.assertEqual(response.status, 202)
        job = json.loads(response.read())
        self.assertRegex(job["job_id"], r"^\d{12}$")
        self.assertEqual(server.work_queue.get_nowait(), (job["job_id"], "0001"))
        server.release_job_id(job["job_id"])

    def test_dial_endpoint_rejects_malformed_codes_without_queueing(self):
        response = self.post({"code": "0001;drop"}, self.token)
        self.assertEqual(response.status, 400)
        self.assertTrue(server.work_queue.empty())

    def test_audio_cleanup_keeps_recent_files_latest_recording_and_queued_jobs(self):
        with tempfile.TemporaryDirectory() as directory:
            old_path = Path(directory) / "111111111111.wav"
            recent_path = Path(directory) / "222222222222.wav"
            pending_path = Path(directory) / "333333333333.wav"
            latest_path = Path(directory) / "last_call.wav"
            for path in (old_path, recent_path, pending_path, latest_path):
                path.write_bytes(b"audio")
            expired = time.time() - server.JOB_AUDIO_RETENTION_SECONDS - 1
            os.utime(old_path, (expired, expired))
            os.utime(pending_path, (expired, expired))
            server.pending_job_ids.add("333333333333")
            try:
                with patch.object(server.engine, "MEDIA_DIR", directory):
                    server.cleanup_old_job_audio()
            finally:
                server.pending_job_ids.discard("333333333333")

            self.assertFalse(old_path.exists())
            self.assertTrue(recent_path.exists())
            self.assertTrue(pending_path.exists())
            self.assertTrue(latest_path.exists())


if __name__ == "__main__":
    unittest.main()
