import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from know_your_rival.cli import main
from know_your_rival.evidence import (
    CaptureMethod,
    EvidenceError,
    EvidenceKind,
    EvidenceStore,
    FindingType,
    RightsStatus,
    weakest,
)
from know_your_rival.evidence_report import render_findings
from know_your_rival.model import Confidence

WHEN = datetime(2026, 3, 2, 10, 0, tzinfo=timezone.utc)
SRC = Path(__file__).parent.parent / "src" / "know_your_rival"


@pytest.fixture
def store(tmp_path):
    with EvidenceStore(tmp_path / "home") as s:
        yield s


def add_text(store, text="Checkout asks for an account.", *, confidence=Confidence.OBSERVED, dims=("D5",), pii=False):
    return store.add_evidence(
        kind=EvidenceKind.PAGE_SNAPSHOT,
        subject="own",
        site="example-store.com",
        captured_at=WHEN,
        capture_method=CaptureMethod.USER_ENTRY,
        rights_status=RightsStatus.USER_ASSERTED,
        dimensions=list(dims),
        confidence=confidence,
        text=text,
        pii_flag=pii,
    )


# ----- evidence store -----------------------------------------------------


def test_text_evidence_is_hashed_and_stored_read_only(store):
    item = add_text(store)
    expected = hashlib.sha256(b"Checkout asks for an account.").hexdigest()
    assert item.content_sha256 == expected
    artifact = store.home / item.artifact_path
    assert artifact.name == f"{expected}.txt"
    assert artifact.read_bytes() == b"Checkout asks for an account."
    assert artifact.stat().st_mode & 0o222 == 0
    assert item.id == "EV-000001"


def test_identical_content_shares_one_artifact(store):
    first = add_text(store, "same text")
    second = add_text(store, "same text")
    assert first.artifact_path == second.artifact_path
    assert first.id != second.id


def test_file_evidence_is_copied_in(store, tmp_path):
    source = tmp_path / "shot.png"
    source.write_bytes(b"\x89PNG fake bytes")
    item = store.add_evidence(
        kind=EvidenceKind.SCREENSHOT,
        subject="peer-a",
        site="peer-a.example",
        captured_at=WHEN,
        capture_method=CaptureMethod.USER_ENTRY,
        rights_status=RightsStatus.UNKNOWN,
        dimensions=["D5"],
        confidence=Confidence.OBSERVED,
        source_file=source,
    )
    assert item.artifact_path.endswith(".png")
    assert (store.home / item.artifact_path).read_bytes() == b"\x89PNG fake bytes"


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"text": None}, "exactly one"),
        ({"captured_at": datetime(2026, 3, 2, 10, 0)}, "timezone"),
        ({"dimensions": ["D99"]}, "unknown dimension"),
        ({"dimensions": []}, "at least one dimension"),
        ({"confidence": Confidence.INFERRED}, "cannot be inferred"),
        ({"subject": " "}, "subject and site"),
    ],
)
def test_evidence_rules_reject_bad_input(store, overrides, message):
    kwargs = dict(
        kind=EvidenceKind.USER_NOTE,
        subject="own",
        site="example-store.com",
        captured_at=WHEN,
        capture_method=CaptureMethod.USER_ENTRY,
        rights_status=RightsStatus.UNKNOWN,
        dimensions=["D5"],
        confidence=Confidence.OBSERVED,
        text="note",
    )
    kwargs.update(overrides)
    with pytest.raises(EvidenceError, match=message):
        store.add_evidence(**kwargs)


def test_missing_source_file_is_rejected(store, tmp_path):
    with pytest.raises(EvidenceError, match="file not found"):
        store.add_evidence(
            kind=EvidenceKind.SCREENSHOT,
            subject="own",
            site="x.example",
            captured_at=WHEN,
            capture_method=CaptureMethod.USER_ENTRY,
            rights_status=RightsStatus.UNKNOWN,
            dimensions=["D5"],
            confidence=Confidence.OBSERVED,
            source_file=tmp_path / "missing.png",
        )


def test_validate_passes_on_untouched_store(store):
    add_text(store)
    assert store.validate_evidence() == []


def test_validate_detects_a_changed_artifact(store):
    item = add_text(store, "original")
    artifact = store.home / item.artifact_path
    artifact.chmod(0o644)
    artifact.write_bytes(b"tampered")
    codes = {issue.code for issue in store.validate_evidence()}
    assert "artifact_changed" in codes


def test_validate_detects_a_missing_artifact(store):
    item = add_text(store, "will vanish")
    (store.home / item.artifact_path).chmod(0o644)
    (store.home / item.artifact_path).unlink()
    codes = {issue.code for issue in store.validate_evidence()}
    assert codes == {"artifact_missing"}


# ----- findings -----------------------------------------------------------


def test_finding_without_evidence_is_refused_unless_question(store):
    with pytest.raises(EvidenceError, match="must cite at least one evidence item"):
        store.add_finding(dimension="D4", type=FindingType.GAP, statement="Bad")
    question = store.add_finding(dimension="D4", type=FindingType.QUESTION, statement="Why?")
    assert question.evidence_numbers == ()
    assert question.confidence is Confidence.INFERRED


def test_finding_must_cite_existing_evidence(store):
    with pytest.raises(EvidenceError, match="does not exist"):
        store.add_finding(dimension="D5", type=FindingType.GAP, statement="x", evidence_numbers=[42])


