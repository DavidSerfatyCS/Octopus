# Task prompt — M2 Task 4b: `octopus compare`

## Task
Add a `compare` command to the Octopus CLI that applies the SAME change request twice, once with the whole-file handler and once with the diff handler, each on its own identical temporary copy of a workspace. It then runs a check script on each copy and prints one comparison table.

## Context
- Read `AGENTS.md` first. Only work in `harness/`.
- `harness/octopus/requests.py` has `call_model`, `user_message`, `print_measurements`, `ModelClient`, `EditOutcome` (status `applied|failed|declined|stale|limit`, `reason`, `results: list[ChatResult]`).
- `handle_single_file_request(session, text, client)` (whole) and `handle_diff_request(session, text, client, confirm)` (diff) both return `EditOutcome`. Both edit `session.current_file` inside `session.workspace` and both count calls in `session.model_calls` (retries included).
- `harness/octopus/cli.py` has a Typer app with one command, `start`, and `main()` runs `app(standalone_mode=False)`. Adding a second command changes how Typer dispatches: keep `octopus` (no args) and all current `start` options working exactly as today, and keep `octopus --version` working.
- `ChatResult` has `completion_tokens`, `prompt_tokens`, `cost_usd`, `elapsed_seconds`; any of the first three can be `None`.
- `config.Settings.test_timeout_seconds` already exists.
- `FakeChatClient` (`fake_client.py`) scripts replies for tests. Tests must never call OpenRouter.

## Goal
`octopus compare --file portfolio.py --check <script.py> "<request>" [--workspace PATH] [--model ID] [--max-calls N]` shows, side by side, whether whole-file and diff edits each (a) succeeded and (b) pass the same independent check, and what each cost.

## Requirements
1. New module `harness/octopus/compare.py`. Keep `cli.py` thin: it only parses options and calls into `compare.py`.
2. Inputs: `--file` (relative file inside the workspace, must exist), `--check` (path to a Python script; it must live OUTSIDE the workspace, otherwise error: the model must not be able to see or edit it), request text as an argument, plus `--workspace`, `--model`, `--max-calls` with the same defaults and validation as `start` (reuse the existing helpers, do not duplicate them).
3. Make two temp copies of the workspace (`tempfile.TemporaryDirectory`, copy with `shutil.copytree`; skip `.git`, `__pycache__`, `.venv`). The real workspace is never modified. Delete the copies at the end, even on error.
4. Run each mode on its own copy with its own fresh `Session` (own `model_calls`, `current_file=--file`). Whole mode: `handle_single_file_request`. Diff mode: `handle_diff_request` with `confirm=lambda _: True` (compare is non-interactive; the patch is still shown in the preview as today). Run them one after the other, whole first.
5. Check script: run `sys.executable <check> <copy_dir>` as a subprocess with `cwd` = the copy, `timeout=settings.test_timeout_seconds`, captured output. The script's contract: exit code 0 = pass, any other exit code = fail. Timeout = fail with reason "timeout". Do not pass any environment variable that contains the API key: build the subprocess env from `os.environ` minus every variable whose name contains `KEY`, `TOKEN` or `SECRET`.
6. Rules for the table. For each mode report:
   - Edit: the `EditOutcome.status` (a `failed` outcome, e.g. a patch that does not apply, counts as a failed edit and the check is NOT run: show check as `skipped`).
   - Check: `pass`, `fail`, `timeout` or `skipped`.
   - Output tokens: sum of `completion_tokens` over ALL `outcome.results` (retries included), `unavailable` if any is `None`.
   - Elapsed: sum of `elapsed_seconds` over all results (retries included).
   - Cost: sum of `cost_usd`, `unavailable` if any is `None`.
   - Calls: `len(outcome.results)`.
   Reuse the formatting helpers/constants in `requests.py` (`UNAVAILABLE`, the count/cost formatters). If they are private, make the minimum needed public there and update their imports; do not copy them.
7. Print the table with Rich (`rich.table.Table`), columns: `Metric | whole | diff`. Print the failure reason (one line each) under the table when an edit did not apply.
8. Exit code of the command: 0 when both edits ran to completion (even if a check failed, that is a result, not an error); 1 for usage or setup errors (missing file, check script inside the workspace, bad option) with one red line, like `start`.
9. Tests in `harness/tests/test_compare.py` using `FakeChatClient` and `tmp_path` only: (a) both modes succeed and check passes → table has both columns with sums; (b) diff patch does not apply twice → diff status `failed`, check `skipped`, whole still reported; (c) a `None` token or cost count → `unavailable`, never 0; (d) check script inside the workspace → error, exit 1; (e) original workspace is byte-identical afterwards; (f) check script that fails and one that times out; (g) API key variables are not visible to the check subprocess. Existing tests must keep passing.

## Out of scope
- Any real OpenRouter call. Do not run `octopus compare` or `octopus` against a real model.
- Tool calling, multiple files, a REPL `/compare` command, saving results to disk, retries beyond what the two handlers already do.
- Creating the actual check script for the demo (that is a later step), touching `demo/`, `samples/`, `acceptance/`, `docs/`.

## Before you write code, answer briefly
1. Which files will you create or change, and which functions go in each?
2. How will you add a second Typer command without breaking `octopus` with no arguments, `octopus --version`, and the existing `start` options? (Check the current `main()` and the CLI tests.)
3. Which edge cases do you cover (workspace copy fails, `--file` missing, check script missing, check inside workspace, handler raises an exception, Windows paths)?
4. How do you keep the secret out of the check subprocess, and how do you guarantee the temp copies are removed?

## Done when
- `.venv\Scripts\python -m pytest harness` is green (previous 185 passed, 4 skipped, plus the new tests).
- `octopus --help` lists `start` and `compare`; `octopus --version` still works.
- No real network call is made anywhere in the tests.

## Report
What changed, how to run it, how to verify it, anything you noticed but did not do, and a suggested commit message. Do not commit.
