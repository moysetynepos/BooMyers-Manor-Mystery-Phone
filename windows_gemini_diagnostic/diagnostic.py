"""A standalone, standard-library-only Gemini diagnostic for BooMyers Manor."""

import argparse
import base64
import getpass
import io
import json
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
from datetime import datetime
from pathlib import Path


STORY_MODEL = "gemini-3.8-flash"
FLASH_LITE_STORY_MODEL = "gemini-3.1-flash-lite"
FLASH_LITE_35_STORY_MODEL = "gemini-3.5-flash-lite"
TTS_MODEL = "gemini-3.8-flash-tts"
MYSTERY_THINKING_LEVEL = "high"
DEFAULT_MYSTERY_TIMEOUT_SECONDS = 600
MIN_TTS_INTERVAL_SECONDS = 22
TELEPHONE_AUDIO_FILTER = (
    "highpass=f=280,lowpass=f=3350,"
    "acompressor=threshold=-18dB:ratio=2.5:attack=10:release=120,"
    "volume=1.15"
)
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
STOP_CATEGORIES = {
    "authentication",
    "billing",
    "quota_exhausted",
    "rate_limit",
    "model_unavailable",
}
OUTPUT_DIRECTORY = Path(__file__).parent / "diagnostic_output"
PUZZLE_STYLES = (
    "witness_contradiction",
    "alibi_timeline",
    "telephone_message",
    "coded_telegram",
    "sound_or_earlier_detail",
    "cross_stage_deduction",
    "logical_elimination",
    "number_conversion",
    "investigative_discovery",
)
RESERVED_CODES = {
    "0000", "0001", "0101", "0202", "0303", "0404", "0505",
    "0666", "1895", "1939", "1940", "1999", "6369", "9999",
}

OPERATOR = {
    "name": "The Operator",
    "voice": "Kore",
    "style": (
        "A female British G.P.O.-style telephone switchboard operator in a 1940s "
        "radio drama. Professional, authoritative and brisk, with crisp British "
        "diction, dry humour and occasional impatience. Usually composed during "
        "supernatural events, but let a subtle unease emerge around unexplained "
        "exchange activity. Never imitate a specific actor or recording."
    ),
}
BRACKENREID = {
    "name": "Inspector Brackenreid",
    "voice": "Algenib",
    "style": (
        "Low, gravelly Scottish-Canadian English, clipped deliberate pacing, "
        "commanding authority and dry impatience. Original characterization only."
    ),
}
OGDEN = {
    "name": "Dr. Ogden",
    "voice": "Leda",
    "style": (
        "Educated Canadian English, clear feminine mid-range pitch, composed "
        "measured pace and precise, reassuring delivery. Original characterization only."
    ),
}

TESTS = (
    {
        "id": "operator",
        "label": "The Operator voice sample",
        "model": TTS_MODEL,
        "kind": "single",
        "profile": OPERATOR,
        "text": (
            "Good evening. BooMyers Manor Exchange. Your connection is ready. "
            "Kindly refrain from disturbing the apparatus. It has been behaving "
            "rather unusually."
        ),
    },
    {
        "id": "brackenreid",
        "label": "Contrasting male character sample",
        "model": TTS_MODEL,
        "kind": "single",
        "profile": BRACKENREID,
        "text": "Right, then. Keep the line clear and tell me precisely what you heard.",
    },
    {
        "id": "ogden",
        "label": "Second contrasting character sample",
        "model": TTS_MODEL,
        "kind": "single",
        "profile": OGDEN,
        "text": "There is no need to rush. Let us examine the evidence carefully.",
    },
    {
        "id": "two_speaker",
        "label": "Two-speaker dialogue test",
        "model": TTS_MODEL,
        "kind": "multi",
        "turns": (
            (OPERATOR, "Inspector, your connection is ready."),
            (BRACKENREID, "Good. Put me through at once."),
        ),
    },
)


class DiagnosticError(Exception):
    """An API or response failure with a safe, reportable category."""

    def __init__(self, category):
        self.category = category
        super().__init__("Gemini diagnostic failed: " + category)


class MysteryStructureError(ValueError):
    """A fixed, sanitized reason a generated case failed structural validation."""

    def __init__(self, category):
        self.category = category
        super().__init__(category)


def classify_error(status=None, response_body=b""):
    """Map API failures to fixed, non-sensitive categories."""
    if isinstance(response_body, bytes):
        text = response_body[:65536].decode("utf-8", errors="ignore").casefold()
    else:
        text = str(response_body)[:65536].casefold()

    if any(term in text for term in ("quota", "resource_exhausted")):
        return "quota_exhausted"
    if status == 429 or "rate limit" in text:
        return "rate_limit"
    if status == 402 or any(term in text for term in ("billing", "payment required", "billing account")):
        return "billing"
    if any(term in text for term in (
        "model not found",
        "model is not found",
        "model not available",
        "model is not available",
        "model unavailable",
        "not supported for",
    )):
        return "model_unavailable"
    if status == 401 or status == 403 or any(
        term in text for term in (
            "api key not valid",
            "unauthenticated",
            "permission denied",
            "invalid api key",
        )
    ):
        return "authentication"
    if status == 404:
        return "model_unavailable"
    if status is not None:
        return "http_error"
    return "other"


