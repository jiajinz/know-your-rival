"""Product attributes (D2): reading a catalog, suggesting matches, and comparing specifications.

A catalog is long-format CSV: one row per attribute of one product. Own products use owner
"own"; each competitor uses its own owner identifier.

Matching never confirms anything. It proposes candidates with a score and the reasons for it.
A candidate becomes a comparison only when a human lists it as confirmed in the match file.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from know_your_rival.matching import MatchStatus, ProductMatch
from know_your_rival.model import Confidence, Issue, SchemaError, SourceRef
from know_your_rival.parsing import ParseError, parse_decimal

OWN = "own"
COLUMNS: tuple[str, ...] = (
    "owner",
    "product_id",
    "title",
    "attribute",
    "value",
    "value_type",
    "confidence",
    "source_name",
    "captured_at",
)
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_STOPWORDS = frozenset({"the", "a", "an", "and", "of", "for", "with", "by", "in", "to", "set", "pack"})
MIN_COMMON_ATTRIBUTES = 2
SUGGESTION_THRESHOLD = 0.6


class ValueType(StrEnum):
    TEXT = "text"
    NUMBER = "number"


@dataclass(frozen=True, slots=True)
class ProductAttribute:
    owner: str
    product_id: str
    title: str
    name: str
    text: str
    number: Decimal | None
    value_type: ValueType
    confidence: Confidence
    source: SourceRef
    captured_at: date

    def same_as(self, other: ProductAttribute) -> bool:
        if self.value_type is ValueType.NUMBER and other.value_type is ValueType.NUMBER:
            return self.number == other.number
        return _normalize(self.text) == _normalize(other.text)


@dataclass(frozen=True, slots=True)
class Product:
    owner: str
    product_id: str
    title: str
    attributes: dict[str, ProductAttribute] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CatalogReadResult:
    products: tuple[Product, ...]
    issues: tuple[Issue, ...]


def _normalize(text: str) -> str:
    return " ".join(text.strip().casefold().split())


def read_catalog(path: str | Path) -> CatalogReadResult:
    path = Path(path)
    file_name = path.name
    issues: list[Issue] = []
    grouped: dict[tuple[str, str], Product] = {}

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        missing = [column for column in COLUMNS if column not in fields]
        if missing:
            raise SchemaError(f"{file_name}: missing required columns {missing}")

        for row in reader:
            line = reader.line_num
            owner = (row.get("owner") or "").strip()
            product_id = (row.get("product_id") or "").strip()
            name = (row.get("attribute") or "").strip().lower()
            raw_value = (row.get("value") or "").strip()
            if not owner or not product_id:
                issues.append(
                    Issue(
                        "error",
                        "invalid_catalog_row",
                        "owner and product_id are required; row skipped",
                        file_name,
                        line,
                    )
                )
                continue
            if not _NAME.match(name):
                issues.append(
                    Issue(
                        "error",
                        "invalid_catalog_row",
                        f"attribute name {name!r} must be snake_case; row skipped",
                        file_name,
                        line,
                    )
                )
                continue
            if raw_value == "":
                issues.append(
                    Issue("info", "blank_attribute", f"{product_id} / {name}: blank, not recorded", file_name, line)
                )
                continue
            try:
                value_type = ValueType((row.get("value_type") or "").strip())
                confidence = Confidence((row.get("confidence") or "").strip())
                captured = date.fromisoformat((row.get("captured_at") or "").strip())
                number = parse_decimal(raw_value) if value_type is ValueType.NUMBER else None
                if value_type is ValueType.NUMBER and number is None:
                    raise ParseError("number attribute has no value")
                if confidence not in (Confidence.ACTUAL, Confidence.OBSERVED):
                    raise ValueError("catalog confidence must be actual or observed")
                source_name = (row.get("source_name") or "").strip()
                if not source_name:
                    raise ValueError("source_name is required")
            except (ValueError, ParseError) as exc:
                issues.append(Issue("error", "invalid_catalog_row", f"row skipped: {exc}", file_name, line))
                continue

            attribute = ProductAttribute(
                owner=owner,
                product_id=product_id,
                title=(row.get("title") or "").strip(),
                name=name,
                text=raw_value,
                number=number,
                value_type=value_type,
                confidence=confidence,
                source=SourceRef(source_name, file_name, (line,)),
                captured_at=captured,
            )
            key = (owner, product_id)
            product = grouped.get(key)
            if product is None:
                product = Product(owner=owner, product_id=product_id, title=attribute.title)
                grouped[key] = product
            if name in product.attributes:
                issues.append(
                    Issue(
                        "error", "duplicate_attribute", f"{product_id} / {name} appears more than once", file_name, line
                    )
                )
                continue
            product.attributes[name] = attribute

    return CatalogReadResult(products=tuple(grouped.values()), issues=tuple(issues))


def _tokens(title: str) -> set[str]:
    # Letters and digits are split, so "350ml" and "350 ml" give the same tokens.
    return {token for token in re.findall(r"[a-z]+|\d+", title.casefold()) if token not in _STOPWORDS}


def _title_overlap(first: str, second: str) -> float:
    a, b = _tokens(first), _tokens(second)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass(frozen=True, slots=True)
class Suggestion:
    own: Product
    peer: Product
    score: float
    shared: tuple[str, ...]
    differing: tuple[str, ...]

    def as_match(self) -> ProductMatch:
        note = (
            f"score {self.score:.2f}; {len(self.shared)} shared attribute(s), "
            f"{len(self.differing)} differing ({', '.join(self.differing) or 'none'}). Needs confirmation."
        )
        return ProductMatch(
            self.own.product_id, self.peer.product_id, MatchStatus.CANDIDATE, "attribute similarity", note
        )


def suggest_matches(own: Sequence[Product], peers: Sequence[Product]) -> list[Suggestion]:
    """Propose candidate pairs. Needs at least two comparable attributes and a score of 0.6 or more."""
    suggestions: list[Suggestion] = []
    for product in own:
        for peer in peers:
            common = sorted(set(product.attributes) & set(peer.attributes))
            if len(common) < MIN_COMMON_ATTRIBUTES:
                continue
            shared = tuple(n for n in common if product.attributes[n].same_as(peer.attributes[n]))
            differing = tuple(n for n in common if n not in shared)
            attribute_score = len(shared) / len(common)
            score = round(0.5 * _title_overlap(product.title, peer.title) + 0.5 * attribute_score, 4)
            if score >= SUGGESTION_THRESHOLD:
                suggestions.append(Suggestion(product, peer, score, shared, differing))
    suggestions.sort(key=lambda s: (-s.score, s.own.product_id, s.peer.product_id))
    return suggestions


class RelationKind(StrEnum):
    SAME = "same"
    DIFFERENT = "different"
    OWN_ONLY = "own only"
    PEER_ONLY = "peer only"


@dataclass(frozen=True, slots=True)
class SpecRow:
    name: str
    relation: RelationKind
    own: ProductAttribute | None
    peer: ProductAttribute | None
    numeric_difference: Decimal | None = None


def compare_products(own: Product, peer: Product) -> list[SpecRow]:
    rows: list[SpecRow] = []
    for name in sorted(set(own.attributes) | set(peer.attributes)):
        a = own.attributes.get(name)
        b = peer.attributes.get(name)
        if a is None:
            rows.append(SpecRow(name, RelationKind.PEER_ONLY, None, b))
        elif b is None:
            rows.append(SpecRow(name, RelationKind.OWN_ONLY, a, None))
        elif a.same_as(b):
            rows.append(SpecRow(name, RelationKind.SAME, a, b))
        else:
            diff = None
            if a.number is not None and b.number is not None:
                diff = a.number - b.number
            rows.append(SpecRow(name, RelationKind.DIFFERENT, a, b, diff))
    return rows
