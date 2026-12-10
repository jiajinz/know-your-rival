"""End-to-end run of the gated capture flow against the local mock storefronts.

The test starts two HTTP servers on 127.0.0.1 with ephemeral ports, serving the synthetic mock sites.
The fetches are made by the test itself, standing in for the agent's browser tool. Only localhost is used.
"""

from __future__ import annotations

import functools
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from know_your_rival.cli import main
from know_your_rival.collection import Ledger

MOCKS = Path(__file__).parent / "fixtures" / "mock_sites"


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - signature from base class
        return


def _serve(directory: Path) -> ThreadingHTTPServer:
    handler = functools.partial(_Quiet, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def sites():
    store = _serve(MOCKS / "store-a")
    rival = _serve(MOCKS / "rival-b")
    try:
        yield {
            "store": f"http://store-a.localhost:{store.server_address[1]}",
            "rival": f"http://rival-b.localhost:{rival.server_address[1]}",
        }
    finally:
        store.shutdown()
        rival.shutdown()
        store.server_close()
        rival.server_close()


def _fetch(url: str) -> str:
    # The gate reads the URL text, so the .localhost names stay in the URLs. Fetches go to 127.0.0.1,
    # because not every resolver on this machine resolves *.localhost names for Python.
    target = url.replace("store-a.localhost", "127.0.0.1").replace("rival-b.localhost", "127.0.0.1")
    with urllib.request.urlopen(target, timeout=5) as response:  # noqa: S310 - localhost only
        return response.read().decode("utf-8")


def _config(tmp_path: Path) -> Path:
    checked = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    path = tmp_path / "collection.toml"
    path.write_text(
        "p003_approved = true\n\n"
        "[[domains]]\n"
        'domain = "store-a.localhost"\nowner = "own"\nenabled = true\n'
        'allowed_paths = ["/", "/products/", "/cart.html", "/checkout.html", "/challenge.html"]\n'
        'rights_check = "checked_ok"\n'
        f'rights_checked_at = "{checked}"\n'
        'approval_ref = "local mock store-a (synthetic)"\n'
        "min_interval_seconds = 5\nmax_pages_per_run = 10\n\n"
        "[[domains]]\n"
        'domain = "rival-b.localhost"\nowner = "peer-a"\nenabled = true\n'
        'allowed_paths = ["/", "/products/"]\n'
        'rights_check = "checked_ok"\n'
        f'rights_checked_at = "{checked}"\n'
        'approval_ref = "local mock rival-b (synthetic)"\n'
        "min_interval_seconds = 5\nmax_pages_per_run = 10\n",
        encoding="utf-8",
    )
    return path


def _at(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def test_full_gated_flow_on_local_mocks(tmp_path, sites, capsys):
    home = tmp_path / "home"
    config = str(_config(tmp_path))
    store_root = MOCKS / "store-a"
    rival_root = MOCKS / "rival-b"

    # 1. Rights review from the text the agent fetched (here: the mock files, read as the agent would).
    assert (
        main(
            [
                "--home",
                str(home),
                "rights",
                "review",
                "--domain",
                "store-a.localhost",
                "--robots",
                str(store_root / "robots.txt"),
                "--terms",
                str(store_root / "terms.html"),
                "--product-prefix",
                "/products/",
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "--home",
                str(home),
                "rights",
                "review",
                "--domain",
                "rival-b.localhost",
                "--robots",
                str(rival_root / "robots.txt"),
                "--terms",
                str(rival_root / "terms.html"),
                "--product-prefix",
                "/products/",
            ]
        )
        == 1
    )

    # 2. Start a run.
    assert main(["--home", str(home), "collect", "start-run", "--run-id", "E2E-1"]) == 0

    # 3. Refused: the rival's terms are restricted.
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "check",
                "--config",
                config,
                "--run-id",
                "E2E-1",
                "--url",
                f"{sites['rival']}/products/stainless-bottle.html",
                "--now",
                _at(0),
            ]
        )
        == 1
    )

    # 4. Refused: robots.txt disallows checkout on the store.
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "check",
                "--config",
                config,
                "--run-id",
                "E2E-1",
                "--url",
                f"{sites['store']}/checkout.html",
                "--now",
                _at(1),
            ]
        )
        == 1
    )

    # 5. Allowed, fetched, stored as evidence, recorded as captured.
    product = f"{sites['store']}/products/blue-bottle.html"
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "check",
                "--config",
                config,
                "--run-id",
                "E2E-1",
                "--url",
                product,
                "--now",
                _at(2),
            ]
        )
        == 0
    )
    page = tmp_path / "blue-bottle.html"
    page.write_text(_fetch(product), encoding="utf-8")
    assert (
        main(
            [
                "--home",
                str(home),
                "evidence",
                "add",
                "--kind",
                "page_snapshot",
                "--subject",
                "own",
                "--site",
                "store-a.localhost",
                "--captured-at",
                _at(0),
                "--capture-method",
                "agent_capture",
                "--rights-status",
                "checked_ok",
                "--dimensions",
                "D5",
                "--confidence",
                "observed",
                "--file",
                str(page),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "record",
                "--run-id",
                "E2E-1",
                "--url",
                product,
                "--status",
                "captured",
                "--evidence",
                "EV-000001",
            ]
        )
        == 0
    )

    # 6. Allowed, fetched, shows a CAPTCHA: recorded as blocked.
    challenge = f"{sites['store']}/challenge.html"
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "check",
                "--config",
                config,
                "--run-id",
                "E2E-1",
                "--url",
                challenge,
                "--now",
                _at(20),
            ]
        )
        == 0
    )
    assert "Verify you are human" in _fetch(challenge)
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "record",
                "--run-id",
                "E2E-1",
                "--url",
                challenge,
                "--status",
                "blocked",
                "--reason",
                "CAPTCHA shown",
            ]
        )
        == 0
    )

    # 7. The domain stays closed until the user decides.
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "check",
                "--config",
                config,
                "--run-id",
                "E2E-1",
                "--url",
                f"{sites['store']}/products/red-cup.html",
                "--now",
                _at(40),
            ]
        )
        == 1
    )

    # 8. The user clears the block; capture resumes.
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "clear-block",
                "--domain",
                "store-a.localhost",
                "--reason",
                "user reviewed the CAPTCHA page and chose to continue",
            ]
        )
        == 0
    )
    cup = f"{sites['store']}/products/red-cup.html"
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "check",
                "--config",
                config,
                "--run-id",
                "E2E-1",
                "--url",
                cup,
                "--now",
                _at(60),
            ]
        )
        == 0
    )
    cup_page = tmp_path / "red-cup.html"
    cup_page.write_text(_fetch(cup), encoding="utf-8")
    assert (
        main(
            [
                "--home",
                str(home),
                "evidence",
                "add",
                "--kind",
                "page_snapshot",
                "--subject",
                "own",
                "--site",
                "store-a.localhost",
                "--captured-at",
                _at(0),
                "--capture-method",
                "agent_capture",
                "--rights-status",
                "checked_ok",
                "--dimensions",
                "D5",
                "--confidence",
                "observed",
                "--file",
                str(cup_page),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "record",
                "--run-id",
                "E2E-1",
                "--url",
                cup,
                "--status",
                "captured",
                "--evidence",
                "EV-000002",
            ]
        )
        == 0
    )

    # 9. Ledger and status.
    events = Ledger(home / "collection_ledger.jsonl").events()
    captured = [e for e in events if e["kind"] == "capture" and e["status"] == "captured"]
    blocked = [e for e in events if e["kind"] == "capture" and e["status"] == "blocked"]
    refused = [e for e in events if e["kind"] == "refused"]
    assert len(captured) == 2 and len(blocked) == 1 and len(refused) == 3
    assert Ledger(home / "collection_ledger.jsonl").blocked_domains() == set()
    capsys.readouterr()
    assert main(["--home", str(home), "collect", "status"]) == 0
    assert "Captured pages: 2" in capsys.readouterr().out


