import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mystery_phone import server


class AddonOptionsTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.options_path = Path(self.temporary_directory.name) / "options.json"

    def tearDown(self):
        self.temporary_directory.cleanup()

    def write_options(self, **updates):
        options = {
            "gemini_api_key": "",
            "audio_library_management_enabled": True,
            **updates,
        }
        self.options_path.write_text(json.dumps(options), encoding="utf-8")
        return options

    def test_load_options_strips_all_retired_phone_configuration(self):
        legacy = {
            "request_token": "old-local-token",
            "home_assistant_url": "http://homeassistant:8123",
            "webhook_id": "old-webhook",
            "handset_safety_delay_seconds": 5,
            "dashboard_telephone_delivery_enabled": True,
            "physical_telephone_extension": "8000",
            "linphone_extension": "8002",
            "asterisk_compatibility_probe": True,
            "sip_destination": "PJSIP/8000",
            "custom_physical_telephone_route": "legacy",
        }
        self.write_options(**legacy)

        options, token = server.load_options(str(self.options_path))

        self.assertEqual(token, "")
        self.assertFalse(set(legacy) & options.keys())
        self.assertFalse(set(server.RETIRED_OPTION_KEYS) & options.keys())

    def test_silent_test_mode_is_volatile_and_defaults_off(self):
        self.write_options(silent_test_mode=True)

        options, _ = server.load_options(str(self.options_path))

        self.assertFalse(options["silent_test_mode"])
        self.assertTrue(json.loads(self.options_path.read_text())["silent_test_mode"])

    def test_provider_and_audio_options_remain_validated(self):
        self.write_options(
            gemini_request_timeout_seconds=29,
            elevenlabs_api_key="",
        )
        with self.assertRaisesRegex(ValueError, "30 and 300"):
            server.load_options(str(self.options_path))

        self.write_options(
            gemini_request_timeout_seconds=180,
            batch_audio_execution_enabled="yes",
        )
        with self.assertRaisesRegex(RuntimeError, "batch_audio_execution_enabled"):
            server.load_options(str(self.options_path))

    def test_addon_no_longer_exposes_physical_delivery_service_or_options(self):
        root = Path(__file__).resolve().parents[1]
        source = Path(server.__file__).read_text(encoding="utf-8").lower()
        config = (root / "mystery_phone" / "config.yaml").read_text(encoding="utf-8")

        self.assertNotIn("mysteryphonehandler", source)
        self.assertNotIn('"/dial"', source)
        self.assertNotIn("8765", source)
        self.assertNotIn("mystery_asterisk_media_dir", source)
        for retired_option in (
            "request_token:",
            "webhook_id:",
            "home_assistant_url:",
            "physical_telephone_extension:",
            "linphone_extension:",
            "dashboard_telephone_delivery_enabled:",
            "handset_safety_delay_seconds:",
        ):
            self.assertNotIn(retired_option, config)

    def test_load_options_keeps_silent_mode_volatile_and_local_media_root(self):
        self.write_options()
        with patch.dict(os.environ, {}, clear=False):
            options, _ = server.load_options(str(self.options_path))
            media_directory = os.environ["MYSTERY_MEDIA_DIR"]

        self.assertFalse(options["silent_test_mode"])
        self.assertEqual(media_directory, "/data/media")


if __name__ == "__main__":
    unittest.main()
