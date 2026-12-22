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
    refuse_overwrite,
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


def test_write_outputs_sizes_ass_from_video(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, transcript: Transcript
) -> None:
    # `render --video clip.mp4 -o out.ass` (no burn) must still size the .ass to the video.
    video = tmp_path / "wide.mp4"
    monkeypatch.setattr(
        "legendaai.pipeline.probe", lambda path: MediaInfo(path, 640, 360, 6.0, True, True)
    )
    options = CaptionOptions(preset=resolve_preset("shorts"))
    out = tmp_path / "out.ass"
    write_outputs(transcript, [out], options, video=video)
    text = out.read_text("utf-8")
    assert "PlayResX: 640" in text and "PlayResY: 360" in text
    # an explicit size still wins
    write_outputs(transcript, [out], options, video=video, size=(720, 1280))
    assert "PlayResX: 720" in out.read_text("utf-8")


def test_caption_rejects_video_output_for_audio_before_transcribing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "talk.m4a"
    source.write_bytes(b"\x00")
    monkeypatch.setattr(
        "legendaai.pipeline.probe", lambda path: MediaInfo(path, None, None, 3.0, False, True)
    )

    def no_transcribe(*args: object, **kwargs: object) -> Transcript:
        raise AssertionError("transcribed before validating the outputs")

    monkeypatch.setattr("legendaai.pipeline.transcribe", no_transcribe)
    with pytest.raises(InputError, match="no video stream"):
        caption(source, [tmp_path / "out.mp4"])


def test_render_subtitles_unknown_kind() -> None:
    with pytest.raises(InputError):
        render_subtitles("json", [], resolve_preset("shorts"))


def test_caption_missing_input(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="not found"):
        caption(tmp_path / "missing.mp4")


def test_refuse_overwrite_sees_through_links(tmp_path: Path) -> None:
    words, link = tmp_path / "words.json", tmp_path / "link.json"
    words.write_text("{}", encoding="utf-8")
    link.hardlink_to(words)
    with pytest.raises(InputError, match=r"input file words\.json"):
        refuse_overwrite([tmp_path / "new.srt", link], None, words)
    refuse_overwrite([tmp_path / "new.srt"], None, words, tmp_path / "missing.mp4")
