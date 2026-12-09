from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from know_your_rival.adapters.amazon_child_items import DEFAULT_CHILD_ITEM_HEADERS, read_child_items
from know_your_rival.model import SchemaError

FIX = Path(__file__).parent / "fixtures"
PLAIN = FIX / "amazon_child_items_synthetic.csv"
TOTAL = FIX / "amazon_child_items_total_suffix_synthetic.csv"
PERIOD = dict(
    marketplace="US",
    currency="USD",
    period_start=date(2026, 3, 1),
    period_end=date(2026, 3, 31),
)


def by(result, asin, metric):
    return next(o for o in result.observations if o.entity_id == asin and o.metric == metric)


@pytest.mark.parametrize("path", [PLAIN, TOTAL], ids=["plain-headers", "total-suffix-headers"])
def test_both_header_variants_give_the_same_values(path):
    result = read_child_items(path, **PERIOD)
    assert by(result, "B0DEMO0001", "sessions").value == Decimal("1200")
    assert by(result, "B0DEMO0001", "page_views").value == Decimal("1500")
    assert by(result, "B0DEMO0001", "buy_box_percentage").value == Decimal("95.00")
    assert by(result, "B0DEMO0001", "ordered_product_sales").value == Decimal("1200.00")
    assert by(result, "B0DEMO0001", "ordered_product_sales").currency == "USD"
    assert by(result, "B0DEMO0002", "ordered_product_sales").value == Decimal("160.00")
    assert len(result.observations) == 3 * 6


def test_preferred_header_is_used_without_a_note():
    result = read_child_items(TOTAL, **PERIOD)
    assert not any(issue.code == "header_alias_used" for issue in result.issues)


def test_fallback_header_is_used_and_reported_as_a_note():
    result = read_child_items(PLAIN, **PERIOD)
    notes = [issue.message for issue in result.issues if issue.code == "header_alias_used"]
    assert any(note.startswith("sessions read from column 'Sessions'") for note in notes)
    assert any(note.startswith("page_views read from column 'Page Views'") for note in notes)


def test_blank_and_unreadable_cells_are_unknown_with_reasons():
    result = read_child_items(TOTAL, **PERIOD)
    blank = by(result, "B0DEMO0003", "sessions")
    assert blank.value is None
    assert blank.null_reason == "blank in source file"

    unreadable = by(result, "B0DEMO0003", "buy_box_percentage")
    assert unreadable.value is None
    assert "N/A" in unreadable.null_reason
    assert any(issue.code == "unreadable_value" for issue in result.issues)


def test_every_observation_traces_to_a_physical_line():
    result = read_child_items(TOTAL, **PERIOD)
    assert {o.source.source_rows for o in result.observations} == {(2,), (3,), (4,)}
    assert all(o.source.source_file == TOTAL.name for o in result.observations)


def test_missing_required_header_lists_what_the_file_has(tmp_path):
    path = tmp_path / "report.csv"
    path.write_text("(Child) ASIN,Sessions\nB0DEMO0009,10\n", encoding="utf-8")
    with pytest.raises(SchemaError) as excinfo:
        read_child_items(path, **PERIOD)
    message = str(excinfo.value)
    assert "required columns not found" in message
    assert "The file's headers are: ['(Child) ASIN', 'Sessions']" in message


def test_custom_header_candidates_are_used(tmp_path):
    headers = dict(DEFAULT_CHILD_ITEM_HEADERS)
    headers["sessions"] = ("Visits",)
    path = tmp_path / "report.csv"
    text = (
        "(Child) ASIN,Visits,Page Views,Units Ordered,"
        "Featured Offer (Buy Box) Percentage,Unit Session Percentage,Ordered Product Sales\n"
    )
    path.write_text(text + "B0DEMO0009,10,12,1,50.00%,10.00%,$5.00\n", encoding="utf-8")
    result = read_child_items(path, headers=headers, **PERIOD)
    assert by(result, "B0DEMO0009", "sessions").value == Decimal("10")


def test_row_without_asin_is_skipped_and_reported(tmp_path):
    path = tmp_path / "report.csv"
    header = ",".join(candidates[0] for candidates in DEFAULT_CHILD_ITEM_HEADERS.values())
    path.write_text(header + "\n,10,12,1,50.00%,10.00%,$5.00\n", encoding="utf-8")
    result = read_child_items(path, **PERIOD)
    assert result.observations == ()
    assert any(issue.code == "missing_asin" for issue in result.issues)


def test_invalid_currency_argument_is_rejected():
    with pytest.raises(ValueError):
        read_child_items(
            PLAIN,
            marketplace="US",
            currency="usd",
            period_start=date(2026, 3, 1),
            period_end=date(2026, 3, 31),
        )
