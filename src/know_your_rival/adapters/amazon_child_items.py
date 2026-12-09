"""Adapter for the Amazon "Detail Page Sales and Traffic By Child Item" CSV.

Header names are NOT verified against a real Amazon download. The defaults below come
from third-party guides (see docs/DESIGN.md section 13). Callers can pass their own
header mapping, so the logic never depends on a hardcoded header string.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType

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
from know_your_rival.parsing import CURRENCY_SYMBOLS, ParseError, parse_count, parse_decimal, parse_percent

SOURCE_NAME = "amazon_detail_page_sales_traffic_child_item"
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")

# UNVERIFIED defaults: logical key -> CSV header text.
DEFAULT_CHILD_ITEM_HEADERS: Mapping[str, str] = MappingProxyType(
    {
        "child_asin": "(Child) ASIN",
        "sessions": "Sessions",
        "page_views": "Page Views",
        "units_ordered": "Units Ordered",
        "buy_box_pct": "Featured Offer (Buy Box) Percentage",
        "unit_session_pct": "Unit Session Percentage",
        "ordered_product_sales": "Ordered Product Sales",
    }
)

# logical key -> (metric name in the catalog, unit)
METRICS: Mapping[str, tuple[str, Unit]] = MappingProxyType(
    {
        "sessions": ("sessions", Unit.COUNT),
        "page_views": ("page_views", Unit.COUNT),
        "units_ordered": ("units_ordered", Unit.COUNT),
        "buy_box_pct": ("buy_box_percentage", Unit.PERCENT),
        "unit_session_pct": ("unit_session_percentage", Unit.PERCENT),
        "ordered_product_sales": ("ordered_product_sales", Unit.CURRENCY),
    }
)


def _text(value: str | None) -> str:
    return (value or "").strip()


def read_child_items(
    path: str | Path,
    *,
    marketplace: str,
    currency: str,
    period_start: date,
    period_end: date,
    headers: Mapping[str, str] | None = None,
) -> AdapterResult:
    """Read a child-item sales and traffic report into listing observations.

    `currency` is required because the report does not state it. Blank cells become unknown
    values with a reason. Cells that cannot be read are kept as unknown and reported as errors.
    """
    if not _CURRENCY_PATTERN.match(currency):
        raise ValueError("currency must be an ISO 4217 code such as USD")

    mapping = dict(DEFAULT_CHILD_ITEM_HEADERS if headers is None else headers)
    required_keys = ("child_asin", *METRICS)
    missing_keys = [key for key in required_keys if key not in mapping]
    if missing_keys:
        raise SchemaError(f"header mapping lacks keys {missing_keys}")

    path = Path(path)
    file_name = path.name
    issues: list[Issue] = []
    observations: list[Observation] = []

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        missing_headers = [mapping[key] for key in required_keys if mapping[key] not in fields]
        if missing_headers:
            raise SchemaError(f"{file_name}: missing required columns {missing_headers}")

        for row in reader:
            line = reader.line_num
            asin = _text(row.get(mapping["child_asin"]))
            if not asin:
                issues.append(
                    Issue("error", "missing_asin", "row has no child ASIN; the row is skipped", file_name, line)
                )
                continue

            source = SourceRef(SOURCE_NAME, file_name, (line,))
            for key, (metric, unit) in METRICS.items():
                raw = row.get(mapping[key])
                value: Decimal | None = None
                reason: str | None = None
                try:
                    if unit is Unit.COUNT:
                        value = parse_count(raw)
                    elif unit is Unit.PERCENT:
                        value = parse_percent(raw)
                    else:
                        value = parse_decimal(raw, symbols=CURRENCY_SYMBOLS)
                except ParseError as exc:
                    reason = f"unreadable value {raw!r}"
                    issues.append(
                        Issue("warning", "unreadable_value", f"{asin} / {metric}: {exc}", file_name, line)
                    )
                if value is None and reason is None:
                    reason = "blank in source file"

                observations.append(
                    Observation(
                        entity_type=EntityType.LISTING,
                        entity_id=asin,
                        metric=metric,
                        value=value,
                        unit=unit,
                        currency=currency if unit is Unit.CURRENCY else None,
                        period_start=period_start,
                        period_end=period_end,
                        marketplace=marketplace,
                        confidence=Confidence.ACTUAL,
                        source=source,
                        null_reason=reason,
                    )
                )

    return AdapterResult(observations=tuple(observations), issues=tuple(issues))
