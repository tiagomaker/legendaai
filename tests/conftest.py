from __future__ import annotations

from collections.abc import Sequence

import pytest

from legendaai.models import Transcript, Word


def make_words(spec: Sequence[tuple[str, float, float]]) -> list[Word]:
    return [Word(text, start, end) for text, start, end in spec]


def evenly(text: str, start: float = 0.0, step: float = 0.3, gap: float = 0.0) -> list[Word]:
    """One word every ``step`` seconds (each lasting ``step - gap``)."""
    out = []
    t = start
    for token in text.split():
        out.append(Word(token, round(t, 3), round(t + step - gap, 3)))
        t += step
    return out


@pytest.fixture
def transcript() -> Transcript:
    words = evenly("Olá pessoal, hoje vamos testar legendas animadas.", start=0.2)
    words += evenly("Ficou bom? Então se inscreve!", start=3.5)
    return Transcript(words=tuple(words), language="pt", duration=6.0, source="demo.mp4")
