"""Reading the text files users write by hand (glossaries, word lists, presets)."""

from __future__ import annotations

from pathlib import Path

from legendaai.errors import InputError


def read_text_file(path: Path) -> str:
    """Read UTF-8 text, dropping the BOM some Windows editors put at the start."""
    try:
        return path.read_text("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(f"{path} is not UTF-8 text; save it as UTF-8 and try again") from exc
