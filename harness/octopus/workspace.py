"""Safe path resolution and atomic rewrites inside one workspace folder.

The module is deliberately UI-free: the milestone 3 tools (read, diff, write)
can reuse it without pulling in Rich or session state.
"""

from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

REPLACE_ATTEMPTS = 3
REPLACE_DELAY_SECONDS = 0.05


class WorkspaceError(ValueError):
    """A path is unusable: outside the workspace, absolute, or not a file path."""


@dataclass(frozen=True, slots=True)
class WriteResult:
    """What a successful write did, so callers can report it."""

    path: Path
    created: bool
    bytes_written: int


def _reason(exc: OSError) -> str:
    """Return the short OS reason without a platform-specific prefix."""
    return exc.strerror or str(exc)


def _reject_absolute(relative_path: str) -> None:
    """Reject absolute paths, drive letters and UNC paths on every OS."""
    posix = PurePosixPath(relative_path)
    windows = PureWindowsPath(relative_path)
    if posix.is_absolute() or windows.is_absolute() or windows.drive:
        raise WorkspaceError(
            f"path must be relative to the workspace, got {relative_path!r}."
        )


def resolve_in_workspace(workspace: str | Path, relative_path: str) -> Path:
    """Resolve ``relative_path`` inside ``workspace`` or raise ``WorkspaceError``.

    Resolution happens before the containment check, so ``..`` segments and
    symlinks that point outside the workspace are both rejected.
    """
    if not relative_path or not relative_path.strip():
        raise WorkspaceError("path must not be empty.")
    _reject_absolute(relative_path)

    root = Path(workspace).resolve()
    if not root.is_dir():
        raise WorkspaceError(f"workspace is not a directory: {root}")

    target = (root / relative_path).resolve()
    if target == root:
        raise WorkspaceError(
            f"path must point to a file inside the workspace, got {relative_path!r}."
        )
    if not target.is_relative_to(root):
        raise WorkspaceError(f"path escapes the workspace: {relative_path!r}.")
    return target


def _replace_with_retry(source: Path, target: Path) -> None:
    """Replace ``target`` with ``source``, retrying transient Windows locks."""
    for attempt in range(1, REPLACE_ATTEMPTS + 1):
        try:
            os.replace(source, target)
            return
        except PermissionError as exc:
            if attempt == REPLACE_ATTEMPTS:
                raise WorkspaceError(
                    f"could not replace {target.name!r}; "
                    "it may be open in another program."
                ) from exc
            time.sleep(REPLACE_DELAY_SECONDS)


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    """Write ``data`` through a same-folder temp file and an atomic replace."""
    try:
        handle, temp_name = tempfile.mkstemp(
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
        )
    except OSError as exc:
        raise WorkspaceError(
            f"could not create a temporary file in {target.parent}: {_reason(exc)}"
        ) from exc

    temp_path = Path(temp_name)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _replace_with_retry(temp_path, target)
    except OSError as exc:
        raise WorkspaceError(f"could not write {target.name!r}: {_reason(exc)}") from exc
    finally:
        temp_path.unlink(missing_ok=True)


def write_file(
    workspace: str | Path,
    relative_path: str,
    content: str,
) -> WriteResult:
    """Write UTF-8 ``content`` atomically inside ``workspace``.

    A crash before the replace leaves the old file untouched and only a hidden
    temp file, which the ``finally`` block removes on any handled failure.
    """
    target = resolve_in_workspace(workspace, relative_path)
    if target.is_dir():
        raise WorkspaceError(f"path is a directory, not a file: {target}")

    data = content.encode("utf-8")
    created = not target.exists()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise WorkspaceError(
            f"could not create folder {target.parent}: {_reason(exc)}"
        ) from exc

    _atomic_write_bytes(target, data)
    return WriteResult(path=target, created=created, bytes_written=len(data))
