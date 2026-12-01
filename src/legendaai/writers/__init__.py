"""Subtitle writers. Each takes a list of cues and returns the file contents as text."""

from __future__ import annotations

from legendaai.writers.ass import render_ass
from legendaai.writers.srt import render_srt
from legendaai.writers.vtt import render_vtt

SUBTITLE_FORMATS = ("srt", "vtt", "ass")

__all__ = ["SUBTITLE_FORMATS", "render_ass", "render_srt", "render_vtt"]
