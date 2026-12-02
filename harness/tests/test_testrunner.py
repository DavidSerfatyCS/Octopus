"""Tests for the disposable Docker-based pytest runner."""

from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

import octopus.cli as cli
from octopus.cli import app
from octopus.config import DEFAULT_TEST_TIMEOUT_SECONDS
from octopus.testrunner import (
    SANDBOX_IMAGE,
    TEST_COMMAND,
    TestFailure,
    TestReport,
    build_sandbox,
    format_report,
    run_tests,
)

cli_runner = CliRunner()


def junit(*cases: str) -> str:
    return "<testsuite>" + "".join(cases) + "</testsuite>"


def passing_case(name="works"):
    return f'<testcase classname="test_example" name="{name}" />'


def fake_runner_for(workspace_xml: str | None = None, code=0, stdout=""):
    seen = []

    def fake(args, **kwargs):
        seen.append((args, kwargs))
        if args[:2] != ["docker", "run"]:
            return subprocess.CompletedProcess(args, 0, "", "")
        if workspace_xml is not None:
            mount_indexes = [index for index, value in enumerate(args) if value == "--mount"]
            mount = args[mount_indexes[1] + 1]
            output_path = Path(mount.split("source=", 1)[1].split(",target=", 1)[0])
            (output_path / "report.xml").write_text(workspace_xml, encoding="utf-8")
        return subprocess.CompletedProcess(args, code, stdout, "")

    return fake, seen


def test_passing_report_counts_and_verified(tmp_path):
    fake, _ = fake_runner_for(junit(passing_case(), passing_case("also_works")))

    report = run_tests(tmp_path, 7, runner=fake)

    assert report.status == "passed"
    assert report.verified is True
    assert report.passed == 2
    assert report.command == " ".join(TEST_COMMAND)
    assert report.timeout_seconds == 7


def test_failed_report_has_names_and_error_messages(tmp_path):
    xml = junit(
        passing_case(),
        '<testcase classname="test_example" name="broken"><failure message="expected 2">assert 1 == 2</failure></testcase>',
        '<testcase classname="test_example" name="errored"><error message="SyntaxError">bad syntax</error></testcase>',
    )
    fake, _ = fake_runner_for(xml, code=1)

    report = run_tests(tmp_path, 4, runner=fake)

    assert report.status == "failed"
    assert report.verified is False
    assert (report.passed, report.failed, report.errors) == (1, 1, 1)
    assert report.failures[0].name == "test_example::broken"
    assert report.failures[0].message == "expected 2"
    assert report.failures[1].name == "test_example::errored"
    rendered = format_report(report)
    assert "FAIL: test_example::broken" in rendered
    assert "expected 2" in rendered


@pytest.mark.parametrize(
    ("code", "xml", "expected"),
    [
        (5, None, "no_tests"),
        (0, junit('<testcase classname="test_example" name="skip"><skipped message="skip" /></testcase>'), "no_tests"),
        (2, "<testsuite errors='1' tests='0' />", "could_not_run"),
        (125, None, "could_not_run"),
    ],
)
def test_other_statuses(tmp_path, code, xml, expected):
    fake, _ = fake_runner_for(xml, code=code, stdout="pytest output")

    report = run_tests(tmp_path, 3, runner=fake)

    assert report.status == expected
    if expected != "failed":
        assert "UNVERIFIED:" in format_report(report)
    assert "pytest output" in report.output


def test_xml_missing_malformed_doctype_and_wrong_root_are_could_not_run(tmp_path):
    for content in (None, "<bad", "<!DOCTYPE x><testsuite />", "<not-junit />"):
        fake, _ = fake_runner_for(content, code=0)
        report = run_tests(tmp_path, 2, runner=fake)
        assert report.status == "could_not_run"
        assert report.reason


def test_xml_over_size_limit_is_could_not_run(tmp_path):
    xml = "<testsuite>" + (" " * 2_000_001) + "</testsuite>"
    fake, _ = fake_runner_for(xml)

    report = run_tests(tmp_path, 2, runner=fake)

    assert report.status == "could_not_run"
    assert "size limit" in report.reason


