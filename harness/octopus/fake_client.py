"""Scripted stand-in for the real OpenRouter client."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from octopus.client import ChatResult
from octopus.config import Settings


class FakeChatClient:
    """Return pre-scripted results in order, so callers can run without a network.

    The public ``chat`` signature matches ``octopus.client.chat``; the real
    client and this fake are interchangeable behind that call.
    """

    def __init__(self, results: Sequence[ChatResult]) -> None:
        self._results = list(results)
        self.calls: list[dict[str, Any]] = []

    def chat(
        self,
        settings: Settings,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        max_tokens: int | None = None,
        **_options: object,
    ) -> ChatResult:
        """Record the request and return the next scripted result."""
        self.calls.append(
            {
                "settings": settings,
                "model": model,
                "messages": list(messages),
                "tools": tools,
                "max_tokens": max_tokens,
            }
        )
        if not self._results:
            raise AssertionError("FakeChatClient ran out of scripted results")
        return self._results.pop(0)
