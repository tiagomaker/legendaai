from __future__ import annotations

import json
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from legendaai import __version__
from legendaai.cli import _errors, app
from legendaai.errors import InputError
from legendaai.models import Transcript

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_presets_table() -> None:
    result = runner.invoke(app, ["presets"])
    assert result.exit_code == 0
    assert "shorts" in result.output and "karaoke" in result.output


def test_presets_show() -> None:
    result = runner.invoke(app, ["presets", "--show", "shorts"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["name"] == "shorts"
    assert "highlight_color" in data["style"]


def test_presets_show_unknown() -> None:
    result = runner.invoke(app, ["presets", "--show", "nope"])
    assert result.exit_code == 1
    assert "error" in result.output


def test_render_words_json(tmp_path: Path, transcript: Transcript) -> None:
    words = tmp_path / "words.json"
    transcript.save(words)
    srt, ass = tmp_path / "out.srt", tmp_path / "out.ass"
    result = runner.invoke(
        app,
        [
            "render",
            str(words),
            "-o",
            str(srt),
            "-o",
            str(ass),
            "-p",
            "karaoke",
            "--size",
            "1920x1080",
            "--set",
            "highlight_color=#00E5FF",
            "--censor",
        ],
    )
    assert result.exit_code == 0, result.output
    assert srt.read_text("utf-8").startswith("1\n")
    assert "PlayResX: 1920" in ass.read_text("utf-8")


def test_render_does_not_overwrite_what_it_reads(tmp_path: Path, transcript: Transcript) -> None:
    words, video = tmp_path / "words.json", tmp_path / "clip.mp4"
    transcript.save(words)
    video.write_bytes(b"video")
    before = words.read_bytes()
    for args in (
        ["-o", str(words), "--censor"],
        ["-o", str(tmp_path / "x.srt"), "-o", str(tmp_path / "sub" / ".." / "words.json")],
        ["-o", str(video), "--video", str(video)],
    ):
        (tmp_path / "sub").mkdir(exist_ok=True)
        result = runner.invoke(app, ["render", str(words), *args])
        assert result.exit_code == 1, args
        assert "Refusing to overwrite the input file" in result.output
    assert words.read_bytes() == before
    assert video.read_bytes() == b"video"
    assert not (tmp_path / "x.srt").exists()


def test_transcribe_does_not_overwrite_its_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transcript: Transcript
) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr("legendaai.cli.transcribe", lambda *a, **k: transcript)
    result = runner.invoke(app, ["transcribe", str(video), "-o", str(video)])
    assert result.exit_code == 1
    assert "Refusing to overwrite the input file clip.mp4" in result.output
    assert video.read_bytes() == b"video"
    result = runner.invoke(app, ["transcribe", str(video)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "clip.words.json").exists()


def test_render_errors_are_friendly(tmp_path: Path, transcript: Transcript) -> None:
    words = tmp_path / "words.json"
    transcript.save(words)
    result = runner.invoke(app, ["render", str(words), "-o", str(tmp_path / "x.mp4")])
    assert result.exit_code == 1
    assert "source video" in result.output
    result = runner.invoke(
        app, ["render", str(words), "-o", str(tmp_path / "x.srt"), "--size", "big"]
    )
    assert result.exit_code == 1
    result = runner.invoke(
        app, ["render", str(words), "-o", str(tmp_path / "x.srt"), "--set", "bogus=1"]
    )
    assert result.exit_code == 1
    assert "bogus" in result.output


def test_brackets_in_paths_are_not_rich_markup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, transcript: Transcript
) -> None:
    # yt-dlp names files "Title [id].mp4"; rich used to swallow the "[id]" part.
    monkeypatch.chdir(tmp_path)
    transcript.save(Path("words.json"))
    result = runner.invoke(app, ["render", "words.json", "-o", "out [final].srt"])
    assert result.exit_code == 0, result.output
    assert "out [final].srt" in result.output
    result = runner.invoke(app, ["render", "nope [draft].json", "-o", "x.srt"])
    assert result.exit_code == 1
    assert "File not found: nope [draft].json" in result.output
    # "[/...]" looked like a closing tag and crashed with MarkupError
    result = runner.invoke(app, ["render", "a[/b].json", "-o", "x.srt"])
    assert result.exit_code == 1
    assert "File not found" in result.output


def test_render_rejects_a_video_as_words_json(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42\xde\xad\xbe\xef")
    result = runner.invoke(app, ["render", str(video), "-o", str(tmp_path / "x.srt")])
    assert result.exit_code == 1
    assert "error" in result.output and "words.json" in result.output


def test_render_rejects_a_folder_as_words_json(tmp_path: Path) -> None:
    result = runner.invoke(app, ["render", str(tmp_path), "-o", str(tmp_path / "x.srt")])
    assert result.exit_code == 1
    assert "error: Cannot read" in result.output


def test_error_text_is_printed_as_it_is(capsys: pytest.CaptureFixture[str]) -> None:
    # A trailing backslash came out doubled, and a long message was cut at 80 columns.
    long = "File not found: " + "a folder with a long name/" * 5 + "words.json"
    for message in ("File not found: clips\\", long):
        with pytest.raises(typer.Exit), _errors():
            raise InputError(message)
        assert capsys.readouterr().err == f"error: {message}\n"
