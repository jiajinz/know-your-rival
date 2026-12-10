"""Markdown sections for advertising (D9) and operations signals (D10).

D9 reports what was seen in imported ads: how many, on which platforms, in which formats, and which claim
codes they carry. It is not spend or reach. D10 compares shipping and returns policy values with their
evidence IDs, and shows stock patterns with their sample sizes. Differences are questions to check.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from know_your_rival.content import MIN_ITEMS, Cadence, Category, ContentItem, OwnerCoding
from know_your_rival.ops import PolicyValue, StockSeries
from know_your_rival.voc import OWN


def _pct(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value * Decimal(100):.0f}%"


def _label(owner: str, own_label: str) -> str:
    return own_label if owner == OWN else owner


def render_ads(
    *,
    own_label: str,
    ads: Sequence[ContentItem],
    cadences: Sequence[Cadence],
    codings: Sequence[OwnerCoding],
    ads_present: bool,
) -> str:
    out: list[str] = ["## D9 Advertising", ""]
    out += [
        "Ads are imported by hand from what was seen in public ad libraries,",
        "or from exports the user is allowed to use.",
        f"Counts show what was seen, not spend or reach. Patterns need at least {MIN_ITEMS} ads on that side.",
        "",
    ]
    if not ads_present:
        out += ["No ads imported.", ""]
        return "\n".join(out)

    out += ["| Side | Ads | First seen | Last seen | Platforms | Formats | Sample |", "|---|---|---|---|---|---|---|"]
    for c in cadences:
        if c.items == 0:
            continue
        platforms = sorted({i.channel for i in ads if i.owner == c.owner and i.channel})
        out.append(
            f"| {_label(c.owner, own_label)} | {c.items} | {c.first} | {c.last} | "
            f"{', '.join(platforms) or 'n/a'} | {', '.join(f'{k} {v}' for k, v in sorted(c.type_mix.items()))} | "
            f"{'pattern' if c.sample_ok else 'anecdotal'} |"
        )
    out.append("")

    claim_shares = [
        (coding, share) for coding in codings for share in coding.shares if share.code.category is Category.CLAIM
    ]
    out += ["### Claims in ads", ""]
    if not claim_shares:
        out += ["No claim codes applied to ads yet.", ""]
    else:
        out += ["| Side | Claim | Ads | Share | Sample | Ad IDs |", "|---|---|---|---|---|---|"]
        for coding, share in claim_shares:
            ids = ", ".join(share.item_ids[:5]) + (" ..." if len(share.item_ids) > 5 else "")
            out.append(
                f"| {_label(coding.owner, own_label)} | {share.code.name} | {len(share.item_ids)} "
                f"| {_pct(share.share)} | "
                f"{'pattern' if coding.sample_ok else 'anecdotal'} | {ids} |"
            )
        out.append("")
    return "\n".join(out)


def render_ops(
    *,
    own_label: str,
    policies: Sequence[PolicyValue],
    stock: Sequence[StockSeries],
    owners: Sequence[str],
) -> str:
    out: list[str] = ["## D10 Operations signals", ""]
    out += [
        "Policy values are as captured, each with its evidence ID. Stock patterns need "
        "at least four snapshots over fourteen days on that side.",
        "",
    ]

    out += ["### Shipping and returns", ""]
    if not policies:
        out += ["No policy values recorded.", ""]
    else:
        fields = sorted({p.field for p in policies})
        header = ["| Field | " + " | ".join(_label(o, own_label) for o in owners) + " | Difference (own minus peer) |"]
        out += header + ["|---|" + "---|" * (len(owners) + 1)]
        for field in fields:
            cells: list[str] = []
            values: dict[str, PolicyValue] = {}
            for owner in owners:
                match = next((p for p in policies if p.owner == owner and p.field == field), None)
                if match is None:
                    cells.append("not recorded")
                    continue
                values[owner] = match
                shown = f"{match.value} {match.currency or ''}".strip()
                cells.append(f"{shown} [{match.evidence_id}]")
            difference = ""
            own_value = values.get(OWN)
            peer_values = [v for o, v in values.items() if o != OWN]
            if own_value and peer_values and isinstance(own_value.value, Decimal):
                peer_value = peer_values[0].value
                if isinstance(peer_value, Decimal):
                    difference = f"{own_value.value - peer_value:+,.2f}"
            out.append(f"| {field} | " + " | ".join(cells) + f" | {difference} |")
        out.append("")

    out += ["### Stock patterns", ""]
    if not stock:
        out += ["No stock snapshots recorded.", ""]
    else:
        out += [
            "| Owner | Product | Snapshots | Span (days) | Out-of-stock share | Out transitions | Sample |",
            "|---|---|---|---|---|---|---|",
        ]
        for s in stock:
            span = (s.last.date() - s.first.date()).days
            out.append(
                f"| {_label(s.owner, own_label)} | {s.product_id} | {s.snapshots} | {span} | "
                f"{_pct(s.out_share)} | {s.out_transitions} | {'ok' if s.sample_ok else 'limited'} |"
            )
        out.append("")

    out += ["### Questions to check", ""]
    questions: list[str] = []
    own_fee = next((p for p in policies if p.owner == OWN and p.field == "free_shipping_threshold"), None)
    for p in policies:
        if p.owner == OWN or own_fee is None or p.field != "free_shipping_threshold":
            continue
        if isinstance(p.value, Decimal) and isinstance(own_fee.value, Decimal) and p.value < own_fee.value:
            questions.append(
                f"- {p.owner} offers free shipping from {p.value} {p.currency or ''}; our threshold is "
                f"{own_fee.value} {own_fee.currency or ''}. Which threshold do our customers respond to?"
            )
    for p in policies:
        if p.owner == OWN or p.field != "returns_window_days":
            continue
        own_window = next((q for q in policies if q.owner == OWN and q.field == "returns_window_days"), None)
        if (
            own_window
            and isinstance(p.value, Decimal)
            and isinstance(own_window.value, Decimal)
            and p.value > own_window.value
        ):
            questions.append(
                f"- {p.owner} accepts returns for {p.value} days; we accept {own_window.value}. "
                "Is our window a cost or a trust signal for our customers?"
            )
    out += questions or ["No policy difference meets the questioning threshold yet."]
    out.append("")
    return "\n".join(out)
