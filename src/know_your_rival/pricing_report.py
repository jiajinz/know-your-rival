"""Markdown section for pricing and promotions (D3).

The section shows each price series, the position against confirmed peers, and price-war signals.
Every position and signal comes with its sample size and is written as a prompt to check.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from know_your_rival.pricing import (
    MIN_CUTS_FOR_SIGNAL,
    MIN_SNAPSHOTS,
    MIN_SPAN_DAYS,
    PairPricing,
    Position,
    Series,
)


def _money(value: Decimal) -> str:
    return f"{value:,.2f}"


def _percent(value: Decimal | None) -> str:
    return "not shown" if value is None else f"{value * Decimal(100):.0f}%"


def render_pricing(
    *,
    series: Sequence[Series],
    pairs: Sequence[PairPricing],
    promo_count: int,
) -> str:
    out: list[str] = ["## D3 Pricing and promotions", ""]
    out += [
        f"Sample rule: a price signal needs at least {MIN_SNAPSHOTS} snapshots spanning at least "
        f"{MIN_SPAN_DAYS} days on each side. Promotions recorded: {promo_count}.",
        "Position compares medians on confirmed pairs only. Signals are prompts to check, not conclusions.",
        "",
    ]

    out += ["### Price series", ""]
    if not series:
        out += ["No price snapshots.", ""]
    else:
        out += [
            "| Owner | Product | Currency | Snapshots | Span (days) | Latest | Median | Range | Discount shown "
            "| Promo coverage | Cuts | Rises | Sample |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for s in series:
            sample = "ok" if s.sample_ok else "limited"
            out.append(
                f"| {s.owner} | {s.product_id} | {s.currency} | {s.snapshots} | {s.span_days} | "
                f"{_money(s.latest)} | {_money(s.median)} | {_money(s.minimum)} to {_money(s.maximum)} | "
                f"{_percent(s.discount_share)} | {_percent(s.promo_share)} | {s.cuts} | {s.rises} | {sample} |"
            )
        out.append("")

    out += ["### Position against confirmed peers", ""]
    if not pairs:
        out += ["No confirmed pairs with price series.", ""]
    else:
        for p in pairs:
            limited = "" if (p.own.sample_ok and p.peer.sample_ok) else " (limited sample)"
            out.append(
                f"- {p.own.product_id} vs {p.peer.product_id} ({p.peer.owner}): median ratio {p.ratio:.2f}; "
                f"position: {p.position}{limited}"
            )
        out.append("")

    out += ["### Price-war signals", ""]
    signals = [p for p in pairs if p.price_war_signal]
    if signals:
        for p in signals:
            out.append(
                f"- {p.own.product_id} vs {p.peer.product_id}: both sides cut prices at least "
                f"{MIN_CUTS_FOR_SIGNAL} times in the window. Check what drove the cuts and what they do to margin."
            )
    else:
        out.append("None. Either no pair met the sample rule, or the price moves do not show a pattern on both sides.")
    out.append("")

    out += ["### Questions to check", ""]
    questions: list[str] = []
    for p in pairs:
        if p.position is Position.PREMIUM:
            questions.append(
                f"- {p.own.product_id} is priced above {p.peer.product_id}: is the premium visible to customers "
                "(see D2 specifications and D4 reviews)?"
            )
        elif p.position is Position.VALUE:
            questions.append(
                f"- {p.own.product_id} is priced below {p.peer.product_id}: is this a deliberate value position, "
                "and does margin hold?"
            )
        else:
            questions.append(
                f"- {p.own.product_id} and {p.peer.product_id} are at parity: "
                "what makes the offer different at the same price?"
            )
    out += questions or ["No pairs to question yet."]
    out.append("")
    return "\n".join(out)
