import hashlib
from pathlib import Path

from know_your_rival.cli import main
from know_your_rival.dashboard import render_dashboard

SAMPLE = Path(__file__).parent / "fixtures" / "mock_sites" / "store-a" / "terms.html"


def test_dashboard_summarises_store_and_is_read_only(tmp_path, capsys):
    home = tmp_path / "home"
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
                "2026-03-02T10:00:00+00:00",
                "--capture-method",
                "agent_capture",
                "--rights-status",
                "checked_ok",
                "--dimensions",
                "D5",
                "--confidence",
                "observed",
                "--file",
                str(SAMPLE),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "--home",
                str(home),
                "finding",
                "add",
                "--dimension",
                "D5",
                "--type",
                "gap",
                "--statement",
                "Account wall <at checkout>",
                "--evidence",
                "EV-000001",
            ]
        )
        == 0
    )
    assert main(
        [
            "--home",
            str(home),
            "rights",
            "review",
            "--domain",
            "store-a.localhost",
            "--robots",
            str(SAMPLE),
            "--terms",
            str(SAMPLE),
            "--product-prefix",
            "/products/",
        ]
    ) in (0, 1)
    db = home / "kyr.sqlite"
    before = hashlib.sha256(db.read_bytes()).hexdigest()

    out = tmp_path / "dashboard.html"
    assert main(["--home", str(home), "dashboard", "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "1 item(s)" in text and "1 finding(s)" in text
    assert "store-a.localhost" in text
    assert "<at checkout>" not in text  # statements are not shown on the summary page
    assert "<script" not in text
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_dashboard_does_not_create_a_store(tmp_path):
    home = tmp_path / "empty-home"
    html_text = render_dashboard(home)
    assert "no store found" in html_text
    assert not home.exists()
