from __future__ import annotations

from pathlib import Path

import pytest

from legendaai.errors import InputError
from legendaai.postprocess import (
    Censor,
    Glossary,
    apply_casing,
    builtin_profanity,
    fold,
    normalize_words,
    split_affixes,
    strip_soft_punctuation,
)
from tests.conftest import evenly, make_words


def test_fold_ignores_case_accents_and_edge_punctuation() -> None:
    assert fold("Ação!") == "acao"
    assert fold("«Olá»") == "ola"


def test_split_affixes() -> None:
    assert split_affixes("(olá!)") == ("(", "olá", "!)")
    assert split_affixes("palavra") == ("", "palavra", "")


def test_normalize_glues_orphan_punctuation() -> None:
    words = make_words([("oi", 0, 0.3), ("  ", 0.3, 0.4), ("!", 0.4, 0.5), ("tudo", 0.6, 0.9)])
    out = normalize_words(words)
    assert [w.text for w in out] == ["oi!", "tudo"]
    assert out[0].end == 0.5


def test_glossary_multi_word_and_affixes() -> None:
    glossary = Glossary.from_mapping({"cloud code": "Claude Code", "pai tom": "Python"})
    out = glossary.apply(evenly("Use o cloud code, e pai tom!"))
    assert [w.text for w in out] == ["Use", "o", "Claude", "Code,", "e", "Python!"]
    assert glossary.terms == ["Claude Code", "Python"]


def test_glossary_merged_span_keeps_timing() -> None:
    out = Glossary.from_mapping({"pai tom": "Python"}).apply(
        make_words([("pai", 1.0, 1.2), ("tom", 1.2, 1.5)])
    )
    assert len(out) == 1
    assert (out[0].start, out[0].end) == (1.0, 1.5)


def test_glossary_load_formats(tmp_path: Path) -> None:
    txt = tmp_path / "g.txt"
    txt.write_text("# comentário\nzap => WhatsApp\nloja -> Loja\n", "utf-8")
    assert Glossary.load(txt).terms == ["WhatsApp", "Loja"]
    toml = tmp_path / "g.toml"
    toml.write_text('[replace]\n"legenda ai" = "legendaai"\n', "utf-8")
    assert Glossary.load(toml).terms == ["legendaai"]
    bad = tmp_path / "bad.txt"
    bad.write_text("sem separador\n", "utf-8")
    with pytest.raises(InputError):
        Glossary.load(bad)
    with pytest.raises(InputError):
        Glossary.load(tmp_path / "missing.txt")


def test_word_lists_saved_by_windows_editors(tmp_path: Path) -> None:
    # Notepad and PowerShell can start a UTF-8 file with a BOM: it used to stick to the first
    # entry, which then never matched.
    path = tmp_path / "list.txt"
    path.write_text("lara vel = Laravel\nuso = USO\n", "utf-8-sig")
    out = Glossary.load(path).apply(evenly("uso lara vel"))
    assert [w.text for w in out] == ["USO", "Laravel"]
    path.write_text("banana\n", "utf-8-sig")
    assert Censor.from_file(path, include_builtin=False).words == {"banana"}
    for encoding in ("utf-16", "latin-1"):
        path.write_text("sess\u00e3o = Sess\u00e3o\n", encoding)
        with pytest.raises(InputError, match="save it as UTF-8"):
            Glossary.load(path)
        with pytest.raises(InputError, match="save it as UTF-8"):
            Censor.from_file(path)


def test_censor_masks_core_only() -> None:
    censor = Censor(frozenset({"porra"}))
    assert censor.mask_token("Porra!") == "P****!"
    assert censor.mask_token("parra") == "parra"


def test_censor_builtin_and_file(tmp_path: Path) -> None:
    assert builtin_profanity()
    extra = tmp_path / "list.txt"
    extra.write_text("banana\n", "utf-8")
    only = Censor.from_file(extra, include_builtin=False)
    assert [w.text for w in only.apply(evenly("uma banana"))] == ["uma", "b*****"]
    assert Censor.from_file(extra).words > only.words


@pytest.mark.parametrize(
    ("casing", "expected"), [("upper", "OLÁ"), ("lower", "olá"), ("none", "Olá")]
)
def test_apply_casing(casing: str, expected: str) -> None:
    assert apply_casing("Olá", casing) == expected


@pytest.mark.parametrize(
    ("token", "expected"),
    [("oi,", "oi"), ("fim.", "fim"), ("sério?", "sério?"), ("isso!", "isso!"), ("...", "...")],
)
def test_strip_soft_punctuation(token: str, expected: str) -> None:
    assert strip_soft_punctuation(token) == expected
