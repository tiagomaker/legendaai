"""Group timed words into readable caption cues.

The segmenter is greedy and deterministic. A new cue starts when adding the next word
would:

* exceed the character budget (``max_chars`` per line × ``max_lines``),
* exceed ``max_words`` or ``max_duration``,
* follow a pause longer than ``pause_threshold``,
* follow sentence-ending punctuation (``. ? ! …``), or a comma/semicolon once the cue
  is already reasonably full.

Each cue's words are then split into balanced lines (minimum raggedness, slightly
bottom-heavy), and timings are smoothed: a short ``linger`` after the last word,
a guaranteed ``min_gap`` between cues and a minimum on-screen duration.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from legendaai.errors import PresetError
from legendaai.models import Cue, Word

_HARD_STOPS = (".", "?", "!", "…", '?"', '!"', '."', "?”", "!”", ".”")
_SOFT_STOPS = (",", ";", ":", "—", "–")


@dataclass(frozen=True)
class Layout:
    """How words are grouped into cues. All durations in seconds."""

    max_chars: int = 18
    max_lines: int = 1
    max_words: int = 0  # 0 = unlimited
    max_duration: float = 2.5
    min_duration: float = 0.5
    pause_threshold: float = 0.6
    linger: float = 0.25
    min_gap: float = 0.04

    def __post_init__(self) -> None:
        if self.max_chars < 4:
            raise PresetError("layout.max_chars must be >= 4")
        if not 1 <= self.max_lines <= 4:
            raise PresetError("layout.max_lines must be between 1 and 4")
        if self.max_words < 0:
            raise PresetError("layout.max_words must be >= 0 (0 = unlimited)")
        if self.max_duration <= 0:
            raise PresetError("layout.max_duration must be > 0")
        for name in ("min_duration", "pause_threshold", "linger", "min_gap"):
            if getattr(self, name) < 0:
                raise PresetError(f"layout.{name} must be >= 0")


def _text_len(words: Sequence[Word]) -> int:
    return sum(len(w.text) for w in words) + max(len(words) - 1, 0)


def _ends_with(word: Word, stops: tuple[str, ...]) -> bool:
    return word.text.rstrip().endswith(stops)


def fits(words: Sequence[Word], max_chars: int, max_lines: int) -> bool:
    """True if ``words`` can be wrapped into ``max_lines`` lines of ``max_chars``.

    A single word longer than ``max_chars`` is accepted on its own line (there is no
    better option), so a cue is never empty.
    """
    lines, current = 1, -1
    for w in words:
        size = len(w.text)
        if current < 0:
            current = size
        elif current + 1 + size <= max_chars:
            current += 1 + size
        else:
            lines += 1
            current = size
        if lines > max_lines:
            return False
    return True


def split_lines(words: Sequence[Word], max_chars: int, max_lines: int) -> list[list[Word]]:
    """Split ``words`` into at most ``max_lines`` visually balanced lines.

    Uses dynamic programming to minimise the sum of squared slack (classic
    minimum-raggedness), with a small bias that prefers a longer bottom line —
    the conventional "pyramid" shape for subtitles.
    """
    n = len(words)
    if n == 0:
        return []
    if max_lines == 1 or _text_len(words) <= max_chars:
        return [list(words)]

    # Fewest lines that can hold the text; balancing across more lines than needed
    # just produces needlessly short lines.
    k_min = next((k for k in range(1, max_lines + 1) if fits(words, max_chars, k)), max_lines)
    inf = float("inf")
    # cost[k][i]: best cost for the first i words using exactly k lines
    cost = [[inf] * (n + 1) for _ in range(k_min + 1)]
    back = [[0] * (n + 1) for _ in range(k_min + 1)]
    cost[0][0] = 0.0
    for k in range(1, k_min + 1):
        for i in range(1, n + 1):
            for j in range(k - 1, i):
                if cost[k - 1][j] == inf:
                    continue
                length = _text_len(words[j:i])
                over = max(0, length - max_chars)
                slack = max(0, max_chars - length)
                # Overflow is only tolerated for a single over-long word.
                penalty = over * 1000 if i - j > 1 else over
                bias = 0.5 * length if k < k_min else 0.0  # nudge text to lower lines
                c = cost[k - 1][j] + slack * slack + penalty + bias
                if c < cost[k][i]:
                    cost[k][i] = c
                    back[k][i] = j
    lines: list[list[Word]] = []
    i = n
    for k in range(k_min, 0, -1):
        j = back[k][i]
        lines.append(list(words[j:i]))
        i = j
    lines.reverse()
    return [line for line in lines if line]


def group_words(words: Sequence[Word], layout: Layout) -> list[list[Word]]:
    """Greedy grouping of words into cue-sized chunks (see module docstring)."""
    groups: list[list[Word]] = []
    current: list[Word] = []
    capacity = layout.max_chars * layout.max_lines
    for w in words:
        if current:
            prev = current[-1]
            candidate = [*current, w]
            brk = (
                w.start - prev.end > layout.pause_threshold
                or not fits(candidate, layout.max_chars, layout.max_lines)
                or (layout.max_words and len(candidate) > layout.max_words)
                or w.end - current[0].start > layout.max_duration
                or _ends_with(prev, _HARD_STOPS)
                or (_ends_with(prev, _SOFT_STOPS) and _text_len(current) >= capacity * 0.5)
            )
            if brk:
                groups.append(current)
                current = []
        current.append(w)
    if current:
        groups.append(current)
    return groups


def segment(
    words: Sequence[Word], layout: Layout, *, total_duration: float | None = None
) -> list[Cue]:
    """Turn words into timed, line-broken :class:`~legendaai.models.Cue` objects."""
    groups = group_words(words, layout)
    cues: list[Cue] = []
    for idx, group in enumerate(groups):
        start = group[0].start
        end = group[-1].end + layout.linger
        next_start = groups[idx + 1][0].start if idx + 1 < len(groups) else None
        if end - start < layout.min_duration:
            end = start + layout.min_duration
        if next_start is not None:
            end = min(end, next_start - layout.min_gap)
        if total_duration is not None:
            end = min(end, total_duration)
        end = max(end, group[-1].end, start + 0.01)
        lines = split_lines(group, layout.max_chars, layout.max_lines)
        cues.append(Cue(lines=tuple(tuple(line) for line in lines), start=start, end=end))
    return cues
