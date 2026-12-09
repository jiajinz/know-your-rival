"""Evidence store: captured facts, excerpts, and screenshots, plus findings that cite them.

Layout under the store home (outside the repository, chosen by the user):
  kyr.sqlite              metadata: evidence rows, findings, and their links
  evidence/<sha256><ext>  artifacts, content-addressed and made read-only

Rules enforced here:
- An artifact is copied in, hashed, and stored read-only. Its hash is its file name.
- A finding that is not a question must cite at least one existing evidence item.
- A finding's confidence is the weakest label among its evidence (inferred if none).
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from know_your_rival.model import Confidence, Issue

DIMENSION_NAMES: dict[str, str] = {
    "D1": "Sales and traffic",
    "D2": "Products and specifications",
    "D3": "Pricing and promotions",
    "D4": "Customer voice",
    "D5": "Website and workflow",
    "D6": "Social and content",
    "D7": "Brand and style",
    "D8": "Target audience",
    "D9": "Advertising",
    "D10": "Operations signals",
}


class EvidenceError(ValueError):
    """Raised when a request breaks an evidence or finding rule."""


class EvidenceKind(StrEnum):
    STRUCTURED_ROW = "structured_row"
    TEXT_EXCERPT = "text_excerpt"
    REVIEW = "review"
    SCREENSHOT = "screenshot"
    PAGE_SNAPSHOT = "page_snapshot"
    WORKFLOW_TRACE = "workflow_trace"
    SOCIAL_POST = "social_post"
    AD_CREATIVE = "ad_creative"
    POLICY_TEXT = "policy_text"
    USER_NOTE = "user_note"


class CaptureMethod(StrEnum):
    EXPORT = "export"
    USER_ENTRY = "user_entry"
    AGENT_CAPTURE = "agent_capture"
    API = "api"


class RightsStatus(StrEnum):
    CHECKED_OK = "checked_ok"
    USER_ASSERTED = "user_asserted"
    UNKNOWN = "unknown"


class FindingType(StrEnum):
    STRENGTH_OWN = "strength_own"
    STRENGTH_PEER = "strength_peer"
    GAP = "gap"
    OPPORTUNITY = "opportunity"
    RISK = "risk"
    QUESTION = "question"


# Higher rank = stronger label. A derived finding takes the weakest label of its evidence.
_RANK: dict[Confidence, int] = {
    Confidence.ACTUAL: 3,
    Confidence.OBSERVED: 2,
    Confidence.ESTIMATED: 1,
    Confidence.INFERRED: 0,
}


def weakest(labels: Sequence[Confidence]) -> Confidence:
    if not labels:
        return Confidence.INFERRED
    return min(labels, key=lambda label: _RANK[label])


def evidence_id(number: int) -> str:
    return f"EV-{number:06d}"


def finding_id(number: int) -> str:
    return f"FND-{number:06d}"


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    number: int
    kind: EvidenceKind
    subject: str
    site: str
    url: str | None
    captured_at: datetime
    capture_method: CaptureMethod
    content_sha256: str
    artifact_path: str
    rights_status: RightsStatus
    dimensions: tuple[str, ...]
    confidence: Confidence
    pii_flag: bool
    notes: str

    @property
    def id(self) -> str:
        return evidence_id(self.number)


@dataclass(frozen=True, slots=True)
class FindingItem:
    number: int
    dimension: str
    type: FindingType
    statement: str
    confidence: Confidence
    reviewed_by_user: bool
    evidence_numbers: tuple[int, ...]

    @property
    def id(self) -> str:
        return finding_id(self.number)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    subject TEXT NOT NULL,
    site TEXT NOT NULL,
    url TEXT,
    captured_at TEXT NOT NULL,
    capture_method TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    rights_status TEXT NOT NULL,
    dimensions TEXT NOT NULL,
    confidence TEXT NOT NULL,
    pii_flag INTEGER NOT NULL,
    notes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dimension TEXT NOT NULL,
    type TEXT NOT NULL,
    statement TEXT NOT NULL,
    confidence TEXT NOT NULL,
    reviewed_by_user INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS finding_evidence (
    finding_id INTEGER NOT NULL REFERENCES findings(id),
    evidence_id INTEGER NOT NULL REFERENCES evidence(id),
    PRIMARY KEY (finding_id, evidence_id)
);
"""


