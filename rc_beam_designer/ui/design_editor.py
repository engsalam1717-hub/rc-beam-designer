from __future__ import annotations

from copy import deepcopy

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from rc_beam_designer.app.controller import AppController
from rc_beam_designer.design.bar_library import BAR_DIAMETERS_MM
from rc_beam_designer.design.design_engine import NOT_COVERED
from rc_beam_designer.reporting.calc_note import build_note
from rc_beam_designer.ui.note_html import note_html
from rc_beam_designer.design.zones import bar_limits
from rc_beam_designer.models.beam import SUPPORTS, BeamModel, check_lines
from rc_beam_designer.ui.diagram_view import DiagramView
from rc_beam_designer.ui.dialogs import OptionsDialog
from rc_beam_designer.ui.style import RATIO_COLORS, STATUS_COLORS, ratio_level

# label, field, smallest, largest; no limits = bar diameter
ROWS = [
    ("Top bars", "top_bar_count", 2, 40),
    ("Top diameter (mm)", "top_bar_dia_mm", None, None),
    ("Extra top bars", "top_extra_count", 0, 40),
    ("Extra top diameter (mm)", "top_extra_dia_mm", None, None),
    ("Bottom bars", "bot_bar_count", 2, 40),
    ("Bottom diameter (mm)", "bot_bar_dia_mm", None, None),
    ("Extra bottom bars", "bot_extra_count", 0, 40),
    ("Extra bottom diameter (mm)", "bot_extra_dia_mm", None, None),
    ("Side bars, both faces", "side_bar_count", 0, 40),
    ("Side diameter (mm)", "side_bar_dia_mm", None, None),
    ("Bars in each layer, 0 = auto", "bars_per_layer", 0, 20),
    ("Stirrup diameter (mm)", "stirrup_dia_mm", None, None),
    ("Stirrup legs", "stirrup_legs", 2, 10),
    ("Stirrup spacing (mm)", "stirrup_spacing_mm", 50, 500),
]
STATE = ("geometry", "materials", "zones", "design_mode", "design_note", "support", "continuous", "beam_type")


