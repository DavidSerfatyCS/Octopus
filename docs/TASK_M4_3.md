# Task prompt — M4 Task 3: test runs in the trace, `/test` command, clean event line

## Task
Make test runs visible: in the Respan trace, on demand in the REPL, and with a correct console event line.

## Context
- Read `AGENTS.md` first. Only work in `harness/`.
- M4 Tasks 1-2 are in: `testrunner.py`, `run_tests` tool, automatic verification in `agent.py`, observer protocol in `agent.py`, `RespanObserver` in `tracing.py`, agent mode in `repl.py`.
- Observed in an end-to-end run: a valid `run_tests` call prints `model → run_tests(invalid arguments)` because `_describe_tool_call` expects a `path`. This line will be in the video.
- A `run_tests` tool call already becomes a tool span. The harness's AUTOMATIC rerun after an edit has no span of its own (it is only appended to the apply_diff result, which was already truncated for the trace).

## Goal
Video flow: `/test` shows the failing test without any model call; an agent run shows `model → run_tests()`; the Respan trace shows the harness test run, with command, status and failing test, under the model call whose edit triggered it.

## Requirements
1. Event line: `run_tests` with valid empty arguments prints `run_tests()`; invalid arguments still say `invalid arguments`; `read_file`/`apply_diff` lines unchanged. Print one clear line before an automatic run, e.g. `harness → running the full test suite after the edit`.
2. Observer: add `on_test_run(report, model_call_index, duration_seconds)`, called once per AUTOMATIC suite run (not for the model's `run_tests`, which is already a tool call). Exceptions swallowed like the others.
3. `RespanObserver.on_test_run`: a `tool` span named `harness test run`, child of that model call's span; input = the command and timeout; output = status, counts, exit status, failing names and messages, then the end of the test output, redacted and truncated to 2000 characters keeping the failures. Root span output also includes the final `Verification: ...` line.
4. REPL command `/test`: runs the suite on the session workspace with the configured timeout and prints the report; no model call, no history change; works in every mode; listed in `/help`. Errors must not end the session.
5. Tests (fakes only, `httpx.MockTransport`, no Docker, no network): event lines; `on_test_run` called once per automatic run and not for `run_tests`; span parent, content, redaction and truncation; root output contains the verification line; observer raising does not break the run; `/test` calls the runner once and the model never; `/help`.

## Out of scope
Changing the sandbox or verification rules, tests for `demo/`, `demo/`, `samples/`, `docs/`, real OpenRouter/Respan calls.

## Before you write code, answer briefly
1. Which functions change in `agent.py`, `tracing.py`, `repl.py`?
2. How do you keep existing observers (and tests) working when the protocol grows?
3. What could leak into the trace through test output, and how is it limited?
4. How is `/test` kept free of model calls and session side effects?

## Done when
`.venv\Scripts\python -m pytest harness` is green (330 passed + new, 4 skipped).

## Report
What changed, how to run, how to verify, things noticed but not done, suggested commit message. Do not commit.
