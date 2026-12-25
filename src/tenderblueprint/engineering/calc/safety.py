"""施工安全与临时结构计算（C3-1，JGJ 130/231/162、GB 50496 等）。

公式均为可手算的规范筛查模型（假设中逐项声明适用边界）；
稳定系数采用 GB 50017 b 类曲线近似，正式设计须按规范表格复核。
"""
from __future__ import annotations

import math

from ..materials import get_section, get_wire_rope, get_steel_grade, get_tie_bolt
from .base import CalcResult, EngineeringCalcError, check_ge, check_le, non_negative, opt_finite, phi_stability, positive, ranged, reject_unknown, req_finite, req_str, ratio_or_fail
from .safety_standard import min_live_load_kPa, phi_jgj231_q355, record_check_groups, review_fields, wind_load_kPa


def _phi(lam: float, fy_MPa: float = 235.0) -> float:
    return phi_stability(lam, fy_MPa)


def _section(spec: str) -> dict:
    try:
        return get_section(spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("section_not_found", f"型钢/管材规格查无此项: {spec}", {"spec": spec}) from exc


def _rope(d_mm: float) -> dict:
    try:
        return get_wire_rope(d_mm)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("wire_rope_not_found", f"钢丝绳查无此项: {d_mm}mm", {"diameter_mm": d_mm}) from exc


def _bolt(spec: str) -> dict:
    try:
        return get_tie_bolt(spec)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("tie_bolt_not_found", f"对拉螺栓查无此项: {spec}", {"spec": spec}) from exc


def _grade(name: str, thick: float) -> dict:
    try:
        return get_steel_grade(name, thick)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号/厚度查无此项: {name}/{thick}", {"grade": name}) from exc


def scaffold_fastener(params: dict) -> CalcResult:
    reject_unknown(params, {
        "height_m", "step_m", "longitudinal_spacing_m", "transverse_spacing_m", "tube_spec",
        "tie_spacing_m", "vertical_load_kN_per_m2", "wind_pressure_kPa", "foundation_capacity_kPa",
        "gk_kN_per_m",
        # S2 标准口径可选参数（不改变 legacy 默认结果）
        "standard_mode", "tie_layout", "tie_horizontal_spacing_m", "wind_height_factor",
        "wind_shape_factor", "usage", "operate_layers", "base_area_m2", "steel_grade",
        "tie_section_spec", "tie_length_m", "slab_reaction_limit_kN",
    })
    h = positive(params, "height_m"); step = positive(params, "step_m")
    la = positive(params, "longitudinal_spacing_m"); lb = positive(params, "transverse_spacing_m")
    spec = req_str(params, "tube_spec")
    q = positive(params, "vertical_load_kN_per_m2")
    w0 = opt_finite(params, "wind_pressure_kPa", 0.3)
    if w0 < 0:
        raise EngineeringCalcError("param_negative", "wind_pressure_kPa 不得为负")
    gk = opt_finite(params, "gk_kN_per_m", 0.35)
    if gk < 0:
        raise EngineeringCalcError("param_negative", "gk_kN_per_m 不得为负")
    tie_h = opt_finite(params, "tie_spacing_m", 2 * step)
    if tie_h <= 0:
        raise EngineeringCalcError("param_not_positive", "tie_spacing_m 必须为正")
    slab_support = "slab_reaction_limit_kN" in params
    if slab_support and ("foundation_capacity_kPa" in params or params.get("standard_mode") is not True):
        raise EngineeringCalcError("invalid_param", "楼板支承仅用于标准模式，须移除地基承载参数")
    slab_limit = positive(params, "slab_reaction_limit_kN") if slab_support else None
    fak = positive(params, "foundation_capacity_kPa") if "foundation_capacity_kPa" in params else 120.0
    standard_mode = params.get("standard_mode", False)
    if not isinstance(standard_mode, bool):
        raise EngineeringCalcError("invalid_param", "standard_mode 必须为 bool", {"param": "standard_mode"})
    operate_layers_raw = params.get("operate_layers", 2)
    if isinstance(operate_layers_raw, bool) or not isinstance(operate_layers_raw, (int, float)) or not math.isfinite(float(operate_layers_raw)) or int(float(operate_layers_raw)) != float(operate_layers_raw) or int(float(operate_layers_raw)) < 1:
        raise EngineeringCalcError("param_out_of_range", "operate_layers 须为 ≥1 整数", {"param": "operate_layers"})
    operate_layers = int(float(operate_layers_raw))
    sec = _section(spec)
    A = sec["A_cm2"] * 100; I = sec["Ix_cm4"] * 1e4; W = sec["Wx_cm3"] * 1e3
    E = 206000.0; f = 205.0
    # 量纲分离：小横杆线荷载 w1 = q(面荷载)*la(纵距) + gk(线荷载,单位荷载已含间距口径)；
    # 作业层活载按同时作业层数（默认 2 层，JGJ 130 构造口径），结构自重按全高累计。
    w1_Nm = (q * la * operate_layers + gk) * 1000  # N/m 小横杆均布
    M1 = w1_Nm * lb ** 2 / 8  # N·m
    sig1 = M1 * 1000 / W  # N·mm / mm3 = MPa
    w_Nmm = w1_Nm / 1000.0; Lmm = lb * 1000
    defl1 = 5 * w_Nmm * Lmm ** 4 / (384 * E * I)
    levels = math.ceil(h / step)
    # 立杆轴力：上部作业层活载按同时作业层经双排分摊 + 全高自重累计（0.4kN/层近似）
    N = (q * la * lb * operate_layers / 2 + 0.4 * levels + gk * levels * la) * 1000
    lam = (step * 1000) / (sec["ix_cm"] * 10) * 1.7
    phi = _phi(lam, 235.0)
    Ncap = phi * A * f
    Nlw = w0 * 1000 * tie_h * la * 1.5 / 1000  # kN 风荷载连墙件轴力
    Rw = Nlw + 3.0  # JGJ 130: Nlw+3.0 <= 8.0 kN（扣件抗滑移口径）
    pbase = N / 1000 / 0.15
    checks = [
        check_le("小横杆抗弯强度", sig1, f, "MPa"),
        check_le("小横杆挠度", defl1, lb_m_limit(lb), "mm"),
        check_le("立杆长细比", lam, 210, "-"),
        check_le("立杆稳定承载力(N)", N, Ncap, "N"),
        check_le("连墙件轴力Nlw+3(kN)", Rw, 8.0, "kN"),
        check_le("楼板支点作用", N / 1000, slab_limit, "kN") if slab_support else check_le("地基承载力(kPa)", pbase, fak, "kPa"),
    ]
    results = {"M_small_Nm": M1, "sigma_small_MPa": sig1, "deflection_small_mm": defl1,
               "N_kN": N / 1000, "lambda": lam, "phi": phi, "Ncap_kN": Ncap / 1000,
               "tie_kN": Rw, "pbase_kPa": pbase}
    assumptions = [
        "legacy 筛查路径：简支小横杆模型；立杆稳定系数近似 b 类曲线筛查；未计风组合、分项系数与 μ 表；正式设计须启用 standard_mode 并查规范表格。",
        f"管材 {spec} A={sec['A_cm2']}cm2 Wx={sec['Wx_cm3']}cm3 ix={sec['ix_cm']}cm。",
    ]
    pending: list[str] = []
    legacy_count = len(checks)
    legacy_keys = tuple(results)
    if not standard_mode:
        pending.append("standard_mode_not_enabled")
    else:
        # ---- JGJ 130-2011 严格口径（5.2.1/5.2.2、5.2.6–5.2.9、5.2.12–5.2.15、5.5.1）----
        tl_raw = params.get("tie_layout", "two_step_three_span")
        if not isinstance(tl_raw, str):
            raise EngineeringCalcError("invalid_param", "tie_layout 必须为字符串", {"param": "tie_layout"})
        tie_layout = tl_raw.strip()
        if tie_layout in ("二步三跨",):
            tie_layout = "two_step_three_span"
        if tie_layout in ("三步三跨",):
            tie_layout = "three_step_three_span"
        if tie_layout not in ("two_step_three_span", "three_step_three_span"):
            raise EngineeringCalcError("param_out_of_range", "tie_layout 须为 two_step_three_span/three_step_three_span", {"param": "tie_layout"})
        max_tie_steps = 2.0 if tie_layout == "two_step_three_span" else 3.0
        if tie_h > max_tie_steps * step + 1e-9:
            raise EngineeringCalcError("param_out_of_range", f"tie_spacing_m 超出所选 tie_layout 允许值（≤{max_tie_steps:g}×step）", {"param": "tie_spacing_m"})
        if lb <= 1.05 + 1e-12:
            mu = 1.50 if tie_layout == "two_step_three_span" else 1.70
        elif lb <= 1.30 + 1e-12:
            mu = 1.55 if tie_layout == "two_step_three_span" else 1.75
        elif lb <= 1.55 + 1e-12:
            mu = 1.60 if tie_layout == "two_step_three_span" else 1.80
        else:
            raise EngineeringCalcError("param_out_of_range", "JGJ 130 表 5.2.8 双排架立杆横距仅列至 1.55m，超出须专项复核", {"param": "transverse_spacing_m"})
        mu_z = opt_finite(params, "wind_height_factor", 1.0)
        mu_s = opt_finite(params, "wind_shape_factor", 1.3)
        if mu_z <= 0 or mu_s <= 0:
            raise EngineeringCalcError("param_not_positive", "风压高度/体型系数必须为正")
        if "wind_height_factor" not in params or "wind_shape_factor" not in params:
            pending.append("wind_mu_z_mu_s_default_pending")
        wk = wind_load_kPa(w0, mu_z, mu_s)
        usage = params.get("usage")
        min_live = min_live_load_kPa(usage)
        if usage is not None and min_live is None:
            raise EngineeringCalcError("param_out_of_range", "usage 须为 masonry/other_structure/decoration/protection 或其规范别名", {"param": "usage"})
        if min_live is not None and q < min_live - 1e-9:
            raise EngineeringCalcError("param_out_of_range", f"{usage} 施工荷载 {q:g} kN/m² 低于 GB 55023-2022 表 4.2.4-1 下限 {min_live:g} kN/m²", {"param": "vertical_load_kN_per_m2"})
        if operate_layers >= 2 and q * operate_layers < 5.0 - 1e-9:
            raise EngineeringCalcError("param_out_of_range", "GB 55023-2022 4.2.4：2 层及以上同时作业时施工荷载标准值总和不应小于 5.0 kN/m²", {"param": "vertical_load_kN_per_m2"})
        grade_raw = params.get("steel_grade", "Q235")
        if not isinstance(grade_raw, str):
            raise EngineeringCalcError("invalid_param", "steel_grade 必须为字符串", {"param": "steel_grade"})
        grade_name = grade_raw.strip()
        if grade_name in ("Q355", "Q355B"):
            f_scaffold, fy_scaffold = 300.0, 355.0
        elif grade_name in ("Q345", "Q345B"):
            f_scaffold, fy_scaffold = 300.0, 345.0
        elif grade_name in ("Q235", "Q235B"):
            f_scaffold, fy_scaffold = 205.0, 235.0
        else:
            raise EngineeringCalcError("steel_grade_not_found", f"脚手架钢管牌号 {grade_name} 未支持", {"grade": grade_name})
        NGk = 0.4 * levels + gk * levels * la  # kN（结构/附件自重标准值近似，legacy 口径）
        NQk = q * la * lb * operate_layers / 2.0
        grade = 1 if h > 40 else 2
        gamma_auto = 1.1 if grade == 1 else 1.0
        results.update(auto_safety_grade=grade, auto_importance_factor=gamma_auto)
        assumptions.append(f"随包手册第 86 页全国扣件架自动判级，{h:g} m 对应 {grade} 级，重要性系数 {gamma_auto:g}。手动改级和系数施加位置待核，未改写原组合。")
        N_no_wind = 1.2 * NGk + 1.4 * NQk
        N_wind = 1.2 * NGk + 0.9 * 1.4 * NQk
        l0_m = 1.155 * mu * step
        lam_s = l0_m * 1000.0 / (sec["ix_cm"] * 10.0)
        phi_s = phi_stability(lam_s, fy_scaffold)
        pending.append("phi_gb50017_appendix_d_table_pending")
        # JGJ 130-2011 5.2.9：Mw=0.9×1.4·wk·la·h²/10，h 为步距（计算立杆段）
        Mw_kNm = 0.9 * 1.4 * wk * la * step ** 2 / 10.0
        Mw_Nmm = Mw_kNm * 1e6
        phi_safe = max(phi_s, 1e-9)
        sigma_stab_no_wind = N_no_wind * 1000.0 / (phi_safe * A)
        sigma_stab_wind = N_wind * 1000.0 / (phi_safe * A) + Mw_Nmm / W
        # 水平杆设计弯矩（5.2.1/5.2.2）
        Mg_kNm = gk * lb ** 2 / 8.0
        Mq_kNm = q * la * operate_layers * lb ** 2 / 8.0
        M_design_kNm = 1.2 * Mg_kNm + 1.4 * Mq_kNm
        sigma_h_design = M_design_kNm * 1e6 / W
        # 连墙件 5.2.12–5.2.15
        tie_la = positive(params, "tie_horizontal_spacing_m") if "tie_horizontal_spacing_m" in params else la
        for field in ("tie_horizontal_spacing_m", "base_area_m2", "foundation_capacity_kPa", "tie_length_m", "tie_section_spec"):
            if field not in params and not (slab_support and field == "foundation_capacity_kPa"):
                pending.append(f"{field}_default_pending")
        Aw = tie_h * tie_la
        Nlw_std = 1.4 * wk * Aw
        Nl_std = Nlw_std + 3.0
        tie_spec_raw = params.get("tie_section_spec", "P48.3x3.6")
        if not isinstance(tie_spec_raw, str):
            raise EngineeringCalcError("invalid_param", "tie_section_spec 必须为字符串", {"param": "tie_section_spec"})
        tie_spec = tie_spec_raw.strip()
        tie_sec = _section(tie_spec)
        A_tie = tie_sec["A_cm2"] * 100.0
        tie_len = positive(params, "tie_length_m") if "tie_length_m" in params else 1.0
        lam_tie = tie_len * 1000.0 / (tie_sec["ix_cm"] * 10.0)
        phi_tie = phi_stability(lam_tie, fy_scaffold)
        sigma_tie = Nl_std * 1000.0 / A_tie
        sigma_tie_stab = Nl_std * 1000.0 / (max(phi_tie, 1e-9) * A_tie)
        # 地基 5.5.1（标准组合）
        A_base = positive(params, "base_area_m2") if "base_area_m2" in params else 0.15
        Nk_base = NGk + NQk
        p_std = Nk_base / A_base
        checks += [
            check_le("立杆稳定-无风(JGJ130 5.2.6-1)", sigma_stab_no_wind, f_scaffold, "MPa"),
            check_le("立杆稳定-组合风(JGJ130 5.2.6-2)", sigma_stab_wind, f_scaffold, "MPa"),
            check_le("水平杆设计弯矩(JGJ130 5.2.1/5.2.2)", sigma_h_design, f_scaffold, "MPa"),
            check_le("水平杆挠度(GB55023 4.3.5)", defl1, min(lb * 1000.0 / 150.0, 10.0), "mm"),
            check_le("连墙件强度(JGJ130 5.2.12-1)", sigma_tie, 0.85 * f_scaffold, "MPa"),
            check_le("连墙件稳定(JGJ130 5.2.12-2)", sigma_tie_stab, 0.85 * f_scaffold, "MPa"),
            check_le("连墙件扣件抗滑(JGJ130 5.2.15)", Nl_std, 8.0, "kN"),
            check_le("连墙件竖向间距≤3步(GB55023 4.4.6)", tie_h, 3.0 * step, "m"),
            check_le("连墙件水平间距≤3跨(GB55023 4.4.6)", tie_la, 3.0 * la, "m"),
            check_le("楼板支点标准反力", Nk_base, slab_limit, "kN") if slab_support else
            check_le("立杆地基承载力标准组合(JGJ130 5.5.1)", p_std, fak, "kPa"),
        ]
        results.update({
            "wk_kPa": wk, "mu_calc_length": mu, "l0_m": l0_m,
            "lambda_standard": lam_s, "phi_standard": phi_s,
            "N_no_wind_kN": N_no_wind, "N_wind_kN": N_wind, "Mw_kNm": Mw_kNm,
            "sigma_stab_no_wind_MPa": sigma_stab_no_wind,
            "sigma_stab_wind_MPa": sigma_stab_wind,
            "M_design_kNm": M_design_kNm, "sigma_h_design_MPa": sigma_h_design,
            "Nlw_std_kN": Nlw_std, "Nl_std_kN": Nl_std,
            "sigma_tie_MPa": sigma_tie, "sigma_tie_stab_MPa": sigma_tie_stab,
            "tie_la_m": tie_la, "Aw_m2": Aw, "pbase_standard_kPa": p_std,
        })
        assumptions += [
            "standard_mode=True：按 JGJ 130-2011 5.2.1/5.2.2（M=1.2MGk+1.4MQk）、5.2.6–5.2.9（立杆稳定组合风、N 组合、l0=kμh、Mw）、5.2.12–5.2.15（连墙件强度/稳定/扣件抗滑）、5.5.1（地基标准组合）及 GB 55023-2022 4.2.4/4.3.5/4.4.6 计算。",
            f"风荷载 wk=μz·μs·w0={mu_z:g}×{mu_s:g}×{w0:g}={wk:.4f}kPa；l0=1.155×{mu:g}×{step:g}={l0_m:.4f}m；φ 采用 GB 50017 b 类近似（查表待核）；"
            "连墙件按 Nl=1.4wkAw+3.0kN，0.85f 强度/稳定与直角扣件 8.0kN 分项校核。",
            f"管材 {spec} A={sec['A_cm2']}cm2 Wx={sec['Wx_cm3']}cm3 ix={sec['ix_cm']}cm，{grade_name} f={f_scaffold:g}MPa。",
        ]
    if standard_mode:
        pending.append("professional_review_required")
        record_check_groups(results, checks, assumptions, legacy_count, legacy_keys)
        results.setdefault("review_notes", []).append("legacy_checks_present_in_standard_mode_fail_closed_pending_review")
    results.update(review_fields(standard_mode, pending))
    if slab_support:
        results.update(support="slab", slab_reaction_kN=Nk_base)
        assumptions.append("楼板支承仅比较输入的单点标准反力限值，垫板接触压强仅供参考。冲切、配筋及回顶待核。")
    return CalcResult("safety.scaffold_fastener", "safety", "扣件式落地脚手架验算",
        ["JGJ 130-2011", "GB 55023-2022", "GB 50017-2017"],
        assumptions,
        dict(params), results, checks)


def lb_m_limit(lb_m: float) -> float:
    return lb_m * 1000 / 150


def scaffold_disklock(params: dict) -> CalcResult:
    reject_unknown(params, {
        "height_m", "step_m", "tube_spec", "axial_load_kN", "wind_pressure_kPa",
        "leveling_jack_capacity_kN", "width_m",
        # S2 标准口径可选参数
        "standard_mode", "grade", "longitudinal_spacing_m", "top_step_m", "top_overhang_m",
        "jack_type", "jack_extension_mm", "node_shear_kN", "base_area_m2",
        "foundation_capacity_kPa", "importance_factor", "axial_load_standard_kN",
        "wind_height_factor", "wind_shape_factor", "dead_load_kN", "live_load_kN",
    })
    h = positive(params, "height_m"); step = positive(params, "step_m")
    spec = req_str(params, "tube_spec")
    N = positive(params, "axial_load_kN") * 1000
    w0 = opt_finite(params, "wind_pressure_kPa", 0.3)
    if w0 < 0:
        raise EngineeringCalcError("param_negative", "wind_pressure_kPa 不得为负")
    cap_jack = opt_finite(params, "leveling_jack_capacity_kN", 30.0)
    if cap_jack <= 0:
        raise EngineeringCalcError("param_not_positive", "leveling_jack_capacity_kN 必须为正")
    width_m = positive(params, "width_m") if "width_m" in params else 3.0
    standard_mode = params.get("standard_mode", False)
    if not isinstance(standard_mode, bool):
        raise EngineeringCalcError("invalid_param", "standard_mode 必须为 bool", {"param": "standard_mode"})
    sec = _section(spec)
    A = sec["A_cm2"] * 100; ix = sec["ix_cm"] * 10
    # 支撑架计算长度系数 mu：按 JGJ/T 231 盘扣支撑架取 mu=1.5（顶部自由端/扫地杆构造筛查口径）
    mu = 1.5
    lam = mu * (step * 1000) / ix
    phi = _phi(lam, 355.0)
    f = 300.0
    Ncap = phi * A * f
    ratio = h / width_m
    M_over = w0 * width_m * h * h / 2  # kN·m: w0(kPa)*受风面积(width*h)*形心高(h/2)
    M_res = (N / 1000) * (width_m / 2)
    checks = [
        check_le("立杆长细比", lam, 150, "-"),
        check_le("立杆稳定承载力(kN)", N / 1000, Ncap / 1000, "kN"),
        check_le("可调托撑轴力(kN)", N / 1000, cap_jack, "kN"),
        check_le("高宽比", ratio, 3.0, "-"),
        check_le("风倾覆力矩(kN·m)", M_over, M_res, "kN·m"),
    ]
    results = {"lambda": lam, "phi": phi, "Ncap_kN": Ncap / 1000, "height_width_ratio": ratio}
    assumptions = [f"legacy 筛查路径：管材 {spec}；计算长度系数 mu=1.5 固定（筛查口径），长细比限值 150；高宽比与抗倾覆按布置宽度 {width_m}m 复核；正式设计须启用 standard_mode。" ]
    pending: list[str] = []
    legacy_count = len(checks)
    legacy_keys = tuple(results)
    if not standard_mode:
        pending.append("standard_mode_not_enabled")
    else:
        # ---- JGJ/T 231-2021 5.3.1–5.3.4、5.1.6、5.1.9、5.5.1；GB 55023 4.4.12/4.4.15 ----
        grade_raw = params.get("grade", "Q355")
        if not isinstance(grade_raw, str):
            raise EngineeringCalcError("invalid_param", "grade 必须为字符串", {"param": "grade"})
        grade_name = grade_raw.strip()
        if grade_name in ("Q355", "Q355B"):
            f_std, fy_std, phi_std = 300.0, 355.0, None
        elif grade_name in ("Q235", "Q235B"):
            f_std, fy_std, phi_std = 205.0, 235.0, None
        else:
            raise EngineeringCalcError("steel_grade_not_found", f"盘扣钢管牌号 {grade_name} 未支持（Q235/Q355）", {"grade": grade_name})
        if step not in (0.5, 1.0, 1.5):
            raise EngineeringCalcError("param_out_of_range", "盘扣支撑架步距须为 0.5/1.0/1.5m 模数（JGJ/T 231 5.3.2）", {"param": "step_m"})
        eta = 1.5 if step in (0.5, 1.0) else 1.05
        top_step = positive(params, "top_step_m") if "top_step_m" in params else step
        if top_step not in (0.5, 1.0, 1.5):
            raise EngineeringCalcError("param_out_of_range", "顶层步距须为 0.5/1.0/1.5m 模数（JGJ/T 231 5.3.2）", {"param": "top_step_m"})
        eta_top = 1.5 if top_step == 0.5 else 0.9
        top_overhang = opt_finite(params, "top_overhang_m", 0.0)
        if top_overhang < 0:
            raise EngineeringCalcError("param_negative", "top_overhang_m 不得为负")
        if top_overhang > 0.65 + 1e-9:
            raise EngineeringCalcError("param_out_of_range", "top_overhang_m 不得大于 0.65m", {"param": "top_overhang_m"})
        if "top_overhang_m" not in params:
            pending.append("top_overhang_default_zero_pending")
        l0_a = eta * step
        l0_b = eta_top * top_step + 2.0 * 0.6 * top_overhang
        l0_m = max(l0_a, l0_b)
        lam_std = l0_m * 1000.0 / ix
        if grade_name in ("Q355", "Q355B"):
            phi_std = phi_jgj231_q355(lam_std)
        else:
            phi_std = phi_stability(lam_std, fy_std)
            pending.append("phi_q235_appendix_c_table_pending")
        if not math.isfinite(float(phi_std)) or float(phi_std) <= 0:
            raise EngineeringCalcError("non_positive_stability_coefficient", "稳定系数 phi 必须为有限正数", {"param": "phi"})
        if phi_std > 1:
            raise EngineeringCalcError("param_out_of_range", "稳定系数 phi 超过 1", {"param": "phi"})
        # 轴力组合：若给恒/活载标准值则按 4.3.1 取 1.3/1.5；否则 axial_load_kN 视为设计值
        axial_std_in = non_negative(params, "axial_load_standard_kN") if "axial_load_standard_kN" in params else None
        if axial_std_in == 0:
            raise EngineeringCalcError("param_conflict", "标准轴力为零，与正轴力冲突", {"param": "axial_load_standard_kN"})
        if "dead_load_kN" in params or "live_load_kN" in params:
            if axial_std_in is not None:
                raise EngineeringCalcError("param_conflict", "同时给 dead/live_load_kN 与 axial_load_standard_kN 口径冲突", {"param": "axial_load_standard_kN"})
            Gk = non_negative(params, "dead_load_kN") if "dead_load_kN" in params else 0.0
            Qk = non_negative(params, "live_load_kN") if "live_load_kN" in params else 0.0
            N_design = 1.3 * Gk + 1.5 * Qk
            Nk_std = Gk + Qk
            if Nk_std <= 0:
                raise EngineeringCalcError("param_conflict", "恒载与活载组合为零，与正轴力冲突")
        else:
            N_design = N / 1000.0
            Nk_std = axial_std_in if axial_std_in is not None else N_design
            pending.append("axial_design_value_assumed_from_axial_load_kN")
        if ("dead_load_kN" in params or "live_load_kN" in params) and (N / 1000.0) > N_design + 1e-12:
            pending.append("axial_load_kN_governs_design")
            N_design = N / 1000.0
        la = positive(params, "longitudinal_spacing_m") if "longitudinal_spacing_m" in params else 1.5
        if "longitudinal_spacing_m" not in params:
            pending.append("longitudinal_spacing_default_1_5m_pending")
        mu_z = opt_finite(params, "wind_height_factor", 1.0)
        mu_s = opt_finite(params, "wind_shape_factor", 1.3)
        if mu_z <= 0 or mu_s <= 0:
            raise EngineeringCalcError("param_not_positive", "wind_height_factor/wind_shape_factor 必须为正", {"param": "wind_height_factor" if mu_z <= 0 else "wind_shape_factor"})
        wk = wind_load_kPa(w0, mu_z, mu_s)
        Mw_kNm = 0.9 * 1.5 * wk * la * step ** 2 / 10.0
        Mw_Nmm = Mw_kNm * 1e6
        sigma_stab = N_design * 1000.0 / (max(phi_std, 1e-9) * A) + Mw_Nmm / (sec["Wx_cm3"] * 1e3)
        sigma_axial = N_design * 1000.0 / (max(phi_std, 1e-9) * A)
        jack_type = req_str(params, "jack_type") if "jack_type" in params else "standard"
        if jack_type not in ("standard", "B", "heavy", "Z"):
            raise EngineeringCalcError("param_out_of_range", "jack_type 须为 standard/B 或 heavy/Z", {"param": "jack_type"})
        jack_table = 100.0 if jack_type in ("standard", "B") else 140.0
        jack_given = opt_finite(params, "leveling_jack_capacity_kN", jack_table)
        jack_cap_eff = min(jack_given, jack_table) if "leveling_jack_capacity_kN" in params else jack_table
        if "leveling_jack_capacity_kN" in params and jack_given > jack_table:
            pending.append("leveling_jack_capacity_exceeds_standard_table")
        if "foundation_capacity_kPa" not in params:
            pending.append("foundation_capacity_default_120kPa_pending")
        if "base_area_m2" not in params:
            pending.append("base_area_default_0_15m2_pending")
        if "wind_height_factor" not in params or "wind_shape_factor" not in params:
            pending.append("wind_mu_default_pending")
        node_shear_std = 40.0
        gamma0 = opt_finite(params, "importance_factor", 1.0)
        if gamma0 <= 0:
            raise EngineeringCalcError("param_not_positive", "importance_factor 必须为正")
        M_T = 1.5 * wk * width_m * h ** 2 / 2.0
        M_R = 0.9 * N_design * (width_m / 2.0)
        # 地基：Nk/Ag ≤ fa（5.2.1）
        fak = positive(params, "foundation_capacity_kPa") if "foundation_capacity_kPa" in params else 120.0
        A_base = positive(params, "base_area_m2") if "base_area_m2" in params else 0.15
        p_base = Nk_std / A_base
        checks += [
            check_le("立杆长细比(支持架≤150, JGJ/T231 5.1.6)", lam_std, 150.0, "-"),
            check_le("立杆稳定-轴压(JGJ/T231 5.3.3-1)", sigma_axial, f_std, "MPa"),
            check_le("立杆稳定-组合风(JGJ/T231 5.3.3-2)", sigma_stab, f_std, "MPa"),
            check_le("可调托撑轴力(JGJ/T231 5.1.9)", N_design, jack_cap_eff, "kN"),
            check_le("整体抗倾覆(γ0·M_T≤M_R, JGJ/T231 5.3.4)", gamma0 * M_T, M_R, "kN·m"),
            check_le("高宽比(GB55023 4.4.12)", ratio, 3.0, "-"),
            check_le("立杆地基承载力(JGJ/T231 5.2.1)", p_base, fak, "kPa"),
        ]
        if "node_shear_kN" in params:
            node_load = non_negative(params, "node_shear_kN")
            checks.append(check_le("连接盘受剪(JGJ/T231 5.5.1)", node_load, node_shear_std, "kN"))
        else:
            pending.append("node_shear_load_missing")
        if "jack_extension_mm" in params:
            ext = non_negative(params, "jack_extension_mm")
            od = positive(sec, "outer_diameter_mm" if "outer_diameter_mm" in sec else "h_mm")
            ext_limit = 200.0 if abs(od - 42.0) < 0.5 else 500.0
            checks.append(check_le("可调托撑伸出长度(GB55023 4.4.15)", ext, ext_limit, "mm"))
            results.update({"jack_extension_mm": ext, "jack_extension_limit_mm": ext_limit})
        else:
            pending.append("jack_extension_missing")
        results.update({
            "l0_m": l0_m, "lambda_standard": lam_std, "phi_standard": phi_std,
            "N_design_kN": N_design, "Nk_std_kN": Nk_std, "wk_kPa": wk,
            "Mw_kNm": Mw_kNm, "sigma_axial_MPa": sigma_axial,
            "sigma_stab_MPa": sigma_stab, "jack_capacity_use_kN": jack_cap_eff,
            "M_T_kNm": M_T, "M_R_kNm": M_R, "pbase_standard_kPa": p_base,
            "grade": grade_name, "f_standard_MPa": f_std,
        })
        assumptions += [
            "standard_mode=True：按 JGJ/T 231-2021 5.3.1–5.3.4（荷载组合、l0=max(ηh,η'h'+2ka)、立杆稳定组合风、整体抗倾覆）、5.1.6/5.1.9/5.5.1、4.3.1（1.3/1.5）及 GB 55023-2022 4.4.12/4.4.15 计算。",
            f"管材 {spec} {grade_name}：A={sec['A_cm2']}cm2 Wx={sec['Wx_cm3']}cm3 i={sec['ix_cm']}cm，f={f_std:g}MPa；η={eta:g}、η'={eta_top:g}、l0={l0_m:.4f}m、λ={lam_std:.2f}、φ={phi_std:.4f}（Q355 查附录 C 表 C.0.2，Q235 为 b 类近似待查表）。",
            f"轴力设计值 {N_design:.3f}kN（{'由恒/活标准值按 1.3/1.5 组合' if ('dead_load_kN' in params or 'live_load_kN' in params) else '由 axial_load_kN 作为设计值'}）；托撑采用表 5.1.9 限值 {jack_table:g}kN（有效 {jack_cap_eff:g}kN）；连接盘受剪限值 40kN。",
        ]
    if standard_mode:
        pending.append("professional_review_required")
        record_check_groups(results, checks, assumptions, legacy_count, legacy_keys)
        results.setdefault("review_notes", []).append("legacy_checks_present_in_standard_mode_fail_closed_pending_review")
    results.update(review_fields(standard_mode, pending))
    return CalcResult("safety.scaffold_disklock", "safety", "盘扣式支撑架验算",
        ["JGJ/T 231-2021", "GB 55023-2022"],
        assumptions,
        dict(params), results, checks)


def cantilever_scaffold(params: dict) -> CalcResult:
    reject_unknown(params, {"section_spec", "cantilever_length_m", "anchor_length_m", "load_kN_per_m", "rope_diameter_mm", "rope_angle_deg"})
    spec = req_str(params, "section_spec")
    L = positive(params, "cantilever_length_m"); La = positive(params, "anchor_length_m")
    w = positive(params, "load_kN_per_m") * 1000
    rope_d = positive(params, "rope_diameter_mm")
    ang = ranged(params, "rope_angle_deg", 1, 89)
    sec = _section(spec)
    W = sec["Wx_cm3"] * 1e3; I = sec["Ix_cm4"] * 1e4; A = sec["A_cm2"] * 100
    grade = _grade("Q235B", 16)
    f = grade["f_MPa"]; E = 206000.0
    M = w * L ** 2 / 2  # N·m
    sig = M * 1000 / W  # MPa
    V = w * L
    defl = (w / 1000) * (L * 1000) ** 4 / (8 * E * I)
    theta = math.radians(ang)
    T = (w * L / 2) / math.sin(theta) / 1000
    rope = _rope(rope_d)
    Fb = rope["breaking_force_kN"]
    K = Fb / T if T > 0 else 0
    # 杠杆平衡：尾部锚筋上拔力 = M/La（M 为支座负弯矩 N·m -> kN）
    N_anchor = M / La / 1000
    # 拉环钢筋抗拉设计值按规范取 50 MPa（拉环构造口径，偏安全；原 215 MPa 虚高）
    f_anchor = 50.0
    Ncap_anchor = 2 * (math.pi * 20 ** 2 / 4) * f_anchor / 1000  # kN, 双肢Φ20
    # 工字钢抗剪用腹板面积 h*tw（便于审查复核），非全截面 A
    Aw_mm2 = sec["h_mm"] * sec["tw_mm"]
    checks = [
        check_le("悬挑梁抗弯强度", sig, f, "MPa"),
        check_le("悬挑梁挠度", defl, L * 1000 / 250, "mm"),
        check_le("腹板抗剪利用率", V / (Aw_mm2 * 0.577 * f), 1.0, "-"),
        check_ge("钢丝绳安全系数", K, 6.0, "-"),
        check_le("锚筋抗拉(kN)", N_anchor, Ncap_anchor, "kN"),
        check_ge("锚固长度构造比 La/L", La / L, 1.25, "-"),
    ]
    return CalcResult("safety.cantilever_scaffold", "safety", "型钢悬挑脚手架/卸料平台验算",
        ["JGJ 130-2011", "GB 50017-2017", "GB/T 20118"],
        [f"型钢 {spec}，锚固段 {La}m（JGJ 130 构造要求 La≥1.25L 由校核项把关）；锚筋上拔力按杠杆平衡 M/La，双肢 Φ20 拉环设计值 50 MPa；钢丝绳安全系数≥6（卸料平台≥8 时另行收紧）。",
         f"绳径 {rope_d}mm 破断力 {Fb}kN。"],
        dict(params), {"M_Nm": M, "sigma_MPa": sig, "deflection_mm": defl, "rope_T_kN": T, "rope_K": K, "anchor_N_kN": N_anchor, "anchor_cap_kN": Ncap_anchor},
        checks)


def formwork(params: dict) -> CalcResult:
    reject_unknown(params, {"concrete_density_kN_m3", "pouring_speed_m_h", "temperature_C", "panel_thickness_mm", "panel_fm_MPa", "panel_E_MPa", "tie_spec", "tie_spacing_m", "member_spacing_m", "pouring_height_m"})
    gamma = opt_finite(params, "concrete_density_kN_m3", 24.0)
    if gamma <= 0:
        raise EngineeringCalcError("param_not_positive", "concrete_density_kN_m3 必须为正")
    v = positive(params, "pouring_speed_m_h"); T = ranged(params, "temperature_C", -10, 50)
    h_pour = positive(params, "pouring_height_m") if "pouring_height_m" in params else 3.0
    t = opt_finite(params, "panel_thickness_mm", 18.0)
    if t <= 0:
        raise EngineeringCalcError("param_not_positive", "panel_thickness_mm 必须为正")
    fm = opt_finite(params, "panel_fm_MPa", 15.0); E = opt_finite(params, "panel_E_MPa", 6000.0)
    if fm <= 0 or E <= 0:
        raise EngineeringCalcError("param_not_positive", "面板强度/弹性模量必须为正")
    tie_spec = params.get("tie_spec", "M12")
    if not isinstance(tie_spec, str) or not tie_spec.strip():
        raise EngineeringCalcError("missing_param", "tie_spec 必须为非空字符串")
    s = positive(params, "tie_spacing_m") if "tie_spacing_m" in params else 0.6
    sm = positive(params, "member_spacing_m") if "member_spacing_m" in params else 0.3
    bolt = _bolt(tie_spec)
    # JGJ 162-2008 初凝时间 t0=200/(T+15)，T>-15（T=-10 时 t0=40h 有限）
    t0 = 200.0 / (T + 15.0)
    F1 = 0.22 * gamma * t0 * 1.15 * math.sqrt(v)
    F2 = gamma * h_pour
    F_kPa = min(F1, F2)
    F = F_kPa * 1000  # N/m2
    W = 1000 * t * t / 6  # mm3 per m width
    Mpanel_Nm = F * sm ** 2 / 8
    sig = Mpanel_Nm * 1000 / W
    Ipanel = 1000 * t ** 3 / 12
    # 1000mm 宽板条线荷载：q = F(N/m2)*1m = F N/m -> N/mm 除以 1000
    q_Nmm = F / 1e3
    defl = 5 * q_Nmm * (sm * 1000) ** 4 / (384 * E * Ipanel)
    Nt = F * s * s / 1000
    cap = bolt["tensile_design_N"] / 1000
    checks = [
        check_le("面板抗弯强度", sig, fm, "MPa"),
        check_le("面板挠度(mm)", defl, sm * 1000 / 400, "mm"),
        check_le("对拉螺栓拉力(kN)", Nt, cap, "kN"),
        check_le("侧压力(kPa)", F_kPa, 60.0, "kPa"),
    ]
    return CalcResult("safety.formwork", "safety", "模板体系验算",
        ["JGJ 162-2008"],
        [f"侧压力按 JGJ 162-2008（β1=1.0, β2=1.15, t0=200/(T+15)，有效压头上限 {h_pour}m）；面板 {t}mm，{tie_spec} 设计值 {cap}kN。"],
        dict(params), {"F_kPa": F_kPa, "t0_h": t0, "sigma_panel_MPa": sig, "deflection_mm": defl, "tie_N_kN": Nt}, checks)


def tower_crane_foundation(params: dict) -> CalcResult:
    reject_unknown(params, {"foundation_length_m", "foundation_width_m", "foundation_depth_m", "vertical_load_kN", "moment_kNm", "horizontal_load_kN", "soil_capacity_kPa", "concrete_density_kN_m3"})
    B = positive(params, "foundation_length_m"); bw = positive(params, "foundation_width_m"); d = positive(params, "foundation_depth_m")
    Nv = req_finite(params, "vertical_load_kN"); M = req_finite(params, "moment_kNm")
    H = opt_finite(params, "horizontal_load_kN", 0.0)
    fak = positive(params, "soil_capacity_kPa")
    gamma_c = opt_finite(params, "concrete_density_kN_m3", 25.0)
    if gamma_c <= 0:
        raise EngineeringCalcError("param_not_positive", "concrete_density_kN_m3 必须为正")
    Wfound = B * bw * d * gamma_c
    Ntot = Nv + Wfound
    if Ntot <= 0:
        raise EngineeringCalcError("param_out_of_range", "总竖向力须为正（基础自重已计入）")
    # 基底弯矩计入水平力对基底的力矩（按短边方向校核偏心）
    Mtot = abs(M) + abs(H) * d
    Bshort = min(B, bw)
    e = Mtot / Ntot
    A = B * bw
    if e >= Bshort / 2.0 - 1e-15:
        raise EngineeringCalcError("eccentricity_out_of_contact", f"基底合力偏心距 e={e:g}m ≥ B/2={Bshort / 2.0:g}m，基底全脱开/倾覆，模型失效（fail-closed，禁止输出 inf/999 或通过）", {"param": "moment_kNm"})
    if e <= Bshort / 6:
        pmax = Ntot / A * (1 + 6 * e / Bshort)
        pmin = Ntot / A * (1 - 6 * e / Bshort)
    else:
        # 三角形压力分布（e>B/6 脱开段）：a=3*(Bshort/2-e)，pmax=2*Ntot/(a*b_long)，pmin=0
        a_tri = 3 * (Bshort / 2 - e)
        b_long = max(B, bw)
        if a_tri <= 0 or b_long <= 0:
            raise EngineeringCalcError("eccentricity_out_of_contact", "基底脱开区段非正，模型失效（fail-closed）", {"param": "moment_kNm"})
        pmax = 2 * Ntot / (a_tri * b_long)
        pmin = 0.0
    Mot = Mtot
    Kot = (Ntot * Bshort / 2) / Mot if Mot > 0 else None
    checks = [check_le("基底最大压力(kPa)", pmax, fak, "kPa"), check_le("偏心距(m)", e, Bshort / 6, "m")]
    if Kot is not None:
        checks.append(check_ge("抗倾覆安全系数", Kot, 1.5, "-"))
    if e <= Bshort / 6:
        checks.append(check_ge("基底最小压力(kPa)", pmin, 0.0, "kPa"))
    return CalcResult("safety.tower_crane_foundation", "safety", "塔吊天然地基基础验算",
        ["JGJ/T 187-2019"],
        ["矩形基础基底压力：e≤B/6 用线弹性公式，e>B/6 用三角形压力分布（a=3(B/2-e)）；e≥B/2 全脱开直接 fail-closed 报错；弯矩计入水平力 H·d；按短边校核。冲切与配筋须按结构计算复核。"],
        dict(params), {"W_found_kN": Wfound, "pmax_kPa": pmax, "pmin_kPa": pmin, "e_m": e, "K_ot": Kot}, checks)


def excavation_dewatering(params: dict) -> CalcResult:
    reject_unknown(params, {"excavation_depth_m", "soil_unit_weight_kN_m3", "soil_friction_deg", "groundwater_depth_m", "aquifer_thickness_m", "permeability_m_d", "pit_length_m", "pit_width_m", "well_capacity_m3_d"})
    H = positive(params, "excavation_depth_m"); gam = positive(params, "soil_unit_weight_kN_m3")
    phi = ranged(params, "soil_friction_deg", 0, 60)
    gw = positive(params, "groundwater_depth_m"); m = positive(params, "aquifer_thickness_m")
    k = positive(params, "permeability_m_d")
    L = positive(params, "pit_length_m"); Wd = positive(params, "pit_width_m")
    qw = positive(params, "well_capacity_m3_d") if "well_capacity_m3_d" in params else 500.0
    if gw >= H:
        raise EngineeringCalcError("param_out_of_range", "地下水位须高于坑底（降水场景）；gw>=H 时无需降水校核")
    Ka = math.tan(math.radians(45 - phi / 2)) ** 2
    Kp = ratio_or_fail(1.0, Ka, "主动土压力系数 Ka")
    pa = gam * H * Ka
    pp = gam * H * Kp
    # 饱和厚度：水位至含水层底，简化取 m 中在水位以下部分；目标降至坑底下 0.5
    H0 = m
    s_required = H - gw + 0.5  # 未截断所需降深（校核项用此值，避免截断恒真）
    s_target = min(s_required, H0 * 0.9)
    if s_target <= 0:
        raise EngineeringCalcError("param_out_of_range", "降水深度组合不合理")
    R = 2 * s_target * math.sqrt(k * H0)
    r = 0.29 * (L + Wd)
    num = math.pi * k * (H0 ** 2 - (H0 - s_target) ** 2)
    den = math.log((R + r) / r)
    if not math.isfinite(den) or den <= 0:
        raise EngineeringCalcError("non_positive_denominator", f"降水影响半径对数项 den={den} 非正/非有限，禁止输出 Q=0 假通过（fail-closed）")
    Q = num / den
    if not math.isfinite(Q) or Q <= 0:
        raise EngineeringCalcError("non_finite_result", f"涌水量 Q={Q} 非正/非有限，fail-closed")
    n_wells = math.ceil(Q / qw)
    # 仅保留非恒真校核项（019 P2-2：移除 Q<=ceil(Q/qw)*qw、pa<=gam*H、Ka<=1 恒真项）
    checks = [
        check_le("所需降深/含水厚度(未截断)", s_required / H0, 0.9, "-"),
        check_le("所需井数上限(口)", float(n_wells), 60.0, "口"),
    ]
    return CalcResult("safety.excavation_dewatering", "safety", "基坑土压力与井点降水估算",
        ["JGJ 120-2012"],
        ["朗肯土压力（水平面、无粘性近似）；大井法涌水量为无压完整井近似，R 与 r 按经验式，正式设计须按地勘水文地质参数复核。"],
        dict(params), {"Ka": Ka, "Kp": Kp, "pa_kPa": pa, "pp_kPa": pp, "Q_m3_d": Q, "R_m": R, "r_m": r, "n_wells": n_wells, "s_target_m": s_target, "s_required_m": s_required}, checks)


def mass_concrete_thermal(params: dict) -> CalcResult:
    reject_unknown(params, {"cement_per_m3_kg", "cement_heat_kJ_kg", "concrete_density_kg_m3", "specific_heat_kJ_kgK", "curing_days", "inlet_temp_C", "ambient_temp_C", "thickness_m", "insulation_lambda", "insulation_thickness_m"})
    C = positive(params, "cement_per_m3_kg"); Qh = positive(params, "cement_heat_kJ_kg")
    rho = positive(params, "concrete_density_kg_m3"); c = positive(params, "specific_heat_kJ_kgK")
    Tin = ranged(params, "inlet_temp_C", 0, 40); Tamb = ranged(params, "ambient_temp_C", -20, 50)
    thick = positive(params, "thickness_m")
    lam_i = positive(params, "insulation_lambda") if "insulation_lambda" in params else 0.04
    ti = positive(params, "insulation_thickness_m") if "insulation_thickness_m" in params else 0.05
    days = positive(params, "curing_days") if "curing_days" in params else 7.0
    dT_ad = C * Qh / (rho * c)
    Tmax = Tin + dT_ad * 0.75
    Rins = ti / lam_i
    Rconc = thick / 2.8
    dTsurf = abs(Tmax - Tamb) / (1 + Rins / max(Rconc, 1e-9))
    trate = abs(Tmax - Tin) / days
    checks = [
        check_le("里表温差(℃)", dTsurf, 25.0, "℃"),
        check_le("中心最高温度(℃)", Tmax, 70.0, "℃"),
        check_le("降温速率(℃/d)", trate, 2.0, "℃/d"),
    ]
    return CalcResult("safety.mass_concrete_thermal", "safety", "大体积混凝土温控验算",
        ["GB 50496-2018"],
        ["绝热温升 = C·Q/(ρ·c)；中心温度取 0.75 散热折减、里表温差按热阻分压筛查，正式温控须做数值模拟与测温方案。"],
        dict(params), {"dT_adiabatic_C": dT_ad, "Tmax_C": Tmax, "dT_inout_C": dTsurf, "cooling_rate_C_d": trate,
                       "R_ins": Rins, **review_fields(False)}, checks)


def winter_concrete_thermal(params: dict) -> CalcResult:
    reject_unknown(params, {"water_per_m3_kg", "cement_per_m3_kg", "aggregate_temp_C", "water_temp_C", "ambient_temp_C", "placement_temp_limit_C", "insulation_lambda", "insulation_thickness_m"})
    W_ = positive(params, "water_per_m3_kg"); C = positive(params, "cement_per_m3_kg")
    Tagg = ranged(params, "aggregate_temp_C", -30, 60); Tw = ranged(params, "water_temp_C", 0, 80)
    Tamb = ranged(params, "ambient_temp_C", -30, 20)
    lam_i = positive(params, "insulation_lambda") if "insulation_lambda" in params else 0.04
    ti = positive(params, "insulation_thickness_m") if "insulation_thickness_m" in params else 0.05
    lim = positive(params, "placement_temp_limit_C") if "placement_temp_limit_C" in params else 5.0
    msa = 1800.0
    # JGJ/T 104-2011 附录 B：水比热 4.2 kJ/(kg·K) 须计入（与骨料比热 0.92 同口径分子分母同步）
    T0 = (0.92 * (C * 15 + msa * Tagg) + 4.2 * W_ * Tw) / (0.92 * (C + msa) + 4.2 * W_)
    Tplace = Tamb + (T0 - Tamb) * 0.85
    Rins = ti / lam_i
    Rreq = 1.5
    checks = [
        check_ge("入模温度(℃)", Tplace, lim, "℃"),
        check_ge("保温热阻(m2K/W)", Rins, Rreq, "m2K/W"),
        check_le("出机温度上限(℃)", T0, 35.0, "℃"),
    ]
    return CalcResult("safety.winter_concrete_thermal", "safety", "冬期施工混凝土热工验算",
        ["JGJ/T 104-2011"],
        ["出机温度为骨料/水加权近似，入模取 0.85 衰减筛查；热阻下限 1.5 m2K/W 为筛查值，正式须按综合蓄热法与结构厚度复核。"],
        dict(params), {"T0_C": T0, "Tplace_C": Tplace, "R_ins": Rins, **review_fields(False)}, checks)


def hoisting_rigging(params: dict) -> CalcResult:
    reject_unknown(params, {"lifted_weight_kN", "sling_legs", "sling_angle_deg", "rope_diameter_mm", "crane_capacity_kN", "outrigger_area_m2", "ground_capacity_kPa", "rope_safety_factor", "dynamic_factor"})
    W = positive(params, "lifted_weight_kN")
    n_raw = req_finite(params, "sling_legs")
    if int(n_raw) != n_raw or not (1 <= int(n_raw) <= 8):
        raise EngineeringCalcError("param_out_of_range", "sling_legs 须为 1-8 的整数")
    n = int(n_raw)
    ang = ranged(params, "sling_angle_deg", 5, 90)
    rope_d = positive(params, "rope_diameter_mm")
    pending_h: list[str] = []
    if "crane_capacity_kN" in params:
        cap_crane = positive(params, "crane_capacity_kN")
    else:
        cap_crane = W * 1.5
        pending_h.append("crane_capacity_missing_assumed_1_5W")
    if "outrigger_area_m2" in params:
        Aout = positive(params, "outrigger_area_m2")
    else:
        Aout = 1.0
        pending_h.append("outrigger_area_missing_default_1m2")
    if "ground_capacity_kPa" in params:
        fak = positive(params, "ground_capacity_kPa")
    else:
        fak = 150.0
        pending_h.append("ground_capacity_missing_default_150kPa")
    theta = math.radians(ang)
    Kreq = opt_finite(params, "rope_safety_factor", 6.0)
    if Kreq <= 0:
        raise EngineeringCalcError("param_not_positive", "rope_safety_factor 必须为正")
    kdyn = opt_finite(params, "dynamic_factor", 1.1)
    if kdyn <= 0:
        raise EngineeringCalcError("param_not_positive", "dynamic_factor 必须为正")
    # 多肢不均衡系数（≥3 肢取 1.1，2 肢取 1.0 筛查口径）
    kimb = 1.1 if n >= 3 else 1.0
    Tleg = W * kdyn * kimb / (n * math.sin(theta))
    rope = _rope(rope_d)
    Fb = rope["breaking_force_kN"]
    K = Fb / Tleg if Tleg else 0
    p = (W * 1.3 / 4) / Aout
    checks = [
        check_le("单肢索具拉力(kN)", Tleg, Fb / Kreq, "kN"),
        check_ge("钢丝绳安全系数", K, Kreq, "-"),
        check_le("吊装荷载(kN)", W, cap_crane, "kN"),
        check_le("支腿接地比压(kPa)", p, fak, "kPa"),
        check_le("索具角度放大系数", 1 / math.sin(theta), 1 / math.sin(math.radians(30)), "-"),
    ]
    results_h = {"Tleg_kN": Tleg, "rope_K": K, "p_kPa": p, "k_dyn": kdyn, "k_imb": kimb,
                 "cap_crane_kN": cap_crane, "Aout_m2": Aout, "fak_kPa": fak, "Fb_kN": Fb}
    results_h.update(review_fields(False, pending_h))
    return CalcResult("safety.hoisting_rigging", "safety", "起重吊装索具与地基验算",
        ["JGJ 276-2012", "GB/T 20118"],
        [f"绳径 {rope_d}mm 破断力 {Fb}kN，安全系数默认≥{Kreq:g}（JGJ 276 可配置）；动载 ×{kdyn:g}、多肢不均衡 ×{kimb:g} 已计入单肢拉力。"],
        dict(params), results_h, checks)
