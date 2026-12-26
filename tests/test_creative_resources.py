import copy
import json
import random
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from mystery_phone import audio_library, creative_resources, engine


ROOT = Path(__file__).resolve().parents[1]


class CreativeResourceTests(unittest.TestCase):
    def test_builtin_character_picker_deduplicates_names_and_keeps_cat_aliases(self):
        options = creative_resources.character_picker_options()
        names = [item["name"].casefold() for item in options]
        identifiers = [item["id"] for item in options]

        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(identifiers), len(set(identifiers)))
        self.assertNotIn(
            "pauline_campbell_jones",
            {item["id"] for item in options},
        )
        self.assertIn(
            "pauline_campbell_jones",
            {
                item["id"]
                for item in creative_resources.character_picker_options(
                    include_retired=True
                )
            },
        )
        self.assertIn("Male Cat", [item["name"] for item in options])
        self.assertIn("Female Cat", [item["name"] for item in options])
        self.assertNotIn("Cat A", [item["name"] for item in options])
        self.assertNotIn("Cat B", [item["name"] for item in options])
        self.assertEqual(
            creative_resources.canonical_character_profile_id("cat_a"),
            "private_cat_a",
        )
        self.assertEqual(
            creative_resources.canonical_character_profile_id("cat_b"),
            "private_cat_b",
        )
        self.assertTrue(audio_library.AudioLibrary._eligible(
            object(),
            {
                "enabled": True,
                "themes": [],
                "characters": ["cat_a"],
                "interpretations": [],
            },
            "boomyers_manor_cat_caper",
            {"private_cat_a"},
            None,
        ))

    def test_theme_catalogue_preserves_current_codes_and_random_surprise(self):
        expected = {
            "11": "save_santa",
            "12": "christmas_murder_mystery",
            "13": "christmas_ghost_story",
            "21": "classic_pirates",
            "22": "ghost_ship_pirates_the_fog",
            "23": "stephen_king_horror",
            "24": "league_of_gentlemen_psychoville",
            "25": "gothic_haunted_mansion",
            "26": "haunted_seaside_pier",
            "27": "village_that_vanished",
            "28": "silent_hill",
            "29": "resident_evil",
            "31": "victorian_sherlock_holmes",
            "32": "murdoch_mysteries",
            "33": "agatha_christie_whodunnit",
            "34": "boomyers_manor_cat_caper",
            "35": "murder_on_midnight_crossing",
            "36": "great_british_cat_conspiracy",
            "41": "wartime_coastal_wireless_1940s",
            "42": "haunted_hotel_1930s",
            "43": "hammer_horror",
            "44": "daft_british_village_caper",
            "45": "the_house_is_calling",
            "46": "the_last_shift",
            "47": "midnight_conservatory",
        }
        self.assertTrue(creative_resources.validate_creative_resources())
        self.assertEqual(len(creative_resources.THEME_PROFILES), 25)
        active_theme_ids = {
            theme_id
            for theme_id, profile in creative_resources.THEME_PROFILES.items()
            if profile["selectable"]
        }
        self.assertEqual(len(active_theme_ids), 19)
        self.assertEqual(
            set(creative_resources.RETIRED_THEME_IDS),
            {
                "classic_pirates",
                "christmas_murder_mystery",
                "league_of_gentlemen_psychoville",
                "haunted_seaside_pier",
                "murder_on_midnight_crossing",
                "murdoch_mysteries",
            },
        )
        self.assertEqual(
            creative_resources.THEME_ID_BY_DIAL_CODE,
            {**expected, "50": creative_resources.RANDOM_SURPRISE_ID},
        )
        self.assertEqual(set(engine.THEMES), set(expected))
        retired_codes = {
            creative_resources.THEME_PROFILES[theme_id]["dial_code"]
            for theme_id in creative_resources.RETIRED_THEME_IDS
        }
        self.assertEqual(
            set(creative_resources.random_theme_candidates()),
            set(expected) - retired_codes,
        )
        for theme_id in creative_resources.RETIRED_THEME_IDS:
            profile = creative_resources.THEME_PROFILES[theme_id]
            self.assertFalse(profile["selectable"])
            for difficulty_code in profile["difficulty_dial_codes"]:
                self.assertNotIn(difficulty_code, engine.RESERVED_CODES)
                self.assertFalse(engine._is_new_game_code(difficulty_code))
        self.assertEqual(len(expected) + 1, 26)
        self.assertEqual(
            creative_resources.get_theme_profile("50")["display_name"],
            "Random Surprise",
        )

    def test_new_theme_codes_have_five_difficulties_without_system_conflicts(self):
        expected = {
            "26": "haunted_seaside_pier",
            "27": "village_that_vanished",
            "28": "silent_hill",
            "29": "resident_evil",
            "35": "murder_on_midnight_crossing",
            "36": "great_british_cat_conspiracy",
            "45": "the_house_is_calling",
            "46": "the_last_shift",
            "47": "midnight_conservatory",
        }
        command_codes = {
            "0000", "0001", "0101", "0202", "0303",
            "0404", "0505", "9999", *engine.EASTER_EGGS,
        }
        for dial_code, theme_id in expected.items():
            with self.subTest(theme=theme_id):
                profile = creative_resources.get_theme_profile(theme_id)
                self.assertEqual(profile["dial_code"], dial_code)
                self.assertEqual(
                    profile["selectable"],
                    theme_id not in creative_resources.RETIRED_THEME_IDS,
                )
                expected_difficulty_codes = [
                    f"{dial_code}0{difficulty}" for difficulty in range(1, 6)
                ]
                self.assertEqual(
                    profile["difficulty_dial_codes"], expected_difficulty_codes
                )
                self.assertFalse(set(expected_difficulty_codes) & command_codes)
                self.assertTrue(
                    set(expected_difficulty_codes).isdisjoint(
                        engine.RESERVED_CODES
                    )
                )
                if profile["selectable"]:
                    self.assertTrue(all(
                        engine._is_new_game_code(code)
                        for code in expected_difficulty_codes
                    ))
                    context = creative_resources.select_theme_context(
                        dial_code, rng=random.Random(2101)
                    )
                else:
                    self.assertFalse(any(
                        engine._is_new_game_code(code)
                        for code in expected_difficulty_codes
                    ))
                    with self.assertRaisesRegex(ValueError, "retired"):
                        creative_resources.select_theme_context(
                            dial_code, rng=random.Random(2101)
                        )
                    context = creative_resources.select_theme_context(
                        dial_code,
                        rng=random.Random(2101),
                        allow_retired=True,
                    )
                self.assertEqual(context["theme_id"], theme_id)
                self.assertTrue(context["interpretation_id"])

    def test_all_theme_difficulty_codes_preserve_old_mappings_and_exclusions(self):
        for theme_id, profile in creative_resources.THEME_PROFILES.items():
            with self.subTest(theme_id=theme_id):
                self.assertEqual(len(profile["difficulty_dial_codes"]), 5)
                self.assertEqual(
                    profile["selectable"],
                    theme_id not in creative_resources.RETIRED_THEME_IDS,
                )
                self.assertNotIn(
                    "No dial code is currently implemented",
                    " ".join(profile["explicit_exclusions"]),
                )
        self.assertEqual(creative_resources.THEME_ID_BY_DIAL_CODE["50"], "random_surprise")
        self.assertTrue(
            creative_resources.RANDOM_SURPRISE_PROFILE[
                "inherits_selected_theme_profile"
            ]
        )
        all_selectable_codes = {
            dial_code
            for profile in creative_resources.THEME_PROFILES.values()
            if profile["selectable"]
            for dial_code in profile["difficulty_dial_codes"]
        } | set(creative_resources.RANDOM_SURPRISE_PROFILE["difficulty_dial_codes"])
        system_and_easter_egg_codes = {
            "0000", "0001", "0101", "0202", "0303",
            "0404", "0505", "9999", *engine.EASTER_EGGS,
        }
        self.assertEqual(len(all_selectable_codes), 100)
        self.assertFalse(all_selectable_codes & system_and_easter_egg_codes)
        self.assertTrue(all_selectable_codes.isdisjoint(engine.RESERVED_CODES))
        self.assertTrue(all(
            re.fullmatch(r"\d{4}", code)
            and engine._is_new_game_code(code)
            for code in all_selectable_codes
        ))
        self.assertTrue(all(
            creative_resources.THEME_ID_BY_DIAL_CODE.get(theme_code)
            for theme_code in creative_resources.THEME_ID_BY_DIAL_CODE
        ))

    def test_every_approved_interpretation_is_reachable_in_both_generation_paths(self):
        class SelectInterpretation:
            def __init__(self, interpretation_id):
                self.interpretation_id = interpretation_id

            def choices(self, population, weights, k):
                if population and "required_character_ids" in population[0]:
                    return [next(
                        item for item in population
                        if item["interpretation_id"] == self.interpretation_id
                    )]
                return [population[0]]

        interpretation_count = 0
        for theme_id, profile in creative_resources.THEME_PROFILES.items():
            if not profile["selectable"]:
                self.assertIn(theme_id, creative_resources.RETIRED_THEME_IDS)
                continue
            theme_code = profile["dial_code"]
            theme = engine.THEMES[theme_code]
            for variant in profile["variants"]:
                interpretation_id = variant["interpretation_id"]
                with self.subTest(theme=theme_id, interpretation=interpretation_id):
                    interpretation_count += 1
                    modular_context = creative_resources.select_theme_context(
                        theme_id,
                        rng=SelectInterpretation(interpretation_id),
                    )
                    self.assertEqual(
                        modular_context["interpretation_id"], interpretation_id
                    )
                    self.assertTrue(set(variant["required_character_ids"]).issubset(
                        modular_context["character_ids"]
                    ))

                    with patch.object(
                        engine.random,
                        "choices",
                        side_effect=lambda population, weights, k: [population[0]],
                    ):
                        antagonist = engine.choose_villain(
                            theme,
                            theme_code,
                            [],
                            interpretation_id=interpretation_id,
                        )
                    assigned_interpretation = (
                        antagonist.get("interpretation_id")
                        or creative_resources.VILLAIN_VARIANT_PREFERENCES.get(
                            theme_id, {}
                        ).get(antagonist["name"])
                    )
                    self.assertIn(
                        assigned_interpretation,
                        (None, interpretation_id),
                    )
                    production_context = creative_resources.select_theme_context(
                        theme_id,
                        villain_name=antagonist["name"],
                        interpretation_id=interpretation_id,
                        rng=random.Random(2101),
                    )
                    self.assertEqual(
                        production_context["interpretation_id"],
                        interpretation_id,
                    )
                    self.assertTrue(set(variant["required_character_ids"]).issubset(
                        production_context["character_ids"]
                    ))
        self.assertEqual(interpretation_count, sum(
            len(profile["variants"])
            for profile in creative_resources.THEME_PROFILES.values()
            if profile["selectable"]
        ))

    def test_defining_principals_are_required_but_standalone_mysteries_remain_open(self):
        required = (
            ("11", "santa_american", "santa_american"),
            ("11", "father_christmas_british", "father_christmas_british"),
            ("31", "holmes_jeremy_brett", "sherlock_holmes_brett"),
            ("31", "holmes_peter_cushing", "sherlock_holmes_cushing"),
            ("32", "murdoch_early", "william_murdoch"),
            ("32", "murdoch_middle", "william_murdoch"),
            ("32", "murdoch_later", "william_murdoch"),
            ("33", "miss_marple", "miss_marple"),
            ("28", "silent_hill_1_game", "harry_mason_game"),
            ("28", "silent_hill_2_game", "james_sunderland_game"),
            ("28", "silent_hill_2_remake", "james_sunderland_remake"),
            ("28", "silent_hill_3_game", "heather_mason_game"),
            ("29", "resident_evil_1", "jill_valentine_game"),
            ("29", "resident_evil_2", "leon_kennedy_game"),
            ("29", "resident_evil_3", "jill_valentine_game"),
            ("29", "resident_evil_4", "leon_kennedy_game"),
            ("29", "resident_evil_other_game", "chris_redfield_game"),
        )
        for theme_code, interpretation_id, character_id in required:
            with self.subTest(theme=theme_code, interpretation=interpretation_id):
                context = creative_resources.select_theme_context(
                    theme_code,
                    interpretation_id=interpretation_id,
                    rng=random.Random(2102),
                    allow_retired=(
                        theme_code
                        in {
                            creative_resources.THEME_PROFILES[theme_id]["dial_code"]
                            for theme_id in creative_resources.RETIRED_THEME_IDS
                        }
                    ),
                )
                self.assertEqual(context["character_ids"][0], character_id)
        standalone = creative_resources.select_theme_context(
            "33",
            interpretation_id="christie_standalone",
            rng=random.Random(2103),
        )
        self.assertNotIn("miss_marple", standalone["character_ids"])

    def test_resource_profiles_have_stable_identifiers_and_valid_schemas(self):
        self.assertTrue(creative_resources.validate_creative_resources())
        for theme_id, profile in creative_resources.THEME_PROFILES.items():
            with self.subTest(theme_id=theme_id):
                self.assertEqual(profile["theme_id"], theme_id)
                self.assertTrue(profile["display_name"])
                self.assertTrue(profile["variants"])
                self.assertEqual(
                    len(profile["character_ids"]),
                    len(set(profile["character_ids"])),
                )
                self.assertEqual(
                    profile["sound_design"]["deferred_to"], "Assignment 22"
                )
                self.assertFalse(
                    profile["sound_design"]["acquire_or_reproduce_copyrighted_audio"]
                )
                self.assertEqual(
                    profile["personalisation_permissions"]["preference_fields"], []
                )
        self.assertFalse(
            creative_resources.THEME_PROFILES["save_santa"][
                "personalisation_permissions"
            ]["cats"]
        )
        for character_id, profile in creative_resources.CHARACTER_PROFILES.items():
            with self.subTest(character_id=character_id):
                self.assertEqual(profile["character_id"], character_id)
                self.assertTrue(profile["identity_id"])
                self.assertIsInstance(profile["aliases"], list)
                self.assertIn(
                    profile["voice_casting"]["status"],
                    {"provisional_candidate", "pending_private_profile"},
                )
                self.assertFalse(profile["voice_casting"]["owner_approved"])
                self.assertNotEqual(profile["voice_casting"]["voice"], "Kore")
        watts = creative_resources.CHARACTER_PROFILES["llewellyn_watts"]
        watts_context = {
            "character_ids": ["llewellyn_watts"],
            "characters": [watts],
        }
        self.assertEqual(
            creative_resources.character_profile_for_speaker(
                "George Watts", watts_context
            )["character_id"],
            "llewellyn_watts",
        )

    def test_santa_interpretations_follow_the_approximately_seventy_thirty_weight(self):
        santa = creative_resources.THEME_PROFILES["save_santa"]["variants"]
        self.assertEqual(
            {item["interpretation_id"]: item["weight"] for item in santa},
            {"santa_american": 70, "father_christmas_british": 30},
        )
        rng = random.Random(19021)
        counts = {"santa_american": 0, "father_christmas_british": 0}
        for _ in range(1000):
            context = creative_resources.select_theme_context("11", rng=rng)
            counts[context["interpretation_id"]] += 1
        self.assertGreater(counts["santa_american"], 600)
        self.assertLess(counts["santa_american"], 800)

    def test_selection_uses_prominence_weights_and_one_compatible_interpretation(self):
        class CaptureChoices:
            def __init__(self):
                self.character_weights = None

            def choices(self, population, weights, k):
                first = population[0]
                if isinstance(first, dict) and "character_id" in first:
                    self.character_weights = dict(zip(
                        (item["character_id"] for item in population), weights
                    ))
                return [first]

        chooser = CaptureChoices()
        context = creative_resources.select_theme_context(
            "21", rng=chooser, max_characters=2, allow_retired=True
        )
        self.assertEqual(context["interpretation_id"], "treasure_island")
        self.assertEqual(
            context["character_ids"], ["long_john_silver", "captain_flint"]
        )
        self.assertEqual(
            chooser.character_weights,
            {"captain_flint": 7},
        )
        for character in context["characters"]:
            self.assertIn(
                context["interpretation_id"],
                character["eligible_interpretations"],
            )

    def test_theme_exclusions_and_interpretations_are_in_selected_context(self):
        league = creative_resources.select_theme_context(
            "24", villain_name="Papa Lazarou", allow_retired=True
        )
        self.assertEqual(league["interpretation_id"], "league_of_gentlemen")
        self.assertEqual(
            {item["fictional_universe"] for item in league["characters"]},
            {"The League of Gentlemen"},
        )
        league_context = creative_resources.generation_prompt_context(league)
        self.assertIn(
            "Inside No. 9 is not an eligible influence or character source.",
            league_context["theme"]["explicit_exclusions"],
        )
        self.assertNotIn(
            "Psychoville",
            {item["fictional_universe"] for item in league_context["selected_characters"]},
        )

        christie = creative_resources.select_theme_context(
            "33", rng=random.Random(12)
        )
        christie_context = creative_resources.generation_prompt_context(christie)
        self.assertIn("Exclude Hercule Poirot.", christie_context["theme"]["explicit_exclusions"])
        self.assertIsNone(
            creative_resources.character_profile_for_speaker(
                "Hercule Poirot", christie
            )
        )

        king = creative_resources.serialize_generation_context(
            creative_resources.select_theme_context("23", rng=random.Random(5))
        )
        self.assertIn("Richard Bachman", king)
        self.assertIn("after Cell (2006)", king)
        self.assertIn("post-Cell sequel characters, plot facts, adaptations, or spoilers", king)

        haunted = creative_resources.get_theme_profile("25")
        self.assertEqual(haunted["geographical_settings"], ["United States only"])
        self.assertIn("American setting only.", haunted["explicit_exclusions"])
        self.assertTrue(all(
            "film" not in variant["interpretation_id"].casefold()
            for variant in creative_resources.get_theme_profile("silent_hill")["variants"]
        ))
        self.assertIn(
            "Exclude live-action film characterizations.",
            creative_resources.get_theme_profile("resident_evil")[
                "character_continuity_rules"
            ],
        )

    def test_international_english_profiles_and_operator_voice_are_distinct(self):
        self.assertEqual(creative_resources.GLOBAL_CREATIVE_RULES["dialogue_language"], "English")
        self.assertIn("American English", creative_resources.CHARACTER_PROFILES["santa_american"]["accent"])
        self.assertIn("Canadian English", creative_resources.CHARACTER_PROFILES["william_murdoch"]["accent"])

        context = creative_resources.select_theme_context(
            "32", villain_name="James Gillies", allow_retired=True
        )
        case = {
            "supporting_characters": ["James Gillies"],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "The Operator", "text": "Connecting the call."},
                    {"speaker": "James Gillies", "text": "I have been expecting you."},
                ]
            }],
        }
        first = engine._case_voice_profiles(
            case, "James Gillies", creative_context=context
        )
        second = engine._case_voice_profiles(
            case,
            "James Gillies",
            [{"voice_profiles": first}],
            context,
        )
        self.assertEqual(first["James Gillies"], second["James Gillies"])
        self.assertEqual(first["The Operator"]["voice"], "Kore")
        self.assertNotEqual(first["James Gillies"]["voice"], "Kore")

    def test_refined_character_directions_are_compact_cited_and_ranked(self):
        self.assertEqual(len(creative_resources.CHARACTER_PROFILES), 113)
        self.assertEqual(len(creative_resources.GEMINI_PREBUILT_VOICE_TRAITS), 30)
        self.assertEqual(
            set(creative_resources.GEMINI_PREBUILT_VOICE_TRAITS),
            set(creative_resources.VOICE_ALTERNATIVE_RANKING),
        )
        self.assertEqual(len(creative_resources.CHARACTER_PROFILE_REFINEMENTS), 47)
        self.assertEqual(
            sum(
                bool(profile["voice_casting"]["alternative_voices"])
                for profile in creative_resources.CHARACTER_PROFILES.values()
            ),
            50,
        )
        for character_id in creative_resources.CHARACTER_PROFILE_REFINEMENTS:
            profile = creative_resources.CHARACTER_PROFILES[character_id]
            with self.subTest(character_id=character_id):
                direction = profile["voice_casting"]["performance_direction"]
                self.assertGreaterEqual(len(direction), 150)
                self.assertLessEqual(len(direction), 240)
                self.assertTrue(profile["voice_casting"]["alternative_voices"])
                self.assertNotIn("Kore", profile["voice_casting"]["alternative_voices"])

        brackenreid = creative_resources.CHARACTER_PROFILES["thomas_brackenreid"]
        self.assertIn("Yorkshire/South Yorkshire", brackenreid["accent"])
        self.assertNotIn("Scottish", brackenreid["accent"])
        self.assertIn(
            "actor's Sheffield birthplace",
            brackenreid["voice_research"]["uncertainty"],
        )
        wesker = creative_resources.CHARACTER_PROFILES["albert_wesker_game"]
        self.assertIn("intellectual superiority", wesker["voice_casting"]["performance_direction"])
        self.assertEqual(wesker["voice_casting"]["voice"], "Algieba")
        self.assertNotIn("Gacrux", wesker["voice_casting"]["alternative_voices"])
        self.assertEqual(
            creative_resources.THEME_PROFILES["haunted_hotel_1930s"][
                "voice_research"
            ]["reference"],
            "tower_of_terror_portrayal",
        )
        context = creative_resources.select_theme_context(
            "31",
            interpretation_id="holmes_jeremy_brett",
            rng=random.Random(21022),
        )
        prompt_characters = creative_resources.generation_prompt_context(
            context
        )["selected_characters"]
        holmes_prompt = next(
            character for character in prompt_characters
            if character["character_id"] == "sherlock_holmes_brett"
        )
        self.assertIn("performance_direction", holmes_prompt)
        self.assertNotIn("voice_research", holmes_prompt)
        self.assertNotIn("alternative_voices", holmes_prompt)
        self.assertEqual(holmes_prompt["intended_vocal_presentation"], "male")

    def test_google_prebuilt_voice_gender_catalogue_and_character_casting(self):
        male_voices = {
            "Achird", "Algenib", "Algieba", "Alnilam", "Charon", "Enceladus",
            "Fenrir", "Iapetus", "Orus", "Puck", "Rasalgethi", "Sadachbia",
            "Sadaltager", "Schedar", "Umbriel", "Zubenelgenubi",
        }
        female_voices = {
            "Achernar", "Aoede", "Autonoe", "Callirrhoe", "Despina", "Erinome",
            "Gacrux", "Kore", "Laomedeia", "Leda", "Pulcherrima", "Sulafat",
            "Vindemiatrix", "Zephyr",
        }
        genders = creative_resources.GEMINI_PREBUILT_VOICE_GENDERS
        self.assertEqual(len(genders), 30)
        self.assertEqual(
            {voice for voice, gender in genders.items() if gender == "male"},
            male_voices,
        )
        self.assertEqual(
            {voice for voice, gender in genders.items() if gender == "female"},
            female_voices,
        )
        self.assertEqual(genders["Kore"], "female")
        self.assertIn(
            "https://docs.cloud.google.com/text-to-speech/docs/gemini-tts",
            creative_resources.SOURCE_REFERENCES[
                "gemini_tts_voice_gender_catalogue"
            ],
        )
        for character_id, profile in creative_resources.CHARACTER_PROFILES.items():
            casting = profile["voice_casting"]
            presentation = profile["intended_vocal_presentation"]
            with self.subTest(character_id=character_id):
                if casting["voice"] and not casting["owner_approved"]:
                    self.assertTrue(
                        creative_resources.voice_matches_vocal_presentation(
                            casting["voice"], presentation
                        )
                    )
                self.assertNotIn(
                    casting["voice"], casting["alternative_voices"]
                )
                for voice in casting["alternative_voices"]:
                    self.assertTrue(
                        creative_resources.voice_matches_vocal_presentation(
                            voice, presentation
                        )
                    )

        for character_id in (
            "tubbs_tattsyrup", "pauline_campbell_jones", "barbara",
            "maureen_sowerbutts", "reverend_bernice",
        ):
            self.assertEqual(
                creative_resources.CHARACTER_PROFILES[character_id][
                    "intended_vocal_presentation"
                ],
                "female",
            )
        for character_id in (
            "william_murdoch", "thomas_brackenreid", "george_crabtree",
            "sherlock_holmes_cushing", "miss_marple", "annie_wilkes",
            "albert_wesker_game",
        ):
            profile = creative_resources.CHARACTER_PROFILES[character_id]
            presentation = profile["intended_vocal_presentation"]
            self.assertTrue(
                all(
                    creative_resources.voice_matches_vocal_presentation(
                        voice, presentation
                    )
                    for voice in profile["voice_casting"]["alternative_voices"]
                )
            )

    def test_david_sowerbutts_profile_and_research_match_character_reference(self):
        profile = creative_resources.CHARACTER_PROFILES["david_sowerbutts"]
        details = " ".join(
            (
                profile["personality"],
                profile["speaking_style"],
                profile["relationships"],
                profile["voice_research"]["basis"],
            )
        ).casefold()
        self.assertIn("socially awkward", details)
        self.assertIn("eager", details)
        self.assertIn("serial", details)
        self.assertIn("maureen", details)
        self.assertNotIn("ventriloquist", details)
        self.assertNotIn("dummy", details)
        self.assertEqual(
            profile["voice_research"]["reference"],
            "psychoville",
        )
        self.assertIn(
            "not the profile's socially awkward/eager-to-please synthesis",
            profile["voice_research"]["uncertainty"],
        )
        self.assertIn(
            "precise regional accent",
            profile["voice_research"]["uncertainty"],
        )

    def test_barbara_dixon_profile_matches_league_character_and_gender_presentation(self):
        profile = creative_resources.CHARACTER_PROFILES["barbara"]
        details = " ".join(
            (
                profile["personality"],
                profile["relationships"],
                profile["typical_motivations"],
                profile["voice_casting"]["performance_direction"],
                profile["voice_research"]["basis"],
            )
        ).casefold()
        self.assertEqual(profile["display_name"], "Barbara Dixon")
        self.assertEqual(profile["intended_vocal_presentation"], "female")
        self.assertEqual(profile["voice_casting"]["voice"], "Gacrux")
        self.assertIn("bab's cabs", details)
        self.assertIn("trans woman", details)
        self.assertIn("not inferred from the performer's gender", details)
        self.assertNotIn("lost husband", details)
        self.assertNotIn("disability or grief", details)
        self.assertEqual(
            profile["voice_research"]["reference"],
            "barbara_dixon_portrayal",
        )

    def test_established_voice_collision_uses_ranked_alternative_and_current_direction(self):
        context = creative_resources.select_theme_context(
            "31",
            interpretation_id="holmes_jeremy_brett",
            rng=random.Random(21021),
        )
        case = {
            "supporting_characters": ["Sherlock Holmes", "Professor Moriarty"],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "Sherlock Holmes", "text": "Observe the evidence."},
                    {"speaker": "Professor Moriarty", "text": "I have."},
                ]
            }],
        }
        profiles = engine._case_voice_profiles(
            case, "Sherlock Holmes", creative_context=context
        )
        holmes = creative_resources.CHARACTER_PROFILES["sherlock_holmes_brett"]
        moriarty = creative_resources.CHARACTER_PROFILES["professor_moriarty"]
        self.assertEqual(
            profiles["Sherlock Holmes"]["style"],
            holmes["voice_casting"]["performance_direction"],
        )
        self.assertIn(
            profiles["Sherlock Holmes"]["voice"],
            holmes["voice_casting"]["alternative_voices"],
        )
        self.assertEqual(
            profiles["Professor Moriarty"]["style"],
            moriarty["voice_casting"]["performance_direction"],
        )
        self.assertNotEqual(
            profiles["Sherlock Holmes"]["voice"],
            profiles["Professor Moriarty"]["voice"],
        )

    def test_authoritative_direction_replaces_stale_history_but_keeps_compatible_voice(self):
        context = creative_resources.select_theme_context(
            "32", interpretation_id="murdoch_early", allow_retired=True
        )
        character = creative_resources.character_profile_for_speaker(
            "William Murdoch", context
        )
        history_key = engine._creative_voice_history_key(character, context)
        case = {
            "supporting_characters": ["William Murdoch"],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "William Murdoch", "text": "The evidence is clear."}
                ]
            }],
        }
        stale_profile = {"voice": "Sadachbia", "style": "Old generic direction."}
        profiles = engine._case_voice_profiles(
            case,
            "The Caller",
            recent_history=[{"creative_voice_profiles": {history_key: stale_profile}}],
            creative_context=context,
        )
        self.assertEqual(profiles["William Murdoch"]["voice"], "Sadachbia")
        self.assertEqual(
            profiles["William Murdoch"]["style"],
            character["voice_casting"]["performance_direction"],
        )

    def test_owner_approved_established_voice_precedes_provisional_history(self):
        context = creative_resources.select_theme_context(
            "33", interpretation_id="miss_marple"
        )
        approved = copy.deepcopy(
            creative_resources.CHARACTER_PROFILES["miss_marple"]
        )
        approved["voice_casting"].update({
            "status": "owner_approved_permanent",
            "voice": "Schedar",
            "performance_direction": "Owner-approved English voice, calm and precise.",
            "vocal_presentation_exception": (
                "The owner deliberately approved this interpretation-specific voice."
            ),
            "owner_approved": True,
        })
        case = {
            "supporting_characters": ["Miss Jane Marple"],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "Miss Jane Marple", "text": "I have noticed a pattern."}
                ]
            }],
        }
        with patch.dict(
            creative_resources.CHARACTER_PROFILES,
            {"miss_marple": approved},
        ):
            self.assertTrue(creative_resources.validate_creative_resources())
            profiles = engine._case_voice_profiles(
                case,
                "The Caller",
                recent_history=[{
                    "voice_profiles": {
                        "Miss Jane Marple": {
                            "voice": "Gacrux",
                            "style": "Stale provisional direction.",
                        }
                    }
                }],
                creative_context=context,
            )
        self.assertEqual(profiles["Miss Jane Marple"]["voice"], "Schedar")
        self.assertEqual(
            profiles["Miss Jane Marple"]["style"],
            "Owner-approved English voice, calm and precise.",
        )

    def test_original_character_voice_casting_uses_direction_traits(self):
        direction = (
            "Adult Norwegian woman, mature, gravelly low register, deliberate "
            "cadence and precise diction."
        )
        case = {
            "supporting_characters": ["Marta Lind"],
            "character_voice_directions": [
                {"speaker": "Marta Lind", "direction": direction}
            ],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "Marta Lind", "text": "The signal came from the north."}
                ]
            }],
        }
        profiles = engine._case_voice_profiles(case, "The Caller")
        selected = profiles["Marta Lind"]
        self.assertIn(
            creative_resources.GEMINI_PREBUILT_VOICE_TRAITS[selected["voice"]],
            {"Gravelly", "Mature", "Firm"},
        )
        self.assertEqual(selected["style"], direction)
        self.assertEqual(
            creative_resources.GEMINI_PREBUILT_VOICE_GENDERS[selected["voice"]],
            "female",
        )
        self.assertNotEqual(selected["voice"], "Kore")

        historical = engine._case_voice_profiles(
            case,
            "The Caller",
            recent_history=[{
                "voice_profiles": {
                    "Marta Lind": {
                        "voice": "Sulafat",
                        "style": "Stale generic English direction.",
                    }
                }
            }],
        )
        self.assertEqual(historical["Marta Lind"]["voice"], "Sulafat")
        self.assertEqual(historical["Marta Lind"]["style"], direction)

    def test_incompatible_history_is_replaced_without_mutating_saved_voice_profiles(self):
        context = creative_resources.select_theme_context(
            "33", interpretation_id="miss_marple"
        )
        character = creative_resources.character_profile_for_speaker(
            "Miss Jane Marple", context
        )
        history_key = engine._creative_voice_history_key(character, context)
        stale_profile = {
            "voice": "Sadachbia",
            "style": "Old male provisional direction.",
        }
        history = [{
            "creative_voice_profiles": {history_key: copy.deepcopy(stale_profile)}
        }]
        original_history = copy.deepcopy(history)
        case = {
            "supporting_characters": ["Miss Jane Marple"],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "Miss Jane Marple", "text": "A familiar pattern."}
                ]
            }],
        }
        profiles = engine._case_voice_profiles(
            case, "The Caller", history, context
        )
        self.assertEqual(
            creative_resources.GEMINI_PREBUILT_VOICE_GENDERS[
                profiles["Miss Jane Marple"]["voice"]
            ],
            "female",
        )
        self.assertEqual(
            profiles["Miss Jane Marple"]["style"],
            character["voice_casting"]["performance_direction"],
        )
        self.assertEqual(history, original_history)

    def test_voice_collision_alternatives_never_cross_presentation_and_reuse_when_exhausted(self):
        for presentation, direction in (
            ("male", "Adult male, measured American English."),
            ("female", "Adult woman, measured American English."),
        ):
            ranked = engine._ranked_voice_alternatives(
                "Puck", direction, vocal_presentation=presentation
            )
            self.assertTrue(ranked)
            self.assertTrue(all(
                creative_resources.GEMINI_PREBUILT_VOICE_GENDERS[voice]
                == presentation
                for voice in ranked
            ))
            self.assertLessEqual(len(ranked), 5)
            self.assertNotIn("Kore", ranked)

        speakers = [f"Male Witness {index}" for index in range(17)]
        direction = "Adult male, clear English, composed and concise."
        case = {
            "supporting_characters": speakers,
            "character_voice_directions": [
                {"speaker": speaker, "direction": direction}
                for speaker in speakers
            ],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": speaker, "text": "A short test line."}
                    for speaker in speakers
                ]
            }],
        }
        profiles = engine._case_voice_profiles(case, "The Caller")
        voices = [profiles[speaker]["voice"] for speaker in speakers]
        self.assertTrue(all(
            creative_resources.GEMINI_PREBUILT_VOICE_GENDERS[voice] == "male"
            for voice in voices
        ))
        self.assertLess(len(set(voices)), len(speakers))
        self.assertTrue(all(profiles[speaker]["style"] == direction for speaker in speakers))

    def test_private_cat_provisional_voices_match_profile_and_approved_voice_stays_fixed(self):
        private_profile = copy.deepcopy(engine.DEFAULT_PRIVATE_PROFILE)
        private_profile["cats"] = [{
            "profile_id": "private_cat_a",
            "name": "Fictional Cat One",
            "personality": "An invented, composed character.",
            "habits": "No real-world habits supplied.",
            "sex": "female",
            "voice_direction": "Mature, steady, warm delivery.",
            "voice_assignment": {
                "status": "provisional_candidate",
                "voice": "Puck",
                "style": "Mature, steady, warm delivery.",
                "owner_approved": False,
            },
        }]
        private_profile = engine.validate_private_profile(private_profile)
        context = creative_resources.select_theme_context(
            "34",
            available_private_character_ids=engine._private_profile_character_ids(
                private_profile
            ),
        )
        case = {
            "supporting_characters": ["Fictional Cat One"],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "Fictional Cat One", "text": "A fictional line."}
                ]
            }],
        }
        selected = engine._case_voice_profiles(
            case, "Fictional Cat One", creative_context=context,
            private_profile=private_profile,
        )["Fictional Cat One"]
        self.assertEqual(
            creative_resources.GEMINI_PREBUILT_VOICE_GENDERS[selected["voice"]],
            "female",
        )
        self.assertEqual(selected["style"], "Mature, steady, warm delivery.")

        private_profile["cats"][0]["voice_assignment"] = {
            "status": "owner_approved_permanent",
            "voice": "Puck",
            "style": "Owner-approved exception for this private character.",
            "vocal_presentation_exception": (
                "The owner deliberately approved this private-character voice."
            ),
            "owner_approved": True,
        }
        approved = engine._case_voice_profiles(
            case, "Fictional Cat One", creative_context=context,
            private_profile=engine.validate_private_profile(private_profile),
        )["Fictional Cat One"]
        self.assertEqual(approved["voice"], "Puck")
        self.assertEqual(
            approved["style"],
            "Owner-approved exception for this private character.",
        )

    def test_new_theme_casts_keep_interpretations_and_provisional_voices_compatible(self):
        for theme_code, interpretation_id in (
            ("28", "silent_hill_1_game"),
            ("29", "resident_evil_2"),
        ):
            with self.subTest(theme_code=theme_code):
                context = creative_resources.select_theme_context(
                    theme_code,
                    interpretation_id=interpretation_id,
                    rng=random.Random(2101),
                )
                self.assertTrue(context["characters"])
                speaking_characters = [
                    character for character in context["characters"]
                    if not character["voice_casting"]["non_speaking"]
                ]
                self.assertTrue(speaking_characters)
                self.assertTrue(all(
                    character["voice_casting"]["status"] == "provisional_candidate"
                    and interpretation_id in character["eligible_interpretations"]
                    for character in speaking_characters
                ))
                speakers = [
                    character["display_name"] for character in speaking_characters
                ]
                case = {
                    "supporting_characters": speakers,
                    "stages": [{
                        "dialogue_turns": [
                            {"speaker": speaker, "text": "A neutral test line."}
                            for speaker in speakers
                        ]
                    }],
                }
                voices = engine._case_voice_profiles(
                    case,
                    speakers[0],
                    creative_context=context,
                )
                self.assertTrue(all(
                    profile["voice"] != "Kore"
                    for speaker, profile in voices.items()
                    if speaker != engine.OPERATOR_NAME
                ))
                self.assertEqual(
                    voices,
                    engine._case_voice_profiles(
                        case,
                        speakers[0],
                        creative_context=context,
                    ),
                )
                sound = creative_resources.generation_prompt_context(context)[
                    "theme"
                ]["sound_design"]
                self.assertEqual(sound["deferred_to"], "Assignment 22")

    def test_silent_hill_and_resident_evil_casts_include_compatible_established_threats(self):
        expected = (
            ("28", "silent_hill_1_game", "harry_mason_game"),
            ("28", "silent_hill_2_game", "red_pyramid_thing_game"),
            ("28", "silent_hill_2_remake", "red_pyramid_thing_game"),
            ("28", "silent_hill_3_game", "claudia_wolf_game"),
            ("29", "resident_evil_1", "albert_wesker_game"),
            ("29", "resident_evil_2", "mr_x_game"),
            ("29", "resident_evil_3", "nemesis_game"),
            ("29", "resident_evil_4", "leon_kennedy_game"),
        )
        for theme_code, interpretation_id, expected_character_id in expected:
            with self.subTest(theme_code=theme_code, interpretation=interpretation_id):
                canonical_villains = [
                    villain
                    for villain in engine.THEMES[theme_code]["villains"]
                    if villain.get("character_id") == expected_character_id
                ]
                context = creative_resources.select_theme_context(
                    theme_code,
                    villain_name=(
                        canonical_villains[0]["name"] if canonical_villains else None
                    ),
                    interpretation_id=interpretation_id,
                    rng=random.Random(2101),
                )
                self.assertIn(expected_character_id, context["character_ids"])
                self.assertEqual(context["interpretation_id"], interpretation_id)
                self.assertTrue(all(
                    interpretation_id in character["eligible_interpretations"]
                    for character in context["characters"]
                ))

        selected_silent_hill = creative_resources.select_theme_context(
            "28",
            interpretation_id="silent_hill_2_game",
            rng=random.Random(21),
        )
        pyramid_context = creative_resources.generation_prompt_context(
            selected_silent_hill
        )
        pyramid = next(
            character
            for character in pyramid_context["selected_characters"]
            if character["character_id"] == "red_pyramid_thing_game"
        )
        self.assertEqual(pyramid["speaking_status"], "non_speaking")
        self.assertIn("never invent dialogue", " ".join(
            pyramid["character_specific_restrictions"]
        ).casefold())
        self.assertNotIn("voice", pyramid)
        quiet_case = {
            "supporting_characters": ["Pyramid Head"],
            "stages": [],
        }
        profiles = engine._case_voice_profiles(
            quiet_case,
            "The Room with No Number",
            creative_context=selected_silent_hill,
        )
        self.assertNotIn("Pyramid Head", profiles)
        speaking_case = {
            "supporting_characters": ["Pyramid Head"],
            "stages": [{
                "dialogue_turns": [{
                    "speaker": "Pyramid Head",
                    "text": "An invalid invented line.",
                }]
            }],
        }
        with self.assertRaisesRegex(ValueError, "non-speaking character"):
            engine._case_voice_profiles(
                speaking_case,
                "The Room with No Number",
                creative_context=selected_silent_hill,
            )

        for theme_code, interpretation_id, name, alias, alias_error in (
            (
                "28", "silent_hill_1_game", "Pyramid Head",
                "Red Pyramid Thing", "conflicts",
            ),
            (
                "29", "resident_evil_2", "Nemesis",
                "The Tyrant", "non-speaking character",
            ),
        ):
            context = creative_resources.select_theme_context(
                theme_code,
                interpretation_id=interpretation_id,
                rng=random.Random(2104),
            )
            for speaker, error_pattern in (
                (name, "conflicts"),
                (alias, alias_error),
            ):
                with self.subTest(speaker=speaker, interpretation=interpretation_id):
                    dialogue_case = {
                        "supporting_characters": [],
                        "stages": [{
                            "dialogue_turns": [{
                                "speaker": speaker,
                                "text": "An invalid invented line.",
                            }]
                        }],
                    }
                    with self.assertRaisesRegex(ValueError, error_pattern):
                        engine._case_voice_profiles(
                            dialogue_case,
                            "A compatible original caller",
                            creative_context=context,
                        )

        resident_evil_2 = creative_resources.select_theme_context(
            "29",
            interpretation_id="resident_evil_2",
            rng=random.Random(2105),
        )
        silent_mr_x = engine._case_voice_profiles(
            {"supporting_characters": ["Mr X"], "stages": []},
            "The Unlisted Dispatcher",
            creative_context=resident_evil_2,
        )
        self.assertNotIn("Mr X", silent_mr_x)
        with self.assertRaisesRegex(ValueError, "cannot be a dialogue speaker"):
            engine._case_voice_profiles(
                {
                    "supporting_characters": [],
                    "stages": [{
                        "dialogue_turns": [{
                            "speaker": "The Tyrant",
                            "text": "An invalid invented line.",
                        }]
                    }],
                },
                "The Unlisted Dispatcher",
                creative_context=resident_evil_2,
            )

        psychoville = creative_resources.select_theme_context(
            "24",
            interpretation_id="psychoville",
            rng=random.Random(2106),
            allow_retired=True,
        )
        self.assertIsNone(
            creative_resources.character_profile_for_speaker(
                "Edward", psychoville, include_incompatible=True
            )
        )
        original_edward = engine._case_voice_profiles(
            {
                "supporting_characters": ["Edward"],
                "stages": [{
                    "dialogue_turns": [{
                        "speaker": "Edward",
                        "text": "I am an original local, not the shopkeeper.",
                    }]
                }],
            },
            "The Local Registrar",
            creative_context=psychoville,
        )
        self.assertIn("Edward", original_edward)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            engine._case_voice_profiles(
                {
                    "supporting_characters": ["Papa Lazarou"],
                    "stages": [{
                        "dialogue_turns": [{
                            "speaker": "Papa Lazarou",
                            "text": "An incompatible universe character.",
                        }]
                    }],
                },
                "The Local Registrar",
                creative_context=psychoville,
            )
        miss_marple = creative_resources.select_theme_context(
            "33",
            interpretation_id="christie_standalone",
            rng=random.Random(2107),
        )
        with self.assertRaisesRegex(ValueError, "explicitly excluded"):
            engine._case_voice_profiles(
                {
                    "supporting_characters": ["Hercule Poirot"],
                    "stages": [],
                },
                "The Family Solicitor",
                creative_context=miss_marple,
            )

    def test_prominent_silent_hill_and_resident_evil_characters_drive_cast_weights(self):
        class CaptureChoices:
            def __init__(self):
                self.character_weights = None

            def choices(self, population, weights, k):
                if population and isinstance(population[0], dict) and "character_id" in population[0]:
                    self.character_weights = dict(zip(
                        (item["character_id"] for item in population), weights
                    ))
                return [population[0]]

        for theme_code, interpretation_id, expected in (
            (
                "28",
                "silent_hill_3_game",
                {
                    "douglas_cartland_game": 5,
                    "claudia_wolf_game": 8,
                },
            ),
            (
                "29",
                "resident_evil_1",
                {
                    "chris_redfield_game": 9,
                    "albert_wesker_game": 8,
                    "rebecca_chambers_game": 5,
                    "barry_burton_game": 5,
                },
            ),
        ):
            with self.subTest(theme_code=theme_code):
                chooser = CaptureChoices()
                creative_resources.select_theme_context(
                    theme_code,
                    interpretation_id=interpretation_id,
                    rng=chooser,
                    max_characters=2,
                )
                self.assertEqual(chooser.character_weights, expected)

    def test_cat_conspiracy_uses_only_available_private_profiles_and_voices(self):
        private_profile = copy.deepcopy(engine.DEFAULT_PRIVATE_PROFILE)
        private_profile["cats"] = [
            {
                "profile_id": "private_cat_a",
                "name": "Fictional Cat One",
                "personality": "An invented alert character.",
                "habits": "No real-world habits supplied.",
                "voice_direction": "Dry, lower-pitched British English; provisional.",
                "voice_assignment": {
                    "status": "provisional_candidate",
                    "voice": "Zephyr",
                    "style": "Dry, lower-pitched British English; provisional.",
                    "owner_approved": False,
                },
            },
            {
                "profile_id": "private_cat_b",
                "name": "Fictional Cat Two",
                "personality": "An invented inquisitive character.",
                "habits": "No real-world habits supplied.",
            },
        ]
        available = engine._private_profile_character_ids(private_profile)
        context = creative_resources.select_theme_context(
            "36",
            available_private_character_ids=available,
            rng=random.Random(2101),
        )
        self.assertEqual(set(context["character_ids"]), available)
        case = {
            "supporting_characters": ["Fictional Cat One", "Fictional Cat Two"],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "Fictional Cat One", "text": "A neutral line."},
                    {"speaker": "Fictional Cat Two", "text": "Another neutral line."},
                ]
            }],
        }
        voices = engine._case_voice_profiles(
            case,
            "Fictional Cat One",
            creative_context=context,
            private_profile=private_profile,
        )
        self.assertEqual(voices["Fictional Cat One"]["voice"], "Zephyr")
        self.assertNotEqual(voices["Fictional Cat One"]["voice"], "Kore")
        self.assertNotEqual(voices["Fictional Cat Two"]["voice"], "Kore")
        self.assertIn(
            "Fictional Cat One",
            engine._profile_prompt_context(private_profile, "36"),
        )

    def test_private_cat_profiles_are_only_selected_and_shared_when_available(self):
        with (ROOT / "mystery_phone/private_profile.example.json").open(
            encoding="utf-8"
        ) as profile_file:
            private_profile = engine.validate_private_profile(json.load(profile_file))
        unavailable = creative_resources.select_theme_context("34")
        self.assertEqual(unavailable["character_ids"], [])

        available_ids = engine._private_profile_character_ids(private_profile)
        context = creative_resources.select_theme_context(
            "34", available_private_character_ids=available_ids
        )
        self.assertEqual(set(context["character_ids"]), available_ids)
        generated = creative_resources.generation_prompt_context(context)
        self.assertCountEqual(
            generated["selected_private_character_ids"], available_ids
        )
        self.assertNotIn("Fictional Cat One", json.dumps(generated))
        self.assertIn(
            "Fictional Cat One",
            engine._profile_prompt_context(private_profile, "34"),
        )
        self.assertNotIn(
            "Fictional Cat One",
            engine._profile_prompt_context(private_profile, "31"),
        )

        cat_case = {
            "supporting_characters": ["Fictional Cat One"],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "Fictional Cat One", "text": "A fictional clue."}
                ]
            }],
        }
        profiles = engine._case_voice_profiles(
            cat_case,
            "Fictional Cat One",
            creative_context=context,
            private_profile=private_profile,
        )
        self.assertEqual(profiles["Fictional Cat One"]["voice"], "Zephyr")
        self.assertNotEqual(profiles["Fictional Cat One"]["voice"], "Kore")

        approved_profile = copy.deepcopy(private_profile)
        approved_profile["cats"][0]["voice_assignment"] = {
            "status": "owner_approved_permanent",
            "voice": "Leda",
            "style": "An owner-approved fictional audition result.",
            "owner_approved": True,
        }
        approved_profile = engine.validate_private_profile(approved_profile)
        approved_voices = engine._case_voice_profiles(
            cat_case,
            "Fictional Cat One",
            recent_history=[{
                "voice_profiles": {
                    "Fictional Cat One": {
                        "voice": "LegacyHistoryVoice",
                        "style": "An old generic historical assignment.",
                    }
                },
                "character_voice_profiles": {
                    engine._speaker_key("Fictional Cat One"): {
                        "voice": "LegacyHistoryVoice",
                        "style": "An old name-keyed assignment.",
                    }
                },
            }],
            creative_context=context,
            private_profile=approved_profile,
        )
        self.assertEqual(approved_voices["Fictional Cat One"]["voice"], "Leda")
        self.assertEqual(
            approved_voices["Fictional Cat One"]["style"],
            "An owner-approved fictional audition result.",
        )

    def test_voice_collision_remapping_preserves_character_specific_directions(self):
        case = {
            "supporting_characters": ["Witness Amber", "Witness Blue"],
            "character_voice_directions": [
                {
                    "speaker": "Witness Amber",
                    "direction": "Dry, lower-pitched English; measured and skeptical.",
                },
                {
                    "speaker": "Witness Blue",
                    "direction": "Bright, quick English; nervous but precise.",
                },
            ],
            "stages": [{
                "dialogue_turns": [
                    {"speaker": "Witness Amber", "text": "The clock stopped."},
                    {"speaker": "Witness Blue", "text": "I heard the bell."},
                ]
            }],
        }
        with patch.object(
            engine,
            "voice_profile_for_character",
            return_value={"voice": "Zephyr", "style": "Generic provisional style."},
        ):
            profiles = engine._case_voice_profiles(case, "The Caller")

        self.assertEqual(
            profiles["Witness Amber"]["style"],
            "Dry, lower-pitched English; measured and skeptical.",
        )
        self.assertEqual(
            profiles["Witness Blue"]["style"],
            "Bright, quick English; nervous but precise.",
        )
        self.assertNotEqual(
            profiles["Witness Amber"]["voice"],
            profiles["Witness Blue"]["voice"],
        )

    def test_creative_voice_history_is_scoped_to_identity_and_interpretation(self):
        brett_context = creative_resources.select_theme_context(
            "31",
            interpretation_id="holmes_jeremy_brett",
            rng=random.Random(2108),
        )
        cushing_context = creative_resources.select_theme_context(
            "31",
            interpretation_id="holmes_peter_cushing",
            rng=random.Random(2109),
        )
        mycroft = creative_resources.character_profile_for_speaker(
            "Mycroft Holmes",
            brett_context,
            include_incompatible=True,
        )
        self.assertIsNotNone(mycroft)
        brett_key = engine._creative_voice_history_key(mycroft, brett_context)
        cushing_key = engine._creative_voice_history_key(mycroft, cushing_context)
        self.assertNotEqual(brett_key, cushing_key)

        case = {
            "supporting_characters": ["Mycroft Holmes"],
            "stages": [{
                "dialogue_turns": [{
                    "speaker": "Mycroft Holmes",
                    "text": "The accounts do not balance.",
                }]
            }],
        }
        obsolete_profile = {
            "voice": "LegacyInterpretationVoice",
            "style": "A voice from a different Holmes interpretation.",
        }
        profiles = engine._case_voice_profiles(
            case,
            "The Case Caller",
            recent_history=[{
                "voice_profiles": {"Mycroft Holmes": obsolete_profile},
                "creative_voice_profiles": {brett_key: obsolete_profile},
            }],
            creative_context=cushing_context,
        )
        self.assertNotEqual(
            profiles["Mycroft Holmes"]["voice"],
            obsolete_profile["voice"],
        )


if __name__ == "__main__":
    unittest.main()
