import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from mystery_phone import (
    creative_resources,
    history_ledger,
    prepared_adventures,
)


NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
ACTIVE_THEME_ID = next(
    theme_id
    for theme_id, profile in creative_resources.THEME_PROFILES.items()
    if profile.get("selectable") is True
)


def _story(
    adventure_id,
    *,
    revision=1,
    imported_at="2026-11-30T00:00:00+00:00",
    theme_id=ACTIVE_THEME_ID,
    voice_id="Achernar",
    families=(1, 2, 3),
    mechanics=("keypad_word", "listening_recall", "witness_contradiction"),
    codes=("1234", "2345", "3456"),
    story_format="radio correspondence",
    twist="none",
):
    stages = []
    for index, family in enumerate(families, start=1):
        stage = {
            "stage": index,
            "answer": codes[index - 1] if index <= len(codes) else "6789",
            "puzzle_family": family,
            "puzzle_style": (
                "sound_or_earlier_detail" if family == 2 else "legacy clue"
            ),
        }
        if index <= len(mechanics) and mechanics[index - 1]:
            stage["puzzle_mechanic_id"] = mechanics[index - 1]
        stages.append(stage)
    return {
        "adventure_id": adventure_id,
        "revision": revision,
        "event_kind": "ordinary",
        "metadata": {
            "title": f"Title {adventure_id}",
            "theme_id": theme_id,
            "difficulty": 2,
            "story_dna": {
                "story_format": story_format,
                "antagonists": [{"archetype": "false ally", "delivery": "by post"}],
                "opening_hook": "A message arrives at dusk.",
                "tone": "measured suspense",
                "victory_flavour": "a careful reunion",
                "failure_flavour": "a quiet retreat",
                "twist": twist,
            },
        },
        "characters": [
            {
                "id": "operator",
                "name": "The Operator",
                "role": "operator",
                "voice_id": "Kore",
            },
            {
                "id": "caller",
                "name": "Mara Vale",
                "role": "character",
                "voice_id": voice_id,
                "voice_effect": "radio",
            },
        ],
        "case": {
            "character_voice_directions": [
                {"speaker": "Mara Vale", "voice_effect": "intercom"}
            ],
            "stages": stages,
        },
    }


