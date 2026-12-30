"""Fixed beam types: choose the best one for each beam, or suggest a table."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace

from rc_beam_designer.design.auto_design import AutoDesigner
from rc_beam_designer.design.bar_library import bar_area_mm2, group_area_mm2
from rc_beam_designer.design.quantities import beam_quantities
from rc_beam_designer.models.beam import (
    CANTILEVER,
    BeamDemands,
    BeamModel,
    BeamResult,
    BeamType,
    DesignSettings,
    ReinforcementLayout,
    extra_bars,
    through_bars,
)

NOT_STRENGTH = {"axial", "no_forces"}  # not solved by choosing bars
DEFLECTION_NOTE = "Strong enough, but every type of this size and length deflects too much."
MAX_GROUPS = 12  # beams of one size are first merged into this many groups


def type_layouts(t: BeamType, s: DesignSettings, ends: tuple[bool, bool] = (True, True)) -> list[ReinforcementLayout]:
    """Reinforcement at left, middle and right. ends: which supports are continuous."""
    base = ReinforcementLayout(
        cover_top_mm=s.cover_top_mm,
        cover_bot_mm=s.cover_bot_mm,
        cover_side_mm=s.cover_side_mm,
        top_bar_dia_mm=t.top_dia,
        bot_bar_dia_mm=t.bot_dia,
        side_bar_dia_mm=t.side_dia,
        side_bar_count=t.side_count,
        stirrup_dia_mm=t.stirrup_dia,
        stirrup_legs=t.legs,
        bars_per_layer=t.bars_per_layer,
    )

    def extra(face: str, main_dia: int, count: int, dia: int) -> dict[str, int]:
        if dia == main_dia:
            return {f"{face}_bar_count": getattr(base, f"{face}_bar_count") + count}
        return {f"{face}_extra_count": count, f"{face}_extra_dia_mm": dia}

    base = replace(base, top_bar_count=t.top_count, bot_bar_count=t.bot_count)
    bottom = extra("bot", t.bot_dia, t.bot_extra, t.bot_extra_dia)
    interior = extra("top", t.top_dia, t.top_extra, t.top_extra_dia)
    edge = extra("top", t.top_dia, t.top_edge, t.top_edge_dia)
    if t.cantilever:  # nothing is cut
        bottom_everywhere, top = bottom, [interior] * 3
    else:
        bottom_everywhere, top = {}, [interior if ends[0] else edge, {}, interior if ends[1] else edge]
    close = {"stirrup_spacing_mm": float(t.spacing_end)}
    wide = {"stirrup_spacing_mm": float(t.spacing_mid), "stirrup_dia_mm": t.stirrup_dia_mid}
    return [
        replace(base, **top[0], **bottom_everywhere, **close),
        replace(base, **top[1], **bottom, **wide),
        replace(base, **top[2], **bottom_everywhere, **close),
    ]


def web_size(beam: BeamModel) -> tuple[int, int]:
    g = beam.geometry
    return round(g.bw_mm if g.bw_mm > 0 else g.b_mm), round(g.h_mm)


def is_hidden(b_mm: float, h_mm: float) -> bool:
    """A beam within the slab depth: wider than it is deep."""
    return b_mm > h_mm


def mark_letters(t: BeamType) -> str:
    return "CB" if t.cantilever else "HB" if is_hidden(t.b_mm, t.h_mm) else "B"


def size_key(beam: BeamModel) -> tuple[bool, int, int]:
    """Beams with the same key choose from the same types."""
    return beam.support == CANTILEVER, *web_size(beam)


@dataclass
class TypeOption:
    type: BeamType
    trials: list[tuple[BeamModel, BeamResult]]  # copies of the beams with this type, and their full check


class TypeDesigner:
    def __init__(self, auto: AutoDesigner) -> None:
        self.auto, self.engine, self.settings = auto, auto.engine, auto.settings

    def _with_type(self, beam: BeamModel, t: BeamType) -> BeamModel:
        layouts = type_layouts(t, self.settings, beam.continuous_ends)
        return replace(beam, zones=[replace(z, reinforcement=r) for z, r in zip(beam.zones, layouts)])

    def passes(self, beam: BeamModel, t: BeamType) -> bool:
        zones = self.engine.check(self._with_type(beam, t)).zones.values()
        return all(not z.codes - NOT_STRENGTH and z.max_utilization <= self.settings.target_ratio for z in zones)

    def _deflects_within(self, beam: BeamModel, t: BeamType) -> bool:
        x = self.engine.check(self._with_type(beam, t)).deflection
        return not (x and x.issues)

    def options(self, beams: list[BeamModel], types: list[BeamType]) -> list[TypeOption]:
        """Every type of the size of these beams, also those that fail or are meant for another length."""
        found = []
        for t in types:
            if (bool(t.cantilever), t.b_mm, t.h_mm) == size_key(beams[0]):
                trials = [replace(self._with_type(b, t), beam_type=t.name) for b in beams]
                found.append(TypeOption(t, [(b, self.engine.check(b)) for b in trials]))
        return found

    def choose(self, beam: BeamModel, t: BeamType) -> None:
        """The type picked by hand, whether it passes or not."""
        self._use(beam, t, "")
        beam.design_mode = "Manual"  # so Auto Design and Assign Types ask first

    def fix(self, beam: BeamModel, types: list[BeamType]) -> str:
        """What would make a failing beam pass."""
        good = [o for o in self.options([beam], types) if o.trials[0][1].status == "PASS"]
        if good:
            ratio = self.settings.ratios
            best = min(good, key=lambda o: (
                not o.type.suits_length(beam.length_m), beam_quantities(o.trials[0][0], ratio).steel_total_kg))
            return f"Type {best.type.name} passes."
        return f"No type of this size passes. {self.auto.advice(beam)}"

    def assign(self, beam: BeamModel, types: list[BeamType]) -> bool:
        """Give the beam the lightest type of its size and length that passes, deflection included.

        Where every strong enough type deflects too much, the lightest of them is used and the beam stays FAIL.
        """
        cantilever = beam.support == CANTILEVER
        same_size = [t for t in types if (t.b_mm, t.h_mm) == web_size(beam) and bool(t.cantilever) == cantilever]
        in_table = bool(same_size)
        same_size = [t for t in same_size if t.suits_length(beam.length_m)]
        ratio = self.settings.ratios
        passing = [t for t in same_size if self.passes(beam, t)]
        if passing:
            stiff = [t for t in passing if self._deflects_within(beam, t)]
            best = min(stiff or passing, key=lambda t: beam_quantities(self._with_type(beam, t), ratio).steel_total_kg)
            self._use(beam, best, "" if stiff else DEFLECTION_NOTE)
            return True
        width, depth = web_size(beam)
        closest = min(same_size, key=lambda t: self._distance(beam, t), default=None)
        note = f"No beam type passes for this beam{self._reason(beam, closest)}." if same_size else f"There is no {'cantilever' if cantilever else 'beam'} type of size {width} x {depth}{f' for a length of {beam.length_m:.2f} m' if in_table else ''}."
        if self.settings.design_untyped or not same_size:
            self.auto.design(beam)
            beam.design_note = f"{note} It was designed on its own. {beam.design_note}".strip()
        else:
            self._use(beam, closest, f"{note} The closest one is shown.")
        return False

    def _distance(self, beam: BeamModel, t: BeamType) -> tuple[bool, float]:
        result = self.engine.check(self._with_type(beam, t))
        return result.max_utilization > 1, result.max_utilization

    def _reason(self, beam: BeamModel, t: BeamType | None) -> str:
        """What stops the closest type, for the design note."""
        if t is None:
            return ""
        for zone in self.engine.check(self._with_type(beam, t)).zones.values():
            for code, text in zone.issues:
                if code not in NOT_STRENGTH:
                    return f" (closest is {t.name}: {text.rstrip('.')})"
        return ""

    def _use(self, beam: BeamModel, t: BeamType, note: str) -> None:
        beam.zones = self._with_type(beam, t).zones
        beam.design_mode, beam.beam_type, beam.design_note = "Type", t.name, note

    # ---- suggested table ---------------------------------------------------
    def suggest(self, beams: list[BeamModel], per_size: int) -> list[BeamType]:
        """A table with up to `per_size` types for each section size, using the least steel."""
        sizes: dict[tuple[bool, int, int], list[BeamModel]] = {}
        for beam in beams:
            width, depth = web_size(beam)
            sizes.setdefault((beam.support == CANTILEVER, depth, width), []).append(beam)
        types = []
        for size in sorted(sizes):
            found = self._suggest_size(sizes[size], per_size)
            types += [self._as_cantilever(t) for t in found] if size[0] else found
        counts: dict[str, int] = {}
        for t in types:
            mark = mark_letters(t)
            counts[mark] = counts.get(mark, 0) + 1
            t.name = f"{mark}{counts[mark]}"
        return types

    @staticmethod
    def _as_cantilever(t: BeamType) -> BeamType:
        """The bars of the most stressed zone run the whole length."""
        return replace(t, cantilever=1, spacing_mid=min(t.spacing_end, t.spacing_mid), spacing_end=min(t.spacing_end, t.spacing_mid))

    def _suggest_size(self, beams: list[BeamModel], per_size: int) -> list[BeamType]:
        # Weakest demand first, then merged into a few groups of neighbours.
        ranked = []
        for beam in beams:
            found = self._type_for([beam])
            if found:
                ranked.append((found[0], beam))
        ranked.sort(key=lambda x: x[0])
        if not ranked:
            return []
        count = min(MAX_GROUPS, len(ranked))
        bounds = [round(i * len(ranked) / count) for i in range(count + 1)]
        groups = [[b for _, b in ranked[a:b_]] for a, b_ in zip(bounds, bounds[1:])]

        # Least total steel when the groups are cut into at most per_size runs.
        cost: dict[tuple[int, int], tuple[float, BeamType] | None] = {}
        for i in range(count):
            for j in range(i, count):
                members = [b for g in groups[i:j + 1] for b in g]
                found = self._type_for(members)
                cost[i, j] = (found[0] * sum(b.length_m for b in members), found[1]) if found else None
        best: list[tuple[float, list[BeamType]] | None] = [(0.0, [])] + [None] * count
        for _ in range(per_size):
            step = list(best)
            for end in range(1, count + 1):
                for start in range(end):
                    piece, before = cost[start, end - 1], best[start]
                    if piece and before and (step[end] is None or before[0] + piece[0] < step[end][0] * 0.98):
                        step[end] = before[0] + piece[0], before[1] + [piece[1]]
            best = step
        return best[count][1] if best[count] else [cost[i, i][1] for i in range(count) if cost[i, i]]

    def _type_for(self, beams: list[BeamModel]) -> tuple[float, BeamType] | None:
        """One type that carries every one of these beams, with its steel per metre."""
        def worst(name: str, zones: tuple[int, ...]) -> float:
            return max((getattr(b.zones[i].demands, name) for b in beams for i in zones), key=abs)

        names = ("mu_pos_kN_m", "mu_neg_kN_m", "vu_kN", "tu_kN_m", "pu_kN", "pu_tension_kN")
        end, middle = (BeamDemands(**{n: worst(n, z) for n in names}) for z in ((0, 2), (1,)))
        first = min(beams, key=lambda b: (b.geometry.b_mm, b.materials.fc_mpa))
        trial = replace(
            first,
            length_m=max(b.length_m for b in beams),
            zones=[replace(z, demands=d) for z, d in zip(first.zones, (end, middle, end))],
        )
        rule = self.auto.rule(trial)
        found = self.auto.find(trial, rule)
        if not found and self.settings.use_larger_bars:
            found = self.auto.find_with_more_legs(trial, self.auto.larger(rule))
        return (found[0], self._to_type(trial, found[1])) if found else None

    @staticmethod
    def _to_type(beam: BeamModel, layouts: list[ReinforcementLayout]) -> BeamType:
        end, middle = layouts[0], layouts[1]
        width, depth = web_size(beam)
        top, bottom = min(end.top_bar_count, middle.top_bar_count), min(end.bot_bar_count, middle.bot_bar_count)
        return BeamType(
            name="",
            b_mm=width,
            h_mm=depth,
            top_count=middle.top_bar_count if middle.top_bar_count > end.top_bar_count else top,
            top_dia=end.top_bar_dia_mm,
            top_extra=max(end.top_bar_count - middle.top_bar_count, 0),
            bot_count=end.bot_bar_count if end.bot_bar_count > middle.bot_bar_count else bottom,
            bot_dia=end.bot_bar_dia_mm,
            bot_extra=max(middle.bot_bar_count - end.bot_bar_count, 0),
            side_count=end.side_bar_count,
            side_dia=end.side_bar_dia_mm,
            stirrup_dia=end.stirrup_dia_mm,
            legs=end.stirrup_legs,
            spacing_end=round(end.stirrup_spacing_mm),
            spacing_mid=round(middle.stirrup_spacing_mm),
            bars_per_layer=end.bars_per_layer,
        )


def _natural(name: str) -> list:
    return [(int(x), "") if x.isdigit() else (0, x) for x in re.split(r"(\d+)", name)]


def group_name(beam: BeamModel) -> tuple:
    """Beams with the same key are alike: same type, or same size and bars."""
    if beam.beam_type:
        return ("", beam.beam_type)
    bars = tuple(
        (r.bars("top"), r.bars("bot"), r.side_bar_count, r.side_bar_dia_mm, r.stirrup_dia_mm, r.stirrup_legs,
         r.stirrup_spacing_mm)
        for r in (z.reinforcement for z in beam.zones)
    )
    key = min(str(bars), str(bars[::-1]))
    return (web_size(beam), key)  # the same beam drawn from the other end


@dataclass
class BeamGroup:
    name: str
    beams: list[BeamModel]


def group_beams(beams: list[BeamModel]) -> list[BeamGroup]:
    """Beam types first, then beams that happen to have the same bars."""
    found: dict[tuple, list[BeamModel]] = {}
    for beam in beams:
        found.setdefault(group_name(beam), []).append(beam)
    typed = sorted(((k[1], v) for k, v in found.items() if k[0] == ""), key=lambda x: _natural(x[0]))
    others = sorted((v for k, v in found.items() if k[0] != ""), key=lambda v: (web_size(v[0])[::-1], -len(v)))
    groups = [BeamGroup(name, members) for name, members in typed]
    return groups + [BeamGroup(f"Similar {i}", members) for i, members in enumerate(others, start=1)]


def type_of(beam: BeamModel, name: str = "") -> BeamType:
    """The bars of a beam as one row of the table, for beams that follow no type.

    A row has extra bottom bars only in the middle, extra top bars only at the supports and the same stirrups at both
    ends. Where the beam needs more than that, the row gives the larger amount over the whole length.
    """
    layouts, ends = [z.reinforcement for z in beam.zones], beam.continuous_ends
    width, depth = web_size(beam)
    found: dict[str, tuple[int, int]] = {}
    for face in ("top", "bot"):
        found[face] = through_bars(beam, face)
    extra_top, extra_bot = extra_bars(beam, "top"), extra_bars(beam, "bot")

    def most(zones: list[list[tuple[int, int]]], dia: int) -> tuple[int, int]:
        """The largest group of extra bars; one diameter is all a row can show."""
        groups = [(sum(n for n, _ in z), max(d for _, d in z)) for z in zones if z]
        return max(groups, key=lambda g: g[0] * g[1] ** 2, default=(0, dia))

    top_dia, bot_dia = found["top"][1], found["bot"][1]
    interior = most([extra_top[i] for i, on in zip((0, 2), ends) if on], top_dia)
    edge = most([extra_top[i] for i, on in zip((0, 2), ends) if not on], top_dia)
    bottom = most(extra_bot, bot_dia)
    cantilever = beam.support == CANTILEVER
    for face, zones, where in (("top", extra_top, (1,)), ("bot", extra_bot, (0, 2))):
        if cantilever or not any(zones[i] for i in where):
            continue
        # The largest zone runs the whole length, in bars of its largest diameter.
        groups = max((r.bars(face) for r in layouts), key=group_area_mm2)
        dia = max(d for _, d in groups)
        found[face] = math.ceil(group_area_mm2(groups) / bar_area_mm2(dia) - 1e-6), dia
        if face == "top":
            interior = edge = (0, dia)
        else:
            bottom = (0, dia)
    top_dia, bot_dia = found["top"][1], found["bot"][1]
    end = max((layouts[0], layouts[2]), key=lambda r: bar_area_mm2(r.stirrup_dia_mm) / r.stirrup_spacing_mm)
    side = max(layouts, key=lambda r: r.side_bar_count)
    return BeamType(
        name=name, b_mm=width, h_mm=depth, top_count=found["top"][0], top_dia=top_dia, top_extra=interior[0],
        bot_count=found["bot"][0], bot_dia=bot_dia, bot_extra=bottom[0], side_count=side.side_bar_count,
        side_dia=side.side_bar_dia_mm, stirrup_dia=end.stirrup_dia_mm,
        legs=max(r.stirrup_legs for r in layouts),
        spacing_end=round(end.stirrup_spacing_mm), spacing_mid=round(layouts[1].stirrup_spacing_mm),
        bars_per_layer=end.bars_per_layer, top_extra_dia=interior[1], top_edge=edge[0], top_edge_dia=edge[1],
        bot_extra_dia=bottom[1], stirrup_dia_mid=layouts[1].stirrup_dia_mm, cantilever=int(cantilever),
    )


def schedule(beams: list[BeamModel], types: list[BeamType]) -> tuple[list[BeamType], dict[str, str]]:
    """Rows of the beam schedule that the beams use, and the CAD mark of each beam.

    The marks count 1, 2, 3 ... for dropped, hidden and cantilever beams, by size and then in the order of the
    table, whatever the names in the table are. Beams that follow no type come last in their size.
    """
    place = {t.name: i for i, t in enumerate(types)}
    order = {"B": 0, "HB": 1, "CB": 2}
    found = []
    for i, group in enumerate(group_beams(beams)):
        first = group.beams[0]
        known = place.get(first.beam_type)
        row = replace(types[known]) if known is not None else type_of(first)
        letters = mark_letters(row)
        found.append(((order[letters], row.h_mm, row.b_mm, known is None, i if known is None else known), letters, row, group))
    found.sort(key=lambda x: x[0])
    counts: dict[str, int] = {}
    marks: dict[str, str] = {}
    for _, letters, row, group in found:
        counts[letters] = counts.get(letters, 0) + 1
        row.name = f"{letters}{counts[letters]}"
        marks.update({b.id: row.name for b in group.beams})
    return [row for _, _, row, _ in found], marks
