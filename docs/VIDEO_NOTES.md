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
