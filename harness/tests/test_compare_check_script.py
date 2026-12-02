"""Tests for the acceptance check script used by ``octopus compare``."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "acceptance"
    / "compare_largest_holding.py"
)

GOOD_OUTPUT = (
    "STOCK AAPL: $2000.00\n"
    "CRYPTO BTC: $3000.00\n"
    "DEPOSIT Pikadon 1: $10201.67\n"
    "\n"
    "Total portfolio value: $15201.67\n"
    "\n"
    "Category percentages:\n"
    "  Stocks: 13.16%\n"
    "  Crypto: 19.73%\n"
    "  Deposits: 67.11%\n"
    "Largest holding: Pikadon 1 $10201.67\n"
)
LARGEST_HOLDING = "Largest holding: Pikadon 1 $10201.67\n"


def write_program(copy_dir: Path, body: str) -> Path:
    """Write a fake portfolio.py into the copy folder."""
    copy_dir.mkdir()
    program = copy_dir / "portfolio.py"
    program.write_text(body, encoding="utf-8")
    return program


def write_printer(copy_dir: Path, output: str) -> Path:
    """Write a fake program that prints exactly ``output``."""
    return write_program(
        copy_dir,
        f"OUTPUT = {output!r}\nprint(OUTPUT, end='')\n",
    )


def run_check(
    copy_dir: Path | None, cwd: Path
) -> subprocess.CompletedProcess[str]:
    """Run the check script from an unrelated working directory."""
    arguments = [sys.executable, str(SCRIPT)]
    if copy_dir is not None:
        arguments.append(str(copy_dir))
    return subprocess.run(
        arguments,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def test_correct_output_passes(tmp_path):
    copy_dir = tmp_path / "copy"
    write_printer(copy_dir, GOOD_OUTPUT)

    result = run_check(copy_dir, cwd=tmp_path)

    assert result.returncode == 0
    assert result.stdout.strip() == "OK"
    assert result.stderr == ""


def test_missing_largest_holding_line_fails(tmp_path):
    copy_dir = tmp_path / "copy"
    write_printer(copy_dir, GOOD_OUTPUT.replace(LARGEST_HOLDING, ""))

    result = run_check(copy_dir, cwd=tmp_path)

    assert result.returncode == 1
    assert "Largest holding: Pikadon 1 $10201.67" in result.stderr


def test_regressed_total_fails(tmp_path):
    copy_dir = tmp_path / "copy"
    regressed = GOOD_OUTPUT.replace(
        "Total portfolio value: $15201.67",
        "Total portfolio value: $15200.00",
    )
    write_printer(copy_dir, regressed)

    result = run_check(copy_dir, cwd=tmp_path)

    assert result.returncode == 1
    assert "Total portfolio value: $15201.67" in result.stderr


def test_crashing_program_fails(tmp_path):
    copy_dir = tmp_path / "copy"
    write_program(copy_dir, "raise RuntimeError('boom')\n")

    result = run_check(copy_dir, cwd=tmp_path)

    assert result.returncode == 1
    assert "portfolio.py failed" in result.stderr


def test_missing_argument_is_a_usage_error(tmp_path):
    result = run_check(None, cwd=tmp_path)

    assert result.returncode == 2
    assert "usage: compare_largest_holding.py" in result.stderr


def test_missing_program_is_a_usage_error(tmp_path):
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()

    result = run_check(copy_dir, cwd=tmp_path)

    assert result.returncode == 2
    assert "portfolio.py not found" in result.stderr
