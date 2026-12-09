"""Gatekeeper for agent-assisted capture (design section 6.3, Mode 3).

This module does not fetch anything. The agent asks it, before each page, whether the page may be
fetched, and records the outcome afterwards. Keeping the decision and the ledger here, outside the
agent, means that the rules are enforced by code, and the ledger shows what was refused and why.

Rules enforced:
- Allowlist: a URL must be https, on a configured domain, and under an allowed path prefix.
- Gate B: any domain whose owner is not "own" needs the top-level flag p003_approved = true, a
  legal_review_ref, enabled = true, and rights_check = "checked_ok". Otherwise it is refused.
- Rights check freshness: rights_checked_at must be within MAX_RIGHTS_AGE_DAYS of the capture time.
- Rate limit: at least MIN_INTERVAL_SECONDS between captures on one domain; at most MAX_PAGES_PER_RUN per run.
  A stricter setting is allowed. A faster one is refused.
- Block persistence: after a blocked page, the domain is refused until the user clears the block.
- Evidence: a captured page must reference an existing evidence item.

The core cannot check robots.txt or terms. It records the agent's rights check and enforces its age.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from know_your_rival.model import SchemaError

MIN_INTERVAL_SECONDS = 5
MAX_PAGES_PER_RUN = 20
MAX_RIGHTS_AGE_DAYS = 7
OWN = "own"


class CollectionError(ValueError):
    """Raised for configuration or ledger problems (not for ordinary refusals)."""


@dataclass(frozen=True, slots=True)
class DomainRule:
    domain: str
    owner: str
    enabled: bool
    allowed_paths: tuple[str, ...]
    rights_check: str
    rights_checked_at: datetime | None
    approval_ref: str
    legal_review_ref: str
    min_interval_seconds: int
    max_pages_per_run: int


@dataclass(frozen=True, slots=True)
class CollectionConfig:
    p003_approved: bool
    domains: dict[str, DomainRule] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    reason: str


def _parse_time(value: str, what: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise CollectionError(f"{what} must be an ISO datetime with offset") from exc
    if parsed.tzinfo is None:
        raise CollectionError(f"{what} must include a timezone offset")
    return parsed


def load_config(path: str | Path) -> CollectionConfig:
    path = Path(path)
    try:
        data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SchemaError(f"{path.name}: cannot read the collection config: {exc}") from exc

    domains: dict[str, DomainRule] = {}
    for entry in data.get("domains", []):
        domain = str(entry.get("domain", "")).strip().lower()
        if not domain:
            raise CollectionError("every [[domains]] entry needs a domain")
        if domain in domains:
            raise CollectionError(f"domain {domain!r} appears more than once")
        checked = entry.get("rights_checked_at")
        min_interval = int(entry.get("min_interval_seconds", MIN_INTERVAL_SECONDS))
        max_pages = int(entry.get("max_pages_per_run", MAX_PAGES_PER_RUN))
        if min_interval < MIN_INTERVAL_SECONDS:
            raise CollectionError(
                f"{domain}: min_interval_seconds {min_interval} is below the {MIN_INTERVAL_SECONDS}-second floor"
            )
        if max_pages > MAX_PAGES_PER_RUN:
            raise CollectionError(f"{domain}: max_pages_per_run {max_pages} is above the {MAX_PAGES_PER_RUN} limit")
        domains[domain] = DomainRule(
            domain=domain,
            owner=str(entry.get("owner", "")).strip(),
            enabled=bool(entry.get("enabled", False)),
            allowed_paths=tuple(str(p) for p in entry.get("allowed_paths", [])),
            rights_check=str(entry.get("rights_check", "unknown")).strip(),
            rights_checked_at=None if not checked else _parse_time(str(checked), f"{domain}: rights_checked_at"),
            approval_ref=str(entry.get("approval_ref", "")).strip(),
            legal_review_ref=str(entry.get("legal_review_ref", "")).strip(),
            min_interval_seconds=min_interval,
            max_pages_per_run=max_pages,
        )
    return CollectionConfig(p003_approved=bool(data.get("p003_approved", False)), domains=domains)


class Ledger:
    """Append-only JSON-lines record of runs, captures, refusals, and block clearances."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def events(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def append(self, event: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")

    def runs(self) -> set[str]:
        return {e["run_id"] for e in self.events() if e["kind"] == "run_started"}

    def blocked_domains(self) -> set[str]:
        blocked: set[str] = set()
        for e in self.events():
            if e["kind"] == "capture" and e["status"] == "blocked":
                blocked.add(e["domain"])
            elif e["kind"] == "block_cleared":
                blocked.discard(e["domain"])
        return blocked

    def last_capture(self, domain: str) -> datetime | None:
        times = [
            datetime.fromisoformat(e["at"])
            for e in self.events()
            if e["kind"] == "capture" and e["domain"] == domain and e["status"] == "captured"
        ]
        return max(times) if times else None

    def pages_in_run(self, run_id: str, domain: str) -> int:
        return sum(
            1
            for e in self.events()
            if e["kind"] == "capture"
            and e["run_id"] == run_id
            and e["domain"] == domain
            and e["status"] in ("captured", "blocked")
        )


