"""
Auto-DAW MIDI / Audio export engine.

Features:
1. Chapter DSL parsing
2. Full-band MIDI export with 5 analysis stems
3. WAV/FLAC/MP3 export via FluidSynth + ffmpeg
4. Stem WAV rendering and FFT cache generation
5. Stronger MIDI import for Type 0/1 and multi-track projects
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json
import re
import shutil
import subprocess
from datetime import datetime
import tempfile
import unicodedata

import mido
import numpy as np
from midiutil import MIDIFile


MELODY_TRACK = 0
HARMONY_TRACK = 1
TEXTURE_TRACK = 2
BASS_TRACK = 3
DRUM_TRACK = 4

MELODY_CHANNEL = 0
HARMONY_CHANNEL = 1
TEXTURE_CHANNEL = 2
BASS_CHANNEL = 3
DRUM_CHANNEL = 9

STEM_NAMES = ["melody", "harmony", "texture", "bass", "drums"]
STEM_TRACK_MAP = {
    "melody": MELODY_TRACK,
    "harmony": HARMONY_TRACK,
    "texture": TEXTURE_TRACK,
    "bass": BASS_TRACK,
    "drums": DRUM_TRACK,
}
STEM_CHANNEL_MAP = {
    "melody": MELODY_CHANNEL,
    "harmony": HARMONY_CHANNEL,
    "texture": TEXTURE_CHANNEL,
    "bass": BASS_CHANNEL,
    "drums": DRUM_CHANNEL,
}

DEFAULT_BPM = 92
DEFAULT_VOLUME = 100
DEFAULT_OUTPUT = "output_from_gui.mid"
DEFAULT_FRAME_MS = 40
DEFAULT_SPECTRUM_BANDS = 56

PRIMARY_SOUNDFONT_PATH = "soundfonts/GeneralUserGS.sf2"
LEGACY_SOUNDFONT_PATH = "soundfonts/legacy_preview.sf2"
SOUNDFONT_PATH = PRIMARY_SOUNDFONT_PATH
RENDER_TMP_DIR = Path("exports/_render_tmp")
RENDER_LOG_PATH = Path("logs/render_errors.log")

DEFAULT_FLUIDSYNTH_CANDIDATES = [
    r"C:\Tools\FluidSynth\bin\fluidsynth.exe",
    "fluidsynth.exe",
    "fluidsynth",
]
DEFAULT_FFMPEG_CANDIDATES = [
    "tools/ffmpeg/bin/ffmpeg.exe",
    "tools/ffmpeg/ffmpeg.exe",
    "ffmpeg.exe",
    "ffmpeg",
]

DEFAULT_META = {
    "key": "C",
    "mode": "major",
    "meter": "4/4",
    "tempo": str(DEFAULT_BPM),
    "style": "流行摇滚 (Pop Rock)",
    "main": "原声大钢琴",
}

INSTRUMENT_MAP = {
    "原声大钢琴": 0,
    "钢琴": 0,
    "电钢琴": 4,
    "长笛": 73,
    "合成器主音": 80,
    "合成器铺底": 88,
    "木吉他": 24,
    "电吉他": 29,
    "弦乐合奏": 48,
    "古筝": 107,
    "竖琴": 46,
    "大提琴": 42,
    "电贝斯": 33,
    "木贝斯": 32,
}

STYLE_MAP = {
    "流行摇滚 (Pop Rock)": {
        "arrangement": "pop_rock",
        "bpm": 104,
        "harmony_program": INSTRUMENT_MAP["电吉他"],
        "texture_program": INSTRUMENT_MAP["电钢琴"],
        "bass_program": INSTRUMENT_MAP["电贝斯"],
        "default_chord_style": "摇滚八分",
        "reverb": 26,
    },
    "流行情歌 (Pop Ballad)": {
        "arrangement": "ballad",
        "bpm": 82,
        "harmony_program": INSTRUMENT_MAP["弦乐合奏"],
        "texture_program": INSTRUMENT_MAP["电钢琴"],
        "bass_program": INSTRUMENT_MAP["电贝斯"],
        "default_chord_style": "铺底和声",
        "reverb": 48,
    },
    "民谣木吉他 (Folk Acoustic)": {
        "arrangement": "folk",
        "bpm": 96,
        "harmony_program": INSTRUMENT_MAP["木吉他"],
        "texture_program": INSTRUMENT_MAP["竖琴"],
        "bass_program": INSTRUMENT_MAP["木贝斯"],
        "default_chord_style": "琶音织体",
        "reverb": 30,
    },
    "电子流行 (Electro Pop)": {
        "arrangement": "electro",
        "bpm": 110,
        "harmony_program": INSTRUMENT_MAP["合成器铺底"],
        "texture_program": INSTRUMENT_MAP["合成器主音"],
        "bass_program": 38,
        "default_chord_style": "切分律动",
        "reverb": 40,
    },
    "抒情古风 (Traditional)": {
        "arrangement": "traditional",
        "bpm": 78,
        "harmony_program": INSTRUMENT_MAP["古筝"],
        "texture_program": INSTRUMENT_MAP["竖琴"],
        "bass_program": INSTRUMENT_MAP["大提琴"],
        "default_chord_style": "国风分解",
        "reverb": 58,
    },
    "国风抒情 (Chinese Ballad)": {
        "arrangement": "chinese_ballad",
        "bpm": 72,
        "harmony_program": INSTRUMENT_MAP["竖琴"],
        "texture_program": INSTRUMENT_MAP["长笛"],
        "bass_program": INSTRUMENT_MAP["大提琴"],
        "default_chord_style": "国风分解",
        "reverb": 62,
    },
}

CHORD_STYLE_MAP = {
    "自动跟随曲风": None,
    "流行柱式": "block",
    "琶音织体": "arpeggio",
    "铺底和声": "pad",
    "切分律动": "syncopated",
    "摇滚八分": "rock_eighths",
    "国风分解": "traditional_arpeggio",
}

DEFAULT_META = {
    "key": "C",
    "mode": "major",
    "meter": "4/4",
    "tempo": str(DEFAULT_BPM),
    "style": "流行摇滚 (Pop Rock)",
    "main": "原声大钢琴",
    "validation": "lenient",
}

INSTRUMENT_MAP = {
    "原声大钢琴": 0,
    "钢琴": 0,
    "电钢琴": 4,
    "长笛": 73,
    "合成器主音": 80,
    "合成器铺底": 88,
    "木吉他": 24,
    "电吉他": 29,
    "弦乐合奏": 48,
    "古筝": 107,
    "竖琴": 46,
    "大提琴": 42,
    "电贝斯": 33,
    "木贝斯": 32,
}

STYLE_MAP = {
    "流行摇滚 (Pop Rock)": {
        "arrangement": "pop_rock",
        "bpm": 104,
        "harmony_program": INSTRUMENT_MAP["电吉他"],
        "texture_program": INSTRUMENT_MAP["电钢琴"],
        "bass_program": INSTRUMENT_MAP["电贝斯"],
        "default_chord_style": "摇滚八分",
        "reverb": 26,
    },
    "流行情歌 (Pop Ballad)": {
        "arrangement": "ballad",
        "bpm": 82,
        "harmony_program": INSTRUMENT_MAP["弦乐合奏"],
        "texture_program": INSTRUMENT_MAP["电钢琴"],
        "bass_program": INSTRUMENT_MAP["电贝斯"],
        "default_chord_style": "铺底和声",
        "reverb": 48,
    },
    "民谣木吉他 (Folk Acoustic)": {
        "arrangement": "folk",
        "bpm": 96,
        "harmony_program": INSTRUMENT_MAP["木吉他"],
        "texture_program": INSTRUMENT_MAP["竖琴"],
        "bass_program": INSTRUMENT_MAP["木贝斯"],
        "default_chord_style": "琶音织体",
        "reverb": 30,
    },
    "电子流行 (Electro Pop)": {
        "arrangement": "electro",
        "bpm": 110,
        "harmony_program": INSTRUMENT_MAP["合成器铺底"],
        "texture_program": INSTRUMENT_MAP["合成器主音"],
        "bass_program": 38,
        "default_chord_style": "切分律动",
        "reverb": 40,
    },
    "抒情古风 (Traditional)": {
        "arrangement": "traditional",
        "bpm": 78,
        "harmony_program": INSTRUMENT_MAP["古筝"],
        "texture_program": INSTRUMENT_MAP["竖琴"],
        "bass_program": INSTRUMENT_MAP["大提琴"],
        "default_chord_style": "国风分解",
        "reverb": 58,
    },
    "国风抒情 (Chinese Ballad)": {
        "arrangement": "chinese_ballad",
        "bpm": 72,
        "harmony_program": INSTRUMENT_MAP["竖琴"],
        "texture_program": INSTRUMENT_MAP["长笛"],
        "bass_program": INSTRUMENT_MAP["大提琴"],
        "default_chord_style": "国风分解",
        "reverb": 62,
    },
}

CHORD_STYLE_MAP = {
    "自动跟随曲风": None,
    "流行柱式": "block",
    "琶音织体": "arpeggio",
    "铺底和声": "pad",
    "切分律动": "syncopated",
    "摇滚八分": "rock_eighths",
    "国风分解": "traditional_arpeggio",
}

NOTE_SEMITONE_MAP = {
    "C": 0,
    "D": 2,
    "E": 4,
    "F": 5,
    "G": 7,
    "A": 9,
    "B": 11,
}
SEMITONE_TO_NOTE_NAME_SHARP = {
    0: "C",
    1: "C#",
    2: "D",
    3: "D#",
    4: "E",
    5: "F",
    6: "F#",
    7: "G",
    8: "G#",
    9: "A",
    10: "A#",
    11: "B",
}

TOKEN_PATTERN = re.compile(
    r"""
    (?P<token>
        (?P<note>REST|[A-G](?:\#|b)?-?\d+)
        \s*:\s*
        (?P<duration>\d+(?:\.\d+)?)
    )
    """,
    re.VERBOSE | re.IGNORECASE,
)
SECTION_HEADER_PATTERN = re.compile(r"^#\s+(?P<label>\S+)(?:\s+(?P<title>.*))?$")
INLINE_NOTE_PATTERN = re.compile(
    r"^(?P<body>(?:REST|[A-G](?:#|b)?-?\d+)\s*:\s*\d+(?:\.\d+)?)(?:\[(?P<lyric>.*)\])?$",
    re.IGNORECASE,
)
GROUP_TOKEN_PATTERN = re.compile(r"^\{(?P<body>.*)\}(?:\[(?P<lyric>.*)\])?$")
VALID_EVENT_ATTRIBUTES = {"lyric", "tie", "slur", "dyn", "breath", "accent"}

DIATONIC_CHORD_DICTIONARY = {
    "C": {"pitches": [60, 64, 67], "pitch_classes": {0, 4, 7}, "root_pitch_class": 0, "priority": 0},
    "Dm": {"pitches": [62, 65, 69], "pitch_classes": {2, 5, 9}, "root_pitch_class": 2, "priority": 3},
    "Em": {"pitches": [64, 67, 71], "pitch_classes": {4, 7, 11}, "root_pitch_class": 4, "priority": 4},
    "F": {"pitches": [65, 69, 72], "pitch_classes": {5, 9, 0}, "root_pitch_class": 5, "priority": 1},
    "G": {"pitches": [67, 71, 74], "pitch_classes": {7, 11, 2}, "root_pitch_class": 7, "priority": 2},
    "Am": {"pitches": [69, 72, 76], "pitch_classes": {9, 0, 4}, "root_pitch_class": 9, "priority": 5},
}
PRIMARY_CHORD_PRIORITY = ["C", "F", "G"]
SECONDARY_CHORD_PRIORITY = ["Dm", "Em", "Am"]


@dataclass
class ValidationIssue:
    code: str
    message: str
    section_label: str | None = None
    measure_index: int | None = None
    line_number: int | None = None
    severity: str = "error"


@dataclass
class Event:
    id: int
    kind: str
    note_name: str
    pitch: int | None
    duration: float
    attributes: dict[str, str] = field(default_factory=dict)
    measure_index: int = 1
    measure_position: float = 0.0
    section_label: str = "Main"
    line_number: int | None = None
    source_text: str = ""
    start_time: float = 0.0
    end_time: float = 0.0


@dataclass
class LyricBinding:
    binding_id: int
    binding_type: str
    event_ids: list[int]
    tokens: list[str]
    section_label: str
    source: str = "inline"
    line_number: int | None = None


@dataclass
class Measure:
    index: int
    events: list[Event] = field(default_factory=list)
    duration: float = 0.0
    line_numbers: set[int] = field(default_factory=set)


@dataclass
class ScoreMeta:
    key: str = DEFAULT_META["key"]
    mode: str = DEFAULT_META["mode"]
    meter: str = DEFAULT_META["meter"]
    tempo: str = DEFAULT_META["tempo"]
    style: str = DEFAULT_META["style"]
    main: str = DEFAULT_META["main"]
    validation: str = DEFAULT_META["validation"]
    extras: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, str]:
        data = {
            "key": self.key,
            "mode": self.mode,
            "meter": self.meter,
            "tempo": self.tempo,
            "style": self.style,
            "main": self.main,
            "validation": self.validation,
        }
        data.update(self.extras)
        return data


@dataclass
class Section:
    label: str
    title: str = ""
    melody_text: str = ""
    events: list[Event] = field(default_factory=list)
    measures: list[Measure] = field(default_factory=list)
    lyric_bindings: list[LyricBinding] = field(default_factory=list)
    lyrics_tokens: list[str] = field(default_factory=list)
    header_line: int | None = None
    lyric_line: int | None = None
    body_line_numbers: list[int] = field(default_factory=list)


@dataclass
class ScoreDocument:
    meta: ScoreMeta
    sections: list[Section]
    issues: list[ValidationIssue] = field(default_factory=list)


def note_name_to_midi(note_name: str | None) -> int | None:
    if note_name is None or str(note_name).upper() == "REST":
        return None
    match = re.fullmatch(r"([A-G])([#b]?)(-?\d+)", note_name)
    if not match:
        raise ValueError(f"非法音名：{note_name}")
    base_note, accidental, octave_text = match.groups()
    semitone = NOTE_SEMITONE_MAP[base_note]
    if accidental == "#":
        semitone += 1
    elif accidental == "b":
        semitone -= 1
    midi_pitch = (int(octave_text) + 1) * 12 + semitone
    if not 0 <= midi_pitch <= 127:
        raise ValueError(f"非法 MIDI 音高编号：{note_name}")
    return midi_pitch


def midi_to_note_name(midi_pitch: int | None) -> str:
    if midi_pitch is None:
        return "REST"
    octave = (midi_pitch // 12) - 1
    return f"{SEMITONE_TO_NOTE_NAME_SHARP[midi_pitch % 12]}{octave}"


def _strip_inline_comment(line: str) -> str:
    return line.split("//", 1)[0].rstrip() if "//" in line else line


def _parse_meter_beats(meter_text: str) -> float:
    match = re.fullmatch(r"(\d+)\s*/\s*(\d+)", meter_text.strip())
    if not match:
        raise ValueError(f"非法拍号：{meter_text}")
    return int(match.group(1)) * (4.0 / int(match.group(2)))


def _duration_to_text(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _lex_event_line(line: str) -> list[str]:
    tokens: list[str] = []
    buffer: list[str] = []
    brace_depth = 0
    bracket_depth = 0

    def flush():
        if buffer:
            tokens.append("".join(buffer))
            buffer.clear()

    for char in line:
        if char == "|" and brace_depth == 0 and bracket_depth == 0:
            flush()
            tokens.append("|")
            continue
        if char.isspace() and brace_depth == 0 and bracket_depth == 0:
            flush()
            continue
        if char == "{":
            brace_depth += 1
        elif char == "}":
            brace_depth -= 1
            if brace_depth < 0:
                raise ValueError(f"???????{line}")
        elif char == "[":
            bracket_depth += 1
        elif char == "]":
            bracket_depth -= 1
            if bracket_depth < 0:
                raise ValueError(f"?????????{line}")
        buffer.append(char)

    if brace_depth != 0:
        raise ValueError(f"?????? {{...}}?{line}")
    if bracket_depth != 0:
        raise ValueError(f"?????? [...]?{line}")
    flush()
    return tokens


def _parse_event_attributes(attr_units: list[str]) -> dict[str, str]:
    attributes: dict[str, str] = {}
    for unit in attr_units:
        if "=" not in unit:
            raise ValueError(f"??????????{unit}")
        key, value = unit.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if key not in VALID_EVENT_ATTRIBUTES:
            raise ValueError(f"?????{key}")
        attributes[key] = value
    return attributes


def _tokenize_lyric_text(lyric_text: str | None) -> list[str]:
    if not lyric_text:
        return []
    return [token for token in lyric_text.split("|") if token != ""]


def _split_legacy_lyrics(text: str) -> list[str]:
    text = text.strip()
    return text.split() if text else []


@dataclass
class _SectionParseState:
    section: Section
    beats_per_measure: float
    next_event_id: int = 1
    next_binding_id: int = 1
    current_measure_index: int = 1
    current_measure: Measure | None = None


def _ensure_measure(state: _SectionParseState) -> Measure:
    if state.current_measure is None:
        state.current_measure = Measure(index=state.current_measure_index)
    return state.current_measure


def _close_measure(state: _SectionParseState):
    if state.current_measure is None:
        return
    state.section.measures.append(state.current_measure)
    state.current_measure_index += 1
    state.current_measure = None


def _parse_note_unit(body: str) -> tuple[str, int | None, float]:
    match = TOKEN_PATTERN.fullmatch(body.strip())
    if not match:
        raise ValueError(f"???????{body}")
    note_name = match.group("note")
    duration = float(match.group("duration"))
    if duration <= 0:
        raise ValueError(f"?????? 0?{body}")
    return note_name.upper() if note_name.upper() == "REST" else note_name, note_name_to_midi(note_name), duration


def _create_binding(state: _SectionParseState, binding_type: str, event_ids: list[int], tokens: list[str], source: str, line_number: int | None):
    if not tokens:
        return
    state.section.lyric_bindings.append(LyricBinding(state.next_binding_id, binding_type, event_ids, tokens, state.section.label, source, line_number))
    state.next_binding_id += 1


def _add_event(state: _SectionParseState, event: Event):
    measure = _ensure_measure(state)
    event.measure_index = measure.index
    event.measure_position = measure.duration
    measure.events.append(event)
    measure.duration += event.duration
    if event.line_number is not None:
        measure.line_numbers.add(event.line_number)
    state.section.events.append(event)
    if abs(measure.duration - state.beats_per_measure) < 1e-9:
        _close_measure(state)


def _commit_note_like_unit(state: _SectionParseState, line_number: int, unit: str, attr_units: list[str]):
    match = INLINE_NOTE_PATTERN.fullmatch(unit)
    if not match:
        raise ValueError(f"???????{unit}")
    note_name, pitch, duration = _parse_note_unit(match.group("body"))
    attributes = _parse_event_attributes(attr_units)
    lyric_tokens = _tokenize_lyric_text(match.group("lyric") or attributes.get("lyric", ""))
    if pitch is None and lyric_tokens and lyric_tokens not in ([" "], [""]):
        raise ValueError("REST ?????? `REST:1[ ]` ??????????")
    event = Event(state.next_event_id, "rest" if pitch is None else "note", note_name, pitch, duration, attributes, section_label=state.section.label, line_number=line_number, source_text=unit)
    state.next_event_id += 1
    _add_event(state, event)
    if lyric_tokens:
        binding_type = "one_note_many_tokens" if len(lyric_tokens) > 1 else "one_note_one_token"
        _create_binding(state, binding_type, [event.id], [" "] if lyric_tokens == [""] else lyric_tokens, "inline", line_number)


def _commit_group_unit(state: _SectionParseState, line_number: int, unit: str, attr_units: list[str]):
    match = GROUP_TOKEN_PATTERN.fullmatch(unit)
    if not match:
        raise ValueError(f"????????{unit}")
    inner_units = _lex_event_line(match.group("body").strip())
    if "|" in inner_units:
        raise ValueError("?????????????")
    attributes = _parse_event_attributes(attr_units)
    event_ids: list[int] = []
    for inner_unit in inner_units:
        if "=" in inner_unit and not TOKEN_PATTERN.fullmatch(inner_unit):
            raise ValueError("???????????????????????")
        note_name, pitch, duration = _parse_note_unit(inner_unit)
        event = Event(state.next_event_id, "group", note_name, pitch, duration, dict(attributes), section_label=state.section.label, line_number=line_number, source_text=inner_unit)
        state.next_event_id += 1
        _add_event(state, event)
        event_ids.append(event.id)
    lyric_tokens = _tokenize_lyric_text(match.group("lyric") or attributes.get("lyric", ""))
    if lyric_tokens:
        if len(lyric_tokens) != 1:
            raise ValueError("????? `{...}[?]` ??????????? token?")
        _create_binding(state, "many_notes_one_token", event_ids, lyric_tokens, "group", line_number)


def _parse_section_body(section: Section, melody_lines: list[tuple[int, str]], beats_per_measure: float):
    state = _SectionParseState(section=section, beats_per_measure=beats_per_measure)
    for line_number, line_text in melody_lines:
        units = _lex_event_line(line_text)
        pending_unit: str | None = None
        pending_attrs: list[str] = []

        def flush_pending():
            nonlocal pending_unit, pending_attrs
            if pending_unit is None:
                return
            if pending_unit.startswith("{"):
                _commit_group_unit(state, line_number, pending_unit, pending_attrs)
            else:
                _commit_note_like_unit(state, line_number, pending_unit, pending_attrs)
            pending_unit = None
            pending_attrs = []

        for unit in units:
            if unit == "|":
                flush_pending()
                _close_measure(state)
                continue
            is_attr = "=" in unit and not TOKEN_PATTERN.fullmatch(unit) and not unit.startswith("{")
            if pending_unit is None:
                if is_attr:
                    raise ValueError(f"?????????{unit}")
                pending_unit = unit
                continue
            if is_attr:
                pending_attrs.append(unit)
                continue
            flush_pending()
            pending_unit = unit
        flush_pending()

    if state.current_measure is not None:
        state.section.measures.append(state.current_measure)

    current_time = 0.0
    for event in section.events:
        event.start_time = current_time
        event.end_time = current_time + event.duration
        current_time = event.end_time


def _is_strict_validation(meta: ScoreMeta) -> bool:
    return str(meta.validation or DEFAULT_META["validation"]).strip().lower() == "strict"


def _reflow_section_measures(section: Section, beats_per_measure: float):
    if not section.events:
        section.measures = []
        return

    for event in section.events:
        if event.end_time <= event.start_time:
            event.start_time = 0.0
            event.end_time = event.duration

    total_beats = max(event.end_time for event in section.events)
    total_measures = max(1, int(np.ceil(total_beats / beats_per_measure)))
    measures = [Measure(index=index + 1) for index in range(total_measures)]

    for measure in measures:
        measure_start = (measure.index - 1) * beats_per_measure
        measure_end = measure_start + beats_per_measure
        covered_end = min(total_beats, measure_end)
        measure.duration = max(0.0, covered_end - measure_start)

    for event in section.events:
        event.measure_index = int(event.start_time // beats_per_measure) + 1
        event.measure_position = event.start_time % beats_per_measure
        start_index = max(0, int(event.start_time // beats_per_measure))
        end_marker = max(event.start_time, event.end_time - 1e-9)
        end_index = max(start_index, int(end_marker // beats_per_measure))
        for measure_index in range(start_index, min(end_index + 1, len(measures))):
            measure = measures[measure_index]
            if all(existing.id != event.id for existing in measure.events):
                measure.events.append(event)
            if event.line_number is not None:
                measure.line_numbers.add(event.line_number)

    section.measures = [measure for measure in measures if measure.duration > 0]


def _normalize_legacy_lyrics(score_document: ScoreDocument):
    for section in score_document.sections:
        if not section.lyrics_tokens:
            continue
        if section.lyric_bindings:
            raise ValueError(f"?? {section.label!r} ??????? @lyrics= ????????????????")
        sounding_events = [event for event in section.events if event.pitch is not None]
        if len(section.lyrics_tokens) != len(sounding_events):
            raise ValueError(f"?? {section.label!r} ??? token ??????????????{len(section.lyrics_tokens)} != {len(sounding_events)}")
        next_binding_id = max([binding.binding_id for binding in section.lyric_bindings], default=0) + 1
        for token, event in zip(section.lyrics_tokens, sounding_events):
            section.lyric_bindings.append(LyricBinding(next_binding_id, "one_note_one_token", [event.id], [token], section.label, "legacy", section.lyric_line))
            next_binding_id += 1


def parse_event_sequence(text: str, section_label: str = "Main", beats_per_measure: float = 4.0) -> list[Event]:
    lines = [(idx + 1, _strip_inline_comment(raw).strip()) for idx, raw in enumerate(text.splitlines()) if _strip_inline_comment(raw).strip()]
    if not lines:
        raise ValueError("?????????")
    section = Section(label=section_label, melody_text=text.strip())
    _parse_section_body(section, lines, beats_per_measure)
    _normalize_legacy_lyrics(ScoreDocument(meta=ScoreMeta(), sections=[section]))
    return section.events


def parse_standard_melody(text: str) -> list[tuple[int | None, float]]:
    for raw_line in text.splitlines():
        stripped = _strip_inline_comment(raw_line).strip()
        if not stripped:
            continue
        if stripped.startswith("# "):
            raise ValueError("????????????????? parse_score_dsl?")
        if stripped.startswith("@lyrics="):
            raise ValueError("?????????????????")
        if stripped.startswith("@") and "=" in stripped:
            raise ValueError("?? DSL ??????????????")
    events = parse_event_sequence(text)
    return [(event.pitch, event.duration) for event in events]


def validate_score_document(score: ScoreDocument) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    beats_per_measure = _parse_meter_beats(score.meta.meter)
    for section in score.sections:
        if not section.events:
            issues.append(ValidationIssue("empty_section", f"章节 {section.label!r} 没有可用音符事件", section_label=section.label))
            continue
        section_event_ids = {event.id for event in section.events}
        for binding in section.lyric_bindings:
            if not set(binding.event_ids).issubset(section_event_ids):
                issues.append(ValidationIssue("invalid_binding", f"章节 {section.label!r} 的歌词绑定引用了不存在的音符", section_label=section.label, line_number=binding.line_number))
        for measure in section.measures:
            delta = round(measure.duration - beats_per_measure, 6)
            if delta > 1e-6:
                issues.append(ValidationIssue("measure_overflow", f"章节 {section.label} 第 {measure.index} 小节超出 {abs(delta):g} 拍", section_label=section.label, measure_index=measure.index, line_number=min(measure.line_numbers) if measure.line_numbers else None))
            elif delta < -1e-6:
                issues.append(ValidationIssue("measure_underflow", f"章节 {section.label} 第 {measure.index} 小节缺少 {abs(delta):g} 拍", section_label=section.label, measure_index=measure.index, line_number=min(measure.line_numbers) if measure.line_numbers else None))
    return issues


def validate_score_document(score: ScoreDocument) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    beats_per_measure = _parse_meter_beats(score.meta.meter)
    strict_validation = _is_strict_validation(score.meta)
    for section in score.sections:
        if not section.events:
            issues.append(ValidationIssue("empty_section", f"章节 {section.label!r} 没有可用音符事件", section_label=section.label))
            continue
        section_event_ids = {event.id for event in section.events}
        for binding in section.lyric_bindings:
            if not set(binding.event_ids).issubset(section_event_ids):
                issues.append(
                    ValidationIssue(
                        "invalid_binding",
                        f"章节 {section.label!r} 的歌词绑定引用了不存在的音符",
                        section_label=section.label,
                        line_number=binding.line_number,
                    )
                )
        for measure in section.measures:
            delta = round(measure.duration - beats_per_measure, 6)
            if delta > 1e-6:
                issues.append(
                    ValidationIssue(
                        "measure_overflow",
                        f"章节 {section.label} 第 {measure.index} 小节超出 {abs(delta):g} 拍",
                        section_label=section.label,
                        measure_index=measure.index,
                        line_number=min(measure.line_numbers) if measure.line_numbers else None,
                        severity="error" if strict_validation else "warning",
                    )
                )
            elif delta < -1e-6:
                issues.append(
                    ValidationIssue(
                        "measure_underflow",
                        f"章节 {section.label} 第 {measure.index} 小节缺少 {abs(delta):g} 拍",
                        section_label=section.label,
                        measure_index=measure.index,
                        line_number=min(measure.line_numbers) if measure.line_numbers else None,
                        severity="error" if strict_validation else "warning",
                    )
                )
    return issues


def normalize_legacy_lyrics(score: ScoreDocument) -> ScoreDocument:
    normalized = ScoreDocument(meta=score.meta, sections=score.sections, issues=list(score.issues))
    _normalize_legacy_lyrics(normalized)
    return normalized


def _binding_map(section: Section) -> dict[int, LyricBinding]:
    mapping: dict[int, LyricBinding] = {}
    for binding in section.lyric_bindings:
        for event_id in binding.event_ids:
            mapping[event_id] = binding
    return mapping


def _serialize_event_token(event: Event) -> str:
    token = f"{event.note_name}:{_duration_to_text(event.duration)}"
    attrs = []
    for key in sorted(event.attributes):
        if key == "lyric":
            continue
        attrs.append(f"{key}={event.attributes[key]}")
    if attrs:
        token += " " + " ".join(attrs)
    return token


def serialize_score_dsl(score: ScoreDocument, prefer_inline_lyrics: bool = True) -> str:
    lines = [
        f"@key={score.meta.key}",
        f"@mode={score.meta.mode}",
        f"@meter={score.meta.meter}",
        f"@tempo={score.meta.tempo}",
        f"@style={score.meta.style}",
        f"@main={score.meta.main}",
    ]
    for key, value in score.meta.extras.items():
        lines.append(f"@{key}={value}")
    lines.append("")
    for section in score.sections:
        header = f"# {section.label}"
        if section.title:
            header += f" {section.title}"
        lines.append(header)
        event_lookup = {event.id: event for event in section.events}
        binding_lookup = _binding_map(section) if prefer_inline_lyrics else {}
        consumed: set[int] = set()
        for measure in section.measures:
            tokens = ["|"]
            for event in measure.events:
                binding = binding_lookup.get(event.id)
                if binding and binding.binding_id in consumed:
                    continue
                if binding and binding.binding_type == "many_notes_one_token":
                    consumed.add(binding.binding_id)
                    inner = " ".join(_serialize_event_token(event_lookup[event_id]) for event_id in binding.event_ids)
                    tokens.append(f"{{{inner}}}[{binding.tokens[0]}]")
                    continue
                token = _serialize_event_token(event)
                if binding:
                    consumed.add(binding.binding_id)
                    token += f"[{'|'.join(binding.tokens)}]"
                tokens.append(token)
            tokens.append("|")
            lines.append(" ".join(tokens))
        if section.lyrics_tokens and not prefer_inline_lyrics:
            lines.append(f"@lyrics={' '.join(section.lyrics_tokens)}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def score_to_musicxml(score: ScoreDocument, output_path: str):
    raise NotImplementedError("????? MusicXML ????????????????")


def parse_score_dsl(text: str) -> ScoreDocument:
    meta = ScoreMeta()
    sections: list[Section] = []
    current_section: Section | None = None
    melody_lines: list[tuple[int, str]] = []
    saw_dsl_structure = False

    def finalize_section():
        nonlocal current_section, melody_lines
        if current_section is None:
            return
        current_section.melody_text = "\n".join(line for _, line in melody_lines).strip()
        if not current_section.melody_text:
            raise ValueError(f"?? {current_section.label!r} ?????????")
        _parse_section_body(current_section, melody_lines, _parse_meter_beats(meta.meter))
        sections.append(current_section)
        current_section = None
        melody_lines = []

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        stripped = _strip_inline_comment(raw_line).strip()
        if not stripped:
            continue
        header_match = SECTION_HEADER_PATTERN.match(stripped)
        if header_match:
            saw_dsl_structure = True
            finalize_section()
            current_section = Section(label=header_match.group("label"), title=(header_match.group("title") or "").strip(), header_line=line_number)
            continue
        if stripped.startswith("@lyrics="):
            saw_dsl_structure = True
            if current_section is None:
                raise ValueError("@lyrics= ??????????")
            current_section.lyric_line = line_number
            current_section.lyrics_tokens = _split_legacy_lyrics(stripped.split("=", 1)[1])
            continue
        if stripped.startswith("@") and "=" in stripped:
            saw_dsl_structure = True
            key, value = stripped[1:].split("=", 1)
            key = key.strip().lower()
            value = value.strip()
            if key == "lyrics":
                raise ValueError("@lyrics= ??????????")
            if key == "key":
                meta.key = value
            elif key == "mode":
                meta.mode = value
            elif key == "meter":
                meta.meter = value
            elif key == "tempo":
                meta.tempo = value
            elif key == "style":
                meta.style = value
            elif key == "main":
                meta.main = value
            else:
                meta.extras[key] = value
            continue
        if stripped.startswith("#") and not stripped.startswith("# "):
            raise ValueError("??? `#` ?????????? `# ??`?????????? token ??")
        if current_section is None:
            current_section = Section(label="Main", header_line=line_number)
        current_section.body_line_numbers.append(line_number)
        melody_lines.append((line_number, stripped))

    if current_section is not None:
        finalize_section()

    if not saw_dsl_structure:
        section = Section(label="Main", melody_text=text.strip())
        melody_lines = [(idx + 1, _strip_inline_comment(raw).strip()) for idx, raw in enumerate(text.splitlines()) if _strip_inline_comment(raw).strip()]
        _parse_section_body(section, melody_lines, _parse_meter_beats(meta.meter))
        sections = [section]

    if not sections:
        raise ValueError("????????????")

    score_document = ScoreDocument(meta=meta, sections=sections)
    _normalize_legacy_lyrics(score_document)
    score_document.issues = validate_score_document(score_document)
    errors = [issue for issue in score_document.issues if issue.severity == "error"]
    if errors:
        raise ValueError(errors[0].message)
    return score_document

def serialize_score_dsl(score: ScoreDocument, prefer_inline_lyrics: bool = True) -> str:
    lines = [
        f"@key={score.meta.key}",
        f"@mode={score.meta.mode}",
        f"@meter={score.meta.meter}",
        f"@tempo={score.meta.tempo}",
        f"@style={score.meta.style}",
        f"@main={score.meta.main}",
        f"@validation={score.meta.validation}",
    ]
    for key, value in score.meta.extras.items():
        lines.append(f"@{key}={value}")
    lines.append("")
    for section in score.sections:
        header = f"# {section.label}"
        if section.title:
            header += f" {section.title}"
        lines.append(header)
        event_lookup = {event.id: event for event in section.events}
        binding_lookup = _binding_map(section) if prefer_inline_lyrics else {}
        consumed: set[int] = set()
        for measure in section.measures:
            tokens = ["|"]
            for event in measure.events:
                binding = binding_lookup.get(event.id)
                if binding and binding.binding_id in consumed:
                    continue
                if binding and binding.binding_type == "many_notes_one_token":
                    consumed.add(binding.binding_id)
                    inner = " ".join(_serialize_event_token(event_lookup[event_id]) for event_id in binding.event_ids)
                    tokens.append(f"{{{inner}}}[{binding.tokens[0]}]")
                    continue
                token = _serialize_event_token(event)
                if binding:
                    consumed.add(binding.binding_id)
                    token += f"[{'|'.join(binding.tokens)}]"
                tokens.append(token)
            tokens.append("|")
            lines.append(" ".join(tokens))
        if section.lyrics_tokens and not prefer_inline_lyrics:
            lines.append(f"@lyrics={' '.join(section.lyrics_tokens)}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _postprocess_score_document(score_document: ScoreDocument) -> ScoreDocument:
    _normalize_legacy_lyrics(score_document)
    issues = validate_score_document(score_document)
    if not _is_strict_validation(score_document.meta):
        measure_issues = [issue for issue in issues if issue.code in {"measure_overflow", "measure_underflow"}]
        if measure_issues:
            beats_per_measure = _parse_meter_beats(score_document.meta.meter)
            for section in score_document.sections:
                _reflow_section_measures(section, beats_per_measure)
            issues.append(
                ValidationIssue(
                    "auto_reflow",
                    f"已自动重分 {len(measure_issues)} 处小节",
                    severity="warning",
                )
            )
    score_document.issues = issues
    errors = [issue for issue in issues if issue.severity == "error"]
    if errors:
        raise ValueError(errors[0].message)
    return score_document


def parse_score_dsl(text: str) -> ScoreDocument:
    meta = ScoreMeta()
    sections: list[Section] = []
    current_section: Section | None = None
    melody_lines: list[tuple[int, str]] = []
    saw_dsl_structure = False

    def finalize_section():
        nonlocal current_section, melody_lines
        if current_section is None:
            return
        current_section.melody_text = "\n".join(line for _, line in melody_lines).strip()
        if not current_section.melody_text:
            raise ValueError(f"章节 {current_section.label!r} 没有可解析的内容")
        _parse_section_body(current_section, melody_lines, _parse_meter_beats(meta.meter))
        sections.append(current_section)
        current_section = None
        melody_lines = []

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        stripped = _strip_inline_comment(raw_line).strip()
        if not stripped:
            continue
        header_match = SECTION_HEADER_PATTERN.match(stripped)
        if header_match:
            saw_dsl_structure = True
            finalize_section()
            current_section = Section(
                label=header_match.group("label"),
                title=(header_match.group("title") or "").strip(),
                header_line=line_number,
            )
            continue
        if stripped.startswith("@lyrics="):
            saw_dsl_structure = True
            if current_section is None:
                raise ValueError("@lyrics= 必须写在某个章节内部")
            current_section.lyric_line = line_number
            current_section.lyrics_tokens = _split_legacy_lyrics(stripped.split("=", 1)[1])
            continue
        if stripped.startswith("@") and "=" in stripped:
            saw_dsl_structure = True
            key, value = stripped[1:].split("=", 1)
            key = key.strip().lower()
            value = value.strip()
            if key == "lyrics":
                raise ValueError("@lyrics= 必须写在某个章节内部")
            if key == "key":
                meta.key = value
            elif key == "mode":
                meta.mode = value
            elif key == "meter":
                meta.meter = value
            elif key == "tempo":
                meta.tempo = value
            elif key == "style":
                meta.style = value
            elif key == "main":
                meta.main = value
            elif key == "validation":
                meta.validation = value.lower() if value else DEFAULT_META["validation"]
            else:
                meta.extras[key] = value
            continue
        if stripped.startswith("#") and not stripped.startswith("# "):
            raise ValueError("若使用 #，请按 `# 章节名` 这种章节头格式书写")
        if current_section is None:
            current_section = Section(label="Main", header_line=line_number)
        current_section.body_line_numbers.append(line_number)
        melody_lines.append((line_number, stripped))

    if current_section is not None:
        finalize_section()

    if not saw_dsl_structure:
        section = Section(label="Main", melody_text=text.strip())
        melody_lines = [
            (idx + 1, _strip_inline_comment(raw).strip())
            for idx, raw in enumerate(text.splitlines())
            if _strip_inline_comment(raw).strip()
        ]
        _parse_section_body(section, melody_lines, _parse_meter_beats(meta.meter))
        sections = [section]

    if not sections:
        raise ValueError("没有检测到可解析的乐谱内容")

    return _postprocess_score_document(ScoreDocument(meta=meta, sections=sections))


def _flatten_sections(score_document: ScoreDocument) -> list[tuple[int | None, float]]:
    return [(event.pitch, event.duration) for section in score_document.sections for event in section.events]


def calculate_total_beats(parsed_melody: list[tuple[int | None, float]]) -> float:
    return sum(duration for _, duration in parsed_melody)


def build_timed_melody_events(parsed_melody: list[tuple[int | None, float]]) -> list[dict]:
    events = []
    current_time = 0.0
    for midi_pitch, duration in parsed_melody:
        event = {"pitch": midi_pitch, "duration": duration, "start_time": current_time, "end_time": current_time + duration}
        if midi_pitch is not None:
            event["pitch_class"] = midi_pitch % 12
        events.append(event)
        current_time += duration
    return events


def is_integer_beat(time_value: float, tolerance: float = 1e-9) -> bool:
    return abs(time_value - round(time_value)) < tolerance


def get_measure_events(timed_events: list[dict], measure_start: float, measure_end: float) -> list[dict]:
    measure_events = []
    for event in timed_events:
        if event["pitch"] is None:
            continue
        overlap_start = max(event["start_time"], measure_start)
        overlap_end = min(event["end_time"], measure_end)
        overlap_duration = overlap_end - overlap_start
        if overlap_duration > 0:
            enriched = dict(event)
            enriched["overlap_duration"] = overlap_duration
            measure_events.append(enriched)
    return measure_events


def pick_target_note_for_measure(measure_events: list[dict], measure_start: float) -> dict | None:
    if not measure_events:
        return None
    first_beat = [
        event
        for event in measure_events
        if is_integer_beat(event["start_time"]) and abs(event["start_time"] - measure_start) < 1e-9
    ]
    if first_beat:
        return first_beat[0]
    integer_beats = [event for event in measure_events if is_integer_beat(event["start_time"]) and event["start_time"] >= measure_start]
    if integer_beats:
        integer_beats.sort(key=lambda event: (event["start_time"], -event["overlap_duration"]))
        return integer_beats[0]
    return sorted(measure_events, key=lambda event: (-event["overlap_duration"], event["start_time"]))[0]


def choose_best_chord_for_pitch_class(target_pitch_class: int) -> str:
    primary_candidates = []
    secondary_candidates = []
    for chord_name, chord_info in DIATONIC_CHORD_DICTIONARY.items():
        if target_pitch_class in chord_info["pitch_classes"]:
            if chord_name in PRIMARY_CHORD_PRIORITY:
                primary_candidates.append(chord_name)
            elif chord_name in SECONDARY_CHORD_PRIORITY:
                secondary_candidates.append(chord_name)

    if primary_candidates:
        primary_candidates.sort(key=lambda name: DIATONIC_CHORD_DICTIONARY[name]["priority"])
        return primary_candidates[0]
    if secondary_candidates:
        secondary_candidates.sort(key=lambda name: DIATONIC_CHORD_DICTIONARY[name]["priority"])
        return secondary_candidates[0]
    return "C"


def build_chord_plan(parsed_melody: list[tuple[int | None, float]], beats_per_measure: float = 4.0) -> list[dict]:
    timed_events = build_timed_melody_events(parsed_melody)
    total_beats = calculate_total_beats(parsed_melody)
    chord_plan = []
    measure_start = 0.0
    while measure_start < total_beats:
        measure_end = min(measure_start + beats_per_measure, total_beats)
        measure_events = get_measure_events(timed_events, measure_start, measure_end)
        target_note = pick_target_note_for_measure(measure_events, measure_start)
        chord_name = "C" if target_note is None else choose_best_chord_for_pitch_class(target_note["pitch_class"])
        chord_info = DIATONIC_CHORD_DICTIONARY[chord_name]
        chord_plan.append(
            {
                "start_time": measure_start,
                "duration": measure_end - measure_start,
                "chord_name": chord_name,
                "pitches": chord_info["pitches"],
                "root_pitch_class": chord_info["root_pitch_class"],
            }
        )
        measure_start = measure_end
    return chord_plan


def _normalized_stem_activity(stem_activity: dict[str, bool] | None = None) -> dict[str, bool]:
    activity = {name: True for name in STEM_NAMES}
    if stem_activity:
        for name, enabled in stem_activity.items():
            if name in activity:
                activity[name] = bool(enabled)
    return activity


def create_midi_file(num_tracks: int = len(STEM_NAMES)) -> MIDIFile:
    return MIDIFile(num_tracks)


def configure_tracks(
    midi_file: MIDIFile,
    bpm: int,
    melody_program: int,
    harmony_program: int,
    texture_program: int,
    bass_program: int,
    reverb_level: int = 32,
):
    track_names = {
        MELODY_TRACK: "Melody",
        HARMONY_TRACK: "Harmony",
        TEXTURE_TRACK: "Texture",
        BASS_TRACK: "Bass",
        DRUM_TRACK: "Drums",
    }
    for track, name in track_names.items():
        midi_file.addTrackName(track, 0, name)
        midi_file.addTempo(track, 0, bpm)

    midi_file.addProgramChange(MELODY_TRACK, MELODY_CHANNEL, 0, melody_program)
    midi_file.addProgramChange(HARMONY_TRACK, HARMONY_CHANNEL, 0, harmony_program)
    midi_file.addProgramChange(TEXTURE_TRACK, TEXTURE_CHANNEL, 0, texture_program)
    midi_file.addProgramChange(BASS_TRACK, BASS_CHANNEL, 0, bass_program)

    reverb_level = max(0, min(127, int(reverb_level)))
    for track, channel in [
        (MELODY_TRACK, MELODY_CHANNEL),
        (HARMONY_TRACK, HARMONY_CHANNEL),
        (TEXTURE_TRACK, TEXTURE_CHANNEL),
        (BASS_TRACK, BASS_CHANNEL),
    ]:
        midi_file.addControllerEvent(track, channel, 0, 91, reverb_level)


def add_note(
    midi_file: MIDIFile,
    track: int,
    channel: int,
    pitch: int | None,
    start_time: float,
    duration: float,
    volume: int,
):
    if pitch is None or duration <= 0:
        return
    midi_file.addNote(track=track, channel=channel, pitch=int(pitch), time=start_time, duration=duration, volume=volume)


def write_melody_track(
    midi_file: MIDIFile,
    parsed_melody: list[tuple[int | None, float]],
    stem_activity: dict[str, bool],
    volume: int = 100,
):
    current_time = 0.0
    for pitch, duration in parsed_melody:
        if pitch is not None and stem_activity["melody"]:
            add_note(midi_file, MELODY_TRACK, MELODY_CHANNEL, pitch, current_time, duration, volume)
        current_time += duration


def root_pitch_to_bass(root_pitch_class: int, octave: int = 2) -> int:
    return (octave + 1) * 12 + root_pitch_class


def _write_chord_hits(
    midi_file: MIDIFile,
    track: int,
    channel: int,
    measure_start: float,
    measure_duration: float,
    chord_pitches: list[int],
    step: float,
    volume: int,
):
    cursor = measure_start
    remaining = measure_duration
    while remaining > 0:
        hit = min(step, remaining)
        for pitch in chord_pitches:
            add_note(midi_file, track, channel, pitch, cursor, min(hit * 0.9, hit), volume)
        cursor += hit
        remaining -= hit


def _write_pad(
    midi_file: MIDIFile,
    track: int,
    channel: int,
    measure_start: float,
    measure_duration: float,
    chord_pitches: list[int],
    volume: int,
):
    for pitch in chord_pitches:
        add_note(midi_file, track, channel, pitch, measure_start, max(0.5, measure_duration), volume)


def _write_arpeggio(
    midi_file: MIDIFile,
    track: int,
    channel: int,
    measure_start: float,
    measure_duration: float,
    chord_pitches: list[int],
    pattern: list[int],
    volume: int,
    step: float = 0.5,
):
    ordered = sorted(chord_pitches)
    seq = []
    for index in pattern:
        pitch = ordered[index % len(ordered)]
        if index >= len(ordered):
            pitch += 12
        seq.append(pitch)

    cursor = measure_start
    remaining = measure_duration
    i = 0
    while remaining > 0:
        hit = min(step, remaining)
        add_note(midi_file, track, channel, seq[i % len(seq)], cursor, min(0.46, hit), volume)
        cursor += hit
        remaining -= hit
        i += 1


def _write_syncopated_pattern(
    midi_file: MIDIFile,
    track: int,
    channel: int,
    measure_start: float,
    measure_duration: float,
    chord_pitches: list[int],
    volume: int,
):
    pattern = [(0.0, 0.5), (1.5, 0.5), (2.0, 0.5), (3.5, 0.4)]
    for offset, duration in pattern:
        if offset >= measure_duration:
            continue
        hit_duration = min(duration, measure_duration - offset)
        for pitch in chord_pitches:
            add_note(midi_file, track, channel, pitch, measure_start + offset, hit_duration, volume)


def _write_texture_counter_line(
    midi_file: MIDIFile,
    measure_start: float,
    measure_duration: float,
    chord_pitches: list[int],
    volume: int = 70,
):
    upper = sorted(chord_pitches)[1:] + [sorted(chord_pitches)[-1] + 12]
    cursor = measure_start
    remaining = measure_duration
    index = 0
    while remaining > 0:
        hit = min(0.5, remaining)
        add_note(midi_file, TEXTURE_TRACK, TEXTURE_CHANNEL, upper[index % len(upper)], cursor, min(0.36, hit), volume)
        cursor += hit
        remaining -= hit
        index += 1


def _write_bass_root(
    midi_file: MIDIFile,
    measure_start: float,
    measure_duration: float,
    root_pc: int,
    volume: int = 86,
    octave: int = 2,
):
    add_note(
        midi_file,
        BASS_TRACK,
        BASS_CHANNEL,
        root_pitch_to_bass(root_pc, octave=octave),
        measure_start,
        max(0.5, measure_duration),
        volume,
    )


def _write_bass_pattern(
    midi_file: MIDIFile,
    measure_start: float,
    measure_duration: float,
    root_pc: int,
    volume: int = 86,
):
    base = root_pitch_to_bass(root_pc, octave=2)
    pattern = [(0.0, 0.8, base), (1.0, 0.8, base), (2.5, 0.45, base + 7), (3.0, 0.8, base)]
    for offset, duration, pitch in pattern:
        if offset >= measure_duration:
            continue
        add_note(midi_file, BASS_TRACK, BASS_CHANNEL, pitch, measure_start + offset, min(duration, measure_duration - offset), volume)


def _write_pop_rock_drums(midi_file: MIDIFile, measure_start: float, measure_duration: float):
    half_beat = 0.0
    while half_beat < measure_duration:
        add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, 42, measure_start + half_beat, 0.2, 72)
        half_beat += 0.5
    for beat, drum_pitch, volume in [(0.0, 36, 96), (1.0, 38, 92), (2.0, 36, 96), (3.0, 38, 92)]:
        if beat < measure_duration:
            add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, drum_pitch, measure_start + beat, 0.25, volume)


def _write_ballad_drums(midi_file: MIDIFile, measure_start: float, measure_duration: float):
    for beat in [0.0, 2.0]:
        if beat < measure_duration:
            add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, 42, measure_start + beat, 0.25, 54)
    for beat, drum_pitch, volume in [(0.0, 36, 70), (2.0, 38, 66)]:
        if beat < measure_duration:
            add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, drum_pitch, measure_start + beat, 0.35, volume)


def _write_electro_drums(midi_file: MIDIFile, measure_start: float, measure_duration: float):
    half_beat = 0.0
    while half_beat < measure_duration:
        add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, 42, measure_start + half_beat, 0.15, 84)
        if int((half_beat * 2) % 4) == 1:
            add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, 39, measure_start + half_beat, 0.1, 40)
        half_beat += 0.5
    for beat in [0.0, 1.5, 2.0, 3.0]:
        if beat < measure_duration:
            pitch = 36 if beat in {0.0, 2.0} else 38
            add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, pitch, measure_start + beat, 0.22, 88)


def _write_traditional_drums(midi_file: MIDIFile, measure_start: float, measure_duration: float):
    add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, 41, measure_start, min(0.35, measure_duration), 46)
    if measure_duration > 3.0:
        add_note(midi_file, DRUM_TRACK, DRUM_CHANNEL, 49, measure_start + 3.0, 0.2, 32)


def write_arrangement_tracks(
    midi_file: MIDIFile,
    chord_plan: list[dict],
    arrangement_name: str,
    chord_style: str | None,
    stem_activity: dict[str, bool],
):
    for measure_index, measure in enumerate(chord_plan):
        measure_start = measure["start_time"]
        measure_duration = measure["duration"]
        chord_pitches = measure["pitches"]
        root_pc = measure["root_pitch_class"]

        style = chord_style
        if style is None:
            if arrangement_name == "traditional":
                style = "traditional_arpeggio"
            elif arrangement_name == "ballad":
                style = "pad"
            elif arrangement_name == "electro":
                style = "syncopated"
            elif arrangement_name == "folk":
                style = "arpeggio"
            elif arrangement_name == "chinese_ballad":
                style = "traditional_arpeggio"
            else:
                style = "rock_eighths"

        if stem_activity["harmony"]:
            if style == "pad":
                _write_pad(midi_file, HARMONY_TRACK, HARMONY_CHANNEL, measure_start, measure_duration, chord_pitches, 72)
            elif style == "syncopated":
                _write_syncopated_pattern(midi_file, HARMONY_TRACK, HARMONY_CHANNEL, measure_start, measure_duration, chord_pitches, 84)
            else:
                _write_chord_hits(midi_file, HARMONY_TRACK, HARMONY_CHANNEL, measure_start, measure_duration, chord_pitches, 1.0, 82)

        if stem_activity["texture"]:
            if arrangement_name in {"traditional", "chinese_ballad"} or style == "traditional_arpeggio":
                _write_arpeggio(midi_file, TEXTURE_TRACK, TEXTURE_CHANNEL, measure_start, measure_duration, chord_pitches, [0, 1, 2, 3], 74)
            elif arrangement_name == "folk" or style == "arpeggio":
                _write_arpeggio(midi_file, TEXTURE_TRACK, TEXTURE_CHANNEL, measure_start, measure_duration, chord_pitches, [0, 1, 2, 1], 78)
            elif arrangement_name == "electro":
                _write_syncopated_pattern(
                    midi_file,
                    TEXTURE_TRACK,
                    TEXTURE_CHANNEL,
                    measure_start,
                    measure_duration,
                    [pitch + 12 for pitch in chord_pitches],
                    74,
                )
            elif arrangement_name == "ballad":
                _write_texture_counter_line(midi_file, measure_start, measure_duration, chord_pitches, 68)
            else:
                _write_texture_counter_line(midi_file, measure_start, measure_duration, chord_pitches, 70)

        if stem_activity["bass"]:
            if arrangement_name in {"electro", "folk"}:
                _write_bass_pattern(midi_file, measure_start, measure_duration, root_pc, volume=90 if arrangement_name == "electro" else 84)
            elif arrangement_name in {"traditional", "chinese_ballad"}:
                if measure_index % 2 == 0:
                    _write_bass_root(midi_file, measure_start, max(measure_duration * 1.8, 1.0), root_pc, volume=76, octave=2)
            else:
                _write_bass_root(midi_file, measure_start, measure_duration, root_pc, volume=84, octave=2)

        if stem_activity["drums"]:
            if arrangement_name == "electro":
                _write_electro_drums(midi_file, measure_start, measure_duration)
            elif arrangement_name in {"ballad", "folk"}:
                _write_ballad_drums(midi_file, measure_start, measure_duration)
            elif arrangement_name in {"traditional", "chinese_ballad"}:
                _write_traditional_drums(midi_file, measure_start, measure_duration)
            else:
                _write_pop_rock_drums(midi_file, measure_start, measure_duration)


def export_full_band_midi(
    melody_text: str,
    style: str = "流行摇滚 (Pop Rock)",
    main_instrument: str = "原声大钢琴",
    filename: str = DEFAULT_OUTPUT,
    beats_per_measure: float = 4.0,
    bpm: int | None = None,
    accompaniment_instrument: str | None = None,
    chord_style: str = "自动跟随曲风",
    reverb_level: int = 32,
    stem_activity: dict[str, bool] | None = None,
):
    score_document = parse_score_dsl(melody_text)
    parsed_melody = _flatten_sections(score_document)

    chosen_style = style or score_document.meta.style
    chosen_main = main_instrument or score_document.meta.main
    style_config = STYLE_MAP.get(chosen_style, STYLE_MAP[DEFAULT_META["style"]])

    effective_bpm = bpm if bpm is not None else int(score_document.meta.tempo or style_config["bpm"])
    melody_program = INSTRUMENT_MAP.get(chosen_main, INSTRUMENT_MAP[DEFAULT_META["main"]])
    harmony_program = (
        INSTRUMENT_MAP.get(accompaniment_instrument, style_config["harmony_program"])
        if accompaniment_instrument
        else style_config["harmony_program"]
    )
    texture_program = style_config["texture_program"]
    bass_program = style_config["bass_program"]
    effective_reverb = reverb_level if reverb_level is not None else style_config.get("reverb", 32)
    stem_flags = _normalized_stem_activity(stem_activity)

    chord_plan = build_chord_plan(parsed_melody, beats_per_measure=beats_per_measure)
    chord_style_value = CHORD_STYLE_MAP.get(chord_style, CHORD_STYLE_MAP["自动跟随曲风"])
    if chord_style_value is None:
        chord_style_value = CHORD_STYLE_MAP.get(style_config.get("default_chord_style"), None)

    midi_file = create_midi_file(len(STEM_NAMES))
    configure_tracks(
        midi_file,
        int(effective_bpm),
        melody_program,
        harmony_program,
        texture_program,
        bass_program,
        int(effective_reverb),
    )
    write_melody_track(midi_file, parsed_melody, stem_flags)
    write_arrangement_tracks(midi_file, chord_plan, style_config["arrangement"], chord_style_value, stem_flags)

    output_path = Path(filename)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "wb") as output_file:
        midi_file.writeFile(output_file)
    return output_path


def quantize_beats(value: float, step: float = 0.25) -> float:
    if value <= 0:
        return 0.0
    return round(value / step) * step


def format_beats(beats: float) -> str:
    if abs(beats - round(beats)) < 1e-9:
        return str(int(round(beats)))
    return f"{beats:.2f}".rstrip("0").rstrip(".")


def _collect_track_analysis(track: mido.MidiTrack, ticks_per_beat: int, track_index: int) -> dict:
    _ = ticks_per_beat
    absolute_tick = 0
    active_notes: dict[tuple[int, int], list[int]] = {}
    note_events = []
    channels: set[int] = set()
    programs: dict[int, int] = {}

    for message in track:
        absolute_tick += message.time
        if hasattr(message, "channel"):
            channels.add(message.channel)
        if message.type == "program_change":
            programs.setdefault(message.channel, message.program)
        elif message.type == "note_on" and message.velocity > 0:
            active_notes.setdefault((message.channel, message.note), []).append(absolute_tick)
        elif message.type == "note_off" or (message.type == "note_on" and message.velocity == 0):
            key = (getattr(message, "channel", 0), message.note)
            if key in active_notes and active_notes[key]:
                start_tick = active_notes[key].pop(0)
                duration_ticks = absolute_tick - start_tick
                if duration_ticks > 0:
                    note_events.append(
                        {
                            "note": message.note,
                            "channel": key[0],
                            "start_tick": start_tick,
                            "end_tick": absolute_tick,
                            "duration_ticks": duration_ticks,
                        }
                    )

    note_events.sort(key=lambda event: (event["start_tick"], event["note"]))
    notes_count = len(note_events)
    is_drum_track = 9 in channels
    if not note_events:
        return {
            "track_index": track_index,
            "channels": sorted(channels),
            "programs": programs,
            "notes_count": 0,
            "is_drum_track": is_drum_track,
            "average_pitch": 0.0,
            "range_text": "-",
            "chord_density": 0.0,
            "single_line_score": 0.0,
            "melody_score": -999.0 if is_drum_track else -100.0,
            "note_events": [],
        }

    pitches = [event["note"] for event in note_events]
    unique_starts = len({event["start_tick"] for event in note_events})
    chord_density = 1.0 - min(1.0, unique_starts / max(1, notes_count))
    single_line_score = 1.0 - chord_density
    average_pitch = float(sum(pitches)) / len(pitches)
    low = min(pitches)
    high = max(pitches)
    range_text = f"{midi_to_note_name(low)} - {midi_to_note_name(high)}"
    melody_score = average_pitch * 0.08 + single_line_score * 40.0 - chord_density * 18.0 - (120.0 if is_drum_track else 0.0)

    return {
        "track_index": track_index,
        "channels": sorted(channels),
        "programs": programs,
        "notes_count": notes_count,
        "is_drum_track": is_drum_track,
        "average_pitch": round(average_pitch, 2),
        "range_text": range_text,
        "chord_density": round(chord_density, 3),
        "single_line_score": round(single_line_score, 3),
        "melody_score": round(melody_score, 3),
        "note_events": note_events,
    }


def _events_to_code_text(note_events: list[dict], ticks_per_beat: int, quantize_step: float = 0.25, meter: str = "4/4") -> str:
    beats_per_measure = _parse_meter_beats(meter)
    tokens = []
    current_tick = 0
    current_measure_beats = 0.0
    line_tokens = ["|"]
    lines = []
    for event in sorted(note_events, key=lambda item: (item["start_tick"], item["note"])):
        gap_ticks = event["start_tick"] - current_tick
        if gap_ticks > 0:
            rest_beats = quantize_beats(gap_ticks / ticks_per_beat, step=quantize_step)
            if rest_beats > 0:
                tokens.append((f"REST:{format_beats(rest_beats)}", rest_beats))
        note_beats = quantize_beats(event["duration_ticks"] / ticks_per_beat, step=quantize_step)
        if note_beats > 0:
            tokens.append((f"{midi_to_note_name(event['note'])}:{format_beats(note_beats)}", note_beats))
        current_tick = max(current_tick, event["end_tick"])

    for token, beats in tokens:
        if current_measure_beats + beats > beats_per_measure + 1e-9 and len(line_tokens) > 1:
            line_tokens.append("|")
            lines.append(" ".join(line_tokens))
            line_tokens = ["|"]
            current_measure_beats = 0.0
        line_tokens.append(token)
        current_measure_beats += beats
        if abs(current_measure_beats - beats_per_measure) < 1e-9:
            line_tokens.append("|")
            lines.append(" ".join(line_tokens))
            line_tokens = ["|"]
            current_measure_beats = 0.0

    if len(line_tokens) > 1:
        line_tokens.append("|")
        lines.append(" ".join(line_tokens))
    return "\n".join(lines)


def generate_jianpu_text(score_or_events: ScoreDocument | Iterable[tuple[int | None, float]], key: str = "C") -> str:
    if isinstance(score_or_events, ScoreDocument):
        events = _flatten_sections(score_or_events)
        key = score_or_events.meta.key
    else:
        events = list(score_or_events)
    tonic_pc = note_name_to_midi(f"{key}4") % 12 if key else 0
    tokens = []
    for pitch, duration in events:
        if pitch is None:
            tokens.append(f"0/{format_beats(duration)}")
            continue
        relative = (pitch % 12 - tonic_pc) % 12
        jianpu = SEMITONE_TO_JIANPU.get(relative, "1")
        octave_offset = (pitch // 12) - 5
        if octave_offset > 0:
            jianpu += "'" * octave_offset
        elif octave_offset < 0:
            jianpu += "," * abs(octave_offset)
        tokens.append(f"{jianpu}/{format_beats(duration)}")
    return " ".join(tokens)


def import_midi_project(filepath: str, quantize_step: float = 0.25) -> dict:
    midi_path = Path(filepath)
    if not midi_path.exists():
        raise FileNotFoundError(f"找不到 MIDI 文件：{midi_path}")

    midi_file = mido.MidiFile(str(midi_path))
    track_summaries = []
    for index, track in enumerate(midi_file.tracks):
        summary = _collect_track_analysis(track, midi_file.ticks_per_beat, index)
        if summary["notes_count"] > 0:
            track_summaries.append(summary)

    if not track_summaries:
        raise ValueError("该 MIDI 文件中没有找到可解析的音符轨道。")

    selected = max(track_summaries, key=lambda item: item["melody_score"])
    melody_body = _events_to_code_text(selected["note_events"], midi_file.ticks_per_beat, quantize_step=quantize_step)
    melody_code_text = (
        f"@key={DEFAULT_META['key']}\n"
        f"@mode={DEFAULT_META['mode']}\n"
        f"@meter={DEFAULT_META['meter']}\n"
        f"@tempo={DEFAULT_META['tempo']}\n"
        f"@style={DEFAULT_META['style']}\n"
        f"@main={DEFAULT_META['main']}\n\n"
        f"# Imported 主旋律提取\n{melody_body}"
    )

    display_summaries = []
    for summary in track_summaries:
        display_summaries.append(
            {
                "track_index": summary["track_index"],
                "channels": summary["channels"],
                "programs": summary["programs"],
                "notes_count": summary["notes_count"],
                "range_text": summary["range_text"],
                "average_pitch": summary["average_pitch"],
                "single_line_score": summary["single_line_score"],
                "is_drum_track": summary["is_drum_track"],
            }
        )

    return {
        "melody_code_text": melody_code_text,
        "selected_melody_track": selected["track_index"],
        "track_summaries": display_summaries,
        "stem_suggestion": "melody",
        "midi_type": midi_file.type,
        "ticks_per_beat": midi_file.ticks_per_beat,
        "jianpu_text": "",
        "musicxml_path": None,
        "staff_preview_path": None,
        "multi_track_summary": f"共分析 {len(track_summaries)} 条有效轨道，已自动选择 Track {selected['track_index']} 作为主旋律。",
    }


def import_midi_to_text(filepath: str, quantize_step: float = 0.25) -> str:
    return import_midi_project(filepath, quantize_step=quantize_step)["melody_code_text"]


def _resolve_executable(candidates: list[str], label: str) -> str:
    for candidate in candidates:
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
        candidate_path = Path(candidate)
        if candidate_path.exists():
            return str(candidate_path.resolve())
    raise FileNotFoundError(f"找不到 {label} 可执行文件，请确认已安装或放置到项目工具目录。")


def resolve_soundfont_path(sf2_path: str | None = None) -> Path:
    candidates = []
    if sf2_path:
        candidates.append(Path(sf2_path))
    candidates.extend(
        [
            Path(PRIMARY_SOUNDFONT_PATH),
            Path("soundfonts/GeneralUserGS_full.sf2"),
            Path(LEGACY_SOUNDFONT_PATH),
            Path("default.sf2"),
        ]
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    searched = ", ".join(str(path) for path in candidates)
    raise FileNotFoundError(f"找不到可用的 SoundFont 文件，已检查：{searched}")


def get_soundfont_display_name(sf2_path: str | None = None) -> str:
    name = resolve_soundfont_path(sf2_path).name.lower()
    if name.startswith("generalusergs"):
        return "GeneralUser GS"
    if name.startswith("legacy_preview") or name == "default.sf2":
        return "Legacy Preview SF2"
    return resolve_soundfont_path(sf2_path).name


def resolve_ffmpeg_path() -> str:
    return _resolve_executable(DEFAULT_FFMPEG_CANDIDATES, "ffmpeg")


def _ascii_safe_name(value: str, fallback: str = "file") -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_text).strip("._-")
    return cleaned or fallback


def _append_render_log(entry: dict):
    RENDER_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with RENDER_LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _run_fluidsynth_command(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _render_via_ascii_temp(
    fluidsynth_executable: str,
    soundfont_path: Path,
    midi_path: Path,
    wav_path: Path,
    primary_command: list[str],
    primary_result: subprocess.CompletedProcess,
):
    safe_tmp_dir = RENDER_TMP_DIR.resolve()
    safe_tmp_dir.mkdir(parents=True, exist_ok=True)
    temp_base = f"{_ascii_safe_name(midi_path.stem, 'midi')}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{next(tempfile._get_candidate_names())}"
    safe_midi = safe_tmp_dir / f"{temp_base}.mid"
    safe_tmp_wav = safe_tmp_dir / f"{temp_base}.render_tmp.wav"
    shutil.copy2(midi_path, safe_midi)
    retry_command = [
        fluidsynth_executable,
        "-ni",
        str(soundfont_path),
        str(safe_midi),
        "-F",
        str(safe_tmp_wav),
        "-r",
        "44100",
    ]
    retry_result = _run_fluidsynth_command(retry_command)
    retry_stderr = (retry_result.stderr or "").strip()
    retry_stdout = (retry_result.stdout or "").strip()
    if retry_result.returncode != 0 and "No midi file specified" in f"{retry_stderr}\n{retry_stdout}":
        retry_command = [
            fluidsynth_executable,
            "-ni",
            "-F",
            str(safe_tmp_wav),
            "-r",
            "44100",
            str(soundfont_path),
            str(safe_midi),
        ]
        retry_result = _run_fluidsynth_command(retry_command)
        retry_stderr = (retry_result.stderr or "").strip()
        retry_stdout = (retry_result.stdout or "").strip()
    if retry_result.returncode == 0 and safe_tmp_wav.exists() and safe_tmp_wav.stat().st_size > 44:
        safe_tmp_wav.replace(wav_path)
        try:
            safe_midi.unlink(missing_ok=True)
        except Exception:
            pass
        return wav_path
    _append_render_log(
        {
            "time": datetime.now().isoformat(),
            "midi": str(midi_path),
            "wav": str(wav_path),
            "primary_command": primary_command,
            "primary_returncode": primary_result.returncode,
            "primary_stderr": (primary_result.stderr or "").strip(),
            "primary_stdout": (primary_result.stdout or "").strip(),
            "retry_command": retry_command,
            "retry_returncode": retry_result.returncode,
            "retry_stderr": retry_stderr,
            "retry_stdout": retry_stdout,
        }
    )
    raise RuntimeError(f"音频渲染失败，请检查音源或外部渲染器配置。详细日志已写入 {RENDER_LOG_PATH}。")


def render_midi_to_wav(midi_filename: str, wav_filename: str, sf2_path: str = SOUNDFONT_PATH):
    midi_path = Path(midi_filename).resolve()
    wav_path = Path(wav_filename).resolve()
    temp_wav_path = wav_path.with_name(f"{wav_path.stem}.render_tmp.wav")
    soundfont_path = resolve_soundfont_path(sf2_path)
    if not str(midi_filename).strip():
        raise FileNotFoundError("?????? MIDI ?????")
    if not midi_path.exists():
        raise FileNotFoundError(f"??????? MIDI ???{midi_path}")
    if midi_path.stat().st_size == 0:
        raise RuntimeError(f"MIDI ??????????{midi_path}")

    fluidsynth_executable = _resolve_executable(DEFAULT_FLUIDSYNTH_CANDIDATES, "fluidsynth")
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    if temp_wav_path.exists():
        temp_wav_path.unlink()

    primary_command = [
        fluidsynth_executable,
        "-ni",
        str(soundfont_path),
        str(midi_path),
        "-F",
        str(temp_wav_path),
        "-r",
        "44100",
    ]
    fallback_command = [
        fluidsynth_executable,
        "-ni",
        "-F",
        str(temp_wav_path),
        "-r",
        "44100",
        str(soundfont_path),
        str(midi_path),
    ]

    result = _run_fluidsynth_command(primary_command)
    stderr = (result.stderr or "").strip()
    stdout = (result.stdout or "").strip()
    if result.returncode != 0 and "No midi file specified" in f"{stderr}\n{stdout}":
        result = _run_fluidsynth_command(fallback_command)
        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()

    if result.returncode != 0 or not temp_wav_path.exists() or temp_wav_path.stat().st_size <= 44:
        return _render_via_ascii_temp(fluidsynth_executable, soundfont_path, midi_path, wav_path, primary_command, result)

    try:
        temp_wav_path.replace(wav_path)
    except PermissionError as exc:
        raise RuntimeError(f"WAV ????????????{wav_path}") from exc
    if wav_path.stat().st_mtime + 1e-6 < midi_path.stat().st_mtime:
        raise RuntimeError(f"??? WAV ???? MIDI??????????{wav_path}")
    return wav_path

def _convert_wav_with_ffmpeg(source_wav: Path, target_path: Path, fmt: str):
    ffmpeg_executable = resolve_ffmpeg_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "flac":
        command = [ffmpeg_executable, "-y", "-i", str(source_wav), "-c:a", "flac", str(target_path)]
    elif fmt == "mp3":
        command = [ffmpeg_executable, "-y", "-i", str(source_wav), "-codec:a", "libmp3lame", "-qscale:a", "2", str(target_path)]
    else:
        raise ValueError(f"不支持的音频导出格式：{fmt}")
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()
        raise RuntimeError(stderr or stdout or f"ffmpeg 转码失败：{fmt}")


def export_audio_mix(
    midi_filename: str,
    output_basename: str,
    formats: tuple[str, ...] = ("wav", "flac", "mp3"),
    soundfont_path: str | None = None,
) -> dict[str, Path]:
    base_path = Path(output_basename)
    base_path.parent.mkdir(parents=True, exist_ok=True)
    exported: dict[str, Path] = {}

    wav_path = base_path.with_suffix(".wav")
    render_midi_to_wav(midi_filename, str(wav_path), soundfont_path or SOUNDFONT_PATH)
    exported["wav"] = wav_path.resolve()

    for fmt in formats:
        lower = fmt.lower()
        if lower == "wav":
            continue
        target = base_path.with_suffix(f".{lower}")
        _convert_wav_with_ffmpeg(wav_path, target, lower)
        exported[lower] = target.resolve()
    return exported


def _filtered_track(track: mido.MidiTrack, keep_notes: bool) -> mido.MidiTrack:
    new_track = mido.MidiTrack()
    carry = 0
    for msg in track:
        if keep_notes:
            new_track.append(msg.copy(time=msg.time + carry))
            carry = 0
            continue
        if msg.is_meta:
            new_track.append(msg.copy(time=msg.time + carry))
            carry = 0
        else:
            carry += msg.time
    return new_track


def _write_filtered_midi(source_midi: Path, target_midi: Path, active_track_index: int):
    midi_file = mido.MidiFile(str(source_midi))
    new_midi = mido.MidiFile(type=midi_file.type, ticks_per_beat=midi_file.ticks_per_beat)
    for index, track in enumerate(midi_file.tracks):
        new_midi.tracks.append(_filtered_track(track, keep_notes=index == active_track_index))
    target_midi.parent.mkdir(parents=True, exist_ok=True)
    new_midi.save(str(target_midi))


def render_stem_wavs(midi_filename: str, output_dir: str, soundfont_path: str | None = None) -> dict[str, Path]:
    midi_path = Path(midi_filename).resolve()
    if not midi_path.exists():
        raise FileNotFoundError(f"找不到 MIDI 文件：{midi_path}")

    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    stem_wavs = {}
    mix_wav = out_dir / "mix.wav"
    render_midi_to_wav(str(midi_path), str(mix_wav), soundfont_path or SOUNDFONT_PATH)
    stem_wavs["mix"] = mix_wav

    for stem_name, track_index in STEM_TRACK_MAP.items():
        stem_midi = out_dir / f"{stem_name}.mid"
        stem_wav = out_dir / f"{stem_name}.wav"
        _write_filtered_midi(midi_path, stem_midi, track_index)
        render_midi_to_wav(str(stem_midi), str(stem_wav), soundfont_path or SOUNDFONT_PATH)
        stem_wavs[stem_name] = stem_wav

    return stem_wavs


def _analyze_wav_frames(wav_path: Path, bands: int = DEFAULT_SPECTRUM_BANDS, frame_ms: int = DEFAULT_FRAME_MS) -> list[list[float]]:
    import wave

    with wave.open(str(wav_path), "rb") as wav_file:
        sample_rate = wav_file.getframerate()
        sample_width = wav_file.getsampwidth()
        channels = wav_file.getnchannels()
        raw_frames = wav_file.readframes(wav_file.getnframes())

    if sample_width != 2:
        raise ValueError("当前频谱分析仅支持 16-bit PCM WAV。")

    audio = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32)
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if audio.size == 0:
        return [[0.0] * bands]

    audio /= max(1.0, np.max(np.abs(audio)))
    window_size = 2048
    hop_size = max(512, int(sample_rate * frame_ms / 1000.0))
    window = np.hanning(window_size)

    frames = []
    limit = max(1, len(audio) - window_size)
    for start in range(0, limit, hop_size):
        segment = audio[start:start + window_size]
        if len(segment) < window_size:
            segment = np.pad(segment, (0, window_size - len(segment)))
        spectrum = np.abs(np.fft.rfft(segment * window))
        useful = spectrum[1:513]
        band_slices = np.array_split(useful, bands)
        levels = [float(np.sqrt(np.mean(band ** 2))) if band.size else 0.0 for band in band_slices]
        max_level = max(levels) if levels else 1.0
        frames.append([level / max_level if max_level > 0 else 0.0 for level in levels])
    return frames or [[0.0] * bands]


def build_stem_fft_cache(stem_wav_map: dict[str, Path]) -> dict[str, list[list[float]]]:
    cache = {}
    for stem_name, wav_path in stem_wav_map.items():
        cache[stem_name] = _analyze_wav_frames(Path(wav_path))
    return cache


def export_smart_harmonized_midi(
    melody_score,
    output_path=DEFAULT_OUTPUT,
    bpm=None,
    beats_per_measure=4,
    melody_volume=DEFAULT_VOLUME,
    chord_volume=80,
    style="流行摇滚 (Pop Rock)",
    instrument="原声大钢琴",
):
    _ = melody_volume
    _ = chord_volume
    melody_text = " ".join(f"{(note if note is not None else 'REST')}:{format_beats(duration)}" for note, duration in melody_score)
    return export_full_band_midi(
        melody_text=melody_text,
        style=style,
        main_instrument=instrument,
        filename=output_path,
        beats_per_measure=beats_per_measure,
        bpm=bpm,
    )
