"""Workspace-scoped tools the model can request during an agent run."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from octopus.diff_edit import diff_stats, sha256_bytes, show_diff
from octopus.patching import PatchError, apply_unified_diff
from octopus.workspace import WorkspaceError, resolve_in_workspace, write_file

if TYPE_CHECKING:
    from octopus.session import Session

MAX_ARGUMENTS_CHARACTERS = 2_000_000
MAX_DIFF_CHARACTERS = 1_000_000
MAX_READ_CHARACTERS = 20_000

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a UTF-8 text file using a path relative to the workspace. "
                "Read a file before diffing it."
            ),
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_diff",
            "description": (
                "Apply a unified diff to a file using a path relative to the "
                "workspace. Read the file before diffing it; the diff must apply "
                "to the file exactly as read."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "diff": {"type": "string"},
                },
                "required": ["path", "diff"],
                "additionalProperties": False,
            },
        },
    },
]


@dataclass(frozen=True)
class ToolResult:
    """One tool response, ready to add to a chat message list."""

    call_id: str
    name: str
    content: str
    ok: bool
    edited: bool
    path: str | None = None

    def to_message(self) -> dict[str, str]:
        """Return the OpenAI-compatible message for this tool result."""
        return {
            "role": "tool",
            "tool_call_id": self.call_id,
            "content": self.content,
        }


@dataclass
class ToolState:
    """Per-run hashes for exact file versions the model has read."""

    read_hashes: dict[str, str] = field(default_factory=dict)


def _call_identity(tool_call: object) -> tuple[str, str, object]:
    """Extract safe call identifiers and the raw arguments value."""
    if not isinstance(tool_call, Mapping):
        return "unknown", "unknown", None
    call_id = tool_call.get("id")
    call_id = call_id if isinstance(call_id, str) and call_id else "unknown"
    function = tool_call.get("function")
    if not isinstance(function, Mapping):
        return call_id, "unknown", None
    name = function.get("name")
    if not isinstance(name, str) or not name:
        name = "unknown"
    return call_id, name, function.get("arguments")


def _error(call_id: str, name: str, message: str) -> ToolResult:
    """Build a one-line failure result without echoing raw file content."""
    clean_message = " ".join(message.split())
    return ToolResult(
        call_id=call_id,
        name=name,
        content=f"ERROR: {clean_message}",
        ok=False,
        edited=False,
    )


def _parse_arguments(
    raw_arguments: object, required_keys: set[str]
) -> tuple[dict[str, Any] | None, str | None]:
    """Decode JSON arguments and enforce the exact argument key set."""
    if not isinstance(raw_arguments, str):
        return None, "arguments must be a JSON string."
    if len(raw_arguments) > MAX_ARGUMENTS_CHARACTERS:
        return None, "arguments are too large; send a smaller tool request."
    try:
        arguments = json.loads(raw_arguments)
    except (json.JSONDecodeError, RecursionError):
        return None, "arguments are not valid JSON."
    if not isinstance(arguments, dict):
        return None, "arguments must be a JSON object."

    keys = set(arguments)
    missing = sorted(required_keys - keys)
    unknown = sorted(keys - required_keys)
    if missing or unknown:
        details: list[str] = []
        if missing:
            details.append(f"missing keys: {', '.join(missing)}")
        if unknown:
            details.append(f"unknown keys: {', '.join(unknown)}")
        return None, f"invalid arguments ({'; '.join(details)})."
    for key in required_keys:
        if not isinstance(arguments[key], str):
            return None, f"argument {key!r} must be a string."
    if not arguments["path"].strip():
        return None, "argument 'path' must not be empty."
    return arguments, None


def _relative_path(workspace: Path, target: Path) -> str:
    """Return one normalized workspace-relative key for state and messages."""
    return target.relative_to(workspace.resolve()).as_posix()


def _is_restricted_path(relative_path: str) -> bool:
    """Reject secret and generated directories by any path segment."""
    parts = [part.casefold() for part in relative_path.replace("\\", "/").split("/")]
    blocked_directories = {".git", "__pycache__", ".venv", "node_modules"}
    return any(
        part.startswith(".env") or part in blocked_directories for part in parts
    )


def _resolve_tool_path(workspace: Path, requested_path: str) -> tuple[Path, str] | str:
    """Resolve an allowed tool path or return its safe error text."""
    try:
        target = resolve_in_workspace(workspace, requested_path)
    except WorkspaceError:
        return "path must be relative to the workspace and stay inside it."
    relative_path = _relative_path(workspace, target)
    if _is_restricted_path(relative_path):
        return "this path is restricted; choose a workspace text file."
    return target, relative_path


def _read_file(
    call_id: str, name: str, workspace: Path, path: str, state: ToolState
) -> ToolResult:
    """Read a bounded UTF-8 file and remember the exact bytes seen."""
    resolved = _resolve_tool_path(workspace, path)
    if isinstance(resolved, str):
        return _error(call_id, name, resolved)
    target, relative_path = resolved
    try:
        if not target.is_file():
            return _error(call_id, name, "path is not an existing regular file.")
        data = target.read_bytes()
    except OSError:
        return _error(call_id, name, "file could not be read from the workspace.")
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        return _error(call_id, name, "not a UTF-8 text file.")

    state.read_hashes[relative_path] = sha256_bytes(data)
    if len(content) > MAX_READ_CHARACTERS:
        visible_content = (
            content[:MAX_READ_CHARACTERS]
            + f"\n[truncated: file has {len(content)} characters, "
            f"showing the first {MAX_READ_CHARACTERS}]"
        )
    else:
        visible_content = content
    return ToolResult(call_id, name, visible_content, True, False)


def _apply_diff(
    call_id: str,
    name: str,
    workspace: Path,
    path: str,
    diff: str,
    state: ToolState,
    confirm: Callable[[str], bool],
) -> ToolResult:
    """Validate freshness, preview, approve, and atomically apply a diff."""
    resolved = _resolve_tool_path(workspace, path)
    if isinstance(resolved, str):
        return _error(call_id, name, resolved)
    target, relative_path = resolved
    if relative_path not in state.read_hashes:
        return _error(call_id, name, "read the file with read_file first.")
    if len(diff) > MAX_DIFF_CHARACTERS:
        return _error(call_id, name, "diff is too large; send a smaller patch.")
    try:
        original_bytes = target.read_bytes()
    except FileNotFoundError:
        return _error(call_id, name, "file changed since you read it; read it again.")
    except OSError:
        return _error(call_id, name, "file could not be read from the workspace.")
    if sha256_bytes(original_bytes) != state.read_hashes[relative_path]:
        return _error(call_id, name, "file changed since you read it; read it again.")
    try:
        original = original_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return _error(call_id, name, "not a UTF-8 text file.")
    try:
        patched = apply_unified_diff(original, diff, relative_path)
    except PatchError as exc:
        return _error(call_id, name, str(exc))

    show_diff(diff)
    prompt = f"Apply this patch to {relative_path}? [y/N]"
    try:
        approved = confirm(prompt)
    except Exception:
        return _error(call_id, name, "could not get patch approval.")
    if not approved:
        return ToolResult(
            call_id,
            name,
            "DECLINED: the user rejected this patch; the file was not changed.",
            False,
            False,
        )

    try:
        current_hash = sha256_bytes(target.read_bytes())
    except FileNotFoundError:
        return _error(call_id, name, "file changed since you read it; read it again.")
    except OSError:
        return _error(call_id, name, "file could not be read from the workspace.")
    if current_hash != state.read_hashes[relative_path]:
        return _error(call_id, name, "file changed since you read it; read it again.")

    try:
        write_file(workspace, relative_path, patched)
    except (OSError, WorkspaceError):
        return _error(call_id, name, "patch could not be written; the file was not changed.")
    state.read_hashes[relative_path] = sha256_bytes(patched.encode("utf-8"))
    hunks, added, removed = diff_stats(diff)
    return ToolResult(
        call_id,
        name,
        f"Applied diff to {relative_path} ({hunks} hunks, +{added} -{removed} lines).",
        True,
        True,
        relative_path,
    )


def _execute_tool_call(
    session: Session,
    tool_call: object,
    state: ToolState,
    confirm: Callable[[str], bool],
) -> ToolResult:
    """Validate and execute one model tool call without raising to the loop."""
    call_id, name, raw_arguments = _call_identity(tool_call)
    if not isinstance(tool_call, Mapping):
        return _error(call_id, name, "tool call must be an object.")
    raw_call_id = tool_call.get("id")
    if not isinstance(raw_call_id, str) or not raw_call_id:
        return _error("unknown", name, "tool call is missing a valid id.")
    if name not in {"read_file", "apply_diff"}:
        return _error(call_id, name, f"unknown tool name {name!r}.")
    required = {"path"} if name == "read_file" else {"path", "diff"}
    arguments, error = _parse_arguments(raw_arguments, required)
    if error is not None:
        return _error(call_id, name, error)
    assert arguments is not None

    try:
        if name == "read_file":
            return _read_file(call_id, name, session.workspace, arguments["path"], state)
        return _apply_diff(
            call_id,
            name,
            session.workspace,
            arguments["path"],
            arguments["diff"],
            state,
            confirm,
        )
    except Exception:
        return _error(
            call_id,
            name,
            "tool execution failed; check the workspace and arguments.",
        )


def execute_tool_call(
    session: Session,
    tool_call: object,
    state: ToolState,
    confirm: Callable[[str], bool],
) -> ToolResult:
    """Return a tool result for every ordinary exception at the public boundary."""
    try:
        return _execute_tool_call(session, tool_call, state, confirm)
    except Exception:
        return _error("unknown", "unknown", "tool execution failed.")
