"""Tests for CLI option parsing and error handling."""

from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from octopus import __version__, ui
from octopus.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def base_env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-1234567890abcd")
    monkeypatch.setenv("OCTOPUS_MODEL", "deepseek/deepseek-v4-flash")


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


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
