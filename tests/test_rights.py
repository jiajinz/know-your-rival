import json
from datetime import datetime, timezone
from pathlib import Path

from know_your_rival.cli import main
from know_your_rival.rights import Verdict, parse_robots, review, robots_review, terms_review

MOCKS = Path(__file__).parent / "fixtures" / "mock_sites"
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


# ----- robots -------------------------------------------------------------


def test_parse_robots_groups_and_crawl_delay():
    text = "User-agent: *\nDisallow: /cart\nCrawl-delay: 10\n\nUser-agent: BadBot\nDisallow: /\n"
    groups = parse_robots(text)
    star = next(g for g in groups if g.agent == "*")
    assert star.disallow == ("/cart",)
    assert star.crawl_delay == 10.0
    assert next(g for g in groups if g.agent == "badbot").disallow == ("/",)


def test_robots_blocking_a_product_prefix_is_restricted():
    verdict, blocked = robots_review("User-agent: *\nDisallow: /products/\n", ("/products/",))
    assert verdict is Verdict.RESTRICTED
    assert blocked == ("/products/",)


def test_robots_blocking_only_cart_is_not_restricted_for_products():
    verdict, blocked = robots_review(MOCKS.joinpath("rival-b/robots.txt").read_text(encoding="utf-8"), ("/products/",))
    assert verdict is Verdict.NO_RESTRICTION_FOUND
    assert blocked == ()


def test_robots_rules_only_for_other_agents_do_not_restrict():
    verdict, _ = robots_review("User-agent: BadBot\nDisallow: /\n", ("/products/",))
    assert verdict is Verdict.NO_RESTRICTION_FOUND


def test_empty_robots_is_unreadable():
    assert robots_review("   \n", ("/products/",))[0] is Verdict.UNREADABLE


# ----- terms --------------------------------------------------------------


def test_terms_with_scraping_clause_are_restricted_with_the_sentence():
    text = MOCKS.joinpath("rival-b/terms.html").read_text(encoding="utf-8")
    verdict, findings = terms_review(text)
    assert verdict is Verdict.RESTRICTED
    assert any("data mining" in f.sentence for f in findings)
    assert any("copy or resell" in f.sentence for f in findings)


def test_neutral_terms_are_not_flagged():
    text = MOCKS.joinpath("store-a/terms.html").read_text(encoding="utf-8")
    verdict, findings = terms_review(text)
    assert verdict is Verdict.NO_RESTRICTION_FOUND
    assert findings == ()


def test_empty_terms_are_unreadable():
    assert terms_review("")[0] is Verdict.UNREADABLE


def test_review_never_grants_permission_by_itself():
    result = review(
        domain="store-a.localhost",
        robots_text=MOCKS.joinpath("store-a/robots.txt").read_text(encoding="utf-8"),
        terms_text=MOCKS.joinpath("store-a/terms.html").read_text(encoding="utf-8"),
        product_prefixes=("/products/",),
        reviewed_at=NOW,
    )
    assert result.overall is Verdict.NO_RESTRICTION_FOUND
    assert any("a person must still review" in note for note in result.notes)


# ----- CLI ----------------------------------------------------------------


def test_cli_rights_review_writes_a_record_without_setting_rights(tmp_path, capsys):
    home = tmp_path / "home"
    code = main(
        [
            "--home",
            str(home),
            "rights",
            "review",
            "--domain",
            "rival-b.localhost",
            "--robots",
            str(MOCKS / "rival-b" / "robots.txt"),
            "--terms",
            str(MOCKS / "rival-b" / "terms.html"),
            "--product-prefix",
            "/products/",
        ]
    )
    assert code == 1
    record = json.loads((home / "rights" / "rival-b.localhost.json").read_text(encoding="utf-8"))
    assert record["overall"] == "restricted"
    assert "not set" in record["rights_check_setting"]
    assert "checked_ok" not in json.dumps(record)


def test_cli_rights_review_needs_a_product_prefix(tmp_path, capsys):
    code = main(
        [
            "--home",
            str(tmp_path),
            "rights",
            "review",
            "--domain",
            "x.localhost",
            "--robots",
            str(MOCKS / "rival-b" / "robots.txt"),
            "--terms",
            str(MOCKS / "rival-b" / "terms.html"),
        ]
    )
    assert code == 2
    assert "--product-prefix" in capsys.readouterr().err
