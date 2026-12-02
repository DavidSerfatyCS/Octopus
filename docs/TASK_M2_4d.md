# Task prompt — M2 Task 4d: tolerate the two most common LLM diff mistakes

## Task
Make the patch parser tolerant of (1) wrong hunk-header counts and (2) a reply that starts at `@@` with no `---`/`+++` headers, and show the user a short snippet of a rejected reply.

## Context
- Read `AGENTS.md` first. Only work in `harness/`.
- First real diff run (DeepSeek v4 Flash, `/mode diff portfolio.py`, request: print a "Largest holding" line) failed twice: first reply "missing a '--- ' header", correction reply "hunk 1 has more lines than its header counts". Tokens in/out 1451/93, $0.000141. The model's idea was probably fine; LLMs routinely get `@@ -a,b +c,d @@` counts and headers wrong. The user cannot see what the model sent, so the failure is hard to judge.
- Relevant code: `harness/octopus/patching.py` (`_parse_diff`, `_parse_hunk`, `apply_unified_diff`, errors `PatchError`), `harness/octopus/diff_edit.py` (`parse_diff_reply`, `_apply_reply`, the "Model reply rejected" messages around lines 227-244), `harness/octopus/prompts.py`.
- The patch engine must stay all-or-nothing and must still locate each hunk by matching its context/removed lines against the file (exact match at the stated line, else unique match). Safety must not drop: the file is only changed when every hunk matches.

## Goal
A diff whose body is well-formed but whose header counts are wrong, or that has no file headers, is applied (if it matches the file); a diff that is truly malformed or does not match is still rejected, and the user sees what was rejected.

## Requirements
1. Hunk counts: when the header counts disagree with the real body, derive the old/new line counts from the body lines themselves (lines starting with ` `, `-`, `+`, plus the existing blank-line-as-context rule). A hunk body ends at the next `@@` line, a `--- `/`+++ ` header line that starts a new file section, or the end of the reply. Keep today's behaviour when counts are correct. Lines that start with something other than ` `, `-`, `+`, `\` (and are not blank) still raise `PatchError`.
2. Missing headers: if the reply, after fence stripping and leading blank lines, begins with `@@`, treat it as a diff for the current file (the file is already known). Headers that are present must still name the expected file (existing check).
3. Hunk start line in the header stays a hint only as today (exact match at stated line, else unique match, else error). Still error on 0 matches or an ambiguous match.
4. On a rejected reply (both the first rejection and the one after the correction retry) print, under the red reason line, the first 12 lines of the rejected reply in dim text (truncate long lines to 100 chars, add `...` if the reply is longer). Never print anything from `.env` or keys (the reply is model output only). Do not change what is sent to the model besides keeping the correction prompt.
5. Update `DIFF_SYSTEM_PROMPT`? No. Do not change prompts.
6. Tests (`FakeChatClient`, `tmp_path`, no network): wrong counts too high, too low, header missing → applied; a hunk that does not match the file still fails and the file is byte-identical; garbage line inside a hunk → rejected; the correction retry path still works; the rejected-reply snippet is printed (assert on captured output, including truncation of >12 lines). Existing tests must pass; adjust only tests whose expectation encoded the old strict behaviour and say which.

## Out of scope
Real OpenRouter calls, changing `compare`, the REPL, prompts, `demo/`, `samples/`, `docs/`, new dependencies.

## Before you write code, answer briefly
1. Which functions in `patching.py` and `diff_edit.py` change and how?
2. How do you decide where a hunk body ends without the counts, and what ambiguities appear (blank lines, trailing context, a `---` line that is a removed line starting with `-- `)?
3. Which existing tests encode the strict behaviour?
4. How do you keep the all-or-nothing guarantee and never write a partially matched patch?

## Done when
`.venv\Scripts\python -m pytest harness` green (203 passed + new, 4 skipped on Windows).

## Report
What changed, how to run, how to verify, anything noticed but not done, suggested commit message. Do not commit.
