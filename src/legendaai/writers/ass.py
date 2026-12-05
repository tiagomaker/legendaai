"""Advanced SubStation Alpha (.ass) writer — the format that carries the animation.

Highlight modes
---------------
``color``  one event per word: the whole cue stays on screen and the active word
           switches to ``highlight_color`` with a short scale "pop".
``fill``   one event per cue using ``\\kf`` karaoke tags: words fill from the base
           color to the highlight color as they are spoken.
``word``   one event per word showing only that word, bouncing in (``pop`` preset).
``none``   one plain event per cue.

All event boundaries are computed in integer centiseconds, so consecutive events of
the same cue share exact boundaries and never flicker or overlap.
"""

from __future__ import annotations

from collections.abc import Sequence

from legendaai import __version__
from legendaai.models import Cue, Word
from legendaai.postprocess import apply_casing, strip_soft_punctuation
from legendaai.presets import Preset, Style

_ALIGN = {"bottom": 2, "middle": 5, "top": 8}

_STYLE_FORMAT = (
    "Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
    "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
    "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
)
_EVENT_FORMAT = "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


# ---------------------------------------------------------------------------
# Primitives
# ---------------------------------------------------------------------------


def _rgba(hex_color: str) -> tuple[int, int, int, int]:
    value = hex_color.lstrip("#")
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    a = int(value[6:8], 16) if len(value) == 8 else 255
    return r, g, b, a


def ass_color(hex_color: str) -> str:
    """``#RRGGBB[AA]`` (AA = opacity) -> ``&HAABBGGRR`` (AA = transparency)."""
    r, g, b, a = _rgba(hex_color)
    return f"&H{255 - a:02X}{b:02X}{g:02X}{r:02X}"


def ass_override_color(hex_color: str) -> str:
    """Color for a ``\\c`` override tag: ``&HBBGGRR&``."""
    r, g, b, _ = _rgba(hex_color)
    return f"&H{b:02X}{g:02X}{r:02X}&"


def to_cs(seconds: float) -> int:
    return max(0, round(seconds * 100))


def ass_time(cs: int) -> str:
    hours, cs = divmod(cs, 360_000)
    minutes, cs = divmod(cs, 6_000)
    secs, cs = divmod(cs, 100)
    return f"{hours:d}:{minutes:02d}:{secs:02d}.{cs:02d}"


def escape_text(text: str) -> str:
    """Neutralise characters that ASS would interpret as markup."""
    return text.replace("\\", "⧵").replace("{", "(").replace("}", ")")


def display_text(word: Word, style: Style) -> str:
    text = word.text
    if style.strip_punctuation:
        text = strip_soft_punctuation(text)
    return escape_text(apply_casing(text, style.casing))


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _style_line(style: Style, width: int, height: int) -> str:
    if style.highlight == "fill":
        # \kf fills from SecondaryColour (not yet sung) to PrimaryColour (sung).
        primary, secondary = style.highlight_color, style.primary_color
    else:
        primary, secondary = style.primary_color, style.highlight_color
    if style.border_style == "box":
        border_style, outline_color = 3, style.back_color
    else:
        border_style, outline_color = 1, style.outline_color

    def px(fraction: float, base: int) -> str:
        return f"{fraction * base:.1f}".rstrip("0").rstrip(".") or "0"

    values = [
        "Default",
        style.font,
        str(max(1, round(style.font_size * height))),
        ass_color(primary),
        ass_color(secondary),
        ass_color(outline_color),
        ass_color(style.back_color),
        "-1" if style.bold else "0",
        "-1" if style.italic else "0",
        "0",
        "0",
        "100",
        "100",
        px(style.letter_spacing, height),
        "0",
        str(border_style),
        px(style.outline, height),
        px(style.shadow, height),
        str(_ALIGN[style.alignment]),
        str(round(style.margin_h * width)),
        str(round(style.margin_h * width)),
        str(round(style.margin_v * height)),
        "1",
    ]
    return "Style: " + ",".join(values)


def _dialogue(start_cs: int, end_cs: int, text: str) -> str:
    return f"Dialogue: 0,{ass_time(start_cs)},{ass_time(end_cs)},Default,,0,0,0,,{text}"