class HistoryLedgerHelperTests(unittest.TestCase):
    def test_completion_rollup_counts_repeat_completions_and_legacy_played_entry(self):
        summary = history_ledger.history_summary([
            {
                "adventure_id": "repeat-completions",
                "revision": 1,
                "completed_count": 3,
                "played_at": "2026-11-30T00:00:00+00:00",
                "puzzle_families": [],
            },
            {
                "adventure_id": "legacy-completion",
                "revision": 1,
                "played_at": "2026-11-29T00:00:00+00:00",
                "puzzle_families": [],
            },
        ])

        self.assertEqual(summary["story_scale"]["total_completions"], 4)

    def test_brief_uses_positive_least_used_puzzle_family_rollup(self):
        entry = history_ledger.entry_from_adventure(
            _story("least-used-family", families=(1,)),
            "2026-11-30T00:00:00+00:00",
        )
        summary = history_ledger.history_summary([entry])
        expected = ", ".join(
            str(family)
            for family in summary["puzzle_coverage"]["least_used_families"]
        )

        brief = history_ledger.build_showrunner_brief(
            [entry],
            theme_profiles=creative_resources.THEME_PROFILES,
            now=NOW,
        )

        self.assertIn(f"- Least-used puzzle families: {expected}", brief)
        self.assertEqual(expected, "1")

    def test_saved_feedback_is_persisted_redacted_and_in_showrunner_brief(self):
        entry = history_ledger.entry_from_adventure(
            _story("rated-story"),
            "2026-11-30T00:00:00+00:00",
        )
        with tempfile.TemporaryDirectory() as directory:
            store = prepared_adventures.PreparedAdventureStore(directory)
            store._write_history_ledger({
                "version": 1,
                "entries": {entry["adventure_id"]: entry},
                "dismissed_entries": [],
            })

            saved = store.save_history_feedback(
                "rated-story",
                1,
                5,
                "  Loved the clue 1234!  ",
            )

            self.assertEqual(saved["rating"], 5)
            self.assertEqual(saved["player_note"], "Loved the clue [answer withheld]!")
            self.assertEqual(
                store.history_ledger()[0]["player_note"],
                "Loved the clue [answer withheld]!",
            )
            preserved = store.save_history_feedback(
                "rated-story",
                1,
                4,
                None,
                preserve_player_note=True,
            )
            self.assertEqual(preserved["rating"], 4)
            self.assertEqual(
                preserved["player_note"],
                "Loved the clue [answer withheld]!",
            )
            brief = store.showrunner_brief()

        self.assertIn("rating=4", brief)
        self.assertIn("Loved the clue [answer withheld]!", brief)
        self.assertNotIn("1234", brief)

    def test_feedback_rejects_unknown_entries_and_invalid_rating_or_note(self):
        entry = history_ledger.entry_from_adventure(
            _story("feedback-validation"),
            "2026-11-30T00:00:00+00:00",
        )
        with tempfile.TemporaryDirectory() as directory:
            store = prepared_adventures.PreparedAdventureStore(directory)
            store._write_history_ledger({
                "version": 1,
                "entries": {entry["adventure_id"]: entry},
                "dismissed_entries": [],
            })

            for rating, note in (
                (True, None),
                (6, None),
                (None, "x" * 241),
                (None, "Unsafe\x01note"),
                (None, "Unsafe\x7fnote"),
            ):
                with self.subTest(rating=rating, note_length=len(note or "")):
                    with self.assertRaises(
                        prepared_adventures.PreparedAdventureError
                    ):
                        store.save_history_feedback(
                            "feedback-validation",
                            1,
                            rating,
                            note,
                        )
            with self.assertRaises(prepared_adventures.PreparedAdventureError):
                store.save_history_feedback("missing-story", 1, 4, None)

            cleared = store.save_history_feedback(
                "feedback-validation",
                1,
                None,
                "   ",
            )
            normalized = store.save_history_feedback(
                "feedback-validation",
                1,
                5,
                "A useful\r\n\t note",
            )

        self.assertIsNone(cleared["rating"])
        self.assertIsNone(cleared["player_note"])
        self.assertEqual(normalized["player_note"], "A useful note")

    def test_history_read_normalizes_legacy_feedback_and_rejects_other_controls(self):
        entry = history_ledger.entry_from_adventure(
            _story("legacy-feedback"),
            "2026-11-30T00:00:00+00:00",
        )
        with tempfile.TemporaryDirectory() as directory:
            store = prepared_adventures.PreparedAdventureStore(directory)
            entry["player_note"] = "A legacy\r\n note\tkept"
            store._write_history_ledger({
                "version": 1,
                "entries": {entry["adventure_id"]: entry},
                "dismissed_entries": [],
            })

            self.assertEqual(
                store.history_ledger()[0]["player_note"],
                "A legacy note kept",
            )

            ledger = store._read_history_ledger()
            ledger["entries"]["legacy-feedback"]["player_note"] = " \r\n\t "
            store._write_history_ledger(ledger)
            self.assertIsNone(store.history_ledger()[0]["player_note"])

            ledger = store._read_history_ledger()
            ledger["entries"]["legacy-feedback"]["player_note"] = "Invalid\x02note"
            store._write_history_ledger(ledger)
            with self.assertRaises(prepared_adventures.PreparedAdventureError) as error:
                store.history_ledger()
        self.assertEqual(error.exception.code, "history_ledger_corrupt")

    def test_feedback_rejects_special_entries_and_corrupt_ledger(self):
        special_story = _story("special-feedback-entry")
        special_story["event_kind"] = "special"
        special_entry = history_ledger.entry_from_adventure(
            special_story,
            "2026-11-30T00:00:00+00:00",
        )
        with tempfile.TemporaryDirectory() as directory:
            store = prepared_adventures.PreparedAdventureStore(directory)
            store._write_history_ledger({
                "version": 1,
                "entries": {special_story["adventure_id"]: special_entry},
                "dismissed_entries": [],
            })

            with self.assertRaises(prepared_adventures.PreparedAdventureError):
                store.save_history_feedback(
                    special_story["adventure_id"],
                    1,
                    4,
                    "A special story note",
                )

            store.history_ledger_path.write_text("{", encoding="utf-8")
            with self.assertRaises(prepared_adventures.PreparedAdventureError):
                store.save_history_feedback(
                    special_story["adventure_id"],
                    1,
                    4,
                    "Corrupt data must remain untouched",
                )
            self.assertEqual(
                store.history_ledger_path.read_text(encoding="utf-8"),
                "{",
            )

    def test_history_metadata_normalizes_null_and_float_for_ledger_round_trip(self):
        story = _story("normalized-history-metadata")
        story["metadata"]["length_category"] = None
        story["metadata"]["estimated_duration_minutes"] = 7.5
        entry = history_ledger.entry_from_adventure(
            story,
            "2026-11-30T00:00:00+00:00",
        )
        with tempfile.TemporaryDirectory() as directory:
            store = prepared_adventures.PreparedAdventureStore(directory)
            store._write_history_ledger({
                "version": 1,
                "entries": {story["adventure_id"]: entry},
                "dismissed_entries": [],
            })

            persisted = store._read_history_ledger()["entries"][
                story["adventure_id"]
            ]

        self.assertEqual(persisted["length_category"], "")
        self.assertEqual(persisted["estimated_duration_minutes"], 8)

    def test_short_character_names_do_not_strip_antagonist_archetypes(self):
        story = _story("short-name-antagonists")
        story["characters"].extend([
            {"id": "ed", "name": "Ed", "role": "character"},
            {"id": "al", "name": "Al", "role": "character"},
        ])
        story["metadata"]["story_dna"]["antagonists"] = [
            {"archetype": "possessed witness", "delivery": "by letter"},
            {"archetype": "false ally", "delivery": "through a recording"},
        ]

        entry = history_ledger.entry_from_adventure(
            story,
            "2026-11-30T00:00:00+00:00",
        )

        self.assertEqual(
            entry["story_dna"]["antagonists"],
            [
                {"archetype": "possessed witness", "delivery": "by letter"},
                {
                    "archetype": "false ally",
                    "delivery": "through a recording",
                },
            ],
        )

    def test_name_matched_direction_and_character_model_have_no_phantom_voice(self):
        story = _story("name-matched-voice-direction")
        lite = "gemini-3.8-flash-lite-tts"
        story["production"] = {
            "tts_model": "gemini-3.8-flash-tts",
            "character_tts_model": lite,
        }
        story["case"]["character_voice_directions"] = [{
            "speaker": "Mara Vale",
            "voice_effect": "intercom",
        }]
        script = {
            "events": {
                "stage:1": [
                    {"speaker_id": "caller", "text": "A name-matched line."},
                ]
            }
        }

        entry = history_ledger.entry_from_adventure(
            story,
            "2026-11-30T00:00:00+00:00",
            audio_script=script,
        )

        self.assertIn(lite, entry["tts_models_used"])
        self.assertEqual(
            entry["voice_cast_profile"],
            [{
                "voice_id": "Achernar",
                "voice_effect": "intercom",
                "tts_model": lite,
            }],
        )
        self.assertEqual(entry["voice_effects_used"], ["intercom"])

    def test_rollups_separate_started_from_completed_and_keep_legacy_code_hashes(self):
        entry = history_ledger.entry_from_adventure(
            _story("started-only-story", families=(1,)),
            "2026-11-30T00:00:00+00:00",
        )
        entry["play_count"] = 1
        entry["completed_count"] = 0
        entry["played_at"] = None
        entry.pop("code_hashes")

        summary = history_ledger.history_summary(
            [entry],
            theme_profiles=creative_resources.THEME_PROFILES,
            now=NOW,
        )

        theme = next(
            item
            for item in summary["theme_coverage"]["themes"]
            if item["theme_id"] == entry["theme_id"]
        )
        self.assertEqual(theme["started_count"], 1)
        self.assertEqual(theme["played_count"], 0)
        self.assertIn(
            entry["theme_id"],
            summary["theme_coverage"]["built_but_not_yet_played"],
        )
        self.assertEqual(
            summary["puzzle_coverage"]["least_used_families"],
            [1],
        )
        self.assertNotIn(
            1,
            summary["puzzle_coverage"]["untouched_families"],
        )
        self.assertEqual(
            summary["puzzle_coverage"]["guarded_unique_code_count"],
            len(entry["codes_used"]),
        )

    def test_extracts_flash_models_and_operator_exclusions_from_all_sources(self):
        story = _story("model-history-story")
        story["characters"][1]["tts_model"] = "gemini-3.8-flash-lite-tts"
        story["case"]["character_voice_directions"] = [{
            "speaker": "Mara Vale",
            "tts_model": "gemini-3.8-flash-tts",
            "voice_effect": "intercom",
        }]
        script = {
            "events": {
                "stage:1": [
                    {
                        "speaker_id": "caller",
                        "tts_model": "gemini-3.8-flash-lite-tts",
                        "voice_effect": "radio",
                        "text": "A first turn.",
                        "multi_speaker_batch": True,
                        "multi_speaker_batch_id": "scene-one",
                    },
                    {
                        "speaker_id": "caller",
                        "text": "The direction model wins.",
                    },
                    {
                        "speaker_id": "operator",
                        "role": "operator",
                        "voice_id": "Kore",
                        "tts_model": "gemini-3.8-flash-lite-tts",
                        "text": "Operator audio is model-tracked, not cast.",
                    },
                ]
            }
        }

        entry = history_ledger.entry_from_adventure(
            story,
            "2026-11-30T00:00:00+00:00",
            audio_script=script,
            production_metadata={"multi_speaker_diagnostics": [{}]},
        )

        self.assertEqual(
            set(entry["tts_models_used"]),
            {"gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"},
        )
        self.assertEqual(entry["tts_model_mix"]["flash_turns"], 1)
        self.assertEqual(entry["tts_model_mix"]["flash_lite_turns"], 2)
        self.assertEqual(entry["tts_model_mix"]["two_speaker_batched_calls"], 1)
        self.assertEqual(entry["speaking_cast_count"], 1)
        self.assertEqual(entry["voices_used"], ["Achernar"])
        self.assertTrue(all(
            row["voice_id"] != "Kore" and "character_name" not in row
            for row in entry["voice_cast_profile"]
        ))

    def test_extracts_voice_and_model_mix_from_production_metadata(self):
        story = _story("production-metadata-history")
        production = {
            "provider_models": {
                "gemini-3.8-flash-tts": "gemini-3.8-flash-tts",
                "gemini-3.8-flash-lite-tts":
                    "gemini-3.8-flash-lite-tts",
            },
            "voice_cast_profile": [
                {
                    "voice_id": "Achird",
                    "voice_effect": "radio",
                    "tts_model": "gemini-3.8-flash-lite-tts",
                },
                {
                    "voice_id": "Kore",
                    "voice_effect": "none",
                    "tts_model": "gemini-3.8-flash-tts",
                },
            ],
            "speaking_cast_count": 2,
            "tts_model_mix": {
                "flash_turns": 5,
                "flash_lite_turns": 3,
                "flash_roles": 1,
                "flash_lite_roles": 1,
                "two_speaker_batched_calls": 2,
            },
            "multi_speaker_diagnostics": [
                {
                    "model": "gemini-3.8-flash-lite-tts",
                    "speakers": [
                        {
                            "speaker_id": "caller",
                            "voice_id": "Achird",
                            "voice_effect": "radio",
                        },
                        {
                            "speaker_id": "witness",
                            "voice_id": "Orus",
                            "voice_effect": "telephone",
                        },
                    ],
                }
            ],
        }

        entry = history_ledger.entry_from_adventure(
            story,
            "2026-11-30T00:00:00+00:00",
            production_metadata=production,
        )

        self.assertEqual(
            set(entry["tts_models_used"]),
            {"gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"},
        )
        self.assertEqual(entry["tts_model_mix"]["flash_turns"], 5)
        self.assertEqual(entry["tts_model_mix"]["flash_lite_turns"], 3)
        self.assertEqual(entry["tts_model_mix"]["two_speaker_batched_calls"], 2)
        self.assertEqual(entry["speaking_cast_count"], 2)
        self.assertEqual(
            {row["voice_id"] for row in entry["voice_cast_profile"]},
            {"Achernar", "Achird", "Orus"},
        )
        self.assertNotIn("Kore", entry["voices_used"])

    def test_rollups_include_complete_rosters_and_guarded_code_counts(self):
        story = _story(
            "rollup-story",
            families=tuple(range(1, 12)),
            mechanics=(
                "keypad_word", "listening_recall", "witness_contradiction",
                "alibi_timeline", "spatial_reasoning", "object_relation_match",
                "number_conversion", "cross_stage_deduction", "theme_special",
                "survival_logic", "folklore_mystery_lore",
            ),
            codes=tuple(f"{index:04d}" for index in range(1, 12)),
        )
        for stage in story["case"]["stages"]:
            stage["puzzle_style"] = history_ledger.PUZZLE_STYLES[
                (stage["stage"] - 1) % len(history_ledger.PUZZLE_STYLES)
            ]
        entry = history_ledger.entry_from_adventure(
            story,
            "2026-11-30T00:00:00+00:00",
            played_at="2026-11-30T00:00:00+00:00",
        )
        entry["play_count"] = 2
        entry["completed_count"] = 1

        summary = history_ledger.history_summary(
            [entry],
            theme_profiles=creative_resources.THEME_PROFILES,
            now=NOW,
        )
        brief = history_ledger.build_showrunner_brief(
            [entry],
            theme_profiles=creative_resources.THEME_PROFILES,
            now=NOW,
        )

        self.assertEqual(len(summary["voice_coverage"]["voices"]), 29)
        self.assertTrue(summary["voice_coverage"]["untouched_voices"])
        self.assertEqual(len(summary["theme_coverage"]["themes"]), 19)
        self.assertTrue(summary["theme_coverage"]["untouched_active_themes"])
        self.assertEqual(len(summary["puzzle_coverage"]["families"]), 11)
        self.assertEqual(len(summary["puzzle_coverage"]["styles"]), 9)
        self.assertEqual(
            summary["puzzle_coverage"]["guarded_unique_code_count"],
            11,
        )
        self.assertNotIn("0001", json.dumps(summary))
        self.assertNotIn("0001", brief)
        self.assertIn("least-used puzzle families", brief.lower())

    def test_extracts_voice_effect_pairings_families_codes_and_redaction(self):
        story = _story(
            "extract-story",
            families=(4, 1, 3, 5),
            mechanics=(
                "listening_recall",
                "keypad_word",
                "witness_contradiction",
                "keypad_word",
            ),
            codes=("0001", "1234", "2345", "3456"),
            twist="An unexpected second message.",
        )
        story["metadata"]["title"] = "Call 1234 at dusk"
        story["metadata"]["story_dna"]["opening_hook"] = "Dial 1234 at dusk."
        story["case"]["stages"][0]["puzzle_style"] = "clock_timetable"
        story["case"]["stages"][3]["puzzle_style"] = "unmapped legacy style"
        audio_script = {
            "events": {
                "stage:1": [
                    {
                        "speaker_id": "caller",
                        "voice_effect": "tannoy",
                        "text": "A short line.",
                    }
                ]
            }
        }

        entry = history_ledger.entry_from_adventure(
            story, "2026-11-30T00:00:00+00:00", audio_script=audio_script
        )

        self.assertEqual(entry["puzzle_families"][:3], [4, 1, 3])
        self.assertEqual(entry["listening_stages"], [1])
        self.assertEqual(entry["keypad_word_stages"], [2, 4])
        self.assertEqual(entry["puzzle_mechanic_ids"], [
            "listening_recall",
            "keypad_word",
            "witness_contradiction",
            "keypad_word",
        ])
        self.assertEqual(entry["codes_used"], ["0001", "1234", "2345", "3456"])
        self.assertEqual(len(entry["puzzle_families"]), 4)
        voice = next(item for item in entry["voices"] if item["voice_id"] == "Achernar")
        self.assertEqual(
            voice["voice_effects"], ["intercom", "tannoy"]
        )
        self.assertNotIn("Kore", {item["voice_id"] for item in entry["voices"]})

        public = history_ledger.public_entry(entry)
        self.assertNotIn("codes_used", public)
        self.assertNotIn("twist", public["story_dna"])
        self.assertTrue(public["story_dna"]["twist_hidden"])
        self.assertNotIn("1234", json.dumps(public))
        brief = history_ledger.build_showrunner_brief(
            [entry],
            theme_profiles=creative_resources.THEME_PROFILES,
            now=NOW,
        )
        self.assertNotIn("1234", brief)
        self.assertIsNone(
            history_ledger.entry_from_adventure(
                {**story, "event_kind": "special"}, "2026-11-30T00:00:00+00:00"
            )
        )

    def test_voice_effect_precedence_handles_missing_and_null_effects(self):
        story = _story("voice-effect-precedence")
        story["characters"][1]["voice_effect"] = None
        story["case"]["character_voice_directions"] = [
            {"speaker": "Mara Vale", "direction": "A calm, close delivery."}
        ]
        story["audio_script"] = {
            "events": {
                "stage:1": [
                    {"speaker_id": "caller", "text": "Using the default."},
                    {
                        "speaker_id": "Mara Vale",
                        "voice_effect": "radio",
                        "text": "Using the explicit turn effect.",
                    },
                ]
            }
        }

        entry = history_ledger.entry_from_adventure(
            story, "2026-11-30T00:00:00+00:00"
        )

        voice = next(item for item in entry["voices"] if item["voice_id"] == "Achernar")
        self.assertEqual(voice["voice_effects"], ["none", "radio"])

        story["characters"][1]["voice_effect"] = "tannoy"
        story["audio_script"]["events"]["stage:1"][1]["voice_effect"] = None
        entry = history_ledger.entry_from_adventure(
            story, "2026-11-30T00:00:00+00:00"
        )
        voice = next(item for item in entry["voices"] if item["voice_id"] == "Achernar")
        self.assertEqual(voice["voice_effects"], ["tannoy"])

    def test_mechanic_family_mapping_and_legacy_fallback_are_deterministic(self):
        mechanics = (
            "keypad-word",
            "sound-pattern",
            "witness-contradiction",
            "timeline-constraint-chain",
            "spatial-reasoning",
            "object-relation-match",
            "numeric-pattern",
            "cross-stage-deduction",
            "theme-special",
            "survival-logic",
            "folklore-mystery-lore",
        )
        story = _story(
            "family-map-story",
            families=tuple(range(1, 12)),
            mechanics=mechanics,
            codes=tuple(f"{index:04d}" for index in range(1, 12)),
        )
        for stage in story["case"]["stages"]:
            stage.pop("puzzle_family")

        first = history_ledger.entry_from_adventure(
            story, "2026-11-30T00:00:00+00:00"
        )
        second = history_ledger.entry_from_adventure(
            story, "2026-11-30T00:00:00+00:00"
        )
        self.assertEqual(first["puzzle_families"], list(range(1, 12)))
        self.assertEqual(first["puzzle_families"], second["puzzle_families"])

        legacy = _story(
            "legacy-style-story",
            families=(1,),
            mechanics=("",),
            codes=("2468",),
        )
        legacy["case"]["stages"][0].pop("puzzle_family")
        legacy["case"]["stages"][0]["puzzle_style"] = "unmapped legacy style"
        legacy_first = history_ledger.entry_from_adventure(
            legacy, "2026-11-30T00:00:00+00:00"
        )
        legacy_second = history_ledger.entry_from_adventure(
            legacy, "2026-11-30T00:00:00+00:00"
        )
        self.assertEqual(
            legacy_first["puzzle_families"],
            legacy_second["puzzle_families"],
        )
        self.assertEqual(len(legacy_first["puzzle_families"]), 1)

    def test_showrunner_brief_has_bounded_windows_and_no_answer_values(self):
        profile_ids = [
            theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if profile.get("selectable") is True
        ]
        entries = []
        for index in range(10):
            story = _story(
                f"recent-{index}",
                theme_id=profile_ids[0],
                story_format=f"recent format {index}",
                twist="unplayed turn" if index == 0 else "none",
                codes=(f"{1000 + index:04d}", "2345", "3456"),
            )
            entries.append(
                history_ledger.entry_from_adventure(
                    story,
                    (NOW - timedelta(days=index + 1)).isoformat(),
                )
            )
        played = _story(
            "played-story",
            theme_id=profile_ids[0],
            story_format="played format",
            twist="revealed turn",
            codes=("9876", "8765", "7654"),
        )
        entries.append(
            history_ledger.entry_from_adventure(
                played,
                (NOW - timedelta(days=2)).isoformat(),
                played_at=(NOW - timedelta(days=2)).isoformat(),
            )
        )
        old_story = _story(
            "old-story",
            theme_id=profile_ids[0],
            story_format="old archival format",
            imported_at=(NOW - timedelta(days=200)).isoformat(),
        )
        entries.append(
            history_ledger.entry_from_adventure(
                old_story,
                (NOW - timedelta(days=200)).isoformat(),
            )
        )

        brief = history_ledger.build_showrunner_brief(
            entries,
            theme_profiles=creative_resources.THEME_PROFILES,
            now=NOW,
        )
        recent_window = brief.split("3. Recent Cool-Down Window\n", 1)[1].split(
            "\n4. Medium Window", 1
        )[0]
        medium_window = brief.split("4. Medium Window", 1)[1].split(
            "\n5. Same-Theme", 1
        )[0]
        scoreboard = brief.split("2. All-Time Active Theme", 1)[0]
        theme_tally = brief.split("2. All-Time Active Theme", 1)[1].split(
            "\n3. Recent", 1
        )[0]
        scoreboard_lines = [
            line for line in scoreboard.splitlines()
            if line.startswith("- ")
        ]

        self.assertEqual(brief.count("1. All-Time 29-Voice Usage Scoreboard"), 1)
        self.assertEqual(
            sum(f"- {voice}:" in scoreboard for voice in history_ledger.VOICE_ROSTER),
            29,
        )
        self.assertTrue(scoreboard_lines[0].endswith("0 stories; last never; no recent pairing"))
        self.assertIn(
            "- Achernar: 12 stories; last 2026-11-30T00:00:00+00:00;",
            scoreboard_lines[-1],
        )
        self.assertIn("Achernar + intercom", scoreboard_lines[-1])
        self.assertIn(
            "Title recent-0",
            recent_window,
        )
        self.assertIn(
            creative_resources.THEME_PROFILES[profile_ids[0]]["display_name"],
            recent_window,
        )
        self.assertIn("date=2026-11-30", recent_window)
        self.assertEqual(
            sum(
                line.startswith("- ")
                for line in theme_tally.splitlines()
                if "Family " not in line
            ),
            19,
        )
        self.assertIn("— no stories yet", theme_tally)
        self.assertIn("OVERDUE", theme_tally)
        self.assertEqual(recent_window.count("- title="), 8)
        self.assertIn("hidden (unplayed)", recent_window)
        self.assertIn("revealed turn", recent_window)
        self.assertNotIn("old archival format", recent_window)
        self.assertIn("old archival format", brief.split("5. Same-Theme", 1)[1])
        self.assertNotIn("archival", medium_window)
        for code in ("1000", "1001", "9876", "8765"):
            self.assertNotIn(code, brief)
        snapshot = brief.split("5. Same-Theme", 1)[1]
        self.assertIn("title=Title old-story; date=2026-05-15", snapshot)

    def test_voice_scoreboard_uses_latest_import_or_play_date(self):
        story = _story("scoreboard-date")
        entry = history_ledger.entry_from_adventure(
            story,
            (NOW - timedelta(days=1)).isoformat(),
            played_at=(NOW - timedelta(days=10)).isoformat(),
        )

        brief = history_ledger.build_showrunner_brief(
            [entry],
            theme_profiles=creative_resources.THEME_PROFILES,
            now=NOW,
        )
        scoreboard = brief.split("2. All-Time Active Theme", 1)[0]

        self.assertIn(
            "Achernar: 1 stories; last 2026-11-30T00:00:00+00:00;",
            scoreboard,
        )

    def test_legacy_none_story_dna_is_safe_in_brief_and_variety_checks(self):
        legacy = history_ledger.entry_from_adventure(
            _story("legacy-no-story-dna", story_format="unused"),
            (NOW - timedelta(days=1)).isoformat(),
        )
        legacy["story_dna"] = None
        draft = _story("legacy-draft")
        draft["metadata"]["story_dna"] = None

        brief = history_ledger.build_showrunner_brief(
            [legacy],
            theme_profiles=creative_resources.THEME_PROFILES,
            now=NOW,
        )
        advisories, collisions = history_ledger.variety_advisories(
            draft, [legacy], now=NOW
        )

        self.assertIn("4. Medium Window", brief)
        self.assertIsInstance(advisories, list)
        self.assertIsInstance(collisions, list)

    def test_variety_advisories_cover_recent_overlap_and_all_time_codes(self):
        entries = []
        for index in range(3):
            story = _story(
                f"recent-prior-{index}",
                imported_at=(NOW - timedelta(days=index + 1)).isoformat(),
            )
            entries.append(
                history_ledger.entry_from_adventure(
                    story, (NOW - timedelta(days=index + 1)).isoformat()
                )
            )
        old_story = _story(
            "old-prior",
            imported_at=(NOW - timedelta(days=200)).isoformat(),
            families=(5,),
            mechanics=("layout",),
            codes=("4444",),
        )
        entries.append(
            history_ledger.entry_from_adventure(
                old_story, (NOW - timedelta(days=200)).isoformat()
            )
        )
        same_adventure = _story(
            "draft-story",
            imported_at=(NOW - timedelta(days=1)).isoformat(),
            families=(6,),
            mechanics=("gauge",),
            codes=("9999",),
        )
        entries.append(
            history_ledger.entry_from_adventure(
                same_adventure, (NOW - timedelta(days=1)).isoformat()
            )
        )
        draft = _story(
            "draft-story",
            families=(1, 2, 3, 4, 5),
            mechanics=(
                "keypad_word",
                "listening_recall",
                "witness_contradiction",
                "clock",
                "layout",
            ),
            codes=("1234", "2345", "3456", "4444", "9999"),
        )

        advisories, collisions = history_ledger.variety_advisories(
            draft, entries, now=NOW
        )

        combined = "\n".join(advisories + collisions)
        self.assertIn("Overused recent voices", combined)
        self.assertIn("least-used voices", combined)
        self.assertIn("Puzzle mechanics: FAIL", combined)
        self.assertIn("mechanic overlap", combined)
        self.assertIn("recent stories", combined)
        self.assertIn("Puzzle-family overlap warning", combined)
        self.assertIn("1 Wordplay & Keypad Letters", combined)
        suggestion_text = next(
            warning for warning in advisories
            if "least-used voices" in warning
        )
        self.assertNotIn("Achernar", suggestion_text.split("least-used voices:", 1)[1])
        self.assertIn("Repeated story format", combined)
        self.assertIn("Repeated listening-stage slot", combined)
        self.assertIn("Stage 2 reuses a 4-digit code", combined)
        self.assertIn("Stage 4 reuses a 4-digit code", combined)
        self.assertNotIn("Stage 5 reuses a 4-digit code", combined)
        self.assertNotIn("4444", combined)
        self.assertNotIn("1234", combined)
        self.assertNotIn("recent story 1", combined)

        special = {**draft, "event_kind": "special"}
        special_advisories, special_collisions = history_ledger.variety_advisories(
            special, entries, now=NOW
        )
        self.assertEqual(special_advisories, [])
        self.assertTrue(special_collisions)
        self.assertTrue(all("Stage " in warning for warning in special_collisions))
        self.assertIsNone(
            history_ledger.entry_from_adventure(
                special, (NOW - timedelta(days=1)).isoformat()
            )
        )

    def test_fresh_mechanics_and_mathematically_optimal_family_overlap_pass(self):
        recent_families = tuple(range(1, 11))
        entries = [
            history_ledger.entry_from_adventure(
                _story(
                    f"recent-wide-{index}",
                    families=recent_families,
                    mechanics=tuple(
                        f"recent_mechanic_{index}_{stage}"
                        for stage in range(10)
                    ),
                    codes=tuple(f"{index * 100 + stage:04d}" for stage in range(10)),
                ),
                (NOW - timedelta(days=index + 1)).isoformat(),
            )
            for index in range(2)
        ]
        draft = _story(
            "optimal-wide-draft",
            families=(1, 2, 3, 4, 5, 11),
            mechanics=tuple(f"fresh_mechanic_{stage}" for stage in range(6)),
            codes=tuple(f"{9000 + stage:04d}" for stage in range(6)),
        )

        advisories, _collisions = history_ledger.variety_advisories(
            draft,
            entries,
            now=NOW,
        )

        combined = "\n".join(advisories)
        self.assertIn("Puzzle mechanics: PASS", combined)
        self.assertIn("0 repeats", combined)
        self.assertIn("already at the best achievable overlap", combined)
        self.assertNotIn("Puzzle-family overlap warning", combined)

    def test_two_family_overlap_is_always_below_the_warning_floor(self):
        recent = history_ledger.entry_from_adventure(
            _story("two-family-recent", families=(1, 2)),
            (NOW - timedelta(days=1)).isoformat(),
        )
        draft = _story(
            "two-family-draft",
            families=(1, 2, 3),
            mechanics=("fresh_one", "fresh_two", "fresh_three"),
        )

        advisories, _collisions = history_ledger.variety_advisories(
            draft,
            [recent],
            now=NOW,
        )

        combined = "\n".join(advisories)
        self.assertIn("Puzzle-family overlap: PASS", combined)
        self.assertIn("below the 3-family warning floor", combined)
        self.assertNotIn("Puzzle-family overlap warning", combined)

    def test_six_stage_overlap_tie_breaker_counts_high_overlaps(self):
        recent_family_sets = (
            (1, 2, 3),
            (1, 2, 3),
            (1, 4, 5),
            (2, 4, 6),
            (3, 5, 6),
            (1, 7),
            (1, 7),
            (4, 5, 6, 7, 8, 9, 10, 11),
        )
        entries = [
            history_ledger.entry_from_adventure(
                _story(
                    f"tie-recent-{index}",
                    families=families,
                    mechanics=(f"recent_{index}_a", f"recent_{index}_b", f"recent_{index}_c"),
                    codes=tuple(f"{index * 100 + stage:04d}" for stage in range(3)),
                ),
                (NOW - timedelta(days=index + 1)).isoformat(),
            )
            for index, families in enumerate(recent_family_sets)
        ]
        fresh_mechanics = tuple(f"fresh_{index}" for index in range(6))
        bad_draft = _story(
            "tie-bad-draft",
            families=(1, 2, 3, 4, 5, 6),
            mechanics=fresh_mechanics,
            codes=tuple(f"{9000 + index:04d}" for index in range(6)),
        )
        optimal_draft = _story(
            "tie-optimal-draft",
            families=(1, 2, 3, 7, 8, 9),
            mechanics=fresh_mechanics,
            codes=tuple(f"{9100 + index:04d}" for index in range(6)),
        )

        bad_advisories, _ = history_ledger.variety_advisories(
            bad_draft,
            entries,
            now=NOW,
        )
        optimal_advisories, _ = history_ledger.variety_advisories(
            optimal_draft,
            entries,
            now=NOW,
        )

        bad_result = "\n".join(bad_advisories)
        optimal_result = "\n".join(optimal_advisories)
        self.assertIn("Puzzle-family overlap warning", bad_result)
        self.assertIn("6 recent stories share at least 3 families", bad_result)
        self.assertIn("3 recent stories share at least 3 families", bad_result)
        self.assertIn("Puzzle-family overlap: PASS", optimal_result)
        self.assertNotIn("Puzzle-family overlap warning", optimal_result)

    def test_missing_and_duplicate_puzzle_mechanics_fail_without_history(self):
        missing = _story(
            "missing-mechanics",
            mechanics=("mechanic_one", "", "mechanic_three"),
        )
        no_stages = _story(
            "no-mechanics-no-stages",
            families=(),
            mechanics=(),
        )
        duplicate = _story(
            "duplicate-mechanics",
            mechanics=("same_mechanic", "SAME_MECHANIC", "fresh_mechanic"),
        )
        exact_duplicate = _story(
            "exact-duplicate-mechanics",
            mechanics=("same_mechanic", "same_mechanic", "fresh_mechanic"),
        )

        for draft, expected in (
            (missing, "missing puzzle_mechanic_id values"),
            (no_stages, "no stages to check"),
            (duplicate, "within-story duplicate mechanic IDs"),
            (exact_duplicate, "within-story duplicate mechanic IDs"),
        ):
            with self.subTest(adventure_id=draft["adventure_id"]):
                advisories, _collisions = history_ledger.variety_advisories(
                    draft,
                    [],
                    now=NOW,
                )
                combined = "\n".join(advisories)
                self.assertIn("Puzzle mechanics: FAIL", combined)
                self.assertIn(expected, combined)
                self.assertNotIn("Puzzle mechanics: PASS", combined)

    def test_zero_stage_draft_fails_puzzle_family_check(self):
        draft = _story(
            "zero-stage-family-check",
            families=(),
            mechanics=(),
        )

        advisories, _collisions = history_ledger.variety_advisories(
            draft,
            [],
            now=NOW,
        )

        combined = "\n".join(advisories)
        self.assertIn("Puzzle-family overlap: FAIL — no stages to check.", combined)
        self.assertNotIn("Puzzle-family overlap: PASS", combined)

    def test_repeated_puzzle_families_fail_without_history(self):
        duplicate = _story(
            "duplicate-families",
            families=(1, 1, 2),
            mechanics=("fresh_one", "fresh_two", "fresh_three"),
        )
        missing = _story(
            "missing-family",
            mechanics=("fresh_one", "fresh_two", "fresh_three"),
        )
        missing_stage = missing["case"]["stages"][2]
        missing_stage.pop("puzzle_family")
        missing_stage.pop("puzzle_mechanic_id")
        missing_stage["puzzle_style"] = ""

        for draft, expected in (
            (duplicate, "repeated within-story families"),
            (missing, "missing or repeated family assignment(s)"),
        ):
            with self.subTest(adventure_id=draft["adventure_id"]):
                advisories, _collisions = history_ledger.variety_advisories(
                    draft,
                    [],
                    now=NOW,
                )
                combined = "\n".join(advisories)
                self.assertIn("Puzzle-family overlap: FAIL", combined)
                self.assertIn(expected, combined)
                self.assertNotIn(
                    "already at the best achievable overlap",
                    combined,
                )

    def test_variety_failures_show_redacted_recent_story_titles(self):
        recent_story = _story(
            "redacted-recent-title",
            families=(1, 2, 3),
            mechanics=("shared_mechanic", "recent_two", "recent_three"),
            codes=("1234", "2345", "3456"),
        )
        recent_story["metadata"]["title"] = "Title contains 1234"
        recent_entry = history_ledger.entry_from_adventure(
            recent_story,
            (NOW - timedelta(days=1)).isoformat(),
        )
        draft = _story(
            "redacted-title-draft",
            families=(1, 2, 3),
            mechanics=("shared_mechanic", "fresh_two", "fresh_three"),
            codes=("9001", "9002", "9003"),
        )

        advisories, _collisions = history_ledger.variety_advisories(
            draft,
            [recent_entry],
            now=NOW,
        )

        combined = "\n".join(advisories)
        self.assertIn("Puzzle mechanics: FAIL", combined)
        self.assertIn("Puzzle-family overlap warning", combined)
        self.assertIn("Title contains [answer withheld]", combined)
        self.assertNotIn("recent story 1", combined)
        self.assertNotIn("1234", combined)

    def test_variety_voice_floor_adapts_to_balanced_library_growth(self):
        entries = []
        for index in range(30):
            story = _story(
                f"balanced-{index}",
                voice_id=history_ledger.VOICE_ROSTER[index % 29],
                imported_at=(NOW - timedelta(days=index + 1)).isoformat(),
            )
            entries.append(
                history_ledger.entry_from_adventure(
                    story, (NOW - timedelta(days=index + 1)).isoformat()
                )
            )
        repeated_voice = history_ledger.VOICE_ROSTER[10]
        extra_story = _story(
            "balanced-extra",
            voice_id=repeated_voice,
            imported_at=(NOW - timedelta(days=40)).isoformat(),
        )
        entries.append(
            history_ledger.entry_from_adventure(
                extra_story, (NOW - timedelta(days=40)).isoformat()
            )
        )
        draft = _story("balanced-draft", voice_id=repeated_voice)

        advisories, _collisions = history_ledger.variety_advisories(
            draft, entries, now=NOW
        )

        self.assertFalse(any("Overused recent voices" in item for item in advisories))

    def test_check_story_variety_advisory_includes_script_voice_effects(self):
        prior = history_ledger.entry_from_adventure(
            _story("voice-effect-prior"),
            (NOW - timedelta(days=1)).isoformat(),
        )
        draft = _story("voice-effect-draft")
        advisories, _collisions = history_ledger.variety_advisories(
            draft,
            [prior],
            now=NOW,
            audio_script={
                "events": {
                    "stage:1": [
                        {
                            "speaker_id": "caller",
                            "voice_effect": "tannoy",
                            "text": "A test line.",
                        }
                    ]
                }
            },
        )

        overused_warning = next(
            item for item in advisories if "Overused recent voices" in item
        )
        self.assertIn("Achernar (intercom, tannoy)", overused_warning)

    def test_variety_advisories_include_flash_lite_two_speaker_cast(self):
        lite = "gemini-3.8-flash-lite-tts"
        draft = _story("flash-lite-two-speaker-draft")
        draft["characters"].append({
            "id": "witness",
            "name": "Inspector Vale",
            "role": "character",
            "voice_id": "Puck",
        })
        prior = _story("flash-lite-two-speaker-prior")
        prior["characters"].append({
            "id": "witness",
            "name": "Inspector Vale",
            "role": "character",
            "voice_id": "Puck",
        })
        audio_script = {
            "events": {
                "stage:1": [
                    {
                        "speaker_id": "caller",
                        "tts_model": lite,
                        "multi_speaker_batch": True,
                        "multi_speaker_batch_id": "stage-one",
                        "text": "The north gate is open.",
                    },
                    {
                        "speaker_id": "witness",
                        "tts_model": lite,
                        "multi_speaker_batch": True,
                        "multi_speaker_batch_id": "stage-one",
                        "text": "Then the road is clear.",
                    },
                ]
            }
        }
        prior_entry = history_ledger.entry_from_adventure(
            prior,
            (NOW - timedelta(days=1)).isoformat(),
        )

        advisories, _collisions = history_ledger.variety_advisories(
            draft,
            [prior_entry],
            now=NOW,
            audio_script=audio_script,
        )
        planned_entry = history_ledger.entry_from_adventure(
            draft,
            "",
            audio_script=audio_script,
        )

        warning = next(
            item for item in advisories if "Overused recent voices" in item
        )
        self.assertIn("Achernar", warning)
        self.assertIn("Puck", warning)
        self.assertEqual(planned_entry["tts_model_mix"]["flash_lite_turns"], 2)
        self.assertEqual(
            planned_entry["tts_model_mix"]["two_speaker_batched_calls"],
            1,
        )

    def test_production_preflight_warns_without_spoiler_content(self):
        class FakeLibrary:
            assets = {
                "archive.piano": {
                    "id": "archive.piano",
                    "category": "ambience",
                    "title": "Soft piano",
                },
                "archive.music": {
                    "id": "archive.music",
                    "category": "music",
                    "title": "Archive recording",
                },
                "archive.rain": {
                    "id": "archive.rain",
                    "category": "ambience",
                    "title": "Rain against a window",
                    "tags": ["weather"],
                },
                "archive.fire": {
                    "id": "archive.fire",
                    "category": "ambience",
                    "title": "A distant fireplace",
                },
                "custom.ambience.cat_loud_rumbling_purr": {
                    "id": "custom.ambience.cat_loud_rumbling_purr",
                    "category": "ambience",
                    "title": "Cat loud rumbling purr",
                },
                "custom.ambience.quiet_creaking_old_house_night": {
                    "id": "custom.ambience.quiet_creaking_old_house_night",
                    "category": "ambience",
                    "title": "Quiet creaking old house at night",
                },
                "custom.ambience.antique_clock_ticking": {
                    "id": "custom.ambience.antique_clock_ticking",
                    "category": "ambience",
                    "title": "Antique clock ticking",
                },
                "custom.ambience.steady_rain_on_glass": {
                    "id": "custom.ambience.steady_rain_on_glass",
                    "category": "ambience",
                    "title": "Steady rain on glass",
                },
                "custom.ambience.coastal_cliff_wind_waves": {
                    "id": "custom.ambience.coastal_cliff_wind_waves",
                    "category": "ambience",
                    "title": "Coastal cliff wind and waves",
                },
                "custom.ambience.steam_train_rhythmic_chugging": {
                    "id": "custom.ambience.steam_train_rhythmic_chugging",
                    "category": "ambience",
                    "title": "Steam train rhythmic chugging",
                },
            }

            def get_asset(self, asset_id):
                return self.assets.get(asset_id)

        adventure = _story("preflight-story")
        adventure["voice_model"] = "deprecated"
        adventure["characters"][1]["voice_model"] = "deprecated"
        adventure["metadata"]["story_dna"]["story_format"] = "open-ended format"
        adventure["case"]["stages"][0]["puzzle_family"] = 2
        production = {
            "voice_model": "deprecated",
            "unsupported_test_key": True,
            "combine_two_speaker_scenes": True,
            "multi_speaker_turn_cap": 4,
            "music_cues": [{"event_id": "stage:1"}],
            "music_gain_db": -14.0,
            "sfx_cues": [
                {
                    "event_id": "stage:1",
                    "asset_id": "archive.piano",
                    "loop": False,
                },
                {
                    "event_id": "stage:2",
                    "asset_id": "archive.rain",
                    "loop": False,
                },
                {
                    "event_id": "stage:1",
                    "asset_id": "custom.ambience.cat_loud_rumbling_purr",
                    "loop": True,
                },
                {
                    "event_id": "stage:1",
                    "asset_id": (
                        "custom.ambience.quiet_creaking_old_house_night"
                    ),
                    "loop": True,
                },
                {
                    "event_id": "stage:1",
                    "asset_id": "custom.ambience.antique_clock_ticking",
                    "loop": True,
                },
                {
                    "event_id": "stage:1",
                    "asset_id": "custom.ambience.steady_rain_on_glass",
                    "loop": True,
                },
                {
                    "event_id": "stage:1",
                    "asset_id": "custom.ambience.coastal_cliff_wind_waves",
                    "loop": True,
                },
                {
                    "event_id": (
                        "stage:1"
                    ),
                    "asset_id": (
                        "custom.ambience.steam_train_rhythmic_chugging"
                    ),
                    "loop": True,
                },
                {
                    "event_id": "ending:success",
                    "asset_id": "archive.fire",
                    "loop": True,
                },
            ],
            "audio_script": {
                "schema_version": 1,
                "events": {
                    "stage:1": [
                        {"speaker_id": "Mara Vale", "text": "A" * 100},
                        {"speaker_id": "operator", "text": "B" * 100},
                    ],
                    "replay:1": [
                        {"speaker_id": "Mara Vale", "text": "C" * 50},
                    ],
                    "stage:2": [
                        {"speaker_id": "Mara Vale", "text": "A longer scene."},
                    ],
                    "replay:2": [
                        {"speaker_id": "Mara Vale", "text": "A shorter replay."},
                    ],
                },
            },
        }

        warnings = history_ledger.production_preflight_warnings(
            adventure, production, FakeLibrary()
        )
        joined = "\n".join(warnings)

        unknown_key_warning = next(
            item for item in warnings if "Unrecognised production keys" in item
        )
        self.assertIn("unsupported_test_key", unknown_key_warning)
        self.assertNotIn("music_gain_db", unknown_key_warning)
        self.assertNotIn("combine_two_speaker_scenes", unknown_key_warning)
        self.assertNotIn("multi_speaker_turn_cap", unknown_key_warning)
        self.assertEqual(
            sum("Found the unsupported key 'voice_model'" in item for item in warnings),
            1,
        )
        self.assertTrue(any("use 'tts_model'" in item for item in warnings))
        self.assertEqual(sum("combines generated music" in item for item in warnings), 1)
        self.assertEqual(sum("Background ambience" in item for item in warnings), 2)
        self.assertTrue(any("Replay 1 contains less than 65%" in item for item in warnings))
        self.assertTrue(any("Replay 1 reduces a multi-speaker" in item for item in warnings))
        self.assertNotIn("Replay 2", joined)
        self.assertNotIn("story_dna", joined)
        self.assertNotIn("puzzle_family", joined)
        self.assertNotIn("A" * 100, joined)

        environmental_only = history_ledger.production_preflight_warnings(
            adventure,
            {
                "music_cues": [{"event_id": "stage:2"}],
                "sfx_cues": [
                    {"event_id": "stage:2", "asset_id": "archive.rain"}
                ],
            },
            FakeLibrary(),
        )
        self.assertFalse(
            any("combines generated music" in item for item in environmental_only)
        )
        category_music = history_ledger.production_preflight_warnings(
            adventure,
            {
                "music_cues": [{"event_id": "stage:1"}],
                "sfx_cues": [
                    {"event_id": "stage:1", "asset_id": "archive.music"}
                ],
            },
            FakeLibrary(),
        )
        self.assertTrue(
            any("combines generated music" in item for item in category_music)
        )

    def test_musical_clash_uses_word_boundaries_and_reports_each_event(self):
        class FakeLibrary:
            assets = {
                "archive.abandoned": {
                    "id": "archive.abandoned",
                    "category": "ambience",
                    "title": "Abandoned warehouse wind",
                },
                "archive.sharp": {
                    "id": "archive.sharp",
                    "category": "ambience",
                    "title": "Sharp winter gale",
                },
                "archive.organ": {
                    "id": "archive.organ",
                    "category": "ambience",
                    "title": "An organ in the hall",
                },
                "archive.music_box": {
                    "id": "archive.music_box",
                    "category": "ambience",
                    "title": "Soft music box ambience",
                },
            }

            def get_asset(self, asset_id):
                return self.assets.get(asset_id)

        adventure = _story("multiple-music-clashes")
        warnings = history_ledger.production_preflight_warnings(
            adventure,
            {
                "music_cues": [
                    {"event_id": f"stage:{index}"}
                    for index in range(1, 5)
                ],
                "sfx_cues": [
                    {"event_id": "stage:1", "asset_id": "archive.organ"},
                    {"event_id": "stage:2", "asset_id": "archive.music_box"},
                    {"event_id": "stage:3", "asset_id": "archive.abandoned"},
                    {"event_id": "stage:4", "asset_id": "archive.sharp"},
                ],
            },
            FakeLibrary(),
        )
        clash_warnings = [
            warning for warning in warnings
            if "combines generated music" in warning
        ]

        self.assertEqual(len(clash_warnings), 2)
        self.assertTrue(any("stage:1" in warning for warning in clash_warnings))
        self.assertTrue(any("stage:2" in warning for warning in clash_warnings))
        self.assertFalse(any("stage:3" in warning for warning in clash_warnings))
        self.assertFalse(any("stage:4" in warning for warning in clash_warnings))
        self.assertTrue(
            history_ledger._asset_is_musical("archive.music_box", None)
        )


if __name__ == "__main__":
    unittest.main()
