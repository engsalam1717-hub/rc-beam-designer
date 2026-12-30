from __future__ import annotations

from dataclasses import dataclass, field

SIMPLE, ONE_END, BOTH_ENDS, CANTILEVER = (
    "Simply supported",
    "One end continuous",
    "Both ends continuous",
    "Cantilever",
)
SUPPORTS = (SIMPLE, ONE_END, BOTH_ENDS, CANTILEVER)
ZONE_NAMES = ("Left", "Middle", "Right")  # Left is the ETABS I-end, Right the J-end


@dataclass
class StationResult:
    station_m: float
    combo: str
    p_kN: float = 0.0
    v2_kN: float = 0.0
    v3_kN: float = 0.0
    t_kN_m: float = 0.0
    m2_kN_m: float = 0.0
    m3_kN_m: float = 0.0


@dataclass
class SectionGeometry:
    shape: str = "RECT"  # RECT, T (flange on top) or INV_T (flange at bottom)
    b_mm: float = 300.0
    h_mm: float = 600.0
    bf_mm: float = 0.0
    hf_mm: float = 0.0
    bw_mm: float = 300.0


@dataclass
class MaterialProps:
    fc_mpa: float = 30.0
    fy_mpa: float = 420.0
    fyt_mpa: float = 420.0
    concrete_name: str = "C30"
    rebar_name: str = "Grade420"
    lambda_c: float = 1.0  # lightweight concrete factor
    fyl_mpa: float = 420.0  # side bars used for torsion
    wc_kg_m3: float = 2400.0


@dataclass
class ReinforcementLayout:
    """Bars at one zone. Bars that do not fit in one layer go to a second layer."""

    cover_top_mm: float = 40.0
    cover_bot_mm: float = 40.0
    cover_side_mm: float = 40.0
    top_bar_dia_mm: int = 20
    bot_bar_dia_mm: int = 20
    top_bar_count: int = 4
    bot_bar_count: int = 4
    side_bar_dia_mm: int = 12
    side_bar_count: int = 0  # total on both faces
    stirrup_dia_mm: int = 10
    stirrup_legs: int = 2
    stirrup_spacing_mm: float = 150.0
    bars_per_layer: int = 0  # 0 = as many as fit
    # Added bars with their own diameter, beside the main bars above.
    top_extra_count: int = 0
    top_extra_dia_mm: int = 0
    bot_extra_count: int = 0
    bot_extra_dia_mm: int = 0

    def bars(self, face: str) -> list[tuple[int, int]]:
        """(count, diameter) of the main bars, then the extra bars. face is top or bot."""
        groups = [(getattr(self, f"{face}_bar_count"), getattr(self, f"{face}_bar_dia_mm"))]
        extra = getattr(self, f"{face}_extra_count")
        if extra > 0:
            groups.append((extra, getattr(self, f"{face}_extra_dia_mm") or groups[0][1]))
        return groups

    def count(self, face: str) -> int:
        return sum(n for n, _ in self.bars(face))


@dataclass(frozen=True)
class ZoneRatios:
    """Length of the end zones as a share of the clear span."""

    top: float = 1 / 3  # extra top bars at the supports
    bottom: float = 1 / 8  # extra bottom bars stop this far from the supports
    stirrups: float = 1 / 5  # closer stirrups at the ends
    add_depth: bool = True  # extra top bars run at least L/4 + h

    def top_length(self, clear_m: float, h_mm: float) -> float:
        least = clear_m / 4 + h_mm / 1000 if self.add_depth else 0.0
        return min(max(self.top * clear_m, least), clear_m / 2)


def as_ratios(value: ZoneRatios | float) -> ZoneRatios:
    """One number means the same end zone for all bars."""
    return value if isinstance(value, ZoneRatios) else ZoneRatios(value, value, value, False)


@dataclass
class BeamDemands:
    mu_pos_kN_m: float = 0.0
    mu_neg_kN_m: float = 0.0
    vu_kN: float = 0.0
    tu_kN_m: float = 0.0
    pu_kN: float = 0.0  # largest absolute axial force
    pu_tension_kN: float = 0.0  # largest axial tension, 0 if none
    governing_combo: str = ""
    governing_station_m: float = 0.0


