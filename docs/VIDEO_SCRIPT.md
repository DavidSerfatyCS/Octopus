# Octopus — Video Edit Plan & Script

Target length: **under ~10 minutes total narration** across 6 required moments.
Asset folder (outside repo): `C:\Users\david\OneDrive - Reichman University\CS-David_Dell\Semester E\Advance Systems\HW\Assigment 2 NEW\video-assets\`

---

## Moment 1 — M1: Launch, Early Commit & One-File Program

- **Required moment:** Launch (harness name + model choice visible). Early commit: one request producing one file, run on your input.
- **Clips:**
  - Primary: `m1 Final use this. .mp4`
  - Optional context (if showing why tools are needed in M3): `1 . M1 recording Symbol expected error .mp4`, `2. M1 After solving the output error .mp4`
- **What is on screen:**
  1. Launch `octopus`: ASCII Octopus banner with sunglasses, harness name, and configured model (`deepseek/deepseek-v4-flash`) visible.
  2. First request creates `demo/portfolio.py` as a single JSON-formatted file reply (`{"filename": ..., "content": ...}`), shows the compact 30-line preview, and writes safely inside the workspace.
  3. Run `portfolio.py` on `samples/portfolio.json` and `samples/prices.csv` -> outputs v1 totals.
  4. Follow-up request in the same session adds Pikadon (deposit) monthly compound interest (`A = P(1 + r/12)^n`), updates `portfolio.py`, and re-runs on `samples/` -> outputs v2 totals.
- **Narration (~35s):**
  > "I built Octopus, a Python CLI coding harness using Typer, Rich, and direct HTTP calls to OpenRouter—no agent frameworks. Here at launch you can see the Octopus banner and the active model, DeepSeek v4 Flash. In Milestone 1, the harness only supports single-file generation via a structured JSON reply. With one request, Octopus generates `portfolio.py`, previews it, and writes it safely inside the workspace. Running it on our sample inputs gives $5,000.00—40% stocks and 60% crypto. A follow-up request in the same session adds monthly compound interest for deposits, bringing the portfolio to $15,201.67."
- **Key numbers to say out loud:**
  - v1 result: **$5,000.00** total (**40.00%** stocks, **60.00%** crypto; 10 AAPL @ $200 + 0.05 BTC @ $60,000).
  - v2 result: **$15,201.67** total (**13.16%** stocks, **19.73%** crypto, **67.11%** deposits; Pikadon $10,000 at 4% for 6 months = **$10,201.67**).
  - M1 whole-file baseline: **~850–1,850 output tokens**, **3–6 s** per call, **~$0.0003–0.0005** per call.
  - M1 test suite: **108 tests passing** on Linux (3 symlink tests skipped on Windows).

---

## Moment 2 — M2: Diff Mode, Whole-File vs Diff Comparison & Bad Patch Safety

- **Required moment:** Diff for a follow-up change + whole-file vs diff results (output size, time). Bad patch -> file stays intact.
- **Status:** M2 finished and tagged `m2` (commit `Mark M2 done`, **214 passed, 4 skipped** on Windows); M3 (native tool calls, call limit, Respan traces) starting next after push.
- **Clips:**
  - `m2 compare and diff.mp4` (130 MB — combined recording showing both `octopus compare` and `/mode diff` preview/confirmation).
  - Optional / to-confirm: `m2-01-compare-table.png` (not seen as a separate file in `video-assets/` yet; table is in `m2 compare and diff.mp4`).
  - Optional / to-confirm: `m2-03-bad-patch.mp4` (not seen as a separate file in `video-assets/` yet) — run `.venv\Scripts\python acceptance\demo_bad_patch.py` (no API cost) to show two non-matching diffs rejected (`hunk 2 does not match the file`, then `hunk 1 does not match the file`) with dim snippets and `sha256 before = after` (`75f4be82d826`, `File unchanged: yes`).
- **What is on screen:**
  1. Switching to `/mode diff portfolio.py` (showing `octopus[diff]>` prompt) and requesting a follow-up edit.
  2. Unified diff preview + `[y/N]` confirmation prompt.
  3. `octopus compare` running the exact same request on two isolated temp copies of the workspace (whole-file vs diff) and running an external check script on each, printing the Rich comparison table.
  4. A failed/stale patch attempt where the all-or-nothing patch engine (`patching.py`) or SHA-256 stale check (`diff_edit.py`) rejects the edit and leaves the file untouched.
- **Narration (~35s):**
  > "Rewriting an entire file for a small edit wastes tokens and risks accidental changes. In Milestone 2, I added unified-diff mode: the model returns only a patch, Octopus previews it, asks for confirmation, and verifies a SHA-256 hash so stale edits are rejected. Using `octopus compare`, I ran the exact same change on two isolated workspace copies—whole-file versus diff—and verified both with an external check script. Both applied and passed in one call: whole-file used 1,125 output tokens in 3.56 seconds for $0.000334, while diff used 378 output tokens in 2.64 seconds for $0.000101—roughly three times fewer tokens and 3.3 times cheaper. And when a patch doesn't match or the file changed underneath, the all-or-nothing engine aborts and leaves the file completely intact."
- **Key numbers to say out loud:**
  - Baseline whole-file (M1): **~850–1,850 output tokens**, **3–6 s**, **~$0.0003–0.0005** per call.
  - Real `octopus compare` (DeepSeek v4 Flash, `'add a Largest holding line'`, 1 call each, both applied & passed check):
    - Output tokens: **1,125** (whole) vs **378** (diff) — **~3x fewer**.
    - Elapsed: **3.56 s** (whole) vs **2.64 s** (diff).
    - Cost: **$0.000334** (whole) vs **$0.000101** (diff) — **~3.3x cheaper**.
  - M2 final harness tests (tag `m2`): **214 passed, 4 skipped** on Windows.
  - Bad-patch demo (`python acceptance\demo_bad_patch.py`, no API cost): `hunk 2 does not match the file` then `hunk 1 does not match the file`, SHA-256 before = after (**`75f4be82d826`**), `File unchanged: yes`.
  - Real diff-mode failure before Task 4d (DeepSeek v4 Flash): failed twice (missing `--- ` header, then wrong hunk header counts; **1,451/93 tokens**, **$0.000141**) and left `portfolio.py` untouched — genuine "bad patch leaves file intact" moment.
  - Lessons for the video:
    1. Fakes in tests hid a `compare` default-client wiring bug (`AttributeError: 'function' object has no attribute 'chat'`, 0 calls, $0 spent) until the first real run.
    2. LLMs miscount hunk headers, so Task 4d derives counts from the hunk body, accepts replies starting at `@@`, and prints the rejected reply (12 dim lines) while keeping all-or-nothing content matching.

---

## Moment 3 — M3 & M4: Unit Test Failure, Repair Loop & Pass Count

- **Required moment:** One unit test explained. Bug makes it fail -> harness runs tests, fixes, reruns. Show command, failure message sent to model, patch, pass count.
- **Clips:**
  - `m3-02-agent-run.mp4` — M3 complete (`m3` tag, `Mark M3 done`, **284 passed, 4 skipped** on Windows): real DeepSeek v4 Flash `/mode agent` run reading `portfolio.py`, patching it, and outputting `Holdings: 3` on `samples/`.
  - `TODO: record m4-01-repair-run.mp4` — run Octopus on a buggy function with a unit test, show the test command, the failure message sent back to the model, the generated patch, and the final passing test count.
  - `TODO: record m4-02-respan-test-run.png` — screenshot of the real Respan UI showing the `harness test run` span under the model call that made the edit, and the root span's `Verification:` line. Not recorded yet.
- **What is on screen:**
  - M3 Task 1–4 (`39bdbec`, `b130620`, `b87896d`, `Add Respan traces for agent runs`, tagged `m3`, **284 passed, 4 skipped** on Windows): `tools.py` exposes `read_file` and `apply_diff` with strict validation, workspace-only paths, secrets/`.git`/`.venv` refused, 20,000-char read cap, per-run SHA-256 "read first" stale check, user confirmation, and all-or-nothing patching; `agent.py` runs the tool loop; REPL `/mode agent` runs with the request alone, `/edits ask|auto` (or `--auto-edits`) toggles `[y/N]` approval vs automatic workspace-only edits (`octopus[agent]>` / `octopus[agent:auto]>`), and Ctrl+C cancels a run without exiting the session.
  - M4 Task 1 (`caabb4a`, `Add isolated Docker test runner`, **304 passed, 4 skipped** on Windows, incl. 3 real container tests): `testrunner.py` runs `pytest` in a disposable Docker container (no network, no host env/secrets, workspace copy without `.env`/`.git`, memory/CPU/process limits, visible timeout) via `octopus sandbox-build` and `octopus test`. Hand-checked: failing test prints name + error (`'math is broken'`), infinite loop -> `timeout` / `UNVERIFIED` at 8 s, empty `demo/` -> `no_tests`.
  - M4 Task 2 (`116efbd`, `Add automatic test verification to agent runs`, **330 passed, 4 skipped** on Windows): the model gets a `run_tests` tool, the harness automatically reruns the full suite after every edit, tests/config are read-only during repair, and the run ends with `Verification: verified|failing|NOT verified`. End-to-end check with scripted model + real Docker: failing test -> attempt to edit the test refused -> program fixed -> rerun 1 passed -> `verified`. Review bug fixed: `format_report` truncation previously hid the failing test name/error when pytest output was long; now only `Test output:` is capped to the last 20 lines.
  - M4 Task 3 (`8a773f0`, `Trace automatic test runs and add /test command`, **339 passed, 4 skipped** on Windows): `/test` in the REPL runs the configured suite with no model call and no history change; automatic reruns notify observers and appear in Respan as a `harness test run` child span under the model call that made the edit, with redacted output capped at 2,000 characters that keeps failure details; the root span carries the final `Verification:` line. The `run_tests()` event label was fixed. Not yet seen in the real Respan UI. One Docker integration test timed out once and passed on rerun.
  - M4 Task 4 (`e00b1bb`, `Add portfolio demo unit tests`): `demo/tests/test_portfolio.py` holds 5 test functions covering 7 cases with expected values computed by hand — full-month date boundaries, deposit values for 6, 12 and 0 months, stock/crypto totals and percentages, a mixed portfolio, and latest-price-date selection. `octopus test -w demo` reports **7 passed**. On a temporary copy, the planted bug `end.day <= start.day` in `months_between` gave **4 failed, 3 passed**: `assert 5 == 6` and a deposit of **$10167.78 instead of $10201.67**. The real `demo/portfolio.py` was left unchanged and the copy deleted. The tests were written by Constructor, a coding agent, with the developer's approval, as an exception limited to `demo/tests/`; harness suite still **339 passed, 4 skipped**.
  - `TODO`: fill in the real repair-run numbers and the Respan screenshot after M4 Task 5 is done.
- **Narration (~30s):**
  > "TODO: draft narration once M3 and M4 are implemented."
- **Key numbers to say out loud:**
  - M4 Task 2 harness tests: **330 passed, 4 skipped** on Windows; scripted model + real Docker end-to-end check: 1 failing test -> test-edit refused -> program fixed -> rerun 1 passed -> `verified`.
  - M4 Task 3 harness tests: **339 passed, 4 skipped** on Windows; `/test` runs the suite with 0 model calls; automatic rerun appears as a `harness test run` span under the editing model call.
  - M4 Task 4 demo tests: `octopus test -w demo` -> **7 passed** (5 test functions, 7 cases); with the planted `<=` bug on a temp copy: **4 failed, 3 passed** (`assert 5 == 6`; deposit **$10167.78** vs **$10201.67**).
  - `TODO`: repair iterations and final pass count for the real repair run on `demo/` once M4 Task 5 is done.

---

## Moment 4 — M3 & M5: Multi-File Request & Respan Trace

- **Required moment:** Multi-file request: Respan trace, a search result the model used, changes in both files, run the program.
- **Clips:**
  - `m3-03-respan-trace.png` — Respan Tree view screenshot for trace `867085a` showing `octopus agent run` -> `chat` spans -> child `tool read_file` and `tool apply_diff` spans.
  - `TODO: record m5_multifile_respan.mp4` — show Respan trace, tool search result used by the model, edits across multiple files, and running the updated program.
- **What is on screen:**
  - M3 Task 4 (`Add Respan traces for agent runs`, verified against the real Respan endpoint): each agent run sends one trace straight to Respan's OTLP endpoint with its own key (OpenRouter stays direct): root span `octopus agent run`, a `chat` span per model call (model, tokens), and a `tool` span as child of the requesting model call, with secrets/`sk-` tokens redacted, 10 s timeout, and a failed send never stopping the run. Free `octopus trace-check` verifies key + endpoint without a model call.
  - `TODO`: fill in multi-file search/edits after M5 (multi-file tools) is built.
- **Narration (~30s):**
  > "TODO: draft narration once M5 is implemented (include M3 Respan trace `867085a`: 14.7 s total, first `chat` 2.57 s -> `tool read_file` 1 ms, second `chat` -> `tool apply_diff`, final `chat` 1.05 s; note the 9.5 s on `apply_diff` is the user's `y/N` confirmation wait, not model time)."
- **Key numbers to say out loud:**
  - Real Respan trace `867085a`: **14.7 s** total; first `chat` **2.57 s** -> `tool read_file` (`portfolio.py`, **1 ms**); second `chat` -> `tool apply_diff` **9.5 s** (includes user `y/N` confirmation wait—do not present as model time); final `chat` **1.05 s**.
  - `TODO`: files searched/edited and program output after M5 is built.

---

## Moment 5 — M6: Grep vs Embedding Search

- **Required moment:** `grep` vs embedding results for one question: which helped, hit counts, lookup time. Edit code, repeat search, updated result.
- **Clips:**
  - `TODO: record m6_grep_vs_embedding.mp4` — side-by-side query with grep and embedding search, hit counts, lookup times, then edit code and re-run to show updated result.
- **What is on screen:**
  - `TODO`: fill in after M6 is built.
- **Narration (~30s):**
  > "TODO: draft narration once M6 is implemented."
- **Key numbers to say out loud:**
  - `TODO`: hit counts and lookup time (ms) for grep vs embeddings before and after edit.

---

## Moment 6 — M7: Acceptance Test, Model Comparison, Call Limit & Own Feature

- **Required moment:** Acceptance test explained, two model rows, which version you'd use and why. Stop at low call limit (count + reason visible). Own feature on a real task.
- **Clips:**
  - `TODO: record m7_acceptance_and_models.mp4` — acceptance test + two-model comparison (`deepseek/deepseek-v4-flash` vs `qwen/qwen3-coder-30b-a3b-instruct`).
  - `m3-01-low-call-limit.mp4` — `--max-calls 2` stop with count and reason visible.
  - `TODO: record m7_own_feature.mp4` — own feature demonstrated on a real task.
- **What is on screen:**
  - Low call-limit stop (built in M3 Task 2–3 `agent.py`/`repl.py`, `b130620`, `b87896d`): in `/mode agent`, `--max-calls` applies per agent run, stops BEFORE executing tools requested on the last allowed call (never makes call `limit + 1`), prints one line per tool call, then `Limit: N | Calls: k | Stopped: finished|call limit reached|model error: ...` and `Tokens in/out | Elapsed | Cost`. Also shows the `/edits ask|auto` (`octopus[agent]>` vs `octopus[agent:auto]>`) choice.
  - `TODO`: fill in acceptance test, two-model comparison, and own feature after M7 is built.
- **Narration (~35s):**
  > "TODO: draft narration once M7 is implemented."
- **Key numbers to say out loud:**
  - `TODO`: acceptance pass/fail, tokens/time/cost for both models, call-limit count.
