"""钢结构全系列深度计算（C17，GB 50017-2017 / JGJ 7-2010 / GB 51022-2015）。

钢梁整体稳定、截面板件等级 S1–S5、刚性节点域抗剪、柱脚设计、
空间网架杆件与空心球/螺栓球节点、门式刚架斜梁与摇摆柱筛查。
型钢取 materials.get_section，钢材取 materials.get_steel_grade（f/fv/E 设计值）。
"""
from __future__ import annotations

import math

from ..materials import get_section, get_steel_grade
from .base import (
    CalcResult,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    opt_finite,
    positive,
    ranged,
    reject_unknown,
    req_finite,
    phi_stability,
)

_E = 206000.0


def _section(params: dict, name: str = "section_spec") -> dict:
    spec = params.get(name)
    if not isinstance(spec, str) or not spec.strip():
        raise EngineeringCalcError("missing_param", f"{name} 必须为非空字符串", {"param": name})
    try:
        return get_section(spec.strip())
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("section_not_found", f"型钢规格查无此项: {spec}", {"spec": spec}) from exc


def _steel(name: str, thick: float) -> dict:
    try:
        return get_steel_grade(name, thick)
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号/厚度查无此项: {name}/{thick}", {"grade": name}) from exc


def _opt_positive(params: dict, name: str, default: float) -> float:
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _fy_of(params: dict, thick: float) -> tuple[float, float]:
    grade = params.get("steel_grade", "Q355B")
    if not isinstance(grade, str) or not grade.strip():
        raise EngineeringCalcError("missing_param", "steel_grade 必须为非空字符串", {"param": "steel_grade"})
    entry = _steel(grade.strip(), thick)
    f = entry.get("f_MPa"); fv = entry.get("fv_MPa")
    if f is None or fv is None:
        raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号缺少设计强度: {grade}")
    return float(f), float(fv)


def _section_geom(sec: dict) -> dict:
    h = float(sec.get("h_mm") or 0)
    b = float(sec.get("b_mm") or 0)
    tw = float(sec.get("tw_mm") or 0)
    tf = float(sec.get("tf_mm") or 0)
    A = float(sec.get("A_cm2") or 0) * 100.0
    Wx = float(sec.get("Wx_cm3") or 0) * 1000.0
    Ix = float(sec.get("Ix_cm4") or 0) * 1e4
    Iy = float(sec.get("Iy_cm4") or 0) * 1e4
    Wy = float(sec.get("Wy_cm3") or 0) * 1000.0
    if h <= 0 or b <= 0 or tw <= 0 or tf <= 0 or A <= 0 or Wx <= 0:
        raise EngineeringCalcError("section_invalid", f"型钢截面几何不完整: {sec.get('spec')}")
    return {"h": h, "b": b, "tw": tw, "tf": tf, "A": A, "Wx": Wx, "Ix": Ix, "Iy": Iy, "Wy": Wy,
            "h0": h - 2.0 * tf, "b1": (b - tw) / 2.0}


def _allowable_grade(rank: str) -> str:
    order = {"S1": 1, "S2": 2, "S3": 3, "S4": 4, "S5": 5, "exceeds": 6}
    return order.get(rank, 6)


