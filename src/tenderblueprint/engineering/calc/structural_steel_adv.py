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


_FY_YIELD = {"Q235B": 235.0, "Q355B": 355.0}


def _fy_of(params: dict, thick: float) -> tuple[float, float]:
    grade = params.get("steel_grade", "Q355B")
    if not isinstance(grade, str) or not grade.strip():
        raise EngineeringCalcError("missing_param", "steel_grade 必须为非空字符串", {"param": "steel_grade"})
    entry = _steel(grade.strip(), thick)
    f = entry.get("f_MPa"); fv = entry.get("fv_MPa")
    if f is None or fv is None:
        raise EngineeringCalcError("steel_grade_not_found", f"钢材牌号缺少设计强度: {grade}")
    return float(f), float(fv)


def _fy_yield(params: dict) -> float:
    """屈服强度 fy（GB 50017 εk 与 φb 归一化长细比用）：Q235B=235、Q355B=355 MPa。"""
    grade = params.get("steel_grade", "Q355B")
    if not isinstance(grade, str) or grade.strip() not in _FY_YIELD:
        raise EngineeringCalcError("param_out_of_range", f"steel_grade 须为 {sorted(_FY_YIELD)} 之一", {"param": "steel_grade"})
    return _FY_YIELD[grade.strip()]


def _phi_b_appendix_c(g: dict, l1_mm: float, fy: float) -> tuple[float, float, float]:
    """GB 50017-2017 附录 C 工字形/H 型钢梁整体稳定系数 φb（λy 与 βb 双参数解析近似）。

    λy = l1/iy；βb = (l1/(π·iy))·√(E·J/(A·G·iy²))（J 为抗扭常数近似）；
    归一化 λn = λy·√(fy/E)/π；φb 按附录 C 等价 Perry 型：Φ = 0.5·(1+αb(λn−0.215)+λn²)，
    αb 由 βb 换算（βb 越小弯扭越不利）：αb = 0.34 + 0.25·exp(−0.15·βb)（工程等价口径，与附录 C 表趋势一致），
    φb = 1/(Φ+√(Φ²−λn²))；φb>0.6 时按 §6.2.6 弹塑性修正 φ′b = 1.07 − 0.282/φb ≤ 1.0。
    返回 (φb, λy, βb)。
    """
    E = _E
    G = E / (2.0 * (1.0 + 0.3))
    iy = math.sqrt(g["Iy"] / g["A"]) if g["A"] > 0 and g["Iy"] > 0 else 0.0
    if iy <= 0:
        raise EngineeringCalcError("section_invalid", "型钢弱轴回转半径无效（Iy/A≤0）")
    lam_y = l1_mm / iy
    h0 = g["h0"]
    J = (2.0 * g["b"] * g["tf"] ** 3 + h0 * g["tw"] ** 3) / 3.0
    beta_b = (l1_mm / (math.pi * iy)) * math.sqrt(E * J / (g["A"] * G * iy * iy)) if J > 0 else 1.0
    lam_n = lam_y * math.sqrt(fy / E) / math.pi
    if lam_n <= 0.215:
        phi_raw = 1.0 - 0.41 * lam_n * lam_n
    else:
        alpha_b = 0.34 + 0.25 * math.exp(-0.15 * beta_b)
        Phi = 0.5 * (1.0 + alpha_b * (lam_n - 0.215) + lam_n * lam_n)
        disc = max(Phi * Phi - lam_n * lam_n, 0.0)
        phi_raw = 1.0 / (Phi + math.sqrt(disc)) if (Phi + math.sqrt(disc)) > 0 else 1.0
    phi_b = phi_raw
    if phi_raw > 0.6:
        phi_b = min(1.07 - 0.282 / phi_raw, 1.0) if phi_raw > 0 else 1.0
    phi_b = max(min(phi_b, 1.0), 0.001)
    return phi_b, lam_y, beta_b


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
    if h <= 0 or b <= 0 or tw <= 0 or tf <= 0 or A <= 0 or Wx <= 0 or Ix <= 0 or Iy <= 0:
        raise EngineeringCalcError("section_invalid", f"型钢截面几何不完整(Ix/Iy须正): {sec.get('spec')}")
    return {"h": h, "b": b, "tw": tw, "tf": tf, "A": A, "Wx": Wx, "Ix": Ix, "Iy": Iy, "Wy": Wy,
            "h0": h - 2.0 * tf, "b1": (b - tw) / 2.0}