@dataclass
class BeamZone:
    name: str
    demands: BeamDemands = field(default_factory=BeamDemands)
    reinforcement: ReinforcementLayout = field(default_factory=ReinforcementLayout)


@dataclass
class BeamModel:
    id: str  # ETABS unique name
    label: str
    story: str
    section_name: str
    material_name: str
    length_m: float
    geometry: SectionGeometry = field(default_factory=SectionGeometry)
    materials: MaterialProps = field(default_factory=MaterialProps)
    demands: BeamDemands = field(default_factory=BeamDemands)  # whole beam envelope
    stations: list[StationResult] = field(default_factory=list)
    zones: list[BeamZone] = field(default_factory=lambda: [BeamZone(n) for n in ZONE_NAMES])
    notes: list[str] = field(default_factory=list)
    source: str = "ETABS"
    start_m: tuple[float, float, float] = (0.0, 0.0, 0.0)
    end_m: tuple[float, float, float] = (0.0, 0.0, 0.0)
    design_mode: str = "Default"  # Default, Auto, Type or Manual
    beam_type: str = ""  # name of the beam type it follows
    design_note: str = ""  # remark left by Auto Design
    support: str = SIMPLE
    imported_materials: MaterialProps | None = None  # as read from ETABS
    continuous: list[bool] | None = None  # another beam carries on at the start / end; None = from the moments
    service: list[list[float]] = field(default_factory=list)  # rows of station m, dead and live moment kN.m, unfactored

    @property
    def continuous_ends(self) -> tuple[bool, bool]:
        """Whether each end is a continuous support. For a cantilever, the fixed end."""
        if self.support == BOTH_ENDS:
            return True, True
        if self.support == SIMPLE:
            return False, False
        if self.support == ONE_END and self.continuous and sum(self.continuous) == 1:
            return self.continuous[0], self.continuous[1]
        xs = [s.station_m for s in self.stations]
        if not xs:
            return True, False
        first, last = (min((s.m3_kN_m for s in self.stations if s.station_m == x), default=0.0) for x in (min(xs), max(xs)))
        return (True, False) if first <= last else (False, True)

    @property
    def elevation_m(self) -> float:
        return max(self.start_m[2], self.end_m[2])

    @property
    def clear_span_m(self) -> float:
        """Between the first and last ETABS stations, which lie at the support faces."""
        xs = [s.station_m for s in self.stations]
        return max(xs) - min(xs) if xs else self.length_m


@dataclass
class ProjectMeta:
    project_title: str = "RC Beam Design Calculation Note"
    project_number: str = ""
    client: str = ""
    consultant: str = ""
    contractor: str = ""
    structure_title: str = ""
    engineer: str = ""
    checker: str = ""
    date_iso: str = ""
    code_basis: str = "ACI 318-19"
    company: str = ""
    logo_path: str = ""


@dataclass
class RebarRule:
    """Bars allowed in beams up to a given depth."""

    max_depth_mm: int
    main_min: int
    main_max: int
    max_layers: int
    stirrup_min: int
    stirrup_max: int
    spacing_max: int
    spacing_step: int
    spacing_min: int
    side_min_no: int
    side_max_no: int
    side_min: int
    side_max: int


def default_rules() -> list[RebarRule]:
    return [
        RebarRule(350, 14, 18, 1, 8, 10, 150, 10, 100, 2, 4, 10, 16),
        RebarRule(500, 14, 16, 1, 8, 10, 150, 10, 100, 2, 4, 10, 16),
        RebarRule(700, 14, 16, 2, 8, 10, 150, 10, 100, 2, 6, 10, 16),
        RebarRule(800, 16, 20, 2, 8, 10, 150, 10, 100, 2, 6, 10, 16),
        RebarRule(3000, 16, 25, 2, 10, 12, 150, 10, 100, 2, 16, 12, 16),
    ]


