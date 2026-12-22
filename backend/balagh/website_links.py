# Single-use, short-lived citizen website grants and authenticated sessions bound to Telegram identity.
from base64 import urlsafe_b64encode
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from hmac import digest
from secrets import token_hex
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from balagh.config import Settings
from balagh.jobs import JobError
from balagh.models import (
    CitizenAccount,
    CitizenWebSession,
    TelegramJob,
    WebsiteLoginToken,
)

CITIZEN_COOKIE = "__Host-balagh_citizen"


# Store hashes of opaque login/session tokens rather than the raw credentials.
def token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


# Resolve a nonexpired, authorized citizen web session from its token.
def find_citizen_session(session: Session, credential: str, now: datetime) -> CitizenWebSession | None:
    if len(credential) != 43:
        return None
    return session.scalar(
        select(CitizenWebSession)
        .join(CitizenAccount)
        .where(
            CitizenWebSession.token_hash == token_hash(credential),
            CitizenWebSession.expires_at > now,
            CitizenWebSession.revoked_at.is_(None),
            CitizenAccount.blocked.is_(False),
        )
    )


# Issue, exchange and validate secure browser entry links without exposing other citizens' report access.
@dataclass(frozen=True)
class WebsiteLinks:
    origin: str
    key: bytes = field(repr=False)
    lifetime: timedelta

    @classmethod
    def from_settings(cls, settings: Settings) -> "WebsiteLinks | None":
        if not settings.app_base_url:
            return None
        parts = urlsplit(settings.app_base_url)
        if (
            parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.path not in ("", "/") or parts.query or parts.fragment
        ):
            raise ValueError("Set APP_BASE_URL to a public HTTPS origin.")
        secret = settings.staff_session_secret.get_secret_value()
        key = digest(secret.encode(), b"balagh-citizen-website-link", "sha256")
        return cls(f"https://{parts.netloc.casefold()}", key,
                   timedelta(seconds=settings.website_auth_token_ttl_seconds))

    def token(self, nonce: str) -> str:
        # The durable outbox keeps a nonce. A database snapshot alone cannot derive a link.
        result = digest(self.key, bytes.fromhex(nonce), "sha256")
        return urlsafe_b64encode(result).rstrip(b"=").decode("ascii")

    def enqueue(self, session: Session, citizen_id: int, event_key: str, now: datetime) -> None:
        nonce = token_hex(32)
        session.add(WebsiteLoginToken(
            token_hash=token_hash(self.token(nonce)), citizen_id=citizen_id,
            expires_at=now + self.lifetime,
        ))
        session.add(TelegramJob(
            event_key=event_key, payload={"chat_id": citizen_id, "website_nonce": nonce},
        ))

    def delivery_payload(self, session: Session, payload: dict, now: datetime) -> dict:
        try:
            token = self.token(payload["website_nonce"])
        except (ValueError, TypeError):
            raise JobError("Website link is invalid", retryable=False) from None
        grant = session.get(WebsiteLoginToken, token_hash(token))
        if (
            grant is None or grant.citizen_id != payload.get("chat_id")
            or grant.used_at is not None or grant.expires_at <= now
        ):
            raise JobError("Website link is no longer valid", retryable=False)
        return {
            "chat_id": grant.citizen_id,
            "text": f"رابط متابعة بلاغاتك (صالح مرة واحدة):\n{self.origin}/citizen#token={token}",
        }
