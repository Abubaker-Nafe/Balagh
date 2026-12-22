# Duplicate candidate eligibility, geographic distance and evidence-informed similarity ranking.
from dataclasses import dataclass
from datetime import timedelta
from math import asin, cos, radians, sin, sqrt

from balagh.models import Report
from balagh.triage.embeddings import (
    EmbeddingProvider,
    cosine_similarities,
    semantic_similarities,
)
from balagh.triage.evidence import normalize_text
from balagh.triage.report_embeddings import ReportEmbeddingCache

MATCH_WINDOW = timedelta(days=3)
MAX_DISTANCE_METERS = 150
MIN_TEXT_SIMILARITY = 0.35
EMBEDDING_WEIGHT = 0.5
TOP_K_DUPLICATES = 3
DUPLICATE_RANKER_VERSION = 1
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
    distance_meters: int | None
    minutes_apart: int
    text_similarity: float
    score: float
    semantic_similarity: float | None = None
    location_similarity: float | None = None


# Exclude a recurrence after a verified repair from the previous incident's duplicate candidates.
def separate_after_resolution(earlier: Report, later: Report) -> bool:
    closed = earlier.closed_at
    if later.pilot_workflow and earlier.closure_type in (
        "administrative",
        "no_response",
    ):
        closed = None
    return any(
        timestamp is not None and timestamp <= later.created_at
        for timestamp in (earlier.repaired_at, closed)
    )


# Calculate the approximate geographic distance between report coordinates.
def distance_meters(first: Report, second: Report) -> float:
    first_lat, second_lat = radians(first.latitude), radians(second.latitude)
    longitude_delta = radians(second.longitude - first.longitude)
    haversine = sin((second_lat - first_lat) / 2) ** 2
    haversine += cos(first_lat) * cos(second_lat) * sin(longitude_delta / 2) ** 2
    return 12_742_000 * asin(min(1.0, sqrt(haversine)))


@dataclass(frozen=True)
class DuplicateMatch:
    report: Report
    age: timedelta
    distance: float | None
    lexical_similarity: float
    location_similarity: float | None


# Filter candidate reports using workflow, category, time and location information.
def eligible_matches(
    report: Report,
    older_reports: list[Report],
    *,
    window: timedelta = MATCH_WINDOW,
    radius: int = MAX_DISTANCE_METERS,
    categories: frozenset[str] | None = None,
) -> list[DuplicateMatch]:
    categories = categories or frozenset((report.category,))
    words = set(normalize_text(report.description).split()) - _STOP_WORDS
    place_words = (
        set(normalize_text(report.written_location or "").split()) - _STOP_WORDS
    )
    if not words:
        return []
    eligible = []
    for older in older_reports:
        age = report.created_at - older.created_at
        if (
            older.municipality_id != report.municipality_id
            or older.category not in categories
            or (older.created_at, older.id) >= (report.created_at, report.id)
            or age > window
            or separate_after_resolution(older, report)
            or (
                report.pilot_workflow
                and (
                    older.status == "rejected"
                    or older.closure_type == "duplicate_linked"
                )
            )
        ):
            continue
        distance = location_similarity = None
        if None not in (
            report.latitude,
            report.longitude,
            older.latitude,
            older.longitude,
        ):
            distance = distance_meters(report, older)
            if distance > radius:
                continue
        elif (
            report.pilot_workflow
            and report.location_kind == older.location_kind == "written"
            and place_words
        ):
            older_place = (
                set(normalize_text(older.written_location or "").split()) - _STOP_WORDS
            )
            location_similarity = len(place_words & older_place) / len(
                place_words | older_place
            )
            if location_similarity < 0.6:
                continue
        else:
            continue
        older_words = set(normalize_text(older.description).split()) - _STOP_WORDS
        similarity = len(words & older_words) / len(words | older_words)
        if older_words:
            eligible.append(
                DuplicateMatch(older, age, distance, similarity, location_similarity)
            )

    return eligible


# Combine available text similarity evidence and return ranked possible duplicates.
def rank_matches(
    report: Report,
    eligible: list[DuplicateMatch],
    embeddings: EmbeddingProvider | None = None,
    *,
    window: timedelta = MATCH_WINDOW,
    radius: int = MAX_DISTANCE_METERS,
    report_embeddings: ReportEmbeddingCache | None = None,
) -> list[Candidate]:
    semantics = [None] * len(eligible)
    if embeddings is not None and eligible:
        description = report.description
        history = [match.report.description for match in eligible]
        if report.pilot_workflow:
            description = normalize_text(description)
            history = [normalize_text(text) for text in history]
        if report.pilot_workflow and report_embeddings is not None:
            texts = [description, *history]
            vectors = report_embeddings.embed_reports(report, [match.report for match in eligible], texts)
            semantics = cosine_similarities(vectors, len(texts))
        else:
            semantics = semantic_similarities(embeddings, description, history)
    candidates = []
    for match, semantic in zip(eligible, semantics, strict=True):
        lexical, distance = match.lexical_similarity, match.distance
        location_similarity = match.location_similarity
        text_score = lexical
        if semantic is not None and semantic > lexical:
            text_score += EMBEDDING_WEIGHT * (semantic - lexical)
        threshold = 0.45 if location_similarity is not None else MIN_TEXT_SIMILARITY
        if text_score < threshold:
            continue
        location_strength = (
            1 - distance / radius if distance is not None else 0.5 * location_similarity
        )
        score = 0.5 * text_score + 0.3 * location_strength
        score += 0.2 * (1 - match.age / window)
        candidates.append(
            Candidate(
                match.report.id,
                round(distance) if distance is not None else None,
                round(match.age.total_seconds() / 60),
                lexical,
                score,
                semantic if text_score > lexical else None,
                location_similarity,
            )
        )
    return sorted(
        candidates,
        key=lambda candidate: (-candidate.score, -candidate.matched_report_id),
    )[:TOP_K_DUPLICATES]


def rank_candidates(
    report: Report,
    older_reports: list[Report],
    embeddings: EmbeddingProvider | None = None,
    *,
    window: timedelta = MATCH_WINDOW,
    radius: int = MAX_DISTANCE_METERS,
    categories: frozenset[str] | None = None,
) -> list[Candidate]:
    matches = eligible_matches(
        report, older_reports, window=window, radius=radius, categories=categories
    )
    return rank_matches(report, matches, embeddings, window=window, radius=radius)
