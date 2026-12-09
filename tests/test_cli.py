from pathlib import Path

import pytest

from know_your_rival.adapters.matches_csv import read_matches
from know_your_rival.adapters.observations_csv import read_observations
from know_your_rival.cli import main
from know_your_rival.matching import MatchStatus
from know_your_rival.model import EntityType, Unit

FIX = Path(__file__).parent / "fixtures"
PEER = FIX / "peer_observations_synthetic.csv"
MATCHES = FIX / "matches_synthetic.csv"
ORDERS = FIX / "shopify_orders_synthetic.csv"
CHILD = FIX / "amazon_child_items_synthetic.csv"


def base_args(out: Path) -> list[str]:
    return [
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
        "--out",
        str(out),
    ]


def test_full_run_writes_report_and_exits_zero(tmp_path, capsys):
    out = tmp_path / "report.md"
    code = main(
        base_args(out)
        + [
            "--shopify-orders",
            str(ORDERS),
            "--amazon-child-items",
            str(CHILD),
            "--peer-observations",
            str(PEER),
            "--matches",
            str(MATCHES),
        ]
    )
    text = out.read_text(encoding="utf-8")
    assert code == 0, text
    assert "Data quality: 0 error(s)" in capsys.readouterr().out
    assert "## Store comparison" in text
    assert "| units_sold | 6 [actual] | 500 [estimated]" in text
    assert "B0DEMO0001 vs B0PEER0001" in text
    assert "B0DEMO0002 vs B0PEER0002" not in text.split("## Candidate matches")[0]
    assert "## Candidate matches (not compared)" in text and "B0DEMO0002 vs B0PEER0002" in text
    assert "headers unverified" in text


def test_peer_only_run_is_allowed(tmp_path):
    out = tmp_path / "report.md"
    assert main(base_args(out) + ["--peer-observations", str(PEER)]) == 0
    assert "Peer A" in out.read_text(encoding="utf-8")


def test_no_input_files_is_a_usage_error(tmp_path, capsys):
    assert main(base_args(tmp_path / "r.md")) == 2
    assert "at least one input file" in capsys.readouterr().err


def test_end_before_start_is_a_usage_error(tmp_path, capsys):
    args = base_args(tmp_path / "r.md")
    args[args.index("2026-03-01")] = "2026-04-01"
    assert main(args + ["--peer-observations", str(PEER)]) == 2


def test_bad_currency_is_rejected_by_argparse(tmp_path):
    args = base_args(tmp_path / "r.md")
    args[args.index("USD")] = "usd"
    with pytest.raises(SystemExit):
        main(args + ["--peer-observations", str(PEER)])


def test_missing_file_is_a_run_error(tmp_path, capsys):
    code = main(base_args(tmp_path / "r.md") + ["--shopify-orders", str(tmp_path / "nope.csv")])
    assert code == 2
    assert "file not found" in capsys.readouterr().err


def test_wrong_columns_are_a_run_error(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n1,2\n", encoding="utf-8")
    assert main(base_args(tmp_path / "r.md") + ["--shopify-orders", str(bad)]) == 2
    assert "missing required columns" in capsys.readouterr().err


def test_data_errors_produce_exit_one_and_still_write_report(tmp_path):
    peer = tmp_path / "peer.csv"
    peer.write_text(
        PEER.read_text(encoding="utf-8")
        + "competitor_store,peer-a,refunded_amount,abc,currency,USD,2026-03-01,2026-03-31,US,estimated,x,\n",
        encoding="utf-8",
    )
    out = tmp_path / "r.md"
    assert main(base_args(out) + ["--peer-observations", str(peer)]) == 1
    assert "invalid_observation_row" in out.read_text(encoding="utf-8")


def test_peer_file_with_two_stores_is_refused_for_store_comparison(tmp_path):
    peer = tmp_path / "peer.csv"
    rows = PEER.read_text(encoding="utf-8").splitlines()
    rows.append("competitor_store,peer-b,units_sold,10,count,,2026-03-01,2026-03-31,US,estimated,x,")
    peer.write_text("\n".join(rows) + "\n", encoding="utf-8")
    out = tmp_path / "r.md"
    assert main(base_args(out) + ["--peer-observations", str(peer)]) == 1
    text = out.read_text(encoding="utf-8")
    assert "multiple_peer_stores" in text
    assert "## Store comparison\n\nNo metrics to compare." in text


def test_observations_reader_keeps_provenance_and_units(tmp_path):
    result = read_observations(PEER)
    assert result.issues == ()
    sales = next(o for o in result.observations if o.metric == "subtotal_sales")
    assert sales.entity_type is EntityType.COMPETITOR_STORE
    assert sales.unit is Unit.CURRENCY and sales.currency == "USD"
    assert sales.source.source_rows == (3,)  # header is line 1; subtotal is on line 3
    blank = next(o for o in result.observations if o.metric == "orders_count")
    assert blank.value is None and blank.null_reason == "not published by the source"


def test_blank_peer_value_gets_default_reason(tmp_path):
    peer = tmp_path / "p.csv"
    peer.write_text(
        PEER.read_text(encoding="utf-8").splitlines()[0]
        + "\ncompetitor_store,peer-a,units_sold,,count,,2026-03-01,2026-03-31,US,estimated,x,\n",
        encoding="utf-8",
    )
    result = read_observations(peer)
    assert result.issues == ()
    assert result.observations[0].null_reason == "blank in peer file"


def test_observations_reader_rejects_unknown_confidence(tmp_path):
    peer = tmp_path / "p.csv"
    peer.write_text(
        PEER.read_text(encoding="utf-8").splitlines()[0]
        + "\ncompetitor_store,peer-a,units_sold,5,count,,2026-03-01,2026-03-31,US,guessed,x,\n",
        encoding="utf-8",
    )
    result = read_observations(peer)
    assert result.observations == ()
    assert result.issues[0].code == "invalid_observation_row"


def test_matches_reader_handles_status_and_bad_rows(tmp_path):
    path = tmp_path / "m.csv"
    path.write_text(
        "own_listing_id,peer_listing_id,status,method,note\n"
        "A,B,confirmed,asin,\n"
        "C,D,maybe,title,\n"
        ",E,candidate,title,\n",
        encoding="utf-8",
    )
    result = read_matches(path)
    assert [m.status for m in result.matches] == [MatchStatus.CONFIRMED]
    assert len(result.issues) == 2


def test_matches_fixture_reads_both_statuses():
    result = read_matches(MATCHES)
    assert {m.status for m in result.matches} == {MatchStatus.CONFIRMED, MatchStatus.CANDIDATE}
