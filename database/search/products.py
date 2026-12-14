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
from database.search.catalog_config import (
    contains_term,
    load_categories,
    load_subtype_rules,
)
from database.search.query import parse_query

NAME_WEIGHT = 3
BRAND_CATEGORY_WEIGHT = 2
# The whole query is more than the sum of its tokens: an exact brand phrase
# should beat a product that only shares one word with it, and an exact name
# phrase should beat the same tokens in a different order.
BRAND_PHRASE_BONUS = 6
NAME_PHRASE_BONUS = 4
DEFAULT_LIMIT = 5
# Mirrored by ``ai.tools.base.HARD_LIMIT``; a test keeps the two in sync.
MAX_LIMIT = 15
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
    min_price: Decimal | None = None
    min_currency: str | None = None


@dataclass(frozen=True)
class ProductPage:
    items: tuple[ProductResult, ...]
    total: int
    offset: int = 0
    # True when the result set was restricted to products that matched every
    # search concept (the all-token pass). The tool reports this as
    # ``match_mode`` without guessing from one page.
    matched_all_tokens: bool = False
    # Concepts from the query that matched nothing in the searched scope.
    # They are reported so the model can say which qualifier it ignored.
    unmatched_tokens: tuple[str, ...] = ()


@dataclass(frozen=True)
class _SearchQuery:
    """Ranked inner SELECT plus the pieces needed to explain the result."""

    inner: str
    params: dict[str, object]
    term_count: int
    token_conditions: tuple[str, ...]
    surfaces: tuple[str, ...]
    filter_sql: str


@dataclass(frozen=True)
class BrandPage:
    items: tuple[BrandSummary, ...]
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
    """Legacy substring pattern, kept for callers outside the search path."""

    return f"%{escape_like(value)}%"


def word_like_pattern(value: str) -> str:
    """Match ``value`` at a word boundary, never in the middle of a word.

    The column is padded with spaces in SQL, so ``"% term%"`` means "a space,
    then the term, then anything". ``بري`` therefore matches ``بري ورك`` but
    not the middle of ``سبريد``.

    Terms shorter than four characters are matched as whole words. Arabic
    words of that length are usually prefixes of longer names (``ماس`` is a
    prefix of ``ماسل``), so a prefix match would widen the query instead of
    narrowing it. Longer terms keep the useful prefix tolerance (``كرياتين``
    still matches ``كرياتينات``).
    """

    escaped = escape_like(value)
    if len(value) < 4:
        return f"% {escaped} %"
    return f"% {escaped}%"


def arabic_article_pattern(value: str) -> str:
    """Match an Arabic word that carries the definite article ``ال``."""

    escaped = escape_like(value)
    if len(value) < 4:
        return f"% ال{escaped} %"
    return f"% ال{escaped}%"


