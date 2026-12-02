"""Tests for CLI option parsing and error handling."""

from io import StringIO
from pathlib import Path

import pytest
import httpx
from rich.console import Console
from typer.testing import CliRunner

from octopus import __version__, ui
import octopus.cli as cli
from octopus.cli import app
from octopus.config import Settings

runner = CliRunner()


@pytest.fixture(autouse=True)
def base_env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-1234567890abcd")
    monkeypatch.setenv("OCTOPUS_MODEL", "deepseek/deepseek-v4-flash")


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_auto_edits_option_sets_the_new_session_flag(monkeypatch, tmp_path):
    settings = Settings(
        openrouter_api_key="not-used-by-test",
        openrouter_base_url="https://openrouter.invalid/api/v1",
        respan_api_key=None,
        default_model="test/model",
        max_model_calls=7,
        test_timeout_seconds=5,
    )
    sessions = []
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli, "run_repl", lambda session: sessions.append(session))

    result = runner.invoke(app, ["start", "-w", str(tmp_path), "--auto-edits"])

    assert result.exit_code == 0
    assert len(sessions) == 1
    assert sessions[0].auto_edits is True


def test_start_max_calls_help_explains_agent_run_scope():
    result = runner.invoke(app, ["start", "--help"])
    output = " ".join(result.output.replace("\\n", " ").split())

    assert result.exit_code == 0
    assert "per agent run" in output
    assert "in agent mode" in output
    assert "per session otherwise" in output


def test_banner_shows_model_workspace_and_limit(tmp_path):
    result = runner.invoke(
        app, ["-m", "qwen/qwen3-coder-30b-a3b-instruct", "-w", str(tmp_path), "--max-calls", "5"]
    )
    assert result.exit_code == 0
    assert "Octopus" in result.output
    assert "qwen/qwen3-coder-30b-a3b-instruct" in result.output
    assert "5" in result.output


def test_banner_shows_sunglasses(monkeypatch):
    output = StringIO()
    monkeypatch.setattr(ui, "console", Console(file=output, width=120))

    ui.print_banner("test-model", Path("demo"), 5)

    assert "[#####]" in output.getvalue()


def test_banner_falls_back_on_narrow_console(monkeypatch):
    output = StringIO()
    monkeypatch.setattr(ui, "console", Console(file=output, width=40))

    ui.print_banner("test-model", Path("demo"), 5)

    rendered = output.getvalue()
    assert "[#####]" not in rendered
    assert "test-model" in rendered
    assert "Max calls" in rendered


def test_default_model_comes_from_settings(tmp_path):
    result = runner.invoke(app, ["-w", str(tmp_path)])
    assert result.exit_code == 0
    assert "deepseek/deepseek-v4-flash" in result.output


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["-w", "does-not-exist"], "does not exist"),
        (["--max-calls", "0"], "positive integer"),
        (["--max-calls", "abc"], "must be an integer"),
        (["-m", " "], "must not be empty"),
    ],
)
def test_invalid_options_exit_with_one_line_error(tmp_path, args, message):
    if "-w" not in args:
        args = [*args, "-w", str(tmp_path)]
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert message in result.output
    assert "Traceback" not in result.output


def test_file_as_workspace_is_rejected(tmp_path):
    file_path = tmp_path / "notes.txt"
    file_path.write_text("x")
    result = runner.invoke(app, ["-w", str(file_path)])
    assert result.exit_code == 1
    assert "not a directory" in result.output


def test_missing_api_key_exits_cleanly(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    result = runner.invoke(app, ["-w", str(tmp_path)])
    assert result.exit_code == 1
    assert "OPENROUTER_API_KEY" in result.output


def test_trace_check_sends_mocked_trace_without_model_call(monkeypatch):
    settings = Settings(
        openrouter_api_key="not-used",
        openrouter_base_url="https://openrouter.invalid/api/v1",
        respan_api_key="respan-test-secret",
        default_model="test/model",
        max_model_calls=5,
        test_timeout_seconds=5,
    )
    requests = []
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    transport = httpx.MockTransport(
        lambda request: (requests.append(request), httpx.Response(202))[1]
    )

    result = runner.invoke(app, ["trace-check"], obj={"trace_transport": transport})

    assert result.exit_code == 0
    assert "Respan accepted the test trace:" in result.output
    assert len(requests) == 1
    assert requests[0].headers["Authorization"] == "Bearer respan-test-secret"
    assert "respan-test-secret" not in requests[0].content.decode()
    assert "chat/completions" not in requests[0].url.path
    assert "trace-check" in runner.invoke(app, ["--help"]).output


def test_trace_check_requires_respan_key(monkeypatch):
    settings = Settings(
        openrouter_api_key="not-used",
        openrouter_base_url="https://openrouter.invalid/api/v1",
        respan_api_key=None,
        default_model="test/model",
        max_model_calls=5,
        test_timeout_seconds=5,
    )
    monkeypatch.setattr(cli, "load_settings", lambda: settings)

    result = runner.invoke(app, ["trace-check"])

    assert result.exit_code == 1
    assert "RESPAN_API_KEY is not set" in result.output
