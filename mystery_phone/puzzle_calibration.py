"""Curated difficulty-calibration references and offline reference solvers."""

import itertools
import re

if __package__:
    from . import puzzle_quality
else:
    import puzzle_quality

REASONING_PATTERNS = puzzle_quality.REASONING_PATTERN_TAXONOMY

OWNER_FEEDBACK_CALIBRATION = (
    "Preliminary owner feedback is calibration evidence, not comprehensive "
    "validation: Level 1 animal-leg counting was accessible but repetitive; "
    "Level 2 arrival ordering felt appropriate when the final answer-construction "
    "step was indirect in the clue and clearer in a later hint; Level 3 shelf "
    "deduction worked once comparisons explicitly referred to printed labels, not "
    "physical height; an illustrative Level 4 interconnected-numerical puzzle was "
    "successfully solved, and the owner was happy with its difficulty and solving "
    "experience. The owner thought the Level 5 multi-variable character, room, "
    "and arrival-time format could be enjoyable if correctly constructed, but the "
    "reviewed illustration had contradictory constraints and was not successfully "
    "solved. This is format feedback, not Level 5 puzzle approval; Level 5 actual "
    "difficulty remains unverified. Independently verify every constraint and the "
    "unique solution; complexity must never come at the expense of correctness."
)

def _reference(
    identifier,
    difficulty,
    title,
    mechanism,
    reasoning_pattern,
    dialogue,
    answer,
    reasoning,
    difficulty_rationale,
    hints,
    solver,
    earlier_clues=(),
    recap="",
    owner_feedback=None,
    current_stage=1,
):
    return {
        "id": identifier,
        "title": title,
        "difficulty": difficulty,
        "mechanism": mechanism,
        "reasoning_pattern": reasoning_pattern,
        "dialogue": [
            {"speaker": speaker, "text": text}
            for speaker, text in dialogue
        ],
        "earlier_clues": list(earlier_clues),
        "recap": recap,
        "answer": answer,
        "reasoning": reasoning,
        "difficulty_rationale": difficulty_rationale,
        "hints": list(hints),
        "solver": solver,
        "owner_feedback": owner_feedback,
        "current_stage": current_stage,
    }


