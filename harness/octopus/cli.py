"""Command-line entry point for Octopus."""

from __future__ import annotations

from pathlib import Path

import httpx
import typer

from octopus import __version__
from octopus.compare import run_compare
from octopus.config import ConfigError, Settings, load_settings, load_test_timeout
from octopus.repl import run_repl
from octopus.session import Session
from octopus.tracing import DEFAULT_ENDPOINT, send_test_trace
from octopus.testrunner import (
    TestReport,
    build_sandbox,
    print_report,
    run_tests,
)
from octopus.ui import console, print_banner, print_error

APP_DESCRIPTION = (
    "Octopus is a small AI coding harness. It sends your requests to a model "
    "and lets the model inspect and edit files inside one workspace folder."
)


class OctopusGroup(typer.core.TyperGroup):
    """Keep bare ``octopus`` and its options running ``start`` as before.

    Before ``compare`` existed, Typer had one command and treated its options
    as the app's own. With two commands, anything that is not a command name
    (or ``--help``) is forwarded to ``start``, so ``octopus -w demo`` and
    ``octopus --version`` keep working exactly as today.
    """

    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:
        arguments = list(args)
        if not arguments:
            arguments = ["start"]
        elif arguments[0] not in self.commands and arguments[0] != "--help":
            arguments = ["start", *arguments]
        return super().parse_args(ctx, arguments)


app = typer.Typer(
    add_completion=False,
    cls=OctopusGroup,
    help=APP_DESCRIPTION,
    pretty_exceptions_enable=False,
)


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"octopus {__version__}", markup=False, highlight=False)
        raise typer.Exit()


def _resolve_workspace(value: Path) -> Path:
    workspace = value.expanduser().resolve()
    if not workspace.exists():
        raise ValueError(f"Workspace does not exist: {workspace}")
    if not workspace.is_dir():
        raise ValueError(f"Workspace is not a directory: {workspace}")
    return workspace


def _parse_positive_int(name: str, value: str | None) -> int | None:
    if value is None:
        return None

    text = value.strip()
    try:
        number = int(text)
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {text!r}.") from None

    if number <= 0:
        raise ValueError(f"{name} must be a positive integer, got {number}.")
    return number


def _effective_model(model: str | None, settings: Settings) -> str:
    """Return the model to use, rejecting an explicitly empty one."""
    effective = model if model is not None else settings.default_model
    effective = effective.strip()
    if not effective:
        raise ValueError("--model must not be empty.")
    return effective


def _effective_call_limit(max_calls: str | None, settings: Settings) -> int:
    """Return ``--max-calls`` or the configured default, both positive."""
    call_limit = _parse_positive_int("--max-calls", max_calls)
    return call_limit if call_limit is not None else settings.max_model_calls


@app.command(help=APP_DESCRIPTION)
def start(
    model: str | None = typer.Option(
        None,
        "--model",
        "-m",
        metavar="MODEL_ID",
        help="Model ID to use (default: the configured OCTOPUS_MODEL).",
    ),
    workspace: Path | None = typer.Option(
        None,
        "--workspace",
        "-w",
        metavar="PATH",
        help="Folder the model's tools may use (default: current directory).",
    ),
    max_calls: str | None = typer.Option(
        None,
        "--max-calls",
        metavar="INT",
        help=(
            "Maximum number of model calls per agent run in agent mode and per "
            "session otherwise, as a positive integer."
        ),
    ),
    auto_edits: bool = typer.Option(
        False,
        "--auto-edits",
        help="Apply agent patches without asking (inside the workspace only).",
    ),
    version: bool = typer.Option(
        False,
        "--version",
        is_eager=True,
        callback=_version_callback,
        help="Show the Octopus version and exit.",
    ),
) -> None:
    """Start an Octopus session."""
    try:
        settings = load_settings()
        workspace_path = workspace if workspace is not None else Path.cwd()
        resolved_workspace = _resolve_workspace(workspace_path)
        call_limit = _effective_call_limit(max_calls, settings)
        effective_model = _effective_model(model, settings)

        print_banner(effective_model, resolved_workspace, call_limit)
    except KeyboardInterrupt:
        console.print()
        raise typer.Exit(code=130) from None
    except (ConfigError, ValueError) as exc:
        print_error(str(exc))
        raise typer.Exit(code=1) from None

    session = Session(
        model=effective_model,
        workspace=resolved_workspace,
        max_model_calls=call_limit,
        settings=settings,
        auto_edits=auto_edits,
    )
    run_repl(session)


