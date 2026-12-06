"""Ingress-compatible download smoke test run inside the production add-on image."""

import io
import json
import sys
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, "/app")

import audio_library
import audio_management


INGRESS = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX"


class EngineStub:
    def __init__(self, base_dir):
        self.BASE_DIR = str(base_dir)

    def _prepared_store(self):
        return None


def request(server, path):
    url = f"http://127.0.0.1:{server.server_port}{INGRESS}{path}"
    req = urllib.request.Request(
        url,
        headers={"X-Ingress-Path": f"{INGRESS}/"},
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        content = response.read()
        assert int(response.headers["Content-Length"]) == len(content)
        return response.status, response.headers, content


def main():
    with tempfile.TemporaryDirectory(prefix="boomyers-addon-download-") as root:
        root_path = Path(root)
        library = audio_library.AudioLibrary(
            root_path / "audio_library",
            seed=False,
            low_space_min_bytes=0,
        )
        engine = EngineStub(root_path)
        server = audio_management.create_server(
            ("127.0.0.1", 0),
            library,
            engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, headers, package_bytes = request(
                server, "/api/boomyers/fixture.zip"
            )
            assert status == 200
            assert headers.get_content_type() == "application/zip"
            assert "BooMyers-Prepared-Test-Fixture.zip" in headers.get(
                "Content-Disposition", ""
            )
            with zipfile.ZipFile(io.BytesIO(package_bytes)) as package:
                assert package.testzip() is None
                manifest = json.loads(package.read("manifest.json"))
                assert "adventure.json" in manifest["files"]

            server.mobile_application = SimpleNamespace(
                engine=SimpleNamespace(BASE_DIR=str(root_path)),
                record_report=lambda: (
                    root_path / "boomyers-support-report.txt",
                    "Production-container support report.\n",
                ),
            )
            (root_path / "prepared-adventure-support-report.txt").write_text(
                "Production-container import report.\n",
                encoding="utf-8",
            )
            for path, filename, expected in (
                (
                    "/api/boomyers/support-report",
                    "boomyers-support-report.txt",
                    b"Production-container support report.\n",
                ),
                (
                    "/api/boomyers/import/report",
                    "prepared-adventure-support-report.txt",
                    b"Production-container import report.\n",
                ),
            ):
                status, headers, body = request(server, path)
                assert status == 200
                assert filename in headers.get("Content-Disposition", "")
                assert body == expected
        finally:
            server.shutdown()
            thread.join(timeout=10)
            server.server_close()


if __name__ == "__main__":
    main()