def test_workflow_section_from_the_same_run(tmp_path, capsys):
    tasks = tmp_path / "tasks.csv"
    tasks.write_text("task_id,description\nfind_and_add_to_cart,Find a product and reach checkout\n", encoding="utf-8")
    runs = tmp_path / "runs.csv"
    runs.write_text(
        "run_id,owner,domain,task_id,observed_on,rights_check,approval_ref,stop_reason\n"
        "E2E-WF-1,own,store-a.localhost,find_and_add_to_cart,2026-12-10,checked_ok,local mock,stopped at checkout\n",
        encoding="utf-8",
    )
    steps = tmp_path / "steps.csv"
    steps.write_text(
        "run_id,owner,step_no,page,action,clicks,inputs_requested,account_required,friction,evidence_id,outcome\n"
        "E2E-WF-1,own,1,home,navigate,1,0,no,,,completed\n"
        "E2E-WF-1,own,2,product page,open_product,1,0,no,,EV-000001,completed\n"
        "E2E-WF-1,own,3,checkout,view_checkout,1,0,yes,checkout asks for an account,,stopped_before_irreversible\n",
        encoding="utf-8",
    )
    out = tmp_path / "report.md"
    code = main(
        [
            "compare",
            "--store-id",
            "store-a",
            "--peer-label",
            "rival-b",
            "--marketplace",
            "US",
            "--currency",
            "USD",
            "--start",
            "2026-12-01",
            "--end",
            "2026-12-31",
            "--workflow-tasks",
            str(tasks),
            "--run-log",
            str(runs),
            "--workflow-steps",
            str(steps),
            "--out",
            str(out),
        ]
    )
    text = out.read_text(encoding="utf-8")
    assert code == 0
    assert "## D5 Website and workflow" in text
    assert "No peer runs to compare." in text
