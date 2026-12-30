from __future__ import annotations

import copy
import datetime as dt
import json
import logging
from pathlib import Path
from typing import Iterable

from rc_beam_designer.app import project_io
from rc_beam_designer.app.project_io import ProjectData
from rc_beam_designer.design.auto_design import AutoDesigner, DesignOption
from rc_beam_designer.design.design_engine import RCBeamDesigner
from rc_beam_designer.design.lines import continuous_lines
from rc_beam_designer.design.office_types import office_types
from rc_beam_designer.design.quantities import Quantities, beam_quantities
from rc_beam_designer.design.types import TypeDesigner, TypeOption, schedule, size_key
from rc_beam_designer.design.zones import update_zones
from rc_beam_designer.integrations.etabs_client import ComboInfo, EtabsClient
from rc_beam_designer.integrations.model_check import QUAKE, ModelCheck, load_info
from rc_beam_designer.integrations.offline_data import sample_beams
from rc_beam_designer.models.beam import BeamModel, BeamResult, BeamType, DesignSettings, ProjectMeta
from rc_beam_designer.reporting.exporters import export_summary
from rc_beam_designer.reporting.report_generator import ReportGenerator
from rc_beam_designer.utils.paths import default_output_dir

logger = logging.getLogger(__name__)


class AppController:
    """The open project and everything that can be done with it."""

    def __init__(self, offline_mode: bool = False) -> None:
        self.offline_mode = offline_mode
        self.default_types_file = default_output_dir() / "beam_types.json"
        self.etabs = EtabsClient()
        self._combos: list[ComboInfo] = []  # of the open ETABS model, as last read
        self._model_check: ModelCheck | None = None
        self.preferences_file = default_output_dir() / "preferences.json"
        self.reporter = ReportGenerator()
        self.new_project()

    # ---- project ---------------------------------------------------------
    def new_project(self) -> None:
        self.data = ProjectData(meta=ProjectMeta(date_iso=dt.date.today().isoformat()))
        try:
            self.data.types = project_io.load_types(self.default_types_file) or office_types()
        except project_io.ProjectFileError as exc:
            logger.warning("%s", exc)
            self.data.types = office_types()
        self.results: dict[str, BeamResult] = {}
        self.imported_ids: list[str] = []  # by the last import
        self.path: Path | None = None
        self.dirty = False

    @property
    def beams(self) -> list[BeamModel]:
        return self.data.beams

    @property
    def settings(self) -> DesignSettings:
        return self.data.settings

    @property
    def engine(self) -> RCBeamDesigner:
        return RCBeamDesigner.from_settings(self.settings)

    def save_project(self, path: Path) -> None:
        project_io.save(path, self.data)
        self.path, self.dirty = path, False

    def open_project(self, path: Path) -> None:
        self.data = project_io.load(path)
        self.results = {}
        for beam in self.beams:
            self.check(beam.id)
        self.path, self.dirty = path, False

    # ---- ETABS -------------------------------------------------------------
    def connect_etabs(self) -> str:
        if self.offline_mode:
            return "Offline mode: sample beams are used instead of ETABS."
        self.etabs.connect()
        return f"Connected to ETABS: {self.etabs.model_file() or 'unsaved model'}"

    def list_combos(self) -> list[ComboInfo]:
        """Connect again each time, so a restarted ETABS is found."""
        self.etabs.connect()
        self._combos, self._model_check = self.etabs.list_combos(), None
        return self._combos

    def check_model(self, combos: list[ComboInfo]) -> ModelCheck:
        self._model_check = self.etabs.check_model(combos, self.settings.spectrum_limit)
        return self._model_check

    def gravity_only(self, combos: list[ComboInfo], chosen: list[str]) -> bool:
        """True if the model has earthquake combinations with results and none of them is chosen."""
        cases = self.etabs.load_cases
        quake = {n for n, c in cases.items() if c.design == QUAKE and not c.automatic}
        shaking = {c.name for c in combos if c.ultimate and not c.not_run and quake & set(c.cases)}
        return bool(shaking) and not shaking & set(chosen)

    def is_other_model(self) -> bool:
        """True if the open project has beams from a different ETABS model."""
        return bool(self.beams) and self.etabs.model_file() != self.data.model_file

    def import_beams(self, combos: list[str], replace: bool = False) -> tuple[list[str], list[str]]:
        """Import the ETABS selection. Returns the new beam ids and messages.

        Beams already in the project get the new geometry and forces, and keep
        their reinforcement.
        """
        if self.offline_mode:
            imported, skipped, warnings, model_file = sample_beams(), [], [], "Sample"
        else:
            imported = self.etabs.import_selected_rc_beams(combos)
            skipped, warnings, model_file = self.etabs.skipped, self.etabs.warnings, self.etabs.model_file()
        if replace:
            self.remove_beams([b.id for b in self.beams])
        existing = {b.id: i for i, b in enumerate(self.beams)}
        new_ids = []
        for beam in imported:
            beam.imported_materials = copy.copy(beam.materials)
            self._set_materials(beam)
            if beam.id in existing:
                old = self.beams[existing[beam.id]]
                for name in ("zones", "design_mode", "design_note", "beam_type"):
                    setattr(beam, name, getattr(old, name))
                self.beams[existing[beam.id]] = beam
            else:
                self.beams.append(beam)
                new_ids.append(beam.id)
            update_zones(beam, self.settings.ratios)
            self.check(beam.id)
        self.imported_ids = [b.id for b in imported]
        self.data.loads = load_info(self.etabs.load_cases, self._combos, combos, self._model_check) if self._combos and not self.offline_mode else None
        self.data.combos, self.data.model_file = list(combos), model_file
        self.dirty = True
        messages = [f"Imported {len(new_ids)} new beams, updated {len(imported) - len(new_ids)}."]
        messages += [f"WARNING: {w}" for w in warnings]
        messages += [f"Skipped {name}: {reason}" for name, reason in skipped]
        return new_ids, messages

    # ---- beams -------------------------------------------------------------
    def get_beam(self, beam_id: str) -> BeamModel:
        return next(b for b in self.beams if b.id == beam_id)

    def remove_beams(self, ids: Iterable[str]) -> None:
        gone = set(ids)
        self.data.beams = [b for b in self.beams if b.id not in gone]
        for beam_id in gone:
            self.results.pop(beam_id, None)
        self.dirty = True

    def check(self, beam_id: str) -> BeamResult:
        self.results[beam_id] = self.engine.check(self.get_beam(beam_id))
        return self.results[beam_id]

    def design_groups(self, ids: Iterable[str]) -> list[list[str]]:
        """Beams to design together: continuous lines, or single beams."""
        wanted = set(ids)
        beams = [b for b in self.beams if b.id in wanted]
        if not self.settings.match_continuous:
            return [[b.id] for b in beams]
        return [[b.id for b in line] for line in continuous_lines(beams)]

    def auto_design(self, *ids: str) -> None:
        """Design one group from design_groups."""
        AutoDesigner(self.engine, self.settings).design_line([self.get_beam(i) for i in ids])
        for beam_id in ids:
            self.check(beam_id)
        self.dirty = True

    def design_options(self, beam_id: str) -> list[DesignOption]:
        return AutoDesigner(self.engine, self.settings).options(self.get_beam(beam_id))

    def use_option(self, beam_id: str, option: DesignOption) -> None:
        beam = self.get_beam(beam_id)
        for zone, layout in zip(beam.zones, option.layouts):
            zone.reinforcement = copy.copy(layout)
        beam.design_mode, beam.design_note, beam.beam_type = "Manual", "", ""  # chosen by hand, so Auto Design asks first
        self.check(beam_id)
        self.dirty = True

    def quantities(self, beam: BeamModel) -> Quantities:
        return beam_quantities(beam, self.settings.ratios)

    # ---- beam types --------------------------------------------------------
    @property
    def types(self) -> list[BeamType]:
        return self.data.types

    def _type_designer(self) -> TypeDesigner:
        return TypeDesigner(AutoDesigner(self.engine, self.settings))

    def set_types(self, types: list[BeamType]) -> None:
        self.data.types = types
        self.dirty = True

    def suggest_types(self, per_size: int) -> list[BeamType]:
        return self._type_designer().suggest(self.beams, per_size)

    def assign_type(self, beam_id: str) -> bool:
        """Give the beam the best type. False if no type fits it."""
        fits = self._type_designer().assign(self.get_beam(beam_id), self.types)
        self.check(beam_id)
        self.dirty = True
        return fits

    def same_size(self, ids: list[str]) -> bool:
        return len({size_key(self.get_beam(i)) for i in ids}) == 1

    def type_options(self, ids: list[str]) -> list[TypeOption]:
        """The types these beams of one size can take, each with its check."""
        return self._type_designer().options([self.get_beam(i) for i in ids], self.types)

    def choose_type(self, ids: list[str], name: str) -> None:
        t = next(t for t in self.types if t.name == name)
        designer = self._type_designer()
        for beam_id in ids:
            designer.choose(self.get_beam(beam_id), t)
            self.check(beam_id)
        self.dirty = True

    def fix_advice(self, beam_id: str) -> str:
        return self._type_designer().fix(self.get_beam(beam_id), self.types)

    def _set_materials(self, beam: BeamModel) -> None:
        """Materials from ETABS, or the ones in the settings."""
        s, m = self.settings, copy.copy(beam.imported_materials)
        if s.override_materials:
            m.fc_mpa, m.fy_mpa, m.fyt_mpa, m.fyl_mpa = s.fc_mpa, s.fy_mpa, s.fyt_mpa, s.fyl_mpa
            m.wc_kg_m3 = s.wc_kg_m3 if s.lightweight else 2400.0
            # Table 19.2.4.1(a): 0.75 up to 1600 kg/m3, 1.0 from 2160 kg/m3
            m.lambda_c = min(max(0.00047 * m.wc_kg_m3, 0.75), 1.0)
        beam.materials = m

    def apply_settings(self, settings: DesignSettings) -> None:
        """Bars stay as they are until the beams are designed again."""
        names = ("override_materials", "fc_mpa", "fy_mpa", "fyt_mpa", "fyl_mpa", "lightweight", "wc_kg_m3")
        materials_changed = any(getattr(settings, n) != getattr(self.settings, n) for n in names)
        self.data.settings = settings
        for beam in self.beams:
            if materials_changed:
                self._set_materials(beam)
            update_zones(beam, settings.ratios)
            self.check(beam.id)
        self.dirty = True

    # ---- output ------------------------------------------------------------
    def generate_report(
        self, out_dir: str, selected_ids: list[str] | None = None, pdf: bool = True, short: bool = False
    ) -> Path:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        beams = [b for b in self.beams if not selected_ids or b.id in selected_ids]
        return self.reporter.generate(self.data, beams, self.results, out, pdf, short)

    @property
    def short_note(self) -> bool:
        """The kind of calculation note chosen last time; the short one at first."""
        try:
            return bool(json.loads(self.preferences_file.read_text(encoding="utf-8"))["short_note"])
        except (OSError, ValueError, KeyError, TypeError):
            return True

    @short_note.setter
    def short_note(self, value: bool) -> None:
        try:
            self.preferences_file.parent.mkdir(parents=True, exist_ok=True)
            self.preferences_file.write_text(json.dumps({"short_note": value}), encoding="utf-8")
        except OSError as exc:
            logger.warning("Preferences not saved: %s", exc)

    def cad_marks(self) -> dict[str, str]:
        """The mark of each beam in the drawing. It can change when other beams get another type."""
        return schedule(self.beams, self.types)[1]

    def export_cad(self, out_file: str, office_fonts: bool = True) -> Path:
        from rc_beam_designer.reporting.cad_export import export_dxf  # loaded only when it is used

        return export_dxf(self.beams, self.types, self.settings, Path(out_file), office_fonts)

    def export_summary(self, out_file: str) -> Path:
        return export_summary(self.beams, self.results, out_file, self.settings.ratios, self.cad_marks())
