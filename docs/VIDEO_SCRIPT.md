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

- **Required moment:** Explain one unit test, show the planted bug failing, the test command and failure sent to the model, its patch, and the passing rerun.
- **Clips:**
  - `m4-01-repair-run.mp4` (80 s) — real DeepSeek v4 Flash repair run, including initial failures, tool calls, one-line patch, successful rerun, and verification.
  - `m4-02-respan-test-run.png` — cropped Respan Tree screenshot for trace `322b216`; shows `tool run_tests`, two `tool read_file` calls, `tool apply_diff`, and `harness test run`. Use this cropped file only; never use `m4 respan*.png`.
  - `TODO: record m4-03-unit-test.png` — show `test_deposit_growth_matches_hand_computed_month_values` in `demo/tests/test_portfolio.py`, then explain the hand-computed six-month result. Command: `notepad demo	ests	est_portfolio.py`, lines 59-85.
- **What is on screen:** The test checks that $10,000 at 4% annual interest for six full months becomes $10,201.67. The planted `end.day <= start.day` bug counts only five months and produces $10,167.78. The first attempt started Octopus at the repository root, so the repository tests could not run and no edits were made. The corrected run uses `octopus -w demo --max-calls 8`; `/test` shows 3 passed and 4 failed, then the agent calls `run_tests`, reads two files, changes `<=` back to `<`, and the harness reruns all 7 tests successfully. The run ends with `Verification: verified`.
- **Narration (~30s):**
  > “The portfolio example has seven tests with hand-computed values, written by a coding agent with my approval. This one checks a $10,000 deposit at four percent over six full months, which should grow to $10,201.67. I planted a boundary bug that counted one month too few, and four tests failed. I started the repair in the demo workspace, so Octopus could run the right tests. DeepSeek used the test results, read the program and test file, and changed one comparison from less-than-or-equal back to less-than. The harness reran the suite: all seven passed, and verification was marked successful.”
- **Key numbers to say out loud:** 7 tests; planted bug: 4 failed, 3 passed; repair run: limit 8, 4 model calls, 16,659 input / 609 output tokens, 16.47 s, $0.000872; rerun 7 passed; trace `322b216`.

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
