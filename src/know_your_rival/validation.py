"""Checks run over observations after adapters have produced them.

Errors block use of the affected numbers. Warnings need a human look.
Info entries are counts and notes. Nothing is silently dropped.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from know_your_rival.model import EntityType, Issue, Observation, Unit


@dataclass(frozen=True, slots=True)
class ValidationReport:
    issues: tuple[Issue, ...]

    @property
    def errors(self) -> tuple[Issue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "error")

    @property
    def ok(self) -> bool:
        return not self.errors


def validate(
    observations: Sequence[Observation],
    issues: Sequence[Issue] = (),
) -> ValidationReport:
    found: list[Issue] = list(issues)

    seen_keys: set[tuple[object, ...]] = set()
    for obs in observations:
        key = (
            obs.entity_type,
            obs.entity_id,
            obs.metric,
            obs.period_start,
            obs.period_end,
            obs.marketplace,
        )
        if key in seen_keys:
            found.append(
                Issue(
                    "error",
                    "duplicate_observation",
                    f"{obs.entity_id} / {obs.metric} for {obs.period_start} to {obs.period_end} "
                    "appears more than once",
                    obs.source.source_file,
                    obs.source.source_rows[0],
                )
            )
        seen_keys.add(key)

        if obs.value is None:
            continue
        if obs.unit is Unit.PERCENT and not (0 <= obs.value <= 100):
            found.append(
                Issue(
                    "error",
                    "percent_out_of_range",
                    f"{obs.entity_id} / {obs.metric} is {obs.value}, outside 0 to 100",
                    obs.source.source_file,
                    obs.source.source_rows[0],
                )
            )
        if obs.unit in (Unit.COUNT, Unit.CURRENCY) and obs.value < 0:
            found.append(
                Issue(
                    "warning",
                    "negative_value",
                    f"{obs.entity_id} / {obs.metric} is negative ({obs.value}); check the source",
                    obs.source.source_file,
                    obs.source.source_rows[0],
                )
            )

    currencies_by_scope: dict[tuple[EntityType, str, date, date, str], set[str | None]] = defaultdict(set)
    for obs in observations:
        if obs.unit is Unit.CURRENCY and obs.value is not None:
            scope = (obs.entity_type, obs.entity_id, obs.period_start, obs.period_end, obs.marketplace)
            currencies_by_scope[scope].add(obs.currency)
    for group_key, currencies in currencies_by_scope.items():
        if len(currencies) > 1:
            found.append(
                Issue(
                    "error",
                    "mixed_currency",
                    f"{group_key[1]} has money values in {sorted(c or '?' for c in currencies)} "
                    f"for the same period",
                    "",
                )
            )

    unknown_counts = Counter(obs.metric for obs in observations if obs.value is None)
    for metric, count in sorted(unknown_counts.items()):
        found.append(
            Issue(
                "info",
                "unknown_values",
                f"{count} {metric} value(s) are unknown; each carries a null_reason",
                "",
            )
        )

    return ValidationReport(tuple(found))
