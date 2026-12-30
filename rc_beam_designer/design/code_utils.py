"""ACI 318-19 (SI) code constants and factors."""

from __future__ import annotations

import math

ES_MPA = 200_000.0
EPS_CU = 0.003  # 22.2.2.1
PHI_SHEAR = 0.75  # Table 21.2.1(b)
PHI_TORSION = 0.75  # Table 21.2.1(c)
FYT_MAX_MPA = 420.0  # Table 20.2.2.4(a): shear and torsion reinforcement
SQRT_FC_MAX = 8.3  # 22.5.3.1 and 22.7.2.1


def beta1(fc_mpa: float) -> float:
    """Table 22.2.2.4.3."""
    if fc_mpa <= 28:
        return 0.85
    if fc_mpa >= 55:
        return 0.65
    return 0.85 - 0.05 * (fc_mpa - 28) / 7


def eps_ty(fy_mpa: float) -> float:
    """21.2.2.1."""
    return fy_mpa / ES_MPA


def phi_flexure(eps_t: float, fy_mpa: float) -> float:
    """Table 21.2.2, tied members."""
    ratio = (eps_t - eps_ty(fy_mpa)) / 0.003
    return 0.65 + 0.25 * min(max(ratio, 0.0), 1.0)


def sqrt_fc_shear(fc_mpa: float) -> float:
    """sqrt(f'c) limited to 8.3 MPa for shear and torsion."""
    return min(math.sqrt(fc_mpa), SQRT_FC_MAX)
