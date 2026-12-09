"""Markdown section for product specifications (D2).

Shows confirmed pairs as attribute tables, lists claims and attributes that exist on one side only,
and lists suggested candidates separately. Claims that only a competitor makes are turned into questions.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from know_your_rival.products import (
    Product,
    ProductAttribute,
    RelationKind,
    SpecRow,
    Suggestion,
    compare_products,
)


def _value(attribute: ProductAttribute | None) -> str:
    if attribute is None:
        return "not in catalog"
    return f"{attribute.text} [{attribute.confidence}]"


def _difference(value: Decimal | None) -> str:
    return "" if value is None else f"{value:,.2f}"


def _table(rows: Sequence[SpecRow], own_label: str, peer_label: str) -> list[str]:
    lines = [
        f"| Attribute | {own_label} | {peer_label} | Relation | Difference (own minus peer) |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row.name} | {_value(row.own)} | {_value(row.peer)} | {row.relation} "
            f"| {_difference(row.numeric_difference)} |"
        )
    return lines


def render_specs(
    *,
    own_label: str,
    pairs: Sequence[tuple[Product, Product]],
    suggestions: Sequence[Suggestion],
    own_products: Sequence[Product],
    peer_products: Sequence[Product],
) -> str:
    out: list[str] = ["## D2 Products and specifications", ""]
    out += [
        f"Own products read: {len(own_products)}. Competitor products read: {len(peer_products)}.",
        "Specifications are compared only for confirmed pairs.",
        "Suggested pairs are listed for review and are not compared.",
        "",
    ]

    out += ["### Confirmed pairs", ""]
    if not pairs:
        out += ["No confirmed product pairs.", ""]
    for own, peer in pairs:
        rows = compare_products(own, peer)
        peer_label = peer.owner
        out += [f"#### {own.product_id} vs {peer.product_id} ({peer_label})", ""]
        out += _table(rows, own_label, peer_label)
        out.append("")

        only_peer_claims = [
            r.name for r in rows if r.relation is RelationKind.PEER_ONLY and r.name.startswith("claim_")
        ]
        only_own_claims = [r.name for r in rows if r.relation is RelationKind.OWN_ONLY and r.name.startswith("claim_")]
        if only_peer_claims:
            out += ["Claims only the competitor makes (questions to check):", ""]
            out += [
                f"- {name.removeprefix('claim_').replace('_', ' ')}: do we make this claim, and can we support it?"
                for name in only_peer_claims
            ]
            out.append("")
        if only_own_claims:
            out += ["Claims only we make (check the evidence behind them):", ""]
            out += [f"- {name.removeprefix('claim_').replace('_', ' ')}" for name in only_own_claims]
            out.append("")

    out += ["### Suggested pairs (not compared)", ""]
    if suggestions:
        out += [
            f"- {s.own.product_id} ({own_label}) vs {s.peer.product_id} ({s.peer.owner}): {s.as_match().note}"
            for s in suggestions
        ]
    else:
        out += ["None above the suggestion threshold."]
    out.append("")
    return "\n".join(out)
