"""Markdown report.

The report states what was compared, what could not be compared and why, and what
the data suggests. Its gap lines are follow-up questions, never verdicts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

from know_your_rival.comparison import ComparisonRow, Status
from know_your_rival.matching import ProductMatch
from know_your_rival.model import Issue, Observation, Unit


def _number(value: Decimal | None, places: int = 2) -> str:
    if value is None:
        return "unknown"
    return f"{value:,.{places}f}"


def _amount(value: Decimal | None, unit: Unit | None) -> str:
    """Format a value by its unit: counts as whole numbers, money and percentages with decimals."""
    if unit is Unit.COUNT:
        return _number(value, 0)
    if unit is Unit.PERCENT:
        return _number(value, 1)
    return _number(value, 2)


def _value_cell(obs: Observation | None) -> str:
    if obs is None:
        return "not provided"
    if obs.value is None:
        return f"unknown ({obs.null_reason})"
    text = _amount(obs.value, obs.unit)
    if obs.unit is Unit.PERCENT:
        text += "%"
    elif obs.unit is Unit.CURRENCY:
        text += f" {obs.currency}"
    return f"{text} [{obs.confidence}]"


def _table(rows: Sequence[ComparisonRow], own_label: str, peer_label: str) -> list[str]:
    lines = [
        f"| Metric | {own_label} | {peer_label} | Difference (own minus peer) | Relative to peer | Notes |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        if row.status is Status.COMPARABLE:
            unit = row.own.unit if row.own is not None else None
            diff = _amount(row.abs_diff, unit)
            rel = "n/a" if row.rel_diff_pct is None else f"{_number(row.rel_diff_pct, 1)}%"
            notes = row.reason or ""
        else:
            diff, rel, notes = "not compared", "", row.reason or ""
        lines.append(f"| {row.metric} | {_value_cell(row.own)} | {_value_cell(row.peer)} | {diff} | {rel} | {notes} |")
    return lines


def _split_by_direction(rows: Sequence[ComparisonRow]) -> tuple[list[ComparisonRow], list[ComparisonRow]]:
    """Return (rows where the peer leads, rows where own leads). Rows without a direction are skipped."""
    peer_ahead: list[ComparisonRow] = []
    own_ahead: list[ComparisonRow] = []
    for row in rows:
        if row.status is not Status.COMPARABLE or row.peer_leads is None:
            continue
        (peer_ahead if row.peer_leads else own_ahead).append(row)
    return peer_ahead, own_ahead


def _lead_line(row: ComparisonRow, leader: str) -> str:
    assert row.own is not None and row.peer is not None
    return (
        f"- {row.metric}: {leader} "
        f"(own {_amount(row.own.value, row.own.unit)}, peer {_amount(row.peer.value, row.peer.unit)})"
    )


def render_report(
    *,
    title: str,
    own_label: str,
    peer_label: str,
    scope: Sequence[str],
    store_rows: Sequence[ComparisonRow],
    listing_results: Mapping[ProductMatch, Sequence[ComparisonRow]],
    candidate_matches: Sequence[ProductMatch],
    issues: Sequence[Issue],
) -> str:
    out: list[str] = [f"# {title}", ""]

    out += ["## Scope", ""]
    out += [f"- {line}" for line in scope]
    out += [
        "- Every value shows its confidence label: actual, estimated, or inferred.",
        "- Rows are compared only when period, marketplace, unit, and currency agree.",
        "  Other rows are listed as blocked, with the reason.",
        "",
    ]

    out += ["## Store comparison", ""]
    out += _table(store_rows, own_label, peer_label) if store_rows else ["No metrics to compare."]
    out.append("")

    peer_ahead, own_ahead = _split_by_direction(store_rows)
    out += ["## Where the peer is ahead", ""]
    out += [_lead_line(row, f"{peer_label} is ahead") for row in peer_ahead] or [
        "None among comparable metrics with a defined direction."
    ]
    out += ["", "## Where we are ahead", ""]
    out += [_lead_line(row, "own is ahead") for row in own_ahead] or [
        "None among comparable metrics with a defined direction."
    ]
    out.append("")

    out += ["## Follow-up questions", ""]
    if peer_ahead:
        out += [
            f"- {row.metric}: what differs in listing, price, or visibility, and does the gap persist across periods?"
            for row in peer_ahead
        ]
    else:
        out += ["No gaps to follow up on from the comparable metrics."]
    out.append("")

    out += ["## Data gaps", ""]
    blocked = [row for row in store_rows if row.status is Status.BLOCKED]
    out += [f"- {row.metric}: {row.reason}" for row in blocked] or ["No blocked metrics."]
    out.append("")

    out += ["## Listing comparisons (confirmed matches only)", ""]
    if listing_results:
        for match, rows in listing_results.items():
            out += [
                f"### {match.own_listing_id} vs {match.peer_listing_id}",
                f"Match method: {match.method}. {match.note}".rstrip(),
                "",
            ]
            out += _table(rows, own_label, peer_label)
            out.append("")
    else:
        out += ["No confirmed listing matches.", ""]

    out += ["## Candidate matches (not compared)", ""]
    if candidate_matches:
        out += [
            f"- {m.own_listing_id} vs {m.peer_listing_id}: {m.method}. Needs confirmation." for m in candidate_matches
        ]
    else:
        out += ["None."]
    out.append("")

    out += ["## Data quality", ""]
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    infos = [i for i in issues if i.severity == "info"]
    out += [f"- Errors: {len(errors)}", f"- Warnings: {len(warnings)}", f"- Notes: {len(infos)}"]
    for issue in errors + warnings:
        location = f" (line {issue.source_row})" if issue.source_row else ""
        out.append(f"  - [{issue.severity}] {issue.code}: {issue.message}{location}")
    out.append("")
    return "\n".join(out)
