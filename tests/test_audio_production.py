from array import array
from contextlib import nullcontext
import hashlib
import io
import json
import math
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mystery_phone.audio_library import (
    AudioLibrary,
    AudioLibraryConflict,
    AudioLibraryError,
    AudioStorageLow,
    export_audio_library_bundle,
    import_audio_library_bundle,
    reusable_speech_text_sha256,
    validate_cue_specification,
)
from mystery_phone.audio_preparation import (
    _audio_is_usable,
    _audio_review_reason,
)
from mystery_phone import audio_library, creative_resources, engine, prepared_adventures
from audio_production_acceptance import _report_is_spoiler_free
from mystery_phone.audio_management import _asset_identifier, create_server
from mystery_phone.audio_management import SUPERVISOR_INGRESS_IP
from mystery_phone.audio_mixer import (
    AudioMixError,
    _validate_final_wav,
    mix_cache_key,
    mix_telephone_wav,
)
from mystery_phone.audio_puzzles import (
    answer_blind_sequence_summary,
    build_count_sequence,
    prepare_required_sound_puzzle,
    validate_sound_puzzle,
)


def make_wav(rate=24000, seconds=0.2, amplitude=6000, frequency=440):
    samples = [
        int(amplitude * math.sin(2 * math.pi * frequency * index / rate))
        for index in range(round(rate * seconds))
    ]
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(rate)
        wav_file.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return output.getvalue()


def make_asset(library, asset_id, wav=None, **metadata):
    default_metadata = {
        "display_name": asset_id.replace(".", " ").title(),
        "category": "ambience",
        "themes": [],
        "characters": [],
        "description": "A soft rain sound.",
        "intended_use": "Quiet rain beneath a scene.",
    }
    default_metadata.update(metadata)
    return library.add_recording(
        asset_id,
        wav or make_wav(),
        f"{asset_id}.wav",
        default_metadata,
    )


class BufferedResponse(io.BytesIO):
    def __init__(self, status, content):
        super().__init__(content)
        self.code = status


class AudioLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name) / "library"
        self.library = AudioLibrary(
            self.root, seed=False, low_space_min_bytes=0
        )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_catalog_cache_reuses_reads_and_invalidates_after_add_and_delete(self):
        with patch.object(
            self.library,
            "_read_catalog",
            wraps=self.library._read_catalog,
        ) as read_catalog:
            self.assertEqual(self.library.list_assets(), [])
            self.assertEqual(self.library.list_assets(), [])
            self.assertEqual(read_catalog.call_count, 1)

            asset = make_asset(self.library, "cache.invalidation")
            self.assertEqual(len(self.library.list_assets()), 1)
            self.assertEqual(read_catalog.call_count, 2)

            self.library.delete_asset(asset["id"], asset["revision"])
            self.assertEqual(self.library.list_assets(), [])
            self.assertEqual(read_catalog.call_count, 3)

    def test_recording_health_cache_tracks_audio_file_signature(self):
        asset = make_asset(self.library, "health.cache")
        with patch.object(
            self.library,
            "_recording_file_health_uncached",
            return_value={"status": "available"},
        ) as inspect_recording:
            self.library.recording_file_health(asset)
            self.library.recording_file_health(asset)
            self.assertEqual(inspect_recording.call_count, 1)

            revision = asset["revisions"][-1]
            path = self.library._safe_path(revision["file_reference"])
            path.write_bytes(path.read_bytes() + b"changed")
            self.library.recording_file_health(asset)
            self.assertEqual(inspect_recording.call_count, 2)

    def test_acceptance_spoiler_check_ignores_only_valid_opaque_identifiers(self):
        job_id = "00002846000000000000000000000000"
        plan_hash = "7319" + ("a" * 60)
        safe_report = (
            f"Job: {job_id}\n"
            f"Plan SHA-256: {plan_hash}\n"
            "Puzzle answers and authored story text: excluded."
        ).encode("utf-8")
        self.assertTrue(_report_is_spoiler_free(safe_report))

        leaked_report = safe_report + b"\nNext action: enter 2846 to continue."
        self.assertFalse(_report_is_spoiler_free(leaked_report))

        malformed_identifier = safe_report.replace(job_id.encode(), b"job-2846")
        self.assertFalse(_report_is_spoiler_free(malformed_identifier))

    def test_local_telephone_gain_adjustment_recovers_high_level_master(self):
        master = make_wav(amplitude=30000)

        original = self.library.validate_audio_candidate(master, "master.wav")
        recovered = self.library.validate_audio_candidate(
            master,
            "master.wav",
            telephone_gain_db=-8.0,
        )

        self.assertEqual(original["quality"]["status"], "high_level_review")
        quality = recovered["quality"]
        self.assertEqual(quality["status"], "valid")
        self.assertGreaterEqual(quality["peak_dbfs"], -54.19)
        self.assertLess(quality["peak_dbfs"], -0.46)
        self.assertGreaterEqual(quality["rms_dbfs"], -66.23)
        self.assertLess(quality["rms_dbfs"], -6.23)
        self.assertLessEqual(quality["clipped_fraction"], 0.001)

    def test_pcm_telephone_fallback_bandpasses_before_8khz_resampling(self):
        samples_by_frequency = {}
        for frequency in (100, 440, 7000):
            source = self.root / f"{frequency}.wav"
            destination = self.root / f"{frequency}-telephone.wav"
            source.write_bytes(make_wav(
                rate=24000,
                seconds=0.8,
                amplitude=6000,
                frequency=frequency,
            ))
            self.library._wav_to_telephone(source, destination)
            with wave.open(str(destination), "rb") as telephone:
                self.assertEqual(telephone.getframerate(), 8000)
                self.assertEqual(telephone.getnchannels(), 1)
                self.assertEqual(telephone.getsampwidth(), 2)
                samples_by_frequency[frequency] = struct.unpack(
                    f"<{telephone.getnframes()}h",
                    telephone.readframes(telephone.getnframes()),
                )

        def rms(samples):
            return math.sqrt(sum(sample * sample for sample in samples) / len(samples))

        speech_rms = rms(samples_by_frequency[440])
        self.assertGreater(speech_rms, 2500)
        self.assertLess(rms(samples_by_frequency[100]), speech_rms * 0.25)
        self.assertLess(rms(samples_by_frequency[7000]), speech_rms * 0.2)
        quality = self.library._inspect_telephone(
            self.root / "440-telephone.wav"
        )
        self.assertLessEqual(quality["clipped_fraction"], 0.001)

    def test_default_seeded_library_contains_playable_save_santa_signature(self):
        library = AudioLibrary(
            self.root / "seeded",
            low_space_min_bytes=0,
        )

        asset = library.get_asset("save_santa.opening_signature")
        self.assertIsNotNone(asset)
        self.assertEqual(asset["category"], "music")
        self.assertGreater(len(library.read_audio(asset["id"])), 44)
        self.assertEqual(
            library.get_asset("shared.clock.chime")["display_name"],
            "Clock Chime",
        )
        for variant in audio_library.OFFLINE_FOLEY_VARIANTS:
            if variant["id"].startswith("core_foley."):
                self.assertIsNotNone(
                    audio_library.CORE_FOLEY_ASSET_ID_PATTERN.fullmatch(
                        variant["id"]
                    )
                )
                seeded = library.get_asset(variant["id"])
                self.assertEqual(
                    seeded["display_name"],
                    audio_library.title_case_display_name(
                        variant["display_name"]
                    ),
                )
        mr_x = library.get_asset("resident_evil.mrx.footsteps")
        self.assertEqual(mr_x["characters"], ["mr_x_game"])
        self.assertEqual(mr_x["interpretations"], ["resident_evil_2"])

    def test_delete_removes_all_revisions_and_allows_asset_id_reuse(self):
        first = make_asset(
            self.library,
            "custom.sfx.discarded-take",
            make_wav(frequency=440),
            category="sfx",
        )
        second = self.library.replace_recording(
            first["id"],
            make_wav(frequency=550),
            "replacement.wav",
        )
        revision_paths = [
            self.library._safe_path(revision[field])
            for revision in second["revisions"]
            for field in ("file_reference", "telephone_file_reference")
        ]
        self.assertTrue(all(path.is_file() for path in revision_paths))

        with self.assertRaises(AudioLibraryConflict):
            self.library.delete_asset(first["id"], expected_revision=1)
        self.assertIsNotNone(self.library.get_asset(first["id"]))

        deleted = self.library.delete_asset(first["id"], expected_revision=2)
        self.assertEqual(deleted["revision"], 2)
        self.assertIsNone(self.library.get_asset(first["id"]))
        self.assertTrue(all(not path.exists() for path in revision_paths))

        recreated = make_asset(
            self.library,
            first["id"],
            make_wav(frequency=660),
            category="sfx",
        )
        self.assertEqual(recreated["revision"], 1)
        self.assertGreater(len(self.library.read_audio(first["id"])), 44)

    def test_delete_retains_content_files_shared_by_another_recording(self):
        shared_audio = make_wav(frequency=440)
        first = make_asset(self.library, "custom.sfx.shared_first", shared_audio)
        second = make_asset(self.library, "custom.sfx.shared_second", shared_audio)
        second_revision = second["revisions"][-1]
        shared_paths = [
            self.library._safe_path(second_revision[field])
            for field in ("file_reference", "telephone_file_reference")
        ]
        self.assertTrue(all(path.is_file() for path in shared_paths))

        self.library.delete_asset(first["id"], expected_revision=1)

        self.assertTrue(all(path.is_file() for path in shared_paths))
        self.assertGreater(len(self.library.read_audio(second["id"])), 44)

    def test_builtin_core_foley_cannot_be_permanently_deleted(self):
        core_variant = next(
            item
            for item in audio_library.OFFLINE_FOLEY_VARIANTS
            if item["id"].startswith("core_foley.")
        )
        asset = make_asset(
            self.library,
            core_variant["id"],
            category="sfx",
        )

        with self.assertRaises(audio_library.AudioLibraryDeletionError):
            self.library.delete_asset(asset["id"], expected_revision=1)

        self.assertIsNotNone(self.library.get_asset(asset["id"]))

    def test_delete_restores_staged_files_when_catalogue_write_fails(self):
        asset = make_asset(self.library, "custom.sfx.keep_on_failure")
        paths = [
            self.library._safe_path(asset["revisions"][-1][field])
            for field in ("file_reference", "telephone_file_reference")
        ]

        with patch.object(self.library, "_write_catalog", side_effect=OSError("disk full")):
            with self.assertRaises(audio_library.AudioLibraryDeletionError):
                self.library.delete_asset(asset["id"], expected_revision=1)

        self.assertIsNotNone(self.library.get_asset(asset["id"]))
        self.assertTrue(all(path.is_file() for path in paths))

    def test_owner_recording_ids_are_canonical_and_names_are_title_case(self):
        self.assertEqual(
            _asset_identifier(
                self.library, "Wooden Ship Bell", "weather", []
            ),
            "custom.sfx.wooden_ship_bell",
        )
        self.assertEqual(
            _asset_identifier(
                self.library, "Parlour Piano", "music", []
            ),
            "custom.music.parlour_piano",
        )
        recording = make_asset(
            self.library,
            "custom.sfx.wooden_ship_bell",
            display_name="wooden ship bell",
        )
        self.assertEqual(recording["display_name"], "Wooden Ship Bell")

    def test_bulk_bundle_import_rejects_noncanonical_owner_ids(self):
        source = AudioLibrary(
            self.root / "legacy-owner-source",
            seed=False,
            low_space_min_bytes=0,
        )
        make_asset(source, "old.music.parlour-piano", category="music")
        bundle = self.root / "legacy-owner-bundle.zip"
        export_audio_library_bundle(source, bundle)
        destination = AudioLibrary(
            self.root / "owner-import-destination",
            seed=False,
            low_space_min_bytes=0,
        )

        with self.assertRaises(AudioLibraryError) as malformed:
            import_audio_library_bundle(destination, bundle)

        self.assertIn("custom.music.<snake_case_name>", str(malformed.exception))

    def test_persistence_stable_id_and_content_revisions(self):
        original_wav = make_wav()
        asset = make_asset(
            self.library,
            "shared.rain.soft",
            original_wav,
            themes=["save_santa"],
        )
        self.assertEqual(asset["id"], "shared.rain.soft")
        self.assertEqual(asset["revision"], 1)
        self.assertEqual(asset["technical_metadata"]["sample_rate_hz"], 24000)
        self.assertEqual(asset["technical_metadata"]["channels"], 1)

        updated = self.library.replace_recording(
            asset["id"], make_wav(frequency=660), "new-name.wav",
            expected_metadata_revision=asset["metadata_revision"],
        )
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(updated["metadata_revision"], 2)
        self.assertEqual(
            self.library.read_audio(asset["id"], "master", revision=1),
            original_wav,
        )

        reopened = AudioLibrary(self.root, seed=False, low_space_min_bytes=0)
        loaded = reopened.get_asset(asset["id"])
        self.assertEqual(loaded["revision"], 2)
        self.assertEqual(len(loaded["revisions"]), 2)

    def test_validation_and_failed_replacement_preserve_previous_revision(self):
        asset = make_asset(self.library, "shared.door.creak")
        with self.assertRaises(AudioLibraryError):
            self.library.add_recording(
                "../outside.wav", make_wav(), "outside.wav", asset
            )
        with self.assertRaises(AudioLibraryError):
            self.library.replace_recording(
                asset["id"], b"not decoded audio", "bad.wav",
                expected_metadata_revision=asset["metadata_revision"],
            )
        current = self.library.get_asset(asset["id"])
        self.assertEqual(current["revision"], 1)
        self.assertEqual(current["content_sha256"], hashlib.sha256(make_wav()).hexdigest())

    def test_metadata_edits_use_optimistic_revision_guard(self):
        asset = make_asset(self.library, "shared.radio.static")
        saved = self.library.update_metadata(
            asset["id"],
            {"description": "A quiet carrier crackle."},
            expected_metadata_revision=asset["metadata_revision"],
        )
        self.assertEqual(saved["metadata_revision"], 2)
        with self.assertRaises(AudioLibraryConflict):
            self.library.update_metadata(
                asset["id"],
                {"description": "A stale edit."},
                expected_metadata_revision=asset["metadata_revision"],
            )

    def test_owner_review_required_recording_is_not_playable_or_catalogue_eligible(self):
        asset = make_asset(
            self.library,
            "save_santa.review_required",
            themes=["save_santa"],
        )
        asset["technical_metadata"]["approval_status"] = "needs_review"
        asset["technical_metadata"]["quality_review_reason"] = ""

        self.assertFalse(self.library._has_valid_recording(asset))
        self.assertFalse(_audio_is_usable(asset, self.library))
        self.assertIn("owner approval", _audio_review_reason(asset, self.library))
        with patch.object(self.library, "list_assets", return_value=[asset]):
            self.assertEqual(self.library.prompt_catalog("save_santa"), [])

    def test_local_selection_respects_theme_character_interpretation_and_enabled(self):
        make_asset(
            self.library,
            "shared.rain.soft",
            themes=[],
            category="weather",
            description="Soft rain falling.",
        )
        make_asset(
            self.library,
            "save_santa.rain.window",
            themes=["save_santa"],
            category="weather",
            description="Warm soft rain on a window.",
            characters=["santa_american"],
            interpretations=["santa_american"],
        )
        shared = self.library.select_cue_by_tags(
            "rain", "quiet rain", "save_santa", deterministic_key="case-1"
        )
        specific = self.library.select_cue_by_tags(
            "rain",
            "quiet rain",
            "save_santa",
            character_ids=["santa_american"],
            interpretation_id="santa_american",
            deterministic_key="case-1",
        )
        self.assertEqual(shared["asset_id"], "shared.rain.soft")
        self.assertEqual(specific["asset_id"], "save_santa.rain.window")
        self.assertEqual(
            specific,
            self.library.select_cue_by_tags(
                "rain",
                "quiet rain",
                "save_santa",
                character_ids=["santa_american"],
                interpretation_id="santa_american",
                deterministic_key="case-1",
            ),
        )
        mismatch = self.library.select_cue_by_tags(
            "rain",
            "quiet rain",
            "save_santa",
            character_ids=["santa_american"],
            interpretation_id="father_christmas_british",
            deterministic_key="case-1",
        )
        self.assertEqual(mismatch["asset_id"], "shared.rain.soft")
        self.library.disable_asset("shared.rain.soft")
        self.assertIsNone(self.library.select_cue_by_tags(
            "rain", "quiet rain", "save_santa", deterministic_key="shared"
        ))

    def test_soft_allocation_is_advisory_and_low_space_reserve_blocks_uploads(self):
        library = AudioLibrary(
            Path(self.temporary_directory.name) / "full",
            seed=False,
            low_space_min_bytes=0,
            soft_limit_bytes=1,
        )
        asset = make_asset(library, "shared.knock")
        self.assertTrue(library.storage_usage()["soft_limit_exceeded"])

        blocked = AudioLibrary(
            Path(self.temporary_directory.name) / "blocked",
            seed=False,
            low_space_min_bytes=10**30,
        )
        with self.assertRaises(AudioStorageLow):
            make_asset(blocked, "shared.blocked")

    def test_reusable_speech_requires_exact_wording_and_kore(self):
        phrase = "The line is clear. Please continue."
        asset = make_asset(
            self.library,
            "operator.progress-saved",
            category="reusable_speech",
            speech_key="progress_saved",
            speech_text=phrase,
            speech_text_sha256=reusable_speech_text_sha256(phrase),
            speech_voice="Kore",
        )
        self.assertEqual(
            self.library.find_reusable_speech("The line is clear.  Please\ncontinue.")["id"],
            asset["id"],
        )
        self.assertIsNone(self.library.find_reusable_speech("The line is not clear."))
        self.assertIsNone(self.library.find_reusable_speech(phrase, voice="Gacrux"))
        with self.assertRaises(AudioLibraryError):
            make_asset(
                self.library,
                "operator.invalid-speech",
                category="reusable_speech",
                speech_key="progress_saved",
                speech_text=phrase,
                speech_text_sha256="0" * 64,
                speech_voice="Kore",
            )

    def test_catalogue_rejects_inconsistent_revision_history(self):
        asset = make_asset(self.library, "shared.history")
        catalog = json.loads(self.library.catalog_path.read_text(encoding="utf-8"))
        catalog["assets"][0]["revision"] = 2
        self.library.catalog_path.write_text(
            json.dumps(catalog), encoding="utf-8"
        )
        with self.assertRaises(AudioLibraryError):
            AudioLibrary(self.root, seed=False, low_space_min_bytes=0)

    def test_authored_cue_contract_is_bounded_and_resolves_revision(self):
        asset = make_asset(
            self.library,
            "save_santa.music.signature",
            category="music",
            themes=["save_santa"],
        )
        specification = {
            "cue_id": "santa-arrival",
            "asset_id": asset["id"],
            "placement": "character_arrival",
            "segment_index": 1,
            "gain_db": -12,
            "duration_limit_seconds": 4,
        }
        validated = validate_cue_specification(specification)
        self.assertEqual(validated["segment_index"], 1)
        cue = self.library.resolve_cue(
            specification,
            "save_santa",
            deterministic_key="case-1-stage-1",
        )
        self.assertEqual(cue["asset_id"], asset["id"])
        self.assertEqual(cue["revision"], 1)
        self.assertIsNone(
            self.library.resolve_cue(
                {**specification, "segment_index": 2}, "save_santa"
            )
        )

    def test_story_cue_snapshot_stays_on_original_asset_revision(self):
        asset = make_asset(
            self.library,
            "save_santa.doors.knock",
            category="doors",
            themes=["save_santa"],
        )
        state = {
            "case_id": "case-1",
            "case": {
                "creative_selection": {"theme_id": "save_santa"},
            },
        }
        stage = {
            "audio_cues": [
                {
                    "cue_id": "arrival-knock",
                    "asset_id": asset["id"],
                    "placement": "character_arrival",
                    "segment_index": 1,
                }
            ]
        }
        with (
            patch.object(engine, "AUDIO_LIBRARY", self.library),
            patch.object(engine, "AUDIO_PRODUCTION_ENABLED", True),
            patch.object(
                engine,
                "_local_audio_selection_context",
                return_value=("save_santa", (), None, []),
            ),
        ):
            original_snapshot = engine._snapshot_stage_audio_cues(
                state, stage, 0, "transition-1"
            )[0]
            self.library.replace_recording(
                asset["id"],
                make_wav(frequency=660),
                "replacement.wav",
                expected_metadata_revision=asset["metadata_revision"],
            )
            updated_snapshot = engine._snapshot_stage_audio_cues(
                state, stage, 0, "transition-2"
            )[0]
        self.assertEqual(original_snapshot["revision"], 1)
        self.assertEqual(updated_snapshot["revision"], 2)
        self.assertEqual(
            self.library.read_snapshot(original_snapshot),
            self.library.read_audio(asset["id"], "telephone", revision=1),
        )

    def test_operator_exact_match_avoids_tts_request(self):
        phrase = "Your progress has been saved."
        make_asset(
            self.library,
            "operator.progress-saved",
            make_wav(),
            category="reusable_speech",
            speech_key="progress_saved",
            speech_text=phrase,
            speech_text_sha256=reusable_speech_text_sha256(phrase),
            speech_voice="Kore",
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "prepared.wav"

            def write_telephone_wav(segments, sfx_tag=None, output_wav=output):
                Path(output_wav).write_bytes(make_wav(rate=8000))

            with (
                patch.object(engine, "AUDIO_LIBRARY", self.library),
                patch.object(engine, "MEDIA_DIR", directory),
                patch.object(engine, "build_final_call_wav", write_telephone_wav),
                patch.object(
                    engine,
                    "gemini_tts_pcm24k",
                    side_effect=AssertionError("matching speech must not synthesize"),
                ) as synthesize,
            ):
                engine.render_call(
                    "unused",
                    op_text=phrase,
                    output_wav=str(output),
                    update_latest=False,
                    write_fallback=False,
                )
            self.assertTrue(output.exists())
            synthesize.assert_not_called()

    def test_pending_mix_settings_are_pinned_to_transition(self):
        initial_settings = {
            "music_enabled": True,
            "ambience_enabled": False,
            "sound_effects_enabled": True,
            "speech_only": False,
            "overall_background_gain_db": -3.0,
        }
        state = {
            "current_stage": 0,
            "case": {
                "stages": [{}],
                "creative_selection": {"theme_id": "save_santa"},
            },
        }
        with (
            patch.object(engine, "AUDIO_MIX_SETTINGS", initial_settings),
            patch.object(engine, "AUDIO_LIBRARY", None),
            patch.object(engine, "save_state"),
            patch.object(
                engine,
                "_finish_pending_gameplay_transition",
                side_effect=lambda pending, output_wav=None: pending,
            ),
        ):
            pending = engine._begin_gameplay_transition(
                state,
                "hint",
                "0101",
                {},
                {"kind": "stage", "operator_text": "A hint."},
                "recording.wav",
            )["pending_transition"]
        initial_settings["music_enabled"] = False
        self.assertTrue(pending["audio"]["mix_settings"]["music_enabled"])
        self.assertEqual(
            pending["audio"]["mix_settings"]["overall_background_gain_db"], -3.0
        )


class AudioMixerAndPuzzleTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.library = AudioLibrary(
            Path(self.temporary_directory.name) / "library",
            seed=False,
            low_space_min_bytes=0,
        )
        self.asset = make_asset(
            self.library,
            "shared.puzzle.knock",
            category="puzzle_sound",
            description="One clear wooden knock.",
            speech_overlap_behavior="never_overlap_dialogue",
            suggested_duration_limits={"minimum_seconds": 0.0, "maximum_seconds": 5.0},
        )
        self.telephone = self.library.read_audio(
            self.asset["id"], kind="telephone"
        )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_mix_produces_telephone_wav_and_limits_peaks(self):
        speech = make_wav(rate=8000, seconds=0.6, amplitude=30000)
        output = mix_telephone_wav(
            speech,
            [],
            self.library,
            essential_sequence_pcm=None,
        )
        metadata = _validate_final_wav(output)
        self.assertEqual(metadata["sample_rate_hz"], 8000)
        self.assertEqual(metadata["channels"], 1)
        self.assertLessEqual(
            metadata["peak_sample"], metadata["peak_ceiling_sample"] + 1
        )

    def test_speech_ducking_and_disabled_music_keep_dialogue_first(self):
        speech = make_wav(rate=8000, seconds=0.5, amplitude=8000, frequency=440)
        cue_asset = make_asset(
            self.library,
            "shared.rain.overlay",
            make_wav(rate=8000, seconds=0.5, amplitude=30000, frequency=440),
            category="ambience",
            speech_overlap_behavior="duck_under_dialogue",
            loop_suitable=True,
        )
        cue = {
            "asset_id": cue_asset["id"],
            "revision": cue_asset["revision"],
            "content_sha256": cue_asset["content_sha256"],
            "file_reference": cue_asset["telephone_file_reference"],
            "placement": "under_dialogue",
            "category": "ambience",
            "gain_db": -6,
            "speech_overlap_behavior": "duck_under_dialogue",
        }
        ducked = _validate_final_wav(
            mix_telephone_wav(speech, [cue], self.library)
        )
        unducked_cue = {
            **cue,
            "speech_overlap_behavior": "allow_overlap",
        }
        unducked = _validate_final_wav(
            mix_telephone_wav(speech, [unducked_cue], self.library)
        )
        self.assertLess(ducked["peak_sample"], unducked["peak_sample"])
        music_asset = make_asset(
            self.library, "shared.music.test", category="music"
        )
        music_cue = {
            "asset_id": music_asset["id"],
            "revision": music_asset["revision"],
            "content_sha256": music_asset["content_sha256"],
            "file_reference": music_asset["telephone_file_reference"],
            "placement": "scene_opening",
            "category": "musical_transition",
        }
        music_off = mix_telephone_wav(
            speech,
            [music_cue],
            self.library,
            settings={"music_enabled": False},
        )
        self.assertEqual(music_off, speech)

    def test_mix_cache_key_tracks_content_voice_directions_cues_and_settings(self):
        spoken = {"operator": "Continue.", "dialogue": [{"speaker": "M", "text": "Now."}]}
        profiles = {"M": {"voice": "Gacrux", "style": "calm"}}
        directions = [{"speaker": "M", "direction": "quietly"}]
        cues = [{"asset_id": "shared.rain", "revision": 1, "content_sha256": "a" * 64}]
        settings = {"speech_only": False, "music_enabled": True}
        baseline = mix_cache_key(spoken, profiles, directions, cues, settings)
        self.assertEqual(
            baseline, mix_cache_key(spoken, profiles, directions, cues, settings)
        )
        variants = [
            mix_cache_key({**spoken, "operator": "Different."}, profiles, directions, cues, settings),
            mix_cache_key(spoken, {"M": {"voice": "Kore", "style": "calm"}}, directions, cues, settings),
            mix_cache_key(spoken, profiles, [{"speaker": "M", "direction": "angrily"}], cues, settings),
            mix_cache_key(spoken, profiles, directions, [{**cues[0], "revision": 2}], settings),
            mix_cache_key(spoken, profiles, directions, cues, {"speech_only": True}),
        ]
        self.assertTrue(all(key != baseline for key in variants))

    def test_missing_optional_cue_recovers_but_missing_essential_cue_fails(self):
        speech = make_wav(rate=8000, seconds=0.5, amplitude=2000)
        cue = {
            "asset_id": "missing.asset",
            "revision": 1,
            "content_sha256": "0" * 64,
            "file_reference": "telephone/missing.wav",
            "placement": "after_dialogue",
            "category": "doors",
            "essential": False,
        }
        recovered = mix_telephone_wav(speech, [cue], self.library)
        self.assertEqual(_validate_final_wav(recovered)["duration_seconds"], 0.5)
        cue["essential"] = True
        with self.assertRaises(AudioMixError):
            mix_telephone_wav(speech, [cue], self.library)

    def test_mix_diagnostics_distinguish_missing_disabled_and_contributing_cues(self):
        speech = make_wav(rate=8000, seconds=0.5, amplitude=2000)
        cue_asset = make_asset(
            self.library,
            "shared.rain.diagnostic",
            make_wav(rate=8000, seconds=0.25, amplitude=12000),
            category="ambience",
            speech_overlap_behavior="between_dialogue_only",
        )
        selected_cue = {
            "asset_id": cue_asset["id"],
            "revision": cue_asset["revision"],
            "content_sha256": cue_asset["content_sha256"],
            "file_reference": cue_asset["telephone_file_reference"],
            "placement": "after_dialogue",
            "category": "ambience",
            "gain_db": -6,
            "speech_overlap_behavior": "between_dialogue_only",
        }
        diagnostics = {}
        output = mix_telephone_wav(
            speech, [selected_cue], self.library, diagnostics=diagnostics
        )
        self.assertTrue(_validate_final_wav(output)["valid"])
        self.assertEqual(diagnostics["status"], "mixed")
        self.assertEqual(diagnostics["mode"], "full_mix")
        self.assertEqual(diagnostics["cues"][0]["asset_id"], cue_asset["id"])
        self.assertEqual(diagnostics["cues"][0]["status"], "mixed")
        self.assertGreater(diagnostics["cues"][0]["applied_frames"], 0)
        self.assertIsNotNone(diagnostics["cues"][0]["contribution_peak_dbfs"])
        self.assertIn("does not establish perceived audibility",
                      diagnostics["contribution_level_method"])

        missing = {
            **selected_cue,
            "asset_id": "missing.optional.cue",
            "file_reference": "telephone/missing.wav",
        }
        missing_diagnostics = {}
        mix_telephone_wav(
            speech, [missing], self.library, diagnostics=missing_diagnostics
        )
        self.assertEqual(
            missing_diagnostics["cues"][0]["status"],
            "missing_or_invalid_optional_asset",
        )

        disabled_diagnostics = {}
        mix_telephone_wav(
            speech,
            [selected_cue],
            self.library,
            settings={"speech_only": True},
            diagnostics=disabled_diagnostics,
        )
        self.assertEqual(disabled_diagnostics["mode"], "speech_only")
        self.assertEqual(
            disabled_diagnostics["cues"][0]["status"],
            "disabled_speech_only",
        )

        sequence_diagnostics = {}
        mix_telephone_wav(
            speech,
            [],
            self.library,
            essential_sequence_pcm=array("h", [1200] * 800).tobytes(),
            diagnostics=sequence_diagnostics,
        )
        self.assertEqual(
            sequence_diagnostics["essential_sequence"]["status"],
            "present_in_final_mix",
        )
        self.assertGreater(
            sequence_diagnostics["essential_sequence"][
                "rendered_peak_sample"
            ],
            0,
        )
        with self.assertRaisesRegex(AudioMixError, "empty or silent"):
            mix_telephone_wav(
                speech,
                [],
                self.library,
                essential_sequence_pcm=array("h", [0] * 800).tobytes(),
            )

    def test_between_segment_effect_uses_bounded_gap_and_preserves_output_duration(self):
        speech = make_wav(rate=8000, seconds=0.8, amplitude=1500)
        cue = {
            "asset_id": self.asset["id"],
            "revision": self.asset["revision"],
            "content_sha256": self.asset["content_sha256"],
            "file_reference": self.asset["telephone_file_reference"],
            "placement": "between_segments",
            "segment_index": 0,
            "category": "doors",
            "gain_db": -6,
        }
        output = mix_telephone_wav(
            speech, [cue], self.library, segment_gaps=[(2500, 3000)]
        )
        self.assertEqual(_validate_final_wav(output)["duration_seconds"], 0.8)

    def test_dropped_arrival_does_not_consume_optional_cue_budget(self):
        speech = make_wav(rate=8000, seconds=0.5, amplitude=1500)
        cues = [
            {
                "asset_id": "arrival",
                "placement": "character_arrival",
                "segment_index": 1,
                "category": "doors",
            },
            {
                "asset_id": "ending",
                "placement": "after_dialogue",
                "category": "doors",
            },
        ]
        with patch(
            "mystery_phone.audio_mixer._cue_samples",
            side_effect=[
                array("h", [100]) * (8000 * 120),
                array("h", [100]),
            ],
        ):
            output = mix_telephone_wav(speech, cues, self.library)
        self.assertGreater(
            _validate_final_wav(output)["duration_seconds"],
            0.5,
        )

    def test_count_puzzle_has_exact_separated_events_and_blind_review_shape(self):
        sequence = build_count_sequence(self.telephone, [2, 1, 3, 4])
        self.assertEqual(sequence["pcm_s16le_mono_8khz"],
                         build_count_sequence(self.telephone, [2, 1, 3, 4])["pcm_s16le_mono_8khz"])
        self.assertEqual(len(sequence["events"]), 10)
        self.assertEqual(
            [sum(event["group"] == group for event in sequence["events"])
             for group in range(1, 5)],
            [2, 1, 3, 4],
        )
        self.assertGreater(sequence["events"][2]["start_frame"],
                           sequence["events"][1]["start_frame"])
        summary = answer_blind_sequence_summary(sequence)
        serialized = json.dumps(summary)
        self.assertNotIn("2134", serialized)
        self.assertNotIn('"groups"', serialized)
        self.assertNotIn('"answer"', serialized)
        self.assertEqual(summary["audible_group_counts"], [2, 1, 3, 4])
        self.assertEqual(
            validate_sound_puzzle(
                {
                    "asset_id": self.asset["id"],
                    "groups": [2, 1, 3, 4],
                    "spoken_recovery": "I will describe the sound groups aloud.",
                },
                "2134",
            )["groups"],
            [2, 1, 3, 4],
        )
        with self.assertRaises(ValueError):
            validate_sound_puzzle(
                {
                    "asset_id": self.asset["id"],
                    "groups": [2, 1, 3, 4],
                    "spoken_recovery": "Recovery.",
                },
                "2134",
                used_answers=["2134"],
            )
        with self.assertRaises(ValueError):
            validate_sound_puzzle(
                {
                    "asset_id": self.asset["id"],
                    "groups": [2, 1, 3, 4],
                    "spoken_recovery": "Recovery.",
                },
                "2134",
                reserved_codes=["2134"],
            )

    def test_required_puzzle_snapshot_survives_replacement(self):
        prepared = prepare_required_sound_puzzle(
            {
                "asset_id": self.asset["id"],
                "groups": [1, 2, 1, 3],
                "spoken_recovery": "The spoken fallback gives the same clue.",
            },
            "1213",
            self.library,
            "save_santa",
        )
        original_pcm = prepared["pcm_s16le_mono_8khz"]
        self.library.replace_recording(
            self.asset["id"],
            make_wav(frequency=600),
            "replacement.wav",
        )
        recovered = prepare_required_sound_puzzle(
            prepared["specification"],
            "1213",
            self.library,
            "save_santa",
            pinned_snapshot=prepared["asset_snapshot"],
        )
        self.assertEqual(recovered["pcm_s16le_mono_8khz"], original_pcm)

    def test_essential_puzzle_mix_failure_adds_spoken_recovery(self):
        specification = {
            "asset_id": self.asset["id"],
            "groups": [1, 2, 1, 3],
            "spoken_recovery": "There is one knock, then two, then one, then three.",
        }
        prepared = prepare_required_sound_puzzle(
            specification,
            "1213",
            self.library,
            "save_santa",
        )
        recipe = {
            "specification": prepared["specification"],
            "asset_snapshot": prepared["asset_snapshot"],
            "spoken_recovery": specification["spoken_recovery"],
            "asset_snapshot_pinned": True,
        }
        stage = {
            "stage": 1,
            "answer": "1213",
            "sound_puzzle": specification,
            "dialogue_turns": [{"speaker": "Guard", "text": "The hallway is empty."}],
        }
        state = {
            "case_id": "case-1",
            "current_stage": 0,
            "case": {
                "stages": [stage],
                "creative_selection": {"theme_id": "save_santa"},
            },
        }
        calls = []

        def fail_first_mix(api_key, **arguments):
            calls.append(arguments)
            if arguments["essential_sequence_pcm"] is not None:
                raise AudioMixError("fixture mixer failure")
            return "spoken-recovery-mix"

        with (
            patch.object(engine, "AUDIO_LIBRARY", self.library),
            patch.object(engine, "AUDIO_PRODUCTION_ENABLED", True),
            patch.object(engine, "render_call", side_effect=fail_first_mix),
        ):
            result = engine._render_case_stage(
                state,
                "unused",
                "The sound clue is ready.",
                engine.THEMES["11"],
                output_wav="not-written.wav",
                update_latest=False,
                write_fallback=False,
                audio_cues=[],
                sound_puzzle_recipe=recipe,
            )
        self.assertEqual(result, "spoken-recovery-mix")
        self.assertEqual(len(calls), 2)
        self.assertIsNotNone(calls[0]["essential_sequence_pcm"])
        self.assertIsNone(calls[1]["essential_sequence_pcm"])
        self.assertIn(specification["spoken_recovery"], calls[1]["op_text"])


class AudioManagementTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.library = AudioLibrary(
            Path(self.temporary_directory.name) / "library",
            seed=False,
            low_space_min_bytes=0,
        )
        self.engine = type("EngineStub", (), {})()
        options = {
            "audio_library_management_enabled": True,
            "audio_library_soft_limit_mb": 10240,
        }
        self.server = create_server(
            ("127.0.0.1", 0),
            self.library,
            self.engine,
            options,
            trusted_proxy_ip="127.0.0.1",
        )
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self.ingress = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        self.temporary_directory.cleanup()

    def request(self, path, method="GET", body=None, headers=None, timeout=3):
        headers = dict(headers or {})
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return BufferedResponse(response.code, response.read())
        except urllib.error.HTTPError as error:
            try:
                return BufferedResponse(error.code, error.read())
            finally:
                error.close()

    def ingress_headers(self, extra=None):
        headers = {"X-Ingress-Path": self.ingress}
        headers.update(extra or {})
        return headers

    def set_usage_counts(self, counts):
        store = SimpleNamespace(
            asset_usage_counts=lambda: counts,
            _locked=nullcontext,
        )
        self.server.batch_producer = SimpleNamespace(store=store)

    def test_archive_options_separate_active_creation_from_historical_filters(self):
        response = self.request(
            "/api/options",
            headers=self.ingress_headers(),
        )
        self.assertEqual(response.code, 200)
        options = json.loads(response.read())
        active_theme_ids = {item["id"] for item in options["themes"]}
        archived_theme_ids = {item["id"] for item in options["archive_themes"]}
        active_character_ids = {item["id"] for item in options["characters"]}
        archived_character_ids = {
            item["id"] for item in options["archive_characters"]
        }

        self.assertEqual(len(active_theme_ids), 19)
        self.assertFalse(creative_resources.RETIRED_THEME_IDS & active_theme_ids)
        self.assertEqual(len(archived_theme_ids), 25)
        self.assertIn("murdoch_mysteries", archived_theme_ids)
        self.assertIn("league_of_gentlemen_psychoville", archived_theme_ids)
        self.assertNotIn("pauline_campbell_jones", active_character_ids)
        self.assertIn("pauline_campbell_jones", archived_character_ids)
        self.assertNotIn("william_murdoch", active_character_ids)
        self.assertIn("william_murdoch", archived_character_ids)

        body, content_type = self.multipart(
            {
                "display_name": "Retired Theme Recording",
                "category": "ambience",
                "themes": json.dumps(["haunted_seaside_pier"]),
            },
            filename="retired.wav",
            file_content=make_wav(),
        )
        rejected = self.request(
            "/api/assets",
            method="POST",
            body=body,
            headers=self.ingress_headers({"Content-Type": content_type}),
        )
        self.assertEqual(rejected.code, 400)

    def test_long_retired_theme_phrase_can_be_listed_opened_disabled_and_deleted(self):
        theme_scope = "league_of_gentlemen_psychoville"
        character_id = "pauline_campbell_jones"
        asset_id = (
            "character.pauline_campbell_jones.recap_lead_in."
            "league_of_gentlemen_psychoville.listen_very_carefully_recap"
        )
        self.assertEqual(len(asset_id), 106)
        metadata = {
            "display_name": "Listen Very Carefully Recap",
            "category": "reusable_speech",
            "themes": [theme_scope],
            "characters": [character_id],
            "description": "A reusable recap lead-in.",
            "intended_use": "Use only for its matching prepared phrase slot.",
            "speech_overlap_behavior": "never_overlap_dialogue",
            "enabled": True,
            "owner_supplied": False,
            "phrase_slot": "recap_lead_in",
            "theme_scope": theme_scope,
            "role": "character",
            "character_id": character_id,
            "voice_id": "Pulcherrima",
            "tts_model": "gemini-3.8-flash-tts",
            "spoken_text": "Listen very carefully.",
            "performance_direction": "Speak with clipped authority.",
        }
        with patch.dict(
            creative_resources.THEME_PROFILES[theme_scope],
            {"selectable": True},
        ):
            asset = self.library.add_recording(
                asset_id,
                make_wav(),
                "retired-phrase.wav",
                metadata,
            )
        self.assertEqual(asset["id"], asset_id)

        listed = self.request(
            "/api/audio-library/recordings"
            f"?theme={theme_scope}&character={character_id}",
            headers=self.ingress_headers(),
        )
        self.assertEqual(listed.code, 200)
        self.assertIn(
            asset_id,
            {item["id"] for item in json.loads(listed.read())},
        )
        exported = self.request(
            "/api/audio-library/catalogue.json",
            headers=self.ingress_headers(),
        )
        self.assertEqual(exported.code, 200)
        self.assertIn(
            asset_id,
            {
                item["asset_id"]
                for item in json.loads(exported.read())["recordings"]
            },
        )

        details = self.request(
            f"/api/assets/{asset_id}",
            headers=self.ingress_headers(),
        )
        self.assertEqual(details.code, 200)
        detail = json.loads(details.read())
        self.assertEqual(detail["id"], asset_id)
        self.assertEqual(detail["recording_file_health"]["status"], "available")

        disabled = self.request(
            f"/api/assets/{asset_id}/disable",
            method="POST",
            headers=self.ingress_headers({
                "If-Match": str(asset["metadata_revision"]),
            }),
        )
        self.assertEqual(disabled.code, 200)
        self.assertFalse(json.loads(disabled.read())["enabled"])

        self.set_usage_counts({})
        deleted = self.request(
            f"/api/assets/{asset_id}?revision={asset['revision']}",
            method="DELETE",
            headers=self.ingress_headers(),
        )
        self.assertEqual(deleted.code, 200)
        self.assertIsNone(self.library.get_asset(asset_id))

    def test_asset_id_at_shared_limit_is_routable(self):
        prefix = "fixture."
        asset_id = prefix + ("a" * (audio_library.MAX_ASSET_ID_LENGTH - len(prefix)))
        self.assertEqual(len(asset_id), audio_library.MAX_ASSET_ID_LENGTH)
        make_asset(self.library, asset_id, display_name="Maximum Length ID")

        details = self.request(
            f"/api/assets/{asset_id}",
            headers=self.ingress_headers(),
        )
        self.assertEqual(details.code, 200)
        self.assertEqual(json.loads(details.read())["id"], asset_id)

    def test_missing_or_corrupt_recording_files_are_inspectable_and_deletable(self):
        missing_asset = make_asset(self.library, "custom.sfx.missing_audio")
        missing_master = self.library._safe_path(missing_asset["file_reference"])
        missing_master.unlink()

        corrupt_asset = make_asset(
            self.library,
            "custom.sfx.corrupt_audio",
            wav=make_wav(frequency=550),
        )
        corrupt_telephone = self.library._safe_path(
            corrupt_asset["telephone_file_reference"]
        )
        corrupt_telephone.write_bytes(b"not a telephone WAV")

        for asset, expected_status in (
            (missing_asset, "missing"),
            (corrupt_asset, "broken"),
        ):
            with self.subTest(asset_id=asset["id"]):
                details = self.request(
                    f"/api/assets/{asset['id']}",
                    headers=self.ingress_headers(),
                )
                self.assertEqual(details.code, 200)
                recording = json.loads(details.read())
                self.assertEqual(
                    recording["recording_file_health"]["status"],
                    expected_status,
                )
                self.assertTrue(
                    recording["recording_file_health"]["message"]
                )

        self.set_usage_counts({})
        for asset in (missing_asset, corrupt_asset):
            with self.subTest(delete=asset["id"]):
                deleted = self.request(
                    f"/api/assets/{asset['id']}?revision={asset['revision']}",
                    method="DELETE",
                    headers=self.ingress_headers(),
                )
                self.assertEqual(deleted.code, 200)
                self.assertIsNone(self.library.get_asset(asset["id"]))

    @staticmethod
    def multipart(fields, filename=None, file_content=None):
        boundary = "AudioLibraryBoundaryTest"
        parts = []
        for name, value in fields.items():
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n".encode("utf-8")
            )
        if filename is not None:
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="audio"; filename="{filename}"\r\n'
                "Content-Type: audio/wav\r\n\r\n".encode("utf-8")
                + file_content
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        return b"".join(parts), f"multipart/form-data; boundary={boundary}"

    def test_ingress_boundary_and_owner_metadata_options(self):
        denied = self.request("/api/options")
        self.assertEqual(denied.code, 403)
        allowed = self.request(
            "/api/options", headers=self.ingress_headers()
        )
        self.assertEqual(allowed.code, 200)
        data = json.loads(allowed.read())
        self.assertIn("save_santa", {item["id"] for item in data["themes"]})
        self.assertIn("santa_american", {item["id"] for item in data["characters"]})
        cat_options = {
            item["id"]: item for item in data["characters"]
            if item["id"] in {"private_cat_a", "private_cat_b"}
        }
        self.assertIn("cat_a", cat_options["private_cat_a"]["aliases"])
        self.assertIn("cat_b", cat_options["private_cat_b"]["aliases"])
        self.assertFalse(
            self.server.verify_request(None, ("192.0.2.1", 12345))
        )
        self.assertEqual(self.server.trusted_proxy_ip, "127.0.0.1")
        self.assertEqual(SUPERVISOR_INGRESS_IP, "172.30.32.2")

    def test_bulk_bundle_import_preserves_unreviewed_puzzle_eligibility(self):
        source = AudioLibrary(
            Path(self.temporary_directory.name) / "source-library",
            seed=False,
            low_space_min_bytes=0,
        )
        incoming = make_asset(
            source,
            "custom.sfx.unreviewed_puzzle_sound",
            category="puzzle_sound",
            puzzle_safety="not_verified",
        )
        existing = make_asset(
            self.library,
            "custom.sfx.existing_weather",
            description="Keep this destination recording.",
        )
        existing_audio = self.library.read_audio(existing["id"])
        original_existing_revision = existing["revision"]
        bundle_path = Path(self.temporary_directory.name) / "audio-library.zip"
        manifest = export_audio_library_bundle(source, bundle_path)

        response = self.request(
            "/api/library/import",
            method="POST",
            body=bundle_path.read_bytes(),
            headers=self.ingress_headers({
                "Content-Type": "application/zip",
            }),
        )

        result = json.loads(response.read())
        imported = self.library.get_asset(incoming["id"])
        preserved = self.library.get_asset(existing["id"])
        self.assertEqual(response.code, 200)
        self.assertEqual(manifest["asset_count"], 1)
        self.assertEqual(result["imported_asset_count"], 1)
        self.assertEqual(result["imported_revision_count"], 1)
        self.assertFalse(result["approval_state_changed"])
        self.assertEqual(imported["puzzle_safety"], "not_verified")
        self.assertEqual(imported["enabled"], incoming["enabled"])
        self.assertEqual(preserved["revision"], original_existing_revision)
        self.assertEqual(
            preserved["description"],
            "Keep this destination recording.",
        )
        self.assertEqual(
            self.library.read_audio(existing["id"]),
            existing_audio,
        )

    def test_bulk_bundle_import_rejects_conflicting_ids_and_invalid_archives(self):
        source = AudioLibrary(
            Path(self.temporary_directory.name) / "conflicting-source",
            seed=False,
            low_space_min_bytes=0,
        )
        destination_asset = make_asset(
            self.library,
            "custom.sfx.conflict_weather",
            description="Destination description remains authoritative.",
        )
        make_asset(
            source,
            destination_asset["id"],
            description="Different source description.",
        )
        bundle_path = Path(self.temporary_directory.name) / "conflict.zip"
        export_audio_library_bundle(source, bundle_path)

        conflict = self.request(
            "/api/library/import",
            method="POST",
            body=bundle_path.read_bytes(),
            headers=self.ingress_headers({
                "Content-Type": "application/zip",
            }),
        )
        invalid = self.request(
            "/api/library/import",
            method="POST",
            body=b"not a zip bundle",
            headers=self.ingress_headers({
                "Content-Type": "application/zip",
            }),
        )

        self.assertEqual(conflict.code, 409)
        self.assertEqual(invalid.code, 400)
        self.assertEqual(
            self.library.get_asset(destination_asset["id"])["description"],
            "Destination description remains authoritative.",
        )
        self.assertEqual(
            [asset["id"] for asset in self.library.list_assets()],
            [destination_asset["id"]],
        )
        self.assertTrue(
            json.loads(conflict.read())["error"].startswith(
                "An imported stable asset ID conflicts"
            )
        )
        self.assertEqual(
            json.loads(invalid.read())["stage"],
            "bundle_validation_or_install",
        )

    def test_upload_search_metadata_edit_preview_and_safe_replace(self):
        body, content_type = self.multipart(
            {
                "display_name": "soft rain",
                "category": "weather",
                "themes": '["save_santa"]',
                "characters": '["private_cat_a","cat_b"]',
                "description": "Soft rain on the manor window.",
                "intended_use": "Quiet weather beneath dialogue.",
                "source": "Owner supplied",
                "attribution": "",
                "licence": "Owner supplied",
                "owner_supplied": "on",
                "speech_overlap_behavior": "duck_under_dialogue",
            },
            filename="../../rain.wav",
            file_content=make_wav(),
        )
        uploaded = self.request(
            "/api/assets",
            method="POST",
            body=body,
            headers=self.ingress_headers({"Content-Type": content_type}),
        )
        self.assertEqual(uploaded.code, 201)
        asset = json.loads(uploaded.read())
        self.assertEqual(asset["id"], "custom.sfx.soft_rain")
        self.assertEqual(asset["display_name"], "Soft Rain")
        self.assertTrue(asset["owner_supplied"])
        self.assertEqual(asset["characters"], ["private_cat_a", "cat_b"])

        character_filtered = self.request(
            "/api/audio-library/recordings?character=cat_b",
            headers=self.ingress_headers(),
        )
        self.assertEqual(character_filtered.code, 200)
        self.assertIn(
            asset["id"],
            {item["id"] for item in json.loads(character_filtered.read())},
        )

        searched = self.request(
            "/api/assets?q=manor%20window&theme=save_santa",
            headers=self.ingress_headers(),
        )
        self.assertEqual(json.loads(searched.read())[0]["id"], asset["id"])

        metadata = {
            "description": "Soft rain on glass.",
            "characters": ["private_cat_b", "cat_a"],
            "expected_metadata_revision": asset["metadata_revision"],
        }
        patched = self.request(
            f"/api/assets/{asset['id']}",
            method="PATCH",
            body=json.dumps(metadata).encode(),
            headers=self.ingress_headers({"Content-Type": "application/json"}),
        )
        self.assertEqual(patched.code, 200)
        updated = json.loads(patched.read())
        self.assertEqual(updated["description"], "Soft rain on glass.")
        self.assertEqual(updated["characters"], ["private_cat_b", "cat_a"])

        stale = self.request(
            f"/api/assets/{asset['id']}",
            method="PATCH",
            body=json.dumps(metadata).encode(),
            headers=self.ingress_headers({"Content-Type": "application/json"}),
        )
        self.assertEqual(stale.code, 409)

        preview = self.request(
            f"/api/assets/{asset['id']}/telephone?revision=1",
            headers=self.ingress_headers(),
        )
        self.assertEqual(preview.code, 200)
        self.assertEqual(_validate_final_wav(preview.read())["sample_rate_hz"], 8000)

        invalid_body, invalid_type = self.multipart(
            {}, filename="invalid.wav", file_content=b"not a wav"
        )
        failed_replace = self.request(
            f"/api/assets/{asset['id']}/recording",
            method="PUT",
            body=invalid_body,
            headers=self.ingress_headers({
                "Content-Type": invalid_type,
                "If-Match": str(updated["metadata_revision"]),
            }),
        )
        self.assertEqual(failed_replace.code, 400)
        self.assertEqual(self.library.get_asset(asset["id"])["revision"], 1)

        valid_body, valid_type = self.multipart(
            {}, filename="replacement.wav", file_content=make_wav(frequency=550)
        )
        replaced = self.request(
            f"/api/assets/{asset['id']}/recording",
            method="PUT",
            body=valid_body,
            headers=self.ingress_headers({
                "Content-Type": valid_type,
                "If-Match": str(updated["metadata_revision"]),
            }),
        )
        self.assertEqual(replaced.code, 200)
        self.assertEqual(json.loads(replaced.read())["revision"], 2)

    def test_invalid_upload_and_path_traversal_are_rejected(self):
        body, content_type = self.multipart(
            {"display_name": "Outside", "category": "ambience"},
            filename="../outside.wav",
            file_content=b"not decoded audio",
        )
        response = self.request(
            "/api/assets",
            method="POST",
            body=body,
            headers=self.ingress_headers({"Content-Type": content_type}),
        )
        self.assertEqual(response.code, 400)
        traversal = self.request(
            "/api/assets/%2e%2e%2fprivate",
            headers=self.ingress_headers(),
        )
        self.assertEqual(traversal.code, 404)

    def test_single_delete_fails_closed_for_usage_and_removes_unused_recording(self):
        asset = make_asset(self.library, "custom.sfx.delete_me")
        revision = asset["revision"]
        permanent_bytes_before = self.library.storage_usage()["permanent_bytes"]
        paths = [
            self.library._safe_path(asset["revisions"][-1][field])
            for field in ("file_reference", "telephone_file_reference")
        ]

        unavailable = self.request(
            f"/api/assets/{asset['id']}?revision={revision}",
            method="DELETE",
            headers=self.ingress_headers(),
        )
        self.assertEqual(unavailable.code, 503)
        self.assertIsNotNone(self.library.get_asset(asset["id"]))
        self.assertTrue(all(path.is_file() for path in paths))

        self.set_usage_counts({
            asset["id"]: {
                "usage_count": 1,
                "used_in_adventures": ["winter-manor-case"],
            },
        })
        in_use = self.request(
            f"/api/assets/{asset['id']}?revision={revision}",
            method="DELETE",
            headers=self.ingress_headers(),
        )
        self.assertEqual(in_use.code, 409)
        blocked = json.loads(in_use.read())
        self.assertIn("winter-manor-case", blocked["error"])
        self.assertIn("winter-manor-case", blocked["next_action"])
        self.assertIsNotNone(self.library.get_asset(asset["id"]))

        self.set_usage_counts({})
        deleted = self.request(
            f"/api/assets/{asset['id']}?revision={revision}",
            method="DELETE",
            headers=self.ingress_headers(),
        )
        self.assertEqual(deleted.code, 200)
        result = json.loads(deleted.read())
        self.assertTrue(result["deleted"])
        self.assertEqual(result["asset_id"], asset["id"])
        self.assertLess(
            result["storage_usage"]["permanent_bytes"],
            permanent_bytes_before,
        )
        self.assertIsNone(self.library.get_asset(asset["id"]))
        self.assertTrue(all(not path.exists() for path in paths))

    def test_bulk_delete_keeps_enabled_used_and_builtin_recordings(self):
        unused = make_asset(
            self.library,
            "custom.sfx.bulk_unused",
            enabled=False,
        )
        needs_review = make_asset(
            self.library,
            "custom.sfx.bulk_review",
            enabled=False,
        )
        catalog = self.library._catalog()
        stored_review = next(
            item
            for item in catalog["assets"]
            if item["id"] == needs_review["id"]
        )
        stored_review["technical_metadata"]["approval_status"] = "needs_review"
        stored_review["revisions"][-1]["technical_metadata"] = dict(
            stored_review["technical_metadata"]
        )
        self.library._write_catalog(catalog)
        used = make_asset(
            self.library,
            "custom.sfx.bulk_used",
            enabled=False,
        )
        enabled = make_asset(self.library, "custom.sfx.bulk_enabled")
        core_variant = next(
            item
            for item in audio_library.OFFLINE_FOLEY_VARIANTS
            if item["id"].startswith("core_foley.")
        )
        core = make_asset(
            self.library,
            core_variant["id"],
            category="sfx",
            enabled=False,
        )
        self.set_usage_counts({
            used["id"]: {
                "usage_count": 1,
                "used_in_adventures": ["manor-evening"],
            },
        })

        eligibility = self.request(
            "/api/audio-library/recordings/unused-disabled",
            headers=self.ingress_headers(),
        )
        self.assertEqual(eligibility.code, 200)
        eligibility_result = json.loads(eligibility.read())
        self.assertEqual(eligibility_result["eligible_count"], 2)
        self.assertEqual(
            {
                (item["asset_id"], item["status"])
                for item in eligibility_result["eligible_recordings"]
            },
            {
                (unused["id"], "disabled"),
                (needs_review["id"], "needs_review"),
            },
        )

        stale_confirmation = self.request(
            "/api/audio-library/recordings/unused-disabled?expected_count=3",
            method="DELETE",
            headers=self.ingress_headers(),
        )
        self.assertEqual(stale_confirmation.code, 409)
        self.assertIsNotNone(self.library.get_asset(unused["id"]))
        self.assertIsNotNone(self.library.get_asset(needs_review["id"]))

        response = self.request(
            "/api/audio-library/recordings/unused-disabled?expected_count=2",
            method="DELETE",
            headers=self.ingress_headers(),
            timeout=15,
        )
        self.assertEqual(response.code, 200)
        result = json.loads(response.read())
        self.assertEqual(result["deleted_count"], 2)
        self.assertEqual(
            {item["asset_id"] for item in result["deleted_recordings"]},
            {unused["id"], needs_review["id"]},
        )
        self.assertEqual(result["skipped_count"], 2)
        self.assertEqual(result["failed_count"], 0)
        self.assertIn("storage_usage", result)
        self.assertIsNone(self.library.get_asset(unused["id"]))
        self.assertIsNone(self.library.get_asset(needs_review["id"]))
        self.assertIsNotNone(self.library.get_asset(used["id"]))
        self.assertIsNotNone(self.library.get_asset(enabled["id"]))
        self.assertIsNotNone(self.library.get_asset(core["id"]))
        self.assertTrue(
            any(
                item["asset_id"] == core["id"]
                for item in result["skipped_recordings"]
            )
        )

    def test_approval_requires_valid_telephone_quality(self):
        def needs_owner_review(asset_id, updates):
            asset = make_asset(self.library, asset_id, enabled=False)
            catalog = self.library._catalog()
            stored = next(
                item for item in catalog["assets"] if item["id"] == asset["id"]
            )
            stored["enabled"] = False
            stored["technical_metadata"]["approval_status"] = "needs_review"
            stored["technical_metadata"].update(updates)
            stored["revisions"][-1]["technical_metadata"] = dict(
                stored["technical_metadata"]
            )
            self.library._write_catalog(catalog)
            return asset

        reviewable = needs_owner_review(
            "custom.sfx.reviewable",
            {"quality": {"status": "high_level_review"}},
        )
        approved = self.request(
            f"/api/assets/{reviewable['id']}/approve",
            method="POST",
            headers=self.ingress_headers({"If-Match": '"1"'}),
        )
        self.assertEqual(approved.code, 200)
        result = json.loads(approved.read())
        self.assertTrue(result["enabled"])
        self.assertEqual(
            result["technical_metadata"]["quality"]["status"],
            "high_level_review",
        )
        self.assertEqual(
            result["technical_metadata"]["approval_status"],
            "approved",
        )

        other_soft_review = needs_owner_review(
            "custom.sfx.other_soft_review",
            {"quality": {"status": "background_noise_review"}},
        )
        other_approved = self.request(
            f"/api/assets/{other_soft_review['id']}/approve",
            method="POST",
            headers=self.ingress_headers({"If-Match": '"1"'}),
        )
        self.assertEqual(other_approved.code, 200)
        other_result = json.loads(other_approved.read())
        self.assertTrue(other_result["enabled"])
        self.assertEqual(
            other_result["technical_metadata"]["approval_status"],
            "approved",
        )

        failed_assets = (
            (
                "custom.sfx.failed_validation",
                {"validation_status": "failed"},
            ),
            (
                "custom.sfx.failed_conversion",
                {"telephone_conversion_status": "failed"},
            ),
            (
                "custom.sfx.silent",
                {"quality": {"status": "silent_or_near_silent"}},
            ),
            (
                "custom.sfx.clipping",
                {"quality": {"status": "clipping"}},
            ),
        )
        for asset_id, updates in failed_assets:
            with self.subTest(asset_id=asset_id):
                failed = needs_owner_review(asset_id, updates)
                rejected = self.request(
                    f"/api/assets/{failed['id']}/approve",
                    method="POST",
                    headers=self.ingress_headers({"If-Match": '"1"'}),
                )
                self.assertEqual(rejected.code, 409)
                current = self.library.get_asset(failed["id"])
                self.assertFalse(current["enabled"])
                self.assertEqual(
                    current["technical_metadata"]["approval_status"],
                    "needs_review",
                )
                self.assertEqual(
                    current["technical_metadata"]["quality"]["status"],
                    updates.get("quality", {}).get("status", "valid"),
                )

    def test_create_server_uses_real_prepared_store_for_deletion_routes(self):
        root = Path(self.temporary_directory.name) / "real-server"
        library = AudioLibrary(
            root / "audio_library",
            seed=False,
            low_space_min_bytes=0,
        )
        single = make_asset(library, "custom.sfx.real_server_single", enabled=False)
        bulk = make_asset(library, "custom.sfx.real_server_bulk", enabled=False)
        ingress = "/api/hassio_ingress/ABCDEFGHIJKLMNOPQRSTUVWX/"
        headers = {"X-Ingress-Path": ingress}

        with patch.object(engine, "BASE_DIR", str(root)):
            server = create_server(
                ("127.0.0.1", 0),
                library,
                engine,
                {"audio_library_management_enabled": True},
                trusted_proxy_ip="127.0.0.1",
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{server.server_port}{ingress}"

            def request(path, method="GET"):
                request = urllib.request.Request(
                    base_url + path,
                    headers=headers,
                    method=method,
                )
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return BufferedResponse(response.status, response.read())
                except urllib.error.HTTPError as error:
                    try:
                        return BufferedResponse(error.code, error.read())
                    finally:
                        error.close()

            try:
                self.assertIsInstance(
                    server.batch_producer.store,
                    prepared_adventures.PreparedAdventureStore,
                )
                self.assertIsNotNone(server.mobile_application)
                self.assertIsInstance(
                    server.mobile_application._store(),
                    prepared_adventures.PreparedAdventureStore,
                )
                eligibility = request(
                    "api/audio-library/recordings/unused-disabled"
                )
                self.assertEqual(eligibility.code, 200)
                self.assertEqual(
                    json.loads(eligibility.read())["eligible_count"],
                    2,
                )

                single_result = request(
                    f"api/assets/{single['id']}?revision={single['revision']}",
                    method="DELETE",
                )
                self.assertEqual(single_result.code, 200)
                self.assertTrue(json.loads(single_result.read())["deleted"])

                bulk_result = request(
                    "api/audio-library/recordings/unused-disabled?expected_count=1",
                    method="DELETE",
                )
                self.assertEqual(bulk_result.code, 200)
                self.assertEqual(json.loads(bulk_result.read())["deleted_count"], 1)
                self.assertIsNone(library.get_asset(single["id"]))
                self.assertIsNone(library.get_asset(bulk["id"]))
            finally:
                server.shutdown()
                thread.join(timeout=3)
                server.server_close()

    def test_recording_status_filters_match_the_visible_status_pill(self):
        disabled = make_asset(
            self.library,
            "custom.sfx.status_disabled",
            enabled=False,
        )
        needs_review = make_asset(
            self.library,
            "custom.sfx.status_review",
            enabled=False,
        )
        catalog = self.library._catalog()
        stored = next(
            item
            for item in catalog["assets"]
            if item["id"] == needs_review["id"]
        )
        stored["technical_metadata"]["approval_status"] = "needs_review"
        stored["revisions"][-1]["technical_metadata"] = dict(
            stored["technical_metadata"]
        )
        self.library._write_catalog(catalog)

        disabled_response = self.request(
            "/api/assets?status=disabled",
            headers=self.ingress_headers(),
        )
        review_response = self.request(
            "/api/assets?status=needs_review",
            headers=self.ingress_headers(),
        )
        self.assertEqual(disabled_response.code, 200)
        self.assertEqual(review_response.code, 200)
        self.assertEqual(
            [item["id"] for item in json.loads(disabled_response.read())],
            [disabled["id"]],
        )
        self.assertEqual(
            [item["id"] for item in json.loads(review_response.read())],
            [needs_review["id"]],
        )


if __name__ == "__main__":
    unittest.main()
