"""Tests for the whole-file vs diff comparison. No test touches the network."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from octopus import client as octopus_client
from octopus.cli import app
from octopus.client import ChatResult
from octopus.compare import run_compare
from octopus.config import Settings
from octopus.fake_client import FakeChatClient

MODEL = "test/model"
FILENAME = "portfolio.py"
ORIGINAL = "price = 1\n# end\n"
WHOLE_REPLY = '{"filename": "portfolio.py", "content": "price = 2\\n# end\\n"}'
DIFF_REPLY = (
    f"--- a/{FILENAME}\n"
    f"+++ b/{FILENAME}\n"
    "@@ -1,2 +1,2 @@\n"
    "-price = 1\n"
    "+price = 2\n"
    " # end\n"
)
BAD_DIFF = (
    f"--- a/{FILENAME}\n"
    f"+++ b/{FILENAME}\n"
    "@@ -1,2 +1,2 @@\n"
    " nope\n"
    "-price = 1\n"
    "+price = 2\n"
)
PASSING_CHECK = (
    "import sys\n"
    "from pathlib import Path\n"
    "text = (Path(sys.argv[1]) / 'portfolio.py').read_text(encoding='utf-8')\n"
    "raise SystemExit(0 if 'price = 2' in text else 1)\n"
)

runner = CliRunner()


@pytest.fixture(autouse=True)
def base_env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-1234567890abcd")
    monkeypatch.setenv("OCTOPUS_MODEL", MODEL)


def make_settings(
    *, max_model_calls: int = 3, test_timeout_seconds: int = 5
) -> Settings:
    return Settings(
        openrouter_api_key="sk-or-test-1234567890abcd",
        openrouter_base_url="https://openrouter.test/api/v1",
        respan_api_key=None,
        default_model=MODEL,
        max_model_calls=max_model_calls,
        test_timeout_seconds=test_timeout_seconds,
    )


def make_result(content: str, **overrides) -> ChatResult:
    return ChatResult(content=content, tool_calls=[], **overrides)


def make_workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / FILENAME).write_text(ORIGINAL, encoding="utf-8")
    return workspace


def write_check(tmp_path: Path, body: str = PASSING_CHECK) -> Path:
    script = tmp_path / "check.py"
    script.write_text(body, encoding="utf-8")
    return script


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def run(
    workspace: Path,
    check: Path,
    client: FakeChatClient,
    *,
    settings: Settings | None = None,
) -> None:
    run_compare(
        settings=settings or make_settings(),
        workspace=workspace,
        file=FILENAME,
        check=check,
        request="change the price to 2",
        model=MODEL,
        max_calls=3,
        client=client,
    )


def test_both_modes_apply_and_pass_the_check(tmp_path, capsys):
    client = FakeChatClient(
        [
            make_result(
                WHOLE_REPLY,
                completion_tokens=10,
                cost_usd=0.001,
                elapsed_seconds=1.0,
            ),
            make_result(
                BAD_DIFF,
                completion_tokens=100,
                cost_usd=0.010,
                elapsed_seconds=0.5,
            ),
            make_result(
                DIFF_REPLY,
                completion_tokens=20,
                cost_usd=0.002,
                elapsed_seconds=1.5,
            ),
        ]
    )

    run(make_workspace(tmp_path), write_check(tmp_path), client)

    output = capsys.readouterr().out
    assert "whole" in output
    assert "diff" in output
    assert output.count("applied") == 2
    assert output.count("pass") == 2
    # Diff sums both its calls, including the correction retry.
    assert "120" in output
    assert "$0.012000" in output
    assert "2.00 s" in output
    # Whole made one call.
    assert "10" in output
    assert "$0.001000" in output
    assert "1.00 s" in output
    assert len(client.calls) == 3


def test_diff_failure_skips_check_and_still_reports_whole(tmp_path, capsys):
    client = FakeChatClient(
        [
            make_result(
                WHOLE_REPLY,
                completion_tokens=10,
                cost_usd=0.001,
                elapsed_seconds=1.0,
            ),
            make_result(BAD_DIFF, completion_tokens=5, cost_usd=0.001),
            make_result(BAD_DIFF, completion_tokens=5, cost_usd=0.001),
        ]
    )

    run(make_workspace(tmp_path), write_check(tmp_path), client)

    output = capsys.readouterr().out
    assert "applied" in output
    assert "failed" in output
    assert "skipped" in output
    assert "diff: failed" in output


def test_missing_measurements_show_unavailable_not_zero(tmp_path, capsys):
    client = FakeChatClient(
        [
            make_result(
                WHOLE_REPLY,
                completion_tokens=None,
                cost_usd=None,
                elapsed_seconds=1.0,
            ),
            make_result(
                DIFF_REPLY,
                completion_tokens=20,
                cost_usd=0.002,
                elapsed_seconds=1.0,
            ),
        ]
    )

    run(make_workspace(tmp_path), write_check(tmp_path), client)

    output = capsys.readouterr().out
    assert "unavailable" in output
    assert "$0.000000" not in output


def test_check_script_inside_workspace_is_rejected(tmp_path):
    workspace = make_workspace(tmp_path)
    inside = workspace / "check.py"
    inside.write_text(PASSING_CHECK, encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "compare",
            "--file",
            FILENAME,
            "--check",
            str(inside),
            "--workspace",
            str(workspace),
            "change the price to 2",
        ],
    )

    assert result.exit_code == 1
    assert "outside the workspace" in result.output


def test_missing_file_is_rejected(tmp_path):
    workspace = make_workspace(tmp_path)

    result = runner.invoke(
        app,
        [
            "compare",
            "--file",
            "missing.py",
            "--check",
            str(write_check(tmp_path)),
            "--workspace",
            str(workspace),
            "change the price to 2",
        ],
    )

    assert result.exit_code == 1
    assert "does not exist" in result.output


def test_original_workspace_is_unchanged(tmp_path):
    workspace = make_workspace(tmp_path)
    (workspace / "notes.txt").write_text("keep me", encoding="utf-8")
    before = snapshot(workspace)
    client = FakeChatClient(
        [make_result(WHOLE_REPLY), make_result(DIFF_REPLY)]
    )

    run(workspace, write_check(tmp_path), client)

    assert snapshot(workspace) == before


def test_failing_check_is_reported(tmp_path, capsys):
    client = FakeChatClient(
        [make_result(WHOLE_REPLY), make_result(DIFF_REPLY)]
    )

    run(
        make_workspace(tmp_path),
        write_check(tmp_path, "raise SystemExit(1)\n"),
        client,
    )

    output = capsys.readouterr().out
    assert output.count("fail") >= 2
    assert "applied" in output


def test_timed_out_check_is_reported(tmp_path, capsys):
    client = FakeChatClient(
        [make_result(WHOLE_REPLY), make_result(DIFF_REPLY)]
    )

    run(
        make_workspace(tmp_path),
        write_check(tmp_path, "import time\ntime.sleep(5)\n"),
        client,
        settings=make_settings(test_timeout_seconds=1),
    )

    output = capsys.readouterr().out
    assert output.count("timeout") >= 2


def test_check_subprocess_does_not_see_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-secret")
    monkeypatch.setenv("SOME_TOKEN", "token-value")
    monkeypatch.setenv("MY_SECRET", "secret-value")
    monkeypatch.setenv("KEEP_ME", "visible")
    env_file = tmp_path / "env.txt"
    script = write_check(
        tmp_path,
        "import os\n"
        "from pathlib import Path\n"
        f"Path({str(env_file)!r}).write_text("
        "chr(10).join(sorted(os.environ)), encoding='utf-8')\n"
        "raise SystemExit(0)\n",
    )
    client = FakeChatClient(
        [make_result(WHOLE_REPLY), make_result(DIFF_REPLY)]
    )

    run(make_workspace(tmp_path), script, client)

    names = env_file.read_text(encoding="utf-8").splitlines()
    assert "KEEP_ME" in names
    assert not [
        name
        for name in names
        if any(part in name.upper() for part in ("KEY", "TOKEN", "SECRET"))
    ]


def test_help_lists_start_and_compare():
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "start" in result.output
    assert "compare" in result.output


def test_no_arguments_still_starts_a_session():
    result = runner.invoke(app, [])

    assert result.exit_code == 0
    assert "Octopus" in result.output


def test_default_client_uses_the_octopus_client_module(
    tmp_path, monkeypatch, capsys
):
    replies = [make_result(WHOLE_REPLY), make_result(DIFF_REPLY)]

    def fake_chat(settings, model, messages, **_options):
        return replies.pop(0)

    monkeypatch.setattr(octopus_client, "chat", fake_chat)

    run_compare(
        settings=make_settings(),
        workspace=make_workspace(tmp_path),
        file=FILENAME,
        check=write_check(tmp_path),
        request="change the price to 2",
        model=MODEL,
        max_calls=3,
    )

    output = capsys.readouterr().out
    assert output.count("applied") == 2
    assert replies == []
