"""Needed against capacity, one row for each zone of each beam."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from rc_beam_designer.models.beam import (
    STATUS_ORDER,
    BeamModel,
    BeamResult,
    BeamZone,
    CheckLine,
    check_lines,
    zone_bars_text,
)
from rc_beam_designer.ui.beam_table_model import SORT_ROLE, natural_key
from rc_beam_designer.ui.style import RATIO_COLORS, RATIO_MEANING, ratio_level, status_color

FIXED = ["Status", "Story", "Beam", "Zone", "Bars, top | bottom | stirrups"]
CHECKS = ["Mu+ (kN.m)", "As bottom (mm²)", "Mu- (kN.m)", "As top (mm²)", "Vu (kN)", "Av/s (mm²/mm)", "Tu (kN.m)"]
HEADERS = [*FIXED, *CHECKS, "Max Ratio"]


class CapacityTableModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.results: dict[str, BeamResult] = {}
        self.rows: list[tuple[BeamModel, int, BeamZone, list[CheckLine]]] = []

    def set_data(self, beams: list[BeamModel], results: dict[str, BeamResult]) -> None:
        self.beginResetModel()
        self.results = results
        self.rows = [
            (b, i, z, check_lines(z, results[b.id].zones[z.name])) for b in beams for i, z in enumerate(b.zones)
        ]
        self.endResetModel()

    def beam_at(self, row: int) -> BeamModel:
        return self.rows[row][0]

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return HEADERS[section]
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        beam, position, zone, lines = self.rows[index.row()]
        result, col = self.results[beam.id].zones[zone.name], index.column()
        if col < len(FIXED):
            return self._fixed(beam, position, zone, result, col, role)
        if col == len(HEADERS) - 1:
            text, ratio = f"{result.max_utilization:.2f}", result.max_utilization
        else:
            line = lines[col - len(FIXED)]
            text, ratio = line.text, line.ratio
        level = ratio_level(ratio)
        if role == Qt.DisplayRole:
            return text
        if role == SORT_ROLE:
            return ratio
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            return QColor(RATIO_COLORS[level])
        if role == Qt.BackgroundRole and level == "over":
            return QColor("#FBE3E3")
        if role == Qt.ToolTipRole and level != "none":
            return f"Needed / capacity = {ratio:.2f}\n{RATIO_MEANING[level]}"
        return None

    @staticmethod
    def _fixed(beam, position, zone, result, col, role):
        r = zone.reinforcement
        bars = (
            f"{zone_bars_text(beam, zone, 'top')} | {zone_bars_text(beam, zone, 'bot')} | "
            f"{r.stirrup_legs}L Ø{r.stirrup_dia_mm}@{r.stirrup_spacing_mm:.0f}"
        )
        if role == Qt.DisplayRole:
            return (result.status, beam.story, beam.label, zone.name, bars)[col]
        if role == SORT_ROLE:
            level = (beam.elevation_m, beam.story, natural_key(beam.label), position)
            return (STATUS_ORDER[result.status], level, (natural_key(beam.label), position), position, bars)[col]
        if col == 0:
            if role == Qt.BackgroundRole:
                return status_color(result.status)
            if role == Qt.ForegroundRole:
                return QColor("white")
            if role == Qt.TextAlignmentRole:
                return int(Qt.AlignCenter)
        if role == Qt.ToolTipRole:
            return "\n".join(result.warnings) or None
        return None
