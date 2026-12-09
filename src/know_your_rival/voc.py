"""Customer voice (D4): reviews, a versioned codebook, theme codings, and sample-aware summaries.

Privacy rules applied on read:
- Reviewer names and handles are never read. The reviewer column, if present, is ignored.
- Email addresses and phone-like numbers in review text are replaced with markers.
- Report excerpts are short and truncated.

Judgment rules:
- Theme codings are judgments, so they carry the label `inferred`. Each coding cites a review ID.
- The codebook has a version. A coding whose version differs from the codebook is refused.
- Patterns are reported only when a side has at least MIN_REVIEWS reviews. Fewer are anecdotes.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from know_your_rival.model import Confidence, Issue, SchemaError, SourceRef
from know_your_rival.parsing import ParseError, parse_decimal

MIN_REVIEWS = 30
EXCERPT_CHARS = 160
OWN = "own"

REVIEW_COLUMNS: tuple[str, ...] = (
    "owner",
    "review_id",
    "product_id",
    "rating",
    "review_date",
    "title",
    "body",
    "site",
    "confidence",
    "source_name",
)
CODEBOOK_COLUMNS: tuple[str, ...] = ("codebook_version", "theme_code", "theme_name", "polarity", "definition")
CODING_COLUMNS: tuple[str, ...] = ("owner", "review_id", "theme_code", "sentiment", "codebook_version", "coder")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_CODE = re.compile(r"^[a-z][a-z0-9_]*$")


class Polarity(StrEnum):
    PRAISE = "praise"
    COMPLAINT = "complaint"
    QUESTION = "question"
    NEUTRAL = "neutral"


class Sentiment(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"


@dataclass(frozen=True, slots=True)
class Review:
    owner: str
    review_id: str
    product_id: str
    rating: int
    review_date: date
    title: str
    body: str
    site: str
    confidence: Confidence
    source: SourceRef

    @property
    def key(self) -> tuple[str, str]:
        return (self.owner, self.review_id)

    def excerpt(self) -> str:
        text = self.body if len(self.body) <= EXCERPT_CHARS else self.body[: EXCERPT_CHARS - 1].rstrip() + "…"
        return text


def redact(text: str) -> str:
    """Replace email addresses and phone-like numbers. Returns the cleaned text."""
    cleaned = _EMAIL.sub("[email removed]", text)
    return _PHONE.sub("[phone removed]", cleaned)


def _check_header(fields: Sequence[str], required: Sequence[str], file_name: str) -> None:
    missing = [column for column in required if column not in fields]
    if missing:
        raise SchemaError(f"{file_name}: missing required columns {missing}")


def read_reviews(path: str | Path) -> tuple[tuple[Review, ...], tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    reviews: list[Review] = []
    issues: list[Issue] = []
    seen: set[tuple[str, str]] = set()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], REVIEW_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            review_id = (row.get("review_id") or "").strip()
            try:
                if not owner or not review_id:
                    raise ValueError("owner and review_id are required")
                if (owner, review_id) in seen:
                    raise ValueError(f"review {review_id} appears more than once for {owner}")
                rating_value = parse_decimal((row.get("rating") or "").strip())
                if (
                    rating_value is None
                    or rating_value != rating_value.to_integral_value()
                    or not 1 <= rating_value <= 5
                ):
                    raise ValueError("rating must be a whole number from 1 to 5")
                review_date = date.fromisoformat((row.get("review_date") or "").strip())
                body = redact((row.get("body") or "").strip())
                if not body:
                    raise ValueError("body is required")
                confidence = Confidence((row.get("confidence") or "").strip())
                if confidence not in (Confidence.ACTUAL, Confidence.OBSERVED):
                    raise ValueError("review confidence must be actual or observed")
                source_name = (row.get("source_name") or "").strip()
                if not source_name:
                    raise ValueError("source_name is required")
            except (ValueError, ParseError) as exc:
                issues.append(Issue("error", "invalid_review_row", f"row skipped: {exc}", file_name, line))
                continue
            seen.add((owner, review_id))
            reviews.append(
                Review(
                    owner=owner,
                    review_id=review_id,
                    product_id=(row.get("product_id") or "").strip(),
                    rating=int(rating_value),
                    review_date=review_date,
                    title=redact((row.get("title") or "").strip()),
                    body=body,
                    site=(row.get("site") or "").strip(),
                    confidence=confidence,
                    source=SourceRef(source_name, file_name, (line,)),
                )
            )
    return tuple(reviews), tuple(issues)


@dataclass(frozen=True, slots=True)
class Theme:
    code: str
    name: str
    polarity: Polarity
    definition: str


@dataclass(frozen=True, slots=True)
class Codebook:
    version: str
    themes: dict[str, Theme]


def read_codebook(path: str | Path) -> tuple[Codebook, tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    themes: dict[str, Theme] = {}
    issues: list[Issue] = []
    versions: set[str] = set()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], CODEBOOK_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            code = (row.get("theme_code") or "").strip()
            try:
                if not _CODE.match(code):
                    raise ValueError(f"theme_code {code!r} must be snake_case")
                if code in themes:
                    raise ValueError(f"theme_code {code!r} appears more than once")
                version = (row.get("codebook_version") or "").strip()
                if not version:
                    raise ValueError("codebook_version is required")
                definition = (row.get("definition") or "").strip()
                if not definition:
                    raise ValueError("definition is required")
                polarity = Polarity((row.get("polarity") or "").strip())
            except ValueError as exc:
                issues.append(Issue("error", "invalid_codebook_row", f"row skipped: {exc}", file_name, line))
                continue
            versions.add(version)
            themes[code] = Theme(
                code=code,
                name=(row.get("theme_name") or code).strip(),
                polarity=polarity,
                definition=definition,
            )
    if len(versions) > 1:
        raise SchemaError(f"{file_name}: one codebook file must have one version, found {sorted(versions)}")
    if not versions:
        raise SchemaError(f"{file_name}: the codebook has no themes")
    return Codebook(version=versions.pop(), themes=themes), tuple(issues)


@dataclass(frozen=True, slots=True)
class Coding:
    owner: str
    review_id: str
    theme_code: str
    sentiment: Sentiment
    codebook_version: str
    coder: str
    source: SourceRef

    @property
    def key(self) -> tuple[str, str]:
        return (self.owner, self.review_id)


def read_codings(
    path: str | Path,
    reviews: Sequence[Review],
    codebook: Codebook,
) -> tuple[tuple[Coding, ...], tuple[Issue, ...]]:
    path = Path(path)
    file_name = path.name
    known = {review.key for review in reviews}
    codings: list[Coding] = []
    issues: list[Issue] = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        _check_header(reader.fieldnames or [], CODING_COLUMNS, file_name)
        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            review_id = (row.get("review_id") or "").strip()
            theme = (row.get("theme_code") or "").strip()
            version = (row.get("codebook_version") or "").strip()
            try:
                if (owner, review_id) not in known:
                    raise ValueError(f"review {owner}/{review_id} is not in the reviews file")
                if theme not in codebook.themes:
                    raise ValueError(f"theme {theme!r} is not in the codebook")
                if version != codebook.version:
                    raise ValueError(f"coded with codebook {version!r}, but the codebook is {codebook.version!r}")
                sentiment = Sentiment((row.get("sentiment") or "").strip())
                coder = (row.get("coder") or "").strip()
                if not coder:
                    raise ValueError("coder is required (for example claude-skill or a name)")
            except ValueError as exc:
                issues.append(Issue("error", "invalid_coding_row", f"row skipped: {exc}", file_name, line))
                continue
            codings.append(
                Coding(
                    owner=owner,
                    review_id=review_id,
                    theme_code=theme,
                    sentiment=sentiment,
                    codebook_version=version,
                    coder=coder,
                    source=SourceRef("voc_coding", file_name, (line,)),
                )
            )
    return tuple(codings), tuple(issues)


# ----- summaries ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RatingSummary:
    owner: str
    count: int
    counts: dict[int, int]
    mean: Decimal | None
    low_share: Decimal | None

    @property
    def sample_ok(self) -> bool:
        return self.count >= MIN_REVIEWS


def rating_summary(reviews: Sequence[Review], owner: str) -> RatingSummary:
    mine = [r for r in reviews if r.owner == owner]
    counts = {star: sum(1 for r in mine if r.rating == star) for star in range(1, 6)}
    n = len(mine)
    if n == 0:
        return RatingSummary(owner, 0, counts, None, None)
    total = sum(r.rating for r in mine)
    low = counts[1] + counts[2]
    return RatingSummary(
        owner=owner,
        count=n,
        counts=counts,
        mean=Decimal(total) / Decimal(n),
        low_share=Decimal(low) / Decimal(n),
    )


@dataclass(frozen=True, slots=True)
class ThemeSummary:
    theme: Theme
    review_ids: tuple[str, ...]
    share: Decimal | None
    positive: int
    negative: int
    neutral: int


@dataclass(frozen=True, slots=True)
class OwnerVoice:
    owner: str
    review_count: int
    coded_count: int
    themes: tuple[ThemeSummary, ...]

    @property
    def coverage(self) -> Decimal | None:
        return None if self.review_count == 0 else Decimal(self.coded_count) / Decimal(self.review_count)

    @property
    def sample_ok(self) -> bool:
        return self.review_count >= MIN_REVIEWS


def owner_voice(reviews: Sequence[Review], codings: Sequence[Coding], codebook: Codebook, owner: str) -> OwnerVoice:
    mine = [r for r in reviews if r.owner == owner]
    mine_keys = {r.key for r in mine}
    coded_keys = {c.key for c in codings if c.key in mine_keys}
    by_theme: dict[str, list[Coding]] = defaultdict(list)
    for coding in codings:
        if coding.key in mine_keys:
            by_theme[coding.theme_code].append(coding)

    summaries: list[ThemeSummary] = []
    for code, theme in sorted(codebook.themes.items()):
        items = by_theme.get(code, [])
        review_ids = tuple(sorted({c.review_id for c in items}))
        if not items:
            continue
        share = None if len(mine) == 0 else Decimal(len(review_ids)) / Decimal(len(mine))
        summaries.append(
            ThemeSummary(
                theme=theme,
                review_ids=review_ids,
                share=share,
                positive=sum(1 for c in items if c.sentiment is Sentiment.POSITIVE),
                negative=sum(1 for c in items if c.sentiment is Sentiment.NEGATIVE),
                neutral=sum(1 for c in items if c.sentiment is Sentiment.NEUTRAL),
            )
        )
    return OwnerVoice(owner=owner, review_count=len(mine), coded_count=len(coded_keys), themes=tuple(summaries))
