"""Pricing and promotions (D3): price snapshots over time, promo logs, and position rules.

Rules and limits:
- Money is Decimal. Ratios are Decimal. Thresholds are named constants below.
- A price-war signal needs the sample rule: at least MIN_SNAPSHOTS snapshots spanning at least
  MIN_SPAN_DAYS on each side. Below that, the series is shown and no signal is produced.
- Position compares medians on confirmed pairs only. It states the ratio, not a verdict.
- A signal is a prompt to check the cause. It is never presented as a conclusion.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from know_your_rival.matching import ProductMatch, confirmed
from know_your_rival.model import Confidence, Issue, SchemaError, SourceRef
from know_your_rival.parsing import ParseError, parse_decimal
from know_your_rival.products import OWN

MIN_SNAPSHOTS = 4
MIN_SPAN_DAYS = 14
PREMIUM_RATIO = Decimal("1.10")
VALUE_RATIO = Decimal("0.90")
MIN_CUTS_FOR_SIGNAL = 2

PRICE_COLUMNS: tuple[str, ...] = (
    "owner",
    "product_id",
    "observed_at",
    "price",
    "compare_at_price",
    "currency",
    "confidence",
    "source_name",
)
PROMO_COLUMNS: tuple[str, ...] = (
    "owner",
    "product_id",
    "promo_type",
    "start_date",
    "end_date",
    "detail",
    "confidence",
    "source_name",
)
_CURRENCY = re.compile(r"^[A-Z]{3}$")


class PromoType(StrEnum):
    PERCENT_OFF = "percent_off"
    FIXED_OFF = "fixed_off"
    BUNDLE = "bundle"
    FREE_SHIPPING = "free_shipping"
    COUPON = "coupon"
    OTHER = "other"


class Position(StrEnum):
    PREMIUM = "premium (above peer)"
    PARITY = "parity"
    VALUE = "value (below peer)"


@dataclass(frozen=True, slots=True)
class PriceSnapshot:
    owner: str
    product_id: str
    observed_at: datetime
    price: Decimal
    compare_at: Decimal | None
    currency: str
    confidence: Confidence
    source: SourceRef


@dataclass(frozen=True, slots=True)
class Promo:
    owner: str
    product_id: str
    promo_type: PromoType
    start: date
    end: date
    detail: str
    confidence: Confidence
    source: SourceRef


@dataclass(frozen=True, slots=True)
class PricingReadResult:
    snapshots: tuple[PriceSnapshot, ...]
    promos: tuple[Promo, ...]
    issues: tuple[Issue, ...]


def _check_header(fields: Sequence[str], required: Sequence[str], file_name: str) -> None:
    missing = [column for column in required if column not in fields]
    if missing:
        raise SchemaError(f"{file_name}: missing required columns {missing}")


def read_price_snapshots(path: str | Path) -> PricingReadResult:
    path = Path(path)
    file_name = path.name
    snapshots: list[PriceSnapshot] = []
    issues: list[Issue] = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], PRICE_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            product_id = (row.get("product_id") or "").strip()
            raw_price = (row.get("price") or "").strip()
            if not raw_price:
                issues.append(Issue("info", "blank_price", f"{product_id}: blank price, not recorded", file_name, line))
                continue
            try:
                if not owner or not product_id:
                    raise ValueError("owner and product_id are required")
                price = parse_decimal(raw_price)
                if price is None or price <= 0:
                    raise ValueError("price must be greater than zero")
                compare_raw = (row.get("compare_at_price") or "").strip()
                compare_at = parse_decimal(compare_raw) if compare_raw else None
                if compare_at is not None and compare_at < price:
                    raise ValueError("compare_at_price is lower than price")
                currency = (row.get("currency") or "").strip()
                if not _CURRENCY.match(currency):
                    raise ValueError("currency must be an ISO code such as USD")
                observed = datetime.fromisoformat((row.get("observed_at") or "").strip())
                if observed.tzinfo is None:
                    raise ValueError("observed_at must include a timezone offset")
                confidence = Confidence((row.get("confidence") or "").strip())
                if confidence not in (Confidence.ACTUAL, Confidence.OBSERVED):
                    raise ValueError("price confidence must be actual or observed")
                source_name = (row.get("source_name") or "").strip()
                if not source_name:
                    raise ValueError("source_name is required")
            except (ValueError, ParseError) as exc:
                issues.append(Issue("error", "invalid_price_row", f"row skipped: {exc}", file_name, line))
                continue
            snapshots.append(
                PriceSnapshot(
                    owner=owner,
                    product_id=product_id,
                    observed_at=observed,
                    price=price,
                    compare_at=compare_at,
                    currency=currency,
                    confidence=confidence,
                    source=SourceRef(source_name, file_name, (line,)),
                )
            )
    return PricingReadResult(snapshots=tuple(snapshots), promos=(), issues=tuple(issues))


def read_promos(path: str | Path) -> PricingReadResult:
    path = Path(path)
    file_name = path.name
    promos: list[Promo] = []
    issues: list[Issue] = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], PROMO_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            try:
                owner = (row.get("owner") or "").strip()
                product_id = (row.get("product_id") or "").strip()
                if not owner or not product_id:
                    raise ValueError("owner and product_id are required")
                promo_type = PromoType((row.get("promo_type") or "").strip())
                start = date.fromisoformat((row.get("start_date") or "").strip())
                end = date.fromisoformat((row.get("end_date") or "").strip())
                if end < start:
                    raise ValueError("end_date is before start_date")
                confidence = Confidence((row.get("confidence") or "").strip())
                if confidence not in (Confidence.ACTUAL, Confidence.OBSERVED):
                    raise ValueError("promo confidence must be actual or observed")
                source_name = (row.get("source_name") or "").strip()
                if not source_name:
                    raise ValueError("source_name is required")
            except ValueError as exc:
                issues.append(Issue("error", "invalid_promo_row", f"row skipped: {exc}", file_name, line))
                continue
            promos.append(
                Promo(
                    owner=owner,
                    product_id=product_id,
                    promo_type=promo_type,
                    start=start,
                    end=end,
                    detail=(row.get("detail") or "").strip(),
                    confidence=confidence,
                    source=SourceRef(source_name, file_name, (line,)),
                )
            )
    return PricingReadResult(snapshots=(), promos=tuple(promos), issues=tuple(issues))


def _median(values: Sequence[Decimal]) -> Decimal:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal(2)


@dataclass(frozen=True, slots=True)
class Series:
    owner: str
    product_id: str
    currency: str
    snapshots: int
    first: datetime
    last: datetime
    latest: Decimal
    median: Decimal
    minimum: Decimal
    maximum: Decimal
    discount_share: Decimal | None
    promo_share: Decimal
    cuts: int
    rises: int

    @property
    def span_days(self) -> int:
        return (self.last.date() - self.first.date()).days

    @property
    def sample_ok(self) -> bool:
        return self.snapshots >= MIN_SNAPSHOTS and self.span_days >= MIN_SPAN_DAYS


def build_series(
    snapshots: Sequence[PriceSnapshot],
    promos: Sequence[Promo],
    issues: list[Issue],
) -> list[Series]:
    grouped: dict[tuple[str, str], list[PriceSnapshot]] = {}
    for snap in snapshots:
        grouped.setdefault((snap.owner, snap.product_id), []).append(snap)

    series: list[Series] = []
    for (owner, product_id), items in grouped.items():
        items.sort(key=lambda s: s.observed_at)
        currencies = {s.currency for s in items}
        if len(currencies) > 1:
            issues.append(
                Issue(
                    "error",
                    "mixed_currency",
                    f"{owner} / {product_id} has prices in {sorted(currencies)}; series skipped",
                    "",
                )
            )
            continue
        prices = [s.price for s in items]
        with_compare = [s for s in items if s.compare_at is not None]
        discount_share = (
            Decimal(sum(1 for s in with_compare if s.compare_at is not None and s.compare_at > s.price))
            / Decimal(len(with_compare))
            if with_compare
            else None
        )
        cuts = sum(1 for a, b in zip(items, items[1:], strict=False) if b.price < a.price)
        rises = sum(1 for a, b in zip(items, items[1:], strict=False) if b.price > a.price)

        first, last = items[0].observed_at, items[-1].observed_at
        window_start, window_end = first.date(), last.date()
        window_days = (window_end - window_start).days + 1
        covered: set[date] = set()
        for promo in promos:
            if promo.owner != owner or promo.product_id != product_id:
                continue
            day = max(promo.start, window_start)
            while day <= min(promo.end, window_end):
                covered.add(day)
                day += timedelta(days=1)
        promo_share = Decimal(len(covered)) / Decimal(window_days)

        series.append(
            Series(
                owner=owner,
                product_id=product_id,
                currency=items[0].currency,
                snapshots=len(items),
                first=first,
                last=last,
                latest=items[-1].price,
                median=_median(prices),
                minimum=min(prices),
                maximum=max(prices),
                discount_share=discount_share,
                promo_share=promo_share,
                cuts=cuts,
                rises=rises,
            )
        )
    series.sort(key=lambda s: (s.owner, s.product_id))
    return series


@dataclass(frozen=True, slots=True)
class PairPricing:
    own: Series
    peer: Series
    ratio: Decimal
    position: Position
    price_war_signal: bool


def position_for(own: Series, peer: Series) -> PairPricing:
    ratio = own.median / peer.median
    if ratio >= PREMIUM_RATIO:
        position = Position.PREMIUM
    elif ratio <= VALUE_RATIO:
        position = Position.VALUE
    else:
        position = Position.PARITY
    signal = own.sample_ok and peer.sample_ok and own.cuts >= MIN_CUTS_FOR_SIGNAL and peer.cuts >= MIN_CUTS_FOR_SIGNAL
    return PairPricing(own=own, peer=peer, ratio=ratio, position=position, price_war_signal=signal)


def pair_pricing(series: Sequence[Series], pairs: Sequence[ProductMatch]) -> list[PairPricing]:
    by_key = {(s.owner, s.product_id): s for s in series}
    results: list[PairPricing] = []
    for match in confirmed(pairs):
        own_keys = [key for key in by_key if key[0] == OWN and key[1] == match.own_listing_id]
        peer_keys = [key for key in by_key if key[0] != OWN and key[1] == match.peer_listing_id]
        if own_keys and peer_keys and by_key[own_keys[0]].currency == by_key[peer_keys[0]].currency:
            results.append(position_for(by_key[own_keys[0]], by_key[peer_keys[0]]))
    return results
