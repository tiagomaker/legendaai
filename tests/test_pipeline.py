from __future__ import annotations

from pathlib import Path

import pytest

from legendaai.errors import InputError
from legendaai.ffmpeg import MediaInfo
from legendaai.models import Transcript, Word
from legendaai.pipeline import (
    CaptionOptions,
    caption,
    clean_transcript,
    default_output,
    output_kind,
    render_subtitles,
    write_outputs,
)
from legendaai.postprocess import Censor, Glossary
from legendaai.presets import resolve_preset


@pytest.mark.parametrize(
    ("name", "kind"),
    [("a.srt", "srt"), ("a.VTT", "vtt"), ("a.ass", "ass"), ("a.json", "json"), ("a.mp4", "video")],
)
def test_output_kind(name: str, kind: str) -> None:
    assert output_kind(Path(name)) == kind


def test_output_kind_rejects_unknown() -> None:
    with pytest.raises(InputError, match="Unsupported"):
        output_kind(Path("a.docx"))


def test_default_output() -> None:
    video = MediaInfo(Path("clip.mov"), 1080, 1920, 3.0, True, True)
    audio = MediaInfo(Path("talk.m4a"), None, None, 3.0, False, True)
    assert default_output(Path("clip.mov"), video).name == "clip.captioned.mp4"
    assert default_output(Path("talk.m4a"), audio).name == "talk.srt"


def test_clean_transcript_runs_every_step() -> None:
    raw = Transcript(
        words=(
            Word("o", 0, 0.2),
            Word("pai", 0.2, 0.4),
            Word("tom", 0.4, 0.6),
            Word(",", 0.6, 0.7),
            Word("porra", 0.8, 1.0),
        ),
        language="pt",
    )
    cleaned = clean_transcript(
        raw, Glossary.from_mapping({"pai tom": "Python"}), Censor(frozenset({"porra"}))
    )
    assert cleaned.text == "o Python, p****"


def test_write_outputs_subtitles_and_json(tmp_path: Path, transcript: Transcript) -> None:
    options = CaptionOptions(preset=resolve_preset("shorts"))
    outs = [tmp_path / "out" / f"legenda.{ext}" for ext in ("srt", "vtt", "ass", "json")]
    cues, written = write_outputs(transcript, outs, options, size=(720, 1280))
    assert written == outs
    assert cues
    assert all(p.is_file() and p.stat().st_size > 0 for p in outs)
    assert "PlayResX: 720" in outs[2].read_text("utf-8")
    assert Transcript.load(outs[3]).text == transcript.text


def test_write_outputs_video_requires_source(tmp_path: Path, transcript: Transcript) -> None:
    options = CaptionOptions(preset=resolve_preset("shorts"))
    with pytest.raises(InputError, match="source video"):
        write_outputs(transcript, [tmp_path / "x.mp4"], options)


def test_render_subtitles_unknown_kind() -> None:
    with pytest.raises(InputError):
        render_subtitles("json", [], resolve_preset("shorts"))


def test_caption_missing_input(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="not found"):
        caption(tmp_path / "missing.mp4")
