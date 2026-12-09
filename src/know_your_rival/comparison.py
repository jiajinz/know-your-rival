"""Comparison of one entity against a peer on the same metrics.

A row is comparable only when period, marketplace, unit, and currency agree, and both
values are known. Everything else is blocked with a reason. Differences use the own side
as the base. Differing confidence labels are shown, never hidden.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from know_your_rival.metrics import CATALOG
from know_your_rival.model import Observation


class Status(StrEnum):
    COMPARABLE = "comparable"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class ComparisonRow:
    metric: str
    status: Status
    reason: str | None
    own: Observation | None
    peer: Observation | None
    abs_diff: Decimal | None = None
    rel_diff_pct: Decimal | None = None
    peer_leads: bool | None = None


def _index(observations: Sequence[Observation]) -> dict[str, list[Observation]]:
    indexed: dict[str, list[Observation]] = {}
    for obs in observations:
        indexed.setdefault(obs.metric, []).append(obs)
    return indexed


def _blocked(metric: str, reason: str, own: Observation | None, peer: Observation | None) -> ComparisonRow:
    return ComparisonRow(metric, Status.BLOCKED, reason, own, peer)


def _compare_one(
    metric: str,
    own_list: list[Observation] | None,
    peer_list: list[Observation] | None,
) -> ComparisonRow:
    if not own_list:
        return _blocked(metric, "own value not provided", None, peer_list[0] if peer_list else None)
    if not peer_list:
        return _blocked(metric, "peer value not provided", own_list[0], None)
    if len(own_list) > 1 or len(peer_list) > 1:
        return _blocked(metric, "more than one value on one side; resolve duplicates first", own_list[0], peer_list[0])

    own, peer = own_list[0], peer_list[0]
    if own.period_start != peer.period_start or own.period_end != peer.period_end:
        return _blocked(metric, "different periods", own, peer)
    if own.marketplace != peer.marketplace:
        return _blocked(metric, "different marketplaces", own, peer)
    if own.unit is not peer.unit:
        return _blocked(metric, f"different units ({own.unit} vs {peer.unit})", own, peer)
    if own.currency != peer.currency:
        return _blocked(metric, f"different currencies ({own.currency} vs {peer.currency})", own, peer)

    if own.value is None or peer.value is None:
        parts = []
        if own.value is None:
            parts.append(f"own is unknown: {own.null_reason}")
        if peer.value is None:
            parts.append(f"peer is unknown: {peer.null_reason}")
        return _blocked(metric, "; ".join(parts), own, peer)

    abs_diff = own.value - peer.value
    rel_diff = None if peer.value == 0 else abs_diff / peer.value * Decimal(100)

    spec = CATALOG.get(metric)
    peer_leads: bool | None = None
    if spec is not None and spec.higher_is_better is not None:
        peer_leads = peer.value > own.value if spec.higher_is_better else peer.value < own.value

    reason = None
    if own.confidence is not peer.confidence:
        reason = f"labels differ: own is {own.confidence}, peer is {peer.confidence}"
    return ComparisonRow(
        metric=metric,
        status=Status.COMPARABLE,
        reason=reason,
        own=own,
        peer=peer,
        abs_diff=abs_diff,
        rel_diff_pct=rel_diff,
        peer_leads=peer_leads,
    )


def compare(own: Sequence[Observation], peer: Sequence[Observation]) -> list[ComparisonRow]:
    """Compare two sets of observations metric by metric. Catalog order first, then the rest."""
    own_by = _index(own)
    peer_by = _index(peer)
    names = [name for name in CATALOG if name in own_by or name in peer_by]
    names += sorted((set(own_by) | set(peer_by)) - set(names))
    return [_compare_one(name, own_by.get(name), peer_by.get(name)) for name in names]
