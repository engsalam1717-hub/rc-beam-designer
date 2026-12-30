from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from rc_beam_designer.design.quantities import Quantities
from rc_beam_designer.design.reasons import reason_text
from rc_beam_designer.models.beam import (
    STATUS_ORDER,
    BeamModel,
    BeamResult,
    bars_text,
    side_text,
    stirrups_text,
)
from rc_beam_designer.ui.style import STATUS_MEANING, status_color

SORT_ROLE = Qt.UserRole + 1


def natural_key(text: str) -> tuple:
    """B2 before B10."""
    head = text.rstrip("0123456789")
    return head, int(text[len(head):] or 0)


STEEL, STEEL_RATIO = "Steel (t)", "Steel (t/m³)"
REASON, CAD_MARK = "Fail Reason", "CAD Mark"


# header, text shown, value sorted by
Column = tuple[str, Callable[[BeamModel, BeamResult], str] | None, Callable[[BeamModel, BeamResult], Any] | None]
COLUMNS: list[Column] = [
    ("Status", lambda b, r: r.status, lambda b, r: STATUS_ORDER[r.status]),
    ("Story", lambda b, r: b.story, lambda b, r: (b.elevation_m, b.story)),
    ("Beam", lambda b, r: b.label, lambda b, r: natural_key(b.label)),
    ("Type", lambda b, r: f"{b.beam_type or '-'}  ▾", lambda b, r: natural_key(b.beam_type)),
    (CAD_MARK, None, None),
    ("Unique Name", lambda b, r: b.id, lambda b, r: natural_key(b.id)),
    ("Section", lambda b, r: b.section_name, lambda b, r: b.section_name),
    ("b x h (mm)", lambda b, r: f"{b.geometry.bw_mm:.0f} x {b.geometry.h_mm:.0f}", lambda b, r: (b.geometry.h_mm, b.geometry.bw_mm)),
    ("Clear Span (m)", lambda b, r: f"{b.clear_span_m:.2f}", lambda b, r: b.clear_span_m),
    ("Support", lambda b, r: b.support, lambda b, r: b.support),
    ("Max Ratio", lambda b, r: f"{r.max_utilization:.2f}", lambda b, r: r.max_utilization),
    (REASON, reason_text, reason_text),
    ("Top: through + extra L/M/R", lambda b, r: bars_text(b, "top"), lambda b, r: bars_text(b, "top")),
    ("Bottom: through + extra L/M/R", lambda b, r: bars_text(b, "bot"), lambda b, r: bars_text(b, "bot")),
    ("Side", lambda b, r: side_text(b), lambda b, r: side_text(b)),
    ("Stirrups L / M / R", lambda b, r: stirrups_text(b), lambda b, r: stirrups_text(b)),
    (STEEL, None, None),  # these two and the CAD mark come from the controller
    (STEEL_RATIO, None, None),
    ("Min h (mm)", lambda b, r: f"{r.min_depth_mm:.0f}" if r.min_depth_mm else "-", lambda b, r: r.min_depth_mm),
    ("Bars By", lambda b, r: b.design_mode, lambda b, r: b.design_mode),
    ("Mu+ (kN.m)", lambda b, r: f"{b.demands.mu_pos_kN_m:.1f}", lambda b, r: b.demands.mu_pos_kN_m),
    ("Mu- (kN.m)", lambda b, r: f"{b.demands.mu_neg_kN_m:.1f}", lambda b, r: b.demands.mu_neg_kN_m),
    ("Vu (kN)", lambda b, r: f"{b.demands.vu_kN:.1f}", lambda b, r: b.demands.vu_kN),
    ("Tu (kN.m)", lambda b, r: f"{b.demands.tu_kN_m:.1f}", lambda b, r: b.demands.tu_kN_m),
    ("f'c (MPa)", lambda b, r: f"{b.materials.fc_mpa:.0f}", lambda b, r: b.materials.fc_mpa),
    ("Length (m)", lambda b, r: f"{b.length_m:.2f}", lambda b, r: b.length_m),
]
HEADERS = [c[0] for c in COLUMNS]
TYPE_COLUMN, REASON_COLUMN = HEADERS.index("Type"), HEADERS.index(REASON)
NUMERIC = {STEEL, STEEL_RATIO, "Length (m)", "Clear Span (m)", "Min h (mm)", "Max Ratio", "Mu+ (kN.m)", "Mu- (kN.m)", "Vu (kN)", "Tu (kN.m)", "f'c (MPa)"}


class BeamTableModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.beams: list[BeamModel] = []
        self.results: dict[str, BeamResult] = {}
        self.quantities: dict[str, Quantities] = {}
        self.marks: dict[str, str] = {}

    def set_data(
        self, beams: list[BeamModel], results: dict[str, BeamResult], quantities: dict[str, Quantities] | None = None,
        marks: dict[str, str] | None = None,
    ) -> None:
        self.beginResetModel()
        self.beams, self.results, self.quantities, self.marks = list(beams), results, quantities or {}, marks or {}
        self.endResetModel()

    def beam_at(self, row: int) -> BeamModel:
        return self.beams[row]

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.beams)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return HEADERS[section]
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        beam = self.beams[index.row()]
        result = self.results[beam.id]
        header, text, key = COLUMNS[index.column()]
        if role in (Qt.DisplayRole, SORT_ROLE):
            if header == CAD_MARK:
                mark = self.marks.get(beam.id, "")
                return mark or "-" if role == Qt.DisplayRole else natural_key(mark)
            if header in (STEEL, STEEL_RATIO):
                q = self.quantities.get(beam.id, Quantities())
                value = q.steel_t if header == STEEL else q.ratio_t_m3
                return f"{value:.3f}" if role == Qt.DisplayRole else value
            return (text if role == Qt.DisplayRole else key)(beam, result)
        if role == Qt.TextAlignmentRole:
            if header == "Status":
                return int(Qt.AlignCenter)
            return int((Qt.AlignRight if header in NUMERIC else Qt.AlignLeft) | Qt.AlignVCenter)
        if role == Qt.ToolTipRole and header == "Type":
            return "Click to choose the type by hand"
        if role == Qt.ToolTipRole and header == CAD_MARK:
            return "The number of this beam in the CAD schedule, sections and plans"
        if role == Qt.ToolTipRole:
            return "\n".join([STATUS_MEANING[result.status], *result.warnings])
        if header == "Status":
            if role == Qt.BackgroundRole:
                return status_color(result.status)
            if role == Qt.ForegroundRole:
                return QColor("white")
            if role == Qt.FontRole:
                font = QFont()
                font.setBold(True)
                return font
        if header == REASON and role == Qt.ForegroundRole and result.status != "PASS":
            return status_color(result.status)
        if header == "Max Ratio" and role == Qt.ForegroundRole and result.max_utilization > 1:
            return status_color("FAIL")
        return None


class StatusDelegate(QStyledItemDelegate):
    """Keeps the status colour visible on selected rows."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        option.state &= ~QStyle.State_Selected


class BeamFilterModel(QSortFilterProxyModel):
    """Filter by story, status and text; sort by value, not by the shown text."""

    def __init__(self) -> None:
        super().__init__()
        self.story = self.status = self.type = self.text = ""

    def set_filters(self, story: str, status: str, beam_type: str, text: str) -> None:
        self.story, self.status, self.type, self.text = story, status, beam_type, text.strip().lower()
        self.invalidate()

    def filterAcceptsRow(self, row, parent) -> bool:
        source = self.sourceModel()  # beams, or zones of beams
        beam = source.beam_at(row)
        return (
            (not self.story or beam.story == self.story)
            and (not self.status or source.results[beam.id].status == self.status)
            and (not self.type or beam.beam_type == self.type)
            and any(self.text in value.lower() for value in (beam.label, beam.id, beam.story, beam.section_name))
        )

    def lessThan(self, left, right) -> bool:
        source = self.sourceModel()
        return source.data(left, SORT_ROLE) < source.data(right, SORT_ROLE)
