import copy
import json
import unittest
from pathlib import Path

from mystery_phone import engine, puzzle_quality


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "puzzle_quality_benchmark.json"
BENCHMARK = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def passing_assessment(stage, difficulty):
    return {
        "stage": stage["stage"],
        "answer": stage["answer"],
        "independent_reasoning": "The stated evidence supports this conclusion.",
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


class PuzzleQualityBenchmarkTests(unittest.TestCase):
    def test_benchmark_deterministic_cases(self):
        for fixture in BENCHMARK["puzzles"]:
            with self.subTest(puzzle=fixture["id"]):
                diagnostics = puzzle_quality.deterministic_quality_diagnostics(
                    {"stages": [copy.deepcopy(fixture["stage"])]},
                    difficulty=fixture["difficulty"],
                    reserved_codes=engine.RESERVED_CODES,
                    check_variety=False,
                )
                if fixture["expected"] == "accepted":
                    self.assertEqual(diagnostics, [])
                else:
                    self.assertEqual(diagnostics[0], fixture["expected"])

    def test_check_story_free_accepts_retired_control_and_service_codes(self):
        accepted = next(
            fixture
            for fixture in BENCHMARK["puzzles"]
            if fixture["expected"] == "accepted"
        )
        for answer in (
            "1939",
            "1895",
            "1405",
            "0101",
            "0303",
            "9999",
            "8766",
            "8123",
        ):
            with self.subTest(answer=answer):
                stage = copy.deepcopy(accepted["stage"])
                stage["answer"] = answer
                stage["solvability_proof"] = (
                    f"The spoken evidence derives the four-digit answer {answer}."
                )
                diagnostics = puzzle_quality.deterministic_quality_diagnostics(
                    {"stages": [stage]},
                    difficulty=accepted["difficulty"],
                    reserved_codes=engine.RESERVED_CODES,
                    check_variety=False,
                )
                self.assertEqual(diagnostics, [])

    def test_spoken_grid_and_read_aloud_clues_are_audio_suitable(self):
        stage = copy.deepcopy(next(
            fixture["stage"]
            for fixture in BENCHMARK["puzzles"]
            if fixture["id"].startswith("adult-level-1")
        ))
        stage["dialogue_turns"] = [
            {
                "speaker": "Archivist",
                "text": (
                    "I read the plaque and wiring plate aloud, then describe "
                    "the three keypad rows, each column, compass steps, and "
                    "the chart's spoken map grid."
                ),
            }
        ]
        stage["hints"] = [
            "The placard is read aloud before the options are compared.",
            "The top and bottom rows and an underlined heading are described over the telephone.",
            "The classic ABC–WXYZ letter groups are stated for buttons two to nine.",
        ]
        stage["recap"] = (
            "The underlined heading on the diagram is described aloud beside "
            "the map."
        )

        self.assertEqual(puzzle_quality.audio_suitability_issues(stage), [])
        self.assertNotIn(
            "stage_audio_suitability_failed",
            puzzle_quality.deterministic_quality_diagnostics(
                {"stages": [stage]},
                difficulty=1,
                reserved_codes=engine.RESERVED_CODES,
                check_variety=False,
            ),
        )

    def test_visual_inspection_failure_names_its_field_and_plain_reason(self):
        base_stage = copy.deepcopy(next(
            fixture["stage"]
            for fixture in BENCHMARK["puzzles"]
            if fixture["id"].startswith("adult-level-1")
        ))
        cases = (
            (
                "visual_inspection",
                "Look at the blue arrow on the diagram to find the drawer.",
            ),
            ("image_only_content", "The answer is written on the diagram."),
            ("text_formatting", "The answer is the underlined word."),
            ("color_coded_selection", "Select the red square to get the code."),
        )
        for expected_rule, text in cases:
            stage = copy.deepcopy(base_stage)
            stage["dialogue_turns"] = [
                {"speaker": "Witness", "text": text}
            ]
            with self.subTest(rule=expected_rule):
                issue = puzzle_quality.audio_suitability_issues(stage)[0]
                self.assertEqual(issue["rule"], expected_rule)
                self.assertEqual(issue["field"], "dialogue_turns[0].text")
                self.assertTrue(issue["reason"])
                self.assertIn("spoken dialogue or audio cues", issue["expected"])
                self.assertTrue(issue["actual"])

    def test_one_acceptable_benchmark_puzzle_passes_at_each_level(self):
        accepted = [
            fixture
            for fixture in BENCHMARK["puzzles"]
            if fixture["id"].startswith("adult-level-")
        ]
        self.assertEqual({fixture["difficulty"] for fixture in accepted}, {1, 2, 3, 4, 5})
        self.assertEqual(set(puzzle_quality.DIFFICULTY_STANDARDS), {1, 2, 3, 4, 5})
        for fixture in accepted:
            stage = fixture["stage"]
            assessment = passing_assessment(stage, fixture["difficulty"])
            with self.subTest(difficulty=fixture["difficulty"]):
                self.assertEqual(
                    puzzle_quality.review_diagnostics(
                        {"stages": [assessment]},
                        {"stages": [stage]},
                        difficulty=fixture["difficulty"],
                    ),
                    [],
                )

    def test_benchmark_reviewer_rejections(self):
        by_id = {fixture["id"]: fixture for fixture in BENCHMARK["puzzles"]}
        for fixture in BENCHMARK["review_cases"]:
            base = by_id[fixture["puzzle_id"]]
            stage = copy.deepcopy(base["stage"])
            assessment = passing_assessment(stage, base["difficulty"])
            assessment.update(fixture["overrides"])
            with self.subTest(review=fixture["id"]):
                diagnostics = puzzle_quality.review_diagnostics(
                    {"stages": [assessment]},
                    {"stages": [stage]},
                    difficulty=base["difficulty"],
                )
                self.assertEqual(diagnostics[0], fixture["expected"])

        arithmetic = by_id["simplistic-arithmetic-needs-review-rejection"]
        assessment = passing_assessment(
            arithmetic["stage"], arithmetic["difficulty"]
        )
        assessment.update(arithmetic["review_overrides"])
        diagnostics = puzzle_quality.review_diagnostics(
            {"stages": [assessment]},
            {"stages": [arithmetic["stage"]]},
            difficulty=arithmetic["difficulty"],
        )
        self.assertEqual(diagnostics[0], arithmetic["review_failure"])

    def test_mechanism_variety_allows_two_reuses_but_rejects_repetition(self):
        accepted = [
            fixture["stage"]
            for fixture in BENCHMARK["puzzles"]
            if fixture["id"].startswith("adult-level-")
        ]
        varied_twice = [copy.deepcopy(stage) for stage in accepted[:5]]
        varied_twice[4]["puzzle_style"] = "coded_telegram"
        self.assertNotIn(
            "case_mechanism_repeated",
            puzzle_quality.deterministic_quality_diagnostics(
                {"stages": varied_twice},
                difficulty=3,
                reserved_codes=engine.RESERVED_CODES,
            ),
        )

        for stage in accepted[:5]:
            stage["puzzle_style"] = "number_conversion"
        diagnostics = puzzle_quality.deterministic_quality_diagnostics(
            {"stages": accepted[:5]},
            difficulty=3,
            reserved_codes=engine.RESERVED_CODES,
        )
        self.assertIn("case_mechanism_repeated", diagnostics)
        self.assertIn("case_mechanism_variety_insufficient", diagnostics)

    def test_reasoning_pattern_variety_is_tracked_separately_from_mechanism(self):
        stages = [
            copy.deepcopy(fixture["stage"])
            for fixture in BENCHMARK["puzzles"]
            if fixture["id"].startswith("adult-level-")
        ]
        patterns = list(puzzle_quality.REASONING_PATTERN_TAXONOMY)
        for stage, pattern in zip(stages, patterns):
            stage["reasoning_pattern"] = pattern
        self.assertNotIn(
            "case_reasoning_pattern_repeated",
            puzzle_quality.deterministic_quality_diagnostics(
                {"stages": stages},
                difficulty=3,
                reserved_codes=engine.RESERVED_CODES,
                require_reasoning_patterns=True,
            ),
        )

        for stage in stages:
            stage["reasoning_pattern"] = patterns[0]
        diagnostics = puzzle_quality.deterministic_quality_diagnostics(
            {"stages": stages},
            difficulty=3,
            reserved_codes=engine.RESERVED_CODES,
            require_reasoning_patterns=True,
        )
        self.assertIn("case_reasoning_pattern_repeated", diagnostics)
        self.assertIn("case_reasoning_pattern_variety_insufficient", diagnostics)

        stages[0].pop("reasoning_pattern")
        self.assertIn(
            "stage_reasoning_pattern_missing",
            puzzle_quality.deterministic_quality_diagnostics(
                {"stages": stages},
                difficulty=3,
                reserved_codes=engine.RESERVED_CODES,
                require_reasoning_patterns=True,
            ),
        )

    def test_review_rejects_unrecoverable_prior_facts_and_undiscoverable_methods(self):
        fixture = next(
            item for item in BENCHMARK["puzzles"]
            if item["id"].startswith("adult-level-3")
        )
        stage = copy.deepcopy(fixture["stage"])
        assessment = passing_assessment(stage, 3)
        assessment["earlier_clues_recoverable"] = False
        assessment["method_discoverable"] = False
        diagnostics = puzzle_quality.review_diagnostics(
            {"stages": [assessment]},
            {"stages": [stage]},
            difficulty=3,
        )
        self.assertIn("puzzle_review_earlier_clues_recoverable_failed", diagnostics)
        self.assertIn("puzzle_review_method_discoverable_failed", diagnostics)

    def test_proof_formats_keep_order_and_leading_zeroes(self):
        self.assertTrue(puzzle_quality.proof_contains_answer_digits(
            "The digits are zero, zero, one, and two.", "0012"
        ))
        self.assertTrue(puzzle_quality.proof_contains_answer_digits(
            "The digits are 0; 0; 1; and 2.", "0012"
        ))
        for proof in (
            "The digits are zero, one, zero, and two.",
            "The digits are 0, 0, 1.",
            "The number 10012 contains those digits.",
        ):
            with self.subTest(proof=proof):
                self.assertFalse(puzzle_quality.proof_contains_answer_digits(
                    proof, "0012"
                ))

    def test_answer_leak_checks_need_a_complete_reveal_not_individual_digits(self):
        self.assertTrue(puzzle_quality.answer_sequence_in_text(
            "The answer is 4831. Dial 4831 now.", "4831"
        ))
        self.assertFalse(puzzle_quality.answer_sequence_in_text(
            "There are 4 doors, 8 lamps, 3 portraits, and 1 key.", "4831"
        ))
        self.assertFalse(puzzle_quality.answer_sequence_in_text(
            "The witness gave 4, then 8; the second report mentions 3 and 1.", "4831"
        ))
        self.assertTrue(puzzle_quality.answer_sequence_in_text(
            "Enter four, then eight, then three, then one.", "4831"
        ))
        self.assertTrue(puzzle_quality.answer_sequence_in_hints(
            [
                "The first answer digit is four.",
                "The second answer digit is eight.",
                "The third answer digit is three.",
                "The fourth answer digit is one.",
            ],
            "4831",
        ))

    def test_production_hints_reject_current_answer_but_allow_prior_stage_code(self):
        fixture = next(
            item for item in BENCHMARK["puzzles"]
            if item["id"].startswith("adult-level-1")
        )
        stage = copy.deepcopy(fixture["stage"])
        answer = stage["answer"]
        stage["hints"][2] = f"The answer is {answer}; dial it now."

        diagnostics = puzzle_quality.deterministic_quality_diagnostics(
            {"stages": [stage]},
            difficulty=fixture["difficulty"],
            reserved_codes=engine.RESERVED_CODES,
            check_variety=False,
        )

        self.assertIn("stage_hint_answer_revealed", diagnostics)

        digits = [
            puzzle_quality._DIGIT_WORDS[int(digit)]
            for digit in answer
        ]
        stage["hints"] = [
            f"The first answer digit is {digits[0]}; "
            f"the second answer digit is {digits[1]}.",
            f"The third answer digit is {digits[2]}.",
            f"The fourth answer digit is {digits[3]}.",
        ]
        diagnostics = puzzle_quality.deterministic_quality_diagnostics(
            {"stages": [stage]},
            difficulty=fixture["difficulty"],
            reserved_codes=engine.RESERVED_CODES,
            check_variety=False,
        )
        self.assertIn("stage_hint_answer_revealed", diagnostics)

        earlier_answer = next(
            code for code in ("7315", "8426") if code != answer
        )
        stage["hints"][2] = (
            f"Recall the earlier stage's code {earlier_answer} before "
            "comparing the current clues."
        )
        diagnostics = puzzle_quality.deterministic_quality_diagnostics(
            {"stages": [stage]},
            difficulty=fixture["difficulty"],
            reserved_codes=engine.RESERVED_CODES,
            check_variety=False,
        )
        self.assertNotIn("stage_hint_answer_revealed", diagnostics)

    def test_cross_stage_dependencies_are_validated(self):
        stages = []
        for index, fixture in enumerate(
            [
                next(item for item in BENCHMARK["puzzles"] if item["difficulty"] == level)
                for level in range(1, 6)
            ],
            start=1,
        ):
            stage = copy.deepcopy(fixture["stage"])
            stage["stage"] = index
            stage["reasoning_pattern"] = list(
                puzzle_quality.REASONING_PATTERN_TAXONOMY
            )[index - 1]
            stage["earlier_clue_dependencies"] = []
            if index == 5:
                stage["puzzle_style"] = "cross_stage_deduction"
                stage["earlier_clue_dependencies"] = [1, 2]
            stages.append(stage)

        self.assertEqual(
            puzzle_quality.deterministic_quality_diagnostics(
                {"stages": stages},
                difficulty=1,
                reserved_codes=engine.RESERVED_CODES,
                require_dependencies=True,
            ),
            [],
        )
        assessments = [passing_assessment(stage, 1) for stage in stages]
        self.assertEqual(
            puzzle_quality.review_diagnostics(
                {"stages": assessments},
                {"stages": stages},
                difficulty=1,
            ),
            [],
        )

    def test_rotary_phone_mapping_is_explicit_and_standard(self):
        self.assertEqual(puzzle_quality.TELEPHONE_LETTER_MAPPING, {
            "2": "ABC",
            "3": "DEF",
            "4": "GHI",
            "5": "JKL",
            "6": "MNO",
            "7": "PQRS",
            "8": "TUV",
            "9": "WXYZ",
        })


if __name__ == "__main__":
    unittest.main()