POSITIVE_REFERENCES = (
    _reference(
        "easy-sealed-archive-key", 1, "The sealed archive",
        "logical_elimination", "unique_evidence_match",
        [
            ("The Records Clerk", "The archive lock showed no sign of being forced. The returned key had a triangular notch; Iron's notch is square, Copper's is round, and Brass is the remaining key."),
            ("The Operator", "The register lists Brass as three, eight, one, six; Iron as six, two, four, eight; and Copper as four, seven, two, eight."),
        ],
        "3816",
        "The returned key's triangular notch rules out Iron and Copper, leaving Brass. The register associates Brass with 3816, so only that entry fits.",
        "One useful observation removes two named alternatives; the player then identifies the corresponding register entry.",
        [
            "Listen for the detail that distinguishes the returned key.",
            "Compare its notch with the three named keys.",
            "The triangular notch rules out Iron and Copper; use the Brass entry.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["triangular_notch_matches"],
            "candidates": [
                {"answer": "3816", "evidence": ["triangular_notch_matches"]},
                {"answer": "6248", "evidence": ["square_notch"]},
                {"answer": "4728", "evidence": ["round_notch"]},
            ],
        },
    ),
    _reference(
        "easy-east-exchange-pulse", 1, "The exchange pulse",
        "sound_or_earlier_detail", "audio_pattern_recognition",
        [
            ("The Engineer", "The caller tapped the same four-beat signal twice: long, short, short, long."),
            ("The Operator", "The directory records North as short, long, short, long with three, eight, one, six; East as long, short, short, long with four, seven, two, eight; and West as long, short, long, short with six, two, four, eight."),
        ],
        "4728",
        "The repeated signal is long-short-short-long. Only the East entry has that rhythm, and its four digits are 4728.",
        "This asks for a short observation and an exact match, not a long calculation or outside knowledge.",
        [
            "Listen for the detail that was repeated.",
            "Compare the order of the four beats with the directory.",
            "The East record is the only long-short-short-long pattern; use its listed digits.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["rhythm_matches"],
            "candidates": [
                {"answer": "3816", "evidence": ["different_rhythm"]},
                {"answer": "4728", "evidence": ["rhythm_matches"]},
                {"answer": "6248", "evidence": ["different_rhythm"]},
            ],
        },
    ),
    _reference(
        "easy-dry-wax-parcel", 1, "The parcel under the awning",
        "investigative_discovery", "object_relation_match",
        [
            ("The Porter", "Rain reached every parcel left on the loading step, but not the one kept beneath the awning."),
            ("The Clerk", "The inventory says the parcel with dry blue wax was kept beneath the awning. Blue is listed as five, three, eight, six; red as six, two, four, eight; and green as four, seven, two, eight."),
        ],
        "5386",
        "The awning kept one parcel dry. The clerk links dry blue wax to the awning, so the blue parcel is the unique match and its inventory digits are 5386.",
        "The player connects two explicit observations to identify one of three inventory entries.",
        [
            "Which parcel was protected from the rain?",
            "Connect the awning with the condition of the wax.",
            "Dry blue wax marks the parcel beneath the awning; take the blue entry.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["dry_under_awning"],
            "candidates": [
                {"answer": "5386", "evidence": ["dry_under_awning"]},
                {"answer": "6248", "evidence": ["wet_on_step"]},
                {"answer": "4728", "evidence": ["wet_on_step"]},
            ],
        },
    ),
    _reference(
        "casual-arrival-badges", 2, "The lockmaker's queue",
        "alibi_timeline", "chronological_ordering",
        [
            ("The Lockmaker", "Four visitors joined my queue. Nell arrived at eight and wore badge three. Omar arrived at eight-ten and wore badge nine. Pippa arrived at eight-twenty and wore badge six. Rafi arrived at eight-thirty and wore badge two."),
            ("The Operator", "The lockmaker said, 'Names tell me who you are. I wanted this lock to remember when each person joined the queue.'"),
        ],
        "3962",
        "The remark makes arrival time, rather than a name or badge identity, the relevant relationship. Ordering the visitors from earliest to latest gives badges 3, 9, 6, 2, hence 3962.",
        "Two linked operations—recognize the time-based relationship, then order four known badge digits—fit a casual adult challenge.",
        [
            "What does the lockmaker say the lock should remember?",
            "Connect that remark with the four arrival times and badges.",
            "Order the visitors from earliest arrival to latest, then read their badge digits in that order.",
        ],
        {
            "kind": "ordered_items",
            "items": [
                {"name": "Nell", "digit": "3", "minutes_after_eight": 0},
                {"name": "Omar", "digit": "9", "minutes_after_eight": 10},
                {"name": "Pippa", "digit": "6", "minutes_after_eight": 20},
                {"name": "Rafi", "digit": "2", "minutes_after_eight": 30},
            ],
        },
        owner_feedback=(
            "Owner found badge ordering accessible and appropriate; the normal clue "
            "leaves the answer-construction step indirect, with that step available in hint three."
        ),
    ),
    _reference(
        "casual-key-and-witness", 2, "The key and the witness",
        "witness_contradiction", "two_constraint_elimination",
        [
            ("The Inspector", "Mara says the cellar key never left the cabinet. Jules says he carried it into the observatory at eight-oh-two."),
            ("The Caretaker", "The second bell rang at eight. The cabinet seal was intact then; at eight-oh-five the key lay in the passage. The observatory remained locked until nine. The gardener says, 'The key stayed in the cabinet through the second bell at eight.' The register lists Mara's statement with five, eight, two, six; Jules's with seven, three, one, four; and the gardener's with six, four, eight, two."),
        ],
        "6482",
        "Mara's claim conflicts with the key being in the passage at eight-oh-five, and Jules could not enter the observatory at eight-oh-two because it remained locked until nine. The gardener's statement fits the intact seal at eight and the later movement, so the gardener's record is the only one supported by the timeline: 6482.",
        "The player combines two stated constraints, rather than relying on a single conspicuous clue.",
        [
            "Keep the eight o'clock seal check, the later key location, and the observatory's opening time in mind.",
            "Test each account against the eight-oh-five check and the nine o'clock opening.",
            "Mara's claim fails at eight-oh-five; Jules could not enter at eight-oh-two; the gardener's timing fits both checks.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["fits_eight_oclock_check", "fits_later_movement"],
            "candidates": [
                {"answer": "5826", "evidence": []},
                {"answer": "7314", "evidence": []},
                {"answer": "6482", "evidence": ["fits_eight_oclock_check", "fits_later_movement"]},
            ],
        },
    ),
    _reference(
        "casual-open-line-window", 2, "The open line",
        "alibi_timeline", "cross_character_corroboration",
        [
            ("The Switchboard Clerk", "The call came after the second bell but before the third. The west line closed at the second bell."),
            ("The Engineer", "The west door was sealed before the second bell. The east line stayed open until the third bell, but its floor flooded from the second bell onward. North stayed open and dry throughout the interval. The log lists East as eight, three, five, one; West as four, seven, two, eight; and North as nine, one, three, seven."),
        ],
        "9137",
        "Both characters place the call in the same interval. West was sealed before it and East's floor was flooded; North alone was open and dry throughout. The North log entry is 9137.",
        "The player connects a time interval from one character to the line-status facts from another.",
        [
            "Place the call between the two bells first.",
            "Compare that interval with each line's opening and closing times.",
            "North alone was open and dry throughout the interval; use the North log entry.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["open_during_interval", "dry_in_interval"],
            "candidates": [
                {"answer": "8351", "evidence": ["open_during_interval"]},
                {"answer": "4728", "evidence": ["closed_at_second_bell"]},
                {"answer": "9137", "evidence": ["open_during_interval", "dry_in_interval"]},
            ],
        },
    ),
    _reference(
        "moderate-numbered-shelves", 3, "The four shelves",
        "logical_elimination", "spatial_assignment",
        [
            ("The Archivist", "The shelf labels are two, four, seven, and nine. The number printed on the candle's shelf is four. The number printed on the star's shelf is less than the candle's."),
            ("The Curator", "The number printed on the key's shelf is two less than the number printed on the globe's shelf. The selector reads the objects in this order: star, candle, key, globe."),
        ],
        "2479",
        "The key and globe must use either labels 2 and 4 or 7 and 9. Since candle is already on 4, only 7 and 9 remain for that pair. The star is below candle numerically, so it takes 2; the key/globe pair is 7/9. In the stated object order, the labels form 2479.",
        "Several facts interact to assign four objects, but every comparison is explicitly about the printed shelf number, not physical height.",
        [
            "Write down the four printed shelf labels and the two fixed relationships.",
            "Use the key-and-globe difference to find the possible pairs, then account for the candle.",
            "The pair must be 7 and 9; the star is below the candle's number 4, leaving 2. Read star, candle, key, globe.",
        ],
        {
            "kind": "assignment",
            "items": ["star", "candle", "key", "globe"],
            "labels": [2, 4, 7, 9],
            "code_order": ["star", "candle", "key", "globe"],
            "constraints": [
                {"left": {"item": "candle"}, "op": "eq", "right": {"value": 4}},
                {"left": {"item": "star"}, "op": "lt", "right": {"item": "candle"}},
                {"left": {"item": "globe"}, "op": "difference", "right": {"item": "key"}, "value": 2},
            ],
        },
        owner_feedback=(
            "Owner enjoyed the deduction and found the difficulty appropriate after "
            "clarifying that every comparison concerns the number printed on a shelf."
        ),
    ),
    _reference(
        "moderate-witness-consistency", 3, "The three statements",
        "witness_contradiction", "testimony_consistency",
        [
            ("The Operator", "The alarm sounded once while the gallery was locked. Anyone inside would hear it; anyone in the corridor could not."),
            ("The Detective", "Ada says she was inside and heard nothing. Ben says he was in the corridor and heard the alarm. Cora says she was inside and heard it. The sealed attendance book gives Ada as eight, four, one, six; Ben as six, two, four, eight; and Cora as three, seven, five, two."),
        ],
        "3752",
        "Ada's account conflicts with the rule that someone inside would hear the alarm. Ben's account conflicts with the rule that a corridor witness could not hear it. Cora's account is the only one consistent with both her location and what she heard, and her register entry is 3752.",
        "The player applies two shared rules to three statements and must compare both location and reported sound.",
        [
            "Keep both the witness's location and the alarm report in view.",
            "Test each account against what can be heard from inside and from the corridor.",
            "Ada and Ben each contradict one part of the rule; Cora's account is the only one that fits.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["location_matches", "sound_report_matches"],
            "candidates": [
                {"answer": "8416", "evidence": []},
                {"answer": "3752", "evidence": ["location_matches", "sound_report_matches"]},
                {"answer": "6248", "evidence": ["sound_report_matches"]},
            ],
        },
    ),
    _reference(
        "moderate-stage-recall", 3, "The notched key",
        "cross_stage_deduction", "cross_stage_recall",
        [
            ("The Locksmith", "The north cabinet bears a fresh mark from a notched key. Mara says she never opened it; the other two callers each handled a different key."),
            ("The Operator", "The case register gives Mara as six, one, nine, four; Ellis as four, eight, two, six; and Noor as seven, three, one, four."),
        ],
        "6194",
        "Stage two established that Mara held the only key with a notched bow. The current cabinet mark matches that key, so Mara's denial conflicts with the evidence; her uniquely identified register entry is 6194.",
        "The deduction combines an earlier identifying fact with a current physical clue and a current statement.",
        [
            "Recall which caller held the unusual key.",
            "Compare that earlier detail with the mark on the north cabinet.",
            "The current recap repeats that Mara held the notched key; the matching mark contradicts her denial, so use Mara's register entry.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["earlier_key_holder", "current_mark_matches"],
            "candidates": [
                {"answer": "6194", "evidence": ["earlier_key_holder", "current_mark_matches"]},
                {"answer": "4826", "evidence": ["current_mark_matches"]},
                {"answer": "7314", "evidence": []},
            ],
        },
        earlier_clues=[
            {
                "stage": 2,
                "text": "During the first inspection, Mara held the only key with a notched bow.",
            }
        ],
        recap="During the first inspection, Mara held the only key with a notched bow. The mark on the north cabinet matches it.",
        current_stage=3,
    ),
    _reference(
        "hard-linked-numeric-relations", 4, "The brass shutters",
        "cross_stage_deduction", "linked_numeric_relations",
        [
            ("The Engineer", "There are four brass shutters, each with a single digit. In the engraved row, the second is one greater than the first; the third is two greater than the second; the fourth is twice the first."),
            ("The Operator", "The shutters are stored in four cabinets, but the code follows the engraved row from left to right."),
        ],
        "2354",
        "The earlier inspection recorded the first digit as 2. The relationships make the second 3, the third 5, and the fourth 4. Following the engraved row gives 2354.",
        "The player must recover an earlier value, apply three linked relationships, and distinguish the engraved row's order from the cabinet arrangement.",
        [
            "Start with the shutter value recorded in the earlier inspection.",
            "Follow the chain from first to second, second to third, and first to fourth.",
            "Use the earlier first value to derive the next two readings and double it for the last; then follow the engraved row.",
        ],
        {
            "kind": "digit_equations",
            "constraints": [
                {
                    "op": "eq",
                    "left": {"digit": 1},
                    "right": {"op": "add", "args": [{"digit": 0}, 1]},
                },
                {
                    "op": "eq",
                    "left": {"digit": 2},
                    "right": {"op": "add", "args": [{"digit": 1}, 2]},
                },
                {
                    "op": "eq",
                    "left": {"digit": 3},
                    "right": {"op": "mul", "args": [{"digit": 0}, 2]},
                },
                {"op": "eq", "left": {"digit": 0}, "right": {"value": 2}},
            ],
        },
        earlier_clues=[
            {"stage": 2, "text": "The first brass shutter bears the digit two."}
        ],
        recap=(
            "The first brass shutter bears the digit two. The second is one greater "
            "than the first, the third is two greater than the second, and the fourth "
            "is twice the first. Follow the engraved row from left to right."
        ),
        current_stage=4,
        owner_feedback=(
            "The owner successfully solved an illustrative Level 4 puzzle about "
            "interconnected numerical relationships and was happy with its "
            "difficulty and solving experience. This formal calibration reference "
            "is not asserted to be the exact puzzle played."
        ),
    ),
    _reference(
        "hard-timeline-and-access", 4, "The service corridor",
        "logical_elimination", "timeline_constraint_chain",
        [
            ("The Night Clerk", "The missing ledger crossed the service corridor after the second bell, but before the storm siren."),
            ("The Engineer", "The west door was sealed before the second bell. The east door remained open until the siren, but its floor flooded from the second bell onward. The north door was open during the interval and dry throughout it. The route book lists east as four, eight, six, two; north as seven, one, nine, three; and west as six, two, four, eight."),
        ],
        "7193",
        "The clerk fixes the crossing between the second bell and siren. West was already sealed. East stayed open, but was not dry throughout the interval; north was open and dry throughout. Only north meets both the timeline and condition, giving 7193.",
        "Several temporal and route conditions must be combined across two characters; none depends on ambiguous spatial language.",
        [
            "Mark the interval between the second bell and the siren.",
            "Test each door for both access and floor condition during that interval.",
            "West fails access, east fails the dry-floor condition, and north passes both; use the north route entry.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["open_in_interval", "dry_in_interval"],
            "candidates": [
                {"answer": "4862", "evidence": ["open_in_interval"]},
                {"answer": "7193", "evidence": ["open_in_interval", "dry_in_interval"]},
                {"answer": "6248", "evidence": ["dry_in_interval"]},
            ],
        },
    ),
    _reference(
        "hard-three-record-logic", 4, "The three records",
        "witness_contradiction", "conditional_truth_grid",
        [
            ("The Archivist", "Exactly one of the three accounts is true. The key was either in the east cabinet or the west cabinet, never both."),
            ("The Operator", "Mina says, 'The key was east.' Ivo says, 'Mina is wrong.' Jules says, 'Ivo is wrong.' The verified file index gives Mina as seven, one, nine, three; Ivo as four, eight, six, two; Jules as six, two, four, eight."),
        ],
        "4862",
        "If the key were east, Mina would be true, Ivo false, and Jules true—two truths, impossible. Therefore the key was west: Mina is false, Ivo true, Jules false. Exactly one account is true, so Ivo's entry is 4862.",
        "The player tests both possible states, tracks the truth values of linked statements, and uses the exactly-one condition to reject one branch.",
        [
            "Start with the two possible cabinet locations.",
            "For each location, mark which of the three statements becomes true.",
            "East creates two true statements; west creates exactly one, making Ivo's record the consistent one.",
        ],
        {
            "kind": "truth_table",
            "cases": [
                {
                    "assumption": "east",
                    "truth_values": [True, False, True],
                    "accepted": False,
                },
                {
                    "assumption": "west",
                    "truth_values": [False, True, False],
                    "accepted": True,
                },
            ],
            "accepted_answer": "4862",
        },
    ),
    _reference(
        "expert-badge-positions", 5, "The four signal bays",
        "logical_elimination", "multi_property_grid",
        [
            ("The Signal Keeper", "Four badges—two, four, six, and eight—were placed in four bays, read from left to right. Eight was not at either end. Four stood somewhere before two, and six was immediately after four."),
            ("The Operator", "The old inspector added one detail: badge two occupied an even-numbered bay. The keeper swore the exchange had a better memory for the bays than for their owners."),
        ],
        "4682",
        "Badge two must be in bay two or four. If it is in bay two, four must be in bay one and six would have to follow it in the already occupied second bay. So two is in bay four. The four-six pair cannot start in bay two, because eight would then be forced to an end, or bay three, because six would collide with two. The pair must start in bay one, leaving eight in bay three. Reading left to right gives the unique arrangement 4, 6, 8, 2: 4682.",
        "The player must combine position, adjacency, precedence, and endpoint constraints across two speakers, testing a small set of arrangements.",
        [
            "Track which conditions concern an exact position and which concern a relationship between badges.",
            "Place badge two in one of the even bays, then test where the four-six pair can fit.",
            "Bay two for badge two conflicts with the immediately-following six. Put two in bay four; four-six must start at bay one and eight fills bay three.",
        ],
        {
            "kind": "permutation",
            "digits": ["2", "4", "6", "8"],
            "constraints": [
                {"kind": "not_endpoint", "digit": "8"},
                {"kind": "before", "left": "4", "right": "2"},
                {"kind": "immediately_before", "left": "4", "right": "6"},
                {"kind": "position_parity", "digit": "2", "parity": "even"},
            ],
        },
        owner_feedback=(
            "The owner liked the potential of a correctly constructed Level 5 "
            "multi-variable deduction format, but the reviewed illustration had "
            "contradictory constraints and was not successfully solved. This "
            "synthetic reference is formally validated, not human-solved; Level 5 "
            "difficulty remains unverified."
        ),
    ),
    _reference(
        "expert-cross-scene-synthesis", 5, "The lantern and the ledger",
        "cross_stage_deduction", "cross_scene_synthesis",
        [
            ("The Night Watch", "The only lantern was carried on the west stair before the bell. The chart-room clerk said only the person carrying the dry ledger could enter."),
            ("The Clerk", "The chart-room entrant was the lantern carrier. Ada carried the dry ledger but stood on the east stair before the bell; Ben stood on the west stair before the bell but carried a wet notebook; Cora carried the dry ledger and stood on the west stair before the bell. The register gives Ada two, six, four, nine; Ben five, eight, three, seven; and Cora nine, four, seven, two."),
        ],
        "9472",
        "The entrant must be the lantern carrier and the dry-ledger carrier. The earlier clue places the lantern carrier on the west stair before the bell. Ada fails the location condition, Ben fails the access condition, and Cora satisfies both. Her register entry is 9472.",
        "Four pieces of evidence from two earlier scenes and the current register must be integrated; the current recap makes the key earlier facts recoverable.",
        [
            "Keep the lantern's earlier position and the chart-room access rule separate.",
            "The register links the entrant to the lantern carrier; test each person against both earlier facts.",
            "The entrant must be the dry-ledger carrier and match the lantern's west-before-bell location; Ada fails the location, Ben the ledger, and Cora remains.",
        ],
        {
            "kind": "candidate_filter",
            "required_evidence": ["west_before_bell", "dry_ledger_access"],
            "candidates": [
                {"answer": "2649", "evidence": ["dry_ledger_access"]},
                {"answer": "5837", "evidence": ["west_before_bell"]},
                {"answer": "9472", "evidence": ["dry_ledger_access", "west_before_bell"]},
            ],
        },
        earlier_clues=[
            {"stage": 1, "text": "The only lantern was carried on the west stair before the bell."},
            {"stage": 2, "text": "Only the person carrying the dry ledger could enter the chart room."},
        ],
        recap=(
            "The only lantern was carried on the west stair before the bell. Only the person "
            "carrying the dry ledger could enter the chart room. The entrant was the lantern carrier."
        ),
        current_stage=3,
        owner_feedback=(
            "The owner liked the potential of a correctly constructed Level 5 "
            "multi-variable deduction format, but the reviewed illustration had "
            "contradictory constraints and was not successfully solved. This "
            "synthetic reference is formally validated, not human-solved; Level 5 "
            "difficulty remains unverified."
        ),
    ),
    _reference(
        "expert-linked-sequence", 5, "The four relay shutters",
        "cross_stage_deduction", "linked_numeric_relations",
        [
            ("The Engineer", "The four relay shutters are read in the order their signals were heard, not by cabinet position. The first reading is two greater than the second; the third reading is twice the second."),
            ("The Operator", "Earlier, the receiver logged the last signal as four. The four readings together total eighteen."),
        ],
        "5364",
        "The earlier log fixes the fourth reading at 4. If the second reading is x, the first is x+2 and the third is 2x. The total is (x+2)+x+2x+4=18, so x=3. The readings are 5, 3, 6, 4 in signal order: 5364.",
        "The player must recover an earlier endpoint, interpret signal order, connect two relationships through a shared unknown, and use the total to solve the chain before assembling the answer.",
        [
            "Bring the earlier receiver log together with the engineer's two relationships and total.",
            "Call the second reading x, then express the first and third readings using x.",
            "The total becomes four times x plus six, so x is three. Use the first and third relationships to fill the remaining signal positions.",
        ],
        {
            "kind": "digit_equations",
            "constraints": [
                {
                    "op": "eq",
                    "left": {"digit": 0},
                    "right": {"op": "add", "args": [{"digit": 1}, 2]},
                },
                {
                    "op": "eq",
                    "left": {"digit": 2},
                    "right": {"op": "mul", "args": [{"digit": 1}, 2]},
                },
                {"op": "eq", "left": {"digit": 3}, "right": {"value": 4}},
                {
                    "op": "eq",
                    "left": {"op": "sum_digits"},
                    "right": {"value": 18},
                },
            ],
        },
        earlier_clues=[
            {"stage": 2, "text": "The receiver logged the last signal as four."}
        ],
        recap="The receiver logged the last signal as four. The first reading is two above the second, the third is twice the second, and all four total eighteen in signal order.",
        owner_feedback=(
            "The owner liked the potential of a correctly constructed Level 5 "
            "multi-variable deduction format, but the reviewed illustration had "
            "contradictory constraints and was not successfully solved. This "
            "synthetic reference is formally validated, not human-solved; Level 5 "
            "difficulty remains unverified."
        ),
        current_stage=4,
    ),
)


