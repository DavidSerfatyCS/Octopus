# AGENTS.md — rules for any coding agent working on Octopus

Octopus is a Python CLI coding harness (a small "own Claude Code") built for
Assignment 2, Exercise 1. The developer is learning: work in small, reviewable
steps and explain your choices.

## Repository layout
- `harness/` — Octopus source code (CLI, OpenRouter client, tool loop, tools, test runner). This is where you work.
- `demo/` — the workspace that **Octopus's model** edits at runtime. Do NOT create or edit files here by hand.
- `acceptance/` — acceptance tests kept outside the workspace. Do not touch unless the task says so.
- `docs/` — progress and video notes. Do not edit unless the task says so.

## Hard rules
1. One task per request. Do only what the task asks. If something else looks needed, list it at the end instead of doing it.
2. Before writing code, reply with a short plan: files you will touch, functions you will add, libraries you will use and why. Then implement.
3. Octopus must implement the model requests, the tool loop and the test runner itself. Libraries are fine for individual jobs (CLI, HTTP, diff parsing, embeddings, terminal output).
4. Call OpenRouter directly over HTTP (`/chat/completions`). No agent frameworks (LangChain, etc.).
5. Secrets only from environment variables (`.env` via python-dotenv). Never print, log, commit or hard-code keys. Never send them to traces.
6. Every file operation made by Octopus's tools must stay inside the workspace folder. Resolve paths and reject anything outside it.
7. English names, comments, docstrings and CLI text.
8. Python 3.11+, type hints, small functions, clear error messages. No dead code.
9. Add or update dependencies in `harness/pyproject.toml` when you add a library.
10. Finish every task with: what changed, how to run it, how to verify it, and a suggested commit message. Do not commit.

## Settings (from .env)
- `OPENROUTER_API_KEY`, `OPENROUTER_BASE_URL`
- `RESPAN_API_KEY`
- `OCTOPUS_MODEL` (default `deepseek/deepseek-v4-flash`)
- `OCTOPUS_MAX_MODEL_CALLS`, `OCTOPUS_TEST_TIMEOUT_SECONDS`
