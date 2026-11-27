"""Load and expand the approved synonym groups (SID 6.4)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from database.search.normalize import normalize

DEFAULT_SYNONYMS_PATH = Path(__file__).with_name("synonyms.yaml")


@dataclass(frozen=True)
class SynonymIndex:
    """Normalized synonym groups and reverse indexes for expansion.

    ``groups`` keeps every normalized term, including multi-word phrases.
    ``term_to_group`` indexes single words for token expansion and
    ``phrase_to_group`` indexes phrases so a query can recognise ``بري ورك``
    before it is split into tokens.
    """

    groups: dict[str, tuple[str, ...]]
    term_to_group: dict[str, str]
    phrase_to_group: dict[str, str]

    def expand(self, token: str) -> tuple[str, ...]:
        """Return the token plus every normalized group member."""

        normalized = normalize(token)
        if not normalized:
            return ()
        group_name = self.term_to_group.get(normalized)
        if group_name is None:
            return (normalized,)

        members = {normalized, *self.groups[group_name]}
        return tuple(sorted(members))

    def group_of(self, term: str) -> str | None:
        normalized = normalize(term)
        return self.term_to_group.get(normalized) or self.phrase_to_group.get(
            normalized
        )

    def phrase_group(self, phrase: str) -> str | None:
        """Return the group for a multi-word synonym phrase."""

        return self.phrase_to_group.get(normalize(phrase))

    def group_terms(self, group: str) -> tuple[str, ...]:
        """Return every normalized term in ``group`` (single words + phrases)."""

        return self.groups.get(group, ())


def load_synonyms(path: Path | str = DEFAULT_SYNONYMS_PATH) -> SynonymIndex:
    """Read ``synonyms.yaml`` and return a normalized index.

    Raises ``ValueError`` for malformed files or terms that appear in two
    groups, so edits fail at load time instead of producing ambiguous search.
    """

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    raw_groups = data.get("groups")
    if not isinstance(raw_groups, list):
        raise ValueError("synonyms file must contain a 'groups' list")

    groups: dict[str, tuple[str, ...]] = {}
    term_to_group: dict[str, str] = {}
    phrase_to_group: dict[str, str] = {}

    for item in raw_groups:
        if not isinstance(item, dict) or "name" not in item or "terms" not in item:
            raise ValueError("each synonym group needs 'name' and 'terms'")
        name = str(item["name"]).strip()
        if not name:
            raise ValueError("synonym group name must not be empty")
        if name in groups:
            raise ValueError(f"duplicate synonym group: {name}")

        terms: list[str] = []
        for raw_term in item["terms"] or []:
            term = normalize(str(raw_term))
            if not term:
                continue
            existing = term_to_group.get(term) or phrase_to_group.get(term)
            if existing is not None and existing != name:
                raise ValueError(
                    f"term {term!r} appears in both "
                    f"{existing!r} and {name!r}"
                )
            if term not in terms:
                terms.append(term)
            if " " in term:
                phrase_to_group[term] = name
            else:
                term_to_group[term] = name

        if not terms:
            raise ValueError(f"synonym group {name!r} has no usable terms")
        groups[name] = tuple(terms)

    return SynonymIndex(
        groups=groups,
        term_to_group=term_to_group,
        phrase_to_group=phrase_to_group,
    )


@lru_cache(maxsize=1)
def get_synonyms() -> SynonymIndex:
    """Return the process-wide index for the shipped synonyms file."""

    return load_synonyms(DEFAULT_SYNONYMS_PATH)


def expand_token(token: str) -> tuple[str, ...]:
    return get_synonyms().expand(token)


__all__ = [
    "DEFAULT_SYNONYMS_PATH",
    "SynonymIndex",
    "expand_token",
    "get_synonyms",
    "load_synonyms",
]
