"""Markdown report of findings, grouped by dimension, with an index of the evidence they cite.

Findings are presented as follow-up material. Unreviewed findings are marked as such, and
questions are kept apart from statements.
"""

from __future__ import annotations

from collections.abc import Sequence

from know_your_rival.evidence import (
    DIMENSION_NAMES,
    EvidenceItem,
    EvidenceStore,
    FindingItem,
    FindingType,
    evidence_id,
)

_TYPE_TITLES: dict[FindingType, str] = {
    FindingType.STRENGTH_OWN: "Our strengths",
    FindingType.STRENGTH_PEER: "Their strengths",
    FindingType.GAP: "Gaps",
    FindingType.OPPORTUNITY: "Opportunities",
    FindingType.RISK: "Risks",
    FindingType.QUESTION: "Questions to check",
}


def _finding_line(finding: FindingItem) -> str:
    review = "reviewed" if finding.reviewed_by_user else "not yet reviewed"
    if finding.evidence_numbers:
        cited = ", ".join(evidence_id(number) for number in finding.evidence_numbers)
    else:
        cited = "no evidence cited (question)"
    return f"- **{finding.id}** {finding.statement} *(confidence: {finding.confidence}; evidence: {cited}; {review})*"


def _evidence_row(item: EvidenceItem) -> str:
    pii = "yes: handle with care" if item.pii_flag else "no"
    url = item.url or ""
    return (
        f"| {item.id} | {item.kind} | {item.subject} | {item.site} | {url} | "
        f"{item.captured_at.isoformat()} | {item.capture_method} | {item.confidence} | "
        f"{item.rights_status} | {pii} | `{item.content_sha256[:12]}` |"
    )


def render_findings(store: EvidenceStore) -> str:
    findings = store.list_findings()
    evidence = store.list_evidence()
    out: list[str] = ["# Know Your Rival: findings by dimension", ""]

    out += [
        "Findings are follow-up material, not verdicts. Each cites the evidence it rests on.",
        "Labels: `actual` (own records), `observed` (captured from a public page), `estimated` "
        "(third-party model), `inferred` (judgment drawn from evidence).",
        "",
    ]

    for dimension, name in DIMENSION_NAMES.items():
        group = [finding for finding in findings if finding.dimension == dimension]
        out += [f"## {dimension} {name}", ""]
        if not group:
            out += ["No findings yet.", ""]
            continue
        for finding_type, title in _TYPE_TITLES.items():
            items = [finding for finding in group if finding.type is finding_type]
            if not items:
                continue
            out += [f"### {title}", ""]
            out += [_finding_line(finding) for finding in items]
            out.append("")

    out += ["## Evidence index", ""]
    if not evidence:
        out += ["No evidence recorded.", ""]
    else:
        out += [
            "| ID | Kind | Subject | Site | URL | Captured at | Method | Confidence | Rights | Personal data | Hash |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        out += [_evidence_row(item) for item in evidence]
        out.append("")
    return "\n".join(out)


def unreviewed_count(findings: Sequence[FindingItem]) -> int:
    return sum(1 for finding in findings if not finding.reviewed_by_user)
