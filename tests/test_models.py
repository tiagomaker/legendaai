from __future__ import annotations

import json
from pathlib import Path

import pytest

from legendaai.errors import InputError
from legendaai.models import SCHEMA_VERSION, Cue, Transcript, Word, flatten


def test_word_clamps_inverted_times() -> None:
    w = Word("oi", 2.0, 1.5)
    assert w.end == w.start == 2.0
    assert w.duration == 0


def test_word_with_text_keeps_timing() -> None:
    w = Word("oi", 1.0, 1.4, 0.8).with_text("olá")
    assert (w.text, w.start, w.end, w.probability) == ("olá", 1.0, 1.4, 0.8)


def test_transcript_round_trip(tmp_path: Path, transcript: Transcript) -> None:
    path = tmp_path / "nested" / "words.json"
    transcript.save(path)
    data = json.loads(path.read_text("utf-8"))
    assert data["schema"] == SCHEMA_VERSION
    assert "Olá" in path.read_text("utf-8")  # stored as UTF-8, not \u escapes
    loaded = Transcript.load(path)
    assert loaded.text == transcript.text
    assert loaded.language == "pt"
    assert loaded.duration == pytest.approx(6.0)
    assert [w.start for w in loaded.words] == pytest.approx([w.start for w in transcript.words])


def test_from_dict_skips_blank_words() -> None:
    t = Transcript.from_dict(
        {"words": [{"text": " ", "start": 0, "end": 1}, {"text": "oi", "start": 1, "end": 2}]}
    )
    assert t.text == "oi"


@pytest.mark.parametrize(
    "payload",
    [
        {"words": "nope"},
        {"words": [{"text": "oi"}]},
        {"words": [{"text": "oi", "start": "x", "end": 1}]},
    ],
)
def test_from_dict_rejects_bad_data(payload: dict[str, object]) -> None:
    with pytest.raises(InputError):
        Transcript.from_dict(payload)


def test_load_accepts_a_utf8_bom(tmp_path: Path) -> None:
    path = tmp_path / "clip.words.json"  # hand-edited, then saved as "UTF-8 with BOM"
    path.write_text('{"words": [{"text": "oi", "start": 0, "end": 1}]}', "utf-8-sig")
    assert Transcript.load(path).text == "oi"


def test_load_errors(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="not found"):
        Transcript.load(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{oops", "utf-8")
    with pytest.raises(InputError):
        Transcript.load(bad)
    bad.write_text('{"words":[],"duration":"abc"}', "utf-8")
    with pytest.raises(InputError, match="duration must be numeric"):
        Transcript.load(bad)
    arr = tmp_path / "arr.json"
    arr.write_text("[]", "utf-8")
    with pytest.raises(InputError):
        Transcript.load(arr)
    video = tmp_path / "clip.mp4"  # e.g. `render clip.mp4` instead of `render clip.words.json`
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42\xde\xad\xbe\xef")
    with pytest.raises(InputError, match=r"words\.json"):
        Transcript.load(video)


def test_cue_text_and_words() -> None:
    a, b, c = Word("um", 0, 0.3), Word("dois", 0.3, 0.6), Word("três", 0.6, 0.9)
    cue = Cue(lines=((a, b), (c,)), start=0.0, end=1.0)
    assert cue.text == "um dois\ntrês"
    assert cue.words == (a, b, c)
    assert flatten(cue.lines) == [a, b, c]
    moved = cue.with_times(0.5, 1.5)
    assert (moved.start, moved.end) == (0.5, 1.5)
