from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from know_your_rival.adapters.shopify_json import convert_orders, load_payload, write_orders_csv
from know_your_rival.adapters.shopify_orders import read_orders, summarize_orders
from know_your_rival.model import SchemaError

PAYLOAD = Path(__file__).parent / "fixtures" / "shopify_orders_api_synthetic.json"


def test_converted_csv_is_read_by_the_existing_orders_reader(tmp_path):
    out = tmp_path / "orders.csv"
    write_orders_csv(load_payload(PAYLOAD), out)
    result = read_orders(out)
    assert result.issues == ()
    assert [o.name for o in result.orders] == ["#1001", "#1002", "#1003"]
    summary = summarize_orders(
        result,
        entity_id="our-store",
        marketplace="US",
        period_start=date(2026, 3, 1),
        period_end=date(2026, 3, 31),
        source_file=out.name,
    )
    values = {o.metric: o.value for o in summary.observations}
    assert values["orders_count"] == Decimal(2)
    assert values["units_sold"] == Decimal(6)
    assert values["subtotal_sales"] == Decimal("105.00")
    assert values["refunded_amount"] == Decimal("15.00")


def test_cancelled_order_is_marked_canceled():
    rows = convert_orders(load_payload(PAYLOAD))
    canceled = [r for r in rows if r.get("Name") == "#1003"]
    assert canceled and canceled[0]["Canceled at"].endswith("-0500")


def test_naive_timestamp_is_refused():
    with pytest.raises(SchemaError, match="timezone"):
        convert_orders([{"name": "#9", "created_at": "2026-03-02T10:00:00", "line_items": []}])


def test_bad_money_is_refused():
    with pytest.raises(SchemaError, match="money"):
        convert_orders([{"name": "#9", "created_at": "2026-03-02T10:00:00+00:00", "subtotal_price": "ten"}])
