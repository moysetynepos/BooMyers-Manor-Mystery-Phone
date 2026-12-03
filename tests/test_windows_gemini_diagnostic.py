import ast
import base64
import hashlib
import io
import json
import struct
import tempfile
import unittest
import urllib.error
import wave
from pathlib import Path
from random import Random
from unittest.mock import patch

from mystery_phone import engine as production_engine
from windows_gemini_diagnostic import diagnostic


class FakeResponse:
    def __init__(self, value):
        self.value = json.dumps(value).encode("utf-8")
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.value


def story_response():
    return {
        "candidates": [{
            "content": {
                "parts": [{"text": '{"title":"The Glass Bell","opening":"A bell rang."}'}]
            }
        }]
    }


def valid_full_mystery():
    stages = []
    styles = (
        diagnostic.PUZZLE_STYLES[0],
        diagnostic.PUZZLE_STYLES[1],
        diagnostic.PUZZLE_STYLES[2],
        diagnostic.PUZZLE_STYLES[3],
        diagnostic.PUZZLE_STYLES[0],
    )
    operator_text = "The line is clear. Listen closely, and I shall connect the next witness."
    witness_text = " ".join(f"clue{index}" for index in range(70))
    for index, (answer, style) in enumerate(
        zip(("2000", "3000", "4000", "5000", "6000"), styles), start=1
    ):
        stages.append({
            "stage": index,
            "puzzle_style": style,
            "answer": answer,
            "solvability_proof": (
                "The spoken clues identify the ordered digits "
                + ", ".join(answer[:-1])
                + ", and "
                + answer[-1]
                + "."
            ),
            "dialogue_turns": [
                {"speaker": "The Operator", "text": operator_text},
                {"speaker": "Mara Vale", "text": witness_text},
            ],
            "narrative_consequence": (
                f"Discovery {index} establishes a new fact about the lantern."
            ),
            "success_transition": [
                {
                    "speaker": "Mara Vale",
                    "text": f"After discovery {index}, the lantern gives a quiet response.",
                }
            ],
            "recap": "The witness places the lantern beside the east door.",
            "hints": ["Recall the clue.", "Order the details.", "Read the four digits."],
            "wrong_reactions": ["The call grows tense."] * 4,
        })
    return {
        "theme": "BooMyers Manor Mystery",
        "difficulty": 3,
        "case_title": "The Lantern at Low Tide",
        "case_summary": "A storm traps several visitors at a fictional coastal manor.",
        "supporting_characters": ["Mara Vale"],
        "story_arc": {
            "central_mystery": "Who moved the lantern from the east door?",
            "initial_knowledge": "The lantern was found burning after the storm.",
            "stakes": "A trapped visitor may not find the safe passage.",
            "escalation": "Each discovery reveals more about the sealed passage.",
            "resolution": "The group follows the evidence to the safe passage.",
            "character_motivations": [{
                "character": "Mara Vale",
                "motivation": "She wants to guide the visitors safely out.",
            }],
        },
        "antagonist": {
            "name": "Elias Wren",
            "motivation": "He wants to conceal a forged inheritance record.",
            "consequences": "The evidence will be destroyed and an innocent guest blamed.",
        },
        "operator_intro": "Good evening. BooMyers Manor Exchange.",
        "stages": stages,
        "victory_operator": "Well done. The case is closed.",
        "victory_caller": "The evidence is safe and the guests are free.",
        "bad_ending_villain": "Elias escapes as the record burns.",
        "failure_endings": [
            "The record burns in the old stove.",
            "The culprit escapes across the flooded causeway.",
            "The witnesses are locked inside the manor.",
        ],
    }


def full_mystery_response(case, usage=None):
    return {
        "candidates": [{
            "content": {
                "parts": [{"text": json.dumps(case)}]
            }
        }],
        "usageMetadata": usage or {
            "promptTokenCount": 1500,
            "candidatesTokenCount": 8000,
            "totalTokenCount": 9500,
            "thoughtsTokenCount": 2400,
        },
    }


def valid_story_blueprint():
    return {
        "theme": "BooMyers Manor Mystery",
        "difficulty": 3,
        "case_title": "The Lantern at Low Tide",
        "case_summary": "A storm traps visitors at a fictional coastal manor.",
        "setting": "A coastal manor during a winter storm.",
        "atmosphere": "Tense, intimate, and faintly uncanny.",
        "intended_difficulty": "Layered but fair.",
        "central_mystery_or_threat": "Who moved the lantern from the east door?",
        "conflict_or_threat": "A trapped visitor may not find the safe passage.",
        "characters": [{
            "name": "Mara Vale",
            "role": "Keeper of the manor",
            "motivation": "She wants to guide the visitors safely out.",
            "personality": "Practical, observant, and protective.",
            "speech_style": "Measured, plain-spoken, and precise.",
            "what_they_know": "She knows the manor's old lantern routes.",
        }],
        "opposing_force": {
            "name": "Elias Wren",
            "kind": "Person",
            "actual_objective_or_drive": "He wants to conceal a forged inheritance record.",
            "development": "His efforts to hide the record put the visitors at risk.",
            "consequences_if_successful": "The record is destroyed and an innocent guest is blamed.",
        },
        "initial_player_knowledge": "The lantern was found burning after the storm.",
        "escalation_overview": "Each discovery reveals more about the sealed passage.",
        "discovery_sequence": [
            {
                "stage": index,
                "discovery_id": f"discovery_{index}",
                "discovery": f"Discovery {index} establishes a new fact about the lantern.",
                "meaningful_consequence": (
                    f"Discovery {index} changes what the visitors can safely do."
                ),
                "new_understanding_or_option": f"The visitors learn route {index}.",
                "tension_change": f"The storm makes route {index} more urgent.",
                "post_solution_scene_opportunity": (
                    f"A caller reacts to the route {index} discovery."
                ),
            }
            for index in range(1, 6)
        ],
        "final_confrontation": "The visitors confront Elias beside the east door.",
        "possible_outcomes": {
            "success": "The record is preserved and the visitors leave safely.",
            "failure_endings": [
                "The record burns in the old stove.",
                "The culprit escapes across the flooded causeway.",
                "The witnesses are locked inside the manor.",
            ],
        },
    }


def valid_story_bible():
    story = valid_story_blueprint()
    story["schema_version"] = 1
    story["story_facts"] = [
        {
            "fact_id": "fact_initial",
            "statement": "The lantern was found burning after the storm.",
            "first_revealed_stage": 0,
            "first_revealed_moment": "before_case",
        }
    ]
    for index in range(1, 6):
        story["story_facts"].extend([
            {
                "fact_id": f"fact_investigation_{index}",
                "statement": f"Mara notices a new detail during stage {index}.",
                "first_revealed_stage": index,
                "first_revealed_moment": "investigation",
            },
            {
                "fact_id": f"fact_discovery_{index}",
                "statement": f"Discovery {index} establishes a new fact about the lantern.",
                "first_revealed_stage": index,
                "first_revealed_moment": "after_correct_answer",
            },
        ])
        story["discovery_sequence"][index - 1]["discovery_fact_ids"] = [
            f"fact_discovery_{index}"
        ]
    story["knowledge_ledger"] = []
    for index in range(1, 6):
        story["knowledge_ledger"].append({
            "stage": index,
            "players_know_at_start": [
                fact["fact_id"]
                for fact in story["story_facts"]
                if fact["first_revealed_stage"] == 0
                or fact["first_revealed_stage"] < index
            ],
            "facts_available_during_investigation": [
                f"fact_investigation_{index}"
            ],
            "facts_revealed_only_after_correct_answer": [
                f"fact_discovery_{index}"
            ],
            "character_knowledge_at_start": [{
                "character": "Mara Vale",
                "known_fact_ids": [
                    fact["fact_id"]
                    for fact in story["story_facts"]
                    if fact["first_revealed_stage"] == 0
                    or fact["first_revealed_stage"] < index
                ],
            }],
            "continuity_note": (
                f"Mara begins stage {index} knowing the events established so far."
            ),
        })
    return story


def valid_puzzle_blueprint(story=None):
    story = story or valid_story_blueprint()
    puzzles = []
    for index, discovery in enumerate(story["discovery_sequence"], start=1):
        answer = f"{index + 1}000"
        evidence = [
            {
                "evidence_id": f"s{index}_e1",
                "fact": f"Mara heard the east clock strike at {index + 5}.",
            },
            {
                "evidence_id": f"s{index}_e2",
                "fact": f"The register places the signal after the hour {index + 5}.",
            },
            {
                "evidence_id": f"s{index}_e3",
                "fact": f"Mara was at the east passage when the signal arrived.",
            },
        ]
        evidence_ids = [item["evidence_id"] for item in evidence]
        step_count = {1: 1, 2: 2, 3: 2, 4: 3, 5: 4}[
            story["difficulty"]
        ]
        derivation_steps = []
        for step_index in range(step_count):
            step_evidence_ids = (
                evidence_ids
                if step_count == 1
                else evidence_ids[:2] if step_index == 0
                else [evidence_ids[2]]
            )
            derivation_steps.append({
                "step_id": f"s{index}_step_{step_index + 1}",
                "evidence_ids": step_evidence_ids,
                "prior_stage_evidence": [],
                "depends_on_steps": (
                    [f"s{index}_step_{step_index}"]
                    if step_index > 0 else []
                ),
                "deduction": (
                    f"Derivation step {step_index + 1} constrains discovery {index}."
                ),
            })
        puzzles.append({
            "stage": index,
            "discovery_id": discovery["discovery_id"],
            "discovery": discovery["discovery"],
            "narrative_consequence": discovery["meaningful_consequence"],
            "puzzle_style": diagnostic.PUZZLE_STYLES[(index - 1) % len(diagnostic.PUZZLE_STYLES)],
            "style_rationale": "The evidence is compared to eliminate alternatives.",
            "reasoning_mechanism": "Compare timing and location constraints.",
            "narrative_discovery_link": (
                f"The answer establishes the approved discovery {index}."
            ),
            "answer": answer,
            "evidence": evidence,
            "solution_proof": {
                "answer": answer,
                "required_evidence_ids": evidence_ids,
                "required_prior_stage_evidence": [],
                "derivation_steps": derivation_steps,
                "uniqueness_explanation": "The two records exclude each alternative signal.",
            },
            "hint_plan": [
                {"level": "subtle_observation", "guidance": "Notice the clock record."},
                {"level": "useful_connection", "guidance": "Connect the clock with the register."},
                {"level": "clearer_method", "guidance": "Compare both records to eliminate alternatives."},
            ],
        })
    return {
        "theme": story["theme"],
        "difficulty": story["difficulty"],
        "puzzles": puzzles,
    }


def valid_radio_script(story=None, puzzles=None):
    story = story or valid_story_blueprint()
    puzzles = puzzles or valid_puzzle_blueprint(story)
    case = valid_full_mystery()
    case["theme"] = story["theme"]
    case["difficulty"] = story["difficulty"]
    case["case_title"] = story["case_title"]
    case["case_summary"] = story["case_summary"]
    case["supporting_characters"] = [character["name"] for character in story["characters"]]
    case["story_arc"] = {
        "central_mystery": story["central_mystery_or_threat"],
        "initial_knowledge": story["initial_player_knowledge"],
        "stakes": story["conflict_or_threat"],
        "escalation": story["escalation_overview"],
        "resolution": story["final_confrontation"],
        "character_motivations": [
            {
                "character": character["name"],
                "motivation": character["motivation"],
            }
            for character in story["characters"]
        ],
    }
    opposition = story["opposing_force"]
    case["antagonist"] = {
        "name": opposition["name"],
        "motivation": opposition["actual_objective_or_drive"],
        "consequences": opposition["consequences_if_successful"],
    }
    case["victory_caller"] = story["possible_outcomes"]["success"]
    case["failure_endings"] = story["possible_outcomes"]["failure_endings"]
    case["bad_ending_villain"] = case["failure_endings"][0]
    evidence_dialogue_map = []
    for stage, puzzle in zip(case["stages"], puzzles["puzzles"]):
        index = stage["stage"]
        facts = [item["fact"] for item in puzzle["evidence"]]
        stage["puzzle_style"] = puzzle["puzzle_style"]
        stage["answer"] = puzzle["answer"]
        step_text = puzzle["solution_proof"]["derivation_steps"][0]["deduction"]
        required_ids = puzzle["solution_proof"]["required_evidence_ids"] + [
            reference["evidence_id"]
            for reference in puzzle["solution_proof"][
                "required_prior_stage_evidence"
            ]
        ]
        stage["solvability_proof"] = (
            f"Derived four-digit answer: {puzzle['answer']} using "
            f"{', '.join(required_ids)}. {step_text}"
        )
        stage["narrative_consequence"] = (
            story["discovery_sequence"][index - 1]["meaningful_consequence"]
        )
        stage["dialogue_turns"] = [
            {
                "speaker": "The Operator",
                "text": "Good evening. Keep the line clear while I put you through to the keeper.",
            },
            {
                "speaker": "Mara Vale",
                "text": (
                    f"{facts[0]} {facts[1]} I have kept watch at this house for many years, "
                    f"{facts[2]} "
                    f"{story['discovery_sequence'][index - 1]['discovery']} "
                    "and the storm has altered every familiar sound. The eastern passage "
                    "is still closed, although someone has moved the old lantern. I cannot "
                    "say why the register and the bell disagree, but I know both were "
                    "checked before the weather turned. We should consider what this "
                    "changes before anyone risks crossing the flooded lower hall."
                ),
            },
        ]
        stage["hints"] = [
            "Notice the old clock record.",
            "Connect the clock record with the witness's careful register.",
            "Compare those two records to eliminate alternatives and infer the signal.",
        ]
        stage["wrong_reactions"] = [
            "The line gives a faint crackle.",
            "Mara pauses, listening to the storm.",
            "The exchange bell rings once, sharply.",
            "The keeper asks for another attempt before the tide rises.",
        ]
        for item in puzzle["evidence"]:
            evidence_dialogue_map.append({
                "stage": index,
                "claim_type": "evidence",
                "claim_id": item["evidence_id"],
                "coverage_type": "verbatim",
                "spoken_quote": item["fact"],
            })
        discovery = story["discovery_sequence"][index - 1]
        evidence_dialogue_map.append({
            "stage": index,
            "claim_type": "discovery",
            "claim_id": discovery["discovery_id"],
            "coverage_type": "verbatim",
            "spoken_quote": discovery["discovery"],
        })
    return {"case": case, "evidence_dialogue_map": evidence_dialogue_map}


def tts_response(pcm=None):
    pcm = pcm or struct.pack("<h", 500) * 2400
    return {
        "candidates": [{
            "content": {
                "parts": [{
                    "inlineData": {"data": base64.b64encode(pcm).decode("ascii")}
                }]
            }
        }]
    }


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def save_story_foundation_fixture(directory, story, review):
    directory = Path(directory)
    run_id = "source-run-001"
    manifest = diagnostic._new_artifact_manifest(
        run_id,
        diagnostic.FLASH_LITE_35_STORY_MODEL,
        story["theme"],
        story["difficulty"],
    )
    story_file, story_hash, _envelope = diagnostic._save_foundation_artifact(
        directory, "story_bible", run_id, story
    )
    diagnostic._register_manifest_artifact(
        manifest,
        "story_bible",
        story_file,
        story_hash,
        "validated_pending_owner_approval",
    )
    review_file, review_hash, _envelope = diagnostic._save_foundation_artifact(
        directory,
        "story_editor_review",
        run_id,
        review,
        {"story_bible": story_hash},
    )
    diagnostic._register_manifest_artifact(
        manifest,
        "story_editor_review",
        review_file,
        review_hash,
        "review_complete_pending_owner_decision",
        {"story_bible": story_hash},
    )
    manifest["status"] = "awaiting_owner_story_review"
    manifest_path = Path(directory) / f"artifact_manifest_{run_id}.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return manifest_path


