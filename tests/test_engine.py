import copy
import base64
import http.client
import io
import json
import socket
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine


ROOT = Path(__file__).resolve().parents[1]


def valid_case(answers=None, stage_count=5):
    answers = answers or [f"{3000 + index * 10:04d}" for index in range(stage_count)]
    stages = []
    for index, answer in enumerate(answers, start=1):
        first_turn = " ".join(["The clue reveals a number."] * 8)
        second_turn = " ".join(["I have checked the details."] * 8)
        style = engine.PUZZLE_STYLES[(index - 1) % len(engine.PUZZLE_STYLES)]
        reasoning_pattern = engine.PUZZLE_REASONING_PATTERNS[
            (index - 1) % len(engine.PUZZLE_REASONING_PATTERNS)
        ]
        stages.append({
            "stage": index,
            "puzzle_style": style,
            "reasoning_pattern": reasoning_pattern,
            "answer": answer,
            "solvability_proof": f"The spoken clue derives the four digits {answer}.",
            "earlier_clue_dependencies": (
                [1] if style == "cross_stage_deduction" and index > 1 else []
            ),
            "dialogue_turns": [
                {"speaker": "William Murdoch", "text": first_turn},
                {"speaker": "Julia Ogden", "text": second_turn},
            ],
            "recap": "Remember the four details in the caller's story.",
            "hints": ["Listen for the numbers.", "Use the numbers in order.", "Write all four digits down."],
            "wrong_reactions": ["The villain grows more impatient."] * 4,
        })
    return {
        "case_title": "The Test Case",
        "case_summary": "A caller reports a troubling disappearance at the manor.",
        "supporting_characters": ["William Murdoch", "Julia Ogden"],
        "character_voice_directions": [
            {
                "speaker": "William Murdoch",
                "direction": "Educated Canadian English; precise, measured, and observant.",
            },
            {
                "speaker": "Julia Ogden",
                "direction": "Educated Canadian English; composed, clear, and assured.",
            },
        ],
        "operator_intro": "Good evening.",
        "stages": stages,
        "victory_operator": "Well done.",
        "victory_caller": "You solved the case.",
        "bad_ending_villain": "The villain escapes.",
        "failure_endings": [
            "The villain escapes by train.",
            "The villain seals the manor gates.",
            "The villain takes over the switchboard.",
        ],
    }


def valid_review(case):
    return {
        "stages": [
            {
                "stage": stage["stage"],
                "answer": stage["answer"],
                "independent_reasoning": "The stated clues support this four-digit conclusion.",
                "alternative_answers": [],
                "reviewed_difficulty": 1,
                "answer_follows": True,
                "sufficient_information": True,
                "unique_solution": True,
                "explanation_matches": True,
                "internally_consistent": True,
                "spoken_only": True,
                "fair_reasoning": True,
                "method_discoverable": True,
                "wording_unambiguous": True,
                "difficulty_appropriate": True,
                "too_easy_for_level": False,
                "solution_revealed": False,
                "hints_progressive": True,
                "hints_consistent": True,
                "hints_no_future_information": True,
                "hints_audio_clear": True,
                "audio_clear": True,
                "declared_dependencies_supported": True,
                "earlier_clues_recoverable": True,
                "reasoning_pattern_accurate": True,
                "mechanism_variety_appropriate": True,
                "climax_appropriate": True,
                "issues": [],
            }
            for stage in case["stages"]
        ]
    }


