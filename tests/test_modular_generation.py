import copy
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mystery_phone import engine, modular_generation, puzzle_quality


THEME = "Synthetic Signal Drama"
ANSWERS = ["2468", "3579", "4682", "5726", "6834"]
CHARACTERS = ("Mara Vale", "Elias Fen")


def valid_foundation(theme=THEME, difficulty=1):
    fact_rows = [
        ("The north landing is the only dry path to the archive.", 0, "before_case", "The Operator"),
        ("I heard two bell strokes from the north gallery.", 1, "investigation", "Mara Vale"),
        ("I left the copper tag beside the tide chart.", 2, "investigation", "Elias Fen"),
        ("I kept the brass key during the first flood warning.", 3, "investigation", "Mara Vale"),
        ("The west channel fell silent before the archive light dimmed.", 4, "investigation", "Elias Fen"),
        ("The last ferry bell sounded after the water began to rise.", 5, "investigation", "Mara Vale"),
    ]
    facts = [
        {
            "fact_id": f"fact_{index}",
            "statement": statement,
            "first_revealed_stage": stage,
            "first_revealed_moment": moment,
            "disclosed_by": speaker,
        }
        for index, (statement, stage, moment, speaker) in enumerate(fact_rows)
    ]
    return {
        "schema_version": modular_generation.SCHEMA_VERSION,
        "theme": theme,
        "difficulty": difficulty,
        "case_title": "The North Landing Signal",
        "case_summary": "An old signal may help protect a riverside archive.",
        "setting": "A fictional riverside archive at dusk.",
        "atmosphere": "Close, rain-muted, and intimate.",
        "central_problem": "A rising river threatens the archive's records.",
        "opening_situation": "The keeper needs the player's help before the next tide.",
        "stakes": "Several irreplaceable records may be lost.",
        "player_role": "The player can interpret evidence the keepers cannot compare.",
        "player_contribution": "Their deductions identify a safe route and restore the signal.",
        "characters": [
            {
                "name": "Mara Vale",
                "role": "Archive conservator",
                "motivation": "Protect the community's records.",
                "relationships": "Elias is her brother and closest colleague.",
                "backstory": "She grew up beside the old ferry landing.",
                "personality": "Practical, guarded, and quietly funny.",
                "speaking_style": "Measured sentences with dry understatement.",
                "initial_knowledge": "She knows the archive and the north gallery.",
            },
            {
                "name": "Elias Fen",
                "role": "Ferry keeper",
                "motivation": "Keep people away from the unsafe west channel.",
                "relationships": "Mara is his sister; he worries she takes too many risks.",
                "backstory": "He has kept the ferry log for twelve years.",
                "personality": "Patient, wry, and protective.",
                "speaking_style": "Plain phrasing with gentle pauses.",
                "initial_knowledge": "He knows the ferry signals and tide marks.",
            },
        ],
        "opposing_force": {
            "name": "The rising river",
            "nature": "A natural hazard",
            "objective_or_cause": "Heavy rain has raised the river beyond its usual level.",
            "development": "The water reaches new channels as the evening progresses.",
            "consequences_if_successful": "The archive's lower records will be flooded.",
        },
        "chronology": [
            {
                "event_id": "event_1",
                "order": 1,
                "description": "The ferry signal was installed before the archive opened.",
                "known_by": ["Mara Vale", "Elias Fen"],
            },
            {
                "event_id": "event_2",
                "order": 2,
                "description": "The river rose after a day of heavy rain.",
                "known_by": ["Mara Vale", "Elias Fen", "The Operator"],
            },
        ],
        "established_facts": facts,
        "revelations": [],
        "progression": [
            {
                "stage": index,
                "plot_beat": f"The keepers face a new consequence in beat {index}.",
                "discovery": f"The evidence changes the situation in beat {index}.",
                "change_in_circumstance": f"The archive's options change distinctly at beat {index}.",
                "dramatic_tension": f"The siblings reconsider their plan in beat {index}.",
                "post_solution_development": f"The keepers respond to the result of beat {index}.",
            }
            for index in range(1, 6)
        ],
        "puzzle_opportunities": [
            {
                "stage": index,
                "narrative_purpose": f"Establish a useful story fact for beat {index}.",
                "player_question": f"Determine what the evidence means in beat {index}.",
                "relevant_fact_ids": [f"fact_{index - 1}", f"fact_{index}"],
                "story_consequence": f"The answer changes the plan in beat {index}.",
            }
            for index in range(1, 6)
        ],
        "success_resolution": {
            "resolution": "The records are protected and the signal is restored.",
            "player_contribution": "The player's deductions make the safe route clear.",
        },
        "failure_resolution": {
            "resolution": "The lower archive is sealed before all records are recovered.",
            "player_contribution": "The keepers acknowledge the evidence the player recovered.",
        },
    }


def valid_puzzle_blueprint(foundation=None):
    foundation = foundation or valid_foundation()
    styles = [
        "witness_contradiction",
        "alibi_timeline",
        "telephone_message",
        "logical_elimination",
        "investigative_discovery",
    ]
    patterns = [
        "unique_evidence_match",
        "chronological_ordering",
        "cross_character_corroboration",
        "two_constraint_elimination",
        "spatial_assignment",
    ]
    puzzles = []
    for index in range(1, 6):
        puzzles.append({
            "stage": index,
            "narrative_purpose": foundation["puzzle_opportunities"][index - 1][
                "narrative_purpose"
            ],
            "player_task": f"Interpret the relevant evidence for stage {index}.",
            "fact_ids": [f"fact_{index - 1}", f"fact_{index}"],
            "evidence_ids": [],
            "reasoning_mechanism": f"Use a distinct reasoning mechanism in stage {index}.",
            "puzzle_style": styles[index - 1],
            "reasoning_pattern": patterns[index - 1],
            "answer": ANSWERS[index - 1],
            "solvability_proof": (
                f"The available facts uniquely support the four digits "
                f"{ANSWERS[index - 1]}."
            ),
            "earlier_clue_dependencies": [] if index == 1 else [index - 1],
            "hints": [
                f"Notice the important detail in stage {index}.",
                f"Connect that detail with the earlier fact for stage {index}.",
                f"Compare both facts before choosing the stage {index} result.",
            ],
        })
    return {
        "schema_version": modular_generation.SCHEMA_VERSION,
        "theme": foundation["theme"],
        "difficulty": foundation["difficulty"],
        "additional_evidence": [],
        "puzzles": puzzles,
    }


