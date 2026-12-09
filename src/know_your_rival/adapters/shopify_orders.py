"""Adapter for the Shopify orders CSV export.

The export has one order row followed by its line-item rows. Order-level cells
(Subtotal, Currency, Created at, ...) are filled only on the first row of each order.

Column names were checked against Shopify's "Exporting orders" help page
(see docs/DESIGN.md section 13). The timestamp format and the meaning of Subtotal
are NOT yet verified against a real export; they are listed as unverified in docs/DESIGN.md section 13.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from know_your_rival.model import (
    AdapterResult,
    Confidence,
    EntityType,
    Issue,
    Observation,
    SchemaError,
    SourceRef,
    Unit,
)
from know_your_rival.parsing import ParseError, parse_count, parse_decimal

SOURCE_NAME = "shopify_orders_export"
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S %z"
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")

REQUIRED_COLUMNS: tuple[str, ...] = (
    "Name",
    "Created at",
    "Currency",
    "Subtotal",
    "Refunded Amount",
    "Financial Status",
    "Canceled at",
    "Lineitem quantity",
    "Lineitem name",
    "Lineitem price",
    "Lineitem SKU",
)

# Columns that must be identical on every row of one order (they belong to the order).
_ORDER_LEVEL_COLUMNS: tuple[str, ...] = (
    "Created at",
    "Currency",
    "Subtotal",
    "Refunded Amount",
    "Financial Status",
    "Canceled at",
)


@dataclass(frozen=True, slots=True)
class OrderLine:
    sku: str | None
    product_name: str
    quantity: Decimal | None
    unit_price: Decimal | None
    source_row: int


@dataclass(frozen=True, slots=True)
class Order:
    name: str
    created_on: date
    currency: str | None
    subtotal: Decimal | None
    refunded_amount: Decimal | None
    financial_status: str
    is_canceled: bool
    lines: tuple[OrderLine, ...]
    source_rows: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class OrdersReadResult:
    orders: tuple[Order, ...]
    issues: tuple[Issue, ...]


def _text(value: str | None) -> str:
    return (value or "").strip()


def _read_cell(
    row: dict[str, str | None],
    column: str,
    parser: Callable[[str | None], Decimal | None],
    *,
    order_name: str,
    file_name: str,
    line: int,
    issues: list[Issue],
) -> Decimal | None:
    """Read one numeric cell. Blank or unreadable cells become None and are reported."""
    raw = row.get(column)
    if _text(raw) == "":
        issues.append(
            Issue("warning", "blank_value", f"order {order_name}: {column!r} is blank", file_name, line)
        )
        return None
    try:
        return parser(raw)
    except ParseError as exc:
        issues.append(
            Issue(
                "error",
                "unparseable_value",
                f"order {order_name}: {column!r} could not be read ({exc})",
                file_name,
                line,
            )
        )
        return None


def _parse_created_on(text: str) -> date:
    return datetime.strptime(text, TIMESTAMP_FORMAT).date()


def _build_order(
    name: str,
    block: list[tuple[int, dict[str, str | None]]],
    file_name: str,
    issues: list[Issue],
) -> Order | None:
    head_line, head = block[0]
    source_rows = tuple(line for line, _ in block)

    for line, row in block[1:]:
        for column in _ORDER_LEVEL_COLUMNS:
            value = _text(row.get(column))
            if value and value != _text(head.get(column)):
                issues.append(
                    Issue(
                        "warning",
                        "conflicting_order_field",
                        f"order {name}: {column!r} differs on a continuation row; "
                        "the first-row value is used",
                        file_name,
                        line,
                    )
                )

    created_text = _text(head.get("Created at"))
    try:
        created_on = _parse_created_on(created_text)
    except ValueError:
        issues.append(
            Issue(
                "error",
                "unparseable_created_at",
                f"order {name}: 'Created at' is missing or not in the expected format; "
                "the order is excluded",
                file_name,
                head_line,
            )
        )
        return None

    currency_text = _text(head.get("Currency"))
    currency: str | None
    if not currency_text:
        currency = None
        issues.append(Issue("error", "missing_currency", f"order {name}: no currency", file_name, head_line))
    elif not _CURRENCY_PATTERN.match(currency_text):
        currency = None
        issues.append(
            Issue(
                "error",
                "invalid_currency",
                f"order {name}: {currency_text!r} is not an ISO code",
                file_name,
                head_line,
            )
        )
    else:
        currency = currency_text

    subtotal = _read_cell(
        head, "Subtotal", parse_decimal, order_name=name, file_name=file_name, line=head_line, issues=issues
    )
    refunded = _read_cell(
        head,
        "Refunded Amount",
        parse_decimal,
        order_name=name,
        file_name=file_name,
        line=head_line,
        issues=issues,
    )

    lines: list[OrderLine] = []
    for line, row in block:
        has_content = (
            _text(row.get("Lineitem name")) or _text(row.get("Lineitem SKU")) or _text(row.get("Lineitem quantity"))
        )
        if not has_content:
            continue
        sku = _text(row.get("Lineitem SKU")) or None
        if sku is None:
            issues.append(
                Issue("warning", "missing_sku", f"order {name}: a line item has no SKU", file_name, line)
            )
        quantity = _read_cell(
            row, "Lineitem quantity", parse_count, order_name=name, file_name=file_name, line=line, issues=issues
        )
        unit_price = _read_cell(
            row, "Lineitem price", parse_decimal, order_name=name, file_name=file_name, line=line, issues=issues
        )
        lines.append(
            OrderLine(
                sku=sku,
                product_name=_text(row.get("Lineitem name")),
                quantity=quantity,
                unit_price=unit_price,
                source_row=line,
            )
        )

    return Order(
        name=name,
        created_on=created_on,
        currency=currency,
        subtotal=subtotal,
        refunded_amount=refunded,
        financial_status=_text(head.get("Financial Status")),
        is_canceled=bool(_text(head.get("Canceled at"))),
        lines=tuple(lines),
        source_rows=source_rows,
    )


def read_orders(path: str | Path) -> OrdersReadResult:
    """Read a Shopify orders export into Order records, reporting every problem found."""
    path = Path(path)
    file_name = path.name
    issues: list[Issue] = []
    blocks: list[list[tuple[int, dict[str, str | None]]]] = []

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        missing = [column for column in REQUIRED_COLUMNS if column not in fields]
        if missing:
            raise SchemaError(f"{file_name}: missing required columns {missing}")

        block: list[tuple[int, dict[str, str | None]]] = []
        for row in reader:
            line = reader.line_num
            if _text(row.get("Name")):
                if block:
                    blocks.append(block)
                block = [(line, row)]
            elif block:
                block.append((line, row))
            else:
                issues.append(
                    Issue(
                        "error",
                        "orphan_line_item",
                        "a line-item row appears before any order row; the row is skipped",
                        file_name,
                        line,
                    )
                )
        if block:
            blocks.append(block)

    names = [_text(group[0][1].get("Name")) for group in blocks]
    name_counts = Counter(names)

    orders: list[Order] = []
    for name, group in zip(names, blocks, strict=True):
        if name_counts[name] > 1:
            issues.append(
                Issue(
                    "error",
                    "non_contiguous_order",
                    f"order {name} appears in more than one block; all its rows are excluded",
                    file_name,
                    group[0][0],
                )
            )
            continue
        order = _build_order(name, group, file_name, issues)
        if order is not None:
            orders.append(order)

    return OrdersReadResult(orders=tuple(orders), issues=tuple(issues))


def summarize_orders(
    result: OrdersReadResult,
    *,
    entity_id: str,
    marketplace: str,
    period_start: date,
    period_end: date,
    source_file: str,
) -> AdapterResult:
    """Turn orders into store-level observations for one period.

    Canceled orders and orders outside the period are excluded and reported as info.
    If in-period orders mix currencies, money metrics are withheld rather than summed.
    """
    issues: list[Issue] = list(result.issues)
    in_scope: list[Order] = []
    canceled = 0
    outside = 0
    for order in result.orders:
        if order.is_canceled:
            canceled += 1
        elif not (period_start <= order.created_on <= period_end):
            outside += 1
        else:
            in_scope.append(order)

    if canceled:
        issues.append(Issue("info", "canceled_orders_excluded", f"{canceled} canceled order(s) excluded", source_file))
    if outside:
        issues.append(
            Issue("info", "orders_outside_period", f"{outside} order(s) fall outside the period", source_file)
        )

    rows = tuple(sorted({row for order in in_scope for row in order.source_rows})) or (1,)
    source = SourceRef(SOURCE_NAME, source_file, rows)

    def observation(
        metric: str,
        unit: Unit,
        value: Decimal | None,
        reason: str | None,
        currency: str | None,
    ) -> Observation:
        return Observation(
            entity_type=EntityType.OWN_STORE,
            entity_id=entity_id,
            metric=metric,
            value=value,
            unit=unit,
            currency=currency,
            period_start=period_start,
            period_end=period_end,
            marketplace=marketplace,
            confidence=Confidence.ACTUAL,
            source=source,
            null_reason=reason,
        )

    observations: list[Observation] = [
        observation("orders_count", Unit.COUNT, Decimal(len(in_scope)), None, None)
    ]

    if any(line.quantity is None for order in in_scope for line in order.lines):
        observations.append(
            observation(
                "units_sold", Unit.COUNT, None, "one or more line-item quantities are blank or unreadable", None
            )
        )
    else:
        quantities = [line.quantity for order in in_scope for line in order.lines if line.quantity is not None]
        units = sum(quantities, Decimal(0))
        observations.append(observation("units_sold", Unit.COUNT, units, None, None))

    currencies = {order.currency for order in in_scope}
    known = {code for code in currencies if code is not None}
    currency: str | None = None
    currency_reason: str | None = None
    if len(known) > 1:
        currency_reason = f"in-scope orders mix currencies {sorted(known)}; money metrics withheld"
        issues.append(Issue("error", "mixed_currency", currency_reason, source_file))
    elif None in currencies:
        currency_reason = "currency is missing or invalid on one or more in-scope orders"
    elif not known:
        currency_reason = "no in-scope orders, so the currency is unknown"
    else:
        currency = known.pop()

    money_series: tuple[tuple[str, list[Decimal | None]], ...] = (
        ("subtotal_sales", [order.subtotal for order in in_scope]),
        ("refunded_amount", [order.refunded_amount for order in in_scope]),
    )
    for metric, values in money_series:
        if currency_reason is not None:
            observations.append(observation(metric, Unit.CURRENCY, None, currency_reason, None))
        elif any(value is None for value in values):
            missing = sum(1 for value in values if value is None)
            observations.append(
                observation(
                    metric,
                    Unit.CURRENCY,
                    None,
                    f"{missing} in-scope order(s) have a blank or unreadable value",
                    currency,
                )
            )
        else:
            total = sum((value for value in values if value is not None), Decimal(0))
            observations.append(observation(metric, Unit.CURRENCY, total, None, currency))

    return AdapterResult(observations=tuple(observations), issues=tuple(issues))
