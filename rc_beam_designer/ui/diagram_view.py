"""Moment and shear along the beam: needed (filled) against capacity (steps)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from rc_beam_designer.models.beam import BeamModel, BeamResult
from rc_beam_designer.ui.style import RATIO_COLORS

NEEDED = QColor("#1F4E9E")
LEFT, RIGHT, GAP, TITLE, BOTTOM = 12, 12, 10, 18, 8


class DiagramView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.beam: BeamModel | None = None
        self.setMinimumHeight(230)

    def sizeHint(self) -> QSize:
        return QSize(420, 260)

    def set_beam(self, beam: BeamModel | None, result: BeamResult | None = None, limits=None) -> None:
        """limits: from bar_limits."""
        self.beam, self.result, self.limits = beam, result, limits or {}
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor("white"))
        painter.setFont(QFont("Segoe UI", 8))
        if self.beam is None or not self.beam.stations:
            painter.setPen(QColor("#777777"))
            painter.drawText(self.rect(), Qt.AlignCenter, "Select a beam to see needed and capacity")
            return
        zones = list(self.result.zones.values())
        height = (self.height() - 2 * TITLE - GAP - BOTTOM) / 2
        width = self.width() - LEFT - RIGHT
        self._panel(
            painter, QRectF(LEFT, TITLE, width, height), "Moment (kN.m), sagging below", "m3_kN_m", -1,
            [(z.phi_mn_pos_kN_m, z.utilization_flex_pos) for z in zones], self.limits["bot"],
            [(-z.phi_mn_neg_kN_m, z.utilization_flex_neg) for z in zones], self.limits["top"],
        )
        shear = [(z.phi_vn_kN, z.utilization_shear) for z in zones]
        self._panel(
            painter, QRectF(LEFT, 2 * TITLE + GAP + height, width, height), "Shear (kN)", "v2_kN", 1,
            shear, self.limits["ties"], [(-c, u) for c, u in shear], self.limits["ties"],
        )

    def _panel(self, painter, box, title, name, up, high, high_limits, low, low_limits) -> None:
        """up = 1 draws positive values upwards."""
        by_x: dict[float, list[float]] = {}
        for s in self.beam.stations:
            by_x.setdefault(s.station_m, []).append(getattr(s, name))
        xs = sorted(by_x)
        top = max(max(max(v) for v in by_x.values()), *(c for c, _ in high), 1e-6)
        bottom = min(min(min(v) for v in by_x.values()), *(c for c, _ in low), -1e-6)
        span = (xs[-1] - xs[0]) or 1.0

        def at(x: float, value: float) -> QPointF:
            share = (value - bottom) / (top - bottom)
            y = box.bottom() - share * box.height() if up > 0 else box.top() + share * box.height()
            return QPointF(box.left() + (x - xs[0]) / span * box.width(), y)

        painter.setPen(QColor("#444444"))
        painter.drawText(QRectF(box.left(), box.top() - TITLE, box.width(), TITLE), Qt.AlignLeft | Qt.AlignVCenter, title)

        # Needed: filled from the axis to the envelope on each side.
        fill = QColor(NEEDED)
        fill.setAlpha(45)
        for pick in (lambda v: max(max(v), 0.0), lambda v: min(min(v), 0.0)):
            shape = QPolygonF([at(xs[0], 0), *(at(x, pick(by_x[x])) for x in xs), at(xs[-1], 0)])
            painter.setBrush(fill)
            painter.setPen(QPen(NEEDED, 1.2))
            painter.drawPolygon(shape)
        painter.setPen(QPen(QColor("#222222"), 1))
        painter.drawLine(at(xs[0], 0), at(xs[-1], 0))

        # Capacity: one step for each zone, red where it is not enough.
        for side, limits in ((high, high_limits), (low, low_limits)):
            for (a, b), (value, ratio) in zip(limits, side):
                color = QColor(RATIO_COLORS["over" if ratio > 1 else "ok"])
                painter.setPen(QPen(color, 2.4, Qt.SolidLine, Qt.FlatCap))
                start, end = at(a, value), at(b, value)
                painter.drawLine(start, end)
                above = (value > 0) == (up > 0)
                text = QRectF(start.x(), start.y() + (2 if above else -15), end.x() - start.x(), 13)
                painter.drawText(text.adjusted(-20, 0, 20, 0), Qt.AlignCenter, f"{abs(value):.0f}")
            painter.setPen(QPen(QColor("#AAAAAA"), 1, Qt.DashLine))
            for (_, b), (value, _) in zip(limits[:-1], side):
                painter.drawLine(at(b, 0), at(b, value))
