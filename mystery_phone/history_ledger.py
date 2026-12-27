"""Spoiler-conscious metadata helpers for the permanent adventure history ledger."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
from itertools import combinations
import math
import re

try:
    from . import puzzle_quality
except ImportError:
    import puzzle_quality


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
PUZZLE_STYLES = tuple(puzzle_quality.PUZZLE_MECHANISM_TAXONOMY)
TTS_MODELS = (
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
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
    "hymn", "carol", "song", "synth", "score", "soundtrack", "ballroom",
    "lounge", "band",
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
    "combine_two_speaker_scenes",
    "multi_speaker_turn_cap",
}


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _duration_minutes(value):
    if type(value) is int and value >= 0:
        return value
    if (
        isinstance(value, float)
        and math.isfinite(value)
        and value >= 0
    ):
        return int(round(value))
    return None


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


def _story_dna(metadata, character_names=()):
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
        character_names = [
            name
            for name in character_names
            if isinstance(name, str) and name.strip()
        ]
        result["antagonists"] = [
            {
                "archetype": _text(item.get("archetype"))[:120],
                "delivery": _text(item.get("delivery"))[:120],
            }
            for item in antagonists[:3]
            if isinstance(item, dict)
            and (_text(item.get("archetype")) or _text(item.get("delivery")))
            and not any(
                re.search(
                    rf"\b{re.escape(name)}\b",
                    _text(item.get("archetype"))
                    + " "
                    + _text(item.get("delivery")),
                    re.IGNORECASE,
                )
                for name in character_names
            )
        ]
    twist = _text(source.get("twist")) or "none"
    result["twist"] = twist[:120]
    return result


def entry_from_adventure(
    adventure,
    imported_at,
    played_at=None,
    audio_script=None,
    production_metadata=None,
):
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
    directions_by_key = {}
    voice_effects = {}
    voice_profiles = set()
    non_operator_speakers = set()
    model_turn_counts = Counter()
    model_role_speakers = {model: set() for model in TTS_MODELS}
    tts_models_seen = set()
    production = adventure.get("production")
    if not isinstance(production, dict):
        production = metadata.get("production")
    production = dict(production) if isinstance(production, dict) else {}
    if isinstance(production_metadata, dict):
        production.update(production_metadata)
    production_default_model = (
        production.get("tts_model")
        or metadata.get("tts_model")
        or "gemini-3.8-flash-tts"
    )
    if production_default_model not in TTS_MODELS:
        production_default_model = "gemini-3.8-flash-tts"

    for character in characters if isinstance(characters, list) else []:
        if not isinstance(character, dict):
            continue
        for key in (character.get("id"), character.get("name")):
            if isinstance(key, str) and key.strip():
                normalized_key = _speaker_key(key)
                character_by_key[normalized_key] = character

    directions = case.get("character_voice_directions")
    for direction in directions if isinstance(directions, list) else []:
        if isinstance(direction, dict):
            speaker_key = _speaker_key(direction.get("speaker"))
            if speaker_key:
                directions_by_key[speaker_key] = direction

    def resolved_voice(speaker, turn=None):
        turn = turn if isinstance(turn, dict) else {}
        speaker_key = _speaker_key(speaker)
        character = character_by_key.get(speaker_key, {})
        direction = directions_by_key.get(speaker_key, {})
        model_direction = direction
        if not model_direction and isinstance(character, dict):
            model_direction = next(
                (
                    directions_by_key[key]
                    for key in (
                        _speaker_key(character.get("id")),
                        _speaker_key(character.get("name")),
                    )
                    if key in directions_by_key
                ),
                {},
            )
        voice_id = turn.get("voice_id") or character.get("voice_id")
        role = turn.get("role") or character.get("role")
        effect = (
            turn.get("voice_effect")
            or model_direction.get("voice_effect")
            or character.get("voice_effect")
            or "none"
        )
        production_role_model = (
            production.get("operator_tts_model")
            if role == "operator"
            else production.get("character_tts_model")
        )
        model = (
            turn.get("tts_model")
            or model_direction.get("tts_model")
            or character.get("tts_model")
            or production_role_model
            or production_default_model
        )
        if effect not in _VOICE_EFFECT_ORDER:
            effect = "none"
        if model not in TTS_MODELS:
            model = "gemini-3.8-flash-tts"
        return speaker_key, voice_id, role, effect, model

    def add_voice(speaker, turn=None, *, count_turn=False):
        speaker_key, voice_id, role, effect, model = resolved_voice(speaker, turn)
        character = character_by_key.get(speaker_key)
        role_identity = _speaker_key(
            character.get("id") if isinstance(character, dict) else speaker
        )
        identity = role_identity or speaker_key
        tts_models_seen.add(model)
        model_role_speakers[model].add(identity)
        if count_turn:
            model_turn_counts[model] += 1
        if (
            not isinstance(voice_id, str)
            or not voice_id.strip()
            or voice_id.strip() == "Kore"
            or role == "operator"
            or not speaker_key
        ):
            return
        voice_id = voice_id.strip()
        non_operator_speakers.add(identity)
        voice_effects.setdefault(voice_id, set()).add(effect)
        voice_profiles.add((voice_id, effect, model))

    for character in characters if isinstance(characters, list) else []:
        if not isinstance(character, dict):
            continue
        add_voice(character.get("id") or character.get("name"))

    scripts = [audio_script, adventure.get("audio_script")]
    seen_turns = set()
    multi_speaker_call_ids = set()
    for script in scripts:
        events = script.get("events") if isinstance(script, dict) else None
        if not isinstance(events, dict):
            continue
        for event_id, turns in events.items():
            if not isinstance(turns, list):
                continue
            for turn_index, turn in enumerate(turns):
                if not isinstance(turn, dict) or turn.get("type") == "sfx":
                    continue
                identity = (event_id, turn_index)
                if identity in seen_turns:
                    continue
                seen_turns.add(identity)
                speaker = (
                    turn.get("speaker_id")
                    or turn.get("character_id")
                    or turn.get("speaker")
                )
                add_voice(speaker, turn, count_turn=True)
                if turn.get("multi_speaker_batch") is True:
                    multi_speaker_call_ids.add(
                        turn.get("multi_speaker_batch_id")
                        or (event_id, turn_index)
                    )
    multi_speaker_calls = len(multi_speaker_call_ids)

    mix_metadata = production.get("tts_model_mix")
    if not isinstance(mix_metadata, dict):
        mix_metadata = {}
    metadata_speaking_cast_count = production.get("speaking_cast_count", 0)
    if type(metadata_speaking_cast_count) is not int:
        metadata_speaking_cast_count = 0
    metadata_model_role_counts = {
        "gemini-3.8-flash-tts": mix_metadata.get("flash_roles", 0),
        "gemini-3.8-flash-lite-tts": mix_metadata.get(
            "flash_lite_roles", 0
        ),
    }
    for model, metadata_key in (
        ("gemini-3.8-flash-tts", "flash_turns"),
        ("gemini-3.8-flash-lite-tts", "flash_lite_turns"),
    ):
        count = mix_metadata.get(metadata_key, 0)
        if type(count) is int and count > model_turn_counts[model]:
            model_turn_counts[model] = count
        role_count = metadata_model_role_counts[model]
        metadata_model_role_counts[model] = (
            role_count if type(role_count) is int and role_count > 0 else 0
        )
    provider_models = production.get("provider_models")
    if isinstance(provider_models, dict):
        tts_models_seen.update(
            model for model in provider_models if model in TTS_MODELS
        )
    source_profiles = production.get("voice_cast_profile")
    if isinstance(source_profiles, list):
        for profile in source_profiles:
            if not isinstance(profile, dict):
                continue
            voice_id = _text(profile.get("voice_id"))
            model = profile.get("tts_model")
            effect = profile.get("voice_effect", "none")
            if (
                not voice_id
                or voice_id == "Kore"
                or model not in TTS_MODELS
                or effect not in _VOICE_EFFECT_ORDER
            ):
                continue
            voice_profiles.add((voice_id, effect, model))
            voice_effects.setdefault(voice_id, set()).add(effect)
            tts_models_seen.add(model)
    source_diagnostics = production.get("multi_speaker_diagnostics")
    if isinstance(source_diagnostics, list):
        for diagnostic in source_diagnostics:
            if not isinstance(diagnostic, dict):
                continue
            model = diagnostic.get("model")
            speakers = diagnostic.get("speakers")
            if not isinstance(speakers, list):
                continue
            for speaker in speakers:
                if not isinstance(speaker, dict):
                    continue
                voice_id = _text(speaker.get("voice_id"))
                speaker_id = _text(speaker.get("speaker_id"))
                speaker_model = speaker.get("tts_model", model)
                effect = speaker.get("voice_effect", "none")
                if speaker_model not in TTS_MODELS:
                    speaker_model = model
                if speaker_model not in TTS_MODELS:
                    continue
                tts_models_seen.add(speaker_model)
                if speaker_id:
                    model_role_speakers[speaker_model].add(speaker_id)
                if not voice_id or voice_id == "Kore":
                    continue
                if speaker_id:
                    non_operator_speakers.add(speaker_id)
                if effect not in _VOICE_EFFECT_ORDER:
                    effect = "none"
                voice_profiles.add((voice_id, effect, speaker_model))
                voice_effects.setdefault(voice_id, set()).add(effect)
    summary = production.get("speech_call_summary")
    if not isinstance(summary, dict):
        summary = {}
    diagnostic_calls = (
        production.get("multi_speaker_call_count")
        or summary.get("two_speaker_calls")
        or mix_metadata.get("two_speaker_batched_calls")
        or (len(source_diagnostics) if isinstance(source_diagnostics, list) else 0)
    )
    if type(diagnostic_calls) is int and diagnostic_calls > 0:
        multi_speaker_calls = max(multi_speaker_calls, diagnostic_calls)
    voice_effects_used = sorted(
        effect
        for effect in _VOICE_EFFECT_ORDER
        if effect != "none"
        and any(effect in effects for effects in voice_effects.values())
    )

    family_values = []
    puzzle_styles = []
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
        style = stage.get("puzzle_style")
        if style in PUZZLE_STYLES and style not in puzzle_styles:
            puzzle_styles.append(style)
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

    all_scripts = [
        script for script in scripts
        if isinstance(script, dict) and isinstance(script.get("events"), dict)
    ]
    music_sources = [
        production.get("music_cues"),
        production.get("music"),
        metadata.get("music_cues"),
    ]
    uses_underscore_music = production.get("uses_underscore_music") is True or any(
        isinstance(cue, dict)
        and (
            cue.get("type") == "underscore"
            or cue.get("kind") == "underscore"
            or cue.get("cue_type") == "underscore"
        )
        for source in music_sources
        for cue in (source if isinstance(source, list) else [])
    )
    reused_operator_opening = any(
        isinstance(item, dict)
        and item.get("event_id") == "opening"
        and item.get("role") == "operator"
        for item in production.get("selected_reusable_phrases", [])
    ) or any(
        isinstance(item, dict)
        and item.get("event_id") == "opening"
        and item.get("role") == "operator"
        for item in production.get("phrase_slots", [])
    )
    authored_operator_opening = any(
        event_id == "opening"
        and isinstance(turns, list)
        and any(
            isinstance(turn, dict)
            and (
                turn.get("role") == "operator"
                or turn.get("voice_id") == "Kore"
                or resolved_voice(
                    turn.get("speaker_id")
                    or turn.get("character_id")
                    or turn.get("speaker"),
                    turn,
                )[2] == "operator"
            )
            for turn in turns
        )
        for script in all_scripts
        for event_id, turns in script["events"].items()
    )
    has_custom_operator_opening = (
        production.get("has_custom_operator_opening") is True
        or metadata.get("has_custom_operator_opening") is True
        or (authored_operator_opening and not reused_operator_opening)
    )
    model_mix = {
        "flash_turns": model_turn_counts["gemini-3.8-flash-tts"],
        "flash_lite_turns": model_turn_counts["gemini-3.8-flash-lite-tts"],
        "flash_roles": max(
            len(model_role_speakers["gemini-3.8-flash-tts"]),
            metadata_model_role_counts["gemini-3.8-flash-tts"],
        ),
        "flash_lite_roles": max(
            len(model_role_speakers["gemini-3.8-flash-lite-tts"]),
            metadata_model_role_counts["gemini-3.8-flash-lite-tts"],
        ),
        "two_speaker_batched_calls": multi_speaker_calls,
    }
    profile_rows = [
        {
            "voice_id": voice_id,
            "voice_effect": effect,
            "tts_model": model,
        }
        for voice_id, effect, model in sorted(voice_profiles)
    ]
    used_models = sorted(model for model in tts_models_seen if model in TTS_MODELS)
    code_hashes = sorted({
        hashlib.sha256(("boo-history-code:" + code).encode("ascii")).hexdigest()
        for code in codes
    })
    character_names = [
        item.get("name")
        for item in (characters if isinstance(characters, list) else [])
        if isinstance(item, dict)
    ]
    return {
        "adventure_id": adventure["adventure_id"],
        "revision": adventure["revision"],
        "title": metadata.get("title", ""),
        "theme_id": metadata.get("theme_id", ""),
        "difficulty": metadata.get("difficulty"),
        "stage_count": len(stages),
        "length_category": _text(metadata.get("length_category")),
        "estimated_duration_minutes": _duration_minutes(
            metadata.get("estimated_duration_minutes")
        ),
        "imported_at": imported_at,
        "played_at": played_at,
        "play_count": 1 if played_at else 0,
        "completed_count": 1 if played_at else 0,
        "last_played_at": played_at,
        "last_outcome": None,
        "last_play_session_id": None,
        "last_completed_session_id": None,
        "rating": None,
        "player_note": None,
        "removed_from_library": False,
        "removed_at": None,
        "voices_used": sorted(voice_effects),
        "voice_cast_profile": profile_rows,
        "tts_models_used": used_models,
        "tts_model_mix": model_mix,
        "voice_effects_used": voice_effects_used,
        "speaking_cast_count": max(
            len(non_operator_speakers), metadata_speaking_cast_count
        ),
        "uses_underscore_music": uses_underscore_music,
        "has_custom_operator_opening": has_custom_operator_opening,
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
        "puzzle_styles": puzzle_styles,
        "listening_stages": listening_stages,
        "keypad_word_stages": keypad_word_stages,
        "codes_used": codes,
        "code_hashes": code_hashes,
        "story_dna": _story_dna(metadata, character_names),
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
        if key not in {"codes_used", "code_hashes"}
    }
    result["title"] = _redact_answer_text(result.get("title"), codes)
    result["player_note"] = _redact_answer_text(
        result.get("player_note"),
        codes,
    )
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


def history_summary(entries, *, theme_profiles=None, now=None):
    """Return complete non-spoiler all-time production variety rollups."""
    now = now or datetime.now(timezone.utc)
    records = list(entries)
    active_profiles = {
        theme_id: profile
        for theme_id, profile in (theme_profiles or {}).items()
        if isinstance(profile, dict) and profile.get("selectable") is True
    }
    ordered = sorted(records, key=entry_date, reverse=True)

    def voices_for(entry):
        values = entry.get("voices_used")
        if not isinstance(values, list):
            values = [
                voice.get("voice_id")
                for voice in entry.get("voices", [])
                if isinstance(voice, dict)
            ]
        return {
            value for value in values
            if isinstance(value, str) and value in VOICE_ROSTER
        }

    voice_counts = Counter(
        voice for entry in records for voice in voices_for(entry)
    )
    voice_last_used = {}
    recent = ordered[:5]
    recent_voices = []
    recent_pairings = []
    for entry in records:
        when = entry_date(entry)
        for voice in voices_for(entry):
            if voice not in voice_last_used or when > voice_last_used[voice]:
                voice_last_used[voice] = when
    for entry in recent:
        voices = sorted(voices_for(entry))
        recent_voices.append({
            "theme_id": entry.get("theme_id"),
            "voices": voices,
        })
        profiles = entry.get("voice_cast_profile", [])
        for profile in profiles if isinstance(profiles, list) else []:
            if (
                isinstance(profile, dict)
                and profile.get("voice_id") in VOICE_ROSTER
                and isinstance(profile.get("voice_effect"), str)
            ):
                recent_pairings.append({
                    "voice_id": profile["voice_id"],
                    "voice_effect": profile["voice_effect"],
                })
    recent_pairings = list({
        (item["voice_id"], item["voice_effect"]): item
        for item in recent_pairings
    }.values())[-20:]
    nonzero_voice_counts = [
        count for count in voice_counts.values() if count > 0
    ]
    least_used = min(nonzero_voice_counts, default=None)
    voices = [
        {
            "voice_id": voice,
            "count": voice_counts[voice],
            "last_used_at": (
                voice_last_used[voice].isoformat(timespec="seconds")
                if voice in voice_last_used
                else None
            ),
        }
        for voice in VOICE_ROSTER
    ]

    theme_counts = Counter(
        entry.get("theme_id")
        for entry in records
        if entry.get("theme_id") in active_profiles
    )
    themes = []
    for theme_id, profile in sorted(
        active_profiles.items(),
        key=lambda item: item[1].get("display_name", item[0]).casefold(),
    ):
        theme_entries = [
            entry for entry in records if entry.get("theme_id") == theme_id
        ]
        played_count = sum(
            (
                entry.get("completed_count", 0) > 0
                or entry.get("played_at") is not None
            )
            for entry in theme_entries
        )
        started_count = sum(
            entry.get("play_count", entry.get("played_at") is not None) > 0
            for entry in theme_entries
        )
        themes.append({
            "theme_id": theme_id,
            "display_name": profile.get("display_name", theme_id),
            "built_count": theme_counts[theme_id],
            "started_count": started_count,
            "played_count": played_count,
        })

    family_counts = Counter(
        family
        for entry in records
        for family in entry.get("puzzle_families", [])
        if type(family) is int and 1 <= family <= 11
    )
    nonzero_family_counts = [
        family_counts[family]
        for family in range(1, 12)
        if family_counts[family] > 0
    ]
    least_used_family_count = min(nonzero_family_counts, default=None)
    styles_counts = Counter(
        style
        for entry in records
        for style in entry.get("puzzle_styles", [])
        if style in PUZZLE_STYLES
    )
    code_hashes_by_entry = []
    for entry in records:
        hashes = entry.get("code_hashes")
        if "code_hashes" not in entry:
            codes = entry.get("codes_used", [])
            hashes = (
                [
                    hashlib.sha256(
                        ("boo-history-code:" + code).encode("ascii")
                    ).hexdigest()
                    for code in codes
                    if isinstance(code, str)
                    and _FOUR_DIGIT_CODE.fullmatch(code)
                ]
                if isinstance(codes, list)
                else []
            )
        code_hashes_by_entry.append(hashes if isinstance(hashes, list) else [])
    code_counts = Counter(
        code_hash
        for hashes in code_hashes_by_entry
        for code_hash in hashes
        if isinstance(code_hash, str) and re.fullmatch(r"[a-f0-9]{64}", code_hash)
    )
    story_dna_fields = (
        "story_format",
        "tone",
        "opening_hook",
        "victory_flavour",
        "failure_flavour",
    )
    dna_counts = {
        field: Counter()
        for field in story_dna_fields
    }
    archetype_counts = Counter()
    delivery_counts = Counter()
    twists = Counter()
    for entry in records:
        codes = entry.get("codes_used", [])
        dna = _redact_answer_text(entry.get("story_dna") or {}, codes)
        for field in story_dna_fields:
            value = dna.get(field)
            if isinstance(value, str) and value:
                dna_counts[field][value] += 1
        for antagonist in dna.get("antagonists", []):
            if not isinstance(antagonist, dict):
                continue
            if antagonist.get("archetype"):
                archetype_counts[antagonist["archetype"]] += 1
            if antagonist.get("delivery"):
                delivery_counts[antagonist["delivery"]] += 1
        twists["none" if dna.get("twist", "none") == "none" else "twist"] += 1
    model_totals = Counter()
    effects = Counter()
    for entry in records:
        mix = entry.get("tts_model_mix")
        if isinstance(mix, dict):
            for key, value in mix.items():
                if type(value) is int and value >= 0:
                    model_totals[key] += value
        effects.update(
            effect
            for effect in entry.get("voice_effects_used", [])
            if isinstance(effect, str)
        )

    def counter_rows(counter):
        return [
            {"value": value, "count": count}
            for value, count in counter.most_common()
        ]

    return {
        "voice_coverage": {
            "voices": voices,
            "untouched_voices": [
                voice["voice_id"] for voice in voices if voice["count"] == 0
            ],
            "least_used_voices": [
                voice["voice_id"] for voice in voices
                if least_used is not None and voice["count"] == least_used
            ],
            "recent_last_five": recent_voices,
            "recent_voice_effect_pairings": recent_pairings,
        },
        "theme_coverage": {
            "themes": themes,
            "untouched_active_themes": [
                item["theme_id"] for item in themes if item["built_count"] == 0
            ],
            "built_but_not_yet_played": [
                item["theme_id"] for item in themes
                if item["built_count"] > 0 and item["played_count"] == 0
            ],
        },
        "puzzle_coverage": {
            "families": [
                {
                    "family": family,
                    "name": PUZZLE_FAMILY_NAMES[family],
                    "count": family_counts[family],
                }
                for family in range(1, 12)
            ],
            "untouched_families": [
                family for family in range(1, 12) if family_counts[family] == 0
            ],
            "least_used_families": [
                family for family in range(1, 12)
                if (
                    least_used_family_count is not None
                    and family_counts[family] == least_used_family_count
                )
            ],
            "styles": [
                {"style": style, "count": styles_counts[style]}
                for style in PUZZLE_STYLES
            ],
            "recent_last_five": [
                {
                    "puzzle_families": entry.get("puzzle_families", []),
                    "puzzle_mechanic_ids": entry.get("puzzle_mechanic_ids", []),
                    "listening_stage_numbers": entry.get("listening_stages", []),
                }
                for entry in recent
            ],
            "guarded_unique_code_count": len(code_counts),
            "guarded_code_collision_count": sum(
                count - 1 for count in code_counts.values() if count > 1
            ),
        },
        "story_dna_frequency": {
            **{
                field: counter_rows(counter)
                for field, counter in dna_counts.items()
            },
            "antagonist_archetypes": counter_rows(archetype_counts),
            "antagonist_delivery_modes": counter_rows(delivery_counts),
            "twist_rate": {
                "none": twists["none"],
                "twist": twists["twist"],
            },
        },
        "story_scale": {
            "built_count": len(records),
            "total_plays": sum(
                entry.get("play_count", entry.get("played_at") is not None)
                for entry in records
            ),
            "total_completions": sum(
                entry.get(
                    "completed_count",
                    1 if entry.get("played_at") else 0,
                )
                for entry in records
            ),
            "by_stage_count": [
                {"stage_count": stage_count, "count": count}
                for stage_count, count in sorted(Counter(
                    entry.get("stage_count", 0) for entry in records
                ).items())
            ],
            "by_length_category": counter_rows(Counter(
                entry.get("length_category")
                for entry in records
                if entry.get("length_category")
            )),
        },
        "audio_coverage": {
            "tts_model_mix": dict(model_totals),
            "voice_effects": counter_rows(effects),
            "stories_with_underscore_music": sum(
                entry.get("uses_underscore_music") is True
                for entry in records
            ),
            "stories_with_custom_operator_opening": sum(
                entry.get("has_custom_operator_opening") is True
                for entry in records
            ),
        },
    }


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
        if entry.get("rating") is not None or entry.get("player_note"):
            rating = entry.get("rating")
            note = _redact_answer_text(entry.get("player_note"), codes)
            lines.append(
                "  player feedback: "
                f"rating={rating if rating is not None else 'not rated'}; "
                f"note={note or 'none'}"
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
            if entry.get("rating") is not None or entry.get("player_note"):
                rating = entry.get("rating")
                note = _redact_answer_text(
                    entry.get("player_note"),
                    entry.get("codes_used", []),
                )
                lines.append(
                    "    player feedback: "
                    f"rating={rating if rating is not None else 'not rated'}; "
                    f"note={note or 'none'}"
                )
    if not by_theme:
        lines.append("- No active-theme stories are recorded.")

    rollups = history_summary(
        records,
        theme_profiles=theme_profiles,
        now=now,
    )
    lines.append("6. Complete All-Time Coverage")
    voice_coverage = rollups["voice_coverage"]
    lines.append(
        "- Untouched voices: "
        + (", ".join(voice_coverage["untouched_voices"]) or "none")
    )
    lines.append(
        "- Least-used voices: "
        + (", ".join(voice_coverage["least_used_voices"]) or "none used")
    )
    lines.append(
        "- Recent last-five voice sets: "
        + (
            "; ".join(
                f"{item.get('theme_id', 'unknown')}: "
                f"{', '.join(item['voices']) or 'no non-Operator voices'}"
                for item in voice_coverage["recent_last_five"]
            )
            or "none"
        )
    )
    lines.append(
        "- Recent voice/effect pairings: "
        + (
            ", ".join(
                f"{item['voice_id']} + {item['voice_effect']}"
                for item in voice_coverage["recent_voice_effect_pairings"]
            )
            or "none"
        )
    )
    theme_coverage = rollups["theme_coverage"]
    lines.append(
        "- Active themes built / played: "
        + "; ".join(
            f"{item['display_name']} {item['built_count']} / {item['played_count']}"
            for item in theme_coverage["themes"]
        )
    )
    lines.append(
        "- Untouched active themes: "
        + (
            ", ".join(theme_coverage["untouched_active_themes"])
            or "none"
        )
    )
    lines.append(
        "- Built but not yet played themes: "
        + (
            ", ".join(theme_coverage["built_but_not_yet_played"])
            or "none"
        )
    )
    puzzle_coverage = rollups["puzzle_coverage"]
    lines.append(
        "- Puzzle styles: "
        + ", ".join(
            f"{item['style']} ({item['count']})"
            for item in puzzle_coverage["styles"]
        )
    )
    lines.append(
        "- Untouched puzzle families: "
        + (
            ", ".join(str(value) for value in puzzle_coverage["untouched_families"])
            or "none"
        )
    )
    lines.append(
        "- Least-used puzzle families: "
        + (
            ", ".join(
                str(family)
                for family in puzzle_coverage["least_used_families"]
            )
            or "none used"
        )
    )
    lines.append(
        "- Guarded unique four-digit codes: "
        f"{puzzle_coverage['guarded_unique_code_count']}; collisions: "
        f"{puzzle_coverage['guarded_code_collision_count']} (answers withheld)"
    )
    dna_frequency = rollups["story_dna_frequency"]
    for label, key in (
        ("Formats", "story_format"),
        ("Antagonist archetypes", "antagonist_archetypes"),
        ("Antagonist delivery", "antagonist_delivery_modes"),
        ("Opening hooks", "opening_hook"),
        ("Tones", "tone"),
        ("Victory flavours", "victory_flavour"),
        ("Failure flavours", "failure_flavour"),
    ):
        lines.append(
            f"- {label}: "
            + (
                ", ".join(
                    f"{item['value']} ({item['count']})"
                    for item in dna_frequency[key]
                )
                or "none"
            )
        )
    lines.append(
        "- Twist / no-twist stories: "
        f"{dna_frequency['twist_rate']['twist']} / "
        f"{dna_frequency['twist_rate']['none']}"
    )
    scale = rollups["story_scale"]
    lines.append(
        "- Scale / play history: "
        f"{scale['built_count']} stories; {scale['total_plays']} starts; "
        f"{scale['total_completions']} completions; stages "
        + (
            ", ".join(
                f"{item['stage_count']} ({item['count']})"
                for item in scale["by_stage_count"]
            )
            or "none"
        )
    )
    audio_coverage = rollups["audio_coverage"]
    lines.append(
        "- TTS model turns / roles / batched calls: "
        + ", ".join(
            f"{key}={value}"
            for key, value in sorted(audio_coverage["tts_model_mix"].items())
        )
    )
    lines.append(
        "- Voice effects: "
        + (
            ", ".join(
                f"{item['value']} ({item['count']})"
                for item in audio_coverage["voice_effects"]
            )
            or "none"
        )
    )
    lines.append(
        "- Underscore music / custom Operator openings: "
        f"{audio_coverage['stories_with_underscore_music']} / "
        f"{audio_coverage['stories_with_custom_operator_opening']}"
    )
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

        recent_mechanic_stories = {}
        for story_index, entry in enumerate(recent, start=1):
            for mechanic in entry.get("puzzle_mechanic_ids", []):
                if isinstance(mechanic, str) and mechanic.strip():
                    recent_mechanic_stories.setdefault(
                        mechanic.casefold(), set()
                    ).add(story_index)
        stages = (
            draft.get("case", {}).get("stages", [])
            if isinstance(draft.get("case"), dict)
            and isinstance(draft.get("case", {}).get("stages"), list)
            else []
        )
        stage_count = len(stages)
        draft_mechanics = [
            stage.get("puzzle_mechanic_id")
            for stage in stages
            if (
                isinstance(stage, dict)
                and isinstance(stage.get("puzzle_mechanic_id"), str)
                and stage["puzzle_mechanic_id"].strip()
            )
        ]
        mechanic_counts = Counter(
            mechanic.casefold() for mechanic in draft_mechanics
        )
        duplicate_mechanics = list(dict.fromkeys(
            mechanic for mechanic in draft_mechanics
            if mechanic_counts[mechanic.casefold()] > 1
        ))
        repeated_mechanics = list(dict.fromkeys(
            mechanic for mechanic in draft_mechanics
            if mechanic.casefold() in recent_mechanic_stories
        ))
        repeat_count = sum(
            mechanic.casefold() in recent_mechanic_stories
            for mechanic in draft_mechanics
        )
        missing_mechanics = max(0, stage_count - len(draft_mechanics))
        if stage_count == 0:
            missing_mechanics = 1
        if (
            repeated_mechanics
            or duplicate_mechanics
            or missing_mechanics
        ):
            failure_details = []
            if missing_mechanics:
                failure_details.append(
                    "missing puzzle_mechanic_id values "
                    + (
                        "because the story has no stages to check"
                        if stage_count == 0
                        else f"on {missing_mechanics} of {stage_count} stages"
                    )
                )
            if duplicate_mechanics:
                failure_details.append(
                    "within-story duplicate mechanic IDs: "
                    + ", ".join(duplicate_mechanics)
                )
            repeat_details = []
            for mechanic in repeated_mechanics:
                story_titles = ", ".join(
                    str(_redact_answer_text(
                        recent[index - 1].get(
                            "title",
                            "Untitled adventure",
                        ),
                        recent[index - 1].get("codes_used", []),
                    ))
                    for index in sorted(
                        recent_mechanic_stories[mechanic.casefold()]
                    )
                )
                repeat_details.append(
                    f"{mechanic} (recent stories: {story_titles})"
                )
            if repeat_details:
                failure_details.append(
                    "mechanic overlap detected: "
                    + "; ".join(repeat_details)
                    + f"; {repeat_count} repeated occurrence(s) in the "
                    "recent cool-down window"
                )
            advisories.append(
                "Puzzle mechanics: FAIL — " + "; ".join(failure_details) + "."
            )
        else:
            advisories.append(
                "Puzzle mechanics: PASS — 0 repeats in the recent "
                f"cool-down window ({len(draft_mechanics)} mechanic IDs checked)."
            )

        draft_family_values = []
        for stage in stages:
            if not isinstance(stage, dict):
                continue
            family = _stage_family(stage)
            if family is not None:
                draft_family_values.append(family)
        draft_family_counts = Counter(draft_family_values)
        draft_families = set(draft_family_values)
        recent_families = [
            set(entry.get("puzzle_families", []))
            for entry in recent
        ]

        def family_overlap_score(families):
            overlaps = [
                len(families & prior_families)
                for prior_families in recent_families
            ]
            max_overlap = max(overlaps, default=0)
            return (
                max_overlap,
                sum(overlap >= 3 for overlap in overlaps),
                sum(overlap == max_overlap for overlap in overlaps),
            )

        repeated_families = sorted(
            family
            for family, count in draft_family_counts.items()
            if count > 1
        )
        missing_families = max(0, stage_count - len(draft_families))
        if stage_count == 0:
            advisories.append(
                "Puzzle-family overlap: FAIL — no stages to check."
            )
        elif stage_count <= 11 and missing_families:
            family_issues = []
            if missing_families:
                family_issues.append(
                    f"{missing_families} missing or repeated family assignment(s)"
                )
            if repeated_families:
                family_issues.append(
                    "repeated within-story families: "
                    + ", ".join(
                        f"{family} {PUZZLE_FAMILY_NAMES[family]}"
                        for family in repeated_families
                    )
                )
            advisories.append(
                "Puzzle-family overlap: FAIL — "
                + "; ".join(family_issues)
                + "; fix within-story family coverage before comparing "
                "recent-story overlap."
            )
        elif stage_count <= 11:
            current_family_score = family_overlap_score(draft_families)
            if current_family_score[0] >= 3:
                best_family_score = min(
                    (
                        family_overlap_score(set(families))
                        for families in combinations(range(1, 12), stage_count)
                    ),
                    default=(0, 0, 0),
                )
                if current_family_score > best_family_score:
                    overlapping_stories = []
                    for story_index, prior_families in enumerate(
                        recent_families, start=1
                    ):
                        shared_families = sorted(
                            draft_families & prior_families
                        )
                        if len(shared_families) < 3:
                            continue
                        family_labels = ", ".join(
                            f"{family} {PUZZLE_FAMILY_NAMES[family]}"
                            for family in shared_families
                        )
                        entry = recent[story_index - 1]
                        story_title = _redact_answer_text(
                            entry.get("title", "Untitled adventure"),
                            entry.get("codes_used", []),
                        )
                        overlapping_stories.append(
                            f"{story_title} ({family_labels})"
                        )
                    advisories.append(
                        "Puzzle-family overlap warning: this "
                        f"{stage_count}-stage story has a maximum overlap of "
                        f"{current_family_score[0]}; "
                        f"{current_family_score[1]} recent stories share at "
                        "least 3 families, with "
                        f"{current_family_score[2]} at that exact maximum. "
                        "A distinct-family combination can improve this to "
                        f"at most {best_family_score[0]}; "
                        f"{best_family_score[1]} recent stories share at "
                        "least 3 families, with "
                        f"{best_family_score[2]} at that exact maximum. "
                        "Current overlap: "
                        + (
                            "; ".join(overlapping_stories)
                            if overlapping_stories
                            else "none"
                        )
                        + "."
                    )
                else:
                    advisories.append(
                        "Puzzle-family overlap: PASS — this "
                        f"{stage_count}-stage story is already at the best "
                        "achievable overlap with the recent cooldown window "
                        f"(maximum {best_family_score[0]}; "
                        f"{best_family_score[1]} recent stories share at "
                        "least 3 families; "
                        f"{best_family_score[2]} share the exact maximum)."
                    )
            else:
                advisories.append(
                    "Puzzle-family overlap: PASS — this "
                    f"{stage_count}-stage story has a maximum overlap of "
                    f"{current_family_score[0]}, below the 3-family warning "
                    "floor."
                )
        else:
            advisories.append(
                "Puzzle-family overlap: no distinct-family comparison is "
                f"available for a {stage_count}-stage story because only "
                "11 families exist."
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
        values.extend(
            asset.get(key)
            for key in (
                "category",
                "display_name",
                "title",
            )
        )
        values.append(asset.get("tags"))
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
