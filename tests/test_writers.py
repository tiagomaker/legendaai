from __future__ import annotations

import re

import pytest

from legendaai.models import Cue, Word
from legendaai.presets import resolve_preset
from legendaai.writers.ass import (
    ass_color,
    ass_override_color,
    ass_time,
    display_text,
    escape_text,
    render_ass,
    to_cs,
)
from legendaai.writers.srt import render_srt, srt_timestamp
from legendaai.writers.vtt import render_vtt, vtt_timestamp

A = Word("Olá,", 0.0, 0.4)
B = Word("mundo", 0.5, 1.0)
C = Word("<tag>", 1.0, 1.4)
CUE = Cue(lines=((A, B),), start=0.0, end=1.2)
CUE2 = Cue(lines=((C,),), start=1.3, end=2.0)


def dialogues(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("Dialogue:")]


@pytest.mark.parametrize(
    ("seconds", "srt", "vtt"),
    [
        (0, "00:00:00,000", "00:00:00.000"),
        (1.2345, "00:00:01,234", "00:00:01.234"),
        (3661.5, "01:01:01,500", "01:01:01.500"),
        (-1, "00:00:00,000", "00:00:00.000"),
    ],
)
def test_timestamps(seconds: float, srt: str, vtt: str) -> None:
    assert srt_timestamp(seconds) == srt
    assert vtt_timestamp(seconds) == vtt


def test_render_srt() -> None:
    out = render_srt([CUE, CUE2])
    assert out.startswith("1\n00:00:00,000 --> 00:00:01,200\nOlá, mundo\n\n2\n")
    assert out.endswith("<tag>\n")


def test_render_vtt_karaoke_and_escaping() -> None:
    out = render_vtt([CUE, CUE2])
    assert out.startswith("WEBVTT")
    assert "Olá, <00:00:00.500>mundo" in out
    assert "&lt;tag&gt;" in out
    plain = render_vtt([CUE], karaoke=False)
    assert "<00:" not in plain


def test_ass_colors() -> None:
    assert ass_color("#FFFFFF") == "&H00FFFFFF"
    assert ass_color("#00000099") == "&H66000000"
    assert ass_color("#112233") == "&H00332211"
    assert ass_override_color("#FFD60A") == "&H0AD6FF&"


def test_ass_time_and_cs() -> None:
    assert to_cs(1.234) == 123
    assert to_cs(-3) == 0
    assert ass_time(366123) == "1:01:01.23"
    assert ass_time(0) == "0:00:00.00"


def test_escape_text_neutralises_override_blocks() -> None:
    assert escape_text("a{\\b1}b") == "a(⧵b1)b"


def test_display_text_applies_casing_and_punctuation() -> None:
    style = resolve_preset("shorts").style
    assert display_text(A, style) == "OLÁ"
    style = resolve_preset("shorts", overrides=["casing=none", "strip_punctuation=false"]).style
    assert display_text(A, style) == "Olá,"


def test_render_ass_header_and_size() -> None:
    preset = resolve_preset("shorts")
    out = render_ass([CUE], preset, size=(720, 1280), title="clip.mp4")
    assert "ScriptType: v4.00+" in out
    assert "PlayResX: 720" in out and "PlayResY: 1280" in out
    assert "Title: clip.mp4" in out
    style = next(line for line in out.splitlines() if line.startswith("Style: Default,"))
    fontsize = int(style.split(",")[2])
    assert fontsize == round(preset.style.font_size * 1280)
    default = render_ass([CUE], preset)
    assert "PlayResX: 1080" in default and "PlayResY: 1920" in default


def test_color_mode_has_one_event_per_word() -> None:
    preset = resolve_preset("shorts", overrides=["highlight=color"])
    events = dialogues(render_ass([CUE], preset))
    assert len(events) == 2
    hl = ass_override_color(preset.style.highlight_color)
    assert f"\\c{hl}" in events[0] and "OLÁ" in events[0]
    assert "\\t(" in events[0]  # pop animation
    # events are contiguous and cover the whole cue
    starts = [e.split(",")[1] for e in events]
    ends = [e.split(",")[2] for e in events]
    assert starts[0] == "0:00:00.00" and ends[-1] == "0:00:01.20"
    assert ends[0] == starts[1]


def test_fill_mode_uses_karaoke_tags() -> None:
    preset = resolve_preset("shorts", overrides=["highlight=fill"])
    events = dialogues(render_ass([CUE], preset))
    assert len(events) == 1
    durations = [int(x) for x in re.findall(r"\\kf(\d+)", events[0])]
    assert len(durations) == 2
    assert sum(durations) <= to_cs(CUE.end) - to_cs(CUE.start)


def test_word_mode_shows_only_active_word() -> None:
    preset = resolve_preset("shorts", overrides=["highlight=word"])
    events = dialogues(render_ass([CUE], preset))
    assert len(events) == 2
    assert "MUNDO" not in events[0] and "MUNDO" in events[1]


def test_word_mode_keeps_zero_length_words() -> None:
    # Whisper sometimes returns words with start == end; they must not vanish.
    words = (
        Word("It", 1.0, 1.0),
        Word("was", 1.0, 1.3),
        Word("hot", 1.3, 1.6),
        Word("today", 1.6, 1.6),
    )
    preset = resolve_preset("pop")
    events = dialogues(render_ass([Cue(lines=(words,), start=1.0, end=1.6)], preset))
    shown = [re.sub(r"\{[^}]*\}", "", e.split(",", 9)[9]) for e in events]
    assert shown == ["IT WAS", "HOT TODAY"]
    assert [e.split(",")[1:3] for e in events] == [
        ["0:00:01.00", "0:00:01.30"],
        ["0:00:01.30", "0:00:01.60"],
    ]


def test_none_mode_and_multiline() -> None:
    preset = resolve_preset("shorts", overrides=["highlight=none", "casing=none"])
    cue = Cue(lines=((A,), (B,)), start=0.0, end=1.0)
    events = dialogues(render_ass([cue], preset))
    assert len(events) == 1
    assert "Olá\\Nmundo" in events[0]


def test_all_presets_render() -> None:
    from legendaai.presets import builtin_names

    for name in builtin_names():
        out = render_ass([CUE, CUE2], resolve_preset(name))
        assert dialogues(out), name
