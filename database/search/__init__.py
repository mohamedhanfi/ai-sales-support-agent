"""Search helpers: normalization, synonyms and plain-SQL catalog queries."""

from database.search.normalize import normalize, normalize_digits, tokenize
from database.search.products import (
    BrandSummary,
    CategorySummary,
    ProductPage,
    ProductResult,
    VariantDetails,
    VariantResult,
    escape_like,
    get_details,
    get_product,
    get_variants,
    like_pattern,
    list_brands,
    list_categories,
    list_products,
    search_products,
    search_products_page,
)
from database.search.synonyms import (
    SynonymIndex,
    expand_token,
    get_synonyms,
    load_synonyms,
)

__all__ = [
    "BrandSummary",
    "CategorySummary",
    "ProductPage",
    "ProductResult",
    "SynonymIndex",
    "VariantDetails",
    "VariantResult",
    "escape_like",
    "expand_token",
    "get_details",
    "get_product",
    "get_synonyms",
    "get_variants",
    "like_pattern",
    "list_brands",
    "list_categories",
    "list_products",
    "load_synonyms",
    "normalize",
    "normalize_digits",
    "search_products",
    "search_products_page",
    "tokenize",
]
