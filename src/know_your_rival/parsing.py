"""Strict cell parsing.

Rules:
- A blank cell is unknown: the parser returns None, and the caller records a reason.
- A non-blank cell that is not in the expected format raises ParseError.
  It is never guessed, rounded, or treated as zero.
- Numbers use US format: comma as thousands separator, dot as decimal point.
  A comma in any other position is rejected, so "1,5" cannot silently become 15.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

CURRENCY_SYMBOLS = "$€£¥"

_PLAIN_NUMBER = re.compile(r"^\d+(\.\d+)?$")
_GROUPED_NUMBER = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")


class ParseError(ValueError):
    """A non-blank cell could not be read as the expected type."""


def _is_blank(raw: str | None) -> bool:
    return raw is None or raw.strip() == ""


def parse_decimal(raw: str | None, *, symbols: str = "") -> Decimal | None:
    """Parse a plain or thousands-grouped decimal, optionally with a leading minus sign.

    `symbols` lists characters (such as currency signs) that may appear before or after the number.
    """
    if _is_blank(raw):
        return None
    assert raw is not None
    text = raw.strip()

    negative = text.startswith("-")
    if negative:
        text = text[1:].strip()

    while text and text[0] in symbols:
        text = text[1:].strip()
    while text and text[-1] in symbols:
        text = text[:-1].strip()

    if not (_PLAIN_NUMBER.match(text) or _GROUPED_NUMBER.match(text)):
        raise ParseError(f"not a plain number: {raw!r}")

    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation as exc:  # pragma: no cover - the regex already guarantees a number
        raise ParseError(f"not a number: {raw!r}") from exc

    return -value if negative else value


def parse_count(raw: str | None) -> Decimal | None:
    """Parse a whole-number count such as sessions or units. Fractions are rejected."""
    value = parse_decimal(raw)
    if value is None:
        return None
    if value != value.to_integral_value():
        raise ParseError(f"count must be a whole number: {raw!r}")
    return value


def parse_percent(raw: str | None) -> Decimal | None:
    """Parse a percentage that must end with a % sign. Returns percentage points.

    "12.5%" becomes Decimal("12.5"). A bare "12.5" is rejected because its meaning is ambiguous.
    """
    if _is_blank(raw):
        return None
    assert raw is not None
    text = raw.strip()
    if not text.endswith("%"):
        raise ParseError(f"percent must end with '%': {raw!r}")
    return parse_decimal(text[:-1])
