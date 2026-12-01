"""Session state shared by the REPL and, later, the model loop."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Session:
    """One interactive Octopus session.

    ``history`` holds the chat messages exchanged with the model. It stays
    empty until the model client is added in a later task.
    """

    model: str
    workspace: Path
    max_model_calls: int
    history: list[dict] = field(default_factory=list)
