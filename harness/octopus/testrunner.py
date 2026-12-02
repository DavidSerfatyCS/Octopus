"""Run a project test suite in a disposable, network-isolated Docker container."""

from __future__ import annotations

import fnmatch
import os
import shutil
import stat
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

from rich.text import Text

from octopus.ui import console

TestStatus = Literal["passed", "failed", "no_tests", "could_not_run", "timeout"]
SANDBOX_IMAGE = "octopus-sandbox:1"
OUTPUT_LIMIT = 8_000
XML_LIMIT = 2_000_000
TEST_COMMAND = (
    "python",
    "-m",
    "pytest",
    "-q",
    "-p",
    "no:cacheprovider",
    "--junitxml=/out/report.xml",
)
_EXCLUDED_NAMES = (".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache")


@dataclass(frozen=True, slots=True)
class TestFailure:
    """One failing or errored pytest test case."""

    __test__ = False

    name: str
    message: str


@dataclass(frozen=True, slots=True)
class TestReport:
    """Structured result from one isolated test run."""

    __test__ = False

    status: TestStatus
    command: str
    timeout_seconds: int
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    failures: list[TestFailure] = field(default_factory=list)
    exit_code: int | None = None
    output: str = ""
    reason: str | None = None
    duration_seconds: float = 0.0

    @property
    def verified(self) -> bool:
        """True only when at least one test passed and the run succeeded."""
        return self.status == "passed"


Runner = Callable[..., subprocess.CompletedProcess[str]]


def _display_command() -> str:
    return " ".join(TEST_COMMAND)


def _decode_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _tail(value: str, limit: int = OUTPUT_LIMIT) -> str:
    if len(value) <= limit:
        return value
    marker = "[... earlier output truncated ...]\n"
    return marker + value[-(limit - len(marker)) :]


def _excluded(name: str) -> bool:
    return (
        name in _EXCLUDED_NAMES
        or name.startswith(".env")
        or fnmatch.fnmatch(name, "*.env")
    )


def _copy_workspace(source: Path, destination: Path) -> None:
    """Copy regular files and directories only, never traversing symlinks."""
    source = source.resolve(strict=True)
    if not source.is_dir():
        raise ValueError(f"Workspace is not a directory: {source}")
    destination.mkdir(parents=True)
    for current, directories, files in os.walk(source, topdown=True, followlinks=False):
        current_path = Path(current)
        relative = current_path.relative_to(source)
        target_dir = destination / relative
        target_dir.mkdir(parents=True, exist_ok=True)
        target_dir.chmod(0o777)
        directories[:] = [
            name
            for name in directories
            if not _excluded(name) and not (current_path / name).is_symlink()
        ]
        for name in files:
            source_file = current_path / name
            if _excluded(name) or source_file.is_symlink() or not source_file.is_file():
                continue
            copied_file = target_dir / name
            shutil.copy2(source_file, copied_file)
            copied_file.chmod(stat.S_IMODE(copied_file.stat().st_mode) | 0o666)


def _docker_path(path: Path) -> str:
    """Format a temporary Windows path for Docker's bind-mount syntax."""
    return str(path.resolve()).replace("\\", "/")


def _mount_argument(source: Path, target: str) -> str:
    return f"type=bind,source={_docker_path(source)},target={target}"


def _process_output(result: subprocess.CompletedProcess[str]) -> str:
    return _tail(_decode_output(result.stdout) + _decode_output(result.stderr))


def _error_reason(exit_code: int, output: str) -> str:
    lowered = output.lower()
    if "no such image" in lowered or "pull access denied" in lowered:
        return "Sandbox image is missing; run `octopus sandbox-build`."
    if (
        "cannot connect" in lowered
        or "is the docker daemon running" in lowered
        or "docker_engine" in lowered
        or "dockerdesktoplinuxengine" in lowered
        or "//./pipe/" in lowered
    ):
        return "Docker daemon is unavailable; start Docker Desktop."
    if exit_code in {126, 127}:
        return "Docker could not start the sandbox command; check the Docker installation."
    return f"Docker could not run the sandbox (exit code {exit_code})."


