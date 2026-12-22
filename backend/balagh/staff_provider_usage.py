# Administrator view for municipality-scoped provider usage, request outcomes and estimated costs.
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from balagh.provider_usage import monthly_usage
from balagh.staff import DatabaseSession, PageReviewer, require_action, templates

router = APIRouter(prefix="/staff")


@router.get("/provider-usage")
def provider_usage_page(
    request: Request,
    session: DatabaseSession,
    reviewer: PageReviewer,
    month: Annotated[str | None, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")] = None,
):
    require_action(reviewer, "administer")
    current_month = datetime.now(UTC).date().replace(day=1)
    try:
        selected = date.fromisoformat(f"{month}-01") if month is not None else current_month
    except ValueError:
        raise HTTPException(status_code=422, detail="Choose a valid UTC calendar month.") from None
    if selected > current_month:
        raise HTTPException(status_code=422, detail="Choose the current month or an earlier month.")
    rows = monthly_usage(session, reviewer.municipality_id, selected)
    requests = sum(row.requests for row in rows)
    priced = sum(row.priced for row in rows)
    return templates.TemplateResponse(request, "provider_usage.html", {
        "reviewer": reviewer,
        "month": selected.isoformat()[:7],
        "current_month": current_month.isoformat()[:7],
        "rows": rows,
        "requests": requests,
        "priced": priced,
        "cost": sum(
            (row.estimated_cost_usd for row in rows if row.estimated_cost_usd is not None), Decimal(0),
        ) if priced else None,
        "daily_limit": request.app.state.groq_daily_request_limit,
        "monthly_limit": request.app.state.groq_monthly_request_limit,
    })
