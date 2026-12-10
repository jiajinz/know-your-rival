"""Command-line interface: `kyr compare`, `kyr evidence`, and `kyr finding`.

Exit codes:
  0  success; for `compare`, the report was written and has no data errors
  1  `compare`: report written, but the data has errors; `evidence validate`: problems found
  2  the run could not start or a rule was broken: bad arguments, missing file, wrong columns,
     or an evidence or finding rule (for example a finding without evidence)
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from know_your_rival import __version__
from know_your_rival.collect_commands import add_parser as add_collect_parser
from know_your_rival.collect_commands import run_collect
from know_your_rival.evidence import (
    CaptureMethod,
    EvidenceError,
    EvidenceKind,
    EvidenceStore,
    FindingType,
    RightsStatus,
    default_home,
)
from know_your_rival.evidence_report import render_findings
from know_your_rival.model import Confidence, SchemaError
from know_your_rival.pipeline import ComparisonConfig, run_comparison
from know_your_rival.rights_commands import add_parser as add_rights_parser
from know_your_rival.rights_commands import run_rights


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {text!r}") from exc


def _iso_datetime(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"expected an ISO datetime with offset, for example 2026-03-02T10:00:00+00:00, got {text!r}"
        ) from exc


def _currency(text: str) -> str:
    if len(text) != 3 or not text.isupper() or not text.isalpha():
        raise argparse.ArgumentTypeError(f"expected a three-letter ISO code such as USD, got {text!r}")
    return text


def _number(text: str, prefix: str) -> int:
    """Accept 'EV-000012', 'FND-000003', or a plain number."""
    cleaned = text.strip().upper()
    if cleaned.startswith(prefix + "-"):
        cleaned = cleaned[len(prefix) + 1 :]
    try:
        return int(cleaned)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected {prefix}-000001 or a number, got {text!r}") from exc


def _evidence_number(text: str) -> int:
    return _number(text, "EV")


def _finding_number(text: str) -> int:
    return _number(text, "FND")


def _dimensions(text: str) -> list[str]:
    return [part.strip().upper() for part in text.split(",") if part.strip()]


def _evidence_numbers(text: str) -> list[int]:
    return [_evidence_number(part) for part in text.split(",") if part.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kyr",
        description="Compare your store with competitors locally, and keep the evidence behind every finding.",
    )
    parser.add_argument("--version", action="version", version=f"know-your-rival {__version__}")
    parser.add_argument(
        "--home",
        type=Path,
        default=None,
        help="Evidence store folder. Defaults to $KYR_HOME or ~/.know-your-rival. Keep it outside the repository.",
    )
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
    compare_cmd.add_argument("--catalog", type=Path, help="Product attributes CSV (long format), for specifications.")
    compare_cmd.add_argument("--prices", type=Path, help="Price snapshots CSV, for pricing and position.")
    compare_cmd.add_argument("--promos", type=Path, help="Promotions CSV; requires --prices.")
    compare_cmd.add_argument("--reviews", type=Path, help="Reviews CSV (own and peers); reviewer names are not read.")
    compare_cmd.add_argument("--codebook", type=Path, help="Versioned theme codebook CSV; requires --reviews.")
    compare_cmd.add_argument("--codings", type=Path, help="Theme codings CSV; requires --reviews and --codebook.")
    compare_cmd.add_argument("--workflow-tasks", type=Path, help="Task list CSV (task_id, description).")
    compare_cmd.add_argument(
        "--run-log", type=Path, help="Workflow run log CSV; needs --workflow-steps and --workflow-tasks."
    )
    compare_cmd.add_argument(
        "--content", type=Path, help="Content items CSV (posts, videos, and so on); no author fields are read."
    )
    compare_cmd.add_argument(
        "--content-codebook", type=Path, help="Style, claim, and audience codebook CSV; requires --content."
    )
    compare_cmd.add_argument(
        "--content-codings", type=Path, help="Content codings CSV; requires --content and --content-codebook."
    )
    compare_cmd.add_argument(
        "--ads", type=Path, help="Ads imported by hand (see the ad import format in the user guide)."
    )
    compare_cmd.add_argument("--ads-codebook", type=Path, help="Codebook for ad claims; requires --ads.")
    compare_cmd.add_argument("--ads-codings", type=Path, help="Ad codings CSV; requires --ads and --ads-codebook.")
    compare_cmd.add_argument(
        "--policies", type=Path, help="Shipping and returns policy values CSV, each with evidence."
    )
    compare_cmd.add_argument("--stock", type=Path, help="Stock snapshots CSV (yes or no per product and time).")
    compare_cmd.add_argument(
        "--workflow-steps", type=Path, help="Workflow step trace CSV; needs --run-log and --workflow-tasks."
    )
    compare_cmd.add_argument("--out", required=True, type=Path, help="Path for the Markdown report.")

    add_collect_parser(sub)
    add_rights_parser(sub)
    dash = sub.add_parser("dashboard", help="Write a read-only HTML summary of the local store.")
    dash.add_argument("--out", required=True, type=Path)
    imp = sub.add_parser("import", help="Convert files saved by a connector into the import layouts.")
    imp_actions = imp.add_subparsers(dest="action", required=True)
    shopify_json = imp_actions.add_parser("shopify-json", help="Convert Shopify order JSON to the orders CSV layout.")
    shopify_json.add_argument("--json", required=True, type=Path)
    shopify_json.add_argument("--out", required=True, type=Path)
    evidence = sub.add_parser("evidence", help="Record and check captured evidence.")
    evidence_sub = evidence.add_subparsers(dest="action", required=True)

    add = evidence_sub.add_parser("add", help="Store a file or a text excerpt as evidence.")
    add.add_argument("--kind", required=True, choices=[kind.value for kind in EvidenceKind])
    add.add_argument("--subject", required=True, help="'own' or a peer identifier.")
    add.add_argument("--site", required=True, help="Platform or domain, for example example-store.com.")
    add.add_argument("--captured-at", required=True, type=_iso_datetime, help="ISO datetime with offset.")
    add.add_argument(
        "--capture-method",
        default=CaptureMethod.USER_ENTRY.value,
        choices=[method.value for method in CaptureMethod],
    )
    add.add_argument(
        "--rights-status",
        default=RightsStatus.UNKNOWN.value,
        choices=[status.value for status in RightsStatus],
        help="checked_ok only after terms and robots rules were reviewed.",
    )
    add.add_argument("--dimensions", required=True, help="Comma-separated, for example D2,D5.")
    add.add_argument(
        "--confidence",
        default=Confidence.OBSERVED.value,
        choices=[Confidence.ACTUAL.value, Confidence.OBSERVED.value, Confidence.ESTIMATED.value],
        help="How the evidence itself was obtained. Inferred labels belong to findings.",
    )
    source = add.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path, help="File to copy into the evidence store.")
    source.add_argument("--text", help="Text excerpt to store.")
    add.add_argument("--url", help="Public URL, when there is one.")
    add.add_argument("--pii", action="store_true", help="Mark that the item contains personal data.")
    add.add_argument("--notes", default="", help="Free text from the capturer.")

    evidence_sub.add_parser("list", help="List evidence items.")
    evidence_sub.add_parser("validate", help="Check that artifacts are present, unchanged, and read-only.")

    finding = sub.add_parser("finding", help="Record findings that cite evidence.")
    finding_sub = finding.add_subparsers(dest="action", required=True)

    f_add = finding_sub.add_parser("add", help="Add a finding. Non-questions must cite evidence.")
    f_add.add_argument("--dimension", required=True, help="D1 to D10.")
    f_add.add_argument("--type", required=True, choices=[kind.value for kind in FindingType])
    f_add.add_argument("--statement", required=True, help="One sentence.")
    f_add.add_argument("--evidence", default="", help="Comma-separated evidence IDs, for example EV-000001,EV-000002.")

    finding_sub.add_parser("list", help="List findings.")

    f_review = finding_sub.add_parser("review", help="Mark a finding as accepted by the user, or undo that.")
    f_review.add_argument("--id", required=True, type=_finding_number, help="Finding ID, for example FND-000001.")
    f_review.add_argument("--undo", action="store_true")

    f_report = finding_sub.add_parser("report", help="Write a Markdown report of findings by dimension.")
    f_report.add_argument("--out", required=True, type=Path)
    return parser


def _run_compare(args: argparse.Namespace) -> int:
    if args.end < args.start:
        print("error: --end must not be before --start", file=sys.stderr)
        return 2
    if (args.run_log is None) != (args.workflow_steps is None) or (
        args.run_log is not None and args.workflow_tasks is None
    ):
        print("error: workflow audits need --run-log, --workflow-steps, and --workflow-tasks together", file=sys.stderr)
        return 2
    if args.content_codebook is not None and args.content is None:
        print("error: --content-codebook requires --content", file=sys.stderr)
        return 2
    if args.ads_codebook is not None and args.ads is None:
        print("error: --ads-codebook requires --ads", file=sys.stderr)
        return 2
    if args.ads_codings is not None and (args.ads is None or args.ads_codebook is None):
        print("error: --ads-codings requires --ads and --ads-codebook", file=sys.stderr)
        return 2
    if args.content_codings is not None and (args.content is None or args.content_codebook is None):
        print("error: --content-codings requires --content and --content-codebook", file=sys.stderr)
        return 2
    if args.codebook is not None and args.reviews is None:
        print("error: --codebook requires --reviews", file=sys.stderr)
        return 2
    if args.codings is not None and (args.reviews is None or args.codebook is None):
        print("error: --codings requires --reviews and --codebook", file=sys.stderr)
        return 2
    if args.promos is not None and args.prices is None:
        print("error: --promos requires --prices", file=sys.stderr)
        return 2
    if not any(
        (
            args.shopify_orders,
            args.amazon_child_items,
            args.peer_observations,
            args.catalog,
            args.prices,
            args.reviews,
            args.run_log,
            args.content,
            args.ads,
            args.policies,
            args.stock,
        )
    ):
        print(
            "error: give at least one input file "
            "(--shopify-orders, --amazon-child-items, --peer-observations, or --catalog)",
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
        catalog=args.catalog,
        prices=args.prices,
        promos=args.promos,
        reviews=args.reviews,
        codebook=args.codebook,
        codings=args.codings,
        workflow_tasks=args.workflow_tasks,
        run_log=args.run_log,
        workflow_steps=args.workflow_steps,
        content=args.content,
        content_codebook=args.content_codebook,
        content_codings=args.content_codings,
        ads=args.ads,
        ads_codebook=args.ads_codebook,
        ads_codings=args.ads_codings,
        policies=args.policies,
        stock=args.stock,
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


def _run_evidence(args: argparse.Namespace, store: EvidenceStore) -> int:
    if args.action == "add":
        item = store.add_evidence(
            kind=EvidenceKind(args.kind),
            subject=args.subject,
            site=args.site,
            captured_at=args.captured_at,
            capture_method=CaptureMethod(args.capture_method),
            rights_status=RightsStatus(args.rights_status),
            dimensions=_dimensions(args.dimensions),
            confidence=Confidence(args.confidence),
            source_file=args.file,
            text=args.text,
            url=args.url,
            pii_flag=args.pii,
            notes=args.notes,
        )
        print(f"Stored {item.id} at {store.home / item.artifact_path} (sha256 {item.content_sha256[:12]})")
        return 0

    if args.action == "list":
        items = store.list_evidence()
        if not items:
            print("No evidence recorded.")
        for item in items:
            print(
                f"{item.id}  {item.kind}  {item.subject}  {item.site}  "
                f"{item.captured_at.isoformat()}  {item.confidence}  {','.join(item.dimensions)}"
            )
        return 0

    issues = store.validate_evidence()
    if not issues:
        print("All evidence artifacts are present, unchanged, and read-only.")
        return 0
    for issue in issues:
        print(f"[{issue.severity}] {issue.code}: {issue.message}")
    return 1 if any(issue.severity == "error" for issue in issues) else 0


def _run_finding(args: argparse.Namespace, store: EvidenceStore) -> int:
    if args.action == "add":
        item = store.add_finding(
            dimension=args.dimension.strip().upper(),
            type=FindingType(args.type),
            statement=args.statement,
            evidence_numbers=_evidence_numbers(args.evidence),
        )
        cited = ", ".join(f"EV-{n:06d}" for n in item.evidence_numbers) or "none (question)"
        print(f"Stored {item.id} in {item.dimension} with confidence {item.confidence}; evidence: {cited}")
        return 0

    if args.action == "list":
        findings = store.list_findings()
        if not findings:
            print("No findings recorded.")
        for item in findings:
            review = "reviewed" if item.reviewed_by_user else "not reviewed"
            print(f"{item.id}  {item.dimension}  {item.type}  {item.confidence}  {review}  {item.statement}")
        return 0

    if args.action == "review":
        item = store.set_reviewed(args.id, reviewed=not args.undo)
        state = "reviewed" if item.reviewed_by_user else "not reviewed"
        print(f"{item.id} is now {state}")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_findings(store), encoding="utf-8")
    print(f"Findings report written to {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "compare":
        return _run_compare(args)
    if args.command == "dashboard":
        from know_your_rival.dashboard import render_dashboard

        home_dir = args.home if args.home is not None else default_home()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render_dashboard(home_dir), encoding="utf-8")
        print(f"Dashboard written to {args.out} (read-only view of {home_dir})")
        return 0
    if args.command == "import":
        from know_your_rival.adapters.shopify_json import load_payload, write_orders_csv
        from know_your_rival.model import SchemaError as _SchemaError

        try:
            count = write_orders_csv(load_payload(args.json), args.out)
        except (_SchemaError, ValueError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"Wrote {count} row(s) to {args.out}")
        return 0
    if args.command == "rights":
        return run_rights(args, args.home if args.home is not None else default_home())
    if args.command == "collect":
        return run_collect(args, args.home if args.home is not None else default_home())

    home = args.home if args.home is not None else default_home()
    try:
        with EvidenceStore(home) as store:
            if args.command == "evidence":
                return _run_evidence(args, store)
            return _run_finding(args, store)
    except (EvidenceError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
