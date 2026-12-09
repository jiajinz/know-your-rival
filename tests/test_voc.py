from decimal import Decimal
from pathlib import Path

import pytest

from know_your_rival.cli import main
from know_your_rival.model import SchemaError
from know_your_rival.voc import (
    EXCERPT_CHARS,
    MIN_REVIEWS,
    OWN,
    owner_voice,
    rating_summary,
    read_codebook,
    read_codings,
    read_reviews,
    redact,
)
from know_your_rival.voc_report import render_voc

FIX = Path(__file__).parent / "fixtures"
REVIEWS = FIX / "reviews_synthetic.csv"
CODEBOOK = FIX / "codebook_synthetic.csv"
CODINGS = FIX / "codings_synthetic.csv"
HEADER = "owner,review_id,product_id,rating,review_date,title,body,site,confidence,source_name,reviewer"


def write(tmp_path, *rows, header=HEADER, name="reviews.csv"):
    path = tmp_path / name
    path.write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")
    return path


def review_row(owner="own", rid="R1", rating=5, body="Great bottle.", reviewer="Jane Doe"):
    return f"{owner},{rid},P1,{rating},2026-03-01,T,{body},site,actual,src,{reviewer}"


# ----- privacy ------------------------------------------------------------


def test_contact_details_are_redacted_but_prices_are_not():
    text = "Mail jane.doe@example.com or call +1 555 123 4567. Paid 1,200.00 for 3 weeks."
    cleaned = redact(text)
    assert "jane.doe@example.com" not in cleaned
    assert "555 123 4567" not in cleaned
    assert "1,200.00" in cleaned and "3 weeks" in cleaned


def test_reviewer_names_are_never_read(tmp_path):
    reviews, _ = read_reviews(write(tmp_path, review_row(reviewer="Jane Doe")))
    assert len(reviews) == 1
    assert "Jane Doe" not in repr(reviews[0])
    assert not hasattr(reviews[0], "reviewer")


def test_excerpt_is_truncated(tmp_path):
    reviews, _ = read_reviews(write(tmp_path, review_row(body="x" * 400)))
    excerpt = reviews[0].excerpt()
    assert len(excerpt) == EXCERPT_CHARS
    assert excerpt.endswith("…")


# ----- reviews ------------------------------------------------------------


@pytest.mark.parametrize(
    "row, message",
    [
        (review_row(rating=0), "whole number from 1 to 5"),
        (review_row(rating=6), "whole number from 1 to 5"),
        (review_row(rating="3.5"), "whole number from 1 to 5"),
        (review_row(body=""), "body is required"),
        (review_row(rid=""), "owner and review_id are required"),
    ],
)
def test_bad_review_rows_are_reported(tmp_path, row, message):
    reviews, issues = read_reviews(write(tmp_path, row))
    assert reviews == ()
    assert message in issues[0].message


def test_duplicate_review_is_rejected(tmp_path):
    reviews, issues = read_reviews(write(tmp_path, review_row(rid="R1"), review_row(rid="R1")))
    assert len(reviews) == 1
    assert "more than once" in issues[0].message