def tts_response(pcm_frames):
    response_audio = io.BytesIO()
    with wave.open(response_audio, "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(24000)
        audio_file.writeframes(pcm_frames)
    return {
        "candidates": [{
            "content": {
                "parts": [{
                    "inlineData": {
                        "data": base64.b64encode(response_audio.getvalue()).decode("ascii")
                    }
                }]
            }
        }]
    }


def legacy_case(answers=None, stage_count=5):
    case = valid_case(answers, stage_count)
    for stage in case["stages"]:
        stage.pop("dialogue_turns")
        stage["caller_speech"] = " ".join(["The clue reveals a number."] * 16)
    return case


def active_state(case, theme_code="11", difficulty=1):
    profile = engine.DIFFICULTY_PROFILES[difficulty]
    return {
        "active": True,
        "theme_code": theme_code,
        "theme_name": engine.THEMES[theme_code]["name"],
        "difficulty": difficulty,
        "difficulty_name": profile["name"],
        "stage_count": len(case["stages"]),
        "max_lives": profile["lives"],
        "lives_left": profile["lives"],
        "current_stage": 0,
        "hint_index": 0,
        "villain_name": engine.THEMES[theme_code]["villains"][0]["name"],
        "case": case,
    }


class MysteryEngineTests(unittest.TestCase):
    def setUp(self):
        experimental_patcher = patch.dict(
            "os.environ",
            {"MYSTERY_EXPERIMENTAL_GENERATION_ENABLED": "true"},
        )
        experimental_patcher.start()
        self.addCleanup(experimental_patcher.stop)
        route_patcher = patch.object(
            engine, "handle_dial", engine.handle_dial_experimental
        )
        route_patcher.start()
        self.addCleanup(route_patcher.stop)
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.base_patcher = patch.object(engine, "BASE_DIR", self.temporary_directory.name)
        self.media_patcher = patch.object(engine, "MEDIA_DIR", self.temporary_directory.name)
        self.output_patcher = patch.object(
            engine, "OUTPUT_WAV", str(Path(self.temporary_directory.name) / "last_call.wav")
        )
        self.fallback_patcher = patch.object(
            engine,
            "FALLBACK_TXT",
            str(Path(self.temporary_directory.name) / "last_fallback.txt"),
        )
        self.base_patcher.start()
        self.media_patcher.start()
        self.output_patcher.start()
        self.fallback_patcher.start()
        self.addCleanup(self.base_patcher.stop)
        self.addCleanup(self.media_patcher.stop)
        self.addCleanup(self.output_patcher.stop)
        self.addCleanup(self.fallback_patcher.stop)
        with wave.open(engine.OUTPUT_WAV, "wb") as audio_file:
            audio_file.setnchannels(1)
            audio_file.setsampwidth(2)
            audio_file.setframerate(8000)
            audio_file.writeframes(b"\x00\x00" * 80)

    def write_synthetic_audio(self, *args, **kwargs):
        output_path = kwargs.get("output_wav", engine.OUTPUT_WAV)
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(output_path), "wb") as audio_file:
            audio_file.setnchannels(1)
            audio_file.setsampwidth(2)
            audio_file.setframerate(8000)
            audio_file.writeframes(b"\x01\x00" * 800)

    def test_existing_creative_catalogues_are_preserved(self):
        self.assertEqual(len(engine.THEMES), 25)
        self.assertEqual(len(engine.EASTER_EGGS), 6)
        self.assertEqual(len(engine.DIFFICULTY_PROFILES), 5)
        self.assertEqual(
            [engine.DIFFICULTY_PROFILES[level]["name"] for level in range(1, 6)],
            [
                "Level 1 — Easy",
                "Level 2 — Casual",
                "Level 3 — Moderate",
                "Level 4 — Hard",
                "Level 5 — Expert",
            ],
        )
        self.assertEqual(
            [engine.DIFFICULTY_PROFILES[level]["solving_time"] for level in range(1, 6)],
            [
                "about 30 seconds to 2 minutes",
                "about 1 to 3 minutes",
                "about 2 to 5 minutes",
                "about 3 to 8 minutes",
                "about 5 to 12 minutes",
            ],
        )
        self.assertEqual(set(engine.THEMES), {
            "11", "12", "13", "21", "22", "23", "24", "25",
            "26", "27", "28", "29", "31", "32", "33", "34",
            "35", "36", "41", "42", "43", "44", "45", "46", "47",
        })
        self.assertTrue(all(len(theme["villains"]) >= 5 for theme in engine.THEMES.values()))
        for villains in engine.ADDITIONAL_VILLAINS.values():
            self.assertTrue(all(
                villain["motivation"] and villain["escalation"] and villain["bad_ending"]
                for villain in villains
            ))
            self.assertEqual(len({villain["motivation"] for villain in villains}), len(villains))
        self.assertIn("Black Dog", {v["name"] for v in engine.THEMES["21"]["villains"]})
        self.assertIn("John Clay", {v["name"] for v in engine.THEMES["31"]["villains"]})
        self.assertIn("Leslie Garland", {v["name"] for v in engine.THEMES["32"]["villains"]})
        self.assertIn("Harlan Orgill", {v["name"] for v in engine.THEMES["32"]["villains"]})

    def test_random_theme_selection_uses_the_existing_theme_catalogue(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine.random, "choice", return_value="11"),
                patch.object(engine.random, "choices", return_value=[engine.THEMES["11"]["villains"][0]]),
                patch.object(
                    engine, "gemini_text_json",
                    side_effect=[valid_case(), valid_review(valid_case())],
                ),
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(Path(directory) / "case_state.json")),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
            ):
                state = engine.generate_full_case("50", 1, "test-key", stage_count=5)
            self.assertEqual(state["theme_code"], "11")

    def test_random_surprise_can_select_new_theme_without_recursion(self):
        case = valid_case()
        review = valid_review(case)
        for stage_review in review["stages"]:
            stage_review["reviewed_difficulty"] = 3
        selected_villain = engine.THEMES["29"]["villains"][0]
        selected_variant = next(
            variant
            for variant in engine.creative_resources.THEME_PROFILES[
                "resident_evil"
            ]["variants"]
            if variant["interpretation_id"]
            == selected_villain["interpretation_id"]
        )
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine.random, "choice", return_value="29") as selector,
                patch.object(engine.random, "choices", return_value=[selected_villain]),
                patch.object(
                    engine.creative_resources,
                    "select_theme_variant",
                    return_value=selected_variant,
                ),
                patch.object(
                    engine, "gemini_text_json",
                    side_effect=[case, review],
                ),
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(Path(directory) / "case_state.json")),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
            ):
                state = engine.generate_full_case(
                    "50", 3, "test-key", stage_count=5
                )
        self.assertEqual(state["theme_code"], "29")
        self.assertEqual(state["difficulty"], 3)
        self.assertEqual(state["case"]["creative_selection"]["theme_id"], "resident_evil")
        selector.assert_called_once_with(list(engine.THEMES.keys()))

    def test_story_generation_prompt_preserves_personalization_formatting(self):
        for theme_code in engine.THEMES:
            with self.subTest(theme_code=theme_code), tempfile.TemporaryDirectory() as directory:
                case = valid_case()
                villain_index = 1 if theme_code == "23" else 0
                selected_villain = engine.THEMES[theme_code]["villains"][villain_index]
                theme_id = engine.creative_resources.THEME_ID_BY_DIAL_CODE[
                    theme_code
                ]
                preferred_variant = engine.creative_resources.VILLAIN_VARIANT_PREFERENCES.get(
                    theme_id, {}
                ).get(selected_villain["name"])
                variant_id = (
                    selected_villain.get("interpretation_id")
                    or preferred_variant
                    or engine.creative_resources.THEME_PROFILES[theme_id][
                        "variants"
                    ][0]["interpretation_id"]
                )
                selected_variant = next(
                    variant
                    for variant in engine.creative_resources.THEME_PROFILES[
                        theme_id
                    ]["variants"]
                    if variant["interpretation_id"] == variant_id
                )
                with (
                    patch.object(
                        engine.creative_resources,
                        "select_theme_variant",
                        return_value=selected_variant,
                    ),
                    patch.object(
                        engine.random,
                        "choices",
                        return_value=[selected_villain],
                    ),
                    patch.object(
                        engine,
                        "gemini_text_json",
                        side_effect=[case, valid_review(case)],
                    ) as generator,
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(Path(directory) / "case_state.json")),
                    patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                    patch.object(
                        engine,
                        "_recent_case_history",
                        return_value=[{
                            "case_id": "previous-case",
                            "theme_name": "A prior test",
                            "reasoning_patterns": ["linked_numeric_relations"],
                        }],
                    ),
                ):
                    state = engine.generate_full_case(
                        theme_code, 1, "test-key", stage_count=5,
                    )

                prompt = generator.call_args_list[0].args[0]
                self.assertEqual(
                    state["case"]["creative_selection"]["theme_id"],
                    engine.creative_resources.THEME_ID_BY_DIAL_CODE[theme_code],
                )
                self.assertIn("LIVES PER CLUE: 5", prompt)
                self.assertIn("PRIVATE PERSONALIZATION CONTEXT", prompt)
                self.assertIn("SELECTED LOCAL CREATIVE RESOURCES", prompt)
                self.assertIn('"creative_bible_version"', prompt)
                self.assertIn("The Operator", prompt)
                self.assertIn("Never provide her real identity, biography, origin", prompt)
                self.assertIn("Do not make every character British", prompt)
                self.assertIn("character_voice_directions", prompt)
                self.assertIn("never read them aloud", prompt)
                self.assertIn("dialogue_turns", prompt)
                self.assertIn("aim for 70 to 130 spoken words", prompt)
                self.assertIn("hard limit is 50 to 200", prompt)
                self.assertIn("shorter or longer scene", prompt)
                self.assertIn("Do not pad scenes", prompt)
                self.assertIn("Every stage MUST use a different answer", prompt)
                self.assertIn("numbered 1 through 5 in order", prompt)
                self.assertIn("three distinct, varied failure_endings", prompt)
                self.assertIn("VALIDATED DIFFICULTY CALIBRATION REFERENCES", prompt)
                self.assertIn("Reasoning-pattern definitions", prompt)
                self.assertIn("reasoning_pattern", prompt)
                self.assertIn("Level 5 actual difficulty", prompt)
                self.assertIn("contradictory constraints", prompt)
                self.assertIn("complexity must never come at the expense of correctness", prompt)
                normalized_prompt = " ".join(prompt.split())
                self.assertIn(
                    "Even after the third hint, the player must perform one "
                    "meaningful final inference or action",
                    normalized_prompt,
                )
                self.assertIn(
                    "Earlier-stage answers may be recalled when needed to "
                    "recover a clue",
                    normalized_prompt,
                )
                self.assertIn("current stage's player-visible clue or recap", prompt)
                self.assertIn("recent_reasoning_patterns", prompt)
                self.assertIn("linked_numeric_relations", prompt)
                for level in range(1, 6):
                    self.assertIn(f"[{level} —", prompt)
                self.assertNotIn("Fictional Resident One", prompt)
                self.assertNotIn("Placeholder House", prompt)
                self.assertEqual(generator.call_count, 2)
                review_prompt = generator.call_args_list[1].args[0]
                self.assertNotIn("creative_bible_version", review_prompt)
                self.assertNotIn("creative_selection", review_prompt)
                self.assertNotIn("character_voice_directions", review_prompt)

    def test_new_themes_enter_the_opt_in_modular_pipeline_with_selected_resources(self):
        new_themes = {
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
        modular_case = {
            "case_title": "Offline modular integration fixture",
            "case_summary": "An invented fixture for theme-routing tests.",
            "supporting_characters": ["Fixture Caller"],
            "story_foundation": {
                "opposing_force": {"name": "Fixture Opposition"},
                "characters": [],
            },
            "stages": [
                {
                    "stage": stage,
                    "dialogue_turns": [{
                        "speaker": "Fixture Caller",
                        "text": "A neutral synthetic caller line.",
                    }],
                }
                for stage in range(1, 6)
            ],
        }
        for dial_code, theme_id in new_themes.items():
            with self.subTest(theme=theme_id):
                with (
                    patch.object(engine, "load_state", return_value=None),
                    patch.object(engine, "_recent_case_history", return_value=[]),
                    patch.object(
                        engine, "load_private_profile",
                        return_value=engine.DEFAULT_PRIVATE_PROFILE,
                    ),
                    patch.object(
                        engine.modular_generation,
                        "generate_modular_case",
                        return_value=copy.deepcopy(modular_case),
                    ) as modular_request,
                ):
                    state = engine.generate_full_case(
                        dial_code,
                        2,
                        "offline-test-key",
                        stage_count=5,
                        persist_active=False,
                        generation_path="modular_experimental",
                    )
                self.assertEqual(state["theme_code"], dial_code)
                self.assertEqual(
                    state["case"]["creative_selection"]["theme_id"], theme_id
                )
                context = modular_request.call_args.kwargs["creative_context"]
                self.assertEqual(context["theme"]["theme_id"], theme_id)
                self.assertEqual(modular_request.call_args.kwargs["difficulty"], 2)
                self.assertEqual(len(state["case"]["stages"]), 5)

    def test_character_voice_direction_metadata_is_separate_and_complete(self):
        case = valid_case()
        engine.validate_case_data(
            case,
            max_lives=5,
            require_character_voice_directions=True,
        )
        self.assertIn("character_voice_directions", case)
        case["character_voice_directions"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete or duplicated"):
            engine.validate_case_data(
                case,
                max_lives=5,
                require_character_voice_directions=True,
            )

        case = valid_case()
        case["stages"][0]["production_directions"] = {
            "performance": [{
                "speaker": "William Murdoch",
                "direction": "Non-spoken cue: measured delivery, then rising urgency.",
            }],
            "atmosphere": ["Optional, original room tone; keep all clues intelligible."],
        }
        engine.validate_case_data(case, max_lives=5)
        case["stages"][0]["production_directions"]["performance"][0]["direction"] = ""
        with self.assertRaisesRegex(ValueError, "stage production directions"):
            engine.validate_case_data(case, max_lives=5)

    def test_christmas_generation_keeps_its_dialogue_prompt_and_validator_bounds(self):
        case = valid_case()
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(
                    engine.random,
                    "choices",
                    return_value=[engine.THEMES["11"]["villains"][0]],
                ),
                patch.object(
                    engine,
                    "gemini_text_json",
                    side_effect=[case, valid_review(case)],
                ) as generator,
                patch.object(
                    engine, "validate_case_data", wraps=engine.validate_case_data
                ) as validator,
                patch.object(engine, "BASE_DIR", directory),
                patch.object(
                    engine, "STATE_FILE", str(Path(directory) / "case_state.json")
                ),
                patch.object(
                    engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")
                ),
                patch.dict(
                    engine.os.environ,
                    {"MYSTERY_GENERATION_PIPELINE": "modular_experimental"},
                ),
            ):
                engine.generate_full_case(
                    "11",
                    1,
                    "test-key",
                    stage_count=5,
                    persist_active=False,
                    christmas=True,
                )

        prompt = generator.call_args_list[0].args[0]
        self.assertIn("must contain 50 to 80 spoken words", prompt)
        self.assertIn("Every stage must meet the adult Level 1", prompt)
        self.assertIn("final puzzle may reach Level 2", prompt)
        self.assertIn("no puzzle may exceed Level 2", prompt)
        self.assertIn("[1 —", prompt)
        self.assertIn("[2 —", prompt)
        self.assertNotIn("[5 —", prompt)
        self.assertNotIn("aim for 70 to 130 spoken words", prompt)
        self.assertEqual(validator.call_args.kwargs["min_dialogue_words"], 50)
        self.assertEqual(validator.call_args.kwargs["max_dialogue_words"], 80)
        self.assertEqual(validator.call_args.kwargs["difficulty"], 1)
        self.assertTrue(validator.call_args.kwargs["christmas"])
        self.assertTrue(validator.call_args.kwargs["require_puzzle_metadata"])
        review_prompt = generator.call_args_list[1].args[0]
        self.assertIn("fair challenge appropriate to the climax", review_prompt)
        for stage in case["stages"]:
            self.assertNotIn(stage["answer"], review_prompt)
            self.assertNotIn(stage["solvability_proof"], review_prompt)
        self.assertEqual(generator.call_count, 2)

    def test_christmas_opening_uses_available_residents_without_forcing_cats(self):
        with patch.object(
            engine,
            "load_private_profile",
            return_value=engine.DEFAULT_PRIVATE_PROFILE,
        ):
            generic_opening = engine.christmas_opening_text()
        self.assertIn("Players, if you please", generic_opening)
        self.assertNotIn("Resident One", generic_opening)
        self.assertNotIn("manor cats", generic_opening)

        profile = copy.deepcopy(engine.DEFAULT_PRIVATE_PROFILE)
        profile["residents"] = [
            {"name": "Fictional Resident One"},
            {"name": "Fictional Resident Two"},
        ]
        profile["cats"] = [
            {"name": "Fictional Cat One"},
            {"name": "Fictional Cat Two"},
        ]
        with patch.object(engine, "load_private_profile", return_value=profile):
            personalized_opening = engine.christmas_opening_text()
        self.assertLess(
            personalized_opening.index("Fictional Resident One"),
            personalized_opening.index("Fictional Resident Two"),
        )
        self.assertNotIn("Fictional Cat One", personalized_opening)
        self.assertNotIn("Fictional Cat Two", personalized_opening)

    def test_modular_generation_is_opt_in_and_restricted_to_five_stages(self):
        with patch.dict(engine.os.environ, {}, clear=True):
            self.assertEqual(
                engine._configured_generation_path(None, christmas=False),
                "production",
            )
            with patch.dict(
                engine.os.environ,
                {"MYSTERY_GENERATION_PIPELINE": "modular_experimental"},
                clear=True,
            ):
                with patch.object(
                    engine,
                    "_generate_modular_case_state",
                    return_value={"pipeline": "modular"},
                ) as generator:
                    state = engine.generate_full_case(
                        "11", 3, "test-key", stage_count=5
                    )
                self.assertEqual(state, {"pipeline": "modular"})
                generator.assert_called_once_with(
                    "11",
                    engine.THEMES["11"],
                    3,
                    engine.DIFFICULTY_PROFILES[3],
                    "test-key",
                    True,
                    selected_creative_context=None,
                    selected_private_profile=None,
                )
                with self.assertRaisesRegex(
                    ValueError, "supports exactly five stages"
                ):
                    engine.generate_full_case(
                        "11", 3, "test-key", stage_count=6
                    )

        with self.assertRaisesRegex(
            ValueError, "only supports production generation"
        ):
            engine.generate_full_case(
                "11",
                1,
                "test-key",
                christmas=True,
                generation_path="modular_experimental",
            )

    def test_complete_case_and_puzzle_review_share_gemini_38_medium_config(self):
        case = valid_case()
        review = valid_review(case)
        responses = [
            {
                "candidates": [{
                    "content": {"parts": [{"text": json.dumps(case)}]},
                    "finishReason": "STOP",
                }],
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "candidatesTokenCount": 200,
                    "thoughtsTokenCount": 50,
                    "totalTokenCount": 350,
                },
            },
            {
                "candidates": [{
                    "content": {"parts": [{"text": json.dumps(review)}]},
                    "finishReason": "STOP",
                }],
                "usageMetadata": {
                    "promptTokenCount": 80,
                    "candidatesTokenCount": 40,
                    "thoughtsTokenCount": 20,
                    "totalTokenCount": 140,
                },
            },
        ]
        requests = []

        def fake_api_post(model, payload, api_key, timeout=55):
            requests.append((model, payload, api_key, timeout))
            return responses.pop(0)

        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(
                    engine.random,
                    "choices",
                    return_value=[engine.THEMES["11"]["villains"][0]],
                ),
                patch.object(engine, "api_post", side_effect=fake_api_post),
                self.assertLogs(engine.LOGGER, level="INFO") as request_logs,
            ):
                state = engine.generate_full_case(
                    "11", 1, "test-key", stage_count=5
                )
                saved_state = engine.load_state()

        self.assertEqual(len(requests), 2)
        self.assertEqual([request[0] for request in requests], [
            "gemini-3.8-flash",
            "gemini-3.8-flash",
        ])
        for _model, payload, _api_key, timeout in requests:
            self.assertEqual(
                payload["generationConfig"]["thinkingConfig"],
                {"thinkingLevel": "medium"},
            )
            self.assertEqual(
                payload["generationConfig"]["maxOutputTokens"],
                engine.STORY_MAX_OUTPUT_TOKENS,
            )
            self.assertEqual(timeout, 120)
        self.assertEqual(
            requests[0][1]["generationConfig"]["responseMimeType"],
            "application/json",
        )
        self.assertIn(
            "independent adult-puzzle editor",
            requests[1][1]["contents"][0]["parts"][0]["text"],
        )
        review_prompt = requests[1][1]["contents"][0]["parts"][0]["text"]
        for stage in case["stages"]:
            self.assertNotIn(stage["answer"], review_prompt)
            self.assertNotIn(stage["solvability_proof"], review_prompt)
        for spoiler in (
            case["case_title"],
            case["case_summary"],
            case["victory_operator"],
            case["victory_caller"],
            case["bad_ending_villain"],
            *case["failure_endings"],
        ):
            self.assertNotIn(spoiler, review_prompt)
        self.assertIn("previously_available_clues", review_prompt)
        self.assertIn("traditional dial-letter mapping", review_prompt)
        self.assertIn("answer-blind workflow by instruction and ordering", review_prompt)
        normalized_review_prompt = " ".join(review_prompt.split())
        self.assertIn(
            "already presented in the answer order",
            normalized_review_prompt,
        )
        self.assertIn(
            "across multiple hints or clauses",
            normalized_review_prompt,
        )
        self.assertLess(
            review_prompt.index("Independent-solving input"),
            review_prompt.index("Post-solve audit"),
        )
        solve_input = review_prompt.split(
            "Post-solve audit", maxsplit=1
        )[0].split("Independent-solving input", maxsplit=1)[1]
        self.assertNotIn(case["stages"][0]["hints"][0], solve_input)
        self.assertNotIn(case["stages"][0]["reasoning_pattern"], solve_input)
        self.assertIn("purpose=story_generation", "\n".join(request_logs.output))
        self.assertIn("purpose=puzzle_review", "\n".join(request_logs.output))
        self.assertIn("token_usage=", "\n".join(request_logs.output))
        self.assertNotIn("The Test Case", "\n".join(request_logs.output))
        self.assertNotIn("test-key", "\n".join(request_logs.output))
        self.assertTrue(state["active"])
        self.assertEqual(state["stage_count"], 5)
        self.assertEqual(saved_state, state)

    def test_easter_egg_text_requests_keep_their_existing_configuration(self):
        response = {
            "candidates": [{
                "content": {"parts": [{"text": "The caller has a message."}]}
            }]
        }
        with patch.object(engine, "api_post", return_value=response) as post:
            self.assertEqual(
                engine.gemini_text_plain("A short story prompt.", "test-key"),
                "The caller has a message.",
            )

        model, payload, api_key = post.call_args.args
        self.assertEqual(model, engine.EASTER_EGG_TEXT_MODEL)
        self.assertEqual(api_key, "test-key")
        self.assertEqual(
            payload["generationConfig"]["thinkingConfig"],
            {"thinkingLevel": engine.EASTER_EGG_THINKING_LEVEL},
        )
        self.assertEqual(
            post.call_args.kwargs["timeout"],
            engine.EASTER_EGG_REQUEST_TIMEOUT_SECONDS,
        )

    def test_gemini_text_config_rejects_unsupported_model_level_and_timeouts(self):
        config = engine.GeminiTextConfig(
            "gemini-3.8-flash", "medium", 120
        )
        self.assertEqual(config, engine.DEFAULT_GEMINI_TEXT_CONFIG)
        for values in (
            ("gemini-3.5-flash-lite", "medium", 120),
            ("gemini-3.8-flash", "minimal", 120),
            ("gemini-3.8-flash", "medium", 29),
            ("gemini-3.8-flash", "medium", 301),
            ("gemini-3.8-flash", "medium", True),
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                engine.GeminiTextConfig(*values)

    def test_gemini_text_request_honours_a_bounded_stage_timeout(self):
        response = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": '{"ok": true}'}]},
            }]
        }
        with patch.object(engine, "api_post", return_value=response) as post:
            self.assertEqual(
                engine.gemini_text_json(
                    "safe prompt",
                    "test-key",
                    request_purpose="story_generation",
                    request_timeout_seconds=45,
                ),
                {"ok": True},
            )
        self.assertEqual(post.call_args.kwargs["timeout"], 45)
        with self.assertRaises(ValueError):
            engine.gemini_text_json(
                "safe prompt",
                "test-key",
                request_purpose="story_generation",
                request_timeout_seconds=301,
            )

    def test_api_post_uses_key_header_and_classifies_timeouts_without_url_secrets(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"candidates":[]}'

        with patch.object(
            engine.urllib.request, "urlopen", return_value=FakeResponse()
        ) as urlopen:
            self.assertEqual(
                engine.api_post(
                    "gemini-3.8-flash",
                    {"contents": []},
                    "private-api-key",
                    timeout=120,
                ),
                {"candidates": []},
            )
        request = urlopen.call_args.args[0]
        self.assertNotIn("private-api-key", request.full_url)
        self.assertEqual(
            request.get_header("X-goog-api-key"), "private-api-key"
        )
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 120)

        with patch.object(
            engine.urllib.request,
            "urlopen",
            side_effect=engine.urllib.error.URLError(socket.timeout()),
        ):
            with self.assertRaises(engine.GeminiRequestError) as raised:
                engine.api_post(
                    "gemini-3.8-flash", {}, "private-api-key", timeout=120
                )
        self.assertEqual(raised.exception.category, "timeout")

        quota_error = engine.urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/test",
            429,
            "Too Many Requests",
            None,
            io.BytesIO(b"private provider response"),
        )
        with patch.object(
            engine.urllib.request, "urlopen", side_effect=quota_error
        ):
            with self.assertRaises(engine.GeminiRequestError) as raised:
                engine._api_post_once(
                    engine.TTS_PRIMARY_MODEL,
                    {},
                    "private-api-key",
                    timeout=45,
                )
        self.assertEqual(raised.exception.category, "quota_limit")
        self.assertEqual(raised.exception.status_code, 429)

    def test_api_post_has_a_wall_clock_deadline_and_bounds_lingering_requests(self):
        started = threading.Event()
        release = threading.Event()

        def slow_request(*_args, **_kwargs):
            started.set()
            release.wait()
            return {"candidates": []}

        with patch.object(engine, "_api_post_once", side_effect=slow_request):
            request_started = time.monotonic()
            try:
                with self.assertRaises(engine.GeminiRequestError) as raised:
                    engine.api_post(
                        "gemini-3.8-flash", {}, "test-key", timeout=0.02
                    )
                self.assertEqual(raised.exception.category, "timeout")
                self.assertTrue(started.wait(0.5))
                self.assertLess(time.monotonic() - request_started, 0.5)

                with self.assertRaises(engine.GeminiRequestError) as busy:
                    engine.api_post(
                        "gemini-3.8-flash", {}, "test-key", timeout=0.02
                    )
                self.assertEqual(busy.exception.category, "request_in_progress")
            finally:
                release.set()

        self.assertTrue(engine.GEMINI_REQUEST_SLOT.acquire(timeout=1))
        engine.GEMINI_REQUEST_SLOT.release()

    def test_provider_error_reason_is_bounded_and_raw_body_is_not_retained(self):
        body = json.dumps({
            "error": {
                "status": "private-user@example.invalid",
                "message": "Synthetic private provider detail.",
            }
        }).encode("utf-8")
        provider_error = engine.urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/test",
            400,
            "Bad Request",
            None,
            io.BytesIO(body),
        )
        with patch.object(
            engine.urllib.request, "urlopen", side_effect=provider_error
        ):
            with self.assertRaises(engine.GeminiRequestError) as raised:
                engine._api_post_once(
                    "gemini-3.8-flash",
                    {},
                    "private-api-key",
                    timeout=45,
                )

        self.assertEqual(raised.exception.status_code, 400)
        self.assertIsNone(raised.exception.provider_reason)
        self.assertNotIn("private-user", repr(raised.exception.__dict__))
        self.assertNotIn("Synthetic private", repr(raised.exception.__dict__))

    def test_gemini_text_json_reports_sanitized_response_failures(self):
        cases = (
            (
                engine.GeminiRequestError("network_error"),
                "network_error",
            ),
            (
                {
                    "candidates": [{
                        "finishReason": "MAX_TOKENS",
                        "content": {"parts": [{"text": '{"private":"answer"'}]},
                    }],
                    "usageMetadata": {
                        "promptTokenCount": 12,
                        "candidatesTokenCount": 4,
                        "thoughtsTokenCount": 9,
                        "totalTokenCount": 25,
                    },
                },
                "response_output_truncated",
            ),
            (
                {
                    "candidates": [{
                        "finishReason": "STOP",
                        "content": {"parts": [{"text": "{broken json"}]},
                    }]
                },
                "response_json_invalid",
            ),
            ({"candidates": []}, "response_shape_invalid"),
        )
        for response, category in cases:
            with self.subTest(category=category):
                with (
                    patch.object(
                        engine,
                        "api_post",
                        side_effect=response
                        if isinstance(response, engine.GeminiRequestError)
                        else None,
                        return_value=(
                            None
                            if isinstance(response, engine.GeminiRequestError)
                            else response
                        ),
                    ),
                    self.assertLogs(engine.LOGGER, level="WARNING") as logs,
                ):
                    with self.assertRaises(engine.GeminiRequestError) as raised:
                        engine.gemini_text_json(
                            "private prompt",
                            "private-api-key",
                            request_purpose="puzzle_review",
                        )
                self.assertEqual(raised.exception.category, category)
                log_text = "\n".join(logs.output)
                self.assertIn(category, log_text)
                self.assertIn("purpose=puzzle_review", log_text)
                self.assertNotIn("private prompt", log_text)
                self.assertNotIn("private-api-key", log_text)
                self.assertNotIn("private", log_text)
                if category == "response_output_truncated":
                    self.assertIn("'prompt': 12", log_text)

    def test_api_post_rejects_provider_errors_and_invalid_provider_json_safely(self):
        for status_code, category in ((503, "provider_error"), (504, "provider_timeout")):
            with self.subTest(status_code=status_code):
                with patch.object(
                    engine.urllib.request,
                    "urlopen",
                    side_effect=engine.urllib.error.HTTPError(
                        "https://generativelanguage.googleapis.com/test",
                        status_code,
                        "private provider message",
                        {},
                        None,
                    ),
                ):
                    with self.assertRaises(engine.GeminiRequestError) as raised:
                        engine.api_post(
                            "gemini-3.8-flash", {}, "private-api-key"
                        )
                self.assertEqual(raised.exception.category, category)
                self.assertEqual(raised.exception.status_code, status_code)
                self.assertNotIn("private", str(raised.exception))

        class InvalidJsonResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b"{invalid provider response"

        with patch.object(
            engine.urllib.request, "urlopen", return_value=InvalidJsonResponse()
        ):
            with self.assertRaises(engine.GeminiRequestError) as raised:
                engine.api_post("gemini-3.8-flash", {}, "private-api-key")
        self.assertEqual(
            raised.exception.category, "provider_response_json_invalid"
        )

        class TruncatedResponse(InvalidJsonResponse):
            def read(self):
                raise http.client.IncompleteRead(b'{"private":')

        with patch.object(
            engine.urllib.request, "urlopen", return_value=TruncatedResponse()
        ):
            with self.assertRaises(engine.GeminiRequestError) as raised:
                engine.api_post("gemini-3.8-flash", {}, "private-api-key")
        self.assertEqual(
            raised.exception.category, "provider_response_truncated"
        )
        self.assertNotIn("private", str(raised.exception))

    def test_valid_five_stage_case_passes_validation(self):
        case = valid_case()
        self.assertIs(engine.validate_case_data(case, max_lives=5), case)

    def test_prepared_story_limits_allow_long_text_and_reused_mechanic_ids(self):
        case = valid_case()
        for stage in case["stages"]:
            stage["puzzle_mechanic_id"] = "counted-details"
            stage["recap"] = "r" * 600
        first = case["stages"][0]
        first.pop("dialogue_turns")
        first["caller_speech"] = "s" * engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS
        self.assertIs(
            engine.validate_case_data(case, max_lives=5, prepared=True),
            case,
        )

        first["caller_speech"] += "s"
        with self.assertRaisesRegex(
            ValueError,
            f"exceeding the {engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS}-character limit",
        ):
            engine.validate_case_data(case, max_lives=5, prepared=True)
        first["caller_speech"] = "s" * engine.MAX_PREPARED_STAGE_DIALOGUE_CHARACTERS
        case["stages"][1]["recap"] += "r"
        with self.assertRaisesRegex(ValueError, "recap must be at most 600"):
            engine.validate_case_data(case, max_lives=5, prepared=True)
        case["stages"][1]["recap"] = "r" * 600
        case["stages"][1]["puzzle_mechanic_id"] = "Not-a-slug"
        with self.assertRaisesRegex(ValueError, "lowercase slug"):
            engine.validate_case_data(case, max_lives=5, prepared=True)
        case["stages"][1]["puzzle_mechanic_id"] = None
        with self.assertRaisesRegex(ValueError, "lowercase slug"):
            engine.validate_case_data(case, max_lives=5, prepared=True)

    def test_expanded_dialogue_turn_limit_is_opt_in_for_modular_generation(self):
        case = valid_case()
        extra_turns = [
            {
                "speaker": "William Murdoch" if index % 2 else "Julia Ogden",
                "text": "We should compare that with the earlier account.",
            }
            for index in range(5)
        ]
        case["stages"][0]["dialogue_turns"].extend(extra_turns)
        with self.assertRaisesRegex(ValueError, "invalid number of dialogue turns"):
            engine.validate_case_data(case, max_lives=5)

        case = valid_case()
        case["stages"][0]["dialogue_turns"].extend(extra_turns)
        engine.validate_case_data(
            case,
            max_lives=5,
            max_dialogue_turns=engine.modular_generation.MAX_DIALOGUE_TURNS,
        )

    def test_ordinary_investigation_dialogue_hard_word_count_boundaries(self):
        for word_count, accepted in (
            (49, False),
            (50, True),
            (70, True),
            (130, True),
            (200, True),
            (201, False),
        ):
            with self.subTest(word_count=word_count):
                case = valid_case()
                case["stages"][0]["dialogue_turns"] = [{
                    "speaker": "William Murdoch",
                    "text": " ".join(["x"] * word_count),
                }]
                if accepted:
                    self.assertIs(
                        engine.validate_case_data(
                            case, max_lives=5, require_speaker_dialogue=True
                        ),
                        case,
                    )
                else:
                    with self.assertRaisesRegex(
                        ValueError, "dialogue must contain 50 to 200 words"
                    ):
                        engine.validate_case_data(
                            case, max_lives=5, require_speaker_dialogue=True
                        )

    def test_christmas_dialogue_word_count_remains_50_to_80(self):
        for word_count, accepted in (
            (49, False),
            (50, True),
            (80, True),
            (81, False),
        ):
            with self.subTest(word_count=word_count):
                case = valid_case()
                case["stages"][0]["dialogue_turns"] = [{
                    "speaker": "William Murdoch",
                    "text": " ".join(["x"] * word_count),
                }]
                if accepted:
                    self.assertIs(
                        engine.validate_case_data(
                            case,
                            max_lives=5,
                            require_speaker_dialogue=True,
                            min_dialogue_words=50,
                            max_dialogue_words=80,
                        ),
                        case,
                    )
                else:
                    with self.assertRaisesRegex(
                        ValueError, "dialogue must contain 50 to 80 words"
                    ):
                        engine.validate_case_data(
                            case,
                            max_lives=5,
                            require_speaker_dialogue=True,
                            min_dialogue_words=50,
                            max_dialogue_words=80,
                        )

    def test_speaker_tagged_dialogue_supports_multiple_characters(self):
        case = valid_case()
        self.assertIs(
            engine.validate_case_data(
                case, max_lives=5, require_speaker_dialogue=True
            ),
            case,
        )
        self.assertEqual(
            {turn["speaker"] for turn in case["stages"][0]["dialogue_turns"]},
            {"William Murdoch", "Julia Ogden"},
        )

        invalid = valid_case()
        invalid["stages"][0]["dialogue_turns"][0]["speaker"] = ""
        with self.assertRaisesRegex(ValueError, "speaker-tagged"):
            engine.validate_case_data(
                invalid, max_lives=5, require_speaker_dialogue=True
            )

    def test_recurring_voice_profiles_are_distinct_and_stable_across_cases(self):
        names = (
            "William Murdoch",
            "George Crabtree",
            "Thomas Brackenreid",
            "Julia Ogden",
            "Henry Higgins",
            "George Watts",
        )
        profiles = [engine.voice_profile_for_character(name) for name in names]
        self.assertEqual(len({profile["voice"] for profile in profiles}), len(names))
        self.assertTrue(all(profile["style"] for profile in profiles))
        self.assertEqual(
            engine.voice_profile_for_character("Watts"),
            engine.voice_profile_for_character("George Watts"),
        )
        self.assertEqual(
            engine.voice_profile_for_character("Dr. Julia Ogden"),
            engine.voice_profile_for_character("Julia Ogden"),
        )
        for unrelated in ("Inspector Murdoch", "Miss Watts", "Crabtree's cousin"):
            self.assertIsNone(engine._recurring_character_identity(unrelated))

        first_case = engine._case_voice_profiles(valid_case(), "The Case Villain")
        later_case = engine._case_voice_profiles(valid_case(), "A Different Villain")
        self.assertEqual(
            first_case["William Murdoch"], later_case["William Murdoch"]
        )
        self.assertEqual(first_case["Julia Ogden"], later_case["Julia Ogden"])

    def test_incidental_cast_voices_are_distinct_and_reused_from_case_history(self):
        case = valid_case()
        case["supporting_characters"] = ["Witness Amber", "Caretaker Brown"]
        case["stages"][0]["dialogue_turns"] = [
            {"speaker": "Witness Amber", "text": "The witness explains the clue."},
            {"speaker": "Caretaker Brown", "text": "The caretaker answers quietly."},
        ]
        profiles = engine._case_voice_profiles(case, "The Case Villain")
        self.assertEqual(
            len({profile["voice"] for profile in profiles.values()}),
            len(profiles),
        )

        history = [{
            "character_voice_profiles": {
                engine._speaker_key("Witness Amber"): profiles["Witness Amber"]
            }
        }]
        later_case = valid_case()
        later_case["supporting_characters"] = ["Witness Amber", "Another Guest"]
        reused = engine._case_voice_profiles(later_case, "Another Villain", history)
        self.assertEqual(reused["Witness Amber"], profiles["Witness Amber"])

        collision_history = [{
            "character_voice_profiles": {
                engine._speaker_key("Witness Amber"): {
                    "voice": engine.voice_profile_for_character("The Operator")["voice"],
                    "style": "A previously assigned incidental voice.",
                }
            }
        }]
        later_case["stages"][0]["dialogue_turns"] = [
            {"speaker": "The Operator", "text": "The line is connected."},
            {"speaker": "Witness Amber", "text": "The witness answers."},
        ]
        collision_safe = engine._case_voice_profiles(
            later_case, "Another Villain", collision_history
        )
        self.assertNotEqual(
            collision_safe["The Operator"]["voice"],
            collision_safe["Witness Amber"]["voice"],
        )

    def test_operator_voice_is_consistent_and_keeps_identity_anonymous(self):
        self.assertEqual(engine.OPERATOR_NAME, "The Operator")
        self.assertEqual(engine.voice_profile_for_character("The Operator")["voice"], "Kore")
        self.assertIn("1940s", engine.OPERATOR_STYLE)
        self.assertIn("dry", engine.OPERATOR_STYLE)

    def test_missing_and_malformed_private_profiles_use_generic_defaults(self):
        profile_path = Path(engine.BASE_DIR) / "private_profile.json"
        self.assertEqual(engine.load_private_profile(), engine.DEFAULT_PRIVATE_PROFILE)
        self.assertEqual(
            engine._profile_prompt_context(engine.load_private_profile(), "11"),
            "{}",
        )
        with self.assertNoLogs(engine.LOGGER, level="WARNING"):
            profile_path.write_text("{broken", encoding="utf-8")
            self.assertEqual(engine.load_private_profile(), engine.DEFAULT_PRIVATE_PROFILE)

            profile_path.write_text(
                json.dumps({"private_marker": "do-not-log-this"}),
                encoding="utf-8",
            )
            self.assertEqual(engine.load_private_profile(), engine.DEFAULT_PRIVATE_PROFILE)
        source = (ROOT / "mystery_phone/engine.py").read_text(encoding="utf-8")
        self.assertNotIn("Fictional Resident One", source)

    def test_legacy_private_profile_filename_and_schema_remain_supported(self):
        profile = copy.deepcopy(engine.DEFAULT_PRIVATE_PROFILE)
        profile["schema_version"] = 1
        profile["residents"][0]["name"] = "Synthetic Legacy Resident"
        legacy_path = Path(engine.BASE_DIR) / "boomyers_private_profile.json"
        legacy_path.write_text(json.dumps(profile), encoding="utf-8")
        self.assertEqual(engine.load_private_profile(), profile)

    def test_private_context_includes_only_story_relevant_profile_fields(self):
        profile = copy.deepcopy(engine.DEFAULT_PRIVATE_PROFILE)
        profile["residents"][0]["name"] = "Fictional Resident One"
        profile["residents"][0]["habits"] = "Synthetic private habit marker."
        profile["residents"][0]["responsibilities"] = "Synthetic garden duty marker."
        profile["home"]["name"] = "Placeholder House"
        profile["preferences"]["humour"] = "Synthetic private preference marker."
        profile["cats"] = [{
            "profile_id": "private_cat_a",
            "name": "Fictional Cat One",
            "personality": "An invented, inquisitive character.",
            "habits": "No real-world habits supplied.",
        }]
        profile_path = Path(engine.BASE_DIR) / "private_profile.json"
        profile_path.write_text(json.dumps(profile), encoding="utf-8")

        santa_context = engine._profile_prompt_context(
            engine.load_private_profile(), "11"
        )
        self.assertIn("Fictional Resident One", santa_context)
        self.assertNotIn("Fictional Cat One", santa_context)
        self.assertNotIn("Synthetic private habit marker", santa_context)
        self.assertNotIn("Synthetic garden duty marker", santa_context)
        self.assertNotIn("Synthetic private preference marker", santa_context)
        self.assertNotIn("Placeholder House", santa_context)
        self.assertNotIn("landscape", santa_context)

        cat_caper_context = engine._profile_prompt_context(
            engine.load_private_profile(), "34"
        )
        self.assertIn("Fictional Cat One", cat_caper_context)
        self.assertIn("Synthetic garden duty marker", cat_caper_context)
        self.assertNotIn("Synthetic private habit marker", cat_caper_context)
        self.assertNotIn("Synthetic private preference marker", cat_caper_context)
        self.assertIn("Placeholder House", cat_caper_context)

    def test_easter_egg_prompts_do_not_receive_private_profile_context(self):
        private_profile = copy.deepcopy(engine.DEFAULT_PRIVATE_PROFILE)
        private_profile["residents"][0]["name"] = "SYNTHETIC PRIVATE MARKER"
        with (
            patch.object(engine, "load_state", return_value=None),
            patch.object(engine, "_replay_unnotified_transition", return_value=False),
            patch.object(engine, "_replay_duplicate_gameplay_action", return_value=False),
            patch.object(engine, "get_api_key", return_value="test-key"),
            patch.object(engine, "load_private_profile", return_value=private_profile),
            patch.object(engine, "gemini_text_plain", return_value="A fictional message.") as generator,
            patch.object(engine, "render_call"),
        ):
            engine.handle_dial("6369")

        self.assertEqual(
            generator.call_args.args,
            (engine.EASTER_EGGS["6369"]["prompt"], "test-key"),
        )

    def test_private_profile_values_are_not_archived_or_logged(self):
        profile = copy.deepcopy(engine.DEFAULT_PRIVATE_PROFILE)
        profile["residents"][0]["name"] = "Fictional Resident One"
        profile["home"]["name"] = "Placeholder House"
        profile_path = Path(engine.BASE_DIR) / "private_profile.json"
        profile_path.write_text(json.dumps(profile), encoding="utf-8")
        state = active_state(valid_case())
        state["case"]["case_title"] = "Fictional Resident One at Placeholder House"
        state["case"]["case_summary"] = "Fictional Resident One hears a call from Placeholder House."
        with patch.object(engine, "HISTORY_FILE", str(Path(engine.BASE_DIR) / "history.json")):
            engine.record_case_history(state, "in_progress")
            archived = engine.load_case_history()[-1]
        self.assertNotIn("Fictional Resident One", json.dumps(archived))
        self.assertNotIn("Placeholder House", json.dumps(archived))

        with (
            patch.object(
                engine, "record_case_history",
                side_effect=RuntimeError("Fictional Resident One"),
            ),
            self.assertLogs(engine.LOGGER, level="WARNING") as captured,
        ):
            engine._record_case_history_best_effort(state, "in_progress")
        self.assertNotIn("Fictional Resident One", "\n".join(captured.output))

    def test_all_stage_counts_validate_and_are_persisted_at_case_creation(self):
        for stage_count in range(5, 11):
            with self.subTest(stage_count=stage_count):
                case = valid_case(stage_count=stage_count)
                self.assertEqual(
                    len(engine.validate_case_data(case, max_lives=5)["stages"]),
                    stage_count,
                )
                with self.assertRaisesRegex(ValueError, "exactly"):
                    engine.validate_case_data(
                        case, max_lives=5, expected_stage_count=stage_count + 1
                    )

        with tempfile.TemporaryDirectory() as directory:
            case = valid_case(stage_count=7)
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(Path(directory) / "case_state.json")),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                patch.object(engine.random, "choices", return_value=[engine.THEMES["11"]["villains"][0]]),
                patch.object(
                    engine, "gemini_text_json",
                    side_effect=[case, valid_review(case)],
                ),
            ):
                state = engine.generate_full_case("11", 1, "test-key", stage_count=7)
                reloaded = engine.load_state()
            self.assertEqual(state["stage_count"], 7)
            self.assertEqual(reloaded["stage_count"], 7)
            self.assertEqual(len(reloaded["case"]["stages"]), 7)

    def test_stage_count_weights_favour_the_expected_difficulty_ranges(self):
        for difficulty, weights in engine.STAGE_COUNT_WEIGHTS.items():
            self.assertEqual(set(weights), set(range(5, 11)))
            self.assertTrue(all(weight > 0 for weight in weights.values()))
            with patch.object(engine.random, "choices", return_value=[10]) as chooser:
                self.assertEqual(engine.choose_stage_count(difficulty), 10)
                self.assertEqual(chooser.call_args.kwargs["weights"], tuple(weights.values()))
        self.assertGreater(
            sum(engine.STAGE_COUNT_WEIGHTS[1][stage] for stage in (5, 6)),
            sum(engine.STAGE_COUNT_WEIGHTS[1][stage] for stage in (7, 8, 9, 10)),
        )
        self.assertGreater(
            sum(engine.STAGE_COUNT_WEIGHTS[3][stage] for stage in (6, 7, 8, 9)),
            engine.STAGE_COUNT_WEIGHTS[3][5] + engine.STAGE_COUNT_WEIGHTS[3][10],
        )
        self.assertGreater(
            sum(engine.STAGE_COUNT_WEIGHTS[5][stage] for stage in (8, 9, 10)),
            sum(engine.STAGE_COUNT_WEIGHTS[5][stage] for stage in (5, 6, 7)),
        )

    def test_case_rejects_reserved_codes_duplicate_answers_and_bad_stage_counts(self):
        for answers in (
            ["1101", "3157", "4289", "5468", "7286"],
            ["1206", "1206", "4289", "5468", "7286"],
        ):
            with self.subTest(answers=answers):
                with self.assertRaises(ValueError):
                    engine.validate_case_data(valid_case(answers), max_lives=5)

        with self.assertRaisesRegex(ValueError, "between five and ten"):
            engine.validate_case_data({**valid_case(), "stages": []}, max_lives=5)

    def test_all_theme_and_random_surprise_codes_are_rejected_as_puzzle_answers(self):
        dial_codes = {
            f"{theme_code}0{difficulty}"
            for theme_code in (*engine.THEMES, "50")
            for difficulty in range(1, 6)
        }
        self.assertEqual(len(dial_codes), 130)
        for answer in dial_codes:
            with self.subTest(answer=answer):
                case = valid_case()
                case["stages"][0]["answer"] = answer
                with self.assertRaisesRegex(
                    ValueError, "stage 1 answer uses a reserved telephone code"
                ):
                    engine.validate_case_data(case, max_lives=5)

    def test_puzzle_validator_keeps_correctness_checks_and_requires_mechanism_variety(self):
        case = valid_case()
        case["stages"][0]["solvability_proof"] = "The clue gives a different result."
        with self.assertRaisesRegex(ValueError, "exact derived answer"):
            engine.validate_case_data(case, max_lives=5)

        case = valid_case()
        for stage in case["stages"]:
            stage["puzzle_style"] = "number_conversion"
        with self.assertRaisesRegex(ValueError, "case_mechanism_repeated"):
            engine.validate_case_data(case, max_lives=5)

        case = valid_case()
        case["stages"][0]["puzzle_style"] = "unknown_style"
        with self.assertRaisesRegex(ValueError, "unsupported puzzle style"):
            engine.validate_case_data(case, max_lives=5)

        for failed_check in (
            "answer_follows",
            "sufficient_information",
            "unique_solution",
            "explanation_matches",
            "internally_consistent",
            "spoken_only",
            "difficulty_appropriate",
        ):
            with self.subTest(failed_check=failed_check):
                case = valid_case()
                review = valid_review(case)
                review["stages"][2][failed_check] = False
                review["stages"][2]["issues"] = ["The spoken clues are ambiguous or inconsistent."]
                with self.assertRaisesRegex(ValueError, failed_check):
                    engine.validate_puzzle_review(review, case)

    def test_puzzle_validator_rejects_repeated_mechanisms(self):
        case = valid_case()
        for stage in case["stages"]:
            stage["puzzle_style"] = "number_conversion"
        with self.assertRaisesRegex(ValueError, "case_mechanism_repeated"):
            engine.validate_case_data(case, max_lives=5)

    def test_production_validation_requires_reasoning_patterns(self):
        case = valid_case()
        case["stages"][0].pop("reasoning_pattern")
        with self.assertRaisesRegex(
            ValueError, "stage_reasoning_pattern_missing"
        ):
            engine.validate_case_data(
                case,
                max_lives=5,
                difficulty=1,
                require_puzzle_metadata=True,
            )

    def test_recent_case_context_tracks_reasoning_patterns_with_legacy_fallback(self):
        current = engine._history_context([
            {
                "theme_name": "A test theme",
                "title": "The Quiet Exchange",
                "reasoning_patterns": ["cross_character_corroboration"],
            },
            {"case_id": "legacy-case"},
        ])
        self.assertIn('"recent_reasoning_patterns": ["cross_character_corroboration"]', current)
        self.assertIn('"recent_reasoning_patterns": []', current)

    def test_puzzle_validator_rejects_boolean_stage_numbers(self):
        case = valid_case()
        case["stages"][0]["stage"] = True
        with self.assertRaisesRegex(ValueError, "stage 1 is missing or out of order"):
            engine.validate_case_data(case, max_lives=5)

    def test_proof_digit_format_normalization_keeps_exact_order_and_boundaries(self):
        accepted_proofs = (
            "The four answer digits are 1234.",
            "The four answer digits are 1 2 3 4.",
            "The four answer digits are 1, 2, 3, 4.",
            "The four answer digits are 1, 2, 3, and 4.",
            "The four answer digits are 1 and 2 and 3 and 4.",
            "The four answer digits are 0; 0; 1; and 2.",
            "The answer is zero, zero, one, and two.",
        )
        for proof in accepted_proofs:
            with self.subTest(proof=proof):
                case = valid_case()
                answer = "0012" if proof.endswith(("2.", "two.")) else "1234"
                case["stages"][0]["answer"] = answer
                case["stages"][0]["solvability_proof"] = proof
                engine.validate_case_data(case, max_lives=5)
                self.assertIn(answer, case["stages"][0]["solvability_proof"])

        rejected_proofs = (
            "The digits are 1 3 2 4.",
            "The digits are 1 2 3.",
            "The number 11234 contains these digits.",
            "The digits are 12 34.",
        )
        for proof in rejected_proofs:
            with self.subTest(proof=proof):
                case = valid_case()
                case["stages"][0]["answer"] = "1234"
                case["stages"][0]["solvability_proof"] = proof
                with self.assertRaisesRegex(
                    ValueError, "proof must show the exact derived answer"
                ):
                    engine.validate_case_data(case, max_lives=5)

    def test_failed_generation_preserves_active_and_paused_cases_unchanged(self):
        for was_active in (True, False):
            with self.subTest(was_active=was_active), tempfile.TemporaryDirectory() as directory:
                state_path = Path(directory) / "case_state.json"
                history_path = Path(directory) / "case_history.json"
                previous_state = active_state(valid_case(stage_count=7))
                previous_state.update({
                    "active": was_active,
                    "current_stage": 3,
                    "lives_left": 2,
                    "hint_index": 1,
                })
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(history_path)),
                    patch.object(engine, "gemini_text_json", return_value={}) as generator,
                ):
                    engine.save_state(previous_state)
                    original_save = engine.load_state()
                    with self.assertRaises(
                        engine.GeminiGenerationError
                    ) as raised:
                        engine.generate_full_case(
                            "11",
                            1,
                            "test-key",
                            stage_count=5,
                            max_text_requests=2,
                        )
                    saved_case = engine.load_state()
                self.assertEqual(generator.call_count, 1)
                self.assertEqual(raised.exception.category, "case_stage_count_invalid")
                self.assertEqual(saved_case, original_save)
                self.assertEqual(saved_case["active"], was_active)
                self.assertEqual(
                    (saved_case["current_stage"], saved_case["lives_left"], saved_case["hint_index"]),
                    (3, 2, 1),
                )

    def test_answer_revealing_hint_recovers_within_four_requests_and_preserves_responses(self):
        rejected_case = valid_case()
        answer = rejected_case["stages"][0]["answer"]
        rejected_case["stages"][0]["hints"][2] = (
            f"The answer is {answer}; dial it now."
        )
        corrected_case = valid_case()
        review = valid_review(corrected_case)

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(
                    engine, "STATE_FILE", str(Path(directory) / "case_state.json")
                ),
                patch.object(
                    engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")
                ),
                patch.object(
                    engine.random,
                    "choices",
                    return_value=[engine.THEMES["11"]["villains"][0]],
                ),
                patch.object(
                    engine,
                    "gemini_text_json",
                    side_effect=[
                        rejected_case,
                        rejected_case,
                        corrected_case,
                        review,
                    ],
                ) as generator,
            ):
                state = engine.generate_full_case(
                    "11", 1, "test-key", stage_count=5, persist_active=False
                )
            report_path = Path(directory) / state["generation_recovery_report"]
            report = json.loads(report_path.read_text(encoding="utf-8"))

        self.assertEqual(generator.call_count, 4)
        self.assertEqual(state["generation_request_count"], 4)
        self.assertEqual(state["generation_request_ceiling"], 4)
        self.assertTrue(state["generation_recovery_attempted"])
        self.assertEqual(
            [attempt["request_purpose"] for attempt in report["attempts"]],
            [
                "story_generation",
                "story_generation",
                "story_generation",
                "puzzle_review",
            ],
        )
        self.assertEqual(report["recovery_request_count"], 2)
        self.assertEqual(report["attempts"][0]["response"], rejected_case)
        self.assertEqual(report["attempts"][2]["response"], corrected_case)
        self.assertEqual(
            state["case"]["stages"][0]["hints"][2],
            corrected_case["stages"][0]["hints"][2],
        )

    def test_production_recovery_exhaustion_stops_before_review_and_never_exceeds_four(self):
        rejected_case = valid_case()
        answer = rejected_case["stages"][0]["answer"]
        rejected_case["stages"][0]["hints"][2] = (
            f"The answer is {answer}; dial it now."
        )

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(
                    engine, "STATE_FILE", str(Path(directory) / "case_state.json")
                ),
                patch.object(
                    engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")
                ),
                patch.object(
                    engine.random,
                    "choices",
                    return_value=[engine.THEMES["11"]["villains"][0]],
                ),
                patch.object(
                    engine,
                    "gemini_text_json",
                    side_effect=[
                        rejected_case,
                        rejected_case,
                        rejected_case,
                    ],
                ) as generator,
            ):
                with self.assertRaises(engine.GeminiGenerationError) as raised:
                    engine.generate_full_case(
                        "11", 1, "test-key", stage_count=5, persist_active=False
                    )
                report = json.loads(
                    (
                        Path(directory) / raised.exception.report_reference
                    ).read_text(encoding="utf-8")
                )

        self.assertEqual(generator.call_count, 3)
        self.assertEqual(raised.exception.category, "stage_hint_answer_revealed")
        self.assertEqual(raised.exception.request_count, 3)
        self.assertEqual(raised.exception.request_ceiling, 4)
        self.assertTrue(raised.exception.recovery_attempted)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["recovery_request_count"], 2)
        self.assertEqual(len(report["attempts"]), 3)
        self.assertNotIn(
            "puzzle_review",
            [attempt["request_purpose"] for attempt in report["attempts"]],
        )

    def test_request_budget_retries_only_one_transient_submitted_provider_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(
                    engine,
                    "gemini_text_json",
                    side_effect=[
                        engine.GeminiRequestError(
                            "provider_error",
                            status_code=503,
                            provider_reason="UNAVAILABLE",
                        ),
                        {"ok": True},
                    ],
                ) as generator,
            ):
                budget = engine.GenerationRequestBudget(
                    "production", maximum_requests=4
                )
                self.assertEqual(
                    budget.request(
                        "offline prompt",
                        "test-key",
                        "story_generation",
                        reserve_after=1,
                    ),
                    {"ok": True},
                )
                budget.finish(final_stage="production_generation")
                report = json.loads(
                    Path(directory, budget.report_reference).read_text(
                        encoding="utf-8"
                    )
                )

        self.assertEqual(generator.call_count, 2)
        self.assertEqual(budget.request_count, 2)
        self.assertEqual(budget.recovery_count, 1)
        self.assertEqual(report["attempts"][0]["status"], "failed")
        self.assertEqual(report["attempts"][0]["status_code"], 503)
        self.assertEqual(
            report["attempts"][0]["billing_status_uncertain"], False
        )
        self.assertEqual(report["attempts"][1]["request_kind"], "recovery")

    def test_request_budget_never_retries_uncertain_or_permanent_provider_failures(self):
        scenarios = (
            (
                "uncertain timeout",
                engine.GeminiRequestError("timeout", request_submitted=True),
                True,
            ),
            (
                "permanent rejection",
                engine.GeminiRequestError(
                    "provider_error",
                    status_code=400,
                    provider_reason="INVALID_ARGUMENT",
                ),
                False,
            ),
            (
                "gateway timeout response",
                engine.GeminiRequestError(
                    "provider_error", status_code=504
                ),
                True,
            ),
        )
        for label, failure, billing_uncertain in scenarios:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as directory:
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(
                        engine,
                        "gemini_text_json",
                        side_effect=failure,
                    ) as generator,
                ):
                    budget = engine.GenerationRequestBudget(
                        "production", maximum_requests=4
                    )
                    with self.assertRaises(engine.GeminiRequestError):
                        budget.request(
                            "offline prompt",
                            "test-key",
                            "story_generation",
                            reserve_after=1,
                        )
                    report = json.loads(
                        Path(directory, budget.report_reference).read_text(
                            encoding="utf-8"
                        )
                    )

                self.assertEqual(generator.call_count, 1)
                self.assertEqual(budget.request_count, 1)
                self.assertEqual(len(report["attempts"]), 1)
                self.assertEqual(
                    report["attempts"][0]["billing_status_uncertain"],
                    billing_uncertain,
                )

    def test_continuation_budget_carries_prior_requests_and_requires_new_limit(self):
        checkpoint = {
            "schema_version": 1,
            "binding_sha256": "a" * 64,
            "last_validated_stage": "modular_radio_drama_writer",
            "remaining_mandatory_stages": ["modular_puzzle_review"],
            "accepted_stages": {
                "modular_story_architect": {"status": "accepted", "output": {}},
            },
        }
        with tempfile.TemporaryDirectory() as original_directory:
            with (
                patch.object(engine, "BASE_DIR", original_directory),
                patch.object(
                    engine,
                    "gemini_text_json",
                    side_effect=[{"accepted": index} for index in range(3)],
                ),
            ):
                original = engine.GenerationRequestBudget(
                    "modular", maximum_requests=5
                )
                original.record_context({"theme_code": "11"})
                original.record_checkpoint(checkpoint)
                for index in range(3):
                    original.request(
                        f"stage {index}",
                        "offline-test-key",
                        f"stage_{index}",
                    )
                original.finish("failed", {"category": "interrupted"})
                prior_state = json.loads(
                    Path(
                        original_directory, original.report_reference
                    ).read_text(encoding="utf-8")
                )

        with tempfile.TemporaryDirectory() as continuation_directory:
            with (
                patch.object(engine, "BASE_DIR", continuation_directory),
                patch.object(
                    engine,
                    "gemini_text_json",
                    return_value={"accepted": "continuation"},
                ) as generator,
            ):
                continued = engine.GenerationRequestBudget(
                    "modular",
                    maximum_requests=5,
                    resume_state=prior_state,
                    additional_request_limit=1,
                )
                self.assertEqual(continued.request_count, 3)
                self.assertTrue(continued.can_request())
                self.assertFalse(continued.can_request(reserve_after=1))
                continued.request(
                    "remaining review",
                    "offline-test-key",
                    "modular_puzzle_review",
                )
                self.assertEqual(continued.request_count, 4)
                self.assertFalse(continued.can_request())
                with self.assertRaises(engine.GeminiGenerationError):
                    continued.request(
                        "extra request",
                        "offline-test-key",
                        "modular_story_editor",
                    )
                continued.finish("failed", {"category": "authorized_limit_reached"})
                continued_report = json.loads(
                    Path(
                        continuation_directory,
                        continued.report_reference,
                    ).read_text(encoding="utf-8")
                )

        self.assertEqual(generator.call_count, 1)
        self.assertEqual(continued_report["starting_request_count"], 3)
        self.assertEqual(continued_report["submitted_request_count"], 4)
        self.assertEqual(continued_report["additional_request_limit"], 1)
        self.assertEqual(continued_report["accepted_checkpoints"], checkpoint)
        self.assertEqual(len(continued_report["continuation_history"]), 1)

    def test_preparation_deadline_exhaustion_is_reported_at_the_current_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            progress = []
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "gemini_text_json") as generator,
            ):
                with self.assertRaises(engine.GeminiGenerationError) as raised:
                    with engine.preparation_operation(
                        "offline-deadline-test",
                        900,
                        progress_callback=progress.append,
                    ):
                        with patch.object(
                            engine,
                            "operation_remaining_seconds",
                            return_value=0,
                        ):
                            engine._require_preparation_time(
                                "local_audio_processing"
                            )
                report = json.loads(
                    (
                        Path(directory)
                        / "preparation-progress"
                        / "offline-deadline-test.json"
                    ).read_text(encoding="utf-8")
                )

        self.assertEqual(
            raised.exception.category, "preparation_deadline_exhausted"
        )
        self.assertEqual(
            raised.exception.processing_stage, "local_audio_processing"
        )
        generator.assert_not_called()
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["stage"], "local_audio_processing")
        self.assertEqual(
            report["failure_category"], "preparation_deadline_exhausted"
        )
        self.assertEqual(progress[-1]["status"], "failed")

    def test_failed_puzzle_review_does_not_regenerate_or_log_review_text(self):
        case = valid_case()
        review = valid_review(case)
        review["stages"][0]["unique_solution"] = False
        review["stages"][0]["issues"] = ["private spoiler from the review"]

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(
                    engine, "STATE_FILE", str(Path(directory) / "case_state.json")
                ),
                patch.object(
                    engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")
                ),
                patch.object(
                    engine.random,
                    "choices",
                    return_value=[engine.THEMES["11"]["villains"][0]],
                ),
                patch.object(
                    engine,
                    "gemini_text_json",
                    side_effect=[case, review],
                ) as generator,
                self.assertLogs(engine.LOGGER, level="WARNING") as logs,
            ):
                with self.assertRaises(engine.GeminiGenerationError) as raised:
                    engine.generate_full_case(
                        "11",
                        1,
                        "test-key",
                        stage_count=5,
                        max_text_requests=2,
                    )

        self.assertEqual(
            raised.exception.category, "puzzle_review_unique_solution_failed"
        )
        self.assertEqual(generator.call_count, 2)
        self.assertNotIn("private spoiler from the review", "\n".join(logs.output))

    def test_corrupt_history_does_not_prevent_active_state_save_or_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
            ):
                history_path.write_text("{broken", encoding="utf-8")
                with self.assertLogs(engine.LOGGER, level="WARNING"):
                    engine.save_state(state)
                saved_state = engine.load_state()
                self.assertEqual(saved_state["case_id"], state["case_id"])
                self.assertTrue(saved_state["active"])
                self.assertEqual(saved_state["current_stage"], 0)

                history_path.unlink()
                engine.save_state(saved_state)
                history_path.write_text("{broken", encoding="utf-8")
                with self.assertLogs(engine.LOGGER, level="WARNING"):
                    for stage in saved_state["case"]["stages"]:
                        engine.handle_dial(stage["answer"])
                terminal_state = engine.load_state()
                self.assertEqual(terminal_state["terminal_outcome"], "success")
                self.assertFalse(terminal_state["active"])

    def test_unwritable_history_does_not_prevent_active_state_save(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            original_atomic_write = engine._atomic_write_json

            def fail_history_write(path, value):
                if path == str(history_path):
                    raise PermissionError("history is read-only")
                return original_atomic_write(path, value)

            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "_atomic_write_json", side_effect=fail_history_write),
                self.assertLogs(engine.LOGGER, level="WARNING"),
            ):
                engine.save_state(state)
                saved_state = engine.load_state()
            self.assertTrue(saved_state["active"])
            self.assertEqual(saved_state["current_stage"], 0)
            self.assertEqual(saved_state["case_id"], state["case_id"])

    def test_recent_history_reduces_but_does_not_remove_a_previously_used_villain(self):
        theme = engine.THEMES["32"]
        recently_used = theme["villains"][0]
        other_villain = theme["villains"][1]
        with patch.object(
            engine.random, "choices", side_effect=[[recently_used], [other_villain]]
        ) as chooser:
            selected_recent = engine.choose_villain(
                theme,
                "32",
                [{"theme_code": "32", "principal_antagonist": recently_used["name"]}],
            )
            selected_other = engine.choose_villain(theme, "32", [])
        self.assertIs(selected_recent, recently_used)
        self.assertIs(selected_other, other_villain)
        used_weights = chooser.call_args_list[0].kwargs["weights"]
        unused_weights = chooser.call_args_list[1].kwargs["weights"]
        self.assertGreater(used_weights[0], 0)
        self.assertLess(used_weights[0], used_weights[1])
        self.assertEqual(unused_weights[0], unused_weights[1])
        self.assertNotEqual(selected_recent["name"], selected_other["name"])

    def test_production_antagonist_weights_preserve_theme_interpretation_preferences(self):
        for theme_code in ("26", "27", "28", "29", "35", "36", "45", "46", "47"):
            with self.subTest(theme_code=theme_code):
                theme = engine.THEMES[theme_code]
                profile = engine.creative_resources.get_theme_profile(theme_code)
                variant_weights = {
                    item["interpretation_id"]: item["weight"]
                    for item in profile["variants"]
                }
                preference_weights = [
                    engine.creative_resources.CHARACTER_PROFILES[
                        villain["character_id"]
                    ]["selection_weight"]
                    if villain.get("character_id")
                    else 1
                    for villain in theme["villains"]
                ]
                variant_preference_totals = {
                    variant_id: sum(
                        preference
                        for villain, preference in zip(
                            theme["villains"], preference_weights
                        )
                        if villain["interpretation_id"] == variant_id
                    )
                    for variant_id in {
                        villain["interpretation_id"]
                        for villain in theme["villains"]
                    }
                }
                with patch.object(
                    engine.random, "choices", return_value=[theme["villains"][0]]
                ) as chooser:
                    engine.choose_villain(theme, theme_code, [])
                self.assertEqual(
                    chooser.call_args.kwargs["weights"],
                    [
                        variant_weights[villain["interpretation_id"]]
                        * preference
                        / variant_preference_totals[villain["interpretation_id"]]
                        for villain, preference in zip(
                            theme["villains"], preference_weights
                        )
                    ],
                )

    def test_established_silent_hill_and_resident_evil_antagonists_are_selectable(self):
        cases = (
            ("28", "Claudia Wolf", "claudia_wolf_game", "silent_hill_3_game"),
            ("29", "Albert Wesker", "albert_wesker_game", "resident_evil_1"),
        )
        for theme_code, name, character_id, interpretation_id in cases:
            with self.subTest(name=name):
                theme = engine.THEMES[theme_code]
                matching = [
                    villain for villain in theme["villains"]
                    if villain["name"] == name
                ]
                self.assertEqual(len(matching), 1)
                self.assertEqual(matching[0]["character_id"], character_id)
                with patch.object(
                    engine.random, "choices", return_value=[matching[0]]
                ) as chooser:
                    selected = engine.choose_villain(theme, theme_code, [])
                self.assertIs(selected, matching[0])
                selected_index = theme["villains"].index(matching[0])
                original_index = next(
                    index
                    for index, villain in enumerate(theme["villains"])
                    if villain["interpretation_id"] == interpretation_id
                    and not villain.get("character_id")
                )
                self.assertGreater(
                    chooser.call_args.kwargs["weights"][selected_index],
                    chooser.call_args.kwargs["weights"][original_index],
                )
                context = engine.creative_resources.select_theme_context(
                    theme_code,
                    villain_name=name,
                    interpretation_id=interpretation_id,
                )
                self.assertIn(character_id, context["character_ids"])

    def test_demo_audio_is_playable_without_gemini_and_replay_uses_last_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            latest = Path(directory) / "latest.wav"
            demo_copy = Path(directory) / "demo-call.wav"
            with (
                patch.object(engine, "OUTPUT_WAV", str(latest)),
                patch.object(engine, "DEMO_AUDIO", str(ROOT / "mystery_phone/assets/demo_message.wav")),
                patch.object(engine, "get_api_key", side_effect=AssertionError("API key must not be read")),
            ):
                engine.handle_dial("0001", str(demo_copy))
                self.assertEqual(demo_copy.read_bytes(), latest.read_bytes())
                with wave.open(str(demo_copy), "rb") as audio_file:
                    self.assertEqual(
                        (audio_file.getnchannels(), audio_file.getsampwidth(), audio_file.getframerate()),
                        (1, 2, 8000),
                    )

                replay = Path(directory) / "replay.wav"
                engine.handle_dial("0202", str(replay))
                self.assertEqual(replay.read_bytes(), latest.read_bytes())

    def test_gemini_wav_response_is_read_as_pcm_frames(self):
        pcm_frames = b"\x01\x00" * 24
        response = tts_response(pcm_frames)
        with patch.object(engine, "api_post", return_value=response):
            self.assertEqual(engine.gemini_tts_pcm24k("Hello", "Kore", "", "test-key"), pcm_frames)

    def test_single_speaker_tts_keeps_performance_metadata_out_of_spoken_text(self):
        response = tts_response(b"\x01\x00" * 24)
        direction = (
            "Adult male, polished American English, mature low register. "
            "Deliberate cadence, crisp consonants and controlled intensity."
        )
        with patch.object(engine, "api_post", return_value=response) as post:
            engine.gemini_tts_pcm24k(
                "The evidence is clear.",
                "Gacrux",
                direction,
                "test-key",
            )
        payload = post.call_args.args[1]
        part = payload["contents"][0]["parts"][0]
        self.assertEqual(len(post.call_args_list), 1)
        self.assertEqual(part["text"], "The evidence is clear.")
        self.assertEqual(part["speechMetadata"]["style"], direction)
        self.assertNotIn("performance", part["text"])

        with patch.object(
            engine,
            "api_post",
            side_effect=[RuntimeError("temporary failure"), response],
        ) as retry_post:
            engine.gemini_tts_pcm24k(
                "The evidence is clear.",
                "Gacrux",
                direction,
                "test-key",
                max_attempts=2,
            )
        retry_parts = [
            call.args[1]["contents"][0]["parts"][0]
            for call in retry_post.call_args_list
        ]
        self.assertEqual(len(retry_parts), 2)
        self.assertEqual(retry_parts[0]["speechMetadata"]["style"], direction)
        self.assertEqual(retry_parts[1]["speechMetadata"]["style"], direction)
        self.assertEqual(
            [call.args[0] for call in retry_post.call_args_list],
            [engine.TTS_PRIMARY_MODEL, engine.TTS_FALLBACK_MODEL],
        )
        self.assertTrue(all(
            part["text"] == "The evidence is clear." for part in retry_parts
        ))

    def test_stage_performance_directions_are_applied_only_to_their_speaker_and_scene(self):
        profiles = {
            "Mara Vale": {"voice": "Aoede", "style": "Measured British delivery."},
            "Elias Fen": {"voice": "Charon", "style": "Plain American delivery."},
        }
        turns = [
            {"speaker": "Mara Vale", "text": "The water is rising."},
            {"speaker": "Elias Fen", "text": "We should leave."},
        ]
        directions = [
            {
                "scene": "investigation",
                "speaker": "Mara Vale",
                "direction": "Lower your voice on the final phrase.",
            },
            {
                "scene": "success_transition",
                "speaker": "Elias Fen",
                "direction": "Let the relief emerge gradually.",
            },
        ]

        updated = engine._apply_performance_directions(
            profiles, turns, directions, "investigation"
        )

        self.assertIn(
            "Lower your voice on the final phrase.",
            updated["Mara Vale"]["style"],
        )
        self.assertEqual(
            updated["Elias Fen"]["style"], "Plain American delivery."
        )
        self.assertEqual(
            profiles["Mara Vale"]["style"], "Measured British delivery."
        )

    def test_combined_speech_fallback_retains_each_character_performance_direction(self):
        turns = [
            {"speaker": "Mara Vale", "text": "The river is rising."},
            {"speaker": "Elias Fen", "text": "Then we must act."},
        ]
        profiles = {
            "Mara Vale": {
                "voice": "Aoede",
                "style": "Distinct British phrasing and restrained concern.",
            },
            "Elias Fen": {
                "voice": "Charon",
                "style": "Measured American cadence and dry humour.",
            },
        }
        pcm = b"\x01\x00" * 24
        calls = []

        def fail_two_character_calls(text, voice, style, api_key, **kwargs):
            calls.append((text, voice, style, api_key, kwargs))
            if len(calls) < 2:
                raise RuntimeError("Synthetic voice path unavailable.")
            return pcm

        with (
            patch.object(
                engine, "gemini_tts_multi_pcm24k",
                side_effect=RuntimeError("Synthetic multi-speaker failure."),
            ),
            patch.object(
                engine, "gemini_tts_pcm24k",
                side_effect=fail_two_character_calls,
            ),
        ):
            result = engine.synthesize_dialogue_pcm24k(
                turns, profiles, "Gacrux", "Narrative style.", "test-key"
            )

        self.assertEqual(result, pcm)
        combined_text, _voice, combined_style, _key, options = calls[-1]
        self.assertEqual(
            combined_text, "The river is rising. Then we must act."
        )
        self.assertEqual(options["max_attempts"], 2)
        self.assertIn("Mara Vale:", combined_style)
        self.assertIn("Distinct British phrasing", combined_style)
        self.assertIn("Elias Fen:", combined_style)
        self.assertIn("Measured American cadence", combined_style)

    def test_tts_quota_and_timeout_stop_without_model_fallback(self):
        failures = (
            engine.GeminiRequestError("quota_limit", status_code=429),
            engine.GeminiRequestError("timeout"),
        )
        for failure in failures:
            with self.subTest(category=failure.category):
                with patch.object(
                    engine, "api_post", side_effect=failure
                ) as post:
                    with self.assertRaises(engine.GeminiRequestError) as raised:
                        engine.gemini_tts_pcm24k(
                            "A short test line.",
                            engine.OPERATOR_VOICE,
                            engine.OPERATOR_STYLE,
                            "test-key",
                        )

                self.assertEqual(raised.exception.category, failure.category)
                post.assert_called_once()
                self.assertEqual(
                    post.call_args.args[0], engine.TTS_PRIMARY_MODEL
                )

    def test_terminal_multi_speaker_failure_does_not_render_single_voice_fallback(self):
        turns = valid_case()["stages"][0]["dialogue_turns"]
        profiles = engine._case_voice_profiles(valid_case(), "The Case Villain")
        with (
            patch.object(
                engine,
                "gemini_tts_multi_pcm24k",
                side_effect=engine.GeminiRequestError(
                    "quota_limit", status_code=429
                ),
            ),
            patch.object(engine, "gemini_tts_pcm24k") as single_speaker,
        ):
            with self.assertRaises(engine.GeminiRequestError):
                engine.synthesize_dialogue_pcm24k(
                    turns, profiles, "Gacrux", "", "test-key"
                )

        single_speaker.assert_not_called()

    def test_render_call_writes_fallback_text_under_test_media_directory(self):
        pcm_frames = engine.synth_tone_pcm24k(440, 0.1)
        with (
            patch.object(engine, "gemini_tts_pcm24k", return_value=pcm_frames),
            patch.object(engine.shutil, "which", return_value=None),
        ):
            engine.render_call(
                "test-key",
                caller_text="A test message.",
                output_wav=engine.OUTPUT_WAV,
            )

        fallback_path = Path(engine.FALLBACK_TXT)
        self.assertEqual(fallback_path.parent, Path(self.temporary_directory.name))
        self.assertEqual(fallback_path.read_text(encoding="utf-8"), "A test message.")

    def test_render_call_removes_temporary_latest_audio_after_mix_failure(self):
        pcm_frames = engine.synth_tone_pcm24k(440, 0.1)
        original_recording = Path(engine.OUTPUT_WAV).read_bytes()
        with (
            patch.object(engine, "gemini_tts_pcm24k", return_value=pcm_frames),
            patch.object(engine.shutil, "which", return_value=None),
            patch.object(
                engine,
                "_apply_local_audio_mix",
                side_effect=RuntimeError("required mix failed"),
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "required mix failed"):
                engine.render_call(
                    "test-key",
                    caller_text="A test message.",
                    output_wav=engine.OUTPUT_WAV,
                    essential_sequence_pcm=b"\x01\x00",
                )

        self.assertEqual(Path(engine.OUTPUT_WAV).read_bytes(), original_recording)
        self.assertEqual(
            list(Path(self.temporary_directory.name).glob("last_call.wav.*.tmp")),
            [],
        )

    def test_two_speaker_gemini_audio_uses_supported_schema_and_telephone_wav(self):
        turns = valid_case()["stages"][0]["dialogue_turns"]
        profiles = engine._case_voice_profiles(valid_case(), "The Case Villain")
        response = tts_response(engine.synth_tone_pcm24k(440, 0.1))
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "two-speaker.wav"
            with (
                patch.object(engine, "MEDIA_DIR", directory),
                patch.object(engine, "FALLBACK_TXT", str(Path(directory) / "fallback.txt")),
                patch.object(engine, "OUTPUT_WAV", str(output_path)),
                patch.object(engine, "api_post", return_value=response) as post,
                patch.object(engine.shutil, "which", return_value=None),
            ):
                engine.render_call(
                    "test-key",
                    dialogue_turns=turns,
                    speaker_profiles=profiles,
                    output_wav=str(output_path),
                )
            payload = post.call_args.args[1]
            config = payload["generationConfig"]["speechConfig"]["multiSpeakerVoiceConfig"]
            parts = payload["contents"][0]["parts"]
            self.assertEqual(len(post.call_args_list), 1)
            self.assertEqual(set(payload), {"contents", "generationConfig"})
            self.assertEqual(post.call_args.args[0], engine.TTS_PRIMARY_MODEL)
            self.assertEqual(payload["generationConfig"]["responseModalities"], ["AUDIO"])
            self.assertEqual(len(config["speakerVoiceConfigs"]), 2)
            voice_names = {
                item["speaker"]: item["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"]
                for item in config["speakerVoiceConfigs"]
            }
            self.assertEqual(voice_names, {
                "Speaker1": profiles[turns[0]["speaker"]]["voice"],
                "Speaker2": profiles[turns[1]["speaker"]]["voice"],
            })
            self.assertEqual(
                [part["speechMetadata"]["speaker"] for part in parts],
                ["Speaker1", "Speaker2"],
            )
            self.assertEqual(
                [part["speechMetadata"]["style"] for part in parts],
                [profiles[turn["speaker"]]["style"] for turn in turns],
            )
            self.assertTrue(all("text" in part for part in parts))
            with wave.open(str(output_path), "rb") as audio_file:
                self.assertEqual(
                    (audio_file.getnchannels(), audio_file.getsampwidth(), audio_file.getframerate()),
                    (1, 2, 8000),
                )

    def test_larger_cast_synthesizes_and_assembles_separate_turns(self):
        turns = [
            {"speaker": f"Speaker {index}", "text": f"Character {index} speaks."}
            for index in range(1, 4)
        ]
        profiles = {
            turn["speaker"]: engine.voice_profile_for_character(turn["speaker"])
            for turn in turns
        }
        pcm_frames = engine.synth_tone_pcm24k(440, 0.1)
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "large-cast.wav"
            with (
                patch.object(engine, "MEDIA_DIR", directory),
                patch.object(engine, "FALLBACK_TXT", str(Path(directory) / "fallback.txt")),
                patch.object(engine, "OUTPUT_WAV", str(output_path)),
                patch.object(engine, "gemini_tts_multi_pcm24k") as multi,
                patch.object(engine, "gemini_tts_pcm24k", return_value=pcm_frames) as single,
                patch.object(engine.shutil, "which", return_value=None),
            ):
                engine.render_call(
                    "test-key",
                    dialogue_turns=turns,
                    speaker_profiles=profiles,
                    output_wav=str(output_path),
                )
            multi.assert_not_called()
            self.assertEqual(single.call_count, 3)
            self.assertTrue(all(call.kwargs["max_attempts"] == 2 for call in single.call_args_list))
            self.assertEqual(
                [call.args[2] for call in single.call_args_list],
                [profiles[turn["speaker"]]["style"] for turn in turns],
            )
            self.assertEqual(
                [call.args[0] for call in single.call_args_list],
                [turn["text"] for turn in turns],
            )
            with wave.open(str(output_path), "rb") as audio_file:
                self.assertEqual(audio_file.getframerate(), 8000)

    def test_multi_speaker_failure_falls_back_to_single_speaker_turns(self):
        turns = valid_case()["stages"][0]["dialogue_turns"]
        profiles = engine._case_voice_profiles(valid_case(), "The Case Villain")
        pcm_frames = engine.synth_tone_pcm24k(440, 0.1)
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "fallback.wav"
            with (
                patch.object(engine, "MEDIA_DIR", directory),
                patch.object(engine, "FALLBACK_TXT", str(Path(directory) / "fallback.txt")),
                patch.object(engine, "OUTPUT_WAV", str(output_path)),
                patch.object(engine, "gemini_tts_multi_pcm24k", side_effect=RuntimeError("unavailable")),
                patch.object(engine, "gemini_tts_pcm24k", return_value=pcm_frames) as single,
                patch.object(engine.shutil, "which", return_value=None),
                self.assertLogs(engine.LOGGER, level="WARNING") as captured,
            ):
                engine.render_call(
                    "test-key",
                    dialogue_turns=turns,
                    speaker_profiles=profiles,
                    caller_voice="Gacrux",
                    output_wav=str(output_path),
                )
            self.assertEqual(single.call_count, len(turns))
            self.assertEqual(
                [call.args[0] for call in single.call_args_list],
                [turn["text"] for turn in turns],
            )
            self.assertTrue(all(
                call.kwargs["max_attempts"] == 2 for call in single.call_args_list
            ))
            self.assertNotIn("unavailable", "\n".join(captured.output))
            with wave.open(str(output_path), "rb") as audio_file:
                self.assertEqual(audio_file.getframerate(), 8000)

    def test_audio_assembly_writes_asterisk_compatible_wav_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "call.wav"
            with patch.object(engine, "MEDIA_DIR", directory), patch.object(
                engine.shutil, "which", return_value=None
            ):
                engine.build_final_call_wav(
                    [(engine.synth_tone_pcm24k(440, 0.1), False)],
                    output_wav=str(output_path),
                )
            with wave.open(str(output_path), "rb") as audio_file:
                self.assertEqual(
                    (audio_file.getnchannels(), audio_file.getsampwidth(), audio_file.getframerate()),
                    (1, 2, 8000),
                )
                self.assertGreater(audio_file.getnframes(), 0)

    def test_custom_wav_output_keeps_conversion_temporary_files_in_its_directory(self):
        with (
            tempfile.TemporaryDirectory() as output_directory,
            tempfile.TemporaryDirectory() as media_directory,
        ):
            output_path = Path(output_directory) / "call.wav"
            with (
                patch.object(engine, "MEDIA_DIR", media_directory),
                patch.object(engine.shutil, "which", return_value=None),
            ):
                engine.build_final_call_wav(
                    [(engine.synth_tone_pcm24k(440, 0.1), False)],
                    output_wav=str(output_path),
                )

            self.assertTrue(engine._validate_asterisk_wav(str(output_path)))
            self.assertEqual(list(Path(media_directory).iterdir()), [])
            self.assertEqual(
                {path.name for path in Path(output_directory).iterdir()},
                {"call.wav"},
            )

    def test_game_state_survives_atomic_save_and_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            state = {"active": False, "current_stage": 2, "lives_left": 3}
            with patch.object(engine, "BASE_DIR", directory), patch.object(
                engine, "STATE_FILE", str(state_path)
            ):
                engine.save_state(state)
                self.assertEqual(engine.load_state(), state)
                self.assertFalse(Path(f"{state_path}.tmp").exists())

    def test_replay_after_technical_notification_keeps_meaningful_recording(self):
        with tempfile.TemporaryDirectory() as directory:
            latest = Path(directory) / "last_call.wav"
            notification = Path(directory) / "last_notification.wav"
            replay = Path(directory) / "123456789012.wav"
            state_path = Path(directory) / "case_state.json"
            with wave.open(str(latest), "wb") as audio_file:
                audio_file.setnchannels(1)
                audio_file.setsampwidth(2)
                audio_file.setframerate(8000)
                audio_file.writeframes(b"\x07\x00" * 800)
            meaningful_recording = latest.read_bytes()
            with (
                patch.object(engine, "OUTPUT_WAV", str(latest)),
                patch.object(engine, "LAST_NOTIFICATION_WAV", str(notification)),
                patch.object(
                    engine,
                    "UNAVAILABLE_AUDIO",
                    str(ROOT / "mystery_phone/assets/unavailable_message.wav"),
                ),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "get_api_key", side_effect=AssertionError("replay is offline")),
            ):
                engine.copy_audio(engine.UNAVAILABLE_AUDIO, str(notification))
                engine.handle_dial("0202", str(replay))

            self.assertEqual(replay.read_bytes(), meaningful_recording)
            self.assertEqual(latest.read_bytes(), meaningful_recording)
            self.assertNotEqual(notification.read_bytes(), latest.read_bytes())

    def test_correct_answer_timeout_preserves_state_and_retry_reuses_transition(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            job_audio = Path(directory) / "123456789012.wav"
            retry_audio = Path(directory) / "123456789013.wav"
            state = active_state(valid_case())
            state.update({"lives_left": 2, "hint_index": 1})
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
            ):
                engine.save_state(state)
                original_recording = Path(engine.OUTPUT_WAV).read_bytes()
                answer = state["case"]["stages"][0]["answer"]
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial(answer, str(job_audio))

                pending = engine.load_state()
                transition_id = pending["pending_transition"]["transition_id"]
                self.assertEqual(
                    (
                        pending["current_stage"],
                        pending["lives_left"],
                        pending["hint_index"],
                    ),
                    (0, 2, 1),
                )
                self.assertEqual(Path(engine.OUTPUT_WAV).read_bytes(), original_recording)
                self.assertFalse(job_audio.exists())

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial(answer, str(retry_audio))
                repeated_pending = engine.load_state()
                self.assertEqual(
                    repeated_pending["pending_transition"]["transition_id"],
                    transition_id,
                )
                self.assertEqual(repeated_pending["current_stage"], 0)

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render:
                    engine.handle_dial(answer, str(retry_audio))

                committed = engine.load_state()
                self.assertEqual(committed["current_stage"], 1)
                self.assertEqual(committed["lives_left"], committed["max_lives"])
                self.assertEqual(committed["hint_index"], 0)
                self.assertNotIn("pending_transition", committed)
                self.assertEqual(
                    committed["last_transition"]["transition_id"], transition_id
                )
                self.assertEqual(render.call_count, 1)
                self.assertTrue(engine._validate_asterisk_wav(str(retry_audio)))
                self.assertTrue(engine._validate_asterisk_wav(engine.OUTPUT_WAV))

    def test_modular_correct_answer_combines_story_transition_and_next_scene(self):
        case = valid_case()
        case["creative_contract_version"] = (
            engine.modular_generation.ADVENTURE_CONTRACT_VERSION
        )
        transition = {
            "speaker": case["stages"][0]["dialogue_turns"][0]["speaker"],
            "text": "The signal shifts; compare the new reading with the tide marks.",
        }
        case["stages"][0]["success_transition"] = [transition]
        state = active_state(case)
        answer = case["stages"][0]["answer"]
        rendered = {}

        def render_stage(
            target_state,
            api_key,
            operator_text,
            theme,
            output_wav=engine.OUTPUT_WAV,
            **kwargs,
        ):
            rendered["operator_text"] = operator_text
            rendered["opening_turns"] = kwargs["opening_turns"]
            rendered["next_stage_dialogue"] = target_state["case"]["stages"][
                target_state["current_stage"]
            ]["dialogue_turns"]
            self.write_synthetic_audio(output_wav=output_wav)

        state_path = Path(self.temporary_directory.name) / "case_state.json"
        history_path = Path(self.temporary_directory.name) / "case_history.json"
        with (
            patch.object(engine, "STATE_FILE", str(state_path)),
            patch.object(engine, "HISTORY_FILE", str(history_path)),
            patch.object(engine, "get_api_key", return_value="offline-test-key"),
            patch.object(engine, "_render_case_stage", side_effect=render_stage) as render,
        ):
            engine.save_state(state)
            engine.handle_dial(answer)
            committed = engine.load_state()

        self.assertEqual(committed["current_stage"], 1)
        self.assertEqual(committed["lives_left"], committed["max_lives"])
        self.assertEqual(render.call_count, 1)
        self.assertIsNone(rendered["operator_text"])
        self.assertEqual(rendered["opening_turns"], [transition])
        self.assertEqual(
            rendered["next_stage_dialogue"],
            case["stages"][1]["dialogue_turns"],
        )

    def test_accepted_answer_retry_after_failed_notification_replays_without_penalty(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            first_job = "123456789012"
            retry_job = "123456789013"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render,
            ):
                engine.save_state(state)
                engine.handle_dial(answer, str(Path(directory) / f"{first_job}.wav"))
                accepted = engine.load_state()
                retained = engine._gameplay_recording_path(
                    accepted["accepted_answers"][0]["recording_file"]
                )
                original_audio = Path(retained).read_bytes()
                self.assertTrue(
                    engine.record_gameplay_notification(first_job, "webhook_failed")
                )

                engine.handle_dial(answer, str(Path(directory) / f"{retry_job}.wav"))
                replayed = engine.load_state()

            self.assertEqual(replayed["current_stage"], 1)
            self.assertEqual(replayed["lives_left"], replayed["max_lives"])
            self.assertEqual(Path(engine.OUTPUT_WAV).read_bytes(), original_audio)
            self.assertEqual(render.call_count, 1)

    def test_interrupted_notification_replays_committed_audio_before_next_action(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            first_job = "123456789012"
            replay_job = "123456789013"
            next_job = "123456789014"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "OUTPUT_WAV", str(media_directory / "last_call.wav")),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
            ):
                engine.save_state(state)
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render:
                    engine.handle_dial(answer, str(media_directory / f"{first_job}.wav"))
                    committed = engine.load_state()
                    retained_path = engine._gameplay_recording_path(
                        committed["last_transition"]["recording_file"]
                    )
                    expected_audio = Path(retained_path).read_bytes()

                    # The next process/job sees a committed action whose webhook
                    # outcome was never persisted.
                    engine.handle_dial(
                        "1111", str(media_directory / f"{replay_job}.wav")
                    )
                    recovered = engine.load_state()
                    self.assertEqual(recovered["current_stage"], 1)
                    self.assertEqual(recovered["lives_left"], recovered["max_lives"])
                    self.assertEqual(
                        Path(media_directory / f"{replay_job}.wav").read_bytes(),
                        expected_audio,
                    )
                    self.assertTrue(
                        engine.record_gameplay_notification(
                            replay_job, "webhook_accepted"
                        )
                    )

                    engine.handle_dial(
                        "1111", str(media_directory / f"{next_job}.wav")
                    )
                    self.assertEqual(engine.load_state()["lives_left"], 4)

            self.assertEqual(render.call_count, 2)

    def test_failed_hint_audio_does_not_consume_hint_and_retry_uses_same_hint(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            retry_audio = Path(directory) / "123456789012.wav"
            replay_audio = Path(directory) / "123456789013.wav"
            state = active_state(valid_case())
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
            ):
                engine.save_state(state)
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial("0101")
                self.assertEqual(engine.load_state()["hint_index"], 0)
                self.assertEqual(engine.load_state()["current_stage"], 0)
                self.assertEqual(
                    engine.load_state()["pending_transition"]["audio"]["operator_text"],
                    "Switchboard Hint Line, hint number 1. Listen for the numbers.",
                )

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render:
                    engine.handle_dial("0101", str(retry_audio))
                saved = engine.load_state()
                self.assertTrue(
                    engine.record_gameplay_notification(
                        "123456789012", "webhook_failed"
                    )
                )
                engine.handle_dial("0101", str(replay_audio))
                after_replay = engine.load_state()

            self.assertEqual(saved["hint_index"], 1)
            self.assertEqual(after_replay["hint_index"], 1)
            self.assertEqual(
                render.call_args.kwargs["op_text"],
                "Switchboard Hint Line, hint number 1. Listen for the numbers.",
            )
            self.assertTrue(engine._validate_asterisk_wav(str(replay_audio)))

    def test_failed_ending_audio_keeps_case_until_ending_is_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(engine.random, "choice", return_value="The villain escapes by train."),
            ):
                engine.save_state(state)
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial("9999")
                pending = engine.load_state()
                self.assertTrue(pending["active"])
                self.assertNotIn("terminal_outcome", pending)
                self.assertEqual(
                    pending["pending_transition"]["audio"]["caller_text"],
                    "The villain escapes by train.",
                )

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ):
                    engine.handle_dial("9999")
                terminal = engine.load_state()

            self.assertFalse(terminal["active"])
            self.assertEqual(terminal["terminal_outcome"], "failure")
            self.assertTrue(
                engine._validate_asterisk_wav(
                    engine._gameplay_recording_path(
                        terminal["last_transition"]["recording_file"]
                    )
                )
            )

    def test_terminal_success_and_exhausted_lives_wait_for_ending_audio(self):
        for outcome in ("success", "exhausted_lives"):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as directory:
                state_path = Path(directory) / "case_state.json"
                history_path = Path(directory) / "case_history.json"
                state = active_state(
                    valid_case(stage_count=1 if outcome == "success" else 5)
                )
                if outcome == "exhausted_lives":
                    state["lives_left"] = 1
                    answer = state["case"]["stages"][0]["answer"]
                    code = next(
                        candidate
                        for candidate in ("1111", "2222", "3333", "4444")
                        if candidate != answer
                    )
                else:
                    code = state["case"]["stages"][0]["answer"]

                with (
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(history_path)),
                    patch.object(engine, "get_api_key", return_value="offline-test-key"),
                ):
                    engine.save_state(state)
                    with patch.object(
                        engine,
                        "render_call",
                        side_effect=engine.GeminiRequestError("timeout"),
                    ):
                        with self.assertRaises(engine.GeminiRequestError):
                            engine.handle_dial(code)
                    pending = engine.load_state()
                    self.assertTrue(pending["active"])
                    self.assertEqual(pending["lives_left"], state["lives_left"])
                    self.assertNotIn("terminal_outcome", pending)

                    with patch.object(
                        engine,
                        "render_call",
                        side_effect=self.write_synthetic_audio,
                    ):
                        engine.handle_dial(code)
                    terminal = engine.load_state()

                self.assertFalse(terminal["active"])
                self.assertEqual(
                    terminal["terminal_outcome"],
                    "success" if outcome == "success" else "failure",
                )
                if outcome == "exhausted_lives":
                    self.assertEqual(terminal["lives_left"], 0)

    def test_failed_answer_transition_blocks_guess_without_penalty_and_can_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
            ):
                engine.save_state(state)
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial(answer)

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render:
                    engine.handle_dial("1111")
                deferred = engine.load_state()
                self.assertEqual(deferred["current_stage"], 0)
                self.assertEqual(deferred["lives_left"], deferred["max_lives"])
                self.assertEqual(
                    deferred["pending_transition"]["action_code"], answer
                )
                render.assert_called_once()
                self.assertIn(
                    "last accepted request is still being restored",
                    render.call_args.kwargs["op_text"],
                )

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ):
                    engine.handle_dial(answer)
                recovered = engine.load_state()
                self.assertEqual(recovered["current_stage"], 1)
                self.assertEqual(recovered["lives_left"], recovered["max_lives"])

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ):
                    engine.handle_dial("1111")
                self.assertEqual(engine.load_state()["lives_left"], 4)

    def test_failed_case_opening_retry_does_not_generate_replacement_case(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(engine, "generate_full_case", return_value=state) as generator,
            ):
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial("1101")
                pending = engine.load_state()
                case_id = pending["case_id"]
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ):
                    engine.handle_dial("1101")
                recovered = engine.load_state()

            generator.assert_called_once_with(
                "11", 1, "offline-test-key", persist_active=False
            )
            self.assertEqual(recovered["case_id"], case_id)
            self.assertNotIn("pending_transition", recovered)

    def test_repeated_webhook_failures_defer_only_once_and_do_not_charge_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            first_job = "123456789012"
            recovery_job = "123456789013"
            guess_job = "123456789014"

            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render,
            ):
                engine.save_state(state)
                engine.handle_dial(
                    answer, str(media_directory / f"{first_job}.wav")
                )
                self.assertTrue(
                    engine.record_gameplay_notification(first_job, "webhook_failed")
                )

                engine.handle_dial(
                    "1111", str(media_directory / f"{recovery_job}.wav")
                )
                after_recovery = engine.load_state()
                self.assertEqual(after_recovery["current_stage"], 1)
                self.assertEqual(after_recovery["lives_left"], state["max_lives"])
                self.assertEqual(
                    after_recovery["last_transition"]["recovery_replay_count"], 1
                )
                self.assertTrue(
                    engine.record_gameplay_notification(
                        recovery_job, "webhook_failed"
                    )
                )

                engine.handle_dial(
                    "1111", str(media_directory / f"{guess_job}.wav")
                )
                after_guess = engine.load_state()

            self.assertEqual(after_guess["current_stage"], 1)
            self.assertEqual(after_guess["lives_left"], state["max_lives"] - 1)
            self.assertEqual(
                after_guess["last_transition"]["action"], "incorrect_answer"
            )
            self.assertEqual(render.call_count, 2)

    def test_explicit_replay_and_current_stage_recovery_bypass_failed_notification(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            first_job = "123456789012"

            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render,
            ):
                engine.save_state(state)
                engine.handle_dial(
                    answer, str(media_directory / f"{first_job}.wav")
                )
                committed = engine.load_state()
                transition_id = committed["last_transition"]["transition_id"]
                retained = engine._gameplay_recording_path(
                    committed["last_transition"]["recording_file"]
                )
                expected_audio = Path(retained).read_bytes()
                self.assertTrue(
                    engine.register_gameplay_delivery_attempt(
                        first_job, transition_id
                    )
                )
                self.assertTrue(
                    engine.record_gameplay_notification(first_job, "webhook_failed")
                )

                replay_path = media_directory / "123456789013.wav"
                engine.handle_dial("0202", str(replay_path))
                replay_context = engine.gameplay_delivery_context(
                    "123456789013", "0202"
                )
                self.assertEqual(replay_context["transition_id"], transition_id)
                self.assertTrue(
                    engine.register_gameplay_delivery_attempt(
                        "123456789013", transition_id
                    )
                )
                stage_path = media_directory / "123456789014.wav"
                engine.handle_dial("0505", str(stage_path))
                recovery_context = engine.gameplay_delivery_context(
                    "123456789014", "0505"
                )
                self.assertEqual(recovery_context["transition_id"], transition_id)
                self.assertTrue(
                    engine.register_gameplay_delivery_attempt(
                        "123456789014", transition_id
                    )
                )
                recovered = engine.load_state()

            self.assertEqual(replay_path.read_bytes(), expected_audio)
            self.assertEqual(stage_path.read_bytes(), expected_audio)
            self.assertEqual(recovered["current_stage"], 1)
            self.assertEqual(recovered["lives_left"], state["max_lives"])
            self.assertEqual(render.call_count, 1)
            self.assertEqual(
                recovered["last_transition"]["delivery_attempt_job_id"],
                "123456789014",
            )

    def test_give_up_is_available_after_unresolved_notification_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            answer_job = "123456789012"
            give_up_job = "123456789013"

            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(engine.random, "choice", return_value="The villain escapes."),
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
            ):
                engine.save_state(state)
                engine.handle_dial(
                    answer, str(media_directory / f"{answer_job}.wav")
                )
                retained = engine.load_state()["last_transition"]["recording_file"]
                self.assertTrue(
                    engine.record_gameplay_notification(
                        answer_job, "webhook_failed"
                    )
                )
                engine.handle_dial(
                    "9999", str(media_directory / f"{give_up_job}.wav")
                )
                terminal = engine.load_state()

            self.assertFalse(terminal["active"])
            self.assertEqual(terminal["terminal_outcome"], "failure")
            self.assertEqual(terminal["current_stage"], 1)
            self.assertTrue(
                (media_directory / retained).is_file()
            )
            self.assertFalse(
                engine.record_gameplay_notification(
                    answer_job, "webhook_accepted"
                )
            )

    def test_give_up_escapes_a_pending_answer_audio_failure_without_life_loss(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]

            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(engine.random, "choice", return_value="The villain escapes."),
            ):
                engine.save_state(state)
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial(answer)
                failed_pending = engine.load_state()["pending_transition"]

                with patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ):
                    engine.handle_dial("9999")
                terminal = engine.load_state()

            self.assertEqual(terminal["terminal_outcome"], "failure")
            self.assertEqual(terminal["lives_left"], state["max_lives"])
            self.assertNotIn("pending_transition", terminal)
            self.assertTrue(
                any(
                    entry.get("transition_id") == failed_pending["transition_id"]
                    and entry.get("pending_transition", {}).get("audio")
                    == failed_pending["audio"]
                    for entry in terminal["recovery_archive"]
                )
            )

    def test_new_case_escapes_pending_answer_failure_and_preserves_its_recipe(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            replacement = active_state(valid_case(), theme_code="12")
            replacement["case_id"] = "replacement-after-failure"

            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine, "generate_full_case", return_value=replacement
                ) as generate,
            ):
                engine.save_state(state)
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial(answer)
                pending = engine.load_state()["pending_transition"]

                with patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ):
                    engine.handle_dial("1201")
                new_case = engine.load_state()

            generate.assert_called_once_with(
                "12", 1, "offline-test-key", persist_active=False
            )
            self.assertEqual(new_case["case_id"], "replacement-after-failure")
            self.assertNotIn("pending_transition", new_case)
            self.assertTrue(
                any(
                    entry.get("transition_id") == pending["transition_id"]
                    and entry.get("pending_transition", {}).get("audio")
                    == pending["audio"]
                    for entry in new_case["recovery_archive"]
                )
            )

    def test_legacy_answer_that_is_now_a_theme_code_completes_active_case(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            state["case_id"] = "legacy-case-with-2801-answer"
            state["case"]["stages"][0]["answer"] = "2801"
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
                patch.object(
                    engine,
                    "generate_full_case",
                    side_effect=AssertionError(
                        "a saved answer must not start a new case"
                    ),
                ) as generate,
            ):
                engine.save_state(state)
                engine.handle_dial("2801")
                completed_stage = engine.load_state()

            generate.assert_not_called()
            self.assertEqual(completed_stage["case_id"], state["case_id"])
            self.assertEqual(completed_stage["theme_code"], "11")
            self.assertEqual(completed_stage["current_stage"], 1)
            self.assertEqual(completed_stage["lives_left"], completed_stage["max_lives"])

    def test_new_case_after_unresolved_delivery_preserves_old_recording_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            answer_job = "123456789012"
            new_state = active_state(valid_case(), theme_code="12")
            new_state["case_id"] = "replacement-case"

            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine,
                    "generate_full_case",
                    return_value=new_state,
                ) as generate,
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
            ):
                engine.save_state(state)
                engine.handle_dial(
                    answer, str(media_directory / f"{answer_job}.wav")
                )
                old_transition = engine.load_state()["last_transition"]
                old_recording = old_transition["recording_file"]
                self.assertTrue(
                    engine.register_gameplay_delivery_attempt(
                        answer_job, old_transition["transition_id"]
                    )
                )
                self.assertTrue(
                    engine.record_gameplay_notification(
                        answer_job, "webhook_failed"
                    )
                )

                engine.handle_dial("1201", str(media_directory / "123456789013.wav"))
                replacement = engine.load_state()

            generate.assert_called_once_with(
                "12", 1, "offline-test-key", persist_active=False
            )
            self.assertEqual(replacement["case_id"], "replacement-case")
            self.assertTrue(
                any(
                    entry["transition_id"] == old_transition["transition_id"]
                    for entry in replacement["recovery_archive"]
                )
            )
            self.assertFalse(
                engine.record_gameplay_delivery(
                    answer_job,
                    old_transition["transition_id"],
                    "playback_completed",
                )
            )
            self.assertEqual(
                replacement["last_transition"]["action"], "case_opening"
            )
            self.assertTrue((media_directory / old_recording).is_file())

    def test_obsolete_accepted_answer_is_a_current_stage_wrong_guess(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case(stage_count=5))
            obsolete_answer = state["case"]["stages"][0]["answer"]

            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
            ):
                engine.save_state(state)
                for stage in state["case"]["stages"][:4]:
                    engine.handle_dial(stage["answer"])
                before_guess = engine.load_state()
                engine.handle_dial(obsolete_answer)
                after_guess = engine.load_state()

            self.assertEqual(after_guess["current_stage"], 4)
            self.assertEqual(
                after_guess["lives_left"], before_guess["lives_left"] - 1
            )
            self.assertEqual(
                after_guess["last_transition"]["action"], "incorrect_answer"
            )

    def test_notification_updates_are_idempotent_monotonic_and_transition_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            first_job = "123456789012"
            replay_job = "123456789013"
            newer_job = "123456789014"

            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
            ):
                engine.save_state(state)
                engine.handle_dial(
                    answer, str(media_directory / f"{first_job}.wav")
                )
                transition_id = engine.load_state()["last_transition"]["transition_id"]
                self.assertTrue(
                    engine.record_gameplay_notification(first_job, "webhook_failed")
                )
                engine.handle_dial(
                    answer, str(media_directory / f"{replay_job}.wav")
                )
                self.assertFalse(
                    engine.record_gameplay_notification(
                        first_job, "webhook_accepted"
                    )
                )
                self.assertTrue(
                    engine.record_gameplay_notification(
                        replay_job, "webhook_accepted"
                    )
                )
                self.assertTrue(
                    engine.record_gameplay_notification(
                        replay_job, "webhook_accepted"
                    )
                )
                self.assertTrue(
                    engine.record_gameplay_notification(
                        replay_job, "webhook_failed"
                    )
                )
                self.assertEqual(
                    engine.load_state()["last_transition"]["notification_status"],
                    "webhook_accepted",
                )

                engine.handle_dial(
                    "1111", str(media_directory / f"{newer_job}.wav")
                )
                self.assertFalse(
                    engine.record_gameplay_notification(
                        replay_job, "webhook_failed"
                    )
                )
                current = engine.load_state()

            self.assertNotEqual(
                current["last_transition"]["transition_id"], transition_id
            )
            self.assertEqual(current["last_transition"]["action"], "incorrect_answer")
            self.assertEqual(current["lives_left"], state["max_lives"] - 1)

    def test_delivery_attempts_are_transition_scoped_and_failed_answers_replay_safely(self):
        with tempfile.TemporaryDirectory() as directory:
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            original_job = "123456789012"
            replay_job = "123456789013"

            with (
                patch.object(engine, "MEDIA_DIR", str(media_directory)),
                patch.object(engine, "OUTPUT_WAV", str(media_directory / "last_call.wav")),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
            ):
                engine.save_state(state)
                engine.handle_dial(
                    answer, str(media_directory / f"{original_job}.wav")
                )
                transition_id = engine.load_state()["last_transition"]["transition_id"]
                self.assertTrue(
                    engine.register_gameplay_delivery_attempt(
                        original_job, transition_id
                    )
                )
                for event in (
                    "ready_webhook_accepted",
                    "origination_claimed",
                    "origination_requested",
                    "answered",
                    "playback_started",
                ):
                    self.assertTrue(
                        engine.record_gameplay_delivery(
                            original_job, transition_id, event
                        ),
                        event,
                    )
                self.assertTrue(
                    engine.record_gameplay_delivery(
                        original_job, transition_id, "playback_failed"
                    )
                )
                failed = engine.load_state()
                self.assertTrue(engine._notification_is_unresolved(failed["last_transition"]))
                self.assertEqual(failed["current_stage"], 1)
                self.assertEqual(failed["lives_left"], state["max_lives"])

                engine.handle_dial(
                    answer, str(media_directory / f"{replay_job}.wav")
                )
                self.assertTrue(
                    engine.register_gameplay_delivery_attempt(
                        replay_job, transition_id
                    )
                )
                replayed = engine.load_state()
                self.assertEqual(replayed["current_stage"], 1)
                self.assertEqual(replayed["lives_left"], state["max_lives"])
                self.assertFalse(
                    engine.record_gameplay_delivery(
                        original_job, transition_id, "playback_completed"
                    )
                )

                for event in (
                    "ready_webhook_accepted",
                    "origination_claimed",
                    "origination_requested",
                    "answered",
                    "playback_started",
                    "playback_completed",
                ):
                    self.assertTrue(
                        engine.record_gameplay_delivery(
                            replay_job, transition_id, event
                        ),
                        event,
                    )
                delivered = engine.load_state()
                self.assertEqual(
                    delivered["last_transition"]["delivery_status"],
                    "playback_completed",
                )
                self.assertFalse(
                    engine._notification_is_unresolved(
                        delivered["last_transition"]
                    )
                )

                engine.handle_dial(
                    state["case"]["stages"][1]["answer"],
                    str(media_directory / "123456789014.wav"),
                )
                self.assertEqual(engine.load_state()["current_stage"], 2)

    def test_success_ending_is_retained_and_repeat_answer_recovers_it(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case(stage_count=1))
            answer = state["case"]["stages"][0]["answer"]
            job_id = "123456789012"
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
                patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render,
            ):
                engine.save_state(state)
                engine.handle_dial(answer, str(Path(directory) / f"{job_id}.wav"))
                completed = engine.load_state()
                self.assertEqual(completed["terminal_outcome"], "success")
                self.assertFalse(completed["active"])
                retained = engine._gameplay_recording_path(
                    completed["accepted_answers"][0]["recording_file"]
                )
                ending_audio = Path(retained).read_bytes()
                self.assertTrue(
                    engine.record_gameplay_notification(job_id, "webhook_failed")
                )

                engine.handle_dial(answer)
                repeated = engine.load_state()

            self.assertEqual(repeated["terminal_outcome"], "success")
            self.assertFalse(repeated["active"])
            self.assertEqual(Path(engine.OUTPUT_WAV).read_bytes(), ending_audio)
            self.assertEqual(render.call_count, 1)

    def test_modular_multi_character_endings_use_and_replay_transactional_audio(self):
        success_turns = [
            {"speaker": "William Murdoch", "text": "The records are safe."},
            {"speaker": "Julia Ogden", "text": "Your deductions made that possible."},
        ]
        failure_turns = [
            {"speaker": "William Murdoch", "text": "The records cannot all be saved."},
            {"speaker": "Julia Ogden", "text": "The evidence still helped us protect the callers."},
        ]
        alternate_failure_turns = [
            {"speaker": "William Murdoch", "text": "The west wing must be sealed."},
            {"speaker": "Julia Ogden", "text": "We can still move everyone to safety."},
        ]
        third_failure_turns = [
            {"speaker": "William Murdoch", "text": "The signal has gone quiet."},
            {"speaker": "Julia Ogden", "text": "But the earlier warning kept the ferry clear."},
        ]
        for outcome in ("success", "failure"):
            with self.subTest(outcome=outcome):
                state = active_state(valid_case(stage_count=1))
                state["case"]["creative_contract_version"] = (
                    engine.modular_generation.ADVENTURE_CONTRACT_VERSION
                )
                state["case"]["success_ending_dialogue"] = success_turns
                state["case"]["failure_ending_dialogues"] = [
                    failure_turns,
                    alternate_failure_turns,
                    third_failure_turns,
                ]
                state["case"]["failure_endings"] = [
                    " ".join(turn["text"] for turn in ending)
                    for ending in state["case"]["failure_ending_dialogues"]
                ]
                state["case"]["voice_profiles"] = {
                    "William Murdoch": {"voice": "Iapetus", "style": "Measured."},
                    "Julia Ogden": {"voice": "Aoede", "style": "Calm."},
                }
                state_path = Path(self.temporary_directory.name) / f"{outcome}.json"
                history_path = Path(self.temporary_directory.name) / f"{outcome}_history.json"
                job_id = "123456789012"
                output_path = Path(self.temporary_directory.name) / f"{job_id}.wav"
                code = (
                    state["case"]["stages"][0]["answer"]
                    if outcome == "success"
                    else "9999"
                )
                with (
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(history_path)),
                    patch.object(engine, "get_api_key", return_value="offline-test-key"),
                    patch.object(
                        engine.random,
                        "choice",
                        return_value=state["case"]["failure_endings"][0],
                    ),
                ):
                    engine.save_state(state)
                    with patch.object(
                        engine,
                        "render_call",
                        side_effect=engine.GeminiRequestError("timeout"),
                    ):
                        with self.assertRaises(engine.GeminiRequestError):
                            engine.handle_dial(code, str(output_path))
                    pending = engine.load_state()
                    expected_turns = (
                        success_turns if outcome == "success" else failure_turns
                    )
                    self.assertEqual(
                        pending["pending_transition"]["audio"]["dialogue_turns"],
                        expected_turns,
                    )
                    with patch.object(
                        engine,
                        "render_call",
                        side_effect=self.write_synthetic_audio,
                    ) as render:
                        engine.handle_dial(code, str(output_path))
                    completed = engine.load_state()
                    self.assertEqual(
                        render.call_args.kwargs["dialogue_turns"],
                        expected_turns,
                    )
                    retained_path = engine._gameplay_recording_path(
                        completed["last_transition"]["recording_file"]
                    )
                    retained_audio = Path(retained_path).read_bytes()

                    if outcome == "success":
                        self.assertTrue(
                            engine.record_gameplay_notification(
                                job_id, "webhook_failed"
                            )
                        )
                        engine.handle_dial(code)
                        self.assertEqual(
                            Path(engine.OUTPUT_WAV).read_bytes(),
                            retained_audio,
                        )
                        self.assertEqual(render.call_count, 1)

    def test_restart_before_audio_preparation_keeps_pending_answer_retryable(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
            ):
                engine.save_state(state)
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial(answer)

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=AssertionError("startup recovery must not synthesize"),
                ):
                    self.assertFalse(engine.recover_pending_gameplay_transition())

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ):
                    engine.handle_dial(answer)
                recovered = engine.load_state()

            self.assertEqual(recovered["current_stage"], 1)
            self.assertNotIn("pending_transition", recovered)

    def test_restart_after_audio_preparation_commits_retained_recording_once(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            answer = state["case"]["stages"][0]["answer"]
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
            ):
                engine.save_state(state)
                with (
                    patch.object(
                        engine,
                        "render_call",
                        side_effect=self.write_synthetic_audio,
                    ),
                    patch.object(
                        engine,
                        "_commit_pending_gameplay_transition",
                        side_effect=RuntimeError("simulated interruption"),
                    ),
                ):
                    with self.assertRaisesRegex(
                        RuntimeError, "simulated interruption"
                    ):
                        engine.handle_dial(answer)
                pending = engine.load_state()
                transition_id = pending["pending_transition"]["transition_id"]
                self.assertEqual(pending["current_stage"], 0)
                self.assertEqual(pending["pending_transition"]["phase"], "audio_prepared")

                with patch.object(
                    engine,
                    "get_api_key",
                    side_effect=AssertionError("retained audio must be reused"),
                ):
                    self.assertTrue(engine.recover_pending_gameplay_transition())
                    committed = engine.load_state()
                    self.assertEqual(committed["current_stage"], 1)
                    self.assertEqual(
                        committed["last_transition"]["transition_id"], transition_id
                    )
                    self.assertFalse(engine.recover_pending_gameplay_transition())

    def test_wrong_guess_audio_failure_and_duplicate_delivery_do_not_double_deduct(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            state = active_state(valid_case())
            first_job = "123456789012"
            retry_job = "123456789013"
            with (
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="offline-test-key"),
            ):
                engine.save_state(state)
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=engine.GeminiRequestError("timeout"),
                ):
                    with self.assertRaises(engine.GeminiRequestError):
                        engine.handle_dial("1111", str(Path(directory) / f"{first_job}.wav"))
                self.assertEqual(engine.load_state()["lives_left"], 5)

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ):
                    engine.handle_dial("1111", str(Path(directory) / f"{first_job}.wav"))
                self.assertEqual(engine.load_state()["lives_left"], 4)
                self.assertTrue(
                    engine.record_gameplay_notification(first_job, "webhook_failed")
                )
                engine.handle_dial("1111", str(Path(directory) / f"{retry_job}.wav"))
                self.assertEqual(engine.load_state()["lives_left"], 4)
                self.assertTrue(
                    engine.record_gameplay_notification(
                        retry_job, "webhook_accepted"
                    )
                )

                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ):
                    engine.handle_dial(
                        "2222", str(Path(directory) / "123456789014.wav")
                    )
                self.assertEqual(engine.load_state()["lives_left"], 3)
                self.assertTrue(
                    engine.record_gameplay_notification(
                        "123456789014", "webhook_accepted"
                    )
                )
                with patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ):
                    engine.handle_dial(
                        "2222", str(Path(directory) / "123456789015.wav")
                    )
                self.assertEqual(engine.load_state()["lives_left"], 2)

    def test_existing_five_stage_save_remains_playable_and_progresses(self):
        with tempfile.TemporaryDirectory() as directory:
            state = active_state(legacy_case())
            state.pop("stage_count")
            state_path = Path(directory) / "case_state.json"
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
            ):
                engine.save_state(state)
                engine.handle_dial(state["case"]["stages"][0]["answer"])
                progress = engine.load_state()
            self.assertEqual(progress["stage_count"], 5)
            self.assertEqual(progress["current_stage"], 1)
            self.assertEqual(len(progress["case"]["stages"]), 5)

    def test_progression_and_completion_support_short_and_long_cases(self):
        for stage_count in (5, 7, 10):
            with self.subTest(stage_count=stage_count), tempfile.TemporaryDirectory() as directory:
                state = active_state(valid_case(stage_count=stage_count))
                state_path = Path(directory) / "case_state.json"
                history_path = Path(directory) / "case_history.json"
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(history_path)),
                    patch.object(engine, "get_api_key", return_value="test-key"),
                    patch.object(
                        engine, "render_call", side_effect=self.write_synthetic_audio
                    ),
                ):
                    engine.save_state(state)
                    for index, stage in enumerate(state["case"]["stages"]):
                        engine.handle_dial(stage["answer"])
                        current = engine.load_state()
                        if index < stage_count - 1:
                            self.assertEqual(current["current_stage"], index + 1)
                            self.assertEqual(current["stage_count"], stage_count)
                            self.assertEqual(current["lives_left"], current["max_lives"])
                    self.assertEqual(
                        engine.load_state()["terminal_outcome"], "success"
                    )
                    history = engine.load_case_history()
                self.assertEqual(history[-1]["stage_count"], stage_count)
                self.assertEqual(history[-1]["outcome"], "success")

    def test_hints_lives_recap_and_pause_resume_keep_variable_stage_context(self):
        with tempfile.TemporaryDirectory() as directory:
            state = active_state(valid_case(stage_count=7))
            state_path = Path(directory) / "case_state.json"
            render = unittest.mock.Mock(side_effect=self.write_synthetic_audio)
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(engine, "render_call", render),
            ):
                engine.save_state(state)
                for index in range(3):
                    job_id = f"{index + 1:012d}"
                    engine.handle_dial(
                        "0101", str(Path(directory) / f"{job_id}.wav")
                    )
                    engine.record_gameplay_notification(
                        job_id, "webhook_accepted"
                    )
                self.assertEqual(engine.load_state()["hint_index"], 2)
                engine.handle_dial("1111")
                self.assertEqual(engine.load_state()["lives_left"], 4)
                engine.handle_dial(state["case"]["stages"][0]["answer"])
                progressed = engine.load_state()
                self.assertEqual(progressed["lives_left"], 5)
                self.assertEqual(progressed["hint_index"], 0)

                engine.handle_dial("0303")
                self.assertIn("Stage 2 of 7", render.call_args.kwargs["op_text"])
                engine.handle_dial("0404")
                self.assertEqual(engine.load_case_history()[-1]["outcome"], "paused")
                engine.handle_dial("0505")
                self.assertTrue(engine.load_state()["active"])
                stage_lines = [
                    call.kwargs.get("op_text", "")
                    for call in render.call_args_list
                    if "Stage 2 of 7" in call.kwargs.get("op_text", "")
                ]
                self.assertTrue(stage_lines)

    def test_resume_uses_current_operator_line_and_reuses_cached_dialogue(self):
        state = active_state(valid_case())
        state["case_id"] = "case-cache-test"
        state_path = Path(engine.BASE_DIR) / "case_state.json"
        history_path = Path(engine.BASE_DIR) / "case_history.json"
        pcm = engine.synth_tone_pcm24k(440, 0.1)
        operator_lines = []

        def fake_tts(text, *args, **kwargs):
            operator_lines.append(text)
            return pcm

        with (
            patch.object(engine, "STATE_FILE", str(state_path)),
            patch.object(engine, "HISTORY_FILE", str(history_path)),
            patch.object(engine, "get_api_key", return_value="test-key"),
            patch.object(engine, "gemini_tts_pcm24k", side_effect=fake_tts),
            patch.object(engine, "gemini_tts_multi_pcm24k", return_value=pcm) as multi,
            patch.object(engine.shutil, "which", return_value=None),
        ):
            engine.save_state(state)
            engine.handle_dial("0505")
            engine.handle_dial("0404")
            engine.handle_dial("0505")

        self.assertEqual(
            operator_lines,
            [
                "Your case is still active. Repeating stage 1 of 5.",
                "Your case is safely paused. Dial zero, five, zero, five whenever you are ready to resume.",
                "Welcome back. Resuming stage 1 of 5.",
            ],
        )
        multi.assert_called_once()

    def test_stage_audio_cache_isolated_by_case_and_stage(self):
        state = active_state(valid_case())
        state["case_id"] = "first-case"
        pcm = engine.synth_tone_pcm24k(440, 0.1)
        with (
            patch.object(engine, "gemini_tts_multi_pcm24k", return_value=pcm) as multi,
            patch.object(engine, "gemini_tts_pcm24k", return_value=pcm),
            patch.object(engine.shutil, "which", return_value=None),
        ):
            engine._render_case_stage(
                state,
                "test-key",
                "The first connection.",
                engine.THEMES["11"],
                output_wav=engine.OUTPUT_WAV,
            )
            other_case = copy.deepcopy(state)
            other_case["case_id"] = "second-case"
            engine._render_case_stage(
                other_case,
                "test-key",
                "The first connection.",
                engine.THEMES["11"],
                output_wav=engine.OUTPUT_WAV,
            )
            other_stage = copy.deepcopy(state)
            other_stage["current_stage"] = 1
            engine._render_case_stage(
                other_stage,
                "test-key",
                "The first connection.",
                engine.THEMES["11"],
                output_wav=engine.OUTPUT_WAV,
            )

        self.assertEqual(multi.call_count, 3)

    def test_five_lives_and_three_lives_remain_tied_to_difficulty(self):
        for difficulty in range(1, 6):
            with self.subTest(difficulty=difficulty), tempfile.TemporaryDirectory() as directory:
                state = active_state(valid_case(), difficulty=difficulty)
                state_path = Path(directory) / "case_state.json"
                expected_lives = 5 if difficulty <= 2 else 3
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                    patch.object(engine, "get_api_key", return_value="test-key"),
                    patch.object(
                        engine, "render_call", side_effect=self.write_synthetic_audio
                    ),
                ):
                    engine.save_state(state)
                    engine.handle_dial("1111")
                    self.assertEqual(engine.load_state()["lives_left"], expected_lives - 1)
                    engine.handle_dial(state["case"]["stages"][0]["answer"])
                    self.assertEqual(engine.load_state()["lives_left"], expected_lives)

    def test_case_history_is_separate_non_spoiler_and_hint_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            state = active_state(valid_case())
            state["case_id"] = "case-history-non-spoiler-test"
            state["case"]["case_title"] = f"A {state['villain_name']} Enigma"
            state["case"]["case_summary"] = (
                f"An intercepted message names {state['villain_name']} and "
                f"mentions {state['case']['stages'][0]['answer']}."
            )
            state["hint_index"] = 2
            state_path = Path(directory) / "case_state.json"
            history_path = Path(directory) / "case_history.json"
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(history_path)),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(
                    engine,
                    "render_call",
                    side_effect=self.write_synthetic_audio,
                ) as render,
            ):
                engine.save_state(state)
                loaded_state = engine.load_state()
                archived = engine.load_case_history()[-1]
                self.assertEqual(loaded_state["current_stage"], 0)
                self.assertEqual(archived["outcome"], "in_progress")
                self.assertEqual(archived["stage_count"], 5)
                self.assertEqual(
                    archived["puzzle_styles"],
                    [stage["puzzle_style"] for stage in state["case"]["stages"]],
                )
                self.assertEqual(
                    archived["reasoning_patterns"],
                    [
                        stage["reasoning_pattern"]
                        for stage in state["case"]["stages"]
                    ],
                )
                self.assertEqual(archived["supporting_characters"], ["William Murdoch", "Julia Ogden"])
                self.assertIsNone(archived["principal_antagonist"])
                self.assertIsNotNone(archived["started_at"])
                self.assertNotIn("stages", archived)
                self.assertTrue(all(stage["answer"] not in json.dumps(archived) for stage in state["case"]["stages"]))
                self.assertNotIn(state["villain_name"], json.dumps(archived))

                engine.handle_dial(state["case"]["stages"][0]["answer"])
                for stage in state["case"]["stages"][1:]:
                    engine.handle_dial(stage["answer"])
                completed = engine.load_case_history()[-1]
                self.assertEqual(completed["outcome"], "success")
                self.assertEqual(completed["principal_antagonist"], state["villain_name"])
                self.assertIsNotNone(completed["completed_at"])
                self.assertEqual(render.call_args.kwargs["caller_text"], state["case"]["victory_caller"])

    def test_failure_outcome_is_not_a_score_tier_and_uses_story_variant(self):
        for failure_mode in ("give_up", "out_of_lives"):
            with self.subTest(failure_mode=failure_mode), tempfile.TemporaryDirectory() as directory:
                state = active_state(valid_case())
                state["hint_index"] = 2
                state_path = Path(directory) / "case_state.json"
                history_path = Path(directory) / "case_history.json"
                with (
                    patch.object(engine, "BASE_DIR", directory),
                    patch.object(engine, "STATE_FILE", str(state_path)),
                    patch.object(engine, "HISTORY_FILE", str(history_path)),
                    patch.object(engine, "get_api_key", return_value="test-key"),
                    patch.object(
                        engine,
                        "render_call",
                        side_effect=self.write_synthetic_audio,
                    ) as render,
                    patch.object(
                        engine.random,
                        "choice",
                        return_value="The villain seals the manor gates.",
                    ),
                ):
                    engine.save_state(state)
                    if failure_mode == "give_up":
                        engine.handle_dial("9999")
                    else:
                        for attempt in range(state["max_lives"]):
                            engine.handle_dial(f"{1110 + attempt:04d}")
                    history = engine.load_case_history()
                self.assertEqual(history[-1]["outcome"], "failure")
                self.assertEqual(
                    render.call_args.kwargs["caller_text"],
                    "The villain seals the manor gates.",
                )
                self.assertFalse(
                    any(key in history[-1] for key in ("score", "rank", "achievements"))
                )

    def test_pause_and_resume_keep_the_current_stage_and_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "case_state.json"
            state = {
                "active": True,
                "theme_code": "11",
                "theme_name": engine.THEMES["11"]["name"],
                "difficulty": 1,
                "difficulty_name": engine.DIFFICULTY_PROFILES[1]["name"],
                "max_lives": 5,
                "lives_left": 3,
                "current_stage": 2,
                "hint_index": 1,
                "villain_name": "Krampus",
                "case": valid_case(),
            }
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "STATE_FILE", str(state_path)),
                patch.object(engine, "HISTORY_FILE", str(Path(directory) / "case_history.json")),
                patch.object(engine, "get_api_key", return_value="test-key"),
                patch.object(
                    engine, "render_call", side_effect=self.write_synthetic_audio
                ),
            ):
                engine.save_state(state)
                engine.handle_dial("0404")
                paused_state = engine.load_state()
                self.assertFalse(paused_state["active"])
                self.assertEqual(
                    (paused_state["current_stage"], paused_state["lives_left"], paused_state["hint_index"]),
                    (2, 3, 1),
                )

                engine.handle_dial("0505")
                resumed_state = engine.load_state()
                self.assertTrue(resumed_state["active"])
                self.assertEqual(
                    (resumed_state["current_stage"], resumed_state["lives_left"], resumed_state["hint_index"]),
                    (2, 3, 1),
                )


if __name__ == "__main__":
    unittest.main()
