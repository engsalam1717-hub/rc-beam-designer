from __future__ import annotations

from pathlib import Path


def default_output_dir() -> Path:
    """A folder the user can write to, wherever the app was started from."""
    documents = Path.home() / "Documents"
    return (documents if documents.is_dir() else Path.home()) / "RC Beam Designer"


def icon_path() -> Path:
    return Path(__file__).resolve().parents[1] / "assets" / "logo.ico"
