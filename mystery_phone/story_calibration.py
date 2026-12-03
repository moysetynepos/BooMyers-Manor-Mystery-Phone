"""Synthetic creative-writing calibration examples for modular generation."""


CREATIVE_BENCHMARK = {
    "dialogue": {
        "label": "Flat exposition versus character dialogue",
        "weak": (
            "Mara explains that the pump stopped. Elias explains that the "
            "records are in the archive."
        ),
        "strong": (
            "MARA: You said the pump was silent when you arrived. ELIAS: It was. "
            "The teacup beside it was still warm, though. MARA: You were here "
            "before the alarm, then? ELIAS: I was trying to keep the water out "
            "of my sister's records."
        ),
    },
    "puzzle_link": {
        "label": "Disconnected puzzle versus story-driven challenge",
        "weak": (
            "Find four numbers to open a box before the story can continue."
        ),
        "strong": (
            "Compare the spoken tide report with the ferry keeper's departure "
            "log to identify which landing will remain safe long enough to "
            "rescue the archive."
        ),
    },
    "established_twist": {
        "label": "Unprepared revelation versus established twist",
        "weak": (
            "A previously unknown caretaker calls at the end and announces "
            "that they caused everything."
        ),
        "strong": (
            "Earlier, Mara insists she has never handled the signal key. The "
            "same distinctive ink stain appears in her signed inventory and "
            "on the key's old label; the discovery reframes her motive without "
            "adding a new culprit."
        ),
    },
    "callback": {
        "label": "Repetitive Operator announcement versus narrative continuation",
        "weak": (
            "Correct. Your lives are restored. Stage two is beginning. "
            "The Operator will now connect you."
        ),
        "strong": (
            "ELIAS: The west valve has turned. Listen—the water is moving away "
            "from the archive. MARA: Then the log was right. The keeper is "
            "already at the lower landing."
        ),
    },
    "relationship": {
        "label": "Superficial exchange versus meaningful character interaction",
        "weak": (
            "MARA: Tell the player the clue. ELIAS: The clue is in the ledger."
        ),
        "strong": (
            "MARA: You marked the east gate as sealed. ELIAS: I sealed it "
            "myself. My brother was inside the flood channel, and I would "
            "rather be blamed than have you send anyone after him."
        ),
    },
    "endings": {
        "label": "Generic ending versus distinct story resolutions",
        "weak": (
            "Success: You solved the mystery. Failure: You did not solve it."
        ),
        "strong": (
            "Success: The archive is reopened and Mara and Elias decide "
            "together which records to restore first. Failure: The flood gate "
            "holds, but the missing ledger remains beyond reach; the siblings "
            "preserve the rescued fragments and agree to return."
        ),
    },
}

ROLE_EXAMPLES = {
    "architect": ("established_twist", "puzzle_link", "endings"),
    "puzzle_designer": ("puzzle_link",),
    "radio_writer": ("dialogue", "relationship", "callback", "endings"),
    "puzzle_editor": ("puzzle_link", "callback"),
    "story_editor": ("dialogue", "established_twist", "endings"),
}


def creative_calibration_block(role):
    """Return a short role-specific sample from the synthetic benchmark."""
    if role not in ROLE_EXAMPLES:
        raise ValueError("Unknown creative calibration role.")
    rows = ["SYNTHETIC CREATIVE CALIBRATION — examples only, not case content."]
    for key in ROLE_EXAMPLES[role]:
        example = CREATIVE_BENCHMARK[key]
        rows.extend((
            f"{example['label']}:",
            f"Weak: {example['weak']}",
            f"Stronger: {example['strong']}",
            "Aim for the stronger qualities without reusing its wording, names, "
            "setting, or plot.",
        ))
    return "\n".join(rows)
