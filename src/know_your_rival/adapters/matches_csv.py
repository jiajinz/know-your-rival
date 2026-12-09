"""Reader for the product match CSV.

Columns: own_listing_id, peer_listing_id, status (candidate or confirmed), method, note.
Invalid rows are reported and skipped. Only confirmed rows feed comparisons.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from know_your_rival.matching import MatchStatus, ProductMatch
from know_your_rival.model import Issue, SchemaError

COLUMNS: tuple[str, ...] = ("own_listing_id", "peer_listing_id", "status", "method", "note")


@dataclass(frozen=True, slots=True)
class MatchesReadResult:
    matches: tuple[ProductMatch, ...]
    issues: tuple[Issue, ...]


def read_matches(path: str | Path) -> MatchesReadResult:
    path = Path(path)
    file_name = path.name
    matches: list[ProductMatch] = []
    issues: list[Issue] = []

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        missing = [column for column in COLUMNS if column not in fields]
        if missing:
            raise SchemaError(f"{file_name}: missing required columns {missing}")

        for row in reader:
            line = reader.line_num
            own_id = (row.get("own_listing_id") or "").strip()
            peer_id = (row.get("peer_listing_id") or "").strip()
            status_text = (row.get("status") or "").strip()
            if not own_id or not peer_id:
                issues.append(
                    Issue("error", "invalid_match_row", "both listing IDs are required; row skipped", file_name, line)
                )
                continue
            try:
                status = MatchStatus(status_text)
            except ValueError:
                issues.append(
                    Issue(
                        "error",
                        "invalid_match_row",
                        f"status must be 'candidate' or 'confirmed', got {status_text!r}; row skipped",
                        file_name,
                        line,
                    )
                )
                continue
            matches.append(
                ProductMatch(
                    own_listing_id=own_id,
                    peer_listing_id=peer_id,
                    status=status,
                    method=(row.get("method") or "").strip(),
                    note=(row.get("note") or "").strip(),
                )
            )

    return MatchesReadResult(matches=tuple(matches), issues=tuple(issues))
