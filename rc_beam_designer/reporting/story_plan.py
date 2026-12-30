"""A plan of one story with the drawing mark of each beam, coloured by its demand / capacity ratio."""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

from rc_beam_designer.models.beam import BeamModel, BeamResult

RED = "#C62828"
BANDS = [(0.80, "#2E9E5B", "up to 0.80"), (0.95, "#E0B400", "0.80 to 0.95"), (1.00, "#EF7D00", "0.95 to 1.00")]


def band_color(result: BeamResult) -> str:
    if result.status == "FAIL":
        return RED
    return next((color for limit, color, _ in BANDS if result.max_utilization <= limit), RED)


def story_plan(
    beams: list[BeamModel], others: list[BeamModel], results: dict[str, BeamResult], marks: dict[str, str], out_path: Path
) -> Path:
    """others: beams of the story that are not in this note, drawn in grey."""
    fig, ax = plt.subplots(figsize=(10.2, 6.1))
    everything = beams + others
    xs = [p[0] for b in everything for p in (b.start_m, b.end_m)]
    ys = [p[1] for b in everything for p in (b.start_m, b.end_m)]
    # Points of paper for one metre, to fit the text to the beams.
    scale = min(9.6 * 72 / max(max(xs) - min(xs), 1.0), 5.4 * 72 / max(max(ys) - min(ys), 1.0))
    for beam in others:
        ax.plot(*zip(beam.start_m[:2], beam.end_m[:2]), color="#C8CCD2", linewidth=1.5, solid_capstyle="butt")
    for beam in beams:
        (x1, y1), (x2, y2) = beam.start_m[:2], beam.end_m[:2]
        color, length = band_color(results[beam.id]), math.dist((x1, y1), (x2, y2))
        ax.plot([x1, x2], [y1, y2], color=color, linewidth=3.2, solid_capstyle="butt")
        ax.plot([x1, x2], [y1, y2], linestyle="none", marker="o", markersize=2.4, color="#333333")
        if length < 1e-6:
            continue
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
        angle = angle - 180 if angle > 90.01 else angle + 180 if angle <= -89.99 else angle
        text = f"{marks.get(beam.id, '-')}  {results[beam.id].max_utilization:.2f}"
        size = min(7.5, max(4.0, length * scale / (0.62 * len(text))))
        up = math.radians(angle + 90)
        ax.annotate(
            text, ((x1 + x2) / 2, (y1 + y2) / 2), xytext=((size * 0.5 + 3) * math.cos(up), (size * 0.5 + 3) * math.sin(up)),
            textcoords="offset points", ha="center", va="center", rotation=angle, fontsize=size, color="#1F2933",
        )
    ax.set_aspect("equal")
    ax.margins(0.03)
    ax.axis("off")
    keys = [Line2D([], [], color=color, linewidth=3.2, label=name) for _, color, name in BANDS]
    keys.append(Line2D([], [], color=RED, linewidth=3.2, label="over 1.00, or FAIL"))
    if others:
        keys.append(Line2D([], [], color="#C8CCD2", linewidth=1.5, label="not in this note"))
    fig.legend(handles=keys, loc="lower center", ncol=len(keys), fontsize=8, frameon=False)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    return out_path
