"""ACI 318-19 beam checks in SI units (N, mm, MPa internally).

Scope: solid, nonprestressed rectangular and T sections with bars in one or two
layers. Compression steel is counted only where the section needs it and the
stirrups hold the bars as 9.7.6.4 requires.
Each beam is checked at three zones: left, middle and right.
Not covered: seismic detailing (Chapter 18) and deep beams.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from rc_beam_designer.design.bar_library import AGGREGATE_SIZE_MM, LAYER_GAP_MM, bar_area_mm2, bars_per_layer, group_area_mm2, layered, min_clear_spacing
from rc_beam_designer.design.code_utils import (
    EPS_CU,
    ES_MPA,
    FYT_MAX_MPA,
    PHI_SHEAR,
    PHI_TORSION,
    beta1,
    eps_ty,
    phi_flexure,
    sqrt_fc_shear,
)
from rc_beam_designer.design.deflection import DeflectionRules, calculate_deflection
from rc_beam_designer.models.beam import (
    BOTH_ENDS,
    CANTILEVER,
    ONE_END,
    SIMPLE,
    BeamDemands,
    BeamModel,
    BeamResult,
    DesignSettings,
    MaterialProps,
    ReinforcementLayout,
    SectionGeometry,
    SectionResult,
)

NO_CAPACITY = 999.0
NOT_COVERED = "Not covered: seismic detailing (ACI Chapter 18) and deep beams (9.9), which are marked in their notes."


@dataclass(frozen=True)
class FlexureSection:
    """Section as seen by one bending direction."""

    bw: float  # web width
    bc: float  # width of the compression face
    hf: float  # thickness of the compression flange (0 if none)
    d: float
    fc: float
    fy: float
    as_c: float = 0.0  # compression steel
    d_c: float = 0.0  # its depth from the compression face

    def steel_stress(self, c: float) -> float:
        """Stress in the compression steel, less the concrete it replaces."""
        if self.as_c <= 0 or c <= self.d_c:
            return 0.0
        stress = min(self.fy, ES_MPA * EPS_CU * (c - self.d_c) / c)
        return max(stress - (0.85 * self.fc if beta1(self.fc) * c > self.d_c else 0.0), 0.0)

    def compression(self, c: float) -> tuple[float, float]:
        """Compression force (N) and its moment about the tension steel (N.mm)."""
        a = beta1(self.fc) * c
        af = min(a, self.hf)
        web = 0.85 * self.fc * self.bw * a
        flange = 0.85 * self.fc * (self.bc - self.bw) * af
        steel = self.as_c * self.steel_stress(c)
        moment = web * (self.d - a / 2) + flange * (self.d - af / 2) + steel * (self.d - self.d_c)
        return web + flange + steel, moment

    def capacity(self, as_mm2: float) -> tuple[float, float]:
        """phi*Mn (N.mm) and eps_t, from strain compatibility."""
        if as_mm2 <= 0:
            return 0.0, math.inf
        lo, hi = 0.0, self.d
        for _ in range(50):
            c = (lo + hi) / 2
            fs = min(self.fy, ES_MPA * EPS_CU * (self.d - c) / c)
            if self.compression(c)[0] < as_mm2 * fs:
                lo = c
            else:
                hi = c
        eps_t = EPS_CU * (self.d - c) / c
        return phi_flexure(eps_t, self.fy) * self.compression(c)[1], eps_t

    def required_steel(self, mu: float) -> tuple[float, bool]:
        """As for strength only, and whether the section works."""
        if mu <= 0:
            return 0.0, True
        c_max = self.d * EPS_CU / (EPS_CU + eps_ty(self.fy) + 0.003)
        if 0.9 * self.compression(c_max)[1] < mu:
            return self.compression(c_max)[0] / self.fy, False
        lo, hi = 0.0, c_max  # tension-controlled here, so phi = 0.9 and fs = fy
        for _ in range(50):
            c = (lo + hi) / 2
            if 0.9 * self.compression(c)[1] < mu:
                lo = c
            else:
                hi = c
        return self.compression(hi)[0] / self.fy, True


def min_depth(beam: BeamModel) -> float:
    """Table 9.3.1.1: least depth (mm) for which deflection need not be calculated."""
    m = beam.materials
    divisor = {SIMPLE: 16.0, ONE_END: 18.5, BOTH_ENDS: 21.0, CANTILEVER: 8.0}[beam.support]
    depth = beam.length_m * 1000 / divisor * (0.4 + m.fy_mpa / 700)  # 9.3.1.1.1, equals 1 at 420 MPa
    if m.wc_kg_m3 <= 1840:
        depth *= max(1.65 - 0.0003 * m.wc_kg_m3, 1.09)  # 9.3.1.1.2
    return depth


def deep_beam_remark(beam: BeamModel) -> str:
    """9.9.1.1. A cantilever counts by its load at the tip, within 2h of the support."""
    cantilever, clear, h = beam.support == CANTILEVER, beam.clear_span_m, beam.geometry.h_mm / 1000
    times = 2 if cantilever else 4
    if clear > times * h + 1e-6:
        return ""
    return (
        f"Deep beam (ACI 9.9.1.1): the {'cantilever' if cantilever else 'clear span'} of {clear:.2f} m is not more than "
        f"{times}h = {times * h:.2f} m. It is checked here as an ordinary beam; where the load acts on its top face, check "
        "it also by strut-and-tie (Chapter 23)."
    )


class RCBeamDesigner:
    """ACI 318-19 beam check engine in SI units."""

    def __init__(
        self,
        aggregate_mm: float = AGGREGATE_SIZE_MM,
        check_min_depth: bool = True,
        compression_steel: bool = True,
        deflection: DeflectionRules | None = None,
    ) -> None:
        self.aggregate_mm = aggregate_mm
        self.check_min_depth = check_min_depth
        self.compression_steel = compression_steel
        self.deflection = deflection  # None = not calculated

    @classmethod
    def from_settings(cls, s: DesignSettings) -> RCBeamDesigner:
        rules = DeflectionRules(s.deflection_limit, s.sustained_live) if s.check_deflection else None
        return cls(s.aggregate_mm, s.check_min_depth, s.use_compression_steel, rules)

    def check(self, beam: BeamModel) -> BeamResult:
        zones = {
            z.name: self.check_section(beam.geometry, beam.materials, z.reinforcement, z.demands) for z in beam.zones
        }
        remark = deep_beam_remark(beam)
        result = BeamResult(beam.id, zones, remarks=[remark] if remark else [])
        if self.deflection and beam.service:
            result.deflection = calculate_deflection(beam, self.deflection, self)
            if self.deflection.long_term_limit <= 240 and beam.geometry.h_mm >= min_depth(beam):
                result.deflection.issues = []  # Table 9.3.1.1 is met and nothing brittle is attached
            result.beam_issues += result.deflection.issues
        if self.check_min_depth:
            result.min_depth_mm = min_depth(beam)
            if beam.geometry.h_mm < result.min_depth_mm - 0.5 and not result.deflection:
                result.beam_issues.append(
                    f"Depth {beam.geometry.h_mm:.0f} mm is below {result.min_depth_mm:.0f} mm for a beam that is "
                    f"{beam.support.lower()}: calculate the deflection (ACI Table 9.3.1.1)."
                )
        return result

    def check_section(
        self, g: SectionGeometry, m: MaterialProps, r: ReinforcementLayout, dem: BeamDemands
    ) -> SectionResult:
        bw = g.bw_mm if g.bw_mm > 0 else g.b_mm
        h = g.h_mm
        fc, fy, lam = m.fc_mpa, m.fy_mpa, m.lambda_c
        fyt = min(m.fyt_mpa, FYT_MAX_MPA)
        sq = sqrt_fc_shear(fc)
        s = max(r.stirrup_spacing_mm, 1.0)

        mu_pos, mu_neg = abs(dem.mu_pos_kN_m) * 1e6, abs(dem.mu_neg_kN_m) * 1e6
        vu, tu = abs(dem.vu_kN) * 1e3, abs(dem.tu_kN_m) * 1e6

        issues: list[tuple[str, str]] = []

        def warn(code: str, text: str) -> None:
            issues.append((code, text))

        v: dict[str, float] = {}

        if max(mu_pos, mu_neg, vu, tu) <= 0:
            warn("no_forces", "No design forces: the check is not valid. Run the ETABS analysis and import again.")

        # ---- Flexure -------------------------------------------------------
        inner = bw - 2 * (r.cover_side_mm + r.stirrup_dia_mm)
        d_bot = self._effective_depth(h, inner, r, "bot")
        d_top = self._effective_depth(h, inner, r, "top")
        as_top, as_bot = group_area_mm2(r.bars("top")), group_area_mm2(r.bars("bot"))
        flanged = g.b_mm > bw and g.hf_mm > 0
        pos_flange = flanged and g.shape == "T"
        neg_flange = flanged and g.shape == "INV_T"

        def flexure(name: str, mu: float, as_prov: float, d: float, flange: bool, face_c: str, as_c: float, d_c: float):
            sec = FlexureSection(bw, g.b_mm if flange else bw, g.hf_mm if flange else 0.0, d, fc, fy)
            phi_mn, eps_t = sec.capacity(as_prov)
            strength, adequate = sec.required_steel(mu)
            tie_problem = ""
            if self.compression_steel and mu > 0 and (not adequate or eps_t < eps_ty(fy) + 0.003):
                tie_problem = self._tie_problem(r, face_c, bw)
                if not tie_problem:
                    sec = replace(sec, as_c=as_c, d_c=d_c)
                    phi_mn, eps_t = sec.capacity(as_prov)
                    strength, adequate = sec.required_steel(mu)
            fy_min = min(fy, 550.0)
            # 9.6.1.1: minimum steel applies where analysis requires tension steel.
            as_min = max(0.25 * math.sqrt(fc), 1.4) * bw * d / fy_min if mu > 0 else 0.0  # 9.6.1.2
            required = max(strength, as_min)
            if not adequate:
                warn("flexure_section",
                    f"{name} moment: section too small"
                    + (f"; compression steel is not counted because {tie_problem} (ACI 9.7.6.4)." if tie_problem
                       else " even with the compression steel; enlarge it or add bars in compression." if sec.as_c
                       else "; enlarge it.")
                )
            if as_prov < required:
                warn("flexure_steel", f"{name} moment: steel provided {as_prov:.0f} mm2 is below required {required:.0f} mm2.")
            eps_lim = eps_ty(fy) + 0.003
            if eps_t < eps_lim:
                warn("over_reinforced",
                    f"{name} moment: over-reinforced, eps_t = {eps_t:.4f} < {eps_lim:.4f} (ACI 9.3.3.1)."
                )
            key = "pos" if name == "Positive" else "neg"
            c = EPS_CU * d / (EPS_CU + eps_t)
            v.update({
                f"{key}_mu": mu / 1e6, f"{key}_d": d, f"{key}_as": as_prov, f"{key}_as_strength": strength,
                f"{key}_as_min": as_min, f"{key}_as_req": required, f"{key}_c": c, f"{key}_a": beta1(fc) * c,
                f"{key}_eps_t": eps_t, f"{key}_fs": min(fy, ES_MPA * eps_t), f"{key}_phi": phi_flexure(eps_t, fy),
                f"{key}_phi_mn": phi_mn / 1e6, f"{key}_bc": sec.bc, f"{key}_hf": sec.hf,
                f"{key}_as_c": sec.as_c, f"{key}_d_c": sec.d_c, f"{key}_fs_c": sec.steel_stress(c),
            })
            return phi_mn, strength, required

        phi_mn_pos, as_str_pos, as_req_pos = flexure("Positive", mu_pos, as_bot, d_bot, pos_flange, "top", as_top, h - d_top)
        phi_mn_neg, as_str_neg, as_req_neg = flexure("Negative", mu_neg, as_top, d_top, neg_flange, "bot", as_bot, h - d_bot)

        # ---- Shear (22.5) --------------------------------------------------
        d = min(d_bot, d_top)
        a_leg = bar_area_mm2(r.stirrup_dia_mm)
        av_s = r.stirrup_legs * a_leg / s
        av_s_min = max(0.062 * math.sqrt(fc), 0.35) * bw / fyt  # 9.6.3.4
        axial = -dem.pu_tension_kN * 1e3 / (6 * bw * h)  # tension lowers Vc
        # Table 22.5.5.1(c), for a section without minimum stirrups.
        bare_rho = min(as_top, as_bot) / (bw * d)
        bare_lam = min(math.sqrt(2 / (1 + 0.004 * d)), 1.0)
        bare_vc = min(max(0.66 * bare_lam * lam * bare_rho ** (1 / 3) * sq + axial, 0.0), 0.42 * lam * sq) * bw * d
        if av_s >= av_s_min:
            rho_w = lam_s = 0.0
            vc_stress = 0.17 * lam * sq + axial  # Table 22.5.5.1(a)
        else:
            rho_w, lam_s = bare_rho, bare_lam
            vc_stress = 0.66 * lam_s * lam * rho_w ** (1 / 3) * sq + axial  # Table 22.5.5.1(c)
        vc = min(max(vc_stress, 0.0), 0.42 * lam * sq) * bw * d
        vs_max = 0.66 * sq * bw * d  # 22.5.1.2
        vs = min(av_s * fyt * d, vs_max)
        phi_vn = PHI_SHEAR * (vc + vs)
        vs_req = max(vu / PHI_SHEAR - vc, 0.0)
        av_s_strength = vs_req / (fyt * d)
        # Table 9.6.3.1: shallow beams, and wide beams cast with the slab, need stirrups only above phi Vc.
        shallow = h <= 250 or h <= min(0.5 * bw, 600)
        needs_min = vu > PHI_SHEAR * (bare_vc if shallow else 0.083 * lam * sq * bw * d)  # 9.6.3.1
        av_s_req = max(av_s_strength, av_s_min if needs_min else 0.0)
        v.update({
            "bw": bw, "h": h, "fc": fc, "fy": fy, "fyt": fyt, "lam": lam, "sq": sq, "beta1": beta1(fc), "s": s,
            "vu": vu / 1e3, "d": d, "a_leg": a_leg, "av": r.stirrup_legs * a_leg, "av_s": av_s, "av_s_min": av_s_min,
            "av_s_req": av_s_req, "rho_w": rho_w, "lam_s": lam_s, "axial": axial, "vc": vc / 1e3, "vs": vs / 1e3,
            "vs_capped": float(av_s * fyt * d > vs_max), "vs_max": vs_max / 1e3, "phi_vn": phi_vn / 1e3,
        })
        if vs_req > vs_max:
            warn("shear_section",
                f"Section too small for shear: Vu exceeds phi(Vc + 0.66 sqrt(f'c) bw d) = "
                f"{PHI_SHEAR * (vc + vs_max) / 1e3:.0f} kN (ACI 22.5.1.2)."
            )
        if av_s < av_s_req:
            reason = "minimum" if av_s_req > av_s_strength else "strength"
            warn("shear_steel", f"Stirrups Av/s = {av_s:.3f} is below required {av_s_req:.3f} mm2/mm ({reason}).")

        # ---- Torsion (22.7), web rectangle only: conservative for T beams ---
        x1 = max(bw - 2 * r.cover_side_mm - r.stirrup_dia_mm, 1.0)
        y1 = max(h - r.cover_top_mm - r.cover_bot_mm - r.stirrup_dia_mm, 1.0)
        acp, pcp = bw * h, 2 * (bw + h)
        aoh, ph = x1 * y1, 2 * (x1 + y1)
        phi_tth = PHI_TORSION * 0.083 * lam * sq * acp**2 / pcp  # Table 22.7.4.1(a)
        torsion = tu > phi_tth
        fy_t = min(fy, m.fyl_mpa, FYT_MAX_MPA)
        ao = 0.85 * aoh
        phi_tn = PHI_TORSION * 2 * ao * a_leg / s * fyt  # 22.7.6.1a, theta = 45 deg
        util_t = 0.0
        v.update({
            "tu": tu / 1e6, "acp": acp, "pcp": pcp, "phi_tth": phi_tth / 1e6, "x1": x1, "y1": y1, "aoh": aoh, "ph": ph,
            "ao": ao, "phi_tn": phi_tn / 1e6, "torsion": float(torsion), "fyl": fy_t,
        })
        if torsion:
            at_s = tu / (PHI_TORSION * 2 * ao * fyt)
            # An outer leg carries its share of shear plus all of At.
            leg_util = (av_s_strength / r.stirrup_legs + at_s) / (a_leg / s)
            total_min = av_s_min  # 9.6.4.2, (Av + 2At)/s
            stress = math.hypot(vu / (bw * d), tu * ph / (1.7 * aoh**2))  # 22.7.7.1a
            stress_lim = PHI_SHEAR * (vc / (bw * d) + 0.66 * sq)
            util_t = max(tu / phi_tn, leg_util, stress / stress_lim)
            al_strength = at_s * ph * fyt / fy_t  # 22.7.6.1b
            al_min = 0.42 * sq * acp / fy_t - max(at_s, 0.175 * bw / fyt) * ph * fyt / fy_t  # 9.6.4.3
            al_req = max(al_strength, al_min)
            al_prov = (
                max(as_top - as_str_neg, 0.0)
                + max(as_bot - as_str_pos, 0.0)
                + r.side_bar_count * bar_area_mm2(r.side_bar_dia_mm)
            )
            v.update({
                "at_s": at_s, "leg_util": leg_util, "stress": stress, "stress_lim": stress_lim,
                "al_strength": al_strength, "al_min": al_min, "al_req": al_req, "al_prov": al_prov,
            })
            if stress > stress_lim:
                warn("torsion_section", "Section too small for combined shear and torsion (ACI 22.7.7.1).")
            if leg_util > 1:
                warn("torsion_stirrups", f"Stirrups insufficient for combined shear and torsion (use = {leg_util:.2f}).")
            if av_s < total_min:
                warn("torsion_stirrups", f"Stirrups below torsion minimum (Av + 2At)/s = {total_min:.3f} mm2/mm (ACI 9.6.4.2).")
            if al_prov < al_req:
                warn("torsion_long", f"Longitudinal torsion steel {al_prov:.0f} mm2 is below required {al_req:.0f} mm2.")
            self._torsion_detailing(r, y1, ph, s, warn)

        # ---- Detailing -----------------------------------------------------
        heavy = vs_req > 0.33 * sq * bw * d  # Table 9.7.6.2.2
        s_max = min(d / 4, 300.0) if heavy else min(d / 2, 600.0)
        leg_max = min(d / 2, 300.0) if heavy else min(d, 600.0)
        v["s_max"] = min(s_max, ph / 8, 300.0) if torsion else s_max
        if needs_min or torsion:
            if s > s_max:
                warn("stirrup_spacing", f"Stirrup spacing {s:.0f} mm exceeds maximum {s_max:.0f} mm (ACI 9.7.6.2.2).")
            leg_gap = x1 / max(r.stirrup_legs - 1, 1)
            if leg_gap > leg_max:
                warn("leg_spacing", f"Stirrup leg spacing {leg_gap:.0f} mm across the web exceeds {leg_max:.0f} mm.")
        self._bar_spacing("Top", "top", inner, fy, r, warn)
        self._bar_spacing("Bottom", "bot", inner, fy, r, warn)
        if h > 900 and r.side_bar_count < 2:
            warn("skin", "Skin reinforcement is required for h > 900 mm (ACI 9.7.2.3).")
        if max(dem.pu_kN * 1e3, dem.pu_tension_kN * 1e3) > 0.1 * fc * bw * h:
            warn("axial", "Axial force exceeds 0.1 f'c Ag: design as a member with axial load, not as a beam.")
        elif dem.pu_tension_kN * 1e3 > 0.01 * fc * bw * h:
            warn("axial", "Axial tension is included in Vc only; check its effect on flexural steel.")

        util_pos = self._ratio(mu_pos, phi_mn_pos)
        util_neg = self._ratio(mu_neg, phi_mn_neg)
        util_v = self._ratio(vu, phi_vn)

        return SectionResult(
            phi_mn_pos_kN_m=phi_mn_pos / 1e6,
            phi_mn_neg_kN_m=phi_mn_neg / 1e6,
            phi_vn_kN=phi_vn / 1e3,
            phi_tn_kN_m=phi_tn / 1e6,
            as_top_req_mm2=as_req_neg,
            as_bot_req_mm2=as_req_pos,
            as_top_prov_mm2=as_top,
            as_bot_prov_mm2=as_bot,
            av_s_req_mm2_per_mm=av_s_req,
            av_s_prov_mm2_per_mm=av_s,
            utilization_flex_pos=util_pos,
            utilization_flex_neg=util_neg,
            utilization_shear=util_v,
            utilization_torsion=util_t,
            issues=issues,
            values=v,
        )

    def layers(self, inner: float, r: ReinforcementLayout, face: str) -> tuple[list[int], list[int]]:
        """Bar diameters in the outer and the inner layer."""
        groups = r.bars(face)
        largest = max(d for _, d in groups)
        return layered(groups, r.bars_per_layer or bars_per_layer(inner, largest, self.aggregate_mm))

    def _effective_depth(self, h: float, inner: float, r: ReinforcementLayout, face: str) -> float:
        """Depth to the centroid of the bars, which may be in two layers."""
        first, second = self.layers(inner, r, face)
        inner_edge = max(first, default=0) + LAYER_GAP_MM
        parts = [(d * d, d / 2) for d in first] + [(d * d, inner_edge + d / 2) for d in second]
        weight = sum(w for w, _ in parts) or 1.0
        to_bars = getattr(r, f"cover_{face}_mm") + r.stirrup_dia_mm
        return max(h - to_bars - sum(w * y for w, y in parts) / weight, 1.0)

    @staticmethod
    def _tie_problem(r: ReinforcementLayout, face: str, bw: float) -> str:
        """Why the stirrups cannot hold bars in compression (9.7.6.4), or an empty text."""
        largest = max(d for _, d in r.bars(face))
        smallest = min(d for _, d in r.bars(face))
        tie = 10 if largest <= 32 else 12
        if r.stirrup_dia_mm < tie:
            return f"stirrups of at least Ø{tie} are needed to hold it"
        limit = min(16 * smallest, 48 * r.stirrup_dia_mm, bw)
        if r.stirrup_spacing_mm > limit:
            return f"stirrup spacing must not exceed {limit:.0f} mm"
        gap = (bw - 2 * r.cover_side_mm - r.stirrup_dia_mm) / max(r.stirrup_legs - 1, 1)
        if gap - largest > 300:
            return "bars are more than 150 mm from a stirrup leg"
        return ""

    @staticmethod
    def _ratio(demand: float, capacity: float) -> float:
        if demand <= 0:
            return 0.0
        return demand / capacity if capacity > 0 else NO_CAPACITY

    @staticmethod
    def _torsion_detailing(r: ReinforcementLayout, y1: float, ph: float, s: float, warn) -> None:
        s_max = min(ph / 8, 300.0)  # 9.7.6.3.3
        if s > s_max:
            warn("stirrup_spacing", f"Stirrup spacing {s:.0f} mm exceeds torsion maximum {s_max:.0f} mm (ACI 9.7.6.3.3).")
        gap = y1 / (r.side_bar_count // 2 + 1)  # 9.7.5.1
        if gap > 300:
            warn("torsion_side", f"Torsion: side bars needed, vertical bar spacing {gap:.0f} mm exceeds 300 mm (ACI 9.7.5.1).")
        dia_min = max(0.042 * s, 10.0)  # 9.7.5.2
        dias = [d for face in ("top", "bot") for _, d in r.bars(face)] + ([r.side_bar_dia_mm] if r.side_bar_count else [])
        if min(dias) < dia_min:
            warn("torsion_dia", f"Torsion: longitudinal bar diameter must be at least {dia_min:.0f} mm (ACI 9.7.5.2).")

    def _bar_spacing(self, name, face, inner, fy, r, warn) -> None:
        count = r.count(face)
        if count < 2:
            warn("bar_count", f"{name} bars: at least 2 bars are needed to hold the stirrup corners.")
            return
        first, second = self.layers(inner, r, face)
        if len(first) < r.stirrup_legs:
            warn("bar_count", f"{name} bars: {len(first)} bars in the outer layer cannot hold {r.stirrup_legs} stirrup legs.")
        if len(second) > len(first) or len(first) < 2:
            warn("bar_fit", f"{name} bars congested: {count} bars do not fit in two layers.")
            return
        largest = max(first)
        clear = (inner - sum(first)) / (len(first) - 1)
        clear_min = min_clear_spacing(largest, self.aggregate_mm)
        if clear < clear_min - 0.01:
            warn("bar_fit", f"{name} bars congested: clear spacing {clear:.0f} mm is below {clear_min:.0f} mm (ACI 25.2.1).")
        fs = 2 / 3 * fy  # 24.3.2.1
        cc = getattr(r, f"cover_{face}_mm") + r.stirrup_dia_mm
        s_max = min(380 * 280 / fs - 2.5 * cc, 300 * 280 / fs)  # Table 24.3.2
        if clear + largest > s_max:
            warn("crack_spacing", f"{name} bars: spacing {clear + largest:.0f} mm exceeds crack control limit {s_max:.0f} mm.")
