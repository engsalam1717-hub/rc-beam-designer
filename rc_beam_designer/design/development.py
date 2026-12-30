"""Development and lap lengths of straight bars in tension (ACI 318-19, 25.4.2.3 and 25.5.2.1).

Valid where the clear spacing and the cover are at least one bar diameter and
the stirrups are not less than the minimum, as in the beams checked here.
"""

from __future__ import annotations

import math

from rc_beam_designer.models.beam import MaterialProps

OFFICE_LAP = 60  # bar diameters, from the office reinforcement diagram


def development_length(dia: int, m: MaterialProps, top: bool) -> float:
    """ld in mm. top: more than 300 mm of fresh concrete below the bar."""
    psi_t = 1.3 if top else 1.0
    psi_g = 1.0 if m.fy_mpa <= 420 else 1.15 if m.fy_mpa <= 550 else 1.3  # Table 25.4.2.5
    root = min(math.sqrt(m.fc_mpa), 8.3)  # 25.4.1.4
    factor = 2.1 if dia <= 20 else 1.7
    return max(m.fy_mpa * psi_t * psi_g / (factor * m.lambda_c * root) * dia, 300.0)


def lap_rows(dias: list[int], m: MaterialProps) -> list[list[str]]:
    """Table of lengths in mm, rounded up to 10 mm. Laps are class B, 1.3 ld."""
    def up(x: float) -> str:
        return str(math.ceil(x / 10 - 1e-9) * 10)

    rows = [["Bar", "ld bottom", "ld top", "Lap bottom", "Lap top", f"{OFFICE_LAP}db", "Is it enough?"]]
    for dia in dias:
        bottom, top = (development_length(dia, m, t) for t in (False, True))
        enough = OFFICE_LAP * dia >= 1.3 * top - 0.5
        rows.append([
            f"Ø{dia}", up(bottom), up(top), up(1.3 * bottom), up(1.3 * top), str(OFFICE_LAP * dia),
            "Yes" if enough else "Bottom bars only" if OFFICE_LAP * dia >= 1.3 * bottom - 0.5 else "No",
        ])
    return rows
