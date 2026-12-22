# Verify that ordinary runtime writes cannot rewrite or remove append-only audit records.
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from balagh.models import (
    MunicipalAudit,
    ReportEvent,
    StaffUser,
    TelegramDeliveryAttempt,
)
from balagh.worker import deliver_next
from test_staff import seed_staff
from test_worker import FakeTelegram


def test_audit_rows_cannot_be_rewritten_deleted_or_truncated(chat, sessions):
    seed_staff(sessions, role="admin")
    chat.submit()
    assert deliver_next(sessions, FakeTelegram())
    with sessions.begin() as session:
        actor_id = session.scalar(select(StaffUser.id))
        session.add(MunicipalAudit(
            municipality_id="demo", actor_id=actor_id, subject_id=1,
            action="test_category_edit", before={}, after={"active": True},
        ))
    for table, column in (
        ("report_events", "action"),
        ("municipal_audit", "action"),
        ("telegram_delivery_attempts", "outcome"),
    ):
        for statement in (
            f"UPDATE {table} SET {column} = {column}",
            f"DELETE FROM {table}",
            f"TRUNCATE TABLE {table} CASCADE",
        ):
            with pytest.raises(DBAPIError, match="Audit records are append-only"), sessions.begin() as session:
                session.execute(text(statement))
    with sessions() as session:
        assert session.scalars(select(ReportEvent)).one().action == "submitted"
        assert session.scalars(select(MunicipalAudit)).one().actor_id == actor_id
        assert session.scalars(select(TelegramDeliveryAttempt)).one().outcome == "sent"
