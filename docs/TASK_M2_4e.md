# Task prompt — M2 Task 4e: scripted bad-patch demo (no API cost)

## Task
Add `acceptance/demo_bad_patch.py`: a small script that shows, on screen, a bad patch being rejected and the file staying byte-identical. It is for a video clip.

## Context
- Read `AGENTS.md` first. `acceptance/` is outside the workspace and may hold such scripts (this one is a demo, not a check).
- `handle_diff_request(session, text, client, confirm)` in `harness/octopus/diff_edit.py` returns an `EditOutcome`; on a rejected reply it prints a red reason and (since Task 4d) a dim snippet of the rejected reply, retries once with a correction prompt, and never writes if the patch fails. Patching is all-or-nothing: each hunk must match the file.
- `FakeChatClient` (`harness/octopus/fake_client.py`) scripts replies; `Session` needs `model`, `workspace`, `max_model_calls`, `settings`, `current_file`. See `harness/tests/test_diff_edit.py` for how to build them.
- Demo file: `demo/portfolio.py` (read it, never modify it).

## Goal
`.venv\Scripts\python acceptance\demo_bad_patch.py` copies `demo/portfolio.py` into a temp workspace, asks (fake model) for a change, receives TWO bad patches (first: a well-formed diff whose context lines do not exist in the file; second, after the correction retry: another diff whose removed line does not match), shows the rejections, and proves the file is unchanged.

## Requirements
1. Locate the repo root from `__file__` (works from any cwd). Copy `demo/portfolio.py` to a `tempfile.TemporaryDirectory`; never touch `demo/`.
2. Print a short header line (plain text/Rich): what is being tried, and the sha256 (first 12 hex chars) of the file BEFORE.
3. Call `handle_diff_request` with `FakeChatClient` returning the two bad patches (both name the file correctly, valid unified diff syntax, but not matching the real content), with `confirm=lambda _: True` (it must never be asked, because nothing applies). Reuse the real handler output (red reasons, snippet); do not reimplement printing.
4. After the call print: the outcome status, the sha256 AFTER, and one final line `File unchanged: yes` (or `no` with exit code 1) based on a real byte comparison.
5. Exit 0 when the file is unchanged and the status is `failed`; exit 1 otherwise.
6. Standard library + existing project modules only, English, type hints, small functions, no network, never read `.env`. `Settings`: build the way the tests do (no real key needed).
7. A test `harness/tests/test_demo_bad_patch.py` runs the script by `subprocess` from `tmp_path` as cwd and asserts exit code 0 and `File unchanged: yes` in stdout, and that `demo/portfolio.py` bytes are identical before/after.

## Out of scope
Real model calls, changing the handler/patch engine/prompts, `demo/`, `samples/`, `docs/`.

## Before you write code, answer briefly
1. Which functions does the script have and which project modules does it import?
2. How do you build `Settings`/`Session` without a key and without reading `.env`?
3. How do you make sure both fake replies are bad but still valid enough to reach the matching stage and show different reasons?
4. How does the test avoid depending on cwd and on the real `demo/` content changing?

## Done when
`.venv\Scripts\python -m pytest harness` is green (213 passed + new, 4 skipped) and the script output reads well in a terminal.

## Report
What changed, how to run, how to verify, things noticed but not done, suggested commit message. Do not commit.
