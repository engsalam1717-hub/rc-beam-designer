from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # files only, no window
import matplotlib.pyplot as plt  # noqa: E402

from rc_beam_designer.design.bar_library import LAYER_GAP_MM, bars_per_layer, layered, spread_bars  # noqa: E402
from rc_beam_designer.models.beam import BeamModel, BeamResult, BeamZone, zone_bars_text  # noqa: E402

CONCRETE, STEEL = "#444444", "#B5441B"


def _spread(count: int, left: float, right: float) -> list[float]:
    if count == 1:
        return [left]
    return [left + (right - left) * i / (count - 1) for i in range(count)]


def _draw_section(ax, beam: BeamModel, zone: BeamZone, aggregate_mm: float) -> None:
    g, r = beam.geometry, zone.reinforcement
    bw = g.bw_mm if g.bw_mm > 0 else g.b_mm
    x0 = (g.b_mm - bw) / 2  # left face of the web
    x1 = x0 + bw
    if g.shape in ("T", "INV_T") and g.b_mm > bw and g.hf_mm > 0:
        y = [0, g.h_mm - g.hf_mm, g.h_mm] if g.shape == "T" else [g.h_mm, g.hf_mm, 0]
        pts = [(x0, y[0]), (x1, y[0]), (x1, y[1]), (g.b_mm, y[1]), (g.b_mm, y[2]), (0, y[2]), (0, y[1]), (x0, y[1])]
        ax.add_patch(plt.Polygon(pts, closed=True, fill=False, linewidth=1.8, edgecolor=CONCRETE))
    else:
        ax.add_patch(plt.Rectangle((x0, 0), bw, g.h_mm, fill=False, linewidth=1.8, edgecolor=CONCRETE))
    half = r.stirrup_dia_mm / 2
    left, right = x0 + r.cover_side_mm + half, x1 - r.cover_side_mm - half
    bottom, top = r.cover_bot_mm + half, g.h_mm - r.cover_top_mm - half
    ax.add_patch(plt.Rectangle((left, bottom), right - left, top - bottom, fill=False, edgecolor=STEEL, linewidth=1.2))

    inner = bw - 2 * (r.cover_side_mm + r.stirrup_dia_mm)
    for name, face, inward in (("bot", bottom + half, 1), ("top", top - half, -1)):
        groups = r.bars(name)
        fit = r.bars_per_layer or bars_per_layer(inner, max(d for _, d in groups), aggregate_mm)
        first, second = layered(groups, fit)
        for bars, base in ((first, 0.0), (second, max(first) + LAYER_GAP_MM)):
            for x, dia in spread_bars(bars, left + half, right - half):
                ax.add_patch(plt.Circle((x, face + inward * (base + dia / 2)), dia / 2, color=STEEL))
    per_face = r.side_bar_count // 2
    for i in range(per_face):
        y = bottom + (top - bottom) * (i + 1) / (per_face + 1)
        for x in (left + half + r.side_bar_dia_mm / 2, right - half - r.side_bar_dia_mm / 2):
            ax.add_patch(plt.Circle((x, y), r.side_bar_dia_mm / 2, color=STEEL))
    ax.set_xlim(-20, g.b_mm + 20)
    ax.set_ylim(-20, g.h_mm + 20)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(
        f"{zone.name}\nTop {zone_bars_text(beam, zone, 'top')}\nBottom {zone_bars_text(beam, zone, 'bot')}\n"
        + (f"Side {r.side_bar_count}Ø{r.side_bar_dia_mm}\n" if r.side_bar_count else "")
        + f"{r.stirrup_legs}L Ø{r.stirrup_dia_mm}@{r.stirrup_spacing_mm:.0f}",
        fontsize=9,
    )


def section_sketch(beam: BeamModel, aggregate_mm: float, out_path: Path) -> Path:
    fig, axes = plt.subplots(1, len(beam.zones), figsize=(7, 3.6))
    for ax, zone in zip(axes, beam.zones):
        _draw_section(ax, beam, zone, aggregate_mm)
    fig.tight_layout()
    fig.savefig(out_path, dpi=170)
    plt.close(fig)
    return out_path


def demand_diagram(
    beam: BeamModel, result: BeamResult, limits: dict[str, list[tuple[float, float]]], out_path: Path
) -> Path | None:
    """Moment and shear envelopes with the capacity of each zone."""
    if not beam.stations:
        return None
    by_x: dict[float, list] = {}
    for s in beam.stations:
        by_x.setdefault(s.station_m, []).append(s)
    xs = sorted(by_x)
    fig, axes = plt.subplots(2, 1, figsize=(7, 3.8), sharex=True)
    for ax, name, label, color in (
        (axes[0], "m3_kN_m", "M3 (kN.m)", "#1F4E9E"),
        (axes[1], "v2_kN", "V2 (kN)", "#1B8A4B"),
    ):
        high = [max(getattr(s, name) for s in by_x[x]) for x in xs]
        low = [min(getattr(s, name) for s in by_x[x]) for x in xs]
        ax.fill_between(xs, low, high, color=color, alpha=0.15)
        ax.plot(xs, high, color=color, linewidth=1.4)
        ax.plot(xs, low, color=color, linewidth=1.4)
        ax.axhline(0, color="black", linewidth=0.8)
        for i, zone in enumerate(result.zones.values()):
            if name == "m3_kN_m":
                steps = (
                    ("bot", zone.phi_mn_pos_kN_m, zone.utilization_flex_pos),
                    ("top", -zone.phi_mn_neg_kN_m, zone.utilization_flex_neg),
                )
            else:
                steps = tuple(("ties", sign * zone.phi_vn_kN, zone.utilization_shear) for sign in (1, -1))
            for bars, value, ratio in steps:
                a, b = limits[bars][i]
                ax.plot([a, b], [value, value], color="#C62828" if ratio > 1 else "#333333", linewidth=2)
                if i < 2:
                    ax.plot([b, b], [0, value], color="#888888", linewidth=0.8, linestyle="--")
        ax.set_ylabel(label, fontsize=9)
        ax.tick_params(labelsize=8)
    axes[0].invert_yaxis()  # sagging moment drawn below, on the tension side
    axes[1].set_xlabel("Station from I-end (m); filled = needed, thick lines = capacity", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_path, dpi=170)
    plt.close(fig)
    return out_path
