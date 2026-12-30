"""Net steel and concrete quantities.

Concrete is the web over the full depth, between support faces. Through and
side bars run from centre to centre of the supports. Extra top bars run from
the support centre to L/4 + h or L/3 past the face, whichever is longer, and
extra bottom bars stop short of the supports. Stirrups include two
hooks each. Laps, end anchorage beyond the support centre and waste are not
included.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from rc_beam_designer.design.bar_library import bar_area_mm2
from rc_beam_designer.models.beam import (
    BeamModel,
    ReinforcementLayout,
    ZoneRatios,
    as_ratios,
    extra_bars,
    through_bars,
)

STEEL_KG_PER_MM2_M = 7850e-6  # kg for 1 mm2 of bar, 1 m long


@dataclass
class Quantities:
    concrete_m3: float = 0.0
    steel_kg: Counter = field(default_factory=Counter)  # by bar diameter

    @property
    def steel_total_kg(self) -> float:
        return sum(self.steel_kg.values())

    @property
    def steel_t(self) -> float:
        return self.steel_total_kg / 1000

    @property
    def ratio_t_m3(self) -> float:
        return self.steel_t / self.concrete_m3 if self.concrete_m3 > 0 else 0.0


def total(items: Iterable[Quantities]) -> Quantities:
    result = Quantities()
    for q in items:
        result.concrete_m3 += q.concrete_m3
        result.steel_kg.update(q.steel_kg)
    return result


def stirrup_length_m(beam: BeamModel, r: ReinforcementLayout) -> float:
    """Total bar length of one stirrup set, on the bar centre line, with hooks."""
    g = beam.geometry
    web = g.bw_mm if g.bw_mm > 0 else g.b_mm
    width = web - 2 * r.cover_side_mm - r.stirrup_dia_mm
    height = g.h_mm - r.cover_top_mm - r.cover_bot_mm - r.stirrup_dia_mm
    hooks = 2 * max(6 * r.stirrup_dia_mm, 75)  # 25.3.2
    length = 2 * (width + height) + hooks
    inner = r.stirrup_legs - 2
    if inner > 0:
        gap = width / (r.stirrup_legs - 1)
        length += inner // 2 * (2 * (gap + height) + hooks)  # inner closed ties
        length += inner % 2 * (height + hooks)  # one crosstie
    return length / 1000


def beam_quantities(beam: BeamModel, ratios: ZoneRatios | float) -> Quantities:
    k = as_ratios(ratios)
    g = beam.geometry
    web = g.bw_mm if g.bw_mm > 0 else g.b_mm
    clear = beam.clear_span_m
    full = max(beam.length_m, clear)
    support = (full - clear) / 2
    top = k.top_length(clear, g.h_mm)
    top_mid = max(clear - 2 * k.top * clear, 0.0)
    reach = {
        "top": [top + support, top_mid, top + support],
        "bot": [k.bottom * clear + support, (1 - 2 * k.bottom) * clear, k.bottom * clear + support],
    }
    q = Quantities(concrete_m3=web * g.h_mm * clear / 1e6)

    def add(dia: int, length_m: float) -> None:
        if length_m > 0:
            q.steel_kg[dia] += bar_area_mm2(dia) * length_m * STEEL_KG_PER_MM2_M

    layouts = [z.reinforcement for z in beam.zones]
    for face in ("top", "bot"):
        through, dia = through_bars(beam, face)
        add(dia, through * full)
        extra = extra_bars(beam, face)
        always = Counter({d: min(dict((y, x) for x, y in zone).get(d, 0) for zone in extra) for zone in extra for _, d in zone})
        for d, n in always.items():
            add(d, n * full)  # extra bars found in every zone are not cut
        for zone, length in zip(extra, reach[face]):
            for n, d in zone:
                add(d, (n - always[d]) * length)
    side = max(layouts, key=lambda r: r.side_bar_count)
    add(side.side_bar_dia_mm, side.side_bar_count * full)
    ends = k.stirrups * clear
    for r, length in zip(layouts, (ends, clear - 2 * ends, ends)):
        add(r.stirrup_dia_mm, length * 1000 / max(r.stirrup_spacing_mm, 1) * stirrup_length_m(beam, r))
    return q
