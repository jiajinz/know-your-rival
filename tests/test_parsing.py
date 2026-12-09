from decimal import Decimal

import pytest

from know_your_rival.parsing import CURRENCY_SYMBOLS, ParseError, parse_count, parse_decimal, parse_percent


def test_blank_cells_are_unknown_not_zero():
    assert parse_decimal("") is None
    assert parse_decimal("   ") is None
    assert parse_decimal(None) is None
    assert parse_count("") is None
    assert parse_percent("") is None


def test_plain_and_grouped_numbers():
    assert parse_decimal("120.00") == Decimal("120.00")
    assert parse_decimal("1,234.50") == Decimal("1234.50")
    assert parse_decimal("1,200") == Decimal("1200")


def test_currency_symbols_only_when_allowed():
    assert parse_decimal("$1,200.00", symbols=CURRENCY_SYMBOLS) == Decimal("1200.00")
    assert parse_decimal("-$5.00", symbols=CURRENCY_SYMBOLS) == Decimal("-5.00")
    with pytest.raises(ParseError):
        parse_decimal("$5.00")


@pytest.mark.parametrize("raw", ["1,5", "12,34", "1,23,456", "N/A", "abc", "1e5", "NaN"])
def test_ambiguous_or_malformed_numbers_are_rejected(raw):
    with pytest.raises(ParseError):
        parse_decimal(raw)


def test_count_must_be_whole():
    assert parse_count("60") == Decimal("60")
    with pytest.raises(ParseError):
        parse_count("1.5")


def test_percent_requires_sign():
    assert parse_percent("12.5%") == Decimal("12.5")
    assert parse_percent("95.00 %") == Decimal("95.00")
    with pytest.raises(ParseError):
        parse_percent("12.5")