@dataclass
class BeamType:
    """One row of the fixed beam table."""

    name: str
    b_mm: int
    h_mm: int
    top_count: int  # through bars
    top_dia: int
    top_extra: int  # added at continuous supports
    bot_count: int  # through bars
    bot_dia: int
    bot_extra: int  # added in the middle
    side_count: int
    side_dia: int
    stirrup_dia: int
    legs: int
    spacing_end: int
    spacing_mid: int
    bars_per_layer: int = 0
    top_extra_dia: int = 0  # 0 = same as the through bars
    top_edge: int | None = None  # extra top bars at an edge support; None = same as top_extra
    top_edge_dia: int = 0
    bot_extra_dia: int = 0
    stirrup_dia_mid: int = 0  # 0 = same as at the ends
    cantilever: int = 0  # 1 = for cantilevers only
    over_m: int = 0  # only for beams longer than this, 0 = any
    up_to_m: int = 0  # only for beams up to this length, 0 = any

    def __post_init__(self) -> None:
        self.top_extra_dia = self.top_extra_dia or self.top_dia
        self.top_edge_dia = self.top_edge_dia or (self.top_extra_dia if self.top_edge is None else self.top_dia)
        self.top_edge = self.top_extra if self.top_edge is None else self.top_edge
        self.bot_extra_dia = self.bot_extra_dia or self.bot_dia
        self.stirrup_dia_mid = self.stirrup_dia_mid or self.stirrup_dia

    def suits_length(self, length_m: float) -> bool:
        length = round(length_m, 2)  # ETABS gives 4.0000001 for 4 m
        return length > self.over_m and (not self.up_to_m or length <= self.up_to_m)


@dataclass
class LegRule:
    """Stirrup legs, and main bars in one layer, in beams up to a given web width."""

    max_width_mm: int
    legs: int
    bars_per_layer: int = 0  # 0 = as many as fit


def default_leg_rules() -> list[LegRule]:
    return [LegRule(350, 2), LegRule(600, 4), LegRule(900, 6), LegRule(3000, 8)]


STIRRUPS_SAME = ("Three zones", "Start and end zones", "None")


@dataclass
class DesignSettings:
    """Choices used by the checks and by automatic design."""

    bar_dias_mm: list[int] = field(default_factory=lambda: [8, 10, 12, 14, 16, 18, 20, 25])
    rules: list[RebarRule] = field(default_factory=default_rules)
    leg_rules: list[LegRule] = field(default_factory=default_leg_rules)
    use_larger_bars: bool = True  # larger bars or more legs when the tables have no solution
    design_untyped: bool = True  # Auto Design for beams that no beam type fits
    assign_after_import: bool = True  # beam types for every imported beam, except bars set by hand
    target_ratio: float = 1.0  # highest demand / capacity that Auto Design accepts
    same_bars_length_m: float = 2.0  # one bar arrangement in beams up to this length
    no_extra_bottom: bool = False
    match_continuous: bool = True  # same diameters along continuous beams
    stirrups_same: str = STIRRUPS_SAME[2]
    cover_top_mm: float = 40.0
    cover_bot_mm: float = 40.0
    cover_side_mm: float = 40.0
    aggregate_mm: float = 19.0  # 3/4 in
    end_zone_ratio: float = 1 / 3  # extra top bars: length of each end zone / clear span
    bottom_zone_ratio: float = 1 / 8  # extra bottom bars stop this far from the supports
    stirrup_zone_ratio: float = 1 / 5  # closer stirrups at the ends
    check_min_depth: bool = True  # Table 9.3.1.1
    use_compression_steel: bool = True  # where a singly reinforced section is not enough
    check_deflection: bool = True  # 24.2, when ETABS gave unfactored dead and live moments
    deflection_limit: int = 480  # long-term limit L/480 or L/240, Table 24.2.2
    sustained_live: float = 0.25  # share of the live load that is sustained
    spectrum_limit: float = 1.0  # least response spectrum / static base shear: 1.0 ASCE 7-16, 0.85 ASCE 7-10
    override_materials: bool = False  # use the values below instead of ETABS
    fc_mpa: float = 28.0
    fy_mpa: float = 420.0
    fyt_mpa: float = 420.0
    fyl_mpa: float = 420.0
    lightweight: bool = False
    wc_kg_m3: float = 1440.0

    @property
    def ratios(self) -> ZoneRatios:
        return ZoneRatios(self.end_zone_ratio, self.bottom_zone_ratio, self.stirrup_zone_ratio)


