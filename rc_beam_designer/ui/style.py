from __future__ import annotations

from PySide6.QtGui import QColor

STATUS_COLORS = {"PASS": "#1B8A4B", "REVIEW": "#B86E00", "FAIL": "#C62828"}
STATUS_MEANING = {
    "PASS": "All checks satisfied",
    "REVIEW": "Strong enough, but a detailing check needs attention",
    "FAIL": "Not strong enough",
}


def status_color(status: str) -> QColor:
    return QColor(STATUS_COLORS[status])

SPARE_BELOW = 0.5
RATIO_COLORS = {"over": "#C62828", "ok": "#1B8A4B", "spare": "#2F6DB5", "none": "#777777"}
RATIO_MEANING = {
    "over": "Needed is more than capacity",
    "ok": "Capacity is enough",
    "spare": f"Less than {SPARE_BELOW:.0%} of the capacity is used",
}


def ratio_level(ratio: float) -> str:
    if ratio <= 0:
        return "none"
    return "over" if ratio > 1 else "spare" if ratio < SPARE_BELOW else "ok"
