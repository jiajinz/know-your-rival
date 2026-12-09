from datetime import datetime, timedelta, timezone

import pytest

from know_your_rival.cli import main
from know_your_rival.collection import CollectionError, Ledger, check_url, load_config
from know_your_rival.evidence import CaptureMethod, EvidenceKind, EvidenceStore, RightsStatus
from know_your_rival.model import Confidence

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
OWN_URL = "https://own-test.example/products/blue-bottle"
PEER_URL = "https://peer-a.example/products/blue-bottle"


def config_text(
    *, p003=False, peer_legal="", own_enabled=True, rights_at=None, min_interval=5, max_pages=10, peer=True
):
    checked = (rights_at or (datetime.now(timezone.utc) - timedelta(hours=1))).isoformat()
    lines = [
        f"p003_approved = {'true' if p003 else 'false'}",
        "",
        "[[domains]]",
        'domain = "own-test.example"',
        'owner = "own"',
        f"enabled = {'true' if own_enabled else 'false'}",
        'allowed_paths = ["/products/"]',
        'rights_check = "checked_ok"',
        f'rights_checked_at = "{checked}"',
        'approval_ref = "own site, confirmed by user (synthetic)"',
        f"min_interval_seconds = {min_interval}",
        f"max_pages_per_run = {max_pages}",
    ]
    if peer:
        lines += [
            "",
            "[[domains]]",
            'domain = "peer-a.example"',
            'owner = "peer-a"',
            "enabled = true",
            'allowed_paths = ["/products/"]',
            'rights_check = "checked_ok"',
            f'rights_checked_at = "{checked}"',
            'approval_ref = "synthetic fixture"',
            f'legal_review_ref = "{peer_legal}"',
            "min_interval_seconds = 5",
            "max_pages_per_run = 10",
        ]
    return "\n".join(lines) + "\n"


def make(tmp_path, **kwargs):
    cfg = tmp_path / "collection.toml"
    cfg.write_text(config_text(**kwargs), encoding="utf-8")
    return load_config(cfg), Ledger(tmp_path / "ledger.jsonl")


def start(ledger, run="R1"):
    ledger.append({"kind": "run_started", "run_id": run, "at": NOW.isoformat()})


# ----- configuration -------------------------------------------------------


