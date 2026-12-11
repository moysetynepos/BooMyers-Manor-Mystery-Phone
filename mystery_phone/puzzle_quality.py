"""Provider-independent puzzle standards and deterministic quality checks."""

import math
import re
from collections import Counter


DIFFICULTY_STANDARDS = {
    1: {
        "name": "Level 1 — Easy",
        "solving_time": "about 30 seconds to 2 minutes",
        "rules": (
            "Accessible adult puzzles that require genuine observation, recognition, "
            "basic reasoning, or deduction. One clear inference from a small set of "
            "useful facts is enough; a short period of thought or simple notes may help. "
            "The complete Level 1 adventure is intended to last up to 30 minutes."
        ),
    },
    2: {
        "name": "Level 2 — Casual",
        "solving_time": "about 1 to 3 minutes",
        "rules": (
            "Straightforward adult deduction, sometimes using two connected reasoning "
            "operations or combining a small amount of information."
        ),
    },
    3: {
        "name": "Level 3 — Moderate",
        "solving_time": "about 2 to 5 minutes",
        "rules": (
            "Several relevant pieces of information, logical relationships, patterns, "
            "and more substantial deductions."
        ),
    },
    4: {
        "name": "Level 4 — Hard",
        "solving_time": "about 3 to 8 minutes",
        "rules": (
            "Multi-step reasoning that combines earlier and current information, with "
            "more complex but fully supported logical relationships."
        ),
    },
    5: {
        "name": "Level 5 — Expert",
        "solving_time": "about 5 to 12 minutes",
        "rules": (
            "Challenging, interconnected reasoning, fair lateral thinking, and careful "
            "attention to multiple clues."
        ),
    },
}

PUZZLE_MECHANISM_TAXONOMY = {
    "witness_contradiction": (
        "Compare character statements and resolve a contradiction using stated facts."
    ),
    "alibi_timeline": (
        "Order spoken events or reconstruct a timeline from stated times and conditions."
    ),
    "telephone_message": (
        "Interpret a spoken telephone message, word association, or audio-compatible wordplay."
    ),
    "coded_telegram": (
        "Use a simple, fully explained cipher or code whose key is available to the player."
    ),
    "sound_or_earlier_detail": (
        "Recognize an audio detail or recall a relevant fact already heard in the story."
    ),
    "cross_stage_deduction": (
        "Combine a necessary earlier-stage clue with current evidence to make a deduction."
    ),
    "logical_elimination": (
        "Eliminate alternatives using explicit constraints or character evidence."
    ),
    "number_conversion": (
        "Recognize a pattern or convert information, including a disclosed telephone-letter mapping."
    ),
    "investigative_discovery": (
        "Infer a meaningful relationship between objects, people, or events."
    ),
}

REASONING_PATTERN_TAXONOMY = {
    "unique_evidence_match": "Select the sole candidate matching one decisive fact.",
    "audio_pattern_recognition": "Recognize a spoken sound or rhythm and match its record.",
    "object_relation_match": "Connect an object's stated condition or relationship to a record.",
    "symbol_transcription": "Apply an explicitly supplied mapping to a spoken sequence of symbols.",
    "word_association_keypad": "Infer a spoken word from clues and convert it with the disclosed telephone keypad.",
    "chronological_ordering": "Derive a sequence by ordering events in time.",
    "two_constraint_elimination": "Combine two independent facts to eliminate alternatives.",
    "cross_character_corroboration": "Combine compatible evidence supplied by different characters.",
    "spatial_assignment": "Assign objects to explicitly numbered positions from several constraints.",
    "testimony_consistency": "Test competing statements against a shared set of facts.",
    "interleaved_sequence": "Separate and continue two alternating sequences from their observed terms.",
    "cross_stage_recall": "Combine an earlier fact with current evidence, with the fact repeated for recovery.",
    "linked_numeric_relations": "Solve a short chain of connected numerical relationships.",
    "timeline_constraint_chain": "Combine temporal order with multiple access or alibi constraints.",
    "constraint_ordering": "Test several linked ordering constraints over a larger set of items.",
    "conditional_truth_grid": "Resolve linked conditions across a small set of alternatives.",
    "multi_property_grid": "Combine several independent relationships to place multiple items.",
    "cross_scene_synthesis": "Synthesize facts from earlier and current scenes to eliminate alternatives.",
    "fair_lateral_reframing": "Recognize a clearly signalled change in how a familiar clue should be interpreted.",
}