def _network_error_category(error):
    """Return a fixed category without including exception or request details."""
    if isinstance(error, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(error, urllib.error.URLError):
        reason = error.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return "timeout"
        return "connection_failure"
    if isinstance(error, (ConnectionError, OSError)):
        return "connection_failure"
    return "other"


def safe_to_continue(category):
    """Known quota, credential, billing, and model errors stop further requests."""
    return category not in STOP_CATEGORIES


class GeminiClient:
    """Makes sequential Gemini requests without putting credentials in URLs."""

    def __init__(self, api_key, opener=None, clock=None, sleeper=None):
        self._api_key = api_key
        self._opener = opener or urllib.request.urlopen
        self._clock = clock or time.monotonic
        self._sleep = sleeper or time.sleep
        self.request_count = 0
        self._last_tts_request = None
        self.last_request_duration = None
        self.last_response_status = None

    def _pace_tts(self):
        if self._last_tts_request is not None:
            elapsed = self._clock() - self._last_tts_request
            remaining = MIN_TTS_INTERVAL_SECONDS - elapsed
            if remaining > 0:
                self._sleep(remaining)

    def generate(self, model, payload, is_tts=False, timeout=60):
        if is_tts:
            self._pace_tts()
            self._last_tts_request = self._clock()

        self.last_response_status = None
        request = urllib.request.Request(
            API_URL.format(model=model),
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
            method="POST",
        )
        self.request_count += 1
        started = self._clock()
        try:
            with self._opener(request, timeout=timeout) as response:
                self.last_response_status = getattr(response, "status", None)
                if self.last_response_status is None:
                    getcode = getattr(response, "getcode", None)
                    if callable(getcode):
                        self.last_response_status = getcode()
                raw_response = response.read()
            return json.loads(raw_response.decode("utf-8"))
        except urllib.error.HTTPError as error:
            self.last_response_status = error.code
            try:
                body = error.read(65536)
            except Exception:
                body = b""
            raise DiagnosticError(classify_error(error.code, body)) from None
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, OSError) as error:
            raise DiagnosticError(_network_error_category(error)) from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise DiagnosticError("invalid_response") from None
        except DiagnosticError:
            raise
        except Exception:
            raise DiagnosticError("other") from None
        finally:
            self.last_request_duration = max(0.0, self._clock() - started)


def _response_parts(response):
    try:
        parts = response["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        raise DiagnosticError("invalid_response") from None
    if not isinstance(parts, list):
        raise DiagnosticError("invalid_response")
    return parts


def _extract_text(response):
    for part in _response_parts(response):
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            return part["text"].strip()
    raise DiagnosticError("invalid_response")


def _extract_pcm(response):
    for part in _response_parts(response):
        if not isinstance(part, dict):
            continue
        inline = part.get("inlineData") or part.get("inline_data")
        if not isinstance(inline, dict) or not inline.get("data"):
            continue
        try:
            audio_data = base64.b64decode(inline["data"], validate=True)
            if audio_data[:4] == b"RIFF":
                with wave.open(io.BytesIO(audio_data), "rb") as audio_file:
                    if (
                        audio_file.getnchannels() != 1
                        or audio_file.getsampwidth() != 2
                        or audio_file.getframerate() != 24000
                        or audio_file.getnframes() == 0
                    ):
                        raise DiagnosticError("invalid_response")
                    audio_data = audio_file.readframes(audio_file.getnframes())
            if not audio_data or len(audio_data) % 2:
                raise DiagnosticError("invalid_response")
            return audio_data
        except DiagnosticError:
            raise
        except Exception:
            raise DiagnosticError("invalid_response") from None
    raise DiagnosticError("invalid_response")


def _single_tts_payload(text, profile):
    return {
        "contents": [{"role": "user", "parts": [{
            "text": text,
            "speechMetadata": {"style": profile["style"]},
        }]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": profile["voice"]}
                }
            },
        },
    }


def _speaker_configs(turns):
    speakers = []
    seen = set()
    for profile, _ in turns:
        if profile["name"] not in seen:
            speakers.append(profile)
            seen.add(profile["name"])
    if len(speakers) != 2:
        raise ValueError("The multi-speaker test requires exactly two profiles.")
    return speakers


def multi_tts_payload(turns):
    speakers = _speaker_configs(turns)
    aliases = {profile["name"]: f"Speaker{index}" for index, profile in enumerate(speakers, 1)}
    return {
        "contents": [{"role": "user", "parts": [
            {
                "text": text,
                "speechMetadata": {
                    "speaker": aliases[profile["name"]],
                    "style": profile["style"],
                },
            }
            for profile, text in turns
        ]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "multiSpeakerVoiceConfig": {
                    "speakerVoiceConfigs": [
                        {
                            "speaker": aliases[profile["name"]],
                            "voiceConfig": {
                                "prebuiltVoiceConfig": {"voiceName": profile["voice"]}
                            },
                        }
                        for profile in speakers
                    ]
                }
            },
        },
    }


