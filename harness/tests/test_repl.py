"""Tests for the interactive REPL loop."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pytest

import octopus.repl as repl
from octopus.repl import _parse_confirmation, _terminal_confirm, run_repl
from octopus.session import Session


def make_session(workspace: Path = Path(".")) -> Session:
    return Session(model="test/model", workspace=workspace, max_model_calls=3)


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
    assert "/preview full" in output
    assert "/preview short" in output
    assert "/mode whole|diff" in output
    assert "/exit" in output
    assert "/quit" in output
    assert '"""' in output
    assert "Ctrl+C inside a block" in output


def test_multiline_block_is_sent_as_one_request(capsys):
    calls: list[str] = []
    run_repl(
        make_session(),
        read_input=make_reader(['"""', "first line", "second line", '"""', "/exit"]),
        handle_request=lambda session, text: calls.append(text),
    )

    assert calls == ["first line\nsecond line"]
    assert "Goodbye." in capsys.readouterr().out


def test_keyboard_interrupt_inside_block_cancels_only_the_block(capsys):
    calls: list[str] = []
    run_repl(
        make_session(),
        read_input=make_reader(
            ['"""', "half a request", KeyboardInterrupt(), "after the block", "/exit"]
        ),
        handle_request=lambda session, text: calls.append(text),
    )

    output = capsys.readouterr().out
    assert calls == ["after the block"]
    assert "Multi-line block cancelled." in output
    assert "Goodbye." in output


def test_preview_full_is_stored_on_the_session(capsys):
    session = make_session()
    run_repl(
        session,
        read_input=make_reader(["/preview full", "/exit"]),
        handle_request=lambda session, text: None,
    )

    assert session.preview_mode == "full"
    assert "Preview: full." in capsys.readouterr().out


def test_preview_short_is_the_default_and_can_be_restored(capsys):
    session = make_session()
    assert session.preview_mode == "short"

    run_repl(
        session,
        read_input=make_reader(["/preview full", "/preview short", "/exit"]),
        handle_request=lambda session, text: None,
    )

    assert session.preview_mode == "short"


def test_invalid_preview_argument_keeps_the_current_mode(capsys):
    session = make_session()
    run_repl(
        session,
        read_input=make_reader(["/preview everything", "/exit"]),
        handle_request=lambda session, text: None,
    )

    output = capsys.readouterr().out
    assert session.preview_mode == "short"
    assert "Usage: /preview full|short" in output


def test_reset_clears_history_and_current_file(capsys):
    session = make_session()
    session.history = [
        {"role": "user", "content": "build it"},
        {"role": "assistant", "content": "Wrote portfolio.py (9 bytes)."},
    ]
    session.current_file = "portfolio.py"
    session.edit_mode = "diff"
    calls: list[str] = []

    run_repl(
        session,
        read_input=make_reader(["/reset", "/exit"]),
        handle_request=lambda session, text: calls.append(text),
    )

    output = capsys.readouterr().out
    assert session.history == []
    assert session.current_file is None
    assert session.edit_mode == "whole"
    assert calls == []
    assert "Session reset." in output


def test_mode_prints_the_current_mode_and_file(capsys):
    session = make_session()
    session.current_file = "portfolio.py"

    run_repl(
        session,
        read_input=make_reader(["/mode", "/exit"]),
        handle_request=lambda session, text: None,
    )

    output = capsys.readouterr().out
    assert "Mode: whole" in output
    assert "portfolio.py" in output


def test_mode_diff_with_an_existing_file_switches_and_sets_it(tmp_path, capsys):
    (tmp_path / "portfolio.py").write_text("print(1)\n", encoding="utf-8")
    session = make_session(tmp_path)

    run_repl(
        session,
        read_input=make_reader(["/mode diff portfolio.py", "/exit"]),
        handle_request=lambda session, text: None,
    )

    assert session.edit_mode == "diff"
    assert session.current_file == "portfolio.py"
    assert "Edit mode: diff (portfolio.py)." in capsys.readouterr().out


def test_mode_diff_uses_the_current_file_when_none_is_given(tmp_path, capsys):
    (tmp_path / "portfolio.py").write_text("print(1)\n", encoding="utf-8")
    session = make_session(tmp_path)
    session.current_file = "portfolio.py"

    run_repl(
        session,
        read_input=make_reader(["/mode diff", "/exit"]),
        handle_request=lambda session, text: None,
    )

    assert session.edit_mode == "diff"
    assert "Edit mode: diff (portfolio.py)." in capsys.readouterr().out