TELEPHONE_LETTER_MAPPING = {
    "2": "ABC",
    "3": "DEF",
    "4": "GHI",
    "5": "JKL",
    "6": "MNO",
    "7": "PQRS",
    "8": "TUV",
    "9": "WXYZ",
}

_DIGIT_WORDS = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
)
_SEPARATOR = (
    r"(?:\s*(?:[,;:/\-–—.]\s*(?:(?:and|then|next|followed\s+by)\s*)?"
    r"|\band\b\s*|"
    r"\bthen\b\s*|\bnext\b\s*|\bfollowed\s+by\b\s*|\s+))"
)
_DIGIT_TOKEN_PATTERN = (
    r"(?:[0-9]|" + "|".join(re.escape(word) for word in _DIGIT_WORDS) + r")"
)
_ORDINAL_WORDS = (
    ("first", "1st"),
    ("second", "2nd"),
    ("third", "3rd"),
    ("fourth", "4th"),
)
_AUDIO_SUITABILITY_RULES = (
    (
        "visual_inspection",
        r"\b(?:look at|see|view)\b[^.!?]{0,120}\b(?:picture|image|diagram|screen|map|chart)\b",
        "The dialogue directs the player to inspect visual material instead of supplying the relevant clue aloud.",
        "direct instruction to inspect a picture, image, diagram, screen, map, or chart",
    ),
    (
        "image_only_content",
        r"\b(?:answer|clue|code|number|letter|symbol|word)\b[^.!?]{0,80}\b(?:in|on) the (?:picture|image|diagram|screen)\b",
        "The answer or clue is located in a picture, image, diagram, or screen instead of being given in speech.",
        "answer or clue located in a picture, image, diagram, or screen",
    ),
    (
        "text_formatting",
        r"\b(?:bold|italic(?:ized)?|underlined|highlighted text|font size)\b[^.!?]{0,80}\b(?:answer|clue|code|number|letter|symbol|word)\b|\b(?:answer|clue|code|number|letter|symbol|word)\b[^.!?]{0,80}\b(?:bold|italic(?:ized)?|underlined|highlighted text|font size)\b",
        "The answer or clue depends on visual text formatting rather than spoken information.",
        "reference to bold, italic, underlined, highlighted, or differently sized text",
    ),
    (
        "color_coded_selection",
        r"\b(?:choose|select|follow|use|find|identify)\s+(?:the\s+)?(?:red|blue|green|yellow)\s+(?:circle|square|arrow|line|highlight)\b",
        "The clue requires selecting a color-coded visual mark rather than giving its identifying information aloud.",
        "instruction to select a red, blue, green, or yellow visual mark",
    ),
)


def _sequence_pattern(tokens, word_tokens=False):
    escaped_tokens = [re.escape(token) for token in tokens]
    token_boundary = r"(?<![A-Za-z])" if word_tokens else r"(?<!\d)"
    token_end = r"(?![A-Za-z])" if word_tokens else r"(?!\d)"
    return token_boundary + _SEPARATOR.join(escaped_tokens) + token_end


def proof_contains_answer_digits(proof, answer):
    """Accept an exact answer, ordered digit sequence, or ordered spoken digits."""
    if not isinstance(proof, str) or not re.fullmatch(r"\d{4}", str(answer)):
        return False
    if re.search(r"(?<!\d)" + re.escape(answer) + r"(?!\d)", proof):
        return True
    if re.search(_sequence_pattern(answer), proof, flags=re.IGNORECASE):
        return True
    spoken_digits = [_DIGIT_WORDS[int(digit)] for digit in answer]
    return re.search(
        _sequence_pattern(spoken_digits, word_tokens=True),
        proof,
        flags=re.IGNORECASE,
    ) is not None