def valid_script(foundation=None, puzzle_blueprint=None):
    foundation = foundation or valid_foundation()
    puzzle_blueprint = puzzle_blueprint or valid_puzzle_blueprint(foundation)
    facts = {
        fact["fact_id"]: fact for fact in foundation["established_facts"]
    }
    scenes = []
    for index in range(1, 6):
        current_fact = facts[f"fact_{index}"]
        response_speaker = (
            "Elias Fen" if current_fact["disclosed_by"] == "Mara Vale" else "Mara Vale"
        )
        scenes.append({
            "stage": index,
            "dialogue_turns": [
                {
                    "speaker": current_fact["disclosed_by"],
                    "text": current_fact["statement"],
                },
                {
                    "speaker": response_speaker,
                    "text": (
                        f"That changes how I understand the signal at stage {index}. "
                        "We should compare it with the older record."
                    ),
                },
            ],
            "success_transition": (
                [
                    {
                        "speaker": response_speaker,
                        "text": (
                            f"The water has shifted again after stage {index}; "
                            "stay with me while we check the next clue."
                        ),
                    }
                ]
                if index < 5
                else []
            ),
            "recap": (
                "Earlier you heard: "
                + facts[f"fact_{index - 1}"]["statement"]
            ),
            "wrong_reactions": [
                f"The keepers hear the river rise closer after miss {attempt}."
                for attempt in range(1, 5)
            ],
            "performance_directions": [
                {
                    "scene": "investigation",
                    "speaker": current_fact["disclosed_by"],
                    "direction": "Keep the delivery thoughtful and conversational.",
                }
            ],
            "atmospheric_cues": [
                "Rain against a high archive window, represented as non-spoken direction."
            ],
        })

    fact_dialogue_map = []
    for fact in foundation["established_facts"]:
        stage = fact["first_revealed_stage"]
        if stage == 0:
            location = "opening"
            speaker = "The Operator"
        else:
            location = "investigation"
            speaker = fact["disclosed_by"]
        fact_dialogue_map.append({
            "stage": stage,
            "fact_id": fact["fact_id"],
            "location": location,
            "speaker": speaker,
            "quote": fact["statement"],
        })

    existing = {
        (entry["stage"], entry["fact_id"])
        for entry in fact_dialogue_map
    }
    for puzzle in puzzle_blueprint["puzzles"]:
        stage = puzzle["stage"]
        for fact_id in puzzle["fact_ids"]:
            key = (stage, fact_id)
            if key in existing:
                continue
            fact_dialogue_map.append({
                "stage": stage,
                "fact_id": fact_id,
                "location": "recap",
                "speaker": "The Operator",
                "quote": facts[fact_id]["statement"],
            })
            existing.add(key)

    return {
        "schema_version": modular_generation.SCHEMA_VERSION,
        "operator_intro": (
            "The north landing is the only dry path to the archive. "
            "Mara and Elias need your help before the river rises further."
        ),
        "scenes": scenes,
        "fact_dialogue_map": fact_dialogue_map,
        "evidence_dialogue_map": [],
        "victory_operator": "Operator here. You have given the keepers a chance.",
        "success_ending_dialogue": [
            {
                "speaker": "Mara Vale",
                "text": "The archive is safe, and the signal is restored because the player compared our records.",
            },
            {
                "speaker": "Elias Fen",
                "text": "We would never have found the safe route without that careful work.",
            },
        ],
        "failure_ending_dialogues": [
            [
                {
                    "speaker": "Mara Vale",
                    "text": "The lower archive is sealed before every record can be recovered.",
                },
                {
                    "speaker": "Elias Fen",
                    "text": "We saved what we could, but the river keeps the rest.",
                },
            ],
            [
                {
                    "speaker": "Elias Fen",
                    "text": "The ferry route closes, and we can save only the upper shelves.",
                },
                {
                    "speaker": "Mara Vale",
                    "text": "At least the evidence we found helped us protect those.",
                },
            ],
            [
                {
                    "speaker": "Mara Vale",
                    "text": "The old signal fades, leaving the missing records beneath the water.",
                },
                {
                    "speaker": "Elias Fen",
                    "text": "Your earlier clues still helped us get people to safety.",
                },
            ],
        ],
    }


