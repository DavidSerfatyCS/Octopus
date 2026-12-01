"""Command-line entry point for Octopus."""

from __future__ import annotations

from pathlib import Path

import typer

from octopus import __version__
from octopus.config import ConfigError, load_settings
from octopus.repl import run_repl
from octopus.session import Session
from octopus.ui import console, print_banner, print_error

APP_DESCRIPTION = (
    "Octopus is a small AI coding harness. It sends your requests to a model "
    "and lets the model inspect and edit files inside one workspace folder."
)

app = typer.Typer(
    add_completion=False,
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
        help="Maximum number of model calls, as a positive integer.",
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
        call_limit = _parse_positive_int("--max-calls", max_calls)
        if call_limit is None:
            call_limit = settings.max_model_calls

        effective_model = model if model is not None else settings.default_model
        effective_model = effective_model.strip()
        if not effective_model:
            raise ValueError("--model must not be empty.")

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
    )
    run_repl(session)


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
