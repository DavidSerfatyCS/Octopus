"""Pieces shared by every model request, whatever the edit mode.

Both request handlers (whole-file and diff) must build the same user message,
count calls the same way, print the same measurements and report the same
outcome type, so those live here as public names.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

from octopus.ui import console, print_error

if TYPE_CHECKING:
    from octopus.client import ChatResult
    from octopus.config import Settings
    from octopus.session import Session

UNAVAILABLE = "unavailable"

Status = Literal["applied", "failed", "declined", "stale", "limit"]


class ModelClient(Protocol):
    """The part of a chat client the handlers need; real and fake both fit."""

    def chat(
        self,
        settings: Settings,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        **kwargs: Any,
    ) -> ChatResult: ...


@dataclass(slots=True)
class EditOutcome:
    """How one request ended, plus the model calls it made."""

    status: Status
    reason: str | None
    results: list[ChatResult] = field(default_factory=list)


def user_message(text: str, current_file: str | None, file_content: str | None) -> str:
    """Combine the request with the current file, clearly delimited."""
    if current_file is None or file_content is None:
        return text
    return (
        f"Current content of {current_file}:\n"
        f"<<<FILE {current_file}>>>\n"
        f"{file_content}\n"
        f"<<<END FILE {current_file}>>>\n\n"
        f"Request: {text}"
    )


def call_model(
    session: Session,
    client: ModelClient,
    settings: Settings,
    messages: Sequence[Mapping[str, Any]],
    *,
    retry: bool,
) -> ChatResult | None:
    """Count and send one model call, or refuse once the limit is reached."""
    if session.model_calls >= session.max_model_calls:
        reason = (
            "the correction retry would exceed the limit"
            if retry
            else "the request was not sent"
        )
        print_error(
            "Model call limit reached "
            f"(limit {session.max_model_calls}, {session.model_calls} used): "
            f"{reason}."
        )
        return None

    session.model_calls += 1
    return client.chat(settings, session.model, messages)


def optional_sum(results: Sequence[ChatResult], attribute: str) -> int | None:
    """Sum a token count across calls, or report it unavailable if one is missing."""
    values = [getattr(result, attribute) for result in results]
    if not values or any(value is None for value in values):
        return None
    return sum(values)


def optional_cost(results: Sequence[ChatResult]) -> float | None:
    """Sum cost across calls, or report it unavailable if one is missing."""
    values = [result.cost_usd for result in results]
    if not values or any(value is None for value in values):
        return None
    return sum(values)


def format_count(value: int | None) -> str:
    """Show a count, or ``unavailable`` when it could not be measured."""
    return UNAVAILABLE if value is None else str(value)


def format_cost(value: float | None) -> str:
    """Show a cost in dollars, or ``unavailable`` when it could not be measured."""
    return UNAVAILABLE if value is None else f"${value:.6f}"


def format_elapsed(value: float) -> str:
    """Show an elapsed time in seconds with two decimals."""
    return f"{value:.2f} s"


def print_measurements(results: Sequence[ChatResult]) -> None:
    """Print one line with tokens, elapsed time and cost for this request."""
    tokens_in = optional_sum(results, "prompt_tokens")
    tokens_out = optional_sum(results, "completion_tokens")
    cost = optional_cost(results)
    elapsed = sum(result.elapsed_seconds for result in results)
    line = (
        f"Tokens in/out: {format_count(tokens_in)}/{format_count(tokens_out)}"
        f" | Elapsed: {format_elapsed(elapsed)}"
        f" | Cost: {format_cost(cost)}"
    )
    console.print(line, markup=False, highlight=False, soft_wrap=True)