CONTRASTING_FAILURES = (
    {
        "id": "simplistic-arithmetic",
        "dialogue": "There are twelve candles and three more. Add them and dial the total.",
        "reason": "The player follows a one-operation instruction; the answer method is handed over.",
    },
    {
        "id": "direct-answer-leak",
        "dialogue": "The answer is the complete four-digit code. Dial it now.",
        "reason": "Normal clue dialogue states the complete solution.",
    },
    {
        "id": "overexplicit-solution-instruction",
        "dialogue": "Put the four badges in arrival order, then dial those digits in order.",
        "reason": "This gives away the intended construction method instead of letting the player discover it.",
    },
    {
        "id": "ambiguous-spatial-order",
        "dialogue": "The star is on a higher-numbered shelf than the candle.",
        "reason": "Without care, 'higher' may mean physical height or a greater printed label; state which.",
    },
    {
        "id": "audio-incompatible",
        "dialogue": "Look at the five marked squares and choose the one beneath the blue arrow.",
        "reason": "The answer depends on a visual arrangement that is not available in spoken play.",
    },
    {
        "id": "undisclosed-keypad-convention",
        "dialogue": "Convert the name to digits using the usual keypad letters.",
        "reason": "The player must be told the physical telephone's applicable letter mapping.",
    },
    {
        "id": "ambiguous-homophone",
        "dialogue": "The witness says the key was by the quay, and the clue hinges on whether it was a quay or key.",
        "reason": "The spoken distinction is not reliably audible and is not clarified by context.",
    },
    {
        "id": "missing-information",
        "dialogue": "Only the key used by the witness could open the cabinet.",
        "reason": "The witness and the key are not identified, so the clue does not determine an answer.",
    },
    {
        "id": "multiple-solutions",
        "dialogue": "The route was open before the storm, and both east and north were open then.",
        "reason": "Two alternatives satisfy the available condition.",
    },
    {
        "id": "contradictory-constraints",
        "dialogue": "The same badge must occupy both the first and fourth bay, and no badge may move.",
        "reason": "No arrangement satisfies the stated constraints.",
    },
    {
        "id": "confusing-language",
        "dialogue": "Place the not-later-before-door visitor after the second not-closed bell.",
        "reason": "The difficulty comes from tangled wording rather than a fair deduction.",
    },
    {
        "id": "repeated-instance",
        "dialogue": "Count the legs of a snowman, penguin, cat, and spider to assemble a code.",
        "reason": "One accessible recognition puzzle may work, but repeating it or merely swapping creatures is not genuine mechanism variety.",
    },
)


