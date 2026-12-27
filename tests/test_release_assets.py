import re
import struct
import unittest
import zlib
from pathlib import Path

from mystery_phone.mobile_interface import APPLICATION_VERSION
from mystery_phone.batch_producer import (
    DEFAULT_CHARACTER_TTS_MODEL,
    DEFAULT_OPERATOR_TTS_MODEL,
)


ROOT = Path(__file__).resolve().parents[1]


def _read_rgba_png(path):
    content = path.read_bytes()
    if not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError(f"{path.name} does not have a PNG signature.")
    offset = 8
    header = None
    image_data = bytearray()
    found_end = False
    while offset < len(content):
        length = struct.unpack_from(">I", content, offset)[0]
        offset += 4
        kind = content[offset:offset + 4]
        offset += 4
        data = content[offset:offset + length]
        offset += length
        checksum = struct.unpack_from(">I", content, offset)[0]
        offset += 4
        if zlib.crc32(kind + data) & 0xFFFFFFFF != checksum:
            raise AssertionError(f"{path.name} has an invalid PNG chunk checksum.")
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", data)
        elif kind == b"IDAT":
            image_data.extend(data)
        elif kind == b"IEND":
            found_end = True
            break
    if not found_end or offset != len(content) or header is None:
        raise AssertionError(f"{path.name} is incomplete or has trailing data.")
    width, height, bit_depth, color_type, compression, filtering, interlace = header
    if (bit_depth, color_type, compression, filtering, interlace) != (8, 6, 0, 0, 0):
        raise AssertionError(f"{path.name} is not a non-interlaced RGBA PNG.")
    pixels = zlib.decompress(image_data)
    if len(pixels) != height * (1 + width * 4):
        raise AssertionError(f"{path.name} has an unexpected decoded image size.")
    return width, height


class ReleaseAssetTests(unittest.TestCase):
    def test_addon_icon_and_logo_are_valid_rgba_pngs_at_required_sizes(self):
        self.assertEqual(
            _read_rgba_png(ROOT / "mystery_phone" / "icon.png"),
            (256, 256),
        )
        self.assertEqual(
            _read_rgba_png(ROOT / "mystery_phone" / "logo.png"),
            (512, 256),
        )

    def test_release_notes_include_current_and_previous_patch_releases(self):
        config = (ROOT / "mystery_phone" / "config.yaml").read_text(
            encoding="utf-8"
        )
        notes = (ROOT / "mystery_phone" / "CHANGELOG.md").read_text(
            encoding="utf-8"
        )
        self.assertRegex(config, r'(?m)^version: "0\.1\.64"$')
        self.assertEqual(APPLICATION_VERSION, "0.1.64")
        for version in (
            "0.1.64", "0.1.63", "0.1.62", "0.1.61", "0.1.60", "0.1.59", "0.1.58", "0.1.57", "0.1.56", "0.1.55", "0.1.54", "0.1.53",
            "0.1.52",
            "0.1.51",
            "0.1.50", "0.1.49", "0.1.48", "0.1.47"
        ):
            with self.subTest(version=version):
                section = re.search(
                    rf"(?s)## {re.escape(version)}\n.*?(?=\n## |\Z)",
                    notes,
                )
                self.assertIsNotNone(section)
                self.assertRegex(section.group(0), r"(?m)^- ")

    def test_mobile_release_removes_retired_telephone_delivery_options(self):
        config = (ROOT / "mystery_phone" / "config.yaml").read_text(
            encoding="utf-8"
        )
        self.assertRegex(config, r"(?m)^panel_admin: true$")
        for retired_option in (
            "dashboard_telephone_delivery_enabled",
            "physical_telephone_extension",
            "linphone_extension",
            "sip_destination",
        ):
            with self.subTest(option=retired_option):
                self.assertNotIn(retired_option, config)

    def test_addon_description_and_optional_elevenlabs_key_are_configured(self):
        config = (ROOT / "mystery_phone" / "config.yaml").read_text(
            encoding="utf-8"
        )
        self.assertRegex(
            config,
            r"(?m)^description: Pick up the phone and solve atmospheric mysteries at BooMyers Manor$",
        )
        self.assertRegex(config, r'(?m)^\s+elevenlabs_api_key: ""$')
        self.assertRegex(config, r"(?m)^\s+elevenlabs_api_key: password\?$")

    def test_tts_defaults_are_flash_with_flash_lite_explicitly_available(self):
        config = (ROOT / "mystery_phone" / "config.yaml").read_text(
            encoding="utf-8"
        )
        server = (ROOT / "mystery_phone" / "server.py").read_text(
            encoding="utf-8"
        )
        producer = (ROOT / "mystery_phone" / "batch_producer.py").read_text(
            encoding="utf-8"
        )
        mobile = (ROOT / "mystery_phone" / "mobile_interface.py").read_text(
            encoding="utf-8"
        )
        frontend = (ROOT / "mystery_phone" / "boomyers.js").read_text(
            encoding="utf-8"
        )
        flash = "gemini-3.8-flash-tts"
        lite = "gemini-3.8-flash-lite-tts"

        self.assertEqual(DEFAULT_CHARACTER_TTS_MODEL, flash)
        self.assertEqual(DEFAULT_OPERATOR_TTS_MODEL, flash)
        self.assertRegex(config, rf"(?m)^\s+character_tts_model: {re.escape(flash)}$")
        self.assertRegex(config, rf"(?m)^\s+operator_tts_model: {re.escape(flash)}$")
        self.assertRegex(server, rf'\("character_tts_model", "{re.escape(flash)}"\)')
        self.assertRegex(server, rf'\("operator_tts_model", "{re.escape(flash)}"\)')
        self.assertRegex(
            mobile,
            rf'character_model = "{re.escape(flash)}"',
        )
        self.assertRegex(
            mobile,
            rf'operator_model = "{re.escape(flash)}"',
        )
        self.assertIn(f'production.character_tts_model ||= "{flash}"', frontend)
        self.assertIn(f'production.operator_tts_model ||= "{flash}"', frontend)
        self.assertIn(f'tts_model: "{flash}"', frontend)
        self.assertIn("3.8 Flash-Lite", frontend)
        self.assertRegex(
            config,
            rf"(?m)^\s+character_tts_model: list\({re.escape(flash)}\|{re.escape(lite)}\)$",
        )
        self.assertRegex(
            config,
            rf"(?m)^\s+operator_tts_model: list\({re.escape(flash)}\|{re.escape(lite)}\)$",
        )
