"""What the check of the ETABS model found, shown before the import."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from rc_beam_designer.integrations.model_check import OK, WARN, ModelCheck
from rc_beam_designer.ui.style import STATUS_COLORS


class ModelCheckDialog(QDialog):
    def __init__(self, check: ModelCheck, model_file: str, before_import: bool, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Model Check")
        self.resize(900, 760 if check.seismic else 380)
        self.items = self._table(["", "Check", "Result"], len(check.items))
        for row, item in enumerate(check.items):
            mark = QTableWidgetItem("✓" if item.level == OK else "⚠" if item.level == WARN else "i")
            mark.setTextAlignment(Qt.AlignCenter)
            color = QColor(STATUS_COLORS["PASS" if item.level == OK else "REVIEW"]) if item.level in (OK, WARN) else None
            if color:
                mark.setForeground(color)
            self.items.setItem(row, 0, mark)
            self.items.setItem(row, 1, QTableWidgetItem(item.title))
            self.items.setItem(row, 2, QTableWidgetItem(item.text))
        header = self.items.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        self.items.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.items.setWordWrap(True)

        layout = QVBoxLayout(self)
        count = len(check.warnings)
        found = f"{count} point{'s' if count != 1 else ''} to look at" if count else "nothing to correct"
        layout.addWidget(QLabel(f"<b>{found[0].upper() + found[1:]}</b> in {model_file or 'the open model'}. ETABS was only read."))
        layout.addWidget(self.items, 1)
        self.seismic = None
        if check.seismic:
            layout.addWidget(QLabel("<b>Earthquake</b>, as ETABS gives it"))
            columns = [d.rows() for d in check.seismic]
            self.seismic = self._table(["", *(f"Direction {d.direction}" for d in check.seismic)], len(columns[0]))
            for row, (name, _) in enumerate(columns[0]):
                self.seismic.setItem(row, 0, QTableWidgetItem(name))
                for col, (d, values) in enumerate(zip(check.seismic, columns), start=1):
                    cell = QTableWidgetItem(values[row][1])
                    if name in ("Vt / V", "Scale factor needed") and d.ratio is not None:
                        cell.setForeground(QColor(STATUS_COLORS["PASS" if d.enough else "REVIEW"]))
                    self.seismic.setItem(row, col, cell)
            self.seismic.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            self.seismic.verticalHeader().setDefaultSectionSize(22)
            layout.addWidget(self.seismic, 2)
        if before_import:
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.button(QDialogButtonBox.Ok).setText("Continue to Import")
        else:
            buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _table(headers: list[str], rows: int) -> QTableWidget:
        table = QTableWidget(rows, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)
        return table
