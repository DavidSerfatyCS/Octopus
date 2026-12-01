"""Parse a single-file JSON proposal and show it without writing any file."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Any, Protocol

from rich.markup import escape
from rich.panel import Panel
from rich.syntax import Syntax

from octopus.prompts import CORRECTION_PROMPT, SYSTEM_PROMPT
from octopus.ui import console, print_error

if TYPE_CHECKING:
    from octopus.client import ChatResult
    from octopus.config import Settings
    from octopus.session import Session

REQUIRED_KEYS = frozenset({"filename", "content"})
UNAVAILABLE = "unavailable"
SUPPORTED_FENCE_LANGUAGES = frozenset({"", "json"})


class ReplyFormatError(ValueError):
    """The model reply is not a usable single-file JSON proposal."""


@dataclass(frozen=True, slots=True)
class FileProposal:
    """A validated filename and the complete Python file it should contain."""

    filename: str
    content: str


class ModelClient(Protocol):
    """The part of a chat client the handler needs; real and fake both fit."""

    def chat(
        self,
        settings: Settings,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        **kwargs: Any,
    ) -> ChatResult: ...


def _strip_fences(text: str) -> str:
    """Return the JSON body, optionally unwrapped from a ```/```json fence."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped

    newline = stripped.find("\n")
    if newline == -1:
        raise ReplyFormatError(
            "reply starts with a code fence but has no JSON body on the next line."
        )

    language = stripped[3:newline].strip().lower()
    if language not in SUPPORTED_FENCE_LANGUAGES:
        raise ReplyFormatError(
            f"unsupported code fence language {language!r}; use ```json or no fence."
        )

    if not stripped.endswith("```"):
        raise ReplyFormatError("code fence is not closed with ```.")

    body = stripped[newline + 1 : -3].strip()
    if not body:
        raise ReplyFormatError("code fence contains no JSON.")
    return body


def _validate_filename(value: str) -> str:
    """Return a safe bare Python filename or raise a clear reason."""
    name = value.strip()
    if not name:
        raise ReplyFormatError('"filename" must not be empty.')

    windows_path = PureWindowsPath(name)
    if windows_path.is_absolute() or windows_path.drive or PurePosixPath(name).is_absolute():
        raise ReplyFormatError(
            f'"filename" must be relative, got absolute path {name!r}.'
        )
    if ".." in name:
        raise ReplyFormatError('"filename" must not contain "..".')
    if "/" in name or "\\" in name:
        raise ReplyFormatError(
            '"filename" must not contain a path separator; '
            'use a bare name such as "portfolio.py".'
        )
    if not name.endswith(".py"):
        raise ReplyFormatError(
            f'"filename" must end with ".py", got {name!r}.'
        )
    return name


def _validate_payload(payload: Any) -> FileProposal:
    """Validate the decoded JSON object and return the proposal."""
    if not isinstance(payload, dict):
        raise ReplyFormatError("reply must be a JSON object.")

    keys = set(payload)
    missing = REQUIRED_KEYS - keys
    if missing:
        raise ReplyFormatError(
            f"reply is missing required key(s): {', '.join(sorted(missing))}."
        )

    extra = keys - REQUIRED_KEYS
    if extra:
        raise ReplyFormatError(
            f"reply has unexpected key(s): {', '.join(sorted(extra))}."
        )

    filename = payload["filename"]
    content = payload["content"]
    if not isinstance(filename, str):
        raise ReplyFormatError('"filename" must be a string.')
    if not isinstance(content, str):
        raise ReplyFormatError('"content" must be a string.')

    name = _validate_filename(filename)
    if not content.strip():
        raise ReplyFormatError('"content" must not be empty.')

    return FileProposal(filename=name, content=content)


def parse_file_reply(text: str) -> FileProposal:
    """Parse and validate one model reply into a ``FileProposal``.

    A JSON object may be wrapped in ``` or ```json fences. Everything else is
    rejected instead of guessed at.
    """
    body = _strip_fences(text)
    try:
        payload = json.loads(body, strict=False)
    except json.JSONDecodeError:
        raise ReplyFormatError("reply is not valid JSON.") from None
    return _validate_payload(payload)


def build_messages(history: Sequence[Mapping[str, Any]], text: str) -> list[dict]:
    """Build system + existing history + the new user request without mutating it."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        *(dict(message) for message in history),
        {"role": "user", "content": text},
    ]


def _call_model(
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


def _print_proposal(proposal: FileProposal) -> None:
    """Show the proposed name and a highlighted preview of its content."""
    console.print(f"Proposed file: [bold]{escape(proposal.filename)}[/bold]")
    console.print(
        Panel(
            Syntax(proposal.content, "python", line_numbers=True, word_wrap=False),
            title=escape(proposal.filename),
            border_style="green",
            expand=False,
        )
    )


def _optional_sum(results: Sequence[ChatResult], attribute: str) -> int | None:
    """Sum a token count across calls, or report it unavailable if one is missing."""
    values = [getattr(result, attribute) for result in results]
    if not values or any(value is None for value in values):
        return None
    return sum(values)


def _optional_cost(results: Sequence[ChatResult]) -> float | None:
    """Sum cost across calls, or report it unavailable if one is missing."""
    values = [result.cost_usd for result in results]
    if not values or any(value is None for value in values):
        return None
    return sum(values)


def _format_count(value: int | None) -> str:
    return UNAVAILABLE if value is None else str(value)


def _format_cost(value: float | None) -> str:
    return UNAVAILABLE if value is None else f"${value:.6f}"


def print_measurements(results: Sequence[ChatResult]) -> None:
    """Print one line with tokens, elapsed time and cost for this request."""
    tokens_in = _optional_sum(results, "prompt_tokens")
    tokens_out = _optional_sum(results, "completion_tokens")
    cost = _optional_cost(results)
    elapsed = sum(result.elapsed_seconds for result in results)
    line = (
        f"Tokens in/out: {_format_count(tokens_in)}/{_format_count(tokens_out)}"
        f" | Elapsed: {elapsed:.2f} s"
        f" | Cost: {_format_cost(cost)}"
    )
    console.print(line, markup=False, highlight=False, soft_wrap=True)


def handle_single_file_request(session: Session, text: str, client: ModelClient) -> None:
    """Ask the model for one file, validate it and show the proposal.

    Nothing is written and ``session.history`` is not modified. A malformed
    reply gets exactly one correction attempt, which counts as a model call.
    """
    settings = session.settings
    if settings is None:
        raise ValueError("Session settings are missing; cannot call the model.")

    messages = build_messages(session.history, text)
    results: list[ChatResult] = []

    reply = _call_model(session, client, settings, messages, retry=False)
    if reply is None:
        return
    results.append(reply)

    try:
        proposal = parse_file_reply(reply.content or "")
    except ReplyFormatError as exc:
        print_error(f"Model reply rejected: {exc}")
        correction_messages = [
            *messages,
            {"role": "assistant", "content": reply.content or ""},
            {"role": "user", "content": CORRECTION_PROMPT.format(reason=exc)},
        ]
        retry_reply = _call_model(
            session, client, settings, correction_messages, retry=True
        )
        if retry_reply is None:
            return
        results.append(retry_reply)
        try:
            proposal = parse_file_reply(retry_reply.content or "")
        except ReplyFormatError as retry_exc:
            print_error(f"Model reply rejected again: {retry_exc}")
            return

    _print_proposal(proposal)
    print_measurements(results)
