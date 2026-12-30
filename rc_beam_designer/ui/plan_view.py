"""Plan of one story with the beams coloured by status."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QTransform
from PySide6.QtWidgets import (
    QComboBox,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from rc_beam_designer.models.beam import BeamModel, BeamResult
from rc_beam_designer.ui.style import STATUS_COLORS, status_color

SCALE = 100.0  # scene units per metre


class _View(QGraphicsView):
    def wheelEvent(self, event) -> None:
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        self.scale(factor, factor)


class _BeamItem(QGraphicsLineItem):
    def __init__(self, beam: BeamModel, result: BeamResult, start: QPointF, end: QPointF) -> None:
        super().__init__(start.x(), start.y(), end.x(), end.y())
        self.beam_id = beam.id
        self.color = status_color(result.status)
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(
            "\n".join([f"{beam.label}  {beam.section_name}", f"{result.status}, ratio {result.max_utilization:.2f}"]
                      + result.warnings)
        )

    def paint(self, painter, option, widget=None) -> None:
        pen = QPen(self.color, 9 if self.isSelected() else 5)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.FlatCap)
        if self.isSelected():
            halo = QPen(QColor("#1F4E9E"), 14)
            halo.setCosmetic(True)
            halo.setCapStyle(Qt.FlatCap)
            painter.setPen(halo)
            painter.drawLine(self.line())
        painter.setPen(pen)
        painter.drawLine(self.line())


class PlanView(QWidget):
    beam_selected = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.beams: list[BeamModel] = []
        self.results: dict[str, BeamResult] = {}
        self.items: dict[str, _BeamItem] = {}
        self._quiet = False

        self.story = QComboBox()
        self.story.setMinimumWidth(150)
        fit = QPushButton("Fit")
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Story:"))
        bar.addWidget(self.story)
        bar.addWidget(fit)
        bar.addStretch(1)
        for status, color in STATUS_COLORS.items():
            mark = QLabel(f'<span style="color:{color}; font-size:15px">■</span> {status}')
            bar.addWidget(mark)
        bar.addWidget(QLabel("●  I-end (Left)"))

        self.scene = QGraphicsScene(self)
        self.view = _View(self.scene)
        self.view.setRenderHint(QPainter.Antialiasing)
        self.view.setDragMode(QGraphicsView.ScrollHandDrag)
        self.view.setBackgroundBrush(QBrush(QColor("white")))
        self.view.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.view)

        self.story.currentTextChanged.connect(lambda _: self._draw(fit=True))
        fit.clicked.connect(self.fit)
        self.scene.selectionChanged.connect(self._selection_changed)

    def set_data(self, beams: list[BeamModel], results: dict[str, BeamResult], stories: list[str]) -> None:
        self.beams, self.results = beams, results
        current = self.story.currentText()
        same = [self.story.itemText(i) for i in range(self.story.count())] == stories
        if not same:
            self.story.blockSignals(True)
            self.story.clear()
            self.story.addItems(stories)
            self.story.setCurrentText(current if current in stories else (stories[0] if stories else ""))
            self.story.blockSignals(False)
        self._draw(fit=not same)

    def select(self, beam: BeamModel) -> None:
        self._quiet = True
        self.story.setCurrentText(beam.story)
        self.scene.clearSelection()
        if beam.id in self.items:
            self.items[beam.id].setSelected(True)
        self._quiet = False

    def fit(self) -> None:
        rect = self.scene.itemsBoundingRect()
        if not rect.isEmpty():
            self.view.fitInView(rect.adjusted(-60, -60, 60, 60), Qt.KeepAspectRatio)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.fit()

    def _draw(self, fit: bool) -> None:
        self._quiet = True
        self.scene.clear()
        self.items = {}
        for beam in self.beams:
            if beam.story != self.story.currentText():
                continue
            start = QPointF(beam.start_m[0] * SCALE, -beam.start_m[1] * SCALE)
            end = QPointF(beam.end_m[0] * SCALE, -beam.end_m[1] * SCALE)
            item = _BeamItem(beam, self.results[beam.id], start, end)
            self.scene.addItem(item)
            self.items[beam.id] = item
            self._add_mark(start, end, item.color)
            self._add_label(beam, start, end)
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-500, -500, 500, 500))
        self._quiet = False
        if fit:
            self.fit()

    def _add_mark(self, start: QPointF, end: QPointF, color: QColor) -> None:
        """A dot near the I-end shows which side is Left."""
        at = start + (end - start) * 0.1
        dot = self.scene.addEllipse(-5, -5, 10, 10, QPen(QColor("white"), 1.5), QBrush(color))
        dot.setPos(at)
        dot.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        dot.setAcceptedMouseButtons(Qt.NoButton)

    def _add_label(self, beam: BeamModel, start: QPointF, end: QPointF) -> None:
        angle = math.degrees(math.atan2(end.y() - start.y(), end.x() - start.x()))
        if angle > 90:
            angle -= 180  # keep the text upright
        elif angle < -90:
            angle += 180
        text = QGraphicsSimpleTextItem(f"{beam.label} ({beam.beam_type})" if beam.beam_type else beam.label)
        text.setFont(QFont("Segoe UI", 9))
        text.setBrush(QBrush(QColor("#222222")))
        text.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        text.setAcceptedMouseButtons(Qt.NoButton)
        width = text.boundingRect().width()
        text.setTransform(QTransform().rotate(angle).translate(-width / 2, 5))  # beside the line
        text.setPos((start + end) / 2)
        self.scene.addItem(text)

    def _selection_changed(self) -> None:
        selected = [i for i in self.scene.selectedItems() if isinstance(i, _BeamItem)]
        if selected and not self._quiet:
            self.beam_selected.emit(selected[0].beam_id)