def test_rate_floor_and_page_ceiling_are_enforced(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text(config_text(min_interval=1), encoding="utf-8")
    with pytest.raises(CollectionError, match="floor"):
        load_config(cfg)
    cfg.write_text(config_text(max_pages=50), encoding="utf-8")
    with pytest.raises(CollectionError, match="limit"):
        load_config(cfg)


def test_duplicate_domain_is_refused(tmp_path):
    block = (
        "[[domains]]\n"
        'domain = "own-test.example"\n'
        'owner = "own"\n'
        "enabled = true\n"
        'allowed_paths = ["/"]\n'
        'rights_check = "checked_ok"\n'
        f'rights_checked_at = "{NOW.isoformat()}"\n'
        'approval_ref = "own site"\n'
    )
    cfg = tmp_path / "c.toml"
    cfg.write_text(block + "\n" + block, encoding="utf-8")
    with pytest.raises(CollectionError, match="more than once"):
        load_config(cfg)


# ----- gate B and the allowlist -------------------------------------------


def test_peer_domain_is_refused_by_default(tmp_path):
    config, ledger = make(tmp_path, peer_legal="LR-1")
    start(ledger)
    decision = check_url(config, ledger, run_id="R1", url=PEER_URL, now=NOW)
    assert decision.allowed is False
    assert "p003_approved" in decision.reason


def test_peer_domain_needs_legal_review_even_with_p003(tmp_path):
    config, ledger = make(tmp_path, p003=True, peer_legal="")
    start(ledger)
    decision = check_url(config, ledger, run_id="R1", url=PEER_URL, now=NOW)
    assert decision.allowed is False and "legal_review_ref" in decision.reason


def test_peer_domain_allowed_only_with_both_gates(tmp_path):
    config, ledger = make(tmp_path, p003=True, peer_legal="LR-1")
    start(ledger)
    assert check_url(config, ledger, run_id="R1", url=PEER_URL, now=NOW).allowed is True


@pytest.mark.parametrize(
    "url, fragment",
    [
        ("http://own-test.example/products/x", "only https"),
        ("https://unlisted.example/products/x", "not on the allowlist"),
        ("https://own-test.example/checkout/x", "outside the allowed paths"),
    ],
)
def test_allowlist_refusals(tmp_path, url, fragment):
    config, ledger = make(tmp_path)
    start(ledger)
    decision = check_url(config, ledger, run_id="R1", url=url, now=NOW)
    assert decision.allowed is False and fragment in decision.reason


def test_disabled_domain_is_refused(tmp_path):
    config, ledger = make(tmp_path, own_enabled=False)
    start(ledger)
    assert "not enabled" in check_url(config, ledger, run_id="R1", url=OWN_URL, now=NOW).reason


def test_stale_or_unknown_rights_are_refused(tmp_path):
    config, ledger = make(tmp_path, rights_at=NOW - timedelta(days=8))
    start(ledger)
    assert "older than 7 days" in check_url(config, ledger, run_id="R1", url=OWN_URL, now=NOW).reason


def test_unstarted_run_is_refused(tmp_path):
    config, ledger = make(tmp_path)
    assert "was not started" in check_url(config, ledger, run_id="NOPE", url=OWN_URL, now=NOW).reason


# ----- rate limit, page limit, and blocks --------------------------------


def test_rate_limit_between_captures(tmp_path):
    config, ledger = make(tmp_path)
    start(ledger)
    ledger.append(
        {
            "kind": "capture",
            "run_id": "R1",
            "domain": "own-test.example",
            "url": OWN_URL,
            "status": "captured",
            "evidence": "EV-000001",
            "reason": "",
            "at": NOW.isoformat(),
        }
    )
    too_soon = check_url(config, ledger, run_id="R1", url=OWN_URL, now=NOW + timedelta(seconds=2))
    assert too_soon.allowed is False and "rate limit" in too_soon.reason
    assert check_url(config, ledger, run_id="R1", url=OWN_URL, now=NOW + timedelta(seconds=5)).allowed is True


def test_page_limit_per_run_and_domain(tmp_path):
    config, ledger = make(tmp_path, max_pages=2)
    start(ledger)
    for i in range(2):
        ledger.append(
            {
                "kind": "capture",
                "run_id": "R1",
                "domain": "own-test.example",
                "url": OWN_URL,
                "status": "captured",
                "evidence": "EV-000001",
                "reason": "",
                "at": (NOW + timedelta(seconds=10 * i)).isoformat(),
            }
        )
    decision = check_url(config, ledger, run_id="R1", url=OWN_URL, now=NOW + timedelta(seconds=100))
    assert decision.allowed is False and "page limit" in decision.reason


def test_blocked_domain_stays_refused_until_cleared(tmp_path):
    config, ledger = make(tmp_path)
    start(ledger)
    ledger.append(
        {
            "kind": "capture",
            "run_id": "R1",
            "domain": "own-test.example",
            "url": OWN_URL,
            "status": "blocked",
            "evidence": "",
            "reason": "login wall",
            "at": NOW.isoformat(),
        }
    )
    assert "ask the user" in check_url(config, ledger, run_id="R1", url=OWN_URL, now=NOW + timedelta(hours=1)).reason
    ledger.append(
        {"kind": "block_cleared", "domain": "own-test.example", "reason": "user decided", "at": NOW.isoformat()}
    )
    assert check_url(config, ledger, run_id="R1", url=OWN_URL, now=NOW + timedelta(hours=1)).allowed is True


# ----- CLI ----------------------------------------------------------------


def write_rights(home, domain="own-test.example", overall="no_restriction_found"):
    import json as _json

    folder = home / "rights"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{domain}.json").write_text(_json.dumps({"domain": domain, "overall": overall}), encoding="utf-8")


def write_config(tmp_path, **kwargs):
    path = tmp_path / "collection.toml"
    path.write_text(config_text(**kwargs), encoding="utf-8")
    return str(path)


def test_cli_check_record_status_flow(tmp_path, capsys):
    home = tmp_path / "home"
    write_rights(home)
    config = write_config(tmp_path)
    assert main(["--home", str(home), "collect", "start-run", "--run-id", "R1"]) == 0
    assert main(["--home", str(home), "collect", "check", "--config", config, "--run-id", "R1", "--url", OWN_URL]) == 0
    with EvidenceStore(home) as store:
        item = store.add_evidence(
            kind=EvidenceKind.PAGE_SNAPSHOT,
            subject="own",
            site="own-test.example",
            captured_at=NOW,
            capture_method=CaptureMethod.AGENT_CAPTURE,
            rights_status=RightsStatus.CHECKED_OK,
            dimensions=["D5"],
            confidence=Confidence.OBSERVED,
            text="product page snapshot",
        )
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "record",
                "--run-id",
                "R1",
                "--url",
                OWN_URL,
                "--status",
                "captured",
                "--evidence",
                item.id,
            ]
        )
        == 0
    )
    assert main(["--home", str(home), "collect", "status"]) == 0
    out = capsys.readouterr().out
    assert "Captured pages: 1" in out


