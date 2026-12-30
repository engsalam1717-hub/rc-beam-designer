"""Deflection from the unfactored ETABS moments (ACI 318-19, 24.2).

The moment diagram is integrated twice with one effective stiffness for the
beam, and the deflection is measured from the line between the supports. For a
cantilever it is measured from the tangent at the fixed end, so rotation of the
support is not included.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from rc_beam_designer.design.bar_library import group_area_mm2
from rc_beam_designer.design.code_utils import ES_MPA
from rc_beam_designer.models.beam import CANTILEVER, BeamModel, Deflection, ReinforcementLayout

if TYPE_CHECKING:
    from rc_beam_designer.design.design_engine import RCBeamDesigner

XI_FIVE_YEARS = 2.0  # Table 24.2.4.1.3
LIVE_LIMIT = 360  # Table 24.2.2, floors


@dataclass(frozen=True)
class DeflectionRules:
    long_term_limit: int = 480
    sustained_live: float = 0.25


@dataclass
class Section:
    """Gross and cracked stiffness of one cross section for one bending direction."""

    ig: float
    icr: float
    mcr: float  # N.mm

    def effective(self, ma: float) -> float:
        """Table 24.2.3.5."""
        limit = 2 / 3 * self.mcr
        if abs(ma) <= limit or self.icr >= self.ig:
            return self.ig
        return self.icr / (1 - (limit / abs(ma)) ** 2 * (1 - self.icr / self.ig))


def modulus(beam: BeamModel) -> float:
    """19.2.2.1."""
    m = beam.materials
    if m.wc_kg_m3 >= 2300:
        return 4700 * math.sqrt(m.fc_mpa)
    return m.wc_kg_m3**1.5 * 0.043 * math.sqrt(m.fc_mpa)


def section(beam: BeamModel, r: ReinforcementLayout, sagging: bool, engine: RCBeamDesigner) -> Section:
    g, m = beam.geometry, beam.materials
    bw, h = (g.bw_mm if g.bw_mm > 0 else g.b_mm), g.h_mm
    flanged = g.b_mm > bw and g.hf_mm > 0
    over, hf = (g.b_mm - bw, g.hf_mm) if flanged else (0.0, 0.0)
    at_top = g.shape == "T"
    area = bw * h + over * hf
    y_flange = h - hf / 2 if at_top else hf / 2  # from the bottom
    y = (bw * h * h / 2 + over * hf * y_flange) / area
    ig = bw * h**3 / 12 + bw * h * (y - h / 2) ** 2 + over * hf**3 / 12 + over * hf * (y - y_flange) ** 2
    fr = 0.62 * m.lambda_c * math.sqrt(m.fc_mpa)  # 19.2.3.1
    mcr = fr * ig / (y if sagging else h - y)  # 24.2.3.5

    inner = bw - 2 * (r.cover_side_mm + r.stirrup_dia_mm)
    d_top, d_bot = (engine._effective_depth(h, inner, r, f) for f in ("top", "bot"))
    a_top, a_bot = group_area_mm2(r.bars("top")), group_area_mm2(r.bars("bot"))
    d, d_c, a_t, a_c = (d_bot, h - d_top, a_bot, a_top) if sagging else (d_top, h - d_bot, a_top, a_bot)
    n = ES_MPA / modulus(beam)
    wide = over if (sagging == at_top) else 0.0  # flange in compression

    def balance(x: float) -> float:
        t = min(x, hf)
        steel_c = (n - 1) * a_c * (x - d_c) if x > d_c else 0.0
        return bw * x * x / 2 + wide * t * (x - t / 2) + steel_c - n * a_t * (d - x)

    low, high = 0.0, d
    for _ in range(50):
        x = (low + high) / 2
        low, high = (x, high) if balance(x) < 0 else (low, x)
    t = min(x, hf) if wide else 0.0
    icr = bw * x**3 / 3 + wide * (t**3 / 12 + t * (x - t / 2) ** 2) + n * a_t * (d - x) ** 2
    icr += (n - 1) * a_c * (x - d_c) ** 2 if x > d_c else 0.0
    return Section(ig, icr, mcr)


def refine(xs: list[float], moments: list[float], parts: int = 8) -> tuple[list[float], list[float]]:
    """More points between the ETABS stations, on the curve that the distributed load gives the moment there.

    Straight lines between stations half a metre apart lose part of the sagging moment. The curvature of an interval
    is the smaller of those at its ends, so that a point load at a station is not taken as a distributed one.
    """
    n = len(xs)
    if n < 4:
        return xs, moments
    bend = [0.0] * n
    for i in range(1, n - 1):
        a, b = xs[i] - xs[i - 1], xs[i + 1] - xs[i]
        bend[i] = 2 * ((moments[i + 1] - moments[i]) / b - (moments[i] - moments[i - 1]) / a) / (a + b)
    fine_x, fine_m = [xs[0]], [moments[0]]
    for i in range(n - 1):
        first = min(max(i, 1), n - 3)
        p, q = bend[first], bend[first + 1]
        k = min(p, q, key=abs) if p * q > 0 else 0.0
        dx = xs[i + 1] - xs[i]
        for j in range(1, parts + 1):
            t = j / parts
            fine_x.append(xs[i] + t * dx)
            fine_m.append(moments[i] + t * (moments[i + 1] - moments[i]) - k / 2 * t * (1 - t) * dx * dx)
    return fine_x, fine_m


def curve(xs: list[float], moments: list[float], fixed: int | None) -> list[float]:
    """Double integral of the moment (kN.m3), downward positive.

    fixed: None for a beam on two supports, or the index of the fixed end.
    """
    if fixed:
        reversed_x = [xs[-1] - x for x in reversed(xs)]
        return curve(reversed_x, moments[::-1], 0)[::-1]
    slope, value = [0.0], [0.0]
    for i in range(1, len(xs)):
        dx, a, b = xs[i] - xs[i - 1], moments[i - 1], moments[i]
        slope.append(slope[-1] + dx * (a + b) / 2)
        value.append(value[-1] + slope[-2] * dx + dx * dx * (2 * a + b) / 6)
    if fixed is None:
        end, length = value[-1], xs[-1] - xs[0]
        value = [v - end * (x - xs[0]) / length for v, x in zip(value, xs)]
    return [-v for v in value]


def calculate_deflection(beam: BeamModel, rules: DeflectionRules, engine: RCBeamDesigner) -> Deflection:
    rows = sorted(beam.service)
    xs = [r[0] for r in rows]
    dead = [r[1] for r in rows]
    full = [r[1] + r[2] for r in rows]
    sustained = [r[1] + rules.sustained_live * r[2] for r in rows]
    span_mm = (xs[-1] - xs[0]) * 1000
    ends, layouts = beam.continuous_ends, [z.reinforcement for z in beam.zones]
    cantilever = beam.support == CANTILEVER
    middle = section(beam, layouts[1], not cantilever, engine)
    supports = [section(beam, layouts[0], False, engine), section(beam, layouts[2], False, engine)]
    fixed_zone = 0 if ends[0] else 2

    def stiffness(moments: list[float]) -> float:
        """24.2.3.6 and 24.2.3.7."""
        edge = [-min(moments[0], 0) * 1e6, -min(moments[-1], 0) * 1e6]
        if cantilever:
            return supports[fixed_zone // 2].effective(edge[fixed_zone // 2])
        ie = middle.effective(max(moments) * 1e6)
        negative = [s.effective(m) for s, m, on in zip(supports, edge, ends) if on]
        return (ie + sum(negative) / len(negative)) / 2 if negative else ie

    ec = modulus(beam)

    def largest(moments: list[float], ie: float) -> float:
        # kN.m3 to N.mm3 is 1e12
        x, m = refine(xs, moments)
        fixed = (0 if ends[0] else len(x) - 1) if cantilever else None
        return max((v * 1e12 / (ec * ie) for v in curve(x, m, fixed)), key=abs)

    ie_full, ie_dead = stiffness(full), stiffness(dead)
    total, dead_only = largest(full, ie_full), largest(dead, ie_dead)
    long_sustained = largest(sustained, ie_full)  # cracked by the full load, conservative
    g = beam.geometry
    bw = g.bw_mm if g.bw_mm > 0 else g.b_mm
    layout = layouts[fixed_zone if cantilever else 1]
    face = "bot" if cantilever else "top"
    inner = bw - 2 * (layout.cover_side_mm + layout.stirrup_dia_mm)
    d = engine._effective_depth(g.h_mm, inner, layout, "top" if cantilever else "bot")
    rho_c = group_area_mm2(layout.bars(face)) / (bw * d)
    factor = XI_FIVE_YEARS / (1 + 50 * rho_c)  # 24.2.4.1.1
    live = max(total - dead_only, 0.0)
    after = factor * max(long_sustained, 0.0) + live
    result = Deflection(
        span_mm=span_mm, ec=ec, ig=middle.ig, icr=middle.icr, mcr=middle.mcr / 1e6, ma=max(full, key=abs), ie=ie_full,
        dead_mm=dead_only, total_mm=total, live_mm=live, sustained_mm=long_sustained, rho_c=rho_c, factor=factor,
        long_term_mm=after, live_limit_mm=span_mm / LIVE_LIMIT, long_limit_mm=span_mm / rules.long_term_limit,
        long_limit=rules.long_term_limit, sustained_live=rules.sustained_live,
    )
    for name, value, limit, divisor in (
        ("Live load deflection", live, result.live_limit_mm, LIVE_LIMIT),
        ("Long-term deflection", after, result.long_limit_mm, rules.long_term_limit),
    ):
        if value > limit:
            result.issues.append(f"{name} {value:.1f} mm is above L/{divisor} = {limit:.1f} mm (ACI Table 24.2.2).")
    return result