def _expression_value(expression, digits):
    if isinstance(expression, int):
        return expression
    if not isinstance(expression, dict):
        raise ValueError("Invalid calibration expression.")
    if "value" in expression:
        return expression["value"]
    if "digit" in expression:
        return digits[expression["digit"]]
    if expression.get("op") == "sum_digits":
        return sum(digits)
    operation = expression.get("op")
    arguments = [_expression_value(item, digits) for item in expression["args"]]
    if operation == "add":
        return sum(arguments)
    if operation == "sub" and len(arguments) == 2:
        return arguments[0] - arguments[1]
    if operation == "mul":
        result = 1
        for value in arguments:
            result *= value
        return result
    raise ValueError("Unsupported calibration expression.")


def _assignment_value(operand, assignment):
    if "item" in operand:
        return assignment[operand["item"]]
    return operand["value"]


def solve_reference_model(reference):
    """Enumerate the explicitly authored finite model for one positive example."""
    model = reference["solver"]
    kind = model["kind"]
    if kind == "candidate_filter":
        required = set(model["required_evidence"])
        return [
            candidate["answer"]
            for candidate in model["candidates"]
            if required.issubset(candidate["evidence"])
        ]
    if kind == "ordered_items":
        solutions = []
        expected_times = sorted(
            item["minutes_after_eight"] for item in model["items"]
        )
        for order in itertools.permutations(model["items"]):
            if [
                item["minutes_after_eight"] for item in order
            ] == expected_times:
                solutions.append("".join(item["digit"] for item in order))
        return solutions
    if kind == "assignment":
        solutions = []
        items = model["items"]
        for labels in itertools.permutations(model["labels"]):
            assignment = dict(zip(items, labels))
            valid = True
            for constraint in model["constraints"]:
                left = _assignment_value(constraint["left"], assignment)
                right = _assignment_value(constraint["right"], assignment)
                operation = constraint["op"]
                if operation == "eq":
                    valid &= left == right
                elif operation == "lt":
                    valid &= left < right
                elif operation == "gt":
                    valid &= left > right
                elif operation == "difference":
                    valid &= left - right == constraint["value"]
                else:
                    raise ValueError("Unsupported assignment constraint.")
            if valid:
                solutions.append(
                    "".join(
                        str(assignment[item])
                        for item in model["code_order"]
                    )
                )
        return solutions
    if kind == "digit_equations":
        solutions = []
        for value in range(10000):
            answer = f"{value:04d}"
            digits = [int(digit) for digit in answer]
            if all(
                _expression_value(constraint["left"], digits)
                == _expression_value(constraint["right"], digits)
                for constraint in model["constraints"]
            ):
                solutions.append(answer)
        return solutions
    if kind == "permutation":
        solutions = []
        for arrangement in itertools.permutations(model["digits"]):
            positions = {
                digit: index + 1 for index, digit in enumerate(arrangement)
            }
            valid = True
            for constraint in model["constraints"]:
                kind = constraint["kind"]
                if kind == "not_endpoint":
                    valid &= positions[constraint["digit"]] not in {1, 4}
                elif kind == "before":
                    valid &= positions[constraint["left"]] < positions[constraint["right"]]
                elif kind == "immediately_before":
                    valid &= (
                        positions[constraint["right"]]
                        == positions[constraint["left"]] + 1
                    )
                elif kind == "position_parity":
                    parity = positions[constraint["digit"]] % 2
                    valid &= parity == (0 if constraint["parity"] == "even" else 1)
                else:
                    raise ValueError("Unsupported permutation constraint.")
            if valid:
                solutions.append("".join(arrangement))
        return solutions
    if kind == "truth_table":
        accepted = [
            row["accepted"] and sum(row["truth_values"]) == 1
            for row in model["cases"]
        ]
        return (
            [model["accepted_answer"]]
            if sum(accepted) == 1
            else []
        )
    raise ValueError(f"Unsupported calibration solver: {kind}")


