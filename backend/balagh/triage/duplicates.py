from dataclasses import dataclass
from datetime import timedelta
from math import asin, cos, radians, sin, sqrt

from balagh.models import Report
from balagh.triage.embeddings import EmbeddingProvider, semantic_similarities
from balagh.triage.evidence import normalize_text

MATCH_WINDOW = timedelta(days=3)
MAX_DISTANCE_METERS = 150
MIN_TEXT_SIMILARITY = 0.35
EMBEDDING_WEIGHT = 0.5
TOP_K_DUPLICATES = 3
_STOP_WORDS = {
    "the",
    "a",
    "is",
    "in",
    "at",
    "and",
    "في",
    "من",
    "فيه",
    "على",
    "عند",
    "و",
}


@dataclass(frozen=True)
class Candidate:
    matched_report_id: int
    distance_meters: int
    minutes_apart: int
    text_similarity: float
    score: float
    semantic_similarity: float | None = None


def separate_after_resolution(earlier: Report, later: Report) -> bool:
    return any(
        timestamp is not None and timestamp <= later.created_at
        for timestamp in (earlier.repaired_at, earlier.closed_at)
    )


def distance_meters(first: Report, second: Report) -> float:
    first_lat, second_lat = radians(first.latitude), radians(second.latitude)
    longitude_delta = radians(second.longitude - first.longitude)
    haversine = sin((second_lat - first_lat) / 2) ** 2
    haversine += cos(first_lat) * cos(second_lat) * sin(longitude_delta / 2) ** 2
    return 12_742_000 * asin(min(1.0, sqrt(haversine)))


def rank_candidates(
    report: Report,
    older_reports: list[Report],
    embeddings: EmbeddingProvider | None = None,
) -> list[Candidate]:
    words = set(normalize_text(report.description).split()) - _STOP_WORDS
    if not words:
        return []
    eligible = []
    for older in older_reports:
        age = report.created_at - older.created_at
        if (
            older.municipality_id != report.municipality_id
            or older.category != report.category
            or (older.created_at, older.id) >= (report.created_at, report.id)
            or age > MATCH_WINDOW
            or separate_after_resolution(older, report)
        ):
            continue
        distance = distance_meters(report, older)
        if distance > MAX_DISTANCE_METERS:
            continue
        older_words = set(normalize_text(older.description).split()) - _STOP_WORDS
        similarity = len(words & older_words) / len(words | older_words)
        if older_words:
            eligible.append((older, age, distance, similarity))

    semantics = [None] * len(eligible)
    if embeddings is not None and eligible:
        semantics = semantic_similarities(
            embeddings,
            report.description,
            [older.description for older, *_ in eligible],
        )
    candidates = []
    for (older, age, distance, lexical), semantic in zip(
        eligible, semantics, strict=True
    ):
        text_score = lexical
        if semantic is not None and semantic > lexical:
            text_score += EMBEDDING_WEIGHT * (semantic - lexical)
        if text_score < MIN_TEXT_SIMILARITY:
            continue
        score = 0.5 * text_score + 0.3 * (1 - distance / MAX_DISTANCE_METERS)
        score += 0.2 * (1 - age / MATCH_WINDOW)
        candidates.append(
            Candidate(
                older.id,
                round(distance),
                round(age.total_seconds() / 60),
                lexical,
                score,
                semantic if text_score > lexical else None,
            )
        )
    return sorted(
        candidates,
        key=lambda candidate: (-candidate.score, -candidate.matched_report_id),
    )[:TOP_K_DUPLICATES]
