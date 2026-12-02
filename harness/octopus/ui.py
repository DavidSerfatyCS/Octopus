"""Shared Rich console and terminal rendering for Octopus."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from octopus import __version__

console = Console()

OCTOPUS_ART = r"""
                .-''''''''-.
              .'            '.
             /                \
   __       |  _____    _____  |       __
  /  \      |=[#####]==[#####]=|      /  \
 ( (\ \     |  '---'    '---'  |     / /) )
  \_\ \ \    \       ___/     /    / / /_/
      \ \'-._ '.____________.' _.-'/ /
        '-.__ _/ /  /  \  \ \_ __.-'
             (_ (  (    )  ) _)
               \_\  \__/  /_/
""".strip("\n")

ART_WIDTH = max(len(line) for line in OCTOPUS_ART.splitlines())

# Table cell padding (two columns) plus Panel border and padding.
_LAYOUT_CHROME = 8


def _octopus_art() -> Text:
    """Return the art as positioned Text spans instead of Rich markup."""
    art = Text(OCTOPUS_ART, style="magenta")
    offset = 0
    for line in OCTOPUS_ART.splitlines():
        start = 0
        while (index := line.find("=[#####]=", start)) != -1:
            art.stylize("bold white", offset + index, offset + index + len("=[#####]="))
            start = index + 1
        smirk = line.find("___/")
        if smirk != -1:
            art.stylize("bright_cyan", offset + smirk, offset + smirk + len("___/"))
        offset += len(line) + 1
    return art


def _banner_info(model: str, workspace: Path, max_model_calls: int) -> Text:
    """Build the right-hand information column."""
    info = Text()
    info.append("OCTOPUS", style="bold")
    info.append("\n")
    info.append("your own coding harness", style="dim")
    info.append("\n")
    info.append(__version__, style="cyan")
    info.append("\n\n")
    info.append("Model", style="bold")
    info.append(f"      {model}\n")
    info.append("Workspace", style="bold")
    info.append(f"  {workspace}\n")
    info.append("Max calls", style="bold")
    info.append(f"  {max_model_calls}")
    return info


def _compact_banner(model: str, workspace: Path, max_model_calls: int) -> Panel:
    """Build the original text-only panel used when the art does not fit."""
    body = "\n".join(
        (
            f"[bold]Model[/bold]      {escape(model)}",
            f"[bold]Workspace[/bold]  {escape(str(workspace))}",
            f"[bold]Max calls[/bold]  {max_model_calls}",
        )
    )
    return Panel(
        body,
        title=f"Octopus {__version__}",
        border_style="cyan",
        expand=False,
    )


def print_banner(model: str, workspace: Path, max_model_calls: int) -> None:
    """Render the startup banner with the effective session settings."""
    info = _banner_info(model, workspace, max_model_calls)
    info_width = max(len(line) for line in info.plain.splitlines())
    required_width = ART_WIDTH + info_width + _LAYOUT_CHROME

    if console.width < required_width:
        console.print(_compact_banner(model, workspace, max_model_calls))
        return

    table = Table.grid(padding=(0, 1))
    table.add_column(no_wrap=True)
    table.add_column(no_wrap=True, vertical="middle")
    table.add_row(_octopus_art(), info)
    console.print(
        Panel(
            table,
            title=f"Octopus {__version__}",
            border_style="cyan",
            expand=False,
        )
    )


def print_error(message: str) -> None:
    """Print one escaped red error line."""
    console.print(f"[red]{escape(message)}[/red]")
