"""Session state shared by the REPL and the model request handler."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from octopus.config import Settings


@dataclass
class Session:
    """One interactive Octopus session.

    ``history`` holds a compact transcript of successful requests: the user's
    text and a one-line summary of the write, never the full file.
    ``current_file`` is the relative name of the file being developed, or
    ``None`` before the first successful write. ``model_calls`` counts every
    request sent to the model, including retries. ``preview_mode`` is either
    ``"short"`` (first 30 lines) or ``"full"``. ``edit_mode`` is ``"whole"``
    (complete file), ``"diff"`` (unified diff for ``current_file``), or
    ``"agent"`` (tool-using agent). ``auto_edits`` controls whether agent
    patches require confirmation.
    """

    model: str
    workspace: Path
    max_model_calls: int
    history: list[dict] = field(default_factory=list)
    settings: Settings | None = None
    model_calls: int = 0
    current_file: str | None = None
    preview_mode: str = "short"
    edit_mode: str = "whole"
    auto_edits: bool = False
