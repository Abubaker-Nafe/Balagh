from typing import Any

import httpx


class TelegramError(Exception):
    def __init__(
        self, reason: str, *, retryable: bool = True, retry_after: int = 0
    ) -> None:
        super().__init__(reason)
        self.retryable = retryable
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token: str, client: httpx.Client) -> None:
        self._token = token
        self._client = client

    def call(self, method: str, payload: dict[str, Any]) -> Any:
        try:
            response = self._client.post(
                f"https://api.telegram.org/bot{self._token}/{method}", json=payload
            )
        except httpx.RequestError:
            raise TelegramError("Telegram connection or response timeout") from None

        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.is_success and body.get("ok") is True:
            return body.get("result")

        code = body.get("error_code", response.status_code)
        if not isinstance(code, int):
            code = response.status_code
        if code == 429:
            parameters = body.get("parameters")
            delay = (
                parameters.get("retry_after", 0) if isinstance(parameters, dict) else 0
            )
            raise TelegramError(
                "Telegram rate limit",
                retry_after=delay if isinstance(delay, int) else 0,
            )
        if 400 <= code < 500:
            raise TelegramError(
                f"Telegram rejected the request ({code})", retryable=False
            )
        raise TelegramError(
            f"Telegram unavailable or returned an invalid response ({code})"
        )

    def send_message(self, payload: dict[str, Any]) -> None:
        self.call("sendMessage", payload)
