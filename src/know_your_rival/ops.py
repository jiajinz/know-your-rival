"""Advertising and operations signals (D9, D10).

D9 (advertising): ads are imported by hand. The user records what they saw in a public ad library, or
takes them from an export they are allowed to use. The tool does not pull ads. Each ad becomes a content
item, so the codebook and coding rules from D6 to D8 apply unchanged. Presence counts describe what was
seen, not spend or reach.

D10 (operations): shipping and returns policy values, each with an evidence ID, and stock snapshots.
Stock and policy patterns need the same sample rules as pricing (MIN_SNAPSHOTS, MIN_SPAN_DAYS).
"""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from know_your_rival.content import ContentItem, ContentType
from know_your_rival.model import Confidence, Issue, SchemaError, SourceRef
from know_your_rival.parsing import ParseError, parse_decimal
from know_your_rival.pricing import MIN_SNAPSHOTS, MIN_SPAN_DAYS
from know_your_rival.voc import redact

AD_COLUMNS: tuple[str, ...] = (
    "owner",
    "ad_id",
    "platform",
    "first_seen",
    "last_seen",
    "format",
    "creative_text",
    "source_name",
)
POLICY_COLUMNS: tuple[str, ...] = (
    "owner",
    "policy_type",
    "field",
    "value",
    "currency",
    "evidence_id",
    "captured_at",
    "source_name",
)
STOCK_COLUMNS: tuple[str, ...] = ("owner", "product_id", "observed_at", "in_stock", "evidence_id", "source_name")

POLICY_FIELDS: dict[str, str] = {
    "standard_shipping_fee": "money",
    "free_shipping_threshold": "money",
    "delivery_days_min": "number",
    "delivery_days_max": "number",
    "returns_window_days": "number",
    "returns_fee": "money",
    "returns_policy_text": "text",
    "shipping_policy_text": "text",
}
_EVIDENCE = re.compile(r"^EV-\d{6}$")
_AD_FORMATS = {"image": ContentType.IMAGE, "video": ContentType.VIDEO, "story": ContentType.STORY}


def _check_header(fields: Sequence[str], required: Sequence[str], file_name: str) -> None:
    missing = [column for column in required if column not in fields]
    if missing:
        raise SchemaError(f"{file_name}: missing required columns {missing}")


def read_ads(path: str | Path) -> tuple[tuple[ContentItem, ...], tuple[Issue, ...]]:
    """Read manually imported ads. Each row becomes a content item for the D6 to D8 coding rules."""
    path = Path(path)
    file_name = path.name
    items: list[ContentItem] = []
    issues: list[Issue] = []
    seen: set[tuple[str, str]] = set()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], AD_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            ad_id = (row.get("ad_id") or "").strip()
            try:
                if not owner or not ad_id:
                    raise ValueError("owner and ad_id are required")
                if (owner, ad_id) in seen:
                    raise ValueError(f"ad {ad_id} appears more than once for {owner}")
                first = date.fromisoformat((row.get("first_seen") or "").strip())
                last = date.fromisoformat((row.get("last_seen") or "").strip())
                if last < first:
                    raise ValueError("last_seen is before first_seen")
                fmt = (row.get("format") or "").strip().lower()
                content_type = _AD_FORMATS.get(fmt, ContentType.OTHER)
                text = redact((row.get("creative_text") or "").strip())
                if not text:
                    raise ValueError("creative_text is required")
                source_name = (row.get("source_name") or "").strip()
                if not source_name:
                    raise ValueError("source_name is required")
            except ValueError as exc:
                issues.append(Issue("error", "invalid_ad_row", f"row skipped: {exc}", file_name, line))
                continue
            seen.add((owner, ad_id))
            items.append(
                ContentItem(
                    owner=owner,
                    item_id=ad_id,
                    channel=(row.get("platform") or "").strip(),
                    posted_at=datetime(first.year, first.month, first.day),
                    content_type=content_type,
                    text=text,
                    engagement=None,
                    confidence=Confidence.OBSERVED,
                    source=SourceRef(source_name, file_name, (line,)),
                )
            )
    return tuple(items), tuple(issues)


@dataclass(frozen=True, slots=True)
class PolicyValue:
    owner: str
    policy_type: str
    field: str
    value: Decimal | str
    currency: str | None
    evidence_id: str
    captured_on: date
    source: SourceRef


