from datetime import date
from decimal import Decimal

import pytest

from know_your_rival.model import Confidence, EntityType, Observation, SourceRef, Unit

SOURCE = SourceRef("test_source", "file.csv", (2,))


def make(**overrides):
    base = dict(
        entity_type=EntityType.OWN_STORE,
        entity_id="demo-store",
        metric="orders_count",
        value=Decimal("2"),
        unit=Unit.COUNT,
        currency=None,
        period_start=date(2026, 3, 1),
        period_end=date(2026, 3, 31),
        marketplace="US",
        confidence=Confidence.ACTUAL,
        source=SOURCE,
        null_reason=None,
    )
    base.update(overrides)
    return Observation(**base)


def test_valid_observation_is_accepted():
    assert make().value == Decimal("2")


def test_float_values_are_rejected():
    with pytest.raises(TypeError):
        make(value=2.0)


def test_unknown_value_needs_a_reason():
    with pytest.raises(ValueError):
        make(value=None, null_reason=None)
    assert make(value=None, null_reason="blank in source file").value is None


def test_known_value_cannot_carry_a_reason():
    with pytest.raises(ValueError):
        make(null_reason="should not be here")


def test_currency_unit_needs_valid_code_when_value_is_known():
    with pytest.raises(ValueError):
        make(unit=Unit.CURRENCY, currency=None, value=Decimal("10"))
    with pytest.raises(ValueError):
        make(unit=Unit.CURRENCY, currency="usd", value=Decimal("10"))
    assert make(unit=Unit.CURRENCY, currency="USD", value=Decimal("10")).currency == "USD"


def test_unknown_currency_value_may_omit_currency():
    obs = make(unit=Unit.CURRENCY, currency=None, value=None, null_reason="no in-scope orders")
    assert obs.currency is None


def test_currency_forbidden_on_non_currency_units():
    with pytest.raises(ValueError):
        make(unit=Unit.COUNT, currency="USD")


def test_period_order_is_checked():
    with pytest.raises(ValueError):
        make(period_start=date(2026, 4, 1), period_end=date(2026, 3, 1))


def test_source_rows_must_be_positive_and_present():
    with pytest.raises(ValueError):
        SourceRef("test_source", "file.csv", ())
    with pytest.raises(ValueError):
        SourceRef("test_source", "file.csv", (0,))
