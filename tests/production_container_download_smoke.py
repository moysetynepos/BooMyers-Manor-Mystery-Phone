"""Ingress-compatible download smoke test run inside the production add-on image."""

import io
import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import wave
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, "/app")

import audio_library
import audio_management
import prepared_fixture


INGRESS = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX"


class EngineStub:
    def __init__(self, base_dir):
        self.BASE_DIR = str(base_dir)

    def _prepared_store(self, shared_asset_resolver=None):
        self.shared_asset_resolver = shared_asset_resolver
        return None


def request(server, path, headers=None, authenticated_ingress=True):
    url = f"http://127.0.0.1:{server.server_port}{INGRESS}{path}"
    request_headers = dict(headers or {})
    if authenticated_ingress:
        request_headers["X-Ingress-Path"] = f"{INGRESS}/"
    req = urllib.request.Request(url, headers=request_headers)
    try:
        response = urllib.request.urlopen(req, timeout=10)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        content = response.read()
        assert int(response.headers["Content-Length"]) == len(content)
        return response.status, response.headers, content


def main():
    with tempfile.TemporaryDirectory(prefix="boomyers-addon-download-") as root:
        root_path = Path(root)
        media_path = root_path / "media"
        media_path.mkdir()
        library = audio_library.AudioLibrary(
            root_path / "audio_library",
            seed=False,
            low_space_min_bytes=0,
        )
        library.add_recording(
            "shared.ringtone.rotary_twin_bell",
            prepared_fixture.rotary_twin_bell_wav(),
            "twin-bell.wav",
            audio_library._offline_ringtone_metadata(),
        )
        engine = EngineStub(root_path)
        engine.MEDIA_DIR = str(media_path)
        server = audio_management.create_server(
            ("127.0.0.1", 0),
            library,
            engine,
            {"audio_library_management_enabled": True},
            trusted_proxy_ip="127.0.0.1",
        )
        assert callable(engine.shared_asset_resolver)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, headers, ringtone = request(
                server, "/api/boomyers/mobile-ringtone.wav"
            )
            assert status == 200
            assert headers.get_content_type() == "audio/wav"
            assert "boomyers-mobile-ringtone.wav" in headers["Content-Disposition"]
            assert headers["Cache-Control"] == "no-store"
            assert headers["X-Content-Type-Options"] == "nosniff"
            with wave.open(io.BytesIO(ringtone), "rb") as audio:
                assert audio.getnchannels() == 1
                assert audio.getsampwidth() == 2
                assert 16 <= audio.getnframes() / audio.getframerate() <= 20.5
            status, _, _ = request(
                server,
                "/api/boomyers/mobile-ringtone.wav",
                authenticated_ingress=False,
            )
            assert status == 403

            temporary_directories = []
            real_temporary_directory = tempfile.TemporaryDirectory

            class TrackedTemporaryDirectory(real_temporary_directory):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    temporary_directories.append(Path(self.name))

            with mock.patch.object(
                audio_management.tempfile,
                "TemporaryDirectory",
                TrackedTemporaryDirectory,
            ):
                status, headers, package_bytes = request(
                    server, "/api/boomyers/fixture.zip"
                )
            assert status == 200
            assert headers.get_content_type() == "application/zip"
            assert "BooMyers-Prepared-Test-Fixture.zip" in headers.get(
                "Content-Disposition", ""
            )
            assert headers.get("Cache-Control") == "no-store"
            assert headers.get("X-Content-Type-Options") == "nosniff"
            with zipfile.ZipFile(io.BytesIO(package_bytes)) as package:
                assert package.testzip() is None
                manifest = json.loads(package.read("manifest.json"))
                assert "adventure.json" in manifest["files"]
            assert temporary_directories
            assert all(not directory.exists() for directory in temporary_directories)

            unauthenticated_status, _, unauthenticated_body = request(
                server,
                "/api/boomyers/fixture.zip",
                authenticated_ingress=False,
            )
            assert unauthenticated_status == 403
            assert json.loads(unauthenticated_body)["error"]
            cross_site_status, _, cross_site_body = request(
                server,
                "/api/boomyers/fixture.zip",
                headers={"Sec-Fetch-Site": "cross-site"},
            )
            assert cross_site_status == 403
            assert json.loads(cross_site_body)["error"]

            with mock.patch.object(
                prepared_fixture,
                "build_fixture_package",
                side_effect=OSError("private fixture generation detail"),
            ):
                failed_status, failed_headers, failed_body = request(
                    server, "/api/boomyers/fixture.zip"
                )
            assert failed_status == 500
            assert failed_headers.get_content_type() == "application/json"
            assert b"private fixture generation detail" not in failed_body
            assert json.loads(failed_body)["code"] == "fixture_export_failed"

            status, headers, body = request(
                server, "/api/audio-library/catalogue.json"
            )
            assert status == 200
            assert headers.get("Content-Type") == "application/json; charset=utf-8"
            assert headers.get("Content-Disposition") == (
                'attachment; filename="boomyers-sound-archive-catalogue.json"'
            )
            catalogue = json.loads(body)
            assert catalogue["schema_version"] == 1
            assert isinstance(catalogue["recordings"], list)

            server.mobile_application.record_report = lambda: (
                root_path / "boomyers-support-report.txt",
                "Production-container support report.\n",
            )
            status, headers, body = request(server, "/api/attributions.csv")
            assert status == 200
            assert headers.get_content_type() == "text/csv"
            assert "audio-library-attributions.csv" in headers.get(
                "Content-Disposition", ""
            )
            assert body.removeprefix(b"\xef\xbb\xbf").startswith(b"asset_id,")

            missing_status, missing_headers, missing_report = request(
                server, "/api/boomyers/import/report"
            )
            assert missing_status == 404
            assert missing_headers.get_content_type() == "application/json"
            assert json.loads(missing_report)["error"]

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

            status, headers, body = request(
                server,
                "/api/boomyers/audio/" + "a" * 32,
            )
            assert status == 404
            assert headers.get_content_type() == "application/json"
            assert json.loads(body)["error"]

            audio_bytes = b"production audio range regression"
            audio_path = media_path / "fixture.wav"
            audio_path.write_bytes(audio_bytes)
            server.mobile_application.audio_for_token = lambda token: (
                audio_path if token == "b" * 32 else None
            )
            status, headers, body = request(
                server,
                "/api/boomyers/audio/" + "b" * 32,
                headers={"Range": "bytes=4-11"},
            )
            assert status == 206
            assert headers.get("Content-Range") == f"bytes 4-11/{len(audio_bytes)}"
            assert body == audio_bytes[4:12]

            def failed_report():
                raise OSError("private filesystem detail")

            server.mobile_application.record_report = failed_report
            status, headers, body = request(
                server, "/api/boomyers/support-report"
            )
            assert status == 500
            assert headers.get_content_type() == "application/json"
            assert b"private filesystem detail" not in body
        finally:
            server.shutdown()
            thread.join(timeout=10)
            server.server_close()


if __name__ == "__main__":
    main()
