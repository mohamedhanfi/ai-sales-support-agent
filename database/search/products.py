"""Plain-SQL catalog search and funnel queries (SID 6.4).

No FTS5, no embeddings. The catalog is small, so ``LIKE`` over the derived
``*_norm`` columns is enough. All reads return active products and active
variants only; missing prices stay ``None`` and are never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from sqlalchemy import Numeric, String, and_, bindparam, cast, func, select, text
from sqlalchemy.orm import Session, selectinload

from database.models import Product, ProductVariant
from database.search.catalog_config import load_categories
from database.search.normalize import normalize, tokenize
from database.search.synonyms import get_synonyms

NAME_WEIGHT = 3
BRAND_CATEGORY_WEIGHT = 2
DEFAULT_LIMIT = 5
MAX_LIMIT = 10
_CENTS = Decimal("0.01")


@dataclass(frozen=True)
class VariantResult:
    variant_id: int
    external_variant_key: str
    size_label: str | None
    servings: int | None
    price: Decimal | None
    currency: str
    flavors: tuple[str, ...]
    product_url: str | None


@dataclass(frozen=True)
class ProductResult:
    product_id: int
    name: str
    brand: str
    brand_en: str | None
    brand_key: str
    category_key: str
    category_ar: str | None
    subtypes: tuple[str, ...]
    score: int = 0
    matched_tokens: int = 0
    variants: tuple[VariantResult, ...] = ()


@dataclass(frozen=True)
class CategorySummary:
    category_key: str
    name: str
    name_ar: str
    product_count: int


@dataclass(frozen=True)
class BrandSummary:
    brand_key: str
    brand: str
    brand_en: str | None
    product_count: int
    variant_count: int


@dataclass(frozen=True)
class ProductPage:
    items: tuple[ProductResult, ...]
    total: int
    offset: int = 0


@dataclass(frozen=True)
class VariantDetails:
    product: ProductResult
    variant: VariantResult
    description: str | None
    ingredients: str | None
    specifications: str | None
    suitable_for: str | None
    warnings: str | None


def escape_like(value: str) -> str:
    """Escape LIKE wildcards so user input is matched literally."""

    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_pattern(value: str) -> str:
    return f"%{escape_like(value)}%"


def _to_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(_CENTS, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None


def _variant_result(variant: ProductVariant) -> VariantResult:
    return VariantResult(
        variant_id=variant.id,
        external_variant_key=variant.external_variant_key,
        size_label=variant.size_label,
        servings=variant.servings,
        price=_to_decimal(variant.price),
        currency=variant.currency,
        flavors=tuple(variant.flavors or ()),
        product_url=variant.product_url,
    )


def _product_result(
    product: Product,
    variants: tuple[VariantResult, ...] = (),
    *,
    score: int = 0,
    matched_tokens: int = 0,
) -> ProductResult:
    return ProductResult(
        product_id=product.id,
        name=product.name,
        brand=product.brand,
        brand_en=product.brand_en,
        brand_key=product.brand_key,
        category_key=product.category_key,
        category_ar=product.category_ar,
        subtypes=tuple(product.subtypes or ()),
        score=score,
        matched_tokens=matched_tokens,
        variants=variants,
    )


def _conditions(column: str, keys: list[str]) -> str:
    return " OR ".join(f"{column} LIKE :{key} ESCAPE '\\'" for key in keys)


def _search_sql(
    query: str,
    *,
    category_key: str | None,
    subtype: str | None,
    max_price: Decimal | int | float | str | None,
) -> tuple[str, dict[str, object]] | None:
    """Build the ranked inner SELECT, or ``None`` when the query has no tokens."""

    tokens = tokenize(query)
    if not tokens:
        return None

    params: dict[str, object] = {}
    score_parts: list[str] = []
    matched_parts: list[str] = []

    for token_index, token in enumerate(tokens):
        variants = get_synonyms().expand(token)
        if not variants:
            continue
        keys = [f"t{token_index}_{index}" for index in range(len(variants))]
        for key, variant in zip(keys, variants):
            params[key] = like_pattern(variant)

        name_cond = _conditions("p.name_norm", keys)
        brand_cond = _conditions("p.brand_norm", keys)
        category_cond = _conditions("p.category_norm", keys)
        all_cond = f"({name_cond}) OR ({brand_cond}) OR ({category_cond})"

        score_parts.append(
            "CASE "
            f"WHEN ({name_cond}) THEN {NAME_WEIGHT} "
            f"WHEN ({brand_cond}) OR ({category_cond}) THEN {BRAND_CATEGORY_WEIGHT} "
            "ELSE 0 END"
        )
        matched_parts.append(f"CASE WHEN ({all_cond}) THEN 1 ELSE 0 END")

    if not score_parts:
        return None

    filters: list[str] = []
    if category_key:
        params["category_key"] = category_key
        filters.append("p.category_key = :category_key")
    if subtype:
        params["subtype"] = f'%"{escape_like(subtype)}"%'
        filters.append("CAST(p.subtypes AS TEXT) LIKE :subtype ESCAPE '\\'")
    if max_price is not None:
        parsed_max = _to_decimal(max_price)
        if parsed_max is not None:
            params["max_price"] = parsed_max
            filters.append(
                "EXISTS (SELECT 1 FROM product_variants bv "
                "WHERE bv.product_id = p.id AND bv.is_active = 1 "
                "AND bv.price IS NOT NULL AND bv.price <= :max_price)"
            )

    score_sql = " + ".join(score_parts)
    matched_sql = " + ".join(matched_parts)
    filter_sql = "".join(f" AND {item}" for item in filters)
    inner = f"""
        SELECT p.id AS id,
               p.name_norm AS name_norm,
               ({score_sql}) AS score,
               ({matched_sql}) AS matched_tokens
        FROM products p
        WHERE p.is_active = 1{filter_sql}
    """
    return inner, params


def _bind_search(statement, params: dict[str, object]):
    if "max_price" in params:
        return statement.bindparams(bindparam("max_price", type_=Numeric(12, 2)))
    return statement


def _hydrate(session: Session, rows) -> list[ProductResult]:
    ids = [int(row["id"]) for row in rows]
    if not ids:
        return []
    products = {
        product.id: product
        for product in session.scalars(
            select(Product)
            .where(Product.id.in_(ids))
            .options(selectinload(Product.variants))
        )
    }
    scores = {int(row["id"]): int(row["score"]) for row in rows}
    matched = {int(row["id"]): int(row["matched_tokens"]) for row in rows}
    results: list[ProductResult] = []
    for product_id in ids:
        product = products.get(product_id)
        if product is None:
            continue
        variants = tuple(
            _variant_result(variant)
            for variant in product.variants
            if variant.is_active
        )
        results.append(
            _product_result(
                product,
                variants,
                score=scores.get(product_id, 0),
                matched_tokens=matched.get(product_id, 0),
            )
        )
    return results


def search_products(
    session: Session,
    query: str,
    *,
    category_key: str | None = None,
    subtype: str | None = None,
    max_price: Decimal | int | float | str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[ProductResult]:
    """Return active products matching ``query``, best match first.

    Each query token is expanded through the synonym file. A product's score is
    the sum of the best location weight per token (name 3, brand/category 2).
    Products that match every token come first, then score, then name.
    """

    if limit <= 0:
        return []
    built = _search_sql(
        query,
        category_key=category_key,
        subtype=subtype,
        max_price=max_price,
    )
    if built is None:
        return []
    inner, params = built
    statement = _bind_search(
        text(
            f"""
            SELECT id, score, matched_tokens
            FROM ({inner}) AS ranked
            WHERE score > 0
            ORDER BY matched_tokens DESC, score DESC, name_norm ASC, id ASC
            LIMIT :limit
            """
        ),
        params,
    )
    rows = session.execute(
        statement, {**params, "limit": min(int(limit), MAX_LIMIT)}
    ).mappings().all()
    return _hydrate(session, rows)


def search_products_page(
    session: Session,
    query: str,
    *,
    category_key: str | None = None,
    subtype: str | None = None,
    max_price: Decimal | int | float | str | None = None,
    offset: int = 0,
    limit: int = DEFAULT_LIMIT,
) -> ProductPage:
    """Return one page of ranked search matches plus the real total."""

    offset = max(0, int(offset))
    limit = max(0, min(int(limit), MAX_LIMIT))
    built = _search_sql(
        query,
        category_key=category_key,
        subtype=subtype,
        max_price=max_price,
    )
    if built is None or limit == 0:
        return ProductPage(items=(), total=0, offset=offset)
    inner, params = built

    count_statement = _bind_search(
        text(
            f"SELECT COUNT(*) AS total FROM ({inner}) AS ranked WHERE score > 0"
        ),
        params,
    )
    total = int(session.scalar(count_statement, params) or 0)
    if total == 0:
        return ProductPage(items=(), total=0, offset=offset)

    statement = _bind_search(
        text(
            f"""
            SELECT id, score, matched_tokens
            FROM ({inner}) AS ranked
            WHERE score > 0
            ORDER BY matched_tokens DESC, score DESC, name_norm ASC, id ASC
            LIMIT :limit OFFSET :offset
            """
        ),
        params,
    )
    rows = session.execute(
        statement, {**params, "limit": limit, "offset": offset}
    ).mappings().all()
    return ProductPage(
        items=tuple(_hydrate(session, rows)),
        total=total,
        offset=offset,
    )


def list_categories(session: Session) -> tuple[CategorySummary, ...]:
    """Return categories that currently have at least one active variant."""

    rows = session.execute(
        select(
            Product.category_key,
            Product.category_ar,
            func.count(func.distinct(Product.id)),
        )
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .where(Product.is_active.is_(True), ProductVariant.is_active.is_(True))
        .group_by(Product.category_key, Product.category_ar)
        .order_by(func.count(func.distinct(Product.id)).desc(), Product.category_key)
    ).all()
    configured = load_categories()
    summaries: list[CategorySummary] = []
    for category_key, _category_ar, count in rows:
        category = configured.by_key.get(category_key)
        summaries.append(
            CategorySummary(
                category_key=category_key,
                name=category.name if category else category_key,
                name_ar=category.name_ar if category else category_key,
                product_count=int(count),
            )
        )
    return tuple(summaries)


def list_brands(
    session: Session,
    *,
    category_key: str | None = None,
    max_price: Decimal | int | float | str | None = None,
) -> tuple[BrandSummary, ...]:
    """Return brands with product and variant counts, biggest first.

    ``max_price`` keeps only brands with at least one affordable active variant,
    so the brand list never offers a brand the budget cannot reach.
    """

    budget = _to_decimal(max_price) if max_price is not None else None
    statement = (
        select(
            Product.brand_key,
            Product.brand,
            Product.brand_en,
            func.count(func.distinct(Product.id)),
            func.count(ProductVariant.id),
        )
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .where(Product.is_active.is_(True), ProductVariant.is_active.is_(True))
        .group_by(Product.brand_key, Product.brand, Product.brand_en)
        .order_by(
            func.count(func.distinct(Product.id)).desc(),
            Product.brand_key.asc(),
        )
    )
    if category_key:
        statement = statement.where(Product.category_key == category_key)
    if budget is not None:
        statement = statement.where(
            ProductVariant.price.is_not(None), ProductVariant.price <= budget
        )
    return tuple(
        BrandSummary(
            brand_key=brand_key,
            brand=brand,
            brand_en=brand_en,
            product_count=int(product_count),
            variant_count=int(variant_count),
        )
        for brand_key, brand, brand_en, product_count, variant_count in (
            session.execute(statement).all()
        )
    )


def _apply_product_filters(
    statement,
    *,
    category_key: str | None,
    brand_key: str | None,
    subtype: str | None,
    max_price: Decimal | None,
):
    if category_key:
        statement = statement.where(Product.category_key == category_key)
    if brand_key:
        statement = statement.where(Product.brand_key == brand_key)
    if subtype:
        statement = statement.where(
            cast(Product.subtypes, String).like(
                f'%"{escape_like(subtype)}"%', escape="\\"
            )
        )
    if max_price is not None:
        statement = statement.where(
            Product.variants.any(
                and_(
                    ProductVariant.is_active.is_(True),
                    ProductVariant.price.is_not(None),
                    ProductVariant.price <= max_price,
                )
            )
        )
    return statement


def list_products(
    session: Session,
    *,
    category_key: str | None = None,
    brand_key: str | None = None,
    subtype: str | None = None,
    max_price: Decimal | int | float | str | None = None,
    offset: int = 0,
    limit: int = DEFAULT_LIMIT,
) -> ProductPage:
    """Return one page of active products plus the total match count."""

    limit = max(0, min(int(limit), MAX_LIMIT))
    offset = max(0, int(offset))
    budget = _to_decimal(max_price) if max_price is not None else None

    count_statement = _apply_product_filters(
        select(func.count(func.distinct(Product.id))).select_from(Product),
        category_key=category_key,
        brand_key=brand_key,
        subtype=subtype,
        max_price=budget,
    )
    total = int(session.scalar(count_statement) or 0)
    if total == 0 or limit == 0:
        return ProductPage(items=(), total=total, offset=offset)

    statement = _apply_product_filters(
        select(Product).where(Product.is_active.is_(True)),
        category_key=category_key,
        brand_key=brand_key,
        subtype=subtype,
        max_price=budget,
    )
    statement = (
        statement.options(selectinload(Product.variants))
        .order_by(Product.name_norm, Product.id)
        .offset(offset)
        .limit(limit)
    )
    products = session.scalars(statement).all()
    items = tuple(
        _product_result(
            product,
            tuple(
                _variant_result(variant)
                for variant in product.variants
                if variant.is_active
            ),
        )
        for product in products
    )
    page = ProductPage(items=items, total=total, offset=offset)
    return page


def get_product(session: Session, product_id: int) -> ProductResult | None:
    product = session.scalar(
        select(Product)
        .where(Product.id == product_id, Product.is_active.is_(True))
        .options(selectinload(Product.variants))
    )
    if product is None:
        return None
    return _product_result(
        product,
        tuple(
            _variant_result(variant)
            for variant in product.variants
            if variant.is_active
        ),
    )


def get_variants(
    session: Session,
    product_id: int,
    *,
    max_price: Decimal | int | float | str | None = None,
) -> tuple[VariantResult, ...]:
    budget = _to_decimal(max_price) if max_price is not None else None
    statement = (
        select(ProductVariant)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            ProductVariant.product_id == product_id,
            ProductVariant.is_active.is_(True),
            Product.is_active.is_(True),
        )
        .order_by(ProductVariant.id)
    )
    if budget is not None:
        statement = statement.where(
            ProductVariant.price.is_not(None), ProductVariant.price <= budget
        )
    return tuple(_variant_result(variant) for variant in session.scalars(statement))


def get_details(session: Session, variant_id: int) -> VariantDetails | None:
    variant = session.scalar(
        select(ProductVariant)
        .where(
            ProductVariant.id == variant_id,
            ProductVariant.is_active.is_(True),
        )
        .options(selectinload(ProductVariant.product))
    )
    if variant is None or not variant.is_active:
        return None
    product = variant.product
    if not product.is_active:
        return None
    return VariantDetails(
        product=_product_result(product),
        variant=_variant_result(variant),
        description=variant.description,
        ingredients=variant.ingredients,
        specifications=variant.specifications,
        suitable_for=variant.suitable_for,
        warnings=variant.warnings,
    )


__all__ = [
    "BrandSummary",
    "CategorySummary",
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "ProductPage",
    "ProductResult",
    "VariantDetails",
    "VariantResult",
    "escape_like",
    "get_details",
    "get_product",
    "get_variants",
    "like_pattern",
    "list_brands",
    "list_categories",
    "list_products",
    "search_products",
    "search_products_page",
]