# Issues that mean the section is not strong enough. Others are detailing.
STRENGTH_CODES = frozenset(
    {
        "flexure_section",
        "flexure_steel",
        "over_reinforced",
        "shear_section",
        "shear_steel",
        "torsion_section",
        "torsion_stirrups",
        "torsion_long",
    }
)
STATUS_ORDER = {"PASS": 0, "REVIEW": 1, "FAIL": 2}


@dataclass
class SectionResult:
    """Check of one zone."""

    phi_mn_pos_kN_m: float
    phi_mn_neg_kN_m: float
    phi_vn_kN: float
    phi_tn_kN_m: float
    as_top_req_mm2: float
    as_bot_req_mm2: float
    as_top_prov_mm2: float
    as_bot_prov_mm2: float
    av_s_req_mm2_per_mm: float
    av_s_prov_mm2_per_mm: float
    utilization_flex_pos: float
    utilization_flex_neg: float
    utilization_shear: float
    utilization_torsion: float
    issues: list[tuple[str, str]]  # (code, text)
    values: dict[str, float]  # intermediate results, for the calculation note

    @property
    def codes(self) -> set[str]:
        return {c for c, _ in self.issues}

    @property
    def warnings(self) -> list[str]:
        return [t for _, t in self.issues]

    @property
    def max_utilization(self) -> float:
        return max(
            self.utilization_flex_pos, self.utilization_flex_neg, self.utilization_shear, self.utilization_torsion
        )

    @property
    def status(self) -> str:
        if self.max_utilization > 1.0 or self.codes & STRENGTH_CODES:
            return "FAIL"
        return "REVIEW" if self.issues else "PASS"


@dataclass
class Deflection:
    """Unfactored loads. Lengths in mm, moments in kN.m, inertias in mm4."""

    span_mm: float
    ec: float
    ig: float
    icr: float  # at midspan, or at the support of a cantilever
    mcr: float
    ma: float
    ie: float  # effective, for dead + live load
    dead_mm: float
    live_mm: float
    total_mm: float  # immediate, dead + live
    sustained_mm: float
    rho_c: float
    factor: float  # long-term multiplier
    long_term_mm: float  # after the partitions are built: long-term + live
    live_limit_mm: float
    long_limit_mm: float
    long_limit: int
    sustained_live: float
    issues: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        return max(self.live_mm / self.live_limit_mm, self.long_term_mm / self.long_limit_mm)


@dataclass
class BeamResult:
    beam_id: str
    zones: dict[str, SectionResult]
    min_depth_mm: float = 0.0  # depth that needs no deflection calculation, 0 if not checked
    beam_issues: list[str] = field(default_factory=list)
    deflection: Deflection | None = None
    remarks: list[str] = field(default_factory=list)  # to know about; they do not change the status

    @property
    def status(self) -> str:
        if self.deflection and self.deflection.issues:
            return "FAIL"
        worst = max((z.status for z in self.zones.values()), key=STATUS_ORDER.__getitem__)
        return "REVIEW" if worst == "PASS" and self.beam_issues else worst

    @property
    def max_utilization(self) -> float:
        return max(z.max_utilization for z in self.zones.values())

    @property
    def warnings(self) -> list[str]:
        """Each warning once, with the zones it applies to."""
        where: dict[str, list[str]] = {}
        for name, zone in self.zones.items():
            for text in zone.warnings:
                where.setdefault(text, []).append(name)
        return self.beam_issues + [f"{', '.join(names)}: {text}" for text, names in where.items()] + self.remarks


def _joined(groups: list[tuple[int, int]]) -> str:
    return " + ".join(f"{n}Ø{d}" for n, d in groups if n > 0)


def through_bars(beam: BeamModel, face: str) -> tuple[int, int]:
    """Main bars that run the whole length: (count, diameter). Count 0 if the diameter changes."""
    layouts = [z.reinforcement for z in beam.zones]
    dias = {getattr(r, f"{face}_bar_dia_mm") for r in layouts}
    return (min(getattr(r, f"{face}_bar_count") for r in layouts) if len(dias) == 1 else 0), max(dias)


