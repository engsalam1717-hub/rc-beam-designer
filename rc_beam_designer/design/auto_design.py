"""Automatic choice of bars and stirrups.

The rebar rule for the beam depth limits diameters, layers, spacing and side
bars, and the leg rule for the width gives the stirrup legs. For each allowed
combination the least number of bars and the widest stirrup spacing that pass
the full check are found in each zone. The combinations are ranked by steel
weight, with a small penalty for arrangements that are harder to build.
Diameters, legs and side bars are the same along a beam; only bar counts and
stirrup spacing change between zones.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, replace

from rc_beam_designer.design.bar_library import bar_area_mm2, bars_per_layer, steel_area_per_length
from rc_beam_designer.design.design_engine import RCBeamDesigner
from rc_beam_designer.design.quantities import beam_quantities
from rc_beam_designer.design.lines import joints
from rc_beam_designer.models.beam import (
    STATUS_ORDER,
    STIRRUPS_SAME,
    BeamDemands,
    BeamModel,
    DesignSettings,
    LegRule,
    RebarRule,
    ReinforcementLayout,
)

FLEXURE_CODES = {"flexure_section", "flexure_steel", "over_reinforced", "bar_count", "bar_fit", "crack_spacing"}
STIRRUP_CODES = {"shear_steel", "torsion_stirrups", "stirrup_spacing"}
SIDE_CODES = {"torsion_side", "torsion_long", "torsion_dia", "skin"}
MAX_EXTRA_BARS = 4
LARGER_NOTE = "The tables have no solution for this beam, so larger bars or more stirrup legs were used."
NO_SOLUTION_NOTE = "No arrangement of the allowed bars passes. The strongest one that fits is shown."

Found = tuple[float, list[ReinforcementLayout]]  # score (lower is better), zones

SECOND_LAYER_PENALTY = 0.04
MIXED_DIAMETERS_PENALTY = 0.01
SECTION_STEP_MM = 50
SECTION_STEPS = 14


@dataclass
class DesignOption:
    layouts: list[ReinforcementLayout]
    steel_kg: float
    max_ratio: float
    layers: int
    in_table: bool


class AutoDesigner:
    def __init__(self, engine: RCBeamDesigner, settings: DesignSettings) -> None:
        self.engine = engine
        self.settings = settings

    # ---- whole beams -------------------------------------------------------
    def design(self, beam: BeamModel) -> None:
        """Set the reinforcement of every zone."""
        rule = self.rule(beam)
        found, note = self.find(beam, rule), ""
        if not found and self.settings.use_larger_bars:
            rule = self.larger(rule)
            found, note = self.find_with_more_legs(beam, rule), LARGER_NOTE
        if not found:
            found, note = (0.0, self._closest(beam, rule)), f"{NO_SOLUTION_NOTE} {self.advice(beam)}"
        self._apply(beam, found[1], note)

    def options(self, beam: BeamModel, limit: int = 8) -> list[DesignOption]:
        """The best passing arrangements, best first, to choose from by hand."""
        rule, legs = self.rule(beam), self.legs(beam)
        found = [(*f, True) for f in self._search(beam, rule, legs)]
        known = [f[1] for f in found]
        larger = self.larger(rule)
        for more in self._leg_steps(beam):
            extra = [(*f, False) for f in self._search(beam, larger, more) if f[1] not in known]
            found += extra
            if found:
                break
        # Both groups are always shown: inside the table, and with larger bars.
        found.sort(key=lambda f: f[0])
        inside, outside = [f for f in found if f[2]], [f for f in found if not f[2]]
        outside = outside[: max(limit - len(inside), limit // 2)]
        inside = inside[: limit - len(outside)]
        options = []
        for _, layouts, in_table in sorted(inside + outside, key=lambda f: f[0]):
            trial = replace(beam, zones=[replace(z, reinforcement=r) for z, r in zip(beam.zones, layouts)])
            options.append(
                DesignOption(
                    layouts,
                    beam_quantities(trial, self.settings.ratios).steel_total_kg,
                    self.engine.check(trial).max_utilization,
                    max(self._layers(beam, r) for r in layouts),
                    in_table,
                )
            )
        return options

    def advice(self, beam: BeamModel) -> str:
        """The smallest deeper and wider sections that would pass with the same forces."""
        g, sizes = beam.geometry, []
        web = g.bw_mm if g.bw_mm > 0 else g.b_mm
        for deeper in (True, False):
            for step in range(1, SECTION_STEPS + 1):
                more = step * SECTION_STEP_MM
                if deeper:
                    size = replace(g, h_mm=g.h_mm + more)
                else:
                    size = replace(g, bw_mm=web + more, b_mm=max(g.b_mm, web + more))
                trial = replace(beam, geometry=size)
                rule = self.rule(trial)
                found = self.find(trial, rule)
                if not found and self.settings.use_larger_bars:
                    found = self.find_with_more_legs(trial, self.larger(rule))
                if found and not self.engine.check(trial).beam_issues:
                    sizes.append(f"{size.bw_mm if g.bw_mm > 0 else size.b_mm:.0f} x {size.h_mm:.0f}")
                    break
        if not sizes:
            return "Even a much larger section does not pass; check the forces."
        return f"Try a section of {' or '.join(sizes)} mm, then run ETABS again because the forces will change."

    def design_line(self, beams: list[BeamModel]) -> None:
        """Design beams that continue each other with the same bar diameters."""
        best: tuple[float, list[Found]] | None = None
        if len(beams) > 1:
            rules = [self.rule(b) for b in beams]
            shared = [d for d in self._mains(rules[0]) if all(d in self._mains(r) for r in rules)]
            for top in shared:
                for bottom in shared:
                    found = []
                    for beam, rule in zip(beams, rules):
                        one = self.find(beam, rule, tops=[top], bottoms=[bottom])
                        if not one:
                            break
                        found.append(one)
                    else:
                        total = sum(f[0] * b.length_m for f, b in zip(found, beams))
                        if best is None or total < best[0] * 0.999:
                            best = total, found
        if best is None:
            for beam in beams:
                self.design(beam)
        else:
            for beam, found in zip(beams, best[1]):
                self._apply(beam, found[1], "")
        self._match_supports(beams)

    def _match_supports(self, beams: list[BeamModel]) -> None:
        """Top bars run through a support, so both sides get the larger count."""
        for a, zone_a, b, zone_b in joints(beams):
            ra, rb = a.zones[zone_a].reinforcement, b.zones[zone_b].reinforcement
            if ra.top_bar_dia_mm != rb.top_bar_dia_mm or ra.top_bar_count == rb.top_bar_count:
                continue
            beam, zone, count = (a, zone_a, rb.top_bar_count) if ra.top_bar_count < rb.top_bar_count else (
                b, zone_b, ra.top_bar_count)
            before, zones = self.engine.check(beam), copy.deepcopy(beam.zones)
            beam.zones[zone].reinforcement.top_bar_count = count
            middle = beam.zones[1].reinforcement
            middle.top_bar_count = max(middle.top_bar_count, math.ceil(count / 3))
            if STATUS_ORDER[self.engine.check(beam).status] > STATUS_ORDER[before.status]:
                beam.zones = zones  # the narrower beam has no room for them

    @staticmethod
    def _apply(beam: BeamModel, layouts: list[ReinforcementLayout], note: str) -> None:
        for zone, layout in zip(beam.zones, layouts):
            zone.reinforcement = layout
        beam.design_mode, beam.design_note, beam.beam_type = "Auto", note, ""

    # ---- rules -------------------------------------------------------------
    def rule(self, beam: BeamModel) -> RebarRule:
        rules = sorted(self.settings.rules, key=lambda r: r.max_depth_mm)
        return next((r for r in rules if beam.geometry.h_mm <= r.max_depth_mm + 0.5), rules[-1])

    def _dias(self, low: int, high: int) -> list[int]:
        return sorted(d for d in self.settings.bar_dias_mm if low <= d <= high) or [high]

    def _mains(self, rule: RebarRule) -> list[int]:
        return self._dias(rule.main_min, rule.main_max)

    def larger(self, rule: RebarRule) -> RebarRule:
        largest = max(self.settings.bar_dias_mm)
        return replace(
            rule,
            main_max=max(rule.main_max, largest),
            max_layers=2,
            stirrup_max=max(rule.stirrup_max, min(largest, 12)),
            side_max_no=max(rule.side_max_no, 12),
        )

    def leg_rule(self, beam: BeamModel) -> LegRule:
        rules = sorted(self.settings.leg_rules, key=lambda r: r.max_width_mm)
        web = beam.geometry.bw_mm if beam.geometry.bw_mm > 0 else beam.geometry.b_mm
        return next((r for r in rules if web <= r.max_width_mm + 0.5), rules[-1])

    def legs(self, beam: BeamModel) -> int:
        """Stirrup legs from the width table."""
        return self.leg_rule(beam).legs

    def _leg_steps(self, beam: BeamModel) -> range:
        legs = self.legs(beam)
        return range(legs, legs + 5, 2)

    # ---- search ------------------------------------------------------------
    def find(self, beam: BeamModel, rule: RebarRule, legs=None, tops=None, bottoms=None) -> Found | None:
        """Best passing arrangement within the rule."""
        found = self._search(beam, rule, legs or self.legs(beam), tops, bottoms)
        return min(found, key=lambda f: f[0], default=None)

    def find_with_more_legs(self, beam: BeamModel, rule: RebarRule) -> Found | None:
        for legs in self._leg_steps(beam):
            found = self.find(beam, rule, legs)
            if found:
                return found
        return None

    def _search(self, beam: BeamModel, rule: RebarRule, legs: int, tops=None, bottoms=None) -> list[Found]:
        """Every combination of diameters that passes."""
        found = []
        for stirrup in self._dias(rule.stirrup_min, rule.stirrup_max):
            base = self._base(beam, legs, stirrup, rule)
            bottom_counts = {d: self._counts(beam, base, rule, "bot", d) for d in bottoms or self._mains(rule)}
            top_counts = {d: self._counts(beam, base, rule, "top", d) for d in tops or self._mains(rule)}
            for bottom, n_bot in bottom_counts.items():
                for top, n_top in top_counts.items():
                    if n_bot is None or n_top is None:
                        continue
                    pair = replace(base, top_bar_dia_mm=top, bot_bar_dia_mm=bottom)
                    layouts = self._stirrups_and_sides(beam, pair, rule, n_top, n_bot)
                    if layouts:
                        found.append((self._score(beam, layouts), layouts))
        return found

    def _score(self, beam: BeamModel, layouts: list[ReinforcementLayout]) -> float:
        """Steel, made a little worse where it is harder to build."""
        first = layouts[0]
        penalty = 1.0
        if any(self._layers(beam, r) > 1 for r in layouts):
            penalty += SECOND_LAYER_PENALTY
        if first.top_bar_dia_mm != first.bot_bar_dia_mm:
            penalty += MIXED_DIAMETERS_PENALTY
        return steel_area_per_length(beam.geometry, layouts, self.settings.ratios) * penalty

    def _layers(self, beam: BeamModel, r: ReinforcementLayout) -> int:
        top = r.top_bar_count > self._fit(beam, r, r.top_bar_dia_mm)
        bottom = r.bot_bar_count > self._fit(beam, r, r.bot_bar_dia_mm)
        return 2 if top or bottom else 1

    def _target(self, demand: BeamDemands) -> BeamDemands:
        """Forces raised so that a passing check stays under the target ratio."""
        k = 1 / self.settings.target_ratio
        return replace(
            demand,
            mu_pos_kN_m=demand.mu_pos_kN_m * k,
            mu_neg_kN_m=demand.mu_neg_kN_m * k,
            vu_kN=demand.vu_kN * k,
            tu_kN_m=demand.tu_kN_m * k,
        )

    def _base(self, beam: BeamModel, legs: int, stirrup: int, rule: RebarRule) -> ReinforcementLayout:
        s = self.settings
        return ReinforcementLayout(
            cover_top_mm=s.cover_top_mm,
            cover_bot_mm=s.cover_bot_mm,
            cover_side_mm=s.cover_side_mm,
            top_bar_dia_mm=self._mains(rule)[0],
            bot_bar_dia_mm=self._mains(rule)[0],
            top_bar_count=legs,
            bot_bar_count=legs,
            stirrup_dia_mm=stirrup,
            stirrup_legs=legs,
            stirrup_spacing_mm=float(rule.spacing_min),
            bars_per_layer=self.leg_rule(beam).bars_per_layer,
        )

    def _fit(self, beam: BeamModel, layout: ReinforcementLayout, dia: int) -> int:
        if layout.bars_per_layer:
            return layout.bars_per_layer
        g = beam.geometry
        web = g.bw_mm if g.bw_mm > 0 else g.b_mm
        inner = web - 2 * (layout.cover_side_mm + layout.stirrup_dia_mm)
        return bars_per_layer(inner, dia, self.settings.aggregate_mm)

    def _counts(self, beam: BeamModel, base: ReinforcementLayout, rule: RebarRule, face: str, dia: int):
        """Bars at left, middle and right for one face, or None."""
        s = self.settings
        layout = replace(base, **{f"{face}_bar_dia_mm": dia})
        counts = [self._bars(beam, layout, rule.max_layers, self._target(z.demands), face) for z in beam.zones]
        if None in counts:
            return None
        if beam.length_m <= s.same_bars_length_m or (face == "bot" and s.no_extra_bottom):
            return [max(counts)] * len(counts)
        third = math.ceil(max(counts) / 3)  # at least a third runs through, 9.7.3.8
        return [max(n, third) for n in counts]

    def _bars(self, beam: BeamModel, layout: ReinforcementLayout, layers: int, demand: BeamDemands, face: str):
        """Least bar count at one face for flexure and spacing, or None."""
        fit = self._fit(beam, layout, getattr(layout, f"{face}_bar_dia_mm"))
        for count in range(max(layout.stirrup_legs, layout.bars_per_layer), layers * fit + 1):
            if count == fit + 1:
                continue  # one bar alone in the second layer
            codes = self._face_codes(beam, replace(layout, **{f"{face}_bar_count": count}), demand, face)
            if not codes:
                return count
            if "over_reinforced" in codes:
                return None
        return None

    def _face_codes(self, beam: BeamModel, layout: ReinforcementLayout, demand: BeamDemands, face: str) -> set[str]:
        """Flexure and spacing issues at one face only."""
        if face == "top":
            names, only = ("Top", "Negative"), BeamDemands(mu_neg_kN_m=demand.mu_neg_kN_m, vu_kN=1e-6)
        else:
            names, only = ("Bottom", "Positive"), BeamDemands(mu_pos_kN_m=demand.mu_pos_kN_m, vu_kN=1e-6)
        issues = self.engine.check_section(beam.geometry, beam.materials, layout, only).issues
        return {code for code, text in issues if code in FLEXURE_CODES and text.startswith(names)}

    def _stirrups_and_sides(self, beam: BeamModel, base: ReinforcementLayout, rule: RebarRule, tops, bottoms):
        """Add stirrup spacing, and the lightest mix of side and extra bars if torsion needs them."""
        best: Found | None = None
        for side_count, side_dia in self._side_options(rule):
            for extra in range(MAX_EXTRA_BARS + 1):
                layouts, codes = [], set()
                for zone, n_top, n_bot in zip(beam.zones, tops, bottoms):
                    layout = replace(
                        base,
                        top_bar_count=n_top + extra,
                        bot_bar_count=n_bot + extra,
                        side_bar_count=side_count,
                        side_bar_dia_mm=side_dia,
                    )
                    layout, found = self._space_stirrups(beam, layout, rule, self._target(zone.demands))
                    layouts.append(layout)
                    codes |= found
                if not codes:
                    layouts = self._same_stirrups(beam, layouts)
                    score = self._score(beam, layouts)
                    if best is None or score < best[0]:
                        best = score, layouts
                    if extra == 0:
                        return best[1]  # more side bars only add steel
                    break
                if codes - SIDE_CODES:
                    if extra == 0:
                        return best[1] if best else None  # side bars cannot help
                    break
                if codes != {"torsion_long"}:
                    break  # only side bars can help
        return best[1] if best else None

    def _side_options(self, rule: RebarRule) -> list[tuple[int, int]]:
        first = max(2, rule.side_min_no + rule.side_min_no % 2)
        dias = self._dias(rule.side_min, rule.side_max)
        options = [(n, d) for n in range(first, rule.side_max_no + 1, 2) for d in dias]
        return [(0, dias[0])] + sorted(options, key=lambda o: (o[0] * bar_area_mm2(o[1]), o[0]))

    def _same_stirrups(self, beam: BeamModel, layouts: list[ReinforcementLayout]) -> list[ReinforcementLayout]:
        mode = self.settings.stirrups_same
        spacings = [r.stirrup_spacing_mm for r in layouts]
        if mode == STIRRUPS_SAME[0] or beam.length_m <= self.settings.same_bars_length_m:
            spacings = [min(spacings)] * 3
        elif mode == STIRRUPS_SAME[1]:
            spacings[0] = spacings[2] = min(spacings[0], spacings[2])
        return [replace(r, stirrup_spacing_mm=x) for r, x in zip(layouts, spacings)]

    def _space_stirrups(self, beam: BeamModel, layout: ReinforcementLayout, rule: RebarRule, demand: BeamDemands):
        """Widest spacing that passes, and the issues that remain."""
        half_depth = (beam.geometry.h_mm - layout.cover_bot_mm - layout.stirrup_dia_mm - 25) / 2
        spacings = [*range(rule.spacing_max, rule.spacing_min, -rule.spacing_step), rule.spacing_min]
        spacings = [x for x in spacings if x <= half_depth] or [rule.spacing_min]
        codes: set[str] = set()
        for spacing in spacings:
            layout = replace(layout, stirrup_spacing_mm=float(spacing))
            codes = self.engine.check_section(beam.geometry, beam.materials, layout, demand).codes
            if not codes & STIRRUP_CODES:
                break
        return layout, codes - {"axial", "no_forces"}

    # ---- nothing passes ----------------------------------------------------
    def _closest(self, beam: BeamModel, rule: RebarRule) -> list[ReinforcementLayout]:
        """The strongest arrangement that fits, for review."""
        dia = self._mains(rule)[-1]
        base = replace(
            self._base(beam, self.legs(beam), self._dias(rule.stirrup_min, rule.stirrup_max)[-1], rule),
            top_bar_dia_mm=dia,
            bot_bar_dia_mm=dia,
        )
        fit = self._fit(beam, base, dia)
        base.stirrup_legs = max(2, min(base.stirrup_legs, fit))
        layouts = []
        for zone in beam.zones:
            layout = replace(base)
            for face in ("top", "bot"):
                count = self._bars(beam, base, rule.max_layers, self._target(zone.demands), face)
                setattr(layout, f"{face}_bar_count", count or self._most_bars(beam, base, face, fit, rule.max_layers))
            layouts.append(self._space_stirrups(beam, layout, rule, self._target(zone.demands))[0])
        return layouts

    def _most_bars(self, beam: BeamModel, base: ReinforcementLayout, face: str, fit: int, layers: int) -> int:
        """Most bars that fit without over-reinforcing the section."""
        for count in range(layers * fit, base.stirrup_legs, -1):
            layout = replace(base, **{f"{face}_bar_count": count})
            if count != fit + 1 and "over_reinforced" not in self._face_codes(beam, layout, BeamDemands(), face):
                return count
        return max(base.stirrup_legs, base.bars_per_layer)
