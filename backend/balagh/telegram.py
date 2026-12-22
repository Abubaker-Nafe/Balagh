# Telegram Bot API adapter for update/webhook operations, file downloads and message delivery.
import re
from typing import Any

import httpx

from balagh.jobs import JobError


class TelegramError(JobError):
    pass


# Centralize token-authenticated HTTP calls and translate Telegram errors into worker-understood errors.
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

    def send_message(self, payload: dict[str, Any]) -> int | None:
        result = self.call("sendMessage", payload)
        message_id = result.get("message_id") if isinstance(result, dict) else None
        return message_id if type(message_id) is int and message_id > 0 else None

    def download_file(self, file_id: str, limit: int) -> bytes:
        file = self.call("getFile", {"file_id": file_id})
        path = file.get("file_path") if isinstance(file, dict) else None
        if (
            not isinstance(path, str)
            or not re.fullmatch(r"[A-Za-z0-9_./-]+", path)
            or any(part in ("", ".", "..") for part in path.split("/"))
        ):
            raise TelegramError("Telegram did not provide a file path")
        size = file.get("file_size")
        if isinstance(size, int) and size > limit:
            raise TelegramError("Telegram file is too large", retryable=False)

        data = bytearray()
        try:
            with self._client.stream(
                "GET",
                f"https://api.telegram.org/file/bot{self._token}/{path}",
                follow_redirects=False,
            ) as response:
                if not response.is_success:
                    status = response.status_code
                    raise TelegramError(
                        f"Telegram file download failed ({status})",
                        retryable=status in (404, 429) or status >= 500,
                    )
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > limit:
                        raise TelegramError(
                            "Telegram file is too large", retryable=False
                        )
                    data.extend(chunk)
        except httpx.RequestError:
            raise TelegramError("Telegram file download timed out") from None
        return bytes(data)
