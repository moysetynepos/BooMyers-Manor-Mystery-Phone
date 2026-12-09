import os
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ADDON_DIR = ROOT / "mystery_phone"
SERVICE_DIR = (
    ADDON_DIR
    / "rootfs/etc/s6-overlay/s6-rc.d/boomyers-mystery-phone"
)


class AddonStartupTests(unittest.TestCase):
    def test_server_is_registered_as_an_enabled_s6_longrun(self):
        dockerfile = (ADDON_DIR / "Dockerfile").read_text(encoding="utf-8")
        addon_config = (ADDON_DIR / "config.yaml").read_text(encoding="utf-8")
        service_run = SERVICE_DIR / "run"
        enabled_service = (
            ADDON_DIR
            / "rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/boomyers-mystery-phone"
        )

        self.assertIn("COPY rootfs /", dockerfile)
        self.assertNotRegex(dockerfile, r"(?m)^\s*(?:CMD|ENTRYPOINT)\b")
        self.assertRegex(addon_config, r"(?m)^init:\s*false\s*$")
        self.assertEqual((SERVICE_DIR / "type").read_text(encoding="utf-8").strip(), "longrun")
        self.assertTrue((SERVICE_DIR / "dependencies.d/base").is_file())
        self.assertTrue(enabled_service.is_file())
        self.assertEqual(
            service_run.read_text(encoding="utf-8"),
            (
                """#!/usr/bin/with-contenv bashio
export GEMINI_REQUEST_TIMEOUT_SECONDS="$(bashio::config 'gemini_request_timeout_seconds')"
exec python3 /app/server.py
"""
            ),
        )
        if os.name == "nt":
            tracked_entry = subprocess.run(
                [
                    "git",
                    "ls-files",
                    "--stage",
                    "--",
                    service_run.relative_to(ROOT).as_posix(),
                ],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.split(maxsplit=1)
            self.assertTrue(tracked_entry, "The service run script is not tracked.")
            self.assertEqual(tracked_entry[0], "100755")
        else:
            self.assertTrue(service_run.stat().st_mode & 0o111)

    def test_prepared_fixture_supports_the_addon_top_level_import_layout(self):
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(ADDON_DIR)
        result = subprocess.run(
            [
                __import__("sys").executable,
                "-c",
                "import prepared_fixture; "
                "assert prepared_fixture.FIXTURE_ID == "
                "'a24-lantern-room-rehearsal'",
            ],
            cwd=ROOT,
            env=environment,
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
