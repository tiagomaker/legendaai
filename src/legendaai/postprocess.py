"""Text post-processing applied to recognised words before segmentation.

* **Glossary** — fix names/jargon Whisper keeps getting wrong. Keys may span several
  words (``"cloud code" = "Claude Code"``); matching ignores case, accents and
  surrounding punctuation, and the punctuation of the original words is preserved.
* **Censoring** — mask profanity (``porra`` -> ``p****``) with a built-in pt/en list
  or a custom one.
* **Casing / punctuation helpers** used by the renderers.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from legendaai.errors import InputError
from legendaai.models import Word
from legendaai.textfile import read_text_file

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

_EDGE_PUNCT = "\"'“”‘’«»()[]{}¿¡.,;:!?…-–—"
_LEADING_RE = re.compile(r"^[\"'“”‘’«»(\[{¿¡]+")
_TRAILING_RE = re.compile(r"[\"'“”‘’«»)\]}.,;:!?…]+$")


def fold(text: str) -> str:
    """Case- and accent-insensitive comparison key (``"Ação!"`` -> ``"acao"``)."""
    stripped = text.strip(_EDGE_PUNCT + " ")
    decomposed = unicodedata.normalize("NFKD", stripped.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def split_affixes(token: str) -> tuple[str, str, str]:
    """Split ``"(olá!)"`` into ``("(", "olá", "!)")``."""
    lead = _LEADING_RE.match(token)
    prefix = lead.group(0) if lead else ""
    rest = token[len(prefix) :]
    trail = _TRAILING_RE.search(rest)
    suffix = trail.group(0) if trail else ""
    core = rest[: len(rest) - len(suffix)] if suffix else rest
    return prefix, core, suffix


def normalize_words(words: Iterable[Word]) -> list[Word]:
    """Trim whitespace, drop empty tokens and glue orphan punctuation to the previous word."""
    out: list[Word] = []
    for w in words:
        text = " ".join(w.text.split())
        if not text:
            continue
        if out and all(ch in _EDGE_PUNCT for ch in text) and text not in "¿¡([{\"'“‘«":
            prev = out[-1]
            out[-1] = Word(prev.text + text, prev.start, max(prev.end, w.end), prev.probability)
            continue
        out.append(w.with_text(text))
    return out


# ---------------------------------------------------------------------------
# Glossary
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Glossary:
    """Ordered phrase replacements. Longer phrases win over shorter ones."""

    entries: tuple[tuple[tuple[str, ...], str], ...] = ()

    @classmethod
    def from_mapping(cls, mapping: Mapping[str, str]) -> Glossary:
        entries = []
        for src, dst in mapping.items():
            key = tuple(fold(t) for t in src.split() if fold(t))
            if key and dst.strip():
                entries.append((key, " ".join(dst.split())))
        entries.sort(key=lambda e: len(e[0]), reverse=True)
        return cls(tuple(entries))

    @classmethod
    def load(cls, path: Path) -> Glossary:
        """Load a ``.toml`` (``[replace]`` table) or a plain-text ``wrong => right`` file."""
        try:
            raw = read_text_file(path)
        except FileNotFoundError as exc:
            raise InputError(f"Glossary not found: {path}") from exc
        if path.suffix.lower() == ".toml":
            try:
                data = tomllib.loads(raw)
            except tomllib.TOMLDecodeError as exc:
                raise InputError(f"Invalid glossary TOML {path}: {exc}") from exc
            table = data.get("replace", data)
            if not isinstance(table, dict) or not all(isinstance(v, str) for v in table.values()):
                raise InputError(f"{path}: expected a [replace] table of strings")
            return cls.from_mapping(table)
        mapping: dict[str, str] = {}
        for lineno, line in enumerate(raw.splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            for sep in ("=>", "->", "="):
                if sep in line:
                    src, dst = (p.strip() for p in line.split(sep, 1))
                    break
            else:
                raise InputError(f"{path}:{lineno}: expected `wrong => right`")
            mapping[src] = dst
        return cls.from_mapping(mapping)

    @property
    def terms(self) -> list[str]:
        """Canonical spellings — handy as Whisper ``hotwords``."""
        seen: dict[str, None] = {}
        for _, dst in self.entries:
            seen.setdefault(dst, None)
        return list(seen)

    def apply(self, words: Sequence[Word]) -> list[Word]:
        if not self.entries:
            return list(words)
        keys = [fold(w.text) for w in words]
        out: list[Word] = []
        i = 0
        while i < len(words):
            for key, replacement in self.entries:
                n = len(key)
                if tuple(keys[i : i + n]) == key:
                    out.extend(_replace_span(words[i : i + n], replacement))
                    i += n
                    break
            else:
                out.append(words[i])
                i += 1
        return out


def _replace_span(span: Sequence[Word], replacement: str) -> list[Word]:
    prefix = split_affixes(span[0].text)[0]
    suffix = split_affixes(span[-1].text)[2]
    tokens = replacement.split()
    if len(tokens) == len(span):
        result = [w.with_text(t) for w, t in zip(span, tokens, strict=True)]
    else:
        merged = " ".join(tokens)
        prob = min(w.probability for w in span)
        result = [Word(merged, span[0].start, span[-1].end, prob)]
    result[0] = result[0].with_text(prefix + result[0].text)
    result[-1] = result[-1].with_text(result[-1].text + suffix)
    return result


# ---------------------------------------------------------------------------
# Censoring
# ---------------------------------------------------------------------------


def builtin_profanity() -> frozenset[str]:
    text = resources.files("legendaai.data").joinpath("profanity.txt").read_text("utf-8")
    return frozenset(
        fold(line) for line in text.splitlines() if line.strip() and not line.startswith("#")
    )


@dataclass(frozen=True)
class Censor:
    words: frozenset[str] = field(default_factory=frozenset)
    mask: str = "*"

    @classmethod
    def default(cls, extra: Iterable[str] = ()) -> Censor:
        return cls(builtin_profanity() | {fold(w) for w in extra if fold(w)})

    @classmethod
    def from_file(cls, path: Path, include_builtin: bool = True) -> Censor:
        try:
            lines = read_text_file(path).splitlines()
        except FileNotFoundError as exc:
            raise InputError(f"Censor list not found: {path}") from exc
        extra = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
        if include_builtin:
            return cls.default(extra)
        return cls(frozenset(fold(w) for w in extra))

    def mask_token(self, token: str) -> str:
        prefix, core, suffix = split_affixes(token)
        if fold(core) not in self.words or len(core) < 2:
            return token
        return prefix + core[0] + self.mask * (len(core) - 1) + suffix

    def apply(self, words: Sequence[Word]) -> list[Word]:
        return [w.with_text(self.mask_token(w.text)) for w in words]


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------

CASINGS = ("none", "upper", "lower")


def apply_casing(text: str, casing: str) -> str:
    if casing == "upper":
        return text.upper()
    if casing == "lower":
        return text.lower()
    return text


_SOFT_PUNCT_RE = re.compile(r"[.,;:…]+(?=[\"'”’»)\]]*$)")


def strip_soft_punctuation(token: str) -> str:
    """Drop trailing ``. , ; : …`` (keeps ``?`` and ``!``, which carry meaning)."""
    stripped = _SOFT_PUNCT_RE.sub("", token)
    return stripped or token
