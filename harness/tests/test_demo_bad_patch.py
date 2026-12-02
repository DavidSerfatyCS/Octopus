"""Subprocess check for the no-cost rejected-patch demo."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_demo_bad_patch_runs_outside_repo_and_keeps_demo_bytes(tmp_path):
    repo_root = Path(__file__).resolve().parents[2]
    demo_file = repo_root / "demo" / "portfolio.py"
    script = repo_root / "acceptance" / "demo_bad_patch.py"
    before = demo_file.read_bytes()

    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "File unchanged: yes" in result.stdout
    assert "Outcome status: failed" in result.stdout
    assert demo_file.read_bytes() == before