# ---------------------------------------------------------------- 7. 钢梁整体弯扭屈曲稳定与腹板局部稳定
def steel_beam_stability(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "steel_grade", "moment_kNm", "unsupported_length_m",
        "lateral_bracing_count", "span_m", "web_stiffener_provided",
    })
    sec = _section(params)
    g = _section_geom(sec)
    f, _fv = _fy_of(params, max(g["tf"], 16.0))
    M = positive(params, "moment_kNm")
    L1 = positive(params, "unsupported_length_m") if "unsupported_length_m" in params else 0.0
    span = positive(params, "span_m") if "span_m" in params else L1
    if L1 <= 0:
        L1 = span
    if L1 <= 0:
        raise EngineeringCalcError("missing_param", "unsupported_length_m/span_m 须至少其一", {"param": "unsupported_length_m"})
    nb_raw = req_finite(params, "lateral_bracing_count") if "lateral_bracing_count" in params else 0.0
    if int(nb_raw) != nb_raw or nb_raw < 0:
        raise EngineeringCalcError("param_out_of_range", "lateral_bracing_count 须为 ≥0 整数", {"param": "lateral_bracing_count"})
    nb = int(nb_raw)
    stiff = params.get("web_stiffener_provided", False)
    if not isinstance(stiff, bool):
        raise EngineeringCalcError("invalid_param", "web_stiffener_provided 须为 bool", {"param": "web_stiffener_provided"})

    # GB 50017-2017 §6.2.2：φb 由 λy 与 βb 双参数；工程筛查用附录D φ（b类）作等效整体稳定上限，
    # λy = L1/iy；βb 近似取 1.0（均布荷载简支筛查），超 0.6 按 §6.2.6 弹塑性修正 φ'b=1.07-0.282/φb ≤1.0
    iy = math.sqrt(g["Iy"] / g["A"]) if g["A"] > 0 else 0.0
    lam_y = (L1 * 1000.0 / iy) if iy > 0 else 0.0
    fy_nom = 235.0 if f <= 235 else 355.0
    phi_raw = phi_stability(lam_y, fy_MPa=fy_nom)
    phi_b = phi_raw
    corrected = False
    if phi_raw > 0.6:
        phi_b = min(1.07 - 0.282 / phi_raw, 1.0) if phi_raw > 0 else 1.0
        corrected = True
    phi_b = max(min(phi_b, 1.0), 0.001)
    stress = M * 1e6 / (phi_b * g["Wx"]) if g["Wx"] > 0 else float("inf")
    h0_tw = g["h0"] / g["tw"] if g["tw"] > 0 else float("inf")
    epsk = math.sqrt(235.0 / f) if f > 0 else 1.0
    web_lim = 80.0 * epsk
    need_stiff = h0_tw > web_lim and not stiff
    checks = [
        check_le("梁整体稳定应力 σ=Mx/(φb·Wx)(MPa)", stress, f, "MPa"),
        check_le("腹板高厚比 h0/tw", h0_tw, web_lim, "-"),
    ]
    return CalcResult(
        "structural.steel_beam_stability", "structural", "钢梁整体弯扭屈曲稳定与腹板局部稳定",
        ["GB 50017-2017"],
        [f"{sec.get('spec')} Q355B/Q235B f={f:g}MPa，Wx={g['Wx']/1000:g}cm³，L1={L1:g}m λy={lam_y:.1f}；"
         f"φb={phi_b:.4f}（附录D b类 φ={phi_raw:.4f}，{'已按 §6.2.6 修正 φ\'b=1.07-0.282/φb' if corrected else 'φ≤0.6 不修正'}，侧向支点数 {nb}）；"
         f"腹板 h0/tw={h0_tw:.1f}≤80εk={web_lim:.1f}（εk={epsk:.3f}），{'需横向加劲肋' if need_stiff else '腹板局部稳定满足/已设加劲肋'}。"
         "正式须按 §6.2.2-6.2.7 双参数 φb 与荷载形式查表复核。"],
        dict(params),
        {"phi_b": phi_b, "phi_raw": phi_raw, "lambda_y": lam_y, "stress_MPa": stress,
         "f_MPa": f, "h0_tw": h0_tw, "web_limit": web_lim, "epsilon_k": epsk,
         "phi_corrected": corrected, "need_web_stiffener": need_stiff},
        checks,
    )


