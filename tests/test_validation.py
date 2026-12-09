from datetime import date
from decimal import Decimal

from know_your_rival.model import Confidence, EntityType, Observation, SourceRef, Unit
from know_your_rival.validation import validate

SOURCE = SourceRef("test_source", "file.csv", (2,))


def obs(**overrides):
    base = dict(
        entity_type=EntityType.LISTING,
        entity_id="B0DEMO0001",
        metric="buy_box_percentage",
        value=Decimal("95"),
        unit=Unit.PERCENT,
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


def codes(report):
    return {issue.code for issue in report.issues}


def test_clean_observations_pass():
    assert validate([obs()]).ok


def test_duplicate_observation_is_an_error():
    report = validate([obs(), obs()])
    assert "duplicate_observation" in codes(report)
    assert not report.ok


def test_percent_outside_range_is_an_error():
    report = validate([obs(value=Decimal("120"))])
    assert "percent_out_of_range" in codes(report)


def test_negative_count_is_a_warning_not_an_error():
    report = validate([obs(metric="sessions", unit=Unit.COUNT, value=Decimal("-3"))])
    assert "negative_value" in codes(report)
    assert report.ok


def test_mixed_currency_in_same_period_is_an_error():
    usd = obs(metric="sales", unit=Unit.CURRENCY, value=Decimal("10"), currency="USD", entity_id="S1")
    eur = obs(metric="sales2", unit=Unit.CURRENCY, value=Decimal("10"), currency="EUR", entity_id="S1")
    report = validate([usd, eur])
    assert "mixed_currency" in codes(report)


def test_unknown_values_are_counted_as_info():
    unknown = obs(value=None, null_reason="blank in source file")
    report = validate([unknown])
    assert "unknown_values" in codes(report)
    assert report.ok