def read_policies(path: str | Path) -> tuple[tuple[PolicyValue, ...], tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    values: list[PolicyValue] = []
    issues: list[Issue] = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], POLICY_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            field_name = (row.get("field") or "").strip()
            try:
                if not owner:
                    raise ValueError("owner is required")
                kind = POLICY_FIELDS.get(field_name)
                if kind is None:
                    raise ValueError(f"field {field_name!r} is not a known policy field")
                evidence = (row.get("evidence_id") or "").strip().upper()
                if not _EVIDENCE.match(evidence):
                    raise ValueError("evidence_id is required and must look like EV-000001")
                captured = date.fromisoformat((row.get("captured_at") or "").strip())
                raw = (row.get("value") or "").strip()
                if not raw:
                    raise ValueError("value is required; a policy that is not stated must be recorded as absent")
                currency = (row.get("currency") or "").strip() or None
                if kind == "money":
                    number = parse_decimal(raw, symbols="$€£¥")
                    if number is None or number < 0:
                        raise ValueError("money values must be zero or more")
                    if currency is None or not re.match(r"^[A-Z]{3}$", currency):
                        raise ValueError("money values need a currency code such as USD")
                    stored: Decimal | str = number
                elif kind == "number":
                    number = parse_decimal(raw)
                    if number is None or number < 0 or number != number.to_integral_value():
                        raise ValueError("day and window values must be whole numbers of zero or more")
                    stored = number
                    currency = None
                else:
                    stored = redact(raw)
                    currency = None
                source_name = (row.get("source_name") or "").strip()
                if not source_name:
                    raise ValueError("source_name is required")
            except (ValueError, ParseError) as exc:
                issues.append(Issue("error", "invalid_policy_row", f"row skipped: {exc}", file_name, line))
                continue
            values.append(
                PolicyValue(
                    owner=owner,
                    policy_type=(row.get("policy_type") or "").strip(),
                    field=field_name,
                    value=stored,
                    currency=currency,
                    evidence_id=evidence,
                    captured_on=captured,
                    source=SourceRef(source_name, file_name, (line,)),
                )
            )
    return tuple(values), tuple(issues)


@dataclass(frozen=True, slots=True)
class StockSeries:
    owner: str
    product_id: str
    snapshots: int
    first: datetime
    last: datetime
    out_share: Decimal
    out_transitions: int

    @property
    def sample_ok(self) -> bool:
        return self.snapshots >= MIN_SNAPSHOTS and (self.last.date() - self.first.date()).days >= MIN_SPAN_DAYS


def read_stock(path: str | Path) -> tuple[tuple[tuple[str, str, datetime, bool, str], ...], tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    rows_out: list[tuple[str, str, datetime, bool, str]] = []
    issues: list[Issue] = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], STOCK_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            product = (row.get("product_id") or "").strip()
            status = (row.get("in_stock") or "").strip().lower()
            try:
                if not owner or not product:
                    raise ValueError("owner and product_id are required")
                observed = datetime.fromisoformat((row.get("observed_at") or "").strip())
                if observed.tzinfo is None:
                    raise ValueError("observed_at must include a timezone offset")
                if status not in ("yes", "no"):
                    raise ValueError("in_stock must be yes or no; unknown stock is left out, not guessed")
                evidence = (row.get("evidence_id") or "").strip().upper()
                if not _EVIDENCE.match(evidence):
                    raise ValueError("evidence_id is required and must look like EV-000001")
                if not (row.get("source_name") or "").strip():
                    raise ValueError("source_name is required")
            except ValueError as exc:
                issues.append(Issue("error", "invalid_stock_row", f"row skipped: {exc}", file_name, line))
                continue
            rows_out.append((owner, product, observed, status == "yes", evidence))
    return tuple(rows_out), tuple(issues)


def stock_series(rows: Sequence[tuple[str, str, datetime, bool, str]]) -> list[StockSeries]:
    grouped: dict[tuple[str, str], list[tuple[datetime, bool]]] = {}
    for owner, product, observed, in_stock, _ in rows:
        grouped.setdefault((owner, product), []).append((observed, in_stock))
    series: list[StockSeries] = []
    for (owner, product), items in sorted(grouped.items()):
        items.sort(key=lambda x: x[0])
        out_count = sum(1 for _, in_stock in items if not in_stock)
        transitions = sum(1 for a, b in zip(items, items[1:], strict=False) if a[1] and not b[1])
        series.append(
            StockSeries(
                owner=owner,
                product_id=product,
                snapshots=len(items),
                first=items[0][0],
                last=items[-1][0],
                out_share=Decimal(out_count) / Decimal(len(items)),
                out_transitions=transitions,
            )
        )
    return series
