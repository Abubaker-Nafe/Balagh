from sqlalchemy import DateTime, and_, case, cast, func, literal, or_, select, true
from sqlalchemy.dialects.postgresql import JSONB

from balagh.models import CitizenFeedback, Report, ReportEvent, TelegramJob

FEEDBACK_THEMES = {
    "Timing": ("delay", "wait", "quick", "slow", "تأخير", "انتظار", "سريع", "بطيء"),
    "Communication": ("response", "reply", "contact", "notification", "تواصل", "رد", "إشعار"),
    "Resolution": ("repair", "fixed", "resolve", "إصلاح", "تصليح", "معالجة"),
}
TRIAGE_STAGE_LABELS = {
    "evidence": "Evidence extraction",
    "priority": "Priority evaluation",
    "lexical_duplicates": "Text and location matching",
    "semantic_duplicates": "Semantic matching",
}


def reassignment_metrics(session, conditions) -> dict:
    changed = (
        select(ReportEvent.id)
        .where(
            ReportEvent.report_id == Report.id,
            or_(
                and_(
                    ReportEvent.previous_department_id.is_not(None),
                    ReportEvent.new_department_id.is_not(None),
                    ReportEvent.previous_department_id != ReportEvent.new_department_id,
                ),
                and_(
                    ReportEvent.previous_assignee_id.is_not(None),
                    ReportEvent.new_assignee_id.is_not(None),
                    ReportEvent.previous_assignee_id != ReportEvent.new_assignee_id,
                ),
            ),
        )
        .exists()
    )
    return dict(session.execute(
        select(func.count().label("reports"), func.count().filter(changed).label("reassigned"))
        .select_from(Report)
        .where(*conditions)
    ).mappings().one())


def feedback_metrics(session, conditions) -> dict:
    comment = func.lower(CitizenFeedback.comment)
    themes = [
        func.count().filter(or_(*(comment.contains(keyword, autoescape=True) for keyword in keywords)))
        .label(theme)
        for theme, keywords in FEEDBACK_THEMES.items()
    ]
    result = session.execute(
        select(
            func.count().label("responses"),
            func.avg(CitizenFeedback.rating).label("average_rating"),
            func.count().filter(func.btrim(CitizenFeedback.comment) != "").label("comments"),
            *themes,
        )
        .select_from(CitizenFeedback)
        .join(Report, Report.id == CitizenFeedback.report_id)
        .where(*conditions)
    ).mappings().one()
    return {
        "responses": result["responses"],
        "average_rating": round(float(result["average_rating"]), 2) if result["average_rating"] is not None else None,
        "comments": result["comments"],
        "themes": {theme: result[theme] for theme in FEEDBACK_THEMES},
    }


def processing_metrics(session, conditions) -> dict:
    # Stage durations are available for checkpointed triage only. Older jobs
    # and photo jobs contribute to job counts without a fabricated duration.
    checkpoints = TelegramJob.payload["triage_progress"]["stages"]
    stages = func.jsonb_each(case(
        (func.jsonb_typeof(checkpoints) == "object", checkpoints),
        else_=cast(literal("{}"), JSONB),
    )).table_valued("key", "value").lateral()
    stage_state = stages.c.value.op("->>")("state")
    stage_seconds = func.extract(
        "epoch",
        cast(stages.c.value.op("->>")("finished_at"), DateTime(timezone=True))
        - cast(stages.c.value.op("->>")("started_at"), DateTime(timezone=True)),
    )
    rows = session.execute(
        select(
            stages.c.key,
            func.count().label("runs"),
            func.count().filter(stage_state == "failed").label("failed"),
            func.count().filter(stage_state.in_(("running", "retrying"))).label("pending"),
            func.avg(stage_seconds).filter(stage_state.in_(("succeeded", "failed"))).label("average_seconds"),
        )
        .select_from(TelegramJob)
        .join(Report, Report.id == TelegramJob.report_id)
        .join(stages, true())
        .where(*conditions, TelegramJob.kind == "triage", stages.c.key.in_(TRIAGE_STAGE_LABELS))
        .group_by(stages.c.key)
        .order_by(stages.c.key)
    ).all()
    job_counts = session.execute(
        select(
            func.count().label("jobs"),
            func.count().filter(TelegramJob.state == "failed").label("failed"),
            func.count().filter(TelegramJob.state.in_(("pending", "sending"))).label("pending"),
        )
        .select_from(TelegramJob)
        .join(Report, Report.id == TelegramJob.report_id)
        .where(*conditions, TelegramJob.kind.in_(("observe_photo", "triage")))
    ).mappings().one()
    decisions = dict(session.execute(
        select(ReportEvent.action, func.count())
        .join(Report, Report.id == ReportEvent.report_id)
        .where(*conditions, ReportEvent.action.in_(("triage_accepted", "triage_edited", "triage_dismissed")))
        .group_by(ReportEvent.action)
    ).all())
    return {
        "jobs": job_counts["jobs"], "pending": job_counts["pending"], "failed": job_counts["failed"],
        "stages": [
            {
                "label": TRIAGE_STAGE_LABELS[row.key], "runs": row.runs,
                "failed": row.failed, "pending": row.pending,
                "average_seconds": round(float(row.average_seconds), 2) if row.average_seconds is not None else None,
            }
            for row in rows
        ],
        "applied": decisions.get("triage_accepted", 0), "dismissed": decisions.get("triage_dismissed", 0),
        "edited": decisions.get("triage_edited", 0),
    }
