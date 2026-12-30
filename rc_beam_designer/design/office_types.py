"""The office beam table: starting point for a project that has no saved table.

Every size has a ladder of grades, for beams and for cantilevers. A beam takes
the first grade that passes. Beams longer than LONG_M start with 16 mm bottom
bars, so they skip grades 1 and 2, and shorter beams skip grade 3.
"""

from __future__ import annotations

from rc_beam_designer.models.beam import BeamType

LONG_M = 4
DROPPED = [(200, 550), (200, 600), (200, 700), (200, 800)]
# Width, legs, main bars, extra bars: usual, top of grade 4, grade 5
HIDDEN = [
    (400, 4, 4, 2, 3, 3), (500, 4, 5, 3, 4, 4), (600, 4, 6, 3, 5, 5),
    (800, 6, 8, 4, 7, 7), (900, 6, 9, 5, 8, 8), (1000, 6, 10, 5, 9, 9),
]
HIDDEN_DEPTH = 300
SHORT, LONG, ANY = {"up_to_m": LONG_M}, {"over_m": LONG_M}, {}


def _type(b, h, legs, bottom, top, spacing, bot_extra=(0, 0), top_extra=(0, 0), edge=(0, 0), **more) -> BeamType:
    """Bars as (count, diameter). spacing: at the ends and in the middle."""
    return BeamType(
        name="", b_mm=b, h_mm=h, top_count=top[0], top_dia=top[1], top_extra=top_extra[0], bot_count=bottom[0],
        bot_dia=bottom[1], bot_extra=bot_extra[0], side_count=0, side_dia=12, stirrup_dia=8, legs=legs,
        spacing_end=spacing[0], spacing_mid=spacing[1], top_extra_dia=top_extra[1], top_edge=edge[0],
        top_edge_dia=edge[1], bot_extra_dia=bot_extra[1], **more,
    )


def _beams(b, h, legs, n, extra, extra4, extra5, usual, close, **more) -> list[BeamType]:
    """Grades 1 to 5."""
    n14, n16, extra14 = (n, 14), (n, 16), (extra, 14)
    size, strong = (b, h, legs), (extra5, 16)
    return [
        _type(*size, n14, n14, usual, **SHORT, **more),
        _type(*size, n14, n14, usual, extra14, extra14, **SHORT, **more),
        _type(*size, n16, n14, usual, (0, 0), extra14, **LONG, **more),
        _type(*size, n16, n14, usual, extra14, (extra4, 14), **more),
        _type(*size, n16, n16, close, strong, strong, strong, **more),
    ]


def _cantilevers(b, h, legs, n, extra, extra4, **more) -> list[BeamType]:
    """Grades 1 to 4. All bars run the whole length."""
    return [
        _type(b, h, legs, (n, 14), (n, main), (100, 100), top_extra=more_top, cantilever=1, **more)
        for main, more_top in ((14, (extra, 14)), (16, (extra, 14)), (16, (extra, 16)), (16, (extra4, 16)))
    ]


def office_types() -> list[BeamType]:
    dropped, hidden, cantilevers = [], [], []
    for b, h in DROPPED:
        beams = _beams(b, h, 2, 3, 2, 3, 3, (150, 150), (100, 150), bars_per_layer=3)
        first = 0
        if h == 800:
            # 3 bars of 14 mm are below the minimum steel (9.6.1.2), so the through top bars are 16 mm
            # and the extra bottom bars of grade 2 are not cut.
            beams = beams[1:]
            beams[0].bot_count, beams[0].bot_extra = 5, 0
            for t in beams:
                t.top_dia = 16
            first = 2
        elif h == 700:
            first = 1
        dropped += beams
        ladder = _cantilevers(b, h, 2, 3, 2, 3, bars_per_layer=3)[first:]
        if h == 800:
            for t in ladder:
                t.bot_dia = 16
        cantilevers += ladder
    # Beams of 200 x 700 that need more top steel along the whole length than grade 5 has. Last, so no name changes.
    dropped.append(_type(200, 700, 2, (3, 16), (5, 14), (100, 150), bars_per_layer=3))
    for b, legs, n, extra, extra4, extra5 in HIDDEN:
        hidden += _beams(b, HIDDEN_DEPTH, legs, n, extra, extra4, extra5, (120, 120), (100, 100))
        cantilevers += _cantilevers(b, HIDDEN_DEPTH, legs, n, extra, extra5)
    for letters, types in (("B", dropped), ("HB", hidden), ("CB", cantilevers)):
        for number, t in enumerate(types, start=1):
            t.name = f"{letters}{number}"
    return dropped + hidden + cantilevers
