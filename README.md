# Octopus

A Python command-line coding harness. A developer opens it in a project folder,
chooses a model and describes a change. Octopus edits the files, runs the unit
tests and prints the results in the terminal.

## Layout

- `harness/` – the Octopus CLI (model requests, tool loop, tools, test runner)
- `demo/` – the workspace: the only folder the model's tools can read, change or index
- `acceptance/` – acceptance tests kept outside the workspace (milestone 7)

## Setup

1. Copy `.env.example` to `.env` and fill in your keys.
2. Install dependencies (to be added).
