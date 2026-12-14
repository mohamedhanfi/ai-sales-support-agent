"""Configuration loaders for catalog cleaning and search (SID 6.3, 6.4).

The three YAML files are tracked and store-agnostic. Store identifiers live only
under ``Data/private/`` and are never required here.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from database.search.normalize import normalize

SEARCH_DIR = Path(__file__).resolve().parent


# Common Arabic proclitics/articles that may attach directly before a word.
# Allows compounds (wa+bi+al, bi+al, li+al, ...) and bare single-letter
# proclitics (wa/bi/li/ka/fa) at a word boundary, because Egyptian customers
# routinely write them attached (e.g. "wa-protein", "bi-creatine" in Arabic).
# The Arabic-letter boundaries on both sides remain the real guard against
# infix false positives: a short alias inside a larger unrelated word still
# fails because the following letter is Arabic. Generic morphology, not
# catalog-specific.
_AR_PREFIX = r"(?:\u0648\u0628\u0627\u0644|\u0648\u0644\u0644|\u0648\u0641\u0627\u0644|\u0628\u0627\u0644|\u0644\u0644|\u0643\u0627\u0644|\u0641\u0627\u0644|\u0648\u0627\u0644|\u0627\u0644|[\u0648\u0628\u0644\u0643\u0641])?"

def contains_term(text: str, term: str) -> bool:
    """Match a normalized term as a word/phrase, never inside another word.

    ASCII terms require token boundaries. Arabic terms allow common attached
    proclitic prefixes (??/?/?/?/?/?/...) but still require Arabic-letter
    boundaries on both sides, so a short alias does not match inside a larger
    unrelated word.
    """

    normalized_text = normalize(text)
    normalized_term = normalize(term)
    if not normalized_text or not normalized_term:
        return False
    if normalized_term.isascii():
        pattern = rf"(?<![a-z0-9]){re.escape(normalized_term)}(?![a-z0-9])"
        return re.search(pattern, normalized_text) is not None

    pattern = (
        rf"(?<![\u0600-\u06ff0-9]){_AR_PREFIX}{re.escape(normalized_term)}"
        rf"(?![\u0600-\u06ff0-9])"
    )
    return re.search(pattern, normalized_text) is not None


CATEGORIES_PATH = SEARCH_DIR / "categories.yaml"
SUBTYPE_RULES_PATH = SEARCH_DIR / "subtype_rules.yaml"
BRAND_ALIASES_PATH = SEARCH_DIR / "brand_aliases.yaml"


@dataclass(frozen=True)
class Category:
    key: str
    name: str
    name_ar: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Goal:
    key: str
    labels_ar: tuple[str, ...]
    labels_en: tuple[str, ...]
    categories: tuple[str, ...]


@dataclass(frozen=True)
class CategoryIndex:
    by_key: dict[str, Category]
    by_normalized: dict[str, Category]
    goals: tuple[Goal, ...]

    def match(self, text: str) -> Category | None:
        for key, category in self.by_normalized.items():
            if contains_term(text, key):
                return category
        return None

    def find_goal(self, text: str) -> Goal | None:
        for goal in self.goals:
            for label in (*goal.labels_ar, *goal.labels_en):
                if contains_term(text, label):
                    return goal
        return None


@dataclass(frozen=True)
class SubtypeRule:
    tag: str
    keywords: tuple[str, ...]


@dataclass(frozen=True)
class SubtypeGroup:
    base_category: str
    rules: tuple[SubtypeRule, ...]
    default_subtype: str | None
    suppress_default_when: tuple[str, ...]


@dataclass(frozen=True)
class SubtypeIndex:
    groups: dict[str, SubtypeGroup]

    def derive(self, category_key: str, name: str) -> tuple[list[str], bool]:
        """Return ``(tags, used_default)`` for one product name."""

        group = self.groups.get(category_key)
        if group is None:
            return [], False
        tags: list[str] = []
        for rule in group.rules:
            if any(contains_term(name, keyword) for keyword in rule.keywords):
                tags.append(rule.tag)
        used_default = False
        if (
            group.default_subtype
            and group.default_subtype not in tags
            and not any(tag in tags for tag in group.suppress_default_when)
        ):
            tags.append(group.default_subtype)
            used_default = True
        return tags, used_default


@dataclass(frozen=True)
class BrandAlias:
    key: str
    brand: str
    brand_en: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class BrandAliasIndex:
    by_alias: dict[str, BrandAlias]
    by_key: dict[str, BrandAlias]

    def match(self, text: str) -> BrandAlias | None:
        # Longest alias first so "ماسل ادد" wins over a single word.
        for alias in sorted(self.by_alias, key=len, reverse=True):
            if contains_term(text, alias):
                return self.by_alias[alias]
        return None


def brand_search_text(
    brand: str,
    brand_en: str | None,
    brand_key: str,
    aliases: BrandAliasIndex | None = None,
) -> str:
    """Build the normalized searchable text for one brand.

    The derived ``products.brand_norm`` column has to answer every spelling a
    customer may use: the Arabic display name, the English name, the stable
    key and every approved alias. Deduplication keeps the value stable across
    imports; order follows the alias file so diffs stay readable.
    """

    parts: list[str] = [brand, brand_en or "", brand_key.replace("_", " ")]
    alias = aliases.by_key.get(brand_key) if aliases is not None else None
    if alias is not None:
        parts.extend(alias.aliases)
        parts.extend((alias.brand, alias.brand_en))

    seen: list[str] = []
    for part in parts:
        normalized = normalize(part)
        if normalized and normalized not in seen:
            seen.append(normalized)
    return " ".join(seen)


def _read_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a mapping")
    return data


@lru_cache(maxsize=1)
def load_categories(path: Path | str = CATEGORIES_PATH) -> CategoryIndex:
    data = _read_yaml(Path(path))
    categories: dict[str, Category] = {}
    by_normalized: dict[str, Category] = {}
    for item in data.get("categories") or []:
        category = Category(
            key=str(item["key"]),
            name=str(item["name"]),
            name_ar=str(item["name_ar"]),
            aliases=tuple(str(value) for value in item.get("aliases") or ()),
        )
        categories[category.key] = category
        for value in (category.key, category.name, category.name_ar, *category.aliases):
            normalized = normalize(value)
            if normalized:
                by_normalized.setdefault(normalized, category)

    goals: list[Goal] = []
    for item in data.get("goals") or []:
        goals.append(
            Goal(
                key=str(item["key"]),
                labels_ar=tuple(str(value) for value in item.get("labels_ar") or ()),
                labels_en=tuple(str(value) for value in item.get("labels_en") or ()),
                categories=tuple(
                    str(value) for value in item.get("categories") or ()
                ),
            )
        )
    return CategoryIndex(
        by_key=categories,
        by_normalized=by_normalized,
        goals=tuple(goals),
    )


@lru_cache(maxsize=1)
def load_subtype_rules(
    path: Path | str = SUBTYPE_RULES_PATH,
) -> SubtypeIndex:
    data = _read_yaml(Path(path))
    groups: dict[str, SubtypeGroup] = {}
    for item in data.get("rules") or []:
        base = str(item["base_category"])
        rules = tuple(
            SubtypeRule(
                tag=str(rule["tag"]),
                keywords=tuple(
                    normalize(str(value)) for value in rule.get("any") or ()
                ),
            )
            for rule in item.get("subtypes") or []
        )
        groups[base] = SubtypeGroup(
            base_category=base,
            rules=rules,
            default_subtype=(
                str(item["default_subtype"])
                if item.get("default_subtype")
                else None
            ),
            suppress_default_when=tuple(
                str(value) for value in item.get("suppress_default_when") or ()
            ),
        )
    return SubtypeIndex(groups=groups)


@lru_cache(maxsize=1)
def load_brand_aliases(
    path: Path | str = BRAND_ALIASES_PATH,
) -> BrandAliasIndex:
    data = _read_yaml(Path(path))
    by_alias: dict[str, BrandAlias] = {}
    by_key: dict[str, BrandAlias] = {}
    for item in data.get("brands") or []:
        alias = BrandAlias(
            key=str(item["key"]),
            brand=str(item["brand"]),
            brand_en=str(item["brand_en"]),
            aliases=tuple(str(value) for value in item.get("aliases") or ()),
        )
        if alias.key in by_key:
            raise ValueError(f"duplicate brand key: {alias.key}")
        by_key[alias.key] = alias
        for value in (alias.key, alias.brand, alias.brand_en, *alias.aliases):
            normalized = normalize(value)
            if normalized:
                by_alias.setdefault(normalized, alias)
    return BrandAliasIndex(by_alias=by_alias, by_key=by_key)


__all__ = [
    "BRAND_ALIASES_PATH",
    "CATEGORIES_PATH",
    "BrandAlias",
    "BrandAliasIndex",
    "Category",
    "CategoryIndex",
    "Goal",
    "SUBTYPE_RULES_PATH",
    "SubtypeIndex",
    "SubtypeRule",
    "brand_search_text",
    "load_brand_aliases",
    "load_categories",
    "load_subtype_rules",
]
