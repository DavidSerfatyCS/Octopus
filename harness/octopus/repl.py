"""Interactive read-eval-print loop for an Octopus session."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from octopus import client as model_client
from octopus.agent import run_agent
from octopus.diff_edit import handle_diff_request
from octopus.session import Session
from octopus.single_file import handle_single_file_request
from octopus.ui import console, print_error
from octopus.tracing import RespanObserver
from octopus.testrunner import print_report, run_tests as run_test_suite
from octopus.workspace import WorkspaceError, resolve_in_workspace

PROMPT = "octopus> "
DIFF_PROMPT = "octopus[diff]> "
AGENT_PROMPT = "octopus[agent]> "
AGENT_AUTO_PROMPT = "octopus[agent:auto]> "
BLOCK_DELIMITER = '"""'
EXIT_COMMANDS = frozenset({"/exit", "/quit", "exit", "quit"})
PREVIEW_MODES = frozenset({"full", "short"})
CONFIRM_YES = frozenset({"y", "yes"})


def _prompt_for(session: Session) -> str:
    """Return the REPL prompt that matches the session's edit mode."""
    if session.edit_mode == "agent":
        return AGENT_AUTO_PROMPT if session.auto_edits else AGENT_PROMPT
    return DIFF_PROMPT if session.edit_mode == "diff" else PROMPT


def _read_input(session: Session) -> str:
    """Read one line from the shared console with the mode-aware prompt."""
    return console.input(_prompt_for(session), markup=False)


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


def _parse_confirmation(answer: str) -> bool:
    """Accept only an explicit yes; every other answer means no."""
    return answer.strip().lower() in CONFIRM_YES


def _terminal_confirm(prompt: str) -> bool:
    """Ask for a y/N confirmation; EOF, Ctrl+C and anything else mean no."""
    try:
        answer = console.input(f"{prompt} ", markup=False)
    except (EOFError, KeyboardInterrupt):
        console.print()
        return False
    return _parse_confirmation(answer)


def handle_request_with_model(
    session: Session,
    text: str,
    *,
    observer_factory: Callable[..., Any] | None = None,
) -> None:
    """Send a request through the real OpenRouter client.

    The session's edit mode picks the handler: whole-file JSON, a unified diff
    for the current file, or the tool-using agent. Kept as a thin wrapper so
    ``run_repl`` has a default handler while tests can still inject their own.
    """
    if session.edit_mode == "agent":
        confirm = (lambda _prompt: True) if session.auto_edits else _terminal_confirm
        test_runner = None
        if session.settings is not None:
            timeout_seconds = session.settings.test_timeout_seconds
            test_runner = lambda: run_test_suite(session.workspace, timeout_seconds)
        observer = None
        if session.settings is not None and session.settings.respan_api_key:
            factory = observer_factory or RespanObserver
            observer = factory(
                session.settings.respan_api_key,
                session.model,
                text,
            )
        else:
            console.print(
                "[dim]Respan tracing off (no RESPAN_API_KEY).[/dim]",
                markup=False,
            )
        run_agent(
            session,
            text,
            model_client,
            confirm=confirm,
            limit=session.max_model_calls,
            observer=observer,
            test_runner=test_runner,
        )
        if observer is not None:
            status = getattr(observer, "last_status", None)
            state = (
                "sent"
                if isinstance(status, int) and 200 <= status < 300
                else f"not sent: {status or 'unknown'}"
            )
            console.print(
                f"Respan trace: {observer.trace_id} ({state})",
                markup=False,
                highlight=False,
            )
        return
    if session.edit_mode == "diff":
        handle_diff_request(session, text, model_client, _terminal_confirm)
        return
    handle_single_file_request(session, text, model_client)


def _print_help() -> None:
    """Show the commands available in the REPL."""
    console.print(
        "Available commands:\n"
        "  /help            Show this help\n"
        "  /test            Run the test suite without a model call\n"
        "  /reset           Forget the conversation and the current file\n"
        "  /mode whole|diff [file]|agent  Show or switch the edit mode\n"
        "  /edits ask|auto  Ask before patches or apply them automatically\n"
        "  /preview full    Show the whole proposed file in the preview\n"
        "  /preview short   Show only the first 30 lines (default)\n"
        "  /exit            End the session\n"
        "  /quit            End the session\n"
        "\n"
        "Multi-line requests:\n"
        '  Type a line with only """ to start a block, write the request,\n'
        '  then a line with only """ to send it as one request.\n'
        "  Ctrl+C inside a block cancels the block, not the session.",
        markup=False,
        highlight=False,
    )


def _set_preview_mode(session: Session, argument: str) -> None:
    """Store the preview length used by the next proposal."""
    if argument not in PREVIEW_MODES:
        print_error("Usage: /preview full|short")
        return
    session.preview_mode = argument
    console.print(f"[dim]Preview: {argument}.[/dim]")


