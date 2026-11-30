"""Regression gate for the fixed extract benchmark (local)."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_extract_benchmark_script_passes():
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "extract_benchmark.py")],
        cwd=ROOT,
        env={**dict(**{k: v for k, v in __import__("os").environ.items()}), "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + "\n" + r.stderr
    assert "Gold tasks hit:" in r.stdout
    assert "False owner inventions:  0" in r.stdout
    assert "DOCUMENTED LIMITATIONS" in r.stdout
