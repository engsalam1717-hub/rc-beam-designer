"""Continuous beams: beams that meet end to end in a straight line."""

from __future__ import annotations

import math

from rc_beam_designer.models.beam import BeamModel

SAME_LINE_COS = math.cos(math.radians(5))


def _node(point: tuple[float, float, float]) -> tuple[int, int, int]:
    return tuple(round(v * 100) for v in point)  # 10 mm


def direction_from(beam: BeamModel, node: tuple[int, int, int]) -> tuple[float, float, float]:
    """Unit vector along the beam, leaving the node."""
    a, b = (beam.start_m, beam.end_m) if _node(beam.start_m) == node else (beam.end_m, beam.start_m)
    length = math.dist(a, b) or 1.0
    return tuple((q - p) / length for p, q in zip(a, b))


def joints(beams: list[BeamModel]) -> list[tuple[BeamModel, int, BeamModel, int]]:
    """Pairs that continue each other: (beam, zone at the joint, beam, zone at the joint)."""
    at: dict[tuple[int, int, int], list[BeamModel]] = {}
    for beam in beams:
        if beam.start_m != beam.end_m:
            at.setdefault(_node(beam.start_m), []).append(beam)
            at.setdefault(_node(beam.end_m), []).append(beam)
    pairs = []
    for node, group in at.items():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                cos = sum(p * q for p, q in zip(direction_from(a, node), direction_from(b, node)))
                if cos < -SAME_LINE_COS:
                    pairs.append((a, 0 if _node(a.start_m) == node else 2, b, 0 if _node(b.start_m) == node else 2))
    return pairs


def continuous_lines(beams: list[BeamModel]) -> list[list[BeamModel]]:
    """Beams grouped into lines. A beam that continues nothing is a line of one."""
    parent = {b.id: b.id for b in beams}

    def root(x: str) -> str:
        while parent[x] != x:
            x = parent[x]
        return x

    for a, _, b, _ in joints(beams):
        parent[root(a.id)] = root(b.id)
    groups: dict[str, list[BeamModel]] = {}
    for beam in beams:
        groups.setdefault(root(beam.id), []).append(beam)
    return list(groups.values())
