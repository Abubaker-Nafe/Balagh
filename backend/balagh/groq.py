from typing import Any

import httpx

from balagh.jobs import JobError
from balagh.provider_usage import GroqUsage, ProviderOperation


class GroqClient:
    def __init__(
        self, api_key: str, client: httpx.Client, usage: GroqUsage | None = None,
    ) -> None:
        self._client = client
        self._api_key = api_key.strip()
        self._usage = usage

    def post(
        self, endpoint: str, *, operation: ProviderOperation, model: str, **request: Any,
    ) -> dict:
        if not self._api_key:
            raise JobError("Groq API key is missing", retryable=False)
        if self._usage is None:
            return self._post(endpoint, **request)
        request_id = self._usage.reserve(operation, model)
        body = None
        try:
            body = self._post(endpoint, **request)
            return body
        finally:
            self._usage.finish(request_id, operation, model, body)

    def _post(self, endpoint: str, **request: Any) -> dict:
        try:
            response = self._client.post(
                f"https://api.groq.com/openai/v1/{endpoint}",
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=20.0,
                **request,
            )
        except httpx.RequestError:
            raise JobError("Groq connection or response timeout") from None
        if not response.is_success:
            status = response.status_code
            retry_after = response.headers.get("Retry-After", "")
            raise JobError(
                f"Groq request failed ({status})",
                retryable=status in (408, 429) or status >= 500,
                retry_after=int(retry_after)
                if retry_after.isascii() and retry_after.isdecimal()
                else 0,
            )
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise JobError("Groq returned an invalid response")
        return body

    def complete(self, payload: dict, *, operation: ProviderOperation = "triage") -> str | None:
        if payload["model"] == "qwen/qwen3.8-27b":
            payload = {**payload, "reasoning_effort": "none"}
        response = self.post(
            "chat/completions", operation=operation, model=payload["model"], json=payload,
        )
        try:
            choice = response["choices"][0]
            content = (
                choice["message"]["content"]
                if choice["finish_reason"] == "stop"
                else None
            )
        except (IndexError, KeyError, TypeError):
            return None
        return content if isinstance(content, str) else None
