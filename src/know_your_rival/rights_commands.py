"""`kyr rights review`: read robots.txt and terms text that the agent fetched, and record the review.

The command makes no network calls. Pass the text in files. Exit codes: 0 no restriction found in
the text, 1 restriction found or text unreadable, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from know_your_rival.rights import Verdict, review


def add_parser(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    rights = sub.add_parser("rights", help="Read robots.txt and terms text for a domain (no network).")
    actions = rights.add_subparsers(dest="action", required=True)
    rev = actions.add_parser("review", help="Review robots.txt and terms text that were fetched elsewhere.")
    rev.add_argument("--domain", required=True)
    rev.add_argument("--robots", required=True, type=Path, help="File holding the robots.txt text.")
    rev.add_argument("--terms", required=True, type=Path, help="File holding the terms text.")
    rev.add_argument(
        "--product-prefix",
        action="append",
        default=[],
        help="A product path prefix to test, for example /products/. Repeatable.",
    )


def run_rights(args: argparse.Namespace, home: Path) -> int:
    if not args.product_prefix:
        print("error: give at least one --product-prefix", file=sys.stderr)
        return 2
    try:
        robots_text = args.robots.read_text(encoding="utf-8")
        terms_text = args.terms.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    now = datetime.now(tz=timezone.utc)
    result = review(
        domain=args.domain.lower(),
        robots_text=robots_text,
        terms_text=terms_text,
        product_prefixes=tuple(args.product_prefix),
        reviewed_at=now,
    )
    record = {
        "domain": result.domain,
        "reviewed_at": now.isoformat(),
        "overall": str(result.overall),
        "robots_verdict": str(result.robots_verdict),
        "robots_blocked_paths": list(result.robots_blocked_paths),
        "robots_disallow": list(result.robots_disallow),
        "terms_verdict": str(result.terms_verdict),
        "terms_findings": [{"pattern": f.pattern, "sentence": f.sentence} for f in result.terms_findings],
        "notes": result.notes,
        "rights_check_setting": "not set: a person must decide (design O-004)",
    }
    out_dir = home / "rights"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{result.domain}.json"
    out_path.write_text(json.dumps(record, indent=2), encoding="utf-8")

    print(f"Overall: {result.overall}")
    print(f"robots.txt: {result.robots_verdict}; blocked prefixes: {', '.join(result.robots_blocked_paths) or 'none'}")
    print(f"terms: {result.terms_verdict}; restricting sentences: {len(result.terms_findings)}")
    for note in result.notes:
        print(f"note: {note}")
    print(f"Record written to {out_path}")
    return 0 if result.overall is Verdict.NO_RESTRICTION_FOUND else 1
