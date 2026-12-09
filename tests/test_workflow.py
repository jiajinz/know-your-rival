from decimal import Decimal
from pathlib import Path

from know_your_rival.cli import main
from know_your_rival.workflow import (
    FORBIDDEN_ACTIONS,
    compare_tasks,
    read_runs,
    read_steps,
    read_tasks,
    summarize_runs,
)

FIX = Path(__file__).parent / "fixtures"
TASKS = FIX / "workflow_tasks_synthetic.csv"
RUNS = FIX / "run_log_synthetic.csv"
STEPS = FIX / "workflow_steps_synthetic.csv"
RUN_HEADER = "run_id,owner,domain,task_id,observed_on,rights_check,approval_ref,stop_reason"
STEP_HEADER = "run_id,owner,step_no,page,action,clicks,inputs_requested,account_required,friction,evidence_id,outcome"


def write(tmp_path, name, header, *rows):
    path = tmp_path / name
    path.write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")
    return path


def run_line(run_id="R1", owner="own", rights="user_asserted", approval="own site", day="2026-03-02"):
    return f"{run_id},{owner},example.test,find_and_add_to_cart,{day},{rights},{approval},stopped"


def step_line(
    run_id="R1",
    owner="own",
    step=1,
    action="navigate",
    clicks=1,
    inputs=0,
    account="no",
    outcome="completed",
    evidence="",
):
    return f"{run_id},{owner},{step},home,{action},{clicks},{inputs},{account},,{evidence},{outcome}"


# ----- gate A and run log -------------------------------------------------


def test_peer_run_needs_checked_rights_and_an_approval_reference(tmp_path):
    path = write(
        tmp_path,
        "runs.csv",
        RUN_HEADER,
        run_line("P1", "peer-a", rights="unknown", approval="x"),
        run_line("P2", "peer-a", rights="checked_ok", approval=""),
        run_line("P3", "peer-a", rights="checked_ok", approval="approved by maintainer"),
    )
    runs, issues = read_runs(path)
    assert set(runs) == {"P3"}
    assert [i.code for i in issues] == ["run_refused", "run_refused"]


def test_own_run_needs_no_approval_reference(tmp_path):
    runs, issues = read_runs(write(tmp_path, "runs.csv", RUN_HEADER, run_line("O1", "own", approval="")))
    assert "O1" in runs and issues == ()


def test_fixture_run_log_is_valid():
    runs, issues = read_runs(RUNS)
    assert issues == ()
    assert len(runs) == 4


# ----- steps --------------------------------------------------------------


def test_irreversible_action_refuses_the_whole_run(tmp_path):
    runs, _ = read_runs(write(tmp_path, "runs.csv", RUN_HEADER, run_line("R1")))
    tasks, _ = read_tasks(TASKS)
    path = write(
        tmp_path,
        "steps.csv",
        STEP_HEADER,
        step_line("R1", step=1),
        step_line("R1", step=2, action="submit_payment"),
    )
    steps, issues = read_steps(path, runs, tasks)
    assert steps == []
    assert any(i.code == "run_refused" for i in issues)
    assert "submit_payment" in FORBIDDEN_ACTIONS


def test_unknown_action_and_bad_values_are_skipped(tmp_path):
    runs, _ = read_runs(write(tmp_path, "runs.csv", RUN_HEADER, run_line("R1")))
    tasks, _ = read_tasks(TASKS)
    path = write(
        tmp_path,
        "steps.csv",
        STEP_HEADER,
        step_line("R1", step=1, action="teleport"),
        step_line("R1", step=2, account="maybe"),
        step_line("R1", step=3, clicks=-1),
        step_line("R1", step=4, evidence="E-1"),
        step_line("R1", step=5, outcome="done"),
    )
    steps, issues = read_steps(path, runs, tasks)
    assert steps == []
    assert len(issues) == 5


def test_step_from_another_owner_is_rejected(tmp_path):
    runs, _ = read_runs(write(tmp_path, "runs.csv", RUN_HEADER, run_line("R1")))
    tasks, _ = read_tasks(TASKS)
    steps, issues = read_steps(write(tmp_path, "steps.csv", STEP_HEADER, step_line("R1", owner="peer-a")), runs, tasks)
    assert steps == []
    assert "does not match" in issues[0].message


def test_gap_in_step_numbers_excludes_the_run(tmp_path):
    runs, _ = read_runs(write(tmp_path, "runs.csv", RUN_HEADER, run_line("R1")))
    tasks, _ = read_tasks(TASKS)
    steps, _ = read_steps(
        write(tmp_path, "steps.csv", STEP_HEADER, step_line("R1", step=1), step_line("R1", step=3)), runs, tasks
    )
    issues: list = []
    assert summarize_runs(runs, steps, issues) == []
    assert issues[0].code == "step_gap"


