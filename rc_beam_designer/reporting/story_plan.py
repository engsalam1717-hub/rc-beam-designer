"""A plan of one story with the drawing mark of each beam, coloured by its demand / capacity ratio."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.textpath import TextPath

from rc_beam_designer.models.beam import BeamModel, BeamResult

RED = "#C62828"
BANDS = [(0.80, "#2E9E5B", "up to 0.80"), (0.95, "#E0B400", "0.80 to 0.95"), (1.00, "#EF7D00", "0.95 to 1.00")]


def band_color(result: BeamResult) -> str:
    if result.status == "FAIL":
        return RED
    return next((color for limit, color, _ in BANDS if result.max_utilization <= limit), RED)


# Drawing size on the page, in inches, and the strip under the plan for the colour key.
UPRIGHT, WIDE = (6.8, 9.3), (10.0, 5.8)
MARGIN, KEY = 30.0, 34.0  # points


@dataclass(slots=True)
class Label:
    """Text beside a beam, in points on the drawing."""

    text: str
    x: float
    y: float
    angle: float  # degrees
    size: float
    leader: tuple[tuple[float, float], tuple[float, float]] | None = None

    @property
    def half(self) -> tuple[float, float]:
        return _unit_width(self.text) * self.size / 2 + 1, self.size * 0.5 + 0.6

    @property
    def axes(self) -> tuple[tuple[float, float], tuple[float, float]]:
        a = math.radians(self.angle)
        return (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))


@lru_cache(maxsize=4096)
def _unit_width(text: str) -> float:
    return TextPath((0, 0), text, size=100).get_extents().width / 100


def labels_touch(a: Label, b: Label) -> bool:
    dx, dy = b.x - a.x, b.y - a.y
    if math.hypot(dx, dy) > math.hypot(*a.half) + math.hypot(*b.half):
        return False
    for ux, uy in (*a.axes, *b.axes):
        reach = sum(h * abs(ux * vx + uy * vy) for q in (a, b) for h, (vx, vy) in zip(q.half, q.axes))
        if abs(dx * ux + dy * uy) >= reach:
            return False
    return True


def line_crosses(line, label: Label, pad: float = 0.0) -> bool:
    """True if the line passes through the box of the label."""
    start, end = 0.0, 1.0
    for (ux, uy), half in zip(label.axes, label.half):
        p, q = ((x - label.x) * ux + (y - label.y) * uy for x, y in line)
        half += pad
        if abs(q - p) < 1e-9:
            if abs(p) >= half:
                return False
            continue
        t1, t2 = sorted(((-half - p) / (q - p), (half - p) / (q - p)))
        start, end = max(start, t1), min(end, t2)
        if start >= end:
            return False
    return True


def _choices(line, text: str) -> list[tuple[float, Label]]:
    """Places for the text of one beam, each with its cost: beside the middle is best, away with a thin line is last."""
    (x1, y1), (x2, y2) = line
    length = math.dist(*line)
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    angle = angle - 180 if angle > 90.01 else angle + 180 if angle <= -89.99 else angle
    nx, ny = math.cos(math.radians(angle + 90)), math.sin(math.radians(angle + 90))
    found = []
    for step, size in enumerate((7.5, 6.5, 5.8)):
        fits = _unit_width(text) * size <= length
        for t in (0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8):
            x, y = x1 + t * (x2 - x1), y1 + t * (y2 - y1)
            for side in (1, -1):
                cost = step * 0.4 + abs(t - 0.5) + (0.15 if side < 0 else 0)
                near = side * (size * 0.5 + 3.4)
                found.append((cost + (0 if fits else 2.5), Label(text, x + near * nx, y + near * ny, angle, size)))
                for away in (16, 24, 34, 46):
                    for turn in {angle, 0.0, 90.0}:
                        for along in (0, 14, -14, 28, -28):
                            d = side * away
                            label = Label(text, x + d * nx + along * ny, y + d * ny - along * nx, turn, size, None)
                            label.leader = ((x, y), (label.x, label.y))
                            found.append((cost + 1.6 + away / 20 + abs(along) / 40 + (0 if turn == angle else 0.2), label))
    found.sort(key=lambda f: f[0])
    return found


def place_labels(lines, texts: list[str], obstacles, width: float, height: float) -> list[Label | None]:
    """A place for the text of each line where it lies on no other text and no beam, as far as there is room."""
    walls = [*lines, *obstacles]
    placed: list[Label | None] = [None] * len(lines)

    def clashes(i: int, label: Label, enough: float) -> float:
        hx = sum(h * abs(v[0]) for h, v in zip(label.half, label.axes))
        hy = sum(h * abs(v[1]) for h, v in zip(label.half, label.axes))
        cost = 0.0 if hx < label.x < width - hx and hy < label.y < height - hy else 50.0
        for wall in walls:
            if cost >= enough:
                return cost
            cost += 6.0 * line_crosses(wall, label, 1.7)
        for j, other in enumerate(placed):
            if cost >= enough:
                return cost
            if other is None or j == i:
                continue
            cost += 12.0 * labels_touch(label, other)
            if other.leader:
                cost += 6.0 * line_crosses(other.leader, label)
            if label.leader:
                cost += 6.0 * line_crosses(label.leader, other)
        return cost

    order = sorted((i for i in range(len(lines)) if math.dist(*lines[i]) > 1e-6), key=lambda i: math.dist(*lines[i]))
    choices = {i: _choices(lines[i], texts[i]) for i in order}
    for _ in range(3):  # later rounds use the room that the first one left
        before = list(placed)
        for i in order:
            best, lowest = None, math.inf
            for cost, label in choices[i]:
                if cost >= lowest:
                    break
                cost += clashes(i, label, lowest - cost)
                if cost < lowest:
                    best, lowest = label, cost
            placed[i] = best
        if placed == before:
            break
    return placed


def _extent(beams: list[BeamModel]) -> tuple[float, float, float, float]:
    xs, ys = ([p[k] for b in beams for p in (b.start_m, b.end_m)] for k in (0, 1))
    return min(xs), max(xs), min(ys), max(ys)


def _scale(extent, size) -> float:
    """Points of paper for one metre."""
    left, right, low, high = extent
    return min((size[0] * 72 - 2 * MARGIN) / max(right - left, 1.0), (size[1] * 72 - KEY - 2 * MARGIN) / max(high - low, 1.0))


def is_upright(beams: list[BeamModel]) -> bool:
    """True if the plan comes out larger on an upright page than on a landscape one."""
    extent = _extent(beams)
    return _scale(extent, UPRIGHT) > _scale(extent, WIDE)


def story_plan(
    beams: list[BeamModel], others: list[BeamModel], results: dict[str, BeamResult], marks: dict[str, str], out_path: Path,
    upright: bool = False,
) -> Path:
    """others: beams of the story that are not in this note, drawn in grey."""
    size = UPRIGHT if upright else WIDE
    width, height = size[0] * 72, size[1] * 72
    extent = left, right, low, high = _extent(beams + others)
    scale = _scale(extent, size)

    def place(p) -> tuple[float, float]:
        return width / 2 + (p[0] - (left + right) / 2) * scale, (height + KEY) / 2 + (p[1] - (low + high) / 2) * scale

    # One point of the axes is one point of paper.
    fig = plt.figure(figsize=size)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, width)
    ax.set_ylim(0, height)
    ax.axis("off")
    grey = [(place(b.start_m), place(b.end_m)) for b in others]
    lines = [(place(b.start_m), place(b.end_m)) for b in beams]
    for line in grey:
        ax.plot(*zip(*line), color="#C8CCD2", linewidth=1.5, solid_capstyle="butt")
    for beam, line in zip(beams, lines):
        ax.plot(*zip(*line), color=band_color(results[beam.id]), linewidth=3.2, solid_capstyle="butt")
        ax.plot(*zip(*line), linestyle="none", marker="o", markersize=2.4, color="#333333")
    texts = [f"{marks.get(b.id, '-')}  {results[b.id].max_utilization:.2f}" for b in beams]
    white = {"facecolor": "white", "edgecolor": "none", "pad": 0.4, "alpha": 0.85}
    for label in place_labels(lines, texts, grey, width, height):
        if label is None:
            continue
        if label.leader:
            ax.plot(*zip(*label.leader), color="#7A828C", linewidth=0.6, zorder=3)
        ax.text(
            label.x, label.y, label.text, ha="center", va="center_baseline", rotation=label.angle, rotation_mode="anchor",
            fontsize=label.size, color="#1F2933", zorder=5,
            bbox=white if label.leader or any(line_crosses(line, label) for line in lines + grey) else None,
        )
    keys = [Line2D([], [], color=color, linewidth=3.2, label=name) for _, color, name in BANDS]
    keys.append(Line2D([], [], color=RED, linewidth=3.2, label="over 1.00, or FAIL"))
    if others:
        keys.append(Line2D([], [], color="#C8CCD2", linewidth=1.5, label="not in this note"))
    fig.legend(handles=keys, loc="lower center", ncol=len(keys), fontsize=8, frameon=False)
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    return out_path
