"""Core data model: timed words, transcripts and caption cues.

Everything here is plain, immutable data so the rest of the pipeline stays pure and
trivially testable without loading a speech model.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from legendaai.errors import InputError

SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class Word:
    """A single recognised word with absolute timestamps in seconds."""

    text: str
    start: float
    end: float
    probability: float = 1.0

    def __post_init__(self) -> None:
        if self.end < self.start:
            object.__setattr__(self, "end", self.start)

    @property
    def duration(self) -> float:
        return self.end - self.start

    def with_text(self, text: str) -> Word:
        return replace(self, text=text)


@dataclass(frozen=True, slots=True)
class Transcript:
    words: tuple[Word, ...]
    language: str | None = None
    duration: float | None = None
    source: str | None = None

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    def with_words(self, words: Iterable[Word]) -> Transcript:
        return replace(self, words=tuple(words))

    # ---- (de)serialisation -------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA_VERSION,
            "language": self.language,
            "duration": self.duration,
            "source": self.source,
            "words": [
                {
                    "text": w.text,
                    "start": round(w.start, 3),
                    "end": round(w.end, 3),
                    "probability": round(w.probability, 4),
                }
                for w in self.words
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transcript:
        try:
            raw_words = data["words"]
            words = tuple(
                Word(
                    text=str(w["text"]).strip(),
                    start=float(w["start"]),
                    end=float(w["end"]),
                    probability=float(w.get("probability", 1.0)),
                )
                for w in raw_words
                if str(w["text"]).strip()
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError(f"Invalid words JSON: {exc}") from exc
        try:
            duration = float(data["duration"]) if data.get("duration") is not None else None
        except (TypeError, ValueError, OverflowError) as exc:
            raise InputError("Invalid words JSON: duration must be numeric") from exc
        return cls(
            words=words,
            language=data.get("language"),
            duration=duration,
            source=data.get("source"),
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", "utf-8")

    @classmethod
    def load(cls, path: Path) -> Transcript:
        try:
            data = json.loads(path.read_text("utf-8-sig"))
        except FileNotFoundError as exc:
            raise InputError(f"File not found: {path}") from exc
        except json.JSONDecodeError as exc:
            raise InputError(f"{path} is not valid JSON: {exc}") from exc
        except UnicodeDecodeError as exc:
            raise InputError(
                f"{path} is not a words.json file (it is not UTF-8 text); "
                "create one with `legendaai transcribe`"
            ) from exc
        except OSError as exc:  # a folder, or a file that cannot be read
            raise InputError(f"Cannot read {path}: {exc.strerror or exc}") from exc
        if not isinstance(data, dict):
            raise InputError(f"{path}: expected a JSON object")
        return cls.from_dict(data)


@dataclass(frozen=True, slots=True)
class Cue:
    """A caption shown on screen: one or more lines of words."""

    lines: tuple[tuple[Word, ...], ...]
    start: float
    end: float
    _flat: tuple[Word, ...] = field(default=(), repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_flat", tuple(w for line in self.lines for w in line))

    @property
    def words(self) -> tuple[Word, ...]:
        return self._flat

    @property
    def text(self) -> str:
        return "\n".join(" ".join(w.text for w in line) for line in self.lines)

    def with_times(self, start: float, end: float) -> Cue:
        return Cue(lines=self.lines, start=start, end=end)


def flatten(lines: Sequence[Sequence[Word]]) -> list[Word]:
    return [w for line in lines for w in line]