def test_finding_takes_the_weakest_evidence_label(store):
    strong = add_text(store, "a", confidence=Confidence.ACTUAL)
    weak = add_text(store, "b", confidence=Confidence.ESTIMATED)
    finding = store.add_finding(
        dimension="D1",
        type=FindingType.STRENGTH_OWN,
        statement="Our conversion is higher.",
        evidence_numbers=[strong.number, weak.number],
    )
    assert finding.confidence is Confidence.ESTIMATED


def test_weakest_ordering():
    assert weakest([Confidence.ACTUAL, Confidence.OBSERVED]) is Confidence.OBSERVED
    assert weakest([Confidence.OBSERVED, Confidence.INFERRED]) is Confidence.INFERRED
    assert weakest([]) is Confidence.INFERRED


def test_review_flag_can_be_set_and_undone(store):
    item = add_text(store)
    finding = store.add_finding(
        dimension="D5", type=FindingType.GAP, statement="Account wall.", evidence_numbers=[item.number]
    )
    assert finding.reviewed_by_user is False
    assert store.set_reviewed(finding.number, True).reviewed_by_user is True
    assert store.set_reviewed(finding.number, False).reviewed_by_user is False


def test_unknown_dimension_for_finding_is_refused(store):
    with pytest.raises(EvidenceError, match="unknown dimension"):
        store.add_finding(dimension="D42", type=FindingType.QUESTION, statement="x")


# ----- report -------------------------------------------------------------


def test_report_has_every_dimension_and_an_evidence_index(store):
    item = add_text(store)
    store.add_finding(dimension="D5", type=FindingType.GAP, statement="Account wall.", evidence_numbers=[item.number])
    store.add_finding(dimension="D4", type=FindingType.QUESTION, statement="Why the delays?")
    text = render_findings(store)
    for dim in ("## D1 Sales and traffic", "## D10 Operations signals"):
        assert dim in text
    assert "### Gaps" in text and "FND-000001" in text
    assert "### Questions to check" in text and "no evidence cited (question)" in text
    assert "not yet reviewed" in text
    assert "## Evidence index" in text and "EV-000001" in text
    assert "Findings are follow-up material, not verdicts." in text


def test_report_marks_personal_data_items(store):
    add_text(store, "Jane wrote this", pii=True)
    assert "handle with care" in render_findings(store)


# ----- CLI ----------------------------------------------------------------


def run(home, *args):
    return main(["--home", str(home), *args])


def test_cli_end_to_end_evidence_and_findings(tmp_path, capsys):
    home = tmp_path / "home"
    assert (
        run(
            home,
            "evidence",
            "add",
            "--kind",
            "page_snapshot",
            "--subject",
            "own",
            "--site",
            "example-store.com",
            "--captured-at",
            "2026-03-02T10:00:00+00:00",
            "--dimensions",
            "d5",
            "--text",
            "Checkout asks for an account.",
        )
        == 0
    )
    assert (
        run(
            home,
            "finding",
            "add",
            "--dimension",
            "D5",
            "--type",
            "gap",
            "--statement",
            "Account wall at checkout.",
            "--evidence",
            "EV-000001",
        )
        == 0
    )
    assert (
        run(
            home,
            "finding",
            "add",
            "--dimension",
            "D4",
            "--type",
            "question",
            "--statement",
            "Do delays drive low ratings?",
        )
        == 0
    )
    out = tmp_path / "findings.md"
    assert run(home, "finding", "report", "--out", str(out)) == 0
    text = out.read_text(encoding="utf-8")
    assert "FND-000001" in text and "EV-000001" in text
    assert run(home, "evidence", "validate") == 0
    capsys.readouterr()


def test_cli_refuses_finding_without_evidence(tmp_path, capsys):
    code = run(tmp_path / "home", "finding", "add", "--dimension", "D5", "--type", "gap", "--statement", "x")
    assert code == 2
    assert "must cite at least one evidence item" in capsys.readouterr().err


def test_cli_rejects_naive_datetime(tmp_path, capsys):
    code = run(
        tmp_path / "home",
        "evidence",
        "add",
        "--kind",
        "user_note",
        "--subject",
        "own",
        "--site",
        "x",
        "--captured-at",
        "2026-03-02T10:00:00",
        "--dimensions",
        "D5",
        "--text",
        "t",
    )
    assert code == 2
    assert "timezone offset" in capsys.readouterr().err


def test_cli_validate_exits_one_on_tampering(tmp_path, capsys):
    home = tmp_path / "home"
    run(
        home,
        "evidence",
        "add",
        "--kind",
        "user_note",
        "--subject",
        "own",
        "--site",
        "x",
        "--captured-at",
        "2026-03-02T10:00:00+00:00",
        "--dimensions",
        "D5",
        "--text",
        "original",
    )
    with EvidenceStore(home) as store:
        artifact = store.home / store.list_evidence()[0].artifact_path
    artifact.chmod(0o644)
    artifact.write_bytes(b"changed")
    assert run(home, "evidence", "validate") == 1
    assert "artifact_changed" in capsys.readouterr().out


# ----- core isolation -----------------------------------------------------

FORBIDDEN = re.compile(
    r"^\s*(import|from)\s+(socket|ssl|requests|httpx|aiohttp|urllib3|urllib\.request|http\.client)\b",
    re.MULTILINE,
)  # urllib.parse is string handling only and is allowed


def test_core_imports_no_network_libraries():
    offenders = []
    for path in SRC.rglob("*.py"):
        if FORBIDDEN.search(path.read_text(encoding="utf-8")):
            offenders.append(str(path.relative_to(SRC)))
    assert offenders == []