def validate_positive_references():
    """Check all authored reference models and core prompt data invariants."""
    errors = []
    identifiers = set()
    answer_codes = set()
    level_counts = {level: 0 for level in range(1, 6)}
    for reference in POSITIVE_REFERENCES:
        identifier = reference["id"]
        if identifier in identifiers:
            errors.append(f"{identifier}: duplicate identifier")
        identifiers.add(identifier)
        if reference["difficulty"] not in range(1, 6):
            errors.append(f"{identifier}: invalid difficulty")
        else:
            level_counts[reference["difficulty"]] += 1
        if not re.fullmatch(r"\d{4}", reference["answer"]):
            errors.append(f"{identifier}: answer is not four digits")
        if reference["answer"] in answer_codes:
            errors.append(f"{identifier}: duplicate reference answer")
        answer_codes.add(reference["answer"])
        if reference["mechanism"] not in puzzle_quality.PUZZLE_MECHANISM_TAXONOMY:
            errors.append(f"{identifier}: unsupported mechanism")
        if reference["reasoning_pattern"] not in REASONING_PATTERNS:
            errors.append(f"{identifier}: unsupported reasoning pattern")
        if len(reference["hints"]) != 3:
            errors.append(f"{identifier}: must have three hints")
        if len({
            " ".join(hint.casefold().split())
            for hint in reference["hints"]
        }) != 3:
            errors.append(f"{identifier}: hints must be distinct")
        if puzzle_quality.proof_contains_answer_digits(
            " ".join(reference["hints"]), reference["answer"]
        ):
            errors.append(f"{identifier}: hints reveal the complete answer")
        if not isinstance(reference["dialogue"], list) or not reference["dialogue"] or any(
            not isinstance(turn, dict)
            or not isinstance(turn.get("speaker"), str)
            or not turn["speaker"].strip()
            or not isinstance(turn.get("text"), str)
            or not turn["text"].strip()
            for turn in reference["dialogue"]
        ):
            errors.append(f"{identifier}: dialogue is empty")
        solutions = solve_reference_model(reference)
        if solutions != [reference["answer"]]:
            errors.append(
                f"{identifier}: exhaustive model returned {solutions!r}"
            )
        for earlier in reference["earlier_clues"]:
            if not 1 <= earlier["stage"] < reference["current_stage"]:
                errors.append(f"{identifier}: invalid earlier stage reference")
            if not earlier["text"] or earlier["text"] not in reference["recap"]:
                errors.append(
                    f"{identifier}: earlier fact is not repeated in current recap"
                )
        if reference["earlier_clues"] and not reference["recap"]:
            errors.append(f"{identifier}: earlier clue has no recovery recap")
    for level, count in level_counts.items():
        if count != 3:
            errors.append(f"Level {level}: expected three positive references")
    return errors


