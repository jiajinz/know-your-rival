"""Reader for the canonical observations CSV, used for peer and third-party figures.

Each row is one observation. Users convert their competitor data into this shape
themselves. The reader is strict: a bad row is reported and skipped, never guessed.
A blank value must carry a null_reason.
"""

from __future__ import annotations

import csv
from datetime import date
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

COLUMNS: tuple[str, ...] = (
    "entity_type",
    "entity_id",
    "metric",
    "value",
    "unit",
    "currency",
    "period_start",
    "period_end",
    "marketplace",
    "confidence",
    "source_name",
    "null_reason",
)


def _text(row: dict[str, str | None], column: str) -> str:
    return (row.get(column) or "").strip()


def _row_to_observation(row: dict[str, str | None], file_name: str, line: int) -> Observation:
    unit = Unit(_text(row, "unit"))
    raw_value = row.get("value")
    value = parse_count(raw_value) if unit is Unit.COUNT else parse_decimal(raw_value)

    reason = _text(row, "null_reason") or None
    if value is None and reason is None:
        reason = "blank in peer file"

    source_name = _text(row, "source_name")
    if not source_name:
        raise ValueError("source_name is required")

    return Observation(
        entity_type=EntityType(_text(row, "entity_type")),
        entity_id=_text(row, "entity_id"),
        metric=_text(row, "metric"),
        value=value,
        unit=unit,
        currency=_text(row, "currency") or None,
        period_start=date.fromisoformat(_text(row, "period_start")),
        period_end=date.fromisoformat(_text(row, "period_end")),
        marketplace=_text(row, "marketplace"),
        confidence=Confidence(_text(row, "confidence")),
        source=SourceRef(source_name, file_name, (line,)),
        null_reason=reason,
    )


def read_observations(path: str | Path) -> AdapterResult:
    path = Path(path)
    file_name = path.name
    observations: list[Observation] = []
    issues: list[Issue] = []

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        missing = [column for column in COLUMNS if column not in fields]
        if missing:
            raise SchemaError(f"{file_name}: missing required columns {missing}")

        for row in reader:
            line = reader.line_num
            try:
                observations.append(_row_to_observation(row, file_name, line))
            except (ValueError, ParseError) as exc:
                issues.append(
                    Issue("error", "invalid_observation_row", f"row skipped: {exc}", file_name, line)
                )

    return AdapterResult(observations=tuple(observations), issues=tuple(issues))
