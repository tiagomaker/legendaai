from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from legendaai import __version__
from legendaai.cli import app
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
