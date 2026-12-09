"""Canonical data model.

Every stored number is an Observation: a value with its unit, period, confidence
label, and provenance back to the source file and physical line numbers.
Unknown values are kept as None with a reason; they are never replaced by zero.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")


class SchemaError(ValueError):
    """Raised when a file does not have the columns an adapter requires."""


class Confidence(StrEnum):
    ACTUAL = "actual"
    OBSERVED = "observed"  # captured as-is from a public page or product, with a timestamp
    ESTIMATED = "estimated"
    INFERRED = "inferred"


class Unit(StrEnum):
    CURRENCY = "currency"
    COUNT = "count"
    PERCENT = "percent"  # percentage points: 25.5 means 25.5 %
    RANK = "rank"


class EntityType(StrEnum):
    OWN_STORE = "own_store"
    COMPETITOR_STORE = "competitor_store"
    LISTING = "listing"


@dataclass(frozen=True, slots=True)
class SourceRef:
    """Provenance: which file and which physical line numbers produced a value.

    Line numbers are physical lines in the file, with the header on line 1.
    """

    source_name: str
    source_file: str
    source_rows: tuple[int, ...]

    def __post_init__(self) -> None:
        if not self.source_name:
            raise ValueError("source_name is required")
        if not self.source_file:
            raise ValueError("source_file is required")
        if not self.source_rows or any(row < 1 for row in self.source_rows):
            raise ValueError("source_rows must be a non-empty tuple of line numbers >= 1")


@dataclass(frozen=True, slots=True)
class Observation:
    entity_type: EntityType
    entity_id: str
    metric: str
    value: Decimal | None
    unit: Unit
    currency: str | None
    period_start: date
    period_end: date
    marketplace: str
    confidence: Confidence
    source: SourceRef
    null_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.entity_id:
            raise ValueError("entity_id is required")
        if not self.metric:
            raise ValueError("metric is required")
        if not self.marketplace:
            raise ValueError("marketplace is required")
        if self.period_start > self.period_end:
            raise ValueError("period_start must not be after period_end")

        if self.value is None:
            if not self.null_reason:
                raise ValueError("an unknown value must carry a null_reason")
        else:
            if not isinstance(self.value, Decimal):
                raise TypeError("value must be a Decimal, never a float")
            if not self.value.is_finite():
                raise ValueError("value must be finite")
            if self.null_reason is not None:
                raise ValueError("a known value cannot carry a null_reason")

        if self.currency is not None and not _CURRENCY_PATTERN.match(self.currency):
            raise ValueError("currency must be an ISO 4217 code such as USD")

        if self.unit is Unit.CURRENCY:
            if self.value is not None and self.currency is None:
                raise ValueError("a known currency value needs a currency code")
        elif self.currency is not None:
            raise ValueError("currency is only allowed for the currency unit")


Severity = Literal["error", "warning", "info"]


@dataclass(frozen=True, slots=True)
class Issue:
    """A problem or note found while reading or checking data. Nothing is dropped silently."""

    severity: Severity
    code: str
    message: str
    source_file: str
    source_row: int | None = None


@dataclass(frozen=True, slots=True)
class AdapterResult:
    observations: tuple[Observation, ...]
    issues: tuple[Issue, ...]