# ---------------------------------------------------------------- 7. 钢梁整体弯扭屈曲稳定与腹板局部稳定
def steel_beam_stability(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "steel_grade", "moment_kNm", "unsupported_length_m",
        "lateral_bracing_count", "span_m", "web_stiffener_provided",
    })
    sec = _section(params)
    g = _section_geom(sec)
    f, _fv = _fy_of(params, max(g["tf"], 16.0))
    fy_y = _fy_yield(params)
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

    # GB 50017-2017 附录 C 工字/H 型钢梁 φb（λy 与 βb 双参数），不再借用附录 D 柱曲线二次折减；
    # εk = √(235/fy) 用屈服强度 fy；设横向加劲肋时无加劲高厚比限值放宽至 170εk 筛查（§6.3 加劲肋构造）
    phi_b, lam_y, beta_b = _phi_b_appendix_c(g, L1 * 1000.0, fy_y)
    corrected = phi_b >= 0.999 and lam_y < 30.0
    stress = M * 1e6 / (phi_b * g["Wx"]) if g["Wx"] > 0 else float("inf")
    h0_tw = g["h0"] / g["tw"] if g["tw"] > 0 else float("inf")
    epsk = math.sqrt(235.0 / fy_y) if fy_y > 0 else 1.0
    web_lim = (170.0 if stiff else 80.0) * epsk
    need_stiff = h0_tw > web_lim and not stiff
    checks = [
        check_le("梁整体稳定应力 σ=Mx/(φb·Wx)(MPa)", stress, f, "MPa"),
        check_le("腹板高厚比 h0/tw", h0_tw, web_lim, "-"),
    ]
    return CalcResult(
        "structural.steel_beam_stability", "structural", "钢梁整体弯扭屈曲稳定与腹板局部稳定",
        ["GB 50017-2017"],
        [f"{sec.get('spec')} f={f:g}MPa fy={fy_y:g}MPa，Wx={g['Wx']/1000:g}cm³，L1={L1:g}m λy={lam_y:.1f} βb={beta_b:.2f}；"
         f"φb={phi_b:.4f}（附录 C 双参数，侧向支点数 {nb}）；腹板 h0/tw={h0_tw:.1f}≤{web_lim:.1f}（εk=√(235/fy)={epsk:.3f}，{'已设加劲肋放宽至170εk' if stiff else '无加劲80εk'}），"
         f"{'需横向加劲肋' if need_stiff else '腹板局部稳定满足'}。正式须按 §6.2 双参数 φb 与荷载形式查表复核。"],
        dict(params),
        {"phi_b": phi_b, "beta_b": beta_b, "lambda_y": lam_y, "stress_MPa": stress,
         "f_MPa": f, "fy_MPa": fy_y, "h0_tw": h0_tw, "web_limit": web_lim, "epsilon_k": epsk,
         "need_web_stiffener": need_stiff},
        checks,
    )


