# Task prompt — M3 Task 3: agent mode in the REPL (approve each patch or auto edits)

## Task
Wire `run_agent` into the REPL: `/mode agent`, an approval switch `/edits ask|auto`, a `--auto-edits` start option, and the matching prompt and help text. No new model logic.

## Context
- Read `AGENTS.md` first. Only work in `harness/`.
- Assignment M3: "You choose whether the user approves each patch or turns on automatic edits." and "Print the limit, the number of calls made and why the run stopped."
- `repl.py` has `/mode whole|diff [file]`, `handle_request_with_model`, `_terminal_confirm`, `_set_edit_mode`, `_print_help`, `_reset_session`, `run_repl`; `session.py` has `Session` (`edit_mode` is `"whole"|"diff"` today; `max_model_calls`); `cli.py` has `start` with `--model`, `--workspace`, `--max-calls`; `agent.py` has `run_agent(session, request, client, *, confirm, limit=None, observer=None)` which prints its own events and summary.
- In agent mode the request goes to the model ALONE (no file names, no file contents, no session history). The model finds files with its tools.

## Goal
In a session started with `octopus -w demo`, typing `/mode agent` and then a request runs the tool loop; every patch is previewed and asked `[y/N]` unless `/edits auto` (or `--auto-edits`) is on; the run ends with the `Limit | Calls | Stopped` summary from `agent.py`.

## Requirements
1. `Session` gets `auto_edits: bool = False` and `edit_mode` also accepts `"agent"` (update the docstring).
2. `/mode agent` switches to agent mode (no file argument; an argument is a usage error). `/mode` alone shows mode, file and edits setting, e.g. `Mode: agent, edits: ask`. `/mode whole` and `/mode diff <file>` keep working exactly as today.
3. `/edits` alone shows `Edits: ask` or `Edits: auto`; `/edits ask` and `/edits auto` set it; anything else prints `Usage: /edits ask|auto`. Switching to `auto` prints one dim line explaining that patches are applied without asking (inside the workspace only).
4. Prompt for agent mode: `octopus[agent]> ` (and `octopus[agent:auto]> ` when auto edits are on).
5. `handle_request_with_model` in agent mode calls `run_agent(session, text, model_client, confirm=<terminal confirm, or lambda _: True if session.auto_edits>, limit=session.max_model_calls)`. In `auto` mode the diff preview is still printed by the tool (that is already so) but nothing is asked. `run_agent` raising `ValueError` (missing settings) is reported by the existing REPL error line, not a crash.
6. `/reset` also sets `auto_edits` back to `False` and the mode to `"whole"`.
7. `cli.py`: `start --auto-edits` (flag, default off) sets `session.auto_edits=True`; the help text of `--max-calls` says it is per agent run in agent mode and per session otherwise (keep the exact validation). `compare` untouched.
8. `/help` lists `/mode whole|diff [file]|agent`, `/edits ask|auto`.
9. The banner already shows the model and the call limit; if it is easy and tested, also show `edits: ask|auto` there; otherwise skip (say which).
10. Tests in the existing REPL/CLI test files (add new ones, keep old behaviour): `/mode agent` sets the mode and prompt; `/mode agent x.py` is a usage error; `/edits` show/ask/auto/invalid; `/reset` clears auto; `handle_request_with_model` in agent mode uses `run_agent` with `FakeChatClient` monkeypatched in as `model_client` (no network): ask mode with answers `y` and `n` through the terminal confirm (patch applied / file byte-identical), auto mode applies with no question, final summary line shows limit/calls/stopped; `--auto-edits` flag sets the session; `octopus` and `octopus --version` still work.

## Out of scope
Respan traces, the test-runner tool, multi-file tools, `octopus compare`, real OpenRouter calls, `demo/`, `samples/`, `docs/`.

## Before you write code, answer briefly
1. Which functions in `repl.py`, `cli.py`, `session.py` change and how?
2. How does the confirm callable get built per request, and what happens on EOF/Ctrl+C during a confirm or during a run?
3. How do you keep whole/diff behaviour and prompts byte-for-byte unchanged?
4. What does Ctrl+C during an agent run do (the session must survive)?

## Done when
`.venv\Scripts\python -m pytest harness` is green (262 passed + new, 4 skipped on Windows) and no existing test changed behaviour.

## Report
What changed, how to run, how to verify, things noticed but not done, suggested commit message. Do not commit.
