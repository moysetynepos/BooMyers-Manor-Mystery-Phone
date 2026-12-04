import copy
import json
import random
import re
import unittest
from pathlib import Path

from mystery_phone import creative_resources, engine


ROOT = Path(__file__).resolve().parents[1]


class CreativeResourceTests(unittest.TestCase):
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
        self.assertEqual(
            creative_resources.THEME_ID_BY_DIAL_CODE,
            {**expected, "50": creative_resources.RANDOM_SURPRISE_ID},
        )
        self.assertEqual(set(engine.THEMES), set(expected))
        self.assertEqual(set(creative_resources.random_theme_candidates()), set(expected))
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
                self.assertTrue(profile["selectable"])
                expected_difficulty_codes = [
                    f"{dial_code}0{difficulty}" for difficulty in range(1, 6)
                ]
                self.assertEqual(
                    profile["difficulty_dial_codes"], expected_difficulty_codes
                )
                self.assertTrue(all(
                    engine._is_new_game_code(code)
                    for code in expected_difficulty_codes
                ))
                self.assertFalse(set(expected_difficulty_codes) & command_codes)
                self.assertTrue(set(expected_difficulty_codes).issubset(
                    engine.RESERVED_CODES
                ))
                context = creative_resources.select_theme_context(
                    dial_code, rng=random.Random(2101)
                )
                self.assertEqual(context["theme_id"], theme_id)
                self.assertTrue(context["interpretation_id"])

    def test_all_theme_difficulty_codes_preserve_old_mappings_and_exclusions(self):
        for theme_id, profile in creative_resources.THEME_PROFILES.items():
            with self.subTest(theme_id=theme_id):
                self.assertEqual(len(profile["difficulty_dial_codes"]), 5)
                self.assertTrue(profile["selectable"])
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
            for dial_code in profile["difficulty_dial_codes"]
        } | set(creative_resources.RANDOM_SURPRISE_PROFILE["difficulty_dial_codes"])
        system_and_easter_egg_codes = {
            "0000", "0001", "0101", "0202", "0303",
            "0404", "0505", "9999", *engine.EASTER_EGGS,
        }
        self.assertEqual(len(all_selectable_codes), 130)
        self.assertFalse(all_selectable_codes & system_and_easter_egg_codes)
        self.assertTrue(all(
            re.fullmatch(r"\d{4}", code)
            and engine._is_new_game_code(code)
            and code in engine.RESERVED_CODES
            for code in all_selectable_codes
        ))
        self.assertTrue(all(
            creative_resources.THEME_ID_BY_DIAL_CODE.get(theme_code)
            for theme_code in creative_resources.THEME_ID_BY_DIAL_CODE
        ))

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
            "21", rng=chooser, max_characters=1
        )
        self.assertEqual(context["interpretation_id"], "treasure_island")
        self.assertEqual(context["character_ids"], ["long_john_silver"])
        self.assertEqual(
            chooser.character_weights,
            {"long_john_silver": 8, "captain_flint": 7},
        )
        for character in context["characters"]:
            self.assertIn(
                context["interpretation_id"],
                character["eligible_interpretations"],
            )

    def test_theme_exclusions_and_interpretations_are_in_selected_context(self):
        league = creative_resources.select_theme_context(
            "24", villain_name="Papa Lazarou"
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
            "32", villain_name="James Gillies"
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
                    "heather_mason_game": 10,
                    "douglas_cartland_game": 5,
                    "claudia_wolf_game": 8,
                },
            ),
            (
                "29",
                "resident_evil_1",
                {
                    "jill_valentine_game": 9,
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
                    max_characters=1,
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
            creative_context=context,
            private_profile=approved_profile,
        )
        self.assertEqual(approved_voices["Fictional Cat One"]["voice"], "Leda")


if __name__ == "__main__":
    unittest.main()
