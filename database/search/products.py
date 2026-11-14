"""Plain-SQL product search with location ranking (SID 6.4).

No FTS5, no embeddings. The catalog is small, so ``LIKE`` over the derived
``*_norm`` columns is enough.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from sqlalchemy import Numeric, bindparam, text
from sqlalchemy.orm import Session

from database.search.normalize import normalize, tokenize
from database.search.synonyms import get_synonyms

NAME_WEIGHT = 3
BRAND_CATEGORY_WEIGHT = 2
DESCRIPTION_WEIGHT = 1
DEFAULT_LIMIT = 10
MAX_LIMIT = 50
_CENTS = Decimal("0.01")


@dataclass(frozen=True)
class VariantSearchResult:
    variant_id: int
    option_name: str | None
    option_value: str | None
    price: Decimal | None
    currency: str
    flavor: str | None
    product_url: str | None


@dataclass(frozen=True)
class ProductSearchResult:
    product_id: int
    name: str
    brand: str | None
    price: Decimal | None
    price_min: Decimal | None
    price_max: Decimal | None
    currency: str
    product_url: str | None
    score: int
    variants: tuple[VariantSearchResult, ...] = ()


def escape_like(value: str) -> str:
    """Escape LIKE wildcards so user input is matched literally."""

    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def like_pattern(value: str) -> str:
    return f"%{escape_like(value)}%"


def _to_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(_CENTS, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None


def _conditions(column: str, keys: list[str]) -> str:
    return " OR ".join(f"{column} LIKE :{key} ESCAPE '\\'" for key in keys)


def search_products(
    session: Session,
    query: str,
    *,
    category: str | None = None,
    max_price: Decimal | int | float | str | None = None,
    flavor: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[ProductSearchResult]:
    """Return active products matching ``query``, best match first.

    Each query token is expanded through the synonym file. A product's score is
    the sum of the best location weight per token (name 3, brand/category 2,
    description 1). Products that match every token come first, then score,
    then name.
    """

    tokens = tokenize(query)
    if not tokens or limit <= 0:
        return []
    limit = min(int(limit), MAX_LIMIT)

    params: dict[str, object] = {"limit": limit}
    score_parts: list[str] = []
    matched_parts: list[str] = []

    for token_index, token in enumerate(tokens):
        variants = get_synonyms().expand(token)
        if not variants:
            continue
        keys = [f"t{token_index}_{j}" for j in range(len(variants))]
        for key, variant in zip(keys, variants):
            params[key] = like_pattern(variant)

        name_cond = _conditions("p.name_norm", keys)
        brand_cond = _conditions("p.brand_norm", keys)
        category_cond = _conditions("p.category_norm", keys)
        description_cond = _conditions("p.description_norm", keys)
        all_cond = (
            f"({name_cond}) OR ({brand_cond}) OR "
            f"({category_cond}) OR ({description_cond})"
        )

        score_parts.append(
            "CASE "
            f"WHEN ({name_cond}) THEN {NAME_WEIGHT} "
            f"WHEN ({brand_cond}) OR ({category_cond}) THEN {BRAND_CATEGORY_WEIGHT} "
            f"WHEN ({description_cond}) THEN {DESCRIPTION_WEIGHT} "
            "ELSE 0 END"
        )
        matched_parts.append(f"CASE WHEN ({all_cond}) THEN 1 ELSE 0 END")

    if not score_parts:
        return []

    filters: list[str] = []
    if category:
        params["category"] = like_pattern(normalize(category))
        filters.append("p.category_norm LIKE :category ESCAPE '\\'")
    if max_price is not None:
        parsed_max = _to_decimal(max_price)
        if parsed_max is not None:
            params["max_price"] = parsed_max
            filters.append("COALESCE(p.price_min, p.price) <= :max_price")
    if flavor and flavor.strip():
        params["flavor"] = like_pattern(flavor.strip())
        filters.append("LOWER(COALESCE(p.flavor, '')) LIKE LOWER(:flavor) ESCAPE '\\'")

    score_sql = " + ".join(score_parts)
    matched_sql = " + ".join(matched_parts)
    filter_sql = "".join(f" AND {item}" for item in filters)

    statement = text(
        f"""
        SELECT id, name, brand, price, price_min, price_max, currency,
               product_url, score, matched_tokens
        FROM (
            SELECT p.id AS id,
                   p.name AS name,
                   p.brand AS brand,
                   p.price AS price,
                   p.price_min AS price_min,
                   p.price_max AS price_max,
                   p.currency AS currency,
                   p.product_url AS product_url,
                   p.name_norm AS name_norm,
                   ({score_sql}) AS score,
                   ({matched_sql}) AS matched_tokens
            FROM products p
            WHERE p.is_active = 1{filter_sql}
        ) AS ranked
        WHERE score > 0
        ORDER BY matched_tokens DESC, score DESC, name_norm ASC, id ASC
        LIMIT :limit
        """
    )
    if "max_price" in params:
        statement = statement.bindparams(
            bindparam("max_price", type_=Numeric(12, 2))
        )

    rows = session.execute(statement, params).mappings().all()
    variant_map = _variants_for(session, [int(row["id"]) for row in rows])
    results: list[ProductSearchResult] = []
    for row in rows:
        variants = variant_map.get(int(row["id"]), ())
        product_url = row["product_url"] or next(
            (
                variant.product_url
                for variant in variants
                if variant.product_url is not None
            ),
            None,
        )
        results.append(
            ProductSearchResult(
                product_id=row["id"],
                name=row["name"],
                brand=row["brand"],
                price=_to_decimal(row["price"]),
                price_min=_to_decimal(row["price_min"]),
                price_max=_to_decimal(row["price_max"]),
                currency=row["currency"],
                product_url=product_url,
                score=int(row["score"]),
                variants=variants,
            )
        )
    return results


def _variants_for(
    session: Session,
    product_ids: list[int],
) -> dict[int, tuple[VariantSearchResult, ...]]:
    """Load variant rows for the matched products in one query."""

    if not product_ids:
        return {}
    statement = text(
        """
        SELECT id, product_id, option_name, option_value, price, currency,
               flavor, product_url
        FROM product_variants
        WHERE product_id IN :product_ids
        ORDER BY id
        """
    ).bindparams(bindparam("product_ids", expanding=True))
    rows = session.execute(statement, {"product_ids": product_ids}).mappings()
    grouped: dict[int, list[VariantSearchResult]] = {}
    for row in rows:
        grouped.setdefault(int(row["product_id"]), []).append(
            VariantSearchResult(
                variant_id=int(row["id"]),
                option_name=row["option_name"],
                option_value=row["option_value"],
                price=_to_decimal(row["price"]),
                currency=row["currency"],
                flavor=row["flavor"],
                product_url=row["product_url"],
            )
        )
    return {key: tuple(value) for key, value in grouped.items()}


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "ProductSearchResult",
    "VariantSearchResult",
    "escape_like",
    "like_pattern",
    "search_products",
]
