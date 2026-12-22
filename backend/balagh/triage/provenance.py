# Typed metadata for the evidence/model behind routing, category, priority and duplicate proposals.
from pydantic import BaseModel, ValidationError

from balagh.models import TelegramJob
from balagh.triage.evidence import Observation

SUGGESTION_PROVENANCE = "suggestion_provenance"
FACT_CATEGORIES = {
    "water_leak": "water",
    "road_damage": "roads",
    "waste_issue": "waste",
    "streetlight_outage": "street_lighting",
}


class ModelSource(BaseModel):
    provider: str
    model: str | None = None


class CategoryHint(BaseModel):
    code: str
    observations: list[int]


class DuplicateEvidence(BaseModel):
    report_version: int
    embedding: ModelSource | None = None


class SuggestionProvenance(BaseModel):
    submitted_category: str
    category_id: int | None
    category_hint: CategoryHint | None
    priority_observations: list[int]
    priority_evaluator_version: int
    extraction: ModelSource | None
    photo_models: dict[int, ModelSource]
    duplicate_ranker_version: int
    duplicates: dict[int, DuplicateEvidence]


# Use supported extracted facts to suggest a category correction when appropriate.
def find_category_hint(observations: list[Observation], submitted: str) -> CategoryHint | None:
    if submitted not in FACT_CATEGORIES.values():
        return None
    by_category: dict[str, list[tuple[int, Observation]]] = {}
    for index, item in enumerate(observations):
        code = FACT_CATEGORIES.get(item.fact)
        if item.source == "description" and code:
            by_category.setdefault(code, []).append((index, item))
    supported = [
        (code, [index for index, _ in facts])
        for code, facts in by_category.items()
        if all(item.assessment == "present" for _, item in facts)
    ]
    if len(supported) != 1 or supported[0][0] == submitted:
        return None
    code, indexes = supported[0]
    return CategoryHint(code=code, observations=indexes)


def read_suggestion_provenance(job: TelegramJob) -> SuggestionProvenance | None:
    value = job.payload.get(SUGGESTION_PROVENANCE)
    if value is None:
        return None
    try:
        return SuggestionProvenance.model_validate(value)
    except ValidationError:
        return None