def _parse_junit(path: Path) -> tuple[int, int, int, int, list[TestFailure]]:
    if not path.is_file():
        raise ValueError("pytest did not produce a JUnit report.")
    contents = path.read_bytes()
    if len(contents) > XML_LIMIT:
        raise ValueError(f"JUnit report exceeded the {XML_LIMIT}-byte size limit.")
    if b"<!DOCTYPE" in contents.upper():
        raise ValueError("JUnit report contained a forbidden DOCTYPE declaration.")
    root = ET.fromstring(contents)
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError("JUnit report had an unexpected root element.")
    passed = failed = errors = skipped = 0
    failures: list[TestFailure] = []
    cases = list(root.iter("testcase"))
    for case in cases:
        name = case.get("name", "<unnamed test>")
        classname = case.get("classname")
        if classname:
            name = f"{classname}::{name}"
        failure_node = case.find("failure")
        error_node = case.find("error")
        skipped_node = case.find("skipped")
        if failure_node is not None:
            failed += 1
            failures.append(
                TestFailure(
                    name,
                    failure_node.get("message") or (failure_node.text or "Test failed."),
                )
            )
        elif error_node is not None:
            errors += 1
            failures.append(
                TestFailure(
                    name,
                    error_node.get("message") or (error_node.text or "Test errored."),
                )
            )
        elif skipped_node is not None:
            skipped += 1
        else:
            passed += 1
    return passed, failed, errors, skipped, failures


