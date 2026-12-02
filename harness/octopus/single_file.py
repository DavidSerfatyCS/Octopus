"""Parse a single-file JSON proposal, show it and write it into the workspace."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Any, Protocol

from rich.markup import escape
from rich.panel import Panel
from rich.syntax import Syntax

from octopus.prompts import CORRECTION_PROMPT, SYSTEM_PROMPT
from octopus.ui import console, print_error
from octopus.workspace import (
    WorkspaceError,
    WriteResult,
    resolve_in_workspace,
    write_file,
)

if TYPE_CHECKING:
    from octopus.client import ChatResult
    from octopus.config import Settings
    from octopus.session import Session

REQUIRED_KEYS = frozenset({"filename", "content"})
UNAVAILABLE = "unavailable"
SUPPORTED_FENCE_LANGUAGES = frozenset({"", "json"})
PREVIEW_LINE_LIMIT = 30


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


def _validate_payload(payload: Any, expected_filename: str | None = None) -> FileProposal:
    """Validate the decoded JSON object and return the proposal.

    ``expected_filename`` pins the name a follow-up must keep; a different name
    is a ``ReplyFormatError`` so the normal correction retry applies.
    """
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

    if expected_filename is not None and name != expected_filename:
        raise ReplyFormatError(
            f"a follow-up must keep the filename {expected_filename!r}, "
            f"got {name!r}."
        )

    return FileProposal(filename=name, content=content)


def parse_file_reply(
    text: str, *, expected_filename: str | None = None
) -> FileProposal:
    """Parse and validate one model reply into a ``FileProposal``.

    A JSON object may be wrapped in ``` or ```json fences. Everything else is
    rejected instead of guessed at. ``expected_filename`` rejects a rename on a
    follow-up request.
    """
    body = _strip_fences(text)
    try:
        payload = json.loads(body, strict=False)
    except json.JSONDecodeError:
        raise ReplyFormatError("reply is not valid JSON.") from None
    return _validate_payload(payload, expected_filename)


def _user_message(text: str, current_file: str | None, file_content: str | None) -> str:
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


def build_messages(
    history: Sequence[Mapping[str, Any]],
    text: str,
    current_file: str | None = None,
    file_content: str | None = None,
) -> list[dict]:
    """Build system + existing history + one user message, without mutating anything.

    On a follow-up the single user message carries the current file content and
    the new request, so the model always works from the file on disk.
    """
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        *(dict(message) for message in history),
        {"role": "user", "content": _user_message(text, current_file, file_content)},
    ]


def _print_dim(message: str) -> None:
    """Print one dim status line."""
    console.print(f"[dim]{escape(message)}[/dim]")


def _load_current_file(session: Session) -> str | None:
    """Read ``session.current_file`` from the workspace, or forget it if missing.

    The file is re-read on every follow-up so edits made outside Octopus are
    picked up. A deleted or unreadable file clears ``current_file`` and the
    request continues as a fresh one.
    """
    if session.current_file is None:
        return None

    filename = session.current_file
    try:
        path = resolve_in_workspace(session.workspace, filename)
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, WorkspaceError):
        _print_dim(
            f"{filename} is no longer readable in the workspace; "
            "starting a fresh request."
        )
        session.current_file = None
        return None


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


def _print_proposal(proposal: FileProposal, preview_mode: str = "short") -> None:
    """Show the proposed name and a highlighted preview of its content.

    Only the display is limited: in ``"short"`` mode at most
    ``PREVIEW_LINE_LIMIT`` lines are shown and one dim line reports the rest.
    The proposal itself is always written in full.
    """
    lines = proposal.content.splitlines()
    shown = lines
    if preview_mode != "full" and len(lines) > PREVIEW_LINE_LIMIT:
        shown = lines[:PREVIEW_LINE_LIMIT]

    console.print(f"Proposed file: [bold]{escape(proposal.filename)}[/bold]")
    console.print(
        Panel(
            Syntax("\n".join(shown), "python", line_numbers=True, word_wrap=False),
            title=escape(proposal.filename),
            border_style="green",
            expand=False,
        )
    )

    hidden = len(lines) - len(shown)
    if hidden:
        _print_dim(
            f"... {hidden} more lines "
            f"(full file written to {proposal.filename})"
        )


def _display_path(path: Path, workspace: Path) -> str:
    """Show a written path relative to the workspace when possible."""
    try:
        return path.relative_to(workspace.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _write_proposal(session: Session, proposal: FileProposal) -> WriteResult | None:
    """Write the proposal inside the workspace and report one short line.

    Returns the write result on success, or ``None`` when the path was rejected.
    """
    try:
        result = write_file(session.workspace, proposal.filename, proposal.content)
    except WorkspaceError as exc:
        print_error(f"Write rejected: {exc}")
        return None

    action = "Created" if result.created else "Updated"
    console.print(
        f"{action} {escape(_display_path(result.path, session.workspace))}"
        f" ({result.bytes_written} bytes)"
    )
    return result


def _remember_success(
    session: Session, text: str, filename: str, bytes_written: int
) -> None:
    """Keep a compact two-message turn and remember the file being developed."""
    session.current_file = filename
    session.history.append({"role": "user", "content": text})
    session.history.append(
        {
            "role": "assistant",
            "content": f"Wrote {filename} ({bytes_written} bytes).",
        }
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
    """Ask the model for one file, validate it, show it and write it.

    The file is written inside ``session.workspace`` only; an unsafe path is
    rejected without touching the disk. On success the turn is remembered as a
    user request plus a one-line summary, and the file becomes the session's
    current file; the next request sends that file's content from disk.
    A malformed reply gets exactly one correction attempt, which counts as a
    model call. Failed requests leave the session unchanged.
    """
    settings = session.settings
    if settings is None:
        raise ValueError("Session settings are missing; cannot call the model.")

    file_content = _load_current_file(session)
    expected_filename = session.current_file
    messages = build_messages(
        session.history,
        text,
        current_file=session.current_file,
        file_content=file_content,
    )
    results: list[ChatResult] = []

    reply = _call_model(session, client, settings, messages, retry=False)
    if reply is None:
        return
    results.append(reply)

    try:
        proposal = parse_file_reply(
            reply.content or "", expected_filename=expected_filename
        )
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
            proposal = parse_file_reply(
                retry_reply.content or "", expected_filename=expected_filename
            )
        except ReplyFormatError as retry_exc:
            print_error(f"Model reply rejected again: {retry_exc}")
            return

    _print_proposal(proposal, session.preview_mode)
    write_result = _write_proposal(session, proposal)
    if write_result is None:
        return

    _remember_success(
        session, text, proposal.filename, write_result.bytes_written
    )
    print_measurements(results)
