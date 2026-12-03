import json
import random
import unittest

from mystery_phone import engine, puzzle_calibration, puzzle_quality


class PuzzleCalibrationTests(unittest.TestCase):
    def test_reference_bank_has_at_least_three_exhaustively_unique_examples_per_level(self):
        references = puzzle_calibration.POSITIVE_REFERENCES
        self.assertEqual(len(references), 18)
        self.assertEqual(
            {level: sum(item["difficulty"] == level for item in references)
             for level in range(1, 6)},
            {1: 3, 2: 4, 3: 5, 4: 3, 5: 3},
        )
        self.assertEqual(puzzle_calibration.validate_positive_references(), [])
        self.assertEqual(len({item["answer"] for item in references}), 18)
        for reference in references:
            with self.subTest(reference=reference["id"]):
                self.assertEqual(
                    puzzle_calibration.solve_reference_model(reference),
                    [reference["answer"]],
                )
                self.assertIn(reference["mechanism"], puzzle_quality.PUZZLE_MECHANISM_TAXONOMY)
                self.assertEqual(len(reference["hints"]), 3)
                self.assertNotIn(reference["answer"], engine.RESERVED_CODES)
                self.assertFalse(reference["answer"].endswith(
                    ("01", "02", "03", "04", "05")
                ))

    def test_editorial_prose_audit_is_complete_and_matches_player_visible_facts(self):
        references_by_id = {
            reference["id"]: reference
            for reference in puzzle_calibration.POSITIVE_REFERENCES
        }
        self.assertEqual(
            set(puzzle_calibration.EDITORIAL_PROSE_AUDIT),
            set(references_by_id),
        )
        for identifier, audit in puzzle_calibration.EDITORIAL_PROSE_AUDIT.items():
            reference = references_by_id[identifier]
            with self.subTest(reference=identifier):
                self.assertEqual(
                    audit["independent_solution"],
                    reference["answer"],
                )
                self.assertEqual(
                    puzzle_calibration.solve_reference_model(reference),
                    [audit["independent_solution"]],
                )
                self.assertTrue(audit["derivation"])
                self.assertTrue(audit["method"])
                visible_text = " ".join(
                    [
                        *(turn["text"] for turn in reference["dialogue"]),
                        *(item["text"] for item in reference["earlier_clues"]),
                        reference["recap"],
                    ]
                )
                for fact in audit["visible_facts"]:
                    self.assertIn(fact, visible_text)

    def test_models_use_exhaustive_enumeration_for_interconnected_examples(self):
        exhaustive = [
            reference
            for reference in puzzle_calibration.POSITIVE_REFERENCES
            if reference["solver"]["kind"] in {
                "assignment",
                "digit_equations",
                "permutation",
                "multi_variable_grid",
                "ordered_constraints",
                "timeline_order",
                "truth_statements",
            }
        ]
        self.assertGreaterEqual(len(exhaustive), 9)
        for reference in exhaustive:
            with self.subTest(reference=reference["id"]):
                self.assertEqual(
                    puzzle_calibration.solve_reference_model(reference),
                    [reference["answer"]],
                )

    def test_references_do_not_use_private_evidence_tags_or_precomputed_truth_rows(self):
        solver_kinds = {
            reference["solver"]["kind"]
            for reference in puzzle_calibration.POSITIVE_REFERENCES
        }
        self.assertNotIn("candidate_filter", solver_kinds)
        self.assertNotIn("truth_table", solver_kinds)

    def test_contrasting_failures_cover_common_rejection_categories(self):
        failure_ids = {
            failure["id"]
            for failure in puzzle_calibration.CONTRASTING_FAILURES
        }
        self.assertTrue({
            "simplistic-arithmetic",
            "direct-answer-leak",
            "overexplicit-solution-instruction",
            "ambiguous-spatial-order",
            "missing-information",
            "multiple-solutions",
            "contradictory-constraints",
            "confusing-language",
            "repeated-instance",
        }.issubset(failure_ids))

    def test_review_calibration_is_answer_blind_and_excludes_candidate_answers(self):
        candidate_answers = [item["answer"] for item in puzzle_calibration.POSITIVE_REFERENCES]
        selected = puzzle_calibration.selected_references(
            3,
            random.Random(7),
            excluded_answers=candidate_answers,
            for_review=True,
        )
        self.assertEqual(selected, [])

        review_block = puzzle_calibration.prompt_calibration_block(
            3,
            random.Random(8),
            excluded_answers=["7314", "0007", "3816"],
            for_review=True,
        )
        self.assertIn("private answer and proof are withheld", review_block)
        self.assertNotIn("solver", review_block)
        self.assertNotIn("Complete reasoning:", review_block)
        for answer in ("7314", "0007", "3816"):
            self.assertFalse(
                puzzle_quality.proof_contains_answer_digits(review_block, answer)
            )

    def test_prompt_subset_spans_levels_and_biases_extra_example_to_selected_level(self):
        selected = puzzle_calibration.selected_references(
            4, random.Random(31)
        )
        self.assertEqual(
            {item["difficulty"] for item in selected},
            {1, 2, 3, 4, 5},
        )
        self.assertEqual(sum(item["difficulty"] == 4 for item in selected), 2)
        self.assertEqual(len(selected), 6)

        christmas = puzzle_calibration.selected_references(
            1, random.Random(32), allowed_levels=(1, 2)
        )
        self.assertEqual(
            {item["difficulty"] for item in christmas},
            {1, 2},
        )
        self.assertEqual(len(christmas), 3)

    def test_reference_examples_and_order_are_not_fixed(self):
        first = [
            item["id"]
            for item in puzzle_calibration.selected_references(
                3, random.Random(1)
            )
        ]
        second = [
            item["id"]
            for item in puzzle_calibration.selected_references(
                3, random.Random(2)
            )
        ]
        self.assertNotEqual(first, second)

    def test_owner_feedback_and_prompt_size_are_reportable_without_api_calls(self):
        self.assertIn("Level 1 animal-leg counting", puzzle_calibration.OWNER_FEEDBACK_CALIBRATION)
        self.assertIn("successfully solved", puzzle_calibration.OWNER_FEEDBACK_CALIBRATION)
        self.assertIn("contradictory constraints", puzzle_calibration.OWNER_FEEDBACK_CALIBRATION)
        self.assertIn("Level 5 actual difficulty", puzzle_calibration.OWNER_FEEDBACK_CALIBRATION)
        self.assertIn("correctness", puzzle_calibration.OWNER_FEEDBACK_CALIBRATION)
        measured = puzzle_calibration.reference_prompt_size(3, random.Random(44))
        self.assertGreater(measured["characters"], 5000)
        self.assertLess(measured["utf8_bytes"], 30000)


if __name__ == "__main__":
    unittest.main()
