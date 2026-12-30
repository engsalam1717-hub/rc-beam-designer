from __future__ import annotations

import logging
import tempfile
from pathlib import Path

LOG_FILE = Path(tempfile.gettempdir()) / "RCBeamDesigner.log"


def setup_logging(level: str = "INFO") -> None:
    """Log to a file as well: the packaged app has no console."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(LOG_FILE, mode="w", encoding="utf-8")],
    )
