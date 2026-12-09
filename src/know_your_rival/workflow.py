"""Website and workflow audits (D5): run logs, step traces, and same-task comparison.

A run is one attempt at a task on one domain. Each step is one recorded action on a page.
Audits never perform irreversible actions. The trace records what was done, and a run that
reaches an irreversible step is refused, not silently completed.

Gate A (design section 10, M8): a run on any domain that is not the user's own needs
rights_check = checked_ok and a non-empty approval_ref. The core enforces this; it cannot
check that the approval itself is real, which is a human responsibility.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from statistics import median as _stat_median

from know_your_rival.model import Issue, SchemaError
from know_your_rival.voc import OWN

MIN_RUNS = 2
TASK_COLUMNS: tuple[str, ...] = ("task_id", "description")
RUN_COLUMNS: tuple[str, ...] = (
    "run_id",
    "owner",
    "domain",
    "task_id",
    "observed_on",
    "rights_check",
    "approval_ref",
    "stop_reason",
)
STEP_COLUMNS: tuple[str, ...] = (
    "run_id",
    "owner",
    "step_no",
    "page",
    "action",
    "clicks",
    "inputs_requested",
    "account_required",
    "friction",
    "evidence_id",
    "outcome",
)
_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_EVIDENCE = re.compile(r"^EV-\d{6}$")


class ForbiddenActionError(ValueError):
    """A step performed an irreversible action or handled personal data. The whole run is refused."""


class Action(StrEnum):
    NAVIGATE = "navigate"
    SEARCH = "search"
    FILTER = "filter"
    OPEN_PRODUCT = "open_product"
    SELECT_OPTION = "select_option"
    ADD_TO_CART = "add_to_cart"
    VIEW_CART = "view_cart"
    VIEW_CHECKOUT = "view_checkout"
    OBSERVE = "observe"
    STOP = "stop"


# Actions that would be irreversible or that involve personal data. A trace containing one is refused.
FORBIDDEN_ACTIONS = frozenset(
    {
        "purchase",
        "submit_payment",
        "submit_form",
        "create_account",
        "enter_personal_data",
        "send_message",
        "post_content",
        "download_file",
    }
)
ALLOWED_ACTIONS = frozenset(action.value for action in Action)
OUTCOMES = frozenset({"completed", "blocked", "stopped_before_irreversible", "error"})
ACCOUNT_VALUES = frozenset({"yes", "no", "unknown"})


@dataclass(frozen=True, slots=True)
class Task:
    task_id: str
    description: str


@dataclass(frozen=True, slots=True)
class Run:
    run_id: str
    owner: str
    domain: str
    task_id: str
    observed_on: date
    rights_check: str
    approval_ref: str
    stop_reason: str


@dataclass(frozen=True, slots=True)
class Step:
    run_id: str
    owner: str
    step_no: int
    page: str
    action: str
    clicks: int
    inputs_requested: int
    account_required: str
    friction: str
    evidence_id: str
    outcome: str
    source_line: int


def _text(row: dict[str, str | None], column: str) -> str:
    return (row.get(column) or "").strip()


def _check_header(fields: Sequence[str], required: Sequence[str], file_name: str) -> None:
    missing = [column for column in required if column not in fields]
    if missing:
        raise SchemaError(f"{file_name}: missing required columns {missing}")


def read_tasks(path: str | Path) -> tuple[dict[str, Task], tuple[Issue, ...]]:
    path = Path(path)
    issues: list[Issue] = []
    tasks: dict[str, Task] = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], TASK_COLUMNS, path.name)
        for row in reader:
            task_id = _text(row, "task_id")
            if not _ID.match(task_id) or not _text(row, "description") or task_id in tasks:
                issues.append(
                    Issue(
                        "error",
                        "invalid_task_row",
                        f"task {task_id!r} is invalid or duplicated; skipped",
                        path.name,
                        reader.line_num,
                    )
                )
                continue
            tasks[task_id] = Task(task_id, _text(row, "description"))
    return tasks, tuple(issues)


def read_runs(path: str | Path) -> tuple[dict[str, Run], tuple[Issue, ...]]:
    path = Path(path)
    issues: list[Issue] = []
    runs: dict[str, Run] = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], RUN_COLUMNS, path.name)
        for row in reader:
            line = reader.line_num
            run_id = _text(row, "run_id")
            owner = _text(row, "owner")
            rights = _text(row, "rights_check")
            approval = _text(row, "approval_ref")
            try:
                if not run_id or run_id in runs or not owner:
                    raise ValueError("run_id (unique) and owner are required")
                observed = date.fromisoformat(_text(row, "observed_on"))
                if rights not in ("checked_ok", "user_asserted", "unknown"):
                    raise ValueError("rights_check must be checked_ok, user_asserted, or unknown")
                if owner != OWN and (rights != "checked_ok" or not approval):
                    raise ValueError(
                        "a run on a domain that is not the user's own needs rights_check checked_ok "
                        "and an approval_ref (design gate A)"
                    )
            except ValueError as exc:
                issues.append(Issue("error", "run_refused", f"run {run_id or '?'} refused: {exc}", path.name, line))
                continue
            runs[run_id] = Run(
                run_id=run_id,
                owner=owner,
                domain=_text(row, "domain"),
                task_id=_text(row, "task_id"),
                observed_on=observed,
                rights_check=rights,
                approval_ref=approval,
                stop_reason=_text(row, "stop_reason"),
            )
    return runs, tuple(issues)


def read_steps(path: str | Path, runs: dict[str, Run], tasks: dict[str, Task]) -> tuple[list[Step], tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    issues: list[Issue] = []
    steps: list[Step] = []
    refused_runs: set[str] = set()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], STEP_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            run_id = _text(row, "run_id")
            action = _text(row, "action")
            owner = _text(row, "owner")
            try:
                run = runs.get(run_id)
                if run is None:
                    raise ValueError(f"run {run_id!r} is not in the run log (or was refused)")
                if owner != run.owner:
                    raise ValueError(f"owner {owner!r} does not match run {run_id!r}")
                if action in FORBIDDEN_ACTIONS:
                    raise ForbiddenActionError(
                        f"action {action!r} is irreversible or involves personal data; the run is refused"
                    )
                if action not in ALLOWED_ACTIONS:
                    raise ValueError(f"action {action!r} is not in the vocabulary")
                outcome = _text(row, "outcome")
                if outcome not in OUTCOMES:
                    raise ValueError(f"outcome must be one of {sorted(OUTCOMES)}")
                account = _text(row, "account_required")
                if account not in ACCOUNT_VALUES:
                    raise ValueError("account_required must be yes, no, or unknown")
                clicks = int(_text(row, "clicks") or "0")
                inputs = int(_text(row, "inputs_requested") or "0")
                if clicks < 0 or inputs < 0:
                    raise ValueError("clicks and inputs_requested cannot be negative")
                step_no = int(_text(row, "step_no"))
                evidence = _text(row, "evidence_id")
                if evidence and not _EVIDENCE.match(evidence):
                    raise ValueError("evidence_id must look like EV-000001")
                if run.task_id not in tasks:
                    raise ValueError(f"task {run.task_id!r} is not in the task list")
            except ForbiddenActionError as exc:
                issues.append(Issue("error", "invalid_step_row", f"step refused: {exc}", file_name, line))
                refused_runs.add(run_id)
                continue
            except ValueError as exc:
                issues.append(Issue("error", "invalid_step_row", f"step skipped: {exc}", file_name, line))
                continue
            steps.append(
                Step(
                    run_id=run_id,
                    owner=owner,
                    step_no=step_no,
                    page=_text(row, "page"),
                    action=action,
                    clicks=clicks,
                    inputs_requested=inputs,
                    account_required=account,
                    friction=_text(row, "friction"),
                    evidence_id=evidence,
                    outcome=outcome,
                    source_line=line,
                )
            )
    for run_id in sorted(refused_runs):
        issues.append(
            Issue("error", "run_refused", f"run {run_id} contains an irreversible action and is excluded", file_name)
        )
    steps = [s for s in steps if s.run_id not in refused_runs]
    return steps, tuple(issues)


@dataclass(frozen=True, slots=True)
class RunSummary:
    run: Run
    steps: int
    clicks: int
    inputs: int
    account_required: str
    outcome: str

    @property
    def informative(self) -> bool:
        return self.outcome in ("completed", "stopped_before_irreversible")


def summarize_runs(runs: dict[str, Run], steps: Sequence[Step], issues: list[Issue]) -> list[RunSummary]:
    grouped: dict[str, list[Step]] = defaultdict(list)
    for step in steps:
        grouped[step.run_id].append(step)
    summaries: list[RunSummary] = []
    for run_id, items in sorted(grouped.items()):
        items.sort(key=lambda s: s.step_no)
        numbers = [s.step_no for s in items]
        if numbers != list(range(1, len(numbers) + 1)):
            issues.append(
                Issue("error", "step_gap", f"run {run_id}: step numbers must run 1..n without gaps; run excluded", "")
            )
            continue
        accounts = {s.account_required for s in items}
        account = "yes" if "yes" in accounts else ("unknown" if "unknown" in accounts else "no")
        summaries.append(
            RunSummary(
                run=runs[run_id],
                steps=len(items),
                clicks=sum(s.clicks for s in items),
                inputs=sum(s.inputs_requested for s in items),
                account_required=account,
                outcome=items[-1].outcome,
            )
        )
    return summaries


@dataclass(frozen=True, slots=True)
class TaskComparison:
    task_id: str
    own_runs: int
    peer_runs: int
    comparable: bool
    reason: str
    own_steps: Decimal | None
    peer_steps: Decimal | None
    own_clicks: Decimal | None
    peer_clicks: Decimal | None
    own_inputs: Decimal | None
    peer_inputs: Decimal | None
    own_account: str | None
    peer_account: str | None
    peer_owner: str


def _distinct_days(summaries: Sequence[RunSummary]) -> int:
    return len({s.run.observed_on for s in summaries})


def _median(values: Sequence[int]) -> Decimal:
    return Decimal(str(_stat_median(values)))


def _not_comparable(task_id: str, own_runs: int, peer_runs: int, peer_owner: str, reason: str) -> TaskComparison:
    return TaskComparison(
        task_id=task_id,
        own_runs=own_runs,
        peer_runs=peer_runs,
        comparable=False,
        reason=reason,
        own_steps=None,
        peer_steps=None,
        own_clicks=None,
        peer_clicks=None,
        own_inputs=None,
        peer_inputs=None,
        own_account=None,
        peer_account=None,
        peer_owner=peer_owner,
    )


_ACCOUNT_RANK = ["no", "unknown", "yes"]


def compare_tasks(summaries: Sequence[RunSummary]) -> list[TaskComparison]:
    """Compare each peer's runs with our runs for the same task, using informative runs only."""
    own_by_task: dict[str, list[RunSummary]] = defaultdict(list)
    peers_by_task: dict[tuple[str, str], list[RunSummary]] = defaultdict(list)
    for s in summaries:
        if s.run.owner == OWN:
            own_by_task[s.run.task_id].append(s)
        else:
            peers_by_task[(s.run.task_id, s.run.owner)].append(s)

    comparisons: list[TaskComparison] = []
    for (task_id, peer_owner), peer_items in sorted(peers_by_task.items()):
        own_items = own_by_task.get(task_id, [])
        own_ok = [s for s in own_items if s.informative]
        peer_ok = [s for s in peer_items if s.informative]
        if len(own_ok) < MIN_RUNS or _distinct_days(own_ok) < MIN_RUNS:
            comparisons.append(
                _not_comparable(
                    task_id,
                    len(own_items),
                    len(peer_items),
                    peer_owner,
                    "needs at least two runs on different days on our side",
                )
            )
            continue
        if len(peer_ok) < MIN_RUNS or _distinct_days(peer_ok) < MIN_RUNS:
            comparisons.append(
                _not_comparable(
                    task_id,
                    len(own_items),
                    len(peer_items),
                    peer_owner,
                    "needs at least two runs on different days on the peer side",
                )
            )
            continue
        comparisons.append(
            TaskComparison(
                task_id=task_id,
                own_runs=len(own_items),
                peer_runs=len(peer_items),
                comparable=True,
                reason="",
                own_steps=_median([s.steps for s in own_ok]),
                peer_steps=_median([s.steps for s in peer_ok]),
                own_clicks=_median([s.clicks for s in own_ok]),
                peer_clicks=_median([s.clicks for s in peer_ok]),
                own_inputs=_median([s.inputs for s in own_ok]),
                peer_inputs=_median([s.inputs for s in peer_ok]),
                own_account=max((s.account_required for s in own_ok), key=_ACCOUNT_RANK.index),
                peer_account=max((s.account_required for s in peer_ok), key=_ACCOUNT_RANK.index),
                peer_owner=peer_owner,
            )
        )
    return comparisons
