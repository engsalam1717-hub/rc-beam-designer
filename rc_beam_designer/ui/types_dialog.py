"""The fixed table of beam types."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from rc_beam_designer.app.controller import AppController
from rc_beam_designer.app.project_io import save_types
from rc_beam_designer.design.bar_library import BAR_DIAMETERS_MM
from rc_beam_designer.design.office_types import office_types
from rc_beam_designer.models.beam import BeamType

COLUMNS = [
    ("Type", "name"), ("b", "b_mm"), ("h", "h_mm"),
    ("Bottom\nmain", "bot_count"), ("Ø", "bot_dia"), ("Bottom\nextra", "bot_extra"), ("Ø", "bot_extra_dia"),
    ("Top\nmain", "top_count"), ("Ø", "top_dia"),
    ("Top extra\ncont.", "top_extra"), ("Ø", "top_extra_dia"),
    ("Top extra\nedge", "top_edge"), ("Ø", "top_edge_dia"),
    ("Legs", "legs"), ("Ends\nØ", "stirrup_dia"), ("Ends\nspacing", "spacing_end"),
    ("Middle\nØ", "stirrup_dia_mid"), ("Middle\nspacing", "spacing_mid"),
    ("Side\nNo.", "side_count"), ("Side\nØ", "side_dia"),
    ("Bars per\nlayer", "bars_per_layer"), ("Canti-\nlever", "cantilever"),
    ("Longer\nthan (m)", "over_m"), ("Up to\n(m)", "up_to_m"),
]
HEADERS = [title for title, _ in COLUMNS]
FIELDS = [field for _, field in COLUMNS]
CANTILEVER_COLUMN = FIELDS.index("cantilever")
NEW_ROW = BeamType("", 200, 600, 3, 14, 0, 3, 14, 0, 0, 12, 8, 2, 150, 150, 3)


class BeamTypesDialog(QDialog):
    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.assign_now = False
        self.setWindowTitle("Beam Types")
        self.resize(1500, 600)
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        for t in controller.types:
            self._add(t)

        self.per_size = QSpinBox()
        self.per_size.setRange(1, 12)
        self.per_size.setValue(3)
        tools = QHBoxLayout()
        for text, slot, tip in (
            ("Add Row", self._copy_row, "Copy the selected row, or start a new one"),
            ("Remove Row", self._remove_row, "Remove the selected rows"),
            ("Office Table", self._office, "Replace the table with the types of the office drawings"),
            ("Save as My Default", self._save_default, "New projects start with this table"),
        ):
            tools.addWidget(self._button(text, slot, tip))
        tools.addStretch(1)
        tools.addWidget(QLabel("Types for each section size:"))
        tools.addWidget(self.per_size)
        suggest = self._button("Suggest From Beams", self._suggest, "Fill the table with types that suit these beams")
        suggest.setEnabled(bool(controller.beams))
        tools.addWidget(suggest)

        self.design_untyped = QCheckBox("Use Auto Design for a beam that no type fits")
        self.design_untyped.setChecked(controller.settings.design_untyped)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Save Table")
        assign = buttons.addButton("Save and Assign to Beams", QDialogButtonBox.ActionRole)
        assign.setEnabled(bool(controller.beams))
        assign.clicked.connect(self._assign)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Each beam gets the lightest type of its own size and length that passes every check. "
            "Sizes and spacing in mm. Bars per layer: 0 = as many as fit. Longer than, up to: beam length, 0 = any. "
            "Names: B1 dropped beam, HB1 hidden beam, CB1 cantilever; the CAD schedule turns them into the office marks."
        ))
        layout.addWidget(self.table)
        layout.addLayout(tools)
        layout.addWidget(self.design_untyped)
        layout.addWidget(buttons)

    @staticmethod
    def _button(text, slot, tip) -> QPushButton:
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setToolTip(tip)
        button.clicked.connect(lambda _=False: slot())
        return button

    # ---- rows ----------------------------------------------------------------
    def _add(self, t: BeamType) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col, name in enumerate(FIELDS):
            value = getattr(t, name)
            item = QTableWidgetItem("" if col == CANTILEVER_COLUMN else str(value))
            item.setTextAlignment(Qt.AlignCenter)
            if col == CANTILEVER_COLUMN:
                item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                item.setCheckState(Qt.Checked if int(value) else Qt.Unchecked)
            self.table.setItem(row, col, item)

    def _set(self, types: list[BeamType]) -> None:
        self.table.setRowCount(0)
        for t in types:
            self._add(t)

    def _copy_row(self) -> None:
        names = {self.table.item(r, 0).text() for r in range(self.table.rowCount())}
        row = self.table.currentRow()
        letters = "B" if row < 0 else self.table.item(row, 0).text().rstrip("0123456789") or "B"
        name = next(f"{letters}{i}" for i in range(1, 10_000) if f"{letters}{i}" not in names)
        if row < 0:
            self._add(replace(NEW_ROW, name=name))
        else:
            self._add(SimpleNamespace(**{**self._texts(row), "name": name}))
        self.table.selectRow(self.table.rowCount() - 1)

    def _texts(self, row: int) -> dict[str, str]:
        texts = {}
        for col, name in enumerate(FIELDS):
            item = self.table.item(row, col)
            texts[name] = item.text().strip() if item else ""
            if col == CANTILEVER_COLUMN:
                texts[name] = "1" if item and item.checkState() == Qt.Checked else "0"
        return texts

    def _remove_row(self) -> None:
        for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def _office(self) -> None:
        if self.table.rowCount() and QMessageBox.question(
            self, "Beam Types", "Replace the table with the office types?"
        ) != QMessageBox.Yes:
            return
        self._set(office_types())

    def _suggest(self) -> None:
        if self.table.rowCount() and QMessageBox.question(
            self, "Beam Types", "Replace the table with suggested types?"
        ) != QMessageBox.Yes:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            types = self.controller.suggest_types(self.per_size.value())
        finally:
            QApplication.restoreOverrideCursor()
        if types:
            self._set(types)
        else:
            QMessageBox.information(self, "Beam Types", "No arrangement passes for these beams. Check their sections.")

    # ---- result --------------------------------------------------------------
    def read(self) -> list[BeamType]:
        """The table, checked. Raises ValueError with the row that is wrong."""
        types: list[BeamType] = []
        for row in range(self.table.rowCount()):
            texts = list(self._texts(row).values())
            where = f"Row {row + 1}"
            if not texts[0]:
                raise ValueError(f"{where}: give the type a name.")
            if texts[0] in {t.name for t in types}:
                raise ValueError(f"{where}: the name {texts[0]} is used twice.")
            for col, text in enumerate(texts[1:], start=1):
                if not text.isdigit():
                    raise ValueError(f"{where}, {HEADERS[col].replace(chr(10), ' ')}: write a whole number.")
            t = BeamType(texts[0], **{name: int(x) for name, x in zip(FIELDS[1:], texts[1:])})
            for name in (f for f in FIELDS if "dia" in f):
                if getattr(t, name) not in BAR_DIAMETERS_MM:
                    known = ", ".join(str(d) for d in BAR_DIAMETERS_MM)
                    raise ValueError(f"{where}: Ø{getattr(t, name)} is not available. Choose from {known}.")
            if t.b_mm < 150 or t.h_mm < 200:
                raise ValueError(f"{where}: the section is too small.")
            if min(t.top_count, t.bot_count, t.legs) < 2:
                raise ValueError(f"{where}: at least 2 through bars and 2 stirrup legs are needed.")
            if min(t.spacing_end, t.spacing_mid) < 50:
                raise ValueError(f"{where}: stirrup spacing must be at least 50 mm.")
            if t.side_count % 2:
                raise ValueError(f"{where}: the number of side bars must be even, half on each face.")
            if t.up_to_m and t.up_to_m <= t.over_m:
                raise ValueError(f"{where}: 'Up to' must be more than 'Longer than', or 0.")
            types.append(t)
        return types

    def _save_default(self) -> None:
        try:
            save_types(self.controller.default_types_file, self.read())
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Beam Types", str(exc))
            return
        QMessageBox.information(self, "Beam Types", "Saved. New projects will start with this table.")

    def _assign(self) -> None:
        self.assign_now = True
        self.accept()
        self.assign_now = self.result() == QDialog.Accepted

    def accept(self) -> None:
        try:
            types = self.read()
        except ValueError as exc:
            QMessageBox.warning(self, "Beam Types", str(exc))
            return
        self.controller.settings.design_untyped = self.design_untyped.isChecked()
        self.controller.set_types(types)
        super().accept()
