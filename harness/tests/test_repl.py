"""Tests for the interactive REPL loop."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pytest

from octopus.repl import run_repl
from octopus.session import Session


def make_session() -> Session:
    return Session(model="test/model", workspace=Path("."), max_model_calls=3)


def make_reader(items: Iterable[str | BaseException]):
    """Build a scripted ``read_input`` that yields lines or raises items."""
    iterator = iter(items)

    def read_input() -> str:
        try:
            item = next(iterator)
        except StopIteration:
            raise AssertionError("REPL read past the end of the scripted input")
        if isinstance(item, BaseException):
            raise item
        return item

    return read_input


@pytest.mark.parametrize("command", ["/exit", "/quit", "exit", "quit", "  /EXIT  "])
def test_exit_commands_end_the_session(capsys, command):
    calls: list[str] = []
    run_repl(
        make_session(),
        read_input=make_reader([command]),
        handle_request=lambda session, text: calls.append(text),
    )

    output = capsys.readouterr().out
    assert calls == []
    assert "Goodbye." in output


def test_empty_lines_are_ignored(capsys):
    calls: list[str] = []
    run_repl(
        make_session(),
        read_input=make_reader(["", "   ", "\t", "hello", "/exit"]),
        handle_request=lambda session, text: calls.append(text),
    )

    assert calls == ["hello"]
    assert "Goodbye." in capsys.readouterr().out


def test_request_reaches_handler_with_exact_text(capsys):
    calls: list[str] = []
    request = "  please edit demo/app.py  "
    run_repl(
        make_session(),
        read_input=make_reader([request, "/exit"]),
        handle_request=lambda session, text: calls.append(text),
    )

    assert calls == [request]
    assert "Goodbye." in capsys.readouterr().out


def test_eof_ends_cleanly(capsys):
    run_repl(make_session(), read_input=make_reader([EOFError()]))

    assert "Goodbye." in capsys.readouterr().out


def test_keyboard_interrupt_ends_cleanly(capsys):
    run_repl(make_session(), read_input=make_reader([KeyboardInterrupt()]))

    assert "Goodbye." in capsys.readouterr().out


def test_failing_handler_does_not_stop_the_loop(capsys):
    calls: list[str] = []

    def handler(session, text):
        calls.append(text)
        if text == "boom":
            raise RuntimeError("kaboom")

    run_repl(
        make_session(),
        read_input=make_reader(["boom", "after", "/exit"]),
        handle_request=handler,
    )

    output = capsys.readouterr().out
    assert calls == ["boom", "after"]
    assert "Request failed: kaboom" in output
    assert "Goodbye." in output


def test_help_lists_available_commands(capsys):
    run_repl(
        make_session(),
        read_input=make_reader(["/help", "/exit"]),
        handle_request=lambda session, text: None,
    )

    output = capsys.readouterr().out
    assert "/help" in output
    assert "/reset" in output
    assert "/exit" in output
    assert "/quit" in output


def test_reset_clears_history_and_current_file(capsys):
    session = make_session()
    session.history = [
        {"role": "user", "content": "build it"},
        {"role": "assistant", "content": "Wrote portfolio.py (9 bytes)."},
    ]
    session.current_file = "portfolio.py"
    calls: list[str] = []

    run_repl(
        session,
        read_input=make_reader(["/reset", "/exit"]),
        handle_request=lambda session, text: calls.append(text),
    )

    output = capsys.readouterr().out
    assert session.history == []
    assert session.current_file is None
    assert calls == []
    assert "Session reset." in output


def test_default_handler_requires_session_settings(capsys):
    # The default handler uses the real client, so it must refuse before any
    # network call when the session has no settings.
    run_repl(make_session(), read_input=make_reader(["write a file", "/exit"]))

    output = capsys.readouterr().out
    assert "Request failed" in output
    assert "settings" in output.lower()
    assert "Goodbye." in output
