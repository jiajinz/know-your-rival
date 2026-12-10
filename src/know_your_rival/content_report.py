"""Markdown sections for social and content (D6), brand and style (D7), and audience (D8).

Every audience segment is labelled inferred and described at segment level. Patterns need MIN_ITEMS
items on that side. Comparisons need both sides to qualify and be fully coded. Items are cited by ID.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from know_your_rival.content import MIN_ITEMS, Cadence, Category, ContentCodebook, ContentItem, OwnerCoding
from know_your_rival.voc import OWN

EXCERPT_CHARS = 120


def _pct(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value * Decimal(100):.0f}%"


def _points(value: Decimal) -> str:
    return f"{value * Decimal(100):+.0f} pts"


def _label(owner: str, own_label: str) -> str:
    return own_label if owner == OWN else owner


def _excerpt(text: str) -> str:
    return text if len(text) <= EXCERPT_CHARS else text[: EXCERPT_CHARS - 1].rstrip() + "…"


def render_content(
    *,
    own_label: str,
    items: Sequence[ContentItem],
    cadences: Sequence[Cadence],
    codings: Sequence[OwnerCoding],
    codebook: ContentCodebook | None,
) -> str:
    out: list[str] = ["## D6 Social and content", ""]
    out += [
        f"Pattern rule: a pattern needs at least {MIN_ITEMS} items on that side. Fewer are anecdotes.",
        "Only the content and counts are read. No author, account, or follower information is used.",
        "",
        "| Side | Items | First | Last | Posts per week | Median engagement (items with a count) | Types | Sample |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in cadences:
        if c.items == 0:
            continue
        mix = ", ".join(f"{k} {v}" for k, v in sorted(c.type_mix.items()))
        engagement = "n/a" if c.median_engagement is None else f"{c.median_engagement:.0f} ({c.with_engagement})"
        per_week = "limited (under one week)" if c.per_week is None else f"{c.per_week:.1f}"
        out.append(
            f"| {_label(c.owner, own_label)} | {c.items} | {c.first} | {c.last} | {per_week} | {engagement} | "
            f"{mix} | {'pattern' if c.sample_ok else 'anecdotal'} |"
        )
    out.append("")

    if codebook is None:
        out += ["## D7 Brand and style", "", "No codebook supplied, so style and claims were not coded.", ""]
        out += ["## D8 Target audience", "", "No codebook supplied, so audience segments were not drawn.", ""]
        return "\n".join(out)

    by_id = {(i.owner, i.item_id): i for i in items}

    out += ["## D7 Brand and style", ""]
    out += [
        f"Codebook version {codebook.version}. Codes are judgments, so every share is `inferred` and cites item IDs.",
        "",
    ]
    style_codes = {k: v for k, v in codebook.codes.items() if v.category in (Category.STYLE, Category.CLAIM)}
    for coding in codings:
        name = _label(coding.owner, own_label)
        shown = [s for s in coding.shares if s.code.category in (Category.STYLE, Category.CLAIM)]
        out += [f"#### {name}: {coding.items} items, coded {coding.coded_items} ({_pct(coding.coverage)})", ""]
        if coding.items == 0:
            out += ["No items.", ""]
            continue
        if coding.coverage != Decimal(1):
            out += ["Coverage is incomplete, so shares are lower bounds.", ""]
        if not shown:
            out += ["No style or claim codes applied yet.", ""]
            continue
        out += ["| Code | Category | Items | Share | Sample | Item IDs |", "|---|---|---|---|---|---|"]
        for s in shown:
            ids = ", ".join(s.item_ids[:5]) + (" ..." if len(s.item_ids) > 5 else "")
            out.append(
                f"| {s.code.name} | {s.code.category} | {len(s.item_ids)} | {_pct(s.share)} | "
                f"{'pattern' if coding.sample_ok else 'anecdotal'} | {ids} |"
            )
        out.append("")
        first = shown[0].item_ids[0] if shown and shown[0].item_ids else None
        if first is not None and (coding.owner, first) in by_id:
            sample = by_id[(coding.owner, first)]
            out.append(
                f'> {shown[0].code.name} ({sample.item_id}, {sample.posted_at.date()}): "{_excerpt(sample.text)}"'
            )
            out.append("")

    out += ["### Style and claim comparison", ""]
    own = next((c for c in codings if c.owner == OWN), None)
    comparison_lines: list[str] = []
    if own is not None:
        for peer in codings:
            if peer.owner == OWN:
                continue
            for code_id in sorted(style_codes):
                mine = next((s for s in own.shares if s.code.code_id == code_id), None)
                theirs = next((s for s in peer.shares if s.code.code_id == code_id), None)
                if mine is None and theirs is None:
                    continue
                name = style_codes[code_id].name
                if own.sample_ok and peer.sample_ok and own.coverage == Decimal(1) and peer.coverage == Decimal(1):
                    own_share = mine.share if mine and mine.share is not None else Decimal(0)
                    peer_share = theirs.share if theirs and theirs.share is not None else Decimal(0)
                    comparison_lines.append(
                        f"- {name}: {_label(own.owner, own_label)} {_pct(own_share)} vs "
                        f"{_label(peer.owner, own_label)} {_pct(peer_share)} ({_points(own_share - peer_share)})"
                    )
                else:
                    comparison_lines.append(
                        f"- {name}: not compared (needs at least {MIN_ITEMS} items on both sides, and full coding)"
                    )
    out += comparison_lines or ["No comparable style codes yet."]
    out.append("")

    out += ["## D8 Target audience", ""]
    out += [
        "Every segment below is inferred from what the content addresses. Segments describe content, not people.",
        "",
    ]
    any_segment = False
    for coding in codings:
        segments = [s for s in coding.shares if s.code.category is Category.AUDIENCE]
        if not segments:
            continue
        any_segment = True
        name = _label(coding.owner, own_label)
        out += [f"#### {name} (inferred)", ""]
        out += ["| Segment | Items | Share | Sample | Item IDs |", "|---|---|---|---|---|"]
        for s in segments:
            ids = ", ".join(s.item_ids[:5]) + (" ..." if len(s.item_ids) > 5 else "")
            out.append(
                f"| {s.code.name} | {len(s.item_ids)} | {_pct(s.share)} | "
                f"{'pattern' if coding.sample_ok else 'anecdotal'} | {ids} |"
            )
        out.append("")
    if not any_segment:
        out += ["No audience segments drawn yet.", ""]

    out += ["### Questions to check", ""]
    questions: list[str] = []
    if own is not None:
        for peer in codings:
            if peer.owner == OWN or not peer.sample_ok:
                continue
            for s in peer.shares:
                if s.code.category is Category.AUDIENCE and s.share is not None and s.share >= Decimal("0.10"):
                    mine = next((m for m in own.shares if m.code.code_id == s.code.code_id), None)
                    if mine is None:
                        questions.append(
                            f'- {peer.owner} addresses the segment "{s.code.name}" in {_pct(s.share)} of its content; '
                            "we do not address it. Is it part of our target group?"
                        )
            for s in peer.shares:
                if s.code.category is Category.STYLE and s.share is not None and s.share >= Decimal("0.10"):
                    mine = next((m for m in own.shares if m.code.code_id == s.code.code_id), None)
                    if mine is None:
                        questions.append(
                            f'- {peer.owner} uses the tone "{s.code.name}" in {_pct(s.share)} of its content; '
                            "does our brand voice leave room for it?"
                        )
    out += questions or ["No question meets the threshold yet."]
    out.append("")
    return "\n".join(out)
