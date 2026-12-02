"""Interactive read-eval-print loop for an Octopus session."""

from __future__ import annotations

from collections.abc import Callable

from octopus import client as model_client
from octopus.session import Session
from octopus.single_file import handle_single_file_request
from octopus.ui import console, print_error

PROMPT = "octopus> "
BLOCK_DELIMITER = '"""'
EXIT_COMMANDS = frozenset({"/exit", "/quit", "exit", "quit"})
PREVIEW_MODES = frozenset({"full", "short"})


def _read_input() -> str:
    """Read one line from the shared console."""
    return console.input(PROMPT)


def _read_block(read_input: Callable[[], str]) -> str | None:
    """Read lines until a closing delimiter line.

    Returns the joined block, or ``None`` when the user cancels it with Ctrl+C.
    Taking ``read_input`` as an argument keeps the block reader scriptable in
    tests, exactly like the main loop.
    """
    lines: list[str] = []
    while True:
        try:
            line = read_input()
        except KeyboardInterrupt:
            console.print("[dim]Multi-line block cancelled.[/dim]")
            return None
        if line.strip() == BLOCK_DELIMITER:
            return "\n".join(lines)
        lines.append(line)


def handle_request_with_model(session: Session, text: str) -> None:
    """Send a request through the real OpenRouter client.

    Kept as a thin wrapper so ``run_repl`` has a default handler while tests
    can still inject their own ``handle_request``.
    """
    handle_single_file_request(session, text, model_client)


def _print_help() -> None:
    """Show the commands available in the REPL."""
    console.print(
        "Available commands:\n"
        "  /help            Show this help\n"
        "  /reset           Forget the conversation and the current file\n"
        "  /preview full    Show the whole proposed file in the preview\n"
        "  /preview short   Show only the first 30 lines (default)\n"
        "  /exit            End the session\n"
        "  /quit            End the session\n"
        "\n"
        "Multi-line requests:\n"
        '  Type a line with only """ to start a block, write the request,\n'
        '  then a line with only """ to send it as one request.\n'
        "  Ctrl+C inside a block cancels the block, not the session."
    )


def _set_preview_mode(session: Session, argument: str) -> None:
    """Store the preview length used by the next proposal."""
    if argument not in PREVIEW_MODES:
        print_error("Usage: /preview full|short")
        return
    session.preview_mode = argument
    console.print(f"[dim]Preview: {argument}.[/dim]")


def _reset_session(session: Session) -> None:
    """Forget the compact history and the file being developed."""
    session.history.clear()
    session.current_file = None
    console.print("[dim]Session reset.[/dim]")


def _print_goodbye() -> None:
    """Print a single short farewell line."""
    console.print("[dim]Goodbye.[/dim]")


def _error_line(exc: Exception) -> str:
    """Turn an unexpected handler failure into one readable line."""
    message = str(exc).strip() or exc.__class__.__name__
    return f"Request failed: {message}"


def run_repl(
    session: Session,
    read_input: Callable[[], str] = _read_input,
    handle_request: Callable[[Session, str], None] = handle_request_with_model,
) -> None:
    """Run the interactive loop until the user exits.

    ``read_input`` and ``handle_request`` are injectable so the loop can be
    tested without a terminal or a model.
    """
    while True:
        try:
            text = read_input()
        except (EOFError, KeyboardInterrupt):
            _print_goodbye()
            return

        if text.strip() == BLOCK_DELIMITER:
            try:
                block = _read_block(read_input)
            except EOFError:
                _print_goodbye()
                return
            if block is None:
                continue
            text = block
        else:
            command = text.strip().lower()
            if not command:
                continue
            if command in EXIT_COMMANDS:
                _print_goodbye()
                return
            if command == "/help":
                _print_help()
                continue
            if command == "/reset":
                _reset_session(session)
                continue
            if command == "/preview" or command.startswith("/preview "):
                _set_preview_mode(session, command[len("/preview") :].strip())
                continue

        if not text.strip():
            continue

        try:
            handle_request(session, text)
        except Exception as exc:  # A bad request must not end the session.
            print_error(_error_line(exc))
