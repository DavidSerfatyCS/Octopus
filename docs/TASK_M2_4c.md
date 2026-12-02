# Task prompt — M2 Task 4c: check script for the compare demo

## Task
Create one independent check script for `octopus compare`, plus a test for it. No change to Octopus itself.

## Context
- Read `AGENTS.md` first. `octopus compare --file portfolio.py --check <script> "<request>" --workspace demo` runs `python <script> <copy_dir>` on a temp copy of `demo/` (exit 0 = pass, anything else = fail). The script must live OUTSIDE the workspace. `acceptance/` is outside `demo/`, so it goes there.
- `demo/portfolio.py` (built by Octopus in M1) is run as `python portfolio.py <portfolio.json> <prices.csv>`. Inputs and hand-computed expected values: `samples/portfolio.json`, `samples/prices.csv`, `samples/EXPECTED.md` (Request 2 data: AAPL 2,000.00; BTC 3,000.00; Pikadon 1 = 10,201.67; total 15,201.67; stocks 13.16%, crypto 19.73%, deposits 67.11%).
- The demo change request for the comparison will be (exact text, to be used later by a real run): "After the total, print one line `Largest holding: <name> $<value>` naming the single holding with the highest value (use the same names as the existing output lines: ticker, symbol or deposit name)."
- Expected for the sample: `Largest holding: Pikadon 1 $10201.67`.

## Goal
`acceptance/compare_largest_holding.py <copy_dir>` passes only when the edited program still gives the old correct output AND has the new line.

## Requirements
1. Script takes the workspace copy dir as `sys.argv[1]`, runs `sys.executable <copy_dir>/portfolio.py <samples/portfolio.json> <samples/prices.csv>` (samples located relative to the script: repo root `samples/`) with a timeout, `cwd=copy_dir`.
2. Fails (exit 1, one short reason line on stderr) if: the program exits non-zero; any of these existing lines is missing: `STOCK AAPL: $2000.00`, `CRYPTO BTC: $3000.00`, `DEPOSIT Pikadon 1: $10201.67`, `Total portfolio value: $15201.67`, `Stocks: 13.16%`, `Crypto: 19.73%`, `Deposits: 67.11%`; or the line `Largest holding: Pikadon 1 $10201.67` is missing. Exit 0 and print `OK` otherwise.
3. Usage error (missing arg, `portfolio.py` not found) exits 2 with a clear message.
4. Standard library only, English, type hints, small functions. No network, no OpenRouter, never read `.env`.
5. Test `harness/tests/test_compare_check_script.py`: build a tmp dir with tiny fake `portfolio.py` files (they print the lines) — (a) correct output + new line → exit 0; (b) new line missing → exit 1; (c) a regressed total → exit 1; (d) crashing program → exit 1; (e) no argument → exit 2. Run the check via `subprocess` against the real `samples/` files path (pass nothing extra; the script finds them). Do not touch `demo/` or `samples/`.

## Out of scope
Any real model call, running `octopus` / `octopus compare` for real, editing `demo/`, `samples/`, `docs/`, or harness code.

## Before you write code, answer briefly
1. Which files will you create and what functions go in the script?
2. How do you locate `samples/` robustly on Windows and how do you avoid the script hanging?
3. Edge cases (stdout encoding, trailing spaces, `$` formatting, rounding)?
4. How will the tests avoid depending on the current working directory?

## Done when
`.venv\Scripts\python -m pytest harness` is green (196 passed + new tests, 4 skipped) and running the script by hand against a fake copy behaves as above.

## Report
What changed, how to run, how to verify, things noticed but not done, suggested commit message. Do not commit.
