# Task prompt — M3 Task 1: the two tools (`read_file`, `apply_diff`) as a pure module

## Task
Create `harness/octopus/tools.py`: the two tools the model will call in M3, with their OpenRouter JSON schemas, strict argument validation and executors. No model calls, no loop yet.

## Context
- Read `AGENTS.md` first. Only work in `harness/`.
- Assignment M3: "Give the model two tools it can call through the OpenRouter API. One reads a file and the other applies a diff. The model sends a tool name and arguments. Your harness checks the request, runs the tool and sends the result back with the matching call ID. Keep reads and edits inside the demo workspace. You choose whether the user approves each patch or turns on automatic edits."
- Existing pieces to reuse (do not duplicate): `workspace.py` (`resolve_in_workspace`, `write_file` atomic write, `WorkspaceError`), `patching.py` (`apply_unified_diff`, `PatchError`), `diff_edit.py` (`_show_diff` preview, sha256-of-exact-bytes stale check, confirm [y/N]). If a helper there is private and you need it, make the minimum public (and update imports) rather than copying.
- `ChatResult.tool_calls` items look like OpenAI-style dicts: `{"id": "call_1", "type": "function", "function": {"name": "...", "arguments": "<JSON string>"}}`. `arguments` is a JSON STRING that may be invalid, may have extra/missing keys or wrong types.
- Tools never raise to the caller: every failure is returned as a result string so the loop can send it back to the model.

## Goal
`execute_tool_call(session, tool_call, state, confirm) -> ToolResult` takes one model tool call, validates it, runs it inside the workspace and returns the text to send back with that call's ID.

## Requirements
1. `TOOL_DEFINITIONS`: list of two OpenRouter tool schemas (`{"type": "function", "function": {name, description, parameters (JSON schema, additionalProperties false, required fields)}}`):
   - `read_file(path: string)`: read a UTF-8 text file in the workspace.
   - `apply_diff(path: string, diff: string)`: apply a unified diff (`---`/`+++` headers + `@@` hunks, same format rules as today's DIFF prompt) to that file.
   Descriptions must tell the model: paths are relative to the workspace; read a file before diffing it; the diff must apply to the file exactly as read.
2. `@dataclass(frozen=True) ToolResult`: `call_id: str`, `name: str`, `content: str`, `ok: bool`, `edited: bool` (True only when a file was really written). Add `to_message()` returning `{"role": "tool", "tool_call_id": call_id, "content": content}`.
3. `@dataclass ToolState` (per agent run, created by the caller): `read_hashes: dict[str, str]` (relative path → sha256 of the exact bytes the model last saw via `read_file`).
4. Validation, each failure → `ok=False`, content starts with `ERROR:` and one clear line (tell the model what to fix): unknown tool name; `arguments` not valid JSON or not an object; missing/unknown keys; wrong types; empty path; missing `id` (then use `"unknown"` as call_id so the loop never crashes).
5. `read_file`: path resolved with `resolve_in_workspace` (reject outside/absolute/`..`/symlink escapes exactly as `workspace.py` already does); must be a regular file; decode as UTF-8 (else ERROR "not a UTF-8 text file"); skip secrets and noise: refuse `.env*`, anything under `.git/`, `__pycache__/`, `.venv/`, `node_modules/` with an ERROR. Cap output at 20_000 characters; if cut, append a final line `[truncated: file has N characters, showing the first 20000]`. On success record the sha256 of the exact bytes in `state.read_hashes[rel_path]`.
6. `apply_diff`: resolve path the same way; the file must have been read in this run (`state.read_hashes`), otherwise ERROR "read the file with read_file first". Stale check: recompute sha256 of the current bytes; different from `read_hashes` → ERROR "file changed since you read it; read it again". Apply with `apply_unified_diff` (all-or-nothing); a `PatchError` → ERROR with the reason, file untouched. Show the preview (reuse the existing diff preview) and call `confirm(prompt) -> bool`; declined → `ok=False`, content `DECLINED: the user rejected this patch; the file was not changed.` (not an error line to retry blindly). Approved → atomic write; update `state.read_hashes[path]` to the new hash; return a short success text (path, hunks, lines added/removed) with `edited=True`.
7. Never print or return anything from `.env` or secrets; paths in messages are workspace-relative.
8. Tests `harness/tests/test_tools.py` (tmp_path only, no network): schemas shape; read ok + hash recorded; read outside workspace / absolute / `..` / `.env` / `.git/x` / binary / directory / missing; truncation marker; invalid JSON args, non-object args, unknown tool, missing key, extra key, wrong type, missing call id; apply_diff happy path (confirm True), declined (file byte-identical), not-read-first, stale (file edited behind its back), bad patch (file byte-identical), `to_message()` shape; after an edit a second `apply_diff` without re-read still works.

## Out of scope
The agent loop, call limit, REPL changes, Respan, test runner tool, real model calls, `demo/`, `samples/`, `docs/`.

## Before you write code, answer briefly
1. Which functions/classes go in `tools.py`, and which helpers in `diff_edit.py`/`workspace.py` do you make public or reuse (list exact names)?
2. How do you guarantee every failure becomes a `ToolResult` (no exception escapes), including `OSError` and decoding errors?
3. How do the stale check and the "read first" rule work with `ToolState`, and what happens after a successful edit?
4. Which edge cases did you add beyond the list (Windows paths with backslashes, CRLF files, empty file, huge diff argument)?

## Done when
`.venv\Scripts\python -m pytest harness` is green (214 passed + new, 4 skipped) and no existing test changed behaviour.

## Report
What changed, how to run, how to verify, things noticed but not done, suggested commit message. Do not commit.