def valid_blind_review(case, difficulty=1):
    return {
        "stages": [
            {
                "stage": stage["stage"],
                "answer": stage["answer"],
                "independent_reasoning": "The available facts support the derived result.",
                "alternative_answers": [],
                "reviewed_difficulty": difficulty,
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


def valid_story_editor_review():
    return {
        "checks": {
            name: True for name in modular_generation._EDITOR_CHECKS
        },
        "issues": [],
    }


class ModularGenerationTests(unittest.TestCase):
    def setUp(self):
        self.foundation = valid_foundation()
        self.puzzles = valid_puzzle_blueprint(self.foundation)
        self.script = valid_script(self.foundation, self.puzzles)

    def _run_pipeline(
        self,
        responses,
        difficulty=1,
        repetition_history="No previous cases are recorded.",
        creative_context=None,
        personalization_context=None,
    ):
        prompts = []
        purposes = []

        def request_json(prompt, api_key, request_purpose):
            self.assertEqual(api_key, "offline-test-key")
            prompts.append(prompt)
            purposes.append(request_purpose)
            response = responses[len(prompts) - 1]
            return copy.deepcopy(response)

        case = modular_generation.generate_modular_case(
            theme=self.foundation["theme"],
            setting=self.foundation["setting"],
            difficulty=difficulty,
            max_lives=5,
            reserved_codes=engine.RESERVED_CODES,
            api_key="offline-test-key",
            request_json=request_json,
            validate_case_data=engine.validate_case_data,
            case_validation_category=engine._case_validation_failure_category,
            case_review_prompt=lambda data, level: (
                engine._case_review_prompt(
                    data, level, rng=random.Random(93)
                )
            ),
            request_timeout_seconds=120,
            repetition_history=repetition_history,
            creative_context=creative_context,
            personalization_context=personalization_context,
        )
        return case, prompts, purposes

    def _responses(self):
        case = modular_generation._build_case(
            self.foundation, self.puzzles, self.script
        )
        return [
            self.foundation,
            self.puzzles,
            self.script,
            valid_blind_review(case),
            valid_story_editor_review(),
        ]

    def _with_additional_evidence(self):
        evidence = {
            "evidence_id": "evidence_mara_badge_number",
            "opportunity_stage": 3,
            "disclosure_stage": 3,
            "disclosed_by": "Mara Vale",
            "statement": "My brass badge carries the number sixty-four.",
        }
        blueprint = copy.deepcopy(self.puzzles)
        blueprint["additional_evidence"].append(evidence)
        blueprint["puzzles"][2]["evidence_ids"] = [evidence["evidence_id"]]

        script = copy.deepcopy(self.script)
        script["scenes"][2]["dialogue_turns"].append({
            "speaker": "Mara Vale",
            "text": evidence["statement"],
        })
        script["evidence_dialogue_map"].append({
            "stage": 3,
            "evidence_id": evidence["evidence_id"],
            "location": "investigation",
            "speaker": "Mara Vale",
            "quote": evidence["statement"],
        })
        return blueprint, script, evidence

    def test_pipeline_runs_five_bounded_requests_in_order_and_returns_provider_neutral_case(self):
        case, prompts, purposes = self._run_pipeline(self._responses())

        self.assertEqual(purposes, list(modular_generation.REQUEST_SEQUENCE))
        self.assertEqual(len(prompts), 5)
        self.assertEqual(modular_generation.MAX_REQUESTS, 5)
        self.assertEqual(len(case["stages"]), 5)
        self.assertEqual(case["creative_contract_version"], 1)
        self.assertNotIn("provider", case)
        self.assertNotIn("generator", case)
        self.assertEqual(
            [stage["answer"] for stage in case["stages"]],
            ANSWERS,
        )

    def test_continuation_reuses_validated_stage_checkpoints_without_repeating_upstream_requests(self):
        responses = self._responses()
        checkpoint_updates = []
        initial_purposes = []

        def interrupted_request(prompt, api_key, request_purpose):
            self.assertEqual(api_key, "offline-test-key")
            initial_purposes.append(request_purpose)
            if len(initial_purposes) > 3:
                raise RuntimeError("simulated interruption before review")
            return copy.deepcopy(responses[len(initial_purposes) - 1])

        request_options = {
            "theme": self.foundation["theme"],
            "setting": self.foundation["setting"],
            "difficulty": 1,
            "max_lives": 5,
            "reserved_codes": engine.RESERVED_CODES,
            "api_key": "offline-test-key",
            "validate_case_data": engine.validate_case_data,
            "case_validation_category": engine._case_validation_failure_category,
            "case_review_prompt": lambda data, level: (
                engine._case_review_prompt(
                    data, level, rng=random.Random(93)
                )
            ),
            "request_timeout_seconds": 120,
        }
        with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
            modular_generation.generate_modular_case(
                **request_options,
                request_json=interrupted_request,
                checkpoint_callback=lambda checkpoint: checkpoint_updates.append(
                    copy.deepcopy(checkpoint)
                ),
            )
        self.assertEqual(
            initial_purposes,
            list(modular_generation.REQUEST_SEQUENCE[:3])
            + [modular_generation.REQUEST_SEQUENCE[3]],
        )
        checkpoint = checkpoint_updates[-1]
        self.assertEqual(
            checkpoint["last_validated_stage"],
            modular_generation.REQUEST_SEQUENCE[2],
        )
        self.assertEqual(
            checkpoint["remaining_mandatory_stages"],
            list(modular_generation.REQUEST_SEQUENCE[3:]),
        )

        continuation_purposes = []

        def continuation_request(_prompt, api_key, request_purpose):
            self.assertEqual(api_key, "offline-test-key")
            continuation_purposes.append(request_purpose)
            return copy.deepcopy(responses[2 + len(continuation_purposes)])

        resumed_case = modular_generation.generate_modular_case(
            **request_options,
            request_json=continuation_request,
            resume_checkpoint=checkpoint,
        )
        self.assertEqual(
            continuation_purposes,
            list(modular_generation.REQUEST_SEQUENCE[3:]),
        )
        self.assertEqual(
            resumed_case["story_foundation"],
            self.foundation,
        )
        self.assertEqual(
            [stage["answer"] for stage in resumed_case["stages"]],
            ANSWERS,
        )

    def test_offline_checkpoint_assessment_revalidates_prefix_before_stopping_at_budget(self):
        responses = self._responses()
        checkpoint_updates = []
        request_purposes = []

        def interrupted_request(prompt, api_key, request_purpose):
            self.assertEqual(api_key, "offline-test-key")
            request_purposes.append(request_purpose)
            if len(request_purposes) > 3:
                raise RuntimeError("simulated interruption before review")
            return copy.deepcopy(responses[len(request_purposes) - 1])

        request_options = {
            "theme": self.foundation["theme"],
            "setting": self.foundation["setting"],
            "difficulty": 1,
            "max_lives": 5,
            "reserved_codes": engine.RESERVED_CODES,
            "api_key": "offline-test-key",
            "validate_case_data": engine.validate_case_data,
            "case_validation_category": engine._case_validation_failure_category,
            "case_review_prompt": lambda data, level: (
                engine._case_review_prompt(
                    data, level, rng=random.Random(93)
                )
            ),
            "request_timeout_seconds": 120,
        }
        with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
            modular_generation.generate_modular_case(
                **request_options,
                request_json=interrupted_request,
                checkpoint_callback=lambda checkpoint: checkpoint_updates.append(
                    copy.deepcopy(checkpoint)
                ),
            )
        checkpoint = checkpoint_updates[-1]
        self.assertEqual(
            checkpoint["remaining_mandatory_stages"],
            list(modular_generation.REQUEST_SEQUENCE[3:]),
        )
        stale_checkpoint = copy.deepcopy(checkpoint)
        first_stage = modular_generation.REQUEST_SEQUENCE[0]
        stale_checkpoint["accepted_stages"][first_stage][
            "validator_version"
        ] = "obsolete"
        with self.assertRaises(
            modular_generation.ModularGenerationError
        ) as stale_checkpoint_error:
            modular_generation.generate_modular_case(
                **request_options,
                request_json=lambda *_args, **_kwargs: self.fail(
                    "An incompatible checkpoint must not reach a provider."
                ),
                resume_checkpoint=stale_checkpoint,
            )
        self.assertEqual(
            stale_checkpoint_error.exception.category,
            "continuation_checkpoint_metadata_invalid",
        )

        resume_state = {
            "pipeline": "modular",
            "maximum_authorized_requests": 5,
            "submitted_request_count": 3,
            "report_id": "a" * 32,
            "attempts": [],
            "accepted_checkpoints": checkpoint,
            "approved_context": None,
            "continuation_history": [],
        }
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "gemini_text_json") as provider_request,
            ):
                budget = engine.GenerationRequestBudget(
                    "modular",
                    maximum_requests=5,
                    resume_state=resume_state,
                    additional_request_limit=0,
                )
                with self.assertRaises(engine.GeminiGenerationError) as raised:
                    modular_generation.generate_modular_case(
                        **request_options,
                        request_json=lambda *_args, **_kwargs: self.fail(
                            "Assessment must not submit a provider request."
                        ),
                        generation_request_budget=budget,
                        resume_checkpoint=checkpoint,
                        checkpoint_callback=budget.record_checkpoint,
                    )
                budget.finish(
                    "failed",
                    {
                        "category": raised.exception.category,
                        "processing_stage": raised.exception.processing_stage,
                    },
                )
                saved_budget = json.loads(
                    Path(directory, budget.report_reference).read_text(
                        encoding="utf-8"
                    )
                )

        self.assertEqual(raised.exception.category, "request_budget_exhausted")
        self.assertEqual(
            raised.exception.processing_stage,
            modular_generation.REQUEST_SEQUENCE[3],
        )
        self.assertEqual(budget.request_count, 3)
        self.assertEqual(saved_budget["submitted_request_count"], 3)
        self.assertEqual(saved_budget["accepted_checkpoints"], checkpoint)
        provider_request.assert_not_called()

    def test_answer_blind_rejection_recovers_and_keeps_both_reviews_within_seven_requests(self):
        rejected_puzzles = copy.deepcopy(self.puzzles)
        rejected_puzzles["puzzles"][0]["hints"] = [
            "Listen closely to the conversations.",
            "Compare the sequence of events.",
            "Consider what happened next.",
        ]
        rejected_case = modular_generation._build_case(
            self.foundation, rejected_puzzles, self.script
        )
        corrected_case = modular_generation._build_case(
            self.foundation, self.puzzles, self.script
        )
        rejected_review = valid_blind_review(rejected_case)
        rejected_review["stages"][0]["hints_progressive"] = False
        responses = [
            self.foundation,
            rejected_puzzles,
            self.script,
            rejected_review,
            corrected_case,
            valid_blind_review(corrected_case),
            valid_story_editor_review(),
        ]
        purposes = []
        timeouts = []

        def response_json(
            _prompt, _api_key, request_purpose, request_timeout_seconds=None
        ):
            purposes.append(request_purpose)
            timeouts.append(request_timeout_seconds)
            return copy.deepcopy(responses[len(purposes) - 1])

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(
                    engine, "gemini_text_json", side_effect=response_json
                ),
            ):
                budget = engine.GenerationRequestBudget(
                    "modular", maximum_requests=7
                )
                case = modular_generation.generate_modular_case(
                    theme=THEME,
                    setting=self.foundation["setting"],
                    difficulty=1,
                    max_lives=5,
                    reserved_codes=engine.RESERVED_CODES,
                    api_key="offline-test-key",
                    request_json=response_json,
                    validate_case_data=engine.validate_case_data,
                    case_validation_category=engine._case_validation_failure_category,
                    case_review_prompt=lambda data, level: (
                        engine._case_review_prompt(
                            data,
                            level,
                            rng=random.Random(93),
                        )
                    ),
                    request_timeout_seconds=120,
                    generation_request_budget=budget,
                )
                budget.finish(final_stage="modular_generation")
                report = json.loads(
                    Path(directory, budget.report_reference).read_text(
                        encoding="utf-8"
                    )
                )

        self.assertEqual(len(case["stages"]), 5)
        self.assertEqual(len(purposes), 7)
        self.assertEqual(timeouts, [120] * 7)
        self.assertEqual(budget.request_count, 7)
        self.assertEqual(budget.maximum_requests, 7)
        self.assertEqual(budget.recovery_count, 2)
        self.assertEqual(
            purposes,
            [
                *modular_generation.REQUEST_SEQUENCE[:4],
                "modular_puzzle_review_correction",
                modular_generation.REQUEST_SEQUENCE[3],
                modular_generation.REQUEST_SEQUENCE[4],
            ],
        )
        self.assertEqual(
            report["status"],
            "completed",
        )
        self.assertEqual(report["attempts"][3]["response"], rejected_review)
        self.assertEqual(report["attempts"][4]["response"], corrected_case)
        self.assertEqual(
            report["attempts"][4]["recovery_reason"],
            "puzzle_review_hints_progressive_failed",
        )
        self.assertEqual(
            report["attempts"][4]["recovery_result"], "accepted"
        )
        self.assertEqual(
            report["attempts"][5]["request_purpose"],
            "modular_puzzle_review",
        )
        self.assertEqual(
            report["attempts"][5]["recovery_reason"],
            "independent_review_of_corrected_case",
        )
        self.assertEqual(
            report["attempts"][5]["recovery_result"], "accepted"
        )

    def test_modular_recovery_exhaustion_preserves_review_reservations_and_stops(self):
        invalid_foundation = copy.deepcopy(self.foundation)
        invalid_foundation.pop("progression")
        responses = [invalid_foundation, invalid_foundation, invalid_foundation]
        purposes = []

        def response_json(
            _prompt, _api_key, request_purpose, request_timeout_seconds=None
        ):
            purposes.append(request_purpose)
            return copy.deepcopy(responses[len(purposes) - 1])

        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(
                    engine, "gemini_text_json", side_effect=response_json
                ),
            ):
                budget = engine.GenerationRequestBudget(
                    "modular", maximum_requests=7
                )
                with self.assertRaises(
                    modular_generation.ModularGenerationError
                ) as raised:
                    modular_generation.generate_modular_case(
                        theme=THEME,
                        setting=self.foundation["setting"],
                        difficulty=1,
                        max_lives=5,
                        reserved_codes=engine.RESERVED_CODES,
                        api_key="offline-test-key",
                        request_json=response_json,
                        validate_case_data=engine.validate_case_data,
                        case_validation_category=engine._case_validation_failure_category,
                        case_review_prompt=engine._case_review_prompt,
                        request_timeout_seconds=120,
                        generation_request_budget=budget,
                    )
                budget.finish(
                    "failed",
                    {"category": raised.exception.category},
                    final_stage="story_architect",
                )
                report = json.loads(
                    Path(directory, budget.report_reference).read_text(
                        encoding="utf-8"
                    )
                )

        self.assertEqual(raised.exception.category, "foundation_fields_invalid")
        self.assertEqual(len(purposes), 3)
        self.assertEqual(budget.request_count, 3)
        self.assertEqual(budget.recovery_count, 2)
        self.assertEqual(budget.maximum_requests, 7)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["recovery_request_count"], 2)
        self.assertEqual(len(report["attempts"]), 3)
        self.assertEqual(
            purposes,
            [modular_generation.REQUEST_SEQUENCE[0]] * 3,
        )

    def test_story_architect_contract_covers_story_before_mechanisms(self):
        prompt = modular_generation.story_architect_prompt(
            THEME,
            3,
            "A radio archive",
            creative_context={"theme_id": "test_theme"},
            personalization_context={"residents": [{"name": "Fictional Resident"}]},
        )

        self.assertIn("You are the Story Architect", prompt)
        self.assertIn(
            "do not prescribe puzzle mechanisms",
            " ".join(prompt.casefold().split()),
        )
        self.assertIn("relationships", prompt)
        self.assertIn("chronology", prompt)
        self.assertIn("player_contribution", prompt)
        self.assertIn("SYNTHETIC CREATIVE CALIBRATION", prompt)
        self.assertIn("Stronger:", prompt)
        self.assertNotIn('"puzzle_style":', prompt)
        self.assertNotIn("Christmas Eve", prompt)
        self.assertIn('"theme_id": "test_theme"', prompt)
        self.assertIn('"reveal_moment": "after_correct_answer"', prompt)
        self.assertIn(
            "Same-stage support is valid only when the fact was first disclosed "
            "during investigation and the revelation occurs after the player's "
            "correct answer",
            " ".join(prompt.split()),
        )
        self.assertIn(
            "rather than optional reference metadata",
            " ".join(prompt.split()),
        )
        self.assertIn("Keep any non-speaking character silent", prompt)
        self.assertIn("Fictional Resident", prompt)
        self.assertIn("do not default every character to British English", prompt)

    def test_selected_resources_enter_only_the_architect_request_without_budget_growth(self):
        private_context = {"residents": [{"name": "Fictional Resident"}]}
        selected_context = {
            "theme_id": "synthetic_theme",
            "interpretation_id": "v1",
        }
        case, prompts, purposes = self._run_pipeline(
            self._responses(),
            creative_context=selected_context,
            personalization_context=private_context,
        )
        self.assertEqual(len(prompts), 5)
        self.assertEqual(purposes, list(modular_generation.REQUEST_SEQUENCE))
        self.assertIn('"theme_id": "synthetic_theme"', prompts[0])
        self.assertIn("Fictional Resident", prompts[0])
        self.assertIn('"theme_id": "synthetic_theme"', prompts[2])
        self.assertIn('"theme_id": "synthetic_theme"', prompts[4])
        self.assertNotIn("synthetic_theme", prompts[3])
        self.assertNotIn("Fictional Resident", prompts[3])
        self.assertNotIn("solvability_proof", prompts[3])
        self.assertNotIn("synthetic_theme", prompts[1])
        self.assertEqual(len(case["stages"]), 5)

    def test_modular_puzzle_blueprint_accepts_historical_theme_codes_as_answers(self):
        dial_codes = {
            f"{theme_code}0{difficulty}"
            for theme_code in (*engine.THEMES, "50")
            for difficulty in range(1, 6)
        }
        self.assertEqual(len(dial_codes), 130)
        for answer in dial_codes:
            with self.subTest(answer=answer):
                blueprint = copy.deepcopy(self.puzzles)
                blueprint["puzzles"][0]["answer"] = answer
                blueprint["puzzles"][0]["solvability_proof"] = (
                    f"The available facts uniquely support the four digits {answer}."
                )
                validated = modular_generation._validate_puzzle_blueprint(
                    blueprint, self.foundation, engine.RESERVED_CODES
                )
                self.assertEqual(validated["puzzles"][0]["answer"], answer)

    def test_modular_puzzle_blueprint_accepts_retired_control_and_year_answers(self):
        for answer in (
            "0101",
            "0303",
            "1405",
            "1895",
            "1939",
            "1940",
            "1999",
            "8766",
            "9999",
        ):
            with self.subTest(answer=answer):
                blueprint = copy.deepcopy(self.puzzles)
                blueprint["puzzles"][0]["answer"] = answer
                blueprint["puzzles"][0]["solvability_proof"] = (
                    f"The available facts uniquely support the four digits {answer}."
                )
                validated = modular_generation._validate_puzzle_blueprint(
                    blueprint, self.foundation, engine.RESERVED_CODES
                )
                self.assertEqual(validated["puzzles"][0]["answer"], answer)

    def test_modular_puzzle_blueprint_rejects_answer_disclosed_across_hints(self):
        blueprint = copy.deepcopy(self.puzzles)
        answer = blueprint["puzzles"][0]["answer"]
        digits = [
            puzzle_quality._DIGIT_WORDS[int(digit)]
            for digit in answer
        ]
        blueprint["puzzles"][0]["hints"] = [
            f"The first answer digit is {digits[0]}; "
            f"the second answer digit is {digits[1]}.",
            f"The third answer digit is {digits[2]}.",
            f"The fourth answer digit is {digits[3]}.",
        ]

        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_hints_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                blueprint, self.foundation, engine.RESERVED_CODES
            )

    def test_story_foundation_rejects_unestablished_twist_and_duplicated_progression(self):
        foundation = copy.deepcopy(self.foundation)
        foundation["revelations"] = [{
            "revelation_id": "revelation_1",
            "reveal_stage": 4,
            "description": "A newly introduced stranger caused the flood.",
            "supported_by_fact_ids": ["fact_99"],
        }]
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "foundation_revelations_invalid",
        ):
            modular_generation._validate_foundation(foundation, THEME, 1)

        foundation = copy.deepcopy(self.foundation)
        foundation["progression"][1]["change_in_circumstance"] = (
            foundation["progression"][0]["change_in_circumstance"]
        )
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "foundation_progression_invalid",
        ):
            modular_generation._validate_foundation(foundation, THEME, 1)

    def test_story_foundation_accepts_supported_same_stage_revelation_after_answer(self):
        foundation = copy.deepcopy(self.foundation)
        revelation = {
            "revelation_id": "revelation_1",
            "reveal_stage": 3,
            "reveal_moment": "after_correct_answer",
            "description": "The key was kept for the last safe passage.",
            "supported_by_fact_ids": ["fact_2", "fact_3"],
        }
        foundation["revelations"] = [revelation]

        validated = modular_generation._validate_foundation(
            foundation, THEME, 1
        )

        self.assertEqual(validated["revelations"], [revelation])

    def test_story_foundation_preserves_compatible_legacy_earlier_revelations(self):
        foundation = copy.deepcopy(self.foundation)
        revelation = {
            "revelation_id": "revelation_1",
            "reveal_stage": 4,
            "description": "The key was kept for the last safe passage.",
            "supported_by_fact_ids": ["fact_2", "fact_3"],
        }
        foundation["revelations"] = [revelation]

        validated = modular_generation._validate_foundation(
            foundation, THEME, 1
        )

        self.assertEqual(validated["revelations"], [revelation])

    def test_story_foundation_rejects_same_stage_post_answer_fact_as_support(self):
        foundation = copy.deepcopy(self.foundation)
        foundation["established_facts"][3]["first_revealed_moment"] = (
            "after_correct_answer"
        )
        foundation["revelations"] = [{
            "revelation_id": "revelation_1",
            "reveal_stage": 3,
            "reveal_moment": "after_correct_answer",
            "description": "The key was kept for the last safe passage.",
            "supported_by_fact_ids": ["fact_3"],
        }]

        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "foundation_revelations_invalid",
        ):
            modular_generation._validate_foundation(foundation, THEME, 1)

    def test_legacy_same_stage_revelation_recovers_locally_without_extra_request(self):
        responses = self._responses()
        legacy_foundation = copy.deepcopy(responses[0])
        legacy_foundation["revelations"] = [{
            "revelation_id": "revelation_1",
            "reveal_stage": 3,
            "description": "The key was kept for the last safe passage.",
            "supported_by_fact_ids": ["fact_2", "fact_3"],
        }]
        responses[0] = legacy_foundation
        original_revelation = copy.deepcopy(
            legacy_foundation["revelations"][0]
        )

        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "foundation_revelations_invalid",
        ):
            modular_generation._validate_foundation(
                legacy_foundation, THEME, 1
            )

        repaired = modular_generation._repair_same_stage_revelation_timing(
            legacy_foundation
        )
        self.assertEqual(
            legacy_foundation["revelations"][0],
            original_revelation,
        )
        self.assertEqual(
            repaired["revelations"][0]["reveal_moment"],
            "after_correct_answer",
        )

        case, prompts, purposes = self._run_pipeline(responses)

        self.assertEqual(len(case["stages"]), 5)
        self.assertEqual(len(prompts), modular_generation.MAX_REQUESTS)
        self.assertEqual(purposes, list(modular_generation.REQUEST_SEQUENCE))
        self.assertNotIn(
            "reveal_moment",
            legacy_foundation["revelations"][0],
        )

    def test_puzzle_blueprint_rejects_story_mismatch_reserved_code_and_bad_prior_reference(self):
        invalid = copy.deepcopy(self.puzzles)
        invalid["puzzles"][0]["fact_ids"] = ["fact_5", "fact_1"]
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_stage_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

    def test_puzzle_designer_adds_stable_opportunity_bound_evidence(self):
        blueprint, script, evidence = self._with_additional_evidence()
        validated = modular_generation._validate_puzzle_blueprint(
            blueprint, self.foundation, engine.RESERVED_CODES
        )
        modular_generation._validate_script(
            script, self.foundation, validated, max_lives=5
        )
        case = modular_generation._build_case(
            self.foundation, validated, script
        )

        self.assertEqual(
            case["additional_puzzle_evidence"],
            [evidence],
        )
        self.assertEqual(
            case["puzzle_design"][2]["evidence_ids"],
            [evidence["evidence_id"]],
        )
        self.assertEqual(
            case["additional_evidence_dialogue_map"][0]["quote"],
            evidence["statement"],
        )
        self.assertIn(
            evidence["statement"],
            engine._stage_spoken_text(case["stages"][2]),
        )

    def test_puzzle_specific_evidence_rejects_bad_ids_references_and_canonical_overwrites(self):
        invalid, _, _ = self._with_additional_evidence()
        invalid["additional_evidence"][0]["evidence_id"] = "fact_1"
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_evidence_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

        invalid, _, _ = self._with_additional_evidence()
        invalid["additional_evidence"][0]["fact_id"] = "fact_1"
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_evidence_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

        invalid, _, _ = self._with_additional_evidence()
        invalid["puzzles"][2]["evidence_ids"] = ["evidence_not_defined"]
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_stage_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

        invalid, _, _ = self._with_additional_evidence()
        invalid["puzzles"][2]["evidence_ids"] = []
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_evidence_reference_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

        invalid, _, _ = self._with_additional_evidence()
        invalid["additional_evidence"][0]["statement"] = (
            self.foundation["established_facts"][1]["statement"]
        )
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_evidence_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

    def test_puzzle_evidence_must_be_disclosed_at_its_opportunity_stage(self):
        invalid, _, _ = self._with_additional_evidence()
        invalid["additional_evidence"][0]["disclosure_stage"] = 4
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_evidence_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

    def test_radio_writer_must_speak_and_map_each_required_evidence_item(self):
        blueprint, script, _ = self._with_additional_evidence()
        script["scenes"][2]["dialogue_turns"].pop()
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "radio_script_evidence_quote_missing",
        ):
            modular_generation._validate_script(
                script, self.foundation, blueprint, max_lives=5
            )

        invalid = copy.deepcopy(self.puzzles)
        invalid["puzzles"][0]["answer"] = "101"
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_answer_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

        invalid = copy.deepcopy(self.puzzles)
        invalid["puzzles"][1]["earlier_clue_dependencies"] = []
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_blueprint_dependencies_invalid",
        ):
            modular_generation._validate_puzzle_blueprint(
                invalid, self.foundation, engine.RESERVED_CODES
            )

    def test_script_requires_known_speakers_correct_fact_timing_and_separate_directions(self):
        invalid = copy.deepcopy(self.script)
        invalid["scenes"][0]["dialogue_turns"][0]["speaker"] = "Unknown Witness"
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "radio_script_dialogue_invalid",
        ):
            modular_generation._validate_script(
                invalid, self.foundation, self.puzzles, max_lives=5
            )

        invalid = copy.deepcopy(self.script)
        invalid["scenes"][0]["dialogue_turns"][0]["text"] = (
            "[SFX: a bell rings] " + invalid["scenes"][0]["dialogue_turns"][0]["text"]
        )
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "radio_script_dialogue_invalid",
        ):
            modular_generation._validate_script(
                invalid, self.foundation, self.puzzles, max_lives=5
            )

        self.assertEqual(
            set(self.script["scenes"][0]["dialogue_turns"][0]),
            {"speaker", "text"},
        )
        self.assertIn(
            "performance_directions",
            self.script["scenes"][0],
        )
        self.assertIn("atmospheric_cues", self.script["scenes"][0])

    def test_dialogue_bounds_allow_natural_multi_turn_scenes_without_unbounded_audio(self):
        extended = copy.deepcopy(self.script)
        extended["scenes"][0]["dialogue_turns"].extend(
            [
                {
                    "speaker": CHARACTERS[index % 2],
                    "text": f"A brief natural response in exchange {index}.",
                }
                for index in range(1, 7)
            ]
        )
        extended["scenes"][0]["success_transition"].extend(
            [
                {
                    "speaker": CHARACTERS[index % 2],
                    "text": f"The situation changes in transition turn {index}.",
                }
                for index in range(1, 7)
            ]
        )
        modular_generation._validate_script(
            extended, self.foundation, self.puzzles, max_lives=5
        )
        self.assertEqual(len(extended["scenes"][0]["dialogue_turns"]), 8)
        self.assertEqual(len(extended["scenes"][0]["success_transition"]), 7)

        excessive_turns = copy.deepcopy(self.script)
        excessive_turns["scenes"][0]["dialogue_turns"] = [
            {"speaker": CHARACTERS[index % 2], "text": f"Turn {index}."}
            for index in range(modular_generation.MAX_DIALOGUE_TURNS + 1)
        ]
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "radio_script_dialogue_invalid",
        ):
            modular_generation._validate_script(
                excessive_turns, self.foundation, self.puzzles, max_lives=5
            )

        excessive_words = copy.deepcopy(self.script)
        excessive_words["scenes"][0]["dialogue_turns"].extend(
            [
                {"speaker": CHARACTERS[index % 2], "text": "detail " * 100}
                for index in range(6)
            ]
        )
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "radio_script_dialogue_invalid",
        ):
            modular_generation._validate_script(
                excessive_words, self.foundation, self.puzzles, max_lives=5
            )

    def test_structured_multi_character_endings_keep_legacy_case_text(self):
        case = modular_generation._build_case(
            self.foundation, self.puzzles, self.script
        )
        engine.validate_case_data(
            case,
            max_lives=5,
            expected_stage_count=5,
            require_speaker_dialogue=True,
            min_dialogue_words=1,
            max_dialogue_words=modular_generation.MAX_INVESTIGATION_WORDS,
            max_dialogue_turns=modular_generation.MAX_DIALOGUE_TURNS,
            difficulty=1,
            require_puzzle_metadata=True,
        )

        self.assertIsInstance(case["victory_caller"], str)
        self.assertEqual(
            case["victory_caller"],
            modular_generation._dialogue_text(
                case["success_ending_dialogue"]
            ),
        )
        self.assertGreaterEqual(len(case["failure_ending_dialogues"]), 3)
        self.assertTrue(
            all(
                len({turn["speaker"] for turn in ending}) >= 2
                for ending in case["failure_ending_dialogues"]
            )
        )
        invalid = copy.deepcopy(self.script)
        invalid["success_ending_dialogue"] = [
            {"speaker": "Mara Vale", "text": "A lone closing monologue."}
        ]
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "radio_script_endings_invalid",
        ):
            modular_generation._validate_script(
                invalid, self.foundation, self.puzzles, max_lives=5
            )

    def test_script_rejects_future_fact_leakage_and_non_distinct_endings(self):
        invalid = copy.deepcopy(self.script)
        future_fact = self.foundation["established_facts"][4]["statement"]
        invalid["scenes"][0]["recap"] += f" A later note says: {future_fact}"
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "radio_script_future_fact_leakage",
        ):
            modular_generation._validate_script(
                invalid, self.foundation, self.puzzles, max_lives=5
            )

        invalid = copy.deepcopy(self.script)
        invalid["failure_ending_dialogues"][1] = copy.deepcopy(
            invalid["failure_ending_dialogues"][0]
        )
        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "radio_script_endings_invalid",
        ):
            modular_generation._validate_script(
                invalid, self.foundation, self.puzzles, max_lives=5
            )

    def test_earlier_required_facts_are_recoverable_through_the_existing_recap(self):
        case = modular_generation._build_case(
            self.foundation, self.puzzles, self.script
        )
        fact = next(
            item
            for item in case["narrative_fact_ledger"]
            if item["fact_id"] == "fact_1"
        )

        self.assertIn(1, fact["required_by_stages"])
        self.assertIn(
            {"stage": 2, "route": "existing_recap", "quote": (
                self.foundation["established_facts"][1]["statement"]
            )},
            fact["recoveries"],
        )
        self.assertEqual(case["stages"][1]["recap"], (
            "Earlier you heard: "
            + self.foundation["established_facts"][1]["statement"]
        ))

    def test_blind_puzzle_review_and_full_story_review_have_distinct_answer_boundaries(self):
        _, prompts, _ = self._run_pipeline(self._responses())

        for answer in ANSWERS:
            self.assertNotIn(answer, prompts[2])
            self.assertNotIn(answer, prompts[3])
            self.assertNotIn(answer, prompts[4])
        self.assertIn("natural interruptions", prompts[2])
        self.assertIn("concise recap", prompts[2])
        self.assertIn("rather than taking turns addressing the player", prompts[2])
        self.assertIn("player-visible clues", prompts[3])
        self.assertIn("review the complete story", prompts[4].casefold())
        self.assertIn("different information boundary", prompts[4])
        self.assertIn("copying facts already presented in the answer order", prompts[4])
        self.assertIn(
            "Check all hints together as well as individually",
            " ".join(prompts[4].split()),
        )

    def test_blind_review_receives_spoken_evidence_not_hidden_evidence_metadata(self):
        blueprint, script, evidence = self._with_additional_evidence()
        case = modular_generation._build_case(
            self.foundation, blueprint, script
        )
        responses = [
            self.foundation,
            blueprint,
            script,
            valid_blind_review(case),
            valid_story_editor_review(),
        ]
        _, prompts, _ = self._run_pipeline(responses)

        self.assertIn(evidence["statement"], prompts[3])
        self.assertNotIn(evidence["evidence_id"], prompts[3])
        self.assertNotIn("additional_puzzle_evidence", prompts[3])
        self.assertIn(evidence["evidence_id"], prompts[4])
        self.assertIn("must not overwrite canonical facts", prompts[4])

    def test_puzzle_designer_prompt_receives_recent_repetition_history(self):
        history = [
            {
                "theme_name": "Prior theme",
                "title": "The Previous Signal",
                "principal_antagonist": "The river",
                "supporting_characters": ["Mara", "Elias"],
                "summary": "A non-spoiler prior-case summary.",
                "puzzle_styles": ["logical_elimination"],
                "reasoning_patterns": ["multi_property_grid"],
            }
        ]
        _, prompts, purposes = self._run_pipeline(
            self._responses(),
            repetition_history=engine._history_context(history),
        )

        self.assertEqual(purposes[1], "modular_puzzle_designer")
        self.assertIn('"recent_reasoning_patterns": ["multi_property_grid"]', prompts[1])
        self.assertIn('"recent_puzzle_styles": ["logical_elimination"]', prompts[1])
        self.assertIn(
            " ".join(
                "Do not disguise the same deduction by changing character "
                "names, numbers, or setting.".split()
            ),
            " ".join(prompts[1].split()),
        )
        self.assertIn(
            "Even the third hint must leave the player one meaningful final "
            "inference or action",
            " ".join(prompts[1].split()),
        )
        self.assertIn(
            "A prior-stage answer may be recalled only when needed to recover "
            "an earlier clue",
            " ".join(prompts[1].split()),
        )

    def test_modular_engine_adds_active_case_patterns_to_existing_history(self):
        previous_case = modular_generation._build_case(
            self.foundation, self.puzzles, self.script
        )
        previous_state = {
            "theme_code": "11",
            "theme_name": "Prior theme",
            "villain_name": "The rising river",
            "case": previous_case,
        }
        returned_case = modular_generation._build_case(
            self.foundation, self.puzzles, self.script
        )
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(engine, "BASE_DIR", directory),
                patch.object(engine, "load_state", return_value=previous_state),
                patch.object(engine, "_recent_case_history", return_value=[]),
                patch.object(
                    engine.modular_generation,
                    "generate_modular_case",
                    return_value=returned_case,
                ) as generate,
            ):
                engine._generate_modular_case_state(
                    "11",
                    engine.THEMES["11"],
                    1,
                    engine.DIFFICULTY_PROFILES[1],
                    "offline-test-key",
                    False,
                )

        repetition_history = generate.call_args.kwargs["repetition_history"]
        self.assertIn(
            '"recent_reasoning_patterns": ['
            '"unique_evidence_match", "chronological_ordering", '
            '"cross_character_corroboration", "two_constraint_elimination", '
            '"spatial_assignment"]',
            repetition_history,
        )
        self.assertIn("The North Landing Signal", repetition_history)

    def test_invalid_intermediate_responses_stop_without_repair_requests(self):
        bad_foundation = copy.deepcopy(self.foundation)
        bad_foundation.pop("progression")
        for responses, expected_count, expected_category in (
            (
                [bad_foundation],
                1,
                "foundation_fields_invalid",
            ),
            (
                [
                    self.foundation,
                    {
                        **self.puzzles,
                        "puzzles": self.puzzles["puzzles"][:-1],
                    },
                ],
                2,
                "puzzle_blueprint_count_invalid",
            ),
            (
                [
                    self.foundation,
                    self.puzzles,
                    {
                        **self.script,
                        "scenes": self.script["scenes"][:-1],
                    },
                ],
                3,
                "radio_script_scene_count_invalid",
            ),
        ):
            calls = []

            def request_json(prompt, api_key, request_purpose):
                calls.append(request_purpose)
                return copy.deepcopy(responses[len(calls) - 1])

            with self.subTest(category=expected_category):
                with self.assertRaisesRegex(
                    modular_generation.ModularGenerationError,
                    expected_category,
                ):
                    modular_generation.generate_modular_case(
                        theme=THEME,
                        setting=self.foundation["setting"],
                        difficulty=1,
                        max_lives=5,
                        reserved_codes=engine.RESERVED_CODES,
                        api_key="offline-test-key",
                        request_json=request_json,
                        validate_case_data=engine.validate_case_data,
                        case_validation_category=engine._case_validation_failure_category,
                        case_review_prompt=engine._case_review_prompt,
                        request_timeout_seconds=120,
                    )
                self.assertEqual(len(calls), expected_count)

    def test_puzzle_review_rejection_stops_before_story_editor(self):
        responses = self._responses()
        responses[3]["stages"][0]["answer"] = "9999"
        calls = []

        def request_json(prompt, api_key, request_purpose):
            calls.append(request_purpose)
            return copy.deepcopy(responses[len(calls) - 1])

        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "puzzle_review_rejected",
        ):
            modular_generation.generate_modular_case(
                theme=THEME,
                setting=self.foundation["setting"],
                difficulty=1,
                max_lives=5,
                reserved_codes=engine.RESERVED_CODES,
                api_key="offline-test-key",
                request_json=request_json,
                validate_case_data=engine.validate_case_data,
                case_validation_category=engine._case_validation_failure_category,
                case_review_prompt=engine._case_review_prompt,
                request_timeout_seconds=120,
            )
        self.assertEqual(calls, list(modular_generation.REQUEST_SEQUENCE[:4]))

    def test_story_editor_major_finding_rejects_without_repair(self):
        responses = self._responses()
        responses[4] = valid_story_editor_review()
        responses[4]["checks"]["character_interaction"] = False
        responses[4]["issues"] = [{
            "stage": 2,
            "category": "character_interaction",
            "severity": "major",
            "field_path": "/stages/2/dialogue_turns",
            "diagnostic_code": "no_character_exchange",
        }]
        calls = []

        def request_json(prompt, api_key, request_purpose):
            calls.append(request_purpose)
            return copy.deepcopy(responses[len(calls) - 1])

        with self.assertRaisesRegex(
            modular_generation.ModularGenerationError,
            "story_editor_rejected",
        ):
            modular_generation.generate_modular_case(
                theme=THEME,
                setting=self.foundation["setting"],
                difficulty=1,
                max_lives=5,
                reserved_codes=engine.RESERVED_CODES,
                api_key="offline-test-key",
                request_json=request_json,
                validate_case_data=engine.validate_case_data,
                case_validation_category=engine._case_validation_failure_category,
                case_review_prompt=engine._case_review_prompt,
                request_timeout_seconds=120,
            )
        self.assertEqual(calls, list(modular_generation.REQUEST_SEQUENCE))

    def test_generation_request_failure_is_not_retried(self):
        calls = []

        def request_json(prompt, api_key, request_purpose):
            calls.append(request_purpose)
            if len(calls) == 2:
                raise RuntimeError("offline provider failure")
            return copy.deepcopy(self.foundation)

        with self.assertRaisesRegex(RuntimeError, "offline provider failure"):
            modular_generation.generate_modular_case(
                theme=THEME,
                setting=self.foundation["setting"],
                difficulty=1,
                max_lives=5,
                reserved_codes=engine.RESERVED_CODES,
                api_key="offline-test-key",
                request_json=request_json,
                validate_case_data=engine.validate_case_data,
                case_validation_category=engine._case_validation_failure_category,
                case_review_prompt=engine._case_review_prompt,
                request_timeout_seconds=120,
            )
        self.assertEqual(calls, list(modular_generation.REQUEST_SEQUENCE[:2]))

    def test_level_one_duration_is_diagnostic_not_a_generation_gate(self):
        case, _, _ = self._run_pipeline(self._responses())
        diagnostics = modular_generation.duration_diagnostics(case, 1)

        self.assertGreater(diagnostics["primary_path_words"], 0)
        self.assertGreaterEqual(
            diagnostics["estimated_primary_speech_minutes"],
            0,
        )
        self.assertEqual(diagnostics["level_1_design_target_minutes"], 30)


if __name__ == "__main__":
    unittest.main()
