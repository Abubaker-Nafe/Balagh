# FastAPI composition root for dependencies, feature settings, templates, middleware, staff/citizen routes and Telegram webhook.
from contextlib import asynccontextmanager
from datetime import timedelta
from logging import getLogger
from secrets import compare_digest
from time import perf_counter
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from balagh.analytics_db import AnalyticsReader
from balagh.citizen import router as citizen_router
from balagh.config import Settings
from balagh.db import open_database
from balagh.intake import Update, process_update
from balagh.knowledge_parser import MAX_FILE_BYTES
from balagh.models import DEMO_MUNICIPALITY, Municipality
from balagh.report_map import MapTiles
from balagh.staff import STAFF_SESSION_LIFETIME, DatabaseSession, templates
from balagh.staff import router as staff_router
from balagh.staff_accounts import router as staff_accounts_router
from balagh.staff_ai_settings import router as staff_ai_settings_router
from balagh.staff_analytics import api_router as staff_analytics_api
from balagh.staff_analytics import router as staff_analytics_router
from balagh.staff_audit import api_router as staff_audit_api
from balagh.staff_audit import router as staff_audit_router
from balagh.staff_knowledge import public_router as public_knowledge_router
from balagh.staff_knowledge import router as staff_knowledge_router
from balagh.staff_map import router as staff_map_router
from balagh.staff_notifications import router as staff_notifications_router
from balagh.staff_provider_usage import router as staff_provider_usage_router
from balagh.staff_triage import router as staff_triage_router
from balagh.staff_workflow import router as staff_workflow_router
from balagh.staff_workload import api_router as staff_exports_api
from balagh.staff_workload import router as staff_workload_router
from balagh.website_links import WebsiteLinks
from balagh_ui import STATIC_DIR

logger = getLogger("uvicorn.error")
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