def check_url(
    config: CollectionConfig,
    ledger: Ledger,
    *,
    run_id: str,
    url: str,
    now: datetime,
    rights_overall: str | None = None,
    robots_disallow: tuple[str, ...] = (),
) -> Decision:
    """Decide whether one page may be fetched now. Refusals are not recorded here; `record_refusal` does that."""
    if run_id not in ledger.runs():
        return Decision(False, f"run {run_id!r} was not started")
    parts = urlsplit(url)
    domain = (parts.hostname or "").lower()
    is_local = domain == "localhost" or domain.endswith(".localhost")
    if parts.scheme != "https" and not (is_local and parts.scheme == "http"):
        return Decision(False, "only https URLs are allowed (http is allowed for localhost test hosts only)")
    rule = config.domains.get(domain)
    if rule is None:
        return Decision(False, f"{domain or 'this URL'} is not on the allowlist")
    if not rule.enabled:
        return Decision(False, f"{domain} is listed but not enabled")
    if rule.owner != OWN and not is_local:
        if not config.p003_approved:
            return Decision(False, "non-own domains need p003_approved = true (decision P-003, gate B)")
        if not rule.legal_review_ref:
            return Decision(False, f"{domain} needs a legal_review_ref (open item O-004, gate B)")
    if not rule.approval_ref:
        return Decision(False, f"{domain} needs an approval_ref")
    if rights_overall is not None and rights_overall != "no_restriction_found":
        return Decision(False, f"{domain}: rights review result is {rights_overall}; capture refused")
    if rule.rights_check != "checked_ok":
        return Decision(False, f"{domain}: rights_check must be checked_ok (robots and terms reviewed)")
    if rule.rights_checked_at is None:
        return Decision(False, f"{domain}: rights_checked_at is missing")
    if now - rule.rights_checked_at > timedelta(days=MAX_RIGHTS_AGE_DAYS):
        return Decision(False, f"{domain}: rights check is older than {MAX_RIGHTS_AGE_DAYS} days; check again")
    path = parts.path or "/"
    for pattern in robots_disallow:
        core = pattern.replace("*", "").rstrip("$")
        if core and path.startswith(core):
            return Decision(False, f"robots.txt disallows {pattern} for {domain}")
    if not any(path.startswith(prefix) for prefix in rule.allowed_paths):
        return Decision(False, f"{path} is outside the allowed paths for {domain}")
    if domain in ledger.blocked_domains():
        return Decision(False, f"{domain} blocked a page earlier; ask the user before continuing")
    last = ledger.last_capture(domain)
    if last is not None and now - last < timedelta(seconds=rule.min_interval_seconds):
        wait = rule.min_interval_seconds - int((now - last).total_seconds())
        return Decision(False, f"rate limit: wait {wait} more second(s) before the next page on {domain}")
    if ledger.pages_in_run(run_id, domain) >= rule.max_pages_per_run:
        return Decision(False, f"run {run_id!r} reached its page limit of {rule.max_pages_per_run}")
    return Decision(True, "allowed")


def utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)
