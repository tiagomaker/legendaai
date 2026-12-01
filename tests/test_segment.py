from __future__ import annotations

import itertools

import pytest

from legendaai.errors import PresetError
from legendaai.models import Word
from legendaai.segment import Layout, fits, group_words, segment, split_lines
from tests.conftest import evenly, make_words


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_chars": 3},
        {"max_lines": 0},
        {"max_lines": 5},
        {"max_words": -1},
        {"max_duration": 0},
        {"linger": -0.1},
    ],
)
def test_layout_validation(kwargs: dict[str, float]) -> None:
    with pytest.raises(PresetError):
        Layout(**kwargs)  # type: ignore[arg-type]


def test_fits() -> None:
    words = evenly("abc defg hij")
    assert fits(words, max_chars=12, max_lines=1)
    assert not fits(words, max_chars=8, max_lines=1)
    assert fits(words, max_chars=8, max_lines=2)


def test_split_lines_balances_and_prefers_bottom_heavy() -> None:
    words = evenly("isso aqui é um teste de quebra")
    lines = split_lines(words, max_chars=20, max_lines=2)
    assert len(lines) == 2
    texts = [" ".join(w.text for w in line) for line in lines]
    assert all(len(t) <= 20 for t in texts)
    assert abs(len(texts[0]) - len(texts[1])) <= 6
    assert len(texts[1]) >= len(texts[0]) - 2
    assert [w for line in lines for w in line] == words


def test_split_single_word_longer_than_line() -> None:
    words = [Word("anticonstitucionalissimamente", 0, 1)]
    assert split_lines(words, max_chars=10, max_lines=2) == [words]


def test_group_breaks_on_pause() -> None:
    words = make_words([("um", 0.0, 0.3), ("dois", 0.3, 0.6), ("três", 2.0, 2.3)])
    groups = group_words(words, Layout(max_chars=40, pause_threshold=0.6))
    assert [[w.text for w in g] for g in groups] == [["um", "dois"], ["três"]]


def test_group_breaks_on_sentence_end() -> None:
    words = evenly("Oi. Tudo bem? Sim")
    groups = group_words(words, Layout(max_chars=40))
    assert [[w.text for w in g] for g in groups] == [["Oi."], ["Tudo", "bem?"], ["Sim"]]


def test_group_respects_max_words_and_chars() -> None:
    words = evenly("a b c d e f g")
    groups = group_words(words, Layout(max_chars=40, max_words=3))
    assert [len(g) for g in groups] == [3, 3, 1]
    groups = group_words(evenly("palavra palavra palavra"), Layout(max_chars=16))
    assert all(len(" ".join(w.text for w in g)) <= 16 for g in groups)


def test_group_respects_max_duration() -> None:
    words = evenly("a b c d e f g h", step=0.5)
    groups = group_words(words, Layout(max_chars=60, max_duration=1.2))
    for g in groups:
        assert g[-1].end - g[0].start <= 1.2 + 1e-9


def test_soft_stop_only_when_cue_is_half_full() -> None:
    layout = Layout(max_chars=20)
    early = group_words(evenly("Oi, tudo certo"), layout)
    assert len(early) == 1  # "Oi," is far below half capacity
    late = group_words(evenly("Bom dia gente, tudo"), layout)
    assert [w.text for w in late[0]][-1] == "gente,"


def test_segment_timing_rules() -> None:
    words = make_words(
        [("um", 0.0, 0.2), ("dois", 1.0, 1.2), ("três", 1.25, 1.4), ("fim.", 5.0, 5.1)]
    )
    layout = Layout(max_chars=8, min_duration=0.5, linger=0.25, min_gap=0.04)
    cues = segment(words, layout, total_duration=5.3)
    assert [c.text for c in cues] == ["um", "dois", "três", "fim."]
    # linger + min_duration on the first cue
    assert cues[0].end == pytest.approx(0.5)
    # cues never overlap and keep min_gap before the next one
    for cur, nxt in itertools.pairwise(cues):
        assert cur.end <= nxt.start - 0.04 + 1e-9 or cur.end == pytest.approx(cur.words[-1].end)
        assert cur.end >= cur.words[-1].end
    # capped by the media duration
    assert cues[-1].end <= 5.3


def test_segment_empty() -> None:
    assert segment([], Layout()) == []
