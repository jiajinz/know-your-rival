"""`kyr collect` commands: ask before fetching, record what happened, and clear blocks.

Exit codes for check: 0 allowed, 1 refused (the refusal is logged), 2 usage or configuration error.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from know_your_rival.collection import (
    CollectionError,
    Decision,
    Ledger,
    check_url,
    load_config,
    utc_now,
)
from know_your_rival.evidence import EvidenceError, EvidenceStore
from know_your_rival.model import SchemaError

CONFIRM_WINDOW = timedelta(minutes=10)
STATUSES = ("captured", "blocked")


def _iso(text: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected ISO datetime with offset, got {text!r}") from exc
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("datetime must include a timezone offset")
    return parsed


def add_parser(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    collect = sub.add_parser("collect", help="Gatekeeper for agent-assisted capture (see design M9).")
    actions = collect.add_subparsers(dest="action", required=True)

    start = actions.add_parser("start-run", help="Start a capture run.")
    start.add_argument("--run-id", required=True)

    check = actions.add_parser("check", help="Ask whether one page may be fetched now.")
    check.add_argument("--config", required=True, type=Path)
    check.add_argument("--run-id", required=True)
    check.add_argument("--url", required=True)
    check.add_argument("--now", type=_iso, default=None, help="ISO datetime; defaults to the current time.")

    record = actions.add_parser("record", help="Record the outcome of a page fetched after an allowed check.")
    record.add_argument("--run-id", required=True)
    record.add_argument("--url", required=True)
    record.add_argument("--status", required=True, choices=STATUSES)
    record.add_argument("--evidence", default="", help="Evidence ID for a captured page, for example EV-000001.")
    record.add_argument("--reason", default="", help="Why the page was blocked, for a blocked page.")

    clear = actions.add_parser("clear-block", help="Clear a block after the user has decided to continue.")
    clear.add_argument("--domain", required=True)
    clear.add_argument("--reason", required=True)

    actions.add_parser("status", help="Show runs, blocked domains, and capture counts.")


def _domain(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def run_collect(args: argparse.Namespace, home: Path) -> int:
    ledger = Ledger(home / "collection_ledger.jsonl")

    if args.action == "start-run":
        if args.run_id in ledger.runs():
            print(f"error: run {args.run_id!r} already exists", file=sys.stderr)
            return 2
        ledger.append({"kind": "run_started", "run_id": args.run_id, "at": utc_now().isoformat()})
        print(f"Run {args.run_id} started.")
        return 0

    if args.action == "check":
        try:
            config = load_config(args.config)
        except (CollectionError, SchemaError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        now = args.now or utc_now()
        domain_now = _domain(args.url)
        is_local = domain_now == "localhost" or domain_now.endswith(".localhost")
        record_path = home / "rights" / f"{domain_now}.json"
        overall: str | None = None
        disallow: tuple[str, ...] = ()
        if record_path.exists():
            stored = json.loads(record_path.read_text(encoding="utf-8"))
            overall = stored["overall"]
            disallow = tuple(stored.get("robots_disallow", []))
        decision = check_url(
            config,
            ledger,
            run_id=args.run_id,
            url=args.url,
            now=now,
            rights_overall=overall,
            robots_disallow=disallow,
        )
        if decision.allowed and not is_local and overall is None:
            decision = Decision(False, f"{domain_now}: no rights review on record; run kyr rights review first")
        event_kind = "check_allowed" if decision.allowed else "refused"
        ledger.append(
            {
                "kind": event_kind,
                "run_id": args.run_id,
                "domain": _domain(args.url),
                "url": args.url,
                "at": now.isoformat(),
                "reason": decision.reason,
            }
        )
        print(("ALLOWED: " if decision.allowed else "REFUSED: ") + decision.reason)
        return 0 if decision.allowed else 1

    if args.action == "record":
        domain = _domain(args.url)
        now = utc_now()
        events = ledger.events()
        recent_check = any(
            e["kind"] == "check_allowed"
            and e["url"] == args.url
            and e["run_id"] == args.run_id
            and now - datetime.fromisoformat(e["at"]) <= CONFIRM_WINDOW
            for e in events
        )
        if not recent_check:
            print("error: no recent allowed check for this URL; run `kyr collect check` first", file=sys.stderr)
            return 2
        if args.status == "captured":
            if not args.evidence:
                print("error: a captured page needs --evidence", file=sys.stderr)
                return 2
            try:
                number = int(args.evidence.upper().removeprefix("EV-"))
                with EvidenceStore(home) as store:
                    store.get_evidence(number)
            except (ValueError, EvidenceError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        elif not args.reason:
            print("error: a blocked page needs --reason", file=sys.stderr)
            return 2
        ledger.append(
            {
                "kind": "capture",
                "run_id": args.run_id,
                "domain": domain,
                "url": args.url,
                "status": args.status,
                "evidence": args.evidence.upper() if args.evidence else "",
                "reason": args.reason,
                "at": now.isoformat(),
            }
        )
        print(f"Recorded {args.status} page on {domain}.")
        return 0

    if args.action == "clear-block":
        ledger.append(
            {
                "kind": "block_cleared",
                "domain": args.domain.lower(),
                "reason": args.reason,
                "at": utc_now().isoformat(),
            }
        )
        print(f"Block on {args.domain.lower()} cleared by user decision: {args.reason}")
        return 0

    # status
    events = ledger.events()
    captures = [e for e in events if e["kind"] == "capture"]
    refused = [e for e in events if e["kind"] == "refused"]
    print(f"Runs: {len(ledger.runs())}")
    print(f"Captured pages: {sum(1 for e in captures if e['status'] == 'captured')}")
    print(f"Blocked pages: {sum(1 for e in captures if e['status'] == 'blocked')}")
    print(f"Refused checks: {len(refused)}")
    blocked = sorted(ledger.blocked_domains())
    print(f"Domains blocked and not cleared: {', '.join(blocked) if blocked else 'none'}")
    return 0
