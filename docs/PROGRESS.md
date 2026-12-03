# Octopus — progress and decisions (handoff file)

Read this first in a new session. Update it at the end of every step.

## Assignment
Assignment 2, Advanced Systems Development Using AI 2026–2027, Exercise 1
(pages 1–4 of the PDF in the parent folder): build a Python CLI coding harness,
7 milestones + video.

## Locations
- Repo: `C:\Users\david\playground\Octopus` (moved out of OneDrive).
- Assignment PDF and video assets: `...\Semester E\Advance Systems\HW\Assigment 2 NEW\`.
- Python venv: `.venv` inside the repo.

## Working method
- The developer (Amo) writes the code with a coding agent via OpenRouter, one task at a time.
- Claude acts as a guide: explains concepts, writes ready-to-paste task prompts, validates results. Claude does not write the harness code.
- Coding agent: OpenCode via OpenRouter. It reads `AGENTS.md` and the project skill `.opencode/skills/octopus-dev/SKILL.md`.
- Task prompts (written by Claude) use: Task / Context / Goal / Requirements / Out of scope / Before you write code answer (files, methods and why, edge cases, efficiency) / Done when / report + commit message.
- Screenshots / video moments are logged in `docs/VIDEO_NOTES.md`; image files go in `C:\Users\david\OneDrive - Reichman University\CS-David_Dell\Semester E\Advance Systems\HW\Assigment 2 NEW\video-assets\` (outside the repo).

## Decisions
- Harness name: **Octopus**. Repo: https://github.com/DavidSerfatyCS/Octopus (private, invite dk8827).
- CLI: **Typer** (+ Rich for output). HTTP: direct calls to OpenRouter.
- Package: `harness/` with `pyproject.toml`, console command `octopus`, installed with `pip install -e harness`.
- M1 model output format: **JSON** `{"filename": ..., "content": ...}`.
- Models: main `deepseek/deepseek-v4-flash`; M7 rival `qwen/qwen3-coder-30b-a3b-instruct`; backup `openai/gpt-oss-120b`; free testing `google/gemma-4-31b-it:free`. Budget: $5. Avoid `:batch` and `~latest` aliases.
- Demo program (built by Octopus inside `demo/`): investment portfolio tracker.
  - Inputs are local files: `portfolio.json` (stocks, crypto, deposits) and `prices.csv` (date, symbol, price). No live prices (tests run without network).
  - Currency: USD. Rounding: 2 decimals.
  - Pikadon (deposit): monthly compound interest, A = P(1 + r/12)^n, n = full months elapsed.
  - Known answers: $10,000 at 4%: n=6 → $10,201.67; n=12 → $10,407.42; n=0 → $10,000.00.
    10 AAPL @ $200 + 0.05 BTC @ $60,000 → total $5,000.00, stocks 40%, crypto 60%.

## Status
- [x] Repo cloned, base structure, .env/.env.example, AGENTS.md
- [x] M1 — create a program in one file
  - [x] Task 1: package scaffold + config loading
  - [x] Task 2: Typer entry point + banner (harness tests: `pip install -e "harness[dev]"` then `pytest harness`)
  - [x] Task 3: REPL loop
  - [x] Task 4: OpenRouter client (+ FakeChatClient; no real calls until end of M1)
  - [x] Task 5: system prompt + JSON parsing (fix: json.loads strict=False)
  - [x] Task 6: safe write inside workspace
  - [x] Task 7: follow-up request with history (108 tests pass on Linux; 3 symlink tests skip on Windows)
  - [x] Real run + video clips (inputs in `samples/`, expected values in `samples/EXPECTED.md`) — output matches; tag `m1`
  - [x] Extra: multi-line `"""` blocks, 30-line preview, `/preview full|short`
- [x] M2 — diffs + whole-file vs diff comparison
  - [x] Task 1: pure patch engine `patching.py` (all-or-nothing, exact match at stated line, else unique match; 143 tests pass on Linux, commit f125fc9)
  - [x] Task 1b: accept an empty line inside a hunk as a blank context line (LLMs often drop the leading space)
  - [x] Task 2: `diff_edit.py` — DIFF_SYSTEM_PROMPT, fence stripping, sha256 of exact bytes, preview + confirm [y/N], stale check, atomic write, one correction retry, `EditOutcome` (160 tests pass on Linux)
  - [x] Task 3: REPL `/mode whole|diff [file]`, y/N confirm, prompt `octopus[diff]>`, diff prompt fixed (183 tests pass on Linux, commit 5ce13d9)
  - [x] Task 4a: shared request helpers moved to `requests.py` (`call_model`, `user_message`, `print_measurements`, `ModelClient`, `EditOutcome`); whole-file handler returns `EditOutcome` (185 passed, 4 skipped on Windows; commit b249c06)
  - [x] Task 4b: `octopus compare` — two temp copies (whole vs diff), check script outside the workspace run on each, Rich table (check, output tokens, elapsed incl. retries, cost, calls). `OctopusGroup` keeps bare `octopus` and `--version` working (196 passed, 4 skipped on Windows, commit 73554cb). Lesson: with two Typer commands, an unknown first token is forwarded to `start`. First real run failed (default client was the `chat` function, not the client module); fixed + test without injected client (203 passed, 4 skipped). Lesson: always test the default wiring, not only fakes.
  - [x] Task 4c: check script `acceptance/compare_largest_holding.py` (outside the workspace; needs the 7 old output lines + `Largest holding: Pikadon 1 $10201.67`; exit 0/1/2) + 6 tests (202 passed, 4 skipped on Windows)
  - [x] Task 4d: patch parser tolerates wrong hunk-header counts (derived from the body) and replies starting at `@@` with no file headers; rejected replies are shown (12 dim lines) under the red reason (213 passed, 4 skipped on Windows). Why: first real diff run (DeepSeek v4 Flash) failed twice — "missing '--- ' header", then "hunk has more lines than its header counts" (1451/93 tokens, $0.000141). Lesson: LLMs routinely miscount hunk headers; match the content, not the counts. Safety kept: all-or-nothing, hunk must still match the file.
  - [x] Task 5a: real `octopus compare` run (DeepSeek v4 Flash, request: add a `Largest holding` line; screenshot from Amo). Both applied, both pass the check, 1 call each. Output tokens whole 1125 vs diff 378 (~3x fewer); elapsed 3.56 s vs 2.64 s; cost $0.000334 vs $0.000101 (~3.3x cheaper). Earlier real diff attempt (before 4d) was rejected twice and left the file intact.
  - [x] Task 4e: scripted bad-patch demo `acceptance/demo_bad_patch.py` (FakeChatClient, no API cost): two non-matching patches rejected with reasons + snippets, sha256 before/after identical, `File unchanged: yes` (214 passed, 4 skipped on Windows)
  - [x] Task 5b: media in video-assets: `m2 compare and diff.mp4` (Amo's recording of compare + diff). Check if `m2-01-compare-table.png` and the bad-patch clip (`python acceptance\demo_bad_patch.py`) are separate files before editing the video.
  - [x] Side task: banner with ASCII octopus with sunglasses (head realigned, info centered vertically)
- [x] M3 — native tool calls, call limit, Respan traces
  - [x] Task 1: `tools.py` — `read_file` + `apply_diff` schemas, validation, executors, `ToolState` (read hashes, stale check), approval via `confirm` (248 passed, 4 skipped on Windows, commit 39bdbec); prompt `docs/TASK_M3_1.md`
  - [x] Task 2: `agent.py` loop — tools sent, every call answered with its `tool_call_id`, per-run call limit (stops BEFORE executing tools requested on the last allowed call), summary `Limit | Calls | Stopped` + tokens/elapsed/cost, observer hook for Respan (262 passed, 4 skipped on Windows)
  - [x] Task 3: REPL integration — `/mode agent`, `/edits ask|auto`, `--auto-edits`, prompts `octopus[agent]>` / `octopus[agent:auto]>`; Ctrl+C cancels a run, not the session (273 passed, 4 skipped on Windows, commit b87896d)
  - [x] Task 4: Respan trace via OTLP/HTTP JSON (`POST https://api.respan.ai/api/v2/traces`, own key): root span per run, `chat` span per model call, `tool` span child of the model call that asked for it; `octopus trace-check` (no model call); secrets redacted; 10 s timeout, failures never stop a run (284 passed, 4 skipped on Windows, commit after b87896d). Not yet verified against the real Respan endpoint.
  - [x] Task 5: real run + media (DeepSeek v4 Flash): `m3-01-low-call-limit.mp4`, `m3-02-agent-run.mp4`, `m3-03-respan-trace.png` in video-assets. Agent run added `Holdings: 3` (checked by running the program on the samples). Respan trace 867085a: 14.7 s, 3 chat spans, `tool read_file` under the first, `tool apply_diff` under the second (its 9.5 s is most likely the wait for the y/N answer). Real Respan endpoint verified. Clip contents not reviewed by Guia.
- [x] M4 — unit tests tool, isolated test environment, repair loop
  - Decisions: pytest; isolation = Docker container (`--network none`, no host env, disposable copy of the workspace).
  - [x] Task 1: `testrunner.py` + sandbox image `octopus-sandbox:1`, `octopus sandbox-build`, `octopus test` (304 passed, 4 skipped on Windows with Docker 29.9.3, incl. 3 real container tests: pass/fail, no network + no host secret, timeout). Checked by hand: failing test shows name + message; infinite loop -> `timeout`/UNVERIFIED at 8 s; `demo/` has no tests yet -> `no_tests`; no leftover containers.
  - [x] Task 2: `run_tests` tool, harness reruns the full suite after edits, repair within the call limit, tests/test config read-only, `Verification:` line (330 passed, 4 skipped). End-to-end check with a scripted model + real Docker: fail -> edit of test file refused -> program fixed -> automatic rerun 1 passed -> verified. Fix round: screen truncation hid failing test name/error.
  - [x] Task 3: automatic test runs appear in Respan as `harness test run` under the model call that edited; root span carries the `Verification:` line; `/test` REPL command (no model call); `run_tests()` event line fixed (339 passed, 4 skipped; one Docker integration test timed out once for Constructor, passed on rerun and in two full runs by Guia). Test span not yet seen in the real Respan UI.
  - [x] Task 4: `demo/tests/test_portfolio.py` (5 test functions, 7 cases; written by Constructor with Amo's approval). `octopus test -w demo`: 7 passed. Planted bug `end.day <= start.day` on a temp copy: 4 failed, 3 passed (`assert 5 == 6`; deposit $10167.78 instead of $10201.67). Harness: 339 passed, 4 skipped.
  - [x] Task 5: real repair run + media (DeepSeek v4 Flash, `-w demo --max-calls 8`): `/test` 3 passed, 4 failed; agent ran `run_tests`, read `portfolio.py` and the test file, patched one line (`<=` back to `<`), harness rerun 7 passed. Limit 8, calls 4, stopped: finished; tokens 16659/609; 16.47 s; $0.000872; `Verification: verified`; Respan trace 322b216 shows `tool run_tests` and `harness test run` (real UI verified). Media: `m4-01-repair-run.mp4` (80 s, frames reviewed), `m4-02-respan-test-run.png` (cropped). Still to record: `m4-03-unit-test.png` (one test shown for the explanation).
    - First real attempt failed: Octopus was started without `-w demo --max-calls 8`, so the workspace was the repo root; pytest collected `harness/tests` (13 collection errors, `could_not_run`). The model made no edits. Lesson: check `/test` shows 3 passed, 4 failed before sending the request.
- [ ] M5 — multi-file tools (list, read range, search)
- [ ] M6 — embedding search vs grep
- [ ] M7 — two-model comparison, acceptance test, own feature
- [ ] Video

## Notes and lessons (for the next session)
- Validation: Claude runs harness tests in its cloud container (Python 3.13). The device shell has Python 3.10 and slow PyPI, so stage files and test there. Always say which machine ran the tests. On Amo's Windows PC 3 symlink tests skip (no Developer Mode).
- The model call limit currently counts per session (incl. correction retries). In M3 it must become per agent run. Dev uses OCTOPUS_MAX_MODEL_CALLS=30 in .env; demos use --max-calls.
- current_file lives only in the session; a new session does not see the existing file. M3 read_file tool will solve it. Exception in M2: `/mode diff <file>` picks an existing workspace file so diff mode works in a fresh session.
- REPL: one line = one request; use a """ block for multi-line requests. Preview shows 30 lines (/preview full|short).
- In M1 the model cannot see input files, so requests must describe the data format (first attempt failed by guessing). Good point for the video.
- M1 whole-file measurements (DeepSeek v4 Flash, earlier attempt): ~850-1850 output tokens per request, 3-6 s, ~$0.0003-0.0005 per call. Use these as the baseline for the M2 comparison.
- Git on the device folder needs delete permission (lock files); request it once per session for C:\Users\david\playground.
- Amo commits/pushes himself unless he asks; pushes always from his PC (device shell has no GitHub credentials).

## Next step
M5 — multi-file work: tools to list files, read a line range and search text (path, line number, line); exclude secrets, Git data, dependencies and generated files; run a request that needs edits in at least two files, starting from the request alone; trace it in Respan.
