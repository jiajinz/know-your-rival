"""Adapter for the Amazon "Detail Page Sales and Traffic By Child Item" CSV.

Header names are NOT verified against an official Amazon download. Third-party sources
disagree on exact spelling, and recent reports may add suffixes such as " - Total".
Each logical field therefore accepts several candidate headers, in order of preference.
The first candidate present in the file is used, and the choice is reported as a note.
If none is present, the error lists the headers the file actually has.

See docs/DESIGN.md section 13 for the evidence behind each candidate.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Mapping, Sequence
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

# UNVERIFIED candidate headers per logical key, in order of preference.
# B2B columns are deliberately not listed: the store-level comparison uses non-B2B figures.
DEFAULT_CHILD_ITEM_HEADERS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "child_asin": ("(Child) ASIN", "Child Asin"),
        "sessions": ("Sessions - Total", "Sessions"),
        "page_views": ("Page Views - Total", "Page Views"),
        "units_ordered": ("Units Ordered",),
        "buy_box_pct": ("Featured Offer (Buy Box) Percentage", "Buy Box Percentage"),
        "unit_session_pct": ("Unit Session Percentage",),
        "ordered_product_sales": ("Ordered Product Sales",),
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


def resolve_headers(
    fields: Sequence[str],
    candidates: Mapping[str, Sequence[str]],
    file_name: str,
) -> dict[str, str]:
    """Pick, for each logical key, the first candidate header present in the file.

    Raises SchemaError listing every key that has no candidate, and the file's actual headers.
    """
    resolved: dict[str, str] = {}
    unresolved: list[str] = []
    for key, options in candidates.items():
        match = next((option for option in options if option in fields), None)
        if match is None:
            unresolved.append(f"{key} (expected one of {list(options)})")
        else:
            resolved[key] = match
    if unresolved:
        raise SchemaError(
            f"{file_name}: required columns not found: {'; '.join(unresolved)}. The file's headers are: {list(fields)}"
        )
    return resolved


def read_child_items(
    path: str | Path,
    *,
    marketplace: str,
    currency: str,
    period_start: date,
    period_end: date,
    headers: Mapping[str, Sequence[str]] | None = None,
) -> AdapterResult:
    """Read a child-item sales and traffic report into listing observations.

    `currency` is required because the report does not state it. Blank cells become unknown
    values with a reason. Cells that cannot be read are kept as unknown and reported as warnings.
    """
    if not _CURRENCY_PATTERN.match(currency):
        raise ValueError("currency must be an ISO 4217 code such as USD")

    candidates = dict(DEFAULT_CHILD_ITEM_HEADERS if headers is None else headers)
    required_keys = ("child_asin", *METRICS)
    missing_keys = [key for key in required_keys if not candidates.get(key)]
    if missing_keys:
        raise SchemaError(f"header candidates missing for keys {missing_keys}")

    path = Path(path)
    file_name = path.name
    issues: list[Issue] = []
    observations: list[Observation] = []

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = list(reader.fieldnames or [])
        resolved = resolve_headers(fields, {key: candidates[key] for key in required_keys}, file_name)
        for key, header in resolved.items():
            if header != candidates[key][0]:
                issues.append(
                    Issue(
                        "info",
                        "header_alias_used",
                        f"{key} read from column {header!r} (preferred name {candidates[key][0]!r} not present)",
                        file_name,
                    )
                )

        for row in reader:
            line = reader.line_num
            asin = _text(row.get(resolved["child_asin"]))
            if not asin:
                issues.append(
                    Issue("error", "missing_asin", "row has no child ASIN; the row is skipped", file_name, line)
                )
                continue

            source = SourceRef(SOURCE_NAME, file_name, (line,))
            for key, (metric, unit) in METRICS.items():
                raw = row.get(resolved[key])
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
                    issues.append(Issue("warning", "unreadable_value", f"{asin} / {metric}: {exc}", file_name, line))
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
