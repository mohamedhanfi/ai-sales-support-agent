"""Turn a raw customer query into search concepts (SID 6.4).

The search layer must not treat every normalized word as a searchable token:

* one-letter tokens flood the catalog (``فيتامين د`` matched every word that
  starts with ``د``),
* request scaffolding (``سعر``, ``عايز``, ``the``, ``for``) is not a product
  term,
* a multi-word synonym (``بري ورك``) has to be recognised as one phrase before
  tokenization, otherwise ``بري`` matches inside ``سبريد``.

This module owns those three rules and returns ``QueryTerm`` objects. The SQL
builder only sees concepts and their equivalent alternatives.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from database.search.normalize import normalize
from database.search.synonyms import get_synonyms

DEFAULT_STOPWORDS_PATH = Path(__file__).with_name("stopwords.yaml")
MIN_TOKEN_LENGTH = 2


@dataclass(frozen=True)
class QueryTerm:
    """One search concept: the surface the customer typed plus its matches."""

    surface: str
    alternatives: tuple[str, ...]


def _flatten_stopwords(data: Any) -> list[str]:
    if isinstance(data, list):
        return [str(value) for value in data]
    if isinstance(data, dict):
        values: list[str] = []
        for item in data.values():
            values.extend(_flatten_stopwords(item))
        return values
    return []


@lru_cache(maxsize=1)
def load_stopwords(path: Path | str = DEFAULT_STOPWORDS_PATH) -> frozenset[str]:
    """Read ``stopwords.yaml`` and return normalized single-word stopwords."""

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("stopwords file must contain a mapping")
    words: set[str] = set()
    for raw in _flatten_stopwords(data.get("stopwords")):
        normalized = normalize(raw)
        if normalized and " " not in normalized:
            words.add(normalized)
    return frozenset(words)


@lru_cache(maxsize=1)
def get_stopwords() -> frozenset[str]:
    return load_stopwords(DEFAULT_STOPWORDS_PATH)


def _phrase_at(
    words: list[str], start: int
) -> tuple[str, str, int] | None:
    """Return the longest synonym phrase starting at ``start``, if any."""

    index = get_synonyms()
    for end in range(len(words), start, -1):
        candidate = " ".join(words[start:end])
        group = index.phrase_group(candidate)
        if group is not None:
            return candidate, group, end
    return None


def _phrase_alternatives(
    surface: str, group: str, group_terms: tuple[str, ...]
) -> tuple[str, ...]:
    """Expand a phrase concept without losing its individual words.

    A phrase is one concept, but Arabic often puts ``ال`` on every word
    (``الاحماض الامينيه``). Matching the phrase alone would miss it, so the
    component words are alternatives too. The exact phrase still earns the
    ranking bonus in the SQL layer.

    A component that is itself a term of another group is not added: it would
    replace the specific phrase with the broader group (``فيتامين`` for
    ``فيتامين د``), which is exactly the over-matching this parser avoids.
    """

    index = get_synonyms()
    values = set(group_terms)
    values.add(surface)
    for word in surface.split():
        if len(word) < MIN_TOKEN_LENGTH:
            continue
        owner = index.term_to_group.get(word)
        if owner is not None and owner != group:
            continue
        values.add(word)
    return tuple(sorted(values))


@lru_cache(maxsize=512)
def parse_query(text: str | None) -> tuple[QueryTerm, ...]:
    """Return ordered search concepts for ``text``.

    Phrase synonyms are consumed first (longest match), then the remaining
    words are filtered for length and stopwords and expanded through the
    single-word synonym index. Duplicate concepts are removed in place.
    """

    normalized = normalize(text)
    if not normalized:
        return ()

    words = normalized.split()
    index = get_synonyms()
    stopwords = get_stopwords()
    terms: list[QueryTerm] = []
    seen: set[str] = set()
    position = 0

    while position < len(words):
        phrase = _phrase_at(words, position)
        if phrase is not None:
            surface, group, position = phrase
            alternatives = _phrase_alternatives(
                surface, group, index.group_terms(group)
            )
            if surface not in seen:
                seen.add(surface)
                terms.append(
                    QueryTerm(surface=surface, alternatives=alternatives)
                )
            continue

        word = words[position]
        position += 1
        if len(word) < MIN_TOKEN_LENGTH or word in stopwords:
            continue
        if word in seen:
            continue
        seen.add(word)
        terms.append(
            QueryTerm(surface=word, alternatives=index.expand(word))
        )

    return tuple(terms)


__all__ = [
    "DEFAULT_STOPWORDS_PATH",
    "MIN_TOKEN_LENGTH",
    "QueryTerm",
    "get_stopwords",
    "load_stopwords",
    "parse_query",
]
