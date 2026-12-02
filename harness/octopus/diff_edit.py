"""Edit the session's current file through a model-produced unified diff.

The model never writes the file: it returns a diff, Octopus applies it in memory
with the pure ``patching`` engine, previews it and asks for confirmation before
one atomic write inside the workspace.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from rich.markup import escape
from rich.panel import Panel
from rich.syntax import Syntax

from octopus.patching import PatchError, apply_unified_diff
from octopus.prompts import DIFF_CORRECTION_PROMPT, DIFF_SYSTEM_PROMPT
from octopus.requests import (
    EditOutcome,
    ModelClient,
    Status,
    call_model,
    print_measurements,
    user_message,
)
from octopus.ui import console, print_error
from octopus.workspace import WorkspaceError, resolve_in_workspace, write_file

if TYPE_CHECKING:
    from octopus.client import ChatResult
    from octopus.session import Session

SUPPORTED_FENCE_LANGUAGES = frozenset({"", "diff"})
REJECTED_PREVIEW_LINES = 12
REJECTED_LINE_LIMIT = 100


class DiffFormatError(ValueError):
    """The model reply is not a usable unified diff."""


def _strip_diff_fence(text: str) -> str:
    """Return the diff body, optionally unwrapped from a ```/```diff fence."""
    body = text.strip()
    if not body.startswith("```"):
        return body

    newline = body.find("\n")
    if newline == -1:
        raise DiffFormatError(
            "reply starts with a code fence but has no diff on the next line."
        )

    language = body[3:newline].strip().lower()
    if language not in SUPPORTED_FENCE_LANGUAGES:
        raise DiffFormatError(
            f"unsupported code fence language {language!r}; use ```diff or no fence."
        )

    body = body[newline + 1 :].rstrip()
    if not body.endswith("```"):
        raise DiffFormatError("code fence is not closed with ```.")
    return body[:-3].strip()


def parse_diff_reply(text: str) -> str:
    """Return one unified diff, stripping at most one optional fence.

    A reply may start at ``@@`` and omit the ``---``/``+++`` headers, because the
    caller already knows the file. An empty reply, or one with neither a ``@@``
    hunk nor a ``--- `` header, is rejected before the diff engine sees it.
    """
    body = _strip_diff_fence(text)
    if not body:
        raise DiffFormatError("reply is empty; expected a unified diff.")
    if not body.startswith("@@") and "--- " not in body:
        raise DiffFormatError("reply is not a unified diff: missing a '--- ' header.")
    if "@@" not in body:
        raise DiffFormatError("reply is not a unified diff: missing an '@@' hunk.")
    return body


def build_diff_messages(
    history: Sequence[Mapping[str, str]],
    text: str,
    filename: str,
    file_content: str,
) -> list[dict]:
    """Build system + history + one user message carrying the current content."""
    return [
        {"role": "system", "content": DIFF_SYSTEM_PROMPT},
        *(dict(message) for message in history),
        {"role": "user", "content": user_message(text, filename, file_content)},
    ]


def _apply_reply(
    content: str, original: str, filename: str
) -> tuple[str, str]:
    """Parse one reply and apply its diff in memory.

    Returns ``(diff_text, patched_text)`` or raises ``DiffFormatError`` /
    ``PatchError`` with a one-line reason for the correction retry.
    """
    diff_text = parse_diff_reply(content)
    patched = apply_unified_diff(original, diff_text, filename)
    return diff_text, patched


def diff_stats(diff_text: str) -> tuple[int, int, int]:
    """Count hunks, added lines and removed lines for the summary."""
    hunks = added = removed = 0
    for line in diff_text.splitlines():
        if line.startswith("@@"):
            hunks += 1
        elif line.startswith(("--- ", "+++ ")):
            continue
        elif line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            removed += 1
    return hunks, added, removed


def show_diff(diff_text: str) -> tuple[int, int]:
    """Preview the patch and its summary, returning the added/removed counts."""
    hunks, added, removed = diff_stats(diff_text)
    console.print(
        Panel(
            Syntax(diff_text, "diff", word_wrap=False),
            title="Proposed patch",
            border_style="green",
            expand=False,
        )
    )
    console.print(f"{hunks} hunks, +{added} -{removed} lines")
    return added, removed


def _print_rejected_reply(reply: str) -> None:
    """Show a short dim snippet of the rejected reply so the user can judge it.

    Only the first ``REJECTED_PREVIEW_LINES`` lines are printed, each cut to
    ``REJECTED_LINE_LIMIT`` characters, with one ``...`` line when the reply is
    longer. The text is model output only, never settings or a key.
    """
    lines = reply.splitlines()
    for line in lines[:REJECTED_PREVIEW_LINES]:
        shown = line
        if len(shown) > REJECTED_LINE_LIMIT:
            shown = shown[:REJECTED_LINE_LIMIT] + "..."
        console.print(
            shown, markup=False, highlight=False, style="dim", soft_wrap=True
        )
    if len(lines) > REJECTED_PREVIEW_LINES:
        console.print("...", markup=False, highlight=False, style="dim")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_current_file(session: Session) -> tuple[str, bytes, str] | None:
    """Return ``(filename, bytes, text)`` for the current file, or ``None``.

    Bytes are decoded as UTF-8 without newline translation, so the version the
    model reads is exactly what is on disk.
    """
    filename = session.current_file
    if filename is None:
        print_error("diff mode needs an existing file; create it in whole mode first.")
        return None

    try:
        path = resolve_in_workspace(session.workspace, filename)
    except WorkspaceError as exc:
        print_error(f"diff mode needs a file inside the workspace: {exc}")
        return None
    if not path.is_file():
        print_error("diff mode needs an existing file; create it in whole mode first.")
        return None

    try:
        data = path.read_bytes()
        content = data.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print_error(f"could not read {filename} for diff mode: {exc}")
        return None
    return filename, data, content


def _current_version(session: Session, filename: str) -> str | None:
    """Hash the file as it is now, or ``None`` when it cannot be re-read."""
    try:
        data = resolve_in_workspace(session.workspace, filename).read_bytes()
    except (OSError, WorkspaceError):
        return None
    return sha256_bytes(data)


def _outcome(
    status: Status, reason: str | None, results: Sequence[ChatResult]
) -> EditOutcome:
    """Print measurements for the calls made, then return the outcome."""
    if results:
        print_measurements(results)
    return EditOutcome(status=status, reason=reason, results=list(results))


def handle_diff_request(
    session: Session,
    text: str,
    client: ModelClient,
    confirm: Callable[[str], bool],
) -> EditOutcome:
    """Edit ``session.current_file`` with one model-produced unified diff.

    The model reply is applied in memory first. A format error or a diff that
    does not fit gets exactly one correction retry, which counts as a model
    call. Only a confirmed, still-current diff is written, atomically, inside
    the workspace. Every exit prints measurements when calls were made.
    """
    settings = session.settings
    if settings is None:
        raise ValueError("Session settings are missing; cannot call the model.")

    loaded = _read_current_file(session)
    if loaded is None:
        return EditOutcome(status="failed", reason="no existing file to patch")
    filename, original_bytes, original_content = loaded
    version = sha256_bytes(original_bytes)
    messages = build_diff_messages(
        session.history, text, filename, original_content
    )
    results: list[ChatResult] = []

    reply = call_model(session, client, settings, messages, retry=False)
    if reply is None:
        return _outcome("limit", "model call limit reached", results)
    results.append(reply)

    try:
        diff_text, patched = _apply_reply(
            reply.content or "", original_content, filename
        )
    except (DiffFormatError, PatchError) as exc:
        print_error(f"Model reply rejected: {exc}")
        _print_rejected_reply(reply.content or "")
        correction_messages = [
            *messages,
            {"role": "assistant", "content": reply.content or ""},
            {"role": "user", "content": DIFF_CORRECTION_PROMPT.format(reason=exc)},
        ]
        retry_reply = call_model(
            session, client, settings, correction_messages, retry=True
        )
        if retry_reply is None:
            return _outcome("limit", "model call limit reached", results)
        results.append(retry_reply)
        try:
            diff_text, patched = _apply_reply(
                retry_reply.content or "", original_content, filename
            )
        except (DiffFormatError, PatchError) as retry_exc:
            print_error(f"Model reply rejected again: {retry_exc}")
            _print_rejected_reply(retry_reply.content or "")
            return _outcome("failed", str(retry_exc), results)

    added, removed = show_diff(diff_text)
    if not confirm(f"Apply this patch to {filename}? [y/N]"):
        console.print(f"Patch not applied; {escape(filename)} unchanged.")
        return _outcome("declined", "patch not confirmed", results)

    if _current_version(session, filename) != version:
        print_error(f"{filename} changed since the model read it; patch not applied.")
        return _outcome("stale", "file changed since the model read it", results)

    try:
        write_file(session.workspace, filename, patched)
    except WorkspaceError as exc:
        print_error(f"Write rejected: {exc}")
        return _outcome("failed", str(exc), results)

    console.print(f"Patched {escape(filename)} (+{added} -{removed} lines).")
    session.history.append({"role": "user", "content": text})
    session.history.append(
        {
            "role": "assistant",
            "content": f"Patched {filename} (+{added} -{removed} lines).",
        }
    )
    return _outcome("applied", None, results)
