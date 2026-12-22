# Verify that municipal AI feature switches are Admin-only, validated, scoped and audited.
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from balagh.models import (
    Department,
    MunicipalAISettings,
    MunicipalAudit,
    Municipality,
    StaffUser,
)
from balagh.municipal_ai import DEFAULT_AI_FEATURES
from test_staff import csrf, seed_staff, sign_in


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={
        "municipal_ai_settings_enabled": True,
        "groq_api_key": SecretStr("fixture-private-provider-key"),
        "groq_asr_model": "fixture-asr-model",
    })


def test_admin_settings_are_validated_audited_and_municipality_scoped(client, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    path = "/staff/ai-settings"
    page = client.get(path)
    assert page.status_code == 200 and "fixture-asr-model" in page.text
    assert "fixture-private-provider-key" not in page.text
    form = {key: str(value).lower() for key, value in DEFAULT_AI_FEATURES.model_dump().items()}
    form.update(csrf_token=csrf(page), transcription="false", photo_observation="false")
    assert client.post(path, data={**form, "photo_observation": "invalid"}).status_code == 422
    assert client.post(path, data={**form, "csrf_token": "invalid"}).status_code == 403
    assert client.post(path, data=form, follow_redirects=False).status_code == 303
    assert client.post(path, data=form, follow_redirects=False).status_code == 303
    with sessions.begin() as session:
        admin = session.scalars(select(StaffUser)).one()
        row = session.get_one(MunicipalAISettings, admin.municipality_id)
        audit = session.scalars(select(MunicipalAudit).where(
            MunicipalAudit.action == "ai_settings_updated",
        )).one()
        assert audit.actor_id == admin.id and audit.before["transcription"] is True
        assert audit.after["transcription"] is row.transcription is False
        assert audit.after["photo_observation"] is row.photo_observation is False
        session.add(Municipality(id="other", name="Other municipality"))
        session.flush()
        admin.municipality_id = "other"
    page = client.get(path)
    assert page.status_code == 200 and "value=\"false\" selected" not in page.text
    assert "ai_settings_updated" not in client.get("/staff/audit?source=configuration").text
    with sessions.begin() as session:
        admin = session.scalars(select(StaffUser)).one()
        department = Department(municipality_id="other", code="roads", name="Roads")
        session.add(department)
        session.flush()
        admin.role, admin.department_id = "head", department.id
    assert client.get(path).status_code == 403
    assert client.post(path, data=form).status_code == 403
