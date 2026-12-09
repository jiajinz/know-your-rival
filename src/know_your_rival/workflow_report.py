"""Markdown section for website and workflow audits (D5).

Shows each run, the same-task comparison where both sides qualify, friction notes with their
evidence IDs, and questions. Differences are prompts to check, never verdicts.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

from know_your_rival.workflow import MIN_RUNS, RunSummary, Step, Task, TaskComparison


def _num(value: Decimal | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.1f}" if value != value.to_integral_value() else f"{int(value)}"


def _diff(own: Decimal | None, peer: Decimal | None) -> str:
    if own is None or peer is None:
        return ""
    delta = own - peer
    sign = "+" if delta > 0 else ""
    return f" ({sign}{_num(delta)})"


def render_workflows(
    *,
    own_label: str,
    tasks: Mapping[str, Task],
    summaries: Sequence[RunSummary],
    comparisons: Sequence[TaskComparison],
    steps: Sequence[Step],
) -> str:
    out: list[str] = ["## D5 Website and workflow", ""]
    out += [
        f"Audits record what was done and never perform irreversible actions. A comparison needs at least "
        f"{MIN_RUNS} informative runs on different days on each side.",
        "Peer runs appear only with a rights check and an approval reference in the run log.",
        "",
    ]

    out += ["### Runs", ""]
    if not summaries:
        out += ["No runs recorded.", ""]
    else:
        out += [
            "| Side | Run | Task | Date | Domain | Steps | Clicks | Inputs requested | Account required | Outcome |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for s in summaries:
            side = own_label if s.run.owner == "own" else s.run.owner
            out.append(
                f"| {side} | {s.run.run_id} | {s.run.task_id} | {s.run.observed_on} | {s.run.domain} | "
                f"{s.steps} | {s.clicks} | {s.inputs} | {s.account_required} | {s.outcome} |"
            )
        out.append("")

    out += ["### Same-task comparison", ""]
    if not comparisons:
        out += ["No peer runs to compare.", ""]
    for c in comparisons:
        description = tasks[c.task_id].description if c.task_id in tasks else c.task_id
        head = f"{description} ({c.task_id}; peer {c.peer_owner})"
        if not c.comparable:
            out.append(f"- {head}: not compared. {c.reason}.")
            continue
        out.append(
            f"- {head}: steps {_num(c.own_steps)} vs {_num(c.peer_steps)}{_diff(c.own_steps, c.peer_steps)}; "
            f"clicks {_num(c.own_clicks)} vs {_num(c.peer_clicks)}{_diff(c.own_clicks, c.peer_clicks)}; "
            f"inputs requested {_num(c.own_inputs)} vs {_num(c.peer_inputs)}; "
            f"account required {c.own_account} vs {c.peer_account}."
        )
    out.append("")

    out += ["### Friction notes", ""]
    frictions = [s for s in steps if s.friction]
    if frictions:
        out += [
            f"- {own_label if s.owner == 'own' else s.owner} / {s.run_id} step {s.step_no} ({s.page}): "
            f"{s.friction}" + (f" *(evidence: {s.evidence_id})*" if s.evidence_id else " *(no evidence recorded)*")
            for s in frictions
        ]
    else:
        out.append("No friction recorded.")
    out.append("")

    out += ["### Questions to check", ""]
    questions: list[str] = []
    for c in comparisons:
        if not c.comparable:
            continue
        description = tasks[c.task_id].description if c.task_id in tasks else c.task_id
        if c.own_steps is not None and c.peer_steps is not None and c.own_steps > c.peer_steps:
            questions.append(
                f"- {description}: our flow takes more steps than {c.peer_owner}. "
                "Which steps add value for the customer?"
            )
        if c.own_account == "yes" and c.peer_account == "no":
            questions.append(
                f"- {description}: we require an account where {c.peer_owner} does not. "
                "Is the account needed at this step?"
            )
        if c.own_inputs is not None and c.peer_inputs is not None and c.own_inputs > c.peer_inputs:
            questions.append(
                f"- {description}: we ask for more information than {c.peer_owner}. "
                "Which fields are required for the task?"
            )
    out += questions or ["No comparable differences to question yet."]
    out.append("")
    return "\n".join(out)