class EvidenceStore:
    def __init__(self, home: str | Path) -> None:
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.evidence_dir = self.home / "evidence"
        self.evidence_dir.mkdir(exist_ok=True)
        self._conn = sqlite3.connect(self.home / "kyr.sqlite")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> EvidenceStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ----- evidence -------------------------------------------------------

    def add_evidence(
        self,
        *,
        kind: EvidenceKind,
        subject: str,
        site: str,
        captured_at: datetime,
        capture_method: CaptureMethod,
        rights_status: RightsStatus,
        dimensions: Sequence[str],
        confidence: Confidence,
        source_file: str | Path | None = None,
        text: str | None = None,
        url: str | None = None,
        pii_flag: bool = False,
        notes: str = "",
    ) -> EvidenceItem:
        if (source_file is None) == (text is None):
            raise EvidenceError("give exactly one of source_file or text")
        if not subject.strip() or not site.strip():
            raise EvidenceError("subject and site are required")
        if captured_at.tzinfo is None:
            raise EvidenceError("captured_at must include a timezone offset, for example 2026-03-02T10:00:00+00:00")
        dims = tuple(dict.fromkeys(dimensions))
        if not dims:
            raise EvidenceError("at least one dimension (D1 to D10) is required")
        unknown_dims = [dim for dim in dims if dim not in DIMENSION_NAMES]
        if unknown_dims:
            raise EvidenceError(f"unknown dimension(s): {unknown_dims}")
        if confidence is Confidence.INFERRED:
            raise EvidenceError("evidence cannot be inferred; inferred labels belong to findings")

        if source_file is not None:
            source = Path(source_file)
            if not source.is_file():
                raise EvidenceError(f"file not found: {source}")
            payload = source.read_bytes()
            suffix = source.suffix.lower() or ".bin"
        else:
            assert text is not None
            payload = text.encode("utf-8")
            suffix = ".txt"

        digest = hashlib.sha256(payload).hexdigest()
        artifact = self.evidence_dir / f"{digest}{suffix}"
        if not artifact.exists():
            artifact.write_bytes(payload)
        artifact.chmod(0o444)

        cursor = self._conn.execute(
            "INSERT INTO evidence (kind, subject, site, url, captured_at, capture_method, content_sha256, "
            "artifact_path, rights_status, dimensions, confidence, pii_flag, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                kind.value,
                subject.strip(),
                site.strip(),
                url,
                captured_at.isoformat(),
                capture_method.value,
                digest,
                str(artifact.relative_to(self.home)),
                rights_status.value,
                ",".join(dims),
                confidence.value,
                int(pii_flag),
                notes,
            ),
        )
        self._conn.commit()
        return self.get_evidence(int(cursor.lastrowid or 0))

    def get_evidence(self, number: int) -> EvidenceItem:
        row = self._conn.execute("SELECT * FROM evidence WHERE id = ?", (number,)).fetchone()
        if row is None:
            raise EvidenceError(f"{evidence_id(number)} does not exist")
        return _evidence_from_row(row)

    def list_evidence(self) -> list[EvidenceItem]:
        rows = self._conn.execute("SELECT * FROM evidence ORDER BY id").fetchall()
        return [_evidence_from_row(row) for row in rows]

    def validate_evidence(self) -> list[Issue]:
        """Check every artifact: present, unchanged (hash matches), and read-only."""
        issues: list[Issue] = []
        for item in self.list_evidence():
            path = self.home / item.artifact_path
            if not path.is_file():
                issues.append(Issue("error", "artifact_missing", f"{item.id}: artifact is missing", item.artifact_path))
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != item.content_sha256:
                issues.append(
                    Issue(
                        "error",
                        "artifact_changed",
                        f"{item.id}: artifact no longer matches its hash",
                        item.artifact_path,
                    )
                )
            if path.stat().st_mode & 0o222:
                issues.append(
                    Issue(
                        "warning",
                        "artifact_writable",
                        f"{item.id}: artifact is writable; it should be read-only",
                        item.artifact_path,
                    )
                )
        return issues

    # ----- findings -------------------------------------------------------

    def add_finding(
        self,
        *,
        dimension: str,
        type: FindingType,
        statement: str,
        evidence_numbers: Sequence[int] = (),
    ) -> FindingItem:
        if dimension not in DIMENSION_NAMES:
            raise EvidenceError(f"unknown dimension {dimension!r}")
        if not statement.strip():
            raise EvidenceError("statement is required")
        numbers = tuple(dict.fromkeys(evidence_numbers))
        if type is not FindingType.QUESTION and not numbers:
            raise EvidenceError(
                "a finding must cite at least one evidence item; without evidence it can only be recorded as a question"
            )
        evidence = [self.get_evidence(number) for number in numbers]
        confidence = weakest([item.confidence for item in evidence])

        cursor = self._conn.execute(
            "INSERT INTO findings (dimension, type, statement, confidence, reviewed_by_user) VALUES (?, ?, ?, ?, 0)",
            (dimension, type.value, statement.strip(), confidence.value),
        )
        new_id = int(cursor.lastrowid or 0)
        self._conn.executemany(
            "INSERT INTO finding_evidence (finding_id, evidence_id) VALUES (?, ?)",
            [(new_id, number) for number in numbers],
        )
        self._conn.commit()
        return self.get_finding(new_id)

    def get_finding(self, number: int) -> FindingItem:
        row = self._conn.execute("SELECT * FROM findings WHERE id = ?", (number,)).fetchone()
        if row is None:
            raise EvidenceError(f"{finding_id(number)} does not exist")
        links = self._conn.execute(
            "SELECT evidence_id FROM finding_evidence WHERE finding_id = ? ORDER BY evidence_id", (number,)
        ).fetchall()
        return FindingItem(
            number=row[0],
            dimension=row[1],
            type=FindingType(row[2]),
            statement=row[3],
            confidence=Confidence(row[4]),
            reviewed_by_user=bool(row[5]),
            evidence_numbers=tuple(link[0] for link in links),
        )

    def list_findings(self) -> list[FindingItem]:
        ids = self._conn.execute("SELECT id FROM findings ORDER BY id").fetchall()
        return [self.get_finding(row[0]) for row in ids]

    def set_reviewed(self, number: int, reviewed: bool) -> FindingItem:
        self.get_finding(number)
        self._conn.execute("UPDATE findings SET reviewed_by_user = ? WHERE id = ?", (int(reviewed), number))
        self._conn.commit()
        return self.get_finding(number)


def _evidence_from_row(row: tuple[Any, ...]) -> EvidenceItem:
    return EvidenceItem(
        number=int(row[0]),
        kind=EvidenceKind(row[1]),
        subject=str(row[2]),
        site=str(row[3]),
        url=None if row[4] is None else str(row[4]),
        captured_at=datetime.fromisoformat(str(row[5])),
        capture_method=CaptureMethod(row[6]),
        content_sha256=str(row[7]),
        artifact_path=str(row[8]),
        rights_status=RightsStatus(row[9]),
        dimensions=tuple(str(row[10]).split(",")),
        confidence=Confidence(row[11]),
        pii_flag=bool(row[12]),
        notes=str(row[13]),
    )


def default_home() -> Path:
    """Location of the store when --home is not given: $KYR_HOME, or ~/.know-your-rival."""
    configured = os.environ.get("KYR_HOME")
    return Path(configured) if configured else Path.home() / ".know-your-rival"
