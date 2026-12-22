"""Caption presets: a :class:`Style` (how captions look) plus a :class:`Layout`
(how words are grouped). Built-in presets live in ``legendaai/data/presets/*.toml``;
any TOML file with the same shape can be passed instead of a name, and individual
fields can be overridden with ``key=value`` strings (``font_size=0.08``,
``layout.max_lines=2``).
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from importlib import resources
from pathlib import Path
from typing import Any

from legendaai.errors import PresetError
from legendaai.segment import Layout
from legendaai.textfile import read_text_file

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

HIGHLIGHT_MODES = ("color", "fill", "word", "none")
ALIGNMENTS = ("bottom", "middle", "top")
BORDER_STYLES = ("outline", "box")
CASINGS = ("none", "upper", "lower")
ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}


def _check_choice(name: str, value: str, choices: tuple[str, ...]) -> None:
    if value not in choices:
        raise PresetError(f"{name}: {value!r} is not one of {', '.join(choices)}")


@dataclass(frozen=True)
class Style:
    """Visual style. Sizes are fractions of the video height (margin_h: of the width)
    so one preset looks the same at 720p and 4K."""

    font: str = "Montserrat"
    bold: bool = True
    italic: bool = False
    font_size: float = 0.065
    primary_color: str = "#FFFFFF"
    highlight_color: str = "#FFD60A"
    outline_color: str = "#000000"
    back_color: str = "#00000099"
    outline: float = 0.005
    shadow: float = 0.002
    border_style: str = "outline"
    alignment: str = "bottom"
    margin_v: float = 0.28
    margin_h: float = 0.08
    letter_spacing: float = 0.0
    casing: str = "upper"
    highlight: str = "color"
    pop_scale: float = 1.12
    pop_ms: int = 110
    fade_ms: int = 60
    strip_punctuation: bool = True

    def __post_init__(self) -> None:
        for name in ("primary_color", "highlight_color", "outline_color", "back_color"):
            value = getattr(self, name)
            if not _COLOR_RE.match(value):
                raise PresetError(f"style.{name}: {value!r} is not #RRGGBB or #RRGGBBAA")
        _check_choice("style.highlight", self.highlight, HIGHLIGHT_MODES)
        _check_choice("style.alignment", self.alignment, ALIGNMENTS)
        _check_choice("style.border_style", self.border_style, BORDER_STYLES)
        _check_choice("style.casing", self.casing, CASINGS)
        if "," in self.font:
            # ASS style lines are comma-separated and have no escaping.
            raise PresetError(f"style.font: {self.font!r} must be one font family, without commas")
        if not 0 < self.font_size < 0.5:
            raise PresetError("style.font_size is a fraction of the video height (0 < x < 0.5)")
        for name in ("outline", "shadow", "margin_v", "margin_h"):
            if not 0 <= getattr(self, name) < 1:
                raise PresetError(f"style.{name} is a fraction (0 <= x < 1)")
        if not 0.5 <= self.pop_scale <= 2:
            raise PresetError("style.pop_scale must be between 0.5 and 2")
        if self.pop_ms < 0 or self.fade_ms < 0:
            raise PresetError("style.pop_ms / style.fade_ms must be >= 0")


@dataclass(frozen=True)
class Preset:
    name: str
    description: str = ""
    aspect: str = "9:16"
    style: Style = field(default_factory=Style)
    layout: Layout = field(default_factory=Layout)

    def __post_init__(self) -> None:
        _check_choice("aspect", self.aspect, tuple(ASPECTS))

    @property
    def default_size(self) -> tuple[int, int]:
        return ASPECTS[self.aspect]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "aspect": self.aspect,
            "style": asdict(self.style),
            "layout": asdict(self.layout),
        }


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _coerce(section: str, key: str, value: Any, default: Any) -> Any:
    """Coerce ``value`` to the type of ``default`` (accepting strings from the CLI)."""
    target = type(default)
    where = f"{section}.{key}"
    if isinstance(value, str) and target is not str:
        text = value.strip()
        if target is bool:
            lowered = text.lower()
            if lowered in {"1", "true", "yes", "on"}:
                return True
            if lowered in {"0", "false", "no", "off"}:
                return False
            raise PresetError(f"{where}: expected true/false, got {value!r}")
        try:
            return target(text)
        except ValueError as exc:
            raise PresetError(f"{where}: expected {target.__name__}, got {value!r}") from exc
    if target is float and isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, target) or (target is not bool and isinstance(value, bool)):
        raise PresetError(f"{where}: expected {target.__name__}, got {value!r}")
    return value


def _merge_section(obj: Any, section: str, data: Mapping[str, Any]) -> Any:
    known = {f.name for f in fields(obj)}
    changes: dict[str, Any] = {}
    for key, value in data.items():
        if key not in known:
            hint = ", ".join(sorted(known))
            raise PresetError(f"unknown {section} key {key!r} (valid: {hint})")
        changes[key] = _coerce(section, key, value, getattr(obj, key))
    try:
        return replace(obj, **changes)
    except TypeError as exc:  # pragma: no cover - guarded by `known`
        raise PresetError(str(exc)) from exc


def merge(preset: Preset, data: Mapping[str, Any]) -> Preset:
    """Return ``preset`` updated with a TOML-shaped mapping
    (``{"style": {...}, "layout": {...}, "description": ...}``)."""
    unknown = set(data) - {"name", "description", "aspect", "style", "layout"}
    if unknown:
        raise PresetError(f"unknown preset keys: {', '.join(sorted(unknown))}")
    style, layout = preset.style, preset.layout
    if "style" in data:
        if not isinstance(data["style"], Mapping):
            raise PresetError("[style] must be a table")
        style = _merge_section(style, "style", data["style"])
    if "layout" in data:
        if not isinstance(data["layout"], Mapping):
            raise PresetError("[layout] must be a table")
        layout = _merge_section(layout, "layout", data["layout"])
    return Preset(
        name=str(data.get("name", preset.name)),
        description=str(data.get("description", preset.description)),
        aspect=str(data.get("aspect", preset.aspect)),
        style=style,
        layout=layout,
    )


def _parse_toml(text: str, origin: str) -> dict[str, Any]:
    try:
        data: dict[str, Any] = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise PresetError(f"{origin}: invalid TOML: {exc}") from exc
    return data


def builtin_names() -> list[str]:
    root = resources.files("legendaai.data.presets")
    return sorted(
        entry.name[: -len(".toml")] for entry in root.iterdir() if entry.name.endswith(".toml")
    )


def load_preset(name_or_path: str | Path) -> Preset:
    """Load a built-in preset by name, or any preset TOML file by path."""
    path = Path(name_or_path)
    name = str(name_or_path)
    # A built-in name wins over a file or folder of the same name in the working
    # directory (a `shorts/` or `youtube/` folder is common next to the clips).
    if path.suffix.lower() == ".toml" or (name not in builtin_names() and path.is_file()):
        try:
            text = read_text_file(path)
        except FileNotFoundError as exc:
            raise PresetError(f"preset file not found: {path}") from exc
        return merge(Preset(name=path.stem), _parse_toml(text, str(path)))
    if name not in builtin_names():
        raise PresetError(
            f"unknown preset {name!r}. Available: {', '.join(builtin_names())} "
            "(or pass a path to a .toml file)"
        )
    text = resources.files("legendaai.data.presets").joinpath(f"{name}.toml").read_text("utf-8")
    return merge(Preset(name=name), _parse_toml(text, f"preset {name}"))


def list_presets() -> list[Preset]:
    return [load_preset(name) for name in builtin_names()]


def apply_style_file(preset: Preset, path: Path) -> Preset:
    try:
        text = read_text_file(path)
    except FileNotFoundError as exc:
        raise PresetError(f"style file not found: {path}") from exc
    return merge(preset, _parse_toml(text, str(path)))


_STYLE_KEYS = {f.name for f in fields(Style)}
_LAYOUT_KEYS = {f.name for f in fields(Layout)}


def parse_overrides(items: Iterable[str]) -> dict[str, dict[str, str]]:
    """Parse ``["font_size=0.08", "layout.max_lines=2"]`` into a merge mapping.

    The ``style.`` / ``layout.`` prefix is optional when the key is unambiguous.
    """
    out: dict[str, dict[str, str]] = {}
    for item in items:
        key, sep, value = item.partition("=")
        key = key.strip()
        if not sep or not key:
            raise PresetError(f"override {item!r} must look like key=value")
        section, dot, field_name = key.partition(".")
        if not dot:
            field_name = section
            if field_name in _STYLE_KEYS:
                section = "style"
            elif field_name in _LAYOUT_KEYS:
                section = "layout"
            else:
                raise PresetError(f"unknown setting {field_name!r}")
        if section not in {"style", "layout"}:
            raise PresetError(f"override section must be style or layout, got {section!r}")
        out.setdefault(section, {})[field_name] = value
    return out


def resolve_preset(
    name_or_path: str | Path = "shorts",
    *,
    style_file: Path | None = None,
    overrides: Iterable[str] = (),
) -> Preset:
    """Preset -> optional style file -> ``key=value`` overrides, in that order."""
    preset = load_preset(name_or_path)
    if style_file is not None:
        preset = apply_style_file(preset, style_file)
    parsed = parse_overrides(overrides)
    if parsed:
        preset = merge(preset, parsed)
    return preset