# ---------------------------------------------------------------- 8. 截面板件宽厚比等级 S1–S5
def steel_plate_compactness(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "steel_grade", "required_class",
        "flange_b1_mm", "flange_tf_mm", "web_h0_mm", "web_tw_mm",
        "stress_ratio", "seismic_plastic_design",
    })
    sec = _section(params)
    g = _section_geom(sec)
    f, _fv = _fy_of(params, max(g["tf"], 16.0))
    req = params.get("required_class", "S3")
    if not isinstance(req, str) or req.strip().upper() not in ("S1", "S2", "S3", "S4", "S5"):
        raise EngineeringCalcError("param_out_of_range", "required_class 须为 S1–S5", {"param": "required_class"})
    req = req.strip().upper()
    b1 = positive(params, "flange_b1_mm") if "flange_b1_mm" in params else g["b1"]
    tf = positive(params, "flange_tf_mm") if "flange_tf_mm" in params else g["tf"]
    h0 = positive(params, "web_h0_mm") if "web_h0_mm" in params else g["h0"]
    tw = positive(params, "web_tw_mm") if "web_tw_mm" in params else g["tw"]
    epsk = math.sqrt(235.0 / f) if f > 0 else 1.0
    # GB 50017-2017 表 3.5.2：受压翼缘 b1/tf 与腹板 h0/tw 分级（εk 修正后限值）
    def _grade(val: float, lims: list[tuple[float, str]], over: str) -> str:
        for lim, code in lims:
            if val <= lim * epsk:
                return code
        return over
    flange_lims = [(9, "S1"), (11, "S2"), (13, "S3"), (15, "S4"), (25, "S5")]
    web_lims = [(65, "S1"), (72, "S2"), (80, "S3"), (125, "S4"), (250, "S5")]
    flange_val = b1 / tf if tf > 0 else float("inf")
    web_val = h0 / tw if tw > 0 else float("inf")
    flange_class = _grade(flange_val, flange_lims, "exceeds")
    web_class = _grade(web_val, web_lims, "exceeds")
    order = {"S1": 1, "S2": 2, "S3": 3, "S4": 4, "S5": 5, "exceeds": 6}
    section_class = flange_class if order[flange_class] >= order[web_class] else web_class
    checks = [check_le("截面等级数值(S1=1…S5=5,超限=6)", float(order[section_class]), float(order[req]), "-")]
    return CalcResult(
        "structural.steel_plate_compactness", "structural", "截面板件宽厚比等级 S1–S5 判别",
        ["GB 50017-2017"],
        [f"{sec.get('spec')} f={f:g}MPa εk=√(235/f)={epsk:.3f}；翼缘 b1/tf={flange_val:.2f}→{flange_class}，腹板 h0/tw={web_val:.2f}→{web_class}（表3.5.2 εk 修正）；"
         f"控制等级 {section_class}，要求 {req}。塑性/抗震设计须满足目标等级，超 S5 须加劲或改截面。"],
        dict(params),
        {"epsilon_k": epsk, "flange_ratio": flange_val, "web_ratio": web_val,
         "flange_class": flange_class, "web_class": web_class, "section_class": section_class,
         "required_class": req},
        checks,
    )


# ---------------------------------------------------------------- 9. 梁柱节点域抗剪
def steel_panel_zone(params: dict) -> CalcResult:
    reject_unknown(params, {
        "left_beam_moment_kNm", "right_beam_moment_kNm", "beam_depth_mm", "column_shear_kN",
        "column_depth_mm", "column_flange_width_mm", "web_thickness_mm", "steel_grade",
        "reduction_factor", "panel_thickness_mm",
    })
    Mb1 = positive(params, "left_beam_moment_kNm")
    Mb2 = positive(params, "right_beam_moment_kNm")
    hb = positive(params, "beam_depth_mm")
    Vc = positive(params, "column_shear_kN")
    hc = positive(params, "column_depth_mm")
    bc = positive(params, "column_flange_width_mm") if "column_flange_width_mm" in params else hc
    tw = positive(params, "web_thickness_mm")
    psi = ranged(params, "reduction_factor", 0.1, 1.0) if "reduction_factor" in params else 1.0
    t_panel = positive(params, "panel_thickness_mm") if "panel_thickness_mm" in params else tw
    f, fv = _fy_of(params, max(tw, 16.0))

    Vpz = (Mb1 + Mb2) * 1e6 / hb - Vc * 1000.0
    cap = (4.0 / 3.0) * fv * hb * hc * t_panel / 1000.0
    cap_red = cap * psi
    tw_lim = (hb + hc) / 90.0
    checks = [
        check_le("节点域抗剪承载力 ψ·(4/3)fv·hb·hc·tw(kN)", abs(Vpz) / 1000.0, cap_red, "kN"),
        check_ge("节点域腹板厚度构造限值(mm)", tw, tw_lim, "mm"),
    ]
    return CalcResult(
        "structural.steel_panel_zone", "structural", "钢框架刚性梁柱节点域抗剪承载力",
        ["GB 50017-2017"],
        [f"Vpz=(Mb1+Mb2)/hb-Vc={Vpz/1000:.2f}kN，承载力 (4/3)fv·hb·hc·tw={cap:.2f}kN（fv={fv:g}MPa），抗震折减 ψ={psi:g} 得 {cap_red:.2f}kN（§17）；"
         f"腹板厚度 tw={tw:g}mm≥(hb+hc)/90={tw_lim:.2f}mm。节点域补强板厚 {t_panel:g}mm，正式须按节点域剪力与双向弯矩复核。"],
        dict(params),
        {"Vpz_kN": Vpz / 1000.0, "capacity_kN": cap, "capacity_reduced_kN": cap_red,
         "fv_MPa": fv, "psi": psi, "tw_limit_mm": tw_lim, "panel_thickness_mm": t_panel},
        checks,
    )


