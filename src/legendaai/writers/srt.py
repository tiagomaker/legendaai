"""SubRip (.srt) writer."""

from __future__ import annotations

from collections.abc import Sequence

from legendaai.models import Cue


def srt_timestamp(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def render_srt(cues: Sequence[Cue]) -> str:
    blocks = []
    for index, cue in enumerate(cues, 1):
        timing = f"{srt_timestamp(cue.start)} --> {srt_timestamp(cue.end)}"
        blocks.append(f"{index}\n{timing}\n{cue.text}\n")
    return "\n".join(blocks)
