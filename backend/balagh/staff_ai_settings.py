# Administrator form and audit route for municipal AI feature switches.
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from balagh.models import MunicipalAISettings, MunicipalAudit
from balagh.municipal_ai import AIFeatures, municipal_ai_features
from balagh.staff import (
    DatabaseSession,
    PageReviewer,
    Reviewer,
    require_action,
    templates,
)
from balagh.staff_accounts import admin_change

router = APIRouter(prefix="/staff/ai-settings")

FEATURE_LABELS = (
    ("transcription", "Voice transcription"),
    ("photo_observation", "AI photo descriptions"),
    ("evidence_and_priority", "Evidence extraction and priority recommendations"),
    ("semantic_duplicates", "Semantic duplicate matching"),
    ("public_policy_answers", "Telegram policy answers"),
    ("staff_policy_search", "Staff policy search"),
)


class AISettingsForm(AIFeatures):
    csrf_token: str


@router.get("")
def ai_settings_page(request: Request, session: DatabaseSession, reviewer: PageReviewer):
    require_action(reviewer, "administer")
    return templates.TemplateResponse(request, "ai_settings.html", {
        "reviewer": reviewer,
        "features": municipal_ai_features(session, reviewer.municipality_id, True).model_dump(),
        "feature_labels": FEATURE_LABELS,
        "provider_models": request.app.state.provider_models,
    })


@router.post("")
def save_ai_settings(
    request: Request, session: DatabaseSession, reviewer: Reviewer, form: Annotated[AISettingsForm, Form()],
):
    admin_change(request, session, reviewer, form.csrf_token)
    municipality_id = reviewer.municipality_id
    before = municipal_ai_features(session, municipality_id, True).model_dump()
    after = form.model_dump(exclude={"csrf_token"})
    if before != after:
        row = session.get(MunicipalAISettings, municipality_id)
        if row is None:
            session.add(MunicipalAISettings(municipality_id=municipality_id, **after))
        else:
            for name, enabled in after.items():
                setattr(row, name, enabled)
        session.add(MunicipalAudit(
            municipality_id=municipality_id, actor_id=reviewer.id,
            action="ai_settings_updated", subject_id=0, before=before, after=after,
        ))
        session.commit()
    return RedirectResponse("/staff/ai-settings", status_code=303)
