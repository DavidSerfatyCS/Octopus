"""Shared Rich console and terminal rendering for Octopus."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from octopus import __version__

console = Console()


def print_banner(model: str, workspace: Path, max_model_calls: int) -> None:
    """Render the startup banner with the effective session settings."""
    body = "\n".join(
        (
            f"[bold]Model[/bold]      {escape(model)}",
            f"[bold]Workspace[/bold]  {escape(str(workspace))}",
            f"[bold]Max calls[/bold]  {max_model_calls}",
        )
    )
    console.print(
        Panel(
            body,
            title=f"Octopus {__version__}",
            border_style="cyan",
            expand=False,
        )
    )


def print_not_implemented() -> None:
    """Print the placeholder shown until the interactive session exists."""
    console.print("[dim]Interactive session not implemented yet.[/dim]")


def print_error(message: str) -> None:
    """Print one escaped red error line."""
    console.print(f"[red]{escape(message)}[/red]")