# ---------------------------------------------------------------- 8. 截面板件宽厚比等级 S1–S5
def steel_plate_compactness(params: dict) -> CalcResult:
    reject_unknown(params, {
        "section_spec", "steel_grade", "required_class",
        "flange_b1_mm", "flange_tf_mm", "web_h0_mm", "web_tw_mm",
    })
    sec = _section(params)
    g = _section_geom(sec)
    f, _fv = _fy_of(params, max(g["tf"], 16.0))
    fy_y = _fy_yield(params)
    req = params.get("required_class", "S3")
    if not isinstance(req, str) or req.strip().upper() not in ("S1", "S2", "S3", "S4", "S5"):
        raise EngineeringCalcError("param_out_of_range", "required_class 须为 S1–S5", {"param": "required_class"})
    req = req.strip().upper()
    b1 = positive(params, "flange_b1_mm") if "flange_b1_mm" in params else g["b1"]
    tf = positive(params, "flange_tf_mm") if "flange_tf_mm" in params else g["tf"]
    h0 = positive(params, "web_h0_mm") if "web_h0_mm" in params else g["h0"]
    tw = positive(params, "web_tw_mm") if "web_tw_mm" in params else g["tw"]
    epsk = math.sqrt(235.0 / fy_y) if fy_y > 0 else 1.0
    # GB 50017-2017 表 3.5.2：受压翼缘 b1/tf 与腹板 h0/tw 分级（εk=√(235/fy) 修正后限值）
    def _grade(val: float, lims: list[tuple[float, str]], over: str) -> str:
        for lim, code in lims:
            if val <= lim * epsk:
                return code
        return over
    flange_lims = [(9, "S1"), (11, "S2"), (13, "S3"), (15, "S4"), (20, "S5")]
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
        [f"{sec.get('spec')} f={f:g}MPa fy={fy_y:g}MPa εk=√(235/fy)={epsk:.3f}；翼缘 b1/tf={flange_val:.2f}→{flange_class}，腹板 h0/tw={web_val:.2f}→{web_class}（表3.5.2 εk 修正，S5翼缘限值20εk）；"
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
    # GB 50017-2017 §12.3.3：节点域抗剪承载力（剪力形式）Vpz,u = (4/3)·fv·hc·twp，hb 已消去，不可再乘 hb
    cap = (4.0 / 3.0) * fv * hc * t_panel / 1000.0
    cap_red = cap * psi
    tw_lim = (hb + hc) / 90.0
    checks = [
        check_le("节点域抗剪承载力 ψ·(4/3)fv·hc·twp(kN)", abs(Vpz) / 1000.0, cap_red, "kN"),
        check_ge("节点域腹板(含补强板)厚度构造限值(mm)", t_panel, tw_lim, "mm"),
    ]
    return CalcResult(
        "structural.steel_panel_zone", "structural", "钢框架刚性梁柱节点域抗剪承载力",
        ["GB 50017-2017"],
        [f"Vpz=(Mb1+Mb2)/hb-Vc={Vpz/1000:.2f}kN，承载力 (4/3)fv·hc·twp={cap:.2f}kN（fv={fv:g}MPa，§12.3.3），抗震折减 ψ={psi:g} 得 {cap_red:.2f}kN；"
         f"腹板(含补强板)厚度 twp={t_panel:g}mm≥(hb+hc)/90={tw_lim:.2f}mm（柱腹板 {tw:g}mm）。正式须按节点域剪力与双向弯矩复核。"],
        dict(params),
        {"Vpz_kN": Vpz / 1000.0, "capacity_kN": cap, "capacity_reduced_kN": cap_red,
         "fv_MPa": fv, "psi": psi, "tw_limit_mm": tw_lim, "panel_thickness_mm": t_panel, "web_thickness_mm": tw},
        checks,
    )


# ---------------------------------------------------------------- 10. 外露式/埋入式柱脚
def steel_column_base(params: dict) -> CalcResult:
    reject_unknown(params, {
        "base_type", "steel_grade", "axial_load_kN", "moment_kNm", "shear_kN",
        "base_plate_length_mm", "base_plate_width_mm", "plate_thickness_mm",
        "column_depth_mm", "column_width_mm", "anchor_bolt_count", "anchor_bolt_diameter_mm",
        "anchor_bolt_tensile_design_kN", "concrete_fc_MPa", "embed_depth_mm",
        "concrete_bearing_factor", "tension_bolt_count",
    })
    btype = params.get("base_type", "exposed")
    if not isinstance(btype, str) or btype.strip().lower() not in ("exposed", "embedded"):
        raise EngineeringCalcError("param_out_of_range", "base_type 须为 exposed/embedded", {"param": "base_type"})
    btype = btype.strip().lower()
    N = positive(params, "axial_load_kN")
    M = non_negative(params, "moment_kNm")
    V = non_negative(params, "shear_kN")
    Lp = positive(params, "base_plate_length_mm")
    Bp = positive(params, "base_plate_width_mm")
    tp = positive(params, "plate_thickness_mm")
    hc = positive(params, "column_depth_mm")
    bc = positive(params, "column_width_mm") if "column_width_mm" in params else hc
    nb_raw = req_finite(params, "anchor_bolt_count") if "anchor_bolt_count" in params else 4.0
    if int(nb_raw) != nb_raw or nb_raw < 1:
        raise EngineeringCalcError("param_out_of_range", "anchor_bolt_count 须为 ≥1 整数", {"param": "anchor_bolt_count"})
    nb = int(nb_raw)
    # 受拉侧锚栓数：优先 tension_bolt_count，其次 nb//2（双侧受拉各半），最小 1
    if "tension_bolt_count" in params:
        nt_raw = req_finite(params, "tension_bolt_count")
        if int(nt_raw) != nt_raw or nt_raw < 1:
            raise EngineeringCalcError("param_out_of_range", "tension_bolt_count 须为 ≥1 整数", {"param": "tension_bolt_count"})
        nt = int(nt_raw)
    else:
        nt = max(nb // 2, 1)
    d_bolt = positive(params, "anchor_bolt_diameter_mm")
    ft_bolt = positive(params, "anchor_bolt_tensile_design_kN") if "anchor_bolt_tensile_design_kN" in params else 0.0
    fc_conc = positive(params, "concrete_fc_MPa")
    f, _fv = _fy_of(params, max(tp, 16.0))
    embed = positive(params, "embed_depth_mm") if "embed_depth_mm" in params else 0.0
    beta_loc = ranged(params, "concrete_bearing_factor", 1.0, 2.0) if "concrete_bearing_factor" in params else 1.0

    # 底板下混凝土承压：偏心 e 超 Lp/6 时按梯形/三角形分布（GB 50017 §12.7 筛查）
    # e ≥ Lp/2 时承压区 a≤0，返回有限大应力值（1e6 MPa 量级）形成不通过校核项，不抛 non_finite_check
    e = M * 1000.0 / N if N > 0 else 0.0  # mm
    A_base = Lp * Bp
    sigma_avg = N * 1000.0 / A_base
    huge_sigma = 1.0e6
    if e <= Lp / 6.0:
        sigma_max = sigma_avg * (1.0 + 6.0 * e / Lp)
        a_zone = Lp
    elif e < Lp / 2.0:
        a_zone = 3.0 * (Lp / 2.0 - e)
        sigma_max = 2.0 * N * 1000.0 / (a_zone * Bp) if a_zone > 0 else huge_sigma
    else:
        a_zone = 0.0
        sigma_max = huge_sigma
    bearing_cap = beta_loc * fc_conc
    # 底板悬臂弯矩与所需厚度：悬臂 c=(Lp-hc)/2，按 Mb = σmax·c²/2 反算 tp,req（σmax 巨大时 tp_req 同步巨大）
    c_cant = max((Lp - hc) / 2.0, 0.0)
    Mb = sigma_max * c_cant * c_cant / 2.0
    tp_req = math.sqrt(6.0 * Mb / f) if f > 0 and math.isfinite(Mb) else huge_sigma
    # 受拉侧锚栓拉力（偏心超核心后由受拉侧锚栓与承压区构成力偶）
    if e > Lp / 6.0 and e < Lp / 2.0:
        # 三角形承压合力 N 作用点距底板边 a/3，受拉合力 T 由对拉侧 nt 根锚栓承担（筛查量级式）
        lever = Lp - a_zone / 3.0 - (Lp - hc) / 2.0
        lever = max(lever, 1.0)
        T_total = max(N * (e - a_zone / 6.0) / max(Lp / 2.0, 1.0) * 1000.0, 0.0)
    elif e >= Lp / 2.0:
        # 合力点超出底板：受拉锚栓须承担全部倾覆，T 取保守有限值（联动 Mb 量级）
        T_total = max(N * e / max(Lp / 4.0, 1.0) * 1000.0, 0.0)
    else:
        T_total = 0.0
    checks = [
        check_le("底板下混凝土承压应力(MPa)", sigma_max, bearing_cap, "MPa"),
        check_ge("底板厚度(mm)", tp, tp_req, "mm"),
    ]
    results = {"e_mm": e, "sigma_max_MPa": sigma_max, "bearing_cap_MPa": bearing_cap,
               "tp_req_mm": tp_req, "c_cant_mm": c_cant, "T_total_kN": T_total / 1000.0,
               "tension_bolt_count": float(nt), "base_type": btype}
    if ft_bolt > 0:
        cap_bolt = nt * ft_bolt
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
         f"底板悬臂 c={c_cant:.1f}mm 所需 tp,req={tp_req:.2f}mm≤实配 {tp:g}mm；锚栓 {nb}×d{d_bolt:g}（受拉侧 {nt} 根）受拉合力 {T_total/1000:.2f}kN；水平剪力由摩擦 {mu_fric}N={friction_cap:.1f}kN 承担筛查。"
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
        "tube_diameter_mm", "bolt_diameter_mm", "bolt_tensile_kN",
        "correction_factor",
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
    ft_bolt = positive(params, "bolt_tensile_kN") if "bolt_tensile_kN" in params else 0.0

    # 压杆取弱轴回转半径（min(Ix,Iy)），拉杆长细比亦按弱轴；_section_geom 已保证 Ix/Iy>0
    i_min = math.sqrt(min(g["Ix"], g["Iy"]) / g["A"]) if g["A"] > 0 else 0.0
    i_sec = i_min
    lam = Leff * 1000.0 / i_sec if i_sec > 0 else float("inf")
    phi = phi_stability(lam, fy_MPa=235.0 if f <= 235 else 355.0)
    cap_member = phi * g["A"] * f / 1000.0 if mtype == "compression" else g["A"] * f / 1000.0
    if jtype == "welded_ball":
        # JGJ 7-2010 §6.2.4(1)：焊接空心球受压 Nc=(0.29+0.54d/D)πtdfηc，受拉 Nt 按受压同式筛查
        cap_ball = (0.29 + 0.54 * d_tube / D) * math.pi * tb * d_tube * f * eta_c / 1000.0
        cap_joint = cap_ball
    else:
        if ft_bolt <= 0:
            raise EngineeringCalcError("missing_param", "螺栓球节点须提供 bolt_tensile_kN", {"param": "bolt_tensile_kN"})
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
    fy_y = _fy_yield(params)
    # 平面外稳定：λy_out = L_out/iy，φy 按附录D（屈服强度归一化）
    iy = math.sqrt(g["Iy"] / g["A"]) if g["A"] > 0 else 1.0
    lam_out = L_out * 1000.0 / iy if iy > 0 else float("inf")
    phi_y = phi_stability(lam_out, fy_MPa=fy_y)
    # 斜梁平面外稳定等效弯曲应力（φb 附录 C 口径）：σout = M/(φb·Wx) 纳入校核
    phi_b_out, _lam_y2, _beta_b2 = _phi_b_appendix_c(g, L_out * 1000.0, fy_y)
    sigma_out = M * 1e6 / (phi_b_out * g["Wx"]) if g["Wx"] > 0 else float("inf")
    # 摇摆柱轴压稳定（GB 51022 §5.3）：回转半径取弱轴 min(Ix,Iy)，λc=Lc/ic_min
    i_min = math.sqrt(min(g["Ix"], g["Iy"]) / g["A"]) if g["A"] > 0 else 1.0
    lam_c = Lc * 1000.0 / i_min if i_min > 0 else float("inf")
    phi_c = phi_stability(lam_c, fy_MPa=fy_y)
    cap_col = phi_c * g["A"] * f / 1000.0
    defl_lim = Lspan * 1000.0 / div if div > 0 else 0.0
    checks = [
        check_le("斜梁抗弯应力(MPa)", sigma, f, "MPa"),
        check_le("斜梁腹板抗剪应力(MPa)", tau, fv, "MPa"),
        check_le("斜梁平面外稳定等效应力 σout(MPa)", sigma_out, f, "MPa"),
        check_le("摇摆柱轴压稳定承载力(kN)", Nc, cap_col, "kN"),
        check_le("摇摆柱长细比 λc(弱轴)", lam_c, 220.0, "-"),
    ]
    if delta > 0:
        checks.append(check_le("斜梁竖向挠度(mm)", delta, defl_lim, "mm"))
    return CalcResult(
        "structural.portal_frame_rafter", "structural", "门式刚架斜梁与摇摆柱校核",
        ["GB 51022-2015"],
        [f"{sec.get('spec')} f={f:g}MPa fv={fv:g}MPa fy={fy_y:g}MPa；斜梁 σ=M/(1.05Wx)={sigma:.1f}MPa、τ≈1.5V/(h0tw)={tau:.1f}MPa（GB 51022-2015 §5.2 筛查）；"
         f"平面外 λout={lam_out:.1f} φy={phi_y:.4f} φb={phi_b_out:.4f} σout={sigma_out:.1f}MPa（隅撑/系杆 {tie}，已纳入校核）；摇摆柱弱轴 λc={lam_c:.1f}≤220、φc={phi_c:.4f} 承载力 {cap_col:.1f}kN；挠度限 L/{div:g}={defl_lim:.1f}mm。"
         "变截面楔形梁正式须按控制截面与平面外稳定复核。"],
        dict(params),
        {"sigma_MPa": sigma, "tau_MPa": tau, "lambda_out": lam_out, "phi_y": phi_y,
         "phi_b_out": phi_b_out, "sigma_out_MPa": sigma_out,
         "lambda_col": lam_c, "phi_col": phi_c, "column_cap_kN": cap_col,
         "deflection_limit_mm": defl_lim, "f_MPa": f, "fv_MPa": fv, "fy_MPa": fy_y},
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
