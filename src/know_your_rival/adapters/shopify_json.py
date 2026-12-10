"""Offline converter: Shopify order JSON (as returned by the Admin REST API) to the orders CSV layout.

The output matches the CSV export that `shopify_orders.read_orders` already reads, so the same
rules apply: order fields on the first row, line items beneath, canceled orders excluded later.

Field names used here are the ones shown in the Shopify Admin REST order documentation that was
read: name, created_at, currency, subtotal_price, cancelled_at, financial_status, line_items
(sku, quantity, price, name), refunds (transactions with amount). The meaning of subtotal_price
and of refund transactions in every case is not verified against a live store.

This module makes no network calls. It reads a JSON payload and writes a CSV file.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from know_your_rival.adapters.shopify_orders import REQUIRED_COLUMNS, TIMESTAMP_FORMAT
from know_your_rival.model import SchemaError

EXPORT_COLUMNS: tuple[str, ...] = (
    "Name",
    "Phone",
    "Email",
    "Financial Status",
    "Paid at",
    "Fulfillment Status",
    "Fulfilled at",
    "Currency",
    "Subtotal",
    "Shipping",
    "Taxes",
    "Total",
    "Discount Amount",
    "Refunded Amount",
    "Created at",
    "Canceled at",
    "Lineitem quantity",
    "Lineitem name",
    "Lineitem price",
    "Lineitem SKU",
    "Id",
)


def _money(value: Any) -> str:
    if value is None or value == "":
        return ""
    try:
        return str(Decimal(str(value)))
    except InvalidOperation as exc:
        raise SchemaError(f"not a money value: {value!r}") from exc


def _timestamp(value: Any) -> str:
    if not value:
        return ""
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        raise SchemaError(f"created_at has no timezone offset: {value!r}")
    return parsed.strftime(TIMESTAMP_FORMAT)


def _refunded_total(order: dict[str, Any]) -> str:
    """Sum of refund transaction amounts. Unverified: refunds are read as shown in the sample payload."""
    total = Decimal(0)
    for refund in order.get("refunds") or []:
        for transaction in refund.get("transactions") or []:
            amount = transaction.get("amount")
            if amount not in (None, ""):
                total += Decimal(str(amount))
    return str(total)


def convert_orders(payload: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for order in payload:
        name = str(order.get("name") or "").strip()
        if not name:
            raise SchemaError("an order has no name")
        lines = order.get("line_items") or []
        base = {
            "Name": name,
            "Financial Status": str(order.get("financial_status") or ""),
            "Currency": str(order.get("currency") or ""),
            "Subtotal": _money(order.get("subtotal_price")),
            "Total": _money(order.get("total_price")),
            "Refunded Amount": _money(_refunded_total(order)),
            "Created at": _timestamp(order.get("created_at")),
            "Canceled at": _timestamp(order.get("cancelled_at")),
            "Id": str(order.get("id") or ""),
        }
        if not lines:
            rows.append({**base})
            continue
        for index, line in enumerate(lines):
            row: dict[str, str] = {
                "Lineitem quantity": str(line.get("quantity") or ""),
                "Lineitem name": str(line.get("name") or ""),
                "Lineitem price": _money(line.get("price")),
                "Lineitem SKU": str(line.get("sku") or ""),
            }
            if index == 0:
                row.update(base)
            rows.append(row)
    return rows


def write_orders_csv(payload: list[dict[str, Any]], out_path: str | Path) -> int:
    rows = convert_orders(payload)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(EXPORT_COLUMNS), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    missing = set(REQUIRED_COLUMNS) - set(EXPORT_COLUMNS)
    if missing:  # pragma: no cover - guards against drift between the two layouts
        raise SchemaError(f"export layout is missing {sorted(missing)}")
    return len(rows)


def load_payload(path: str | Path) -> list[dict[str, Any]]:
    """Read a JSON file holding a list of orders, or an object with an 'orders' list."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    orders = data.get("orders") if isinstance(data, dict) else data
    if not isinstance(orders, list):
        raise SchemaError("the JSON file must hold a list of orders or an object with an 'orders' list")
    return orders
