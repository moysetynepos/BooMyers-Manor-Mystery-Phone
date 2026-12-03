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
            "kind": "attribute_match",
            "required_attributes": {"notch": "triangular"},
            "candidates": [
                {"answer": "3816", "attributes": {"notch": "triangular"}},
                {"answer": "6248", "attributes": {"notch": "square"}},
                {"answer": "4728", "attributes": {"notch": "round"}},
            ],
        },
    ),
    _reference(
        "easy-east-exchange-pulse", 1, "The exchange pulse",
        "sound_or_earlier_detail", "symbol_transcription",
        [
            ("The Engineer", "On this test line a short tap means one and a long tap means two. The caller sent four taps: short, long, long, short. I heard the same burst twice, so I know I did not miscount."),
            ("The Operator", "The test lock records the tap values in the order they were heard."),
        ],
        "1221",
        "Apply the spoken convention to the four taps in order: short is 1, long is 2, long is 2, and short is 1. The repeated burst confirms the observed sequence.",
        "The player notices a repeated audio pattern and applies one explicitly supplied symbol-to-digit convention; no candidate register lookup or outside knowledge is needed.",
        [
            "The caller repeated one four-tap burst.",
            "Use the test line's short/long convention on each tap.",
            "Give each tap its mapped value, then keep the four values in the original order.",
        ],
        {
            "kind": "symbol_transcription",
            "symbols": ["short", "long", "long", "short"],
            "symbol_to_digit": {"short": "1", "long": "2"},
        },
    ),
    _reference(
        "easy-dry-wax-parcel", 1, "The parcel under the awning",
        "telephone_message", "word_association_keypad",
        [
            ("The Porter", "Four letters name the moving air that bends garden branches, fills a sail, and carries a kite. Not a gust—that is one sudden burst. You can feel it through an open window, but you cannot see it."),
            ("The Operator", "The lockmaker said his four-letter answer uses the letter groups printed on the telephone instruction card. That card is beside the handset."),
        ],
        "9463",
        "The clues point to WIND. Using the supplied telephone mapping, W maps to 9, I to 4, N to 6, and D to 3, giving 9463.",
        "The player infers a familiar four-letter word from several compatible clues, then applies the disclosed physical telephone keypad mapping. This is an accessible two-step recognition and conversion puzzle, not a candidate/register match.",
        [
            "Think of a four-letter thing you can feel but cannot see.",
            "The sail and kite clues point to the same natural force; convert its letters using the instruction card.",
            "The word is WIND; use the card's letter groups from left to right, one letter at a time.",
        ],
        {
            "kind": "keypad_word",
            "word": "WIND",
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
            ("The Caretaker", "I locked the key in the cabinet at seven-fifty-five. Its seal was still intact at eight, and at eight-oh-five the key lay in the passage. The observatory stayed locked until nine. The gardener says, 'The key was still in the cabinet at eight.' Only the statement consistent with the timeline identifies the dial entry. The register lists Mara's statement with five, eight, two, six; Jules's with seven, three, one, four; and the gardener's with six, four, eight, two."),
        ],
        "6482",
        "The key was in the cabinet at eight because it had been locked there and the seal remained intact. Mara's claim that it never left the cabinet is contradicted by its being in the passage at eight-oh-five. Jules could not have carried it into a room that remained locked until nine. The gardener's statement about eight is the only one consistent with the timeline, giving 6482.",
        "The player checks three accounts against two time-dependent facts: a later location and a locked destination. The dialogue gives the timeline; no private evidence labels are needed.",
        [
            "Keep the eight o'clock seal check, the later key location, and the observatory's opening time in mind.",
            "Test each account against the eight-oh-five check and the nine o'clock opening.",
            "Mara's claim fails at eight-oh-five; Jules could not enter at eight-oh-two; the gardener's timing fits both checks.",
        ],
        {
            "kind": "witness_timeline",
            "key_location_at_eight": "cabinet",
            "key_location_at_eight_oh_five": "passage",
            "observatory_open_at_eight_oh_two": False,
            "claims": [
                {
                    "answer": "5826",
                    "kind": "remained_in_location_until",
                    "location": "cabinet",
                    "until": "eight_oh_five",
                },
                {
                    "answer": "7314",
                    "kind": "was_in_locked_room",
                    "room": "observatory",
                    "time": "eight_oh_two",
                },
                {
                    "answer": "6482",
                    "kind": "location_at",
                    "location": "cabinet",
                    "time": "eight",
                },
            ],
        },
    ),
    _reference(
        "casual-open-line-window", 2, "The open line",
        "alibi_timeline", "cross_character_corroboration",
        [
            ("The Switchboard Clerk", "The call came after the second bell but before the third. The west line closed at the second bell."),
            ("The Engineer", "The west door was sealed before the second bell. The east line stayed open until the third bell, but its floor flooded from the second bell onward. North stayed open and dry throughout the interval. The route book's return number is the code logged beside the route that carried the call. It lists East as eight, three, five, one; West as four, seven, two, eight; and North as nine, one, three, seven."),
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
            "kind": "route_selection",
            "requirements": {"open_during_interval": True, "dry_during_interval": True},
            "routes": [
                {"answer": "8351", "open_during_interval": True, "dry_during_interval": False},
                {"answer": "4728", "open_during_interval": False, "dry_during_interval": True},
                {"answer": "9137", "open_during_interval": True, "dry_during_interval": True},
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
        "number_conversion", "interleaved_sequence",
        [
            ("The Engineer", "The call-box clapper sent six readings: one, nine, two, seven, three, five. The maker said two separate counters drove the clapper: one steadily increases, the other steadily decreases. Their readings alternate, and both counters keep the same step each time."),
            ("The Operator", "The answer is the next four clapper readings in their original alternating order."),
        ],
        "4351",
        "Read the odd positions as one increasing counter: 1, 2, 3, then 4, 5. Read the even positions as the other decreasing counter: 9, 7, 5, then 3, 1. Alternating the next four values gives 4, 3, 5, 1.",
        "The player must notice that the six terms are two interwoven sequences, infer each constant step from multiple terms, and continue them in the original alternating order.",
        [
            "The maker mentions two counters rather than one sequence.",
            "Separate odd-position readings from even-position readings and compare their changes.",
            "The odd-position counter rises by one and the even-position counter falls by two; alternate their next values.",
        ],
        {
            "kind": "interleaved_sequence",
            "sequence": [1, 9, 2, 7, 3, 5],
            "odd_step": 1,
            "even_step": -2,
            "next_count": 4,
        },
    ),
    _reference(
        "moderate-stage-recall", 3, "The notched key",
        "cross_stage_deduction", "cross_stage_recall",
        [
            ("The Inspector", "Four visitors wore numbered badges: Ada wore six, Bram wore three, Cora wore eight, and Dara wore two. The lockmaker said his four wheels remember the order people reached the desk, not their names."),
            ("The Desk Clerk", "Dara arrived after Bram. Cora was neither first nor last. Ada arrived before Dara. Bram was not first, and Cora was not the second arrival."),
        ],
        "6382",
        "The earlier clue fixes Ada before Cora. Cora cannot be first, second, or last, so she must be third. Ada must be first or second. If Ada were second, Bram could not be first and Dara could not be after Bram; therefore Ada is first, Bram second, and Dara fourth. Reading badges in arrival order gives 6, 3, 8, 2.",
        "The player combines one recoverable earlier ordering fact with several current ordering constraints, eliminates candidate positions, and then converts the unique order into badge digits.",
        [
            "The earlier scene established an order between Ada and Cora; the lockmaker's remark makes the order relevant.",
            "Cora is not first, second, or last. Place her before assigning the other arrivals.",
            "Cora must be third; Ada is first, Bram second, and Dara fourth. Read their badges in that order.",
        ],
        {
            "kind": "timeline_order",
            "people": [
                {"name": "Ada", "digit": "6"},
                {"name": "Bram", "digit": "3"},
                {"name": "Cora", "digit": "8"},
                {"name": "Dara", "digit": "2"},
            ],
            "constraints": [
                {"kind": "before", "first": "Ada", "second": "Cora"},
                {"kind": "after", "first": "Dara", "second": "Bram"},
                {"kind": "not_endpoint", "person": "Cora"},
                {"kind": "before", "first": "Ada", "second": "Dara"},
                {"kind": "not_first", "person": "Bram"},
                {"kind": "not_position", "person": "Cora", "position": 2},
            ],
        },
        earlier_clues=[
            {"stage": 2, "text": "Ada arrived before Cora."}
        ],
        recap=(
            "Earlier, Ada arrived before Cora. The lockmaker's wheels remember "
            "arrival order. Dara arrived after Bram; Cora was neither first nor "
            "last, and not second; Ada arrived before Dara; Bram was not first."
        ),
        current_stage=3,
    ),
    _reference(
        "hard-linked-numeric-relations", 4, "The brass shutters",
        "number_conversion", "linked_numeric_relations",
        [
            ("The Engineer", "The four brass shutters are read in their engraved order. Their different readings are digits from one to nine. The first and second readings together make eleven; the third and fourth together make seven."),
            ("The Operator", "The old test sheet adds two links: the first reading is double the third, and the second plus the fourth makes twelve. The cabinets are storage only; the code follows the engraved row."),
        ],
        "4725",
        "Let the third reading be c. The first is 2c, so the first-pair sum makes the second 11−2c. The second-pair sum makes the fourth 7−c. Substituting these into second plus fourth equals twelve gives 18−3c=12, so c=2. The readings are 4, 7, 2, 5 in engraved order.",
        "Four connected relations must be combined rather than followed as a single arithmetic chain. Solving one shared unknown determines all four digits; the spoken engraved-order convention fixes answer order.",
        [
            "Keep both pair totals and the two links between positions in view.",
            "Express the first, second, and fourth readings in terms of the third.",
            "Substitute those expressions into the final pair relation; it fixes the third reading, then the others follow.",
        ],
        {
            "kind": "digit_equations",
            "constraints": [
                {"op": "all_different", "digits": [0, 1, 2, 3]},
                {"op": "eq", "left": {"op": "add", "args": [{"digit": 0}, {"digit": 1}]}, "right": {"value": 11}},
                {"op": "eq", "left": {"op": "add", "args": [{"digit": 2}, {"digit": 3}]}, "right": {"value": 7}},
                {"op": "eq", "left": {"digit": 0}, "right": {"op": "mul", "args": [{"digit": 2}, 2]}},
                {"op": "eq", "left": {"op": "add", "args": [{"digit": 1}, {"digit": 3}]}, "right": {"value": 12}},
                {"op": "range", "digits": [0, 1, 2, 3], "minimum": 1, "maximum": 9},
            ],
        },
        current_stage=1,
        owner_feedback=(
            "The owner successfully solved an illustrative Level 4 puzzle about "
            "interconnected numerical relationships and was happy with its "
            "difficulty and solving experience. This synthetic reference deepens "
            "that preferred format with several coupled relations; it is not "
            "asserted to be the exact puzzle played."
        ),
    ),
    _reference(
        "hard-timeline-and-access", 4, "The service corridor",
        "alibi_timeline", "constraint_ordering",
        [
            ("The Desk Clerk", "Four visitors wore badges: Mina wore two, Ivo seven, Jules four, and Tess nine. The recorder keeps their arrival order."),
            ("The Night Clerk", "Mina was neither the first nor the last. Jules arrived immediately after Mina. Ivo arrived before Tess, and Tess arrived before Mina."),
        ],
        "7924",
        "Mina cannot be first or last, Jules must be immediately after her, and Tess must be before her. If Mina were second, Ivo and Tess would occupy the remaining first and fourth positions, but Ivo-before-Tess and Tess-before-Mina cannot both hold. So Mina is third, Jules fourth, and Ivo and Tess take the first two positions in that order. The badge sequence is 7, 9, 2, 4.",
        "The player must test competing placements for a linked pair, then combine precedence and endpoint constraints to eliminate the alternative. This is more than selecting a route that meets two conditions.",
        [
            "The linked pair is Mina followed immediately by Jules; mark where that pair could fit.",
            "Place Tess before Mina and Ivo before Tess, while keeping Mina away from both ends.",
            "The pair must be third and fourth, leaving Ivo then Tess first; read badges in arrival order.",
        ],
        {
            "kind": "timeline_order",
            "people": [
                {"name": "Mina", "digit": "2"},
                {"name": "Ivo", "digit": "7"},
                {"name": "Jules", "digit": "4"},
                {"name": "Tess", "digit": "9"},
            ],
            "constraints": [
                {"kind": "not_endpoint", "person": "Mina"},
                {"kind": "immediately_after", "person": "Jules", "other": "Mina"},
                {"kind": "before", "first": "Ivo", "second": "Tess"},
                {"kind": "before", "first": "Tess", "second": "Mina"},
            ],
        },
    ),
    _reference(
        "hard-three-record-logic", 4, "The four cabinet claims",
        "witness_contradiction", "conditional_truth_grid",
        [
            ("The Archivist", "The key is in exactly one of four cabinets: east, west, north, or south. The dial code is the number filed for the cabinet that contains it: east six, five, eight, three; west seven, four, two, six; north three, one, nine, seven; south eight, two, five, four."),
            ("The Operator", "Four claims are on the evidence card. One: the key is in east or west. Two: the key is in east or north. Three: the first two claims are both true. Four: exactly one of claims two and three is true. Exactly three claims are true."),
        ],
        "6583",
        "Test each cabinet. East makes claims one, two, and three true, while claim four is false: exactly three. West makes only claim one true; north makes claims two and four true; south makes none true. Only east satisfies the stated count, so its file code is 6583.",
        "The player evaluates four dependent claims under four competing hypotheses, including a compound claim and a relationship between claims, then checks the exact truth count before looking up the cabinet code.",
        [
            "Separate the two location claims from the claims that depend on their truth values.",
            "For each cabinet, mark claims one and two first, then evaluate claims three and four.",
            "East yields exactly three true claims; compare that count with the evidence-card rule.",
        ],
        {
            "kind": "truth_statements",
            "states": ["east", "west", "north", "south"],
            "answer_by_state": {
                "east": "6583",
                "west": "7426",
                "north": "3197",
                "south": "8254",
            },
            "required_true": 3,
            "statements": [
                {"op": "state_in", "values": ["east", "west"]},
                {"op": "state_in", "values": ["east", "north"]},
                {
                    "op": "and",
                    "args": [
                        {"op": "statement", "index": 0},
                        {"op": "statement", "index": 1},
                    ],
                },
                {
                    "op": "exactly_one",
                    "args": [
                        {"op": "statement", "index": 1},
                        {"op": "statement", "index": 2},
                    ],
                },
            ],
        },
    ),
    _reference(
        "moderate-badge-positions", 3, "The four signal bays",
        "logical_elimination", "multi_property_grid",
        [
            ("The Signal Keeper", "Four badges—two, four, six, and eight—were placed in four bays, read from left to right. Eight was not at either end. Four stood somewhere before two, and six was immediately after four."),
            ("The Operator", "The old inspector added one detail: badge two occupied an even-numbered bay. The keeper swore the exchange had a better memory for the bays than for their owners."),
        ],
        "4682",
        "Badge two must be in bay two or four. If it is in bay two, four must be in bay one and six would have to follow it in the already occupied second bay. So two is in bay four. The four-six pair cannot start in bay two, because eight would then be forced to an end, or bay three, because six would collide with two. The pair must start in bay one, leaving eight in bay three. Reading left to right gives the unique arrangement 4, 6, 8, 2: 4682.",
        "This is a moderate four-item placement puzzle: the player tests a small number of arrangements against an endpoint restriction, a precedence rule, and adjacency.",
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
            "Reclassified from Level 5 after audit: four positions and four "
            "constraints fit Moderate better than Expert. This badge-placement "
            "puzzle is not the owner's reviewed character-room-timeline example."
        ),
    ),
    _reference(
        "casual-cross-scene-synthesis", 2, "The lantern and the ledger",
        "cross_stage_deduction", "cross_scene_synthesis",
        [
            ("The Night Watch", "The only lantern was carried on the west stair before the bell. The chart-room clerk said only the person carrying the dry ledger could enter."),
            ("The Clerk", "The chart-room entrant was the lantern carrier, and the dial reads the entrant's register code. Ada carried the dry ledger but stood on the east stair before the bell; Ben stood on the west stair before the bell but carried a wet notebook; Cora carried the dry ledger and stood on the west stair before the bell. The register gives Ada two, six, four, nine; Ben five, eight, three, seven; and Cora nine, four, seven, two."),
        ],
        "9472",
        "The entrant must be the lantern carrier and the dry-ledger carrier. The earlier clue places the lantern carrier on the west stair before the bell. Ada fails the location condition, Ben fails the access condition, and Cora satisfies both. Her register entry is 9472.",
        "Two conditions identify one entrant from three people. The cross-scene clues are recapped, but the deduction is a short, straightforward elimination, so this is Casual rather than Expert.",
        [
            "Keep the lantern's earlier position and the chart-room access rule separate.",
            "The register links the entrant to the lantern carrier; test each person against both earlier facts.",
            "The entrant must be the dry-ledger carrier and match the lantern's west-before-bell location; Ada fails the location, Ben the ledger, and Cora remains.",
        ],
        {
            "kind": "attribute_match",
            "required_attributes": {
                "dry_ledger": True,
                "west_before_bell": True,
            },
            "candidates": [
                {
                    "answer": "2649",
                    "attributes": {"dry_ledger": True, "west_before_bell": False},
                },
                {
                    "answer": "5837",
                    "attributes": {"dry_ledger": False, "west_before_bell": True},
                },
                {
                    "answer": "9472",
                    "attributes": {"dry_ledger": True, "west_before_bell": True},
                },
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
            "Reclassified from Level 5 after audit: the recap preserves the "
            "earlier facts, but the spoken clues reduce to a two-condition "
            "three-person elimination. It is not a suitable Expert reference."
        ),
    ),
    _reference(
        "moderate-linked-sequence", 3, "The four relay shutters",
        "cross_stage_deduction", "linked_numeric_relations",
        [
            ("The Engineer", "The four relay shutters are read in the order their signals were heard, not by cabinet position. The first reading is two greater than the second; the third reading is twice the second."),
            ("The Operator", "Earlier, the receiver logged the last signal as four. The four readings together total eighteen."),
        ],
        "5364",
        "The earlier log fixes the fourth reading at 4. If the second reading is x, the first is x+2 and the third is 2x. The total is (x+2)+x+2x+4=18, so x=3. The readings are 5, 3, 6, 4 in signal order: 5364.",
        "The player combines one recoverable earlier endpoint with three linked arithmetic facts. Expressing the first and third values through the second reduces the short system to one unknown, fitting Moderate rather than Expert.",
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
            "Reclassified from Level 5 after audit: the earlier endpoint and "
            "short equation chain fit Moderate better than Expert. This synthetic "
            "example is not human-playtested."
        ),
        current_stage=4,
    ),
    _reference(
        "expert-four-room-grid", 5, "The four rooms and four arrivals",
        "logical_elimination", "multi_property_grid",
        [
            ("The Registrar", "Four investigators each used one room and wore one badge: Ada wore two, Bert five, Cleo seven, and Dara nine. The rooms were Gallery, Kitchen, Study, and Cellar. They arrived at eight, eight-ten, eight-twenty, and eight-thirty, one at each time. The lockmaker said his code remembers arrival order, not names or rooms."),
            ("The Operator", "The Gallery visitor arrived immediately after the Kitchen visitor. The first arrival was from neither Cellar nor Gallery. Bert arrived before Cleo. The Cellar visitor arrived after Cleo. Ada was neither first nor last. The Study visitor arrived before Ada, and Ada arrived after the Kitchen visitor."),
        ],
        "5729",
        "Enumerating the distinct room and arrival assignments, the unique arrangement is Bert in the Study at eight, Cleo in the Kitchen at eight-ten, Ada in the Gallery at eight-twenty, and Dara in the Cellar at eight-thirty. In arrival order their badges are 5, 7, 2, 9.",
        "This Expert reference requires a four-person assignment across two linked attributes, with several constraints referring to room occupants' arrival times. Solving either the room allocation or the timeline alone is insufficient; the answer method is signalled by the lockmaker's remark.",
        [
            "Separate the room assignments from the arrival-order constraints, then connect them through the visitors.",
            "Use the Kitchen/Gallery adjacency and the restrictions on the first arrival to test placements; keep Bert-before-Cleo and the Cellar timing in view.",
            "Check each room/time assignment against all seven statements. The unique order is Bert, Cleo, Ada, Dara; read their badge digits.",
        ],
        {
            "kind": "multi_variable_grid",
            "people": [
                {"name": "Ada", "digit": "2"},
                {"name": "Bert", "digit": "5"},
                {"name": "Cleo", "digit": "7"},
                {"name": "Dara", "digit": "9"},
            ],
            "rooms": ["Gallery", "Kitchen", "Study", "Cellar"],
            "times": [1, 2, 3, 4],
            "constraints": [
                {"kind": "room_immediately_after_room", "room": "Gallery", "other": "Kitchen"},
                {"kind": "first_room_not", "rooms": ["Cellar", "Gallery"]},
                {"kind": "person_before", "person": "Bert", "other": "Cleo"},
                {"kind": "room_after_person", "room": "Cellar", "person": "Cleo"},
                {"kind": "person_not_endpoint", "person": "Ada"},
                {"kind": "room_before_person", "room": "Study", "person": "Ada"},
                {"kind": "person_after_room", "person": "Ada", "room": "Kitchen"},
            ],
        },
        owner_feedback=(
            "The owner liked the potential of a correctly constructed character, "
            "room, and arrival-time puzzle. This new synthetic example has been "
            "independently enumerated from its spoken constraints; it is not the "
            "contradictory illustrative puzzle and has not been human-solved. "
            "Level 5 difficulty remains unverified."
        ),
    ),
    _reference(
        "expert-five-arrival-sequence", 5, "The locked switchboard",
        "alibi_timeline", "constraint_ordering",
        [
            ("The Switchboard Chief", "Six technicians wore badges: Nell six, Omar one, Cora eight, Rafi three, Sana five, and Tomas four. The four-wheel lock records the first four arrivals; later badges are not entered."),
            ("The Night Operator", "Cora arrived immediately before Rafi, Rafi immediately before Sana, and Sana immediately before Tomas. Nell arrived before Omar, but Nell was not next to Cora or Tomas in the line."),
        ],
        "6183",
        "Cora, Rafi, Sana, and Tomas form a fixed four-person block. If the block starts first, Nell must occupy position five to precede Omar in position six, but then Nell is next to Tomas. If it starts second, Nell has to be outside the block at position one or six, adjacent to Cora or Tomas. The block therefore starts third. Nell and Omar fill positions one and two in that order. The first four badges are six, one, eight, and three.",
        "The player must combine a four-person immediate-order chain with two non-adjacency restrictions and an independent precedence relation, test the block's possible positions, and distinguish the first four arrivals from the two later ones.",
        [
            "Three clues link consecutive arrivals into one longer chain.",
            "Join Cora, Rafi, Sana, and Tomas in the stated order, then test where that block could fit.",
            "The chain cannot start first or second without making Nell next to Tomas or Cora. It starts third; Nell and Omar occupy the first two places.",
        ],
        {
            "kind": "ordered_constraints",
            "digits": {
                "Nell": "6",
                "Omar": "1",
                "Cora": "8",
                "Rafi": "3",
                "Sana": "5",
                "Tomas": "4",
            },
            "constraints": [
                {"kind": "before", "left": "Nell", "right": "Omar"},
                {"kind": "immediately_before", "left": "Cora", "right": "Rafi"},
                {"kind": "immediately_before", "left": "Rafi", "right": "Sana"},
                {"kind": "immediately_before", "left": "Sana", "right": "Tomas"},
                {"kind": "not_adjacent", "left": "Nell", "right": "Cora"},
                {"kind": "not_adjacent", "left": "Nell", "right": "Tomas"},
            ],
            "take_first": 4,
        },
        owner_feedback=(
            "Synthetic Expert ordering reference; it is independently enumerated "
            "but has not been human-playtested. Level 5 difficulty remains "
            "unverified."
        ),
    ),
    _reference(
        "expert-checksum-network", 5, "The relay checksum",
        "number_conversion", "linked_numeric_relations",
        [
            ("The Engineer", "Four distinct relay digits, first through fourth, form the dial code. Each is from one to nine. The first and second total eleven; the third and fourth total seven; the first is double the third."),
            ("The Operator", "A fifth, separate checksum digit is also between one and nine. It equals the second plus the fourth, and the checksum plus the third equals twelve. The checksum is a verification reading, not part of the dial code."),
        ],
        "6534",
        "Let the third dial digit be c. Then the first is 2c, the second is 11−2c, and the fourth is 7−c. The checksum is the second plus fourth, or 18−3c. Since checksum plus c is twelve, 18−2c=12, so c=3. The four dial digits are 6, 5, 3, 4, and the checksum is 9.",
        "This Expert reference couples four code variables to a fifth checksum variable. The player must distinguish the checksum from dial order, substitute across two pair sums and two linked relations, and then verify the distinct-digit condition.",
        [
            "Keep the fifth reading as a checksum rather than a code position; connect it to the second and fourth digits.",
            "Express the first, second, fourth, and checksum readings using the third digit.",
            "The checksum-plus-third relation determines the third digit; substitute back to recover the four code digits in order.",
        ],
        {
            "kind": "digit_equations",
            "digit_count": 5,
            "digit_min": 1,
            "digit_max": 9,
            "answer_positions": [0, 1, 2, 3],
            "constraints": [
                {"op": "all_different", "digits": [0, 1, 2, 3, 4]},
                {"op": "eq", "left": {"op": "add", "args": [{"digit": 0}, {"digit": 1}]}, "right": {"value": 11}},
                {"op": "eq", "left": {"op": "add", "args": [{"digit": 2}, {"digit": 3}]}, "right": {"value": 7}},
                {"op": "eq", "left": {"digit": 0}, "right": {"op": "mul", "args": [{"digit": 2}, 2]}},
                {"op": "eq", "left": {"digit": 4}, "right": {"op": "add", "args": [{"digit": 1}, {"digit": 3}]}},
                {"op": "eq", "left": {"op": "add", "args": [{"digit": 4}, {"digit": 2}]}, "right": {"value": 12}},
                {"op": "range", "digits": [0, 1, 2, 3, 4], "minimum": 1, "maximum": 9},
            ],
        },
        owner_feedback=(
            "Synthetic Expert numerical reference. Its five-variable model has "
            "one solution; it has not been human-playtested, and Level 5 actual "
            "difficulty remains unverified."
        ),
    ),
)

