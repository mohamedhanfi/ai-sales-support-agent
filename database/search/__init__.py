"""Search helpers: normalization, synonyms and plain-SQL product search."""

from database.search.normalize import normalize, normalize_digits, tokenize
from database.search.products import (
    ProductSearchResult,
    escape_like,
    like_pattern,
    search_products,
)
from database.search.synonyms import (
    SynonymIndex,
    expand_token,
    get_synonyms,
    load_synonyms,
)

__all__ = [
    "ProductSearchResult",
    "SynonymIndex",
    "escape_like",
    "expand_token",
    "get_synonyms",
    "like_pattern",
    "load_synonyms",
    "normalize",
    "normalize_digits",
    "search_products",
    "tokenize",
]