def answer_sequence_in_text(text, answer):
    """Detect a complete code sequence without matching isolated answer digits."""
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}", str(answer)):
        return False
    spoken_digits = [_DIGIT_WORDS[int(digit)] for digit in answer]
    patterns = (
        r"(?<!\d)" + re.escape(answer) + r"(?!\d)",
        _sequence_pattern(answer),
        _sequence_pattern(spoken_digits, word_tokens=True),
    )
    direct_context = re.compile(
        r"\b(?:answer|solution|code|dial|enter|key in|correct number|"
        r"four digits|digits?|number is|press|write|record|sequence)\b",
        flags=re.IGNORECASE,
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            context = text[max(0, match.start() - 48): match.end() + 24]
            if direct_context.search(context) or not context.strip() or (
                match.start() == 0 and match.end() == len(text.strip())
            ):
                return True
    return _answer_digits_disclosed_by_position(text, answer, direct_context)


def _digit_value(token):
    normalized = token.casefold()
    if normalized.isdigit():
        return int(normalized) if len(normalized) == 1 else None
    try:
        return _DIGIT_WORDS.index(normalized)
    except ValueError:
        return None


def _answer_digits_disclosed_by_position(text, answer, direct_context):
    if not direct_context.search(text):
        return False
    disclosed = {}
    for index, ordinal_names in enumerate(_ORDINAL_WORDS):
        ordinal = "|".join(re.escape(value) for value in ordinal_names)
        patterns = (
            re.compile(
                rf"\b(?:the\s+)?(?:{ordinal})\s+"
                rf"(?:(?:answer|code)\s+)?digit\s*"
                rf"(?:(?:is|was|equals|equal\s+to)\s*|[:=]\s*)?"
                rf"({_DIGIT_TOKEN_PATTERN})\b",
                flags=re.IGNORECASE,
            ),
            re.compile(
                rf"\b(?:digit|number)\s+(?:{ordinal})\s*"
                rf"(?:(?:is|was|equals|equal\s+to)\s*|[:=]\s*)?"
                rf"({_DIGIT_TOKEN_PATTERN})\b",
                flags=re.IGNORECASE,
            ),
        )
        for pattern in patterns:
            match = pattern.search(text)
            if match:
                disclosed[index] = _digit_value(match.group(1))
                break
    return (
        len(disclosed) == 4
        and all(disclosed[index] == int(digit) for index, digit in enumerate(answer))
    )


def answer_sequence_in_hints(hints, answer):
    """Check individual and cumulative hints without rejecting isolated evidence."""
    if not isinstance(hints, list) or not all(
        isinstance(hint, str) for hint in hints
    ):
        return False
    combined = "\n".join(hints)
    return answer_sequence_in_text(combined, answer)


def _spoken_text(stage):
    turns = stage.get("dialogue_turns")
    if isinstance(turns, list):
        dialogue = " ".join(
            turn.get("text", "")
            for turn in turns
            if isinstance(turn, dict) and isinstance(turn.get("text"), str)
        )
    else:
        speech = stage.get("caller_speech")
        dialogue = speech if isinstance(speech, str) else ""
    recap = stage.get("recap")
    return " ".join(part for part in (dialogue, recap) if isinstance(part, str))


def _audio_suitability_sources(stage):
    turns = stage.get("dialogue_turns")
    if isinstance(turns, list):
        for index, turn in enumerate(turns):
            if isinstance(turn, dict) and isinstance(turn.get("text"), str):
                yield f"dialogue_turns[{index}].text", turn["text"]
    else:
        speech = stage.get("caller_speech")
        if isinstance(speech, str):
            yield "caller_speech", speech

    recap = stage.get("recap")
    if isinstance(recap, str):
        yield "recap", recap

    hints = stage.get("hints")
    if isinstance(hints, list):
        for index, hint in enumerate(hints):
            if isinstance(hint, str):
                yield f"hints[{index}]", hint


def audio_suitability_issues(stage):
    """Return spoiler-safe visual-dependency issues with their source fields."""
    if not isinstance(stage, dict):
        return []
    issues = []
    for field, text in _audio_suitability_sources(stage):
        for rule, pattern, reason, actual in _AUDIO_SUITABILITY_RULES:
            if re.search(pattern, text, flags=re.IGNORECASE):
                issues.append({
                    "rule": rule,
                    "field": field,
                    "reason": reason,
                    "expected": (
                        "all required puzzle information is available through "
                        "spoken dialogue or audio cues"
                    ),
                    "actual": actual,
                })
    return issues


def deterministic_quality_diagnostics(
    case_data,
    difficulty=None,
    reserved_codes=(),
    minimum_distinct_styles=0,
    christmas=False,
    require_dependencies=False,
    require_reasoning_patterns=False,
    check_variety=True,
):
    """Return answer-free diagnostic categories for canonical puzzle-case data."""
    diagnostics = []
    stages = case_data.get("stages") if isinstance(case_data, dict) else None
    if not isinstance(stages, list):
        return ["case_stage_list_invalid"]
    if difficulty is not None and (
        type(difficulty) is not int or difficulty not in DIFFICULTY_STANDARDS
    ):
        diagnostics.append("case_difficulty_invalid")
    if christmas and (difficulty != 1 or len(stages) != 5):
        diagnostics.append("christmas_difficulty_invalid")

    answers = set()
    styles = []
    reasoning_patterns = []
    for index, stage in enumerate(stages, start=1):
        if not isinstance(stage, dict):
            diagnostics.append("stage_structure_invalid")
            continue

        spoken = _spoken_text(stage)
        answer = stage.get("answer")
        if not isinstance(answer, str) or not re.fullmatch(r"\d{4}", answer):
            diagnostics.append("stage_answer_format_invalid")
        else:
            if answer in reserved_codes or answer.endswith(
                ("01", "02", "03", "04", "05")
            ):
                diagnostics.append("stage_answer_reserved")
            if answer in answers:
                diagnostics.append("stage_answer_duplicate")
            answers.add(answer)

            proof = stage.get("solvability_proof")
            if not proof_contains_answer_digits(proof, answer):
                diagnostics.append("stage_solvability_proof_invalid")
            if answer_sequence_in_text(spoken, answer):
                diagnostics.append("stage_answer_revealed")
            if isinstance(proof, str) and answer not in proof:
                stage["solvability_proof"] = (
                    f"{proof.rstrip()} Derived four-digit answer: {answer}."
                )

        style = stage.get("puzzle_style")
        if style not in PUZZLE_MECHANISM_TAXONOMY:
            diagnostics.append("stage_mechanism_invalid")
        else:
            styles.append(style)

        reasoning_pattern = stage.get("reasoning_pattern")
        if reasoning_pattern is not None:
            if reasoning_pattern not in REASONING_PATTERN_TAXONOMY:
                diagnostics.append("stage_reasoning_pattern_invalid")
            else:
                reasoning_patterns.append(reasoning_pattern)
        elif require_reasoning_patterns:
            diagnostics.append("stage_reasoning_pattern_missing")

        hints = stage.get("hints")
        if not isinstance(hints, list) or len(hints) != 3 or not all(
            isinstance(hint, str) and hint.strip() for hint in hints
        ):
            diagnostics.append("stage_hints_invalid")
        else:
            normalized_hints = [" ".join(hint.casefold().split()) for hint in hints]
            if len(set(normalized_hints)) != len(normalized_hints):
                diagnostics.append("stage_hints_not_progressive")
            if (
                isinstance(answer, str)
                and re.fullmatch(r"\d{4}", answer)
                and answer_sequence_in_hints(hints, answer)
            ):
                diagnostics.append("stage_hint_answer_revealed")

        if audio_suitability_issues(stage):
            diagnostics.append("stage_audio_suitability_failed")

        dependencies = stage.get("earlier_clue_dependencies")
        if require_dependencies and not isinstance(dependencies, list):
            diagnostics.append("stage_dependency_metadata_missing")
        elif dependencies is not None:
            if (
                not isinstance(dependencies, list)
                or any(
                    type(dependency) is not int
                    or not 1 <= dependency < index
                    for dependency in dependencies
                )
                or len(set(dependencies)) != len(dependencies)
            ):
                diagnostics.append("stage_dependency_invalid")
        if (
            require_dependencies
            and style == "cross_stage_deduction"
            and not dependencies
        ):
            diagnostics.append("stage_cross_stage_dependency_missing")

    if check_variety and stages and styles:
        counts = Counter(styles)
        if max(counts.values()) > 2:
            diagnostics.append("case_mechanism_repeated")
        minimum = max(
            minimum_distinct_styles,
            min(len(PUZZLE_MECHANISM_TAXONOMY), max(4, math.ceil(len(stages) * 0.6))),
        )
        if len(set(styles)) < minimum:
            diagnostics.append("case_mechanism_variety_insufficient")

    if check_variety and stages and reasoning_patterns:
        counts = Counter(reasoning_patterns)
        if max(counts.values()) > 2:
            diagnostics.append("case_reasoning_pattern_repeated")
        minimum = min(
            len(REASONING_PATTERN_TAXONOMY),
            max(4, math.ceil(len(stages) * 0.6)),
        )
        if len(set(reasoning_patterns)) < minimum:
            diagnostics.append("case_reasoning_pattern_variety_insufficient")

    return list(dict.fromkeys(diagnostics))


def review_diagnostics(review, case_data, difficulty=1, christmas=False):
    """Validate a provider-neutral answer-blind independent-review result."""
    if not isinstance(review, dict) or not isinstance(review.get("stages"), list):
        return ["puzzle_review_schema_invalid"]
    assessments = review["stages"]
    stages = case_data.get("stages") if isinstance(case_data, dict) else None
    if not isinstance(stages, list) or len(assessments) != len(stages):
        return ["puzzle_review_incomplete"]

    required_true = (
        "answer_follows",
        "sufficient_information",
        "unique_solution",
        "explanation_matches",
        "internally_consistent",
        "spoken_only",
        "fair_reasoning",
        "method_discoverable",
        "wording_unambiguous",
        "difficulty_appropriate",
        "hints_progressive",
        "hints_consistent",
        "hints_no_future_information",
        "hints_audio_clear",
        "audio_clear",
        "declared_dependencies_supported",
        "earlier_clues_recoverable",
        "reasoning_pattern_accurate",
        "mechanism_variety_appropriate",
    )
    diagnostics = []
    for index, (assessment, stage) in enumerate(
        zip(assessments, stages), start=1
    ):
        if not isinstance(assessment, dict) or assessment.get("stage") != index:
            diagnostics.append("puzzle_review_stage_missing")
            continue

        answer = assessment.get("answer")
        if not isinstance(answer, str) or not re.fullmatch(r"\d{4}", answer):
            diagnostics.append("puzzle_review_answer_format_invalid")
        elif answer != stage.get("answer"):
            diagnostics.append("puzzle_review_answer_mismatch")
        if not isinstance(assessment.get("independent_reasoning"), str) or not (
            assessment["independent_reasoning"].strip()
        ):
            diagnostics.append("puzzle_review_reasoning_missing")
        alternatives = assessment.get("alternative_answers")
        if not isinstance(alternatives, list):
            diagnostics.append("puzzle_review_schema_invalid")
        elif alternatives:
            diagnostics.append("puzzle_review_unique_solution_failed")

        failed = [
            check
            for check in required_true
            if assessment.get(check) is not True
        ]
        if christmas and index == len(stages) and (
            assessment.get("climax_appropriate") is not True
        ):
            diagnostics.append("puzzle_review_christmas_climax_failed")
        if failed:
            diagnostics.extend(
                f"puzzle_review_{check}_failed" for check in failed
            )
        if assessment.get("too_easy_for_level") is not False:
            diagnostics.append("puzzle_review_difficulty_appropriate_failed")
        if assessment.get("solution_revealed") is not False:
            diagnostics.append("puzzle_review_solution_not_revealed_failed")

        reviewed_difficulty = assessment.get("reviewed_difficulty")
        if type(reviewed_difficulty) is not int or not 1 <= reviewed_difficulty <= 5:
            diagnostics.append("puzzle_review_difficulty_metadata_invalid")
        else:
            allowed = (
                {1, 2}
                if christmas and index == len(stages)
                else {1}
                if christmas
                else {difficulty}
            )
            if reviewed_difficulty not in allowed:
                diagnostics.append("puzzle_review_difficulty_appropriate_failed")

    return list(dict.fromkeys(diagnostics))