def _review_visible_reference_text(reference):
    return " ".join(
        [
            reference["title"],
            reference["mechanism"],
            reference["reasoning_pattern"],
            reference["difficulty_rationale"],
            *(turn["text"] for turn in reference["dialogue"]),
            *(item["text"] for item in reference["earlier_clues"]),
            reference["recap"],
            *reference["hints"],
        ]
    )


def selected_references(
    difficulty,
    rng,
    excluded_answers=(),
    for_review=False,
    allowed_levels=range(1, 6),
):
    """Return one sample per level plus a second sample at the requested level."""
    excluded = set(excluded_answers)
    selected = []
    for level in allowed_levels:
        available = [
            reference
            for reference in POSITIVE_REFERENCES
            if reference["difficulty"] == level
            and reference["answer"] not in excluded
        ]
        if for_review:
            available = [
                reference
                for reference in available
                if not any(
                    puzzle_quality.proof_contains_answer_digits(
                        _review_visible_reference_text(reference),
                        answer,
                    )
                    for answer in excluded
                )
            ]
        required = 2 if level == difficulty else 1
        selected.extend(rng.sample(available, min(required, len(available))))
    rng.shuffle(selected)
    if for_review:
        return [
            {
                **{
                    key: value
                    for key, value in reference.items()
                    if key not in {"answer", "reasoning", "solver"}
                },
                "calibration_note": (
                    "Validated reference only; not part of the candidate case. "
                    "Its private answer and proof are withheld from this review."
                ),
            }
            for reference in selected
        ]
    return selected


