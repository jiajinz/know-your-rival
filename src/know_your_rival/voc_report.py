"""Markdown section for customer voice (D4).

Ratings are shown for every side. Themes are shown with their sample size and coverage.
Every theme line cites the review IDs behind it. Comparisons are shown only when both sides
meet the sample rule and both are fully coded. Questions are prompts, not conclusions.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from know_your_rival.voc import (
    MIN_REVIEWS,
    OWN,
    Codebook,
    OwnerVoice,
    Polarity,
    RatingSummary,
    Review,
)


def _pct(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value * Decimal(100):.0f}%"


def _points(value: Decimal) -> str:
    return f"{value * Decimal(100):+.0f} pts"


def _label(owner: str, own_label: str) -> str:
    return own_label if owner == OWN else owner


def render_voc(
    *,
    own_label: str,
    reviews: Sequence[Review],
    ratings: Sequence[RatingSummary],
    voices: Sequence[OwnerVoice],
    codebook: Codebook | None,
) -> str:
    out: list[str] = ["## D4 Customer voice", ""]
    out += [
        f"Pattern rule: a theme or rating pattern is reported only from at least {MIN_REVIEWS} reviews on that side. "
        "Fewer reviews are anecdotes.",
        "Reviewer identities are not read. Contact details in review text are removed. Excerpts are truncated.",
        "",
    ]

    out += ["### Ratings", ""]
    if not ratings or all(r.count == 0 for r in ratings):
        out += ["No reviews.", ""]
    else:
        out += [
            "| Side | Reviews | Mean | 1 to 2 stars | 1 | 2 | 3 | 4 | 5 | Sample |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in ratings:
            if r.count == 0:
                continue
            mean = "n/a" if r.mean is None else f"{r.mean:.2f}"
            sample = "pattern" if r.sample_ok else "anecdotal"
            out.append(
                f"| {_label(r.owner, own_label)} | {r.count} | {mean} | {_pct(r.low_share)} | "
                f"{r.counts[1]} | {r.counts[2]} | {r.counts[3]} | {r.counts[4]} | {r.counts[5]} | {sample} |"
            )
        out.append("")

    out += ["### Themes", ""]
    if codebook is None:
        out += ["No codebook supplied, so no themes were coded.", ""]
        return "\n".join(out)

    out += [f"Codebook version {codebook.version}. Each line cites the review IDs behind it.", ""]
    by_key = {(r.owner, r.review_id): r for r in reviews}
    for voice in voices:
        name = _label(voice.owner, own_label)
        coverage = _pct(voice.coverage)
        complete = voice.coverage == Decimal(1)
        out += [f"#### {name}: {voice.review_count} reviews, coded {voice.coded_count} ({coverage})", ""]
        if voice.review_count == 0:
            out += ["No reviews.", ""]
            continue
        if not complete:
            out += ["Coverage is incomplete, so shares are lower bounds.", ""]
        if not voice.themes:
            out += ["No themes coded yet.", ""]
            continue
        out += [
            "| Theme | Polarity | Reviews | Share | Positive / negative / neutral | Sample | Review IDs |",
            "|---|---|---|---|---|---|---|",
        ]
        for t in voice.themes:
            sample = "pattern" if voice.sample_ok else "anecdotal"
            ids = ", ".join(t.review_ids[:5]) + (" ..." if len(t.review_ids) > 5 else "")
            out.append(
                f"| {t.theme.name} | {t.theme.polarity} | {len(t.review_ids)} | {_pct(t.share)} | "
                f"{t.positive} / {t.negative} / {t.neutral} | {sample} | {ids} |"
            )
        out.append("")
        for t in voice.themes:
            if t.theme.polarity is Polarity.QUESTION or not t.review_ids:
                continue
            first = by_key.get((voice.owner, t.review_ids[0]))
            if first is not None:
                out.append(
                    f"> {t.theme.name} ({first.review_id}, {first.rating} stars, {first.review_date}): "
                    f'"{first.excerpt()}"'
                )
        if any(t.theme.polarity is not Polarity.QUESTION for t in voice.themes):
            out.append("")

    out += ["### Comparison", ""]
    own = next((v for v in voices if v.owner == OWN), None)
    comparable = []
    if own is not None:
        for peer in voices:
            if peer.owner == OWN:
                continue
            for t in own.themes:
                match = next((p for p in peer.themes if p.theme.code == t.theme.code), None)
                if match is None:
                    continue
                if own.sample_ok and peer.sample_ok and own.coverage == Decimal(1) and peer.coverage == Decimal(1):
                    diff = (t.share or Decimal(0)) - (match.share or Decimal(0))
                    comparable.append(
                        f"- {t.theme.name}: {_label(own.owner, own_label)} {_pct(t.share)} vs "
                        f"{_label(peer.owner, own_label)} {_pct(match.share)} ({_points(diff)})"
                    )
                else:
                    comparable.append(
                        f"- {t.theme.name}: not compared (needs at least {MIN_REVIEWS} reviews on both sides, "
                        "and full coding)"
                    )
    out += comparable or ["No theme appears on both sides yet."]
    out.append("")

    out += ["### Questions to check", ""]
    questions: list[str] = []
    for voice in voices:
        if voice.owner != OWN or not voice.sample_ok:
            continue
        for t in voice.themes:
            if t.theme.polarity is Polarity.COMPLAINT and t.share is not None and t.share >= Decimal("0.10"):
                questions.append(
                    f'- Complaint theme "{t.theme.name}" appears in {_pct(t.share)} of our reviews: '
                    "what in the product, listing, or delivery would address it, and how would we check?"
                )
    for voice in voices:
        if voice.owner == OWN:
            continue
        for t in voice.themes:
            if t.theme.polarity is Polarity.PRAISE and t.share is not None and t.share >= Decimal("0.10"):
                questions.append(
                    f'- {voice.owner} customers praise "{t.theme.name}" ({_pct(t.share)} of their reviews): '
                    "do we offer the same, and is it visible on our listing?"
                )
    out += questions or ["No theme meets the questioning threshold yet."]
    out.append("")
    return "\n".join(out)
