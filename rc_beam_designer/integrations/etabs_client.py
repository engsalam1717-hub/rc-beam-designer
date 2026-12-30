from __future__ import annotations

import logging
import math
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

from rc_beam_designer.design.lines import SAME_LINE_COS
from rc_beam_designer.design.zones import derive_demands, envelope
from rc_beam_designer.integrations.model_check import LoadCase, ModelCheck, check_model
from rc_beam_designer.models.beam import BOTH_ENDS, CANTILEVER, ONE_END, SIMPLE, BeamModel, MaterialProps, SectionGeometry, StationResult

logger = logging.getLogger(__name__)

# Values from the CSI OAPI documentation.
UNITS_KN_M_C = 6  # eUnits.kN_m_C
SAME_STATION_M = 0.002
OBJECT_FRAME, OBJECT_AREA = 2, 5  # eObjType
SELECTABLE = {1: "PointObj", 2: "FrameObj", 4: "TendonObj", 5: "AreaObj", 7: "LinkObj"}
RELEASE_M3 = 5  # place in the lists of GetReleases: U1, U2, U3, R1, R2, R3
ORIENTATION_COLUMN, ORIENTATION_BEAM = 1, 2  # eFrameDesignOrientation: Column 1, Beam 2, Brace 3
PROCEDURE_CONCRETE = 2  # Concrete Frame Design
CASE_FINISHED = 4  # GetCaseStatus: 1 not run, 2 could not start, 3 not finished, 4 finished
COMBO_KINDS = {1: "Envelope", 2: "Absolute sum", 3: "SRSS", 4: "Range"}
FRAMING_TYPE = 1  # item of the concrete design overwrites
ITEM_OBJECT_ELM = 0  # eItemTypeElm.ObjectElm
NAME_IS_COMBO = 1  # eCNameType: LoadCase 0, LoadCombo 1
DEAD_PATTERNS = {1, 2}  # eLoadPatternType: Dead, SuperDead
LIVE_PATTERNS = {3, 4, 11, 13}  # Live, ReduceLive, Rooflive, PatternLive

# ETABS names its own combinations UDConS1, DStlS1 ... for strength and UDConD1, DStlD1 ... for deflection.
SERVICE_NAME = re.compile(r"SLS|SERV|D(?:CON|STL|CMP)D|ASD|DEFL|UNFACT|WORKING", re.IGNORECASE)
ULTIMATE_NAME = re.compile(r"ULS|ULT|STRENGTH|D(?:CON|STL|CMP)S", re.IGNORECASE)


class EtabsConnectionError(RuntimeError):
    pass


class EtabsApiError(RuntimeError):
    """An API call returned a nonzero code, or the frame cannot be used."""


@dataclass
class ComboInfo:
    name: str
    formula: str  # for example "1.2 Dead + 1.6 Live"
    ultimate: bool  # suggestion only; the user decides
    cases: list[str] = field(default_factory=list)  # load cases in it, also through other combinations
    not_run: list[str] = field(default_factory=list)  # those without results
    parts: list[str] = field(default_factory=list)  # other combinations inside it
    kind: int | None = 0  # 0 sum, 1 envelope, 2 absolute sum, 3 SRSS, 4 range; None = not read

    @property
    def full_formula(self) -> str:
        """The formula with the kind of combination, where it is not a plain sum."""
        if self.kind == 0:
            return self.formula
        return f"{COMBO_KINDS.get(self.kind, 'Kind not read, factors')}: {self.formula}"


@dataclass
class BeamEnd:
    """What ETABS has at one end of a beam."""

    rests_on: str  # column, wall, restraint or beam; empty if nothing is there
    on_support: bool  # a column, wall or restraint, not only a beam
    next_beam: str  # the beam that carries on in line with its moment, or empty
    released: bool

    @property
    def continuous(self) -> bool:
        return bool(self.next_beam)

    @property
    def in_span(self) -> bool:
        return self.continuous and not self.rests_on

    @property
    def text(self) -> str:
        place = f"on a {self.rests_on}" if self.rests_on else "without a support"
        if self.continuous:
            return f"{place}, continuous with {self.next_beam}"
        return f"{place}, {'pinned (M3 released)' if self.released else 'not continuous'}"


