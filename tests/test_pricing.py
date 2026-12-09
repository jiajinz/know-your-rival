from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from know_your_rival.cli import main
from know_your_rival.matching import MatchStatus, ProductMatch
from know_your_rival.model import Confidence, SchemaError, SourceRef
from know_your_rival.pricing import (
    Position,
    PriceSnapshot,
    Promo,
    PromoType,
    build_series,
    pair_pricing,
    position_for,
    read_price_snapshots,
    read_promos,
)
from know_your_rival.pricing_report import render_pricing

FIX = Path(__file__).parent / "fixtures"
PRICES = FIX / "prices_synthetic.csv"
PROMOS = FIX / "promos_synthetic.csv"
HEADER = "owner,product_id,observed_at,price,compare_at_price,currency,confidence,source_name"
BASE = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)
SRC = SourceRef("test_source", "x.csv", (2,))


def snap(owner, product, day, price, compare=None, currency="USD", confidence=Confidence.ACTUAL):
    return PriceSnapshot(
        owner=owner,
        product_id=product,
        observed_at=BASE + timedelta(days=day),
        price=Decimal(str(price)),
        compare_at=None if compare is None else Decimal(str(compare)),
        currency=currency,
        confidence=confidence,
        source=SRC,
    )


def write(tmp_path, *rows, header=HEADER):
    path = tmp_path / "prices.csv"
    path.write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")
    return path


# ----- reading ------------------------------------------------------------


def test_fixture_reads_without_issues():
    result = read_price_snapshots(PRICES)
    assert result.issues == ()
    assert len(result.snapshots) == 16
    assert result.snapshots[0].price == Decimal("24.00")


@pytest.mark.parametrize(
    "row",
    [
        "own,P1,2026-03-01T09:00:00+00:00,10.00,8.00,USD,actual,src",  # compare below price
        "own,P1,2026-03-01T09:00:00,10.00,,USD,actual,src",  # naive time
        "own,P1,2026-03-01T09:00:00+00:00,10.00,,usd,actual,src",  # currency
        "own,P1,2026-03-01T09:00:00+00:00,10.00,,USD,inferred,src",  # inferred prices not allowed
        "own,P1,2026-03-01T09:00:00+00:00,0,,USD,actual,src",  # zero price
        "own,P1,2026-03-01T09:00:00+00:00,10.00,,USD,actual,",  # no source
    ],
)
def test_bad_price_rows_are_reported_and_skipped(tmp_path, row):
    result = read_price_snapshots(write(tmp_path, row))
    assert result.snapshots == ()
    assert result.issues[0].code == "invalid_price_row"


def test_blank_price_is_a_note(tmp_path):
    result = read_price_snapshots(write(tmp_path, "own,P1,2026-03-01T09:00:00+00:00,,,USD,actual,src"))
    assert result.snapshots == ()
    assert result.issues[0].code == "blank_price"
    assert result.issues[0].severity == "info"


