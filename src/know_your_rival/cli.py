"""Command-line interface: `kyr compare`.

Exit codes:
  0  report written, no errors found
  1  report written, but the data has errors (see the report's Data quality section)
  2  the run could not start: bad arguments, missing file, or a file with the wrong columns
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from know_your_rival import __version__
from know_your_rival.model import SchemaError
from know_your_rival.pipeline import ComparisonConfig, run_comparison


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {text!r}") from exc


def _currency(text: str) -> str:
    if len(text) != 3 or not text.isupper() or not text.isalpha():
        raise argparse.ArgumentTypeError(f"expected a three-letter ISO code such as USD, got {text!r}")
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kyr",
        description="Compare your store with a competitor, locally, from exported files.",
    )
    parser.add_argument("--version", action="version", version=f"know-your-rival {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    compare_cmd = sub.add_parser("compare", help="Build a Markdown comparison report from exported files.")
    compare_cmd.add_argument("--store-id", required=True, help="Your store name, used in the report.")
    compare_cmd.add_argument("--peer-label", required=True, help="Competitor name, used in the report.")
    compare_cmd.add_argument("--marketplace", required=True, help="Marketplace code, for example US.")
    compare_cmd.add_argument("--currency", required=True, type=_currency, help="ISO currency code, for example USD.")
    compare_cmd.add_argument("--start", required=True, type=_iso_date, help="Period start, YYYY-MM-DD.")
    compare_cmd.add_argument("--end", required=True, type=_iso_date, help="Period end, YYYY-MM-DD.")
    compare_cmd.add_argument("--shopify-orders", type=Path, help="Shopify orders CSV export.")
    compare_cmd.add_argument("--amazon-child-items", type=Path, help="Amazon child-item sales and traffic CSV.")
    compare_cmd.add_argument("--peer-observations", type=Path, help="Canonical peer observations CSV.")
    compare_cmd.add_argument("--matches", type=Path, help="Product match CSV (candidate or confirmed).")
    compare_cmd.add_argument("--out", required=True, type=Path, help="Path for the Markdown report.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.end < args.start:
        print("error: --end must not be before --start", file=sys.stderr)
        return 2
    if not any((args.shopify_orders, args.amazon_child_items, args.peer_observations)):
        print(
            "error: give at least one input file (--shopify-orders, --amazon-child-items, or --peer-observations)",
            file=sys.stderr,
        )
        return 2

    config = ComparisonConfig(
        store_id=args.store_id,
        peer_label=args.peer_label,
        marketplace=args.marketplace,
        currency=args.currency,
        period_start=args.start,
        period_end=args.end,
        shopify_orders=args.shopify_orders,
        amazon_child_items=args.amazon_child_items,
        peer_observations=args.peer_observations,
        matches=args.matches,
    )
    try:
        result = run_comparison(config)
    except SchemaError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc.filename}", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(result.report, encoding="utf-8")

    errors = sum(1 for issue in result.issues if issue.severity == "error")
    warnings = sum(1 for issue in result.issues if issue.severity == "warning")
    print(f"Report written to {args.out}")
    print(f"Data quality: {errors} error(s), {warnings} warning(s)")
    return 0 if result.ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
