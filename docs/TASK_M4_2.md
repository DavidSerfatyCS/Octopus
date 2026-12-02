# Task prompt — M4 Task 2: test tool, automatic verification and repair loop

## Task
Connect the test runner to the agent: a `run_tests` tool the model can call, a harness-run full suite after every edit before success is reported, repair within the call limit, and test files protected from edits.

## Context
- Read `AGENTS.md` first. Only work in `harness/`.
- Assignment M4: "Add a tool that runs that command. After an edit, have the harness run the full suite before it reports success. Print the command, how many tests passed or failed, and the name and error message of any failing test. Return the test output and exit status to the model. If a test fails, let the model change the program and have the harness run the same tests again. Keep the tests unchanged during the repair. If no tests ran, the test command could not run, or it timed out, print the reason and leave the edit unverified. Set and display a test timeout."
- Video: "Start with a bug that makes this test fail. Ask your harness to run the tests first and then fix the bug. Point out the command and the failure message sent to the model. Display the patch. Let the harness rerun the same tests and point out how many passed."
- Existing: `testrunner.py` (`run_tests(workspace, timeout_seconds)`, `TestReport`, `format_report`, `print_report`), `tools.py` (`TOOL_DEFINITIONS`, `execute_tool_call`, `ToolState`, `ToolResult`), `agent.py` (`run_agent`, `AgentOutcome`, observer), `repl.py` agent mode, `session.settings.test_timeout_seconds`.

## Goal
In agent mode, a request such as "run the tests and fix the bug" shows: the model calls `run_tests`, sees the failure, applies a diff, the harness reruns the same suite itself, and the final summary says whether the edit is verified.

## Requirements
1. `run_agent` gets an injectable `test_runner: Callable[[], TestReport] | None = None`. With `None`, behaviour is exactly as today (no test tool offered). The REPL passes a runner that calls `run_tests(session.workspace, session.settings.test_timeout_seconds)`.
2. New tool `run_tests` (no arguments, strict schema), offered only when a runner exists. The model cannot choose the command, arguments or timeout.
3. Automatic verification: after executing all tool calls of one reply, if at least one edit was written, the harness runs the full suite once, prints the report, and appends the result to the content of the LAST successful edit's tool message (keeping its `tool_call_id`), clearly labelled as a harness test run. This costs no model call. It also happens when that reply used the last allowed call. Keep today's rule that tools requested on the last allowed call are not executed — but check this: if that makes an edit on the final call impossible, keep it and document it.
4. What the model receives for any test run: the command, exit status, status, counts, failing test names and messages, and the (already truncated) output. Add the exit status to `format_report` too (`Exit status: N` or `none`).
5. Printing: for every test run print the report (command, `Test timeout: N s`, counts, failing names and messages, `UNVERIFIED: reason` when applicable). Print the test output only compactly (do not duplicate pages of traceback on screen: at most the last 20 lines), while the model gets the full truncated output.
6. Verification state: `AgentOutcome` gets `verification`: `not_needed` (no edits), `verified` (the latest suite run happened after the last edit and passed), `failing` (latest run after the last edit failed), `unverified` (no_tests / could_not_run / timeout / no run after the last edit), plus the last `TestReport`. A run before an edit never verifies that edit. The final summary adds one line: `Verification: ...` with counts or reason; when edits exist and are not verified, say clearly that the change is NOT verified, even if the model claims success.
7. Keep the tests unchanged: when a runner exists, `apply_diff` refuses (ERROR result explaining that tests and test configuration are read-only) any path that is a test or test config file: any `tests/` or `test/` directory segment, `test_*.py`, `*_test.py`, `conftest.py`, `pytest.ini`, `tox.ini`, `setup.cfg`, `pyproject.toml`; compare case-insensitively on the normalized relative path. Reading them is allowed. Additionally take a hash snapshot of those files at run start and, before a verification, if any changed/appeared/disappeared, report `unverified` with that reason.
8. Update `AGENT_SYSTEM_PROMPT` briefly (only when tests are available): use `run_tests` to see failures; the harness reruns the suite after edits; never edit tests; fix the program; finish with a short summary only after seeing the results.
9. A test runner that raises must not crash the agent: treat it as `could_not_run`.
10. Tests (FakeChatClient + fake test runner, no Docker, no network): run_tests → fail → apply_diff → automatic rerun passes → final answer → `verified`; repair needing two edits; still failing at call limit → `failing`; edit with `no_tests`, `could_not_run`, `timeout` → `unverified` with reason; no edits → `not_needed`; editing a test file refused and file byte-identical; test file changed on disk mid-run → `unverified`; runner raising; the tool message contains command, exit status, failing test name and message and keeps the matching id; two edits in one reply → one suite run; without a runner existing tests behave unchanged; REPL passes the runner.

## Out of scope
Respan test spans and a `/test` REPL command (next task), changing the sandbox, tests for `demo/`, `demo/`, `samples/`, `docs/`, real OpenRouter/Respan calls.

## Before you write code, answer briefly
1. Which functions change in `agent.py`, `tools.py`, `prompts.py`, `repl.py`?
2. Walk through the message list for: run_tests, then apply_diff, then harness rerun. Which message carries the rerun result?
3. How is `verification` computed so an old passing run can never verify a newer edit?
4. Which ways could the model get a false "verified" (editing tests, config files, new files), and which does your design block or leave open?

## Done when
`.venv\Scripts\python -m pytest harness` is green (304 passed + new, 4 skipped; Docker is running and `octopus-sandbox:1` is built).

## Report
What changed, how to run, how to verify, things noticed but not done, suggested commit message. Do not commit.