# ---------------------------------------------------------------- 10. 外露式/埋入式柱脚
def steel_column_base(params: dict) -> CalcResult:
    reject_unknown(params, {
        "base_type", "section_spec", "steel_grade", "axial_load_kN", "moment_kNm", "shear_kN",
        "base_plate_length_mm", "base_plate_width_mm", "plate_thickness_mm",
        "column_depth_mm", "column_width_mm", "anchor_bolt_count", "anchor_bolt_diameter_mm",
        "anchor_bolt_tensile_design_kN", "concrete_fc_MPa", "embed_depth_mm",
        "concrete_bearing_factor",
    })
    btype = params.get("base_type", "exposed")
    if not isinstance(btype, str) or btype.strip().lower() not in ("exposed", "embedded"):
        raise EngineeringCalcError("param_out_of_range", "base_type 须为 exposed/embedded", {"param": "base_type"})
    btype = btype.strip().lower()
    N = positive(params, "axial_load_kN")
    M = positive(params, "moment_kNm")
    V = positive(params, "shear_kN")
    Lp = positive(params, "base_plate_length_mm")
    Bp = positive(params, "base_plate_width_mm")
    tp = positive(params, "plate_thickness_mm")
    hc = positive(params, "column_depth_mm")
    bc = positive(params, "column_width_mm") if "column_width_mm" in params else hc
    nb_raw = req_finite(params, "anchor_bolt_count") if "anchor_bolt_count" in params else 4.0
    if int(nb_raw) != nb_raw or nb_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "anchor_bolt_count 须为 ≥1 整数", {"param": "anchor_bolt_count"})
    nb = int(nb_raw)
    d_bolt = positive(params, "anchor_bolt_diameter_mm")
    A_bolt = math.pi * d_bolt * d_bolt / 4.0
    ft_bolt = positive(params, "anchor_bolt_tensile_design_kN") if "anchor_bolt_tensile_design_kN" in params else 0.0
    fc_conc = positive(params, "concrete_fc_MPa")
    f, _fv = _fy_of(params, max(tp, 16.0))
    embed = positive(params, "embed_depth_mm") if "embed_depth_mm" in params else 0.0
    beta_loc = ranged(params, "concrete_bearing_factor", 1.0, 2.0) if "concrete_bearing_factor" in params else 1.0

    # 底板下混凝土承压：偏心 e 超 Lp/6 时按梯形/三角形分布（GB 50017 §12.7 筛查）
    e = M * 1000.0 / N if N > 0 else 0.0  # mm
    A_base = Lp * Bp
    sigma_avg = N * 1000.0 / A_base
    if e <= Lp / 6.0:
        sigma_max = sigma_avg * (1.0 + 6.0 * e / Lp)
    else:
        # 三角形分布，承压区 a=3(Lp/2-e)
        a_zone = 3.0 * (Lp / 2.0 - e)
        if a_zone <= 0:
            sigma_max = float("inf")
        else:
            sigma_max = 2.0 * N * 1000.0 / (a_zone * Bp)
    bearing_cap = beta_loc * fc_conc
    # 底板悬臂弯矩与所需厚度：悬臂 c=(Lp-hc)/2，按 Mb = σmax·c²/2 反算 tp,req
    c_cant = max((Lp - hc) / 2.0, 0.0)
    Mb = sigma_max * c_cant * c_cant / 2.0 if math.isfinite(sigma_max) else float("inf")
    tp_req = math.sqrt(6.0 * Mb / f) if math.isfinite(Mb) else float("inf")
    # 受拉侧锚栓拉力（偏心超核心时）
    if e > Lp / 6.0:
        a_zone = 3.0 * (Lp / 2.0 - e)
        N_bolt = (N * e - 0.5 * N * (Lp / 2.0 - a_zone / 3.0)) if a_zone > 0 else N * e
        # 简化：T = N·(e - Lp/2 + a/3) / (Lp/2 - a/3) 量级，取受拉合力近似
        T_total = max(N * (e - Lp / 6.0) / max(Lp / 2.0, 1.0) * 1000.0, 0.0)
    else:
        T_total = 0.0
    checks = [
        check_le("底板下混凝土承压应力(MPa)", sigma_max, bearing_cap, "MPa"),
        check_ge("底板厚度(mm)", tp, tp_req, "mm"),
    ]
    results = {"e_mm": e, "sigma_max_MPa": sigma_max, "bearing_cap_MPa": bearing_cap,
               "tp_req_mm": tp_req, "c_cant_mm": c_cant, "T_total_kN": T_total / 1000.0,
               "base_type": btype}
    if ft_bolt > 0:
        cap_bolt = nb * ft_bolt
        checks.append(check_le("受拉侧锚栓总拉力(kN)", T_total / 1000.0, cap_bolt, "kN"))
        results["anchor_bolt_cap_kN"] = cap_bolt
    # 剪力由抗剪键/摩阻承担：底板与混凝土摩擦力 μN，μ 取 0.4 筛查
    mu_fric = 0.4
    friction_cap = mu_fric * N
    checks.append(check_le("柱脚水平剪力(kN)", V, friction_cap, "kN"))
    results["friction_cap_kN"] = friction_cap
    if btype == "embedded":
        # §12.7：实腹柱埋深 ≥2.5hc、格构柱 ≥3.0hc 此处按实腹筛查并在构造中提示格构
        embed_req = 2.5 * hc
        checks.append(check_ge("埋入式柱脚埋深(mm)", embed, embed_req, "mm"))
        results["embed_req_mm"] = embed_req
    return CalcResult(
        "structural.steel_column_base", "structural", "外露式/埋入式钢柱脚设计校核",
        ["GB 50017-2017"],
        [f"{'外露式' if btype == 'exposed' else '埋入式'}柱脚：偏心 e={e:.1f}mm，σmax={sigma_max:.2f}MPa≤βc·fc={bearing_cap:.2f}MPa（β={beta_loc:g}，§12.7 局部承压）；"
         f"底板悬臂 c={c_cant:.1f}mm 所需 tp,req={tp_req:.2f}mm≤实配 {tp:g}mm；锚栓 {nb}×d{d_bolt:g} 受拉合力 {T_total/1000:.2f}kN；水平剪力由摩擦 {mu_fric}N={friction_cap:.1f}kN 承担筛查。"
         + ("埋深≥2.5hc（实腹；格构柱≥3.0hc）。" if btype == "embedded" else "")
         + "正式须按底板弯矩分区、地脚螺栓群与抗剪键复核。"],
        dict(params),
        results,
        checks,
    )


