# Task prompt — M4 Task 1: isolated test runner (Docker sandbox)

## Task
Create the harness's test runner: it runs the demo project's unit tests in a disposable Docker container with no network and no secrets, with a visible timeout, and returns a structured report. Add two commands that use no model: `octopus sandbox-build` and `octopus test`. No agent integration yet.

## Context
- Read `AGENTS.md` first. Only work in `harness/`.
- Assignment M4: "Choose the test framework and the command that runs the tests. Add a tool that runs that command. After an edit, have the harness run the full suite before it reports success. Print the command, how many tests passed or failed, and the name and error message of any failing test. Return the test output and exit status to the model... If no tests ran, the test command could not run, or it timed out, print the reason and leave the edit unverified. Set and display a test timeout. Run generated code and tests in a disposable environment with no network access or secrets. You choose how to isolate the test process. The harness itself still needs network access to call the model."
- Decisions: framework = pytest; isolation = Docker (client 29.x on Windows 11, Docker Desktop). The daemon may NOT be running while you work.
- `config.Settings.test_timeout_seconds` exists (default 30, env `OCTOPUS_TEST_TIMEOUT_SECONDS`). `cli.py` has `start`, `compare`, `trace-check` and a group fallback that treats unknown first tokens as `start` options: keep that working.

## Goal
`octopus test -w demo` runs the demo tests inside a fresh container and prints command, timeout, counts and each failing test's name and error message.

## Requirements
1. `harness/octopus/sandbox/Dockerfile`: small `python:3.12-slim` image with pytest pinned to a major version, a non-root user, workdir `/work`. Image name `octopus-sandbox:1`. `octopus sandbox-build` runs `docker build` for it (this is the only step that needs network).
2. `harness/octopus/testrunner.py`:
   - `TestStatus`: `passed | failed | no_tests | could_not_run | timeout`.
   - `TestFailure(name, message)`; `TestReport(status, command, timeout_seconds, passed, failed, errors, skipped, failures, exit_code, output, reason, duration_seconds)` plus a `verified` property that is True only for `passed`. Name classes/modules so pytest does not try to collect them in the harness tests.
   - `run_tests(workspace, timeout_seconds, *, runner=...) -> TestReport` never raises for ordinary failures. The `runner` injection point lets tests fake the docker subprocess.
   - Disposable copy: copy the workspace into a `TemporaryDirectory`, excluding `.git`, `.env*`, `*.env`, `__pycache__`, `.venv`, `venv`, `node_modules`, `.pytest_cache`; never follow symlinks out of the workspace. The real workspace is never mounted.
   - Container: `docker run --rm --pull never --name <unique> --network none --cap-drop ALL --security-opt no-new-privileges --memory 512m --cpus 1 --pids-limit 128 --read-only --tmpfs /tmp`, mount only the copy at `/work` and an output directory at `/out`. Pass NO host environment variables into the container (only fixed ones such as `PYTHONDONTWRITEBYTECODE=1`).
   - Command inside the container: `python -m pytest -q -p no:cacheprovider --junitxml=/out/report.xml`. `TestReport.command` shows it.
   - Timeout: enforce `timeout_seconds` on the run; on expiry kill and remove the container by name, status `timeout`.
   - Results: counts and failing test names/messages come from the JUnit XML. Treat the XML as untrusted (size limit, reject DOCTYPE, parse errors → `could_not_run`). `passed` requires exit code 0 AND at least one passed test AND no failures/errors. pytest exit 5, or zero tests executed (all skipped) → `no_tests`. Collection/usage/internal errors → `could_not_run` with the reason and the output kept. Docker missing, daemon not running, image missing, docker exit 125/126/127 → `could_not_run` with a one-line actionable reason ("start Docker Desktop", "run `octopus sandbox-build`").
   - `output`: combined stdout/stderr, decoded UTF-8 with replacement, truncated to 8000 characters keeping the END.
   - `format_report(report)`/`print_report(report)`: prints the command, `Test timeout: N s`, `Passed: a | Failed: b | Errors: c | Skipped: d`, each failing test name with the first lines of its error message, and for non-passed non-failed states `UNVERIFIED: <reason>`. Test output is untrusted: print without Rich markup.
3. CLI: `octopus test [--workspace PATH] [--timeout INT]` (default from settings; must work without an OpenRouter key if `load_settings` allows it — if it requires the key, read only the timeout setting without requiring it) exit 0 only for `passed`, else 1. `octopus sandbox-build` exit 0/1 with one clear line.
4. Tests `harness/tests/test_testrunner.py` with a fake runner and sample JUnit XML: every status; counts and failure names/messages; excluded files never copied (`.env`, `.git`); the docker argv contains `--network none` and no host env values (set a fake secret in `os.environ` and assert it appears nowhere); timeout kills the container; hostile XML; truncation; CLI commands via `CliRunner`. Plus a few real integration tests that SKIP cleanly when the Docker daemon or image is unavailable: a passing and a failing mini project, network access fails inside the container, a host secret is invisible, an infinite loop times out.

## Out of scope
Agent loop/tool integration, repair loop, protecting test files, tracing, writing tests for `demo/`, touching `demo/`, `samples/`, `acceptance/`, `docs/`, real model calls, starting Docker Desktop.

## Before you write code, answer briefly
1. Which files and functions will you add, and how is `pyproject.toml` affected?
2. How do Windows paths get mounted safely, and how can the non-root container user write `/out`?
3. How do you tell apart "tests failed", "no tests", "could not run" and "timeout", including a syntax error in the program under test?
4. What can hostile generated code still do (for example forge the report), and what limits it?

## Done when
`.venv\Scripts\python -m pytest harness` is green (284 passed + new; skipped count grows only by the Docker integration tests if the daemon is down), and `octopus --help` lists `test` and `sandbox-build`.

## Report
What changed, how to run, how to verify, which tests were skipped and why, things noticed but not done, suggested commit message. Do not commit.
