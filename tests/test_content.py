from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from know_your_rival.cli import main
from know_your_rival.content import (
    MIN_ITEMS,
    Category,
    cadence,
    owner_coding,
    read_content,
    read_content_codebook,
    read_content_codings,
)
from know_your_rival.content_report import render_content
from know_your_rival.model import SchemaError

FIX = Path(__file__).parent / "fixtures"
CONTENT = FIX / "content_synthetic.csv"
CODEBOOK = FIX / "codebook_content_synthetic.csv"
CODINGS = FIX / "codings_content_synthetic.csv"
HEADER = "owner,item_id,channel,posted_at,content_type,text,engagement,confidence,source_name"


def write(tmp_path, *rows, header=HEADER, name="content.csv"):
    path = tmp_path / name
    path.write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")
    return path


def row(
    owner="own",
    item="I1",
    posted="2026-12-01T09:00:00+00:00",
    ctype="post",
    text="Hello.",
    engagement="5",
    confidence="actual",
    source="src",
):
    return f"{owner},{item},social,{posted},{ctype},{text},{engagement},{confidence},{source}"


# ----- reading ------------------------------------------------------------


def test_fixture_reads_without_issues_and_has_no_author_field():
    items, issues = read_content(CONTENT)
    assert issues == ()
    assert len(items) == 46
    assert not any(hasattr(item, "author") or hasattr(item, "account") for item in items)


def test_contact_details_are_removed_from_text(tmp_path):
    items, _ = read_content(write(tmp_path, row(text="Write to hi@example.com or call +1 555 123 4567.")))
    assert "hi@example.com" not in items[0].text and "555 123 4567" not in items[0].text


@pytest.mark.parametrize(
    "bad, fragment",
    [
        (row(posted="2026-12-01T09:00:00"), "timezone"),
        (row(ctype="reel"), "reel"),
        (row(engagement="-3"), "engagement"),
        (row(confidence="inferred"), "actual or observed"),
        (row(text=""), "text is required"),
    ],
)
def test_bad_content_rows_are_reported(tmp_path, bad, fragment):
    items, issues = read_content(write(tmp_path, bad))
    assert items == ()
    assert fragment in issues[0].message


def test_duplicate_item_is_rejected(tmp_path):
    items, issues = read_content(write(tmp_path, row(item="I1"), row(item="I1")))
    assert len(items) == 1
    assert "more than once" in issues[0].message


def test_missing_columns_raise(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("owner,item_id\nown,I1\n", encoding="utf-8")
    with pytest.raises(SchemaError):
        read_content(path)


# ----- codebook and codings ----------------------------------------------


def test_codebook_has_one_version_and_valid_categories(tmp_path):
    codebook, issues = read_content_codebook(CODEBOOK)
    assert issues == () and codebook.version == "v1"
    assert {c.category for c in codebook.codes.values()} == {Category.STYLE, Category.CLAIM, Category.AUDIENCE}


def test_codebook_with_mixed_versions_is_refused(tmp_path):
    path = tmp_path / "cb.csv"
    path.write_text(
        "codebook_version,code_id,code_name,category,definition\nv1,a_code,A,style,one\nv2,b_code,B,claim,two\n",
        encoding="utf-8",
    )
    with pytest.raises(SchemaError, match="one version"):
        read_content_codebook(path)


def test_codings_refuse_unknown_items_codes_and_versions(tmp_path):
    items, _ = read_content(CONTENT)
    codebook, _ = read_content_codebook(CODEBOOK)
    path = tmp_path / "codings.csv"
    path.write_text(
        "owner,item_id,code_id,codebook_version,coder\n"
        "own,NOPE,playful,v1,claude-brand-skill\n"
        "own,OWN-001,unknown_code,v1,claude-brand-skill\n"
        "own,OWN-001,playful,v0,claude-brand-skill\n"
        "own,OWN-001,playful,v1,\n",
        encoding="utf-8",
    )
    codings, issues = read_content_codings(path, items, codebook)
    assert codings == ()
    assert len(issues) == 4


# ----- summaries ----------------------------------------------------------


def test_cadence_posts_per_week_and_limited_span(tmp_path):
    items, _ = read_content(CONTENT)
    own = cadence(items, "own")
    assert own.items == 24
    assert own.per_week == Decimal(7)
    short, _ = read_content(
        write(
            tmp_path,
            row(item="A", posted="2026-12-01T09:00:00+00:00"),
            row(item="B", posted="2026-12-02T09:00:00+00:00"),
        )
    )
    assert cadence(short, "own").per_week is None


def test_engagement_median_counts_only_items_with_a_count(tmp_path):
    items, _ = read_content(
        write(tmp_path, row(item="A", engagement="4"), row(item="B", engagement="10"), row(item="C", engagement=""))
    )
    summary = cadence(items, "own")
    assert summary.median_engagement == Decimal(7)
    assert summary.with_engagement == 2


def test_coverage_and_sample_rule():
    items, _ = read_content(CONTENT)
    codebook, _ = read_content_codebook(CODEBOOK)
    codings, _ = read_content_codings(CODINGS, items, codebook)
    own = owner_coding(items, codings, codebook, "own")
    assert own.coverage == Decimal(1)
    assert own.sample_ok is (own.items >= MIN_ITEMS)


# ----- report and CLI ----------------------------------------------------


def test_segments_are_labelled_inferred_and_limited_samples_are_anecdotes(tmp_path):
    items, _ = read_content(CONTENT)
    codebook, _ = read_content_codebook(CODEBOOK)
    codings, _ = read_content_codings(CODINGS, items, codebook)
    small = [i for i in items if i.owner == "own"][:5]
    keys = {i.key for i in small}
    small_codings = [c for c in codings if c.key in keys]
    text = render_content(
        own_label="our-store",
        items=small,
        cadences=[cadence(small, "own")],
        codings=[owner_coding(small, small_codings, codebook, "own")],
        codebook=codebook,
    )
    assert "#### our-store (inferred)" in text
    assert "anecdotal" in text
    assert "Segments describe content, not people." in text
    assert "No comparable style codes yet." in text


def test_cli_full_content_run(tmp_path):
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
            "2026-12-01",
            "--end",
            "2026-12-31",
            "--content",
            str(CONTENT),
            "--content-codebook",
            str(CODEBOOK),
            "--content-codings",
            str(CODINGS),
            "--out",
            str(out),
        ]
    )
    text = out.read_text(encoding="utf-8")
    assert code == 0, text
    assert "## D6 Social and content" in text and "## D7 Brand and style" in text and "## D8 Target audience" in text
    assert "| Lifetime warranty claim | claim | 9 | 41% |" in text
    assert 'peer-a addresses the segment "Parents of young children"' in text


def test_cli_codings_need_codebook_and_content(tmp_path, capsys):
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
            "2026-12-01",
            "--end",
            "2026-12-31",
            "--content",
            str(CONTENT),
            "--content-codings",
            str(CODINGS),
            "--out",
            str(tmp_path / "r.md"),
        ]
    )
    assert code == 2
    assert "--content-codings requires --content and --content-codebook" in capsys.readouterr().err


def test_category_enum_and_date_helper():
    assert date(2026, 12, 1).isoformat() == "2026-12-01"
    assert {c.value for c in Category} == {"style", "claim", "audience"}