EDITORIAL_PROSE_AUDIT = {
    "easy-sealed-archive-key": {
        "independent_solution": "3816",
        "visible_facts": [
            "The returned key had a triangular notch",
            "Iron's notch is square, Copper's is round, and Brass is the remaining key",
            "The register lists Brass as three, eight, one, six",
        ],
        "derivation": "The triangular notch identifies Brass; the Brass register entry supplies the code.",
        "method": "Recognize the distinguishing feature, eliminate the other keys, then consult the associated register entry.",
    },
    "easy-east-exchange-pulse": {
        "independent_solution": "1221",
        "visible_facts": [
            "a short tap means one and a long tap means two",
            "short, long, long, short",
            "records the tap values in the order they were heard",
        ],
        "derivation": "Transcribe each tap with the stated mapping while preserving order.",
        "method": "Notice the repeated sound sequence and apply its explicitly supplied symbol mapping.",
    },
    "easy-dry-wax-parcel": {
        "independent_solution": "9463",
        "visible_facts": [
            "Four letters name the moving air that bends garden branches, fills a sail, and carries a kite",
            "Not a gust—that is one sudden burst",
            "uses the letter groups printed on the telephone instruction card",
        ],
        "derivation": "The four-letter word is WIND; the supplied telephone groups map its letters.",
        "method": "Infer the common word from converging clues, then convert it with the disclosed keypad mapping.",
    },
    "casual-arrival-badges": {
        "independent_solution": "3962",
        "visible_facts": [
            "Nell arrived at eight and wore badge three",
            "Omar arrived at eight-ten and wore badge nine",
            "Pippa arrived at eight-twenty and wore badge six",
            "Rafi arrived at eight-thirty and wore badge two",
            "remember when each person joined the queue",
        ],
        "derivation": "The lockmaker's remark makes arrival time the ordering relation; sorting the four times yields the badge sequence.",
        "method": "Infer that the lock records chronology rather than names or badge values, then order the visitors.",
    },
    "casual-key-and-witness": {
        "independent_solution": "6482",
        "visible_facts": [
            "I locked the key in the cabinet at seven-fifty-five",
            "Its seal was still intact at eight",
            "at eight-oh-five the key lay in the passage",
            "The observatory stayed locked until nine",
            "Only the statement consistent with the timeline identifies the dial entry",
        ],
        "derivation": "The key is still in the cabinet at eight, leaves before eight-oh-five, and cannot enter the observatory at eight-oh-two; only the gardener's statement fits.",
        "method": "Compare each witness account with the stated key locations and room access times.",
    },
    "casual-open-line-window": {
        "independent_solution": "9137",
        "visible_facts": [
            "The call came after the second bell but before the third",
            "The west line closed at the second bell",
            "its floor flooded from the second bell onward",
            "North stayed open and dry throughout the interval",
            "return number is the code logged beside the route that carried the call",
        ],
        "derivation": "West is closed, East is not dry, and North alone stays open and dry for the entire call interval.",
        "method": "Establish the interval, test both access and condition, and use the route-book convention.",
    },
    "moderate-numbered-shelves": {
        "independent_solution": "2479",
        "visible_facts": [
            "The number printed on the candle's shelf is four",
            "The number printed on the star's shelf is less than the candle's",
            "The number printed on the key's shelf is two less than the number printed on the globe's shelf",
            "The selector reads the objects in this order: star, candle, key, globe",
        ],
        "derivation": "The key/globe pair is either 2/4 or 7/9; candle 4 excludes 2/4, so the pair is 7/9, star is 2, and the specified object order yields the code.",
        "method": "Combine the fixed label and pair difference, then use the remaining lower label and stated readout order.",
    },
    "moderate-witness-consistency": {
        "independent_solution": "4351",
        "visible_facts": [
            "six readings: one, nine, two, seven, three, five",
            "two separate counters drove the clapper",
            "one steadily increases, the other steadily decreases",
            "Their readings alternate, and both counters keep the same step each time",
        ],
        "derivation": "Odd positions rise by one and even positions fall by two; alternating their continuations gives the next four readings.",
        "method": "Split the spoken sequence into alternating tracks, infer each track's constant step, then interleave again.",
    },
    "moderate-stage-recall": {
        "independent_solution": "6382",
        "visible_facts": [
            "Ada arrived before Cora",
            "Cora was neither first nor last",
            "Cora was not the second arrival",
            "Dara arrived after Bram",
            "Bram was not first",
        ],
        "derivation": "Cora must be third. Dara-after-Bram and Bram-not-first rule out Ada second, leaving Ada, Bram, Cora, Dara.",
        "method": "Recover the earlier Ada/Cora relation, place Cora, and use the remaining ordering constraints to resolve the first, second, and last arrivals.",
    },
    "hard-linked-numeric-relations": {
        "independent_solution": "4725",
        "visible_facts": [
            "The first and second readings together make eleven",
            "the third and fourth together make seven",
            "the first reading is double the third",
            "the second plus the fourth makes twelve",
            "different readings are digits from one to nine",
        ],
        "derivation": "Express first, second, and fourth in terms of the third; the final pair relation fixes the third as two and determines all other positions.",
        "method": "Substitute connected pair relations around one shared unknown, then read the values in engraved order.",
    },
    "hard-timeline-and-access": {
        "independent_solution": "7924",
        "visible_facts": [
            "Mina was neither the first nor the last",
            "Jules arrived immediately after Mina",
            "Ivo arrived before Tess",
            "Tess arrived before Mina",
        ],
        "derivation": "Mina cannot be second because Ivo must precede Tess and Tess precedes Mina; thus Mina/Jules are third/fourth, leaving Ivo/Tess first/second.",
        "method": "Test the two possible placements for Mina and its adjacent Jules pair, then apply both precedence constraints.",
    },
    "hard-three-record-logic": {
        "independent_solution": "6583",
        "visible_facts": [
            "One: the key is in east or west",
            "Two: the key is in east or north",
            "Three: the first two claims are both true",
            "Four: exactly one of claims two and three is true",
            "Exactly three claims are true",
        ],
        "derivation": "Evaluate all four claims for each cabinet; only East produces exactly three true claims.",
        "method": "Work from the two location claims to the dependent claims, then test each location against the exact truth count.",
    },
    "moderate-badge-positions": {
        "independent_solution": "4682",
        "visible_facts": [
            "Eight was not at either end",
            "Four stood somewhere before two",
            "six was immediately after four",
            "badge two occupied an even-numbered bay",
        ],
        "derivation": "Two cannot be in bay two because the four-six pair would collide there; it must be bay four. The four-six pair then starts at bay one and eight occupies bay three.",
        "method": "Test the even positions for badge two, then constrain the adjacent four-six pair and remaining badge.",
    },
    "casual-cross-scene-synthesis": {
        "independent_solution": "9472",
        "visible_facts": [
            "The only lantern was carried on the west stair before the bell",
            "Only the person carrying the dry ledger could enter the chart room",
            "The chart-room entrant was the lantern carrier",
            "Cora carried the dry ledger and stood on the west stair before the bell",
        ],
        "derivation": "The entrant must satisfy both dry-ledger access and the west-stair lantern condition; only Cora does.",
        "method": "Combine the two necessary attributes, repeated in the recap, and eliminate the other two people.",
    },
    "moderate-linked-sequence": {
        "independent_solution": "5364",
        "visible_facts": [
            "The first reading is two greater than the second",
            "the third reading is twice the second",
            "the receiver logged the last signal as four",
            "The four readings together total eighteen",
        ],
        "derivation": "The known fourth value and total reduce the connected relations to the second value being three, which determines the first and third.",
        "method": "Use the earlier endpoint, express the related values through the second reading, and satisfy the stated total.",
    },
    "expert-four-room-grid": {
        "independent_solution": "5729",
        "visible_facts": [
            "The Gallery visitor arrived immediately after the Kitchen visitor",
            "The first arrival was from neither Cellar nor Gallery",
            "Bert arrived before Cleo",
            "The Cellar visitor arrived after Cleo",
            "Ada was neither first nor last",
            "The Study visitor arrived before Ada",
            "Ada arrived after the Kitchen visitor",
        ],
        "derivation": "Enumerating one-to-one room and time assignments leaves Bert/Study first, Cleo/Kitchen second, Ada/Gallery third, and Dara/Cellar fourth.",
        "method": "Track room and arrival permutations together, using the room-based timing clues to eliminate assignments before reading the badge digits chronologically.",
    },
    "expert-five-arrival-sequence": {
        "independent_solution": "6183",
        "visible_facts": [
            "The four-wheel lock records the first four arrivals",
            "Cora arrived immediately before Rafi",
            "Rafi immediately before Sana",
            "Sana immediately before Tomas",
            "Nell arrived before Omar",
            "Nell was not next to Cora or Tomas in the line",
        ],
        "derivation": "Cora-Rafi-Sana-Tomas is a four-person block. Placing it first leaves Nell adjacent to Tomas; placing it second puts the only available Nell positions adjacent to Cora or Tomas. It must start third, leaving Nell and Omar in the first two positions.",
        "method": "Build the immediate-order block, test its possible positions against both non-adjacency clues, and apply the lock's first-four readout rule.",
    },
    "expert-checksum-network": {
        "independent_solution": "6534",
        "visible_facts": [
            "The first and second total eleven",
            "the third and fourth total seven",
            "the first is double the third",
            "It equals the second plus the fourth",
            "the checksum plus the third equals twelve",
            "The checksum is a verification reading, not part of the dial code",
        ],
        "derivation": "Express the first, second, fourth, and checksum through the third; the last relation fixes the third as three, leaving the four dial values.",
        "method": "Separate the checksum from answer order and substitute across the coupled pair sums and checksum relation.",
    },
}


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


