from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Generator, Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from backend.config.runtime import get_runtime_config

from .prompt_composer import ChatMessage


class MistralClientError(RuntimeError):
    """Raised for Mistral API request/response failures."""


@dataclass(frozen=True)
class MistralChatConfig:
    _runtime = get_runtime_config().mistral_chat
    model: str = _runtime.model
    temperature: float = _runtime.temperature
    top_p: float = _runtime.top_p
    max_tokens: int = _runtime.max_tokens
    timeout_seconds: float = _runtime.timeout_seconds
    endpoint: str = _runtime.endpoint
    reasoning_effort: str | None = None


class ChatCompletionsClient:
    """Shared HTTP transport for compatible chat completions APIs."""

    provider = "Chat Completions"
    error_type = RuntimeError

    def __init__(self, api_key: str, config: MistralChatConfig) -> None:
        self.config = config
        self.api_key = api_key

    def chat(self, messages: Iterable[ChatMessage]) -> str:
        payload = self._build_payload(messages=messages, stream=False)
        response_obj = self._post_json(payload)
        text = self._extract_chat_text(response_obj)
        if not text:
            raise self.error_type(f"{self.provider} returned an empty response")
        return text

    def stream_chat(self, messages: Iterable[ChatMessage]) -> Generator[str, None, None]:
        payload = self._build_payload(messages=messages, stream=True)
        request = self._build_request(payload)

        try:
            with urlopen(request, timeout=self.config.timeout_seconds) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line or not line.startswith("data:"):
                        continue

                    data = line[5:].strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        break

                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        continue

                    chunk = self._extract_stream_text(event)
                    if chunk:
                        yield chunk
        except HTTPError as exc:
            raise self._http_error(exc) from exc
        except URLError as exc:
            raise self.error_type(f"Failed to reach {self.provider} API: {exc}") from exc

    def _build_payload(self, messages: Iterable[ChatMessage], stream: bool) -> dict[str, Any]:
        return {
            "model": self.config.model,
            "messages": list(messages),
            "temperature": self.config.temperature,
            "top_p": self.config.top_p,
            "max_tokens": self.config.max_tokens,
            "stream": stream,
        }

    def _build_request(self, payload: dict[str, Any]) -> Request:
        body = json.dumps(payload).encode("utf-8")
        return Request(
            url=self.config.endpoint,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )

    def _post_json(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = self._build_request(payload)

        try:
            with urlopen(request, timeout=self.config.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as exc:
            raise self._http_error(exc) from exc
        except URLError as exc:
            raise self.error_type(f"Failed to reach {self.provider} API: {exc}") from exc

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise self.error_type(f"{self.provider} returned invalid JSON") from exc

        if not isinstance(parsed, dict):
            raise self.error_type(f"{self.provider} returned an unexpected payload type")
        return parsed

    def _extract_chat_text(self, response_obj: dict[str, Any]) -> str:
        choices = response_obj.get("choices")
        if not isinstance(choices, list) or not choices:
            raise self.error_type(f"{self.provider} response missing choices")

        first = choices[0]
        if not isinstance(first, dict):
            raise self.error_type(f"{self.provider} choice payload is invalid")

        message = first.get("message")
        if not isinstance(message, dict):
            raise self.error_type(f"{self.provider} response missing message")

        return self._normalize_content(message.get("content"), strip=True)

    def _extract_stream_text(self, event: dict[str, Any]) -> str:
        choices = event.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""

        first = choices[0]
        if not isinstance(first, dict):
            return ""

        delta = first.get("delta")
        if not isinstance(delta, dict):
            return ""

        return self._normalize_content(delta.get("content"), strip=False)

    def _normalize_content(self, content: Any, strip: bool) -> str:
        if isinstance(content, str):
            return content.strip() if strip else content

        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text = item.get("text") or item.get("content")
                    if isinstance(text, str):
                        parts.append(text)
            joined = "".join(parts)
            return joined.strip() if strip else joined

        return ""

    def _http_error(self, exc: HTTPError) -> RuntimeError:
        try:
            body = exc.read().decode("utf-8", errors="ignore")
        except Exception:
            body = ""

        detail = body.strip() or f"HTTP {exc.code}"
        return self.error_type(f"{self.provider} API error: {detail}")


class MistralChatClient(ChatCompletionsClient):
    """Mistral chat and streaming using the configured model and sampling settings."""

    provider = "Mistral"
    error_type = MistralClientError

    def __init__(self, api_key: str | None = None, config: MistralChatConfig | None = None) -> None:
        resolved_key = (api_key or os.getenv("MISTRAL_API_KEY") or "").strip()
        if not resolved_key:
            raise ValueError("MISTRAL_API_KEY is required")
        super().__init__(resolved_key, config or MistralChatConfig())

    def _build_payload(self, messages: Iterable[ChatMessage], stream: bool) -> dict[str, Any]:
        payload = super()._build_payload(messages, stream)
        if self.config.reasoning_effort is not None:
            payload["reasoning_effort"] = self.config.reasoning_effort
        return payload
