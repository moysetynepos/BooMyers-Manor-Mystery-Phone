"""Reproducible, provider-free technical fixture for Assignment 24."""

import hashlib
import json
import math
import os
from pathlib import Path
import struct
import wave
import zipfile

if __package__:
    from . import engine
    from .prepared_adventures import (
        PACKAGE_SCHEMA_VERSION,
        required_playback_events,
    )
else:
    import engine
    from prepared_adventures import (
        PACKAGE_SCHEMA_VERSION,
        required_playback_events,
    )


FIXTURE_ID = "a24-lantern-room-rehearsal"
FIXTURE_THEME_ID = "village_that_vanished"
FIXTURE_TITLE = "The Lantern Keeper's Note"
FIXTURE_CONTENT_SHA256 = (
    "c934dd4213d74336b5436ea75b174b504e9bb1f3a9d0f58916e483b2c67219e4"
)


def _tone(event_id, sample_rate=8000):
    seed = int.from_bytes(hashlib.sha256(event_id.encode("ascii")).digest()[:2], "big")
    frequency = 320 + seed % 700
    frames = int(sample_rate * 0.22)
    samples = (
        int(1800 * math.sin(2 * math.pi * frequency * index / sample_rate))
        for index in range(frames)
    )
    return struct.pack(f"<{frames}h", *samples)