def extra_bars(beam: BeamModel, face: str) -> list[list[tuple[int, int]]]:
    """Bars added to the through bars in each zone, as (count, diameter)."""
    through, dia = through_bars(beam, face)
    found = []
    for zone in beam.zones:
        r = zone.reinforcement
        by_dia: dict[int, int] = {}
        for n, d in r.bars(face):
            by_dia[d] = by_dia.get(d, 0) + n
        by_dia[dia] = by_dia.get(dia, 0) - through
        found.append([(n, d) for d, n in by_dia.items() if n > 0])
    return found


def bars_text(beam: BeamModel, face: str) -> str:
    """Through bars, then the extra bars at left / middle / right."""
    through, dia = through_bars(beam, face)
    extra = extra_bars(beam, face)
    zones = " / ".join(_joined(x) or "0" for x in extra)
    if not any(extra):
        return f"{through}Ø{dia}"
    return f"{through}Ø{dia} + ({zones})" if through else zones


def zone_bars_text(beam: BeamModel, zone: BeamZone, face: str) -> str:
    """Through plus extra bars in one zone."""
    index = next(i for i, z in enumerate(beam.zones) if z.name == zone.name)
    return _joined([through_bars(beam, face), *extra_bars(beam, face)[index]])


def stirrups_text(beam: BeamModel) -> str:
    layouts = [z.reinforcement for z in beam.zones]
    heads = {(r.stirrup_legs, r.stirrup_dia_mm) for r in layouts}
    if len(heads) == 1:
        legs, dia = heads.pop()
        spacings = [f"{r.stirrup_spacing_mm:.0f}" for r in layouts]
        return f"{legs}L Ø{dia} @ " + (spacings[0] if len(set(spacings)) == 1 else " / ".join(spacings))
    return " / ".join(f"{r.stirrup_legs}L Ø{r.stirrup_dia_mm}@{r.stirrup_spacing_mm:.0f}" for r in layouts)


def side_text(beam: BeamModel) -> str:
    most = max((z.reinforcement for z in beam.zones), key=lambda r: r.side_bar_count)
    return f"{most.side_bar_count}Ø{most.side_bar_dia_mm}" if most.side_bar_count else "-"


@dataclass
class CheckLine:
    """What a zone needs against what it has."""

    name: str
    unit: str
    needed: float
    capacity: float
    ratio: float

    @property
    def text(self) -> str:
        if self.needed <= 0:
            return f"- / {self._number(self.capacity)}"
        return f"{self._number(self.needed)} / {self._number(self.capacity)}"

    def _number(self, value: float) -> str:
        return f"{value:.2f}" if self.unit == "mm²/mm" else f"{value:.1f}" if value < 100 else f"{value:.0f}"


def check_lines(zone: BeamZone, r: SectionResult) -> list[CheckLine]:
    d = zone.demands

    def area(name: str, unit: str, needed: float, provided: float) -> CheckLine:
        return CheckLine(name, unit, needed, provided, needed / provided if provided > 0 else 0.0)

    return [
        CheckLine("Mu+", "kN.m", abs(d.mu_pos_kN_m), r.phi_mn_pos_kN_m, r.utilization_flex_pos),
        area("As bottom", "mm²", r.as_bot_req_mm2, r.as_bot_prov_mm2),
        CheckLine("Mu-", "kN.m", abs(d.mu_neg_kN_m), r.phi_mn_neg_kN_m, r.utilization_flex_neg),
        area("As top", "mm²", r.as_top_req_mm2, r.as_top_prov_mm2),
        CheckLine("Vu", "kN", abs(d.vu_kN), r.phi_vn_kN, r.utilization_shear),
        area("Av/s", "mm²/mm", r.av_s_req_mm2_per_mm, r.av_s_prov_mm2_per_mm),
        CheckLine("Tu", "kN.m", abs(d.tu_kN_m), r.phi_tn_kN_m, r.utilization_torsion),
    ]