def test_missing_review_columns_raise(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("owner,review_id\nown,R1\n", encoding="utf-8")
    with pytest.raises(SchemaError):
        read_reviews(path)


# ----- codebook and codings ----------------------------------------------


def test_codebook_fixture_reads_with_one_version():
    codebook, issues = read_codebook(CODEBOOK)
    assert issues == ()
    assert codebook.version == "v1"
    assert set(codebook.themes) == {"leakproof", "slow_delivery", "lifetime_warranty", "poor_packaging", "size_fits"}


def test_codebook_with_two_versions_is_refused(tmp_path):
    path = tmp_path / "cb.csv"
    path.write_text(
        "codebook_version,theme_code,theme_name,polarity,definition\n"
        "v1,a_theme,A,praise,one\nv2,b_theme,B,complaint,two\n",
        encoding="utf-8",
    )
    with pytest.raises(SchemaError, match="one version"):
        read_codebook(path)


def test_codebook_rejects_bad_codes_and_polarity(tmp_path):
    path = tmp_path / "cb.csv"
    path.write_text(
        "codebook_version,theme_code,theme_name,polarity,definition\n"
        "v1,Bad-Code,X,praise,one\n"
        "v1,ok_code,Y,sentiment,two\n"
        "v1,ok_code,Z,praise,three\n",
        encoding="utf-8",
    )
    codebook, issues = read_codebook(path)
    assert set(codebook.themes) == {"ok_code"}
    assert len(issues) == 2


def test_codings_must_match_reviews_themes_and_version(tmp_path):
    reviews, _ = read_reviews(REVIEWS)
    codebook, _ = read_codebook(CODEBOOK)
    path = tmp_path / "codings.csv"
    path.write_text(
        "owner,review_id,theme_code,sentiment,codebook_version,coder\n"
        "own,NOPE,leakproof,positive,v1,claude-skill\n"
        "own,ROWN002,nonexistent,positive,v1,claude-skill\n"
        "own,ROWN002,leakproof,positive,v0,claude-skill\n"
        "own,ROWN002,leakproof,positive,v1,\n",
        encoding="utf-8",
    )
    codings, issues = read_codings(path, reviews, codebook)
    assert codings == ()
    assert len(issues) == 4


def test_codings_fixture_is_valid_and_covers_every_review():
    reviews, _ = read_reviews(REVIEWS)
    codebook, _ = read_codebook(CODEBOOK)
    codings, issues = read_codings(CODINGS, reviews, codebook)
    assert issues == ()
    assert {c.key for c in codings} == {r.key for r in reviews}


# ----- sample rule and summaries -----------------------------------------


def test_sample_rule_threshold(tmp_path):
    below = [review_row(rid=f"R{i}") for i in range(MIN_REVIEWS - 1)]
    at = below + [review_row(rid="RX")]
    reviews_below, _ = read_reviews(write(tmp_path, *below))
    reviews_at, _ = read_reviews(write(tmp_path, *at))
    assert rating_summary(reviews_below, "own").sample_ok is False
    assert rating_summary(reviews_at, "own").sample_ok is True


def test_rating_mean_and_low_share(tmp_path):
    reviews, _ = read_reviews(
        write(
            tmp_path,
            review_row(rid="A", rating=1),
            review_row(rid="B", rating=2),
            review_row(rid="C", rating=5),
            review_row(rid="D", rating=4),
        )
    )
    summary = rating_summary(reviews, "own")
    assert summary.mean == Decimal("3")
    assert summary.low_share == Decimal("0.5")


def test_coverage_is_below_one_when_reviews_are_uncoded():
    reviews, _ = read_reviews(REVIEWS)
    codebook, _ = read_codebook(CODEBOOK)
    codings, _ = read_codings(CODINGS, reviews, codebook)
    partial = [c for c in codings if c.review_id != "ROWN001"]
    voice = owner_voice(reviews, partial, codebook, OWN)
    assert voice.coverage < Decimal(1)
    assert voice.coded_count == voice.review_count - 1


def test_theme_share_and_ids_trace_to_reviews():
    reviews, _ = read_reviews(REVIEWS)
    codebook, _ = read_codebook(CODEBOOK)
    codings, _ = read_codings(CODINGS, reviews, codebook)
    voice = owner_voice(reviews, codings, codebook, OWN)
    leak = next(t for t in voice.themes if t.theme.code == "leakproof")
    assert len(leak.review_ids) == 21
    assert set(leak.review_ids) <= {r.review_id for r in reviews if r.owner == OWN}


# ----- report and CLI ----------------------------------------------------


def test_small_samples_are_labelled_anecdotal_and_not_compared():
    reviews, _ = read_reviews(REVIEWS)
    codebook, _ = read_codebook(CODEBOOK)
    codings, _ = read_codings(CODINGS, reviews, codebook)
    small = [r for r in reviews if r.owner == OWN][:10]
    keys = {r.key for r in small}
    small_codings = [c for c in codings if c.key in keys]
    ratings = [rating_summary(small, OWN)]
    voices = [owner_voice(small, small_codings, codebook, OWN)]
    text = render_voc(own_label="our-store", reviews=small, ratings=ratings, voices=voices, codebook=codebook)
    assert "anecdotal" in text
    assert "Pattern rule" in text


def test_cli_full_customer_voice_run(tmp_path):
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
            "--reviews",
            str(REVIEWS),
            "--codebook",
            str(CODEBOOK),
            "--codings",
            str(CODINGS),
            "--out",
            str(out),
        ]
    )
    text = out.read_text(encoding="utf-8")
    assert code == 0, text
    assert "## D4 Customer voice" in text
    assert "| Leakproof | praise | 21 | 66% |" in text
    assert "jane.doe@example.com" not in text
    assert "Person 1" not in text


def test_cli_codings_need_reviews_and_codebook(tmp_path, capsys):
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
            "--reviews",
            str(REVIEWS),
            "--codings",
            str(CODINGS),
            "--out",
            str(tmp_path / "r.md"),
        ]
    )
    assert code == 2
    assert "--codings requires --reviews and --codebook" in capsys.readouterr().err


def test_cli_codebook_needs_reviews(tmp_path, capsys):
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
            "--codebook",
            str(CODEBOOK),
            "--out",
            str(tmp_path / "r.md"),
        ]
    )
    assert code == 2
    assert "--codebook requires --reviews" in capsys.readouterr().err
