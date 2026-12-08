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


def _read_samples(content):
    with wave.open(io.BytesIO(content), "rb") as rendered:
        frames = rendered.readframes(rendered.getnframes())
    return struct.unpack(f"<{len(frames) // 2}h", frames)


def _rms(samples):
    return math.sqrt(sum(sample * sample for sample in samples) / max(1, len(samples)))


class AuthoredScriptMixerTests(unittest.TestCase):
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
            self.assertAlmostEqual(rendered.getnframes() / 24000, 0.5, places=3)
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
            self.assertAlmostEqual(rendered.getnframes() / 24000, 0.675, places=3)
        self.assertEqual(diagnostics["turn_gap_ms"], 475)

    def test_ambience_loops_with_equal_power_crossfade_and_is_ducked(self):
        diagnostics = {}
        output = mix_authored_script(
            [{"audio": _wav(0.4)}],
            ambience={"audio": _wav(0.2, frequency=220), "essential": True},
            diagnostics=diagnostics,
        )
        with wave.open(io.BytesIO(output), "rb") as rendered:
            self.assertEqual(rendered.getnframes(), 9600)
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

        turn = [{"audio": _wav()}]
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
        turn = [{"audio": _wav()}]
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
            self.assertAlmostEqual(rendered.getnframes() / MASTER_SAMPLE_RATE, 0.84, places=3)
        statuses = {
            (cue["kind"], cue["anchor"]): cue
            for cue in diagnostics["cues"]
        }
        self.assertEqual(statuses[("music", "opening_signature")]["start_seconds"], 0)
        self.assertEqual(statuses[("music", "success_closing")]["start_seconds"], 0.54)
        self.assertEqual(statuses[("sound_effect", "scene_opening")]["status"], "mixed")
        self.assertEqual(statuses[("sound_effect", "scene_ending")]["status"], "mixed")


if __name__ == "__main__":
    unittest.main()
