from contextlib import asynccontextmanager
from datetime import timedelta
from logging import getLogger
from secrets import compare_digest
from time import perf_counter
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from balagh.config import Settings
from balagh.db import open_database
from balagh.intake import Update, process_update
from balagh.models import DEMO_MUNICIPALITY, Municipality
from balagh.staff import STAFF_SESSION_LIFETIME, DatabaseSession
from balagh.staff import router as staff_router
from balagh.staff_accounts import router as staff_accounts_router
from balagh.staff_notifications import router as staff_notifications_router
from balagh.staff_triage import router as staff_triage_router
from balagh.staff_workflow import router as staff_workflow_router
from balagh_ui import STATIC_DIR

logger = getLogger("uvicorn.error")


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

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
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
    app.include_router(staff_notifications_router)
    app.include_router(staff_workflow_router)
    app.include_router(staff_triage_router)

    @app.middleware("http")
    async def response_metadata(request: Request, call_next):
        started = perf_counter()
        response = await call_next(request)
        if request.url.path.startswith("/staff"):
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path == "/telegram/webhook":
            logger.info(
                "Telegram webhook returned %s in %.1f ms",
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

    @app.get("/")
    def index(request: Request) -> RedirectResponse:
        target = "staff_queue" if "staff_token" in request.session else "staff_login"
        return RedirectResponse(request.url_for(target).path, status_code=303)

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
        if chat_id is None or chat_id not in permitted_chats:
            logger.warning("Telegram update ignored because the chat context was unauthorized.")
            return {"ok": True}
        with session.begin():
            return process_update(session, update, chat_id, draft_idle_timeout)

    return app
