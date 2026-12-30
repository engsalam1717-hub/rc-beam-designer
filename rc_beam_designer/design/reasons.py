"""Why a beam does not pass, in a few words."""

from __future__ import annotations

import re
from dataclasses import dataclass

from rc_beam_designer.models.beam import STRENGTH_CODES, BeamModel, BeamResult, BeamZone, SectionResult

BEAM = "Beam"
SECTION = 100.0  # a section that is too small is worse than any lack of steel


@dataclass
class Reason:
    place: str  # Left, Middle, Right or Beam
    what: str  # Moment, Shear, Deflection ...
    text: str
    fails: bool  # False = needs attention only
    ratio: float = 0.0  # needed / available, to find the worst place

    @property
    def short(self) -> str:
        return f"{self.what}: {self.text}" if self.place == BEAM else f"{self.what} - {self.place}: {self.text}"


def _plain(text: str) -> str:
    """The warning without its clause number and full stop."""
    return re.sub(r"\s*\(ACI [^)]*\)", "", text).rstrip(". ")


def _zone_reasons(zone: BeamZone, r: SectionResult) -> list[Reason]:
    demand, found = zone.demands, []

    def add(what: str, text: str, fails: bool = True, ratio: float = 1.0) -> None:
        found.append(Reason(zone.name, what, text, fails, ratio))

    codes = r.codes
    for sign, face, mu, capacity, needed, provided in (
        ("+", "Positive", demand.mu_pos_kN_m, r.phi_mn_pos_kN_m, r.as_bot_req_mm2, r.as_bot_prov_mm2),
        ("-", "Negative", demand.mu_neg_kN_m, r.phi_mn_neg_kN_m, r.as_top_req_mm2, r.as_top_prov_mm2),
    ):
        mine = {code for code, text in r.issues if text.startswith(face)}
        bars, mu = "bottom" if sign == "+" else "top", abs(mu)
        what = f"{bars.capitalize()} moment"
        if "flexure_section" in mine:
            add(what, f"section too small, {mu:.1f} > {capacity:.1f} kN.m", ratio=SECTION + mu / max(capacity, 1e-6))
        elif mu > capacity:
            add(what, f"{mu:.1f} > {capacity:.1f} kN.m, {bars} bars {provided:.0f} < {needed:.0f} mm²"
                if provided < needed else f"{mu:.1f} > {capacity:.1f} kN.m", ratio=mu / max(capacity, 1e-6))
        elif "flexure_steel" in mine:
            minimum = r.values.get("pos_as_min" if sign == "+" else "neg_as_min", 0.0) >= needed
            add(what, f"{bars} bars {provided:.0f} < {needed:.0f} mm²{' (minimum steel)' if minimum else ''}",
                ratio=needed / max(provided, 1e-6))
        elif "over_reinforced" in mine:
            add(what, f"too many {bars} bars, over-reinforced")
    vu, vn = abs(demand.vu_kN), r.phi_vn_kN
    if "shear_section" in codes:
        add("Shear", "section too small", ratio=SECTION + vu / max(vn, 1e-6))
    elif "shear_steel" in codes:
        need, have = r.av_s_req_mm2_per_mm, r.av_s_prov_mm2_per_mm
        add("Shear", f"Av/s {have:.3f} < {need:.3f} mm²/mm", ratio=need / max(have, 1e-6))
    elif vu > vn:
        add("Shear", f"{vu:.1f} > {vn:.1f} kN", ratio=vu / max(vn, 1e-6))
    done = {"flexure_section", "flexure_steel", "over_reinforced", "shear_section", "shear_steel"}
    for code, text in r.issues:
        if code not in done:
            what = "Torsion" if code.startswith("torsion") else "Detailing"
            add(what, _plain(text).removeprefix("Torsion: "), code in STRENGTH_CODES, r.utilization_torsion if code.startswith("torsion") else 0.0)
    if r.utilization_torsion > 1 and not any(x.what == "Torsion" and x.fails for x in found):
        add("Torsion", f"needed / capacity = {r.utilization_torsion:.2f}", ratio=r.utilization_torsion)
    return found


def reasons(beam: BeamModel, result: BeamResult) -> list[Reason]:
    """Everything that keeps the beam from PASS, failures first."""
    found = [x for zone in beam.zones for x in _zone_reasons(zone, result.zones[zone.name])]
    x = result.deflection
    if x and x.issues:
        for name, value, limit in (("live", x.live_mm, x.live_limit_mm), ("long-term", x.long_term_mm, x.long_limit_mm)):
            if value > limit:
                found.append(Reason(BEAM, "Deflection", f"{name} {value:.1f} > {limit:.1f} mm", True, value / limit))
    shown = set(x.issues) if x else set()
    found += [Reason(BEAM, "Depth", _plain(t), False) for t in result.beam_issues if t not in shown]
    return sorted(found, key=lambda r: not r.fails)


def reason_text(beam: BeamModel, result: BeamResult) -> str:
    """One line for the table: the worst place of each kind of failure, or of each remark if nothing fails."""
    if result.status == "PASS":
        return "-"
    found = reasons(beam, result)
    if result.status == "FAIL":
        found = [r for r in found if r.fails] or found
    worst: dict[str, Reason] = {}
    for r in found:
        if r.what not in worst or r.ratio > worst[r.what].ratio:
            worst[r.what] = r
    return "; ".join(r.short for r in sorted(worst.values(), key=lambda r: -r.ratio))
