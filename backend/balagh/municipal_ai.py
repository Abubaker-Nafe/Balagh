# Resolve per-municipality AI switches with behavior-preserving defaults for optional capabilities.
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from balagh.models import MunicipalAISettings


class AIFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, from_attributes=True)

    transcription: bool
    photo_observation: bool
    evidence_and_priority: bool
    semantic_duplicates: bool
    public_policy_answers: bool
    staff_policy_search: bool


DEFAULT_AI_FEATURES = AIFeatures(**dict.fromkeys(AIFeatures.model_fields, True))


# Read the scope's enabled AI features and use defaults when the integration is not configured.
def municipal_ai_features(session: Session, municipality_id: str, configured: bool) -> AIFeatures:
    if configured:
        row = session.get(MunicipalAISettings, municipality_id)
        if row is not None:
            return AIFeatures.model_validate(row)
    return DEFAULT_AI_FEATURES