def test_mode_whole_switches_back(capsys):
    session = make_session()
    session.edit_mode = "diff"
    session.current_file = "portfolio.py"

    run_repl(
        session,
        read_input=make_reader(["/mode whole", "/exit"]),
        handle_request=lambda session, text: None,
    )

    assert session.edit_mode == "whole"
    assert "Edit mode: whole." in capsys.readouterr().out


def test_mode_diff_without_a_file_keeps_the_mode(capsys):
    session = make_session()

    run_repl(
        session,
        read_input=make_reader(["/mode diff", "/exit"]),
        handle_request=lambda session, text: None,
    )

    output = capsys.readouterr().out
    assert session.edit_mode == "whole"
    assert "Diff mode needs a file" in output


def test_mode_diff_with_a_missing_file_keeps_the_mode(tmp_path, capsys):
    session = make_session(tmp_path)

    run_repl(
        session,
        read_input=make_reader(["/mode diff nope.py", "/exit"]),
        handle_request=lambda session, text: None,
    )

    output = capsys.readouterr().out
    assert session.edit_mode == "whole"
    assert session.current_file is None
    assert "No such file in the workspace: nope.py" in output


def test_mode_diff_with_a_path_outside_the_workspace_keeps_the_mode(
    tmp_path, capsys
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (tmp_path / "outside.py").write_text("keep me\n", encoding="utf-8")
    session = make_session(workspace)

    run_repl(
        session,
        read_input=make_reader(["/mode diff ../outside.py", "/exit"]),
        handle_request=lambda session, text: None,
    )

    output = capsys.readouterr().out
    assert session.edit_mode == "whole"
    assert session.current_file is None
    assert "escapes the workspace" in output


def test_mode_with_a_bad_argument_shows_usage(capsys):
    session = make_session()

    run_repl(
        session,
        read_input=make_reader(["/mode everything", "/exit"]),
        handle_request=lambda session, text: None,
    )

    output = capsys.readouterr().out
    assert session.edit_mode == "whole"
    assert "Usage: /mode whole|diff [file]" in output


def test_requests_dispatch_on_the_edit_mode(monkeypatch, tmp_path):
    calls: list[tuple[str, str]] = []

    def fake_whole(session, text, client):
        calls.append(("whole", text))

    def fake_diff(session, text, client, confirm):
        calls.append(("diff", text))

    monkeypatch.setattr(repl, "handle_single_file_request", fake_whole)
    monkeypatch.setattr(repl, "handle_diff_request", fake_diff)

    session = make_session(tmp_path)
    run_repl(
        session,
        read_input=make_reader(["first", "/exit"]),
        handle_request=repl.handle_request_with_model,
    )
    session.edit_mode = "diff"
    run_repl(
        session,
        read_input=make_reader(["second", "/exit"]),
        handle_request=repl.handle_request_with_model,
    )

    assert calls == [("whole", "first"), ("diff", "second")]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("y", True),
        ("Y", True),
        ("yes", True),
        ("YES", True),
        ("  yes  ", True),
        ("n", False),
        ("no", False),
        ("", False),
        ("yep", False),
    ],
)
def test_confirmation_accepts_only_an_explicit_yes(answer, expected):
    assert _parse_confirmation(answer) is expected


def test_terminal_confirmation_treats_eof_as_no(monkeypatch):
    def fake_input(prompt: str = "", **kwargs) -> str:
        raise EOFError

    monkeypatch.setattr(repl.console, "input", fake_input)

    assert _terminal_confirm("Apply? [y/N]") is False


def test_terminal_confirmation_treats_ctrl_c_as_no(monkeypatch):
    def fake_input(prompt: str = "", **kwargs) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(repl.console, "input", fake_input)

    assert _terminal_confirm("Apply? [y/N]") is False


def test_terminal_confirmation_accepts_yes_from_the_console(monkeypatch):
    monkeypatch.setattr(repl.console, "input", lambda prompt="", **kwargs: "yes")

    assert _terminal_confirm("Apply? [y/N]") is True


def test_prompt_follows_the_edit_mode(monkeypatch):
    session = make_session()
    prompts: list[str] = []

    def fake_input(prompt: str = "", **kwargs) -> str:
        prompts.append(prompt)
        raise EOFError

    monkeypatch.setattr(repl.console, "input", fake_input)

    run_repl(session)
    session.edit_mode = "diff"
    session.current_file = "portfolio.py"
    run_repl(session)

    assert prompts == ["octopus> ", "octopus[diff]> "]


def test_default_handler_requires_session_settings(capsys):
    # The default handler uses the real client, so it must refuse before any
    # network call when the session has no settings.
    run_repl(make_session(), read_input=make_reader(["write a file", "/exit"]))

    output = capsys.readouterr().out
    assert "Request failed" in output
    assert "settings" in output.lower()
    assert "Goodbye." in output