# ---------------------------------------------------------------- 11. 空间网架杆件与球节点
def space_truss_ball_joint(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "steel_grade", "member_force_kN", "member_type",
        "effective_length_m", "joint_type", "ball_diameter_mm", "ball_thickness_mm",
        "tube_diameter_mm", "bolt_diameter_mm", "bolt_tensile_design_kN",
        "correction_factor", "member_count",
    })
    sec = _section(params)
    g = _section_geom(sec)
    # tube 家族才有外径信息；非管截面以 h_mm 近似外径并在假设中声明
    f, _fv = _fy_of(params, max(g["tf"], 16.0))
    N = positive(params, "member_force_kN")
    mtype = params.get("member_type", "compression")
    if not isinstance(mtype, str) or mtype.strip().lower() not in ("compression", "tension"):
        raise EngineeringCalcError("param_out_of_range", "member_type 须为 compression/tension", {"param": "member_type"})
    mtype = mtype.strip().lower()
    Leff = positive(params, "effective_length_m")
    jtype = params.get("joint_type", "welded_ball")
    if not isinstance(jtype, str) or jtype.strip().lower() not in ("welded_ball", "bolted_ball"):
        raise EngineeringCalcError("param_out_of_range", "joint_type 须为 welded_ball/bolted_ball", {"param": "joint_type"})
    jtype = jtype.strip().lower()
    D = positive(params, "ball_diameter_mm") if "ball_diameter_mm" in params else max(g["h"], 120.0)
    tb = positive(params, "ball_thickness_mm") if "ball_thickness_mm" in params else 8.0
    d_tube = positive(params, "tube_diameter_mm") if "tube_diameter_mm" in params else g["h"]
    eta_c = ranged(params, "correction_factor", 0.5, 1.0) if "correction_factor" in params else 0.9
    d_bolt = positive(params, "bolt_diameter_mm") if "bolt_diameter_mm" in params else 20.0
    ft_bolt = positive(params, "bolt_tensile_design_kN") if "bolt_tensile_design_kN" in params else 0.0

    i_sec = math.sqrt(g["Ix"] / g["A"]) if g["A"] > 0 else 0.0
    lam = Leff * 1000.0 / i_sec if i_sec > 0 else float("inf")
    phi = phi_stability(lam, fy_MPa=235.0 if f <= 235 else 355.0)
    cap_member = phi * g["A"] * f / 1000.0 if mtype == "compression" else g["A"] * f / 1000.0
    if jtype == "welded_ball":
        # JGJ 7-2010 §6.2.4(1)：焊接空心球受压 Nc=(0.29+0.54d/D)πtdfηc，受拉 Nt 按受压同式筛查
        cap_ball = (0.29 + 0.54 * d_tube / D) * math.pi * tb * d_tube * f * eta_c / 1000.0
        cap_joint = cap_ball
    else:
        if ft_bolt <= 0:
            raise EngineeringCalcError("missing_param", "螺栓球节点须提供 bolt_tensile_design_kN", {"param": "bolt_tensile_design_kN"})
        cap_joint = ft_bolt
    lam_lim = 180.0 if mtype == "compression" else 300.0
    checks = [
        check_le("杆件长细比 λ", lam, lam_lim, "-"),
        check_le("杆件轴力承载力(kN)", N, cap_member, "kN"),
        check_le("球节点承载力(kN)", N, cap_joint, "kN"),
    ]
    return CalcResult(
        "structural.space_truss_ball_joint", "structural", "空间网架杆件稳定与球节点承载力",
        ["JGJ 7-2010"],
        [f"{sec.get('spec')} 杆件 {mtype}，有效长度 {Leff:g}m λ={lam:.1f}≤{lam_lim:g}（压杆≤180、拉杆≤300），φ={phi:.4f}，杆件承载力 {cap_member:.1f}kN；"
         + (f"焊接空心球 Nc=(0.29+0.54d/D)πtdfηc={cap_joint:.1f}kN（D={D:g} t={tb:g} d={d_tube:g} ηc={eta_c:g}，JGJ 7 §6.2.4）。" if jtype == "welded_ball"
            else f"螺栓球高强螺栓抗拉设计值 {cap_joint:g}kN（d{d_bolt:g}），杆力 {N:g}kN。")
         + "正式须按受压区壁厚与封板/套筒构造复核。"],
        dict(params),
        {"lambda": lam, "phi": phi, "member_cap_kN": cap_member, "joint_cap_kN": cap_joint,
         "member_type": mtype, "joint_type": jtype, "f_MPa": f},
        checks,
    )