def _wav(event_id, sample_rate=8000, corrupt=False):
    if corrupt:
        return b"not a wav recording"
    from io import BytesIO

    stream = BytesIO()
    with wave.open(stream, "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(sample_rate)
        audio_file.writeframes(_tone(event_id, sample_rate))
    return stream.getvalue()


def operator_soundcheck_wav(sample_rate=8000):
    """Create generic local switchboard test audio without reading an adventure."""
    if type(sample_rate) is not int or sample_rate not in {8000, 16000, 24000}:
        raise ValueError("Soundcheck audio must use a supported sample rate.")
    return _wav("operator_soundcheck", sample_rate)


def _fixture_case(*, reserved_answer=False):
    answers = ("2101", "7319") if reserved_answer else ("2846", "7319")
    style = engine.PUZZLE_STYLES[0]
    return {
        "case_title": FIXTURE_TITLE,
        "case_summary": "A quiet village exchange receives two messages after its lantern is lit.",
        "operator_intro": "The local exchange has received a message from a village keeper.",
        "victory_operator": "The village keeper has the information needed to set the lantern right.",
        "victory_caller": "The two messages have been understood, and the lantern can remain lit.",
        "bad_ending_villain": "The unanswered signal fades before the village keeper can act.",
        "failure_endings": [
            "The signal fades, but the village keeper finds another safe route.",
            "The lantern remains dim until morning, when the keeper checks the notes.",
            "The keeper asks the exchange to preserve the messages for another attempt.",
        ],
        "supporting_characters": ["Mara Vale"],
        "narrative_scenes": [
            {
                "id": "between_messages",
                "position": "after_puzzle:1",
                "dialogue_turns": [
                    {
                        "speaker": "Mara Vale",
                        "text": "The wind has dropped. I can hear the lantern chain settle against the post.",
                    }
                ],
            }
        ],
        "stages": [
            {
                "stage": 1,
                "answer": answers[0],
                "caller_speech": (
                    "Mara found marks on four sides of the lantern post. West bears "
                    "six, north bears two, east bears eight, and south bears four. "
                    "The keeper's note says to read clockwise from north."
                ),
                "solvability_proof": (
                    "Clockwise from north gives north two, east eight, south four, "
                    f"and west six; the four-digit mark is {answers[0]}."
                ),
                "puzzle_style": style,
                "hints": [
                    "The note describes two entries grouped in the order written.",
                    "Keep each entry's digits together; do not calculate with them.",
                    "Read the first two-digit entry before the second two-digit entry.",
                ],
                "wrong_reactions": [
                    "The first bell gives a soft answer.",
                    "A second bell answers from farther down the lane.",
                    "The lantern chain moves in the wind.",
                    "The last safe minute is passing.",
                ],
                "recap": "The first message lists four digits beside the lantern.",
                "success_transition": [
                    {
                        "speaker": "Mara Vale",
                        "text": "The lantern is steady now. A second folded message is tied beneath its handle.",
                    }
                ],
            },
            {
                "stage": 2,
                "answer": answers[1],
                "caller_speech": (
                    "The second note gives four bearings in a different order: "
                    "west nine, north seven, south one, and east three. The instruction "
                    "is to read from north, clockwise."
                ),
                "solvability_proof": (
                    "North, east, south, and west give seven, three, one, and nine, "
                    f"so the four-digit answer is {answers[1]}."
                ),
                "puzzle_style": style,
                "hints": [
                    "No arithmetic is needed for the second message.",
                    "Use every digit once and keep the order in the note.",
                    "The first listed digit is the first digit of the answer.",
                ],
                "wrong_reactions": [
                    "The keeper waits at the foot of the lane.",
                    "The signal crackles once.",
                    "A breeze catches the folded note.",
                    "The lantern begins to dim.",
                ],
                "recap": "The second message asks for its four digits in written order.",
                "success_transition": [],
            },
        ],
    }


def build_fixture_package(
    destination,
    *,
    adventure_id=FIXTURE_ID,
    revision=1,
    event_kind="ordinary",
    missing_event=None,
    corrupt_event=None,
    wrong_format_event=None,
    reserved_answer=False,
    missing_review=False,
    written_only=False,
):
    """Create a deterministic package; fixture recordings are synthetic tones."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    case = _fixture_case(reserved_answer=reserved_answer)
    adventure = {
        "adventure_id": adventure_id,
        "revision": revision,
        "event_kind": event_kind,
        "metadata": {
            "title": FIXTURE_TITLE,
            "description": "Two messages arrive after a village lantern is lit.",
            "theme_id": FIXTURE_THEME_ID,
            "difficulty": 1,
            "length_category": "short",
            "estimated_duration_minutes": 20,
        },
        "characters": [
            {
                "id": "switchboard_operator",
                "name": "The Operator",
                "role": "operator",
                "performance_direction": "Clear, composed, and concise.",
                "voice_id": "Kore",
            },
            {
                "id": "mara_vale",
                "name": "Mara Vale",
                "role": "character",
                "performance_direction": "A practical village lantern keeper.",
                "voice_id": "fixture_voice",
            },
        ],
        "case": case,
        "playback_events": {},
        "reviews": {
            "editorial": {
                "status": "approved",
                "reviewer_id": "fixture-structure-editor",
                "reviewed_at": "2026-01-01T00:00:00Z",
                "scope": "Technical fixture structure only; not creative approval.",
            },
            "puzzle": {
                "status": "approved",
                "reviewer_id": "fixture-structure-puzzle-check",
                "reviewed_at": "2026-01-01T00:00:00Z",
                "scope": "Technical fixture structure only; not creative approval.",
            },
        },
        "shared_assets": [],
    }
    if written_only:
        adventure["written_only"] = True
        adventure["reviews"] = {}
    elif missing_review:
        adventure["reviews"] = {}
    files = {"adventure.json": json.dumps(
        adventure, ensure_ascii=False, sort_keys=True, indent=2
    ).encode("utf-8")}
    if not written_only:
        for event_id in required_playback_events(case):
            if event_id == missing_event:
                continue
            filename = "audio/" + event_id.replace(":", "-") + ".wav"
            sample_rate = 16000 if event_id == wrong_format_event else 8000
            files[filename] = _wav(
                event_id,
                sample_rate=sample_rate,
                corrupt=event_id == corrupt_event,
            )
            references = []
            if event_id == "correct:1":
                references = ["case.narrative_scenes.between_messages"]
            adventure["playback_events"][event_id] = {
                "file": filename,
                "content_refs": references,
            }
        files["adventure.json"] = json.dumps(
            adventure, ensure_ascii=False, sort_keys=True, indent=2
        ).encode("utf-8")
    manifest = {
        "package_schema_version": PACKAGE_SCHEMA_VERSION,
        "files": {
            name: hashlib.sha256(content).hexdigest()
            for name, content in sorted(files.items())
        },
    }
    files["manifest.json"] = json.dumps(
        manifest, sort_keys=True, indent=2
    ).encode("utf-8")
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o100600 << 16
            archive.writestr(info, content)
    return destination


__all__ = [
    "FIXTURE_ID",
    "FIXTURE_THEME_ID",
    "build_fixture_package",
]