def _to_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(_CENTS, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None


def parse_budget(value: object) -> Decimal | None:
    """Parse an optional maximum price, rejecting junk instead of ignoring it.

    A ``None`` budget means "no filter". Anything else must be a positive,
    finite number: silently treating an invalid budget as ``None`` would drop
    the filter and return unrelated products, which is worse than an error.
    """

    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("max_price must be a positive number")
    parsed = _to_decimal(value)
    if parsed is None or not parsed.is_finite() or parsed <= 0:
        raise ValueError("max_price must be a positive number")
    return parsed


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
    return " OR ".join(
        f"(' ' || {column} || ' ') LIKE :{key} ESCAPE '\\'" for key in keys
    )


def _term_keys(
    prefix: str, terms: tuple[str, ...], params: dict[str, object]
) -> list[str]:
    """Register LIKE parameters for one concept and return their names.

    Each term is matched at a word start. Arabic terms also get a variant that
    accepts the definite article, so ``كرياتين`` matches ``الكرياتين``.
    """

    keys: list[str] = []
    for index, term in enumerate(terms):
        key = f"{prefix}_{index}"
        params[key] = word_like_pattern(term)
        keys.append(key)
        if not term.isascii():
            article_key = f"{key}_al"
            params[article_key] = arabic_article_pattern(term)
            keys.append(article_key)
    return keys


def query_subtype_hint(query: str) -> str | None:
    """Return the subtype a query word implies, if any.

    ``واي`` is a subtype of protein, not another word for the whole category:
    a customer asking for whey must not receive beef or casein products. The
    keywords come from ``subtype_rules.yaml`` so the importer and the search
    layer agree on what a subtype means. Only the whey rule is used; other
    subtype words stay ordinary search terms.
    """

    group = load_subtype_rules().groups.get("whey_protein")
    if group is None:
        return None
    for rule in group.rules:
        if rule.tag != "whey":
            continue
        if any(contains_term(query, keyword) for keyword in rule.keywords):
            return "whey"
    return None


def _search_sql(
    query: str,
    *,
    category_key: str | None,
    subtype: str | None,
    max_price: Decimal | int | float | str | None,
) -> _SearchQuery | None:
    """Build the ranked inner SELECT.

    Returns the SQL, its parameters, the number of search concepts and the
    pieces needed to explain the result, or ``None`` when the query has no
    usable concepts after stopword and phrase handling.
    """

    if subtype is None:
        subtype = query_subtype_hint(query)
    terms = parse_query(query)
    if not terms:
        return None

    params: dict[str, object] = {}
    score_parts: list[str] = []
    matched_parts: list[str] = []
    token_conditions: list[str] = []

    for term_index, term in enumerate(terms):
        keys = _term_keys(f"q{term_index}", term.alternatives, params)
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
        token_conditions.append(all_cond)

    # A phrase query is more specific than its words. The bonus uses the query
    # phrase and every multi-word synonym alternative, so ``فيتامين د`` still
    # rewards the name ``فيتامين D3`` even though the spelling differs. A bare
    # single-word query with no multi-word alternative keeps the documented
    # 3/2 weights.
    bonus_phrases: list[str] = []
    phrase = " ".join(term.surface for term in terms)
    if len(terms) > 1 or " " in phrase:
        bonus_phrases.append(phrase)
    for term in terms:
        bonus_phrases.extend(
            alternative
            for alternative in term.alternatives
            if " " in alternative
        )
    if bonus_phrases:
        bonus_keys: list[str] = []
        for index, bonus_phrase in enumerate(dict.fromkeys(bonus_phrases)):
            key = f"bonus_{index}"
            params[key] = f"% {escape_like(bonus_phrase)} %"
            bonus_keys.append(key)
        brand_bonus = " OR ".join(
            f"(' ' || p.brand_norm || ' ') LIKE :{key} ESCAPE '\\'"
            for key in bonus_keys
        )
        name_bonus = " OR ".join(
            f"(' ' || p.name_norm || ' ') LIKE :{key} ESCAPE '\\'"
            for key in bonus_keys
        )
        score_parts.append(
            "CASE "
            f"WHEN ({brand_bonus}) THEN {BRAND_PHRASE_BONUS} "
            f"WHEN ({name_bonus}) THEN {NAME_PHRASE_BONUS} "
            "ELSE 0 END"
        )

    filters: list[str] = []
    if category_key:
        params["category_key"] = category_key
        filters.append("p.category_key = :category_key")
    if subtype:
        params["subtype"] = f'%"{escape_like(subtype)}"%'
        filters.append("CAST(p.subtypes AS TEXT) LIKE :subtype ESCAPE '\\'")
    if max_price is not None:
        parsed_max = parse_budget(max_price)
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
    return _SearchQuery(
        inner=inner,
        params=params,
        term_count=len(terms),
        token_conditions=tuple(token_conditions),
        surfaces=tuple(term.surface for term in terms),
        filter_sql=filter_sql,
    )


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


def _match_counts(session: Session, built: _SearchQuery) -> tuple[int, int]:
    """Return ``(any_token_matches, all_token_matches)`` for the whole scope."""

    statement = _bind_search(
        text(
            f"""
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(
                       CASE WHEN matched_tokens >= :required_tokens
                            THEN 1 ELSE 0 END
                   ), 0) AS full_matches
            FROM ({built.inner}) AS ranked
            WHERE score > 0
            """
        ),
        built.params,
    )
    row = session.execute(
        statement,
        {**built.params, "required_tokens": built.term_count},
    ).one()
    return int(row[0] or 0), int(row[1] or 0)


def _unmatched_tokens(
    session: Session, built: _SearchQuery
) -> tuple[str, ...]:
    """Return query concepts that match no product in the searched scope."""

    if not built.token_conditions:
        return ()
    columns = ", ".join(
        f"MAX(CASE WHEN {condition} THEN 1 ELSE 0 END) AS t{index}"
        for index, condition in enumerate(built.token_conditions)
    )
    statement = _bind_search(
        text(
            f"""
            SELECT {columns}
            FROM products p
            WHERE p.is_active = 1{built.filter_sql}
            """
        ),
        built.params,
    )
    row = session.execute(statement, built.params).one()
    return tuple(
        surface
        for index, surface in enumerate(built.surfaces)
        if not int(row[index] or 0)
    )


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

    Query concepts are expanded through the synonym file. Multi-token queries
    are restricted to products that match every concept; when no product does,
    the search falls back to any-concept matches. A product's score is the sum
    of the best location weight per concept (name 3, brand/category 2) plus an
    exact phrase bonus.
    """

    if limit <= 0:
        return []
    page = search_products_page(
        session,
        query,
        category_key=category_key,
        subtype=subtype,
        max_price=max_price,
        limit=limit,
    )
    return list(page.items)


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
    """Return one page of ranked search matches plus the real total.

    The result set is all-token first: if any product matches every concept,
    only those products are returned and ``matched_all_tokens`` is true.
    Otherwise the any-token matches are returned. ``unmatched_tokens`` names
    the concepts that matched nothing in the searched scope, so the model can
    say which qualifier it had to ignore.
    """

    offset = max(0, int(offset))
    limit = max(0, min(int(limit), MAX_LIMIT))
    built = _search_sql(
        query,
        category_key=category_key,
        subtype=subtype,
        max_price=max_price,
    )
    if built is None:
        return ProductPage(items=(), total=0, offset=offset)

    total_any, total_all = _match_counts(session, built)
    matched_all_tokens = total_all > 0
    total = total_all if matched_all_tokens else total_any
    unmatched_tokens = _unmatched_tokens(session, built)

    if total == 0 or limit == 0:
        return ProductPage(
            items=(),
            total=total,
            offset=offset,
            matched_all_tokens=matched_all_tokens,
            unmatched_tokens=unmatched_tokens,
        )

    min_tokens = built.term_count if matched_all_tokens else 1
    statement = _bind_search(
        text(
            f"""
            SELECT id, score, matched_tokens
            FROM ({built.inner}) AS ranked
            WHERE score > 0 AND matched_tokens >= :min_tokens
            ORDER BY matched_tokens DESC, score DESC, name_norm ASC, id ASC
            LIMIT :limit OFFSET :offset
            """
        ),
        built.params,
    )
    rows = session.execute(
        statement,
        {
            **built.params,
            "min_tokens": min_tokens,
            "limit": limit,
            "offset": offset,
        },
    ).mappings().all()
    return ProductPage(
        items=tuple(_hydrate(session, rows)),
        total=total,
        offset=offset,
        matched_all_tokens=matched_all_tokens,
        unmatched_tokens=unmatched_tokens,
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


def _brand_statement(*, category_key: str | None, budget: Decimal | None):
    """Grouped brand query shared by the full list and the paged version."""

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
    )
    if category_key:
        statement = statement.where(Product.category_key == category_key)
    if budget is not None:
        statement = statement.where(
            ProductVariant.price.is_not(None), ProductVariant.price <= budget
        )
    return statement


def _brand_summary(row, min_prices: dict[str, tuple[Decimal, str]] | None = None) -> BrandSummary:
    brand_key, brand, brand_en, product_count, variant_count = row
    cheapest = (min_prices or {}).get(brand_key)
    return BrandSummary(
        brand_key=brand_key,
        brand=brand,
        brand_en=brand_en,
        product_count=int(product_count),
        variant_count=int(variant_count),
        min_price=cheapest[0] if cheapest else None,
        min_currency=cheapest[1] if cheapest else None,
    )


def _brand_min_prices(
    session: Session,
    *,
    category_key: str | None,
    budget: Decimal | None,
) -> dict[str, tuple[Decimal, str]]:
    """Cheapest priced variant per brand under the same filters as brands."""

    statement = (
        select(Product.brand_key, ProductVariant.price, ProductVariant.currency)
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .where(
            Product.is_active.is_(True),
            ProductVariant.is_active.is_(True),
            ProductVariant.price.is_not(None),
        )
        .order_by(ProductVariant.price.asc())
    )
    if category_key:
        statement = statement.where(Product.category_key == category_key)
    if budget is not None:
        statement = statement.where(ProductVariant.price <= budget)

    cheapest: dict[str, tuple[Decimal, str]] = {}
    for brand_key, price, currency in session.execute(statement).all():
        if brand_key not in cheapest:
            cheapest[brand_key] = (Decimal(price), currency or "EGP")
    return cheapest


def list_brands(
    session: Session,
    *,
    category_key: str | None = None,
    max_price: Decimal | int | float | str | None = None,
) -> tuple[BrandSummary, ...]:
    """Return every brand with product and variant counts, biggest first.

    ``max_price`` keeps only brands with at least one affordable active variant,
    so the brand list never offers a brand the budget cannot reach.
    """

    statement = _brand_statement(
        category_key=category_key,
        budget=parse_budget(max_price),
    ).order_by(
        func.count(func.distinct(Product.id)).desc(),
        Product.brand_key.asc(),
    )
    min_prices = _brand_min_prices(
        session, category_key=category_key, budget=parse_budget(max_price)
    )
    return tuple(
        _brand_summary(row, min_prices) for row in session.execute(statement).all()
    )


def list_brands_page(
    session: Session,
    *,
    category_key: str | None = None,
    max_price: Decimal | int | float | str | None = None,
    offset: int = 0,
    limit: int = DEFAULT_LIMIT,
) -> BrandPage:
    """Return one SQL-paged brand page plus the real total."""

    limit = max(0, min(int(limit), MAX_LIMIT))
    offset = max(0, int(offset))
    base = _brand_statement(
        category_key=category_key,
        budget=parse_budget(max_price),
    )
    total = int(
        session.scalar(select(func.count()).select_from(base.subquery())) or 0
    )
    if total == 0 or limit == 0:
        return BrandPage(items=(), total=total, offset=offset)

    statement = (
        base.order_by(
            func.count(func.distinct(Product.id)).desc(),
            Product.brand_key.asc(),
        )
        .offset(offset)
        .limit(limit)
    )
    min_prices = _brand_min_prices(
        session, category_key=category_key, budget=parse_budget(max_price)
    )
    return BrandPage(
        items=tuple(
            _brand_summary(row, min_prices) for row in session.execute(statement).all()
        ),
        total=total,
        offset=offset,
    )


def _apply_product_filters(
    statement,
    *,
    category_key: str | None,
    brand_key: str | None,
    subtype: str | None,
    max_price: Decimal | None,
):
    statement = statement.where(Product.is_active.is_(True))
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
    budget = parse_budget(max_price)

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
        select(Product),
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
        # Refresh an already-loaded instance so a variant added earlier in the
        # same session is visible; otherwise the cached collection can be stale.
        .execution_options(populate_existing=True)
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
    budget = parse_budget(max_price)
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
    "BRAND_PHRASE_BONUS",
    "BrandPage",
    "BrandSummary",
    "CategorySummary",
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "NAME_PHRASE_BONUS",
    "ProductPage",
    "ProductResult",
    "VariantDetails",
    "VariantResult",
    "arabic_article_pattern",
    "escape_like",
    "get_details",
    "get_product",
    "get_variants",
    "like_pattern",
    "list_brands",
    "list_brands_page",
    "list_categories",
    "list_products",
    "parse_budget",
    "query_subtype_hint",
    "search_products",
    "search_products_page",
    "word_like_pattern",
]
