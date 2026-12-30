"""Runs every check_*.py on its own, because each one starts its own window or simulated ETABS."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

CHECKS = sorted(Path(__file__).parent.glob("check_*.py"))


@pytest.mark.parametrize("script", CHECKS, ids=lambda p: p.stem)
def test_check(script: Path) -> None:
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]


@pytest.mark.skipif(not os.environ.get("RC_BEAM_REFERENCE"), reason="RC_BEAM_REFERENCE is not set to a folder with a reference")
def test_reference() -> None:
    """The beams of a real project give the same results as when its reference was saved."""
    tool = Path(__file__).with_name("reference.py")
    done = subprocess.run([sys.executable, str(tool), "compare", os.environ["RC_BEAM_REFERENCE"]], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout[-6000:] + done.stderr[-3000:]
