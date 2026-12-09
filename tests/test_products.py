from decimal import Decimal
from pathlib import Path

import pytest

from know_your_rival.cli import main
from know_your_rival.matching import MatchStatus
from know_your_rival.model import Confidence, SchemaError
from know_your_rival.products import (
    OWN,
    RelationKind,
    compare_products,
    read_catalog,
    suggest_matches,
)
from know_your_rival.products_report import render_specs

FIX = Path(__file__).parent / "fixtures"
CATALOG = FIX / "catalog_synthetic.csv"
HEADER = "owner,product_id,title,attribute,value,value_type,confidence,source_name,captured_at"


def write(tmp_path, *rows, header=HEADER):
    path = tmp_path / "catalog.csv"
    path.write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")
    return path


def products_by_id(result):
    return {(p.owner, p.product_id): p for p in result.products}


# ----- reading ------------------------------------------------------------


def test_fixture_reads_two_own_and_two_peer_products():
    result = read_catalog(CATALOG)
    assert result.issues == ()
    keys = {(p.owner, p.product_id) for p in result.products}
    assert keys == {(OWN, "B0DEMO0001"), (OWN, "B0DEMO0002"), ("peer-a", "B0PEER0001"), ("peer-a", "B0PEER0002")}


def test_numbers_are_decimal_and_text_is_kept_with_labels():
    product = products_by_id(read_catalog(CATALOG))[(OWN, "B0DEMO0001")]
    capacity = product.attributes["capacity_ml"]
    assert capacity.number == Decimal(500)
    assert capacity.confidence is Confidence.ACTUAL
    assert capacity.source.source_rows == (4,)
    assert product.attributes["material"].text == "stainless steel"
    assert product.attributes["material"].number is None


def test_blank_value_is_skipped_with_a_note(tmp_path):
    path = write(tmp_path, "own,P1,Title one,colour,,text,actual,src,2026-03-01")
    result = read_catalog(path)
    assert result.products == ()
    assert result.issues[0].code == "blank_attribute"
    assert result.issues[0].severity == "info"


@pytest.mark.parametrize(
    "row, code",
    [
        ("own,P1,T,Bad-Name,x,text,actual,src,2026-03-01", "invalid_catalog_row"),
        ("own,P1,T,colour,x,text,inferred,src,2026-03-01", "invalid_catalog_row"),
        ("own,P1,T,capacity_ml,lots,number,actual,src,2026-03-01", "invalid_catalog_row"),
        ("own,P1,T,colour,x,text,actual,,2026-03-01", "invalid_catalog_row"),
        ("own,P1,T,colour,x,text,actual,src,01/03/2026", "invalid_catalog_row"),
        ("own,,T,colour,x,text,actual,src,2026-03-01", "invalid_catalog_row"),
    ],
)
def test_bad_rows_are_reported_and_skipped(tmp_path, row, code):
    result = read_catalog(write(tmp_path, row))
    assert result.products == ()
    assert [issue.code for issue in result.issues] == [code]
    assert result.issues[0].severity == "error"


def test_duplicate_attribute_is_an_error(tmp_path):
    result = read_catalog(
        write(
            tmp_path,
            "own,P1,T,colour,red,text,actual,src,2026-03-01",
            "own,P1,T,colour,blue,text,actual,src,2026-03-01",
        )
    )
    assert result.products[0].attributes["colour"].text == "red"
    assert result.issues[0].code == "duplicate_attribute"


def test_missing_columns_raise_schema_error(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("owner,product_id\nown,P1\n", encoding="utf-8")
    with pytest.raises(SchemaError):
        read_catalog(path)


# ----- comparison ---------------------------------------------------------


def test_relations_and_numeric_difference():
    by_id = products_by_id(read_catalog(CATALOG))
    rows = {r.name: r for r in compare_products(by_id[(OWN, "B0DEMO0001")], by_id[("peer-a", "B0PEER0001")])}
    assert rows["colour"].relation is RelationKind.SAME
    assert rows["material"].relation is RelationKind.SAME  # case and spacing ignored
    assert rows["weight_g"].relation is RelationKind.DIFFERENT
    assert rows["weight_g"].numeric_difference == Decimal(30)
    assert rows["warranty_months"].numeric_difference == Decimal(-12)
    assert rows["claim_lifetime_warranty"].relation is RelationKind.PEER_ONLY
    assert rows["claim_dishwasher_safe"].relation is RelationKind.OWN_ONLY


# ----- suggestions --------------------------------------------------------


def test_suggestions_are_candidates_and_never_confirmed():
    result = read_catalog(CATALOG)
    by_id = products_by_id(result)
    own = [by_id[(OWN, "B0DEMO0002")]]
    peers = [by_id[("peer-a", "B0PEER0002")]]
    suggestions = suggest_matches(own, peers)
    assert len(suggestions) == 1
    match = suggestions[0].as_match()
    assert match.status is MatchStatus.CANDIDATE
    assert "Needs confirmation" in match.note


def test_unrelated_products_are_not_suggested():
    by_id = products_by_id(read_catalog(CATALOG))
    assert suggest_matches([by_id[(OWN, "B0DEMO0001")]], [by_id[("peer-a", "B0PEER0002")]]) == []


def test_products_need_two_common_attributes_to_be_suggested(tmp_path):
    path = write(
        tmp_path,
        "own,P1,Blue bottle 500 ml,colour,blue,text,actual,src,2026-03-01",
        "peer-a,Q1,Blue bottle 500 ml,colour,blue,text,observed,src,2026-03-01",
    )
    by_id = products_by_id(read_catalog(path))
    assert suggest_matches([by_id[(OWN, "P1")]], [by_id[("peer-a", "Q1")]]) == []


# ----- report and CLI ----------------------------------------------------


def test_spec_section_lists_claims_and_suggestions():
    by_id = products_by_id(read_catalog(CATALOG))
    own, peer = by_id[(OWN, "B0DEMO0001")], by_id[("peer-a", "B0PEER0001")]
    text = render_specs(
        own_label="our-store",
        pairs=[(own, peer)],
        suggestions=suggest_matches([own], [peer]),
        own_products=[own],
        peer_products=[peer],
    )
    assert "## D2 Products and specifications" in text
    assert "#### B0DEMO0001 vs B0PEER0001 (peer-a)" in text
    assert "lifetime warranty: do we make this claim" in text
    assert "Suggested pairs" in text


def test_cli_compare_with_catalog_and_matches(tmp_path, capsys):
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
            "--catalog",
            str(CATALOG),
            "--matches",
            str(FIX / "matches_synthetic.csv"),
            "--out",
            str(out),
        ]
    )
    text = out.read_text(encoding="utf-8")
    assert code == 0, text
    assert "#### B0DEMO0001 vs B0PEER0001 (peer-a)" in text
    # The confirmed pair must not be repeated as a suggestion.
    suggestions = text.split("### Suggested pairs (not compared)")[1]
    assert "B0DEMO0001 (our-store) vs B0PEER0001" not in suggestions
    assert "B0DEMO0002 (our-store) vs B0PEER0002" in suggestions


def test_cli_accepts_catalog_alone(tmp_path):
    out = tmp_path / "report.md"
    assert (
        main(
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
                "--catalog",
                str(CATALOG),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert "## D2 Products and specifications" in out.read_text(encoding="utf-8")
