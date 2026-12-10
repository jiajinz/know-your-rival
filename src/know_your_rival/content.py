"""Social, brand, and audience (D6, D7, D8): content items, a versioned codebook, and segment summaries.

Rules:
- Content items come from user-supplied exports or captures. No author, account, or follower fields are
  read. Engagement is a count only.
- Email addresses and phone numbers in item text are removed (reusing the review redaction).
- Style and claim codes are judgments, so codings are `inferred` and cite item IDs.
- Audience segments are drawn at segment level only. A segment is an inferred description of what the
  content addresses, never a profile of any person. Every segment is labelled inferred.
- Patterns need at least MIN_ITEMS items on that side. Fewer are anecdotes.
"""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from statistics import median as _median

from know_your_rival.model import Confidence, Issue, SchemaError, SourceRef
from know_your_rival.parsing import ParseError, parse_count
from know_your_rival.voc import OWN, redact

MIN_ITEMS = 20
CONTENT_COLUMNS: tuple[str, ...] = (
    "owner",
    "item_id",
    "channel",
    "posted_at",
    "content_type",
    "text",
    "engagement",
    "confidence",
    "source_name",
)
CODEBOOK_COLUMNS: tuple[str, ...] = ("codebook_version", "code_id", "code_name", "category", "definition")
CODING_COLUMNS: tuple[str, ...] = ("owner", "item_id", "code_id", "codebook_version", "coder")
_CODE = re.compile(r"^[a-z][a-z0-9_]*$")


class ContentType(StrEnum):
    POST = "post"
    VIDEO = "video"
    STORY = "story"
    IMAGE = "image"
    ARTICLE = "article"
    OTHER = "other"


class Category(StrEnum):
    STYLE = "style"
    CLAIM = "claim"
    AUDIENCE = "audience"


@dataclass(frozen=True, slots=True)
class ContentItem:
    owner: str
    item_id: str
    channel: str
    posted_at: datetime
    content_type: ContentType
    text: str
    engagement: int | None
    confidence: Confidence
    source: SourceRef

    @property
    def key(self) -> tuple[str, str]:
        return (self.owner, self.item_id)


@dataclass(frozen=True, slots=True)
class Code:
    code_id: str
    name: str
    category: Category
    definition: str


@dataclass(frozen=True, slots=True)
class ContentCodebook:
    version: str
    codes: dict[str, Code]


@dataclass(frozen=True, slots=True)
class ContentCoding:
    owner: str
    item_id: str
    code_id: str
    coder: str

    @property
    def key(self) -> tuple[str, str]:
        return (self.owner, self.item_id)


def _check_header(fields: Sequence[str], required: Sequence[str], file_name: str) -> None:
    missing = [column for column in required if column not in fields]
    if missing:
        raise SchemaError(f"{file_name}: missing required columns {missing}")


def read_content(path: str | Path) -> tuple[tuple[ContentItem, ...], tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    items: list[ContentItem] = []
    issues: list[Issue] = []
    seen: set[tuple[str, str]] = set()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], CONTENT_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            item_id = (row.get("item_id") or "").strip()
            try:
                if not owner or not item_id:
                    raise ValueError("owner and item_id are required")
                if (owner, item_id) in seen:
                    raise ValueError(f"item {item_id} appears more than once for {owner}")
                posted = datetime.fromisoformat((row.get("posted_at") or "").strip())
                if posted.tzinfo is None:
                    raise ValueError("posted_at must include a timezone offset")
                content_type = ContentType((row.get("content_type") or "").strip())
                text = redact((row.get("text") or "").strip())
                if not text:
                    raise ValueError("text is required")
                engagement_raw = (row.get("engagement") or "").strip()
                engagement = None
                if engagement_raw:
                    value = parse_count(engagement_raw)
                    if value is None or value < 0:
                        raise ValueError("engagement must be a whole number of zero or more")
                    engagement = int(value)
                confidence = Confidence((row.get("confidence") or "").strip())
                if confidence not in (Confidence.ACTUAL, Confidence.OBSERVED):
                    raise ValueError("content confidence must be actual or observed")
                source_name = (row.get("source_name") or "").strip()
                if not source_name:
                    raise ValueError("source_name is required")
            except (ValueError, ParseError) as exc:
                issues.append(Issue("error", "invalid_content_row", f"row skipped: {exc}", file_name, line))
                continue
            seen.add((owner, item_id))
            items.append(
                ContentItem(
                    owner=owner,
                    item_id=item_id,
                    channel=(row.get("channel") or "").strip(),
                    posted_at=posted,
                    content_type=content_type,
                    text=text,
                    engagement=engagement,
                    confidence=confidence,
                    source=SourceRef(source_name, file_name, (line,)),
                )
            )
    return tuple(items), tuple(issues)


