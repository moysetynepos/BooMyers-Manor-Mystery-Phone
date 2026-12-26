import io
import math
import struct
import unittest
import wave

from mystery_phone.audio_mixer import (
    AudioMixError,
    EssentialSFXError,
    MASTER_SAMPLE_RATE,
    SFX_ANCHORS,
    mix_authored_script,
)


def _wav(seconds=0.1, *, rate=MASTER_SAMPLE_RATE, frequency=440, amplitude=1200):
    frames = round(seconds * rate)
    samples = (
        int(amplitude * math.sin(2 * math.pi * frequency * index / rate))
        for index in range(frames)
    )
    content = struct.pack(f"<{frames}h", *samples)
    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(content)
    return stream.getvalue()


def _silence_wav(seconds):
    frames = round(seconds * MASTER_SAMPLE_RATE)
    stream = io.BytesIO()
    with wave.open(stream, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(MASTER_SAMPLE_RATE)
        target.writeframes(b"\0" * (frames * 2))
    return stream.getvalue()


def _read_samples(content):
    with wave.open(io.BytesIO(content), "rb") as rendered:
        frames = rendered.readframes(rendered.getnframes())
    return struct.unpack(f"<{len(frames) // 2}h", frames)


def _rms(samples):
    return math.sqrt(sum(sample * sample for sample in samples) / max(1, len(samples)))


class AuthoredScriptMixerTests(unittest.TestCase):
    def test_two_speaker_scene_and_looped_underscore_cover_six_minutes(self):
        diagnostics = {}
        output = mix_authored_script(
            [
                {"audio": _silence_wav(178.95), "speaker_id": "mara"},
                {"audio": _silence_wav(178.95), "speaker_id": "operator"},
            ],
            music_cues=[{
                "audio": _wav(0.2),
                "anchor_id": "underscore",
                "duration_seconds": 360,
                "speech_overlap_behavior": "duck_under_dialogue",
            }],
            diagnostics=diagnostics,
        )
        with wave.open(io.BytesIO(output), "rb") as rendered:
            self.assertEqual(rendered.getnframes(), 360 * MASTER_SAMPLE_RATE)
        underscore = next(
            cue for cue in diagnostics["cues"] if cue["kind"] == "music"
        )
        self.assertTrue(underscore["looped"], underscore)
        self.assertEqual(underscore["fade_in_seconds"], 0.15)
        self.assertEqual(underscore["fade_out_seconds"], 1.8)
        self.assertEqual(underscore["crossfade_ms"], 400)

    def test_default_and_configured_turn_pauses_keep_speaker_directions(self):
        diagnostics = {}
        output = mix_authored_script(
            [
                {
                    "audio": _wav(),
                    "speaker_id": "operator",
                    "role": "operator",
                    "voice_id": "Kore",
                    "performance_direction": "Calm and measured.",
                },
                {
                    "audio": _wav(),
                    "speaker_id": "mara",
                    "role": "character",
                    "voice_id": "Aoede",
                    "performance_direction": "Quietly concerned.",
                },
            ],
            diagnostics=diagnostics,
        )
        with wave.open(io.BytesIO(output), "rb") as rendered:
            self.assertEqual(rendered.getframerate(), 24000)
            self.assertEqual(rendered.getnchannels(), 1)
            self.assertEqual(rendered.getsampwidth(), 2)
            self.assertAlmostEqual(rendered.getnframes() / 24000, 1.15, places=3)
        self.assertEqual(diagnostics["turn_gap_ms"], 300)
        self.assertEqual(
            [speaker["voice_id"] for speaker in diagnostics["speakers"]],
            ["Kore", "Aoede"],
        )
        self.assertEqual(diagnostics["master_filtering"], "none")
        configured = mix_authored_script(
            [{"audio": _wav()}, {"audio": _wav()}],
            turn_pause_ms=475,
            diagnostics=diagnostics,
        )
        with wave.open(io.BytesIO(configured), "rb") as rendered:
            self.assertAlmostEqual(rendered.getnframes() / 24000, 1.325, places=3)
        self.assertEqual(diagnostics["turn_gap_ms"], 475)

    def test_expressive_whisper_bark_and_shrill_mix_keeps_levels_and_peak_safe(self):
        seconds = 0.35
        turns = [
            {
                "audio": _wav(seconds, amplitude=200),
                "speaker_id": "mara",
                "role": "character",
                "voice_id": "Achernar",
                "performance_direction": "A near-whisper.",
            },
            {
                "audio": _wav(seconds, frequency=350, amplitude=32000),
                "speaker_id": "mara",
                "role": "character",
                "voice_id": "Achernar",
                "performance_direction": "A forceful bark.",
            },
            {
                "audio": _wav(seconds, frequency=2800, amplitude=12000),
                "speaker_id": "mara",
                "role": "character",
                "voice_id": "Achernar",
                "performance_direction": "A shrill comic delivery.",
            },
        ]

        output = mix_authored_script(turns, turn_gap_ms=0)

        frames_per_turn = round(seconds * MASTER_SAMPLE_RATE)
        samples = _read_samples(output)
        whisper_rms = _rms(samples[:frames_per_turn])
        bark_rms = _rms(samples[frames_per_turn:2 * frames_per_turn])
        shrill_rms = _rms(samples[2 * frames_per_turn:3 * frames_per_turn])
        self.assertGreater(whisper_rms, 16)
        self.assertGreater(bark_rms, shrill_rms)
        self.assertGreater(shrill_rms, whisper_rms)
        self.assertLess(max(abs(sample) for sample in samples), 32767)

    def test_ambience_loops_with_equal_power_crossfade_and_is_ducked(self):
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": _wav(0.4)}],
            ambience={"audio": _wav(0.2, frequency=220), "essential": True},
            diagnostics=diagnostics,
        )
        with wave.open(io.BytesIO(output), "rb") as rendered:
            self.assertEqual(rendered.getnframes(), round(1.05 * MASTER_SAMPLE_RATE))
        self.assertEqual(diagnostics["ambience_crossfade_ms"], 150)
        self.assertEqual(
            diagnostics["cues"][0]["status"],
            "mixed_with_equal_power_loop",
        )
        self.assertEqual(diagnostics["cues"][0]["mode"], "under_dialogue")
        self.assertEqual(diagnostics["cues"][0]["attack_ms"], 80)
        self.assertEqual(diagnostics["cues"][0]["release_ms"], 250)

    def test_under_dialogue_ambience_uses_attack_duck_and_release_envelopes(self):
        output = mix_authored_script(
            [{"audio": _wav(0.4, amplitude=100)}],
            ambience={
                "audio": _wav(0.2, frequency=220, amplitude=14000),
                "essential": True,
            },
            ambience_gain_db=0.0,
            ambience_duck_db=-16,
        )
        samples = _read_samples(output)
        early = _rms(samples[480:1200])
        held = _rms(samples[4800:7200])
        self.assertGreater(early, held * 1.5)

        output = mix_authored_script(
            [
                {"audio": _wav(0.1, amplitude=100)},
                {"audio": _wav(0.1, amplitude=100)},
            ],
            turn_gap_ms=800,
            ambience={
                "audio": _wav(0.2, frequency=220, amplitude=14000),
                "essential": True,
            },
            ambience_gain_db=0.0,
        )
        samples = _read_samples(output)
        before_release = _rms(samples[2640:2880])
        after_release = _rms(samples[7200:7440])
        self.assertGreater(after_release, before_release)

    def test_between_dialogue_ambience_only_uses_long_gaps_with_fades(self):
        diagnostics = {}
        output = mix_authored_script(
            [
                {"audio": _wav(0.1, amplitude=0)},
                {"audio": _wav(0.1, amplitude=0)},
            ],
            turn_gap_ms=800,
            ambience={
                "audio": _wav(0.2, frequency=220, amplitude=12000),
                "essential": True,
            },
            ambience_mode="between_dialogue_only",
            diagnostics=diagnostics,
        )
        samples = _read_samples(output)
        self.assertEqual(diagnostics["cues"][0]["active_gaps"], 1)
        self.assertEqual(diagnostics["cues"][0]["fade_ms"], 200)
        self.assertEqual(_rms(samples[:2400]), 0)
        self.assertLess(_rms(samples[2400:2880]), _rms(samples[12000:14400]))
        self.assertLess(_rms(samples[19200:19680]), _rms(samples[12000:14400]))

        short = {}
        mix_authored_script(
            [{"audio": _wav()}, {"audio": _wav()}],
            ambience={"audio": _wav(0.2), "essential": True},
            ambience_mode="between_dialogue_only",
            diagnostics=short,
        )
        self.assertEqual(short["cues"][0]["active_gaps"], 0)

    def test_all_seven_sfx_anchors_and_essential_fail_closed_validation(self):
        diagnostics = {}
        mix_authored_script(
            [{"audio": _wav(0.2)}],
            sound_effects=[
                {
                    "anchor_id": anchor,
                    "essential": True,
                    "audio": _wav(0.05, frequency=330 + index * 40),
                }
                for index, anchor in enumerate(SFX_ANCHORS)
            ],
            diagnostics=diagnostics,
        )
        self.assertEqual(
            [cue["anchor"] for cue in diagnostics["cues"]],
            list(SFX_ANCHORS),
        )
        self.assertTrue(all(cue["status"] == "mixed" for cue in diagnostics["cues"]))

        turn = [{"audio": _wav()}, {"audio": _wav()}]
        invalid_cues = [
            {"audio": None},
            {"audio": b"not a wav"},
            {"audio": _wav(amplitude=0)},
            {"audio": _wav(), "countable_groups": [1, 2], "expected_count": 4},
        ]
        for cue in invalid_cues:
            with self.subTest(cue=cue):
                with self.assertRaises(EssentialSFXError):
                    mix_authored_script(
                        turn,
                        sound_effects=[{
                            "anchor_id": "scene_opening",
                            "essential": True,
                            **cue,
                        }],
                    )

        diagnostics = {}
        mix_authored_script(
            turn,
            sound_effects=[{
                "anchor_id": "scene_opening",
                "essential": False,
                "audio": b"not a wav",
            }],
            diagnostics=diagnostics,
        )
        self.assertEqual(diagnostics["cues"][0]["status"], "optional_corrupt")
        diagnostics = {}
        mix_authored_script(
            turn,
            sound_effects=[{
                "anchor_id": "scene_opening",
                "essential": False,
                "audio": _wav(amplitude=0),
            }],
            diagnostics=diagnostics,
        )
        self.assertEqual(diagnostics["cues"][0]["status"], "optional_silent")

    def test_sfx_countable_groups_match_validated_event_groups_not_only_sum(self):
        turn = [{"audio": _wav()}, {"audio": _wav()}]
        matched = {}
        mix_authored_script(
            turn,
            sound_effects=[{
                "anchor_id": "between_segments",
                "essential": True,
                "audio": _wav(0.05, frequency=550),
                "countable_groups": [1, 2],
                "expected_count": 3,
                "expected_event_groups": [1, 2],
            }],
            turn_gap_ms=300,
            diagnostics=matched,
        )
        self.assertEqual(matched["cues"][0]["status"], "mixed")

        with self.assertRaises(EssentialSFXError):
            mix_authored_script(
                turn,
                sound_effects=[{
                    "anchor_id": "between_segments",
                    "essential": True,
                    "audio": _wav(0.05, frequency=550),
                    "countable_groups": [1, 2],
                    "expected_count": 3,
                    "expected_event_groups": [2, 1],
                }],
                turn_gap_ms=300,
            )

    def test_optional_missing_sfx_warns(self):
        diagnostics = {}
        mix_authored_script(
            [{"audio": _wav()}],
            sound_effects=[{
                "anchor_id": "scene_opening",
                "essential": False,
                "audio": None,
            }],
            diagnostics=diagnostics,
        )
        self.assertEqual(diagnostics["cues"][0]["status"], "optional_missing")

    def test_selective_music_under_dialogue_is_skipped(self):
        diagnostics = {}
        mix_authored_script(
            [{"audio": _wav(0.4)}],
            music_cues=[{
                "audio": _wav(0.1, frequency=330),
                "anchor_id": "music-1",
                "start_seconds": 0.05,
                "duration_seconds": 0.1,
                "speech_overlap_behavior": "between_dialogue_only",
            }],
            diagnostics=diagnostics,
        )
        self.assertEqual(
            diagnostics["cues"][0]["status"],
            "optional_music_skipped_under_dialogue",
        )

    def test_multiple_timed_sfx_use_safe_dialogue_gaps_at_audible_gain(self):
        diagnostics = {}
        output = mix_authored_script(
            [
                {"audio": _wav(0.1, amplitude=6000)},
                {"audio": _wav(0.1, amplitude=6000)},
                {"audio": _wav(0.1, amplitude=6000)},
            ],
            turn_gap_ms=600,
            sound_effects=[
                {
                    "audio": _wav(0.05, frequency=880, amplitude=6000),
                    "asset_id": f"test.sfx.cue_{index}",
                    "revision": 1,
                    "anchor_id": "between_segments",
                    "start_seconds": start,
                    "speech_overlap_behavior": "between_dialogue_only",
                }
                for index, start in enumerate((0.0, 0.0, 0.75), start=1)
            ],
            diagnostics=diagnostics,
        )
        cues = diagnostics["cues"]
        self.assertEqual([cue["status"] for cue in cues], ["mixed"] * 3)
        self.assertEqual([cue["gain_db"] for cue in cues], [-10.0] * 3)
        self.assertEqual(
            [cue["start_seconds"] for cue in cues],
            [0.1, 0.15, 0.8],
        )
        self.assertTrue(all(
            cues[index]["start_seconds"] + cues[index]["duration_seconds"]
            <= cues[index + 1]["start_seconds"] + 1e-6
            for index in range(len(cues) - 1)
        ))
        samples = _read_samples(output)
        speech_rms = _rms(samples[:round(0.1 * MASTER_SAMPLE_RATE)])
        effect_start = round(0.12 * MASTER_SAMPLE_RATE)
        effect_end = round(0.14 * MASTER_SAMPLE_RATE)
        effect_rms = _rms(samples[effect_start:effect_end])
        self.assertGreater(effect_rms / speech_rms, 0.25)
        self.assertLess(effect_rms / speech_rms, 0.38)

    def test_essential_mid_scene_sfx_fails_when_no_full_safe_gap_exists(self):
        with self.assertRaises(EssentialSFXError):
            mix_authored_script(
                [{"audio": _wav(0.1)}],
                sound_effects=[{
                    "audio": _wav(0.15, frequency=880),
                    "anchor_id": "between_segments",
                    "essential": True,
                    "start_seconds": 0,
                    "speech_overlap_behavior": "never_overlap_dialogue",
                }],
            )

    def test_inline_sfx_inserts_audible_beat_and_under_next_turn_is_ducked(self):
        diagnostics = {}
        inserted = mix_authored_script(
            [
                {"audio": _wav(0.1, amplitude=500)},
                {
                    "type": "sfx",
                    "asset_id": "core_foley.sfx.heavy_oak_door_slam",
                    "revision": 1,
                    "audio": _wav(0.05, frequency=880, amplitude=12000),
                    "overlap_mode": "insert_beat",
                    "pause_before_ms": 20,
                    "pause_after_ms": 30,
                    "essential": True,
                },
                {"audio": _wav(0.1, amplitude=500)},
            ],
            diagnostics=diagnostics,
        )
        with wave.open(io.BytesIO(inserted), "rb") as rendered:
            self.assertAlmostEqual(rendered.getnframes() / MASTER_SAMPLE_RATE, 0.95, places=3)
        beat = next(cue for cue in diagnostics["cues"] if cue.get("type") == "sfx")
        self.assertEqual(beat["status"], "inserted_beat")
        self.assertAlmostEqual(beat["start_seconds"], 0.12, places=3)
        self.assertAlmostEqual(beat["duration_seconds"], 0.05, places=3)

        diagnostics = {}
        under = mix_authored_script(
            [
                {"audio": _wav(0.1, amplitude=500)},
                {
                    "type": "sfx",
                    "asset_id": "core_foley.sfx.heavy_oak_door_slam",
                    "revision": 1,
                    "audio": _wav(0.05, frequency=880, amplitude=12000),
                    "overlap_mode": "under_next_turn",
                    "essential": True,
                },
                {"audio": _wav(0.1, amplitude=500)},
            ],
            turn_gap_ms=0,
            diagnostics=diagnostics,
        )
        cue = next(
            item for item in diagnostics["cues"]
            if item.get("overlap_mode") == "under_next_turn"
        )
        self.assertEqual(cue["status"], "mixed")
        self.assertEqual(cue["duck_db_under_speech"], -8.0)
        self.assertEqual(cue["effective_gain_db_under_speech"], -18.0)
        self.assertEqual(cue["start_seconds"], 0.1)
        self.assertGreater(_rms(_read_samples(under)), 0)

    def test_underscore_loops_to_scene_length_with_smooth_music_fades(self):
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": _wav(1.0, amplitude=0)}],
            music_cues=[{
                "audio": _wav(0.2, frequency=880, amplitude=12000),
                "asset_id": "test.music.short_underscore",
                "revision": 1,
                "anchor_id": "underscore",
                "duration_seconds": 1.0,
                "loop": True,
                "cover_scene": True,
                "crossfade_ms": 100,
                "fade_in_seconds": 0.15,
                "fade_out_seconds": 0.2,
                "gain_db": 0.0,
                "duck_db": 0.0,
                "speech_overlap_behavior": "duck_under_dialogue",
            }],
            diagnostics=diagnostics,
        )
        samples = _read_samples(output)
        cue = diagnostics["cues"][0]
        self.assertTrue(cue["looped"])
        self.assertEqual(cue["crossfade_ms"], 100)
        self.assertEqual(cue["fade_in_seconds"], 0.15)
        self.assertEqual(cue["fade_out_seconds"], 1.8)
        self.assertAlmostEqual(cue["duration_seconds"], 2.8, places=3)
        self.assertLess(_rms(samples[:240]), _rms(samples[4800:5280]))
        self.assertLess(_rms(samples[-240:]), _rms(samples[18000:18480]))

    def test_underscore_music_ducks_to_minus_18_db_and_swells_in_pauses(self):
        turns = [
            {"audio": _wav(0.3, amplitude=6000)},
            {"audio": _wav(0.3, amplitude=6000)},
        ]
        speech_only = _read_samples(mix_authored_script(turns, turn_gap_ms=600))
        diagnostics = {}
        mixed = _read_samples(mix_authored_script(
            turns,
            turn_gap_ms=600,
            music_cues=[{
                "audio": _wav(1.2, frequency=880, amplitude=6000),
                "asset_id": "test.music.underscore",
                "revision": 1,
                "anchor_id": "underscore",
                "start_seconds": 0,
                "duration_seconds": 1.2,
                "speech_overlap_behavior": "duck_under_dialogue",
            }],
            diagnostics=diagnostics,
        ))
        cue = diagnostics["cues"][0]
        self.assertEqual(cue["gain_db"], -14.0)
        self.assertEqual(cue["duck_db_under_speech"], -4.0)
        self.assertEqual(cue["effective_gain_db_under_speech"], -18.0)
        music_contribution = [
            mixed[index] - speech_only[index]
            for index in range(len(speech_only))
        ]
        voice_rms = _rms(speech_only[:round(0.3 * MASTER_SAMPLE_RATE)])
        under_start = round(0.12 * MASTER_SAMPLE_RATE)
        under_end = round(0.25 * MASTER_SAMPLE_RATE)
        pause_start = round(0.65 * MASTER_SAMPLE_RATE)
        pause_end = round(0.8 * MASTER_SAMPLE_RATE)
        under_ratio = _rms(music_contribution[under_start:under_end]) / voice_rms
        pause_ratio = _rms(music_contribution[pause_start:pause_end]) / voice_rms
        self.assertGreater(under_ratio, 0.10)
        self.assertLess(under_ratio, 0.15)
        self.assertGreater(pause_ratio, under_ratio * 1.4)
        self.assertLess(pause_ratio, 0.24)

    def test_opening_and_closing_cues_extend_the_master_timeline(self):
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": _wav(0.1)}],
            sound_effects=[
                {
                    "audio": _wav(0.05, frequency=550),
                    "anchor_id": "scene_opening",
                    "essential": True,
                },
                {
                    "audio": _wav(0.05, frequency=660),
                    "anchor_id": "scene_ending",
                    "essential": True,
                },
            ],
            music_cues=[
                {
                    "audio": _wav(0.2, frequency=330),
                    "anchor_id": "opening_signature",
                    "speech_overlap_behavior": "between_dialogue_only",
                },
                {
                    "audio": _wav(0.3, frequency=440),
                    "anchor_id": "success_closing",
                    "speech_overlap_behavior": "between_dialogue_only",
                },
            ],
            diagnostics=diagnostics,
        )
        with wave.open(io.BytesIO(output), "rb") as rendered:
            self.assertAlmostEqual(rendered.getnframes() / MASTER_SAMPLE_RATE, 1.66, places=3)
        statuses = {
            (cue["kind"], cue["anchor"]): cue
            for cue in diagnostics["cues"]
        }
        self.assertEqual(statuses[("music", "opening_signature")]["start_seconds"], 0)
        self.assertEqual(statuses[("music", "success_closing")]["start_seconds"], 0.54)
        self.assertEqual(statuses[("sound_effect", "scene_opening")]["status"], "mixed")
        self.assertEqual(statuses[("sound_effect", "scene_ending")]["status"], "mixed")
        self.assertAlmostEqual(
            statuses[("sound_effect", "scene_ending")]["start_seconds"],
            0.96,
            places=3,
        )
        self.assertLess(
            statuses[("music", "success_closing")]["start_seconds"]
            + statuses[("music", "success_closing")]["duration_seconds"],
            statuses[("sound_effect", "scene_ending")]["start_seconds"],
        )

    def test_speech_only_event_keeps_final_samples_and_adds_silence_tail(self):
        speech = _wav(0.2, amplitude=6000)
        diagnostics = {}
        output = mix_authored_script([{"audio": speech}], diagnostics=diagnostics)
        source_samples = _read_samples(speech)
        mixed_samples = _read_samples(output)

        self.assertEqual(mixed_samples[:len(source_samples)], source_samples)
        self.assertEqual(set(mixed_samples[len(source_samples):]), {0})
        self.assertAlmostEqual(
            diagnostics["trailing_tail_seconds"], 0.65, places=3
        )
        self.assertEqual(diagnostics["trailing_tail_kind"], "silence")

    def test_looped_timed_sound_effect_stays_bounded_to_scene_or_duration(self):
        speech = _silence_wav(1.0)
        cue_audio = _wav(0.2, frequency=220, amplitude=9000)
        diagnostics = {}

        mix_authored_script(
            [{"audio": speech}],
            sound_effects=[{
                "audio": cue_audio,
                "anchor_id": "between_segments",
                "loop": True,
                "speech_overlap_behavior": "duck_under_dialogue",
            }],
            diagnostics=diagnostics,
        )

        scene_cue = diagnostics["cues"][0]
        self.assertTrue(scene_cue["looped"])
        self.assertAlmostEqual(scene_cue["duration_seconds"], 1.0, places=2)

        diagnostics = {}
        mix_authored_script(
            [{"audio": speech}],
            sound_effects=[{
                "audio": cue_audio,
                "anchor_id": "between_segments",
                "duration_seconds": 0.35,
                "loop": True,
                "speech_overlap_behavior": "duck_under_dialogue",
            }],
            diagnostics=diagnostics,
        )

        duration_cue = diagnostics["cues"][0]
        self.assertTrue(duration_cue["looped"])
        self.assertAlmostEqual(duration_cue["duration_seconds"], 0.35, places=2)

    def test_looped_sound_effect_overlaps_speech_without_lowering_its_level(self):
        speech = _wav(1.0, frequency=440, amplitude=12000)
        cue_audio = _wav(0.2, frequency=220, amplitude=9000)
        speech_only = _read_samples(mix_authored_script([{"audio": speech}]))
        diagnostics = {}
        mixed = _read_samples(mix_authored_script(
            [{"audio": speech}],
            sound_effects=[{
                "audio": cue_audio,
                "anchor_id": "between_segments",
                "loop": True,
                "gain_db": -60,
            }],
            diagnostics=diagnostics,
        ))

        cue = diagnostics["cues"][0]
        self.assertEqual(cue["status"], "mixed")
        self.assertTrue(cue["looped"])
        self.assertEqual(cue["crossfade_ms"], 150)
        self.assertEqual(cue["gain_db"], -60)
        self.assertAlmostEqual(cue["duration_seconds"], 1.0, places=2)
        self.assertGreater(abs(speech_only[14]), 11000)
        self.assertLess(abs(mixed[14] - speech_only[14]), 15)

    def test_underscore_music_fades_only_during_trailing_music_tail(self):
        speech = _wav(0.4, amplitude=6000)
        cue = {
            "audio": _wav(0.2, frequency=220, amplitude=9000),
            "anchor_id": "underscore",
            "duration_seconds": 0.4,
            "loop": True,
            "speech_overlap_behavior": "duck_under_dialogue",
        }
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": speech}],
            music_cues=[cue],
            diagnostics=diagnostics,
        )
        samples = _read_samples(output)
        speech_samples = _read_samples(speech)
        music_only = _read_samples(mix_authored_script(
            [{"audio": _silence_wav(0.4)}],
            music_cues=[cue],
        ))
        tail_start = round(0.4 * MASTER_SAMPLE_RATE)
        tail = samples[tail_start:]

        for index in range(tail_start - 480, tail_start):
            self.assertEqual(
                samples[index] - music_only[index],
                speech_samples[index],
            )
        self.assertAlmostEqual(
            diagnostics["trailing_tail_seconds"], 1.8, places=3
        )
        self.assertEqual(diagnostics["trailing_tail_kind"], "music_fade_out")
        self.assertGreater(_rms(tail[:round(0.1 * MASTER_SAMPLE_RATE)]), 0)
        self.assertGreater(
            _rms(tail[:round(0.1 * MASTER_SAMPLE_RATE)]),
            _rms(tail[-round(0.1 * MASTER_SAMPLE_RATE):]),
        )
        self.assertEqual(tail[-1], 0)

    def test_sequential_underscores_keep_their_own_durations(self):
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": _silence_wav(1.0)}],
            music_cues=[
                {
                    "audio": _wav(0.3, frequency=220, amplitude=9000),
                    "anchor_id": "underscore",
                    "duration_seconds": 0.3,
                    "start_seconds": 0,
                    "loop": False,
                    "fade_in_seconds": 0,
                    "fade_out_seconds": 0,
                    "speech_overlap_behavior": "duck_under_dialogue",
                },
                {
                    "audio": _wav(0.7, frequency=440, amplitude=9000),
                    "anchor_id": "underscore",
                    "duration_seconds": 0.7,
                    "start_seconds": 0.3,
                    "loop": False,
                    "fade_in_seconds": 0,
                    "fade_out_seconds": 0,
                    "speech_overlap_behavior": "duck_under_dialogue",
                },
            ],
            diagnostics=diagnostics,
        )
        cues = diagnostics["cues"]
        first, second = cues
        self.assertAlmostEqual(first["duration_seconds"], 0.3, places=3)
        self.assertFalse(first["looped"])
        self.assertAlmostEqual(second["start_seconds"], 0.3, places=3)
        self.assertAlmostEqual(second["duration_seconds"], 2.5, places=3)
        self.assertEqual(diagnostics["trailing_tail_kind"], "music_fade_out")
        self.assertAlmostEqual(diagnostics["trailing_tail_seconds"], 1.8, places=3)
        self.assertGreater(_rms(_read_samples(output)), 0)

    def test_full_length_non_looping_underscore_gets_music_fade_tail(self):
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": _silence_wav(0.4)}],
            music_cues=[{
                "audio": _wav(0.4, frequency=220, amplitude=9000),
                "anchor_id": "underscore",
                "loop": False,
                "speech_overlap_behavior": "duck_under_dialogue",
            }],
            diagnostics=diagnostics,
        )

        self.assertGreater(_rms(_read_samples(output)), 0)
        self.assertEqual(diagnostics["trailing_tail_kind"], "music_fade_out")
        self.assertAlmostEqual(diagnostics["trailing_tail_seconds"], 1.8, places=3)

    def test_underscore_duration_loops_unless_explicitly_disabled(self):
        speech = _silence_wav(2.0)
        cue_audio = _wav(0.2, frequency=220, amplitude=9000)
        diagnostics = {}
        mix_authored_script(
            [{"audio": speech}],
            music_cues=[{
                "audio": cue_audio,
                "anchor_id": "underscore",
                "duration_seconds": 1.0,
                "speech_overlap_behavior": "duck_under_dialogue",
            }],
            diagnostics=diagnostics,
        )
        self.assertTrue(diagnostics["cues"][0]["looped"])
        self.assertAlmostEqual(diagnostics["cues"][0]["duration_seconds"], 1.0, places=3)

        diagnostics = {}
        mix_authored_script(
            [{"audio": speech}],
            music_cues=[{
                "audio": cue_audio,
                "anchor_id": "underscore",
                "duration_seconds": 1.0,
                "loop": False,
                "speech_overlap_behavior": "duck_under_dialogue",
            }],
            diagnostics=diagnostics,
        )
        self.assertFalse(diagnostics["cues"][0]["looped"])
        self.assertAlmostEqual(diagnostics["cues"][0]["duration_seconds"], 0.2, places=3)

    def test_underscore_stops_before_post_dialogue_closing_music(self):
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": _silence_wav(1.0)}],
            music_cues=[
                {
                    "audio": _wav(0.2, frequency=220, amplitude=9000),
                    "anchor_id": "underscore",
                    "loop": True,
                    "speech_overlap_behavior": "duck_under_dialogue",
                },
                {
                    "audio": _wav(0.3, frequency=440, amplitude=9000),
                    "anchor_id": "success_closing",
                    "speech_overlap_behavior": "between_dialogue_only",
                },
            ],
            diagnostics=diagnostics,
        )
        underscore, closing = diagnostics["cues"]

        self.assertAlmostEqual(underscore["duration_seconds"], 1.0, places=3)
        self.assertAlmostEqual(closing["start_seconds"], 1.12, places=3)
        self.assertLess(
            underscore["start_seconds"] + underscore["duration_seconds"],
            closing["start_seconds"],
        )
        self.assertEqual(diagnostics["trailing_tail_kind"], "silence")
        self.assertAlmostEqual(diagnostics["trailing_tail_seconds"], 0.65, places=3)
        self.assertGreater(_rms(_read_samples(output)), 0)

    def test_disabling_music_uses_the_speech_silence_tail(self):
        speech = _wav(0.2, amplitude=6000)
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": speech}],
            music_cues=[{
                "audio": _wav(0.2, frequency=220, amplitude=9000),
                "anchor_id": "underscore",
                "loop": True,
            }],
            music_enabled=False,
            diagnostics=diagnostics,
        )
        samples = _read_samples(output)
        source_samples = _read_samples(speech)

        self.assertEqual(samples[:len(source_samples)], source_samples)
        self.assertEqual(set(samples[len(source_samples):]), {0})
        self.assertEqual(diagnostics["trailing_tail_kind"], "silence")
        self.assertAlmostEqual(diagnostics["trailing_tail_seconds"], 0.65, places=3)

    def test_ambience_fades_smoothly_through_the_trailing_tail(self):
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": _silence_wav(0.2)}],
            ambience={
                "audio": _wav(0.2, frequency=220, amplitude=9000),
                "essential": True,
            },
            ambience_gain_db=0,
            diagnostics=diagnostics,
        )
        samples = _read_samples(output)
        tail_start = len(samples) - round(
            diagnostics["trailing_tail_seconds"] * MASTER_SAMPLE_RATE
        )
        first_tail = samples[tail_start:tail_start + round(0.05 * MASTER_SAMPLE_RATE)]
        last_tail = samples[-round(0.05 * MASTER_SAMPLE_RATE):]

        self.assertGreater(_rms(first_tail), 0)
        self.assertGreater(_rms(first_tail), _rms(last_tail))
        self.assertEqual(samples[-1], 0)


if __name__ == "__main__":
    unittest.main()
