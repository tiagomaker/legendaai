"""WebVTT (.vtt) writer, optionally with inline per-word timestamps (karaoke)."""

from __future__ import annotations

from collections.abc import Sequence

from legendaai.models import Cue


def vtt_timestamp(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_vtt(cues: Sequence[Cue], *, karaoke: bool = True) -> str:
    """Render WebVTT. With ``karaoke`` every word after the first carries a
    ``<hh:mm:ss.mmm>`` timestamp so players can style past/future words."""
    out = ["WEBVTT", ""]
    for cue in cues:
        out.append(f"{vtt_timestamp(cue.start)} --> {vtt_timestamp(cue.end)}")
        first = True
        for line in cue.lines:
            parts = []
            for word in line:
                text = _escape(word.text)
                inside = cue.start < word.start < cue.end
                if karaoke and not first and inside:
                    text = f"<{vtt_timestamp(word.start)}>{text}"
                parts.append(text)
                first = False
            out.append(" ".join(parts))
        out.append("")
    return "\n".join(out)
