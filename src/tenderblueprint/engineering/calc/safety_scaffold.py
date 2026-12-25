"""脚手架与操作平台计算（C6，JGJ 166/128/202、GB/T 19155、JGJ 80）。

公式均为可手算的规范筛查模型（假设中逐项声明适用边界）；
轴压稳定统一复用 GB 50017-2017 附录 D 解析函数（base.phi_stability），
双轴长细比取大者、稳定系数取小者取不利值。
"""
from __future__ import annotations

import math

from ..materials import get_concrete_grade, get_section, get_steel_grade, get_tie_bolt, get_wire_rope
from .base import (
    CalcResult,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    opt_finite,
    opt_str,
    phi_stability,
    positive,
    ranged,
    reject_unknown,
    req_bool,
    req_enum,
    req_finite,
    req_int,
    req_str,
)
from .safety_standard import record_check_groups, review_fields, wind_load_kPa


def _get_section(spec):
    try:
        return get_section(spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("section_not_found", f"型钢规格查无此项: {spec}", {"spec": spec}) from exc


def _get_grade(name, thick):
    try:
        return get_steel_grade(name, thick)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号/厚度查无此项: {name}/{thick}", {"grade": name}) from exc


def _get_rope(d):
    try:
        return get_wire_rope(d)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("wire_rope_not_found", f"钢丝绳查无此项: {d}mm", {"diameter_mm": d}) from exc


def _fy(grade_name: str) -> float:
    if not isinstance(grade_name, str):
        raise EngineeringCalcError("steel_grade_not_found", "钢材牌号必须为字符串")
    g = grade_name.strip()
    if g in ("Q235", "Q235B"):
        return 235.0
    if g in ("Q345", "Q345B"):
        return 345.0
    if g in ("Q355", "Q355B"):
        return 355.0
    raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号屈服强度未支持: {g}", {"grade": g})


def _sec_iy_min(sec: dict, spec: str) -> tuple[float, float]:
    vals = []
    for key in ("ix_cm", "iy_cm"):
        v = sec.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
            raise EngineeringCalcError("section_not_found", f"截面 {spec} 的 {key} 缺失/非正/非有限，禁止复用其他轴", {"spec": spec, "prop": key})
        vals.append(float(v))
    return vals[0], vals[1]


def _concrete_strength(conc_grade: str) -> tuple[float, float]:
    try:
        conc = get_concrete_grade(conc_grade)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_not_found", f"混凝土等级查无此项: {conc_grade}", {"grade": conc_grade}) from exc
    fc = conc.get("fc_MPa"); ft = conc.get("ft_MPa")
    for key, v in (("fc_MPa", fc), ("ft_MPa", ft)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
            raise EngineeringCalcError("concrete_not_found", f"混凝土等级 {conc_grade} 的 {key} 缺失/非正/非有限", {"grade": conc_grade})
    return float(fc), float(ft)


def _opt_positive(params, name, default):
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


# ---------------------------------------------------------------- C6-1 碗扣
def scaffold_bowl(params: dict) -> CalcResult:
    reject_unknown(params, {
        "tube_spec", "grade", "thickness_mm", "is_support_frame", "step_m", "longitudinal_spacing_m",
        "transverse_spacing_m", "horizontal_load_kN_per_m2", "axial_load_kN",
        "horizontal_tube_span_m", "node_shear_capacity_kN", "node_shear_kN",
        "foundation_capacity_kPa", "footpad_area_m2",
        # S2 标准口径可选参数
        "standard_mode", "height_m", "top_overhang_m", "tie_layout", "tie_spacing_m",
        "jack_type", "dead_load_kN", "live_load_kN", "wind_height_factor", "wind_shape_factor",
        "wind_pressure_kPa", "base_area_m2", "steel_grade",
    })
    spec = req_str(params, "tube_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    is_support = params.get("is_support_frame", True)
    if not isinstance(is_support, bool):
        raise EngineeringCalcError("invalid_param", "is_support_frame 必须为 bool", {"param": "is_support_frame"})
    step = positive(params, "step_m")
    la = positive(params, "longitudinal_spacing_m")
    lb = positive(params, "transverse_spacing_m")
    q = positive(params, "horizontal_load_kN_per_m2")
    N = positive(params, "axial_load_kN")
    span = _opt_positive(params, "horizontal_tube_span_m", la)
    node_cap = _opt_positive(params, "node_shear_capacity_kN", 5.0)
    node_load = non_negative(params, "node_shear_kN") if "node_shear_kN" in params else None
    fak = _opt_positive(params, "foundation_capacity_kPa", 120.0)
    apad = _opt_positive(params, "footpad_area_m2", 0.15)
    standard_mode = params.get("standard_mode", False)
    if not isinstance(standard_mode, bool):
        raise EngineeringCalcError("invalid_param", "standard_mode 必须为 bool", {"param": "standard_mode"})

    sec = _get_section(spec)
    A = sec["A_cm2"] * 100.0
    I = sec["Ix_cm4"] * 1e4
    W = sec["Wx_cm3"] * 1e3
    ix_cm, iy_cm = _sec_iy_min(sec, spec)
    ix = ix_cm * 10.0
    iy_mm = iy_cm * 10.0
    # JGJ 166-2016 钢管默认 Q235；牌号可选并真实读取设计值（f/fy 联动）
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    fy = _fy(grade_name)
    E = 206000.0
    # 横杆挠度/弯矩按横杆跨度 span（纵距口径承荷宽度取 la，计算跨度取 span 横杆口径分离）
    w_Nm = q * 1000.0 * la  # N/m（横杆按纵距承荷）
    M = w_Nm * span ** 2 / 8.0
    sig = M * 1000.0 / W
    defl = 5.0 * (w_Nm / 1000.0) * (span * 1000.0) ** 4 / (384.0 * E * I)
    mu = 1.2 if is_support else 1.5
    lam = mu * step * 1000.0 / min(ix, iy_mm)
    lam_lim = 150.0 if is_support else 210.0
    phi = phi_stability(lam, fy)
    Ncap = phi * A * f / 1000.0
    pbase = N / apad
    checks = [
        check_le("水平杆抗弯强度", sig, f, "MPa"),
        check_le("水平杆挠度", defl, span * 1000.0 / 150.0, "mm"),
        check_le("立杆长细比", lam, lam_lim, "-"),
        check_le("立杆轴压稳定(kN)", N, Ncap, "kN"),
        check_le("地基承载力(kPa)", pbase, fak, "kPa"),
    ]
    if node_load is not None:
        checks.insert(4, check_le("碗扣节点抗剪(kN)", node_load, node_cap, "kN"))
    results = {"M_Nm": M, "sigma_MPa": sig, "deflection_mm": defl, "lambda": lam, "phi": phi,
               "Ncap_kN": Ncap, "pbase_kPa": pbase}
    assumptions = [
        f"legacy 筛查路径：管材 {spec} {grade_name} A={sec['A_cm2']}cm2 Wx={sec['Wx_cm3']}cm3 ix={sec['ix_cm']}cm，f={f:g}MPa fy={fy:g}MPa；"
        f"{'支撑架' if is_support else '外架'}，长细比限值 {lam_lim:g}，计算长度系数 mu={mu:g}；横杆计算跨度 {span}m；正式设计须启用 standard_mode。",
    ]
    pending: list[str] = []
    legacy_count = len(checks)
    legacy_keys = tuple(results)
    if node_load is None:
        pending.append("node_shear_load_missing")
    if not standard_mode:
        pending.append("standard_mode_not_enabled")
    else:
        # ---- JGJ 166-2016 严格口径 ----
        jt = params.get("jack_type", "standard")
        if not isinstance(jt, str) or jt.strip() not in ("standard", "heavy"):
            raise EngineeringCalcError("param_out_of_range", "jack_type 须为 standard 或 heavy", {"param": "jack_type"})
        pending.append("jack_capacity_table_pending_review")
        grade_raw = params.get("steel_grade", grade_name)
        if not isinstance(grade_raw, str) or not grade_raw.strip():
            raise EngineeringCalcError("invalid_param", "steel_grade 必须为非空字符串", {"param": "steel_grade"})
        grade_std = grade_raw.strip()
        if "grade" in params and _fy(grade_std) != fy:
            raise EngineeringCalcError("param_conflict", "grade 与 steel_grade 钢材强度等级冲突", {"param": "steel_grade"})
        if _fy(grade_std) != fy:
            pending.append("legacy_grade_default_differs_from_standard")
        results.update({"legacy_grade": grade_name, "standard_grade": grade_std})
        if grade_std in ("Q235", "Q235B"):
            f_std, fy_std, grade_label = 205.0, 235.0, "Q235"
        elif grade_std in ("Q345",):
            f_std, fy_std, grade_label = 300.0, 345.0, "Q345"
        elif grade_std in ("Q355", "Q355B"):
            f_std, fy_std, grade_label = 300.0, 355.0, "Q355"
        else:
            raise EngineeringCalcError("steel_grade_not_found", f"碗扣钢管牌号 {grade_std} 未支持（Q235/Q345/Q355）", {"grade": grade_std})
        if "dead_load_kN" in params or "live_load_kN" in params:
            Gk = non_negative(params, "dead_load_kN") if "dead_load_kN" in params else 0.0
            Qk = non_negative(params, "live_load_kN") if "live_load_kN" in params else 0.0
            N_design = max(1.2 * Gk + 1.4 * Qk, 1.35 * Gk + 1.4 * 0.7 * Qk)
            if N_design <= 0:
                raise EngineeringCalcError("param_conflict", "恒载与活载组合为零，与正轴力冲突")
            if N_design < N:
                pending.append("load_combination_below_supplied_axial_load")
        else:
            N_design = N
            pending.append("axial_design_value_assumed_from_axial_load_kN")
        w0 = opt_finite(params, "wind_pressure_kPa", 0.3)
        if w0 < 0:
            raise EngineeringCalcError("param_negative", "wind_pressure_kPa 不得为负", {"param": "wind_pressure_kPa"})
        mu_z = opt_finite(params, "wind_height_factor", 1.0)
        mu_s = opt_finite(params, "wind_shape_factor", 1.3)
        if mu_z <= 0 or mu_s <= 0:
            raise EngineeringCalcError("param_not_positive", "wind_height_factor/wind_shape_factor 必须为正", {"param": "wind_height_factor" if mu_z <= 0 else "wind_shape_factor"})
        wk = wind_load_kPa(w0, mu_z, mu_s)
        if is_support:
            if "height_m" not in params:
                raise EngineeringCalcError("missing_param", "standard_mode 下模板支撑架必须给 height_m（表 5.3.9 k 按搭设高度）", {"param": "height_m"})
            H = positive(params, "height_m")
            if not any(abs(step - s0) <= 1e-9 for s0 in (0.6, 1.0, 1.2, 1.5, 1.8, 2.0)):
                raise EngineeringCalcError("param_out_of_range", "模板支撑架步距须为 0.6/1.0/1.2/1.5/1.8/2.0m（JGJ 166 5.3.9）", {"param": "step_m"})
            mu_sup = 1.1 if step <= 1.5 else 1.0
            if H <= 8.0 + 1e-9:
                k_h = 1.0
                pending.append("height_le_8m_k_taken_1_0_pending")
            elif H <= 10.0 + 1e-9:
                k_h = 1.185
            elif H <= 20.0 + 1e-9:
                k_h = 1.217
            elif H <= 30.0 + 1e-9:
                k_h = 1.291
            else:
                raise EngineeringCalcError("param_out_of_range", "模板支撑架搭设高度超过 JGJ 166 表 5.3.9 上限 30m，须专项复核", {"param": "height_m"})
            a_over = opt_finite(params, "top_overhang_m", 0.65)
            if a_over < 0 or a_over > 0.65 + 1e-9:
                raise EngineeringCalcError("param_out_of_range", "top_overhang_m 须在 [0, 0.65]", {"param": "top_overhang_m"})
            a_eff = 0.65
            alpha_cap = 1.0 if a_over >= 0.65 - 1e-9 else (1.2 if a_over <= 0.2 + 1e-9 else 1.0 + (0.65 - a_over) / 0.45 * 0.2)
            l0_m = k_h * (step + 2.0 * a_eff)
            lam_std = l0_m * 1000.0 / min(ix, iy_mm)
            phi_std = phi_stability(lam_std, fy_std)
            pending.append("phi_jgj166_appendix_c_table_pending")
            Ncap_std = phi_std * A * f_std / 1000.0 * alpha_cap
            sigma_std = N_design * 1000.0 / (max(phi_std, 1e-9) * A)
            # 支撑架单根立杆轴力设计值 ≤30kN（5.3.7，Q235）
            checks += [
                check_le("立杆长细比(JGJ166 5.1.7 λ≤230)", lam_std, 230.0, "-"),
                check_le("立杆稳定(JGJ166 5.3.2/5.3.3, kN)", N_design, Ncap_std, "kN"),
            ]
            if grade_label == "Q235":
                checks.append(check_le("支撑架单根立杆轴力(Q235≤30kN, JGJ166 5.3.7)", N_design, 30.0, "kN"))
            else:
                pending.append("q235_axial_limit_not_applicable_pending_review")
            if node_load is not None:
                checks.append(check_le("碗扣节点竖向抗剪(JGJ166 5.1.11)", node_load, 25.0, "kN"))
            jack_std = 80.0
            checks.append(check_le("可调托撑抗压(JGJ166 5.1.11)", N_design, jack_std, "kN"))
            area_in = positive(params, "base_area_m2") if "base_area_m2" in params else apad
            Ag_eff = min(area_in, 0.3)
            p_std = N_design / Ag_eff
            checks.append(check_le("立杆地基承载力(JGJ166 5.4.1, γu=1.25)", p_std, 1.25 * fak, "kPa"))
            # 水平杆设计弯矩（5.2.1/5.2.2）与挠度
            M_design_Nm = 1.4 * q * la * span ** 2 / 8.0 * 1000.0
            sigma_h = M_design_Nm * 1000.0 / W
            checks.append(check_le("水平杆设计弯矩(JGJ166 5.2.1)", sigma_h, f_std, "MPa"))
            checks.append(check_le("水平杆挠度(GB55023 4.3.5)", defl, min(span * 1000.0 / 150.0, 10.0), "mm"))
            results.update({
                "l0_m": l0_m, "k_height": k_h, "mu_support": mu_sup, "alpha_cap": alpha_cap,
                "lambda_standard": lam_std, "phi_standard": phi_std, "Ncap_standard_kN": Ncap_std,
                "N_design_kN": N_design, "sigma_std_MPa": sigma_std,
                "pbase_standard_kPa": p_std, "f_standard_MPa": f_std, "M_design_Nm": M_design_Nm,
            })
            assumptions += [
                "standard_mode=True：按 JGJ 166-2016 5.1.7/5.1.11、5.2.1/5.2.2、5.3.2–5.3.9、5.4.1 与 GB 55023-2022 4.3.5 计算。",
                f"管材 {spec} {grade_label}：A={sec['A_cm2']}cm2 Wx={sec['Wx_cm3']}cm3 i={sec['ix_cm']}cm，f={f_std:g}MPa；"
                f"l0=k(h+2a)={k_h:g}×({step:g}+2×0.65)={l0_m:.4f}m，λ={lam_std:.2f}，φ={phi_std:.4f}（JGJ 166 附录 C 查表待核），"
                f"a={a_over:g}m 对应承载力系数 {alpha_cap:.3f}；N={N_design:.3f}kN。",
                f"节点竖向抗剪 25kN、可调托撑 80kN、Q235 单杆轴力≤30kN；地基面积取 min({area_in:g},0.3)={Ag_eff:g}m²，γu 取 1.25。",
            ]
        else:
            # 双排外架：JGJ 166-2016 5.2.4–5.2.9
            tie_layout = req_str(params, "tie_layout") if "tie_layout" in params else "two_step_three_span"
            if tie_layout not in ("two_step_three_span", "three_step_three_span"):
                raise EngineeringCalcError("param_out_of_range", "tie_layout 须为 two_step_three_span/three_step_three_span", {"param": "tie_layout"})
            mu_ext = 1.55 if tie_layout == "two_step_three_span" else 1.75
            l0_m = 1.155 * mu_ext * step
            lam_std = l0_m * 1000.0 / min(ix, iy_mm)
            phi_std = phi_stability(lam_std, fy_std)
            pending.append("phi_jgj166_appendix_c_table_pending")
            Ncap_std = phi_std * A * f_std / 1000.0
            tie_h = positive(params, "tie_spacing_m") if "tie_spacing_m" in params else 2.0 * step
            H_c = tie_h
            xi = 0.6 if tie_layout == "two_step_three_span" else 0.4
            Mwk_Nmm = 0.05 * xi * wk * la * H_c ** 2 * 1e6
            Mw_Nmm = 1.4 * 0.6 * Mwk_Nmm
            sigma_stab = N_design * 1000.0 / (max(phi_std, 1e-9) * A) + Mw_Nmm / W
            Nlw = 1.4 * wk * la * H_c
            Nl = Nlw + 3.0
            checks += [
                check_le("立杆长细比(JGJ166 5.1.7 λ≤230)", lam_std, 230.0, "-"),
                check_le("立杆稳定(有风, JGJ166 5.2.4-2)", sigma_stab, f_std, "MPa"),
                check_le("连墙件强度(JGJ166 5.2.9-1)", Nl, 0.85 * f_std * A / 1000.0, "kN"),
                check_le("连墙件扣件抗滑(JGJ166 5.2.8, 8kN)", Nl, 8.0, "kN"),
                check_le("水平杆挠度(GB55023 4.3.5)", defl, min(span * 1000.0 / 150.0, 10.0), "mm"),
            ]
            results.update({
                "l0_m": l0_m, "mu_external": mu_ext, "lambda_standard": lam_std,
                "phi_standard": phi_std, "Ncap_standard_kN": Ncap_std,
                "N_design_kN": N_design, "Mw_Nmm": Mw_Nmm, "sigma_stab_MPa": sigma_stab,
                "Nlw_kN": Nlw, "Nl_kN": Nl, "f_standard_MPa": f_std,
            })
            assumptions += [
                "standard_mode=True：按 JGJ 166-2016 5.2.4–5.2.9（双排脚手架稳定、风弯矩、连墙件）与 GB 55023-2022 4.3.5 计算。",
                f"管材 {spec} {grade_label}：A={sec['A_cm2']}cm2 Wx={sec['Wx_cm3']}cm3 i={sec['ix_cm']}cm，f={f_std:g}MPa；"
                f"l0=1.155×{mu_ext:g}×{step:g}={l0_m:.4f}m，λ={lam_std:.2f}，φ={phi_std:.4f}（附录 C 查表待核）；"
                f"Mwk=0.05ξ·wk·la·Hc²，Mw=1.4×0.6Mwk={Mw_Nmm/1e6:.4f}kN·m；Nl=Nlw+3kN={Nl:.3f}kN。",
            ]
    if standard_mode:
        pending.append("professional_review_required")
        record_check_groups(results, checks, assumptions, legacy_count, legacy_keys)
        results.setdefault("review_notes", []).append("legacy_checks_present_in_standard_mode_fail_closed_pending_review")
    results.update(review_fields(standard_mode, pending))
    return CalcResult(
        "safety.scaffold_bowl", "safety", "碗扣式钢管脚手架验算",
        ["JGJ 166-2016", "GB 55023-2022", "GB 50017-2017"],
        assumptions,
        dict(params), results,
        checks,
    )


# ---------------------------------------------------------------- C6-2 门式
def scaffold_portal(params: dict) -> CalcResult:
    reject_unknown(params, {
        "tube_spec", "frame_height_m", "step_m", "longitudinal_spacing_m",
        "transverse_spacing_m", "height_m", "level_load_kN_per_m2",
        "wind_pressure_kPa", "k_height_factor", "tie_spacing_m",
        "foundation_capacity_kPa", "footpad_area_m2",
        # S2 标准口径可选参数
        "standard_mode", "frame_equivalent_i_mm", "frame_equivalent_A_mm2",
        "frame_single_leg_area_mm2", "frame_equivalent_W_mm3", "frame_type",
        "importance_factor", "tie_layout", "tie_horizontal_spacing_m",
        "wind_height_factor", "wind_shape_factor", "frame_phi", "grade",
        "self_weight_per_m_kN_m", "live_load_sum_kN", "base_area_m2",
        "tie_section_spec", "tie_length_m", "frame_span_m",
    })
    spec = req_str(params, "tube_spec")
    h_frame = positive(params, "frame_height_m")
    step = positive(params, "step_m")
    la = positive(params, "longitudinal_spacing_m")
    lb = positive(params, "transverse_spacing_m")
    h = positive(params, "height_m")
    q = positive(params, "level_load_kN_per_m2")
    w0 = opt_finite(params, "wind_pressure_kPa", 0.3)
    if w0 < 0:
        raise EngineeringCalcError("param_negative", "wind_pressure_kPa 不得为负", {"param": "wind_pressure_kPa"})
    k = _opt_positive(params, "k_height_factor", 0.9)
    tie_h = positive(params, "tie_spacing_m") if "tie_spacing_m" in params else 2 * step
    fak = _opt_positive(params, "foundation_capacity_kPa", 120.0)
    apad = _opt_positive(params, "footpad_area_m2", 0.15)
    standard_mode = params.get("standard_mode", False)
    if not isinstance(standard_mode, bool):
        raise EngineeringCalcError("invalid_param", "standard_mode 必须为 bool", {"param": "standard_mode"})

    sec = _get_section(spec)
    A = sec["A_cm2"] * 100.0
    I = sec["Ix_cm4"] * 1e4
    W = sec["Wx_cm3"] * 1e3
    ix_cm_p, iy_cm_p = _sec_iy_min(sec, spec)
    _get_grade("Q235B", 16)
    f = 205.0
    E = 206000.0
    w_Nm = q * 1000.0 * la
    Mh = w_Nm * lb ** 2 / 8.0
    sigh = Mh * 1000.0 / W
    defl = 5.0 * (w_Nm / 1000.0) * (lb * 1000.0) ** 4 / (384.0 * E * I)
    # 单榀门架立杆轴力：层荷载按每榀两根立杆分担，叠加全高自重近似（0.35 kN/层）；k 仅折减承载力不折减荷载
    N = q * la * lb / 2.0 + 0.35 * math.ceil(h / step)  # kN
    lam_frame = h_frame * 1000.0 / (sec["ix_cm"] * 10.0)
    # 搭设高度调整系数 k 按 JGJ 128 阶梯口径筛查：高度越高 k 越小（仅用于稳定承载力折减）
    k_h = 1.0 if h <= 15 else (0.9 if h <= 30 else 0.8)
    lam = (step * 1000.0) / (min(ix_cm_p, iy_cm_p) * 10.0) * 1.5
    phi = phi_stability(lam, 235.0)
    Ncap = phi * A * f / 1000.0 * k * k_h
    Nlw = w0 * tie_h * la * 1.5  # kN 连墙件抗风轴力（高度系数筛查 1.5）
    pbase = N / apad  # N 已含全高自重，不再重复叠加
    checks = [
        check_le("水平架抗弯强度", sigh, f, "MPa"),
        check_le("水平架挠度", defl, lb * 1000.0 / 150.0, "mm"),
        check_le("单榀门架立杆长细比", lam, 210.0, "-"),
        check_le("单榀门架稳定承载力(kN)", N, Ncap, "kN"),
        check_le("连墙件抗风轴力(kN)", Nlw, 8.0, "kN"),
        check_le("地基承载力(kPa)", pbase, fak, "kPa"),
    ]
    results = {"Mh_Nm": Mh, "sigma_h_MPa": sigh, "deflection_mm": defl, "N_kN": N,
               "lambda": lam, "phi": phi, "lambda_frame": lam_frame, "k_h": k_h,
               "Ncap_kN": Ncap, "Nlw_kN": Nlw, "pbase_kPa": pbase}
    assumptions = [
        f"legacy 筛查路径：门架管材 {spec}，门架高 {h_frame}m、搭设高 {h}m；k_h={k_h:g} 为高度阶梯筛查（与 JGJ/T 128 表 5.2.4 方向相反），"
        "正式设计须启用 standard_mode 并按门架换算截面与表 5.2.4/5.2.1 复核。",
    ]
    pending: list[str] = []
    legacy_count = len(checks)
    legacy_keys = tuple(results)
    if not standard_mode:
        pending.append("standard_mode_not_enabled")
    else:
        # ---- JGJ/T 128-2019 严格口径 ----
        if "frame_equivalent_i_mm" not in params:
            raise EngineeringCalcError("pending_verification", "standard_mode 下门式架必须给 frame_equivalent_i_mm（门架换算回转半径，按门架型号/附录 B 取值），缺项不得做最终稳定结论", {"param": "frame_equivalent_i_mm"})
        if "frame_equivalent_A_mm2" in params:
            if "frame_single_leg_area_mm2" in params:
                raise EngineeringCalcError("param_conflict", "门架面积与单肢面积重复给出", {"param": "frame_equivalent_A_mm2"})
            A_frame = positive(params, "frame_equivalent_A_mm2")
        elif "frame_single_leg_area_mm2" in params:
            A_frame = 2.0 * positive(params, "frame_single_leg_area_mm2")
        else:
            raise EngineeringCalcError("pending_verification", "standard_mode 下门式架必须给 frame_equivalent_A_mm2 或 frame_single_leg_area_mm2（A=2A1，JGJ/T 128 5.1.11）", {"param": "frame_equivalent_A_mm2"})
        i_frame = positive(params, "frame_equivalent_i_mm")
        h0 = h_frame
        if h <= 30.0 + 1e-9:
            k_table = 1.13
        elif h <= 45.0 + 1e-9:
            k_table = 1.17
        elif h <= 60.0 + 1e-9:
            k_table = 1.22
        else:
            raise EngineeringCalcError("param_out_of_range", "门式作业脚手架搭设高度超过 60m（JGJ/T 128 表 5.2.4 上限）", {"param": "height_m"})
        lam_std = k_table * h0 * 1000.0 / i_frame
        grade_name = req_str(params, "grade") if "grade" in params else "Q235"
        if grade_name in ("Q235", "Q235B"):
            f_std, fy_std = 205.0, 235.0
        elif grade_name == "Q345":
            f_std, fy_std = 300.0, 345.0
        elif grade_name in ("Q355", "Q355B"):
            f_std, fy_std = 300.0, 355.0
        else:
            raise EngineeringCalcError("steel_grade_not_found", f"门架钢管牌号 {grade_name} 未支持", {"grade": grade_name})
        phi_src = "input"
        if "frame_phi" in params:
            phi_std = ranged(params, "frame_phi", 0.001, 1.0)
        else:
            phi_std = phi_stability(lam_std, fy_std)
            phi_src = "approx_b_curve_pending_table_B_0_6"
            pending.append("phi_frame_table_B_0_6_pending")
        gamma0 = opt_finite(params, "importance_factor", 1.0)
        if gamma0 <= 0:
            raise EngineeringCalcError("param_not_positive", "importance_factor 必须为正")
        n_layers = max(1, math.ceil(h / step - 1e-12))
        if "live_load_sum_kN" in params:
            sum_NQk = non_negative(params, "live_load_sum_kN")
        else:
            sum_NQk = q * la * lb * n_layers
        if "self_weight_per_m_kN_m" in params:
            ng_per_m = non_negative(params, "self_weight_per_m_kN_m")
        else:
            ng_per_m = 0.35 * n_layers / h
            pending.append("self_weight_0_35kN_per_layer_assumed")
        N_design = 1.2 * ng_per_m * h + 1.4 * sum_NQk
        Nk_design = ng_per_m * h + sum_NQk
        mu_z = opt_finite(params, "wind_height_factor", 1.0)
        mu_s = opt_finite(params, "wind_shape_factor", 1.3)
        if mu_z <= 0 or mu_s <= 0:
            raise EngineeringCalcError("param_not_positive", "wind_height_factor/wind_shape_factor 必须为正", {"param": "wind_height_factor" if mu_z <= 0 else "wind_shape_factor"})
        wk = wind_load_kPa(w0, mu_z, mu_s)
        tie_layout = str(params.get("tie_layout", "two_step_three_span")).strip()
        if tie_layout not in ("two_step_three_span", "three_step_three_span"):
            raise EngineeringCalcError("param_out_of_range", "tie_layout 须为 two_step_three_span/three_step_three_span", {"param": "tie_layout"})
        xi1 = 0.25 if tie_layout == "two_step_three_span" else 0.15
        l_span = positive(params, "frame_span_m") if "frame_span_m" in params else lb
        H1 = tie_h
        # wk kPa=kN/m², l/H m -> kN·m
        Mwk_kNm = 0.05 * xi1 * wk * l_span * H1 ** 2
        Mw_kNm = 1.4 * 0.6 * Mwk_kNm
        Mw_Nmm = Mw_kNm * 1e6
        if "frame_equivalent_W_mm3" in params:
            W_use = positive(params, "frame_equivalent_W_mm3")
        else:
            # 无 W 输入时用 I/(h0/2) 近似并明示待核；I = i^2 * A
            I_est = i_frame ** 2 * A_frame
            W_use = I_est / (h0 * 1000.0 / 2.0)
            pending.append("frame_W_from_I_over_h0_2_pending")
        sigma_axial = gamma0 * N_design * 1000.0 / (max(phi_std, 1e-9) * A_frame)
        sigma_wind = gamma0 * (N_design * 1000.0 / (max(phi_std, 1e-9) * A_frame) + Mw_Nmm / W_use)
        # 连墙件 5.3.1–5.3.4
        tie_la = positive(params, "tie_horizontal_spacing_m") if "tie_horizontal_spacing_m" in params else la
        Nlw_std = 1.4 * wk * tie_la * H1
        Nl_std = Nlw_std + 3.0
        tie_spec = str(params.get("tie_section_spec", "P48.3x3.6")).strip()
        try:
            tie_sec = get_section(tie_spec)
        except (KeyError, ValueError) as exc:
            raise EngineeringCalcError("section_not_found", f"连墙件管材查无此项: {tie_spec}", {"spec": tie_spec}) from exc
        A_tie = tie_sec["A_cm2"] * 100.0
        tie_len = positive(params, "tie_length_m") if "tie_length_m" in params else 1.0
        lam_tie = tie_len * 1000.0 / (tie_sec["ix_cm"] * 10.0)
        phi_tie = phi_stability(lam_tie, fy_std)
        sigma_tie = Nl_std * 1000.0 / A_tie
        sigma_tie_stab = Nl_std * 1000.0 / (max(phi_tie, 1e-9) * A_tie)
        A_base = positive(params, "base_area_m2") if "base_area_m2" in params else apad
        p_std = Nk_design / A_base
        checks += [
            check_le("门架立杆换算长细比(5.2.4)", lam_std, 210.0, "-"),
            check_le("门架稳定-无风(5.2.1-1)", sigma_axial, f_std, "MPa"),
            check_le("门架稳定-组合风(5.2.1-2)", sigma_wind, f_std, "MPa"),
            check_le("连墙件强度(5.3.1-1)", sigma_tie, 0.85 * f_std, "MPa"),
            check_le("连墙件稳定(5.3.1-2)", sigma_tie_stab, 0.85 * f_std, "MPa"),
            check_le("连墙件扣件抗滑(5.3.4, 8kN)", Nl_std, 8.0, "kN"),
            check_le("水平架挠度(GB55023 4.3.5)", defl, min(lb * 1000.0 / 150.0, 10.0), "mm"),
            check_le("门架立杆地基承载力(5.5)", p_std, fak, "kPa"),
        ]
        results.update({
            "k_height_table_5_2_4": k_table, "lambda_standard": lam_std,
            "phi_standard": phi_std, "phi_source": phi_src,
            "N_design_kN": N_design, "Nk_kN": Nk_design,
            "wk_kPa": wk, "Mwk_kNm": Mwk_kNm, "Mw_kNm": Mw_kNm,
            "sigma_axial_MPa": sigma_axial, "sigma_wind_MPa": sigma_wind,
            "Nlw_std_kN": Nlw_std, "Nl_std_kN": Nl_std,
            "sigma_tie_MPa": sigma_tie, "sigma_tie_stab_MPa": sigma_tie_stab,
            "pbase_standard_kPa": p_std, "f_standard_MPa": f_std,
            "frame_type": str(params.get("frame_type", "未注明")),
        })
        assumptions += [
            "standard_mode=True：按 JGJ/T 128-2019 5.2.1–5.2.5（门架稳定、N 组合、风弯矩、λ=k h0/i 与表 5.2.4 k）、5.3.1–5.3.4（连墙件）、5.5（地基）及 GB 55023-2022 4.3.5 计算。",
            f"门架 {str(params.get('frame_type','未注明'))}：h0={h0:g}m，k={k_table:g}，i={i_frame:g}mm，A=2A1={A_frame:g}mm²，λ={lam_std:.2f}，φ={phi_std:.4f}（{phi_src}）；γ0={gamma0:g}，f={f_std:g}MPa。",
            f"N=1.2×(自重 {ng_per_m:.3f}kN/m×{h:g}m)+1.4×ΣNQk({sum_NQk:.3f}kN)={N_design:.3f}kN；"
            f"wk={wk:.4f}kPa，Mwk=0.05ξ1 wk l H1²={Mwk_kNm:.5f}kN·m，Mw=1.4×0.6Mwk={Mw_kNm:.5f}kN·m；连墙件 Nl=Nlw+3.0={Nl_std:.3f}kN。",
        ]
    if standard_mode:
        pending.append("professional_review_required")
        record_check_groups(results, checks, assumptions, legacy_count, legacy_keys)
        results.setdefault("review_notes", []).append("legacy_checks_present_in_standard_mode_fail_closed_pending_review")
    results.update(review_fields(standard_mode, pending))
    return CalcResult(
        "safety.scaffold_portal", "safety", "门式钢管脚手架验算",
        ["JGJ/T 128-2019", "GB 55023-2022", "GB 50017-2017"],
        assumptions,
        dict(params), results, checks,
    )


# ---------------------------------------------------------------- C6-3 爬架
def climbing_scaffold(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "span_m", "chord_load_kN",
        "uniform_load_kN_per_m", "single_station_load_kN", "rated_capacity_kN",
        "uneven_factor", "through_bolt_spec", "wall_bolt_load_kN",
        "concrete_grade", "impact_load_kN", "fall_arrest_rated_kN",
        # S2 参数化/工况可选参数
        "working_condition", "pad_length_mm", "pad_width_mm", "wall_thickness_mm",
        "bolt_count", "bolt_shear_load_kN", "main_frame_calc_length_m",
        "manufacturer_data_verified", "fall_arrest_type",
        "upper_scaffold_axial_kN",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    L = positive(params, "span_m")
    P_chord = positive(params, "chord_load_kN")
    w = non_negative(params, "uniform_load_kN_per_m") if "uniform_load_kN_per_m" in params else 0.0
    Ptot = positive(params, "single_station_load_kN")
    rated = positive(params, "rated_capacity_kN")
    kdyn = _opt_positive(params, "uneven_factor", 1.1)
    bolt_spec = req_str(params, "through_bolt_spec")
    wall_load = positive(params, "wall_bolt_load_kN")
    conc_grade = params.get("concrete_grade", "C30")
    if not isinstance(conc_grade, str) or not conc_grade.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    impact = positive(params, "impact_load_kN")
    arrest_rated = positive(params, "fall_arrest_rated_kN")

    sec = _get_section(spec)
    try:
        bolt = get_tie_bolt(bolt_spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("tie_bolt_not_found", f"对拉螺栓查无此项: {bolt_spec}", {"spec": bolt_spec}) from exc
    fc_climb, ft_climb = _concrete_strength(conc_grade)
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    fy = _fy(grade_name)
    W = sec["Wx_cm3"] * 1e3
    I = sec["Ix_cm4"] * 1e4
    A = sec["A_cm2"] * 100.0
    E = 206000.0
    # 水平支承桁架弦杆：轴力 P_chord 与跨中弯矩取不利（弯矩由均布+集中）
    M = w * 1000.0 * L ** 2 / 8.0 + P_chord * 1000.0 * L / 4.0
    sig = M * 1000.0 / W
    defl = 5.0 * (w) * (L * 1000.0) ** 4 / (384.0 * E * I) + P_chord * 1000.0 * (L * 1000.0) ** 3 / (48.0 * E * I)
    # 立杆稳定：按弦杆轴向分量 P_chord 估算（计算长度取桁架跨度筛查）
    ix_cm_c, iy_cm_c = _sec_iy_min(sec, spec)
    lam = L * 1000.0 / (min(ix_cm_c, iy_cm_c) * 10.0)
    lam_lim = 150.0
    phi = phi_stability(lam, fy)
    Ncap = phi * A * f / 1000.0
    util_station = Ptot * kdyn / rated
    bv = bolt.get("tensile_design_N")
    if isinstance(bv, bool) or not isinstance(bv, (int, float)) or not math.isfinite(float(bv)) or float(bv) <= 0:
        raise EngineeringCalcError("tie_bolt_not_found", f"穿墙螺栓 {bolt_spec} 缺少有效 tensile_design_N", {"spec": bolt_spec})
    bolt_cap = float(bv) / 1000.0
    # 混凝土承压：承压面积参数化（默认 100x100mm 为 legacy 筛查假设）
    pad_l = opt_finite(params, "pad_length_mm", 100.0)
    pad_w = opt_finite(params, "pad_width_mm", 100.0)
    if pad_l <= 0 or pad_w <= 0:
        raise EngineeringCalcError("param_not_positive", "pad_length_mm/pad_width_mm 必须为正")
    p_conc = wall_load * 1000.0 / (pad_l * pad_w)
    fc = fc_climb
    checks = [
        check_le("水平支承桁架弦杆抗弯强度", sig, f, "MPa"),
        check_le("水平支承桁架挠度", defl, L * 1000.0 / 250.0, "mm"),
        check_le("竖向主框架立杆长细比", lam, lam_lim, "-"),
        check_le("竖向主框架轴压稳定(kN)", P_chord, Ncap, "kN"),
        check_le("提升工况单机位荷载利用率", util_station, 0.80, "-"),
        check_le("附墙支座穿墙螺栓抗拉(kN)", wall_load / 2.0, bolt_cap, "kN"),
        check_le("混凝土承压(MPa)", p_conc, 0.6 * fc, "MPa"),
        check_le("防坠落装置冲击载荷(kN)", impact, arrest_rated, "kN"),
    ]
    results = {"M_Nm": M, "sigma_MPa": sig, "deflection_mm": defl, "lambda": lam, "phi": phi,
               "Ncap_kN": Ncap, "util_station": util_station, "bolt_cap_kN": bolt_cap,
               "p_conc_MPa": p_conc, "pad_area_mm2": pad_l * pad_w}
    assumptions = [
        f"型钢 {spec} {grade_name}；单机位荷载计入不均匀系数 ×{kdyn:g}（legacy 默认 1.1），利用率限值 0.80；"
        "立杆稳定按桁架跨度计算长度筛查；正式设计须按 JGJ 202 逐工况复核并具备制造商额定值。",
    ]
    pending: list[str] = []
    # ---- S2：工况、附墙支座与 4.3.6/4.3.7/4.3.12 参数化校核（始终附加，不改变 legacy 结果键）----
    cond = req_enum(params, "working_condition", {"use", "lift", "fall", "stop"}, "use").lower()
    gamma2 = {"use": 1.3, "stop": 1.3, "lift": 2.0, "fall": 2.0}[cond]
    gamma3_bracket = 2.0  # JGJ 202 4.1.8/4.3.5 附墙支座冲击系数
    n_bolt = req_int(params, "bolt_count", 1, 64) if "bolt_count" in params else 2
    # 从 M20 等规格取公称直径（mm）
    import re as _re
    m_d = _re.search(r"[Mm](\d+(?:\.\d+)?)", bolt_spec)
    if m_d is None:
        m_d = _re.search(r"^(\d+(?:\.\d+)?)$", bolt_spec.strip())
    if m_d is None:
        raise EngineeringCalcError("param_out_of_range", f"through_bolt_spec 无法解析公称直径（如 M20）: {bolt_spec!r}", {"param": "through_bolt_spec"})
    bolt_d_mm = float(m_d.group(1))
    if not math.isfinite(bolt_d_mm) or bolt_d_mm <= 0:
        raise EngineeringCalcError("param_out_of_range", "through_bolt_spec 公称直径必须为正有限数", {"param": "through_bolt_spec"})
    wall_thk = opt_finite(params, "wall_thickness_mm", 200.0)
    if wall_thk <= 0:
        raise EngineeringCalcError("param_not_positive", "wall_thickness_mm 必须为正")
    # 使用/升降工况单机位荷载（4.1.7/4.3.12）
    util_use = Ptot * 1.3 / rated
    util_lift = Ptot * 2.0 / rated
    # 附墙支座穿墙螺栓抗拉（4.3.5：每支座承担全荷载×2，n_bolt 根均分）
    Nt_bracket = wall_load * gamma3_bracket / n_bolt
    util_bolt_bracket = Nt_bracket / bolt_cap
    # 4.3.7 混凝土局部承压：Nv ≤ 1.35 βb βl fc b d
    beta_b, beta_l = 0.39, 1.73
    Nv_conc = (positive(params, "bolt_shear_load_kN") / n_bolt) if "bolt_shear_load_kN" in params else (wall_load / n_bolt)
    N_conc_cap = 1.35 * beta_b * beta_l * fc * wall_thk * bolt_d_mm / 1000.0
    # 主框架压杆计算长度（4.2.5 竖向主桁架压杆 λ≤150）
    L_main = positive(params, "main_frame_calc_length_m") if "main_frame_calc_length_m" in params else L
    lam_main = L_main * 1000.0 / (min(ix_cm_c, iy_cm_c) * 10.0)
    checks += [
        check_le("使用工况单机位荷载(γ2=1.3, JGJ202 4.1.7)", util_use, 1.0, "-"),
        check_le("升降工况单机位荷载(γ2=2.0, JGJ202 4.1.7/4.3.12)", util_lift, 1.0, "-"),
        check_le("附墙支座穿墙螺栓抗拉(冲击2.0, JGJ202 4.1.8/4.3.5)", util_bolt_bracket, 1.0, "-"),
        check_le("穿墙螺栓孔混凝土承压(JGJ202 4.3.7, kN)", Nv_conc, N_conc_cap, "kN"),
        check_le("竖向主桁架压杆长细比(JGJ202 4.2.5 λ≤150)", lam_main, 150.0, "-"),
    ]
    if "bolt_shear_load_kN" in params:
        if bolt.get("effective_area_mm2") is None:
            pending.append("bolt_effective_area_missing_assumed_gross")
            As_b = math.pi * bolt_d_mm ** 2 / 4.0
        else:
            As_b = bolt.get("effective_area_mm2")
            if isinstance(As_b, bool) or not isinstance(As_b, (int, float)) or not math.isfinite(float(As_b)) or float(As_b) <= 0:
                raise EngineeringCalcError("tie_bolt_not_found", "穿墙螺栓有效面积 effective_area_mm2 非正/非有限", {"spec": bolt_spec})
        Nvb = As_b * 140.0 / 1000.0
        Nt_b = wall_load * gamma3_bracket / n_bolt
        Nv_b = positive(params, "bolt_shear_load_kN") / n_bolt
        util_comb = (Nt_b / bolt_cap) ** 2 + (Nv_b / Nvb) ** 2
        checks.append(check_le("穿墙螺栓拉剪复合(JGJ202 4.3.6)", util_comb, 1.0, "-"))
        results["bolt_shear_util"] = util_comb
    else:
        pending.append("bolt_shear_load_missing")
    if "upper_scaffold_axial_kN" in params:
        N_up = non_negative(params, "upper_scaffold_axial_kN")
        checks.append(check_le("上部扣件架立杆附加安全系数γ1=1.43(JGJ202 4.1.6)", 1.43 * N_up, Ncap, "kN"))
    manuf_ok = req_bool(params, "manufacturer_data_verified", False)
    if not manuf_ok:
        pending.append("manufacturer_rated_and_construction_data_missing")
    if "fall_arrest_type" in params and (not isinstance(params["fall_arrest_type"], str) or not params["fall_arrest_type"].strip()):
        raise EngineeringCalcError("invalid_param", "fall_arrest_type 若提供须为非空字符串", {"param": "fall_arrest_type"})
    if cond in ("lift", "fall") and not params.get("fall_arrest_type"):
        pending.append("fall_arrest_type_missing")
    results.update({
        "working_condition": cond, "gamma2": gamma2, "gamma3_bracket": gamma3_bracket,
        "util_use_condition": util_use, "util_lift_condition": util_lift,
        "Nt_bracket_per_bolt_kN": Nt_bracket, "Nv_conc_kN": Nv_conc,
        "N_conc_cap_kN": N_conc_cap, "wall_thickness_mm": wall_thk, "bolt_diameter_mm": bolt_d_mm,
        "main_frame_calc_length_m": L_main, "lambda_main_frame": lam_main,
        "manufacturer_data_verified": manuf_ok,
        "final_conclusion_allowed": False,
        "fall_arrest_type": str(params.get("fall_arrest_type", "未注明")),
    })
    results.update(review_fields(True, pending + ["professional_review_required"]))
    results["final_conclusion_allowed"] = False
    return CalcResult(
        "safety.climbing_scaffold", "safety", "附着式升降脚手架验算",
        ["JGJ 202-2010", "GB 55023-2022", "GB 50017-2017"],
        assumptions + [
            f"S2 工况口径：工况 {cond}，γ2={gamma2:g}、附墙支座冲击系数 γ3={gamma3_bracket:g}；每支座承担全机位荷载×{gamma3_bracket:g} 并按 {n_bolt} 根螺栓均分；"
            f"穿墙螺栓 M{bolt_d_mm:g}×{n_bolt}、墙厚 {wall_thk:g}mm，bolt_shear_load_kN 为支座总剪力、按 n_bolt 均分到单栓后与局部承压/拉剪复合；混凝土局部承压按 JGJ 202 4.3.7："
            f"Nv≤1.35×0.39×1.73×fc×b×d={N_conc_cap:.3f}kN；未提供制造商额定值/型式检验/构造资料时不得作最终合格结论。",
        ],
        dict(params), results,
        checks,
    )


# ---------------------------------------------------------------- C6-4 吊篮
def suspended_basket(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "front_beam_length_m",
        "counterweight_kg", "counterweight_centroid_m", "suspension_load_kN",
        "rope_diameter_mm", "hoist_rated_kN", "load_kN_per_m", "rear_beam_length_m",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    L = positive(params, "front_beam_length_m")
    Lr = _opt_positive(params, "rear_beam_length_m", 1.5)
    Gp = positive(params, "counterweight_kg") * 9.81 / 1000.0  # kN
    b = positive(params, "counterweight_centroid_m")
    Fk = positive(params, "suspension_load_kN")
    # 悬挂机构前梁外伸 a 取前梁长，倾覆力矩 Fk*a
    a = L
    d_rope = positive(params, "rope_diameter_mm")
    hoist_rated = positive(params, "hoist_rated_kN")
    w = positive(params, "load_kN_per_m")

    sec = _get_section(spec)
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    W = sec["Wx_cm3"] * 1e3
    I = sec["Ix_cm4"] * 1e4
    E = 206000.0
    # 前梁：悬挂点集中力 Fk 位于自由端 + 线荷载 w 均布；弯矩 Fk*L + w*L^2/2，挠度集中项+均布项
    M = Fk * 1000.0 * L + w * 1000.0 * L ** 2 / 2.0
    sig = M * 1000.0 / W
    defl_tip = Fk * 1000.0 * (L * 1000.0) ** 3 / (3.0 * E * I)
    defl_uniform = w * (L * 1000.0) ** 4 / (8.0 * E * I)
    defl = defl_tip + defl_uniform
    K_ot = Gp * b / (Fk * a) if Fk * a > 0 else 0.0
    rope = _get_rope(d_rope)
    Fb = rope["breaking_force_kN"]
    Ks = Fb / Fk if Fk > 0 else 0.0
    checks = [
        check_le("前梁抗弯强度", sig, f, "MPa"),
        check_le("前梁挠度", defl, L * 1000.0 / 250.0, "mm"),
        check_ge("抗倾覆安全系数", K_ot, 2.0, "-"),
        check_ge("钢丝绳安全系数", Ks, 9.0, "-"),
        check_le("提升机额定载荷(kN)", Fk, hoist_rated, "kN"),
        check_ge("后梁长度/前伸长度比", Lr / L, 1.0, "-"),
    ]
    return CalcResult(
        "safety.suspended_basket", "safety", "高处作业吊篮验算",
        ["GB/T 19155-2017", "GB 55023-2022", "GB 50017-2017"],
        [f"型钢 {spec} {grade_name}，前梁 {L}m、后梁 {Lr}m；抗倾覆 K=Gp*b/(Fk*a)≥2.0，钢丝绳安全系数≥9.0（GB/T 19155 筛查口径）；"
         "前梁弯矩按悬挂点集中力悬臂模型，正式设计须含配重滑动与结构连接复核。"],
        dict(params),
        {"M_Nm": M, "sigma_MPa": sig, "deflection_mm": defl, "K_ot": K_ot, "Ks": Ks,
         "Gp_kN": Gp, "rope_Fb_kN": Fb, **review_fields(False)},
        checks,
    )


# ---------------------------------------------------------------- C6-5 卸料平台
def unloading_platform(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "grade", "thickness_mm", "cantilever_length_m",
        "anchor_length_m", "platform_load_kN_per_m2", "platform_width_m",
        "sub_beam_spacing_m", "sub_beam_load_kN_per_m", "rope_diameter_mm",
        "rope_angle_deg", "ring_diameter_mm", "ring_load_kN",
        "anchor_diameter_mm", "anchor_load_kN",
    })
    spec = req_str(params, "section_spec")
    grade_name = params.get("grade", "Q235B")
    if not isinstance(grade_name, str) or not grade_name.strip():
        raise EngineeringCalcError("missing_param", "grade 必须为非空字符串", {"param": "grade"})
    thick = opt_finite(params, "thickness_mm", 16.0)
    if thick <= 0:
        raise EngineeringCalcError("param_not_positive", "thickness_mm 必须为正", {"param": "thickness_mm"})
    L = positive(params, "cantilever_length_m")
    La = positive(params, "anchor_length_m")
    q = positive(params, "platform_load_kN_per_m2")
    width = positive(params, "platform_width_m")
    s_sub = positive(params, "sub_beam_spacing_m")
    w_sub = positive(params, "sub_beam_load_kN_per_m")
    d_rope = positive(params, "rope_diameter_mm")
    ang = ranged(params, "rope_angle_deg", 1, 89)
    d_ring = positive(params, "ring_diameter_mm")
    ring_load = positive(params, "ring_load_kN")
    d_anchor = positive(params, "anchor_diameter_mm") if "anchor_diameter_mm" in params else 20.0
    anchor_load = positive(params, "anchor_load_kN") if "anchor_load_kN" in params else 0.0

    sec = _get_section(spec)
    grade = _get_grade(grade_name, thick)
    f = grade["f_MPa"]
    fv = positive(grade, "fv_MPa")
    W = sec["Wx_cm3"] * 1e3
    I = sec["Ix_cm4"] * 1e4
    E = 206000.0
    # 主梁线荷载：面荷载 q × 平台半宽（单根主梁承荷宽度取半宽口径）
    w_main = q * width / 2.0  # kN/m
    M_main = w_main * 1000.0 * L ** 2 / 2.0
    sig_main = M_main * 1000.0 / W
    V_main = w_main * 1000.0 * L
    Aw = sec["h_mm"] * sec["tw_mm"]
    tau_main = V_main / Aw
    # 悬臂挠度：线荷载 kN/m 数值等于 N/mm，分母不得再除 1000（wL^4/8EI）
    defl_main = w_main * (L * 1000.0) ** 4 / (8.0 * E * I) if L > 0 else 0.0
    # 次梁校核：给定线荷载 w_sub、跨度取主梁间距近似用平台宽
    M_sub = w_sub * 1000.0 * width ** 2 / 8.0
    # 次梁用同规格型钢筛查（次梁规格与主梁相同输入口径，假设声明）
    sig_sub = M_sub * 1000.0 / W
    theta = math.radians(ang)
    # 斜拉绳拉力：平台总竖向力（主梁线荷载×L 的两根主梁分担，单根绳按一侧主梁尾端平衡）
    T = (w_main * L / 2.0) / math.sin(theta)
    rope = _get_rope(d_rope)
    Fb = rope["breaking_force_kN"]
    Ks = Fb / T if T > 0 else 0.0
    # 吊环（拉环）抗拉：校核项按 65 MPa 上限（锚环承载按 50 MPa 口径，legacy 分项）
    A_ring = 2.0 * math.pi * d_ring ** 2 / 4.0
    sig_ring = ring_load * 1000.0 / A_ring
    # 锚固端抗拔：杠杆上拔力 M_main/La 与锚环容量（双肢 Φd_anchor, 50 MPa）对比
    N_pull = M_main / La / 1000.0  # kN
    A_anchor = 2.0 * math.pi * d_anchor ** 2 / 4.0
    cap_anchor = A_anchor * 50.0 / 1000.0
    use_pull = max(anchor_load, N_pull)
    if cap_anchor <= 0:
        raise EngineeringCalcError("non_positive_capacity", "锚环承载力非正，无法计算利用率（fail-closed）", {"param": "anchor_diameter_mm"})
    util_anchor = use_pull / cap_anchor
    checks = [
        check_le("次梁抗弯强度", sig_sub, f, "MPa"),
        check_le("主梁抗弯强度", sig_main, f, "MPa"),
        check_le("主梁腹板抗剪强度", tau_main, fv, "MPa"),
        check_le("主梁挠度", defl_main, L * 1000.0 / 250.0, "mm"),
        check_ge("钢丝绳安全系数", Ks, 8.0, "-"),
        check_le("吊环抗拉强度", sig_ring, 65.0, "MPa"),
        check_le("锚固端抗拔利用率", util_anchor, 1.0, "-"),
    ]
    return CalcResult(
        "safety.unloading_platform", "safety", "悬挑式型钢卸料平台验算",
        ["JGJ 80-2016", "GB 50017-2017", "GB/T 20118"],
        [f"主/次梁型钢 {spec} {grade_name}；主梁线荷载 = 面荷载 {q}kPa × 平台半宽 {width/2:.3f}m（次梁间距 {s_sub}m 仅作次梁间距构造口径，不再低估主梁荷载）；"
         "钢丝绳安全系数≥8.0，吊环抗拉校核上限 65 MPa（锚环按 50 MPa 口径），锚固上拔力 = M/La 杠杆口径。正式设计须按 JGJ 80 复核斜拉角度与预埋。"],
        dict(params),
        {"w_main_kN_m": w_main, "M_main_Nm": M_main, "sigma_main_MPa": sig_main,
         "tau_main_MPa": tau_main, "deflection_mm": defl_main, "sigma_sub_MPa": sig_sub,
         "rope_T_kN": T, "rope_Ks": Ks, "sigma_ring_MPa": sig_ring, "N_pull_kN": N_pull,
         "anchor_cap_kN": cap_anchor, "anchor_demand_kN": use_pull, **review_fields(False)},
        checks,
    )


__all__ = [
    "scaffold_bowl",
    "scaffold_portal",
    "climbing_scaffold",
    "suspended_basket",
    "unloading_platform",
]
