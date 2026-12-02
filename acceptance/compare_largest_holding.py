"""Independent check script for the ``octopus compare`` demo.

Run it as ``python acceptance/compare_largest_holding.py <copy_dir>``. It runs
the portfolio program inside the given workspace copy with the repository
samples and requires both the old correct output and the new "Largest holding"
line, so a mode that breaks the program or skips the new line fails.

Exit codes: 0 = pass (prints ``OK``), 1 = the program or its output is wrong,
2 = the check itself cannot run (usage or missing files).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import NoReturn

TIMEOUT_SECONDS = 30
PROGRAM_NAME = "portfolio.py"
USAGE = "usage: compare_largest_holding.py <copy_dir>"

EXPECTED_LINES = (
    "STOCK AAPL: $2000.00",
    "CRYPTO BTC: $3000.00",
    "DEPOSIT Pikadon 1: $10201.67",
    "Total portfolio value: $15201.67",
    "Stocks: 13.16%",
    "Crypto: 19.73%",
    "Deposits: 67.11%",
    "Largest holding: Pikadon 1 $10201.67",
)


def _fail(message: str, code: int = 1) -> NoReturn:
    """Print one short reason line on stderr and stop with ``code``."""
    print(message, file=sys.stderr)
    raise SystemExit(code)


def _samples_dir() -> Path:
    """Return the repository samples folder, found from this script's location."""
    return Path(__file__).resolve().parent.parent / "samples"


def _run_program(copy_dir: Path, samples: Path) -> str:
    """Run the portfolio program in the copy and return its standard output."""
    try:
        completed = subprocess.run(
            [
                sys.executable,
                str(copy_dir / PROGRAM_NAME),
                str(samples / "portfolio.json"),
                str(samples / "prices.csv"),
            ],
            cwd=copy_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        _fail(f"{PROGRAM_NAME} did not finish within {TIMEOUT_SECONDS} seconds")
    except OSError as exc:
        _fail(f"could not run {PROGRAM_NAME}: {exc}")

    if completed.returncode != 0:
        detail = completed.stderr.strip().splitlines()
        reason = detail[-1] if detail else f"exit code {completed.returncode}"
        _fail(f"{PROGRAM_NAME} failed: {reason}")
    return completed.stdout


def _first_missing_line(output: str) -> str | None:
    """Return the first required line the program did not print."""
    lines = {line.strip() for line in output.splitlines()}
    for expected in EXPECTED_LINES:
        if expected not in lines:
            return expected
    return None


def main(argv: list[str]) -> int:
    """Run the program on the given copy and judge its output."""
    if len(argv) != 2:
        _fail(USAGE, 2)

    copy_dir = Path(argv[1]).resolve()
    if not (copy_dir / PROGRAM_NAME).is_file():
        _fail(f"{PROGRAM_NAME} not found in {copy_dir}", 2)

    samples = _samples_dir()
    if not samples.is_dir():
        _fail(f"samples folder not found: {samples}", 2)

    missing = _first_missing_line(_run_program(copy_dir, samples))
    if missing is not None:
        _fail(f"missing expected line: {missing}")

    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
