# Video notes (Exercise 1)

Log every screenshot or clip here. Files go in `C:\Users\david\OneDrive - Reichman University\CS-David_Dell\Semester E\Advance Systems\HW\Assigment 2 NEW\video-assets\`.
Later these feed a NotebookLM prompt for the video.

| # | Milestone | File name | What it shows | Key numbers / notes |
|---|-----------|-----------|---------------|---------------------|
| 1 | M1 | `1 . M1 recording Symbol expected error .mp4` | First attempt: model guessed the JSON format (no file access in M1) | Optional; motivates tools in M3 |
| 2 | M1 | `2. M1 After solving the output error .mp4` | Fix via follow-up request | Optional |
| 3 | M1 | `m1 Final use this. .mp4` | Clean run: banner + model, create portfolio.py, run v1, follow-up adds deposits | v1: $5,000.00, 40/60. v2: $15,201.67, 13.16/19.73/67.11 |

## Required video moments (from the assignment)
1. Launch: harness name + model choice visible. Early commit: one request producing one file, run on your input.
2. Diff for a follow-up change + whole-file vs diff results (output size, time). Bad patch → file stays intact.
3. One unit test explained. Bug makes it fail → harness runs tests, fixes, reruns. Show command, failure message sent to model, patch, pass count.
4. Multi-file request: Respan trace, a search result the model used, changes in both files, run the program.
5. grep vs embedding results for one question: which helped, hit counts, lookup time. Edit code, repeat search, updated result.
6. Acceptance test explained, two model rows, which version you'd use and why. Stop at low call limit (count + reason visible). Own feature on a real task.

## Pending M2 clips (Task 5) — folder: video-assets\
| # | Milestone | File name | What must be visible | Commands |
|---|-----------|-----------|----------------------|----------|
| 4 | M2 | `video-assets/m2-01-compare-table.png` (screenshot received; mp4 optional) | Real `octopus compare` run: the request, the diff preview, the final table whole vs diff (Edit, Check, output tokens, elapsed, cost, calls) | `cd C:\Users\david\playground\Octopus`, `.venv\Scripts\activate`, then `octopus compare --workspace demo --file portfolio.py --check acceptance\compare_largest_holding.py 'After the total, print one final line in the format: Largest holding: NAME $VALUE (value with 2 decimals, no thousands separator). NAME is the single holding with the highest value, using the same names as the existing output lines (ticker, symbol or deposit name).'` |
| 5 | M2 | `video-assets/m2-02-diff-preview.mp4` | REPL in diff mode: `/mode diff portfolio.py`, the same request, colored diff preview, answer `y`, file changed, then run `python demo\portfolio.py samples\portfolio.json samples\prices.csv` showing the new line | `octopus -w demo`, `/mode diff portfolio.py`, same request text, `y`, `/exit`; afterwards run `git restore demo/portfolio.py` to keep the baseline |
| 6 | M2 | `video-assets/m2-03-bad-patch.mp4` | A patch that does not apply is rejected and the file stays byte-identical | `.venv\Scripts\python acceptance\demo_bad_patch.py` (no API cost; shows two rejected patches, sha256 before = after, `File unchanged: yes`) |

### Real numbers (M2 compare, DeepSeek v4 Flash, same request on both modes)
| Metric | whole | diff |
|---|---|---|
| Edit | applied | applied |
| Check | pass | pass |
| Output tokens | 1125 | 378 |
| Elapsed | 3.56 s | 2.64 s |
| Cost | $0.000334 | $0.000101 |
| Calls | 1 | 1 |

Earlier real diff-mode attempt (before Task 4d): rejected twice (missing '--- ' header, then wrong hunk counts), 1451/93 tokens, $0.000141, file left intact. Fixed by deriving hunk counts from the body.

### Files actually present in video-assets (M2)
- `m2 compare and diff.mp4` — Amo's recording (compare + diff). No separate `m2-01-compare-table.png` or `m2-03-bad-patch.mp4` seen on 2026-12-02: if they were recorded elsewhere, move them here; otherwise the bad-patch moment is `python acceptance\demo_bad_patch.py`.

## Pending M3 clips (Task 5)
| # | Milestone | File name | What must be visible | Commands |
|---|-----------|-----------|----------------------|----------|
| 7 | M3 | `video-assets/m3-01-low-call-limit.mp4` | Agent mode with `--max-calls 2`: tool call lines (`read_file`), the run stopped by the limit, summary `Limit: 2 | Calls: 2 | Stopped: call limit reached` | `octopus -w demo --max-calls 2`, `/mode agent`, request below, `/exit` |
| 8 | M3 | `video-assets/m3-02-agent-run.mp4` | Real agent run in ask mode: `read_file`, `apply_diff` preview, `y`, final summary with calls/tokens/cost, then the changed program output | `octopus -w demo`, `/mode agent`, request, `y`, `/exit`, run program, `git restore demo/portfolio.py` |
| 9 | M3 | `video-assets/m3-03-respan-trace.png` | Respan dashboard: the trace id printed by Octopus, root span, model-call spans and the tool span under its model call | Open the Respan UI (own free account) and find the trace id |
Request used: `In portfolio.py, after the category percentages, print one final line in the format: Holdings: N where N is the number of stocks, crypto and deposits in the input.` Expected for the samples: `Holdings: 3`.

### M3 media received
- `m3-01-low-call-limit.mp4`, `m3-02-agent-run.mp4`, `m3-03-respan-trace.png` (cropped to remove browser bookmarks and tabs). Trace 867085a: root 14.7 s; chat 2.57 s -> tool read_file (path portfolio.py, 1 ms); chat -> tool apply_diff (9.51 s, includes approval wait, inferred); final chat 1.05 s. Crop or blur the browser bar if the dashboard also appears in a clip.

## Pending M4 media (Task 5)
| # | Milestone | File name | What must be visible | Commands |
|---|-----------|-----------|----------------------|----------|
| 10 | M4 | `video-assets/m4-01-repair-run.mp4` | One explained unit test; planted bug; `/test` shows failures (7 tests, 4 fail); agent run: `run_tests()`, command + failure message, patch preview, `y`, harness rerun `Passed: 7`, `Verification: verified`, test timeout visible | plant bug (PowerShell replace of `if end.day < start.day:` with `<=`), `octopus -w demo --max-calls 8`, `/test`, `/mode agent`, request, `y`, `/exit`, `git status -sb`, `git restore demo/portfolio.py` |
| 11 | M4 | `video-assets/m4-02-respan-test-run.png` | Respan Tree view: `tool run_tests` and `harness test run` under their model calls; crop the browser bookmarks bar | Respan UI, trace id printed by Octopus |
Request used: `Run the tests first, then fix the bug in the program so that all tests pass.`

### M4 media received
- `m4-01-repair-run.mp4` (80 s; frames reviewed): planted bug diff, banner (`demo` workspace, max calls 8), `/test` Passed 3 / Failed 4, `/mode agent`, request, `run_tests()`, two `read_file`, patch preview, `y`, harness rerun Passed 7. Final: `Limit: 8 | Calls: 4 | Stopped: finished`, tokens 16659/609, 16.47 s, $0.000872, `Verification: verified`, Respan trace 322b2166714a8f01b97b60686c0a3556.
- `m4-02-respan-test-run.png`: cropped copy of `m4 respan 2.png` (bookmarks bar removed). Tree view: `tool run_tests`, two `tool read_file`, `tool apply_diff`, `harness test run`. Use only the cropped file; the originals `m4 respan*.png` show the browser bookmarks.
- A first attempt without `-w demo` used the repo root and the tests could not run (13 collection errors, no edits).

### Pending M4 media
| # | Milestone | File name | What must be visible | Commands |
|---|-----------|-----------|----------------------|----------|
| 12 | M4 | `video-assets/m4-03-unit-test.png` | `test_deposit_growth_matches_hand_computed_month_values` with its dates and expected values (needed: the clip does not open a test) | `notepad demo\tests\test_portfolio.py`, lines 59-85 |
