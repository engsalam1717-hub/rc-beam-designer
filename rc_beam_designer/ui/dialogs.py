from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from rc_beam_designer.design.auto_design import DesignOption
from rc_beam_designer.design.bar_library import BAR_DIAMETERS_MM
from rc_beam_designer.integrations.etabs_client import ComboInfo
from rc_beam_designer.models.beam import (
    STIRRUPS_SAME,
    BeamModel,
    DesignSettings,
    LegRule,
    RebarRule,
    bars_text,
    default_rules,
    side_text,
    stirrups_text,
)


class ComboDialog(QDialog):
    """Choose the ETABS load combinations used for design."""

    def __init__(self, combos: list[ComboInfo], previous: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Load Combinations for Design")
        self.resize(720, 520)
        self.combos = combos
        known = set(previous) & {c.name for c in combos}

        self.table = QTableWidget(len(combos), 4)
        self.table.setHorizontalHeaderLabels(["Combination", "Definition", "Suggested As", "Results"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        for row, combo in enumerate(combos):
            name = QTableWidgetItem(combo.name)
            name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            checked = combo.name in known if known else combo.ultimate
            name.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, QTableWidgetItem(combo.formula))
            self.table.setItem(row, 2, QTableWidgetItem("Ultimate" if combo.ultimate else "Service / other"))
            self.table.setItem(row, 3, QTableWidgetItem(f"Not run: {', '.join(combo.not_run)}" if combo.not_run else "Yes"))
        self.table.resizeColumnToContents(0)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)

        ultimate, everything, nothing = QPushButton("Ultimate Only"), QPushButton("All"), QPushButton("None")
        ultimate.clicked.connect(lambda: self._set(lambda c: c.ultimate))
        everything.clicked.connect(lambda: self._set(lambda c: True))
        nothing.clicked.connect(lambda: self._set(lambda c: False))
        quick = QHBoxLayout()
        for button in (ultimate, everything, nothing):
            quick.addWidget(button)
        quick.addStretch(1)
        self.count = QLabel()
        quick.addWidget(self.count)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setText("Import")

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Tick the ultimate (strength) combinations. The suggestion is based on names and factors."))
        layout.addLayout(quick)
        layout.addWidget(self.table)
        layout.addWidget(buttons)
        self.table.itemChanged.connect(self._update_count)
        self._update_count()

    def _set(self, rule) -> None:
        for row, combo in enumerate(self.combos):
            self.table.item(row, 0).setCheckState(Qt.Checked if rule(combo) else Qt.Unchecked)

    def _update_count(self) -> None:
        chosen = len(self.selected())
        self.count.setText(f"{chosen} of {len(self.combos)} selected")
        self.ok.setEnabled(chosen > 0)

    def selected(self) -> list[str]:
        return [
            c.name for row, c in enumerate(self.combos) if self.table.item(row, 0).checkState() == Qt.Checked
        ]


class OptionsDialog(QDialog):
    """The best arrangements for one beam, best first."""

    def __init__(self, beam: BeamModel, options: list[DesignOption], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Options for {beam.story} - {beam.label}")
        self.resize(980, 380)
        headers = ["Top", "Bottom", "Side", "Stirrups", "Layers", "Steel (t)", "Max Ratio", "In Rebar Table"]
        self.table = QTableWidget(len(options), len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        for row, option in enumerate(options):
            zones = [replace(z, reinforcement=r) for z, r in zip(beam.zones, option.layouts)]
            trial = replace(beam, zones=zones)
            for col, text in enumerate((
                bars_text(trial, "top"),
                bars_text(trial, "bot"),
                side_text(trial),
                stirrups_text(trial),
                str(option.layers),
                f"{option.steel_kg / 1000:.4f}",
                f"{option.max_ratio:.2f}",
                "Yes" if option.in_table else "No, larger bars",
            )):
                self.table.setItem(row, col, QTableWidgetItem(text))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.selectRow(0)
        self.table.doubleClicked.connect(self.accept)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Use This")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("All of these pass. Ranked by steel weight, favouring one layer and equal diameters."))
        layout.addWidget(self.table)
        layout.addWidget(buttons)

    def chosen(self) -> int:
        return max(self.table.currentRow(), 0)


RULE_COLUMNS = [
    ("Depth\nup to", "max_depth_mm"),
    ("Main\nMin Ø", "main_min"),
    ("Main\nMax Ø", "main_max"),
    ("Main\nLayers", "max_layers"),
    ("Stirrup\nMin Ø", "stirrup_min"),
    ("Stirrup\nMax Ø", "stirrup_max"),
    ("Stirrup\nMax Sp.", "spacing_max"),
    ("Stirrup\nStep", "spacing_step"),
    ("Stirrup\nMin Sp.", "spacing_min"),
    ("Side\nMin No.", "side_min_no"),
    ("Side\nMax No.", "side_max_no"),
    ("Side\nMin Ø", "side_min"),
    ("Side\nMax Ø", "side_max"),
]


class DesignSettingsDialog(QDialog):
    def __init__(self, settings: DesignSettings, depths: list[int], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Design Settings")
        self.resize(1160, 700)
        self.settings, self.depths = settings, depths
        self.design_now = False
        self._result: DesignSettings | None = None

        left = QVBoxLayout()
        left.addWidget(self._materials_box())
        left.addWidget(self._general_box())
        left.addWidget(self._options_box())
        left.addStretch(1)
        body = QHBoxLayout()
        body.addLayout(left)
        right = QVBoxLayout()
        right.addWidget(self._rules_box(), 1)
        right.addWidget(self._legs_box())
        body.addLayout(right, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Apply")
        design = buttons.addButton("Apply and Design All", QDialogButtonBox.ActionRole)
        design.clicked.connect(self._apply_and_design)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(body)
        layout.addWidget(buttons)

    # ---- groups --------------------------------------------------------------
    def _materials_box(self) -> QGroupBox:
        s = self.settings
        self.override = QGroupBox("Use these materials instead of ETABS (MPa)")
        self.override.setCheckable(True)
        self.override.setChecked(s.override_materials)
        form = QFormLayout(self.override)
        self.fc, self.fy = self._real(20, 120, s.fc_mpa), self._real(240, 700, s.fy_mpa)
        self.fyt, self.fyl = self._real(240, 700, s.fyt_mpa), self._real(240, 700, s.fyl_mpa)
        self.lightweight, self.wc = QCheckBox("Lightweight, wc (kg/m³)"), self._real(1440, 2160, s.wc_kg_m3)
        self.lightweight.setChecked(s.lightweight)
        self.wc.setEnabled(s.lightweight)
        self.lightweight.toggled.connect(self.wc.setEnabled)
        form.addRow("f'c", self.fc)
        form.addRow("fy, main bars", self.fy)
        form.addRow("fyt, stirrups", self.fyt)
        form.addRow("fyl, side bars", self.fyl)
        form.addRow(self.lightweight, self.wc)
        return self.override

    def _general_box(self) -> QGroupBox:
        s = self.settings
        box = QGroupBox("Section")
        form = QFormLayout(box)
        self.covers = [self._whole(20, 100, int(c), 5) for c in (s.cover_top_mm, s.cover_bot_mm, s.cover_side_mm)]
        row = QHBoxLayout()
        for cover in self.covers:
            row.addWidget(cover)
        self.aggregate = self._whole(5, 50, int(s.aggregate_mm), 5)
        self.zone = QDoubleSpinBox()
        self.zone.setRange(0.20, 0.40)
        self.zone.setSingleStep(0.01)
        self.zone.setValue(s.end_zone_ratio)
        self._zone_shown = self.zone.value()
        self.bottom_zone, self.stirrup_zone = QDoubleSpinBox(), QDoubleSpinBox()
        for spin, value, low, high in (
            (self.bottom_zone, s.bottom_zone_ratio, 0.0, 0.33), (self.stirrup_zone, s.stirrup_zone_ratio, 0.10, 0.40)
        ):
            spin.setDecimals(3)
            spin.setRange(low, high)
            spin.setSingleStep(0.01)
            spin.setValue(value)
        self.min_depth = QCheckBox("Check minimum depth (Table 9.3.1.1) when there is no deflection")
        self.min_depth.setChecked(s.check_min_depth)
        self.compression = QCheckBox("Count compression steel where it is needed")
        self.compression.setChecked(s.use_compression_steel)
        self.compression.setToolTip("Only where the stirrups hold the bars as ACI 9.7.6.4 requires, Ø10 or more")
        self.deflection = QCheckBox("Calculate deflection from the ETABS dead and live cases")
        self.deflection.setChecked(s.check_deflection)
        self.long_limit = QComboBox()
        for limit in (480, 240):
            self.long_limit.addItem(f"L/{limit}", limit)
        self.long_limit.setCurrentIndex(self.long_limit.findData(s.deflection_limit))
        self.long_limit.setToolTip("L/480 where partitions can be damaged by deflection, L/240 where they cannot")
        self.sustained = QSpinBox()
        self.sustained.setRange(0, 100)
        self.sustained.setSuffix(" %")
        self.sustained.setValue(round(s.sustained_live * 100))
        self.spectrum = QComboBox()
        for share, code in ((1.0, "ASCE 7-16"), (0.85, "ASCE 7-10")):
            self.spectrum.addItem(f"{share:.0%} of static ({code})", share)
        self.spectrum.setCurrentIndex(max(self.spectrum.findData(s.spectrum_limit), 0))
        self.spectrum.setToolTip("Least response spectrum base shear in the model check before Import")
        form.addRow("Clear cover top / bottom / side (mm)", row)
        form.addRow("Maximum aggregate size (mm)", self.aggregate)
        form.addRow("Extra top bars, length / span", self.zone)
        form.addRow("Extra bottom bars stop at, / span", self.bottom_zone)
        form.addRow("Stirrups at ends, length / span", self.stirrup_zone)
        form.addRow("Long-term deflection limit", self.long_limit)
        form.addRow("Sustained part of live load", self.sustained)
        form.addRow("Response spectrum base shear", self.spectrum)
        for check in (self.deflection, self.min_depth, self.compression):
            form.addRow(check)
        return box

    def _options_box(self) -> QGroupBox:
        s = self.settings
        box = QGroupBox("Auto Design options")
        form = QFormLayout(box)
        self.same_length = self._real(0, 20, s.same_bars_length_m)
        self.no_extra = QCheckBox("No extra bottom bars")
        self.match = QCheckBox("Same diameters along continuous beams")
        self.larger = QCheckBox("Larger bars or more legs if the tables fail")
        self.after_import = QCheckBox("Assign beam types after every Import")
        for check, value in (
            (self.no_extra, s.no_extra_bottom),
            (self.match, s.match_continuous),
            (self.larger, s.use_larger_bars),
            (self.after_import, s.assign_after_import),
        ):
            check.setChecked(value)
        self.same_stirrups = QComboBox()
        self.same_stirrups.addItems(STIRRUPS_SAME)
        self.same_stirrups.setCurrentText(s.stirrups_same)
        self.target = QDoubleSpinBox()
        self.target.setRange(0.50, 1.00)
        self.target.setSingleStep(0.05)
        self.target.setValue(s.target_ratio)
        self.target.setToolTip("Auto Design keeps needed / capacity at or below this value")
        form.addRow("Same bars in beams up to (m)", self.same_length)
        form.addRow("Same stirrups at", self.same_stirrups)
        form.addRow("Highest needed / capacity", self.target)
        for check in (self.no_extra, self.match, self.larger, self.after_import):
            form.addRow(check)
        return box

    def _rules_box(self) -> QGroupBox:
        box = QGroupBox("Rebar table by beam depth (mm)")
        layout = QVBoxLayout(box)
        self.dias = QLineEdit(", ".join(str(d) for d in self.settings.bar_dias_mm))
        row = QHBoxLayout()
        row.addWidget(QLabel("Available diameters:"))
        row.addWidget(self.dias)
        layout.addLayout(row)
        self.rules = QTableWidget(0, len(RULE_COLUMNS))
        self.rules.setHorizontalHeaderLabels([c[0] for c in RULE_COLUMNS])
        self.rules.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.rules.verticalHeader().hide()
        self.rules.setSelectionBehavior(QAbstractItemView.SelectRows)
        for rule in self.settings.rules:
            self._add_rule(rule)
        layout.addWidget(self.rules)
        row = QHBoxLayout()
        for text, slot, tip in (
            ("Add Row", self._copy_row, "Copy the selected row, or the last one"),
            ("Remove Row", self._remove_row, "Remove the selected row"),
            ("Rows From Beams", self._rows_from_beams, "One row for each depth in this project"),
            ("Reset Table", self._reset_rules, "Back to the original table"),
        ):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(QLabel("A beam uses the first row whose depth is not less than its own depth. Sp. = spacing."))
        return box

    def _legs_box(self) -> QGroupBox:
        box = QGroupBox("Stirrup legs and bars per layer by beam width")
        layout = QHBoxLayout(box)
        self.leg_table = QTableWidget(0, 3)
        self.leg_table.setHorizontalHeaderLabels(["Width up to (mm)", "Stirrup legs", "Bars in each layer (0 = auto)"])
        self.leg_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.leg_table.verticalHeader().hide()
        self.leg_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        for rule in self.settings.leg_rules:
            self._add_legs(rule.max_width_mm, rule.legs, rule.bars_per_layer)
        layout.addWidget(self.leg_table, 1)
        column = QVBoxLayout()
        add, remove = QPushButton("Add Row"), QPushButton("Remove Row")
        add.clicked.connect(lambda _=False: self._add_legs("", "", 0))
        remove.clicked.connect(lambda _=False: self._remove_legs())
        for button in (add, remove):
            button.setAutoDefault(False)
            column.addWidget(button)
        column.addStretch(1)
        column.addWidget(QLabel("Every leg needs a main bar at\nthe top and the bottom. A fixed\nnumber of bars fills the outer\nlayer first."))
        layout.addLayout(column)
        box.setMaximumHeight(210)
        return box

    def _add_legs(self, width, legs, bars) -> None:
        row = self.leg_table.rowCount()
        self.leg_table.insertRow(row)
        for col, value in enumerate((width, legs, bars)):
            item = QTableWidgetItem(str(value))
            item.setTextAlignment(Qt.AlignCenter)
            self.leg_table.setItem(row, col, item)

    def _remove_legs(self) -> None:
        if self.leg_table.currentRow() >= 0 and self.leg_table.rowCount() > 1:
            self.leg_table.removeRow(self.leg_table.currentRow())

    def _read_legs(self) -> list[LegRule]:
        rules = []
        for row in range(self.leg_table.rowCount()):
            width, legs, bars = (self.leg_table.item(row, col).text().strip() for col in range(3))
            if not (width.isdigit() and legs.isdigit() and bars.isdigit()):
                raise ValueError(f"Stirrup legs, row {row + 1}: write a whole number in every cell.")
            if not 2 <= int(legs) <= 12:
                raise ValueError(f"Stirrup legs, row {row + 1}: legs must be from 2 to 12.")
            if int(bars) and int(bars) < int(legs):
                raise ValueError(f"Stirrup legs, row {row + 1}: bars in each layer must be 0, or at least the number of legs.")
            rules.append(LegRule(int(width), int(legs), int(bars)))
        return sorted(rules, key=lambda r: r.max_width_mm)

    # ---- widgets -------------------------------------------------------------
    @staticmethod
    def _real(low: float, high: float, value: float) -> QDoubleSpinBox:
        box = QDoubleSpinBox()
        box.setDecimals(1)
        box.setRange(low, high)
        box.setValue(value)
        return box

    @staticmethod
    def _whole(low: int, high: int, value: int, step: int) -> QSpinBox:
        box = QSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setValue(value)
        return box

    # ---- rebar table ---------------------------------------------------------
    def _add_rule(self, rule: RebarRule) -> None:
        row = self.rules.rowCount()
        self.rules.insertRow(row)
        for col, (_, name) in enumerate(RULE_COLUMNS):
            item = QTableWidgetItem(str(getattr(rule, name)))
            item.setTextAlignment(Qt.AlignCenter)
            self.rules.setItem(row, col, item)

    def _copy_row(self) -> None:
        source = self.rules.currentRow() if self.rules.currentRow() >= 0 else self.rules.rowCount() - 1
        values = [self.rules.item(source, c).text() for c in range(len(RULE_COLUMNS))]
        self._add_rule(RebarRule(*values))
        self.rules.selectRow(self.rules.rowCount() - 1)

    def _remove_row(self) -> None:
        if self.rules.currentRow() >= 0 and self.rules.rowCount() > 1:
            self.rules.removeRow(self.rules.currentRow())

    def _set_rules(self, rules: list[RebarRule]) -> None:
        self.rules.setRowCount(0)
        for rule in rules:
            self._add_rule(rule)

    def _reset_rules(self) -> None:
        self._set_rules(default_rules())

    def _rows_from_beams(self) -> None:
        if not self.depths:
            QMessageBox.information(self, "Rebar table", "There are no beams in this project yet.")
            return
        try:
            rules = self._read_rules()
        except ValueError as exc:
            QMessageBox.warning(self, "Rebar table", str(exc))
            return
        used = [next((r for r in rules if d <= r.max_depth_mm), rules[-1]) for d in self.depths]
        self._set_rules([replace(rule, max_depth_mm=depth) for rule, depth in zip(used, self.depths)])

    def _read_dias(self) -> list[int]:
        try:
            dias = sorted({int(x) for x in self.dias.text().replace(";", ",").split(",") if x.strip()})
        except ValueError:
            raise ValueError("Available diameters: write whole numbers separated by commas.") from None
        unknown = [d for d in dias if d not in BAR_DIAMETERS_MM]
        if unknown or not dias:
            known = ", ".join(str(d) for d in BAR_DIAMETERS_MM)
            raise ValueError(f"Available diameters: choose from {known}.")
        return dias

    def _read_rules(self) -> list[RebarRule]:
        """The table, checked. Raises ValueError with the row that is wrong."""
        rules = []
        for row in range(self.rules.rowCount()):
            values = {}
            for col, (title, name) in enumerate(RULE_COLUMNS):
                text = self.rules.item(row, col).text().strip()
                if not text.isdigit():
                    raise ValueError(f"Rebar table, row {row + 1}, {title.replace(chr(10), ' ')}: '{text}' is not a number.")
                values[name] = int(text)
            rule = RebarRule(**values)
            problem = None
            for low, high, title in (
                (rule.main_min, rule.main_max, "main bar diameter"),
                (rule.stirrup_min, rule.stirrup_max, "stirrup diameter"),
                (rule.spacing_min, rule.spacing_max, "stirrup spacing"),
                (rule.side_min_no, rule.side_max_no, "number of side bars"),
                (rule.side_min, rule.side_max, "side bar diameter"),
            ):
                if low > high:
                    problem = f"the minimum {title} is larger than the maximum"
            if rule.max_layers not in (1, 2):
                problem = "main bar layers must be 1 or 2"
            elif rule.spacing_step < 5 or rule.spacing_min < 50:
                problem = "the spacing step must be at least 5 and the spacing at least 50"
            if problem:
                raise ValueError(f"Rebar table, row {row + 1}: {problem}.")
            rules.append(rule)
        rules.sort(key=lambda r: r.max_depth_mm)
        return rules

    # ---- result --------------------------------------------------------------
    def _apply_and_design(self) -> None:
        self.design_now = True
        self.accept()
        self.design_now = self.result() == QDialog.Accepted

    def accept(self) -> None:
        try:
            self._result = self._read()
        except ValueError as exc:
            QMessageBox.warning(self, "Design Settings", str(exc))
            return
        super().accept()

    def _read(self) -> DesignSettings:
        dias, rules = self._read_dias(), self._read_rules()
        for number, rule in enumerate(rules, start=1):
            for low, high, title in (
                (rule.main_min, rule.main_max, "main bars"),
                (rule.stirrup_min, rule.stirrup_max, "stirrups"),
                (rule.side_min, rule.side_max, "side bars"),
            ):
                if not any(low <= d <= high for d in dias):
                    raise ValueError(f"Rebar table, row {number}: no available diameter from {low} to {high} for {title}.")
        top, bottom, side = (float(c.value()) for c in self.covers)
        zone = self.zone.value()
        return replace(
            self.settings,
            bar_dias_mm=dias,
            rules=rules,
            use_larger_bars=self.larger.isChecked(),
            same_bars_length_m=self.same_length.value(),
            no_extra_bottom=self.no_extra.isChecked(),
            match_continuous=self.match.isChecked(),
            stirrups_same=self.same_stirrups.currentText(),
            leg_rules=self._read_legs(),
            target_ratio=self.target.value(),
            cover_top_mm=top,
            cover_bot_mm=bottom,
            cover_side_mm=side,
            aggregate_mm=float(self.aggregate.value()),
            end_zone_ratio=self.settings.end_zone_ratio if zone == self._zone_shown else zone,
            bottom_zone_ratio=self.bottom_zone.value(),
            stirrup_zone_ratio=self.stirrup_zone.value(),
            check_min_depth=self.min_depth.isChecked(),
            use_compression_steel=self.compression.isChecked(),
            check_deflection=self.deflection.isChecked(),
            deflection_limit=self.long_limit.currentData(),
            sustained_live=self.sustained.value() / 100,
            spectrum_limit=self.spectrum.currentData(),
            assign_after_import=self.after_import.isChecked(),
            override_materials=self.override.isChecked(),
            fc_mpa=self.fc.value(),
            fy_mpa=self.fy.value(),
            fyt_mpa=self.fyt.value(),
            fyl_mpa=self.fyl.value(),
            lightweight=self.lightweight.isChecked(),
            wc_kg_m3=self.wc.value(),
        )

    def values(self) -> DesignSettings:
        return self._result or self._read()
