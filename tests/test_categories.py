# Check category mappings, targets, deactivation, stale Telegram selection and Admin authorization.
from sqlalchemy import select

from balagh.models import (
    Department,
    Draft,
    MunicipalAudit,
    Municipality,
    Report,
    ReportCategory,
)
from test_staff import csrf, seed_staff, sign_in


def test_admin_edit_validates_mappings_targets_and_preserves_assignment(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    chat.submit("water")
    page = client.get("/staff/categories")
    assert page.status_code == 200
    assert "Street lighting" in page.text and "Waste" in page.text
    with sessions.begin() as session:
        session.add(Municipality(id="other", name="Other municipality"))
        session.flush()
        outside = Department(
            municipality_id="other", code="roads", name="External roads"
        )
        session.add(outside)
        session.flush()
        outside_id = outside.id
        roads_id = session.scalar(
            select(Department.id).where(
                Department.municipality_id == "demo", Department.code == "roads"
            )
        )
        water = session.scalars(
            select(ReportCategory).where(ReportCategory.code == "water")
        ).one()
        water_id, provisional_id = water.id, water.department_id
    fields = {
        "csrf_token": csrf(page),
        "category_id": water_id,
        "code": "water",
        "name": "Water service",
        "arabic_name": "المياه",
        "active": "true",
        "department_id": roads_id,
        "review_hours": 24,
        "resolution_hours": 120,
    }
    assert (
        client.post(
            "/staff/categories", data={**fields, "department_id": outside_id}
        ).status_code
        == 422
    )
    assert (
        client.post("/staff/categories", data={**fields, "review_hours": 0}).status_code
        == 422
    )
    assert (
        client.post("/staff/categories", data={**fields, "code": "changed"}).status_code
        == 422
    )
    assert (
        client.post(
            "/staff/categories", data=fields, follow_redirects=False
        ).status_code
        == 303
    )
    chat.submit("water")
    with sessions() as session:
        reports = session.scalars(select(Report).order_by(Report.id)).all()
        assert [report.provisional_department_id for report in reports] == [
            provisional_id,
            roads_id,
        ]
        assert all(report.department_id is None for report in reports)
        audit = session.scalars(select(MunicipalAudit)).one()
        assert audit.actor_id and audit.subject_id == water_id
        assert audit.before["review_hours"] == 48 and audit.after["review_hours"] == 24
        assert audit.after["resolution_hours"] == 120
    assert "Water service" in client.get("/staff?category=water").text


def test_active_catalog_rechecks_stale_buttons_and_keeps_archived_reports(
    client, chat, sessions
):
    seed_staff(sessions, role="admin")
    sign_in(client)
    activation_page = client.get("/staff/categories")
    with sessions() as session:
        waste = session.scalars(
            select(ReportCategory).where(ReportCategory.code == "waste")
        ).one()
        fields = {
            "csrf_token": csrf(activation_page),
            "category_id": waste.id,
            "code": waste.code,
            "name": waste.name,
            "arabic_name": waste.arabic_name,
            "department_id": waste.department_id,
            "review_hours": 48,
            "resolution_hours": 168,
        }
    assert "Waste" not in client.get("/staff").text
    assert (
        client.post("/staff/categories", data={**fields, "active": "true"}).status_code
        == 200
    )
    chat.enter_category("waste")
    chat.post(chat.message(text="Synthetic overflowing bin at Cedar School"))
    chat.post(chat.message(location={"latitude": 31.5311, "longitude": 35.0950}))
    chat.post(chat.callback(chat.button("confirm")))
    chat.enter_category("waste")
    chat.post(chat.message(text="Synthetic missed collection at Olive Square"))
    chat.post(chat.message(location={"latitude": 31.5311, "longitude": 35.0950}))
    old_confirm = chat.button("confirm")
    assert client.post("/staff/categories", data=fields).status_code == 200
    assert chat.post(chat.callback(old_confirm)).status_code == 200
    with sessions() as session:
        report = session.scalars(select(Report)).one()
        assert (
            report.category == "waste"
            and report.provisional_department_id == fields["department_id"]
        )
        draft = session.scalars(select(Draft).where(Draft.state == "category")).one()
        assert draft.category is None
    assert "Synthetic overflowing bin" in client.get("/staff?category=waste").text


def test_category_configuration_is_admin_only(client, sessions):
    seed_staff(sessions)
    sign_in(client)
    assert client.get("/staff/categories").status_code == 403
    token = csrf(client.get("/staff"))
    assert (
        client.post(
            "/staff/categories",
            data={
                "csrf_token": token,
                "code": "parks",
                "name": "Parks",
                "arabic_name": "الحدائق",
                "department_id": 0,
                "review_hours": 48,
                "resolution_hours": 168,
            },
        ).status_code
        == 403
    )
