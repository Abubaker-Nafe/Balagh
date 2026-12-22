# Staff report map route that applies shared report scope and submission-date filters.
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request

from balagh.management import ReportFilters, report_conditions, reporting_window
from balagh.report_map import geographic_counts, map_payload, map_pins
from balagh.staff import DatabaseSession, PageReviewer, require_action, templates

router = APIRouter(prefix="/staff")


@router.get("/map")
def staff_map(
    request: Request, session: DatabaseSession, reviewer: PageReviewer,
    filters: Annotated[ReportFilters, Query()],
):
    require_action(reviewer, "view_map")
    window = reporting_window(filters, reviewer, datetime.now(UTC).date())
    conditions = report_conditions(window, reviewer)
    pins, more = map_pins(session, conditions)
    hotspots = geographic_counts(session, conditions)
    return templates.TemplateResponse(request, "staff_map.html", {
        "reviewer": reviewer, "window": window, "pins": pins[:25], "hotspots": hotspots[:25], "more": more,
        "map": map_payload(pins, hotspots, request.app.state.map_tiles),
    })