def _set_edit_mode(session: Session, argument: str) -> None:
    """Show the edit mode, or switch it to whole/diff/agent."""
    if not argument:
        edits = "auto" if session.auto_edits else "ask"
        if session.edit_mode == "agent":
            console.print(f"[dim]Mode: agent, edits: {edits}[/dim]")
        else:
            filename = session.current_file or "none"
            console.print(
                f"[dim]Mode: {session.edit_mode}, file: {filename}, edits: {edits}[/dim]"
            )
        return

    parts = argument.split(maxsplit=1)
    mode = parts[0].lower()
    filename = parts[1].strip() if len(parts) == 2 else None

    if mode == "whole" and filename is None:
        session.edit_mode = "whole"
        console.print("[dim]Edit mode: whole.[/dim]")
        return

    if mode == "agent" and filename is None:
        session.edit_mode = "agent"
        console.print("[dim]Edit mode: agent.[/dim]")
        return

    if mode == "diff":
        target = filename if filename is not None else session.current_file
        if target is None:
            print_error("Diff mode needs a file; use /mode diff <file>.")
            return
        if filename is not None:
            try:
                path = resolve_in_workspace(session.workspace, filename)
            except WorkspaceError as exc:
                print_error(f"Cannot use {filename!r} for diff mode: {exc}")
                return
            if not path.is_file():
                print_error(f"No such file in the workspace: {filename}")
                return
        session.current_file = target
        session.edit_mode = "diff"
        console.print(f"[dim]Edit mode: diff ({target}).[/dim]")
        return

    print_error("Usage: /mode whole|diff [file]|agent")


def _set_auto_edits(session: Session, argument: str) -> None:
    """Show or set whether agent edits ask for confirmation."""
    if not argument:
        value = "auto" if session.auto_edits else "ask"
        console.print(f"[dim]Edits: {value}[/dim]")
        return
    mode = argument.lower()
    if mode == "ask":
        session.auto_edits = False
        console.print("[dim]Edits: ask.[/dim]")
    elif mode == "auto":
        session.auto_edits = True
        console.print(
            "[dim]Auto edits enabled: patches are applied without asking, "
            "inside the workspace only.[/dim]"
        )
    else:
        print_error("Usage: /edits ask|auto")


def _reset_session(session: Session) -> None:
    """Forget the compact history, the file being developed and the mode."""
    session.history.clear()
    session.current_file = None
    session.edit_mode = "whole"
    session.auto_edits = False
    console.print("[dim]Session reset.[/dim]")


def _print_goodbye() -> None:
    """Print a single short farewell line."""
    console.print("[dim]Goodbye.[/dim]")


def _error_line(exc: Exception) -> str:
    """Turn an unexpected handler failure into one readable line."""
    message = str(exc).strip() or exc.__class__.__name__
    return f"Request failed: {message}"


def _run_test_command(session: Session) -> None:
    """Run and print tests directly without adding a model request to history."""
    if session.settings is None:
        print_error("Cannot run tests: session settings are missing.")
        return
    try:
        report = run_test_suite(
            session.workspace, session.settings.test_timeout_seconds
        )
    except Exception as exc:
        print_error(f"Test run failed: {exc.__class__.__name__}.")
        return
    print_report(report)


def run_repl(
    session: Session,
    read_input: Callable[[], str] | None = None,
    handle_request: Callable[[Session, str], None] = handle_request_with_model,
) -> None:
    """Run the interactive loop until the user exits.

    ``read_input`` and ``handle_request`` are injectable so the loop can be
    tested without a terminal or a model. Without an injected reader the
    prompt follows the session's edit mode.
    """
    read = read_input if read_input is not None else lambda: _read_input(session)
    while True:
        try:
            text = read()
        except (EOFError, KeyboardInterrupt):
            _print_goodbye()
            return

        if text.strip() == BLOCK_DELIMITER:
            try:
                block = _read_block(read)
            except EOFError:
                _print_goodbye()
                return
            if block is None:
                continue
            text = block
        else:
            stripped = text.strip()
            command = stripped.lower()
            if not command:
                continue
            if command in EXIT_COMMANDS:
                _print_goodbye()
                return
            if command == "/help":
                _print_help()
                continue
            if command == "/test":
                _run_test_command(session)
                continue
            if command == "/reset":
                _reset_session(session)
                continue
            if command == "/mode" or command.startswith("/mode "):
                _set_edit_mode(session, stripped[len("/mode") :].strip())
                continue
            if command == "/edits" or command.startswith("/edits "):
                _set_auto_edits(session, stripped[len("/edits") :].strip())
                continue
            if command == "/preview" or command.startswith("/preview "):
                _set_preview_mode(session, command[len("/preview") :].strip())
                continue

        if not text.strip():
            continue

        try:
            handle_request(session, text)
        except KeyboardInterrupt:
            if session.edit_mode != "agent":
                raise
            console.print("[dim]Agent run cancelled; session remains active.[/dim]")
        except Exception as exc:  # A bad request must not end the session.
            print_error(_error_line(exc))
