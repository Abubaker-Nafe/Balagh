# Seed synthetic triage demonstration reports and policy rules for expressly approved test environments.
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from balagh.config import Settings
from balagh.db import department_for_category, open_database
from balagh.jobs import queue_triage
from balagh.models import DEMO_MUNICIPALITY, Draft, Report, ReportEvent, TelegramChat

SYNTHETIC_CHAT_ID = -1
SCHOOL_LEAK = "تسرب مياه من الأنبوب يغمر الشارع ويغلق مدخل المدرسة."
ORDINARY_LEAK = "تسرب مياه مستمر من الأنبوب في الشارع."


def seed_triage_demo(settings: Settings) -> None:
    now = datetime.now(UTC)
    school_pin = (31.4990, 35.1200)
    repair_pin = (31.5100, 35.2000)
    cases = (
        (
            "Earlier school leak",
            SCHOOL_LEAK,
            school_pin,
            now - timedelta(hours=6),
            None,
        ),
        (
            "Repeated school leak",
            SCHOOL_LEAK,
            school_pin,
            now - timedelta(hours=5),
            None,
        ),
        (
            "Repaired leak",
            ORDINARY_LEAK,
            repair_pin,
            now - timedelta(hours=4),
            now - timedelta(hours=3),
        ),
        (
            "New leak after repair",
            ORDINARY_LEAK,
            repair_pin,
            now - timedelta(hours=2),
            None,
        ),
    )
    engine = open_database(settings.database_url, settings.database_schema)
    references = []
    try:
        with Session(engine) as session, session.begin():
            session.execute(
                insert(TelegramChat)
                .values(id=SYNTHETIC_CHAT_ID)
                .on_conflict_do_nothing()
            )
            session.execute(
                select(TelegramChat.id)
                .where(TelegramChat.id == SYNTHETIC_CHAT_ID)
                .with_for_update()
            )
            department = department_for_category(session, DEMO_MUNICIPALITY, "water")
            for label, description, pin, received_at, repaired_at in cases:
                draft_id = uuid5(NAMESPACE_URL, f"balagh.demo/triage/v1/{label}")
                report = session.scalar(
                    select(Report).where(Report.draft_id == draft_id)
                )
                if report is None:
                    latitude, longitude = pin
                    session.add(
                        Draft(
                            id=draft_id,
                            chat_id=SYNTHETIC_CHAT_ID,
                            state="submitted",
                            category="water",
                            description=description,
                            latitude=latitude,
                            longitude=longitude,
                        )
                    )
                    session.flush()
                    report = Report(
                        draft_id=draft_id,
                        municipality_id=DEMO_MUNICIPALITY,
                        category="water",
                        description=description,
                        latitude=latitude,
                        longitude=longitude,
                        provisional_department_id=department,
                        created_at=received_at,
                        repaired_at=repaired_at,
                        status="closed" if repaired_at else "open",
                        closed_at=repaired_at,
                    )
                    session.add(report)
                    session.flush()
                    session.add(
                        ReportEvent(
                            report_id=report.id,
                            action="demo_seeded",
                            created_at=received_at,
                        )
                    )
                    queue_triage(session, report.id)
                references.append((label, report.reference))
    finally:
        engine.dispose()
    for label, reference in references:
        print(f"{label} — {reference}")
