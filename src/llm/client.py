"""Async LiteLLM client wrapper used by the agent runtime."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any, cast

from litellm import acompletion
from pydantic import BaseModel, ConfigDict, Field

Message = Mapping[str, Any]
ToolSpec = Mapping[str, Any]


class LLMResponse(BaseModel):
    """Normalized response from a LiteLLM chat completion call."""

    model_config = ConfigDict(extra="forbid")

    model: str
    content: str | None = None
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, Any] | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class LiteLLMClientError(Exception):
    """Raised when LiteLLM completion fails after all retries."""


class LiteLLMClient:
    """Small retrying wrapper around ``litellm.acompletion``."""

    def __init__(
        self,
        *,
        api_base: str | None = None,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.5,
    ) -> None:
        if timeout_seconds <= 0:
            msg = "timeout_seconds must be greater than 0"
            raise ValueError(msg)
        if max_retries < 0:
            msg = "max_retries must be zero or greater"
            raise ValueError(msg)
        if retry_backoff_seconds < 0:
            msg = "retry_backoff_seconds must be zero or greater"
            raise ValueError(msg)

        self.api_base = api_base
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.retry_backoff_seconds = retry_backoff_seconds

    async def complete(
        self,
        *,
        model: str,
        messages: Sequence[Message],
        max_tokens: int,
        tools: Sequence[ToolSpec] | None = None,
        temperature: float = 0.2,
        timeout_seconds: float | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        """Call LiteLLM and return a normalized response for the agent loop."""

        if not model:
            msg = "model must not be empty"
            raise ValueError(msg)
        if max_tokens <= 0:
            msg = "max_tokens must be greater than 0"
            raise ValueError(msg)

        payload: dict[str, Any] = {
            "model": model,
            "messages": [dict(message) for message in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "timeout": timeout_seconds or self.timeout_seconds,
        }
        if self.api_base:
            payload["api_base"] = self.api_base
        if tools:
            payload["tools"] = [dict(tool) for tool in tools]
        payload.update(kwargs)

        if self.api_base:
            response = await self._complete_with_retries(
                {
                    **payload,
                    "model": f"openai/{model}",
                    "api_key": "litellm-proxy",
                },
            )
        else:
            response = await self._complete_with_retries(payload)
        return self._normalize_response(response, model)

    async def _complete_with_retries(self, payload: Mapping[str, Any]) -> Any:
        attempts = self.max_retries + 1
        last_error: Exception | None = None

        for attempt in range(attempts):
            try:
                return await acompletion(**dict(payload))
            except asyncio.CancelledError:
                raise
            except Exception as error:
                last_error = error
                if attempt == attempts - 1:
                    break
                if self.retry_backoff_seconds:
                    await asyncio.sleep(self.retry_backoff_seconds * (2**attempt))

        msg = "LiteLLM completion failed after retries"
        raise LiteLLMClientError(msg) from last_error

    @classmethod
    def _normalize_response(cls, response: Any, requested_model: str) -> LLMResponse:
        raw = cls._to_dict(response)
        choices = cls._get_value(response, "choices") or []
        first_choice = choices[0] if choices else {}
        message = cls._get_value(first_choice, "message") or {}
        content = cls._get_value(message, "content")
        tool_calls = cls._normalize_tool_calls(cls._get_value(message, "tool_calls") or [])
        usage = cls._to_optional_dict(cls._get_value(response, "usage"))
        response_model = cls._get_value(response, "model") or requested_model

        return LLMResponse(
            model=str(response_model),
            content=cast(str | None, content),
            tool_calls=tool_calls,
            usage=usage,
            raw=raw,
        )

    @staticmethod
    def _get_value(value: Any, key: str) -> Any:
        if isinstance(value, Mapping):
            return value.get(key)
        return getattr(value, key, None)

    @classmethod
    def _to_dict(cls, value: Any) -> dict[str, Any]:
        if isinstance(value, Mapping):
            return dict(value)
        model_dump = getattr(value, "model_dump", None)
        if callable(model_dump):
            return cast(dict[str, Any], model_dump())
        return {}

    @classmethod
    def _to_optional_dict(cls, value: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        return cls._to_dict(value)

    @classmethod
    def _normalize_tool_calls(cls, tool_calls: Sequence[Any]) -> list[dict[str, Any]]:
        return [cls._to_dict(tool_call) for tool_call in tool_calls]
