# Reserve Groq requests against shared UTC limits and store usage, estimated cost and municipal attribution.
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from balagh.config import GroqModelRates, Settings
from balagh.jobs import JobError
from balagh.models import DEMO_MUNICIPALITY, ProviderRequest

ProviderOperation = Literal["transcription", "vision", "triage", "knowledge"]
_municipality = ContextVar("provider_municipality", default=DEMO_MUNICIPALITY)
logger = logging.getLogger(__name__)


@contextmanager
def provider_municipality(municipality_id: str):
    token = _municipality.set(municipality_id)
    try:
        yield
    finally:
        _municipality.reset(token)


def token_count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= 2_147_483_647 else None


# Extract supported token or audio usage from the provider response.
def usage_amounts(operation: ProviderOperation, response: dict) -> dict:
    if operation == "transcription":
        seconds = response.get("duration")
        if type(seconds) in (int, float) and 0 < seconds <= 86_400:
            return {"audio_seconds": Decimal(str(seconds))}
        return {}
    usage = response.get("usage")
    if not isinstance(usage, dict):
        return {}
    return {
        "input_tokens": token_count(usage.get("prompt_tokens")),
        "output_tokens": token_count(usage.get("completion_tokens")),
    }


# Apply the configured rates when enough usage metadata is available.
def estimate_cost(amounts: dict, rates: GroqModelRates | None) -> Decimal | None:
    if rates is None:
        return None
    if "audio_seconds" in amounts and rates.audio_per_hour is not None:
        # Groq bills a minimum of ten seconds for a transcription.
        return max(amounts["audio_seconds"], Decimal(10)) * rates.audio_per_hour / 3600
    input_tokens = amounts.get("input_tokens")
    output_tokens = amounts.get("output_tokens")
    if (
        input_tokens is not None and output_tokens is not None
        and rates.input_per_million is not None and rates.output_per_million is not None
    ):
        return (input_tokens * rates.input_per_million + output_tokens * rates.output_per_million) / 1_000_000
    return None


class GroqUsage:
    def __init__(self, sessions: sessionmaker[Session], settings: Settings) -> None:
        self.sessions = sessions
        self.daily_limit = settings.groq_daily_request_limit
        self.monthly_limit = settings.groq_monthly_request_limit
        self.rates = settings.groq_model_rates_usd

    # Reserve an attempt transactionally before dispatch to enforce daily and monthly budgets.
    def reserve(self, operation: ProviderOperation, model: str) -> int:
        try:
            with self.sessions.begin() as session:
                # Serialize reservations for the shared credential within this database schema.
                session.execute(select(func.pg_advisory_xact_lock(
                    func.hashtext("balagh:provider:groq"), func.hashtext(func.current_schema()),
                )))
                now = session.scalar(select(func.clock_timestamp())).astimezone(UTC)
                day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
                if self.daily_limit is not None or self.monthly_limit is not None:
                    daily, monthly = session.execute(select(
                        func.count().filter(ProviderRequest.requested_at >= day_start),
                        func.count(),
                    ).where(
                        ProviderRequest.provider == "groq",
                        ProviderRequest.requested_at >= day_start.replace(day=1),
                        ProviderRequest.requested_at <= now,
                    )).one()
                    if self.daily_limit is not None and daily >= self.daily_limit:
                        raise JobError("Groq daily request limit reached", retryable=False)
                    if self.monthly_limit is not None and monthly >= self.monthly_limit:
                        raise JobError("Groq monthly request limit reached", retryable=False)
                entry = ProviderRequest(
                    municipality_id=_municipality.get(), provider="groq",
                    model=model, operation=operation, requested_at=now,
                )
                session.add(entry)
                session.flush()
                return entry.id
        except DBAPIError:
            raise JobError("Groq usage could not be reserved") from None

    # Finalize usage and optional cost for the reserved attempt without storing request content.
    def finish(
        self, request_id: int, operation: ProviderOperation, model: str, response: dict | None,
    ) -> None:
        amounts = usage_amounts(operation, response) if response is not None else {}
        try:
            with self.sessions.begin() as session:
                session.execute(update(ProviderRequest).where(
                    ProviderRequest.id == request_id,
                    ProviderRequest.outcome == "reserved",
                ).values(
                    outcome="responded" if response is not None else "failed",
                    estimated_cost_usd=estimate_cost(amounts, self.rates.get(model)),
                    **amounts,
                ))
        except DBAPIError:
            # The reservation still counts toward the cap if recording the outcome fails.
            logger.warning("Groq outcome recording failed for provider_request_id=%s", request_id)


# Aggregate the authorized municipality's provider usage for the selected month.
def monthly_usage(session: Session, municipality_id: str, month: date):
    start = datetime(month.year, month.month, 1, tzinfo=UTC)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return session.execute(select(
        ProviderRequest.provider,
        ProviderRequest.model,
        ProviderRequest.operation,
        func.count().label("requests"),
        func.count().filter(ProviderRequest.outcome == "responded").label("responded"),
        func.count().filter(ProviderRequest.outcome == "failed").label("failed"),
        func.count().filter(ProviderRequest.outcome == "reserved").label("reserved"),
        func.sum(ProviderRequest.input_tokens).label("input_tokens"),
        func.sum(ProviderRequest.output_tokens).label("output_tokens"),
        func.sum(ProviderRequest.audio_seconds).label("audio_seconds"),
        func.count(ProviderRequest.estimated_cost_usd).label("priced"),
        func.sum(ProviderRequest.estimated_cost_usd).label("estimated_cost_usd"),
    ).where(
        ProviderRequest.municipality_id == municipality_id,
        ProviderRequest.requested_at >= start,
        ProviderRequest.requested_at < end,
    ).group_by(
        ProviderRequest.provider, ProviderRequest.model, ProviderRequest.operation,
    ).order_by(
        ProviderRequest.provider, ProviderRequest.model, ProviderRequest.operation,
    )).all()
