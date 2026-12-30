from __future__ import annotations

from collections import Counter
from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QSplitter,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from rc_beam_designer.app.controller import AppController
from rc_beam_designer.app.project_io import EXTENSION
from rc_beam_designer.design.quantities import total
from rc_beam_designer.design.types import group_beams
from rc_beam_designer.design.reasons import reason_text, reasons
from rc_beam_designer.design.zones import bar_limits
from rc_beam_designer.models.beam import BeamModel, bars_text, side_text, stirrups_text
from rc_beam_designer.ui.model_check_dialog import ModelCheckDialog
from rc_beam_designer.ui.beam_table_model import REASON_COLUMN, TYPE_COLUMN, BeamFilterModel, BeamTableModel, StatusDelegate
from rc_beam_designer.ui.capacity_table_model import CapacityTableModel
from rc_beam_designer.ui.choose_type_dialog import ChooseTypeDialog
from rc_beam_designer.ui.design_editor import BeamDesignEditor
from rc_beam_designer.ui.diagram_view import DiagramView
from rc_beam_designer.ui.dialogs import ComboDialog, DesignSettingsDialog
from rc_beam_designer.ui.plan_view import PlanView
from rc_beam_designer.ui.report_settings_dialog import ReportSettingsDialog
from rc_beam_designer.reporting.report_generator import group_rows, quantity_rows
from rc_beam_designer.ui.style import RATIO_COLORS, RATIO_MEANING, STATUS_COLORS
from rc_beam_designer.ui.types_dialog import BeamTypesDialog
from rc_beam_designer.utils.paths import default_output_dir

