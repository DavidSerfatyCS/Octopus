"""OpenRouter chat client: one request, retries, usage accounting."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from octopus.config import Settings

DEFAULT_TIMEOUT_SECONDS = 120.0
MAX_RETRIES = 2
BACKOFF_BASE_SECONDS = 0.5
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

APP_REFERER = "https://github.com/DavidSerfatyCS/Octopus"
APP_TITLE = "Octopus"

REDACTED = "<redacted>"


class ModelError(RuntimeError):
    """A model request failed; the message is a single readable line."""


@dataclass(frozen=True, slots=True)
class ChatResult:
    """One model reply plus the measurements the UI will later display."""

    content: str | None
    tool_calls: list[dict[str, Any]]
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost_usd: float | None = None
    elapsed_seconds: float = 0.0
    attempts: int = 1
    raw: dict[str, Any] = field(default_factory=dict)


def _headers(settings: Settings) -> dict[str, str]:
    """Build request headers; the API key appears only here."""
    return {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": APP_REFERER,
        "X-Title": APP_TITLE,
    }


def _build_payload(
    model: str,
    messages: Sequence[Mapping[str, Any]],
    tools: Sequence[Mapping[str, Any]] | None,
    max_tokens: int | None,
) -> dict[str, Any]:
    """Assemble the chat-completions body, asking for usage accounting."""
    payload: dict[str, Any] = {
        "model": model,
        "messages": list(messages),
        "usage": {"include": True},
    }
    if tools is not None:
        payload["tools"] = list(tools)
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    return payload


def _redact(text: str, secret: str) -> str:
    """Make sure a server message can never echo the API key."""
    if not secret:
        return text
    return text.replace(secret, REDACTED)


def _one_line(text: str) -> str:
    """Collapse whitespace so an error stays on one line."""
    return " ".join(text.split())


def _server_detail(response: httpx.Response) -> str | None:
    """Return OpenRouter's own error message, if the body carries one."""
    try:
        data = response.json()
    except ValueError:
        return None

    if not isinstance(data, dict):
        return None

    error = data.get("error")
    if isinstance(error, dict):
        message = error.get("message")
    elif isinstance(error, str):
        message = error
    else:
        message = None

    if isinstance(message, str) and message.strip():
        return _one_line(message)
    return None


def _error_message(response: httpx.Response, model: str, secret: str) -> str:
    """Map a non-retryable HTTP status to one clear line."""
    status = response.status_code
    detail = _server_detail(response)

    if status == 401:
        message = "OpenRouter rejected the API key (401). Check OPENROUTER_API_KEY."
    elif status == 402:
        message = "OpenRouter reports insufficient credits (402)."
    elif status == 404:
        message = f"Unknown model {model!r} (404)."
    elif status == 400:
        message = "Bad request (400)"
        message += f": {detail}" if detail else "."
    else:
        message = f"OpenRouter request failed with HTTP {status}"
        message += f": {detail}" if detail else "."

    return _redact(message, secret)


def _as_int(value: Any) -> int | None:
    """Accept an integer token count, ignore anything else."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _as_float(value: Any) -> float | None:
    """Accept a numeric cost, ignore anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _parse_response(
    response: httpx.Response, *, elapsed_seconds: float, attempts: int
) -> ChatResult:
    """Turn a successful HTTP response into a ``ChatResult``."""
    try:
        data = response.json()
    except ValueError:
        raise ModelError("OpenRouter returned a response that was not valid JSON.") from None

    if not isinstance(data, dict):
        raise ModelError("OpenRouter returned an unexpected response body.")

    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ModelError("OpenRouter response did not include any choices.")

    first = choices[0]
    if not isinstance(first, dict):
        raise ModelError("OpenRouter returned a malformed choice.")

    message = first.get("message")
    if not isinstance(message, dict):
        message = {}

    tool_calls = message.get("tool_calls")
    usage = data.get("usage")
    if not isinstance(usage, dict):
        usage = {}

    return ChatResult(
        content=message.get("content"),
        tool_calls=list(tool_calls) if isinstance(tool_calls, list) else [],
        finish_reason=first.get("finish_reason"),
        prompt_tokens=_as_int(usage.get("prompt_tokens")),
        completion_tokens=_as_int(usage.get("completion_tokens")),
        cost_usd=_as_float(usage.get("cost")),
        elapsed_seconds=elapsed_seconds,
        attempts=attempts,
        raw=data,
    )


def _backoff_seconds(attempt: int) -> float:
    """Short exponential backoff: 0.5 s, then 1.0 s."""
    return BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))


def chat(
    settings: Settings,
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    tools: Sequence[Mapping[str, Any]] | None = None,
    max_tokens: int | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> ChatResult:
    """Send one chat-completions request and return the reply with measurements.

    ``tools`` is a pass-through for milestone 3; this client never executes
    them. ``transport`` and ``sleep`` are injectable so tests stay offline and
    instant.
    """
    url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"
    payload = _build_payload(model, messages, tools, max_tokens)
    headers = _headers(settings)

    started = time.perf_counter()
    attempts = 0

    with httpx.Client(timeout=timeout_seconds, transport=transport) as client:
        while True:
            attempts += 1
            try:
                response = client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException:
                if attempts > MAX_RETRIES:
                    raise ModelError(
                        f"OpenRouter request timed out after {attempts} attempts."
                    ) from None
                sleep(_backoff_seconds(attempts))
                continue
            except httpx.RequestError:
                if attempts > MAX_RETRIES:
                    raise ModelError(
                        f"Network error while contacting OpenRouter "
                        f"after {attempts} attempts."
                    ) from None
                sleep(_backoff_seconds(attempts))
                continue

            if response.status_code in RETRYABLE_STATUS_CODES and attempts <= MAX_RETRIES:
                sleep(_backoff_seconds(attempts))
                continue

            if response.status_code >= 300:
                raise ModelError(
                    _error_message(response, model, settings.openrouter_api_key)
                )

            elapsed = time.perf_counter() - started
            return _parse_response(response, elapsed_seconds=elapsed, attempts=attempts)
