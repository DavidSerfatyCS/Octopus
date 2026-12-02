"""Apply one change request with both edit modes and compare the results.

Whole-file and diff editing each get their own temporary copy of the
workspace, so the real workspace is never touched. The same check script,
kept outside the workspace, judges both results, and one table shows what
each mode did and what it cost.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from rich.table import Table

from octopus.client import chat as openrouter_chat
from octopus.diff_edit import handle_diff_request
from octopus.requests import (
    EditOutcome,
    Status,
    format_cost,
    format_count,
    format_elapsed,
    optional_cost,
    optional_sum,
)
from octopus.session import Session
from octopus.single_file import handle_single_file_request
from octopus.ui import console
from octopus.workspace import WorkspaceError, resolve_in_workspace

if TYPE_CHECKING:
    from octopus.config import Settings
    from octopus.requests import ModelClient

IGNORED_NAMES = (".git", "__pycache__", ".venv")
SECRET_NAME_PARTS = ("KEY", "TOKEN", "SECRET")

CHECK_PASS = "pass"
CHECK_FAIL = "fail"
CHECK_TIMEOUT = "timeout"
CHECK_SKIPPED = "skipped"

Handler = Callable[[Session, str, "ModelClient"], EditOutcome]


class CompareError(ValueError):
    """The comparison cannot start; the message is one readable line."""


@dataclass(frozen=True, slots=True)
class ModeReport:
    """What one edit mode did on its copy, with the calls it made."""

    label: str
    status: Status
    reason: str | None
    check: str
    output_tokens: int | None
    elapsed_seconds: float
    cost_usd: float | None
    calls: int


def _always_confirm(_prompt: str) -> bool:
    """Compare is non-interactive: every valid patch is applied."""
    return True


def _check_environment() -> dict[str, str]:
    """Copy ``os.environ`` without anything that could carry a secret."""
    return {
        name: value
        for name, value in os.environ.items()
        if not any(part in name.upper() for part in SECRET_NAME_PARTS)
    }


def run_check(check: Path, workspace: Path, timeout_seconds: int) -> str:
    """Run the check script on one copy: exit code 0 passes, anything else fails."""
    try:
        completed = subprocess.run(
            [sys.executable, str(check), str(workspace)],
            cwd=workspace,
            env=_check_environment(),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return CHECK_TIMEOUT
    except OSError as exc:
        raise CompareError(f"could not run the check script: {exc}") from exc
    return CHECK_PASS if completed.returncode == 0 else CHECK_FAIL


def _copy_workspace(source: Path, destination: Path) -> None:
    """Copy the workspace without VCS, cache and virtualenv folders."""
    try:
        shutil.copytree(
            source,
            destination,
            ignore=shutil.ignore_patterns(*IGNORED_NAMES),
        )
    except OSError as exc:
        raise CompareError(f"could not copy the workspace: {exc}") from exc


def _resolve_target_file(workspace: Path, relative: str) -> str:
    """Return the normalized workspace-relative file, or raise ``CompareError``."""
    try:
        path = resolve_in_workspace(workspace, relative)
    except WorkspaceError as exc:
        raise CompareError(f"--file is not usable: {exc}") from exc
    if not path.is_file():
        raise CompareError(f"--file does not exist in the workspace: {relative}")
    return path.relative_to(workspace).as_posix()


def _resolve_check_script(workspace: Path, check: Path) -> Path:
    """Return the check script, rejecting one the model could read or edit."""
    script = check.expanduser().resolve()
    if not script.is_file():
        raise CompareError(f"--check script does not exist: {check}")
    if script.is_relative_to(workspace):
        raise CompareError(
            "--check must live outside the workspace; the model must not see it."
        )
    return script


def _build_report(label: str, outcome: EditOutcome, check: str) -> ModeReport:
    """Turn one handler outcome into the row the table needs."""
    results = outcome.results
    return ModeReport(
        label=label,
        status=outcome.status,
        reason=outcome.reason,
        check=check,
        output_tokens=optional_sum(results, "completion_tokens"),
        elapsed_seconds=sum(result.elapsed_seconds for result in results),
        cost_usd=optional_cost(results),
        calls=len(results),
    )


def _run_mode(
    label: str,
    workspace: Path,
    filename: str,
    request: str,
    settings: Settings,
    model: str,
    max_calls: int,
    client: ModelClient,
    handler: Handler,
    check_script: Path,
) -> ModeReport:
    """Run one handler on its own copy, then its check when the edit applied."""
    session = Session(
        model=model,
        workspace=workspace,
        max_model_calls=max_calls,
        settings=settings,
        current_file=filename,
    )
    try:
        outcome = handler(session, request, client)
    except Exception as exc:  # Report the mode instead of ending the comparison.
        outcome = EditOutcome("failed", f"{type(exc).__name__}: {exc}")

    check = CHECK_SKIPPED
    if outcome.status == "applied":
        check = run_check(check_script, workspace, settings.test_timeout_seconds)
    return _build_report(label, outcome, check)


def _print_table(whole: ModeReport, diff: ModeReport) -> None:
    """Print the two modes side by side."""
    table = Table(title="Whole-file vs diff", header_style="bold")
    table.add_column("Metric", no_wrap=True)
    table.add_column("whole", justify="right")
    table.add_column("diff", justify="right")
    table.add_row("Edit", whole.status, diff.status)
    table.add_row("Check", whole.check, diff.check)
    table.add_row(
        "Output tokens",
        format_count(whole.output_tokens),
        format_count(diff.output_tokens),
    )
    table.add_row(
        "Elapsed",
        format_elapsed(whole.elapsed_seconds),
        format_elapsed(diff.elapsed_seconds),
    )
    table.add_row("Cost", format_cost(whole.cost_usd), format_cost(diff.cost_usd))
    table.add_row("Calls", str(whole.calls), str(diff.calls))
    console.print(table)


def _print_reasons(whole: ModeReport, diff: ModeReport) -> None:
    """Print one line per mode whose edit did not apply."""
    for report in (whole, diff):
        if report.status == "applied":
            continue
        reason = report.reason or "no reason given"
        console.print(
            f"{report.label}: {report.status} - {reason}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )


def run_compare(
    *,
    settings: Settings,
    workspace: Path,
    file: str,
    check: Path,
    request: str,
    model: str,
    max_calls: int,
    client: ModelClient | None = None,
) -> None:
    """Run whole-file then diff editing on separate copies and print one table.

    Raises ``CompareError`` for setup problems. The temporary copies live in a
    ``TemporaryDirectory``, so they are removed at the end even on error.
    """
    root_workspace = Path(workspace).resolve()
    filename = _resolve_target_file(root_workspace, file)
    check_script = _resolve_check_script(root_workspace, check)
    if not request.strip():
        raise CompareError("the request must not be empty.")

    chat_client: ModelClient = client if client is not None else openrouter_chat
    diff_handler: Handler = partial(handle_diff_request, confirm=_always_confirm)

    with tempfile.TemporaryDirectory(prefix="octopus-compare-") as root:
        base = Path(root)
        whole_workspace = base / "whole"
        diff_workspace = base / "diff"
        _copy_workspace(root_workspace, whole_workspace)
        _copy_workspace(root_workspace, diff_workspace)

        whole = _run_mode(
            "whole",
            whole_workspace,
            filename,
            request,
            settings,
            model,
            max_calls,
            chat_client,
            handle_single_file_request,
            check_script,
        )
        diff = _run_mode(
            "diff",
            diff_workspace,
            filename,
            request,
            settings,
            model,
            max_calls,
            chat_client,
            diff_handler,
            check_script,
        )

    _print_table(whole, diff)
    _print_reasons(whole, diff)