def test_disposable_copy_excludes_secrets_and_caches_and_passes_no_host_environment(
    tmp_path, monkeypatch
):
    (tmp_path / "source.py").write_text("x = 1", encoding="utf-8")
    for name in (".env", ".env.local", "credentials.env", ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "secret.txt").write_text("never copy", encoding="utf-8")
    secret = "host-secret-value-987"
    monkeypatch.setenv("M4_TEST_HOST_SECRET", secret)
    seen = []

    def fake(args, **kwargs):
        seen.append((args, kwargs))
        run_args = args
        workspace_mount = run_args[run_args.index("--mount") + 1]
        copied = Path(workspace_mount.split("source=", 1)[1].split(",target=", 1)[0])
        assert (copied / "source.py").is_file()
        for excluded in (".env", ".env.local", "credentials.env", ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"):
            assert not (copied / excluded).exists()
        assert secret not in " ".join(map(str, args))
        assert "M4_TEST_HOST_SECRET" not in " ".join(map(str, args))
        assert "--network" in args and args[args.index("--network") + 1] == "none"
        assert "--read-only" in args
        assert "--cap-drop" in args and "ALL" in args
        assert "--" not in kwargs
        mount_indexes = [index for index, value in enumerate(run_args) if value == "--mount"]
        out_mount = run_args[mount_indexes[1] + 1]
        output_dir = Path(out_mount.split("source=", 1)[1].split(",target=", 1)[0])
        (output_dir / "report.xml").write_text(junit(passing_case()), encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, "ok", "")

    report = run_tests(tmp_path, 2, runner=fake)

    assert report.status == "passed"
    docker_args, docker_kwargs = seen[0]
    assert secret not in repr((docker_args, docker_kwargs))
    assert "--env" in docker_args
    assert docker_args[docker_args.index("--env") + 1] == "PYTHONDONTWRITEBYTECODE=1"


def test_timeout_kills_and_removes_container(tmp_path):
    calls = []

    def fake(args, **kwargs):
        calls.append(args)
        if args[:2] == ["docker", "run"]:
            raise subprocess.TimeoutExpired(args, timeout=1, output="still running")
        return subprocess.CompletedProcess(args, 0, "", "")

    report = run_tests(tmp_path, 1, runner=fake)

    assert report.status == "timeout"
    assert "still running" in report.output
    assert calls[1][1] == "kill"
    assert calls[2][1:3] == ["rm", "-f"]
    assert calls[0][calls[0].index("--name") + 1] == calls[1][2] == calls[2][3]


def test_missing_docker_and_missing_image_have_actionable_reasons(tmp_path):
    def missing(*_args, **_kwargs):
        raise FileNotFoundError("docker")

    absent = run_tests(tmp_path, 1, runner=missing)
    assert absent.status == "could_not_run"
    assert "Docker executable" in absent.reason

    fake, _ = fake_runner_for(None, code=125, stdout="No such image")
    image = run_tests(tmp_path, 1, runner=fake)
    assert image.status == "could_not_run"
    assert "octopus sandbox-build" in image.reason


def test_output_is_tail_truncated(tmp_path):
    fake, _ = fake_runner_for(None, code=2, stdout="a" * 9000 + "END")

    report = run_tests(tmp_path, 2, runner=fake)

    assert len(report.output) <= 8000
    assert report.output.endswith("END")
    assert "truncated" in report.output


def test_format_report_keeps_test_output_literal(tmp_path):
    report = TestReport(
        "failed", "python -m pytest", 10, failed=1,
        failures=[], exit_code=1, output="[bold red]unsafe[/bold red]",
    )
    assert "[bold red]unsafe[/bold red]" in format_report(report)


def test_long_output_keeps_failure_details_and_limits_only_output_tail(capsys):
    from octopus.testrunner import print_report

    report = TestReport(
        "failed", "pytest", 5, failed=1,
        failures=[TestFailure("test_example::test_broken", "expected 2, got 1")],
        exit_code=1, output="\n".join(f"line {index}" for index in range(60)),
    )
    rendered = format_report(report)
    assert "Exit status: 1" in rendered
    assert "FAIL: test_example::test_broken" in rendered
    assert "expected 2, got 1" in rendered
    print_report(report)
    screen = capsys.readouterr().out.splitlines()
    assert "FAIL: test_example::test_broken" in screen
    assert "  expected 2, got 1" in screen
    output_start = screen.index("Test output:")
    printed_output = screen[output_start + 1 :]
    assert printed_output == ["[... earlier output lines omitted ...]"] + [
        f"line {index}" for index in range(40, 60)
    ]


def test_long_could_not_run_output_keeps_unverified_reason(capsys):
    from octopus.testrunner import print_report

    report = TestReport(
        "could_not_run", "pytest", 5, reason="sandbox unavailable", exit_code=None,
        output="\n".join(f"diagnostic {index}" for index in range(60)),
    )
    print_report(report)
    screen = capsys.readouterr().out.splitlines()
    assert "UNVERIFIED: sandbox unavailable" in screen
    assert "Exit status: none" in screen
    output_start = screen.index("Test output:")
    assert screen[output_start + 1 :] == [
        "[... earlier output lines omitted ...]"
    ] + [f"diagnostic {index}" for index in range(40, 60)]


def test_report_marks_unavailable_exit_status():
    assert "Exit status: none" in format_report(
        TestReport("could_not_run", "pytest", 5)
    )


def test_cli_commands_and_test_does_not_require_openrouter_key(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    reports = []

    def fake_run(workspace, timeout):
        reports.append((workspace, timeout))
        return TestReport("passed", "pytest", timeout, passed=1)

    monkeypatch.setattr(cli, "run_tests", fake_run)
    result = cli_runner.invoke(app, ["test", "--workspace", str(tmp_path)])

    assert result.exit_code == 0
    assert reports == [(tmp_path.resolve(), DEFAULT_TEST_TIMEOUT_SECONDS)]
    help_result = cli_runner.invoke(app, ["--help"])
    assert "test" in help_result.output
    assert "sandbox-build" in help_result.output


def test_cli_timeout_and_unverified_exit_codes(tmp_path, monkeypatch):
    reports = []
    monkeypatch.setattr(
        cli,
        "run_tests",
        lambda workspace, timeout: reports.append(timeout)
        or TestReport("timeout", "pytest", timeout, reason="timed out"),
    )

    result = cli_runner.invoke(app, ["test", "-w", str(tmp_path), "--timeout", "2"])
    invalid = cli_runner.invoke(app, ["test", "-w", str(tmp_path), "--timeout", "0"])

    assert result.exit_code == 1
    assert "UNVERIFIED: timed out" in result.output
    assert reports == [2]
    assert invalid.exit_code == 1
    assert "positive integer" in invalid.output


def test_sandbox_build_cli_uses_build_helper(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "build_sandbox", lambda: (calls.append(True), True, "Built image")[1:])

    result = cli_runner.invoke(app, ["sandbox-build"])

    assert result.exit_code == 0
    assert "Built image" in result.output
    assert calls == [True]


def test_build_sandbox_uses_fixed_tag_and_reports_failure():
    calls = []

    def fake(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0, "", "")

    success, message = build_sandbox(runner=fake)

    assert success is True
    assert SANDBOX_IMAGE in calls[0][0]
    assert "sandbox image" in message


def _require_sandbox_image():
    """Skip integration checks without starting Docker or building the image."""
    if shutil.which("docker") is None:
        pytest.skip("Docker CLI is unavailable; integration test not run.")
    try:
        daemon = subprocess.run(
            ["docker", "info"], capture_output=True, text=True, timeout=3, check=False
        )
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Docker daemon is unavailable; integration test not run.")
    if daemon.returncode != 0:
        pytest.skip("Docker daemon is unavailable; integration test not run.")
    image = subprocess.run(
        ["docker", "image", "inspect", SANDBOX_IMAGE],
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    if image.returncode != 0:
        pytest.skip("Sandbox image is unavailable; run `octopus sandbox-build` to enable this integration test.")


def _project(path: Path, code: str) -> Path:
    path.mkdir()
    (path / "test_project.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return path


def test_docker_integration_pass_and_fail(tmp_path):
    _require_sandbox_image()
    passed_project = _project(tmp_path / "passing", "def test_ok():\n    assert 2 + 2 == 4\n")
    failed_project = _project(tmp_path / "failing", "def test_bad():\n    assert 2 + 2 == 5\n")

    passed = run_tests(passed_project, 10)
    failed = run_tests(failed_project, 10)

    assert passed.status == "passed"
    assert failed.status == "failed"
    assert failed.failures and "test_project::test_bad" in failed.failures[0].name


def test_docker_integration_has_no_network_or_host_secrets(tmp_path, monkeypatch):
    _require_sandbox_image()
    monkeypatch.setenv("M4_INTEGRATION_HOST_SECRET", "visible-only-on-host")
    project = _project(
        tmp_path / "isolations",
        '''
        import os
        import socket

        def test_host_secret_is_missing():
            assert "M4_INTEGRATION_HOST_SECRET" not in os.environ

        def test_network_is_disabled():
            try:
                socket.create_connection(("1.1.1.1", 80), timeout=2)
            except OSError:
                return
            raise AssertionError("network unexpectedly available")
        ''',
    )

    report = run_tests(project, 8)

    assert report.status == "passed", report.output


def test_docker_integration_times_out(tmp_path):
    _require_sandbox_image()
    project = _project(tmp_path / "hanging", "def test_never_finishes():\n    while True:\n        pass\n")

    report = run_tests(project, 2)

    assert report.status == "timeout"