def run_tests(
    workspace: Path,
    timeout_seconds: int,
    *,
    runner: Runner | None = None,
) -> TestReport:
    """Copy a workspace and run pytest in a bounded Docker sandbox."""
    command = _display_command()
    started = time.perf_counter()
    execute = runner or subprocess.run
    container_name = f"octopus-test-{uuid.uuid4().hex[:16]}"
    try:
        if timeout_seconds <= 0:
            raise ValueError("Test timeout must be a positive number of seconds.")
        with tempfile.TemporaryDirectory(prefix="octopus-test-") as temporary:
            root = Path(temporary)
            copied_workspace = root / "workspace"
            output_dir = root / "out"
            _copy_workspace(Path(workspace), copied_workspace)
            output_dir.mkdir()
            try:
                output_dir.chmod(0o777)
            except OSError:
                pass
            argv = [
                "docker", "run", "--rm", "--pull", "never",
                "--name", container_name,
                "--network", "none",
                "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges",
                "--memory", "512m",
                "--cpus", "1",
                "--pids-limit", "128",
                "--read-only",
                "--tmpfs", "/tmp",
                "--env", "PYTHONDONTWRITEBYTECODE=1",
                "--mount", _mount_argument(copied_workspace, "/work"),
                "--mount", _mount_argument(output_dir, "/out"),
                SANDBOX_IMAGE,
                *TEST_COMMAND,
            ]
            try:
                result = execute(
                    argv,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                timeout_output = _tail(
                    _decode_output(exc.output) + _decode_output(exc.stderr)
                )
                for cleanup_argv in (
                    ["docker", "kill", container_name],
                    ["docker", "rm", "-f", container_name],
                ):
                    try:
                        execute(cleanup_argv, capture_output=True, timeout=5, check=False)
                    except (OSError, subprocess.SubprocessError):
                        pass
                return TestReport(
                    "timeout", command, timeout_seconds, exit_code=None,
                    output=timeout_output, reason=f"Tests exceeded the {timeout_seconds} s timeout.",
                    duration_seconds=time.perf_counter() - started,
                )
            except FileNotFoundError:
                return TestReport(
                    "could_not_run", command, timeout_seconds,
                    reason="Docker executable was not found; install Docker Desktop and ensure `docker` is on PATH.",
                    duration_seconds=time.perf_counter() - started,
                )
            except OSError as exc:
                return TestReport(
                    "could_not_run", command, timeout_seconds,
                    reason=f"Could not start Docker: {exc}",
                    duration_seconds=time.perf_counter() - started,
                )

            output = _process_output(result)
            if result.returncode in {125, 126, 127}:
                return TestReport(
                    "could_not_run", command, timeout_seconds,
                    exit_code=result.returncode, output=output,
                    reason=_error_reason(result.returncode, output),
                    duration_seconds=time.perf_counter() - started,
                )
            if result.returncode == 5:
                return TestReport(
                    "no_tests", command, timeout_seconds,
                    exit_code=result.returncode, output=output,
                    reason="pytest collected no tests.",
                    duration_seconds=time.perf_counter() - started,
                )
            try:
                passed, failed, errors, skipped, failures = _parse_junit(
                    output_dir / "report.xml"
                )
            except (OSError, ET.ParseError, ValueError) as exc:
                return TestReport(
                    "could_not_run", command, timeout_seconds,
                    exit_code=result.returncode, output=output,
                    reason=f"Could not read pytest results: {exc}",
                    duration_seconds=time.perf_counter() - started,
                )

            common = dict(
                command=command,
                timeout_seconds=timeout_seconds,
                passed=passed,
                failed=failed,
                errors=errors,
                skipped=skipped,
                failures=failures,
                exit_code=result.returncode,
                output=output,
                duration_seconds=time.perf_counter() - started,
            )
            total = passed + failed + errors + skipped
            if result.returncode == 2:
                return TestReport(
                    "could_not_run", reason="pytest could not collect or run the test suite.", **common
                )
            if total == skipped or total == 0:
                return TestReport(
                    "no_tests", reason="No tests executed (the collected tests may all be skipped).", **common
                )
            if failed or errors:
                return TestReport("failed", **common)
            if result.returncode == 0 and passed > 0:
                return TestReport("passed", **common)
            return TestReport(
                "could_not_run", reason=f"pytest exited with status {result.returncode}.", **common
            )
    except (OSError, ValueError, shutil.Error) as exc:
        return TestReport(
            "could_not_run", command, timeout_seconds,
            reason=f"Could not prepare the test workspace: {exc}",
            duration_seconds=time.perf_counter() - started,
        )


def format_report(
    report: TestReport, *, max_output_lines: int | None = None
) -> str:
    """Render a stable summary, optionally limiting only the test output tail."""
    lines = [
        f"Command: {report.command}",
        f"Test timeout: {report.timeout_seconds} s",
        f"Passed: {report.passed} | Failed: {report.failed} | Errors: {report.errors} | Skipped: {report.skipped}",
        f"Status: {report.status}",
    ]
    for failure in report.failures:
        message_lines = failure.message.splitlines() or ["Test failed."]
        lines.append(f"FAIL: {failure.name}")
        lines.extend(f"  {line}" for line in message_lines[:6])
    if report.status not in {"passed", "failed"}:
        lines.append(f"UNVERIFIED: {report.reason or report.status}")
    if report.exit_code is None:
        lines.append("Exit status: none")
    else:
        lines.append(f"Exit status: {report.exit_code}")
    if report.output:
        lines.append("Test output:")
        output_lines = report.output.splitlines()
        if max_output_lines is not None and len(output_lines) > max_output_lines:
            output_lines = ["[... earlier output lines omitted ...]"] + output_lines[
                -max_output_lines:
            ]
        lines.extend(output_lines)
    return "\n".join(lines)


def print_report(report: TestReport) -> None:
    """Print a test report as untrusted literal text."""
    console.print(Text(format_report(report, max_output_lines=20)), soft_wrap=True)


def build_sandbox(*, runner: Runner | None = None) -> tuple[bool, str]:
    """Build the versioned sandbox image without raising on Docker failures."""
    execute = runner or subprocess.run
    dockerfile = Path(__file__).parent / "sandbox" / "Dockerfile"
    command = [
        "docker", "build", "--tag", SANDBOX_IMAGE,
        "--file", str(dockerfile), str(dockerfile.parent),
    ]
    try:
        result = execute(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError:
        return False, "Docker executable was not found; install Docker Desktop and ensure `docker` is on PATH."
    except OSError as exc:
        return False, f"Could not start Docker: {exc}"
    output = _process_output(result)
    if result.returncode == 0:
        return True, f"Built sandbox image {SANDBOX_IMAGE}."
    return False, _error_reason(result.returncode, output)