def _truth_expression_value(expression, state, previous_statements):
    operation = expression.get("op")
    if operation == "state_in":
        return state in expression["values"]
    if operation == "statement":
        return previous_statements[expression["index"]]
    arguments = [
        _truth_expression_value(argument, state, previous_statements)
        for argument in expression.get("args", [])
    ]
    if operation == "and":
        return all(arguments)
    if operation == "or":
        return any(arguments)
    if operation == "exactly_one":
        return sum(arguments) == 1
    raise ValueError("Unsupported calibration truth expression.")


def solve_reference_model(reference):
    """Enumerate the explicitly authored finite model for one positive example."""
    model = reference["solver"]
    kind = model["kind"]
    if kind == "attribute_match":
        required = model["required_attributes"]
        return [
            candidate["answer"]
            for candidate in model["candidates"]
            if all(
                candidate["attributes"].get(key) == value
                for key, value in required.items()
            )
        ]
    if kind == "symbol_transcription":
        return [
            "".join(
                model["symbol_to_digit"][symbol]
                for symbol in model["symbols"]
            )
        ]
    if kind == "keypad_word":
        letter_to_digit = {
            letter: digit
            for digit, letters in puzzle_quality.TELEPHONE_LETTER_MAPPING.items()
            for letter in letters
        }
        return ["".join(letter_to_digit[letter] for letter in model["word"])]
    if kind == "witness_timeline":
        facts = {
            "eight": model["key_location_at_eight"],
            "eight_oh_five": model["key_location_at_eight_oh_five"],
            "eight_oh_two_open": model["observatory_open_at_eight_oh_two"],
        }
        consistent_claims = []
        for claim in model["claims"]:
            claim_kind = claim["kind"]
            if claim_kind == "remained_in_location_until":
                consistent = facts[claim["until"]] == claim["location"]
            elif claim_kind == "was_in_locked_room":
                consistent = facts["eight_oh_two_open"]
            elif claim_kind == "location_at":
                consistent = facts[claim["time"]] == claim["location"]
            else:
                raise ValueError("Unsupported witness timeline claim.")
            if consistent:
                consistent_claims.append(claim["answer"])
        return consistent_claims
    if kind == "route_selection":
        requirements = model["requirements"]
        return [
            route["answer"]
            for route in model["routes"]
            if all(route.get(key) is value for key, value in requirements.items())
        ]
    if kind == "interleaved_sequence":
        sequence = model["sequence"]
        odd_step = model["odd_step"]
        even_step = model["even_step"]
        if (
            len(sequence) < 4
            or any(
                sequence[index + 2] - sequence[index]
                != (odd_step if index % 2 == 0 else even_step)
                for index in range(len(sequence) - 2)
            )
        ):
            return []
        next_values = []
        odd_value, even_value = sequence[-2:]
        for index in range(model["next_count"]):
            if (len(sequence) + index) % 2 == 0:
                odd_value += odd_step
                next_values.append(odd_value)
            else:
                even_value += even_step
                next_values.append(even_value)
        if any(not 0 <= digit <= 9 for digit in next_values):
            return []
        return ["".join(str(digit) for digit in next_values)]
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
    if kind == "timeline_order":
        people = model["people"]
        solutions = []
        for order in itertools.permutations(people):
            positions = {
                person["name"]: index + 1
                for index, person in enumerate(order)
            }
            valid = True
            for constraint in model["constraints"]:
                constraint_kind = constraint["kind"]
                if constraint_kind == "before":
                    valid &= (
                        positions[constraint["first"]]
                        < positions[constraint["second"]]
                    )
                elif constraint_kind == "after":
                    valid &= (
                        positions[constraint["first"]]
                        > positions[constraint["second"]]
                    )
                elif constraint_kind == "immediately_after":
                    valid &= (
                        positions[constraint["person"]]
                        == positions[constraint["other"]] + 1
                    )
                elif constraint_kind == "not_endpoint":
                    valid &= positions[constraint["person"]] not in {
                        1, len(people)
                    }
                elif constraint_kind == "not_first":
                    valid &= positions[constraint["person"]] != 1
                elif constraint_kind == "not_position":
                    valid &= (
                        positions[constraint["person"]]
                        != constraint["position"]
                    )
                else:
                    raise ValueError("Unsupported timeline constraint.")
            if valid:
                solutions.append(
                    "".join(person["digit"] for person in order)
                )
        return solutions
    if kind == "multi_variable_grid":
        people = model["people"]
        rooms = model["rooms"]
        times = model["times"]
        solutions = []
        for room_order in itertools.permutations(rooms):
            assignments = dict(zip((person["name"] for person in people), room_order))
            for time_order in itertools.permutations(times):
                arrivals = dict(zip((person["name"] for person in people), time_order))
                occupant = {
                    room: person
                    for person, room in assignments.items()
                }
                valid = True
                for constraint in model["constraints"]:
                    constraint_kind = constraint["kind"]
                    if constraint_kind == "room_immediately_after_room":
                        valid &= (
                            arrivals[occupant[constraint["room"]]]
                            == arrivals[occupant[constraint["other"]]] + 1
                        )
                    elif constraint_kind == "first_room_not":
                        first_person = min(arrivals, key=arrivals.get)
                        valid &= assignments[first_person] not in constraint["rooms"]
                    elif constraint_kind == "person_before":
                        valid &= (
                            arrivals[constraint["person"]]
                            < arrivals[constraint["other"]]
                        )
                    elif constraint_kind == "room_after_person":
                        valid &= (
                            arrivals[occupant[constraint["room"]]]
                            > arrivals[constraint["person"]]
                        )
                    elif constraint_kind == "person_not_endpoint":
                        valid &= arrivals[constraint["person"]] not in {
                            min(times), max(times)
                        }
                    elif constraint_kind == "room_before_person":
                        valid &= (
                            arrivals[occupant[constraint["room"]]]
                            < arrivals[constraint["person"]]
                        )
                    elif constraint_kind == "person_after_room":
                        valid &= (
                            arrivals[constraint["person"]]
                            > arrivals[occupant[constraint["room"]]]
                        )
                    else:
                        raise ValueError("Unsupported grid constraint.")
                if valid:
                    arrival_order = sorted(
                        people, key=lambda person: arrivals[person["name"]]
                    )
                    solutions.append(
                        "".join(person["digit"] for person in arrival_order)
                    )
        return solutions
    if kind == "ordered_constraints":
        digits = model["digits"]
        items = tuple(digits)
        solutions = []
        for order in itertools.permutations(items):
            positions = {item: index + 1 for index, item in enumerate(order)}
            valid = True
            for constraint in model["constraints"]:
                constraint_kind = constraint["kind"]
                if constraint_kind == "before":
                    valid &= positions[constraint["left"]] < positions[constraint["right"]]
                elif constraint_kind == "immediately_before":
                    valid &= (
                        positions[constraint["right"]]
                        == positions[constraint["left"]] + 1
                    )
                elif constraint_kind == "not_endpoint":
                    valid &= positions[constraint["item"]] not in {
                        1, len(items)
                    }
                elif constraint_kind == "not_adjacent":
                    valid &= abs(
                        positions[constraint["left"]]
                        - positions[constraint["right"]]
                    ) != 1
                else:
                    raise ValueError("Unsupported ordered constraint.")
            if valid:
                solutions.append(
                    "".join(digits[item] for item in order[:model["take_first"]])
                )
        return solutions
    if kind == "digit_equations":
        solutions = []
        digit_count = model.get("digit_count", 4)
        minimum = model.get("digit_min", 0)
        maximum = model.get("digit_max", 9)
        answer_positions = model.get(
            "answer_positions", list(range(digit_count))
        )
        for digits in itertools.product(
            range(minimum, maximum + 1), repeat=digit_count
        ):
            valid = True
            for constraint in model["constraints"]:
                operation = constraint["op"]
                if operation == "eq":
                    valid &= (
                        _expression_value(constraint["left"], digits)
                        == _expression_value(constraint["right"], digits)
                    )
                elif operation == "all_different":
                    values = [digits[index] for index in constraint["digits"]]
                    valid &= len(set(values)) == len(values)
                elif operation == "range":
                    valid &= all(
                        constraint["minimum"] <= digits[index]
                        <= constraint["maximum"]
                        for index in constraint["digits"]
                    )
                else:
                    raise ValueError("Unsupported digit-equation constraint.")
            if valid:
                solutions.append(
                    "".join(str(digits[index]) for index in answer_positions)
                )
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
    if kind == "truth_statements":
        solutions = []
        for state in model["states"]:
            values = []
            for statement in model["statements"]:
                values.append(
                    _truth_expression_value(statement, state, values)
                )
            if sum(values) == model["required_true"]:
                solutions.append(model["answer_by_state"][state])
        return solutions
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
        audit = EDITORIAL_PROSE_AUDIT.get(identifier)
        if audit is None:
            errors.append(f"{identifier}: missing editorial prose audit")
        else:
            if audit.get("independent_solution") != reference["answer"]:
                errors.append(f"{identifier}: prose audit solution mismatch")
            if not audit.get("derivation") or not audit.get("method"):
                errors.append(f"{identifier}: incomplete editorial prose audit")
            player_visible_text = " ".join(
                [
                    *(turn["text"] for turn in reference["dialogue"]),
                    *(item["text"] for item in reference["earlier_clues"]),
                    reference["recap"],
                ]
            )
            for fact in audit.get("visible_facts", []):
                if fact not in player_visible_text:
                    errors.append(
                        f"{identifier}: audited fact is not player-visible"
                    )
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
    expected_counts = {1: 3, 2: 4, 3: 5, 4: 3, 5: 3}
    unexpected_audits = set(EDITORIAL_PROSE_AUDIT) - identifiers
    for identifier in sorted(unexpected_audits):
        errors.append(f"{identifier}: prose audit has no positive reference")
    for level, count in level_counts.items():
        if count < 3:
            errors.append(f"Level {level}: fewer than three positive references")
        elif count != expected_counts[level]:
            errors.append(f"Level {level}: unexpected positive reference count")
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
