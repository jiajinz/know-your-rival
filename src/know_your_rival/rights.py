"""Rights review from text: robots.txt rules and automated-access clauses in terms of use.

This module makes no network calls. The agent fetches robots.txt and the terms page with its own
tools and passes the text in. The module reads the text and reports what it finds.

It never grants permission. The most it can say is "no restriction found in this text", and that
is still not `checked_ok`: a person must review the terms (design open item O-004) before any
capture is enabled.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

# Phrases that, in a terms page, restrict automated collection. Matching is case-insensitive.
RESTRICTION_PATTERNS: tuple[str, ...] = (
    r"data[\s-]+mining",
    r"scrap(e|es|ing|ed)",
    r"\bcrawl(s|ing|ed|er|ers)?\b",
    r"\brobots?\b",
    r"\bbots?\b",
    r"automated (access|means|tools?|systems?|queries|requests)",
    r"(data[\s-]+)?extraction",
    r"similar data gathering",
    r"(reproduce|duplicate|copy|resell|sell)\b.{0,40}\b(site|content|data|any part)",
    r"buy-for-me",
)
_COMPILED = tuple(re.compile(pattern, re.IGNORECASE) for pattern in RESTRICTION_PATTERNS)


class Verdict(StrEnum):
    RESTRICTED = "restricted"
    NO_RESTRICTION_FOUND = "no_restriction_found"
    UNREADABLE = "unreadable"


@dataclass(frozen=True, slots=True)
class RobotsRule:
    agent: str
    allow: tuple[str, ...]
    disallow: tuple[str, ...]
    crawl_delay: float | None


@dataclass(frozen=True, slots=True)
class TermsFinding:
    sentence: str
    pattern: str


@dataclass(frozen=True, slots=True)
class RightsReview:
    domain: str
    reviewed_at: datetime
    robots_verdict: Verdict
    robots_blocked_paths: tuple[str, ...]
    robots_disallow: tuple[str, ...]
    terms_verdict: Verdict
    terms_findings: tuple[TermsFinding, ...]
    notes: list[str] = field(default_factory=list)

    @property
    def overall(self) -> Verdict:
        if Verdict.RESTRICTED in (self.robots_verdict, self.terms_verdict):
            return Verdict.RESTRICTED
        if Verdict.UNREADABLE in (self.robots_verdict, self.terms_verdict):
            return Verdict.UNREADABLE
        return Verdict.NO_RESTRICTION_FOUND


def parse_robots(text: str) -> list[RobotsRule]:
    """Parse robots.txt into rule groups. Lines that do not parse are ignored and counted in the caller."""
    groups: list[RobotsRule] = []
    agents: list[str] = []
    allow: list[str] = []
    disallow: list[str] = []
    delay: float | None = None
    last_was_agent = False

    def flush() -> None:
        nonlocal agents, allow, disallow, delay
        for agent in agents:
            groups.append(RobotsRule(agent, tuple(allow), tuple(disallow), delay))
        agents, allow, disallow, delay = [], [], [], None

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field_name, value = (part.strip() for part in line.split(":", 1))
        key = field_name.lower()
        if key == "user-agent":
            if not last_was_agent:
                flush()
            agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if key == "allow" and value:
            allow.append(value)
        elif key == "disallow" and value:
            disallow.append(value)
        elif key == "crawl-delay":
            try:
                delay = float(value)
            except ValueError:
                pass
    flush()
    return groups


def robots_disallow_all(text: str) -> tuple[str, ...]:
    """Every Disallow pattern that applies to the generic agent (*)."""
    if not text.strip():
        return ()
    return tuple(dict.fromkeys(p for g in parse_robots(text) if g.agent == "*" for p in g.disallow))


def robots_review(text: str, product_prefixes: tuple[str, ...]) -> tuple[Verdict, tuple[str, ...]]:
    """Return the verdict for the generic agent (*) and the disallowed paths that matter for the prefixes."""
    if not text.strip():
        return Verdict.UNREADABLE, ()
    groups = parse_robots(text)
    star = [g for g in groups if g.agent == "*"]
    if not star:
        return Verdict.NO_RESTRICTION_FOUND, ()
    blocked: list[str] = []
    for group in star:
        for pattern in group.disallow:
            core = pattern.replace("*", "").rstrip("$")
            if core and any(core in prefix or prefix.startswith(core) for prefix in product_prefixes):
                blocked.append(pattern)
    blocked_paths = tuple(dict.fromkeys(blocked))
    return (Verdict.RESTRICTED if blocked_paths else Verdict.NO_RESTRICTION_FOUND), blocked_paths


def terms_review(text: str) -> tuple[Verdict, tuple[TermsFinding, ...]]:
    """Find sentences in a terms page that restrict automated collection."""
    if not text.strip():
        return Verdict.UNREADABLE, ()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    findings: list[TermsFinding] = []
    for sentence in sentences:
        for pattern, compiled in zip(RESTRICTION_PATTERNS, _COMPILED, strict=True):
            if compiled.search(sentence):
                findings.append(TermsFinding(sentence=sentence[:300], pattern=pattern))
                break
    return (Verdict.RESTRICTED if findings else Verdict.NO_RESTRICTION_FOUND), tuple(findings)


def review(
    *,
    domain: str,
    robots_text: str,
    terms_text: str,
    product_prefixes: tuple[str, ...],
    reviewed_at: datetime,
) -> RightsReview:
    robots_verdict, blocked = robots_review(robots_text, product_prefixes)
    terms_verdict, findings = terms_review(terms_text)
    notes: list[str] = []
    if terms_verdict is Verdict.UNREADABLE:
        notes.append("terms text was empty or unreadable; the terms could not be checked")
    if robots_verdict is Verdict.UNREADABLE:
        notes.append("robots.txt was empty or unreadable; robots rules could not be checked")
    if robots_verdict is Verdict.NO_RESTRICTION_FOUND and terms_verdict is Verdict.NO_RESTRICTION_FOUND:
        notes.append("no restriction found in this text; a person must still review the terms (O-004)")
    return RightsReview(
        domain=domain,
        reviewed_at=reviewed_at,
        robots_verdict=robots_verdict,
        robots_blocked_paths=blocked,
        robots_disallow=robots_disallow_all(robots_text),
        terms_verdict=terms_verdict,
        terms_findings=findings,
        notes=notes,
    )