def write_wav(path, pcm_data, sample_rate):
    with wave.open(str(path), "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(sample_rate)
        audio_file.writeframes(pcm_data)


def wav_format(path):
    try:
        with wave.open(str(path), "rb") as audio_file:
            return {
                "sample_rate_hz": audio_file.getframerate(),
                "channels": audio_file.getnchannels(),
                "sample_width_bits": audio_file.getsampwidth() * 8,
                "frames": audio_file.getnframes(),
            }
    except (OSError, wave.Error):
        return None


def validate_wav(path, sample_rate):
    audio_format = wav_format(path)
    return bool(
        audio_format
        and audio_format["sample_rate_hz"] == sample_rate
        and audio_format["channels"] == 1
        and audio_format["sample_width_bits"] == 16
        and audio_format["frames"] > 0
    )


def convert_to_telephone_wav(pcm_24k, output_path):
    """Use the engine's FFmpeg chain when present, otherwise its standard-library fallback."""
    if not pcm_24k or len(pcm_24k) % 2:
        raise ValueError("Source PCM must contain complete 16-bit samples.")

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        try:
            with tempfile.TemporaryDirectory() as directory:
                input_path = Path(directory) / "input.wav"
                converted_path = Path(directory) / "telephone.wav"
                write_wav(input_path, pcm_24k, 24000)
                subprocess.run(
                    [
                        ffmpeg_bin, "-y", "-i", str(input_path),
                        "-af", TELEPHONE_AUDIO_FILTER, "-ar", "8000", "-ac", "1",
                        "-c:a", "pcm_s16le", str(converted_path),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if validate_wav(converted_path, 8000):
                    shutil.copyfile(converted_path, output_path)
                    return
        except (OSError, subprocess.SubprocessError):
            pass

    samples = [sample[0] for sample in struct.iter_unpack("<h", pcm_24k)]
    downsampled = [
        max(-32768, min(32767, sum(samples[index:index + 3]) // 3))
        for index in range(0, len(samples) - 2, 3)
    ]
    if not downsampled:
        raise ValueError("Source audio is too short to convert.")
    write_wav(output_path, struct.pack(f"<{len(downsampled)}h", *downsampled), 8000)
    if not validate_wav(output_path, 8000):
        raise ValueError("Telephone WAV format validation failed.")


def _audio_duration(path):
    audio_format = wav_format(path)
    if not audio_format or not audio_format["sample_rate_hz"]:
        return None
    return round(audio_format["frames"] / audio_format["sample_rate_hz"], 2)


def _format_label(audio_format):
    if not audio_format:
        return None
    return (
        f"{audio_format['sample_rate_hz']} Hz, {audio_format['channels']} channel, "
        f"{audio_format['sample_width_bits']}-bit PCM WAV"
    )


def _story_payload():
    return {
        "contents": [{
            "role": "user",
            "parts": [{
                "text": (
                    "For a completely fictional manor mystery, return one small JSON "
                    'object with keys "title" and "opening". Use a fictional title and '
                    "one sentence of atmospheric opening text. Do not use real people "
                    "or locations."
                )
            }],
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingLevel": "low"},
        },
    }


def _full_mystery_prompt(theme="BooMyers Manor Mystery", difficulty=3):
    difficulty_guidance = {
        1: (
            "Approachable, particularly for a welcoming introduction: use one clear "
            "deduction step, but still require players to interpret evidence."
        ),
        2: "Use a fair, light two-step deduction from clearly spoken evidence.",
        3: "Use several clues or a contradiction that rewards note-taking.",
        4: "Use layered evidence or conflicting testimony, with every conflict fairly resolvable.",
        5: (
            "Use demanding multi-step or cross-stage deduction, with misleading but fair "
            "evidence and no obscure trivia or deliberately confusing wording."
        ),
    }[difficulty]
    return f"""
Create one complete, original interactive radio drama for a fictional
telephone mystery game. The requested theme is {json.dumps(theme)}. Respect
that theme's identity and genre; do not assume every story is a murder
investigation or force a manor setting onto it. This approach must work for
Save Santa and other Christmas adventures, Murdoch Mysteries, Sherlock Holmes,
Agatha Christie, pirates and Ghost Ship Pirates, Stephen King horror, Gothic
haunted mansions, wartime coastal wireless, haunted hotels, Hammer Horror,
Royston Vasey-style village comedy, and future themes such as a haunted seaside
pier, vanishing village, supernatural midnight crossing, fog survival mystery,
Silent Hill-inspired fog mystery, or Resident Evil-inspired survival horror.
Preserve a named existing theme's identity,
tone, established character variety, and antagonist choices; use its
established fictional cast when that theme calls for it, and do not replace
them with a generic murder plot. For unspecified future themes, invent an
original cast and details. Never refer to a real household, address, neighbour,
private profile, or sensitive personal information.

First plan the whole five-stage adventure, then present it as JSON. Plan its
central mystery or threat, what the players initially know, important
characters and their motivations, an opposing force where appropriate, how
evidence accumulates, how the situation escalates, and a fitting confrontation,
resolution, or failure. Keep names, locations, chronology, evidence, and
motivations consistent. Each solved stage must change what the players know or
can do; give every stage a distinct, concrete narrative consequence. Make
earlier evidence matter where natural, build understanding and tension, and
vary the incident, cast, locations, motives, discoveries, reversals, puzzle
reasoning, and outcomes. Do not require a betrayal, false suspect, interruption,
supernatural revelation, or any other fixed beat. Do not reveal an unknown
opposing force at the beginning unless this particular story benefits from
that choice. Do not impose a murder-investigation structure on a theme that
calls for rescue, navigation, survival, or another kind of adventure.

The recurring switchboard voice is a woman known only as The Operator: a
professional, brisk, authoritative 1940s British G.P.O.-style operator, dryly
funny, occasionally impatient, and increasingly suspicious of strange exchange
activity. Keep her identity undisclosed. She reacts naturally to what she has
heard; she is not a puzzle instructor and must not explain the solving method
in ordinary scene dialogue. Her reaction may be a dry aside or brisk
observation (for example, wondering what a caller means or suggesting the
players make sense of the rambling themselves); treat examples as tone, not
reusable lines. She may make an occasional natural observation,
especially at this difficulty, but never give away a solution before a hint is
requested. Keep her concise and let the other characters speak and develop the
story. Never imitate a real performer. Give supporting characters distinct,
consistent voices and motivations.

The selected difficulty is {difficulty} of 5. {difficulty_guidance} Difficulty
changes reasoning complexity, not story richness. Every puzzle must still be
fair, uniquely solvable from spoken clues, use a four-digit answer, and require
genuine deduction. Do not use obscure trivia, confusing wording, or missing
information. Do not rely on visual information or unstated conventions other
than standard telephone dial letters. Supported puzzle labels are
{', '.join(PUZZLE_STYLES)}; use any label that fits, repeat styles when useful,
and do not target a fixed style sequence or distribution.

Every stage's investigation dialogue must contain 75 to 115 spoken words in
one to six speaker-tagged turns, with The Operator in at least three stages.
Every listed supporting character must speak at least once. After every
correct answer, play that stage's "success_transition" scene before starting
the next investigation; after stage five it plays before the victory ending.
Let the story choose whether the scene continues a conversation, connects a
caller, interrupts, reveals a discovery, warns of danger, loses a connection,
or takes a quieter turn. Do not assign a fixed transition type, duration, or
sequence. Transitions are prerecorded-ready dialogue, not instructions to
generate audio live during playback. Use speaker-tagged turns, and keep every
speaker consistent with the declared cast.

Give each stage a recap, three progressively more useful hints, at least four
distinct escalating wrong-answer reactions, a concrete narrative consequence,
and an internal derivation. Hint 1 draws attention to a relevant detail;
Hint 2 suggests a useful connection or line of reasoning; Hint 3 clearly
explains the general method while leaving the four-digit answer to the players.
Do not put the answer in a hint. Hints never change an ending or impose a
performance penalty. If a future profile supplies more hints, continue the
same progression from gentle observation toward useful reasoning without
giving away the answer.

The internal proof must show the exact answer and why spoken clues rule out
reasonable alternatives. Include the exact four answer digits together in
the proof so it remains compatible with existing production validation. All
clues needed to solve each answer must appear in that stage's spoken
investigation dialogue; neither the transition, recap, proof, nor hints may
introduce missing evidence. The victory ending must resolve the adventure;
failure endings must show distinct, theme-appropriate consequences.

Do not use a four-digit answer in this reserved set:
{sorted(RESERVED_CODES)}. Also do not use any answer ending in 01, 02, 03,
04, or 05. Answers must be distinct.

Return ONLY valid JSON with this shape. Do not use markdown or add text outside
the JSON:
{{
  "theme": {json.dumps(theme)},
  "difficulty": {difficulty},
  "case_title": "Short evocative non-spoiler title",
  "case_summary": "One or two non-spoiler sentences describing the setting and threat",
  "supporting_characters": ["One to six named witnesses, suspects, or allies"],
  "story_arc": {{
    "central_mystery": "The central question, danger, or objective",
    "initial_knowledge": "What the players know at the start",
    "stakes": "What is at risk",
    "escalation": "How the situation develops across the adventure",
    "resolution": "The intended confrontation or resolution",
    "character_motivations": [
      {{"character": "A listed supporting character", "motivation": "Their motivation"}}
    ]
  }},
  "antagonist": {{
    "name": "The opposing force's name or identifying description",
    "motivation": "Its motive, purpose, or driving cause",
    "consequences": "What happens if it succeeds"
  }},
  "operator_intro": "Brief warm, brisk opening from The Operator, under 45 words",
  "stages": [
    {{
      "stage": 1,
      "puzzle_style": "one value from: {', '.join(PUZZLE_STYLES)}",
      "answer": "4-digit string",
      "solvability_proof": "Internal derivation containing the exact four answer digits together",
      "dialogue_turns": [
        {{"speaker": "The Operator", "text": "Natural spoken dialogue"}}
      ],
      "narrative_consequence": "What solving this stage changes or reveals",
      "success_transition": [
        {{"speaker": "A declared character", "text": "The post-solution radio-drama scene"}}
      ],
      "recap": "Short operator summary of the stage and clue",
      "hints": ["Relevant detail", "Useful connection", "General method, not the answer"],
      "wrong_reactions": ["At least four distinct escalating reactions"]
    }}
  ],
  "victory_operator": "Brief warm congratulation",
  "victory_caller": "Story-specific triumphant finale resolving the mystery",
  "bad_ending_villain": "Story-specific failure finale for the antagonist",
  "failure_endings": [
    "At least three distinct theme- and plot-appropriate failure finales"
  ]
}}
Return exactly five stages numbered 1 to 5. All clues needed for each answer
must appear in its spoken investigation dialogue. The internal story plan and
narrative consequences describe the whole arc; success_transition is the
speaker-tagged scene played after that stage's correct answer and before the
next stage (or the final victory). No transition field is required to have a
fixed type, length, or order beyond that placement. Return the requested theme
and difficulty exactly. Do not let the proof, hints, recap, or transition
contain a clue absent from the investigation dialogue.
"""


def _mystery_payload(theme="BooMyers Manor Mystery", difficulty=3):
    return {
        "contents": [{
            "role": "user",
            "parts": [{"text": _full_mystery_prompt(theme, difficulty)}],
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingLevel": MYSTERY_THINKING_LEVEL},
        },
    }


def _required_string(value):
    return isinstance(value, str) and bool(value.strip())


def _proof_contains_answer_digits(proof, answer):
    """Accept the exact answer or its digits separated in the same order."""
    if answer in proof:
        return True
    separator = r"(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s+)"
    pattern = r"(?<!\d)" + separator.join(re.escape(digit) for digit in answer) + r"(?!\d)"
    return re.search(pattern, proof, flags=re.IGNORECASE) is not None


def _validate_dialogue_turns(turns, category, known_speakers):
    if not isinstance(turns, list) or not turns:
        raise MysteryStructureError(category)
    speakers = set()
    for turn in turns:
        if (
            not isinstance(turn, dict)
            or set(turn) != {"speaker", "text"}
            or not _required_string(turn.get("speaker"))
            or len(turn["speaker"]) > 80
            or not _required_string(turn.get("text"))
            or len(turn["text"]) > 800
            or any(
                ord(character) < 32 and character not in "\t\n\r"
                for character in turn["speaker"] + turn["text"]
            )
        ):
            raise MysteryStructureError(category)
        speaker = turn["speaker"].casefold()
        if speaker not in known_speakers and speaker != "the operator":
            raise MysteryStructureError("unknown_dialogue_speaker")
        speakers.add(speaker)
    return speakers


def validate_full_mystery(case_data, expected_theme=None, expected_difficulty=None):
    """Mirror production case checks and enforce the diagnostic's five-stage brief."""
    if not isinstance(case_data, dict):
        raise MysteryStructureError("response_not_object")

    theme = case_data.get("theme")
    difficulty = case_data.get("difficulty")
    if (
        not _required_string(theme)
        or len(theme.strip()) > 100
        or (expected_theme is not None and theme != expected_theme)
    ):
        raise MysteryStructureError("invalid_theme")
    if (
        type(difficulty) is not int
        or not 1 <= difficulty <= 5
        or (expected_difficulty is not None and difficulty != expected_difficulty)
    ):
        raise MysteryStructureError("invalid_difficulty")

    required_fields = (
        "case_title", "case_summary", "operator_intro", "victory_operator",
        "victory_caller", "bad_ending_villain",
    )
    if any(not _required_string(case_data.get(field)) for field in required_fields):
        raise MysteryStructureError("missing_case_field")

    antagonist = case_data.get("antagonist")
    if not isinstance(antagonist, dict) or any(
        not _required_string(antagonist.get(field))
        for field in ("name", "motivation", "consequences")
    ):
        raise MysteryStructureError("invalid_antagonist")

    characters = case_data.get("supporting_characters")
    if not isinstance(characters, list) or not 1 <= len(characters) <= 6 or not all(
        _required_string(character) for character in characters
    ):
        raise MysteryStructureError("invalid_supporting_characters")
    normalized_characters = [character.casefold() for character in characters]
    if len(set(normalized_characters)) != len(normalized_characters):
        raise MysteryStructureError("invalid_supporting_characters")

    story_arc = case_data.get("story_arc")
    if not isinstance(story_arc, dict) or any(
        not _required_string(story_arc.get(field))
        for field in (
            "central_mystery", "initial_knowledge", "stakes", "escalation",
            "resolution",
        )
    ):
        raise MysteryStructureError("invalid_story_arc")
    motivations = story_arc.get("character_motivations")
    if (
        not isinstance(motivations, list)
        or len(motivations) != len(characters)
        or any(
            not isinstance(item, dict)
            or set(item) != {"character", "motivation"}
            or not _required_string(item.get("character"))
            or not _required_string(item.get("motivation"))
            for item in motivations
        )
        or {item["character"].casefold() for item in motivations} != set(normalized_characters)
    ):
        raise MysteryStructureError("invalid_character_motivations")

    endings = case_data.get("failure_endings")
    if (
        not isinstance(endings, list)
        or len(endings) < 3
        or not all(_required_string(ending) for ending in endings)
        or len(set(endings)) < 3
    ):
        raise MysteryStructureError("invalid_failure_endings")

    stages = case_data.get("stages")
    if not isinstance(stages, list) or len(stages) != 5:
        raise MysteryStructureError("stage_count")

    answers = set()
    operator_stages = 0
    supporting_speakers = set()
    consequences = set()
    known_speakers = set(normalized_characters)
    known_speakers.add(antagonist["name"].casefold())
    for index, stage in enumerate(stages, start=1):
        if not isinstance(stage, dict) or type(stage.get("stage")) is not int or stage["stage"] != index:
            raise MysteryStructureError("stage_order")
        answer = stage.get("answer")
        if (
            not isinstance(answer, str)
            or re.fullmatch(r"[0-9]{4}", answer) is None
            or answer in RESERVED_CODES
            or answer.endswith(("01", "02", "03", "04", "05"))
            or answer in answers
        ):
            raise MysteryStructureError("invalid_answer")
        answers.add(answer)

        style = stage.get("puzzle_style")
        if style not in PUZZLE_STYLES:
            raise MysteryStructureError("invalid_puzzle_style")

        proof = stage.get("solvability_proof")
        if not _required_string(proof) or not _proof_contains_answer_digits(proof, answer):
            raise MysteryStructureError("invalid_solvability_proof")
        if answer not in proof:
            stage["solvability_proof"] = (
                f"{proof.rstrip()} Derived four-digit answer: {answer}."
            )

        turns = stage.get("dialogue_turns")
        if not isinstance(turns, list) or not 1 <= len(turns) <= 6:
            raise MysteryStructureError("invalid_dialogue_turns")
        stage_speakers = _validate_dialogue_turns(
            turns, "invalid_dialogue_turn", known_speakers
        )
        spoken_text = []
        stage_has_operator = False
        for turn in turns:
            spoken_text.append(turn["text"].strip())
            speaker = turn["speaker"].casefold()
            if speaker == "the operator":
                stage_has_operator = True
            if speaker in normalized_characters:
                supporting_speakers.add(speaker)
        supporting_speakers.update(stage_speakers & set(normalized_characters))
        if not 75 <= len(" ".join(spoken_text).split()) <= 115:
            raise MysteryStructureError("dialogue_word_count")
        operator_stages += int(stage_has_operator)

        consequence = stage.get("narrative_consequence")
        if not _required_string(consequence) or consequence.casefold() in consequences:
            raise MysteryStructureError("invalid_narrative_progression")
        consequences.add(consequence.casefold())

        transition_speakers = _validate_dialogue_turns(
            stage.get("success_transition"),
            "invalid_success_transition",
            known_speakers,
        )
        supporting_speakers.update(transition_speakers & set(normalized_characters))

        hints = stage.get("hints")
        if not isinstance(hints, list) or len(hints) != 3 or not all(
            _required_string(hint) for hint in hints
        ):
            raise MysteryStructureError("invalid_hints")
        if any(_proof_contains_answer_digits(hint, answer) for hint in hints):
            raise MysteryStructureError("hint_reveals_answer")
        reactions = stage.get("wrong_reactions")
        if not isinstance(reactions, list) or len(reactions) < 4 or not all(
            _required_string(reaction) for reaction in reactions
        ):
            raise MysteryStructureError("invalid_wrong_reactions")
        if not _required_string(stage.get("recap")):
            raise MysteryStructureError("missing_recap")

    if (
        operator_stages < 3
        or supporting_speakers != set(normalized_characters)
    ):
        raise MysteryStructureError("missing_recurring_dialogue")
    return case_data


def _extract_token_usage(response):
    usage = response.get("usageMetadata", response.get("usage_metadata", {}))
    if not isinstance(usage, dict):
        return None
    fields = {
        "prompt_token_count": ("promptTokenCount", "prompt_token_count"),
        "candidate_token_count": ("candidatesTokenCount", "candidateTokenCount", "candidate_token_count"),
        "total_token_count": ("totalTokenCount", "total_token_count"),
        "thoughts_token_count": ("thoughtsTokenCount", "thoughts_token_count"),
    }
    counts = {}
    for name, possible_keys in fields.items():
        value = next((usage[key] for key in possible_keys if key in usage), None)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            counts[name] = value
    return counts or None


def _record_result(
    test_id, label, model, status, category=None, duration=None, response_status=None
):
    return {
        "test": test_id,
        "label": label,
        "model": model,
        "status": status,
        "response_status": response_status,
        "error_category": category,
        "request_duration_seconds": round(duration, 2) if duration is not None else None,
        "audio_duration_seconds": None,
        "audio_format": None,
        "telephone_conversion_succeeded": None,
    }


def run_diagnostics(
    client,
    output_directory,
    confirm,
    say=print,
    story_only=False,
    story_model=STORY_MODEL,
    story_timeout=None,
):
    """Run only individually confirmed tests; never retries or silently falls back."""
    output_directory = Path(output_directory)
    output_directory.mkdir(parents=True, exist_ok=True)
    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    results = []
    stop = False

    story_label = "Small fictional story-model JSON test"
    if story_only:
        story_label += " (story only; one request; no TTS or retries)"
    say(f"{story_label} ({story_model})")
    if confirm(story_label):
        try:
            response = client.generate(
                story_model,
                _story_payload(),
                timeout=(
                    story_timeout
                    if story_timeout is not None
                    else (120 if story_only else 60)
                ),
            )
            text = _extract_text(response)
            story = json.loads(text)
            if (
                not isinstance(story, dict)
                or not isinstance(story.get("title"), str)
                or not isinstance(story.get("opening"), str)
            ):
                raise DiagnosticError("invalid_response")
            results.append(_record_result(
                "story", story_label, story_model, "success",
                duration=client.last_request_duration,
                response_status=client.last_response_status,
            ))
        except DiagnosticError as error:
            results.append(_record_result(
                "story", story_label, story_model, "failure", error.category,
                client.last_request_duration, client.last_response_status,
            ))
            stop = not safe_to_continue(error.category)
        except (ValueError, TypeError):
            results.append(_record_result(
                "story", story_label, story_model, "failure", "invalid_response",
                client.last_request_duration, client.last_response_status,
            ))
    else:
        results.append(_record_result("story", story_label, story_model, "skipped"))

    if not stop and not story_only:
        for test in TESTS:
            say(f"{test['label']} ({test['model']})")
            if not confirm(test["label"]):
                results.append(_record_result(
                    test["id"], test["label"], test["model"], "skipped"
                ))
                continue
            filename = test["id"]
            original_name = f"{filename}_{run_stamp}_original.wav"
            telephone_name = f"{filename}_{run_stamp}_telephone_8khz.wav"
            original_path = output_directory / original_name
            telephone_path = output_directory / telephone_name
            try:
                if test["kind"] == "single":
                    payload = _single_tts_payload(test["text"], test["profile"])
                else:
                    payload = multi_tts_payload(test["turns"])
                response = client.generate(test["model"], payload, is_tts=True)
                pcm = _extract_pcm(response)
                write_wav(original_path, pcm, 24000)
                if not validate_wav(original_path, 24000):
                    raise DiagnosticError("invalid_response")
                try:
                    convert_to_telephone_wav(pcm, telephone_path)
                    telephone_ok = True
                except (OSError, ValueError, wave.Error):
                    telephone_ok = False
                original_format = wav_format(original_path)
                telephone_format = wav_format(telephone_path) if telephone_ok else None
                record = _record_result(
                    test["id"], test["label"], test["model"], "success",
                    duration=client.last_request_duration,
                    response_status=client.last_response_status,
                )
                record.update({
                    "audio_duration_seconds": _audio_duration(original_path),
                    "audio_file": original_name,
                    "telephone_audio_file": telephone_name if telephone_ok else None,
                    "audio_format": {
                        "original": _format_label(original_format),
                        "telephone": _format_label(telephone_format),
                    },
                    "telephone_conversion_succeeded": telephone_ok,
                })
                results.append(record)
            except DiagnosticError as error:
                results.append(_record_result(
                    test["id"], test["label"], test["model"], "failure",
                    error.category, client.last_request_duration, client.last_response_status,
                ))
                if not safe_to_continue(error.category):
                    stop = True
                    break
            except (OSError, ValueError, wave.Error):
                results.append(_record_result(
                    test["id"], test["label"], test["model"], "failure",
                    "audio_processing", client.last_request_duration,
                    client.last_response_status,
                ))

    report = {
        "test_date_time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "requests_made": client.request_count,
        "tests": results,
    }
    report_path = output_directory / "test_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    say(f"Requests made: {client.request_count}")
    say(f"Local report: {report_path}")
    return report


def run_full_mystery_test(
    client, output_directory, model, timeout, confirm, say=print,
    theme="BooMyers Manor Mystery", difficulty=3,
):
    """Make at most one confirmed full-case request and save local review artifacts."""
    output_directory = Path(output_directory)
    output_directory.mkdir(parents=True, exist_ok=True)
    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    label = (
        f"Complete five-stage mystery ({model}, high thinking, "
        f"theme: {theme}, difficulty: {difficulty}, "
        "one request; no TTS, editorial request, or retries)"
    )
    report = {
        "test_date_time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "model": model,
        "theme": theme,
        "difficulty": difficulty,
        "thinking_level": MYSTERY_THINKING_LEVEL,
        "timeout_seconds": timeout,
        "requests_made": 0,
        "request_duration_seconds": None,
        "response_status": None,
        "token_usage": None,
        "structural_validation": "not_run",
        "editorial_review": "not_run_requires_separate_owner_confirmation",
        "human_review": "required",
        "status": "skipped",
        "error_category": None,
        "generated_case_file": None,
    }

    say(label)
    if confirm(label):
        requests_before = client.request_count
        try:
            response = client.generate(
                model, _mystery_payload(theme, difficulty), timeout=timeout
            )
            text = _extract_text(response)
            report["response_status"] = client.last_response_status
            report["token_usage"] = _extract_token_usage(response)
            try:
                case_data = json.loads(text)
            except json.JSONDecodeError:
                raw_name = f"generated_case_{run_stamp}.txt"
                (output_directory / raw_name).write_text(text + "\n", encoding="utf-8")
                report["generated_case_file"] = raw_name
                raise DiagnosticError("invalid_response") from None

            case_name = f"generated_case_{run_stamp}.json"
            (output_directory / case_name).write_text(
                json.dumps(case_data, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            report["generated_case_file"] = case_name
            try:
                validate_full_mystery(
                    case_data,
                    expected_theme=theme,
                    expected_difficulty=difficulty,
                )
            except MysteryStructureError as error:
                report["structural_validation"] = "failed"
                report["error_category"] = "invalid_case_structure"
                report["structural_validation_error"] = error.category
                report["status"] = "failure"
            else:
                (output_directory / case_name).write_text(
                    json.dumps(case_data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                report["structural_validation"] = "passed"
                report["status"] = "success"
        except DiagnosticError as error:
            report["status"] = "failure"
            report["error_category"] = error.category
            if error.category == "invalid_response":
                report["structural_validation"] = "not_run"
        finally:
            report["requests_made"] = client.request_count - requests_before
            report["request_duration_seconds"] = (
                round(client.last_request_duration, 2)
                if client.last_request_duration is not None
                else None
            )
            if report["response_status"] is None:
                report["response_status"] = client.last_response_status
    else:
        say("Request declined; no API call was made.")

    report_name = f"mystery_report_{run_stamp}.json"
    report_path = output_directory / report_name
    report["report_file"] = report_name
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    say(f"Structural validation: {report['structural_validation']}")
    say("Editorial review: not run; requires separate owner confirmation.")
    say("Human review: required.")
    say(f"Requests made: {report['requests_made']}")
    say(f"Local case/report output: {output_directory}")
    return report


def _confirm_from_console(label):
    answer = input(f"Make this request? {label} [y/N]: ").strip().casefold()
    return answer == "y"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the standalone BooMyers Gemini diagnostic.")
    story_mode = parser.add_mutually_exclusive_group()
    story_mode.add_argument(
        "--story-only",
        action="store_true",
        help="offer exactly one confirmed story JSON request and skip all TTS tests",
    )
    story_mode.add_argument(
        "--flash-lite-story-only",
        action="store_true",
        help=(
            "offer exactly one confirmed Gemini 3.1 Flash Lite JSON request "
            "with no TTS tests"
        ),
    )
    story_mode.add_argument(
        "--mystery-35-flash-lite",
        action="store_true",
        help="offer one complete five-stage mystery request using Gemini 3.5 Flash Lite at High thinking",
    )
    story_mode.add_argument(
        "--mystery-31-flash-lite",
        action="store_true",
        help="offer one complete five-stage comparison request using Gemini 3.1 Flash Lite at High thinking",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=DEFAULT_MYSTERY_TIMEOUT_SECONDS,
        help=(
            "timeout for the full-mystery request (default: "
            f"{DEFAULT_MYSTERY_TIMEOUT_SECONDS}; allowed: 30-3600)"
        ),
    )
    parser.add_argument(
        "--theme",
        default="BooMyers Manor Mystery",
        help="fictional theme name for a full mystery (up to 100 characters)",
    )
    parser.add_argument(
        "--difficulty",
        type=int,
        choices=range(1, 6),
        default=3,
        help="reasoning difficulty from 1 (approachable) to 5 (challenging); default: 3",
    )
    args = parser.parse_args(argv)
    if (
        (args.mystery_35_flash_lite or args.mystery_31_flash_lite)
        and not 30 <= args.timeout_seconds <= 3600
    ):
        parser.error("--timeout-seconds must be between 30 and 3600 for a full mystery.")
    if not args.theme.strip() or len(args.theme.strip()) > 100:
        parser.error("--theme must contain 1 to 100 non-space characters.")
    print("BooMyers Manor - standalone Gemini diagnostic")
    print("No Home Assistant files are read or changed. API requests are never retried.")
    if args.story_only:
        print("Story-only mode: at most one confirmed story request; no TTS requests.")
    if args.flash_lite_story_only:
        print(
            "Gemini 3.1 Flash Lite comparison mode: at most one confirmed story "
            "request; no TTS requests."
        )
    if args.mystery_35_flash_lite:
        print(
            "Full-mystery mode: Gemini 3.5 Flash Lite at High thinking; "
            f"theme {args.theme!r}, difficulty {args.difficulty}; at most one "
            "confirmed request; no TTS, editorial request, or retries."
        )
    if args.mystery_31_flash_lite:
        print(
            "Full-mystery comparison mode: Gemini 3.1 Flash Lite at High thinking; "
            f"theme {args.theme!r}, difficulty {args.difficulty}; at most one "
            "confirmed request; no TTS, editorial request, or retries."
        )
    if args.mystery_35_flash_lite or args.mystery_31_flash_lite:
        print(f"Full-mystery request timeout: {args.timeout_seconds} seconds.")
    print("Output folder: diagnostic_output (inside this utility folder)")
    if sys.version_info < (3, 8):
        print("Python 3.8 or newer is required. Install a current Python 3 release.")
        return
    api_key = getpass.getpass("Gemini API key (input hidden; not saved): ").strip()
    if not api_key:
        print("No API key entered. No requests were made.")
        return
    client = GeminiClient(api_key)
    if args.mystery_35_flash_lite or args.mystery_31_flash_lite:
        model = (
            FLASH_LITE_35_STORY_MODEL
            if args.mystery_35_flash_lite
            else FLASH_LITE_STORY_MODEL
        )
        report = run_full_mystery_test(
            client,
            OUTPUT_DIRECTORY,
            model,
            args.timeout_seconds,
            _confirm_from_console,
            theme=args.theme.strip(),
            difficulty=args.difficulty,
        )
        if report["status"] == "failure":
            print(f"Full-mystery test failed. Sanitised category: {report['error_category']}")
        return
    try:
        report = run_diagnostics(
            client,
            OUTPUT_DIRECTORY,
            _confirm_from_console,
            story_only=args.story_only or args.flash_lite_story_only,
            story_model=(
                FLASH_LITE_STORY_MODEL
                if args.flash_lite_story_only
                else STORY_MODEL
            ),
            story_timeout=60 if args.flash_lite_story_only else None,
        )
        failures = [
            item for item in report["tests"]
            if item["status"] == "failure"
        ]
        if failures:
            categories = ", ".join(sorted({
                item["error_category"] or "unknown" for item in failures
            }))
            print(f"Some tests did not complete successfully. Sanitised category: {categories}")
        print("Listen to the WAV files in diagnostic_output using Windows Media Player.")
    except Exception:
        print("The diagnostic stopped unexpectedly. No sensitive error details were displayed.")


if __name__ == "__main__":
    main()