@app.command(
    help="Apply one request with whole-file and diff edits on two copies "
    "and compare the results."
)
def compare(
    request: str = typer.Argument(
        ...,
        metavar="REQUEST",
        help="Change request sent to the model.",
    ),
    file: str = typer.Option(
        ...,
        "--file",
        "-f",
        metavar="PATH",
        help="File inside the workspace to change.",
    ),
    check: Path = typer.Option(
        ...,
        "--check",
        metavar="SCRIPT",
        help="Python check script kept outside the workspace; exit 0 means pass.",
    ),
    workspace: Path | None = typer.Option(
        None,
        "--workspace",
        "-w",
        metavar="PATH",
        help="Folder copied for each mode (default: current directory).",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        "-m",
        metavar="MODEL_ID",
        help="Model ID to use (default: the configured OCTOPUS_MODEL).",
    ),
    max_calls: str | None = typer.Option(
        None,
        "--max-calls",
        metavar="INT",
        help="Maximum number of model calls per mode, as a positive integer.",
    ),
) -> None:
    """Run both edit modes on separate copies and print one table."""
    try:
        settings = load_settings()
        workspace_path = workspace if workspace is not None else Path.cwd()
        resolved_workspace = _resolve_workspace(workspace_path)
        call_limit = _effective_call_limit(max_calls, settings)
        effective_model = _effective_model(model, settings)
        run_compare(
            settings=settings,
            workspace=resolved_workspace,
            file=file,
            check=check,
            request=request,
            model=effective_model,
            max_calls=call_limit,
        )
    except KeyboardInterrupt:
        console.print()
        raise typer.Exit(code=130) from None
    except (ConfigError, ValueError) as exc:
        print_error(str(exc))
        raise typer.Exit(code=1) from None


def _run_trace_check(settings: Settings, transport: httpx.BaseTransport | None) -> int:
    """Send a mockable trace-check request and print its user-facing result."""
    if not settings.respan_api_key:
        print_error("RESPAN_API_KEY is not set.")
        return 1
    trace_id, status = send_test_trace(
        settings.respan_api_key, transport=transport, endpoint=DEFAULT_ENDPOINT
    )
    if isinstance(status, int) and 200 <= status < 300:
        console.print(f"Respan accepted the test trace: {trace_id}", markup=False)
        return 0
    print_error(f"Respan trace-check failed: {status}")
    return 1


@app.command(help="Verify the Respan API key and trace endpoint without a model call.")
def trace_check(ctx: typer.Context) -> None:
    """Send a tiny trace directly to Respan."""
    try:
        settings = load_settings()
    except ConfigError as exc:
        print_error(str(exc))
        raise typer.Exit(code=1) from None
    context_object = ctx.obj if isinstance(ctx.obj, dict) else {}
    transport = context_object.get("trace_transport")
    exit_code = _run_trace_check(settings, transport)
    if exit_code:
        raise typer.Exit(code=exit_code)


@app.command(help="Build the Docker image used to run isolated project tests.")
def sandbox_build() -> None:
    """Build the pinned Octopus test sandbox image."""
    succeeded, message = build_sandbox()
    if succeeded:
        console.print(message, markup=False)
        return
    print_error(message)
    raise typer.Exit(code=1)


@app.command(help="Run project tests in a disposable Docker sandbox.")
def test(
    workspace: Path | None = typer.Option(
        None,
        "--workspace",
        "-w",
        metavar="PATH",
        help="Project workspace to copy into the sandbox (default: current directory).",
    ),
    timeout: str | None = typer.Option(
        None,
        "--timeout",
        metavar="INT",
        help="Maximum test-run time in seconds (default: OCTOPUS_TEST_TIMEOUT_SECONDS).",
    ),
) -> None:
    """Run pytest in an isolated container; no model credentials are needed."""
    try:
        timeout_seconds = (
            _parse_positive_int("--timeout", timeout)
            if timeout is not None
            else load_test_timeout()
        )
        assert timeout_seconds is not None
        target_workspace = _resolve_workspace(workspace or Path.cwd())
    except (ConfigError, ValueError) as exc:
        print_error(str(exc))
        raise typer.Exit(code=1) from None

    report: TestReport = run_tests(target_workspace, timeout_seconds)
    print_report(report)
    if not report.verified:
        raise typer.Exit(code=1)


def main() -> None:
    """Run the Typer application and keep usage errors to one red line."""
    try:
        exit_code = app(standalone_mode=False)
    except KeyboardInterrupt:
        console.print()
        raise SystemExit(130) from None
    except Exception as exc:
        # Typer has vendored Click in some versions; both exception types expose
        # format_message(), so duck typing keeps this working across versions.
        formatter = getattr(exc, "format_message", None)
        if formatter is None:
            raise
        print_error(formatter())
        raise SystemExit(1) from None

    if exit_code:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
