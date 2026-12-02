# Task prompt — M4 Task 4: unit tests for the demo program

## Task
Write the unit tests for the demo portfolio program in `demo/tests/test_portfolio.py`.

## Context
- Read `AGENTS.md` first. Normally nobody edits `demo/` by hand. EXCEPTION approved by Amo (the developer) for this task only: you may create files under `demo/tests/`. Do not change `demo/portfolio.py` or anything else in `demo/`.
- `demo/portfolio.py` runs as `python portfolio.py <portfolio.json> <prices.csv>`; it has `months_between(start, end)` and `main()`.
- Tests run with `octopus test -w demo`: only a copy of `demo/` is inside the container (no `samples/`, no network, read-only root, writable `/tmp`), command `python -m pytest ...` from the workspace root. So tests must create their own input files in `tmp_path`.
- Known answers computed by hand (`samples/EXPECTED.md`, project decisions): deposit A = P(1 + r/12)^n with n = full months elapsed, valuation date = latest date in prices.csv. $10,000 at 4%: n=6 -> 10,201.67; n=12 -> 10,407.42; n=0 -> 10,000.00. 10 AAPL @ 200 + 0.05 BTC @ 60,000 -> total 5,000.00, stocks 40.00%, crypto 60.00%. With the deposit (2026-06-01 -> 2026-12-01): total 15,201.67, stocks 13.16%, crypto 19.73%, deposits 67.11%.

## Goal
A small, readable suite (about 6-8 tests) that passes on today's program and fails clearly if deposit months or totals are computed wrongly. One test will be opened and explained in a video.

## Requirements
1. Only `demo/tests/test_portfolio.py` (no conftest, no new dependencies; pytest + standard library).
2. Cover: `months_between` (same day six months later = 6; one day earlier = 5; same date = 0; end before start = 0); the three deposit amounts through the real program output (n=6, n=12, n=0); stocks+crypto totals and percentages; the full mixed portfolio; the latest price date is the one used.
3. Expected values are literal hand-computed numbers; never recompute them with the program's own formula.
4. Each test has a descriptive name and a one-line docstring in English. Program tests run `portfolio.py` via `subprocess` with `sys.executable`, located relative to `__file__`, and give an assertion message that shows the output.
5. Verify: `.venv\Scripts\octopus test -w demo` -> `passed`. Then, on a TEMPORARY COPY of `demo/` only, change `if end.day < start.day:` to `if end.day <= start.day:` and confirm that `octopus test -w <copy>` fails with a clear test name and message; report them. Delete the copy. Never modify the real `demo/portfolio.py`.

## Out of scope
Harness code, `demo/portfolio.py`, `samples/`, `docs/`, real model calls, committing.

## Before you write code, answer briefly
1. Which test cases will you write and which known answer does each check?
2. How do the tests import or run `portfolio.py` inside the container?
3. Which tests should fail under the planted `<=` bug, and why?
4. Is there anything in the current program the tests reveal as wrong or ambiguous (do not fix it, report it)?

## Done when
`octopus test -w demo` reports all passed, the planted bug on a temp copy makes at least one test fail, and `git status` shows only `demo/tests/test_portfolio.py` as your change.

## Report
Test list, the passing summary, the failing test name + message under the bug, anything noticed, suggested commit message.
