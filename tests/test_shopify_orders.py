import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from know_your_rival.adapters.shopify_orders import read_orders, summarize_orders
from know_your_rival.model import SchemaError, Unit
from know_your_rival.validation import validate

FIXTURE = Path(__file__).parent / "fixtures" / "shopify_orders_synthetic.csv"
COLUMNS = (
    "Name,Phone,Email,Financial Status,Paid at,Fulfillment Status,Fulfilled at,Currency,Subtotal,"
    "Shipping,Taxes,Total,Discount Amount,Refunded Amount,Created at,Canceled at,Lineitem quantity,"
    "Lineitem name,Lineitem price,Lineitem SKU,Id"
).split(",")
HEADER = ",".join(COLUMNS)
PERIOD = dict(entity_id="demo-store", marketplace="US", period_start=date(2026, 3, 1), period_end=date(2026, 3, 31))


def make_row(values: dict[str, str]) -> str:
    """Build one CSV line in the export's column order. Columns not given stay blank."""
    buffer = io.StringIO()
    csv.writer(buffer).writerow([values.get(column, "") for column in COLUMNS])
    return buffer.getvalue().rstrip("\n")


def order_row(
    name: str,
    *,
    created: str = "2026-03-02 10:00:00 +0000",
    currency: str = "USD",
    subtotal: str = "10.00",
    refunded: str = "0",
    canceled: str = "",
    quantity: str = "1",
    product: str = "Demo Widget Blue",
    price: str = "10.00",
    sku: str = "DW-BLU-01",
) -> str:
    return make_row(
        {
            "Name": name,
            "Financial Status": "paid",
            "Currency": currency,
            "Subtotal": subtotal,
            "Refunded Amount": refunded,
            "Created at": created,
            "Canceled at": canceled,
            "Lineitem quantity": quantity,
            "Lineitem name": product,
            "Lineitem price": price,
            "Lineitem SKU": sku,
        }
    )


def write_csv(tmp_path, *rows):
    path = tmp_path / "orders.csv"
    path.write_text("\n".join((HEADER, *rows)) + "\n", encoding="utf-8")
    return path


def summarize(path):
    return summarize_orders(read_orders(path), source_file=path.name, **PERIOD)


def test_reads_synthetic_fixture_with_line_items_carried_under_orders():
    result = read_orders(FIXTURE)
    names = [order.name for order in result.orders]
    assert names == ["#1001", "#1002", "#1003"]

    first = result.orders[0]
    assert first.source_rows == (2, 3)
    assert first.subtotal == Decimal("60.00")
    assert first.currency == "USD"
    assert [line.sku for line in first.lines] == ["DW-BLU-01", "DW-RED-01"]
    assert [line.quantity for line in first.lines] == [Decimal(2), Decimal(1)]
    assert result.issues == ()


def test_canceled_order_is_marked_and_excluded_from_summary():
    result = read_orders(FIXTURE)
    assert result.orders[2].is_canceled is True

    summary = summarize(FIXTURE)
    values = {obs.metric: obs for obs in summary.observations}
    assert values["orders_count"].value == Decimal(2)
    assert values["units_sold"].value == Decimal(6)
    assert values["subtotal_sales"].value == Decimal("105.00")
    assert values["refunded_amount"].value == Decimal("15.00")
    assert values["subtotal_sales"].currency == "USD"
    assert any(issue.code == "canceled_orders_excluded" for issue in summary.issues)
    assert validate(summary.observations, summary.issues).ok


def test_summary_rows_trace_back_to_source_lines():
    summary = summarize(FIXTURE)
    subtotal = next(obs for obs in summary.observations if obs.metric == "subtotal_sales")
    assert subtotal.source.source_rows == (2, 3, 4)


def test_missing_required_column_raises_schema_error(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("Name,Currency\n#1,USD\n", encoding="utf-8")
    with pytest.raises(SchemaError):
        read_orders(path)


def test_mixed_currency_withholds_money_metrics(tmp_path):
    path = write_csv(
        tmp_path,
        order_row("#2001", currency="USD"),
        order_row("#2002", currency="EUR", subtotal="12.00", price="12.00"),
    )
    summary = summarize(path)
    money = [obs for obs in summary.observations if obs.unit is Unit.CURRENCY]
    assert all(obs.value is None for obs in money)
    assert all(obs.null_reason for obs in money)
    assert any(issue.code == "mixed_currency" for issue in summary.issues)
    assert not validate(summary.observations, summary.issues).ok


def test_non_contiguous_order_is_excluded_and_reported(tmp_path):
    path = write_csv(
        tmp_path,
        order_row("#3001"),
        order_row("#3002"),
        order_row("#3001"),
    )
    result = read_orders(path)
    assert [order.name for order in result.orders] == ["#3002"]
    assert any(issue.code == "non_contiguous_order" for issue in result.issues)


def test_conflicting_order_field_on_continuation_row_is_warned(tmp_path):
    continuation = make_row(
        {
            "Subtotal": "99.00",
            "Lineitem quantity": "1",
            "Lineitem name": "Demo Widget Red",
            "Lineitem price": "20.00",
            "Lineitem SKU": "DW-RED-01",
        }
    )
    path = write_csv(tmp_path, order_row("#4001"), continuation)
    result = read_orders(path)
    assert result.orders[0].subtotal == Decimal("10.00")
    assert any(issue.code == "conflicting_order_field" for issue in result.issues)


def test_blank_quantity_makes_units_unknown_not_zero(tmp_path):
    path = write_csv(tmp_path, order_row("#5001", quantity=""))
    summary = summarize(path)
    units = next(obs for obs in summary.observations if obs.metric == "units_sold")
    assert units.value is None
    assert units.null_reason