def test_cli_refused_check_exits_one_and_is_logged(tmp_path, capsys):
    home = tmp_path / "home"
    config = write_config(tmp_path, p003=False)
    main(["--home", str(home), "collect", "start-run", "--run-id", "R1"])
    code = main(["--home", str(home), "collect", "check", "--config", config, "--run-id", "R1", "--url", PEER_URL])
    assert code == 1
    assert "REFUSED" in capsys.readouterr().out
    assert Ledger(home / "collection_ledger.jsonl").events()[-1]["kind"] == "refused"


def test_cli_record_needs_a_recent_allowed_check(tmp_path, capsys):
    home = tmp_path / "home"
    main(["--home", str(home), "collect", "start-run", "--run-id", "R1"])
    code = main(
        [
            "--home",
            str(home),
            "collect",
            "record",
            "--run-id",
            "R1",
            "--url",
            OWN_URL,
            "--status",
            "blocked",
            "--reason",
            "x",
        ]
    )
    assert code == 2
    assert "run `kyr collect check` first" in capsys.readouterr().err


def test_cli_blocked_page_stops_the_domain_until_cleared(tmp_path, capsys):
    home = tmp_path / "home"
    write_rights(home)
    config = write_config(tmp_path)
    main(["--home", str(home), "collect", "start-run", "--run-id", "R1"])
    main(["--home", str(home), "collect", "check", "--config", config, "--run-id", "R1", "--url", OWN_URL])
    assert (
        main(
            [
                "--home",
                str(home),
                "collect",
                "record",
                "--run-id",
                "R1",
                "--url",
                OWN_URL,
                "--status",
                "blocked",
                "--reason",
                "CAPTCHA shown",
            ]
        )
        == 0
    )
    code = main(
        ["--home", str(home), "collect", "check", "--config", config, "--run-id", "R1", "--url", OWN_URL + "?page=2"]
    )
    assert code == 1
    main(["--home", str(home), "collect", "clear-block", "--domain", "own-test.example", "--reason", "user decided"])
    capsys.readouterr()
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
                "R1",
                "--url",
                OWN_URL + "?page=3",
            ]
        )
        == 0
    )


def test_cli_captured_page_needs_existing_evidence(tmp_path, capsys):
    home = tmp_path / "home"
    write_rights(home)
    config = write_config(tmp_path)
    main(["--home", str(home), "collect", "start-run", "--run-id", "R1"])
    main(["--home", str(home), "collect", "check", "--config", config, "--run-id", "R1", "--url", OWN_URL])
    code = main(
        [
            "--home",
            str(home),
            "collect",
            "record",
            "--run-id",
            "R1",
            "--url",
            OWN_URL,
            "--status",
            "captured",
            "--evidence",
            "EV-000099",
        ]
    )
    assert code == 2
    assert "does not exist" in capsys.readouterr().err


