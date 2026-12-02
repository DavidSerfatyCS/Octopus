# Task prompt — M3 Task 2: the agent loop with a per-run call limit

## Task
Create `harness/octopus/agent.py`: the loop that sends the two tools to the model, executes the tool calls it requests, returns every result with the matching call ID, enforces a model-call limit for the run, and prints the limit, calls made and why the run stopped. Not wired into the REPL yet (Task 3).

## Context
- Read `AGENTS.md` first. Only work in `harness/`.
- Assignment M3: "The model sends a tool name and arguments. Your harness checks the request, runs the tool and sends the result back with the matching call ID... Enforce a limit on model calls. Print the limit, the number of calls made and why the run stopped. Send a trace to Respan so you can follow a model call and its tool call (Task 4 later)."
- Available: `tools.py` (`TOOL_DEFINITIONS`, `ToolState`, `ToolResult` with `.to_message()`, `execute_tool_call(session, tool_call, state, confirm)`), `client.py` (`chat(settings, model, messages, tools=...)`, `ChatResult` with `content`, `tool_calls`, `finish_reason`, `prompt_tokens`, `completion_tokens`, `cost_usd`, `elapsed_seconds`, `ModelError`), `requests.py` (`ModelClient`, `UNAVAILABLE`, `optional_sum`, `optional_cost`, `format_count`, `format_cost`, `format_elapsed`), `session.py`, `fake_client.FakeChatClient`, `ui.py` (`console`, `print_error`).
- The existing whole-file/diff handlers count calls on the session; the agent run needs its OWN counter that starts at 0 for every run (the old per-session limit note in PROGRESS.md: "must become per agent run"). Also add each call to `session.model_calls` so the session total stays correct.
- Message format sent to the model: assistant messages that contain tool calls MUST be echoed back as `{"role": "assistant", "content": <text or None>, "tool_calls": [<the exact tool_call dicts>]}` followed by one `{"role": "tool", "tool_call_id": ..., "content": ...}` message per call.

## Goal
`run_agent(session, request, client, *, confirm, limit=None) -> AgentOutcome` runs until the model answers without tool calls, the limit is hit, or an error stops it, and always prints a final summary line.

## Requirements
1. `AGENT_SYSTEM_PROMPT` in `prompts.py`: you are Octopus, a coding agent working in one workspace; use `read_file` to inspect files and `apply_diff` to change them (unified diff for the file exactly as read, headers `--- a/<path>` / `+++ b/<path>`, hunks with exact context); read a file before diffing it; never guess file contents; if a tool returns an ERROR, fix the call and try again; when the work is done, reply with a short plain summary and no tool call. Keep it short.
2. `AgentOutcome` (dataclass): `stop_reason` (one of `"finished"`, `"call_limit"`, `"model_error"`), `detail: str`, `calls: int`, `limit: int`, `results: list[ChatResult]`, `tool_results: list[ToolResult]`, `final_text: str | None`, `edited_files: list[str]` (distinct paths where a tool result had `edited=True`; take the path from the tool call arguments you already parsed, or return it from `ToolResult` if you prefer to add a `path` field to `ToolResult` — your call, say which).
3. Loop: messages = system prompt + (session history is NOT used) + the user request alone (no file names or file contents added). Before every model call: if `calls >= limit` → stop with `call_limit` (do NOT call the model). `limit` defaults to `session.max_model_calls`. Call `client.chat(settings, model, messages, tools=TOOL_DEFINITIONS)`; `calls += 1`; `session.model_calls += 1`. A `ModelError` ends the run with `model_error` (one readable line, nothing raised). No `tool_calls` → `finished`, `final_text = content`. Otherwise append the assistant message, execute EVERY tool call in order with one fresh `ToolState` per run, append each `ToolResult.to_message()`, loop. Every tool call in a reply gets a result message, even if an earlier one failed. If a tool call has no usable id, the result still needs some id: use the one `ToolResult` returned.
4. Settings come from `session.settings`; if it is `None`, raise a clear `ValueError` before any call (same style as the other handlers — check how `call_model` handles it).
5. Console output while running, one line per event, compact: `[call 2/15] model → read_file(path=portfolio.py)` for each requested call (arguments shortened to 80 chars, never print file contents), and `  ↳ ok` or `  ↳ ERROR: <first 100 chars>` / `  ↳ DECLINED` for each result. Use Rich with `markup=False`/`highlight=False` where model text is printed.
6. Final summary, always printed (also on errors), in this exact shape: `Limit: 15 | Calls: 4 | Stopped: finished` (reason text: `finished`, `call limit reached`, `model error: <detail>`), then a second line with totals over all calls via the shared helpers: `Tokens in/out: X/Y | Elapsed: Z s | Cost: $C` (`unavailable` whenever any call lacks the number — never 0). Also print `final_text` (the model's closing summary) above the summary lines when present.
7. Observer hook for the Respan work in Task 4: `run_agent` accepts an optional `observer` object (a small `Protocol`: `on_model_call(index: int, messages: Sequence[Mapping], result: ChatResult) -> None` and `on_tool_call(index: int, tool_call: Mapping, result: ToolResult) -> None`), default a no-op. Call it right after each model call and each tool execution. Exceptions raised by an observer must not stop the run (swallow and continue). No Respan code in this task.
8. `confirm` is passed straight to `execute_tool_call`; `auto edits` is simply `confirm=lambda _: True` (the REPL decides in Task 3).
9. Tests `harness/tests/test_agent.py` with `FakeChatClient` + `tmp_path` (no network): (a) read then apply_diff then final answer → `finished`, file changed, 3 calls, the second request to the fake contains the assistant tool_calls message and a tool message with the SAME id; (b) model never stops calling tools → `call_limit` after exactly `limit` calls, the model is NOT called a limit+1-th time, summary line shows limit/calls/reason; (c) two tool calls in one reply → both results returned with their own ids; (d) a tool ERROR is sent back and the model recovers on the next call; (e) declined patch (`confirm` False) → file byte-identical, run continues; (f) `ModelError` from the client → `model_error`, nothing raised; (g) unavailable token/cost numbers → `unavailable`; (h) per-run counter resets between two runs on the same session while `session.model_calls` accumulates; (i) observer receives each event and an observer that raises does not break the run; (j) `limit=1` with a first reply that asks for a tool → stops with `call_limit` and the requested tool call is NOT executed.

## Out of scope
REPL/CLI changes, Respan, the test-runner tool, the call limit option in the CLI (exists already as `--max-calls`), real OpenRouter calls, `demo/`, `samples/`, `docs/`.

## Before you write code, answer briefly
1. Which functions/classes go in `agent.py` and what changes in `prompts.py`/`tools.py`?
2. In which order do you check the limit, call the model and run tools, and what exactly happens when the limit is reached right after a reply that asked for tools?
3. How do you keep malformed `tool_calls` from the model (not a list of dicts, missing `function`, arguments not a string) from crashing the loop?
4. How do you make sure the final summary is printed on every exit path?

## Done when
`.venv\Scripts\python -m pytest harness` is green (248 passed + new, 4 skipped on Windows) and no existing test changed behaviour.

## Report
What changed, how to run, how to verify, things noticed but not done, suggested commit message. Do not commit.
