from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import replace
from typing import Any, Iterable
from urllib.error import HTTPError

from backend.config.settings import Settings

from .mistral_client import ChatCompletionsClient, MistralChatClient, MistralChatConfig
from .prompt_composer import ChatMessage


class OpenAIChatClient(ChatCompletionsClient):
    provider = "OpenAI"

    def __init__(self, settings: Settings, config: MistralChatConfig, *, persona: bool = False) -> None:
        super().__init__(
            settings.openai_api_key.strip(),
            replace(
                config,
                model=settings.openai_persona_model if persona else settings.openai_model,
                endpoint="https://api.openai.com/v1/chat/completions",
            ),
        )

    def _build_payload(self, messages: Iterable[ChatMessage], stream: bool) -> dict[str, Any]:
        return {
            "model": self.config.model,
            "messages": list(messages),
            "max_completion_tokens": self.config.max_tokens,
            "stream": stream,
            "store": False,
        }

    def _http_error(self, exc: HTTPError) -> RuntimeError:
        # Upstream error bodies can contain request data. Keep it out of API responses.
        request_id = exc.headers.get("x-request-id") if exc.headers else None
        suffix = f", request {request_id}" if request_id else ""
        return RuntimeError(f"OpenAI API returned HTTP {exc.code}{suffix}")

    def structured_chat(
        self, messages: list[ChatMessage], response_format: dict[str, Any]
    ) -> str:
        payload = self._build_payload(messages, stream=False)
        payload["response_format"] = response_format
        response = self._post_json(payload)
        text = self._extract_chat_text(response)
        if response["choices"][0].get("finish_reason") != "stop" or not text:
            raise RuntimeError("OpenAI did not complete the structured response")
        return text


def create_text_chat_client(
    settings: Settings, config: MistralChatConfig, *, persona: bool = False
) -> ChatCompletionsClient:
    if settings.text_generation_provider == "openai":
        if persona:
            config = replace(config, max_tokens=max(config.max_tokens, 480))
        return OpenAIChatClient(settings, config, persona=persona)
    if persona and config.model in {"mistral-large-latest", "mistral-large-4", "mistral-large-4-0"}:
        config = replace(config, reasoning_effort="low", max_tokens=max(config.max_tokens, 1024))
    return MistralChatClient(api_key=settings.mistral_api_key, config=config)


def _make_openai_strict(schema: dict[str, Any]) -> None:
    """Keep optional object properties nullable in OpenAI's all-required schema."""
    if "const" in schema:
        schema["enum"] = [schema.pop("const")]
    if "properties" in schema:
        properties = schema["properties"]
        optional = properties.keys() - set(schema.get("required", []))
        for name, field_schema in properties.items():
            _make_openai_strict(field_schema)
            if name in optional:
                properties[name] = {"anyOf": [field_schema, {"type": "null"}]}
        schema["required"] = list(properties)
    if "items" in schema:
        _make_openai_strict(schema["items"])


async def complete_openai_json(
    settings: Settings,
    prompt: str,
    response_format: dict[str, Any],
    *,
    max_tokens: int,
    timeout_seconds: float = MistralChatConfig.timeout_seconds,
    persona: bool = False,
    system_prompt: str = "",
) -> str:
    strict_format = deepcopy(response_format)
    _make_openai_strict(strict_format["json_schema"]["schema"])
    config = MistralChatConfig(max_tokens=max_tokens, timeout_seconds=timeout_seconds)
    client = OpenAIChatClient(settings, config, persona=persona)
    messages: list[ChatMessage] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    return await asyncio.to_thread(client.structured_chat, messages, strict_format)