# Build the application using validated settings, database sessions, shared security middleware and configured routers.
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    session_secret = settings.staff_session_secret.get_secret_value()
    if len(session_secret) < 32:
        raise ValueError(
            "Set STAFF_SESSION_SECRET to a random value of at least 32 characters."
        )
    webhook_secret = settings.telegram_webhook_secret.get_secret_value().encode()
    permitted_chats = settings.test_chat_ids()
    draft_idle_timeout = timedelta(minutes=settings.draft_idle_minutes)
    engine = open_database(settings.database_url, settings.database_schema)
    analytics_url = settings.analytics_database_url.get_secret_value()
    analytics = AnalyticsReader(open_database(analytics_url, settings.database_schema)) if analytics_url else None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
            if analytics is not None:
                analytics.engine.dispose()
            engine.dispose()

    app = FastAPI(
        title="Balagh",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "auto_configure": False,
        },
    )
    app.state.sessions = sessionmaker(engine)
    app.state.website_links = WebsiteLinks.from_settings(settings)
    app.state.media_signer = URLSafeTimedSerializer(session_secret, salt="balagh-staff-media")
    app.state.pilot_image_max_bytes = settings.pilot_image_max_bytes
    app.state.information_wait = timedelta(hours=settings.information_wait_hours)
    app.state.knowledge_base_enabled = settings.knowledge_base_enabled or settings.jenin_rag_enabled
    app.state.staff_agent_jobs_enabled = settings.staff_agent_jobs_enabled
    app.state.worker_health_enabled = settings.worker_health_enabled
    app.state.jenin_rag_enabled = settings.jenin_rag_enabled
    app.state.jenin_policy_municipality = settings.jenin_municipality_id if settings.jenin_rag_enabled else None
    app.state.municipal_ai_settings_enabled = settings.municipal_ai_settings_enabled
    app.state.groq_usage_enabled = settings.groq_usage_enabled
    app.state.map_tiles = MapTiles.from_config(settings.map_tile_url, settings.map_tile_attribution)
    app.state.analytics_reader = analytics
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        session_cookie="balagh_staff",
        https_only=settings.staff_secure_cookie,
        same_site="lax",
        max_age=int(STAFF_SESSION_LIFETIME.total_seconds()),
    )
    app.mount(
        "/static",
        StaticFiles(directory=STATIC_DIR),
        name="static",
    )
    app.include_router(staff_router)
    app.include_router(staff_accounts_router)
    if settings.municipal_ai_settings_enabled:
        app.state.provider_models = {
            "Voice transcription": settings.groq_asr_model,
            "Photo descriptions": settings.groq_vision_model,
            "Triage": settings.groq_triage_model,
        }
        app.include_router(staff_ai_settings_router)
    if app.state.knowledge_base_enabled:
        app.include_router(staff_knowledge_router)
        app.include_router(public_knowledge_router)
    app.include_router(staff_notifications_router)
    if settings.groq_usage_enabled:
        app.state.groq_daily_request_limit = settings.groq_daily_request_limit
        app.state.groq_monthly_request_limit = settings.groq_monthly_request_limit
        app.include_router(staff_provider_usage_router)
    app.include_router(staff_workflow_router)
    app.include_router(staff_workload_router)
    app.include_router(staff_exports_api)
    app.include_router(staff_audit_router)
    app.include_router(staff_audit_api)
    app.include_router(staff_analytics_router)
    app.include_router(staff_analytics_api)
    app.include_router(staff_map_router)
    app.include_router(staff_triage_router)
    app.include_router(citizen_router)

    @app.middleware("http")
    async def response_metadata(request: Request, call_next):
        started = perf_counter()
        request_id = uuid4().hex
        path = request.url.path
        response = None
        if app.state.knowledge_base_enabled and request.method == "POST" and (
            path.rstrip("/") == "/staff/knowledge"
            or (path.startswith("/staff/knowledge/") and path.rstrip("/").endswith("/versions"))
        ):
            length = request.headers.get("content-length", "")
            if not length.isascii() or not length.isdecimal() or len(length) > 8:
                response = JSONResponse({"detail": "A bounded upload is required."}, status_code=411)
            elif int(length) > MAX_FILE_BYTES + 64 * 1024:
                response = JSONResponse({"detail": "Upload a file of at most 5 MiB."}, status_code=413)
        if response is None:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if path.startswith(("/staff", "/api/v1/staff/", "/api/v1/admin/", "/api/v1/reports/")):
            response.headers["Cache-Control"] = "no-store"
        elif path.startswith(("/citizen", "/knowledge/")) or path == "/api/v1/auth/website-exchange":
            response.headers["Cache-Control"] = "no-store"
            # Signed-in pages submit forms that must carry the same-origin Origin header.
            response.headers["Referrer-Policy"] = "same-origin" if path.startswith("/citizen/") else "no-referrer"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
            )
            if path == "/citizen/map" and app.state.map_tiles.origin:
                response.headers["Content-Security-Policy"] += f"; img-src 'self' {app.state.map_tiles.origin}"
        if path != "/health" or response.status_code != 200:
            # Log the router's template. Paths and query strings can contain private input.
            route = request.scope.get("route")
            logger.info(
                "HTTP request_id=%s method=%s route=%s status=%s elapsed_ms=%.1f",
                request_id,
                request.method if request.method in HTTP_METHODS else "OTHER",
                getattr(route, "path_format", "unmatched"),
                response.status_code,
                (perf_counter() - started) * 1000,
            )
        return response

    @app.exception_handler(DBAPIError)
    async def database_error(request: Request, exc: DBAPIError) -> JSONResponse:
        return JSONResponse(
            status_code=503, content={"detail": "Database temporarily unavailable."}
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "Invalid request."})

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, lang: str = "ar") -> HTMLResponse:
        # The public portal offers both entry points without loading report data.
        target = "staff_queue" if "staff_token" in request.session else "staff_login"
        return templates.TemplateResponse(request, "portal.html", {
            "language": "en" if lang == "en" else "ar",
            "staff_url": request.url_for(target).path,
            "telegram_url": "https://t.me/balagh_bot_bot",
            "staff_signed_in": target == "staff_queue",
        }, headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        })

    @app.get("/health")
    def health(session: DatabaseSession) -> dict[str, str]:
        if (
            session.scalar(
                select(Municipality.id).where(Municipality.id == DEMO_MUNICIPALITY)
            )
            is None
        ):
            raise HTTPException(
                status_code=503, detail="The demo database has not been initialized."
            )
        return {"status": "ok", "database": "ready"}

    @app.post("/telegram/webhook")
    def telegram_webhook(
        update: Update,
        session: DatabaseSession,
        secret: Annotated[str, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = "",
    ) -> dict:
        if not webhook_secret or not compare_digest(secret.encode(), webhook_secret):
            logger.warning("Telegram update rejected because webhook credentials were invalid.")
            raise HTTPException(status_code=403, detail="Invalid webhook credentials.")
        chat_id = update.private_chat_id()
        if chat_id is None or (
            not settings.telegram_public_access_enabled and chat_id not in permitted_chats
        ):
            logger.warning("Telegram update ignored because the chat context was unauthorized.")
            return {"ok": True}
        with session.begin():
            return process_update(
                session, update, chat_id, draft_idle_timeout, pilot=settings.pilot_workflow_enabled,
                information_wait=app.state.information_wait,
                pilot_image_max_bytes=settings.pilot_image_max_bytes,
                website_links=app.state.website_links,
                knowledge_enabled=app.state.knowledge_base_enabled,
                knowledge_municipality=settings.jenin_municipality_id if settings.jenin_rag_enabled else DEMO_MUNICIPALITY,
                knowledge_corpus="jenin" if settings.jenin_rag_enabled else None,
                municipal_ai_settings_enabled=settings.municipal_ai_settings_enabled,
            )

    return app
