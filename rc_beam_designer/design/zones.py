"""Force envelopes and the split of a beam into left, middle and right zones."""

from __future__ import annotations

from rc_beam_designer.models.beam import BeamDemands, BeamModel, StationResult, ZoneRatios, as_ratios

LARGEST_BAR_MM = 32


def envelope(stations: list[StationResult]) -> list[StationResult]:
    """Keep only the results that govern at each station."""
    by_x: dict[float, list[StationResult]] = {}
    for s in stations:
        by_x.setdefault(round(s.station_m, 4), []).append(s)
    kept: list[StationResult] = []
    for x in sorted(by_x):
        rows = by_x[x]
        picks = []
        for value in ("m3_kN_m", "v2_kN", "t_kN_m", "p_kN"):
            picks.append(max(rows, key=lambda s: getattr(s, value)))
            picks.append(min(rows, key=lambda s: getattr(s, value)))
        kept.extend({id(s): s for s in picks}.values())
    return kept


def derive_demands(stations: list[StationResult]) -> BeamDemands:
    if not stations:
        return BeamDemands()
    gov = max(stations, key=lambda s: abs(s.m3_kN_m) + abs(s.v2_kN) + abs(s.t_kN_m))
    return BeamDemands(
        mu_pos_kN_m=max(0.0, max(s.m3_kN_m for s in stations)),
        mu_neg_kN_m=min(0.0, min(s.m3_kN_m for s in stations)),
        vu_kN=max(abs(s.v2_kN) for s in stations),
        tu_kN_m=max(abs(s.t_kN_m) for s in stations),
        pu_kN=max(abs(s.p_kN) for s in stations),
        pu_tension_kN=max(0.0, max(s.p_kN for s in stations)),  # ETABS: tension is positive
        governing_combo=gov.combo,
        governing_station_m=gov.station_m,
    )


def zone_limits(beam: BeamModel, ratio: float) -> list[tuple[float, float]]:
    """Start and end of each zone in m, along the ETABS stations."""
    xs = [s.station_m for s in beam.stations]
    x0, x1 = (min(xs), max(xs)) if xs else (0.0, beam.length_m)
    end = ratio * (x1 - x0)
    return [(x0, x0 + end), (x0 + end, x1 - end), (x1 - end, x1)]


def bar_limits(beam: BeamModel, ratios: ZoneRatios) -> dict[str, list[tuple[float, float]]]:
    """Zone limits for the top bars, the bottom bars and the stirrups."""
    return {"top": zone_limits(beam, ratios.top), "bot": zone_limits(beam, ratios.bottom),
            "ties": zone_limits(beam, ratios.stirrups)}


def _between(stations: list[StationResult], a: float, b: float) -> list[StationResult]:
    """Results in [a, b] and at the nearest station outside each end, to be safe."""
    xs = sorted({round(s.station_m, 4) for s in stations})
    lo = max((x for x in xs if x <= a + 1e-6), default=xs[0])
    hi = min((x for x in xs if x >= b - 1e-6), default=xs[-1])
    return [s for s in stations if lo <= round(s.station_m, 4) <= hi]


def governing_combos(beam: BeamModel, ratios: ZoneRatios | float) -> dict[str, dict[str, str]]:
    """The combination behind each design force of each zone, over the same lengths as in update_zones."""
    found: dict[str, dict[str, str]] = {zone.name: {} for zone in beam.zones}
    if not beam.stations:
        return found
    k = as_ratios(ratios)
    extension = max(beam.geometry.h_mm, 12 * LARGEST_BAR_MM) / 1000
    for zone, top, bottom, stirrups in zip(beam.zones, *(zone_limits(beam, x) for x in (k.top, k.bottom, k.stirrups))):
        for name, (a, b), force in (
            ("Mu+", (bottom[0] - extension, bottom[1] + extension), lambda s: s.m3_kN_m),
            ("Mu-", (top[0] - extension, top[1] + extension), lambda s: -s.m3_kN_m),
            ("Vu", stirrups, lambda s: abs(s.v2_kN)),
            ("Tu", (min(top[0], stirrups[0]), max(top[1], stirrups[1])), lambda s: abs(s.t_kN_m)),
        ):
            worst = max(_between(beam.stations, a, b), key=force)
            if force(worst) > 0.05:  # less is shown as zero
                found[zone.name][name] = worst.combo
    return found


def update_zones(beam: BeamModel, ratios: ZoneRatios | float) -> None:
    """Set the beam and zone design forces. Reinforcement is kept.

    Extra top bars, extra bottom bars and closer stirrups end at different
    points, so each force is taken over the length of the bars that resist it.
    Bars must run past the point where they stop being needed by d or 12 db
    (9.7.3.3), so each zone also covers the moments within that distance.
    """
    if not beam.stations:
        for zone in beam.zones:
            zone.demands = beam.demands
        return
    k = as_ratios(ratios)
    beam.demands = derive_demands(beam.stations)
    extension = max(beam.geometry.h_mm, 12 * LARGEST_BAR_MM) / 1000
    rows = zip(beam.zones, *(zone_limits(beam, x) for x in (k.top, k.bottom, k.stirrups)))
    for zone, top, bottom, stirrups in rows:
        # Torsion needs stirrups and long bars, so it covers both lengths.
        whole = min(top[0], stirrups[0]), max(top[1], stirrups[1])
        zone.demands = derive_demands(_between(beam.stations, *whole))
        zone.demands.vu_kN = derive_demands(_between(beam.stations, *stirrups)).vu_kN
        for name, (a, b) in (("mu_pos_kN_m", bottom), ("mu_neg_kN_m", top)):
            moments = derive_demands(_between(beam.stations, a - extension, b + extension))
            setattr(zone.demands, name, getattr(moments, name))
