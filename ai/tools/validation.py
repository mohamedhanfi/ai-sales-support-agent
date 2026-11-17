"""Argument validation for tool calls (SID 5.4).

The model writes JSON, so a field declared ``integer`` can still arrive as a
boolean, a float, a numeric string, or a long paragraph. Each tool binding
validates its own arguments through these helpers instead of calling ``int()``
or ``str()`` blindly: an invalid argument becomes one clear error that the
agent reports back to the model, while a valid one is converted exactly once.

The rules are the same for every tool:

* ids and pagination values are integers, never booleans or floats;
* ids are positive;
* text fields are strings, non-empty where required, and length-capped;
* a maximum price is a positive, finite number or ``None``;
* blank optional filters mean "no filter".
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, NoReturn

from database.search.normalize import normalize_digits

MAX_QUERY_LENGTH = 200
MAX_FILTER_LENGTH = 80
MAX_REASON_LENGTH = 40
PRICE_QUANTUM = Decimal("0.01")


class ToolArgumentError(ValueError):
    """A tool call carried an argument the tool cannot use."""


def _fail(field: str, message: str) -> NoReturn:
    raise ToolArgumentError(f"{field} {message}")


def require_arguments(arguments: object) -> dict[str, Any]:
    """Return the raw argument mapping, rejecting anything else."""

    if arguments is None:
        return {}
    if not isinstance(arguments, dict):
        raise ToolArgumentError("tool arguments must be an object")
    return arguments


def require_int(
    value: object,
    field: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    """Accept an int or a plain digit string, never a bool or a float."""

    if isinstance(value, bool):
        _fail(field, "must be an integer, not a boolean")
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        result = int(value.strip())
    else:
        _fail(field, "must be an integer")
    if minimum is not None and result < minimum:
        _fail(field, f"must be at least {minimum}")
    if maximum is not None and result > maximum:
        _fail(field, f"must be at most {maximum}")
    return result


def optional_int(
    value: object,
    field: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    if value is None:
        return None
    return require_int(value, field, minimum=minimum, maximum=maximum)


def require_text(
    value: object,
    field: str,
    *,
    required: bool = True,
    max_length: int = MAX_QUERY_LENGTH,
) -> str | None:
    """Return a cleaned string, or ``None`` for a blank optional filter."""

    if value is None:
        if required:
            _fail(field, "is required")
        return None
    if not isinstance(value, str):
        _fail(field, "must be a string")
    text = value.strip()
    if len(text) > max_length:
        _fail(field, f"must be at most {max_length} characters")
    if not text:
        if required:
            _fail(field, "must not be empty")
        return None
    return text


def optional_text(
    value: object,
    field: str,
    *,
    max_length: int = MAX_FILTER_LENGTH,
) -> str | None:
    return require_text(value, field, required=False, max_length=max_length)


def optional_price(value: object, field: str = "max_price") -> Decimal | None:
    """Validate an optional budget without ever dropping the filter silently."""

    if value is None:
        return None
    if isinstance(value, bool):
        _fail(field, "must be a positive number")
    if isinstance(value, str) and not value.strip():
        return None
    candidate = normalize_digits(str(value)).strip()
    try:
        amount = Decimal(candidate)
    except (InvalidOperation, ValueError):
        _fail(field, "must be a positive number")
    if not amount.is_finite() or amount <= 0:
        _fail(field, "must be a positive number")
    return amount.quantize(PRICE_QUANTUM, rounding=ROUND_HALF_UP)


def require_id_list(
    value: object,
    field: str,
    *,
    minimum: int = 2,
    maximum: int = 4,
) -> list[int]:
    """Validate a list of distinct positive ids, keeping the caller's order."""

    if not isinstance(value, (list, tuple)):
        _fail(field, "must be a list of integers")
    if not minimum <= len(value) <= maximum:
        _fail(field, f"must contain {minimum} to {maximum} ids")
    ids = [
        require_int(item, f"{field}[{index}]")
        for index, item in enumerate(value)
    ]
    if len(set(ids)) != len(ids):
        _fail(field, "must not contain duplicate ids")
    return ids


__all__ = [
    "MAX_FILTER_LENGTH",
    "MAX_QUERY_LENGTH",
    "MAX_REASON_LENGTH",
    "ToolArgumentError",
    "optional_int",
    "optional_price",
    "optional_text",
    "require_arguments",
    "require_id_list",
    "require_int",
    "require_text",
]
