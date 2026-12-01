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

    ``history`` holds the chat messages exchanged with the model. It is only
    read by the milestone 1 handler; a later task owns writing to it.
    ``model_calls`` counts every request sent to the model, including retries.
    """

    model: str
    workspace: Path
    max_model_calls: int
    history: list[dict] = field(default_factory=list)
    settings: Settings | None = None
    model_calls: int = 0
