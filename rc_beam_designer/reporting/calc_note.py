"""Calculation steps of a beam: equation, numbers and result, with the ACI clause.

Every number comes from the design engine, so the note always agrees with the
check. Each check is shown for the zone where it governs.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rc_beam_designer.models.beam import CANTILEVER, BeamModel, BeamResult, BeamZone, Deflection, SectionResult


@dataclass
class Step:
    equation: str
    clause: str = ""
    ok: bool | None = None  # set on the lines that compare needed with capacity


@dataclass
class NoteSection:
    title: str
    steps: list[Step] = field(default_factory=list)
    remark: str = ""


def _n(x: float, digits: int = 1) -> str:
    return f"{x:.{digits}f}"


def _flexure(beam: BeamModel, zone: BeamZone, r: SectionResult, key: str) -> NoteSection:
    v, bars, g = r.values, zone.reinforcement, beam.geometry
    face, sign = ("bot", "+") if key == "pos" else ("top", "-")
    groups = bars.bars(face)
    dia = groups[0][1]
    shown = "+".join(f"{n}Ø{x}" for n, x in groups)
    cover = getattr(bars, f"cover_{face}_mm")
    name = "Bottom" if face == "bot" else "Top"
    note = NoteSection(f"{name} bars, moment Mu{sign} - {zone.name} zone, {shown}")
    add = lambda *a: note.steps.append(Step(*a))  # noqa: E731

    one_layer = g.h_mm - cover - bars.stirrup_dia_mm - dia / 2
    layers = one_layer - v[f"{key}_d"]
    extra, extra_n = ("-y_{2}", f"-{_n(layers)}" if layers > 0 else f"+{_n(-layers)}") if abs(layers) > 0.05 else ("", "")
    add(
        f"d=h-c_{{c}}-d_{{s}}-\\frac{{d_{{b}}}}{{2}}{extra}={g.h_mm:.0f}-{cover:.0f}-{bars.stirrup_dia_mm}"
        f"-\\frac{{{dia}}}{{2}}{extra_n}={_n(v[f'{key}_d'])}\\text{{ mm}}"
    )
    if abs(layers) > 0.05:
        note.remark = "y2 moves the bar centroid because the bars are in two layers or have two diameters."
    d, As, fc, fy = v[f"{key}_d"], v[f"{key}_as"], v["fc"], v["fy"]
    parts = "+".join(f"{n}×\\frac{{π×{x}^{{2}}}}{{4}}" for n, x in groups)
    add(f"A_{{s}}=n\\frac{{πd_{{b}}^{{2}}}}{{4}}={parts}={As:.0f}\\text{{ mm²}}")
    fy_min = min(fy, 550)
    if 0.25 * v["fc"] ** 0.5 >= 1.4:
        add(
            f"A_{{s,min}}=\\frac{{0.25\\sqrt{{f'_{{c}}}}}}{{f_{{y}}}}b_{{w}}d=\\frac{{0.25\\sqrt{{{fc:.0f}}}}}{{{fy_min:.0f}}}"
            f"×{v['bw']:.0f}×{_n(d)}={v[f'{key}_as_min']:.0f}\\text{{ mm²}}", "9.6.1.2",
        )
    else:
        add(
            f"A_{{s,min}}=\\frac{{1.4}}{{f_{{y}}}}b_{{w}}d=\\frac{{1.4}}{{{fy_min:.0f}}}×{v['bw']:.0f}×{_n(d)}"
            f"={v[f'{key}_as_min']:.0f}\\text{{ mm²}}", "9.6.1.2",
        )
    a, c, eps, fs, phi = (v[f"{key}_{x}"] for x in ("a", "c", "eps_t", "fs", "phi"))
    b, hf, bw = v[f"{key}_bc"], v[f"{key}_hf"], v["bw"]
    yields = fs >= fy - 0.01
    f_name = "f_{y}" if yields else "f_{s}"
    if not yields:
        add(f"f_{{s}}=E_{{s}}ε_{{t}}=200000×{eps:.5f}={fs:.0f}\\text{{ MPa}}<f_{{y}}", "20.2.2.2")
    as_c, d_c, fs_c = v[f"{key}_as_c"], v[f"{key}_d_c"], v[f"{key}_fs_c"]
    double = as_c > 0
    if double:
        other = "Top" if face == "bot" else "Bottom"
        note.remark = (note.remark + f" {other} bars are counted in compression: a singly reinforced section is not "
                       "enough, and the stirrups meet 9.7.6.4. f's is less the 0.85f'c of the concrete they replace.").strip()
        add(f"A'_{{s}}={as_c:.0f}\\text{{ mm²,   }}d'={_n(d_c)}\\text{{ mm}}", "9.7.6.4")
        add(f"c={_n(c)}\\text{{ mm, from equilibrium}}", "22.2.1.1")
        add(f"a=β_{{1}}c={v['beta1']:.3f}×{_n(c)}={_n(a)}\\text{{ mm}}", "22.2.2.4.1")
        add(f"f'_{{s}}=\\text{{min}}(f_{{y}}, 0.003E_{{s}}\\frac{{c-d'}}{{c}})-0.85f'_{{c}}={fs_c:.0f}\\text{{ MPa}}", "20.2.2.1")
    elif hf > 0 and a > hf:
        add(
            f"a=\\frac{{A_{{s}}{f_name}-0.85f'_{{c}}(b-b_{{w}})h_{{f}}}}{{0.85f'_{{c}}b_{{w}}}}"
            f"=\\frac{{{As:.0f}×{fs:.0f}-0.85×{fc:.0f}×({b:.0f}-{bw:.0f})×{hf:.0f}}}{{0.85×{fc:.0f}×{bw:.0f}}}"
            f"={_n(a)}\\text{{ mm}}>h_{{f}}", "22.2.2.4",
        )
    else:
        add(
            f"a=\\frac{{A_{{s}}{f_name}}}{{0.85f'_{{c}}b}}=\\frac{{{As:.0f}×{fs:.0f}}}{{0.85×{fc:.0f}×{b:.0f}}}"
            f"={_n(a)}\\text{{ mm}}", "22.2.2.4",
        )
    if not double:
        add(f"c=\\frac{{a}}{{β_{{1}}}}=\\frac{{{_n(a)}}}{{{v['beta1']:.3f}}}={_n(c)}\\text{{ mm}}", "Table 22.2.2.4.3")
    limit = fy / 200000 + 0.003
    add(
        f"ε_{{t}}=0.003\\frac{{d-c}}{{c}}=0.003×\\frac{{{_n(d)}-{_n(c)}}}{{{_n(c)}}}={eps:.4f}"
        f"{'≥' if eps >= limit else '<'}ε_{{ty}}+0.003={limit:.4f}", "9.3.3.1", eps >= limit,
    )
    if phi > 0.8999:
        add("φ=0.90", "Table 21.2.2")
    else:
        add(f"φ=0.65+0.25\\frac{{ε_{{t}}-ε_{{ty}}}}{{0.003}}={phi:.3f}≥0.65", "Table 21.2.2")
    mn = v[f"{key}_phi_mn"]
    if double:
        in_web = hf > 0 and a > hf
        flange = "+0.85f'_{c}(b-b_{w})h_{f}(d-\\frac{h_{f}}{2})" if in_web else ""
        add(
            f"φM_{{n}}=φ[0.85f'_{{c}}{'b_{w}' if in_web else 'b'}a(d-\\frac{{a}}{{2}}){flange}+A'_{{s}}f'_{{s}}(d-d')]"
            f"={_n(mn)}\\text{{ kN.m}}", "22.2",
        )
    elif hf > 0 and a > hf:
        add(
            f"φM_{{n}}=φ×0.85f'_{{c}}[(b-b_{{w}})h_{{f}}(d-\\frac{{h_{{f}}}}{{2}})+b_{{w}}a(d-\\frac{{a}}{{2}})]"
            f"={_n(mn)}\\text{{ kN.m}}", "22.2",
        )
    else:
        add(f"φM_{{n}}=φA_{{s}}{f_name}(d-\\frac{{a}}{{2}})", "22.2")
        add(
            f"φM_{{n}}={phi:.2f}×{As:.0f}×{fs:.0f}×({_n(d)}-\\frac{{{_n(a)}}}{{2}})"
            f"×10^{{-6}}={_n(mn)}\\text{{ kN.m}}"
        )
    mu, need = v[f"{key}_mu"], v[f"{key}_as_req"]
    ratio = r.utilization_flex_pos if key == "pos" else r.utilization_flex_neg
    ok = mu <= mn
    add(f"M_{{u}}={_n(mu)}{'≤' if ok else '>'}φM_{{n}}={_n(mn)}\\text{{ kN.m,   ratio }}{ratio:.2f}", "9.5.1.1", ok)
    ok = As >= need
    add(
        f"A_{{s,req}}=\\text{{max}}({v[f'{key}_as_strength']:.0f}, {v[f'{key}_as_min']:.0f})={need:.0f}"
        f"{'≤' if ok else '>'}A_{{s}}={As:.0f}\\text{{ mm²}}", "", ok,
    )
    return note


def _shear(beam: BeamModel, zone: BeamZone, r: SectionResult) -> NoteSection:
    v, bars = r.values, zone.reinforcement
    note = NoteSection(
        f"Shear - {zone.name} zone, {bars.stirrup_legs} legs Ø{bars.stirrup_dia_mm} @ {bars.stirrup_spacing_mm:.0f} mm"
    )
    add = lambda *a: note.steps.append(Step(*a))  # noqa: E731
    fc, bw, d = v["fc"], v["bw"], v["d"]
    root = f"\\sqrt{{{fc:.0f}}}" if fc ** 0.5 <= 8.3 else "8.3"
    lam = "" if v["lam"] == 1 else f"×{v['lam']:.2f}"
    axial, axial_n = ("+\\frac{N_{u}}{6A_{g}}", f"{v['axial']:+.3f}") if v["axial"] else ("", "")
    vals = f"×{bw:.0f}×{_n(d)}×10^{{-3}}={_n(v['vc'])}\\text{{ kN}}"
    if not v["lam_s"]:
        add(
            f"V_{{c}}=(0.17λ\\sqrt{{f'_{{c}}}}{axial})b_{{w}}d=(0.17{lam}×{root}{axial_n}){vals}", "Table 22.5.5.1(a)"
        )
    else:
        add(f"λ_{{s}}=\\sqrt{{\\frac{{2}}{{1+0.004d}}}}={v['lam_s']:.3f}≤1.0", "22.5.5.1.3")
        add(
            f"V_{{c}}=(0.66λ_{{s}}λρ_{{w}}^{{1/3}}\\sqrt{{f'_{{c}}}}{axial})b_{{w}}d"
            f"=(0.66×{v['lam_s']:.3f}{lam}×{v['rho_w']:.5f}^{{1/3}}×{root}{axial_n}){vals}", "Table 22.5.5.1(c)",
        )
    if v["vs_capped"]:
        add(f"V_{{s}}=0.66\\sqrt{{f'_{{c}}}}b_{{w}}d={_n(v['vs'])}\\text{{ kN (upper limit)}}", "22.5.1.2")
    else:
        add(
            f"V_{{s}}=\\frac{{A_{{v}}f_{{yt}}d}}{{s}}=\\frac{{{_n(v['av'])}×{v['fyt']:.0f}×{_n(d)}}}{{{v['s']:.0f}}}"
            f"×10^{{-3}}={_n(v['vs'])}\\text{{ kN}}", "22.5.8.5.3",
        )
    add(
        f"φV_{{n}}=φ(V_{{c}}+V_{{s}})=0.75×({_n(v['vc'])}+{_n(v['vs'])})={_n(v['phi_vn'])}\\text{{ kN}}", "22.5.1.1"
    )
    ok = v["vu"] <= v["phi_vn"]
    add(
        f"V_{{u}}={_n(v['vu'])}{'≤' if ok else '>'}φV_{{n}}={_n(v['phi_vn'])}\\text{{ kN,   ratio }}"
        f"{r.utilization_shear:.2f}", "9.5.1.1", ok,
    )
    low = 0.062 * fc ** 0.5 >= 0.35
    factor, number = ("0.062\\sqrt{f'_{c}}", f"0.062\\sqrt{{{fc:.0f}}}") if low else ("0.35", "0.35")
    add(
        f"(\\frac{{A_{{v}}}}{{s}})_{{min}}={factor}\\frac{{b_{{w}}}}{{f_{{yt}}}}={number}×\\frac{{{bw:.0f}}}{{{v['fyt']:.0f}}}"
        f"={v['av_s_min']:.3f}\\text{{ mm²/mm}}".replace("(\\frac{A_{v}}{s})_{min}", "A_{v,min}/s"),
        "9.6.3.4",
    )
    ok = v["av_s"] >= v["av_s_req"]
    add(
        f"A_{{v}}/s\\text{{ required }}={v['av_s_req']:.3f}{'≤' if ok else '>'}\\text{{provided }}"
        f"={v['av_s']:.3f}\\text{{ mm²/mm}}", "9.5.3", ok,
    )
    ok = v["s"] <= v["s_max"]
    needed = v["av_s_req"] > 0 or v["torsion"]
    if needed:
        add(f"s={v['s']:.0f}{'≤' if ok else '>'}s_{{max}}={v['s_max']:.0f}\\text{{ mm}}", "9.7.6.2.2", ok)
    return note


def _torsion(beam: BeamModel, zone: BeamZone, r: SectionResult) -> NoteSection:
    v, bars = r.values, zone.reinforcement
    note = NoteSection(f"Torsion - {zone.name} zone")
    add = lambda *a: note.steps.append(Step(*a))  # noqa: E731
    fc, bw, h = v["fc"], v["bw"], v["h"]
    root = f"\\sqrt{{{fc:.0f}}}" if fc ** 0.5 <= 8.3 else "8.3"
    lam = "" if v["lam"] == 1 else f"×{v['lam']:.2f}"
    add(
        f"φT_{{th}}=φ0.083λ\\sqrt{{f'_{{c}}}}\\frac{{A_{{cp}}^{{2}}}}{{p_{{cp}}}}=0.75×0.083{lam}×{root}×"
        f"\\frac{{{v['acp']:.0f}^{{2}}}}{{{v['pcp']:.0f}}}×10^{{-6}}={v['phi_tth']:.2f}\\text{{ kN.m}}", "Table 22.7.4.1(a)",
    )
    if not v["torsion"]:
        add(f"T_{{u}}={v['tu']:.2f}≤φT_{{th}}={v['phi_tth']:.2f}\\text{{ kN.m: torsion may be neglected}}", "22.7.1.1", True)
        return note
    add(f"T_{{u}}={v['tu']:.2f}>φT_{{th}}={v['phi_tth']:.2f}\\text{{ kN.m: design for torsion}}", "22.7.1.1")
    add(
        f"A_{{oh}}=x_{{1}}y_{{1}}={v['x1']:.0f}×{v['y1']:.0f}={v['aoh']:.0f}\\text{{ mm²,   }}"
        f"A_{{o}}=0.85A_{{oh}}={v['ao']:.0f}\\text{{ mm²}}", "22.7.6.1.1",
    )
    add(f"p_{{h}}=2(x_{{1}}+y_{{1}})={v['ph']:.0f}\\text{{ mm}}", "22.7.6.1")
    ok = v["stress"] <= v["stress_lim"]
    add(
        f"\\sqrt{{(\\frac{{V_{{u}}}}{{b_{{w}}d}})^{{2}}+(\\frac{{T_{{u}}p_{{h}}}}{{1.7A_{{oh}}^{{2}}}})^{{2}}}}={v['stress']:.2f}"
        f"{'≤' if ok else '>'}φ(\\frac{{V_{{c}}}}{{b_{{w}}d}}+0.66\\sqrt{{f'_{{c}}}})={v['stress_lim']:.2f}\\text{{ MPa}}",
        "22.7.7.1", ok,
    )
    add(
        f"\\frac{{A_{{t}}}}{{s}}=\\frac{{T_{{u}}}}{{φ2A_{{o}}f_{{yt}}}}=\\frac{{{v['tu']:.2f}×10^{{6}}}}"
        f"{{0.75×2×{v['ao']:.0f}×{v['fyt']:.0f}}}={v['at_s']:.3f}\\text{{ mm²/mm per leg}}", "22.7.6.1(a)",
    )
    ok = v["leg_util"] <= 1
    add(
        f"\\text{{Outer leg, shear + torsion: ratio }}={v['leg_util']:.2f}{'≤' if ok else '>'}1.0", "9.5.4.3", ok
    )
    add(
        f"A_{{l}}=\\frac{{A_{{t}}}}{{s}}p_{{h}}\\frac{{f_{{yt}}}}{{f_{{y}}}}={v['at_s']:.3f}×{v['ph']:.0f}×"
        f"\\frac{{{v['fyt']:.0f}}}{{{v['fyl']:.0f}}}={v['al_strength']:.0f}\\text{{ mm²}}", "22.7.6.1(b)",
    )
    add(f"A_{{l,min}}={max(v['al_min'], 0):.0f}\\text{{ mm²}}", "9.6.4.3")
    ok = v["al_prov"] >= v["al_req"]
    side = f"{bars.side_bar_count}Ø{bars.side_bar_dia_mm} side bars + " if bars.side_bar_count else ""
    add(
        f"A_{{l,req}}={v['al_req']:.0f}{'≤' if ok else '>'}{v['al_prov']:.0f}\\text{{ mm²}}"
        f"\\text{{,   from {side}spare main bars}}", "9.5.4.3", ok,
    )
    return note


def _deflection(beam: BeamModel, x: Deflection) -> NoteSection:
    where = "at the support" if beam.support == CANTILEVER else "at midspan"
    note = NoteSection("Deflection, unfactored ETABS moments")
    add = lambda *a: note.steps.append(Step(*a))  # noqa: E731

    def e6(value: float) -> str:
        return f"{value / 1e6:.0f}×10^{{6}}"

    add(
        f"E_{{c}}={x.ec:.0f}\\text{{ MPa,   }}I_{{g}}={e6(x.ig)}\\text{{ mm⁴,   }}I_{{cr}}={e6(x.icr)}"
        f"\\text{{ mm⁴ {where}}}", "19.2.2",
    )
    add(f"M_{{cr}}={x.mcr:.1f}\\text{{ kN.m,   largest }}M_{{a}}={x.ma:.1f}\\text{{ kN.m}}", "24.2.3.5")
    add(f"I_{{e}}=\\frac{{I_{{cr}}}}{{1-(\\frac{{2M_{{cr}}/3}}{{M_{{a}}}})^{{2}}(1-\\frac{{I_{{cr}}}}{{I_{{g}}}})}}≤I_{{g}}", "Table 24.2.3.5")
    add(f"I_{{e}}\\text{{ of the beam}}={e6(x.ie)}\\text{{ mm⁴}}", "24.2.3.6")
    add(
        f"Δ_{{D+L}}={x.total_mm:.2f}\\text{{ mm,   }}Δ_{{D}}={x.dead_mm:.2f}\\text{{ mm,   from }}"
        f"\\frac{{M}}{{E_{{c}}I_{{e}}}}\\text{{ integrated twice}}", "24.2.3.1",
    )
    ok = x.live_mm <= x.live_limit_mm
    add(
        f"Δ_{{L}}=Δ_{{D+L}}-Δ_{{D}}={x.live_mm:.2f}{'≤' if ok else '>'}\\frac{{L}}{{360}}={x.live_limit_mm:.1f}\\text{{ mm}}",
        "Table 24.2.2", ok,
    )
    add(f"λ_{{Δ}}=\\frac{{ξ}}{{1+50ρ'}}=\\frac{{2.0}}{{1+50×{x.rho_c:.4f}}}={x.factor:.2f}", "24.2.4.1.1")
    ok = x.long_term_mm <= x.long_limit_mm
    add(
        f"Δ=λ_{{Δ}}Δ_{{sus}}+Δ_{{L}}={x.factor:.2f}×{max(x.sustained_mm, 0):.2f}+{x.live_mm:.2f}={x.long_term_mm:.2f}"
        f"{'≤' if ok else '>'}\\frac{{L}}{{{x.long_limit}}}={x.long_limit_mm:.1f}\\text{{ mm}}", "Table 24.2.2", ok,
    )
    note.remark = (
        f"Sustained load: dead + {x.sustained_live:.0%} of live, with the stiffness of the fully loaded beam. All of the "
        "long-term deflection is taken after the partitions are built, which is on the safe side."
        + (" Rotation of the support is not included." if beam.support == CANTILEVER else "")
    )
    return note


def build_note(beam: BeamModel, result: BeamResult, combos: dict[str, dict[str, str]] | None = None) -> list[NoteSection]:
    """One section for each check, at the zone where it governs. combos: from governing_combos, for the titles."""

    def add(section: NoteSection, zone: BeamZone, force: str) -> None:
        combo = (combos or {}).get(zone.name, {}).get(force)
        if combo:
            section.title += f", {force} from {combo}"
        sections.append(section)

    pairs = [(z, result.zones[z.name]) for z in beam.zones]

    def governing(value):
        return max(pairs, key=lambda p: value(p[1]))

    sections = []
    for key, name in (("pos", "utilization_flex_pos"), ("neg", "utilization_flex_neg")):
        zone, r = governing(lambda x: getattr(x, name))
        if r.values[f"{key}_mu"] > 0:
            add(_flexure(beam, zone, r, key), zone, "Mu+" if key == "pos" else "Mu-")
    zone, r = governing(lambda x: x.utilization_shear)
    add(_shear(beam, zone, r), zone, "Vu")
    zone, r = governing(lambda x: (x.utilization_torsion, x.values["tu"]))
    add(_torsion(beam, zone, r), zone, "Tu")
    if result.deflection:
        sections.append(_deflection(beam, result.deflection))
    return sections