def prompt_calibration_block(
    difficulty,
    rng,
    excluded_answers=(),
    for_review=False,
    allowed_levels=range(1, 6),
):
    references = selected_references(
        difficulty,
        rng,
        excluded_answers=excluded_answers,
        for_review=for_review,
        allowed_levels=allowed_levels,
    )
    lines = [
        "VALIDATED DIFFICULTY CALIBRATION REFERENCES",
        "These synthetic examples are separate from the candidate adventure. "
        "Learn the reasoning depth, not the wording, characters, objects, values, "
        "or answer-construction sequence. Do not copy or lightly reskin them.",
        OWNER_FEEDBACK_CALIBRATION,
    ]
    for reference in references:
        lines.extend([
            f"\n[{reference['difficulty']} — {reference['title']}]",
            "Player-visible dialogue:",
        ])
        lines.extend(
            f"{turn['speaker']}: {turn['text']}"
            for turn in reference["dialogue"]
        )
        if reference["earlier_clues"]:
            lines.append(
                "Earlier information: "
                + " ".join(
                    f"Stage {clue['stage']}: {clue['text']}"
                    for clue in reference["earlier_clues"]
                )
            )
            lines.append(f"Recoverable current recap: {reference['recap']}")
        lines.append(
            f"Mechanism: {reference['mechanism']}; reasoning pattern: "
            f"{reference['reasoning_pattern']}."
        )
        if not for_review:
            lines.extend([
                f"Validated solution: {reference['answer']}.",
                f"Complete reasoning: {reference['reasoning']}",
            ])
        else:
            lines.append(reference["calibration_note"])
        lines.append(
            f"Why this level: {reference['difficulty_rationale']}"
        )
        lines.append(
            "Progressive hints: "
            + " | ".join(reference["hints"])
        )
    lines.extend([
        "\nReject these failure patterns:",
        *(
            f"- {failure['id']}: {failure['dialogue']} "
            f"Why it fails: {failure['reason']}"
            for failure in CONTRASTING_FAILURES
        ),
    ])
    return "\n".join(lines)


def reference_prompt_size(difficulty, rng):
    """Return deterministic UTF-8 size for the production calibration block."""
    block = prompt_calibration_block(difficulty, rng)
    return {"characters": len(block), "utf8_bytes": len(block.encode("utf-8"))}
