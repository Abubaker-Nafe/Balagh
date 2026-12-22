# Parse the reviewed Jenin document set and link each eligible section to its source and approval metadata.
import re
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from balagh.jenin_embeddings import E5_LIMIT, JeninEmbeddings

CORPUS = "jenin"
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*#*\s*$")
DOCUMENT_NAME = re.compile(r"0[1-7]_[a-z][a-z0-9_]*\.md")
ADMIN_NOTES = re.compile(r"مطلوب من البلدية|ملاحظات (?:داخلية|إدارية|تحريرية)|تعليمات (?:داخلية|المراجعة)")
FAQ_QUESTION = re.compile(r"(?m)^(?:س\s*[:：]|\*\*س\s*[:：])")
DYNAMIC_HEADING = re.compile(r"جدول|رسوم|الدوام|هواتف|أرقام|مواعيد")
TARGET_TOKENS = 420
OVERLAP_TOKENS = 60
Audience = Literal["staff", "citizen"]


class SectionReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    section_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_url: str = Field(max_length=2048)
    audience: Audience
    checked_on: date
    valid_from: date | None = None
    valid_until: date | None = None
    replaces_source: Literal["community_guide"] | None = None

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            raise ValueError("The validity interval is reversed.")
        if self.valid_until and self.valid_until < self.checked_on:
            raise ValueError("The source already expired on the checked date.")
        return self


class SourceEntry(BaseModel):
    source_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    title: str = Field(min_length=1, max_length=180)
    url: str | None = Field(max_length=2048)
    source_type: Literal["OFFICIAL", "OFFICIAL_BUT_RECHECK", "UNKNOWN"]
    status: Literal["ACTIVE", "UNAVAILABLE"]

    @model_validator(mode="after")
    def valid_url(self):
        if self.url:
            parsed = urlsplit(self.url)
            if (
                parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or any(character.isspace() for character in self.url)
            ):
                raise ValueError("Use a public HTTPS source URL.")
        elif self.status == "ACTIVE":
            raise ValueError("An active source must have a URL.")
        return self


REVIEWS = TypeAdapter(dict[str, dict[str, SectionReview]])


@dataclass(frozen=True)
class Section:
    breadcrumb: tuple[str, ...]
    text: str

    @property
    def key(self) -> str:
        return " / ".join(self.breadcrumb)

    @property
    def digest(self) -> str:
        return content_sha256(self.text)


@dataclass(frozen=True)
class CorpusFile:
    name: str
    title: str
    body: bytes
    sections: tuple[Section, ...]


@dataclass(frozen=True)
class CorpusScan:
    documents: tuple[CorpusFile, ...]
    sources: dict[str, SourceEntry]
    reviews: dict[str, dict[str, SectionReview]]


def content_sha256(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


# Read the configured registry of municipal source IDs, URLs and availability.
def read_sources(path: Path) -> dict[str, SourceEntry]:
    sources = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.startswith("|"):
            continue
        fields = [item.strip() for item in line.strip().strip("|").split("|", 5)]
        if fields[0] == "source_id" or fields[0].startswith("---"):
            continue
        if len(fields) < 5:
            raise ValueError("A source registry row is missing required columns.")
        source_id, title, url, source_type, status = fields[:5]
        entry = SourceEntry(
            source_id=source_id, title=title, url=url or None, source_type=source_type, status=status,
        )
        if source_id in sources:
            raise ValueError("Repeated source ID in the registry.")
        sources[source_id] = entry
    if not sources:
        raise ValueError("The source registry has no entries.")
    return sources


# Use Markdown headings to preserve the section hierarchy while collecting section text.
def read_document(path: Path) -> CorpusFile:
    raw = path.read_bytes()
    stack: list[tuple[int, str]] = []
    sections = []
    lines: list[str] = []
    title = path.stem

    def flush():
        text = "\n".join(lines).strip()
        headings = tuple(label for _, label in stack)
        if text and not any(ADMIN_NOTES.search(label) for label in headings):
            sections.append(Section(headings or (title,), text))
        lines.clear()

    for line in raw.decode("utf-8-sig").splitlines():
        if heading := HEADING.fullmatch(line):
            flush()
            level, label = len(heading[1]), heading[2].strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            if level == 1:
                title = label
            stack.append((level, label))
        elif not ADMIN_NOTES.search(line) and not line.lstrip().startswith("<!--"):
            lines.append(line)
    flush()
    if len({section.key for section in sections}) != len(sections):
        raise ValueError(f"Ambiguous section headings in {path.name}.")
    return CorpusFile(path.name, title[:160], raw, tuple(sections))


def scan_corpus(root: Path, *, allow_empty: bool = False) -> CorpusScan:
    sources = read_sources(root / "config" / "00_sources.md")
    review_file = root / "config" / "section_reviews.json"
    reviews = REVIEWS.validate_json(review_file.read_bytes()) if review_file.is_file() else {}
    documents = tuple(
        read_document(path) for path in sorted((root / "documents").iterdir())
        if path.is_file() and DOCUMENT_NAME.fullmatch(path.name)
    )
    if not documents and not allow_empty:
        raise ValueError("The expected Jenin documents are missing.")
    if len({item.name[:2] for item in documents}) != len(documents):
        raise ValueError("A Jenin document slot contains more than one document.")
    return CorpusScan(documents, sources, reviews)


# Split large sections within the embedding model's token budget, keeping FAQ pairs together when possible.
def passage_chunks(section: Section, model: JeninEmbeddings) -> list[str]:
    value = section.text
    if model.length("passage", value) <= TARGET_TOKENS:
        return [value]
    questions = list(FAQ_QUESTION.finditer(value))
    if len(questions) > 1:
        boundaries = [0, *[item.start() for item in questions[1:]], len(value)]
        pairs = [value[start:end].strip() for start, end in pairwise(boundaries)]
        if all(model.length("passage", item) <= E5_LIMIT for item in pairs):
            return pairs

    spans = [(start, end) for start, end in model.offsets(value) if end > start]
    chunks = []
    offset = 0
    while offset < len(spans):
        last = min(offset + TARGET_TOKENS - 8, len(spans))
        body = value[spans[offset][0]:spans[last - 1][1]].strip()
        while model.length("passage", body) > E5_LIMIT and last > offset + 1:
            last -= 1
            body = value[spans[offset][0]:spans[last - 1][1]].strip()
        if not body or model.length("passage", body) > E5_LIMIT:
            raise ValueError("An E5 passage could not be split into valid tokens.")
        chunks.append(body)
        if last == len(spans):
            return chunks
        offset = max(offset + 1, last - OVERLAP_TOKENS)
    return chunks


# Check section review metadata against the actual content and configured source.
def applicable_review(
    scan: CorpusScan, document: CorpusFile, section: Section,
) -> tuple[SectionReview | None, SourceEntry | None]:
    review = scan.reviews.get(document.name, {}).get(section.key)
    if not review:
        return None, None
    source = scan.sources.get(review.source_id)
    requires_replacement = "دليل وزارة الحكم المحلي للمشاركة المجتمعية" in section.text
    if (
        source is None or source.status != "ACTIVE" or source.source_type == "UNKNOWN"
        or source.source_id == "community_guide" or source.url != review.source_url
        or review.section_sha256 != section.digest
        or (requires_replacement and review.replaces_source != "community_guide")
        or (
            review.valid_until is None
            and (source.source_type == "OFFICIAL_BUT_RECHECK" or DYNAMIC_HEADING.search(section.breadcrumb[-1]))
        )
        or document.name.startswith("05_")
    ):
        return None, source
    return review, source
