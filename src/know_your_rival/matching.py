"""Product matches between own listings and competitor listings.

Only confirmed matches feed conclusions. Candidates are listed for human review and
are never compared.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from know_your_rival.comparison import ComparisonRow, compare
from know_your_rival.model import Observation


class MatchStatus(StrEnum):
    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"


@dataclass(frozen=True, slots=True)
class ProductMatch:
    own_listing_id: str
    peer_listing_id: str
    status: MatchStatus
    method: str
    note: str = ""


def confirmed(matches: Sequence[ProductMatch]) -> tuple[ProductMatch, ...]:
    return tuple(match for match in matches if match.status is MatchStatus.CONFIRMED)


def candidates(matches: Sequence[ProductMatch]) -> tuple[ProductMatch, ...]:
    return tuple(match for match in matches if match.status is MatchStatus.CANDIDATE)


def compare_confirmed_listings(
    own: Sequence[Observation],
    peer: Sequence[Observation],
    matches: Sequence[ProductMatch],
) -> dict[ProductMatch, list[ComparisonRow]]:
    """Compare each confirmed listing pair on the listing metrics that both sides provide."""
    results: dict[ProductMatch, list[ComparisonRow]] = {}
    for match in confirmed(matches):
        own_rows = [obs for obs in own if obs.entity_id == match.own_listing_id]
        peer_rows = [obs for obs in peer if obs.entity_id == match.peer_listing_id]
        results[match] = compare(own_rows, peer_rows)
    return results
