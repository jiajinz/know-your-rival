from datetime import date
from decimal import Decimal
from pathlib import Path

from know_your_rival.adapters.shopify_orders import read_orders, summarize_orders
from know_your_rival.comparison import Status, compare
from know_your_rival.matching import MatchStatus, ProductMatch, compare_confirmed_listings
from know_your_rival.metrics import derive_store_metrics
from know_your_rival.model import Confidence, EntityType, Observation, SourceRef, Unit
from know_your_rival.report import render_report

FIXTURE = Path(__file__).parent / "fixtures" / "shopify_orders_synthetic.csv"
PERIOD = (date(2026, 3, 1), date(2026, 3, 31))
SRC = SourceRef("test_source", "peer.csv", (2,))


def obs(
    metric,
    value,
    *,
    unit=Unit.COUNT,
    currency=None,
    confidence=Confidence.ACTUAL,
    entity_id="store",
    entity_type=EntityType.OWN_STORE,
    marketplace="US",
    period=PERIOD,
    null_reason=None,
):
    return Observation(
        entity_type=entity_type,
        entity_id=entity_id,
        metric=metric,
        value=None if value is None else Decimal(str(value)),
        unit=unit,
        currency=currency,
        period_start=period[0],
        period_end=period[1],
        marketplace=marketplace,
        confidence=confidence,
        source=SRC,
        null_reason=null_reason if value is None else None,
    )


def row_for(rows, metric):
    return next(r for r in rows if r.metric == metric)


def test_comparable_row_has_difference_relative_and_direction():
    own = [obs("units_sold", 120)]
    peer = [obs("units_sold", 100)]
    row = row_for(compare(own, peer), "units_sold")
    assert row.status is Status.COMPARABLE
    assert row.abs_diff == Decimal(20)
    assert row.rel_diff_pct == Decimal(20)
    assert row.peer_leads is False


def test_peer_ahead_is_flagged_for_higher_is_better_metric():
    row = row_for(compare([obs("sessions", 50)], [obs("sessions", 80)]), "sessions")
    assert row.peer_leads is True


def test_direction_inverted_for_refunds():
    row = row_for(
        compare(
            [obs("refunded_amount", 10, unit=Unit.CURRENCY, currency="USD")],
            [obs("refunded_amount", 30, unit=Unit.CURRENCY, currency="USD")],
        ),
        "refunded_amount",
    )
    assert row.peer_leads is False  # peer has more refunds, which is not an advantage


def test_currency_mismatch_blocks_comparison():
    rows = compare(
        [obs("subtotal_sales", 10, unit=Unit.CURRENCY, currency="USD")],
        [obs("subtotal_sales", 10, unit=Unit.CURRENCY, currency="EUR")],
    )
    row = row_for(rows, "subtotal_sales")
    assert row.status is Status.BLOCKED
    assert "currencies" in row.reason


def test_different_period_blocks_comparison():
    rows = compare(
        [obs("units_sold", 5)],
        [obs("units_sold", 5, period=(date(2026, 4, 1), date(2026, 4, 30)))],
    )
    assert row_for(rows, "units_sold").status is Status.BLOCKED


def test_unknown_peer_value_blocks_with_reason_and_never_zero():
    rows = compare([obs("units_sold", 5)], [obs("units_sold", None, null_reason="blank in source file")])
    row = row_for(rows, "units_sold")
    assert row.status is Status.BLOCKED
    assert "peer is unknown" in row.reason
    assert row.abs_diff is None


def test_missing_metric_on_one_side_is_blocked():
    rows = compare([obs("sessions", 5)], [])
    assert row_for(rows, "sessions").reason == "peer value not provided"


def test_mixed_labels_are_comparable_but_labeled():
    rows = compare(
        [obs("units_sold", 10)],
        [obs("units_sold", 12, confidence=Confidence.ESTIMATED)],
    )
    row = row_for(rows, "units_sold")
    assert row.status is Status.COMPARABLE
    assert "labels differ" in row.reason


def test_zero_peer_gives_no_relative_difference():
    row = row_for(compare([obs("units_sold", 4)], [obs("units_sold", 0)]), "units_sold")
    assert row.abs_diff == Decimal(4)
    assert row.rel_diff_pct is None


def test_derived_average_order_value_and_refund_rate_from_fixture():
    result = read_orders(FIXTURE)
    summary = summarize_orders(
        result,
        entity_id="store",
        marketplace="US",
        period_start=PERIOD[0],
        period_end=PERIOD[1],
        source_file=FIXTURE.name,
    )
    derived = {o.metric: o for o in derive_store_metrics(summary.observations)}
    assert derived["average_order_value"].value == Decimal("52.5")  # 105.00 / 2 orders
    assert derived["refund_rate_pct"].value == Decimal("15") / Decimal("105") * Decimal(100)
    assert derived["average_order_value"].confidence is Confidence.ACTUAL


def test_derived_metric_stays_unknown_when_input_unknown():
    base = [
        obs("orders_count", 2, entity_type=EntityType.OWN_STORE),
        obs(
            "subtotal_sales",
            None,
            unit=Unit.CURRENCY,
            currency=None,
            null_reason="one or more in-scope orders have a blank Subtotal",
        ),
    ]
    aov = {o.metric: o for o in derive_store_metrics(base)}["average_order_value"]
    assert aov.value is None
    assert "unknown input" in aov.null_reason


def test_derived_zero_orders_is_unknown_not_zero():
    base = [
        obs("orders_count", 0),
        obs("subtotal_sales", 0, unit=Unit.CURRENCY, currency="USD"),
    ]
    aov = {o.metric: o for o in derive_store_metrics(base)}["average_order_value"]
    assert aov.value is None
    assert aov.null_reason == "no orders in the period"


def test_only_confirmed_matches_are_compared():
    own = [obs("sessions", 10, entity_type=EntityType.LISTING, entity_id="OWN1")]
    peer = [obs("sessions", 20, entity_type=EntityType.LISTING, entity_id="PEER1")]
    matches = [
        ProductMatch("OWN1", "PEER1", MatchStatus.CANDIDATE, "same title"),
        ProductMatch("OWN1", "PEER1", MatchStatus.CONFIRMED, "same ASIN in both reports"),
    ]
    results = compare_confirmed_listings(own, peer, matches)
    assert len(results) == 1
    assert next(iter(results.values()))[0].status is Status.COMPARABLE


def test_report_contains_required_sections_and_questions_not_verdicts():
    own = [obs("units_sold", 10), obs("sessions", 5)]
    peer = [obs("units_sold", 20), obs("sessions", None, null_reason="blank in source file")]
    rows = compare(own, peer)
    text = render_report(
        title="Test report",
        own_label="Our store",
        peer_label="Peer A",
        scope=["Period: March 2026", "Marketplace: US"],
        store_rows=rows,
        listing_results={},
        candidate_matches=[ProductMatch("OWN1", "PEER9", MatchStatus.CANDIDATE, "same title")],
        issues=[],
    )
    for heading in [
        "## Scope",
        "## Store comparison",
        "## Where the peer is ahead",
        "## Where we are ahead",
        "## Follow-up questions",
        "## Data gaps",
        "## Candidate matches (not compared)",
        "## Data quality",
    ]:
        assert heading in text
    assert "Peer A is ahead" in text
    assert "what differs in listing" in text
    assert "unknown" in text
    assert "OWN1 vs PEER9" in text