class WindowsGeminiDiagnosticTests(unittest.TestCase):
    def test_puzzle_difficulty_reference_covers_all_levels_and_varies_examples(self):
        reference = diagnostic.load_puzzle_difficulty_reference()
        self.assertEqual(
            [level["level"] for level in reference["difficulties"]],
            [1, 2, 3, 4, 5],
        )
        self.assertEqual(reference["examples_per_request"], 2)

        for difficulty in range(1, 6):
            with self.subTest(difficulty=difficulty):
                level = reference["difficulties"][difficulty - 1]
                self.assertGreaterEqual(len(level["examples"]), 2)
                self.assertGreaterEqual(
                    len({example["mechanism"] for example in level["examples"]}),
                    2,
                )
                self.assertTrue(all(
                    example["worked_reasoning"] and example["why_this_fits"]
                    for example in level["examples"]
                ))
                self.assertTrue(level["weak_example"]["why_weak"])
                self.assertEqual(len(level["hint_guidance"]), 3)
                self.assertEqual(
                    set(level["evidence_guidance"]),
                    {"sufficiency", "ambiguity", "misleading_clues", "uniqueness"},
                )
                selected = diagnostic.select_puzzle_difficulty_examples(
                    difficulty,
                    rng=Random(100 + difficulty),
                )
                self.assertEqual(selected["difficulty"], difficulty)
                self.assertEqual(len(selected["examples"]), 2)
                self.assertEqual(
                    len({example["mechanism"] for example in selected["examples"]}),
                    2,
                )
                self.assertTrue(all(
                    example in reference["difficulties"][difficulty - 1]["examples"]
                    for example in selected["examples"]
                ))

        selections = {
            tuple(sorted(
                example["id"]
                for example in diagnostic.select_puzzle_difficulty_examples(
                    3, rng=Random(seed)
                )["examples"]
            ))
            for seed in range(12)
        }
        self.assertGreater(len(selections), 1)

    def test_puzzle_designer_prompt_uses_selected_difficulty_and_fresh_examples(self):
        story = valid_story_blueprint()
        story["difficulty"] = 1
        selected = diagnostic.select_puzzle_difficulty_examples(
            1, rng=Random(17)
        )
        prompt = " ".join(
            diagnostic._puzzle_designer_prompt(story, selected).split()
        )

        self.assertIn('"difficulty": 1', prompt)
        self.assertIn("one clear inference", prompt)
        self.assertIn(
            "They are structural heuristics, not proof of genuine difficulty.",
            prompt,
        )
        self.assertIn(
            "Never add evidence or a derivation step solely to meet a count.",
            prompt,
        )
        self.assertIn("Do not copy their answers", prompt)
        self.assertIn(
            "Other primary styles may use earlier-stage facts as supporting evidence",
            prompt,
        )
        self.assertIn("styles are not tied to difficulty levels", prompt)
        for example in selected["examples"]:
            self.assertIn(example["id"], prompt)
        self.assertNotIn(
            "d3_timeline_crosscheck",
            prompt,
        )

    def test_stage_c_prompt_and_validator_preserve_exact_theme_and_difficulty(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        prompt = diagnostic._radio_drama_writer_prompt(story, puzzles)
        self.assertIn(f'"theme": "{story["theme"]}"', prompt)
        self.assertIn(f'"difficulty": {story["difficulty"]}', prompt)
        self.assertIn("Use the approved theme and", prompt)

        script = valid_radio_script(story, puzzles)
        script["case"]["theme"] += " "
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_radio_script(script, story, puzzles)
        self.assertEqual(raised.exception.category, "invalid_theme")

    def test_puzzle_quality_gate_calibrates_difficulty_and_flags_cross_stage_mislabels(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        diagnostic._validate_puzzle_blueprint(puzzles, story)
        review = diagnostic._assess_puzzle_blueprint(puzzles, story)
        self.assertEqual(review["status"], "passed_with_human_review")
        self.assertEqual(review["blockers"], [])
        self.assertTrue(review["human_review_required"])

        puzzles["puzzles"][3]["puzzle_style"] = "cross_stage_deduction"
        review = diagnostic._assess_puzzle_blueprint(puzzles, story)
        self.assertEqual(review["status"], "blocked")
        self.assertIn(
            {
                "stage": 4,
                "code": "puzzle_style_dependency_mismatch",
            },
            review["blockers"],
        )

    def test_puzzle_quality_gate_blocks_underdesigned_difficulty_three(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        puzzle = puzzles["puzzles"][1]
        evidence_ids = [item["evidence_id"] for item in puzzle["evidence"]]
        puzzle["solution_proof"]["derivation_steps"] = [{
            "step_id": "s2_step_1",
            "evidence_ids": evidence_ids,
            "prior_stage_evidence": [],
            "depends_on_steps": [],
            "deduction": "Read the listed values in order.",
        }]

        diagnostic._validate_puzzle_blueprint(puzzles, story)
        review = diagnostic._assess_puzzle_blueprint(puzzles, story)

        self.assertEqual(review["status"], "blocked")
        self.assertIn(
            {"stage": 2, "code": "below_minimum_derivation_steps"},
            review["blockers"],
        )
        self.assertIn(
            {"stage": 2, "code": "below_minimum_step_dependencies"},
            review["blockers"],
        )

    def test_pre_stage_c_quality_gate_stops_before_third_request(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        puzzle = puzzles["puzzles"][1]
        evidence_ids = [item["evidence_id"] for item in puzzle["evidence"]]
        puzzle["solution_proof"]["derivation_steps"] = [{
            "step_id": "s2_step_1",
            "evidence_ids": evidence_ids,
            "prior_stage_evidence": [],
            "depends_on_steps": [],
            "deduction": "Read the listed values in order.",
        }]
        generated = [story, puzzles]
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return FakeResponse(full_mystery_response(generated[len(calls) - 1]))

        clock = FakeClock()
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=clock.clock,
            sleeper=clock.sleep,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_multistage_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
                theme=story["theme"],
                difficulty=story["difficulty"],
            )
            quality_review = json.loads(
                (Path(directory) / report["puzzle_quality_review_file"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(len(calls), 2)
        self.assertEqual(client.request_count, 2)
        self.assertEqual(report["failed_stage"], "puzzle_designer")
        self.assertEqual(report["puzzle_quality_gate"], "blocked")
        self.assertEqual(
            report["stages"][1]["validation_error"],
            "puzzle_quality_gate_failed",
        )
        self.assertIsNone(report["puzzle_blueprint_file"])
        self.assertIsNone(report["stages"][1]["output_file"])
        self.assertEqual(
            report["rejected_stage_b_output_persistence"],
            "saved_locally_for_inspection_not_accepted",
        )
        self.assertEqual(quality_review["status"], "blocked")
        self.assertIsNone(report["generated_case_file"])
        self.assertEqual(report["stages"][2]["status"], "not_started")

    def test_puzzle_quality_gate_flags_possible_digit_assembly_for_human_review(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        puzzles["puzzles"][0]["evidence"][0]["fact"] = (
            "The marks are 2 and 0."
        )
        puzzles["puzzles"][0]["evidence"][1]["fact"] = "The next mark is 0."
        puzzles["puzzles"][0]["evidence"][2]["fact"] = "The last mark is 0."

        diagnostic._validate_puzzle_blueprint(puzzles, story)
        review = diagnostic._assess_puzzle_blueprint(puzzles, story)

        self.assertIn("possible_direct_digit_assembly", next(
            stage["checks"]
            for stage in review["human_review_flags"]
            if stage["stage"] == 1
        ))

    def test_puzzle_quality_gate_blocks_declared_digit_concatenation_at_difficulty_three(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        puzzle = puzzles["puzzles"][0]
        puzzle["evidence"][0]["fact"] = "The marks are 2 and 0."
        puzzle["evidence"][1]["fact"] = "The next mark is 0."
        puzzle["evidence"][2]["fact"] = "The last mark is 0."
        puzzle["reasoning_mechanism"] = (
            "Concatenate the four digits in clue order."
        )

        diagnostic._validate_puzzle_blueprint(puzzles, story)
        review = diagnostic._assess_puzzle_blueprint(puzzles, story)

        self.assertIn(
            {"stage": 1, "code": "declared_direct_digit_assembly"},
            review["blockers"],
        )

    def test_cross_stage_dependencies_must_reference_earlier_evidence(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        puzzle = puzzles["puzzles"][1]
        prior_reference = {
            "stage": 1,
            "evidence_id": "s1_e1",
            "reason": "The earlier record narrows the available route.",
        }
        puzzle["puzzle_style"] = "cross_stage_deduction"
        puzzle["solution_proof"]["required_prior_stage_evidence"] = [
            prior_reference
        ]
        puzzle["solution_proof"]["derivation_steps"][1][
            "prior_stage_evidence"
        ] = [prior_reference]

        self.assertIs(
            diagnostic._validate_puzzle_blueprint(puzzles, story),
            puzzles,
        )
        review = diagnostic._assess_puzzle_blueprint(puzzles, story)
        self.assertFalse(any(
            blocker["stage"] == 2 for blocker in review["blockers"]
        ))

        puzzle["puzzle_style"] = "witness_contradiction"
        diagnostic._validate_puzzle_blueprint(puzzles, story)
        review = diagnostic._assess_puzzle_blueprint(puzzles, story)
        self.assertEqual(review["status"], "passed_with_human_review")
        script = valid_radio_script(story, puzzles)
        diagnostic._validate_radio_script(script, story, puzzles)

        prior_claim = next(
            item for item in script["evidence_dialogue_map"]
            if item["stage"] == 1 and item["claim_id"] == "s1_e1"
        )
        prior_claim["spoken_quote"] = "This quoted evidence is not spoken."
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_radio_script(script, story, puzzles)
        self.assertEqual(
            raised.exception.category,
            "required_evidence_not_spoken",
        )

        puzzle["solution_proof"]["required_prior_stage_evidence"] = [
            {"stage": 1, "evidence_id": "missing_evidence"}
        ]
        puzzle["solution_proof"]["derivation_steps"][1][
            "prior_stage_evidence"
        ] = [{"stage": 1, "evidence_id": "missing_evidence"}]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_puzzle_blueprint(puzzles, story)
        self.assertEqual(
            raised.exception.category,
            "invalid_cross_stage_dependency",
        )
        self.assertEqual(
            raised.exception.validation_details["validation_rule"],
            "prior_evidence_id_must_exist_in_named_earlier_stage",
        )

        puzzle["solution_proof"]["required_prior_stage_evidence"] = [
            prior_reference
        ]
        puzzle["solution_proof"]["derivation_steps"][1][
            "prior_stage_evidence"
        ] = [prior_reference]
        puzzle = puzzles["puzzles"][0]
        puzzle["solution_proof"]["required_prior_stage_evidence"] = [
            {"stage": 1, "evidence_id": "s1_e1"}
        ]
        puzzle["solution_proof"]["derivation_steps"][0][
            "prior_stage_evidence"
        ] = [{"stage": 1, "evidence_id": "s1_e1"}]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_puzzle_blueprint(puzzles, story)
        self.assertEqual(
            raised.exception.category,
            "invalid_cross_stage_dependency",
        )
        self.assertEqual(
            raised.exception.validation_details["validation_rule"],
            "prior_reference_must_name_a_strictly_earlier_stage",
        )

        puzzle = puzzles["puzzles"][1]
        future_reference = {"stage": 3, "evidence_id": "s3_e1"}
        puzzle["solution_proof"]["required_prior_stage_evidence"] = [
            future_reference
        ]
        puzzle["solution_proof"]["derivation_steps"][1][
            "prior_stage_evidence"
        ] = [future_reference]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_puzzle_blueprint(puzzles, story)
        self.assertEqual(
            raised.exception.category,
            "invalid_cross_stage_dependency",
        )
        self.assertEqual(
            raised.exception.validation_details["validation_rule"],
            "prior_reference_must_name_a_strictly_earlier_stage",
        )

        puzzle = puzzles["puzzles"][1]
        puzzle["solution_proof"]["required_prior_stage_evidence"] = []
        puzzle["solution_proof"]["derivation_steps"][1][
            "prior_stage_evidence"
        ] = [future_reference]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_puzzle_blueprint(puzzles, story)
        self.assertEqual(
            raised.exception.category,
            "invalid_cross_stage_dependency",
        )

    def test_multistage_invalid_prior_references_are_quarantined_with_safe_details(self):
        cases = (
            (
                {"stage": 1, "evidence_id": "s1_unknown"},
                "prior_evidence_id_must_exist_in_named_earlier_stage",
                1,
                "s1_unknown",
            ),
            (
                {"stage": 2, "evidence_id": "s2_e1"},
                "prior_reference_must_name_a_strictly_earlier_stage",
                2,
                "s2_e1",
            ),
            (
                {"stage": 3, "evidence_id": "s3_e1"},
                "prior_reference_must_name_a_strictly_earlier_stage",
                3,
                "s3_e1",
            ),
        )
        for reference, rule, dependency_stage, dependency_identifier in cases:
            with self.subTest(reference=reference), tempfile.TemporaryDirectory() as directory:
                story = valid_story_blueprint()
                puzzles = valid_puzzle_blueprint(story)
                puzzle = puzzles["puzzles"][1]
                puzzle["solution_proof"]["required_prior_stage_evidence"] = [
                    reference
                ]
                puzzle["solution_proof"]["derivation_steps"][1][
                    "prior_stage_evidence"
                ] = [reference]
                raw_response = "\n " + json.dumps(puzzles) + " \n"
                generated = [story, puzzles]
                calls = []

                def opener(request, timeout):
                    calls.append(request)
                    if len(calls) == 2:
                        return FakeResponse({
                            "candidates": [{
                                "content": {
                                    "parts": [{"text": raw_response}]
                                }
                            }]
                        })
                    return FakeResponse(
                        full_mystery_response(generated[len(calls) - 1])
                    )

                clock = FakeClock()
                client = diagnostic.GeminiClient(
                    "mock-key",
                    opener=opener,
                    clock=clock.clock,
                    sleeper=clock.sleep,
                )
                report = diagnostic.run_multistage_mystery_test(
                    client,
                    directory,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                    confirm=lambda _label: True,
                    say=lambda _message: None,
                    theme=story["theme"],
                    difficulty=story["difficulty"],
                )
                rejected_path = Path(directory) / report[
                    "rejected_stage_b_output_file"
                ]
                stage_report = report["stages"][1]
                quarantined_text = rejected_path.read_text(encoding="utf-8")
                report_text = Path(directory, report["report_file"]).read_text(
                    encoding="utf-8"
                )
                saved_stage_report = json.loads(report_text)["stages"][1]

                self.assertEqual(len(calls), 2)
                self.assertEqual(client.request_count, 2)
                self.assertEqual(report["failed_stage"], "puzzle_designer")
                self.assertEqual(stage_report["validation_error"], "invalid_cross_stage_dependency")
                self.assertEqual(stage_report["validation_rule"], rule)
                self.assertEqual(stage_report["puzzle_stage"], 2)
                self.assertEqual(stage_report["dependency_stage"], dependency_stage)
                self.assertEqual(
                    stage_report["dependency_identifier"],
                    dependency_identifier,
                )
                self.assertEqual(saved_stage_report["validation_rule"], rule)
                self.assertEqual(
                    saved_stage_report["dependency_identifier"],
                    dependency_identifier,
                )
                self.assertEqual(
                    report["rejected_stage_b_output_persistence"],
                    "saved_locally_for_inspection_not_accepted",
                )
                self.assertEqual(
                    rejected_path.read_text(encoding="utf-8"),
                    raw_response,
                )
                self.assertIsNone(report["puzzle_blueprint_file"])
                self.assertIsNone(report["generated_case_file"])
                self.assertEqual(report["stages"][2]["status"], "not_started")
                self.assertNotIn("mock-key", report_text)
                self.assertNotIn(raw_response, report_text)

    def test_multistage_cross_stage_label_requires_prior_evidence_and_quarantines_response(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        puzzles["puzzles"][1]["puzzle_style"] = "cross_stage_deduction"
        raw_response = json.dumps(puzzles)
        generated = [story, puzzles]
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return FakeResponse(full_mystery_response(generated[len(calls) - 1]))

        clock = FakeClock()
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=clock.clock,
            sleeper=clock.sleep,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_multistage_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
                theme=story["theme"],
                difficulty=story["difficulty"],
            )
            rejected_path = Path(directory) / report[
                "rejected_stage_b_output_file"
            ]
            stage_report = report["stages"][1]
            quarantined_text = rejected_path.read_text(encoding="utf-8")

        self.assertEqual(len(calls), 2)
        self.assertEqual(client.request_count, 2)
        self.assertEqual(stage_report["validation_error"], "puzzle_quality_gate_failed")
        self.assertEqual(
            stage_report["validation_rule"],
            "cross_stage_deduction_requires_cited_earlier_stage_evidence",
        )
        self.assertEqual(stage_report["puzzle_stage"], 2)
        self.assertEqual(stage_report["dependency_identifier"], None)
        self.assertEqual(quarantined_text, raw_response)
        self.assertIsNone(report["puzzle_blueprint_file"])
        self.assertEqual(report["stages"][2]["status"], "not_started")
        self.assertEqual(
            report["rejected_stage_b_output_persistence"],
            "saved_locally_for_inspection_not_accepted",
        )

    def test_api_key_is_only_a_header_and_never_part_of_url_or_payload(self):
        secret = "test-key-not-for-output"
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return FakeResponse(story_response())

        client = diagnostic.GeminiClient(secret, opener=opener)
        client.generate(diagnostic.STORY_MODEL, diagnostic._story_payload())

        request, timeout = requests[0]
        self.assertEqual(timeout, 60)
        self.assertNotIn(secret, request.full_url)
        self.assertEqual(request.get_header("X-goog-api-key"), secret)
        self.assertNotIn(secret, request.data.decode("utf-8"))
        self.assertEqual(client.request_count, 1)
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(
            payload["generationConfig"],
            {
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingLevel": "low"},
            },
        )

    def test_tts_requests_are_paced_and_counted(self):
        clock = FakeClock()
        client = diagnostic.GeminiClient(
            "test-key",
            opener=lambda *_args, **_kwargs: FakeResponse(tts_response()),
            clock=clock.clock,
            sleeper=clock.sleep,
        )
        payload = diagnostic._single_tts_payload("Hello.", diagnostic.OPERATOR)

        client.generate(diagnostic.TTS_MODEL, payload, is_tts=True)
        first_request_time = client._last_tts_request
        client.generate(diagnostic.TTS_MODEL, payload, is_tts=True)

        self.assertEqual(diagnostic.MIN_TTS_INTERVAL_SECONDS, 22)
        self.assertEqual(clock.sleeps, [22])
        self.assertGreaterEqual(client._last_tts_request - first_request_time, 22)
        self.assertEqual(client.request_count, 2)

    def test_error_classification_is_sanitised(self):
        cases = (
            (429, b'{"message":"quota exceeded"}', "quota_exhausted"),
            (429, b'{"message":"too many requests"}', "rate_limit"),
            (402, b'{"message":"billing account required"}', "billing"),
            (401, b'{"message":"invalid key"}', "authentication"),
            (403, b'{"message":"model is not found"}', "model_unavailable"),
            (403, b'{"message":"model is not available"}', "model_unavailable"),
            (404, b'{"message":"not supported for this model"}', "model_unavailable"),
            (503, b'{"message":"temporary"}', "http_error"),
            (400, b'{"message":"bad input"}', "http_error"),
            (None, b"", "other"),
        )
        for status, body, expected in cases:
            with self.subTest(status=status):
                self.assertEqual(diagnostic.classify_error(status, body), expected)

    def test_timeout_and_connection_failures_are_distinguished(self):
        cases = (
            (TimeoutError("secret details"), "timeout"),
            (urllib.error.URLError(TimeoutError("secret details")), "timeout"),
            (urllib.error.URLError("secret connection details"), "connection_failure"),
            (ConnectionError("secret connection details"), "connection_failure"),
        )
        for error, expected in cases:
            with self.subTest(error=type(error).__name__):
                self.assertEqual(diagnostic._network_error_category(error), expected)

    def test_client_reports_timeout_without_exposing_exception_details(self):
        def opener(_request, timeout):
            self.assertEqual(timeout, 60)
            raise TimeoutError("private diagnostic detail")

        client = diagnostic.GeminiClient("test-key", opener=opener)
        with self.assertRaises(diagnostic.DiagnosticError) as raised:
            client.generate(diagnostic.STORY_MODEL, diagnostic._story_payload())

        self.assertEqual(raised.exception.category, "timeout")
        self.assertNotIn("private diagnostic detail", str(raised.exception))

    def test_story_only_uses_120_second_timeout(self):
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return FakeResponse(story_response())

        fake_clock = FakeClock()
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=fake_clock.clock,
            sleeper=fake_clock.sleep,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda _label: True,
                say=lambda _message: None,
                story_only=True,
            )

        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0][1], 120)
        self.assertIn(f"/models/{diagnostic.STORY_MODEL}:", requests[0][0].full_url)

    def test_flash_lite_story_only_uses_documented_model_once_with_60_second_timeout(self):
        secret = "comparison-key"
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return FakeResponse(story_response())

        client = diagnostic.GeminiClient(secret, opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda _label: True,
                say=lambda _message: None,
                story_only=True,
                story_model=diagnostic.FLASH_LITE_STORY_MODEL,
                story_timeout=60,
            )

        self.assertEqual(len(requests), 1)
        request, timeout = requests[0]
        self.assertEqual(timeout, 60)
        self.assertEqual(
            request.full_url,
            "https://generativelanguage.googleapis.com/v1beta/"
            "models/gemini-3.1-flash-lite:generateContent",
        )
        self.assertEqual(request.get_header("X-goog-api-key"), secret)
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(
            payload["generationConfig"],
            {
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingLevel": "low"},
            },
        )
        self.assertEqual(client.request_count, 1)
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["tests"][0]["model"], "gemini-3.1-flash-lite")
        self.assertEqual(report["tests"][0]["status"], "success")
        self.assertEqual(report["tests"][0]["response_status"], 200)
        self.assertIsNone(report["tests"][0]["error_category"])
        self.assertNotIn(secret, json.dumps(report))

    def test_full_mystery_request_uses_high_thinking_once_and_matches_production_structure(self):
        secret = "private-test-key"
        case = valid_full_mystery()
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            return FakeResponse(full_mystery_response(case))

        client = diagnostic.GeminiClient(secret, opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_full_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                600,
                confirm=lambda _label: True,
                say=lambda _message: None,
            )

            generated_case = json.loads(
                (Path(directory) / report["generated_case_file"]).read_text(encoding="utf-8")
            )
            self.assertNotIn("caller_speech", generated_case["stages"][0])
            self.assertNotIn("voice_profiles", generated_case)
            self.assertIn("antagonist", generated_case)
            self.assertIn("success_transition", generated_case["stages"][0])
            transition_text = generated_case["stages"][0]["success_transition"][0]["text"]
            self.assertEqual(
                len({stage["puzzle_style"] for stage in generated_case["stages"]}),
                4,
            )
            production_engine.validate_case_data(
                generated_case,
                max_lives=5,
                expected_stage_count=5,
                require_speaker_dialogue=True,
                min_dialogue_words=75,
                max_dialogue_words=115,
            )
            self.assertIn("caller_speech", generated_case["stages"][0])
            self.assertNotIn(transition_text, generated_case["stages"][0]["caller_speech"])
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(encoding="utf-8")
            )

        self.assertEqual(len(requests), 1)
        request, timeout = requests[0]
        self.assertEqual(timeout, 600)
        self.assertEqual(
            request.full_url,
            "https://generativelanguage.googleapis.com/v1beta/"
            "models/gemini-3.5-flash-lite:generateContent",
        )
        self.assertEqual(request.get_header("X-goog-api-key"), secret)
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(
            payload["generationConfig"],
            {
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingLevel": "high"},
            },
        )
        self.assertIn("fictional", payload["contents"][0]["parts"][0]["text"])
        self.assertEqual(client.request_count, 1)
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["model"], diagnostic.FLASH_LITE_35_STORY_MODEL)
        self.assertEqual(report["thinking_level"], "high")
        self.assertEqual(report["response_status"], 200)
        self.assertEqual(report["token_usage"]["total_token_count"], 9500)
        self.assertEqual(report["structural_validation"], "passed")
        self.assertEqual(
            report["editorial_review"],
            "not_run_requires_separate_owner_confirmation",
        )
        self.assertEqual(report["human_review"], "required")
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["theme"], "BooMyers Manor Mystery")
        self.assertEqual(report["difficulty"], 3)
        self.assertNotIn(secret, json.dumps(saved_report))
        self.assertNotIn("case_title", json.dumps(saved_report))

    def test_full_mystery_decline_makes_no_request_and_saves_review_status(self):
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=lambda *_args, **_kwargs: self.fail("declined test must not call API"),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_full_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                600,
                confirm=lambda _label: False,
                say=lambda _message: None,
            )
            report_path = Path(directory) / report["report_file"]
            report_path_exists = report_path.is_file()

        self.assertEqual(report["status"], "skipped")
        self.assertEqual(report["requests_made"], 0)
        self.assertEqual(report["structural_validation"], "not_run")
        self.assertEqual(report["human_review"], "required")
        self.assertTrue(report_path_exists)

    def test_full_mystery_requires_mechanism_variety_and_rejects_unknown_style(self):
        self.assertEqual(diagnostic.PUZZLE_STYLES, production_engine.PUZZLE_STYLES)
        self.assertTrue(diagnostic.RESERVED_CODES <= production_engine.RESERVED_CODES)
        self.assertTrue(all(
            code in diagnostic.RESERVED_CODES
            or code.endswith(("01", "02", "03", "04", "05"))
            for code in production_engine.RESERVED_CODES
        ))

        case = valid_full_mystery()
        self.assertEqual(
            {stage["puzzle_style"] for stage in case["stages"]},
            set(diagnostic.PUZZLE_STYLES[:4]),
        )
        self.assertIs(diagnostic.validate_full_mystery(case), case)

        case = valid_full_mystery()
        for stage in case["stages"]:
            stage["puzzle_style"] = diagnostic.PUZZLE_STYLES[0]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "case_mechanism_repeated")

        case = valid_full_mystery()
        for stage, style in zip(
            case["stages"],
            (
                diagnostic.PUZZLE_STYLES[0],
                diagnostic.PUZZLE_STYLES[1],
                diagnostic.PUZZLE_STYLES[0],
                diagnostic.PUZZLE_STYLES[1],
                diagnostic.PUZZLE_STYLES[2],
            ),
        ):
            stage["puzzle_style"] = style
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(
            raised.exception.category, "case_mechanism_variety_insufficient"
        )

        case = valid_full_mystery()
        case["stages"][0]["puzzle_style"] = "made_up_style"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_puzzle_style")

    def test_previous_solvability_proof_format_failure_is_accepted_and_normalized(self):
        case = valid_full_mystery()
        stage = case["stages"][0]
        self.assertNotIn(stage["answer"], stage["solvability_proof"])
        self.assertIn("2, 0, 0, and 0", stage["solvability_proof"])

        self.assertIs(diagnostic.validate_full_mystery(case), case)
        self.assertIn(stage["answer"], stage["solvability_proof"])
        production_engine.validate_case_data(
            case,
            max_lives=5,
            expected_stage_count=5,
            require_speaker_dialogue=True,
            min_dialogue_words=75,
            max_dialogue_words=115,
        )

        case = valid_full_mystery()
        case["stages"][0]["solvability_proof"] = (
            "The spoken clues identify the ordered digits 2, 0, 0, 1."
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_solvability_proof")

    def test_existing_spoken_dialogue_word_limit_remains_enforced(self):
        case = valid_full_mystery()
        case["stages"][4]["dialogue_turns"][1]["text"] = "A short clue."
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "dialogue_word_count")

    def test_success_transitions_allow_different_scene_lengths_and_forms(self):
        case = valid_full_mystery()
        case["stages"][0]["success_transition"] = [
            {"speaker": "Mara Vale", "text": "The lantern flickers twice."},
            {"speaker": "The Operator", "text": "Did you hear that click?"},
            {"speaker": "Mara Vale", "text": "Someone has opened the west passage."},
        ]
        case["stages"][1]["success_transition"] = [
            {"speaker": "Mara Vale", "text": "The line falls quiet."},
        ]

        self.assertIs(diagnostic.validate_full_mystery(case), case)
        self.assertNotIn("transition_type", case["stages"][0]["success_transition"][0])

    def test_success_transition_requires_known_speaker_tagged_dialogue(self):
        case = valid_full_mystery()
        case["stages"][0]["success_transition"] = [
            {"speaker": "Unlisted Caller", "text": "The signal fades."},
        ]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "unknown_dialogue_speaker")

        case = valid_full_mystery()
        case["stages"][0]["success_transition"] = [{"speaker": "Mara Vale"}]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_success_transition")

    def test_hints_are_progressive_and_must_not_reveal_the_answer(self):
        case = valid_full_mystery()
        self.assertIs(diagnostic.validate_full_mystery(case), case)
        prompt = " ".join(diagnostic._full_mystery_prompt("Save Santa", 1).split())
        self.assertIn("Hint 1 draws attention to a relevant detail", prompt)
        self.assertIn("Hint 2 suggests a useful connection", prompt)
        self.assertIn("Hint 3 clearly explains the general method", prompt)
        self.assertIn("Hints never change an ending or impose a performance penalty", prompt)

        case["stages"][0]["hints"][2] = "The digits are 2, 0, 0, 0."
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "hint_reveals_answer")

    def test_theme_and_difficulty_are_prompted_and_validated(self):
        theme = "The Vanishing Village"
        payload = diagnostic._mystery_payload(theme, 5)
        prompt = " ".join(payload["contents"][0]["parts"][0]["text"].split())
        self.assertIn(f'The requested theme is "{theme}"', prompt)
        self.assertIn("do not assume every story is a murder investigation", prompt)
        self.assertIn("future themes", prompt)
        self.assertIn("selected difficulty is 5 of 5", prompt)

        case = valid_full_mystery()
        case["theme"] = theme
        case["difficulty"] = 5
        self.assertIs(
            diagnostic.validate_full_mystery(
                case, expected_theme=theme, expected_difficulty=5
            ),
            case,
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case, expected_theme="Another Theme")
        self.assertEqual(raised.exception.category, "invalid_theme")

    def test_narrative_fields_and_cast_consistency_are_structurally_required(self):
        case = valid_full_mystery()
        case["stages"][1]["narrative_consequence"] = (
            case["stages"][0]["narrative_consequence"]
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_narrative_progression")

        case = valid_full_mystery()
        case["story_arc"]["character_motivations"][0]["character"] = "Unknown"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_character_motivations")

    def test_full_mystery_rejects_reserved_answers(self):
        case = valid_full_mystery()
        case["stages"][0]["answer"] = "1940"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(case)
        self.assertEqual(raised.exception.category, "invalid_answer")

    def test_full_mystery_quota_failure_is_reported_without_retry_or_raw_error(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            self.assertEqual(timeout, 600)
            raise urllib.error.HTTPError(
                request.full_url,
                429,
                "Too Many Requests",
                {},
                io.BytesIO(b'{"message":"private quota details"}'),
            )

        client = diagnostic.GeminiClient("secret-key", opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_full_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                600,
                confirm=lambda _label: True,
                say=lambda _message: None,
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["response_status"], 429)
        self.assertEqual(report["error_category"], "quota_exhausted")
        self.assertNotIn("private quota details", json.dumps(report))
        self.assertNotIn("secret-key", json.dumps(report))

    def test_story_bible_validator_enforces_reveal_order_and_fact_references(self):
        story = valid_story_bible()
        self.assertIs(
            diagnostic._validate_story_bible(
                story, story["theme"], story["difficulty"]
            ),
            story,
        )

        story = valid_story_bible()
        story["knowledge_ledger"][0]["players_know_at_start"].append(
            "fact_discovery_2"
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_story_bible(
                story, story["theme"], story["difficulty"]
            )
        self.assertEqual(raised.exception.category, "inconsistent_knowledge_ledger")

        story = valid_story_bible()
        story["discovery_sequence"][0]["discovery_fact_ids"] = [
            "fact_investigation_1"
        ]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_story_bible(
                story, story["theme"], story["difficulty"]
            )
        self.assertEqual(
            raised.exception.category, "invalid_discovery_fact_references"
        )

        story = valid_story_bible()
        story["story_facts"] = story["story_facts"][1:]
        story["story_facts"].append({
            "fact_id": "fact_extra_investigation",
            "statement": "A new detail appears during the investigation.",
            "first_revealed_stage": 1,
            "first_revealed_moment": "investigation",
        })
        for entry in story["knowledge_ledger"]:
            entry["players_know_at_start"] = [
                fact_id
                for fact_id in entry["players_know_at_start"]
                if fact_id != "fact_initial"
            ]
            entry["character_knowledge_at_start"][0]["known_fact_ids"] = [
                fact_id
                for fact_id in entry["character_knowledge_at_start"][0]["known_fact_ids"]
                if fact_id != "fact_initial"
            ]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_story_bible(
                story, story["theme"], story["difficulty"]
            )
        self.assertEqual(raised.exception.category, "missing_initial_story_fact")

    def test_story_bible_local_validation_keeps_fact_limits_without_api_array_bounds(self):
        for fact_count in (10, 51):
            with self.subTest(fact_count=fact_count):
                story = valid_story_bible()
                if fact_count < len(story["story_facts"]):
                    story["story_facts"] = story["story_facts"][:fact_count]
                else:
                    story["story_facts"].extend(
                        {
                            "fact_id": f"fact_extra_{index:02d}",
                            "statement": f"Additional catalog fact {index}.",
                            "first_revealed_stage": 0,
                            "first_revealed_moment": "before_case",
                        }
                        for index in range(
                            len(story["story_facts"]), fact_count
                        )
                    )
                with self.assertRaises(
                    diagnostic.MysteryStructureError
                ) as raised:
                    diagnostic._validate_story_bible(
                        story, story["theme"], story["difficulty"]
                    )
                self.assertEqual(raised.exception.category, "invalid_story_facts")

        schema = json.loads(
            diagnostic.STORY_BIBLE_SCHEMA.read_text(encoding="utf-8")
        )
        array_bounds = []

        def collect_array_bounds(node):
            if isinstance(node, dict):
                array_bounds.extend(
                    key for key in ("minItems", "maxItems") if key in node
                )
                for child in node.values():
                    collect_array_bounds(child)
            elif isinstance(node, list):
                for child in node:
                    collect_array_bounds(child)

        collect_array_bounds(schema)
        self.assertEqual(array_bounds, [])

    def test_story_bible_validator_rejects_locally_invalid_array_lengths(self):
        cases = (
            (
                "no_characters",
                lambda story: story.__setitem__("characters", []),
                "invalid_story_characters",
            ),
            (
                "too_many_characters",
                lambda story: story["characters"].extend(
                    {
                        "name": f"Witness {index}",
                        "role": "Witness",
                        "motivation": "Protect the manor.",
                        "personality": "Careful.",
                        "speech_style": "Measured.",
                        "what_they_know": "The clocks stopped.",
                    }
                    for index in range(6)
                ),
                "invalid_story_characters",
            ),
            (
                "too_few_discoveries",
                lambda story: story["discovery_sequence"].pop(),
                "story_discovery_count",
            ),
            (
                "too_many_discoveries",
                lambda story: story["discovery_sequence"].append(
                    json.loads(json.dumps(story["discovery_sequence"][-1]))
                ),
                "story_discovery_count",
            ),
            (
                "too_few_failure_endings",
                lambda story: story["possible_outcomes"]["failure_endings"].pop(),
                "invalid_story_endings",
            ),
            (
                "too_few_story_facts",
                lambda story: story["story_facts"].pop(),
                "invalid_story_facts",
            ),
            (
                "too_many_story_facts",
                lambda story: story["story_facts"].extend(
                    {
                        "fact_id": f"fact_extra_{index:02d}",
                        "statement": f"Additional catalog fact {index}.",
                        "first_revealed_stage": 0,
                        "first_revealed_moment": "before_case",
                    }
                    for index in range(40)
                ),
                "invalid_story_facts",
            ),
            (
                "too_few_ledger_entries",
                lambda story: story["knowledge_ledger"].pop(),
                "invalid_knowledge_ledger",
            ),
            (
                "too_many_ledger_entries",
                lambda story: story["knowledge_ledger"].append(
                    json.loads(json.dumps(story["knowledge_ledger"][-1]))
                ),
                "invalid_knowledge_ledger",
            ),
            (
                "empty_player_knowledge",
                lambda story: story["knowledge_ledger"][0].__setitem__(
                    "players_know_at_start", []
                ),
                "inconsistent_knowledge_ledger",
            ),
            (
                "empty_investigation_facts",
                lambda story: story["knowledge_ledger"][0].__setitem__(
                    "facts_available_during_investigation", []
                ),
                "inconsistent_knowledge_ledger",
            ),
            (
                "empty_after_answer_facts",
                lambda story: story["knowledge_ledger"][0].__setitem__(
                    "facts_revealed_only_after_correct_answer", []
                ),
                "inconsistent_knowledge_ledger",
            ),
            (
                "missing_character_knowledge",
                lambda story: story["knowledge_ledger"][0].__setitem__(
                    "character_knowledge_at_start", []
                ),
                "invalid_character_knowledge_ledger",
            ),
            (
                "missing_discovery_fact_reference",
                lambda story: story["discovery_sequence"][0].__setitem__(
                    "discovery_fact_ids", []
                ),
                "invalid_discovery_fact_references",
            ),
        )
        for name, mutate, expected_category in cases:
            with self.subTest(case=name):
                story = valid_story_bible()
                mutate(story)
                with self.assertRaises(
                    diagnostic.MysteryStructureError
                ) as raised:
                    diagnostic._validate_story_bible(
                        story, story["theme"], story["difficulty"]
                    )
                self.assertEqual(raised.exception.category, expected_category)

    def test_long_windows_install_uses_short_temp_output_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            long_script_directory = root / ("DownloadedBranchDirectory" * 8)
            temp_directory = root / "Temp"
            output_directory = diagnostic._default_output_directory(
                long_script_directory,
                temp_directory,
                windows=True,
            )
            short_script_directory = root / "BooMyers"
            short_output_directory = diagnostic._default_output_directory(
                short_script_directory,
                temp_directory,
                windows=True,
            )

        self.assertEqual(
            output_directory, temp_directory / "BooMyersDiagnostic"
        )
        self.assertLess(
            len(str(output_directory / diagnostic.WINDOWS_OUTPUT_PATH_SAMPLE)),
            diagnostic.WINDOWS_SAFE_OUTPUT_PATH_LIMIT,
        )
        self.assertEqual(
            short_output_directory,
            short_script_directory / "diagnostic_output",
        )

    def test_story_schema_inspection_reports_known_keywords_and_detects_bad_shapes(self):
        story_schema = json.loads(
            diagnostic.STORY_BIBLE_SCHEMA.read_text(encoding="utf-8")
        )
        inspection = diagnostic._inspect_gemini_json_schema(story_schema)
        self.assertTrue(inspection["valid"])
        self.assertEqual(inspection["unsupported_keywords"], [])
        self.assertTrue({
            "additionalProperties", "enum", "items", "properties", "required",
            "type",
        } <= set(inspection["used_keywords"]))
        self.assertEqual(inspection["schema_nodes"], 64)
        self.assertEqual(inspection["maximum_depth"], 7)
        self.assertEqual(inspection["array_constraint_count"], 0)
        self.assertEqual(inspection["max_items_values"], [])
        self.assertEqual(len(story_schema["properties"]), 19)
        self.assertEqual(inspection["enum_count"], 6)
        self.assertEqual(inspection["enum_value_count"], 25)
        self.assertGreater(inspection["object_property_count"], 1)
        self.assertGreater(inspection["required_property_count"], 1)
        self.assertEqual(
            inspection["required_property_count"],
            inspection["object_property_count"],
        )
        canonical_schema = json.dumps(
            story_schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        self.assertEqual(len(canonical_schema), 3728)

        malformed = diagnostic._inspect_gemini_json_schema({
            "type": "object",
            "properties": {"value": "not-a-schema-object"},
            "required": ["value"],
        })
        self.assertFalse(malformed["valid"])

        unsupported = diagnostic._inspect_gemini_json_schema({
            "type": "object",
            "properties": {},
            "required": [],
            "pattern": "private unsupported value",
        })
        self.assertTrue(unsupported["valid"])
        self.assertEqual(unsupported["unsupported_keywords"], ["pattern"])

        mismatched_enum = diagnostic._inspect_gemini_json_schema({
            "type": "object",
            "properties": {
                "value": {"type": "integer", "enum": ["1"]},
            },
            "required": ["value"],
        })
        self.assertFalse(mismatched_enum["valid"])

    def test_array_constraint_isolation_uses_a_copy_and_preserves_local_limits(self):
        story_schema = json.loads(
            diagnostic.STORY_BIBLE_SCHEMA.read_text(encoding="utf-8")
        )
        original = json.loads(json.dumps(story_schema))
        unconstrained_schema = diagnostic._without_array_constraints(story_schema)
        inspection = diagnostic._inspect_gemini_json_schema(unconstrained_schema)

        self.assertEqual(story_schema, original)
        self.assertTrue(inspection["valid"])
        self.assertEqual(inspection["unsupported_keywords"], [])
        self.assertEqual(inspection["array_constraint_count"], 0)
        self.assertEqual(inspection["schema_nodes"], 64)
        self.assertEqual(inspection["maximum_depth"], 7)

        story = valid_story_bible()
        story["story_facts"].extend(
            {
                "fact_id": f"fact_isolation_extra_{index:02d}",
                "statement": f"Additional fact {index}.",
                "first_revealed_stage": 0,
                "first_revealed_moment": "before_case",
            }
            for index in range(40)
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_story_bible(
                story, story["theme"], story["difficulty"]
            )
        self.assertEqual(raised.exception.category, "invalid_story_facts")

    def test_array_constraint_isolation_makes_one_confirmed_mock_request(self):
        secret_key = "array-isolation-secret"
        private_theme = "Private Array Constraint Theme"
        requests = []
        confirmations = []

        def opener(request, timeout):
            requests.append((request, timeout, json.loads(request.data)))
            return FakeResponse({
                "candidates": [{
                    "content": {"parts": [{"text": '{"ok":"ready"}'}]}
                }],
                "usageMetadata": {"totalTokenCount": 13},
            })

        client = diagnostic.GeminiClient(
            secret_key,
            opener=opener,
            clock=lambda: 0.0,
            sleeper=lambda _seconds: None,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_request_isolation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                300,
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                theme=private_theme,
                difficulty=4,
                without_array_constraints_only=True,
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

        self.assertEqual(report["status"], "success")
        self.assertEqual(report["pipeline"], "story_architect_array_constraint_isolation")
        self.assertEqual(report["max_requests"], 1)
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(len(confirmations), 1)
        self.assertIn("one", confirmations[0])
        self.assertEqual(len(requests), 1)
        request, timeout, payload = requests[0]
        self.assertEqual(timeout, 300)
        self.assertEqual(
            request.full_url,
            diagnostic.API_URL.format(
                model=diagnostic.FLASH_LITE_35_STORY_MODEL
            ),
        )
        self.assertEqual(request.get_header("X-goog-api-key"), secret_key)
        self.assertEqual(
            payload["generationConfig"]["thinkingConfig"],
            {"thinkingLevel": "high"},
        )
        self.assertEqual(
            payload["generationConfig"]["responseMimeType"],
            "application/json",
        )
        original_schema = json.loads(
            diagnostic.STORY_BIBLE_SCHEMA.read_text(encoding="utf-8")
        )
        self.assertEqual(
            payload["generationConfig"]["responseJsonSchema"],
            diagnostic._without_array_constraints(original_schema),
        )
        self.assertEqual(
            report["schema_inspection"]["story_bible"]["array_constraint_count"],
            0,
        )
        self.assertEqual(
            report["schema_inspection"][
                "without_array_constraints_probe_schema"
            ]["array_constraint_count"],
            0,
        )
        self.assertEqual(
            report["schema_inspection"]["array_constraint_keywords_removed"],
            0,
        )
        self.assertEqual(
            report["schema_inspection"]["schema_sha256"],
            report["schema_inspection"][
                "without_array_constraints_schema_sha256"
            ],
        )
        report_text = json.dumps(saved_report)
        for sensitive_value in (
            secret_key,
            private_theme,
            "PRIVATE_MODEL_OUTPUT",
            "You are Stage A, the Story Architect",
        ):
            self.assertNotIn(sensitive_value, report_text)

    def test_google_error_metadata_is_allowlisted_and_field_path_is_sanitised(self):
        schema = json.loads(
            diagnostic.STORY_BIBLE_SCHEMA.read_text(encoding="utf-8")
        )
        field_path = (
            "generation_config.response_json_schema.properties."
            "story_facts.items.properties.fact_id.type"
        )
        body = json.dumps({
            "error": {
                "status": "INVALID_ARGUMENT",
                "message": f"Rejected at '{field_path}'. Private prompt content.",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                        "reason": "SCHEMA_TOO_COMPLEX",
                        "domain": "private.example",
                        "metadata": {"secret": "must not be copied"},
                    },
                    {
                        "@type": "type.googleapis.com/google.rpc.BadRequest",
                        "fieldViolations": [{
                            "field": field_path,
                            "description": "private response details",
                        }],
                    },
                ],
            }
        }).encode("utf-8")

        metadata = diagnostic._safe_google_error_metadata(
            body, diagnostic._schema_property_names(schema)
        )
        self.assertEqual(metadata["provider_status"], "INVALID_ARGUMENT")
        self.assertEqual(metadata["provider_reason"], "SCHEMA_TOO_COMPLEX")
        self.assertEqual(metadata["schema_field_locations"], [
            "generation_config.response_json_schema.properties.story_facts.items.properties.fact_id.type"
        ])
        self.assertNotIn("message", metadata)
        self.assertNotIn("description", metadata)

        unknown_field = diagnostic._safe_google_error_metadata(
            json.dumps({
                "error": {
                    "status": "INVALID_ARGUMENT",
                    "details": [{
                        "@type": "type.googleapis.com/google.rpc.BadRequest",
                        "fieldViolations": [{
                            "field": (
                                "generation_config.response_json_schema.properties."
                                "private_prompt_text"
                            ),
                            "description": "must not escape",
                        }],
                    }],
                }
            }).encode("utf-8"),
            diagnostic._schema_property_names(schema),
        )
        self.assertNotIn("schema_field_locations", unknown_field)

    def test_story_discovery_ids_are_canonical_when_already_valid(self):
        story = valid_story_bible()

        normalized, normalizations = diagnostic._normalize_story_discovery_ids(
            story
        )

        self.assertEqual(normalized, story)
        self.assertEqual(normalizations, [])

    def test_story_discovery_aliases_normalize_without_changing_content(self):
        story = valid_story_bible()
        original = json.loads(json.dumps(story))
        aliases = [
            "disc_secret_access",
            "disc_reindeer_override",
            "disc_vent_bypass",
            "disc_guard_bypass",
            "disc_final_liberation",
        ]
        for discovery, alias in zip(story["discovery_sequence"], aliases):
            discovery["discovery_id"] = alias

        normalized, normalizations = diagnostic._normalize_story_discovery_ids(
            story
        )

        self.assertEqual(
            [
                discovery["discovery_id"]
                for discovery in normalized["discovery_sequence"]
            ],
            [f"discovery_{stage}" for stage in range(1, 6)],
        )
        self.assertEqual(
            [
                (item["stage"], item["source_id"], item["canonical_id"])
                for item in normalizations
            ],
            [
                (stage, alias, f"discovery_{stage}")
                for stage, alias in enumerate(aliases, start=1)
            ],
        )
        self.assertEqual(story["discovery_sequence"][0]["discovery_id"], aliases[0])
        for index, discovery in enumerate(normalized["discovery_sequence"]):
            self.assertEqual(
                {
                    key: value
                    for key, value in discovery.items()
                    if key != "discovery_id"
                },
                {
                    key: value
                    for key, value in original["discovery_sequence"][index].items()
                    if key != "discovery_id"
                },
            )
        self.assertEqual(
            {
                key: value
                for key, value in normalized.items()
                if key != "discovery_sequence"
            },
            {
                key: value
                for key, value in original.items()
                if key != "discovery_sequence"
            },
        )

    def test_story_discovery_normalization_rejects_ambiguous_or_conflicting_ids(self):
        duplicate = valid_story_bible()
        duplicate["discovery_sequence"][0]["discovery_id"] = "same-label"
        duplicate["discovery_sequence"][1]["discovery_id"] = "SAME-LABEL"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._normalize_story_discovery_ids(duplicate)
        self.assertEqual(raised.exception.category, "invalid_story_discovery")
        self.assertEqual(
            raised.exception.validation_details["reason"],
            "identifier_is_ambiguous",
        )

        conflicting = valid_story_bible()
        conflicting["discovery_sequence"][0]["discovery_id"] = "discovery_2"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._normalize_story_discovery_ids(conflicting)
        self.assertEqual(raised.exception.category, "invalid_story_discovery")
        self.assertEqual(
            raised.exception.validation_details["reason"],
            "identifier_conflicts_with_stage",
        )

    def test_story_discovery_normalization_rejects_missing_ids_and_invalid_stages(self):
        missing = valid_story_bible()
        del missing["discovery_sequence"][0]["discovery_id"]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._normalize_story_discovery_ids(missing)
        self.assertEqual(raised.exception.category, "invalid_story_discovery")
        self.assertEqual(
            raised.exception.validation_details["reason"],
            "must_be_a_nonempty_unpadded_identifier",
        )

        invalid_stage = valid_story_bible()
        invalid_stage["discovery_sequence"][1]["stage"] = 3
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._normalize_story_discovery_ids(invalid_stage)
        self.assertEqual(raised.exception.category, "invalid_story_discovery")
        self.assertEqual(
            raised.exception.validation_details["reason"],
            "must_match_discovery_order",
        )

    def test_story_discovery_normalization_does_not_rewrite_fact_references(self):
        story = valid_story_bible()
        for index, discovery in enumerate(story["discovery_sequence"], start=1):
            discovery["discovery_id"] = f"descriptive_stage_{index}"
        story["discovery_sequence"][0]["discovery_fact_ids"] = [
            "fact_discovery_2"
        ]

        normalized, _normalizations = diagnostic._normalize_story_discovery_ids(
            story
        )

        self.assertEqual(
            normalized["discovery_sequence"][0]["discovery_fact_ids"],
            ["fact_discovery_2"],
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_story_bible(
                normalized, story["theme"], story["difficulty"]
            )
        self.assertEqual(
            raised.exception.category, "invalid_discovery_fact_references"
        )

    def test_story_foundation_payloads_use_versioned_structured_json_schemas(self):
        story = valid_story_bible()
        architect_payload = diagnostic._foundation_payload_for_stage(
            "story_architect", story["theme"], story["difficulty"]
        )
        architect_prompt = architect_payload["contents"][0]["parts"][0]["text"]
        self.assertEqual(
            architect_payload["generationConfig"]["responseJsonSchema"],
            json.loads(diagnostic.STORY_BIBLE_SCHEMA.read_text(encoding="utf-8")),
        )
        self.assertIn("knowledge_ledger", architect_prompt)
        self.assertIn("after_correct_answer", architect_prompt)
        self.assertIn("Do not put puzzle clues", architect_prompt)
        self.assertIn("11 to 50 significant story facts", architect_prompt)
        self.assertIn("1 to 6 supporting characters", architect_prompt)
        self.assertIn("exactly five ordered discoveries", architect_prompt)
        self.assertIn(
            "the diagnostic replaces it with discovery_1 through",
            architect_prompt,
        )
        self.assertIn("whimsical story with a simple motivation", architect_prompt)
        self.assertIn(
            "not how dark or elaborate the plot must be", architect_prompt
        )
        self.assertRegex(
            architect_prompt, r"at\s+least three distinct failure endings"
        )
        self.assertIn("Each stage must have at least one investigation fact", architect_prompt)
        story_schema = architect_payload["generationConfig"]["responseJsonSchema"]
        array_bounds = []

        def collect_array_bounds(node):
            if isinstance(node, dict):
                array_bounds.extend(
                    key for key in ("minItems", "maxItems") if key in node
                )
                for child in node.values():
                    collect_array_bounds(child)
            elif isinstance(node, list):
                for child in node:
                    collect_array_bounds(child)

        collect_array_bounds(story_schema)
        self.assertEqual(array_bounds, [])
        self.assertIn("first_revealed_moment", story_schema["properties"]["story_facts"]["items"]["properties"])
        baseline_generation_config = diagnostic._mystery_payload(
            story["theme"], story["difficulty"]
        )["generationConfig"]
        self.assertEqual(
            architect_payload["generationConfig"]["responseMimeType"],
            baseline_generation_config["responseMimeType"],
        )
        self.assertEqual(
            architect_payload["generationConfig"]["thinkingConfig"],
            baseline_generation_config["thinkingConfig"],
        )
        self.assertEqual(
            set(architect_payload["generationConfig"]),
            set(baseline_generation_config) | {"responseJsonSchema"},
        )

        editor_payload = diagnostic._foundation_payload_for_stage(
            "story_editor", story["theme"], story["difficulty"], story
        )
        editor_prompt = editor_payload["contents"][0]["parts"][0]["text"]
        self.assertEqual(
            editor_payload["generationConfig"]["responseJsonSchema"],
            json.loads(
                diagnostic.STORY_EDITOR_REVIEW_SCHEMA.read_text(encoding="utf-8")
            ),
        )
        self.assertIn("do not rewrite it", editor_prompt)
        self.assertIn("JSON Pointer paths", editor_prompt)
        self.assertIn(
            "do not report simplicity or lack of",
            editor_prompt,
        )
        self.assertIn("spoken telephone-gameplay", editor_prompt)
        self.assertIn(
            json.dumps(story, ensure_ascii=False, sort_keys=True),
            editor_prompt,
        )

        for schema_path in (
            diagnostic.STORY_BIBLE_SCHEMA,
            diagnostic.STORY_EDITOR_REVIEW_SCHEMA,
            diagnostic.ARTIFACT_ENVELOPE_SCHEMA,
            diagnostic.ARTIFACT_MANIFEST_SCHEMA,
        ):
            with self.subTest(schema=schema_path.name):
                schema = json.loads(schema_path.read_text(encoding="utf-8"))
                self.assertEqual(schema["type"], "object")

    def test_story_editor_review_requires_concrete_paths_and_cannot_rewrite(self):
        story = valid_story_bible()
        review = {
            "schema_version": 1,
            "issues": [{
                "issue_id": "issue_stage_two_causality",
                "category": "causal_progression",
                "severity": "major",
                "source_paths": [
                    "/discovery_sequence/1/discovery",
                    "/discovery_sequence/1/meaningful_consequence",
                ],
                "related_fact_ids": ["fact_discovery_2"],
                "observation": (
                    "The stage-two discovery does not follow from the preceding event."
                ),
                "impact": (
                    "The next action appears without a story cause."
                ),
            }],
        }
        self.assertIs(
            diagnostic._validate_story_editor_review(review, story), review
        )

        invalid = json.loads(json.dumps(review))
        invalid["issues"][0]["source_paths"] = ["/missing/path"]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_story_editor_review(invalid, story)
        self.assertEqual(
            raised.exception.category, "invalid_story_editor_source_path"
        )

        invalid = json.loads(json.dumps(review))
        invalid["issues"][0]["replacement_text"] = "Silently replace this fact."
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_story_editor_review(invalid, story)
        self.assertEqual(raised.exception.category, "invalid_story_editor_issue")

        no_issues = {"schema_version": 1, "issues": []}
        self.assertIs(
            diagnostic._validate_story_editor_review(no_issues, story), no_issues
        )

    def test_story_foundation_pipeline_confirms_saves_and_reports_without_approval(self):
        secret = "foundation-runtime-key"
        story = valid_story_bible()
        review = {
            "schema_version": 1,
            "issues": [{
                "issue_id": "issue_stage_two_causality",
                "category": "causal_progression",
                "severity": "major",
                "source_paths": [
                    "/discovery_sequence/1/meaningful_consequence"
                ],
                "related_fact_ids": ["fact_discovery_2"],
                "observation": "The stage-two consequence lacks a stated cause.",
                "impact": "The next development may feel unearned.",
            }],
        }
        generated = [story, review]
        requests = []
        confirmations = []

        def opener(request, timeout):
            payload = json.loads(request.data.decode("utf-8"))
            requests.append((request, timeout, payload))
            return FakeResponse(full_mystery_response(generated[len(requests) - 1]))

        fake_clock = FakeClock()
        client = diagnostic.GeminiClient(
            secret,
            opener=opener,
            clock=fake_clock.clock,
            sleeper=fake_clock.sleep,
        )
        timeouts = {"story_architect": 123, "story_editor": 234}
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_foundation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                timeouts,
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                theme=story["theme"],
                difficulty=story["difficulty"],
            )
            manifest = json.loads(
                (Path(directory) / report["artifact_manifest_file"]).read_text(
                    encoding="utf-8"
                )
            )
            story_envelope = json.loads(
                (Path(directory) / report["story_bible_file"]).read_text(
                    encoding="utf-8"
                )
            )
            review_envelope = json.loads(
                (Path(directory) / report["story_editor_review_file"]).read_text(
                    encoding="utf-8"
                )
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )
            self.assertFalse(any(".tmp." in path.name for path in Path(directory).iterdir()))
            self.assertEqual(len(list(Path(directory).iterdir())), 5)

        self.assertEqual(report["status"], "requires_owner_review")
        self.assertEqual(report["requests_made"], 2)
        self.assertEqual(report["owner_approval"], "pending")
        self.assertEqual(report["editor_review"], "issues_reported_requires_owner_decision")
        self.assertEqual(report["editor_issue_count"], 1)
        self.assertEqual(report["editor_severity_counts"], {"major": 1})
        self.assertEqual(len(requests), 2)
        self.assertEqual(len(confirmations), 2)
        self.assertIn("Story Architect", confirmations[0])
        self.assertIn("Independent Story Editor", confirmations[1])
        self.assertIn("no story rewrites", confirmations[1])
        self.assertEqual(
            fake_clock.sleeps,
            [diagnostic.MIN_GENERATION_INTERVAL_SECONDS],
        )
        self.assertEqual(story_envelope["artifact_type"], "story_bible")
        self.assertEqual(story_envelope["artifact_schema_version"], 1)
        self.assertEqual(story_envelope["payload"], story)
        self.assertEqual(
            review_envelope["dependency_hashes"]["story_bible"],
            manifest["artifacts"]["story_bible"]["sha256"],
        )
        self.assertEqual(
            manifest["approvals"]["story_bible"]["status"],
            "pending_owner_review",
        )
        self.assertEqual(
            manifest["artifacts"]["story_editor_review"]["status"],
            "review_complete_pending_owner_decision",
        )
        self.assertEqual(manifest["status"], "awaiting_owner_story_review")
        self.assertNotIn(secret, json.dumps(manifest))
        self.assertNotIn(secret, json.dumps(saved_report))
        self.assertNotIn(story["case_title"], json.dumps(saved_report))
        for index, (request, timeout, payload) in enumerate(requests):
            stage_id = ("story_architect", "story_editor")[index]
            schema_path = (
                diagnostic.STORY_BIBLE_SCHEMA
                if index == 0
                else diagnostic.STORY_EDITOR_REVIEW_SCHEMA
            )
            self.assertEqual(timeout, timeouts[stage_id])
            self.assertEqual(
                payload["generationConfig"]["responseMimeType"],
                "application/json",
            )
            self.assertEqual(
                payload["generationConfig"]["thinkingConfig"],
                {"thinkingLevel": "high"},
            )
            self.assertEqual(
                payload["generationConfig"]["responseJsonSchema"],
                json.loads(schema_path.read_text(encoding="utf-8")),
            )
            self.assertNotIn("speechConfig", payload["generationConfig"])
            self.assertEqual(request.get_header("X-goog-api-key"), secret)
        self.assertNotIn(secret, requests[1][2]["contents"][0]["parts"][0]["text"])

    def test_story_foundation_normalizes_ids_before_editor_and_preserves_source(self):
        architect_story = valid_story_bible()
        aliases = [
            "disc_secret_access",
            "disc_reindeer_override",
            "disc_vent_bypass",
            "disc_guard_bypass",
            "disc_final_liberation",
        ]
        for discovery, alias in zip(
            architect_story["discovery_sequence"], aliases
        ):
            discovery["discovery_id"] = alias
        raw_architect_response = json.dumps(architect_story)
        review = {"schema_version": 1, "issues": []}
        responses = [
            full_mystery_response(architect_story),
            full_mystery_response(review),
        ]
        requests = []

        def opener(request, timeout):
            payload = json.loads(request.data.decode("utf-8"))
            requests.append((request, timeout, payload))
            return FakeResponse(responses[len(requests) - 1])

        fake_clock = FakeClock()
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=fake_clock.clock,
            sleeper=fake_clock.sleep,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_foundation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_FOUNDATION_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
                theme=architect_story["theme"],
                difficulty=architect_story["difficulty"],
            )
            story_envelope = json.loads(
                (Path(directory) / report["story_bible_file"]).read_text(
                    encoding="utf-8"
                )
            )
            normalization = json.loads(
                (
                    Path(directory)
                    / report["stages"][0]["normalization_file"]
                ).read_text(encoding="utf-8")
            )
            original_response = (
                Path(directory) / report["stages"][0]["original_response_file"]
            ).read_text(encoding="utf-8")
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(report["status"], "requires_owner_review")
        self.assertEqual(report["requests_made"], 2)
        self.assertEqual(report["stages"][0]["status"], "success")
        self.assertEqual(
            report["stages"][0]["discovery_id_normalization_count"], 5
        )
        self.assertEqual(len(requests), 2)
        self.assertEqual(
            [
                discovery["discovery_id"]
                for discovery in story_envelope["payload"]["discovery_sequence"]
            ],
            [f"discovery_{stage}" for stage in range(1, 6)],
        )
        self.assertEqual(original_response, raw_architect_response)
        self.assertEqual(
            normalization["normalizations"][0],
            {
                "stage": 1,
                "source_id": aliases[0],
                "canonical_id": "discovery_1",
            },
        )
        editor_prompt = requests[1][2]["contents"][0]["parts"][0]["text"]
        self.assertIn('"discovery_id": "discovery_1"', editor_prompt)
        self.assertNotIn(aliases[0], editor_prompt)
        self.assertNotIn(aliases[0], json.dumps(saved_report))
        self.assertNotIn(architect_story["case_title"], json.dumps(saved_report))

    def test_story_foundation_http_400_report_excludes_request_and_response_secrets(self):
        secret_key = "private-foundation-api-key"
        private_prompt_text = "PRIVATE_ARCHITECT_PROMPT_DETAIL"
        private_response_text = "PRIVATE_GOOGLE_ERROR_DETAIL"
        error_body = json.dumps({
            "error": {
                "code": 400,
                "message": (
                    f"Schema complexity: {private_response_text}; "
                    f"request context {private_prompt_text}; key {secret_key}"
                ),
            }
        }).encode("utf-8")
        requests = []

        def opener(request, timeout):
            requests.append((request, timeout))
            raise urllib.error.HTTPError(
                request.full_url,
                400,
                "Bad Request",
                {},
                io.BytesIO(error_body),
            )

        client = diagnostic.GeminiClient(secret_key, opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_foundation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_FOUNDATION_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
                theme="Save Santa and the Mischief Cats",
                difficulty=3,
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(report["status"], "failure")
        self.assertEqual(report["failed_stage"], "story_architect")
        self.assertEqual(report["error_category"], "http_error")
        self.assertEqual(report["structural_validation"], "not_run")
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["stages"][0]["response_status"], 400)
        self.assertEqual(report["stages"][0]["token_usage"], None)
        self.assertEqual(len(requests), 1)

        request, timeout = requests[0]
        self.assertEqual(timeout, 600)
        self.assertEqual(
            request.full_url,
            diagnostic.API_URL.format(
                model=diagnostic.FLASH_LITE_35_STORY_MODEL
            ),
        )
        self.assertEqual(request.get_header("X-goog-api-key"), secret_key)
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(
            payload["generationConfig"]["responseMimeType"],
            "application/json",
        )
        self.assertEqual(
            payload["generationConfig"]["thinkingConfig"],
            {"thinkingLevel": "high"},
        )
        self.assertIn(
            "responseJsonSchema", payload["generationConfig"]
        )
        report_text = json.dumps(saved_report)
        for sensitive_value in (
            secret_key,
            private_prompt_text,
            private_response_text,
            error_body.decode("utf-8"),
        ):
            self.assertNotIn(sensitive_value, report_text)

    def test_request_isolation_runs_four_individually_confirmed_component_probes(self):
        secret_key = "isolation-test-key"
        private_theme = "Private Isolation Theme"
        requests = []
        confirmations = []

        def opener(request, timeout):
            payload = json.loads(request.data.decode("utf-8"))
            requests.append((request, timeout, payload))
            has_story_schema = (
                "responseJsonSchema" in payload["generationConfig"]
                and "story_facts" in payload["generationConfig"][
                    "responseJsonSchema"
                ].get("properties", {})
            )
            text = (
                '{"case":"PRIVATE_MODEL_OUTPUT"}'
                if has_story_schema
                else '{"ok":"ready","extra":"allowed"}'
            )
            return FakeResponse({
                "candidates": [{
                    "content": {"parts": [{"text": text}]}
                }],
                "usageMetadata": {"totalTokenCount": 17},
            })

        clock = FakeClock()
        client = diagnostic.GeminiClient(
            secret_key,
            opener=opener,
            clock=clock.clock,
            sleeper=clock.sleep,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_request_isolation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                321,
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                theme=private_theme,
                difficulty=4,
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

        self.assertEqual(report["status"], "success")
        self.assertEqual(report["max_requests"], 4)
        self.assertEqual(report["requests_made"], 4)
        self.assertEqual(len(confirmations), 4)
        self.assertEqual(len(requests), 4)
        self.assertEqual(
            [record["probe"] for record in report["probes"]],
            [probe[0] for probe in diagnostic.STORY_REQUEST_ISOLATION_PROBES],
        )
        self.assertTrue(all(record["status"] == "success" for record in report["probes"]))
        self.assertEqual(
            clock.sleeps,
            [diagnostic.MIN_GENERATION_INTERVAL_SECONDS] * 3,
        )

        first_request_body = requests[0][2]
        self.assertEqual(
            set(first_request_body["generationConfig"]),
            {"responseMimeType", "thinkingConfig"},
        )
        self.assertEqual(
            first_request_body["generationConfig"]["thinkingConfig"],
            {"thinkingLevel": "high"},
        )
        self.assertEqual(
            first_request_body["generationConfig"]["responseMimeType"],
            "application/json",
        )
        minimal_schema_body = requests[1][2]
        self.assertEqual(
            minimal_schema_body["generationConfig"]["responseJsonSchema"],
            diagnostic.MINIMAL_ISOLATION_SCHEMA,
        )
        story_schema = json.loads(
            diagnostic.STORY_BIBLE_SCHEMA.read_text(encoding="utf-8")
        )
        self.assertEqual(
            requests[2][2]["generationConfig"]["responseJsonSchema"],
            story_schema,
        )
        self.assertEqual(
            requests[3][2],
            diagnostic._foundation_payload_for_stage(
                "story_architect", private_theme, 4
            ),
        )
        for request, timeout, _payload in requests:
            self.assertEqual(
                request.full_url,
                diagnostic.API_URL.format(
                    model=diagnostic.FLASH_LITE_35_STORY_MODEL
                ),
            )
            self.assertEqual(request.get_header("X-goog-api-key"), secret_key)
            self.assertEqual(timeout, 321)

        report_text = json.dumps(saved_report)
        for sensitive_value in (
            secret_key,
            private_theme,
            "PRIVATE_MODEL_OUTPUT",
            "You are Stage A, the Story Architect",
        ):
            self.assertNotIn(sensitive_value, report_text)
        self.assertFalse(saved_report["privacy"]["request_bodies_saved"])
        self.assertFalse(saved_report["privacy"]["response_bodies_saved"])

    def test_request_isolation_cancellation_enforces_confirmations_and_four_call_cap(self):
        for confirmed_requests in range(diagnostic.ISOLATION_MAX_REQUESTS + 1):
            with (
                self.subTest(confirmed_requests=confirmed_requests),
                tempfile.TemporaryDirectory() as directory,
            ):
                calls = []

                def opener(request, timeout):
                    calls.append(request)
                    return FakeResponse({
                        "candidates": [{
                            "content": {
                                "parts": [{"text": '{"ok":"ready"}'}]
                            }
                        }]
                    })

                client = diagnostic.GeminiClient(
                    "mock-key",
                    opener=opener,
                    clock=lambda: 0.0,
                    sleeper=lambda _seconds: None,
                )
                confirmations = []
                report = diagnostic.run_story_request_isolation_test(
                    client,
                    directory,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    600,
                    confirm=lambda label: (
                        confirmations.append(label)
                        or len(confirmations) <= confirmed_requests
                    ),
                    say=lambda _message: None,
                )

                self.assertEqual(len(calls), confirmed_requests)
                self.assertEqual(report["requests_made"], confirmed_requests)
                self.assertLessEqual(
                    report["requests_made"], diagnostic.ISOLATION_MAX_REQUESTS
                )
                self.assertEqual(
                    len(confirmations),
                    confirmed_requests
                    if confirmed_requests == diagnostic.ISOLATION_MAX_REQUESTS
                    else confirmed_requests + 1,
                )
                self.assertEqual(
                    report["status"],
                    "success"
                    if confirmed_requests == diagnostic.ISOLATION_MAX_REQUESTS
                    else "cancelled",
                )

    def test_request_isolation_stops_after_http_400_and_saves_only_safe_provider_metadata(self):
        secret_key = "isolation-private-key"
        private_theme = "Private Christmas Profile"
        private_prompt = "PRIVATE_PROMPT_TEXT"
        private_description = "PRIVATE_GOOGLE_ERROR_DESCRIPTION"
        field_path = (
            "generation_config.response_json_schema.properties."
            "story_facts.items.properties.fact_id.type"
        )
        error_body = json.dumps({
            "error": {
                "code": 400,
                "status": "INVALID_ARGUMENT",
                "message": (
                    f"Rejected at '{field_path}'. {private_prompt} "
                    f"{private_description} {secret_key}"
                ),
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                        "reason": "SCHEMA_TOO_COMPLEX",
                        "metadata": {"secret": "not for report"},
                    },
                    {
                        "@type": "type.googleapis.com/google.rpc.BadRequest",
                        "fieldViolations": [{
                            "field": field_path,
                            "description": private_description,
                        }],
                    },
                ],
            }
        }).encode("utf-8")
        calls = []
        confirmations = []

        def opener(request, timeout):
            calls.append(request)
            if len(calls) < 3:
                return FakeResponse({
                    "candidates": [{
                        "content": {
                            "parts": [{"text": '{"ok":"ready"}'}]
                        }
                    }]
                })
            raise urllib.error.HTTPError(
                request.full_url,
                400,
                "Bad Request",
                {},
                io.BytesIO(error_body),
            )

        client = diagnostic.GeminiClient(
            secret_key,
            opener=opener,
            clock=lambda: 0.0,
            sleeper=lambda _seconds: None,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_request_isolation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                600,
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                theme=private_theme,
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(report["status"], "failure")
        self.assertEqual(report["failed_probe"], "story_schema_high")
        self.assertEqual(report["error_category"], "http_error")
        self.assertEqual(report["requests_made"], 3)
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(confirmations), 3)
        failed_probe = report["probes"][-1]
        self.assertEqual(failed_probe["response_status"], 400)
        self.assertEqual(
            failed_probe["provider_error"],
            {
                "provider_status": "INVALID_ARGUMENT",
                "provider_reason": "SCHEMA_TOO_COMPLEX",
                "schema_field_locations": [field_path],
            },
        )
        report_text = json.dumps(saved_report)
        for sensitive_value in (
            secret_key,
            private_theme,
            private_prompt,
            private_description,
            error_body.decode("utf-8"),
            "metadata",
        ):
            self.assertNotIn(sensitive_value, report_text)

    def test_request_isolation_stops_without_retry_on_auth_quota_billing_or_unexpected_error(self):
        cases = (
            (401, b'{"error":{"message":"API key not valid"}}', "authentication"),
            (402, b'{"error":{"message":"billing account required"}}', "billing"),
            (429, b'{"error":{"message":"quota exceeded"}}', "quota_exhausted"),
            (503, b'{"error":{"message":"temporary failure"}}', "http_error"),
            (None, b"", "other"),
        )
        for status, body, expected_category in cases:
            with (
                self.subTest(status=status),
                tempfile.TemporaryDirectory() as directory,
            ):
                calls = []
                confirmations = []

                def opener(request, timeout):
                    calls.append(request)
                    if status is None:
                        raise RuntimeError("PRIVATE_UNEXPECTED_FAILURE")
                    raise urllib.error.HTTPError(
                        request.full_url,
                        status,
                        "safe mock error",
                        {},
                        io.BytesIO(body),
                    )

                client = diagnostic.GeminiClient("mock-key", opener=opener)
                report = diagnostic.run_story_request_isolation_test(
                    client,
                    directory,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    600,
                    confirm=lambda label: confirmations.append(label) or True,
                    say=lambda _message: None,
                )

                self.assertEqual(report["status"], "failure")
                self.assertEqual(report["error_category"], expected_category)
                self.assertEqual(report["requests_made"], 1)
                self.assertEqual(len(calls), 1)
                self.assertEqual(len(confirmations), 1)
                self.assertNotIn(
                    "PRIVATE_UNEXPECTED_FAILURE",
                    json.dumps(report),
                )

    def test_request_isolation_refuses_malformed_or_unsupported_local_schema(self):
        cases = (
            (
                '{"type":"object","properties":{"bad":"not a schema"},"required":["bad"]}',
                "malformed_local_schema",
            ),
            (
                '{"type":"object","properties":{"bad":{"type":[]}},'
                '"required":["bad"]}',
                "malformed_local_schema",
            ),
            (
                '{"type":"object","properties":{},"required":[],"pattern":"x"}',
                "unsupported_local_schema_keyword",
            ),
            (
                '{"type":"object","properties":{"ok":{"type":"string"}},'
                '"required":["missing"]}',
                "malformed_local_schema",
            ),
            (
                '{"type":"object","properties":{"items":{"type":"array",'
                '"items":{"type":"string"},"minItems":3,"maxItems":2}},'
                '"required":["items"]}',
                "malformed_local_schema",
            ),
        )
        for schema_text, expected_category in cases:
            with (
                self.subTest(expected_category=expected_category),
                tempfile.TemporaryDirectory() as directory,
            ):
                schema_path = Path(directory) / "schema.json"
                schema_path.write_text(schema_text, encoding="utf-8")
                client = diagnostic.GeminiClient(
                    "mock-key",
                    opener=lambda *_args, **_kwargs: self.fail(
                        "invalid local schema must not make an API request"
                    ),
                )
                with patch.object(
                    diagnostic, "STORY_BIBLE_SCHEMA", schema_path
                ):
                    report = diagnostic.run_story_request_isolation_test(
                        client,
                        directory,
                        diagnostic.FLASH_LITE_35_STORY_MODEL,
                        600,
                        confirm=lambda _label: self.fail(
                            "invalid local schema must stop before confirmation"
                        ),
                        say=lambda _message: None,
                    )

                self.assertEqual(report["status"], "failure")
                self.assertEqual(report["error_category"], expected_category)
                self.assertEqual(report["requests_made"], 0)
                self.assertEqual(client.request_count, 0)

    def test_request_isolation_cli_dispatch_and_timeout_validation(self):
        success_report = {
            "status": "success",
            "requests_made": 4,
            "report_file": "safe-report.json",
        }
        with (
            patch.object(diagnostic.getpass, "getpass", return_value="mock-key"),
            patch.object(diagnostic, "GeminiClient") as client_class,
            patch.object(
                diagnostic,
                "run_story_request_isolation_test",
                return_value=success_report,
            ) as isolation_runner,
            patch("builtins.print"),
        ):
            diagnostic.main([
                "--story-request-isolation-35-flash-lite",
                "--theme",
                "A fictional telephone mystery",
                "--difficulty",
                "4",
            ])

        client_class.assert_called_once_with("mock-key")
        self.assertEqual(isolation_runner.call_count, 1)
        self.assertEqual(
            isolation_runner.call_args.args[2:4],
            (diagnostic.FLASH_LITE_35_STORY_MODEL, 600),
        )
        self.assertEqual(
            isolation_runner.call_args.kwargs,
            {"theme": "A fictional telephone mystery", "difficulty": 4},
        )

        with (
            patch.object(diagnostic.getpass, "getpass") as getpass_mock,
            patch("builtins.print"),
        ):
            with self.assertRaises(SystemExit):
                diagnostic.main([
                    "--story-request-isolation-35-flash-lite",
                    "--story-timeout-seconds",
                    "29",
                ])
        getpass_mock.assert_not_called()

    def test_array_constraint_isolation_cli_dispatch_and_timeout_validation(self):
        success_report = {
            "status": "success",
            "requests_made": 1,
            "report_file": "safe-schema-report.json",
        }
        with (
            patch.object(diagnostic.getpass, "getpass", return_value="mock-key"),
            patch.object(diagnostic, "GeminiClient") as client_class,
            patch.object(
                diagnostic,
                "run_story_request_isolation_test",
                return_value=success_report,
            ) as isolation_runner,
            patch("builtins.print"),
        ):
            diagnostic.main([
                "--story-schema-constraint-isolation-35-flash-lite",
                "--theme",
                "A fictional telephone mystery",
                "--difficulty",
                "4",
            ])

        client_class.assert_called_once_with("mock-key")
        isolation_runner.assert_called_once()
        self.assertEqual(
            isolation_runner.call_args.args[2:4],
            (diagnostic.FLASH_LITE_35_STORY_MODEL, 600),
        )
        self.assertEqual(
            isolation_runner.call_args.kwargs,
            {
                "theme": "A fictional telephone mystery",
                "difficulty": 4,
                "without_array_constraints_only": True,
            },
        )

        with (
            patch.object(diagnostic.getpass, "getpass") as getpass_mock,
            patch("builtins.print"),
        ):
            with self.assertRaises(SystemExit):
                diagnostic.main([
                    "--story-schema-constraint-isolation-35-flash-lite",
                    "--story-timeout-seconds",
                    "29",
                ])
        getpass_mock.assert_not_called()

    def test_story_foundation_cancellation_never_requests_unconfirmed_stage(self):
        for confirmed_requests in (0, 1):
            with self.subTest(confirmed_requests=confirmed_requests), tempfile.TemporaryDirectory() as directory:
                story = valid_story_bible()
                calls = []

                def opener(request, timeout):
                    calls.append(request)
                    return FakeResponse(full_mystery_response(story))

                client = diagnostic.GeminiClient(
                    "mock-key",
                    opener=opener,
                    clock=lambda: 0.0,
                    sleeper=lambda _seconds: None,
                )
                confirmations = []
                report = diagnostic.run_story_foundation_test(
                    client,
                    directory,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    diagnostic.DEFAULT_FOUNDATION_TIMEOUTS.copy(),
                    confirm=lambda label: (
                        confirmations.append(label)
                        or len(confirmations) <= confirmed_requests
                    ),
                    say=lambda _message: None,
                    theme=story["theme"],
                    difficulty=story["difficulty"],
                )
                manifest = json.loads(
                    (Path(directory) / report["artifact_manifest_file"]).read_text(
                        encoding="utf-8"
                    )
                )

                self.assertEqual(report["status"], "cancelled")
                self.assertEqual(report["requests_made"], confirmed_requests)
                self.assertEqual(len(calls), confirmed_requests)
                self.assertEqual(len(confirmations), confirmed_requests + 1)
                self.assertEqual(report["owner_approval"], "pending")
                if confirmed_requests == 0:
                    self.assertIsNone(report["story_bible_file"])
                else:
                    self.assertIsNotNone(report["story_bible_file"])
                    self.assertNotIn(
                        "story_editor_review", manifest["artifacts"]
                    )

    def test_story_foundation_structural_failure_stops_and_quarantines_response(self):
        invalid_story = valid_story_bible()
        for index, discovery in enumerate(
            invalid_story["discovery_sequence"], start=1
        ):
            discovery["discovery_id"] = f"descriptive_stage_{index}"
        invalid_story["knowledge_ledger"][0]["players_know_at_start"].append(
            "fact_discovery_2"
        )
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return FakeResponse(full_mystery_response(invalid_story))

        fake_clock = FakeClock()
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=fake_clock.clock,
            sleeper=fake_clock.sleep,
        )
        confirmations = []
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_foundation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_FOUNDATION_TIMEOUTS.copy(),
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                theme=invalid_story["theme"],
                difficulty=invalid_story["difficulty"],
            )
            manifest = json.loads(
                (Path(directory) / report["artifact_manifest_file"]).read_text(
                    encoding="utf-8"
                )
            )
            rejected = Path(directory) / report["stages"][0]["rejected_output_file"]
            self.assertTrue(rejected.is_file())
            normalization = json.loads(
                (
                    Path(directory)
                    / report["stages"][0]["normalization_file"]
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(confirmations), 1)
            self.assertEqual(
                report["stages"][0]["discovery_id_normalization_count"], 5
            )
            self.assertEqual(len(normalization["normalizations"]), 5)
            self.assertNotIn("story_bible", manifest["artifacts"])
            self.assertNotIn("story_editor_review", manifest["artifacts"])
            self.assertNotIn("mock-key", json.dumps(report))
            self.assertNotIn("mock-key", rejected.read_text(encoding="utf-8"))

        self.assertEqual(report["status"], "failure")
        self.assertEqual(report["failed_stage"], "story_architect")
        self.assertEqual(report["structural_validation"], "failed")
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["owner_approval"], "pending")

    def test_story_foundation_rejects_too_few_facts_before_editor_request(self):
        incomplete_story = valid_story_bible()
        incomplete_story["story_facts"] = incomplete_story["story_facts"][:10]
        requests = []
        confirmations = []

        def opener(request, timeout):
            payload = json.loads(request.data.decode("utf-8"))
            requests.append((request, payload))
            return FakeResponse(full_mystery_response(incomplete_story))

        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=lambda: 0.0,
            sleeper=lambda _seconds: None,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_foundation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_FOUNDATION_TIMEOUTS.copy(),
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                theme=incomplete_story["theme"],
                difficulty=incomplete_story["difficulty"],
            )
            manifest = json.loads(
                (Path(directory) / report["artifact_manifest_file"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(report["status"], "failure")
        self.assertEqual(report["failed_stage"], "story_architect")
        self.assertEqual(report["stages"][0]["validation_error"], "invalid_story_facts")
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(confirmations), 1)
        self.assertIsNone(report["story_bible_file"])
        self.assertNotIn("story_bible", manifest["artifacts"])
        self.assertNotIn("story_editor_review", manifest["artifacts"])
        self.assertIn("responseJsonSchema", requests[0][1]["generationConfig"])

    def test_story_foundation_reports_exact_invalid_discovery_and_stops_before_editor(self):
        invalid_story = valid_story_bible()
        invalid_story["discovery_sequence"][0]["discovery_id"] = "duplicate_alias"
        invalid_story["discovery_sequence"][1]["discovery_id"] = "duplicate_alias"
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return FakeResponse(full_mystery_response(invalid_story))

        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=lambda: 0.0,
            sleeper=lambda _seconds: None,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_foundation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_FOUNDATION_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
                theme=invalid_story["theme"],
                difficulty=invalid_story["difficulty"],
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )

        expected_details = {
            "field": "/discovery_sequence/1/discovery_id",
            "stage": 2,
            "reason": "identifier_is_ambiguous",
            "related_stage": 1,
        }
        self.assertEqual(report["status"], "failure")
        self.assertEqual(report["failed_stage"], "story_architect")
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            report["stages"][0]["validation_error"],
            "invalid_story_discovery",
        )
        self.assertEqual(
            report["stages"][0]["validation_details"], expected_details
        )
        self.assertEqual(
            saved_report["stages"][0]["validation_details"],
            expected_details,
        )
        self.assertNotIn("duplicate_alias", json.dumps(saved_report))

    def test_empty_story_editor_report_is_not_promoted_to_approval(self):
        story = valid_story_bible()
        responses = [story, {"schema_version": 1, "issues": []}]
        calls = []

        def opener(request, timeout):
            calls.append(request)
            return FakeResponse(full_mystery_response(responses[len(calls) - 1]))

        fake_clock = FakeClock()
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=fake_clock.clock,
            sleeper=fake_clock.sleep,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_story_foundation_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_FOUNDATION_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
                theme=story["theme"],
                difficulty=story["difficulty"],
            )
            manifest = json.loads(
                (Path(directory) / report["artifact_manifest_file"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(report["status"], "requires_owner_review")
        self.assertEqual(report["editor_review"], "no_issues_reported_not_an_approval")
        self.assertEqual(report["editor_issue_count"], 0)
        self.assertEqual(report["owner_approval"], "pending")
        self.assertEqual(
            manifest["approvals"]["story_bible"]["status"],
            "pending_owner_review",
        )
        self.assertEqual(len(calls), 2)

    def test_story_correction_repairs_ledger_patches_only_cited_text_and_reviews(self):
        story = valid_story_bible()
        story["knowledge_ledger"][2]["character_knowledge_at_start"][0][
            "known_fact_ids"
        ].remove("fact_initial")
        review = {
            "schema_version": 1,
            "issues": [
                {
                    "issue_id": "issue_ledger_continuity",
                    "category": "character_knowledge",
                    "severity": "major",
                    "source_paths": [
                        "/knowledge_ledger/2/character_knowledge_at_start/0/known_fact_ids"
                    ],
                    "related_fact_ids": ["fact_initial"],
                    "observation": "An established fact drops from a later ledger entry.",
                    "impact": "Later continuity may contradict an earlier stage.",
                },
                {
                    "issue_id": "issue_early_character_availability",
                    "category": "continuity",
                    "severity": "major",
                    "source_paths": [
                        "/characters/0/role",
                        "/discovery_sequence/0/discovery",
                    ],
                    "related_fact_ids": ["fact_discovery_1"],
                    "observation": "The earlier discovery assumes Mara is present before she can be there.",
                    "impact": "The discovery depends on unavailable character participation.",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            source_manifest = save_story_foundation_fixture(
                directory, story, review
            )
            source_manifest_bytes = source_manifest.read_bytes()
            source_artifact_bytes = {
                path.name: path.read_bytes()
                for path in Path(directory).glob("*.json")
            }
            correction = {
                "schema_version": 1,
                "corrections": [{
                    "issue_id": "issue_early_character_availability",
                    "source_path": "/discovery_sequence/0/discovery",
                    "replacement_text": (
                        "A note left before the first call establishes the "
                        "lantern's location."
                    ),
                    "supporting_fact_ids": ["fact_discovery_1"],
                }],
            }
            responses = [correction, {"schema_version": 1, "issues": []}]
            requests = []

            def opener(request, timeout):
                requests.append(request)
                return FakeResponse(
                    full_mystery_response(responses[len(requests) - 1])
                )

            clock = FakeClock()
            client = diagnostic.GeminiClient(
                "mock-key",
                opener=opener,
                clock=clock.clock,
                sleeper=clock.sleep,
            )
            confirmations = []
            report = diagnostic.run_story_correction_test(
                client,
                source_manifest,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_CORRECTION_TIMEOUTS.copy(),
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
            )
            manifest = json.loads(
                (
                    Path(directory) / report["artifact_manifest_file"]
                ).read_text(encoding="utf-8")
            )
            story_envelope = json.loads(
                (
                    Path(directory) / report["story_bible_file"]
                ).read_text(encoding="utf-8")
            )
            review_envelope = json.loads(
                (
                    Path(directory) / report["story_editor_review_file"]
                ).read_text(encoding="utf-8")
            )
            history_envelope = json.loads(
                (
                    Path(directory) / report["correction_history_file"]
                ).read_text(encoding="utf-8")
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )
            reloaded_correction_source = (
                diagnostic.load_story_foundation_for_correction(
                    Path(directory) / report["artifact_manifest_file"],
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                )
            )

            self.assertEqual(
                {
                    path.name: path.read_bytes()
                    for path in Path(directory).glob("*.json")
                    if path.name in source_artifact_bytes
                },
                source_artifact_bytes,
            )
            self.assertEqual(source_manifest.read_bytes(), source_manifest_bytes)
            ledger_revision_path = (
                Path(directory)
                / manifest["artifacts"]["ledger_repaired_story_bible"]["file"]
            )
            ledger_revision_path.write_bytes(b"tampered ledger revision")
            with self.assertRaises(diagnostic.ArtifactReuseError) as raised:
                diagnostic.load_story_foundation_for_correction(
                    Path(directory) / report["artifact_manifest_file"],
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                )
            self.assertEqual(
                raised.exception.category, "source_dependency_hash_mismatch"
            )

        corrected_story = story_envelope["payload"]
        self.assertEqual(report["status"], "requires_owner_review")
        self.assertEqual(report["requests_made"], 2)
        self.assertEqual(report["owner_approval"], "pending")
        self.assertEqual(report["ledger_fields_changed"], 1)
        self.assertEqual(report["narrative_fields_changed"], 1)
        self.assertEqual(len(confirmations), 2)
        self.assertIn("one request restricted to cited discovery text", confirmations[0])
        self.assertIn("one separate read-only request", confirmations[1])
        self.assertEqual(len(requests), 2)
        correction_payload = json.loads(requests[0].data.decode("utf-8"))
        correction_schema = json.loads(
            diagnostic.STORY_CORRECTION_SCHEMA.read_text(encoding="utf-8")
        )
        self.assertEqual(
            correction_payload["generationConfig"]["responseJsonSchema"],
            correction_schema,
        )
        correction_prompt = correction_payload["contents"][0]["parts"][0]["text"]
        self.assertIn("/discovery_sequence/0/discovery", correction_prompt)
        self.assertNotIn("/characters/0/role", correction_prompt)
        self.assertNotIn("issue_ledger_continuity", correction_prompt)
        self.assertIn("Christmas whimsy", correction_prompt)
        self.assertIn("Do not add facts", correction_prompt)
        editor_prompt = json.loads(requests[1].data.decode("utf-8"))[
            "contents"
        ][0]["parts"][0]["text"]
        self.assertIn("independent story editor", editor_prompt)
        self.assertNotIn(review["issues"][1]["observation"], editor_prompt)
        self.assertEqual(
            corrected_story["knowledge_ledger"][2][
                "character_knowledge_at_start"
            ][0]["known_fact_ids"],
            [
                "fact_initial",
                "fact_investigation_1",
                "fact_discovery_1",
                "fact_investigation_2",
                "fact_discovery_2",
            ],
        )
        self.assertEqual(
            corrected_story["discovery_sequence"][0]["discovery"],
            correction["corrections"][0]["replacement_text"],
        )
        self.assertEqual(
            corrected_story["discovery_sequence"][1:],
            story["discovery_sequence"][1:],
        )
        self.assertEqual(corrected_story["theme"], story["theme"])
        self.assertEqual(corrected_story["characters"], story["characters"])
        self.assertEqual(corrected_story["opposing_force"], story["opposing_force"])
        self.assertEqual(
            review_envelope["payload"], {"schema_version": 1, "issues": []}
        )
        self.assertEqual(
            manifest["approvals"]["story_bible"]["status"],
            "pending_owner_review",
        )
        self.assertEqual(
            manifest["status"], "awaiting_owner_story_review"
        )
        self.assertEqual(
            set(manifest["artifacts"]["story_bible"]["dependency_hashes"]),
            {"ledger_repaired_story_bible"},
        )
        self.assertIn(
            "ledger_repaired_story_bible", manifest["artifacts"]
        )
        self.assertEqual(
            manifest["artifacts"]["story_editor_review"]["dependency_hashes"],
            {
                "story_bible": manifest["artifacts"]["story_bible"]["sha256"]
            },
        )
        self.assertEqual(
            reloaded_correction_source["story_bible_sha256"],
            manifest["artifacts"]["story_bible"]["sha256"],
        )
        self.assertEqual(
            history_envelope["payload"]["source_artifacts"][
                "manifest_sha256"
            ],
            hashlib.sha256(source_manifest_bytes).hexdigest(),
        )
        self.assertNotIn(story["case_title"], json.dumps(saved_report))

        old_story_hash = manifest["artifacts"]["story_bible"]["sha256"]
        changed_dependencies = {
            dependency: manifest["artifacts"][dependency]["sha256"]
            for dependency in manifest["dependency_graph"]["story_bible"]
        }
        diagnostic._register_manifest_artifact(
            manifest,
            "story_bible",
            "story_bible_replacement_revision.json",
            hashlib.sha256(b"replacement revision").hexdigest(),
            "validated_pending_owner_approval",
            changed_dependencies,
        )
        self.assertNotEqual(
            manifest["artifacts"]["story_bible"]["sha256"], old_story_hash
        )
        self.assertEqual(
            manifest["artifacts"]["story_editor_review"]["status"], "stale"
        )
        self.assertEqual(
            manifest["artifacts"]["story_correction_history"]["status"],
            "stale",
        )
        self.assertEqual(
            manifest["approvals"]["story_bible"]["status"],
            "pending_owner_review",
        )
        self.assertEqual(
            diagnostic._validate_artifact_manifest(manifest), manifest
        )

    def test_story_correction_rejects_unsupported_patch_without_accepting_it(self):
        story = valid_story_bible()
        review = {
            "schema_version": 1,
            "issues": [{
                "issue_id": "issue_early_character_availability",
                "category": "continuity",
                "severity": "major",
                "source_paths": ["/discovery_sequence/0/discovery"],
                "related_fact_ids": ["fact_discovery_1"],
                "observation": "The discovery assumes an unavailable character.",
                "impact": "The discovery is not playable as written.",
            }],
        }
        invalid_correction = {
            "schema_version": 1,
            "corrections": [{
                "issue_id": "issue_early_character_availability",
                "source_path": "/characters/0/motivation",
                "replacement_text": "A replacement motivation.",
                "supporting_fact_ids": ["fact_discovery_1"],
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            source_manifest = save_story_foundation_fixture(
                directory, story, review
            )
            original_manifest = source_manifest.read_bytes()
            original_story = next(
                Path(directory).glob("story_bible_source-run-001.json")
            ).read_bytes()
            requests = []

            def opener(request, timeout):
                requests.append(request)
                return FakeResponse(full_mystery_response(invalid_correction))

            client = diagnostic.GeminiClient(
                "mock-key", opener=opener, clock=lambda: 0.0, sleeper=lambda _s: None
            )
            report = diagnostic.run_story_correction_test(
                client,
                source_manifest,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_CORRECTION_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
            )
            manifest = json.loads(
                (
                    Path(directory) / report["artifact_manifest_file"]
                ).read_text(encoding="utf-8")
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(
                    encoding="utf-8"
                )
            )

            self.assertEqual(source_manifest.read_bytes(), original_manifest)
            self.assertEqual(
                next(Path(directory).glob("story_bible_source-run-001.json")).read_bytes(),
                original_story,
            )

        self.assertEqual(report["status"], "failure")
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(len(requests), 1)
        self.assertEqual(
            report["stages"]["story_corrector"]["validation_error"],
            "invalid_story_correction_patch",
        )
        self.assertNotIn("story_editor_review", manifest["artifacts"])
        self.assertEqual(
            manifest["approvals"]["story_bible"]["status"],
            "pending_owner_review",
        )
        self.assertNotIn(story["case_title"], json.dumps(saved_report))
        self.assertNotIn("A replacement motivation.", json.dumps(saved_report))

    def test_story_correction_keeps_approval_pending_when_editor_still_flags_major_issue(self):
        story = valid_story_bible()
        source_review = {
            "schema_version": 1,
            "issues": [{
                "issue_id": "issue_early_character_availability",
                "category": "continuity",
                "severity": "major",
                "source_paths": ["/discovery_sequence/0/discovery"],
                "related_fact_ids": ["fact_discovery_1"],
                "observation": "The initial discovery assumes unavailable participation.",
                "impact": "The discovery lacks a playable basis.",
            }],
        }
        correction = {
            "schema_version": 1,
            "corrections": [{
                "issue_id": "issue_early_character_availability",
                "source_path": "/discovery_sequence/0/discovery",
                "replacement_text": "The first discovery is clarified.",
                "supporting_fact_ids": ["fact_discovery_1"],
            }],
        }
        remaining_issue = {
            "schema_version": 1,
            "issues": [{
                "issue_id": "issue_remaining_continuity",
                "category": "continuity",
                "severity": "major",
                "source_paths": ["/discovery_sequence/0/discovery"],
                "related_fact_ids": ["fact_discovery_1"],
                "observation": "A major contradiction remains.",
                "impact": "The scene remains inconsistent.",
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            source_manifest = save_story_foundation_fixture(
                directory, story, source_review
            )
            responses = [correction, remaining_issue]
            calls = []

            def opener(request, timeout):
                calls.append(request)
                return FakeResponse(
                    full_mystery_response(responses[len(calls) - 1])
                )

            client = diagnostic.GeminiClient(
                "mock-key", opener=opener, clock=lambda: 0.0, sleeper=lambda _s: None
            )
            report = diagnostic.run_story_correction_test(
                client,
                source_manifest,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_CORRECTION_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
            )
            manifest = json.loads(
                (
                    Path(directory) / report["artifact_manifest_file"]
                ).read_text(encoding="utf-8")
            )

        self.assertEqual(report["status"], "requires_further_correction")
        self.assertEqual(report["editor_review"], "blocking_issues_remain")
        self.assertEqual(report["editor_severity_counts"], {"major": 1})
        self.assertEqual(report["owner_approval"], "pending")
        self.assertEqual(manifest["status"], "failure")
        self.assertEqual(
            manifest["approvals"]["story_bible"]["status"],
            "pending_owner_review",
        )
        self.assertEqual(len(calls), 2)

    def test_story_correction_owner_cancellation_stops_each_unconfirmed_request(self):
        story = valid_story_bible()
        review = {
            "schema_version": 1,
            "issues": [{
                "issue_id": "issue_early_character_availability",
                "category": "character_knowledge",
                "severity": "major",
                "source_paths": ["/discovery_sequence/0/discovery"],
                "related_fact_ids": ["fact_discovery_1"],
                "observation": "An early discovery assumes unavailable participation.",
                "impact": "The discovery lacks a playable basis.",
            }],
        }
        correction = {
            "schema_version": 1,
            "corrections": [{
                "issue_id": "issue_early_character_availability",
                "source_path": "/discovery_sequence/0/discovery",
                "replacement_text": "The approved first discovery is clarified.",
                "supporting_fact_ids": ["fact_discovery_1"],
            }],
        }
        for confirmed_requests in (0, 1):
            with self.subTest(confirmed_requests=confirmed_requests), tempfile.TemporaryDirectory() as directory:
                source_manifest = save_story_foundation_fixture(
                    directory, story, review
                )
                original_manifest = source_manifest.read_bytes()
                calls = []

                def opener(request, timeout):
                    calls.append(request)
                    return FakeResponse(full_mystery_response(correction))

                client = diagnostic.GeminiClient(
                    "mock-key", opener=opener, clock=lambda: 0.0, sleeper=lambda _s: None
                )
                confirmations = []
                report = diagnostic.run_story_correction_test(
                    client,
                    source_manifest,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    diagnostic.DEFAULT_CORRECTION_TIMEOUTS.copy(),
                    confirm=lambda label: (
                        confirmations.append(label)
                        or len(confirmations) <= confirmed_requests
                    ),
                    say=lambda _message: None,
                )
                manifest = json.loads(
                    (
                        Path(directory) / report["artifact_manifest_file"]
                    ).read_text(encoding="utf-8")
                )

                self.assertEqual(source_manifest.read_bytes(), original_manifest)
                self.assertEqual(report["status"], "cancelled")
                self.assertEqual(report["owner_approval"], "pending")
                self.assertEqual(report["requests_made"], confirmed_requests)
                self.assertEqual(len(calls), confirmed_requests)
                self.assertEqual(len(confirmations), confirmed_requests + 1)
                self.assertNotIn("story_editor_review", manifest["artifacts"])
                self.assertEqual(
                    manifest["approvals"]["story_bible"]["status"],
                    "pending_owner_review",
                )

    def test_artifact_manifest_invalidation_is_dependency_selective(self):
        manifest = diagnostic._new_artifact_manifest(
            "run-one", "mock-model", "Fictional Mystery", 3, stage_count=5
        )

        def register(artifact_id, suffix):
            dependencies = manifest["dependency_graph"][artifact_id]
            dependency_hashes = {
                dependency: manifest["artifacts"][dependency]["sha256"]
                for dependency in dependencies
                if dependency in manifest["artifacts"]
            }
            return diagnostic._register_manifest_artifact(
                manifest,
                artifact_id,
                artifact_id + ".json",
                hashlib.sha256(suffix.encode("utf-8")).hexdigest(),
                "validated_pending_owner_approval",
                dependency_hashes,
            )

        for artifact_id in manifest["dependency_graph"]:
            if artifact_id == "story_approval":
                continue
            register(artifact_id, artifact_id)

        manifest["approvals"]["story_bible"]["status"] = "approved"
        old_story_hash = manifest["artifacts"]["story_bible"]["sha256"]
        register("puzzle_stage_1", "revised puzzle stage one")

        self.assertEqual(
            manifest["artifacts"]["puzzle_stage_1"]["status"],
            "validated_pending_owner_approval",
        )
        for stale_id in (
            "blind_review_stage_1",
            "puzzle_quality_gate_stage_1",
            "radio_scene_stage_1",
            "dialogue_continuity_review",
            "final_case",
        ):
            self.assertEqual(manifest["artifacts"][stale_id]["status"], "stale")
            self.assertEqual(
                manifest["artifacts"][stale_id]["invalidated_by"],
                "puzzle_stage_1",
            )
        self.assertEqual(
            manifest["artifacts"]["puzzle_stage_2"]["status"],
            "validated_pending_owner_approval",
        )
        self.assertEqual(
            manifest["artifacts"]["radio_scene_stage_2"]["status"],
            "validated_pending_owner_approval",
        )
        self.assertEqual(
            manifest["artifacts"]["story_bible"]["sha256"], old_story_hash
        )

        new_story_hash = hashlib.sha256(b"approved story fact changed").hexdigest()
        diagnostic._register_manifest_artifact(
            manifest,
            "story_bible",
            "story_bible_revision_2.json",
            new_story_hash,
            "validated_pending_owner_approval",
        )
        self.assertEqual(
            manifest["approvals"]["story_bible"]["status"],
            "pending_owner_review",
        )
        self.assertEqual(
            manifest["approvals"]["story_bible"]["story_bible_sha256"],
            new_story_hash,
        )
        self.assertIsNone(
            manifest["approvals"]["story_bible"]["story_editor_review_sha256"]
        )
        self.assertEqual(manifest["artifacts"]["story_editor_review"]["status"], "stale")
        self.assertEqual(manifest["artifacts"]["radio_scene_stage_2"]["status"], "stale")
        self.assertEqual(
            diagnostic._validate_artifact_manifest(manifest), manifest
        )

    def test_artifact_manifest_rejects_cycles_and_paths_outside_run_folder(self):
        manifest = diagnostic._new_artifact_manifest(
            "run-one", "mock-model", "Fictional Mystery", 3
        )
        manifest["dependency_graph"]["story_bible"] = ["final_case"]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_artifact_manifest(manifest)
        self.assertEqual(
            raised.exception.category, "cyclic_artifact_dependency_graph"
        )

        manifest = diagnostic._new_artifact_manifest(
            "run-two", "mock-model", "Fictional Mystery", 3
        )
        manifest["artifacts"]["story_bible"] = {
            "artifact_type": "story_bible",
            "artifact_schema_version": 1,
            "file": "../story.json",
            "sha256": "a" * 64,
            "status": "validated_pending_owner_approval",
            "depends_on": [],
            "dependency_hashes": {},
        }
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_artifact_manifest(manifest)
        self.assertEqual(
            raised.exception.category, "invalid_artifact_manifest_entry"
        )

    def test_multistage_pipeline_runs_three_confirmed_high_thinking_requests_in_order(self):
        secret = "pipeline-runtime-key"
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        prior_reference = {
            "stage": 1,
            "evidence_id": "s1_e1",
            "note": "The earlier record narrows the available route.",
        }
        puzzles["puzzles"][1]["puzzle_style"] = "cross_stage_deduction"
        puzzles["puzzles"][1]["solution_proof"][
            "required_prior_stage_evidence"
        ] = [prior_reference]
        puzzles["puzzles"][1]["solution_proof"]["derivation_steps"][1][
            "prior_stage_evidence"
        ] = [prior_reference]
        script = valid_radio_script(story, puzzles)
        paraphrased_fact = "Mara heard the eastern clock chime at 6."
        original_fact = puzzles["puzzles"][0]["evidence"][0]["fact"]
        script["case"]["stages"][0]["dialogue_turns"][1]["text"] = (
            script["case"]["stages"][0]["dialogue_turns"][1]["text"].replace(
                original_fact, paraphrased_fact
            )
        )
        next(
            item for item in script["evidence_dialogue_map"]
            if item["claim_id"] == puzzles["puzzles"][0]["evidence"][0]["evidence_id"]
        ).update({
            "coverage_type": "paraphrase",
            "spoken_quote": paraphrased_fact,
        })
        generated = [story, puzzles, script]
        requests = []
        confirmations = []

        def opener(request, timeout):
            payload = json.loads(request.data.decode("utf-8"))
            requests.append((request, timeout, payload))
            return FakeResponse(full_mystery_response(generated[len(requests) - 1]))

        fake_clock = FakeClock()
        client = diagnostic.GeminiClient(
            secret,
            opener=opener,
            clock=fake_clock.clock,
            sleeper=fake_clock.sleep,
        )
        timeouts = {
            "story_architect": 321,
            "puzzle_designer": 432,
            "radio_drama_writer": 543,
        }
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_multistage_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                timeouts,
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                theme=story["theme"],
                difficulty=story["difficulty"],
            )
            saved_case = json.loads(
                (Path(directory) / report["generated_case_file"]).read_text(
                    encoding="utf-8"
                )
            )
            saved_report = json.loads(
                (Path(directory) / report["report_file"]).read_text(encoding="utf-8")
            )
            saved_evidence_review = json.loads(
                (Path(directory) / report["evidence_review_file"]).read_text(
                    encoding="utf-8"
                )
            )
            saved_puzzle_quality_review = json.loads(
                (Path(directory) / report["puzzle_quality_review_file"]).read_text(
                    encoding="utf-8"
                )
            )
            artifact_names = {path.name for path in Path(directory).iterdir()}
            self.assertEqual(len(artifact_names), 6)
            self.assertTrue((Path(directory) / report["story_blueprint_file"]).is_file())
            self.assertTrue((Path(directory) / report["puzzle_blueprint_file"]).is_file())
            production_engine.validate_case_data(
                saved_case,
                max_lives=5,
                expected_stage_count=5,
                require_speaker_dialogue=True,
                min_dialogue_words=75,
                max_dialogue_words=115,
            )

        self.assertEqual(len(requests), 3)
        self.assertEqual(len(confirmations), 3)
        self.assertIn("Stage A - Story Architect", confirmations[0])
        self.assertIn("Stage B - Puzzle Designer", confirmations[1])
        self.assertIn("Stage C - Radio Drama Writer", confirmations[2])
        self.assertEqual(client.request_count, 3)
        self.assertEqual(
            fake_clock.sleeps,
            [diagnostic.MIN_GENERATION_INTERVAL_SECONDS] * 2,
        )
        self.assertEqual(report["status"], "success")
        self.assertEqual(
            report["puzzle_quality_gate"],
            "passed_with_human_review",
        )
        self.assertEqual(
            saved_puzzle_quality_review["status"],
            "passed_with_human_review",
        )
        self.assertEqual(
            set(report["difficulty_reference_examples"]),
            {
                example["id"]
                for example in json.loads(
                    requests[1][2]["contents"][0]["parts"][0]["text"].split(
                        "DIFFICULTY REFERENCE SELECTED FOR THIS REQUEST:\n", 1
                    )[1].split("\n\nSTORY BLUEPRINT:", 1)[0]
                )["examples"]
            },
        )
        self.assertEqual(report["requests_made"], 3)
        self.assertEqual(report["structural_validation"], "passed")
        self.assertEqual(
            report["evidence_review"],
            "paraphrase_semantics_require_human_review",
        )
        self.assertEqual(
            report["paraphrases_requiring_human_review"],
            [{
                "stage": 1,
                "claim_type": "evidence",
                "claim_id": puzzles["puzzles"][0]["evidence"][0]["evidence_id"],
            }],
        )
        self.assertEqual(
            report["stages"][2]["evidence_coverage"],
            "manual_review_required",
        )
        self.assertFalse(saved_evidence_review["semantic_equivalence_verified"])
        self.assertEqual(
            saved_evidence_review["automatic_check"],
            "literal_quote_presence_only",
        )
        self.assertEqual(
            [stage["stage"] for stage in report["stages"]],
            ["story_architect", "puzzle_designer", "radio_drama_writer"],
        )
        self.assertTrue(all(stage["status"] == "success" for stage in report["stages"]))
        self.assertTrue(all(
            stage["token_usage"]["total_token_count"] == 9500
            for stage in report["stages"]
        ))
        for index, (request, timeout, payload) in enumerate(requests):
            stage_id = (
                "story_architect",
                "puzzle_designer",
                "radio_drama_writer",
            )[index]
            self.assertEqual(timeout, timeouts[stage_id])
            self.assertEqual(
                request.full_url,
                "https://generativelanguage.googleapis.com/v1beta/models/"
                "gemini-3.5-flash-lite:generateContent",
            )
            self.assertEqual(request.get_header("X-goog-api-key"), secret)
            self.assertEqual(
                payload["generationConfig"],
                {
                    "responseMimeType": "application/json",
                    "thinkingConfig": {"thinkingLevel": "high"},
                },
            )
            self.assertNotIn("speechConfig", payload["generationConfig"])
            self.assertNotIn("speechConfig", payload)
        self.assertIn(
            json.dumps(story, ensure_ascii=False, sort_keys=True),
            requests[1][2]["contents"][0]["parts"][0]["text"],
        )
        script_prompt = requests[2][2]["contents"][0]["parts"][0]["text"]
        self.assertIn(
            json.dumps(story, ensure_ascii=False, sort_keys=True), script_prompt
        )
        self.assertIn(
            json.dumps(puzzles, ensure_ascii=False, sort_keys=True), script_prompt
        )
        self.assertNotIn("evidence_dialogue_map", saved_case)
        self.assertNotIn(secret, json.dumps(saved_report))
        self.assertNotIn("case_title", json.dumps(saved_report))
        self.assertEqual(saved_report["requests_made"], 3)

    def test_multistage_cancellation_before_stage_a_makes_no_request(self):
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=lambda *_args, **_kwargs: self.fail("cancelled pipeline must not request"),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_multistage_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                confirm=lambda _label: False,
                say=lambda _message: None,
            )
            files = [path.name for path in Path(directory).iterdir()]

        self.assertEqual(report["status"], "cancelled")
        self.assertEqual(report["cancelled_stage"], "story_architect")
        self.assertEqual(report["requests_made"], 0)
        self.assertEqual(files, [report["report_file"]])
        self.assertTrue(all(stage["status"] == "not_started" for stage in report["stages"][1:]))

    def test_multistage_cancellation_at_stage_b_or_c_preserves_validated_outputs(self):
        for cancel_at in (1, 2):
            with self.subTest(stage=cancel_at), tempfile.TemporaryDirectory() as directory:
                story = valid_story_blueprint()
                puzzles = valid_puzzle_blueprint(story)
                script = valid_radio_script(story, puzzles)
                response_data = [story, puzzles, script]

                def make_client():
                    calls = []

                    def opener(request, timeout):
                        calls.append(request)
                        return FakeResponse(
                            full_mystery_response(response_data[len(calls) - 1])
                        )

                    clock = FakeClock()
                    client = diagnostic.GeminiClient(
                        "mock-key",
                        opener=opener,
                        clock=clock.clock,
                        sleeper=clock.sleep,
                    )
                    return client, calls

                first_client, first_calls = make_client()
                first_report = diagnostic.run_multistage_mystery_test(
                    first_client,
                    directory,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                    confirm=lambda _label: True,
                    say=lambda _message: None,
                    theme=story["theme"],
                    difficulty=story["difficulty"],
                )
                self.assertEqual(first_report["status"], "success")
                self.assertEqual(len(first_calls), 3)
                preserved_names = [
                    first_report["story_blueprint_file"],
                    first_report["puzzle_blueprint_file"],
                    first_report["generated_case_file"],
                    first_report["evidence_review_file"],
                ]
                preserved_content = {
                    name: Path(directory, name).read_bytes() for name in preserved_names
                }

                second_client, second_calls = make_client()
                confirmations = []
                second_report = diagnostic.run_multistage_mystery_test(
                    second_client,
                    directory,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                    confirm=lambda _label: (
                        confirmations.append(_label)
                        or len(confirmations) <= cancel_at
                    ),
                    say=lambda _message: None,
                    theme=story["theme"],
                    difficulty=story["difficulty"],
                )

                self.assertEqual(second_report["status"], "cancelled")
                self.assertEqual(second_report["cancelled_stage"], (
                    "puzzle_designer" if cancel_at == 1 else "radio_drama_writer"
                ))
                self.assertEqual(len(second_calls), cancel_at)
                self.assertEqual(second_report["requests_made"], cancel_at)
                self.assertEqual(
                    second_report["story_blueprint_file"] is not None, True
                )
                self.assertEqual(
                    second_report["puzzle_blueprint_file"] is not None,
                    cancel_at == 2,
                )
                self.assertIsNone(second_report["generated_case_file"])
                self.assertEqual(
                    len(set(preserved_names + [
                        second_report["story_blueprint_file"],
                        second_report["puzzle_blueprint_file"],
                        second_report["report_file"],
                    ])),
                    len(preserved_names) + 3,
                )
                for name, content in preserved_content.items():
                    self.assertEqual(Path(directory, name).read_bytes(), content)

    def test_multistage_pipeline_allows_shorter_later_hints_but_keeps_them_distinct(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        script = valid_radio_script(story, puzzles)
        fact = puzzles["puzzles"][0]["evidence"][0]["fact"]
        script["case"]["stages"][0]["dialogue_turns"][1]["text"] = (
            script["case"]["stages"][0]["dialogue_turns"][1]["text"].replace(
                fact, fact.rstrip(".") + "!"
            )
        )
        script["case"]["stages"][0]["hints"] = [
            "Notice the clock's careful notation.",
            "Check the clock.",
            "Compare both records.",
        ]

        case, evidence_review = diagnostic._validate_radio_script(script, story, puzzles)

        self.assertIs(case, script["case"])
        self.assertEqual(
            evidence_review["paraphrases_requiring_human_review"],
            [],
        )
        script["case"]["stages"][0]["hints"][1] = script["case"]["stages"][0]["hints"][0]
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_radio_script(script, story, puzzles)
        self.assertEqual(raised.exception.category, "duplicate_hints")

    def test_multistage_pipeline_flags_paraphrase_for_human_review_without_semantic_guessing(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        script = valid_radio_script(story, puzzles)
        puzzle = puzzles["puzzles"][0]
        evidence = puzzle["evidence"][0]
        paraphrase = "Mara heard the eastern clock chime at 6."
        stage_text = script["case"]["stages"][0]["dialogue_turns"][1]["text"]
        script["case"]["stages"][0]["dialogue_turns"][1]["text"] = stage_text.replace(
            evidence["fact"], paraphrase
        )
        entry = next(
            item for item in script["evidence_dialogue_map"]
            if item["claim_id"] == evidence["evidence_id"]
        )
        entry["coverage_type"] = "paraphrase"
        entry["spoken_quote"] = paraphrase

        case, review = diagnostic._validate_radio_script(script, story, puzzles)

        self.assertIs(case, script["case"])
        self.assertFalse(review["semantic_equivalence_verified"])
        self.assertEqual(
            review["paraphrases_requiring_human_review"],
            [{
                "stage": 1,
                "claim_type": "evidence",
                "claim_id": evidence["evidence_id"],
            }],
        )
        self.assertEqual(
            next(
                claim for claim in review["claims"]
                if claim["claim_id"] == evidence["evidence_id"]
            )["status"],
            "paraphrase_requires_human_review",
        )

        entry["coverage_type"] = "verbatim"
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_radio_script(script, story, puzzles)
        self.assertEqual(raised.exception.category, "required_evidence_not_spoken")

    def test_multistage_pipeline_requires_discoveries_and_puzzle_proof_references(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        script = valid_radio_script(story, puzzles)
        first_discovery = story["discovery_sequence"][0]
        script["case"]["stages"][0]["dialogue_turns"][1]["text"] = (
            script["case"]["stages"][0]["dialogue_turns"][1]["text"].replace(
                first_discovery["discovery"], "A different observation occurs."
            )
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_radio_script(script, story, puzzles)
        self.assertEqual(raised.exception.category, "required_discovery_not_spoken")

        script = valid_radio_script(story, puzzles)
        script["case"]["stages"][0]["solvability_proof"] = (
            "Derived four-digit answer: 2000, from unrelated evidence."
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_radio_script(script, story, puzzles)
        self.assertEqual(raised.exception.category, "radio_script_puzzle_mismatch")

        script = valid_radio_script(story, puzzles)
        script["case"]["story_arc"]["character_motivations"][0]["motivation"] = (
            "A different motivation."
        )
        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic._validate_radio_script(script, story, puzzles)
        self.assertEqual(raised.exception.category, "radio_script_story_mismatch")

    def test_pipeline_answer_leakage_detects_spoken_digit_names(self):
        self.assertTrue(diagnostic._answer_leaks(
            "The code is two, zero, zero, zero.",
            "2000",
        ))
        self.assertTrue(diagnostic._answer_leaks(
            "Dial two and zero and zero and zero.",
            "2000",
        ))
        self.assertFalse(diagnostic._answer_leaks(
            "The code is two, zero, zero, one.",
            "2000",
        ))

    def test_pipeline_does_not_force_every_approved_character_to_speak(self):
        story = valid_story_blueprint()
        puzzles = valid_puzzle_blueprint(story)
        script = valid_radio_script(story, puzzles)
        extra_character = {
            "name": "Ned Bell",
            "role": "Night porter",
            "motivation": "He wants the guests to stay safe.",
            "personality": "Quiet and careful.",
            "speech_style": "Brief, thoughtful replies.",
            "what_they_know": "He knows which doors are locked.",
        }
        story["characters"].append(extra_character)
        script["case"]["supporting_characters"].append(extra_character["name"])
        script["case"]["story_arc"]["character_motivations"].append({
            "character": extra_character["name"],
            "motivation": extra_character["motivation"],
        })

        diagnostic._validate_radio_script(script, story, puzzles)

        with self.assertRaises(diagnostic.MysteryStructureError) as raised:
            diagnostic.validate_full_mystery(script["case"])
        self.assertEqual(raised.exception.category, "missing_recurring_dialogue")

    def test_multistage_puzzle_designer_can_flag_a_story_design_problem(self):
        story = valid_story_blueprint()
        calls = []

        def opener(request, timeout):
            calls.append(request)
            generated = (
                story
                if len(calls) == 1
                else {"design_problem": "A test-only design issue.", "puzzles": []}
            )
            return FakeResponse(full_mystery_response(generated))

        fake_clock = FakeClock()
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=opener,
            clock=fake_clock.clock,
            sleeper=fake_clock.sleep,
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_multistage_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                confirm=lambda _label: True,
                say=lambda _message: None,
                theme=story["theme"],
                difficulty=story["difficulty"],
            )

        self.assertEqual(len(calls), 2)
        self.assertEqual(report["failed_stage"], "puzzle_designer")
        self.assertEqual(
            report["stages"][1]["validation_error"],
            "story_puzzle_design_problem",
        )
        self.assertEqual(report["stages"][1]["status"], "failure")
        self.assertEqual(report["stages"][2]["status"], "not_started")
        self.assertNotIn("test-only design issue", json.dumps(report))

    def test_multistage_structural_failure_at_each_boundary_stops_before_next_request(self):
        for failed_stage in range(3):
            with self.subTest(stage=failed_stage), tempfile.TemporaryDirectory() as directory:
                story = valid_story_blueprint()
                puzzles = valid_puzzle_blueprint(story)
                script = valid_radio_script(story, puzzles)
                if failed_stage == 0:
                    story["discovery_sequence"].pop()
                elif failed_stage == 1:
                    puzzles["puzzles"][0]["solution_proof"]["required_evidence_ids"][0] = "unknown"
                else:
                    script["case"]["stages"][0]["dialogue_turns"][1]["text"] = (
                        "A short clue."
                    )
                generated = [story, puzzles, script]
                calls = []

                def opener(request, timeout):
                    calls.append(request)
                    return FakeResponse(full_mystery_response(generated[len(calls) - 1]))

                fake_clock = FakeClock()
                client = diagnostic.GeminiClient(
                    "test-key",
                    opener=opener,
                    clock=fake_clock.clock,
                    sleeper=fake_clock.sleep,
                )
                report = diagnostic.run_multistage_mystery_test(
                    client,
                    directory,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                    confirm=lambda _label: True,
                    say=lambda _message: None,
                )
                self.assertEqual(len(calls), failed_stage + 1)
                self.assertEqual(client.request_count, failed_stage + 1)
                self.assertEqual(report["status"], "failure")
                self.assertEqual(report["failed_stage"], report["stages"][failed_stage]["stage"])
                self.assertEqual(report["error_category"], "invalid_stage_structure")
                self.assertEqual(report["stages"][failed_stage]["structural_validation"], "failed")
                self.assertTrue(all(
                    stage["status"] == "not_started"
                    for stage in report["stages"][failed_stage + 1:]
                ))
                self.assertEqual(report["stages"][failed_stage]["validation_error"], (
                    "story_discovery_count" if failed_stage == 0
                    else "invalid_solution_proof" if failed_stage == 1
                    else "dialogue_word_count"
                ))
                self.assertEqual(
                    Path(directory, report["report_file"]).is_file(),
                    True,
                )
                self.assertEqual(
                    Path(directory, report["story_blueprint_file"]).is_file()
                    if failed_stage >= 1
                    else report["story_blueprint_file"] is None,
                    True,
                )
                self.assertEqual(
                    Path(directory, report["puzzle_blueprint_file"]).is_file()
                    if failed_stage >= 2
                    else report["puzzle_blueprint_file"] is None,
                    True,
                )
                self.assertIsNone(report["generated_case_file"])
                if failed_stage == 2:
                    files = {path.name for path in Path(directory).iterdir()}
                    rejected_output = Path(
                        directory,
                        report["rejected_stage_c_output_file"],
                    )
                    raw_generated_text = json.loads(
                        json.dumps(generated[failed_stage])
                    )
                    expected_raw_text = json.dumps(raw_generated_text)
                    self.assertTrue(rejected_output.is_file())
                    self.assertEqual(
                        rejected_output.read_text(encoding="utf-8"),
                        expected_raw_text,
                    )
                    self.assertEqual(
                        report["rejected_stage_c_output_persistence"],
                        "saved_locally_for_inspection_not_accepted",
                    )
                    self.assertFalse(any(
                        name.startswith("generated_case_") for name in files
                    ))
                    self.assertNotIn(expected_raw_text, json.dumps(report))
                else:
                    self.assertIsNone(report["rejected_stage_c_output_file"])
                self.assertNotIn("test-key", json.dumps(report))

    def test_multistage_api_failure_is_not_retried_and_preserves_prior_artifacts(self):
        for failed_stage in range(3):
            with self.subTest(stage=failed_stage), tempfile.TemporaryDirectory() as directory:
                story = valid_story_blueprint()
                puzzles = valid_puzzle_blueprint(story)
                script = valid_radio_script(story, puzzles)
                generated = [story, puzzles, script]
                calls = []
                secret = "private-api-key"

                def opener(request, timeout):
                    calls.append(request)
                    if len(calls) == failed_stage + 1:
                        raise urllib.error.URLError("private network and key details")
                    return FakeResponse(full_mystery_response(generated[len(calls) - 1]))

                fake_clock = FakeClock()
                client = diagnostic.GeminiClient(
                    secret,
                    opener=opener,
                    clock=fake_clock.clock,
                    sleeper=fake_clock.sleep,
                )
                report = diagnostic.run_multistage_mystery_test(
                    client,
                    directory,
                    diagnostic.FLASH_LITE_35_STORY_MODEL,
                    diagnostic.DEFAULT_PIPELINE_TIMEOUTS.copy(),
                    confirm=lambda _label: True,
                    say=lambda _message: None,
                )
                files = {path.name for path in Path(directory).iterdir()}

                self.assertEqual(len(calls), failed_stage + 1)
                self.assertEqual(client.request_count, failed_stage + 1)
                self.assertEqual(report["requests_made"], failed_stage + 1)
                self.assertEqual(report["status"], "failure")
                self.assertEqual(report["error_category"], "connection_failure")
                self.assertEqual(report["stages"][failed_stage]["status"], "failure")
                self.assertTrue(all(
                    stage["status"] == "not_started"
                    for stage in report["stages"][failed_stage + 1:]
                ))
                self.assertEqual(
                    report["story_blueprint_file"] in files,
                    failed_stage >= 1,
                )
                self.assertEqual(
                    report["puzzle_blueprint_file"] in files,
                    failed_stage >= 2,
                )
                self.assertIsNone(report["generated_case_file"])
                self.assertNotIn(secret, json.dumps(report))
                self.assertNotIn("private network", json.dumps(report))
                self.assertNotIn("details", json.dumps(report))
                self.assertIn(report["report_file"], files)

    def test_multistage_existing_single_request_diagnostic_is_unchanged(self):
        case = valid_full_mystery()
        requests = []

        def opener(request, timeout):
            requests.append(request)
            return FakeResponse(full_mystery_response(case))

        client = diagnostic.GeminiClient("existing-mode-key", opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_full_mystery_test(
                client,
                directory,
                diagnostic.FLASH_LITE_35_STORY_MODEL,
                600,
                confirm=lambda _label: True,
                say=lambda _message: None,
            )

        self.assertEqual(len(requests), 1)
        self.assertEqual(report["requests_made"], 1)
        self.assertEqual(report["status"], "success")
        self.assertEqual(client.request_count, 1)

    def test_invalid_story_json_and_shape_are_reported_as_invalid_response(self):
        class InvalidResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"title": 4}'

        client = diagnostic.GeminiClient(
            "test-key",
            opener=lambda *_args, **_kwargs: InvalidResponse(),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda label: label.startswith("Small fictional"),
                say=lambda _message: None,
                story_only=True,
            )

        self.assertEqual(report["tests"][0]["status"], "failure")
        self.assertEqual(report["tests"][0]["error_category"], "invalid_response")
        self.assertEqual(client.request_count, 1)

    def test_audio_validation_and_telephone_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "original.wav"
            telephone = Path(directory) / "telephone.wav"
            pcm = struct.pack("<6h", 100, 200, 300, -300, -200, -100)

            diagnostic.write_wav(original, pcm, 24000)
            diagnostic.convert_to_telephone_wav(pcm, telephone)

            self.assertTrue(diagnostic.validate_wav(original, 24000))
            self.assertTrue(diagnostic.validate_wav(telephone, 8000))
            with wave.open(str(telephone), "rb") as audio_file:
                self.assertEqual(
                    (
                        audio_file.getframerate(),
                        audio_file.getnchannels(),
                        audio_file.getsampwidth(),
                    ),
                    (8000, 1, 2),
                )
                self.assertEqual(struct.unpack("<2h", audio_file.readframes(2)), (200, -200))
            self.assertFalse(diagnostic.validate_wav(original, 8000))

    def test_ffmpeg_conversion_uses_the_production_engine_filter_and_format(self):
        pcm = struct.pack("<6h", 100, 200, 300, -300, -200, -100)
        commands = []

        def fake_ffmpeg(command, **_kwargs):
            commands.append(command)
            diagnostic.write_wav(command[-1], b"\x00\x00" * 2, 8000)

        with tempfile.TemporaryDirectory() as directory:
            diagnostic_output = Path(directory) / "diagnostic.wav"
            engine_output = Path(directory) / "engine.wav"
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            with (
                patch("windows_gemini_diagnostic.diagnostic.shutil.which", return_value="ffmpeg"),
                patch("windows_gemini_diagnostic.diagnostic.subprocess.run", side_effect=fake_ffmpeg),
            ):
                diagnostic.convert_to_telephone_wav(pcm, diagnostic_output)
            with (
                patch.object(production_engine, "MEDIA_DIR", str(media_directory)),
                patch.object(production_engine.shutil, "which", return_value="ffmpeg"),
                patch.object(production_engine.subprocess, "run", side_effect=fake_ffmpeg),
            ):
                production_engine.build_final_call_wav([(pcm, False)], output_wav=str(engine_output))

        diagnostic_command, engine_command = commands
        self.assertEqual(
            diagnostic_command[diagnostic_command.index("-af") + 1],
            engine_command[engine_command.index("-af") + 1],
        )
        self.assertEqual(
            diagnostic_command[diagnostic_command.index("-af") + 1],
            diagnostic.TELEPHONE_AUDIO_FILTER,
        )
        for command in (diagnostic_command, engine_command):
            self.assertEqual(command[command.index("-ar") + 1], "8000")
            self.assertEqual(command[command.index("-ac") + 1], "1")
            self.assertEqual(command[command.index("-c:a") + 1], "pcm_s16le")

    def test_standard_library_fallback_matches_the_engine_downsampled_samples(self):
        pcm = struct.pack("<6h", 100, 200, 300, -300, -200, -100)

        with tempfile.TemporaryDirectory() as directory:
            diagnostic_output = Path(directory) / "diagnostic.wav"
            engine_output = Path(directory) / "engine.wav"
            media_directory = Path(directory) / "media"
            media_directory.mkdir()
            with patch("windows_gemini_diagnostic.diagnostic.shutil.which", return_value=None):
                diagnostic.convert_to_telephone_wav(pcm, diagnostic_output)
            with (
                patch.object(production_engine, "MEDIA_DIR", str(media_directory)),
                patch.object(production_engine.shutil, "which", return_value=None),
            ):
                production_engine.build_final_call_wav([(pcm, False)], output_wav=str(engine_output))

            with wave.open(str(diagnostic_output), "rb") as audio_file:
                diagnostic_samples = struct.unpack(
                    f"<{audio_file.getnframes()}h", audio_file.readframes(audio_file.getnframes())
                )
            with wave.open(str(engine_output), "rb") as audio_file:
                engine_samples = struct.unpack(
                    f"<{audio_file.getnframes()}h", audio_file.readframes(audio_file.getnframes())
                )

        self.assertEqual(engine_samples[3600:3602], diagnostic_samples)

    def test_quota_error_stops_before_any_tts_request(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            raise urllib.error.HTTPError(
                request.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"quota exceeded")
            )

        client = diagnostic.GeminiClient("test-key", opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client, directory, confirm=lambda _label: True, say=lambda _message: None
            )

        self.assertEqual(client.request_count, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(report["tests"][0]["error_category"], "quota_exhausted")
        self.assertEqual(report["tests"][0]["response_status"], 429)
        self.assertEqual(len(report["tests"]), 1)

    def test_story_only_makes_at_most_one_confirmed_story_request_and_no_tts(self):
        calls = []

        def opener(request, timeout):
            calls.append(request)
            self.assertEqual(timeout, 120)
            return FakeResponse(story_response())

        client = diagnostic.GeminiClient("mock-key", opener=opener)
        confirmations = []
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda label: confirmations.append(label) or True,
                say=lambda _message: None,
                story_only=True,
            )

        self.assertEqual(client.request_count, 1)
        self.assertEqual(len(calls), 1)
        self.assertIn(diagnostic.STORY_MODEL, calls[0].full_url)
        self.assertEqual(len(confirmations), 1)
        self.assertIn("one request; no TTS or retries", confirmations[0])
        self.assertEqual([item["test"] for item in report["tests"]], ["story"])

    def test_story_only_confirmation_decline_makes_no_request(self):
        client = diagnostic.GeminiClient(
            "mock-key",
            opener=lambda *_args, **_kwargs: self.fail("declined story test must not call API"),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client,
                directory,
                confirm=lambda _label: False,
                say=lambda _message: None,
                story_only=True,
            )

        self.assertEqual(client.request_count, 0)
        self.assertEqual(report["requests_made"], 0)
        self.assertEqual([item["test"] for item in report["tests"]], ["story"])

    def test_full_mocked_sequence_uses_five_requests_and_engine_multispeaker_shape(self):
        calls = []

        def opener(request, timeout):
            payload = json.loads(request.data.decode("utf-8"))
            calls.append((request, payload))
            if f"/models/{diagnostic.STORY_MODEL}:" in request.full_url:
                return FakeResponse(story_response())
            return FakeResponse(tts_response())

        client = diagnostic.GeminiClient("mock-key", opener=opener)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(diagnostic, "MIN_TTS_INTERVAL_SECONDS", 0):
                report = diagnostic.run_diagnostics(
                    client, directory, confirm=lambda _label: True, say=lambda _message: None
                )

            self.assertEqual(report["requests_made"], 5)
            self.assertEqual(len(calls), 5)
            self.assertEqual(
                [entry["status"] for entry in report["tests"]],
                ["success"] * 5,
            )
            for entry in report["tests"][1:]:
                self.assertTrue(entry["telephone_conversion_succeeded"])
                self.assertIn("24000 Hz", entry["audio_format"]["original"])
                self.assertIn("8000 Hz", entry["audio_format"]["telephone"])
                self.assertTrue((Path(directory) / entry["audio_file"]).is_file())
                self.assertTrue((Path(directory) / entry["telephone_audio_file"]).is_file())

            multi_payload = calls[-1][1]
            speech = multi_payload["generationConfig"]["speechConfig"]
            self.assertEqual(
                [speaker["speaker"] for speaker in speech["multiSpeakerVoiceConfig"]["speakerVoiceConfigs"]],
                ["Speaker1", "Speaker2"],
            )
            turns = multi_payload["contents"][0]["parts"]
            self.assertEqual([turn["speechMetadata"]["speaker"] for turn in turns], ["Speaker1", "Speaker2"])
            self.assertEqual([turn["text"] for turn in turns], [
                "Inspector, your connection is ready.",
                "Good. Put me through at once.",
            ])

    def test_all_generated_files_and_report_stay_in_requested_output_folder(self):
        client = diagnostic.GeminiClient(
            "test-key",
            opener=lambda *_args, **_kwargs: FakeResponse(story_response()),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = diagnostic.run_diagnostics(
                client, directory, confirm=lambda _label: False, say=lambda _message: None
            )
            report_path = Path(directory) / "test_report.json"
            self.assertEqual(report["requests_made"], 0)
            self.assertTrue(report_path.is_file())
            self.assertTrue(all(Path(item).parent == Path(directory) for item in (
                str(path) for path in Path(directory).iterdir()
            )))

    def test_utility_does_not_import_or_reference_home_assistant_storage(self):
        source_path = Path(diagnostic.__file__)
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported_modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.add(node.module)

        self.assertFalse(any(name.startswith("mystery_phone") for name in imported_modules))
        for home_assistant_path in ("/config/", "/media/asterisk", "/data/"):
            self.assertNotIn(home_assistant_path, source)

    def test_main_reads_key_with_hidden_prompt_without_printing_or_saving_it(self):
        secret = "runtime-only-test-key"
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "diagnostic_output"
            captured = io.StringIO()
            with (
                patch.object(diagnostic, "OUTPUT_DIRECTORY", output_path, create=True),
                patch.object(diagnostic.getpass, "getpass", return_value=secret) as hidden_input,
                patch.object(diagnostic, "_confirm_from_console", return_value=False),
                patch("sys.stdout", captured),
                patch("sys.argv", ["diagnostic.py"]),
            ):
                diagnostic.main()

            self.assertIn("hidden", hidden_input.call_args.args[0])
            self.assertNotIn(secret, captured.getvalue())
            report_text = (output_path / "test_report.json").read_text(encoding="utf-8")
            self.assertNotIn(secret, report_text)

    def test_flash_lite_command_selects_only_the_new_story_test(self):
        with (
            patch.object(diagnostic.getpass, "getpass", return_value="hidden-key"),
            patch.object(
                diagnostic,
                "run_diagnostics",
                return_value={"tests": []},
            ) as run_diagnostics,
            patch("sys.stdout", io.StringIO()),
        ):
            diagnostic.main(["--flash-lite-story-only"])

        self.assertTrue(run_diagnostics.call_args.kwargs["story_only"])
        self.assertEqual(
            run_diagnostics.call_args.kwargs["story_model"],
            diagnostic.FLASH_LITE_STORY_MODEL,
        )
        self.assertEqual(run_diagnostics.call_args.kwargs["story_timeout"], 60)

    def test_full_mystery_commands_select_exact_high_thinking_models(self):
        for option, expected_model in (
            ("--mystery-35-flash-lite", diagnostic.FLASH_LITE_35_STORY_MODEL),
            ("--mystery-31-flash-lite", diagnostic.FLASH_LITE_STORY_MODEL),
        ):
            with self.subTest(option=option), tempfile.TemporaryDirectory() as directory:
                with (
                    patch.object(diagnostic, "OUTPUT_DIRECTORY", Path(directory)),
                    patch.object(diagnostic.getpass, "getpass", return_value="hidden-key"),
                    patch.object(
                        diagnostic,
                        "run_full_mystery_test",
                        return_value={"status": "success"},
                    ) as run_mystery,
                    patch("sys.stdout", io.StringIO()),
                ):
                    diagnostic.main([
                        option,
                        "--theme",
                        "Save Santa and the Mischief Cats",
                        "--difficulty",
                        "1",
                    ])

                self.assertEqual(run_mystery.call_args.args[2], expected_model)
                self.assertEqual(run_mystery.call_args.args[3], 600)
                self.assertEqual(
                    run_mystery.call_args.kwargs["theme"],
                    "Save Santa and the Mischief Cats",
                )
                self.assertEqual(run_mystery.call_args.kwargs["difficulty"], 1)

    def test_multistage_command_selects_three_confirmed_35_flash_lite_stages(self):
        with (
            patch.object(diagnostic.getpass, "getpass", return_value="hidden-key"),
            patch.object(
                diagnostic,
                "run_multistage_mystery_test",
                return_value={"status": "success"},
            ) as run_pipeline,
            patch("sys.stdout", io.StringIO()),
        ):
            diagnostic.main([
                "--multi-stage-mystery-35-flash-lite",
                "--theme",
                "Save Santa and the Mischief Cats",
                "--difficulty",
                "1",
                "--story-timeout-seconds",
                "301",
                "--puzzle-timeout-seconds",
                "302",
                "--script-timeout-seconds",
                "303",
            ])

        self.assertEqual(
            run_pipeline.call_args.args[2],
            diagnostic.FLASH_LITE_35_STORY_MODEL,
        )
        self.assertEqual(
            run_pipeline.call_args.args[3],
            {
                "story_architect": 301,
                "puzzle_designer": 302,
                "radio_drama_writer": 303,
            },
        )
        self.assertEqual(
            run_pipeline.call_args.kwargs["theme"],
            "Save Santa and the Mischief Cats",
        )
        self.assertEqual(run_pipeline.call_args.kwargs["difficulty"], 1)

    def test_story_foundation_command_selects_story_and_editor_stages(self):
        with (
            patch.object(diagnostic.getpass, "getpass", return_value="hidden-key"),
            patch.object(
                diagnostic,
                "run_story_foundation_test",
                return_value={"status": "requires_owner_review"},
            ) as run_foundation,
            patch("sys.stdout", io.StringIO()),
        ):
            diagnostic.main([
                "--story-foundation-35-flash-lite",
                "--theme",
                "Save Santa and the Mischief Cats",
                "--difficulty",
                "1",
                "--story-timeout-seconds",
                "321",
                "--story-editor-timeout-seconds",
                "432",
            ])

        self.assertEqual(
            run_foundation.call_args.args[2],
            diagnostic.FLASH_LITE_35_STORY_MODEL,
        )
        self.assertEqual(
            run_foundation.call_args.args[3],
            {"story_architect": 321, "story_editor": 432},
        )
        self.assertEqual(
            run_foundation.call_args.kwargs["theme"],
            "Save Santa and the Mischief Cats",
        )
        self.assertEqual(run_foundation.call_args.kwargs["difficulty"], 1)

    def test_story_correction_command_uses_source_manifest_and_separate_timeouts(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(diagnostic, "OUTPUT_DIRECTORY", Path(directory)),
                patch.object(diagnostic.getpass, "getpass", return_value="hidden-key"),
                patch.object(
                    diagnostic,
                    "run_story_correction_test",
                    return_value={"status": "requires_owner_review"},
                ) as run_correction,
                patch("sys.stdout", io.StringIO()),
            ):
                diagnostic.main([
                    "--story-correction-35-flash-lite",
                    "--story-bible-manifest",
                    "artifact_manifest_source.json",
                    "--story-timeout-seconds",
                    "321",
                    "--story-editor-timeout-seconds",
                    "432",
                ])

        self.assertEqual(
            run_correction.call_args.args[1],
            Path(directory) / "artifact_manifest_source.json",
        )
        self.assertEqual(
            run_correction.call_args.args[2],
            diagnostic.FLASH_LITE_35_STORY_MODEL,
        )
        self.assertEqual(
            run_correction.call_args.args[3],
            {"story_corrector": 321, "story_editor": 432},
        )

    def test_story_foundation_cli_displays_sanitized_validation_details(self):
        report = {
            "status": "failure",
            "failed_stage": "story_architect",
            "error_category": "invalid_stage_structure",
            "stages": [{
                "stage": "story_architect",
                "validation_details": {
                    "field": "/discovery_sequence/1/discovery_id",
                    "stage": 2,
                    "reason": "identifier_is_ambiguous",
                    "related_stage": 1,
                },
            }],
        }
        captured = io.StringIO()
        with (
            patch.object(diagnostic.getpass, "getpass", return_value="hidden-key"),
            patch.object(
                diagnostic,
                "run_story_foundation_test",
                return_value=report,
            ),
            patch("sys.stdout", captured),
        ):
            diagnostic.main(["--story-foundation-35-flash-lite"])

        self.assertIn(
            "Validation detail: story stage 2, field "
            "/discovery_sequence/1/discovery_id, reason "
            "identifier_is_ambiguous, related stage 1.",
            captured.getvalue(),
        )
        self.assertNotIn("hidden-key", captured.getvalue())


class StoryEditorOnlyTests(unittest.TestCase):
    MODEL = diagnostic.FLASH_LITE_35_STORY_MODEL

    def make_source(self, directory, editor_review=False):
        story = valid_story_bible()
        run_id = "20260101_000000_000000_aaaaaaaa"
        output = Path(directory)
        manifest = diagnostic._new_artifact_manifest(
            run_id, self.MODEL, story["theme"], story["difficulty"]
        )
        filename, digest, _ = diagnostic._save_foundation_artifact(
            output, "story_bible", run_id, story
        )
        diagnostic._register_manifest_artifact(
            manifest, "story_bible", filename, digest,
            "validated_pending_owner_approval",
        )
        manifest["status"] = "failure"
        path = output / f"artifact_manifest_{run_id}.json"
        diagnostic._write_json_atomically(path, manifest)
        return story, path, output / filename

    def run_editor(self, path, opener, confirm=lambda _label: True):
        client = diagnostic.GeminiClient(
            "editor-only-secret", opener=opener,
            clock=FakeClock().clock, sleeper=lambda _s: None,
        )
        return client, diagnostic.run_story_editor_only_test(
            client, path, self.MODEL, 123, confirm, say=lambda _m: None
        )

    def test_editor_schema_has_no_api_array_bounds_but_local_limits_remain(self):
        schema = json.loads(
            diagnostic.STORY_EDITOR_REVIEW_SCHEMA.read_text(encoding="utf-8")
        )
        inspection = diagnostic._inspect_gemini_json_schema(schema)
        self.assertTrue(inspection["valid"])
        self.assertEqual(inspection["unsupported_keywords"], [])
        self.assertEqual(inspection["array_constraint_count"], 0)
        story = valid_story_bible()
        issue = {
            "issue_id": "issue_a", "category": "continuity", "severity": "note",
            "source_paths": ["/case_title"], "related_fact_ids": [],
            "observation": "x", "impact": "y",
        }
        for bad in (
            {"schema_version": 1, "issues": [
                dict(issue, issue_id=f"issue_{n}") for n in range(101)
            ]},
            {"schema_version": 1, "issues": [dict(issue, source_paths=[])]},
        ):
            with self.assertRaises(diagnostic.MysteryStructureError):
                diagnostic._validate_story_editor_review(bad, story)

    def test_editor_only_makes_one_confirmed_request_without_touching_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            story, path, story_file = self.make_source(directory)
            before = (path.read_bytes(), story_file.read_bytes())
            review = {"schema_version": 1, "issues": [{
                "issue_id": "issue_one", "category": "continuity",
                "severity": "minor", "source_paths": ["/case_title"],
                "related_fact_ids": [], "observation": "SECRET-OBSERVATION",
                "impact": "SECRET-IMPACT",
            }]}
            requests = []
            confirmations = []

            def opener(request, timeout):
                requests.append((request, timeout))
                return FakeResponse(full_mystery_response(review))

            client, report = self.run_editor(
                path, opener, lambda label: confirmations.append(label) or True
            )
            self.assertEqual((path.read_bytes(), story_file.read_bytes()), before)
            self.assertEqual(len(requests), 1)
            self.assertEqual(len(confirmations), 1)
            self.assertEqual(requests[0][1], 123)
            payload = json.loads(requests[0][0].data.decode("utf-8"))
            self.assertEqual(
                payload,
                diagnostic._foundation_payload_for_stage(
                    "story_editor", story["theme"], story["difficulty"], story
                ),
            )
            self.assertEqual(report["status"], "requires_owner_review")
            self.assertEqual(report["owner_approval"], "pending")
            self.assertEqual(report["editor_severity_counts"], {"minor": 1})
            new_manifest = json.loads(
                (Path(directory) / report["artifact_manifest_file"]).read_text(
                    encoding="utf-8"
                )
            )
            self.assertNotEqual(new_manifest["run_id"], "20260101_000000_000000_aaaaaaaa")
            self.assertEqual(
                new_manifest["approvals"]["story_bible"]["status"],
                "pending_owner_review",
            )
            entry = new_manifest["artifacts"]["story_editor_review"]
            self.assertEqual(
                entry["dependency_hashes"]["story_bible"],
                new_manifest["artifacts"]["story_bible"]["sha256"],
            )
            saved_report = (Path(directory) / report["report_file"]).read_text(
                encoding="utf-8"
            )
            for private in (
                "SECRET-OBSERVATION", "SECRET-IMPACT", story["case_title"],
                "editor-only-secret",
            ):
                self.assertNotIn(private, saved_report)

    def test_editor_only_rejects_bad_artifacts_before_any_request(self):
        def mutate_manifest(change):
            def apply(path, _story_file):
                manifest = json.loads(path.read_text(encoding="utf-8"))
                change(manifest)
                path.write_text(json.dumps(manifest), encoding="utf-8")
            return apply

        def tamper_story(_path, story_file):
            story_file.write_text(
                story_file.read_text(encoding="utf-8") + " ", encoding="utf-8"
            )

        def invalid_payload(path, story_file):
            envelope = json.loads(story_file.read_text(encoding="utf-8"))
            envelope["payload"]["case_title"] = ""
            story_file.write_text(json.dumps(envelope), encoding="utf-8")
            manifest = json.loads(path.read_text(encoding="utf-8"))
            digest = hashlib.sha256(story_file.read_bytes()).hexdigest()
            manifest["artifacts"]["story_bible"]["sha256"] = digest
            manifest["approvals"]["story_bible"]["story_bible_sha256"] = digest
            path.write_text(json.dumps(manifest), encoding="utf-8")

        def stale(manifest):
            manifest["artifacts"]["story_bible"]["status"] = "stale"
            manifest["artifacts"]["story_bible"]["invalidated_by"] = "story_bible"

        cases = {
            "missing_file": (lambda _p, f: f.unlink(), "story_bible_unreadable"),
            "hash_mismatch": (tamper_story, "story_bible_hash_mismatch"),
            "invalid_story": (invalid_payload, "story_bible_invalid"),
            "stale": (mutate_manifest(stale), "story_bible_not_current"),
            "approved": (
                mutate_manifest(
                    lambda m: m["approvals"]["story_bible"].update(status="rejected")
                ),
                "story_bible_not_current",
            ),
            "wrong_model": (
                mutate_manifest(lambda m: m.update(model="other-model")),
                "source_manifest_mismatch",
            ),
            "bad_manifest": (
                mutate_manifest(lambda m: m.update(thinking_level="low")),
                "source_manifest_invalid",
            ),
        }
        for name, (mutate, reason) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as directory:
                _story, path, story_file = self.make_source(directory)
                mutate(path, story_file)
                requests = []
                with self.assertRaises(diagnostic.ArtifactReuseError) as raised:
                    self.run_editor(
                        path, lambda r, timeout: requests.append(r) or None
                    )
                self.assertEqual(raised.exception.category, reason)
                self.assertEqual(requests, [])

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(diagnostic.ArtifactReuseError):
                self.run_editor(Path(directory) / "missing.json", lambda r, timeout: None)

    def test_editor_only_cancellation_makes_no_request_or_files(self):
        with tempfile.TemporaryDirectory() as directory:
            _story, path, _file = self.make_source(directory)
            names = sorted(p.name for p in Path(directory).iterdir())
            requests = []
            _client, report = self.run_editor(
                path, lambda r, timeout: requests.append(r), lambda _l: False
            )
            self.assertEqual(report["status"], "cancelled")
            self.assertEqual(requests, [])
            self.assertEqual(sorted(p.name for p in Path(directory).iterdir()), names)

    def test_editor_only_http_400_records_sanitised_metadata_without_retry(self):
        body = json.dumps({"error": {
            "status": "INVALID_ARGUMENT",
            "message": "private prompt text at 'generationConfig.responseJsonSchema.properties.issues'",
            "details": [{
                "@type": "type.googleapis.com/google.rpc.ErrorInfo",
                "reason": "API_KEY_INVALID",
            }],
        }}).encode("utf-8")
        requests = []

        def opener(request, timeout):
            requests.append(request)
            raise urllib.error.HTTPError(
                request.full_url, 400, "Bad Request", {}, io.BytesIO(body)
            )

        with tempfile.TemporaryDirectory() as directory:
            story, path, _file = self.make_source(directory)
            _client, report = self.run_editor(path, opener)
            saved = (Path(directory) / report["report_file"]).read_text(
                encoding="utf-8"
            )
            names = [p.name for p in Path(directory).iterdir()]
        self.assertEqual(len(requests), 1)
        self.assertEqual(report["status"], "failure")
        self.assertEqual(report["error_category"], "http_error")
        stage = report["stages"][0]
        self.assertEqual(stage["response_status"], 400)
        self.assertEqual(stage["provider_error"]["provider_status"], "INVALID_ARGUMENT")
        self.assertEqual(
            stage["provider_error"]["schema_field_locations"],
            ["generationConfig.responseJsonSchema.properties.issues"],
        )
        for private in ("private prompt", "editor-only-secret", story["case_title"]):
            self.assertNotIn(private, saved)
        self.assertFalse(any(n.startswith("story_editor_review_") for n in names))

    def test_editor_only_invalid_review_is_quarantined_and_not_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            _story, path, _file = self.make_source(directory)
            bad = {"schema_version": 1, "issues": [{"issue_id": "bad"}]}
            _client, report = self.run_editor(
                path, lambda r, timeout: FakeResponse(full_mystery_response(bad))
            )
            names = [p.name for p in Path(directory).iterdir()]
        self.assertEqual(report["error_category"], "invalid_stage_structure")
        self.assertTrue(report["stages"][0]["rejected_output_file"])
        self.assertFalse(any(n.startswith("story_editor_review_") for n in names))

    def test_editor_only_cli_dispatch_and_validation(self):
        with (
            patch.object(diagnostic.getpass, "getpass", return_value="mock-key"),
            patch.object(diagnostic, "GeminiClient"),
            patch.object(
                diagnostic, "run_story_editor_only_test",
                return_value={"status": "requires_owner_review"},
            ) as runner,
            patch("builtins.print"),
        ):
            diagnostic.main([
                "--story-editor-only-35-flash-lite",
                "--story-bible-manifest", "artifact_manifest_x.json",
            ])
        args = runner.call_args.args
        self.assertEqual(args[1], diagnostic.OUTPUT_DIRECTORY / "artifact_manifest_x.json")
        self.assertEqual(args[2:4], (self.MODEL, 600))
        with patch.object(diagnostic.getpass, "getpass") as key_prompt, patch("builtins.print"):
            for argv in (
                ["--story-editor-only-35-flash-lite"],
                ["--story-bible-manifest", "x.json"],
            ):
                with self.assertRaises(SystemExit):
                    diagnostic.main(argv)
        key_prompt.assert_not_called()


if __name__ == "__main__":
    unittest.main()
