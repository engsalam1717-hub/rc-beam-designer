from __future__ import annotations

from rc_beam_designer.design.zones import envelope
from rc_beam_designer.models.beam import ONE_END, SIMPLE, BeamModel, MaterialProps, SectionGeometry, StationResult

STATIONS = 13


def _stations(length: float, load: float, torsion: float) -> list[StationResult]:
    """Continuous beam under uniform load: wL2/11 at the supports."""
    rows = []
    for combo, w in (("1.2D+1.6L", load), ("1.4D", 0.7 * load)):
        for i in range(STATIONS):
            x = length * i / (STATIONS - 1)
            rows.append(
                StationResult(
                    station_m=x,
                    combo=combo,
                    v2_kN=w * (x - length / 2),  # ETABS sign: negative at the I-end
                    m3_kN_m=w * x * (length - x) / 2 - w * length**2 / 11,
                    t_kN_m=torsion * (1 - 2 * x / length),
                )
            )
    return envelope(rows)


def _service(length: float, load: float) -> list[list[float]]:
    """Unfactored moments that go with the factored load: 1.2 D + 1.6 L, with L = D / 3."""
    dead = load / (1.2 + 1.6 / 3)
    rows = []
    for i in range(STATIONS):
        x = length * i / (STATIONS - 1)
        unit = x * (length - x) / 2 - length**2 / 11
        rows.append([x, dead * unit, dead / 3 * unit])
    return rows


def sample_beams() -> list[BeamModel]:
    """A 2 x 2 bay floor repeated on two stories. One beam is too small on purpose."""
    beams: list[BeamModel] = []
    lines = [((x, y), (x + 6, y)) for y in (0, 7) for x in (0, 6)] + [((x, 0), (x, 7)) for x in (0, 6, 12)]
    for level, (story, z) in enumerate((("Story1", 4.0), ("Story2", 7.5))):
        for i, ((xa, ya), (xb, yb)) in enumerate(lines, start=1):
            length = abs(xb - xa) + abs(yb - ya)
            tee = i == 6
            small = level == 1 and i == 7
            geometry = SectionGeometry("RECT", b_mm=300, h_mm=600, bw_mm=300)
            name = "B300x600"
            if tee:
                geometry, name = SectionGeometry("T", 1200, 600, 1200, 150, 300), "T1200x600"
            if small:
                geometry, name = SectionGeometry("RECT", b_mm=200, h_mm=350, bw_mm=200), "B200x350"
            beams.append(
                BeamModel(
                    id=str(level * 100 + i),
                    label=f"B{i}",
                    story=story,
                    section_name=name,
                    material_name="C35",
                    length_m=float(length),
                    geometry=geometry,
                    materials=MaterialProps(fc_mpa=35, concrete_name="C35"),
                    stations=_stations(length, 35 + 6 * i, 14 if i == 5 else 2),
                    service=_service(length, 35 + 6 * i),
                    source="OFFLINE",
                    support=ONE_END if i <= 4 else SIMPLE,
                    start_m=(float(xa), float(ya), z),
                    end_m=(float(xb), float(yb), z),
                )
            )
    return beams