def unpack(result: Any, call: str) -> list[Any]:
    """Return the ByRef outputs of an OAPI call.

    comtypes returns [output 1, ..., output n, return code]: the code is LAST.
    """
    values = list(result) if isinstance(result, (list, tuple)) else [result]
    if not values or values[-1] != 0:
        raise EtabsApiError(f"{call} failed (return code {values[-1] if values else None})")
    return values[:-1]


class EtabsClient:
    """CSI ETABS OAPI client. Everything is read in kN, m."""

    def __init__(self) -> None:
        self.etabs_obj: Any | None = None
        self.sap_model: Any | None = None
        self.skipped: list[tuple[str, str]] = []
        self.warnings: list[str] = []  # about the whole import
        self._with_results: set[str] = set()
        self.load_cases: dict[str, LoadCase] = {}
        self._parts: list[str] = []  # beams that are one part of a longer span

    def connect(self) -> None:
        try:
            import comtypes.client

            helper = comtypes.client.CreateObject("ETABSv1.Helper")
            helper = helper.QueryInterface(comtypes.gen.ETABSv1.cHelper)
            self.etabs_obj = helper.GetObject("CSI.ETABS.API.ETABSObject")
            self.sap_model = self.etabs_obj.SapModel
            logger.info("Connected to running ETABS instance.")
        except Exception as exc:
            raise EtabsConnectionError(f"Failed to attach to running ETABS instance: {exc}") from exc

    @contextmanager
    def _reading(self) -> Iterator[Any]:
        """The model in kN, m. The user's units come back afterwards."""
        if self.sap_model is None:
            raise EtabsConnectionError("Not connected to ETABS.")
        model = self.sap_model
        try:
            original = model.GetPresentUnits()
        except Exception as exc:
            raise EtabsConnectionError("The connection to ETABS is lost. Connect again.") from exc
        try:
            unpack(model.SetPresentUnits(UNITS_KN_M_C), "SetPresentUnits")
            yield model
        except EtabsApiError as exc:
            raise EtabsConnectionError(str(exc)) from exc
        finally:
            model.SetPresentUnits(original)

    def model_file(self) -> str:
        try:
            return str(self.sap_model.GetModelFilename() or "")
        except Exception:
            logger.warning("Model file name not read", exc_info=True)
            return ""

    # ---- load combinations ---------------------------------------------
    def list_combos(self) -> list[ComboInfo]:
        with self._reading() as model:
            names = unpack(model.RespCombo.GetNameList(), "RespCombo.GetNameList")[1] or ()
            if not names:
                raise EtabsConnectionError("The model has no load combinations.")
            items = {str(n): self._combo_items(str(n)) for n in names}
            self.load_cases = self._read_cases()
            kinds = {name: self._combo_kind(name) for name in items}

        def parts_of(name: str, depth: int = 0) -> list[str]:
            inner = [str(case) for kind, case, _ in items.get(name, ()) if kind == NAME_IS_COMBO]
            deeper = [p for n in inner for p in parts_of(n, depth + 1)] if depth < 10 else []
            return list(dict.fromkeys(inner + deeper))

        def cases_of(name: str, depth: int = 0) -> list[str]:
            found: dict[str, None] = {}
            for kind, case, factor in items.get(name, ()):
                if kind != NAME_IS_COMBO:
                    if factor:
                        found[case] = None
                elif depth < 10:
                    found.update(dict.fromkeys(cases_of(case, depth + 1)))
            return list(found)

        inside = {name: cases_of(name) for name in items}
        return [
            ComboInfo(
                name,
                " + ".join(f"{factor:g} {case}" for _, case, factor in items[name]).replace("+ -", "- "),
                self._looks_ultimate(name, items),
                inside[name],
                [c for c in inside[name] if c in self.load_cases and not self.load_cases[c].finished],
                parts_of(name),
                kinds[name],
            )
            for name in items
        ]

    def _combo_kind(self, name: str) -> int | None:
        try:
            return int(unpack(self.sap_model.RespCombo.GetTypeOAPI(name), "GetTypeOAPI")[0])
        except Exception as exc:
            logger.warning("Type of combination '%s' not read: %s", name, exc)
            return None

    def _read_cases(self) -> dict[str, LoadCase]:
        """Empty if ETABS does not answer; the import itself does not need it."""
        try:
            model = self.sap_model
            _, names, status = unpack(model.Analyze.GetCaseStatus(), "GetCaseStatus")
            found = {}
            for name, state in zip(names or (), status or ()):
                kind, _, design, _, automatic = unpack(model.LoadCases.GetTypeOAPI_1(name), "GetTypeOAPI_1")[:5]
                found[str(name)] = LoadCase(int(kind), int(design), bool(automatic) or str(name).startswith("~"), int(state) == CASE_FINISHED)
            return found
        except Exception as exc:
            logger.warning("Load cases not read: %s", exc)
            return {}

    # ---- check of the model ---------------------------------------------
    def check_model(self, combos: list[ComboInfo], spectrum_limit: float) -> ModelCheck:
        with self._reading(), self._object_selection():
            return check_model(self, combos, spectrum_limit)

    @contextmanager
    def _object_selection(self) -> Iterator[None]:
        """Reading the ETABS tables can clear the selected objects. They are selected again afterwards."""
        before = self._selected_objects()
        try:
            yield
        finally:
            try:
                self._select_again(before)
            except Exception as exc:
                logger.warning("The selected objects of ETABS were not put back: %s", exc)

    def _selected_objects(self) -> list[tuple[int, str]]:
        _, types, names = unpack(self.sap_model.SelectObj.GetSelected(), "SelectObj.GetSelected")
        return [(int(t), str(n)) for t, n in zip(types or (), names or ())]

    def _select_again(self, objects: list[tuple[int, str]]) -> None:
        now = set(self._selected_objects())
        missing = [o for o in objects if o not in now]
        if not missing:
            return
        model = self.sap_model
        for kind, name in missing:
            group = SELECTABLE.get(kind)
            if group is None or getattr(model, group).SetSelected(name, True, 0):
                logger.warning("Object '%s' of ETABS was not selected again.", name)
        try:
            model.View.RefreshView(0, True)
        except Exception as exc:
            logger.debug("The ETABS view was not refreshed: %s", exc)

    def table_names(self, start: str) -> list[str]:
        keys = unpack(self.sap_model.DatabaseTables.GetAvailableTables(), "GetAvailableTables")[1]
        return [str(k) for k in keys or () if str(k).startswith(start)]

    def table(self, key: str) -> list[dict[str, str | None]]:
        """The rows of an ETABS table, in kN and m."""
        _, _, fields, count, data = unpack(self.sap_model.DatabaseTables.GetTableForDisplayArray(key, [], "All"), key)[:5]
        width = len(fields)
        return [dict(zip(fields, data[i * width:(i + 1) * width])) for i in range(int(count))]

    def spectrum_loads(self, name: str) -> list[tuple[str, float, float]]:
        """Direction, scale factor and angle of the loads of a response spectrum case."""
        _, axes, _, scales, _, angles = unpack(self.sap_model.LoadCases.ResponseSpectrum.GetLoads(name), "GetLoads")[:6]
        return [(str(a), float(s), float(g)) for a, s, g in zip(axes or (), scales or (), angles or ())]

    def base_shears(self, cases: list[str]) -> dict[str, dict[str, float]]:
        """Largest base shear along X and Y of each case, in kN."""
        found: dict[str, dict[str, float]] = {}
        if not cases:
            return found
        with self._output_selection() as setup:
            unpack(setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput")
            for case in cases:
                unpack(setup.SetCaseSelectedForOutput(case), f"SetCaseSelectedForOutput({case})")
            out = unpack(self.sap_model.Results.BaseReact(), "BaseReact")
        for case, x, y in zip(out[1] or (), out[4] or (), out[5] or ()):
            row = found.setdefault(str(case), {"X": 0.0, "Y": 0.0})
            row["X"], row["Y"] = max(row["X"], abs(x)), max(row["Y"], abs(y))
        return found

    def concrete_beams(self) -> dict[str, str]:
        """Every beam with concrete frame design, and its section."""
        frames, found = self.sap_model.FrameObj, {}
        for name in unpack(frames.GetNameList(), "FrameObj.GetNameList")[1] or ():
            try:
                self._require_concrete_beam(str(name))
            except EtabsApiError:
                continue
            found[str(name)] = str(unpack(frames.GetSection(name), "GetSection")[0])
        return found

    def section_modifiers(self, section: str) -> list[float]:
        return [float(v) for v in unpack(self.sap_model.PropFrame.GetModifiers(section), "GetModifiers")[0]]

    def frame_modifiers(self, name: str) -> list[float]:
        return [float(v) for v in unpack(self.sap_model.FrameObj.GetModifiers(name), "GetModifiers")[0]]

    def frame_type(self, name: str) -> int:
        """1 sway special, 2 intermediate, 3 ordinary, 4 non-sway."""
        design = self.sap_model.DesignConcrete
        code = str(unpack(design.GetCode(), "GetCode")[0])
        reader = getattr(design, code.replace(" ", "").replace("-", "_"), None)
        if reader is None:
            raise EtabsApiError(f"the design code {code} has no frame type here")
        return int(unpack(reader.GetOverwrite(name, FRAMING_TYPE), "GetOverwrite")[0])

    @contextmanager
    def _output_selection(self) -> Iterator[Any]:
        """The results setup. The cases and combinations chosen in ETABS come back afterwards."""
        model = self.sap_model
        setup = model.Results.Setup
        chosen: dict[str, list[str]] = {}
        shown: list[str] | None = None
        try:
            for kind, names, get in (
                ("Case", model.LoadCases.GetNameList, setup.GetCaseSelectedForOutput),
                ("Combo", model.RespCombo.GetNameList, setup.GetComboSelectedForOutput),
            ):
                all_names = unpack(names(), "GetNameList")[1] or ()
                chosen[kind] = [str(n) for n in all_names if unpack(get(n), "GetSelectedForOutput")[0]]
            shown = [str(n) for n in unpack(model.DatabaseTables.GetLoadCasesSelectedForDisplay(), "GetLoadCases")[1] or () if n]
        except Exception as exc:
            logger.warning("The output selection of ETABS was not read, so it is not put back: %s", exc)
            chosen = {}
        try:
            yield setup
        finally:
            if chosen:
                try:
                    setup.DeselectAllCasesAndCombosForOutput()
                    for case in chosen["Case"]:
                        setup.SetCaseSelectedForOutput(case)
                    for combo in chosen["Combo"]:
                        setup.SetComboSelectedForOutput(combo)
                    if shown is not None:  # choosing a case for output also adds it to the tables of ETABS
                        model.DatabaseTables.SetLoadCasesSelectedForDisplay(shown)
                except Exception as exc:
                    logger.warning("The output selection of ETABS was not put back: %s", exc)

    def _combo_items(self, name: str) -> list[tuple[int, str, float]]:
        try:
            _, types, cases, factors = unpack(self.sap_model.RespCombo.GetCaseList(name), "GetCaseList")
            return [(int(t), str(c), float(f)) for t, c, f in zip(types or (), cases or (), factors or ())]
        except Exception as exc:
            logger.warning("Combination '%s' not read: %s", name, exc)
            return []

    @classmethod
    def _looks_ultimate(cls, name: str, items: dict[str, list], depth: int = 0) -> bool:
        if SERVICE_NAME.search(name):
            return False
        if ULTIMATE_NAME.search(name):
            return True
        nested = [c for t, c, _ in items.get(name, ()) if t == NAME_IS_COMBO]
        if nested:
            return depth < 10 and all(cls._looks_ultimate(c, items, depth + 1) for c in nested)
        # Strength combinations have a factor of 1.2 or more, or 0.9 on dead load.
        factors = [abs(f) for _, _, f in items.get(name, ())]
        return any(f >= 1.2 or abs(f - 0.9) < 1e-6 for f in factors)

    # ---- beams -----------------------------------------------------------
    def import_selected_rc_beams(self, combos: list[str]) -> list[BeamModel]:
        self.skipped, self.warnings, self._with_results, self._parts = [], [], set(), []
        with self._reading(), self._output_selection():
            names = self._get_selected_frame_names()
            if not names:
                raise EtabsConnectionError("No frame objects are selected in ETABS.")
            self._select_combos(combos)
            beams: list[BeamModel] = []
            for name in names:
                try:
                    self._require_concrete_beam(name)
                    beams.append(self._extract_beam(name))
                except Exception as exc:
                    logger.warning("Skipped frame '%s': %s", name, exc)
                    self.skipped.append((name, str(exc)))
            missing = [c for c in combos if c not in self._with_results]
            if beams and missing:
                self.warnings.append(
                    f"No results in ETABS for {len(missing)} of {len(combos)} combinations, so the beams are not designed "
                    f"for them: {', '.join(missing)}. Run their load cases, then import again."
                )
            self._add_service_moments(beams)
            for beam in beams:
                # Dead and live load tell a cantilever; other loads would make it depend on the chosen combinations.
                gravity = [StationResult(x, "", m3_kN_m=dead + live) for x, dead, live in beam.service]
                beam.support, beam.continuous = self._support(beam.id, gravity or beam.stations, beam.notes)
            if self._parts:
                self.warnings.append(
                    f"{len(self._parts)} beams are only a part of a longer span in ETABS, so their span, depth and deflection "
                    f"need a check by hand: {', '.join(self._parts)}."
                )
            return beams

    # ---- unfactored moments, for deflection ------------------------------
    def _service_cases(self) -> dict[str, tuple[bool, float]]:
        """Load cases that together apply every dead and live load pattern once.

        For each case: whether it is live, and the factor that makes its loads unfactored.
        A case often has another name than its pattern, so the loads of the cases are read.
        """
        model = self.sap_model
        names = [str(n) for n in unpack(model.LoadCases.GetNameList(), "LoadCases.GetNameList")[1] or ()]
        kinds: dict[str, bool] = {}
        for name in unpack(model.LoadPatterns.GetNameList(), "LoadPatterns.GetNameList")[1] or ():
            kind = int(unpack(model.LoadPatterns.GetLoadType(name), "GetLoadType")[0])
            if kind in DEAD_PATTERNS | LIVE_PATTERNS:
                kinds[str(name)] = kind in LIVE_PATTERNS
        loads = {name: self._case_loads(name) for name in names}
        found: dict[str, tuple[bool, float]] = {}
        left = dict(kinds)
        for pattern, live in kinds.items():  # a case for this pattern alone
            alone = [c for c in names if loads[c] and set(loads[c]) == {pattern} and loads[c][pattern]]
            if alone:
                case = min(alone, key=lambda c: (c != pattern, abs(loads[c][pattern] - 1)))
                found[case] = (live, 1 / loads[case][pattern])
                del left[pattern]
        for case in names:  # a case for several patterns of one kind
            mine, factors = set(loads[case] or ()), set((loads[case] or {}).values())
            if len(mine) > 1 and mine <= set(left) and len({left[p] for p in mine}) == 1 and len(factors) == 1 and 0 not in factors:
                found[case] = (left[next(iter(mine))], 1 / factors.pop())
                for pattern in mine:
                    del left[pattern]
        if left:
            raise EtabsApiError(f"no linear static load case applies only the load pattern {', '.join(sorted(left))}")
        return found

    def _case_loads(self, name: str) -> dict[str, float] | None:
        """Load patterns and factors of a linear static case. None for any other case."""
        try:
            _, types, patterns, factors = unpack(self.sap_model.LoadCases.StaticLinear.GetLoads(name), "GetLoads")
        except Exception:
            return None  # modal, response spectrum, nonlinear ...
        loads: dict[str, float] = {}
        for kind, pattern, factor in zip(types or (), patterns or (), factors or ()):
            if str(kind).lower() != "load":
                return None  # an acceleration
            loads[str(pattern)] = loads.get(str(pattern), 0.0) + float(factor)
        return loads

    def _add_service_moments(self, beams: list[BeamModel]) -> None:
        """Dead and live moments at each station. Without them the beams still import."""
        try:
            cases = self._service_cases()
            if False not in {live for live, _ in cases.values()}:
                raise EtabsApiError("no load case for a dead load pattern")
            setup = self.sap_model.Results.Setup
            unpack(setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput")
            for case in cases:
                unpack(setup.SetCaseSelectedForOutput(case), f"SetCaseSelectedForOutput({case})")
        except Exception as exc:
            logger.warning("Dead and live load cases not read: %s", exc)
            for beam in beams:
                beam.notes.append(f"Deflection is not calculated: {exc}.")
            if beams:
                self.warnings.append(f"Deflection is not calculated: {exc}.")
            return
        names = [", ".join(n for n, (live, _) in cases.items() if live == kind) or "none" for kind in (False, True)]
        for beam in beams:
            try:
                beam.service = self._service_rows(self._extract_frame_forces(beam.id), cases)
                beam.notes.append(f"Deflection loads: dead = {names[0]}; live = {names[1]}.")
            except Exception as exc:
                logger.warning("Service moments of '%s' not read: %s", beam.id, exc)
                text = f"Deflection is not calculated: the dead and live moments were not read ({exc})."
                beam.notes.append(text)
                if text not in self.warnings:
                    self.warnings.append(text)

    @staticmethod
    def _service_rows(forces: list[StationResult], cases: dict[str, tuple[bool, float]]) -> list[list[float]]:
        """Station, dead and live moment.

        ETABS divides a beam into elements and gives a station between two of them twice, once for each. These are the
        same moment, so their mean is taken before the cases are added.
        """
        missing = set(cases) - {s.combo for s in forces}
        if missing:
            raise EtabsApiError(f"no results for {', '.join(sorted(missing))}")
        places: list[tuple[float, dict[str, list[float]]]] = []
        for s in sorted(forces, key=lambda s: s.station_m):
            if not places or s.station_m - places[-1][0] > SAME_STATION_M:
                places.append((s.station_m, {}))
            places[-1][1].setdefault(s.combo, []).append(s.m3_kN_m)
        rows = []
        for x, found in places:
            if len(found) < len(cases):
                continue  # a station that some case does not have
            row = [round(x, 4), 0.0, 0.0]
            for case, values in found.items():
                live, factor = cases[case]
                row[1 + live] += factor * sum(values) / len(values)
            rows.append(row)
        if len(rows) < 3:
            raise EtabsApiError("the load cases have no common stations")
        return rows

    def _get_selected_frame_names(self) -> list[str]:
        return [name for kind, name in self._selected_objects() if kind == OBJECT_FRAME]

    def _select_combos(self, combos: list[str]) -> None:
        if not combos:
            raise EtabsConnectionError("Select at least one load combination.")
        setup = self.sap_model.Results.Setup
        unpack(setup.DeselectAllCasesAndCombosForOutput(), "DeselectAllCasesAndCombosForOutput")
        for combo in combos:
            unpack(setup.SetComboSelectedForOutput(combo), f"SetComboSelectedForOutput({combo})")

    def _require_concrete_beam(self, name: str) -> None:
        frames = self.sap_model.FrameObj
        orientation = unpack(frames.GetDesignOrientation(name), "GetDesignOrientation")[0]
        if int(orientation) != ORIENTATION_BEAM:
            raise EtabsApiError("not a beam")
        procedure = unpack(frames.GetDesignProcedure(name), "GetDesignProcedure")[0]
        if int(procedure) != PROCEDURE_CONCRETE:
            raise EtabsApiError("not assigned to concrete frame design")

    def _extract_beam(self, name: str) -> BeamModel:
        frames = self.sap_model.FrameObj
        label, story = unpack(frames.GetLabelFromName(name), "GetLabelFromName")[:2]
        section = str(unpack(frames.GetSection(name), "GetSection")[0])
        geometry, concrete = self._extract_geometry(section)
        notes: list[str] = []
        start, end = self._ends(name)
        materials = self._extract_material(section, concrete, notes)
        rows = self._extract_frame_forces(name)
        self._with_results |= {s.combo for s in rows}
        stations = envelope(rows)
        return BeamModel(
            id=name,
            label=str(label),
            story=str(story),
            section_name=section,
            material_name=materials.concrete_name,
            length_m=math.dist(start, end),
            geometry=geometry,
            materials=materials,
            stations=stations,
            demands=derive_demands(stations),
            notes=notes,
            source="ETABS",
            start_m=start,
            end_m=end,
        )

    def _ends(self, name: str) -> list[tuple[float, float, float]]:
        points = unpack(self.sap_model.FrameObj.GetPoints(name), "GetPoints")[:2]
        get = self.sap_model.PointObj.GetCoordCartesian
        return [tuple(float(v) for v in unpack(get(p), "GetCoordCartesian")[:3]) for p in points]

    def _support(self, name: str, stations: list[StationResult], notes: list[str]) -> tuple[str, list[bool]]:
        """Support condition, and the ends that are continuous. The user can change it."""
        try:
            ends = self._beam_ends(name)
        except Exception as exc:
            logger.warning("Supports of '%s' not read: %s", name, exc)
            notes.append("The supports were not read from ETABS; the beam is taken as simply supported.")
            return SIMPLE, [False, False]
        joined = [e.continuous for e in ends]
        free = [not e.on_support and not e.continuous and self._is_free(stations, at_start=i == 0) for i, e in enumerate(ends)]
        if any(free):
            loose = {True: "free, with a beam on it", False: "free"}
            texts = [loose[e.rests_on == "beam"] if f else e.text if e.continuous else f"fixed to the {e.rests_on}" for f, e in zip(free, ends)]
            support = CANTILEVER
        else:
            texts = [e.text for e in ends]
            support = (SIMPLE, ONE_END, BOTH_ENDS)[joined.count(True)]
            if any(e.in_span for e in ends):
                text = ("An end of this beam has no support in ETABS, only the next part of the same span: the clear span, the "
                        "least depth and the deflection of the whole span must be checked by hand.")
                notes.append(text)
                self._parts.append(name)
        notes.append(f"Support in ETABS: start {texts[0]}; end {texts[1]}.")
        return support, joined

    def _beam_ends(self, name: str) -> list[BeamEnd]:
        """What holds each end of a beam: the column, wall or beam under it, the next beam, and the M3 releases."""
        frames = self.sap_model.FrameObj
        points = [str(p) for p in unpack(frames.GetPoints(name), "GetPoints")[:2]]
        released = self._released(name)
        try:
            named = unpack(frames.GetSupports(name), "GetSupports")
        except Exception as exc:  # the joints below still tell the columns
            logger.warning("GetSupports of '%s' failed: %s", name, exc)
            named = [None, 0, None, 0]
        found = []
        for i, point in enumerate(points):
            columns, crossing, straight = self._at_joint(name, point)
            supporter, kind = named[2 * i], int(named[2 * i + 1] or 0)
            wall = bool(supporter) and kind == OBJECT_AREA
            beam = ""
            if supporter and kind == OBJECT_FRAME and str(supporter) not in straight:
                if self._orientation(str(supporter)) == ORIENTATION_BEAM:
                    beam = str(supporter)  # it can pass over the joint, so the joint does not list it
                else:
                    columns = columns or [str(supporter)]
            held = self._is_held(point)
            carried = "column" if columns else "wall" if wall else "restraint" if held else "beam" if beam or crossing else ""
            goes_on = [other for other in straight if not released[i] and not self._released(other)[self._end_at(other, point)]]
            found.append(BeamEnd(
                rests_on=carried,
                on_support=bool(columns) or wall or held,
                next_beam=self._label(goes_on[0]) if goes_on else "",
                released=released[i],
            ))
        return found

    def _at_joint(self, name: str, point: str) -> tuple[list[str], list[str], list[str]]:
        """Columns, crossing beams and beams straight on at the joint."""
        _, types, objects, _ = unpack(self.sap_model.PointObj.GetConnectivity(point), "GetConnectivity")
        away = self._direction(name, point)
        columns, crossing, straight = [], [], []
        for kind, other in zip(types or (), objects or ()):
            other = str(other)
            if int(kind) != OBJECT_FRAME or other == name:
                continue
            orientation = self._orientation(other)
            if orientation == ORIENTATION_COLUMN:
                columns.append(other)
            elif orientation == ORIENTATION_BEAM:
                on = sum(a * b for a, b in zip(away, self._direction(other, point))) < -SAME_LINE_COS
                (straight if on else crossing).append(other)
        return columns, crossing, straight

    def _orientation(self, name: str) -> int:
        return int(unpack(self.sap_model.FrameObj.GetDesignOrientation(name), "GetDesignOrientation")[0])

    def _released(self, name: str) -> tuple[bool, bool]:
        """Whether the moment M3 is released at the start and at the end."""
        start, end = unpack(self.sap_model.FrameObj.GetReleases(name), "GetReleases")[:2]
        return bool(start[RELEASE_M3]), bool(end[RELEASE_M3])

    def _end_at(self, name: str, point: str) -> int:
        return 0 if str(unpack(self.sap_model.FrameObj.GetPoints(name), "GetPoints")[0]) == point else 1

    def _label(self, name: str) -> str:
        return str(unpack(self.sap_model.FrameObj.GetLabelFromName(name), "GetLabelFromName")[0])

    def _is_held(self, point: str) -> bool:
        """A vertical restraint or spring at the joint."""
        joints = self.sap_model.PointObj
        if bool(unpack(joints.GetRestraint(point), "GetRestraint")[0][2]):
            return True
        try:
            stiffness = unpack(joints.GetSpring(point), "GetSpring")[0]
        except EtabsApiError:
            return False  # ETABS answers with an error code where there is no spring
        return len(stiffness or ()) > 2 and stiffness[2] > 0

    def _direction(self, name: str, point: str) -> tuple[float, ...]:
        """Unit vector along a frame, leaving one of its end points."""
        first = str(unpack(self.sap_model.FrameObj.GetPoints(name), "GetPoints")[0])
        a, b = self._ends(name)
        if first != point:
            a, b = b, a
        length = math.dist(a, b) or 1.0
        return tuple((q - p) / length for p, q in zip(a, b))

    @staticmethod
    def _is_free(stations: list[StationResult], at_start: bool) -> bool:
        """A free end has no moment, the beam has no sagging moment, and the other end is fixed."""
        largest = max(abs(s.m3_kN_m) for s in stations)
        edge = (min if at_start else max)(s.station_m for s in stations)
        other = (max if at_start else min)(s.station_m for s in stations)
        at_edge, at_other = (max(abs(s.m3_kN_m) for s in stations if s.station_m == x) for x in (edge, other))
        return largest > 0 and at_edge < 0.02 * largest and at_other > 0.5 * largest and max(s.m3_kN_m for s in stations) < 0.02 * largest

    def _extract_geometry(self, section: str) -> tuple[SectionGeometry, str]:
        """Section geometry in mm and the concrete material name."""
        prop = self.sap_model.PropFrame
        try:
            _, mat, t3, t2 = unpack(prop.GetRectangle(section), "GetRectangle")[:4]
            return SectionGeometry("RECT", b_mm=t2 * 1e3, bw_mm=t2 * 1e3, h_mm=t3 * 1e3), str(mat)
        except EtabsApiError:
            pass
        try:
            _, mat, t3, t2, tf, tw_f, tw_t, mirrored = unpack(prop.GetConcreteTee(section), "GetConcreteTee")[:8]
        except EtabsApiError:
            raise EtabsApiError(f"section '{section}' is not a concrete rectangle or tee") from None
        geometry = SectionGeometry(
            "INV_T" if mirrored else "T",
            b_mm=t2 * 1e3,
            bw_mm=min(tw_f, tw_t) * 1e3,
            h_mm=t3 * 1e3,
            bf_mm=t2 * 1e3,
            hf_mm=tf * 1e3,
        )
        return geometry, str(mat)

    def _extract_material(self, section: str, concrete: str, notes: list[str]) -> MaterialProps:
        prop = self.sap_model.PropMaterial
        fc_kn_m2, lightweight = unpack(prop.GetOConcrete(concrete), f"GetOConcrete({concrete})")[:2]
        materials = MaterialProps(fc_mpa=fc_kn_m2 / 1e3, concrete_name=concrete)
        if lightweight:
            materials.lambda_c, materials.wc_kg_m3 = 0.75, 1600.0
            notes.append("Lightweight concrete: lambda = 0.75 is used.")
        try:
            long_bar, tie_bar = unpack(self.sap_model.PropFrame.GetRebarBeam(section), "GetRebarBeam")[:2]
            materials.fy_mpa = unpack(prop.GetORebar(long_bar), "GetORebar")[0] / 1e3
            materials.fyt_mpa = unpack(prop.GetORebar(tie_bar), "GetORebar")[0] / 1e3
            materials.fyl_mpa = materials.fy_mpa
            materials.rebar_name = str(long_bar)
        except Exception as exc:
            logger.warning("Rebar material of '%s' not read: %s", section, exc)
            materials.fy_mpa = materials.fyt_mpa = materials.fyl_mpa = 420.0
            notes.append("Rebar grade was not read from ETABS; fy = fyt = 420 MPa is assumed.")
        return materials

    def _extract_frame_forces(self, name: str) -> list[StationResult]:
        out = unpack(self.sap_model.Results.FrameForce(name, ITEM_OBJECT_ELM), "FrameForce")
        count, _obj, sta, _elm, _elm_sta, case, _step, _num, p, v2, v3, t, m2, m3 = out
        if not count:
            raise EtabsApiError("no analysis results; run the analysis first")
        return [
            StationResult(
                station_m=float(sta[i]),
                combo=str(case[i]),
                p_kN=float(p[i]),
                v2_kN=float(v2[i]),
                v3_kN=float(v3[i]),
                t_kN_m=float(t[i]),
                m2_kN_m=float(m2[i]),
                m3_kN_m=float(m3[i]),
            )
            for i in range(int(count))
        ]