APP_NAME = "RC Beam Designer"
FILE_FILTER = f"RC Beam Designer project (*{EXTENSION})"
ALL_STORIES, ALL_STATUSES, ALL_TYPES = "All stories", "All statuses", "All types"


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.controller = controller
        self.resize(1500, 860)
        self._build_actions()
        self._build_body()
        self.refresh()
        if controller.offline_mode:
            self.log_message("Offline mode: sample beams are used instead of ETABS.")
            self.on_import()

    # ---- layout ------------------------------------------------------------
    def _action(self, text: str, slot, tip: str, key=None) -> QAction:
        action = QAction(text, self)
        action.triggered.connect(lambda _checked=False: slot())
        action.setToolTip(tip)
        action.setStatusTip(tip)
        if key:
            action.setShortcut(QKeySequence(key))
        return action

    def _build_actions(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self._action("&New", self.on_new, "Start an empty project", QKeySequence.New))
        file_menu.addAction(self._action("&Open...", self.on_open, "Open a saved project", QKeySequence.Open))
        file_menu.addAction(self._action("&Save", self.on_save, "Save the project", QKeySequence.Save))
        file_menu.addAction(self._action("Save &As...", self.on_save_as, "Save with a new name", "Ctrl+Shift+S"))
        file_menu.addSeparator()
        file_menu.addAction(self._action("E&xit", self.close, "Close the program"))

        self.act_connect = self._action("Connect to ETABS", self.on_connect, "Attach to the running ETABS")
        self.act_import = self._action(
            "Import Selected Beams", self.on_import, "Import the beams selected in ETABS, or update them"
        )
        self.act_check = self._action(
            "Model Check", self.on_model_check, "Look for problems in the ETABS model: combinations, earthquake, stiffness"
        )
        self.act_auto = self._action(
            "Auto Design", self.on_auto_design, "Choose bars and stirrups for the selected beams, or for all"
        )
        self.act_types = self._action("Beam Types", self.on_types, "The fixed table of beam types")
        self.act_assign = self._action(
            "Assign Types", self.on_assign_types, "Give the selected beams, or all, the best type from the table"
        )
        self.act_choose = self._action(
            "Choose Type", self.on_choose_type, "Pick the type of the selected beams by hand and see whether it passes"
        )
        self.act_edit = self._action("Edit Beam", self.on_edit, "Change the bars of the selected beam")
        self.act_remove = self._action(
            "Remove Selected", self.on_remove_selected, "Remove the selected beams from this list", QKeySequence.Delete
        )
        self.act_clear = self._action("Remove All", self.on_remove_all, "Remove all beams from this list")
        self.act_settings = self._action("Design Settings", self.on_settings, "Materials, cover, rebar table and design options")
        self.act_report = self._action("Report", self.on_report, "Word report for the selected beams, or for all")
        self.act_export = self._action("Export Excel", self.on_export, "Summary table of all beams")

        self.act_cad = self._action(
            "Export CAD", self.on_export_cad, "DXF with the beam schedule, sections, standard details and a plan for each story"
        )

        bar = self.addToolBar("Main")
        bar.setMovable(False)
        groups = [
            (self.act_connect, self.act_check, self.act_import),
            (self.act_settings, self.act_auto, self.act_edit),
            (self.act_types, self.act_assign, self.act_choose),
            (self.act_remove, self.act_clear),
            (self.act_report, self.act_export, self.act_cad),
        ]
        for i, group in enumerate(groups):
            if i:
                bar.addSeparator()
            bar.addActions(group)

    def _build_body(self) -> None:
        self.story_filter, self.status_filter, self.type_filter = QComboBox(), QComboBox(), QComboBox()
        self.text_filter = QLineEdit()
        self.story_filter.setMinimumWidth(150)
        self.status_filter.addItems([ALL_STATUSES, *STATUS_COLORS])
        self.text_filter.setPlaceholderText("Search beam, story or section")
        self.text_filter.setClearButtonEnabled(True)
        filters = QHBoxLayout()
        for widget in (self.story_filter, self.type_filter, self.status_filter):
            filters.addWidget(widget)
        filters.addWidget(self.text_filter, 1)

        self.model, self.proxy = BeamTableModel(), BeamFilterModel()
        self.table = self._table(self.model, self.proxy, QAbstractItemView.ExtendedSelection)
        self.table.viewport().installEventFilter(self)
        self.table.clicked.connect(self._cell_clicked)
        self.capacity, self.capacity_proxy = CapacityTableModel(), BeamFilterModel()
        self.capacity_table = self._table(self.capacity, self.capacity_proxy, QAbstractItemView.SingleSelection)
        self.capacity_table.clicked.connect(
            lambda i: self._select_beam(self.capacity.beam_at(self.capacity_proxy.mapToSource(i).row()).id)
        )
        capacity_page = QWidget()
        page = QVBoxLayout(capacity_page)
        page.setContentsMargins(0, 6, 0, 0)
        page.addWidget(QLabel("Needed / capacity in each zone.   " + "   ".join(
            f'<span style="color:{RATIO_COLORS[level]}">■ {text}</span>' for level, text in RATIO_MEANING.items()
        )))
        page.addWidget(self.capacity_table)

        self.plan = PlanView()
        self.plan.beam_selected.connect(self._select_beam)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.table, "Beams")
        self.tabs.addTab(capacity_page, "Needed / Capacity")
        self.tabs.addTab(self.plan, "Plan View")
        self.groups_table, self.quantity_table = self._report_table(), self._report_table()
        self.groups_table.cellClicked.connect(lambda row, _: self._select_group(row))
        self.tabs.addTab(self._page("Click a row to select its beams in the Beams tab.", self.groups_table), "Types")
        self.tabs.addTab(
            self._page(
                "Net quantities. Concrete is measured between support faces. Laps, end anchorage and waste are not included.",
                self.quantity_table,
            ),
            "Quantities",
        )
        self.tabs.setDocumentMode(False)

        self.details, self.log = QTextEdit(), QTextEdit()
        self.details.setReadOnly(True)
        self.log.setReadOnly(True)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.addWidget(QLabel("Beam details"))
        side_layout.addWidget(self.details, 3)
        self.diagram = DiagramView()
        side_layout.addWidget(self.diagram, 2)
        side_layout.addWidget(QLabel("Messages"))
        side_layout.addWidget(self.log, 1)

        splitter = QSplitter(Qt.Horizontal)
        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 6, 0, 0)
        main_layout.addLayout(filters)
        main_layout.addWidget(self.tabs)
        splitter.addWidget(main)
        splitter.addWidget(side)
        splitter.setSizes([1080, 420])
        self.setCentralWidget(splitter)
        self.summary = QLabel()
        self.statusBar().addPermanentWidget(self.summary)

        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.story_filter.currentTextChanged.connect(self._apply_filters)
        self.status_filter.currentTextChanged.connect(self._apply_filters)
        self.type_filter.currentTextChanged.connect(self._apply_filters)
        self.text_filter.textChanged.connect(self._apply_filters)

    def _table(self, model, proxy: BeamFilterModel, selection) -> QTableView:
        proxy.setSourceModel(model)
        table = QTableView()
        table.setModel(proxy)
        table.setItemDelegateForColumn(0, StatusDelegate(table))
        table.setSortingEnabled(True)
        table.sortByColumn(1, Qt.AscendingOrder)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(selection)
        table.verticalHeader().hide()
        table.setAlternatingRowColors(True)
        table.doubleClicked.connect(self._cell_double_clicked)
        return table

    @staticmethod
    def _report_table() -> QTableWidget:
        table = QTableWidget()
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().hide()
        return table

    @staticmethod
    def _page(text: str, widget: QWidget) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(QLabel(text))
        layout.addWidget(widget)
        return page

    @staticmethod
    def _fill(table: QTableWidget, rows: list[list[str]]) -> None:
        table.clear()
        table.setRowCount(len(rows) - 1)
        table.setColumnCount(len(rows[0]))
        table.setHorizontalHeaderLabels(rows[0])
        for i, row in enumerate(rows[1:]):
            for j, text in enumerate(row):
                item = QTableWidgetItem(text)
                if text in STATUS_COLORS:
                    item.setForeground(QColor(STATUS_COLORS[text]))
                if row[0] == "Total":
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                table.setItem(i, j, item)
        table.resizeColumnsToContents()

    # ---- type cell -----------------------------------------------------------
    def eventFilter(self, watched, event) -> bool:
        """A press on the Type cell of one of several selected beams keeps them all selected."""
        if (
            event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton
            and event.modifiers() == Qt.NoModifier and watched is self.table.viewport()
        ):
            index = self.table.indexAt(event.position().toPoint())
            rows = self.table.selectionModel().selectedRows()
            if index.isValid() and index.column() == TYPE_COLUMN and len(rows) > 1 and index.row() in {r.row() for r in rows}:
                QTimer.singleShot(0, self.on_choose_type)
                return True
        return super().eventFilter(watched, event)

    def _cell_clicked(self, index) -> None:
        if index.column() == TYPE_COLUMN and QApplication.keyboardModifiers() == Qt.NoModifier:
            self.on_choose_type()

    def _cell_double_clicked(self, index) -> None:
        if self.sender() is not self.table or index.column() != TYPE_COLUMN:
            self.on_edit()

    # ---- refresh -------------------------------------------------------------
    def stories(self) -> list[str]:
        """ETABS story names, top story first."""
        levels: dict[str, float] = {}
        for beam in self.controller.beams:
            levels[beam.story] = max(beam.elevation_m, levels.get(beam.story, beam.elevation_m))
        return sorted(levels, key=lambda s: -levels[s])

    def refresh(self) -> None:
        """Show the current project. The selection is kept."""
        selected = self.selected_ids()
        self._fixes: dict[str, str] = {}
        c = self.controller
        self.marks = c.cad_marks()
        self.model.set_data(c.beams, c.results, {b.id: c.quantities(b) for b in c.beams}, self.marks)
        self.capacity.set_data(c.beams, c.results)
        stories, current = self.stories(), self.story_filter.currentText()
        self.story_filter.blockSignals(True)
        self.story_filter.clear()
        self.story_filter.addItems([ALL_STORIES, *stories])
        self.story_filter.setCurrentText(current if current in stories else ALL_STORIES)
        self.story_filter.blockSignals(False)
        current = self.type_filter.currentText()
        self.groups = group_beams(c.beams)
        names = [g.name for g in self.groups if g.beams[0].beam_type]
        self.type_filter.blockSignals(True)
        self.type_filter.clear()
        self.type_filter.addItems([ALL_TYPES, *names])
        self.type_filter.setCurrentText(current if current in names else ALL_TYPES)
        self.type_filter.blockSignals(False)
        ratio = c.settings.ratios
        self._fill(self.groups_table, group_rows(self.groups, c.results, ratio, self.marks))
        self._fill(self.quantity_table, quantity_rows(c.beams, ratio))
        self._apply_filters()
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(REASON_COLUMN, min(self.table.columnWidth(REASON_COLUMN), 420))
        self.capacity_table.resizeColumnsToContents()
        self.plan.set_data(c.beams, c.results, stories)
        self._select_ids(selected)
        self._selection_changed()

        q = total(c.quantities(b) for b in c.beams)
        counts = Counter(r.status for r in c.results.values())
        self.summary.setText(
            f"{len(c.beams)} beams   steel {q.steel_t:.3f} t   concrete {q.concrete_m3:.2f} m³   {q.ratio_t_m3:.3f} t/m³   "
            + "   ".join(f'<b style="color:{color}">{counts[s]} {s}</b>' for s, color in STATUS_COLORS.items())
        )
        has_beams = bool(c.beams)
        for action in (self.act_auto, self.act_assign, self.act_clear, self.act_report, self.act_export, self.act_cad):
            action.setEnabled(has_beams)
        self._update_title()

    def _update_title(self) -> None:
        name = self.controller.path.name if self.controller.path else "Untitled"
        self.setWindowTitle(f"{name}{' *' if self.controller.dirty else ''} - {APP_NAME} (ACI 318-19, SI)")

    def _apply_filters(self) -> None:
        story, status = self.story_filter.currentText(), self.status_filter.currentText()
        beam_type = self.type_filter.currentText()
        for proxy in (self.proxy, self.capacity_proxy):
            proxy.set_filters(
                "" if story == ALL_STORIES else story,
                "" if status == ALL_STATUSES else status,
                "" if beam_type == ALL_TYPES else beam_type,
                self.text_filter.text(),
            )

    def log_message(self, text: str) -> None:
        self.log.append(text)

    def show_error(self, title: str, exc: Exception) -> None:
        text = str(exc)
        if isinstance(exc, PermissionError):
            text = f"Cannot write the file. Close it in Word or Excel, then try again.\n{exc.filename}"
        QMessageBox.critical(self, title, text)
        self.log_message(text)

    # ---- selection -------------------------------------------------------------
    def selected_ids(self) -> list[str]:
        rows = self.table.selectionModel().selectedRows()
        return [self.model.beams[self.proxy.mapToSource(i).row()].id for i in rows]

    def _select_ids(self, ids: list[str]) -> None:
        selection = self.table.selectionModel()
        wanted = set(ids)
        for row, beam in enumerate(self.model.beams):
            index = self.proxy.mapFromSource(self.model.index(row, 0))
            if beam.id in wanted and index.isValid():
                selection.select(index, QItemSelectionModel.Select | QItemSelectionModel.Rows)

    def _select_beam(self, beam_id: str) -> None:
        """A beam was clicked in the plan."""
        if beam_id not in self._visible_ids():
            self.story_filter.setCurrentText(ALL_STORIES)
            self.status_filter.setCurrentText(ALL_STATUSES)
            self.type_filter.setCurrentText(ALL_TYPES)
            self.text_filter.clear()
        self.table.clearSelection()
        self._select_ids([beam_id])
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.table.scrollTo(rows[0])

    def _select_group(self, row: int) -> None:
        for box in (self.story_filter, self.status_filter, self.type_filter):
            box.setCurrentIndex(0)
        self.text_filter.clear()
        self.table.clearSelection()
        self._select_ids([b.id for b in self.groups[row].beams])

    def _visible_ids(self) -> set[str]:
        return {
            self.model.beams[self.proxy.mapToSource(self.proxy.index(r, 0)).row()].id
            for r in range(self.proxy.rowCount())
        }

    def _selection_changed(self) -> None:
        ids = self.selected_ids()
        self.act_edit.setEnabled(len(ids) == 1)
        self.act_remove.setEnabled(bool(ids))
        self.act_choose.setEnabled(bool(ids))
        if not ids:
            self.details.clear()
            self.diagram.set_beam(None)
            return
        beam = self.controller.get_beam(ids[0])
        self.plan.select(beam)
        self.details.setHtml(self._details(beam))
        self.diagram.set_beam(beam, self.controller.results[beam.id], bar_limits(beam, self.controller.settings.ratios))

    def _details(self, beam: BeamModel) -> str:
        result = self.controller.results[beam.id]
        g, q = beam.geometry, self.controller.quantities(beam)
        x = result.deflection
        deflection = (
            f"Deflection: live {x.live_mm:.1f} / {x.live_limit_mm:.1f} mm, long-term {x.long_term_mm:.1f} / "
            f"{x.long_limit_mm:.1f} mm<br>" if x else ""
        )
        by_hand = ", chosen by hand" if beam.design_mode == "Manual" else ""
        kind = f"Type {beam.beam_type}{by_hand}" if beam.beam_type else f"Bars by: {beam.design_mode}"
        rows = "".join(
            f"<tr><td>{zone.name}</td><td align=right>{zone.demands.mu_pos_kN_m:.0f}</td>"
            f"<td align=right>{zone.demands.mu_neg_kN_m:.0f}</td><td align=right>{zone.demands.vu_kN:.0f}</td>"
            f"<td align=right>{zone.demands.tu_kN_m:.1f}</td>"
            f"<td align=right>{result.zones[zone.name].max_utilization:.2f}</td>"
            f'<td><b style="color:{STATUS_COLORS[result.zones[zone.name].status]}">{result.zones[zone.name].status}</b></td></tr>'
            for zone in beam.zones
        )
        why = ""
        if result.status != "PASS":
            items = "".join(
                f'<li style="color:{STATUS_COLORS["FAIL" if r.fails else "REVIEW"]}">{escape(r.short)}</li>'
                for r in reasons(beam, result)
            )
            why = f"<p><b>{'Why it fails' if result.status == 'FAIL' else 'What to check'}</b></p><ul>{items}</ul>"
            if result.status == "FAIL":
                why += f"<p><b>Fix:</b> {escape(self._fix(beam))}</p>"
        notes = "".join(f"<li>{w}</li>" for w in result.warnings + beam.notes + [beam.design_note] if w)
        return (
            f'<h3>{beam.story} - {beam.label} <span style="color:{STATUS_COLORS[result.status]}">{result.status}</span></h3>'
            f"{why}"
            f"<p>{kind}. CAD mark {self.marks.get(beam.id, '-')}. Unique name {beam.id}, section {beam.section_name}<br>"
            f"{g.shape} b = {g.b_mm:.0f}, bw = {g.bw_mm:.0f}, h = {g.h_mm:.0f} mm<br>"
            f"{beam.support}, clear span {beam.clear_span_m:.2f} m, length {beam.length_m:.2f} m</p>"
            f"<p><b>Top</b> {bars_text(beam, 'top')}<br><b>Bottom</b> {bars_text(beam, 'bot')}<br>"
            f"<b>Side</b> {side_text(beam)}<br><b>Stirrups</b> {stirrups_text(beam)} mm</p>"
            f"<p>Bars: through + (extra left / middle / right).<br>"
            f"{deflection}Steel {q.steel_t:.3f} t, concrete {q.concrete_m3:.2f} m³, {q.ratio_t_m3:.3f} t/m³</p>"
            "<table cellpadding=4><tr><th>Zone</th><th>Mu+</th><th>Mu-</th><th>Vu</th><th>Tu</th><th>Ratio</th><th></th></tr>"
            f"{rows}</table><p>Forces in kN and m. Left is the I-end.</p><ul>{notes}</ul>"
        )

    def _fix(self, beam: BeamModel) -> str:
        """The advice for a failing beam. Kept until the project changes, because it takes a moment."""
        if beam.id not in self._fixes:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self._fixes[beam.id] = self.controller.fix_advice(beam.id)
            finally:
                QApplication.restoreOverrideCursor()
        return self._fixes[beam.id]

    # ---- project ---------------------------------------------------------------
    def _may_discard(self) -> bool:
        """Offer to save first. False means stay in the current project."""
        if not self.controller.dirty or not self.controller.beams:
            return True
        answer = QMessageBox.question(
            self,
            APP_NAME,
            "Save the changes to this project?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Save:
            return self.on_save()
        return answer == QMessageBox.Discard

    def closeEvent(self, event) -> None:
        if self._may_discard():
            event.accept()
        else:
            event.ignore()

    def on_new(self) -> None:
        if self._may_discard():
            self.controller.new_project()
            self.refresh()

    def on_open(self) -> None:
        if not self._may_discard():
            return
        folder = self.controller.path.parent if self.controller.path else default_output_dir()
        path, _ = QFileDialog.getOpenFileName(self, "Open project", str(folder), FILE_FILTER)
        if not path:
            return
        try:
            self.controller.open_project(Path(path))
        except Exception as exc:
            self.show_error("Open error", exc)
            return
        self.refresh()
        self.log_message(f"Opened {path}")

    def on_save(self) -> bool:
        return self._save(self.controller.path) if self.controller.path else self.on_save_as()

    def on_save_as(self) -> bool:
        folder = default_output_dir()
        folder.mkdir(parents=True, exist_ok=True)
        start = self.controller.path or folder / f"Beams{EXTENSION}"
        path, _ = QFileDialog.getSaveFileName(self, "Save project", str(start), FILE_FILTER)
        if not path:
            return False
        target = Path(path)
        return self._save(target if target.suffix == EXTENSION else target.with_name(target.name + EXTENSION))

    def _save(self, path: Path) -> bool:
        try:
            self.controller.save_project(path)
        except Exception as exc:
            self.show_error("Save error", exc)
            return False
        self._update_title()
        self.log_message(f"Saved {path}")
        return True

    # ---- ETABS -------------------------------------------------------------------
    def on_connect(self) -> None:
        try:
            self.log_message(self.controller.connect_etabs())
        except Exception as exc:
            self.show_error("Connection error", exc)

    def on_model_check(self) -> None:
        if self.controller.offline_mode:
            QMessageBox.information(self, "Model Check", "Offline mode has no ETABS model to check.")
            return
        try:
            self._model_check(self.controller.list_combos(), before_import=False)
        except Exception as exc:
            self.show_error("Model check error", exc)

    def _model_check(self, combos, before_import: bool) -> bool:
        """Show what the check found. False if the user stops the import there."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            check = self.controller.check_model(combos)
        finally:
            QApplication.restoreOverrideCursor()
        for item in check.warnings:
            self.log_message(f"Model check - {item.title}: {item.text}")
        dialog = ModelCheckDialog(check, Path(self.controller.etabs.model_file()).name, before_import, self)
        return bool(dialog.exec())

    def on_import(self) -> None:
        c = self.controller
        combos: list[str] = []
        replace = c.offline_mode
        try:
            if not c.offline_mode:
                found = c.list_combos()
                if not self._model_check(found, before_import=True):
                    return
                dialog = ComboDialog(found, c.data.combos, self)
                if not dialog.exec():
                    return
                combos = dialog.selected()
                if c.gravity_only(found, combos) and QMessageBox.question(
                    self,
                    "Earthquake is left out",
                    "The model has earthquake combinations with results, and none of them is ticked. The beams would not be "
                    "designed for the earthquake.\n\nImport anyway?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                ) != QMessageBox.Yes:
                    return
                if c.is_other_model():
                    answer = QMessageBox.question(
                        self,
                        "Different model",
                        "The open ETABS model is not the one used for the beams in this list.\n\n"
                        "Remove the current beams and import from the open model?",
                    )
                    if answer != QMessageBox.Yes:
                        return
                    replace = True
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                new_ids, messages = c.import_beams(combos, replace)
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as exc:
            self.show_error("Import error", exc)
            return
        for message in messages:
            self.log_message(message)
        if c.settings.assign_after_import and c.types and not c.offline_mode:
            self._assign_imported(new_ids)
        else:
            self._design(new_ids)

    def _assign_imported(self, new_ids: list[str]) -> None:
        """Types from the table for every imported beam, except those with bars set by hand."""
        c = self.controller
        imported = [c.get_beam(i) for i in c.imported_ids]
        manual = [b for b in imported if b.design_mode == "Manual"]
        ids = [b.id for b in imported if b.design_mode != "Manual"]
        before = {b.id: b.beam_type for b in imported if b.id not in new_ids}
        progress = QProgressDialog("Assigning beam types...", "Stop", 0, len(ids), self)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(600)
        done, untyped = [], []
        for beam_id in ids:
            if progress.wasCanceled():
                break
            if not c.assign_type(beam_id):
                untyped.append(beam_id)
            done.append(beam_id)
            progress.setValue(len(done))
        progress.close()
        self.refresh()

        def names(beams: list[BeamModel]) -> str:
            return ", ".join(f"{b.story} {b.label}" for b in beams[:8]) + (f" and {len(beams) - 8} more" if len(beams) > 8 else "")

        changed = [c.get_beam(i) for i in done if i in before and c.get_beam(i).beam_type != before[i]]
        without = [c.get_beam(i) for i in untyped]
        failed = [b for b in imported if c.results[b.id].status == "FAIL"]
        lines = [f"{len(done) - len(untyped)} of {len(done)} beams follow a type from the table."]
        if before:
            lines.append(f"Type changed in {len(changed)} of the beams that were already here{': ' + names(changed) if changed else ''}.")
        if without:
            lines.append(f"No type fits: {names(without)}.{' Designed on their own.' if c.settings.design_untyped else ''}")
        if manual:
            lines.append(f"Bars set by hand were kept in {len(manual)} beams: {names(manual)}.")
        if failed:
            lines.append(f"FAIL: {names(failed)}.")
        if len(done) < len(ids):
            lines.append(f"Stopped: {len(ids) - len(done)} beams were not given a type. Use Assign Types for them.")
        for line in lines:
            self.log_message(line)
        for beam in without:
            self.log_message(f"{beam.story} {beam.label}: {beam.design_note}")
        QMessageBox.information(self, "Import", "\n\n".join(lines))

    # ---- beams ---------------------------------------------------------------------
    def _design(self, ids: list[str]) -> None:
        progress = QProgressDialog("Designing beams...", "Stop", 0, len(ids), self)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(600)
        done = 0
        for group in self.controller.design_groups(ids):
            if progress.wasCanceled():
                break
            self.controller.auto_design(*group)
            done += len(group)
            progress.setValue(done)
        progress.close()
        if ids:
            self.log_message(f"Designed {done} of {len(ids)} beams.")
        self.refresh()

    def on_auto_design(self) -> None:
        ids = self._without_manual(self.selected_ids() or [b.id for b in self.controller.beams], "Auto Design")
        if ids is not None:
            self._design(ids)

    def _without_manual(self, ids: list[str], title: str) -> list[str] | None:
        """Ask before replacing bars entered by hand. None means cancel."""
        manual = [i for i in ids if self.controller.get_beam(i).design_mode == "Manual"]
        if not manual:
            return ids
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(title)
        box.setText(f"{len(manual)} of these beams have bars you entered by hand.")
        keep = box.addButton("Keep My Bars", QMessageBox.AcceptRole)
        replace = box.addButton("Replace Them", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is keep:
            return [i for i in ids if i not in manual]
        return ids if box.clickedButton() is replace else None

    def on_types(self) -> None:
        dialog = BeamTypesDialog(self.controller, self)
        if dialog.exec():
            self._update_title()
            self.log_message(f"The beam table has {len(self.controller.types)} types.")
            if dialog.assign_now:
                self.table.clearSelection()
                self.on_assign_types()

    def on_assign_types(self) -> None:
        if not self.controller.types:
            QMessageBox.information(self, "Assign Types", "The beam table is empty. Open Beam Types to fill it.")
            return
        ids = self._without_manual(self.selected_ids() or [b.id for b in self.controller.beams], "Assign Types")
        if ids is None:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            fits = [self.controller.assign_type(i) for i in ids]
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh()
        self.log_message(f"{sum(fits)} of {len(fits)} beams follow a type from the table.")
        for beam_id in [i for i, ok in zip(ids, fits) if not ok]:
            beam = self.controller.get_beam(beam_id)
            self.log_message(f"{beam.story} {beam.label}: {beam.design_note}")

    def on_choose_type(self) -> None:
        ids = self.selected_ids()
        if not ids:
            return
        if not self.controller.same_size(ids):
            QMessageBox.information(
                self, "Choose Type", "Select beams of one size, and do not mix cantilevers with other beams."
            )
            return
        dialog = ChooseTypeDialog(self.controller, ids, self)
        if not dialog.names:
            QMessageBox.information(
                self, "Choose Type", "The beam table has no type of this size. Open Beam Types to add one."
            )
            return
        if not dialog.exec():
            return
        name = dialog.chosen()
        self.controller.choose_type(ids, name)
        self.refresh()
        for beam_id in ids:
            beam, result = self.controller.get_beam(beam_id), self.controller.results[beam_id]
            reason = "" if result.status == "PASS" else f". {reason_text(beam, result)}"
            self.log_message(f"{beam.story} {beam.label}: type {name} chosen by hand, {result.status}{reason}")

    def on_edit(self) -> None:
        ids = self.selected_ids()
        if len(ids) == 1:
            BeamDesignEditor(self.controller, self.controller.get_beam(ids[0]), self).exec()
            self.refresh()

    def _remove(self, ids: list[str], question: str) -> None:
        if QMessageBox.question(self, "Remove beams", question + "\nThe ETABS model is not changed.") == QMessageBox.Yes:
            self.controller.remove_beams(ids)
            self.refresh()
            self.log_message(f"Removed {len(ids)} beams.")

    def on_remove_selected(self) -> None:
        ids = self.selected_ids()
        if ids:
            self._remove(ids, f"Remove {len(ids)} selected beams from this list?")

    def on_remove_all(self) -> None:
        ids = [b.id for b in self.controller.beams]
        if ids:
            self._remove(ids, f"Remove all {len(ids)} beams from this list?")

    def on_settings(self) -> None:
        depths = sorted({round(b.geometry.h_mm) for b in self.controller.beams})
        dialog = DesignSettingsDialog(self.controller.settings, depths, self)
        if dialog.exec():
            self.controller.apply_settings(dialog.values())
            self.refresh()
            if dialog.design_now and self.controller.beams:
                self.table.clearSelection()
                self.on_auto_design()
            else:
                self.log_message("Design settings changed. Run Auto Design to use the new bar rules.")

    # ---- output ----------------------------------------------------------------------
    def on_report(self) -> None:
        dialog = ReportSettingsDialog(self.controller.data.meta, self.controller.short_note, self)
        if not dialog.exec():
            return
        self.controller.data.meta, out_dir, pdf = dialog.values()
        self.controller.short_note = short = dialog.short.isChecked()
        self.controller.dirty = True
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            out = self.controller.generate_report(out_dir, self.selected_ids() or None, pdf, short)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self.show_error("Report error", exc)
            return
        QApplication.restoreOverrideCursor()
        self._update_title()
        self.log_message(f"Report created: {out}")
        QMessageBox.information(self, "Report", f"Report created:\n{out}")

    def on_export_cad(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Export CAD")
        box.setText("Which text should the drawing use?")
        box.setInformativeText(
            "Office Arabic is written for the fonts sosa.shx and xarb.shx, as on your drawings. "
            "Without these fonts in AutoCAD, choose English."
        )
        arabic = box.addButton("Office Arabic", QMessageBox.AcceptRole)
        box.addButton("English", QMessageBox.AcceptRole)
        cancel = box.addButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() in (None, cancel):
            return
        self._export_cad(box.clickedButton() is arabic)

    def _export_cad(self, office_fonts: bool) -> None:
        folder = default_output_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Export CAD", str(folder / "beams.dxf"), "DXF drawing (*.dxf)")
        if not path:
            return
        try:
            written = self.controller.export_cad(path, office_fonts)
        except Exception as exc:
            self.show_error("CAD export error", exc)
            return
        self.log_message(f"Drawing exported: {written}")

    def on_export(self) -> None:
        folder = default_output_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self, "Export summary", str(folder / "beam_summary.xlsx"), "Excel (*.xlsx);;CSV (*.csv)"
        )
        if not path:
            return
        try:
            written = self.controller.export_summary(path)
        except Exception as exc:
            self.show_error("Export error", exc)
            return
        self.log_message(f"Summary exported: {written}")