def test_cli_bad_config_is_a_usage_error(tmp_path, capsys):
    home = tmp_path / "home"
    bad = tmp_path / "bad.toml"
    bad.write_text("this is = not [valid", encoding="utf-8")
    main(["--home", str(home), "collect", "start-run", "--run-id", "R1"])
    code = main(["--home", str(home), "collect", "check", "--config", str(bad), "--run-id", "R1", "--url", OWN_URL])
    assert code == 2


# ----- local test hosts ---------------------------------------------------


def local_config(tmp_path, owner="peer-a"):
    cfg = tmp_path / "collection.toml"
    checked = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    cfg.write_text(
        "p003_approved = false\n\n[[domains]]\n"
        'domain = "rival-b.localhost"\n'
        f'owner = "{owner}"\n'
        "enabled = true\n"
        'allowed_paths = ["/products/"]\n'
        'rights_check = "checked_ok"\n'
        f'rights_checked_at = "{checked}"\n'
        'approval_ref = "local mock for pipeline tests"\n',
        encoding="utf-8",
    )
    return load_config(cfg)


def test_localhost_test_host_skips_gate_b_but_keeps_other_gates(tmp_path):
    config = local_config(tmp_path)
    ledger = Ledger(tmp_path / "ledger.jsonl")
    start(ledger)
    url = "http://rival-b.localhost:8102/products/stainless-bottle.html"
    decision = check_url(config, ledger, run_id="R1", url=url, now=NOW)
    assert decision.allowed is True, decision.reason


def test_http_is_refused_for_real_domains(tmp_path):
    config = local_config(tmp_path)
    ledger = Ledger(tmp_path / "ledger.jsonl")
    start(ledger)
    decision = check_url(config, ledger, run_id="R1", url="http://rival-b.example/products/x", now=NOW)
    assert decision.allowed is False and "https" in decision.reason


def test_cli_refuses_capture_when_rights_review_is_restricted(tmp_path, capsys):
    home = tmp_path / "home"
    config = write_config(tmp_path)
    write_rights(home, overall="restricted")
    main(["--home", str(home), "collect", "start-run", "--run-id", "R1"])
    code = main(["--home", str(home), "collect", "check", "--config", config, "--run-id", "R1", "--url", OWN_URL])
    assert code == 1
    assert "rights review result is restricted" in capsys.readouterr().out


def test_cli_refuses_capture_without_any_rights_review(tmp_path, capsys):
    home = tmp_path / "home"
    config = write_config(tmp_path)
    main(["--home", str(home), "collect", "start-run", "--run-id", "R1"])
    code = main(["--home", str(home), "collect", "check", "--config", config, "--run-id", "R1", "--url", OWN_URL])
    assert code == 1
    assert "no rights review on record" in capsys.readouterr().out


# ----- rights results and robots rules enforced at the gate -----------------


def test_restricted_rights_review_refuses_even_local_test_hosts(tmp_path):
    config = local_config(tmp_path)
    ledger = Ledger(tmp_path / "ledger.jsonl")
    start(ledger)
    url = "http://rival-b.localhost:8102/products/stainless-bottle.html"
    decision = check_url(config, ledger, run_id="R1", url=url, now=NOW, rights_overall="restricted")
    assert decision.allowed is False and "rights review result is restricted" in decision.reason


def test_robots_disallow_is_enforced(tmp_path):
    config, ledger = make(tmp_path)
    start(ledger)
    decision = check_url(
        config,
        ledger,
        run_id="R1",
        url="https://own-test.example/products/x",
        now=NOW,
        robots_disallow=("/products/x",),
    )
    assert decision.allowed is False and "robots.txt disallows" in decision.reason


def test_robots_disallow_with_wildcards_and_root(tmp_path):
    config, ledger = make(tmp_path)
    start(ledger)
    url = "https://own-test.example/products/blue"
    assert check_url(config, ledger, run_id="R1", url=url, now=NOW, robots_disallow=("/",)).allowed is False
    assert check_url(config, ledger, run_id="R1", url=url, now=NOW, robots_disallow=("/*?session=",)).allowed is True
