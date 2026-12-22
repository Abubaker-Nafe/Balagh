# Operational statistics for reassignment, feedback, processing and elapsed time within the selected report filters.
from sqlalchemy import (
    DateTime,
    String,
    and_,
    case,
    cast,
    func,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB

from balagh.media_progress import MEDIA_ATTEMPTS_FIELD
from balagh.models import (
    CitizenFeedback,
    MunicipalAudit,
    Report,
    ReportEvent,
    TelegramJob,
)
from balagh.triage.review import APPLIED, DISMISSED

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
MEDIA_STAGE_LABELS = {"transcribe": "Voice transcription", "observe_photo": "Photo observation"}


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
    reports = select(Report.id, Report.draft_id).where(*conditions).cte("processing_reports")
    job_columns = (TelegramJob.kind, TelegramJob.state, TelegramJob.payload)
    jobs = (
        select(*job_columns)
        .join(reports, TelegramJob.report_id == reports.c.id)
        .where(TelegramJob.kind.in_(("observe_photo", "triage")))
        .union_all(
            select(*job_columns)
            .join(reports, TelegramJob.payload["draft_id"].astext == func.replace(
                cast(reports.c.draft_id, String), "-", "",
            ))
            .where(TelegramJob.kind == "transcribe")
        )
        .cte("processing_jobs")
    )
    checkpoints = jobs.c.payload["triage_progress"]["stages"]
    stages = func.jsonb_each(case(
        (func.jsonb_typeof(checkpoints) == "object", checkpoints),
        else_=cast(literal("{}"), JSONB),
    )).table_valued("key", "value").lateral()
    history = jobs.c.payload[MEDIA_ATTEMPTS_FIELD]
    attempts = func.jsonb_array_elements(case(
        (func.jsonb_typeof(history) == "array", history),
        else_=cast(literal("[]"), JSONB),
    )).table_valued("value").lateral()
    triage_state = stages.c.value.op("->>")("state")
    media_state = attempts.c.value.op("->>")("state")
    runs = (
        select(
            stages.c.key.label("stage"),
            (triage_state == "failed").label("failed"),
            triage_state.in_(("running", "retrying")).label("pending"),
            case((triage_state.in_(("succeeded", "failed")), elapsed_seconds(stages.c.value))).label("seconds"),
        )
        .select_from(jobs.join(stages, true()))
        .where(jobs.c.kind == "triage", stages.c.key.in_(TRIAGE_STAGE_LABELS))
        .union_all(
            select(
                jobs.c.kind,
                media_state.in_(("failed", "retrying", "lease_expired")),
                media_state == "running",
                case((media_state.in_(("succeeded", "failed", "retrying")), elapsed_seconds(attempts.c.value))),
            )
            .select_from(jobs.join(attempts, true()))
            .where(jobs.c.kind.in_(MEDIA_STAGE_LABELS))
        )
        .subquery()
    )
    rows = session.execute(
        select(
            runs.c.stage,
            func.count().label("runs"),
            func.count().filter(runs.c.failed).label("failed"),
            func.count().filter(runs.c.pending).label("pending"),
            func.avg(runs.c.seconds).label("average_seconds"),
        )
        .group_by(runs.c.stage)
        .order_by(runs.c.stage)
    ).all()
    job_counts = session.execute(
        select(
            func.count().label("jobs"),
            func.count().filter(jobs.c.state == "failed").label("failed"),
            func.count().filter(jobs.c.state.in_(("pending", "sending"))).label("pending"),
        )
        .select_from(jobs)
    ).mappings().one()
    decisions = dict(session.execute(
        select(ReportEvent.action, func.count())
        .join(Report, Report.id == ReportEvent.report_id)
        .where(*conditions, ReportEvent.action.in_(("triage_accepted", "triage_edited", "triage_dismissed")))
        .group_by(ReportEvent.action)
    ).all())
    suggestion_counts = dict(session.execute(
        select(MunicipalAudit.action, func.count())
        .join(Report, and_(
            Report.id == MunicipalAudit.subject_id, Report.municipality_id == MunicipalAudit.municipality_id,
        ))
        .where(*conditions, MunicipalAudit.action.in_((APPLIED, DISMISSED)))
        .group_by(MunicipalAudit.action)
    ).all())
    labels = TRIAGE_STAGE_LABELS | MEDIA_STAGE_LABELS
    return {
        "jobs": job_counts["jobs"], "pending": job_counts["pending"], "failed": job_counts["failed"],
        "stages": [
            {
                "label": labels[row.stage], "runs": row.runs,
                "failed": row.failed, "pending": row.pending,
                "average_seconds": round(float(row.average_seconds), 2) if row.average_seconds is not None else None,
            }
            for row in rows
        ],
        "applied": decisions.get("triage_accepted", 0) + suggestion_counts.get(APPLIED, 0),
        "dismissed": decisions.get("triage_dismissed", 0) + suggestion_counts.get(DISMISSED, 0),
        "edited": decisions.get("triage_edited", 0),
    }


def elapsed_seconds(record):
    started = cast(record.op("->>")("started_at"), DateTime(timezone=True))
    finished = cast(record.op("->>")("finished_at"), DateTime(timezone=True))
    return func.extract("epoch", finished - started)