# ----- comparison and sample rule ----------------------------------------


def test_fixture_comparison_numbers():
    runs, _ = read_runs(RUNS)
    tasks, _ = read_tasks(TASKS)
    steps, issues = read_steps(STEPS, runs, tasks)
    assert issues == ()
    summaries = summarize_runs(runs, steps, [])
    (comparison,) = compare_tasks(summaries)
    assert comparison.comparable is True
    assert comparison.own_steps == Decimal(6)
    assert comparison.peer_steps == Decimal(5)
    assert comparison.own_clicks == Decimal(7)
    assert comparison.peer_clicks == Decimal(5)
    assert comparison.own_account == "yes"
    assert comparison.peer_account == "no"


def test_one_run_per_side_is_not_comparable(tmp_path):
    runs, _ = read_runs(
        write(
            tmp_path,
            "runs.csv",
            RUN_HEADER,
            run_line("O1", "own", day="2026-03-02"),
            run_line("P1", "peer-a", rights="checked_ok", approval="x", day="2026-03-03"),
        )
    )
    tasks, _ = read_tasks(TASKS)
    steps, _ = read_steps(
        write(tmp_path, "steps.csv", STEP_HEADER, step_line("O1", "own"), step_line("P1", "peer-a")), runs, tasks
    )
    (comparison,) = compare_tasks(summarize_runs(runs, steps, []))
    assert comparison.comparable is False
    assert "two runs on different days on our side" in comparison.reason


def test_two_runs_on_the_same_day_are_not_enough(tmp_path):
    runs, _ = read_runs(
        write(
            tmp_path,
            "runs.csv",
            RUN_HEADER,
            run_line("O1", "own", day="2026-03-02"),
            run_line("O2", "own", day="2026-03-02"),
            run_line("P1", "peer-a", rights="checked_ok", approval="x", day="2026-03-03"),
            run_line("P2", "peer-a", rights="checked_ok", approval="x", day="2026-03-04"),
        )
    )
    tasks, _ = read_tasks(TASKS)
    steps, _ = read_steps(
        write(
            tmp_path,
            "steps.csv",
            STEP_HEADER,
            step_line("O1", "own"),
            step_line("O2", "own"),
            step_line("P1", "peer-a"),
            step_line("P2", "peer-a"),
        ),
        runs,
        tasks,
    )
    (comparison,) = compare_tasks(summarize_runs(runs, steps, []))
    assert comparison.comparable is False


# ----- report and CLI ----------------------------------------------------


def test_cli_full_workflow_run(tmp_path):
    out = tmp_path / "report.md"
    code = main(
        [
            "compare",
            "--store-id",
            "our-store",
            "--peer-label",
            "Peer A",
            "--marketplace",
            "US",
            "--currency",
            "USD",
            "--start",
            "2026-03-01",
            "--end",
            "2026-03-31",
            "--workflow-tasks",
            str(TASKS),
            "--run-log",
            str(RUNS),
            "--workflow-steps",
            str(STEPS),
            "--out",
            str(out),
        ]
    )
    text = out.read_text(encoding="utf-8")
    assert code == 0, text
    assert "## D5 Website and workflow" in text
    assert "steps 6 vs 5 (+1)" in text
    assert "(evidence: EV-000002)" in text
    assert "we require an account where peer-a does not" in text


def test_cli_refused_run_gives_exit_one_and_still_writes_report(tmp_path):
    steps = write(tmp_path, "steps.csv", STEP_HEADER, step_line("RUN-OWN-1", "own", step=1, action="submit_form"))
    out = tmp_path / "report.md"
    code = main(
        [
            "compare",
            "--store-id",
            "our-store",
            "--peer-label",
            "Peer A",
            "--marketplace",
            "US",
            "--currency",
            "USD",
            "--start",
            "2026-03-01",
            "--end",
            "2026-03-31",
            "--workflow-tasks",
            str(TASKS),
            "--run-log",
            str(RUNS),
            "--workflow-steps",
            str(steps),
            "--out",
            str(out),
        ]
    )
    assert code == 1
    assert "run_refused" in out.read_text(encoding="utf-8")


def test_cli_requires_all_three_workflow_inputs(tmp_path, capsys):
    code = main(
        [
            "compare",
            "--store-id",
            "s",
            "--peer-label",
            "p",
            "--marketplace",
            "US",
            "--currency",
            "USD",
            "--start",
            "2026-03-01",
            "--end",
            "2026-03-31",
            "--run-log",
            str(RUNS),
            "--out",
            str(tmp_path / "r.md"),
        ]
    )
    assert code == 2
    assert "need --run-log, --workflow-steps, and --workflow-tasks together" in capsys.readouterr().err
