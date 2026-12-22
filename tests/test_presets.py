from __future__ import annotations

from pathlib import Path

import pytest

from legendaai.errors import LegendaError, PresetError
from legendaai.presets import (
    Style,
    builtin_names,
    list_presets,
    load_preset,
    parse_overrides,
    resolve_preset,
)


def test_all_builtins_load() -> None:
    names = builtin_names()
    assert {"shorts", "karaoke", "minimal", "pop", "youtube"} <= set(names)
    for preset in list_presets():
        assert preset.description
        assert preset.to_dict()["style"]["font"]


def test_unknown_preset() -> None:
    with pytest.raises(PresetError, match="Available"):
        load_preset("does-not-exist")


def test_builtin_name_wins_over_same_named_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A `shorts/` folder next to the clips used to crash every command (IsADirectoryError).
    (tmp_path / "shorts").mkdir()
    (tmp_path / "youtube").write_text("not a preset", "utf-8")
    (tmp_path / "clips").mkdir()
    monkeypatch.chdir(tmp_path)
    assert load_preset("shorts").layout.max_words == 4
    assert load_preset("youtube").aspect == "16:9"
    with pytest.raises(PresetError, match="unknown preset"):
        load_preset("clips")


def test_parse_overrides_infers_section() -> None:
    parsed = parse_overrides(["font_size=0.08", "layout.max_lines=2", "max_chars=20"])
    assert parsed == {
        "style": {"font_size": "0.08"},
        "layout": {"max_lines": "2", "max_chars": "20"},
    }


@pytest.mark.parametrize("item", ["noequals", "=1", "bogus=1", "nope.font=1"])
def test_parse_overrides_errors(item: str) -> None:
    with pytest.raises(PresetError):
        parse_overrides([item])


def test_resolve_applies_style_file_then_overrides(tmp_path: Path) -> None:
    style = tmp_path / "brand.toml"
    style.write_text(
        '[style]\nhighlight_color = "#00E5FF"\nfont_size = 0.07\n[layout]\nmax_lines = 2\n',
        "utf-8",
    )
    preset = resolve_preset(
        "shorts", style_file=style, overrides=["font_size=0.09", "bold=false", "max_words=4"]
    )
    assert preset.style.highlight_color == "#00E5FF"
    assert preset.style.font_size == pytest.approx(0.09)
    assert preset.style.bold is False
    assert preset.layout.max_lines == 2
    assert preset.layout.max_words == 4


def test_preset_from_path(tmp_path: Path) -> None:
    path = tmp_path / "mine.toml"
    path.write_text('description = "x"\naspect = "16:9"\n', "utf-8")
    preset = load_preset(path)
    assert preset.name == "mine"
    assert preset.default_size == (1920, 1080)


@pytest.mark.parametrize(
    "overrides",
    [
        ["highlight_color=yellow"],
        ["highlight=blink"],
        ["font_size=0.9"],
        ["font_size=big"],
        ["bold=maybe"],
        ["layout.max_lines=9"],
        ["font=Arial, Bold"],  # would add a column to the comma-separated ASS style line
    ],
)
def test_invalid_values(overrides: list[str]) -> None:
    with pytest.raises((PresetError, ValueError)):
        resolve_preset("shorts", overrides=overrides)


def test_unknown_keys_in_file(tmp_path: Path) -> None:
    path = tmp_path / "typo.toml"
    path.write_text("[style]\nfont_sise = 0.1\n", "utf-8")
    with pytest.raises(PresetError, match="font_sise"):
        load_preset(path)
    path.write_text("colour = 1\n", "utf-8")
    with pytest.raises(PresetError, match="colour"):
        load_preset(path)


def test_preset_files_saved_by_windows_editors(tmp_path: Path) -> None:
    path = tmp_path / "brand.toml"
    path.write_text("[style]\nfont_size = 0.1\n", "utf-8-sig")
    assert load_preset(path).style.font_size == pytest.approx(0.1)
    assert resolve_preset("shorts", style_file=path).style.font_size == pytest.approx(0.1)
    path.write_text("[style]\nfont_size = 0.1\n", "utf-16")
    with pytest.raises(LegendaError, match="save it as UTF-8"):
        load_preset(path)
    with pytest.raises(LegendaError, match="save it as UTF-8"):
        resolve_preset("shorts", style_file=path)


def test_style_accepts_rgba() -> None:
    assert Style(back_color="#11223344").back_color == "#11223344"
