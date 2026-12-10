from decimal import Decimal
from pathlib import Path

import pytest

from know_your_rival.cli import main
from know_your_rival.content import ContentType
from know_your_rival.model import Confidence, SchemaError
from know_your_rival.ops import read_ads, read_policies, read_stock, stock_series

FIX = Path(__file__).parent / "fixtures"
ADS = FIX / "ads_synthetic.csv"
POLICIES = FIX / "policies_synthetic.csv"
STOCK = FIX / "stock_synthetic.csv"
AD_HEADER = "owner,ad_id,platform,first_seen,last_seen,format,creative_text,source_name"
POLICY_HEADER = "owner,policy_type,field,value,currency,evidence_id,captured_at,source_name"
STOCK_HEADER = "owner,product_id,observed_at,in_stock,evidence_id,source_name"


def write(tmp_path, header, *rows, name="file.csv"):
    path = tmp_path / name
    path.write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")
    return path


# ----- ads ----------------------------------------------------------------


def test_ads_fixture_maps_to_observed_content_items_without_authors():
    items, issues = read_ads(ADS)
    assert issues == ()
    assert len(items) == 43
    assert all(item.confidence is Confidence.OBSERVED for item in items)
    assert not any(hasattr(item, "author") for item in items)
    assert {item.content_type for item in items} == {ContentType.IMAGE, ContentType.VIDEO}


def test_ad_with_last_seen_before_first_seen_is_refused(tmp_path):
    path = write(tmp_path, AD_HEADER, "own,A1,meta,2026-12-05,2026-12-01,image,Hello.,src")
    items, issues = read_ads(path)
    assert items == ()
    assert "before first_seen" in issues[0].message


# ----- policies -----------------------------------------------------------


def test_policy_fixture_reads_with_decimals_and_evidence():
    values, issues = read_policies(POLICIES)
    assert issues == ()
    fee = next(v for v in values if v.owner == "own" and v.field == "standard_shipping_fee")
    assert fee.value == Decimal("6.00") and fee.currency == "USD" and fee.evidence_id == "EV-000101"


@pytest.mark.parametrize(
    "row, fragment",
    [
        ("own,shipping,standard_shipping_fee,6.00,,EV-000101,2026-12-01,src", "currency code"),
        ("own,shipping,mystery_field,1,,EV-000101,2026-12-01,src", "not a known policy field"),
        ("own,shipping,delivery_days_max,5,,,2026-12-01,src", "evidence_id is required"),
        ("own,shipping,delivery_days_max,,,EV-000101,2026-12-01,src", "value is required"),
        ("own,shipping,delivery_days_max,2.5,,EV-000101,2026-12-01,src", "whole numbers"),
    ],
)
def test_bad_policy_rows_are_reported(tmp_path, row, fragment):
    values, issues = read_policies(write(tmp_path, POLICY_HEADER, row))
    assert values == ()
    assert fragment in issues[0].message


# ----- stock --------------------------------------------------------------


def test_unknown_stock_is_refused_not_guessed(tmp_path):
    rows, issues = read_stock(write(tmp_path, STOCK_HEADER, "own,P1,2026-12-01T09:00:00+00:00,maybe,EV-000301,src"))
    assert rows == ()
    assert "unknown stock is left out" in issues[0].message


def test_stock_series_share_and_transitions():
    rows, _ = read_stock(STOCK)
    own = next(s for s in stock_series(rows) if s.owner == "own")
    assert own.out_share == Decimal("0.5")
    assert own.out_transitions == 2
    assert own.sample_ok is True


def test_three_snapshots_are_not_enough_for_a_stock_pattern(tmp_path):
    rows, _ = read_stock(
        write(
            tmp_path,
            STOCK_HEADER,
            "own,P1,2026-12-01T09:00:00+00:00,yes,EV-000301,src",
            "own,P1,2026-12-08T09:00:00+00:00,no,EV-000302,src",
            "own,P1,2026-12-20T09:00:00+00:00,yes,EV-000303,src",
        )
    )
    (series,) = stock_series(rows)
    assert series.sample_ok is False


def test_missing_policy_columns_raise(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("owner,field\nown,standard_shipping_fee\n", encoding="utf-8")
    with pytest.raises(SchemaError):
        read_policies(path)


# ----- report and CLI ----------------------------------------------------


def test_cli_full_ops_run_has_d9_and_d10(tmp_path):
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
            "2026-12-01",
            "--end",
            "2026-12-31",
            "--ads",
            str(ADS),
            "--ads-codebook",
            str(FIX / "codebook_content_synthetic.csv"),
            "--ads-codings",
            str(FIX / "codings_ads_synthetic.csv"),
            "--policies",
            str(POLICIES),
            "--stock",
            str(STOCK),
            "--out",
            str(out),
        ]
    )
    text = out.read_text(encoding="utf-8")
    assert code == 0, text
    assert "## D9 Advertising" in text and "## D10 Operations signals" in text
    assert "Lifetime warranty claim | 14 | 67%" in text
    assert "| our-store | B0DEMO0001 | 6 | 20 | 50% | 2 | ok |" in text
    assert "our threshold is 50.00 USD" in text


def test_cli_ads_codings_need_a_codebook(tmp_path, capsys):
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
            "2026-12-01",
            "--end",
            "2026-12-31",
            "--ads",
            str(ADS),
            "--ads-codings",
            str(FIX / "codings_ads_synthetic.csv"),
            "--out",
            str(tmp_path / "r.md"),
        ]
    )
    assert code == 2
    assert "--ads-codings requires --ads and --ads-codebook" in capsys.readouterr().err
