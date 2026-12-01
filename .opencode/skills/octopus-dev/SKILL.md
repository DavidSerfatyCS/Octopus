---
name: octopus-dev
description: Implement one Octopus harness task (Python CLI coding harness, Assignment 2 Ex. 1). Use for any code change in harness/ — CLI, OpenRouter client, tool loop, tools, diffs, test runner, search, tracing.
compatibility: opencode
---

# Octopus development workflow

## 1. Orient (always)
- Read `AGENTS.md` (hard rules) and `docs/PROGRESS.md` (decisions, current milestone).
- Read only the files in `harness/` that the task touches. Do not scan `demo/`, `.venv/` or `.git/`.

## 2. Plan before code
Reply first with a short plan:
- Files and functions to create or change.
- Libraries/methods chosen and why they fit (prefer the standard library; add a dependency only when it removes real complexity).
- Edge cases and failure modes, and the message the user will see for each.
- How you will verify it.
Keep the scope to the single task. Anything extra goes in a "Next suggestions" list.

## 3. Implement
- Python 3.11+, type hints, small single-purpose functions, English names and comments.
- One module per concern: `config.py`, `cli.py`, `client.py` (OpenRouter HTTP), `loop.py` (agent/tool loop), `tools/` (one file per tool), `diffing.py`, `testing.py` (test runner), `search/` (grep + embeddings), `tracing.py`.
- Errors: raise specific exceptions inside modules; turn them into clear one-line messages in the CLI. Never crash with a raw traceback for expected failures (bad JSON, patch not applying, timeout, missing key).
- Secrets: read from settings only; mask them in any output; never send them to traces.

## 4. Assignment invariants (never break)
- Workspace boundary: every path a model tool receives is resolved and must stay inside the workspace (`demo/` or the folder passed to the CLI). Reject symlinks and `..` escapes.
- Octopus implements the model requests, the tool loop and the test runner itself. Call OpenRouter `POST {base_url}/chat/completions` directly; no agent frameworks.
- Tool calls (M3+): validate tool name and JSON arguments, run the tool, reply with a `role: "tool"` message carrying the same `tool_call_id`.
- Enforce `max_model_calls`; always print the limit, calls used and the stop reason.
- Diffs (M2+): before applying, check the file still matches the version the model read and that the whole patch applies; otherwise print the reason and leave files unchanged (all-or-nothing).
- Tests (M4+): run in an isolated environment with no network and no secrets, with a timeout. Never modify tests during a repair.
- Record measurements (tokens, elapsed time incl. retries, cost if reported); mark missing ones as "unavailable".

## 5. Verify and report
- Run the verification from the task's "Done when" section and show the output.
- Finish with: what changed, how to run it, how to verify it, suggested commit message. Do not commit.