def read_content_codebook(path: str | Path) -> tuple[ContentCodebook, tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    codes: dict[str, Code] = {}
    issues: list[Issue] = []
    versions: set[str] = set()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], CODEBOOK_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            code_id = (row.get("code_id") or "").strip()
            try:
                if not _CODE.match(code_id):
                    raise ValueError(f"code_id {code_id!r} must be snake_case")
                if code_id in codes:
                    raise ValueError(f"code_id {code_id!r} appears more than once")
                version = (row.get("codebook_version") or "").strip()
                if not version:
                    raise ValueError("codebook_version is required")
                definition = (row.get("definition") or "").strip()
                if not definition:
                    raise ValueError("definition is required")
                category = Category((row.get("category") or "").strip())
            except ValueError as exc:
                issues.append(Issue("error", "invalid_codebook_row", f"row skipped: {exc}", file_name, line))
                continue
            versions.add(version)
            codes[code_id] = Code(code_id, (row.get("code_name") or code_id).strip(), category, definition)
    if len(versions) > 1:
        raise SchemaError(f"{file_name}: one codebook file must have one version, found {sorted(versions)}")
    if not versions:
        raise SchemaError(f"{file_name}: the codebook has no codes")
    return ContentCodebook(version=versions.pop(), codes=codes), tuple(issues)


def read_content_codings(
    path: str | Path,
    items: Sequence[ContentItem],
    codebook: ContentCodebook,
) -> tuple[tuple[ContentCoding, ...], tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    known = {item.key for item in items}
    codings: list[ContentCoding] = []
    issues: list[Issue] = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], CODING_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            item_id = (row.get("item_id") or "").strip()
            code_id = (row.get("code_id") or "").strip()
            version = (row.get("codebook_version") or "").strip()
            coder = (row.get("coder") or "").strip()
            try:
                if (owner, item_id) not in known:
                    raise ValueError(f"item {owner}/{item_id} is not in the content file")
                if code_id not in codebook.codes:
                    raise ValueError(f"code {code_id!r} is not in the codebook")
                if version != codebook.version:
                    raise ValueError(f"coded with codebook {version!r}, but the codebook is {codebook.version!r}")
                if not coder:
                    raise ValueError("coder is required")
            except ValueError as exc:
                issues.append(Issue("error", "invalid_coding_row", f"row skipped: {exc}", file_name, line))
                continue
            codings.append(ContentCoding(owner, item_id, code_id, coder))
    return tuple(codings), tuple(issues)


# ----- summaries ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Cadence:
    owner: str
    items: int
    first: date | None
    last: date | None
    per_week: Decimal | None
    type_mix: dict[str, int]
    median_engagement: Decimal | None
    with_engagement: int

    @property
    def sample_ok(self) -> bool:
        return self.items >= MIN_ITEMS


def cadence(items: Sequence[ContentItem], owner: str) -> Cadence:
    mine = sorted((i for i in items if i.owner == owner), key=lambda i: i.posted_at)
    if not mine:
        return Cadence(owner, 0, None, None, None, {}, None, 0)
    first, last = mine[0].posted_at.date(), mine[-1].posted_at.date()
    span_days = (last - first).days + 1
    per_week = None if span_days < 7 else Decimal(len(mine)) / Decimal(span_days) * Decimal(7)
    counted = [i.engagement for i in mine if i.engagement is not None]
    return Cadence(
        owner=owner,
        items=len(mine),
        first=first,
        last=last,
        per_week=per_week,
        type_mix=dict(Counter(str(i.content_type) for i in mine)),
        median_engagement=None if not counted else Decimal(str(_median(counted))),
        with_engagement=len(counted),
    )


@dataclass(frozen=True, slots=True)
class CodeShare:
    code: Code
    item_ids: tuple[str, ...]
    share: Decimal | None


@dataclass(frozen=True, slots=True)
class OwnerCoding:
    owner: str
    items: int
    coded_items: int
    shares: tuple[CodeShare, ...]

    @property
    def coverage(self) -> Decimal | None:
        return None if self.items == 0 else Decimal(self.coded_items) / Decimal(self.items)

    @property
    def sample_ok(self) -> bool:
        return self.items >= MIN_ITEMS


def owner_coding(
    items: Sequence[ContentItem],
    codings: Sequence[ContentCoding],
    codebook: ContentCodebook,
    owner: str,
) -> OwnerCoding:
    mine = {i.key for i in items if i.owner == owner}
    by_code: dict[str, set[str]] = defaultdict(set)
    coded: set[tuple[str, str]] = set()
    for coding in codings:
        if coding.key in mine:
            by_code[coding.code_id].add(coding.item_id)
            coded.add(coding.key)
    shares: list[CodeShare] = []
    for code_id, code in sorted(codebook.codes.items()):
        ids = by_code.get(code_id)
        if not ids:
            continue
        shares.append(
            CodeShare(
                code=code,
                item_ids=tuple(sorted(ids)),
                share=None if not mine else Decimal(len(ids)) / Decimal(len(mine)),
            )
        )
    return OwnerCoding(owner=owner, items=len(mine), coded_items=len(coded), shares=tuple(shares))


def owners_in(items: Sequence[ContentItem]) -> list[str]:
    return sorted({i.owner for i in items}, key=lambda o: (o != OWN, o))