# ---------------------------------------------------------------- 12. 门式刚架斜梁与摇摆柱
def portal_frame_rafter(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "steel_grade", "rafter_moment_kNm", "rafter_shear_kN",
        "out_of_plane_length_m", "column_axial_kN", "column_length_m",
        "span_m", "deflection_mm", "deflection_divisor", "tie_system_type",
    })
    sec = _section(params)
    g = _section_geom(sec)
    f, fv = _fy_of(params, max(g["tf"], 16.0))
    M = positive(params, "rafter_moment_kNm")
    V = positive(params, "rafter_shear_kN")
    L_out = positive(params, "out_of_plane_length_m")
    Nc = positive(params, "column_axial_kN")
    Lc = positive(params, "column_length_m")
    Lspan = positive(params, "span_m")
    delta = positive(params, "deflection_mm") if "deflection_mm" in params else 0.0
    div = positive(params, "deflection_divisor") if "deflection_divisor" in params else 240.0
    tie = params.get("tie_system_type", "flexible")
    if not isinstance(tie, str) or tie.strip().lower() not in ("flexible", "rigid"):
        raise EngineeringCalcError("param_out_of_range", "tie_system_type 须为 flexible/rigid", {"param": "tie_system_type"})
    tie = tie.strip().lower()

    # 斜梁抗弯（GB 51022-2015 §5.2 筛查）：σ=M/(γx·Wx)≤f；抗剪 τ=V·S/(I·tw) 以 h0tw 近似 τ≈1.5V/(h0tw)
    gamma_x = 1.05
    sigma = M * 1e6 / (gamma_x * g["Wx"]) if g["Wx"] > 0 else float("inf")
    tau = 1.5 * V * 1000.0 / (g["h0"] * g["tw"]) if g["h0"] * g["tw"] > 0 else float("inf")
    # 平面外稳定：λy_out = L_out/iy，φy 按附录D
    iy = math.sqrt(g["Iy"] / g["A"]) if g["A"] > 0 else 1.0
    lam_out = L_out * 1000.0 / iy if iy > 0 else float("inf")
    phi_y = phi_stability(lam_out, fy_MPa=235.0 if f <= 235 else 355.0)
    # 摇摆柱轴压稳定（GB 51022 §5.3）：λc=Lc/ic，φc 同曲线
    ic = math.sqrt(g["Ix"] / g["A"]) if g["A"] > 0 else 1.0
    lam_c = Lc * 1000.0 / ic if ic > 0 else float("inf")
    phi_c = phi_stability(lam_c, fy_MPa=235.0 if f <= 235 else 355.0)
    cap_col = phi_c * g["A"] * f / 1000.0
    defl_lim = Lspan * 1000.0 / div if div > 0 else 0.0
    checks = [
        check_le("斜梁抗弯应力(MPa)", sigma, f, "MPa"),
        check_le("斜梁腹板抗剪应力(MPa)", tau, fv, "MPa"),
        check_le("摇摆柱轴压稳定承载力(kN)", Nc, cap_col, "kN"),
        check_le("摇摆柱长细比 λc", lam_c, 220.0, "-"),
    ]
    if delta > 0:
        checks.append(check_le("斜梁竖向挠度(mm)", delta, defl_lim, "mm"))
    return CalcResult(
        "structural.portal_frame_rafter", "structural", "门式刚架斜梁与摇摆柱校核",
        ["GB 51022-2015"],
        [f"{sec.get('spec')} f={f:g}MPa fv={fv:g}MPa；斜梁 σ=M/(1.05Wx)={sigma:.1f}MPa、τ≈1.5V/(h0tw)={tau:.1f}MPa（GB 51022-2015 §5.2 筛查）；"
         f"平面外 λout={lam_out:.1f} φy={phi_y:.4f}（隅撑/系杆 {tie}）；摇摆柱 λc={lam_c:.1f}≤220、φc={phi_c:.4f} 承载力 {cap_col:.1f}kN；挠度限 L/{div:g}={defl_lim:.1f}mm。"
         "变截面楔形梁正式须按控制截面与平面外稳定复核。"],
        dict(params),
        {"sigma_MPa": sigma, "tau_MPa": tau, "lambda_out": lam_out, "phi_y": phi_y,
         "lambda_col": lam_c, "phi_col": phi_c, "column_cap_kN": cap_col,
         "deflection_limit_mm": defl_lim, "f_MPa": f, "fv_MPa": fv},
        checks,
    )


__all__ = [
    "steel_beam_stability",
    "steel_plate_compactness",
    "steel_panel_zone",
    "steel_column_base",
    "space_truss_ball_joint",
    "portal_frame_rafter",
]
