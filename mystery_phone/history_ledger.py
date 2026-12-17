"""Spoiler-conscious metadata helpers for the permanent adventure history ledger."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import re


VOICE_ROSTER = (
    "Achernar",
    "Achird",
    "Algenib",
    "Algieba",
    "Alnilam",
    "Aoede",
    "Autonoe",
    "Callirrhoe",
    "Charon",
    "Despina",
    "Enceladus",
    "Erinome",
    "Fenrir",
    "Gacrux",
    "Iapetus",
    "Laomedeia",
    "Leda",
    "Orus",
    "Puck",
    "Pulcherrima",
    "Rasalgethi",
    "Sadachbia",
    "Sadaltager",
    "Schedar",
    "Sulafat",
    "Umbriel",
    "Vindemiatrix",
    "Zephyr",
    "Zubenelgenubi",
)

PUZZLE_FAMILY_NAMES = {
    1: "Wordplay & Keypad Letters",
    2: "Sound & Listening",
    3: "Contradictions & Deduction",
    4: "Clocks & Timetables",
    5: "Spaces & Layouts",
    6: "Objects & Gauges",
    7: "Patterns & Number Play",
    8: "Multi-Character Callbacks",
    9: "Theme Specials",
    10: "Tension & Survival Logic",
    11: "Folklore & Mystery Lore",
}

_MECHANIC_FAMILIES = {
    1: {
        "coded_telegram",
        "keypad_word",
        "letter_to_number",
        "telephone_message",
        "telephone_wordplay",
        "word_association_keypad",
        "wordplay_keypad_letters",
    },
    2: {
        "audio_detail",
        "audio_pattern_recognition",
        "listening",
        "listening_recall",
        "sound_or_earlier_detail",
        "sound_pattern",
    },
    3: {
        "contradiction",
        "logical_elimination",
        "testimony_consistency",
        "witness_contradiction",
    },
    4: {
        "alibi_timeline",
        "chronological_ordering",
        "clock",
        "timetable",
        "timeline",
        "timeline_constraint_chain",
    },
    5: {
        "layout",
        "map_layout",
        "room_layout",
        "spatial_assignment",
        "spatial_reasoning",
    },
    6: {
        "gauge",
        "investigative_discovery",
        "object_condition",
        "object_relation_match",
        "object_relationship",
        "objects_and_gauges",
    },
    7: {
        "interleaved_sequence",
        "linked_numeric_relations",
        "number_conversion",
        "number_pattern",
        "number_play",
        "numeric_pattern",
    },
    8: {
        "character_callback",
        "cross_character",
        "cross_character_corroboration",
        "cross_character_evidence",
        "cross_stage_deduction",
        "multi_character_callback",
        "multi_character_callbacks",
    },
    9: {"theme_special", "theme_specials"},
    10: {
        "risk_management",
        "survival_logic",
        "tension_and_survival_logic",
        "tension_survival",
    },
    11: {
        "folklore",
        "folklore_and_mystery_lore",
        "folklore_mystery_lore",
        "mystery_lore",
    },
}

_STYLE_FAMILIES = {
    style: family
    for family, styles in _MECHANIC_FAMILIES.items()
    for style in styles
}
_VOICE_EFFECT_ORDER = ("none", "radio", "intercom", "tannoy")
_FOUR_DIGIT_CODE = re.compile(r"[0-9]{4}\Z")
_MUSICAL_TERMS = (
    "music", "musical", "piano", "organ", "strings", "violin", "cello",
    "harp", "orchestra", "jazz", "waltz", "melody", "choir", "choral",
    "hymn", "carol", "synth", "score", "soundtrack", "ballroom", "band",
    "gramophone", "accordion", "harpsichord", "flute", "lullaby", "music_box",
)
_MUSICAL_TERM_PATTERN = re.compile(
    r"(?<!\w)(?:"
    + "|".join(
        re.escape(term).replace("_", r"[\s_-]+")
        for term in _MUSICAL_TERMS
    )
    + r")(?!\w)",
    re.IGNORECASE,
)
_PRODUCTION_KEYS = {
    "tts_model",
    "character_tts_model",
    "operator_tts_model",
    "voice_reuse_mode",
    "phrase_slots",
    "audio_script",
    "event_scripts",
    "initial_state",
    "offline_assets",
    "turn_gap_ms",
    "ambience_crossfade_ms",
    "sfx_anchors",
    "sfx_cues",
    "ambience",
    "music_cues",
    "music_gain_db",
}


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _speaker_key(value):
    return " ".join(_text(value).casefold().split())


def _mechanic_family(stage):
    mechanic = _text(stage.get("puzzle_mechanic_id")).casefold()
    mechanic = re.sub(r"[^a-z0-9]+", "_", mechanic).strip("_")
    for family, mechanics in _MECHANIC_FAMILIES.items():
        if mechanic in mechanics:
            return family


def _stage_family(stage):
    family = stage.get("puzzle_family")
    if type(family) is int and 1 <= family <= 11:
        return family
    family = _mechanic_family(stage)
    if family is not None:
        return family
    style = _text(stage.get("puzzle_style")).casefold()
    normalized_style = re.sub(r"[^a-z0-9]+", "_", style).strip("_")
    mapped = _STYLE_FAMILIES.get(normalized_style)
    if mapped is not None:
        return mapped
    if not style:
        return None
    return int.from_bytes(
        hashlib.sha256(style.encode("utf-8")).digest()[:2], "big"
    ) % 11 + 1


def _story_dna(metadata):
    source = metadata.get("story_dna")
    if not isinstance(source, dict):
        return None
    result = {}
    for field in (
        "story_format",
        "opening_hook",
        "tone",
        "victory_flavour",
        "failure_flavour",
    ):
        value = _text(source.get(field))
        if value:
            result[field] = value[:120]
    antagonists = source.get("antagonists")
    if isinstance(antagonists, list):
        result["antagonists"] = [
            {
                "archetype": _text(item.get("archetype"))[:120],
                "delivery": _text(item.get("delivery"))[:120],
            }
            for item in antagonists[:3]
            if isinstance(item, dict)
            and (_text(item.get("archetype")) or _text(item.get("delivery")))
        ]
    twist = _text(source.get("twist")) or "none"
    result["twist"] = twist[:120]
    return result


def entry_from_adventure(adventure, imported_at, played_at=None, audio_script=None):
    """Extract only validated, spoiler-conscious metadata from an ordinary story."""
    if not isinstance(adventure, dict) or adventure.get("event_kind") != "ordinary":
        return None
    metadata = adventure.get("metadata")
    case = adventure.get("case")
    if not isinstance(metadata, dict) or not isinstance(case, dict):
        return None
    stages = case.get("stages")
    if not isinstance(stages, list):
        return None

    characters = adventure.get("characters")
    character_by_key = {}
    character_default_effects = {}
    direction_effects = {}
    voice_effects = {}

    def add_voice(voice_id, effect="none", role=None):
        if (
            not isinstance(voice_id, str)
            or not voice_id.strip()
            or voice_id == "Kore"
            or role == "operator"
            or effect not in _VOICE_EFFECT_ORDER
        ):
            return
        voice_id = voice_id.strip()
        effects = voice_effects.setdefault(voice_id, [])
        if effect not in effects:
            effects.append(effect)

    for character in characters if isinstance(characters, list) else []:
        if not isinstance(character, dict):
            continue
        role = character.get("role")
        voice_id = character.get("voice_id")
        default_effect = character.get("voice_effect") or "none"
        keys = (
            character.get("id"),
            character.get("name"),
        )
        for key in keys:
            if isinstance(key, str):
                normalized_key = _speaker_key(key)
                character_by_key[normalized_key] = character
                character_default_effects[normalized_key] = default_effect
        add_voice(voice_id, default_effect, role)

    directions = case.get("character_voice_directions")
    for direction in directions if isinstance(directions, list) else []:
        if not isinstance(direction, dict):
            continue
        speaker_key = _speaker_key(direction.get("speaker"))
        character = character_by_key.get(speaker_key)
        if character:
            if "voice_effect" in direction:
                direction_effect = direction.get("voice_effect")
                if direction_effect:
                    direction_effects[speaker_key] = direction_effect
                    add_voice(
                        character.get("voice_id"),
                        direction_effect,
                        character.get("role"),
                    )

    scripts = [audio_script, adventure.get("audio_script")]
    for script in scripts:
        events = script.get("events") if isinstance(script, dict) else None
        if not isinstance(events, dict):
            continue
        for turns in events.values():
            if not isinstance(turns, list):
                continue
            for turn in turns:
                if not isinstance(turn, dict):
                    continue
                speaker = (
                    turn.get("speaker_id")
                    or turn.get("character_id")
                    or turn.get("speaker")
                )
                character = character_by_key.get(_speaker_key(speaker))
                voice_id = turn.get("voice_id")
                role = turn.get("role")
                if character:
                    voice_id = voice_id or character.get("voice_id")
                    role = role or character.get("role")
                effect = (
                    turn.get("voice_effect")
                    or direction_effects.get(_speaker_key(speaker))
                    or character_default_effects.get(_speaker_key(speaker))
                    or "none"
                )
                add_voice(
                    voice_id,
                    effect,
                    role,
                )

    family_values = []
    mechanic_ids = []
    listening_stages = []
    keypad_word_stages = []
    codes = []
    for index, stage in enumerate(stages, start=1):
        if not isinstance(stage, dict):
            continue
        mechanic = _text(stage.get("puzzle_mechanic_id"))
        if mechanic:
            mechanic_ids.append(mechanic)
        family = _stage_family(stage)
        if family is not None and family not in family_values:
            family_values.append(family)
        if (
            family == 2
            or _mechanic_family(stage) == 2
            or stage.get("puzzle_style") == "sound_or_earlier_detail"
        ):
            listening_stages.append(index)
        if family == 1 or _mechanic_family(stage) == 1:
            keypad_word_stages.append(index)
        answer = stage.get("answer")
        if isinstance(answer, str) and _FOUR_DIGIT_CODE.fullmatch(answer):
            codes.append(answer)

    return {
        "adventure_id": adventure["adventure_id"],
        "revision": adventure["revision"],
        "title": metadata.get("title", ""),
        "theme_id": metadata.get("theme_id", ""),
        "difficulty": metadata.get("difficulty"),
        "imported_at": imported_at,
        "played_at": played_at,
        "removed_from_library": False,
        "removed_at": None,
        "voices": [
            {
                "voice_id": voice_id,
                "voice_effects": [
                    effect for effect in _VOICE_EFFECT_ORDER
                    if effect in effects
                ],
            }
            for voice_id, effects in voice_effects.items()
        ],
        "puzzle_mechanic_ids": mechanic_ids,
        "puzzle_families": family_values,
        "listening_stages": listening_stages,
        "keypad_word_stages": keypad_word_stages,
        "codes_used": codes,
        "story_dna": _story_dna(metadata),
    }


def entry_date(entry):
    parsed_dates = []
    for value in (entry.get("played_at"), entry.get("imported_at")):
        if not isinstance(value, str):
            continue
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        parsed_dates.append(parsed.astimezone(timezone.utc))
    return max(parsed_dates, default=datetime.min.replace(tzinfo=timezone.utc))


def recent_entries(entries, *, now=None, days=30, latest=6, limit=8):
    now = now or datetime.now(timezone.utc)
    ordered = sorted(entries, key=entry_date, reverse=True)
    newest_ids = {id(item) for item in ordered[:latest]}
    cutoff = now - timedelta(days=days)
    selected = [
        item for item in ordered
        if entry_date(item) >= cutoff or id(item) in newest_ids
    ]
    return selected[:limit]


def is_spoiler_protected(entry):
    return entry.get("played_at") is None and entry.get(
        "removed_from_library"
    ) is False


def _redact_answer_text(value, codes):
    if isinstance(value, str):
        for code in codes if isinstance(codes, list) else []:
            if isinstance(code, str) and _FOUR_DIGIT_CODE.fullmatch(code):
                value = re.sub(
                    rf"(?<![0-9]){re.escape(code)}(?![0-9])",
                    "[answer withheld]",
                    value,
                )
        return value
    if isinstance(value, list):
        return [_redact_answer_text(item, codes) for item in value]
    if isinstance(value, dict):
        return {
            key: _redact_answer_text(item, codes)
            for key, item in value.items()
        }
    return value


def public_entry(entry):
    """Return no raw answers and hide unreleased twists for unplayed library entries."""
    codes = entry.get("codes_used", [])
    result = {
        key: value
        for key, value in entry.items()
        if key != "codes_used"
    }
    result["title"] = _redact_answer_text(result.get("title"), codes)
    result["puzzle_mechanic_ids"] = _redact_answer_text(
        result.get("puzzle_mechanic_ids", []), codes
    )
    story_dna = result.get("story_dna")
    if isinstance(story_dna, dict):
        story_dna = _redact_answer_text(story_dna, codes)
        if is_spoiler_protected(entry) and story_dna.get("twist") != "none":
            story_dna.pop("twist", None)
            story_dna["twist_hidden"] = True
        result["story_dna"] = story_dna
    return result


def _antagonist_summary(story_dna):
    antagonists = story_dna.get("antagonists", [])
    return "; ".join(
        " / ".join(
            value for value in (item.get("archetype"), item.get("delivery")) if value
        )
        for item in antagonists
        if isinstance(item, dict)
    ) or "unspecified"


def build_showrunner_brief(entries, *, theme_profiles=None, now=None):
    """Build the five compact, spoiler-conscious production-planning windows."""
    now = now or datetime.now(timezone.utc)
    records = list(entries)
    active_profiles = {
        theme_id: profile
        for theme_id, profile in (theme_profiles or {}).items()
        if isinstance(profile, dict) and profile.get("selectable") is True
    }
    recent = recent_entries(records, now=now)
    medium = [
        entry for entry in records
        if entry_date(entry) >= now - timedelta(days=180)
    ]
    recent_families = {
        family
        for entry in recent
        for family in entry.get("puzzle_families", [])
    }

    voice_counts = Counter()
    voice_last_used = {}
    voice_pairings = {voice: [] for voice in VOICE_ROSTER}
    for entry in records:
        for voice in entry.get("voices", []):
            voice_id = voice.get("voice_id")
            if voice_id not in voice_pairings:
                continue
            voice_counts[voice_id] += 1
            used_date = entry_date(entry)
            used_at = (
                used_date.isoformat(timespec="seconds")
                if used_date.year > 1
                else None
            )
            if entry_date(entry) >= entry_date(
                {"imported_at": voice_last_used.get(voice_id)}
            ):
                voice_last_used[voice_id] = used_at
    for entry in recent:
        for voice in entry.get("voices", []):
            voice_id = voice.get("voice_id")
            if voice_id in voice_pairings:
                for effect in voice.get("voice_effects", []):
                    pairing = f"{voice_id} + {effect}"
                    if pairing not in voice_pairings[voice_id]:
                        voice_pairings[voice_id].append(pairing)

    lines = ["1. All-Time 29-Voice Usage Scoreboard"]
    for voice_id in sorted(
        VOICE_ROSTER,
        key=lambda item: (
            voice_counts[item],
            entry_date({"imported_at": voice_last_used.get(item)}),
            item.casefold(),
        ),
    ):
        pairings = ", ".join(voice_pairings[voice_id][:3]) or "no recent pairing"
        lines.append(
            f"- {voice_id}: {voice_counts[voice_id]} stories; "
            f"last {voice_last_used.get(voice_id) or 'never'}; {pairings}"
        )

    theme_counts = Counter(
        entry.get("theme_id")
        for entry in records
        if entry.get("theme_id") in active_profiles
    )
    family_counts = Counter(
        family
        for entry in records
        for family in entry.get("puzzle_families", [])
        if type(family) is int and 1 <= family <= 11
    )
    lines.append("2. All-Time Active Theme & Puzzle Family Tally")
    for theme_id, profile in sorted(
        active_profiles.items(),
        key=lambda pair: pair[1].get("display_name", pair[0]).casefold(),
    ):
        count = theme_counts[theme_id]
        lines.append(
            f"- {profile.get('display_name', theme_id)}: {count}"
            + (" — no stories yet" if count == 0 else "")
        )
    for family in range(1, 12):
        count = family_counts[family]
        overdue = family not in recent_families
        lines.append(
            f"- Family {family} {PUZZLE_FAMILY_NAMES[family]}: {count}"
            + (" — OVERDUE" if overdue else "")
        )

    lines.append("3. Recent Cool-Down Window")
    if not recent:
        lines.append("- No ordinary adventures are recorded yet.")
    recent_code_count = 0
    for entry in recent:
        codes = entry.get("codes_used", [])
        dna = _redact_answer_text(entry.get("story_dna") or {}, codes)
        protected = is_spoiler_protected(entry)
        twist = dna.get("twist", "none")
        twist_text = "hidden (unplayed)" if protected and twist != "none" else twist
        lines.append(
            "- "
            f"title={_redact_answer_text(entry.get('title', 'Untitled adventure'), codes)}; "
            f"theme={active_profiles.get(entry.get('theme_id'), {}).get('display_name', entry.get('theme_id', 'Unknown theme'))}; "
            f"date={entry_date(entry).date().isoformat()}; "
            f"format={dna.get('story_format', 'unspecified')}; "
            f"opposition={_antagonist_summary(dna)}; "
            f"hook={dna.get('opening_hook', 'unspecified')}; "
            f"victory={dna.get('victory_flavour', 'unspecified')}; "
            f"failure={dna.get('failure_flavour', 'unspecified')}; "
            f"twist={twist_text}; "
            f"listening slots={entry.get('listening_stages', [])}; "
            f"keypad slots={entry.get('keypad_word_stages', [])}; "
            f"mechanics={_redact_answer_text(entry.get('puzzle_mechanic_ids', []), codes)}"
        )
        if not protected:
            recent_code_count += len(entry.get("codes_used", []))
    lines.append(
        "- Recent played/removed code answers: "
        + (
            (
                "50+ stored; answer values withheld"
                if recent_code_count > 50
                else f"{recent_code_count} stored; answer values withheld"
            )
            if recent_code_count
            else "none stored"
        )
    )

    lines.append("4. Medium Window (last 180 days)")
    medium_families = Counter(
        family
        for entry in medium
        for family in entry.get("puzzle_families", [])
        if type(family) is int and 1 <= family <= 11
    )
    heaviest = sorted(
        range(1, 12), key=lambda family: (-medium_families[family], family)
    )[:3]
    overdue = [
        family for family in range(1, 12) if medium_families[family] == 0
    ]
    lines.append(
        "- Heaviest families: "
        + (
            ", ".join(
                f"{family} ({medium_families[family]})" for family in heaviest
            )
            if medium else "no stories in this window"
        )
    )
    lines.append(
        "- Overdue families: "
        + (", ".join(str(family) for family in overdue) or "none")
    )
    tones = Counter(
        _redact_answer_text(
            (entry.get("story_dna") or {}).get("tone"),
            entry.get("codes_used", []),
        )
        for entry in medium
        if (entry.get("story_dna") or {}).get("tone")
    )
    lines.append(
        "- Tones: "
        + (", ".join(f"{tone} ({count})" for tone, count in tones.most_common(5)) or "none")
    )
    medium_voices = Counter(
        voice.get("voice_id")
        for entry in medium
        for voice in entry.get("voices", [])
        if voice.get("voice_id") in VOICE_ROSTER
    )
    lines.append(
        "- Voices: "
        + (
            ", ".join(
                f"{voice} ({count})"
                for voice, count in medium_voices.most_common(5)
            )
            or "none"
        )
    )

    lines.append("5. Same-Theme All-Time Snapshot")
    by_theme = {}
    for entry in records:
        theme_id = entry.get("theme_id")
        if theme_id in active_profiles:
            by_theme.setdefault(theme_id, []).append(entry)
    for theme_id in sorted(
        by_theme,
        key=lambda item: active_profiles[item].get("display_name", item).casefold(),
    ):
        lines.append(f"- {active_profiles[theme_id].get('display_name', theme_id)}")
        for entry in sorted(by_theme[theme_id], key=entry_date):
            dna = _redact_answer_text(
                entry.get("story_dna") or {},
                entry.get("codes_used", []),
            )
            protected = is_spoiler_protected(entry)
            twist = dna.get("twist", "none")
            if protected and twist != "none":
                twist = "hidden"
            lines.append(
                "  "
                f"title={_redact_answer_text(entry.get('title', 'Untitled adventure'), entry.get('codes_used', []))}; "
                f"date={entry_date(entry).date().isoformat()} | "
                f"{dna.get('story_format', 'unspecified')} | "
                f"{_antagonist_summary(dna)} | "
                f"{dna.get('opening_hook', 'unspecified')} | "
                f"tone={dna.get('tone', 'unspecified')} | "
                f"victory={dna.get('victory_flavour', 'unspecified')} | "
                f"failure={dna.get('failure_flavour', 'unspecified')} | "
                f"twist={twist}"
            )
    if not by_theme:
        lines.append("- No active-theme stories are recorded.")
    return "\n".join(lines)


def variety_advisories(draft, entries, *, now=None, audio_script=None):
    """Return non-blocking variety and all-time code-collision advisories."""
    draft_id = draft.get("adventure_id") if isinstance(draft, dict) else None
    comparable = [
        entry for entry in entries if entry.get("adventure_id") != draft_id
    ]
    recent = recent_entries(comparable, now=now)
    advisories = []
    if audio_script is None:
        audio_script = (
            draft.get("production", {}).get("audio_script")
            if isinstance(draft.get("production"), dict) else None
        )
    draft_entry = entry_from_adventure(
        draft, "", audio_script=audio_script
    )
    if draft_entry is not None:
        recent_voice_ids = {
            voice_id
            for entry in recent[:3]
            for voice_id in {
                voice.get("voice_id")
                for voice in entry.get("voices", [])
                if isinstance(voice, dict)
            }
        }
        all_voice_counts = Counter(
            voice.get("voice_id")
            for entry in comparable
            for voice in entry.get("voices", [])
        )
        min_roster_count = min(
            (all_voice_counts[voice_id] for voice_id in VOICE_ROSTER),
            default=0,
        )
        used_draft_voices = {
            voice.get("voice_id")
            for voice in draft_entry["voices"]
            if isinstance(voice, dict)
        }
        draft_voice_effects = {
            voice["voice_id"]: voice.get("voice_effects", [])
            for voice in draft_entry["voices"]
            if isinstance(voice, dict)
        }
        recent_voice_counts = Counter(
            voice_id
            for entry in recent
            for voice_id in {
                voice.get("voice_id")
                for voice in entry.get("voices", [])
                if isinstance(voice, dict)
            }
        )
        overused = sorted(
            (
                voice for voice in used_draft_voices
                if voice in VOICE_ROSTER
                and (
                    voice in recent_voice_ids
                    or recent_voice_counts[voice] >= 2
                    or all_voice_counts[voice] >= min_roster_count + 3
                )
            ),
            key=lambda voice: (-all_voice_counts[voice], voice.casefold()),
        )
        if overused:
            suggestions = sorted(
                (
                    voice for voice in VOICE_ROSTER
                    if voice not in used_draft_voices
                ),
                key=lambda voice: (all_voice_counts[voice], voice.casefold()),
            )[:5]
            overused_labels = [
                (
                    f"{voice} ({', '.join(draft_voice_effects[voice])})"
                    if draft_voice_effects.get(voice)
                    else voice
                )
                for voice in overused
            ]
            advisories.append(
                "Overused recent voices: "
                + ", ".join(overused_labels)
                + ". Consider these least-used voices: "
                + ", ".join(suggestions)
                + "."
            )

        recent_mechanics = {
            mechanic
            for entry in recent
            for mechanic in entry.get("puzzle_mechanic_ids", [])
        }
        repeated_mechanics = [
            mechanic for mechanic in draft_entry["puzzle_mechanic_ids"]
            if mechanic in recent_mechanics
        ]
        if repeated_mechanics:
            advisories.append(
                "Mechanic overlap: "
                + ", ".join(dict.fromkeys(repeated_mechanics))
                + " appeared in the recent cool-down window."
            )
        draft_families = set(draft_entry["puzzle_families"])
        overlapping_stories = []
        for entry in recent:
            shared_families = sorted(
                draft_families & set(entry.get("puzzle_families", []))
            )
            if len(shared_families) < 3:
                continue
            family_labels = ", ".join(
                f"{family} {PUZZLE_FAMILY_NAMES[family]}"
                for family in shared_families
            )
            title = _redact_answer_text(
                entry.get("title", "Untitled adventure"),
                entry.get("codes_used", []),
            )
            overlapping_stories.append(
                f'"{title}" ({family_labels})'
            )
        if overlapping_stories:
            advisories.append(
                "Puzzle-family overlap with recent stories: "
                + "; ".join(overlapping_stories)
                + "."
            )

        draft_format = (
            draft.get("metadata", {}).get("story_dna", {}).get("story_format")
            if isinstance(draft.get("metadata"), dict)
            and isinstance(draft.get("metadata", {}).get("story_dna"), dict)
            else None
        )
        if draft_format and any(
            (entry.get("story_dna") or {}).get("story_format", "").casefold()
            == draft_format.casefold()
            for entry in recent
        ):
            advisories.append(
                "Repeated story format: this format appears in the recent cool-down window."
            )
        recent_listening_slots = {
            slot
            for entry in recent
            for slot in entry.get("listening_stages", [])
        }
        repeated_slots = sorted(
            set(draft_entry["listening_stages"]) & recent_listening_slots
        )
        if repeated_slots:
            advisories.append(
                "Repeated listening-stage slot: stage "
                + ", ".join(str(slot) for slot in repeated_slots)
                + " also uses a listening puzzle in a recent story."
            )

    all_codes = {
        code
        for entry in comparable
        for code in entry.get("codes_used", [])
        if isinstance(code, str) and _FOUR_DIGIT_CODE.fullmatch(code)
    }
    stages = (
        draft.get("case", {}).get("stages", [])
        if isinstance(draft, dict) and isinstance(draft.get("case"), dict)
        else []
    )
    code_warnings = []
    for index, stage in enumerate(stages, start=1):
        if not isinstance(stage, dict):
            continue
        answer = stage.get("answer")
        if isinstance(answer, str) and _FOUR_DIGIT_CODE.fullmatch(answer) and answer in all_codes:
            stage_number = stage.get("stage", index)
            if type(stage_number) is not int:
                stage_number = index
            code_warnings.append(
                f"Stage {stage_number} reuses a 4-digit code from an earlier "
                "adventure — consider choosing a fresh code."
            )
    return advisories, code_warnings


def _contains_key(value, target):
    if isinstance(value, dict):
        return any(
            key == target or _contains_key(item, target)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_key(item, target) for item in value)
    return False


def _cue_events(value):
    return {
        cue.get("event_id")
        for cue in value
        if isinstance(cue, dict) and isinstance(cue.get("event_id"), str)
    } if isinstance(value, list) else set()


def _asset_is_musical(asset_id, asset):
    values = [asset_id]
    if isinstance(asset, dict):
        if asset.get("category") == "music":
            return True
        values.extend(
            asset.get(key)
            for key in (
                "display_name",
                "title",
                "prompt",
                "source_prompt",
                "tags",
            )
        )
        provenance = asset.get("source_provenance")
        if isinstance(provenance, dict):
            values.extend(
                provenance.get(key)
                for key in (
                    "source_prompt",
                    "source_title",
                    "source_description",
                )
            )
    text = " ".join(
        str(value) for value in values if isinstance(value, (str, list, tuple))
    )
    return bool(_MUSICAL_TERM_PATTERN.search(text))


def _asset_is_ambience(asset_id, asset):
    if not isinstance(asset, dict):
        return isinstance(asset_id, str) and ".ambience." in asset_id.casefold()
    if asset.get("category") == "ambience":
        return True
    identifier = asset_id.casefold() if isinstance(asset_id, str) else ""
    if ".ambience." in identifier or identifier.startswith("ambience."):
        return True
    tags = asset.get("tags", [])
    if isinstance(tags, str):
        tags = [tags]
    return isinstance(tags, (list, tuple)) and any(
        isinstance(tag, str) and "ambience" in tag.casefold()
        for tag in tags
    )


def _spoken_stats(turns):
    if not isinstance(turns, list):
        return 0, set()
    count = 0
    speakers = set()
    for turn in turns:
        if not isinstance(turn, dict) or turn.get("type") == "sfx":
            continue
        text = turn.get("text")
        if isinstance(text, str):
            count += len(text)
        speaker = (
            turn.get("speaker_id")
            or turn.get("character_id")
            or turn.get("speaker")
        )
        if isinstance(speaker, str) and speaker.strip():
            speakers.add(speaker.strip().casefold())
    return count, speakers


def production_preflight_warnings(adventure, production, library=None):
    """Return descriptive, non-blocking preflight warnings without story text."""
    warnings = []
    production = production if isinstance(production, dict) else {}
    unknown = sorted(set(production) - _PRODUCTION_KEYS)
    if unknown:
        warnings.append(
            "Unrecognised production keys: "
            + ", ".join(unknown)
            + ". Check spelling and supported production fields."
        )
    if _contains_key(production, "voice_model") or _contains_key(
        adventure, "voice_model"
    ):
        warnings.append(
            "Found the unsupported key 'voice_model'; use 'tts_model' for speech model selection."
        )

    music_events = _cue_events(production.get("music_cues"))
    sfx_cues = production.get("sfx_cues")
    if music_events and isinstance(sfx_cues, list):
        for cue in sfx_cues:
            if (
                not isinstance(cue, dict)
                or cue.get("event_id") not in music_events
            ):
                continue
            asset_id = cue.get("asset_id")
            asset = library.get_asset(asset_id) if (
                library is not None
                and isinstance(asset_id, str)
                and callable(getattr(library, "get_asset", None))
            ) else None
            if _asset_is_musical(asset_id, asset):
                warnings.append(
                    f"Event {cue['event_id']} combines generated music with a musical Sound Archive cue; consider choosing one music layer."
                )

    if isinstance(sfx_cues, list):
        for cue in sfx_cues:
            if not isinstance(cue, dict):
                continue
            event_id = cue.get("event_id")
            if not isinstance(event_id, str) or not re.fullmatch(
                r"(?:stage:[0-9]+|replay:[0-9]+|ending:success|ending:failure:[0-9]+)",
                event_id,
            ):
                continue
            asset_id = cue.get("asset_id")
            asset = library.get_asset(asset_id) if (
                library is not None
                and isinstance(asset_id, str)
                and callable(getattr(library, "get_asset", None))
            ) else None
            if (
                _asset_is_ambience(asset_id, asset)
                and cue.get("loop") is not True
            ):
                warnings.append(
                    f"Background ambience on {event_id} should set 'loop': true for a complete scene."
                )

    script = production.get("audio_script")
    events = script.get("events") if isinstance(script, dict) else None
    if isinstance(events, dict):
        for event_id, replay_turns in events.items():
            match = re.fullmatch(r"replay:([0-9]+)", event_id) if isinstance(
                event_id, str
            ) else None
            if not match:
                continue
            stage_id = f"stage:{match.group(1)}"
            stage_turns = events.get(stage_id)
            if not isinstance(stage_turns, list) or not isinstance(replay_turns, list):
                continue
            stage_count, stage_speakers = _spoken_stats(stage_turns)
            replay_count, replay_speakers = _spoken_stats(replay_turns)
            stage_number = int(match.group(1))
            if stage_count and replay_count < stage_count * 0.65:
                warnings.append(
                    f"Replay {stage_number} contains less than 65% of its stage dialogue; check that replay restores enough context."
                )
            if len(stage_speakers) >= 2 and len(replay_speakers) == 1:
                warnings.append(
                    f"Replay {stage_number} reduces a multi-speaker scene to one speaker."
                )
    return list(dict.fromkeys(warnings))
