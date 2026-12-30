"""Checks of the ETABS model before the beams are imported. Everything is only read.

Seismic values come from the ETABS tables as they are. What ETABS does not give is None, never a guess.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rc_beam_designer.integrations.etabs_client import ComboInfo, EtabsClient

logger = logging.getLogger(__name__)

OK, WARN, INFO = "ok", "warn", "info"
LINEAR_STATIC, RESPONSE_SPECTRUM = 1, 4  # eLoadCaseType
DEAD, SUPER_DEAD, LIVE, QUAKE, WIND = 1, 2, 3, 5, 6  # eLoadPatternType, also the design type of a load case
BEAM_INERTIA = 0.35  # 6.6.3.1.1(a)
I33 = 5  # place in the lists of GetModifiers
SEISMIC_TABLE = "Load Pattern Definitions - Auto Seismic - "
FRAME_TYPES = {1: "Sway Special", 2: "Sway Intermediate", 3: "Sway Ordinary", 4: "Non-sway"}


@dataclass
class LoadCase:
    kind: int  # eLoadCaseType
    design: int  # eLoadPatternType
    automatic: bool  # made by ETABS itself
    finished: bool


CASE_KINDS = {
    1: "Linear static", 2: "Nonlinear static", 3: "Modal", 4: "Response spectrum", 5: "Time history", 6: "Time history",
    7: "Time history", 8: "Time history", 10: "Buckling",
}
LOAD_KINDS = {1: "Dead", 2: "Super dead", 3: "Live", 4: "Reducible live", 5: "Earthquake", 6: "Wind", 7: "Snow", 11: "Roof live"}


@dataclass
class CheckItem:
    level: str
    title: str
    text: str


@dataclass
class SeismicDirection:
    """One plan direction. Forces in kN, time in s. None: ETABS does not give the value."""

    direction: str  # X or Y
    pattern: str = ""
    code: str = ""
    r: float | None = None
    omega: float | None = None
    cd: float | None = None
    importance: float | None = None
    sds: float | None = None
    sd1: float | None = None
    period: float | None = None
    weight: float | None = None
    cs: float | None = None
    static: float | None = None
    spectrum_case: str = ""
    spectrum: float | None = None
    scale: float | None = None  # factor of the response spectrum case now
    limit: float = 1.0

    @property
    def ratio(self) -> float | None:
        return self.spectrum / self.static if self.static and self.spectrum is not None else None

    @property
    def multiplier(self) -> float | None:
        """What the scale factor must be multiplied by; 1 where the ratio is enough."""
        if not self.ratio:
            return None
        return max(self.limit / self.ratio, 1.0)

    @property
    def scale_needed(self) -> float | None:
        if self.scale is None or self.multiplier is None:
            return None
        return self.scale if self.multiplier == 1.0 else math.ceil(self.scale * self.multiplier * 1000 - 1e-6) / 1000

    @property
    def enough(self) -> bool:
        return self.ratio is not None and self.ratio >= self.limit - 1e-4

    def rows(self) -> list[tuple[str, str]]:
        def show(value: float | None, digits: int, unit: str = "") -> str:
            return "Not available" if value is None else f"{value:,.{digits}f}{unit}"

        return [
            ("Seismic pattern", self.pattern or "Not available"),
            ("Code", self.code or "Not available"),
            ("R", show(self.r, 2)),
            ("Ω (overstrength)", show(self.omega, 2)),
            ("Cd", show(self.cd, 2)),
            ("Importance factor I", show(self.importance, 2)),
            ("SDS", show(self.sds, 3)),
            ("SD1", show(self.sd1, 3)),
            ("Period used T", show(self.period, 3, " s")),
            ("Seismic weight W", show(self.weight, 0, " kN")),
            ("Cs", show(self.cs, 4)),
            ("Static base shear V", show(self.static, 1, " kN")),
            ("Response spectrum case", self.spectrum_case or "Not available"),
            ("Response spectrum base shear Vt", show(self.spectrum, 1, " kN")),
            ("Vt / V", "Not available" if self.ratio is None else f"{self.ratio:.1%}"),
            ("Least Vt / V", f"{self.limit:.0%}"),
            ("Scale factor now", show(self.scale, 4, " m/s²")),
            ("Scale factor needed", show(self.scale_needed, 4 if self.multiplier == 1.0 else 3, " m/s²")),
        ]


@dataclass
class LoadInfo:
    """Loads of the ETABS model at the last import, kept in the project for the calculation note."""

    cases: list[list[str]] = field(default_factory=list)  # name, type, load, used by the chosen combinations
    combos: list[list[str]] = field(default_factory=list)  # name, formula
    has_earthquake: bool = False
    seismic: list[SeismicDirection] = field(default_factory=list)


def load_info(cases: dict[str, LoadCase], combos: list[ComboInfo], chosen: list[str], check: ModelCheck | None) -> LoadInfo:
    known = {c.name: c for c in combos}
    names = dict.fromkeys(n for n in chosen if n in known)
    names.update(dict.fromkeys(p for n in list(names) for p in known[n].parts if p in known))
    used = {case for n in names for case in known[n].cases}
    return LoadInfo(
        cases=[
            [name, CASE_KINDS.get(c.kind, "Other"), LOAD_KINDS.get(c.design, "Other"), "Yes" if name in used else "No"]
            for name, c in cases.items() if name in used or not c.automatic and c.kind != 3
        ],
        combos=[[n, known[n].full_formula] for n in names],
        has_earthquake=any(c.design == QUAKE and not c.automatic for c in cases.values()),
        seismic=list(check.seismic) if check else [],
    )


@dataclass
class ModelCheck:
    items: list[CheckItem] = field(default_factory=list)
    seismic: list[SeismicDirection] = field(default_factory=list)

    def add(self, level: str, title: str, text: str) -> None:
        self.items.append(CheckItem(level, title, text))

    @property
    def warnings(self) -> list[CheckItem]:
        return [i for i in self.items if i.level == WARN]


def check_model(client: EtabsClient, combos: list[ComboInfo], limit: float) -> ModelCheck:
    """client is connected and reads in kN, m. A part that cannot be read is reported, and the others go on."""
    found = ModelCheck()
    cases = client.load_cases
    if not cases:
        found.add(WARN, "Load cases", "ETABS did not give its load cases, so the combinations and the earthquake are not checked.")
    for title, part in (
        ("Load combinations", lambda: _combinations(found, combos, cases)),
        ("Response spectrum", lambda: _seismic(found, client, cases, limit)),
        ("Beam stiffness and frame type", lambda: _beams(found, client)),
    ):
        try:
            part()
        except Exception as exc:
            logger.warning("Model check, %s: %s", title, exc)
            found.add(WARN, title, f"Not checked: {exc}")
    return found


def _names(names: list[str], most: int = 12) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _combinations(found: ModelCheck, combos: list[ComboInfo], cases: dict[str, LoadCase]) -> None:
    if not cases:
        return
    ultimate = [c for c in combos if c.ultimate]
    if not ultimate:
        found.add(WARN, "Load combinations", "No ultimate combination was recognised. Tick them by hand in the next window.")
        return
    waiting = [c for c in ultimate if c.not_run]
    if waiting:
        needed = sorted({n for c in waiting for n in c.not_run})
        found.add(
            WARN, "Combination results",
            f"{len(waiting)} of {len(ultimate)} ultimate combinations have no results: {_names([c.name for c in waiting])}. "
            f"Load cases not run: {_names(needed)}.",
        )
    else:
        found.add(OK, "Combination results", f"All {len(ultimate)} ultimate combinations have results.")
    used = {case for c in ultimate for case in c.cases}
    kinds = {DEAD: "dead", SUPER_DEAD: "dead", LIVE: "live", QUAKE: "earthquake", WIND: "wind"}
    left = [
        (kinds[case.design], name) for name, case in cases.items()
        if not case.automatic and case.kind in (LINEAR_STATIC, RESPONSE_SPECTRUM) and case.design in kinds and name not in used
    ]
    if left:
        found.add(
            WARN, "Loads in the combinations",
            "No ultimate combination has these load cases: " + _names([f"{name} ({kind})" for kind, name in left]) + ".",
        )
    else:
        present = [k for k in ("dead", "live", "wind", "earthquake") if any(kinds.get(cases[n].design) == k for n in used if n in cases)]
        found.add(OK, "Loads in the combinations", f"Every dead, live, wind and earthquake case is used ({', '.join(present)}).")
    if not any(c.design == QUAKE for c in cases.values() if not c.automatic):
        found.add(INFO, "Earthquake", "The model has no earthquake load case.")


# ---- earthquake -----------------------------------------------------------------
def _number(text: Any) -> float | None:
    try:
        return float(str(text).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _seismic(found: ModelCheck, client: EtabsClient, cases: dict[str, LoadCase], limit: float) -> None:
    quakes = {n: c for n, c in cases.items() if c.design == QUAKE and not c.automatic}
    if not quakes:
        return
    static = _static(client)
    spectra = _spectra(client, [n for n, c in quakes.items() if c.kind == RESPONSE_SPECTRUM])
    shears = client.base_shears([n for n, c in quakes.items() if c.kind == RESPONSE_SPECTRUM and c.finished])
    for direction in ("X", "Y"):
        row = static.get(direction, SeismicDirection(direction))
        row.limit = limit
        best = None
        for name, scale in spectra.get(direction, {}).items():
            shear = shears.get(name, {}).get(direction)
            if best is None or (shear or 0) > (best[1] or 0):
                best = name, shear, scale
        if best:
            row.spectrum_case, row.spectrum, row.scale = best
        found.seismic.append(row)
    title = f"Response spectrum, at least {limit:.0%} of static"
    known = [r for r in found.seismic if r.ratio is not None]
    if not any(spectra.values()):
        found.add(INFO, title, "The model has no response spectrum case along X or Y.")
        return
    low = [r for r in known if not r.enough]
    parts = [
        f"{r.direction}: {r.ratio:.1%}"
        + ("" if r.enough else f", multiply the scale factor of {r.spectrum_case} by {r.multiplier:.4f}"
           + (f" ({r.scale:.4f} to {r.scale_needed:.3f} m/s²)" if r.scale is not None else ""))
        for r in known
    ]
    missing = [r.direction for r in found.seismic if r.ratio is None]
    if missing:
        parts.append(f"{' and '.join(missing)}: not available, because a base shear is missing in ETABS")
    found.add(WARN if low or missing else OK, title, "; ".join(parts) + ".")


def _static(client: EtabsClient) -> dict[str, SeismicDirection]:
    """The seismic load patterns with the largest static base shear along X and along Y."""
    best: dict[str, SeismicDirection] = {}
    for key in client.table_names(SEISMIC_TABLE):
        code = key[len(SEISMIC_TABLE):]
        by_pattern: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in client.table(key):
            # EQx has its results in the rows EQx(1/3), EQx(2/3) ..., one for each eccentricity.
            by_pattern[re.sub(r"\(\d+/\d+\)$", "", str(record.get("Name", "")))].append(record)
        for pattern, records in by_pattern.items():
            for direction in ("X", "Y"):
                mine = [
                    r for r in records
                    if any(str(r.get(f"{direction}Dir{e}", "")).lower() == "yes" for e in ("", "PlusE", "MinusE"))
                ]
                if not mine:
                    continue
                r = max(mine, key=lambda r: _number(r.get("BaseShear")) or 0.0)
                row = SeismicDirection(
                    direction, pattern, code, *(_number(r.get(k)) for k in (
                        "R", "Omega", "Cd", "I", "SDS", "SD1", "TUsed", "WeightUsed", "CoeffUsed", "BaseShear")),
                )
                if direction not in best or (row.static or 0) > (best[direction].static or 0):
                    best[direction] = row
    return best


def _spectra(client: EtabsClient, names: list[str]) -> dict[str, dict[str, float | None]]:
    """Response spectrum cases by the direction they mainly act in, with their scale factor."""
    by_direction: dict[str, dict[str, float | None]] = {"X": {}, "Y": {}}
    for name in names:
        try:
            loads = [x for x in client.spectrum_loads(name) if x[0] in ("U1", "U2")]
        except Exception as exc:
            logger.warning("Response spectrum case '%s' not read: %s", name, exc)
            continue
        if not loads:
            continue
        axis, scale, angle = max(loads, key=lambda x: abs(x[1]))
        turn = (angle + (90 if axis == "U2" else 0)) % 180
        direction = "X" if min(turn, 180 - turn) < 1 else "Y" if abs(turn - 90) < 1 else ""
        if direction:  # a case at another angle has no static base shear to compare with
            by_direction[direction][name] = scale if sum(abs(x[1]) > 1e-9 for x in loads) == 1 else None
    return by_direction


# ---- beams --------------------------------------------------------------------------
def _beams(found: ModelCheck, client: EtabsClient) -> None:
    beams = client.concrete_beams()
    if not beams:
        found.add(WARN, "Beams", "The model has no beams with concrete frame design.")
        return
    sections: dict[float, Counter] = defaultdict(Counter)
    of_section: dict[str, float] = {}
    for name, section in beams.items():
        if section not in of_section:
            of_section[section] = client.section_modifiers(section)[I33]
        sections[round(of_section[section] * client.frame_modifiers(name)[I33], 4)][section] += 1
    values = "; ".join(f"{value:g} for {_names(sorted(names))}" for value, names in sorted(sections.items()))
    if len(sections) > 1:
        found.add(
            WARN, "Beam inertia I33", f"Not the same in all beams: {values}. ACI 6.6.3.1.1 uses {BEAM_INERTIA} for beams.")
    elif abs(next(iter(sections)) - BEAM_INERTIA) > 1e-3:
        found.add(
            WARN, "Beam inertia I33", f"{next(iter(sections)):g} in all beams. ACI 6.6.3.1.1 uses {BEAM_INERTIA} for beams.")
    else:
        found.add(OK, "Beam inertia I33", f"{BEAM_INERTIA} in all {len(beams)} beams.")

    try:
        types = Counter(client.frame_type(name) for name in beams)
    except Exception as exc:
        found.add(WARN, "Frame type", f"Not read: {exc}. The program does not cover Intermediate or Special frames.")
        return
    text = ", ".join(f"{FRAME_TYPES.get(kind, f'type {kind}')} in {n} beams" for kind, n in types.most_common())
    if types[1] or types[2] or set(types) - set(FRAME_TYPES):
        found.add(WARN, "Frame type", f"{text}. The program does not cover the detailing of Special (18.6) or Intermediate (18.4) frames.")
    else:
        found.add(OK, "Frame type", f"{text}.")
