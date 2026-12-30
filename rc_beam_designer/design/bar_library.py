from __future__ import annotations

import math

BAR_DIAMETERS_MM = [8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32]
LAYER_GAP_MM = 25.0  # clear distance between layers, 25.2.2
AGGREGATE_SIZE_MM = 19.0  # default nominal maximum size (3/4 in), for 25.2.1


def bar_area_mm2(dia_mm: int) -> float:
    return math.pi * (dia_mm**2) / 4.0


def min_clear_spacing(dia_mm: int, aggregate_mm: float = AGGREGATE_SIZE_MM) -> float:
    """25.2.1."""
    return max(25.0, dia_mm, 4 / 3 * aggregate_mm)


def bars_per_layer(inner_width_mm: float, dia_mm: int, aggregate_mm: float = AGGREGATE_SIZE_MM) -> int:
    """Bars that fit between the stirrup legs in one layer."""
    gap = min_clear_spacing(dia_mm, aggregate_mm)
    return max(int((inner_width_mm + gap) / (dia_mm + gap) + 1e-9), 1)


def split_layers(count: int, per_layer: int) -> tuple[int, int]:
    first = min(count, per_layer)
    return first, count - first


def layered(groups: list[tuple[int, int]], per_layer: int) -> tuple[list[int], list[int]]:
    """Diameters in the outer and the inner layer. Main bars come first."""
    dias = [d for n, d in groups for _ in range(n)]
    return dias[:per_layer], dias[per_layer:]


def spread_bars(dias: list[int], start: float, end: float) -> list[tuple[float, int]]:
    """(centre, diameter) of the bars of one layer between two stirrup legs. The main bars stay in the corners."""
    main = [d for d in dias if d == dias[0]]
    order = list(main)
    others = [d for d in dias if d != dias[0]]
    for i, d in enumerate(others):
        order.insert(round((i + 1) * len(main) / (len(others) + 1)) + i, d)
    shares = [i / (len(order) - 1) if len(order) > 1 else 0.5 for i in range(len(order))]
    return [(start + d / 2 + share * (end - start - d), d) for share, d in zip(shares, order)]


def group_area_mm2(groups: list[tuple[int, int]]) -> float:
    return sum(n * bar_area_mm2(d) for n, d in groups)


def steel_area_per_length(geometry, layouts, ratios) -> float:
    """Average steel volume per unit length of beam (mm2): bars and stirrups, no laps or hooks."""
    web = geometry.bw_mm if geometry.bw_mm > 0 else geometry.b_mm

    def average(end_ratio: float, areas: list[float]) -> float:
        return end_ratio * (areas[0] + areas[2]) + (1 - 2 * end_ratio) * areas[1]

    total = average(ratios.top, [group_area_mm2(r.bars("top")) for r in layouts])
    total += average(ratios.bottom, [group_area_mm2(r.bars("bot")) for r in layouts])
    total += max(r.side_bar_count * bar_area_mm2(r.side_bar_dia_mm) for r in layouts)
    ties = []
    for r in layouts:
        width = web - 2 * r.cover_side_mm
        height = geometry.h_mm - r.cover_top_mm - r.cover_bot_mm
        ties.append(bar_area_mm2(r.stirrup_dia_mm) * (2 * width + r.stirrup_legs * height) / r.stirrup_spacing_mm)
    return total + average(ratios.stirrups, ties)