class BeamDesignEditor(QDialog):
    """Edit one beam. Every change is checked at once."""

    def __init__(self, controller: AppController, beam: BeamModel, parent=None) -> None:
        super().__init__(parent)
        self.controller, self.beam = controller, beam
        self._baseline = {name: deepcopy(getattr(beam, name)) for name in STATE}
        self._loading = False
        self.setWindowTitle(f"{beam.story}  |  {beam.label}  |  {beam.section_name}")
        self.resize(1240, 860)

        self.b_mm, self.bw_mm = self._real(150, 5000), self._real(150, 2500)
        self.h_mm, self.hf_mm = self._real(200, 3000), self._real(0, 1000)
        self.fc, self.fy, self.fyt = self._real(20, 120), self._real(240, 700), self._real(240, 700)
        self.covers = [self._real(20, 100) for _ in range(3)]
        flanged = beam.geometry.shape != "RECT"
        self.bw_mm.setEnabled(flanged)
        self.hf_mm.setEnabled(flanged)

        size = QGroupBox("Section (mm)")
        form = QFormLayout(size)
        for label, box in (
            ("Width b", self.b_mm), ("Web width bw", self.bw_mm), ("Depth h", self.h_mm), ("Flange thickness hf", self.hf_mm)
        ):
            form.addRow(label, box)
        self.support = QComboBox()
        self.support.addItems(SUPPORTS)
        self.support.currentIndexChanged.connect(self._edited)
        form.addRow("Support", self.support)
        self.min_depth = QLabel()
        form.addRow("Min h, no deflection check", self.min_depth)
        material = QGroupBox("Materials (MPa) and cover (mm)")
        form = QFormLayout(material)
        for label, box in (("f'c", self.fc), ("fy", self.fy), ("fyt", self.fyt)):
            form.addRow(label, box)
        row = QHBoxLayout()
        for box in self.covers:
            row.addWidget(box)
        form.addRow("Cover top / bottom / side", row)
        top = QHBoxLayout()
        top.addWidget(size)
        top.addWidget(material)

        self.fields: list[dict[str, QWidget]] = [{} for _ in beam.zones]
        self.ratios: list[dict[str, QLabel]] = [{} for _ in beam.zones]
        self.status_labels: list[QLabel] = []
        zones = QGroupBox("Reinforcement by zone")
        grid = QGridLayout(zones)
        for col, zone in enumerate(beam.zones, start=1):
            end = {"Left": " (I-end)", "Right": " (J-end)"}.get(zone.name, "")
            grid.addWidget(QLabel(f"<b>{zone.name}{end}</b>"), 0, col)
        line = 1
        for label, name, low, high in ROWS:
            grid.addWidget(QLabel(label), line, 0)
            for i in range(len(beam.zones)):
                box = self._diameter() if low is None else self._whole(low, high, 25 if "spacing" in name else 1)
                self.fields[i][name] = box
                grid.addWidget(box, line, i + 1)
            line += 1
        grid.addWidget(QLabel("<b>Needed / capacity (ratio)</b>"), line, 0)
        line += 1
        result = controller.results[beam.id]
        for check in check_lines(beam.zones[0], result.zones[beam.zones[0].name]):
            grid.addWidget(QLabel(f"{check.name} ({check.unit})"), line, 0)
            for i in range(len(beam.zones)):
                self.ratios[i][check.name] = QLabel()
                grid.addWidget(self.ratios[i][check.name], line, i + 1)
            line += 1
        grid.addWidget(QLabel("Status"), line, 0)
        for i in range(len(beam.zones)):
            self.status_labels.append(QLabel())
            grid.addWidget(self.status_labels[i], line, i + 1)

        self.btn_auto = QPushButton("Auto Design")
        self.btn_reset = QPushButton("Undo Changes")
        self.btn_close = QPushButton("Close")
        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_auto)
        self.btn_options = QPushButton("Other Options...")
        self.btn_options.setToolTip("Compare the best arrangements for this beam and pick one")
        self.btn_options.clicked.connect(self._options)
        buttons.addWidget(self.btn_options)
        buttons.addWidget(self.btn_reset)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_close)

        left = QVBoxLayout()
        left.addLayout(top)
        left.addWidget(zones)
        left.addStretch(1)
        left.addLayout(buttons)
        self.result_label = QLabel()
        self.warn_text, self.calc_text = QPlainTextEdit(), QTextEdit()
        for box in (self.warn_text, self.calc_text):
            box.setReadOnly(True)
        right = QVBoxLayout()
        right.addWidget(self.result_label)
        self.diagram = DiagramView()
        right.addWidget(self.diagram, 2)
        right.addWidget(QLabel("Warnings"))
        right.addWidget(self.warn_text, 1)
        right.addWidget(QLabel("Calculations"))
        right.addWidget(self.calc_text, 2)
        main = QHBoxLayout(self)
        main.addLayout(left, 3)
        main.addLayout(right, 2)

        self.btn_auto.clicked.connect(self._auto)
        self.btn_reset.clicked.connect(self._reset)
        self.btn_close.clicked.connect(self.accept)
        self._load()

    # ---- widgets ---------------------------------------------------------
    def _real(self, low: float, high: float) -> QDoubleSpinBox:
        box = QDoubleSpinBox()
        box.setDecimals(1)
        box.setRange(low, high)
        box.setKeyboardTracking(False)
        box.valueChanged.connect(self._edited)
        return box

    def _whole(self, low: int, high: int, step: int) -> QSpinBox:
        box = QSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setKeyboardTracking(False)
        box.valueChanged.connect(self._edited)
        return box

    def _diameter(self) -> QComboBox:
        box = QComboBox()
        for dia in BAR_DIAMETERS_MM:
            box.addItem(str(dia), dia)
        box.currentIndexChanged.connect(self._edited)
        return box

    # ---- data ------------------------------------------------------------
    def _load(self) -> None:
        self._loading = True
        g, m, r = self.beam.geometry, self.beam.materials, self.beam.zones[0].reinforcement
        for box, value in (
            (self.b_mm, g.b_mm), (self.bw_mm, g.bw_mm), (self.h_mm, g.h_mm), (self.hf_mm, g.hf_mm),
            (self.fc, m.fc_mpa), (self.fy, m.fy_mpa), (self.fyt, m.fyt_mpa),
            *zip(self.covers, (r.cover_top_mm, r.cover_bot_mm, r.cover_side_mm)),
        ):
            box.setValue(value)
        self.support.setCurrentText(self.beam.support)
        for zone, boxes in zip(self.beam.zones, self.fields):
            for name, box in boxes.items():
                value = getattr(zone.reinforcement, name)
                if not value and name.endswith("extra_dia_mm"):
                    value = getattr(zone.reinforcement, name.replace("extra", "bar"))
                if isinstance(box, QComboBox):
                    box.setCurrentIndex(box.findData(int(value)))
                else:
                    box.setValue(int(value))
        self._loading = False
        self._show_results()

    def _edited(self) -> None:
        if self._loading:
            return
        g, m = self.beam.geometry, self.beam.materials
        if g.shape == "RECT":
            self._loading = True
            self.bw_mm.setValue(self.b_mm.value())
            self._loading = False
        g.b_mm, g.bw_mm, g.h_mm, g.hf_mm = (x.value() for x in (self.b_mm, self.bw_mm, self.h_mm, self.hf_mm))
        m.fc_mpa, m.fy_mpa, m.fyt_mpa = self.fc.value(), self.fy.value(), self.fyt.value()
        for zone, boxes in zip(self.beam.zones, self.fields):
            r = zone.reinforcement
            r.cover_top_mm, r.cover_bot_mm, r.cover_side_mm = (c.value() for c in self.covers)
            for name, box in boxes.items():
                value = box.currentData() if isinstance(box, QComboBox) else box.value()
                setattr(r, name, float(value) if name == "stirrup_spacing_mm" else value)
        if self.beam.support != self.support.currentText():
            self.beam.support, self.beam.continuous = self.support.currentText(), None
        self.beam.design_mode, self.beam.design_note, self.beam.beam_type = "Manual", "", ""
        self.controller.dirty = True
        self.controller.check(self.beam.id)
        self._show_results()

    def _auto(self) -> None:
        self.controller.auto_design(self.beam.id)
        self._load()

    def _options(self) -> None:
        options = self.controller.design_options(self.beam.id)
        if not options:
            advice = self.beam.design_note or "No arrangement of the allowed bars passes for this section."
            QMessageBox.information(self, "Other Options", advice)
            return
        dialog = OptionsDialog(self.beam, options, self)
        if dialog.exec():
            self.controller.use_option(self.beam.id, options[dialog.chosen()])
            self._load()

    def _reset(self) -> None:
        for name, value in self._baseline.items():
            setattr(self.beam, name, deepcopy(value))
        self.controller.check(self.beam.id)
        self._load()

    def _show_results(self) -> None:
        result = self.controller.results[self.beam.id]
        q = self.controller.quantities(self.beam)
        self.result_label.setText(
            f'<span style="font-size:16px; font-weight:600; color:{STATUS_COLORS[result.status]}">{result.status}</span>'
            f"&nbsp;&nbsp;Max ratio {result.max_utilization:.2f}&nbsp;&nbsp;Bars by: {self.beam.design_mode}"
            f"{' (' + self.beam.beam_type + ')' if self.beam.beam_type else ''}"
            f"&nbsp;&nbsp;Steel {q.steel_t:.3f} t, {q.ratio_t_m3:.3f} t/m³"
        )
        for beam_zone, labels, status in zip(self.beam.zones, self.ratios, self.status_labels):
            zone = result.zones[beam_zone.name]
            for line in check_lines(beam_zone, zone):
                level = ratio_level(line.ratio)
                ratio = f" ({line.ratio:.2f})" if level != "none" else ""
                labels[line.name].setText(f'<span style="color:{RATIO_COLORS[level]}">{line.text}{ratio}</span>')
            status.setText(f'<b style="color:{STATUS_COLORS[zone.status]}">{zone.status}</b>')
        limits = bar_limits(self.beam, self.controller.settings.ratios)
        self.diagram.set_beam(self.beam, result, limits)
        texts = result.warnings + ([self.beam.design_note] if self.beam.design_note else [])
        self.warn_text.setPlainText("\n".join(texts) or "No warnings")
        self.min_depth.setText(f"{result.min_depth_mm:.0f} mm" if result.min_depth_mm else "not checked")
        notes = [n for n in self.beam.notes if n] + [NOT_COVERED]
        self.calc_text.setHtml(note_html(build_note(self.beam, result), notes))
