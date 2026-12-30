"""Choose the type of one or more beams by hand, with the result of every type shown first."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from rc_beam_designer.app.controller import AppController
from rc_beam_designer.design.reasons import reason_text
from rc_beam_designer.models.beam import STATUS_ORDER, bars_text, stirrups_text
from rc_beam_designer.ui.style import STATUS_COLORS

HEADERS = ["Type", "Result", "Max Ratio", "Bottom: through + extra L/M/R", "Top: through + extra L/M/R", "Stirrups", "Steel (t)", "Reason"]
SIGNS = {"PASS": "✓ PASS", "REVIEW": "! REVIEW", "FAIL": "✗ FAIL"}


class ChooseTypeDialog(QDialog):
    def __init__(self, controller: AppController, ids: list[str], parent=None) -> None:
        super().__init__(parent)
        beams = [controller.get_beam(i) for i in ids]
        g = beams[0].geometry
        self.setWindowTitle("Choose Type")
        self.resize(1180, 330)
        self.names: list[str] = []
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        for option in controller.type_options(ids):
            t = option.type
            self.names.append(t.name)
            worst, result = max(option.trials, key=lambda x: (STATUS_ORDER[x[1].status], x[1].max_utilization))
            passed = sum(r.status != "FAIL" for _, r in option.trials)
            count = f" ({passed} of {len(beams)} pass)" if len(beams) > 1 else ""
            limits = [f"over {t.over_m} m"] * bool(t.over_m) + [f"up to {t.up_to_m} m"] * bool(t.up_to_m)
            reason = reason_text(worst, result)
            texts = (
                t.name + (f" ({', '.join(limits)})" if limits else ""),
                SIGNS[result.status] + count,
                f"{max(r.max_utilization for _, r in option.trials):.2f}",
                bars_text(worst, "bot"), bars_text(worst, "top"), stirrups_text(worst),
                f"{sum(controller.quantities(b).steel_t for b, _ in option.trials):.4f}",
                f"{worst.label}: {reason}" if len(beams) > 1 and reason != "-" else reason,
            )
            row = self.table.rowCount()
            self.table.insertRow(row)
            for col, text in enumerate(texts):
                item = QTableWidgetItem(text)
                if col == 1:
                    item.setForeground(QColor(STATUS_COLORS[result.status]))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                if col == 7:
                    item.setToolTip(text)
                self.table.setItem(row, col, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        current = {b.beam_type for b in beams}
        if len(current) == 1 and current & set(self.names):
            self.table.selectRow(self.names.index(current.pop()))
        elif self.names:
            self.table.selectRow(0)
        self.table.doubleClicked.connect(self.accept)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Use This Type")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        who = f"{beams[0].story} {beams[0].label}" if len(beams) == 1 else f"{len(beams)} beams"
        title = QLabel(
            f"<b>{who}</b>, {g.bw_mm if g.bw_mm > 0 else g.b_mm:.0f} x {g.h_mm:.0f} mm, {beams[0].support.lower()}. "
            "A type that fails can also be chosen; the beam then stays FAIL."
            if len(beams) == 1 else
            f"<b>{who}</b>, {g.bw_mm if g.bw_mm > 0 else g.b_mm:.0f} x {g.h_mm:.0f} mm. The result is that of the worst beam. "
            "A type that fails can also be chosen; those beams then stay FAIL."
        )
        title.setTextFormat(Qt.RichText)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.table)
        layout.addWidget(buttons)

    def chosen(self) -> str:
        return self.names[max(self.table.currentRow(), 0)]