def _fade(style: Style, fade_in: bool, fade_out: bool) -> str:
    if style.fade_ms <= 0 or not (fade_in or fade_out):
        return ""
    return f"\\fad({style.fade_ms if fade_in else 0},{style.fade_ms if fade_out else 0})"


def _pop(style: Style) -> str:
    if style.pop_scale == 1 or style.pop_ms <= 0:
        return ""
    pct = round(style.pop_scale * 100)
    return f"\\fscx{pct}\\fscy{pct}\\t(0,{style.pop_ms},\\fscx100\\fscy100)"


def _word_boundaries(cue: Cue) -> list[int]:
    """Centisecond start of every word, clamped into the cue and monotonic,
    followed by the cue end. ``b[0]`` is always the cue start."""
    start, end = to_cs(cue.start), to_cs(cue.end)
    bounds = [start]
    for word in cue.words[1:]:
        bounds.append(min(end, max(bounds[-1], to_cs(word.start))))
    bounds.append(end)
    return bounds


def _cue_events(cue: Cue, style: Style) -> list[str]:
    words = cue.words
    if not words:
        return []
    shown = [display_text(w, style) for w in words]
    bounds = _word_boundaries(cue)
    start, end = bounds[0], bounds[-1]
    if end <= start:
        return []

    def joined(render: list[str]) -> str:
        out, i = [], 0
        for line in cue.lines:
            out.append(" ".join(render[i : i + len(line)]))
            i += len(line)
        return "\\N".join(out)

    if style.highlight == "none":
        fade = _fade(style, True, True)
        return [_dialogue(start, end, ("{" + fade + "}" if fade else "") + joined(shown))]

    if style.highlight == "fill":
        last_word_end = min(end, max(bounds[-2], to_cs(words[-1].end)))
        stops = [*bounds[:-1], last_word_end]
        tokens = [
            f"{{\\kf{max(0, stops[i + 1] - stops[i])}}}{text}" for i, text in enumerate(shown)
        ]
        prefix = _fade(style, True, True)
        return [_dialogue(start, end, ("{" + prefix + "}" if prefix else "") + joined(tokens))]

    events = []
    live = [i for i in range(len(words)) if bounds[i + 1] > bounds[i]]
    hl = ass_override_color(style.highlight_color)
    for n, i in enumerate(live):
        fade = _fade(style, n == 0, n == len(live) - 1)
        if style.highlight == "word":
            # Whisper emits zero-length words now and then; with no time slot of their
            # own they ride along with the next word (at the end of a cue, with the
            # previous one) instead of vanishing.
            first = live[n - 1] + 1 if n else 0
            last = i if n < len(live) - 1 else len(words) - 1
            label = " ".join(shown[first : last + 1])
            text = "{" + fade + f"\\c{hl}" + _pop(style) + "}" + label
        else:  # color
            render = list(shown)
            render[i] = "{" + f"\\c{hl}" + _pop(style) + "}" + shown[i] + "{\\r}"
            text = ("{" + fade + "}" if fade else "") + joined(render)
        events.append(_dialogue(bounds[i], bounds[i + 1], text))
    return events


def render_ass(
    cues: Sequence[Cue],
    preset: Preset,
    *,
    size: tuple[int, int] | None = None,
    title: str = "legendaai",
) -> str:
    """Render cues as a complete ``.ass`` document.

    ``size`` should be the video's display resolution; it defaults to the preset's
    aspect ratio (1080x1920 for 9:16). Style sizes scale with it, so the result
    looks identical at any resolution.
    """
    width, height = size or preset.default_size
    style = preset.style
    lines = [
        "[Script Info]",
        f"; Generated by legendaai {__version__} (preset: {preset.name})",
        f"Title: {escape_text(title)}",
        "ScriptType: v4.00+",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "",
        "[V4+ Styles]",
        f"Format: {_STYLE_FORMAT}",
        _style_line(style, width, height),
        "",
        "[Events]",
        f"Format: {_EVENT_FORMAT}",
    ]
    for cue in cues:
        lines.extend(_cue_events(cue, style))
    return "\n".join(lines) + "\n"