def test_missing_price_columns_raise(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("owner,product_id\nown,P1\n", encoding="utf-8")
    with pytest.raises(SchemaError):
        read_price_snapshots(path)


def test_promo_reading_and_bad_rows(tmp_path):
    result = read_promos(PROMOS)
    assert result.issues == ()
    assert {p.promo_type for p in result.promos} == {PromoType.PERCENT_OFF, PromoType.BUNDLE}
    path = tmp_path / "promos.csv"
    path.write_text(
        "owner,product_id,promo_type,start_date,end_date,detail,confidence,source_name\n"
        "own,P1,percent_off,2026-03-10,2026-03-01,backwards,actual,src\n"
        "own,P1,discount_hard,2026-03-01,2026-03-02,bad type,actual,src\n",
        encoding="utf-8",
    )
    bad = read_promos(path)
    assert bad.promos == ()
    assert [issue.code for issue in bad.issues] == ["invalid_promo_row", "invalid_promo_row"]


# ----- series -------------------------------------------------------------


def test_median_for_odd_and_even_counts():
    odd = build_series([snap("own", "P", d, p) for d, p in [(0, 1), (1, 3), (2, 2)]], [], [])
    even = build_series([snap("own", "P", d, p) for d, p in [(0, 1), (1, 2), (2, 3), (3, 4)]], [], [])
    assert odd[0].median == Decimal(2)
    assert even[0].median == Decimal("2.5")


def test_discount_share_ignores_rows_without_compare_price():
    series = build_series(
        [snap("own", "P", 0, 9, compare=10), snap("own", "P", 1, 9), snap("own", "P", 2, 10, compare=10)],
        [],
        [],
    )[0]
    assert series.discount_share == Decimal("0.5")


def test_cuts_and_rises_are_counted_between_neighbours():
    series = build_series([snap("own", "P", d, p) for d, p in [(0, 10), (1, 9), (2, 9), (3, 11), (4, 8)]], [], [])[0]
    assert (series.cuts, series.rises) == (2, 1)


def test_promo_coverage_is_clipped_to_the_window():
    promo = Promo("own", "P", PromoType.PERCENT_OFF, date(2026, 2, 20), date(2026, 3, 3), "x", Confidence.ACTUAL, SRC)
    series = build_series([snap("own", "P", 0, 10), snap("own", "P", 4, 10)], [promo], [])[0]
    # window is 5 days (Mar 1 to Mar 5); promo covers Mar 1 to Mar 3 inside it
    assert series.promo_share == Decimal(3) / Decimal(5)


def test_mixed_currency_series_is_skipped_with_an_error():
    issues: list = []
    series = build_series([snap("own", "P", 0, 10), snap("own", "P", 1, 10, currency="EUR")], [], issues)
    assert series == []
    assert issues[0].code == "mixed_currency"


def test_sample_rule_thresholds():
    enough = build_series([snap("own", "P", d, 10) for d in (0, 7, 14, 21)], [], [])[0]
    short_span = build_series([snap("own", "P", d, 10) for d in (0, 1, 2, 3)], [], [])[0]
    few = build_series([snap("own", "P", d, 10) for d in (0, 14, 21)], [], [])[0]
    assert enough.sample_ok is True
    assert short_span.sample_ok is False
    assert few.sample_ok is False


# ----- position and signals -----------------------------------------------


def series_of(owner, product, prices_and_days):
    return build_series([snap(owner, product, d, p) for d, p in prices_and_days], [], [])[0]


def test_position_thresholds_are_inclusive_at_the_boundaries():
    peer = series_of("peer-a", "Q", [(0, 100), (7, 100), (14, 100), (21, 100)])
    assert (
        position_for(series_of("own", "P", [(0, 110), (7, 110), (14, 110), (21, 110)]), peer).position
        is Position.PREMIUM
    )
    assert position_for(series_of("own", "P", [(0, 90), (7, 90), (14, 90), (21, 90)]), peer).position is Position.VALUE
    assert (
        position_for(series_of("own", "P", [(0, 100), (7, 100), (14, 100), (21, 100)]), peer).position
        is Position.PARITY
    )


def test_price_war_needs_sample_rule_and_cuts_on_both_sides():
    cutting = [(0, 10), (7, 9), (14, 9), (21, 8)]
    own_short = series_of("own", "P", [(0, 10), (1, 9), (2, 9)])
    peer_ok = series_of("peer-a", "Q", cutting)
    assert position_for(own_short, peer_ok).price_war_signal is False
    own_ok = series_of("own", "P", cutting)
    assert position_for(own_ok, peer_ok).price_war_signal is True
    still = series_of("peer-a", "Q", [(0, 10), (7, 10), (14, 10), (21, 10)])
    assert position_for(own_ok, still).price_war_signal is False


def test_pairs_use_only_confirmed_matches_and_matching_currency():
    series = [
        series_of("own", "OWN1", [(0, 10), (7, 10), (14, 10), (21, 10)]),
        series_of("peer-a", "PEER1", [(0, 12), (7, 12), (14, 12), (21, 12)]),
        series_of("peer-a", "PEER2", [(0, 12), (7, 12), (14, 12), (21, 12)]),
    ]
    matches = [
        ProductMatch("OWN1", "PEER1", MatchStatus.CONFIRMED, "asin"),
        ProductMatch("OWN1", "PEER2", MatchStatus.CANDIDATE, "title"),
    ]
    pairs = pair_pricing(series, matches)
    assert [(p.own.product_id, p.peer.product_id) for p in pairs] == [("OWN1", "PEER1")]


# ----- report and CLI ----------------------------------------------------


def test_report_marks_limited_samples_and_asks_questions():
    series = build_series(
        [snap("own", "P", 0, 10), snap("own", "P", 1, 10)] + [snap("peer-a", "Q", d, 12) for d in (0, 7, 14, 21)],
        [],
        [],
    )
    pairs = pair_pricing(series, [ProductMatch("P", "Q", MatchStatus.CONFIRMED, "asin")])
    text = render_pricing(series=series, pairs=pairs, promo_count=0)
    assert "## D3 Pricing and promotions" in text
    assert "| limited |" in text
    assert "value (below peer)" in text
    assert "is this a deliberate value position" in text


def test_cli_full_pricing_run(tmp_path):
    out = tmp_path / "report.md"
    code = main(
        [
            "compare",
            "--store-id",
            "our-store",
            "--peer-label",
            "Peer A",
            "--marketplace",
            "US",
            "--currency",
            "USD",
            "--start",
            "2026-03-01",
            "--end",
            "2026-03-31",
            "--prices",
            str(PRICES),
            "--promos",
            str(PROMOS),
            "--matches",
            str(FIX / "matches_synthetic.csv"),
            "--out",
            str(out),
        ]
    )
    text = out.read_text(encoding="utf-8")
    assert code == 0, text
    assert "B0DEMO0001 vs B0PEER0001 (peer-a): median ratio 0.88; position: value (below peer)" in text
    assert "both sides cut prices at least 2 times" in text


def test_cli_promos_require_prices(tmp_path, capsys):
    code = main(
        [
            "compare",
            "--store-id",
            "s",
            "--peer-label",
            "p",
            "--marketplace",
            "US",
            "--currency",
            "USD",
            "--start",
            "2026-03-01",
            "--end",
            "2026-03-31",
            "--promos",
            str(PROMOS),
            "--out",
            str(tmp_path / "r.md"),
        ]
    )
    assert code == 2
    assert "--promos requires --prices" in capsys.readouterr().err
