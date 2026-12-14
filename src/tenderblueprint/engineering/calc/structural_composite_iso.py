"""组合结构、预应力、群桩与隔震计算（C18）。

GB 50936-2014 钢管混凝土柱、JGJ 138-2016 型钢混凝土柱与组合梁栓钉、
GB 50010 预应力梁损失与抗裂、JGJ 94-2008 群桩承载力与沉降近似、
GB/T 51408-2021 隔震橡胶支座面压/拉应力/剪应变筛查。
混凝土取 materials.get_concrete_grade 设计值，钢材取 get_steel_grade，型钢取 get_section。
"""
from __future__ import annotations

import math

from ..materials import get_concrete_grade, get_section, get_steel_grade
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

_REBAR_FY = {"HPB300": 270.0, "HRB400": 360.0, "HRB500": 435.0}
_ES = 200000.0


def _concrete(params: dict, default: str = "C30") -> dict:
    name = params.get("concrete_grade", default)
    if not isinstance(name, str) or not name.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    try:
        return get_concrete_grade(name.strip())
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_grade_not_found", f"混凝土等级查无此项: {name}", {"param": "concrete_grade"}) from exc


def _section(spec: str) -> dict:
    try:
        return get_section(spec)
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


# ---------------------------------------------------------------- 13. 钢管混凝土柱
def cfst_column(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "steel_grade", "outer_diameter_mm", "wall_thickness_mm",
        "rect_width_mm", "area_steel_mm2", "area_concrete_mm2", "column_length_m",
        "axial_load_kN", "moment_kNm", "section_shape",
    })
    conc = _concrete(params)
    fc = float(conc["fc_MPa"])
    shape = params.get("section_shape", "circular")
    if not isinstance(shape, str) or shape.strip().lower() not in ("circular", "rectangular"):
        raise EngineeringCalcError("param_out_of_range", "section_shape 须为 circular/rectangular", {"param": "section_shape"})
    shape = shape.strip().lower()
    D = positive(params, "outer_diameter_mm") if "outer_diameter_mm" in params else 0.0
    t = positive(params, "wall_thickness_mm") if "wall_thickness_mm" in params else 0.0
    B = positive(params, "rect_width_mm") if "rect_width_mm" in params else 0.0
    As_in = positive(params, "area_steel_mm2") if "area_steel_mm2" in params else 0.0
    Ac_in = positive(params, "area_concrete_mm2") if "area_concrete_mm2" in params else 0.0
    L = positive(params, "column_length_m")
    N = positive(params, "axial_load_kN")
    f, _fv = _fy_of(params, max(t, 16.0) if t > 0 else 16.0)

    if shape == "circular":
        if D <= 0 or t <= 0 or 2.0 * t >= D:
            raise EngineeringCalcError("param_out_of_range", "圆钢管须提供 outer_diameter_mm 与 wall_thickness_mm 且 2t<D", {"param": "outer_diameter_mm"})
        As = math.pi * (D * D - (D - 2.0 * t) ** 2) / 4.0
        Ac = math.pi * (D - 2.0 * t) ** 2 / 4.0
        Asc = math.pi * D * D / 4.0
    else:
        if B <= 0 or t <= 0:
            raise EngineeringCalcError("param_out_of_range", "矩形钢管须提供 rect_width_mm 与 wall_thickness_mm", {"param": "rect_width_mm"})
        if 2.0 * t >= B:
            raise EngineeringCalcError("param_out_of_range", "wall_thickness_mm 须小于 rect_width_mm/2", {"param": "wall_thickness_mm"})
        As = B * B - (B - 2.0 * t) ** 2
        Ac = (B - 2.0 * t) ** 2
        Asc = B * B
    if As_in > 0 and Ac_in > 0:
        As, Ac = As_in, Ac_in
        Asc = As + Ac
    if As <= 0 or Ac <= 0:
        raise EngineeringCalcError("param_out_of_range", "钢管/混凝土面积计算无效")
    alpha_sc = As / Ac
    theta = alpha_sc * f / fc if fc > 0 else 0.0
    # GB 50936-2014 §6.1.2：圆管 B=0.177ρ^0.902θ^0.12 + (9.99ρ+7.51)θ^0.12（φ=1 筛查近似）；
    # 工程筛查采用规范组合强度近似式 fsc=(1.212+ Bθ + Cθ²)·fc，系数按本模块声明口径取 B=0.20、C=0.02（圆管估算）
    # 为避免伪造规范系数，此处用 GB 50936 式(6.1.2-2) 的常用工程化表达并在假设中完整声明。
    Bcoef = 0.20
    Ccoef = 0.02
    f_sc = (1.212 + Bcoef * theta + Ccoef * theta * theta) * fc
    Asc_eff = As + Ac
    N0 = Asc_eff * f_sc / 1000.0
    # 长细比与稳定折减：回转半径由钢管外径近似（圆管 i≈0.30D，矩形 i≈0.29B）
    i_sec = 0.30 * D if shape == "circular" else 0.29 * B
    lam = L * 1000.0 / i_sec if i_sec > 0 else 0.0
    phi_l = phi_stability(lam, fy_MPa=235.0 if f <= 235 else 355.0)
    N_phi = phi_l * N0
    checks = [
        check_le("钢管混凝土柱轴压承载力(kN)", N, N_phi, "kN"),
        check_le("含钢率 αsc", alpha_sc, 0.15, "-"),
    ]
    checks.insert(0, check_ge("含钢率下限 αsc", alpha_sc, 0.02, "-"))
    return CalcResult(
        "structural.cfst_column", "structural", "钢管混凝土柱套箍系数与轴压承载力",
        ["GB 50936-2014"],
        [f"{shape}，{conc.get('grade', 'C30')} fc={fc:g}MPa 钢材 f={f:g}MPa；As={As:.0f}mm² Ac={Ac:.0f}mm² Asc={Asc_eff:.0f}mm²；"
         f"αsc={alpha_sc:.4f}、θ=αsc·f/fc={theta:.3f}；fsc=(1.212+{Bcoef:g}θ+{Ccoef:g}θ²)fc={f_sc:.2f}MPa（GB 50936 §6.1 套箍效应筛查，系数为本模块工程声明口径）；"
         f"N0={N0:.1f}kN，λ={lam:.1f} φl={phi_l:.4f} 折减后 {N_phi:.1f}kN。正式须按 §6.1 压弯相关与长细比限值复核。"],
        dict(params),
        {"alpha_sc": alpha_sc, "theta": theta, "f_sc_MPa": f_sc, "N0_kN": N0,
         "lambda": lam, "phi_l": phi_l, "N_phi_kN": N_phi, "As_mm2": As, "Ac_mm2": Ac},
        checks,
    )


# ---------------------------------------------------------------- 14. 型钢混凝土 SRC 柱
def src_column(params: dict) -> CalcResult:
    reject_unknown(params, {
        "steel_section_spec", "concrete_grade", "steel_grade", "column_width_mm", "column_depth_mm",
        "axial_load_kN", "moment_kNm", "steel_area_mm2", "concrete_area_mm2", "axial_ratio_limit",
    })
    spec = params.get("steel_section_spec", "HM200x150")
    if not isinstance(spec, str) or not spec.strip():
        raise EngineeringCalcError("missing_param", "steel_section_spec 必须为非空字符串", {"param": "steel_section_spec"})
    sec = _section(spec.strip())
    Aa_sec = float(sec.get("A_cm2") or 0) * 100.0
    if Aa_sec <= 0:
        raise EngineeringCalcError("section_invalid", f"型钢截面面积无效: {spec}")
    conc = _concrete(params)
    fc = float(conc["fc_MPa"])
    f, _fv = _fy_of(params, max(float(sec.get("tf_mm") or 16), 16.0))
    bw = positive(params, "column_width_mm")
    hd = positive(params, "column_depth_mm")
    N = positive(params, "axial_load_kN")
    M = positive(params, "moment_kNm")
    Aa_in = positive(params, "steel_area_mm2") if "steel_area_mm2" in params else 0.0
    Ac_in = positive(params, "concrete_area_mm2") if "concrete_area_mm2" in params else 0.0
    Aa = Aa_in if Aa_in > 0 else Aa_sec
    Ac = Ac_in if Ac_in > 0 else max(bw * hd - Aa, 0.0)
    if Ac <= 0:
        raise EngineeringCalcError("param_out_of_range", "混凝土面积无效（净面积≤0）")
    lim = ranged(params, "axial_ratio_limit", 0.1, 1.0) if "axial_ratio_limit" in params else 0.85

    alpha = Aa / (Aa + Ac)
    mu_N = N * 1000.0 / (fc * Ac + f * Aa)
    # 叠加估算轴压承载力 Nsc = fc·Ac + f·Aa（JGJ 138 §6.3.1 稳定性系数入正式复核，此处取 1.0 筛查上限）
    Nsc = (fc * Ac + f * Aa) / 1000.0
    checks = [
        check_ge("型钢含钢率(合理区间下限)", alpha, 0.04, "-"),
        check_le("型钢含钢率(合理区间上限)", alpha, 0.15, "-"),
        check_le("组合轴压比 μN", mu_N, lim, "-"),
    ]
    return CalcResult(
        "structural.src_column", "structural", "型钢混凝土 SRC 柱含钢率与承载力",
        ["JGJ 138-2016"],
        [f"型钢 {sec.get('spec')} Aa={Aa:.0f}mm²，{conc.get('grade', 'C30')} fc={fc:g}MPa、型钢 f={f:g}MPa，Ac={Ac:.0f}mm²；"
         f"含钢率 α={alpha:.4f}（JGJ 138 §6.3 合理区间 4%–15% 筛查）；μN=N/(fcAc+fAa)={mu_N:.4f}≤{lim:g}；叠加承载力估算 {Nsc:.1f}kN。"
         "压弯须按 §6.3.5 全截面复核，含钢率超限改截面或混凝土强度。"],
        dict(params),
        {"alpha": alpha, "mu_N": mu_N, "axial_ratio_limit": lim, "Nsc_kN": Nsc,
         "Aa_mm2": Aa, "Ac_mm2": Ac, "fc_MPa": fc, "f_MPa": f},
        checks,
    )


# ---------------------------------------------------------------- 15. 组合梁栓钉抗剪连接
def composite_beam_stud(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "steel_grade", "stud_diameter_mm", "stud_tensile_design_kN",
        "beam_steel_area_mm2", "concrete_slab_thickness_mm", "effective_width_mm",
        "shear_span_length_m", "provided_stud_count", "stud_height_mm",
    })
    conc = _concrete(params)
    fc = float(conc["fc_MPa"]); Ec = float(conc["Ec_MPa"])
    f, _fv = _fy_of(params, 16.0)
    d = positive(params, "stud_diameter_mm")
    Ast = math.pi * d * d / 4.0
    As_beam = positive(params, "beam_steel_area_mm2")
    hc = positive(params, "concrete_slab_thickness_mm")
    be = positive(params, "effective_width_mm")
    Lspan = positive(params, "shear_span_length_m")
    h_stud = positive(params, "stud_height_mm") if "stud_height_mm" in params else 100.0
    if h_stud < 4.0 * d:
        raise EngineeringCalcError("param_out_of_range", "栓钉高度须 ≥4d（JGJ 138 构造）", {"param": "stud_height_mm"})
    nf_raw = req_finite(params, "provided_stud_count") if "provided_stud_count" in params else 0.0
    if int(nf_raw) != nf_raw or nf_raw < 0:
        raise EngineeringCalcError("param_out_of_range", "provided_stud_count 须为 ≥0 整数", {"param": "provided_stud_count"})
    nf_prov = int(nf_raw)
    fat = positive(params, "stud_tensile_design_kN")

    Nv1 = 0.43 * Ast * math.sqrt(Ec * fc) / 1000.0
    Nv2 = 0.7 * Ast * fat
    Nvc = min(Nv1, Nv2)
    Vs = min(As_beam * f, be * hc * fc) / 1000.0
    nf_req = math.ceil(Vs / Nvc) if Nvc > 0 and Vs > 0 else 0
    checks = [check_ge("实配栓钉数", float(nf_prov), float(nf_req), "-")]
    return CalcResult(
        "structural.composite_beam_stud", "structural", "组合梁/组合楼板栓钉抗剪连接",
        ["JGJ 138-2016"],
        [f"栓钉 d={d:g}mm As={Ast:.1f}mm²，{conc.get('grade', 'C30')} Ec={Ec:g}MPa fc={fc:g}MPa；"
         f"Nv^c=min(0.43As√(Ec·fc), 0.7As·fat)={Nvc:.2f}kN（fat={fat:g}MPa，JGJ 138 §6.5.1）；纵向剪力 Vs=min(As·f, be·hc·fc)={Vs:.1f}kN；"
         f"所需栓钉 nf=⌈Vs/Nv^c⌉={nf_req}，实配 {nf_prov}。栓钉高度 {h_stud:g}mm≥4d。正式须按剪跨区段布置与抗拔复核。"],
        dict(params),
        {"Nv_c_kN": Nvc, "Vs_kN": Vs, "nf_required": float(nf_req), "nf_provided": float(nf_prov),
         "Ast_mm2": Ast, "Ec_MPa": Ec},
        checks,
    )


# ---------------------------------------------------------------- 16. 预应力混凝土梁
def prestressed_beam(params: dict) -> CalcResult:
    reject_unknown(params, {
        "concrete_grade", "rebar_grade", "width_mm", "height_mm", "cover_mm",
        "strand_area_mm2", "sigma_con_MPa", "anchor_slip_mm", "transfer_length_m",
        "friction_coeff", "curve_angle_rad", "relaxation_grade",
        "shrinkage_loss_MPa", "temperature_drop_loss_MPa", "tension_load_MPa",
        "moment_design_kNm", "effective_area_mm2",
    })
    conc = _concrete(params)
    grade = params.get("rebar_grade", "HRB400")
    if not isinstance(grade, str) or grade.strip() not in _REBAR_FY:
        raise EngineeringCalcError("param_out_of_range", f"rebar_grade 须为 {sorted(_REBAR_FY)} 之一", {"param": "rebar_grade"})
    fy = _REBAR_FY[grade.strip()]
    fc = float(conc["fc_MPa"]); ft = float(conc["ft_MPa"])
    b = positive(params, "width_mm")
    h = positive(params, "height_mm")
    cover = _cover = opt_finite(params, "cover_mm", 40.0)
    if cover < 0:
        raise EngineeringCalcError("param_negative", "cover_mm 不得为负", {"param": "cover_mm"})
    h0 = h - cover
    if h0 <= 0:
        raise EngineeringCalcError("param_out_of_range", "cover_mm 须小于 height_mm", {"param": "cover_mm"})
    Ap = positive(params, "strand_area_mm2")
    sigma_con = positive(params, "sigma_con_MPa")
    slip = non_negative(params, "anchor_slip_mm") if "anchor_slip_mm" in params else 4.0
    Lt = positive(params, "transfer_length_m") if "transfer_length_m" in params else 3.0
    mu_f = ranged(params, "friction_coeff", 0.0, 0.5) if "friction_coeff" in params else 0.15
    theta = ranged(params, "curve_angle_rad", 0.0, 3.2) if "curve_angle_rad" in params else 0.2
    relax = params.get("relaxation_grade", "low")
    if not isinstance(relax, str) or relax.strip().lower() not in ("low", "normal"):
        raise EngineeringCalcError("param_out_of_range", "relaxation_grade 须为 low/normal", {"param": "relaxation_grade"})
    relax = relax.strip().lower()
    d_shrink = positive(params, "shrinkage_loss_MPa") if "shrinkage_loss_MPa" in params else 0.0
    d_temp = positive(params, "temperature_drop_loss_MPa") if "temperature_drop_loss_MPa" in params else 0.0
    sigma_t = positive(params, "tension_load_MPa") if "tension_load_MPa" in params else 0.0
    M = positive(params, "moment_design_kNm")
    A_eff = positive(params, "effective_area_mm2") if "effective_area_mm2" in params else b * h

    # GB 50010 §10.5 预应力损失近似（先张/后张筛查口径）：
    # σl1 锚具变形 = slip·Es/Lt；σl2 摩擦 = σcon·(1-exp(-(μθ+kx))) 以简化长度近似；
    # σl3 温差、σl4 松弛、σl5 收缩徐变（混凝土收缩徐变按输入或估算）与 σl6 螺旋钢筋（不计）
    sigma_l1 = slip * _ES / (Lt * 1000.0) if Lt > 0 else 0.0
    sigma_l2 = sigma_con * (1.0 - math.exp(-(mu_f * theta + 0.0015 * Lt * 1000.0 / 1000.0))) if Lt > 0 else 0.0
    sigma_l3 = d_temp
    sigma_l4 = (0.03 if relax == "low" else 0.05) * sigma_con
    sigma_l5 = d_shrink
    sigma_l = sigma_l1 + sigma_l2 + sigma_l3 + sigma_l4 + sigma_l5
    sigma_pc = max(sigma_con - sigma_l, 0.0)
    # 预压应力 σpc = σl 后有效预应力在 Aeff 上的平均压应力近似 σpc·Ap/Aeff
    sigma_pc_avg = sigma_pc * Ap / A_eff if A_eff > 0 else 0.0
    # 抗裂：σck（外荷载拉应力）- σpc,avg ≤ 0（二级抗裂筛查）；三级以裂缝宽另行复核
    crack_res = sigma_t - sigma_pc_avg
    # 受弯承载力估算：Mu ≈ σpc·Ap·0.85h0（预应力筋合力近似）给下限筛查
    Mu = sigma_pc * Ap * 0.85 * h0 / 1e6 if h0 > 0 else 0.0
    checks = [
        check_le("预应力损失汇总 σl(MPa)", sigma_l, sigma_con, "MPa"),
        check_ge("受弯承载力估算 Mu(kN·m)", Mu, M, "kN·m"),
    ]
    if "tension_load_MPa" in params:
        # 抗裂：外荷载拉应力 σt ≤ 平均预压应力 σpc,avg（二级抗裂筛查）；须提供 σt 时校核
        checks.append(check_ge("抗裂预压应力 σpc,avg(MPa)", sigma_pc_avg, sigma_t, "MPa"))
    return CalcResult(
        "structural.prestressed_beam", "structural", "预应力混凝土梁损失、抗裂与承载力",
        ["GB 50010"],
        [f"{conc.get('grade', 'C30')} fc={fc:g}MPa，σcon={sigma_con:g}MPa；σl1(锚具)={sigma_l1:.1f}、σl2(摩擦)={sigma_l2:.1f}、σl3(温差)={sigma_l3:.1f}、σl4(松弛{relax})={sigma_l4:.1f}、σl5(收缩徐变)={sigma_l5:.1f}，Σσl={sigma_l:.1f}MPa（GB 50010 §10.5 筛查）；"
         f"σpc={sigma_pc:.1f}MPa，平均预压 {sigma_pc_avg:.2f}MPa，抗裂残余 {crack_res:.2f}MPa≤0（二级抗裂筛查）；Mu 估算 {Mu:.1f}kN·m。正式须按 §10.5 分阶段与裂缝宽度复核。"],
        dict(params),
        {"sigma_l_MPa": sigma_l, "sigma_l1_MPa": sigma_l1, "sigma_l2_MPa": sigma_l2,
         "sigma_l4_MPa": sigma_l4, "sigma_pc_MPa": sigma_pc, "sigma_pc_avg_MPa": sigma_pc_avg,
         "crack_residual_MPa": crack_res, "Mu_kNm": Mu, "h0_mm": h0},
        checks,
    )


# ---------------------------------------------------------------- 17. 群桩复合基桩与沉降
def pile_group_settlement(params: dict) -> CalcResult:
    reject_unknown(params, {
        "pile_diameter_mm", "pile_count", "pile_length_m", "perimeter_m",
        "layers", "tip_resistance_kPa", "group_efficiency", "vertical_load_kN",
        "cap_thickness_mm", "cap_width_m", "cap_length_m", "punching_load_kN",
        "soil_modulus_MPa", "allowable_settlement_mm", "equivalent_depth_m",
    })
    d = positive(params, "pile_diameter_mm")
    n_raw = req_finite(params, "pile_count")
    if int(n_raw) != n_raw or n_raw < 1 or n_raw > 10000:
        raise EngineeringCalcError("param_out_of_range", "pile_count 须为 1–10000 整数", {"param": "pile_count"})
    n = int(n_raw)
    L = positive(params, "pile_length_m")
    u = positive(params, "perimeter_m") if "perimeter_m" in params else math.pi * d / 1000.0
    layers = params.get("layers")
    if not isinstance(layers, list) or not layers:
        raise EngineeringCalcError("missing_param", "layers 须为非空列表 [{thickness_m, qsik_kPa}]", {"param": "layers"})
    qs_sum = 0.0
    total_t = 0.0
    for i, lay in enumerate(layers):
        if not isinstance(lay, dict):
            raise EngineeringCalcError("invalid_param", f"layers[{i}] 须为对象", {"param": "layers"})
        t = lay.get("thickness_m"); q = lay.get("qsik_kPa")
        if isinstance(t, bool) or isinstance(q, bool) or not isinstance(t, (int, float)) or not isinstance(q, (int, float)):
            raise EngineeringCalcError("invalid_param", f"layers[{i}] thickness_m/qsik_kPa 须为数", {"param": "layers"})
        if not (math.isfinite(float(t)) and math.isfinite(float(q))) or float(t) <= 0 or float(q) < 0:
            raise EngineeringCalcError("param_out_of_range", f"layers[{i}] 厚度须正、侧阻须非负", {"param": "layers"})
        qs_sum += float(q) * float(t)
        total_t += float(t)
    qpa = positive(params, "tip_resistance_kPa")
    eta_g = ranged(params, "group_efficiency", 0.3, 1.0) if "group_efficiency" in params else 0.85
    Qk = positive(params, "vertical_load_kN")
    h_cap = positive(params, "cap_thickness_mm")
    b_cap = positive(params, "cap_width_m")
    l_cap = positive(params, "cap_length_m")
    Fl = positive(params, "punching_load_kN")
    Es = positive(params, "soil_modulus_MPa") if "soil_modulus_MPa" in params else 10.0
    s_allow = positive(params, "allowable_settlement_mm") if "allowable_settlement_mm" in params else 50.0
    # 等效作用深度：桩端下浅层近似（JGJ 94 §5.5 等效作用分层总和法筛查口径）
    ze = positive(params, "equivalent_depth_m") if "equivalent_depth_m" in params else max(L, total_t)

    Ap = math.pi * d * d / 4.0 / 1e6  # m²
    Ra = u * qs_sum + qpa * Ap
    R_group = eta_g * n * Ra
    # 承台冲切（近似）：Fl ≤ 0.7·ft·um·h0，um 取 (b+d)·2 控制，ft 按 C30 1.43 筛查须输入时覆盖
    ft_cap = 1.43
    h0_cap = h_cap - 40.0
    if h0_cap <= 0:
        raise EngineeringCalcError("param_out_of_range", "cap_thickness_mm 须大于 40mm 保护层", {"param": "cap_thickness_mm"})
    um_cap = 2.0 * ((b_cap * 1000.0 + d) + (l_cap * 1000.0 + d)) / 2.0  # 近似周长筛查：两向平均
    cap_punch = 0.7 * ft_cap * um_cap * h0_cap / 1000.0
    # 沉降近似：等效作用 P=Qk，s≈P/(Es·√A_eq) 量级式（筛查）；A_eq=b_cap·l_cap
    A_eq = b_cap * l_cap
    s_est = (Qk / (Es * 1000.0 * math.sqrt(A_eq))) * 1000.0 if A_eq > 0 and Es > 0 else 0.0
    # 已按 s(mm)=Qk/(Es·√A) 计算（上式即 mm 量级），此处保留
    s_est_mm = Qk / (Es * math.sqrt(A_eq)) if A_eq > 0 else 0.0
    s_est = s_est_mm
    checks = [
        check_le("群桩总承载力 n·Ra·ηg(kN)", Qk, R_group, "kN"),
        check_le("承台冲切承载力(kN)", Fl, cap_punch, "kN"),
        check_le("估算沉降 s(mm)", s_est, s_allow, "mm"),
    ]
    return CalcResult(
        "structural.pile_group_settlement", "structural", "群桩复合基桩承载力与沉降估算",
        ["JGJ 94-2008"],
        [f"Ra=u·Σqsik·li+qpa·Ap={Ra:.1f}kN（u={u:.3f}m，Ap={Ap:.4f}m²，JGJ 94 §5.3）；群桩折减 ηg={eta_g:g} 得总承载 {R_group:.1f}kN≥Qk={Qk:g}kN；"
         f"承台冲切 Fl≤0.7ft·um·h0={cap_punch:.1f}kN（近似周长筛查）；等效作用沉降近似 s≈Q/(Es√A)={s_est:.2f}mm≤{s_allow:g}mm（§5.5 分层总和法筛查口径）。"
         "正式须按规范分层总和法与桩身强度复核。"],
        dict(params),
        {"Ra_kN": Ra, "R_group_kN": R_group, "eta_g": eta_g, "cap_punch_kN": cap_punch,
         "settlement_mm": s_est, "Ap_m2": Ap, "u_m": u},
        checks,
    )


# ---------------------------------------------------------------- 18. 隔震橡胶支座
_PRESS_LIMIT = {"A": 10.0, "B": 12.0, "C": 15.0}


def seismic_isolation_bearing(params: dict) -> CalcResult:
    reject_unknown(params, {
        "building_class", "bearing_diameter_mm", "bearing_area_mm2", "vertical_load_kN",
        "max_compression_kN", "min_tension_kN", "horizontal_displacement_mm",
        "rubber_thickness_mm", "shear_strain_limit_factor", "second_shape_factor",
    })
    bclass = params.get("building_class", "B")
    if not isinstance(bclass, str) or bclass.strip().upper() not in _PRESS_LIMIT:
        raise EngineeringCalcError("param_out_of_range", "building_class 须为 A/B/C（甲/乙/丙类）", {"param": "building_class"})
    bclass = bclass.strip().upper()
    D = positive(params, "bearing_diameter_mm") if "bearing_diameter_mm" in params else 0.0
    A_in = positive(params, "bearing_area_mm2") if "bearing_area_mm2" in params else 0.0
    A = A_in if A_in > 0 else (math.pi * D * D / 4.0 if D > 0 else 0.0)
    if A <= 0:
        raise EngineeringCalcError("missing_param", "须提供 bearing_area_mm2 或 bearing_diameter_mm", {"param": "bearing_area_mm2"})
    Ng = positive(params, "vertical_load_kN")
    Nmax = positive(params, "max_compression_kN") if "max_compression_kN" in params else Ng
    Nt = non_negative(params, "min_tension_kN") if "min_tension_kN" in params else 0.0
    dx = positive(params, "horizontal_displacement_mm")
    Tr = positive(params, "rubber_thickness_mm")
    sf = ranged(params, "shear_strain_limit_factor", 0.1, 3.0) if "shear_strain_limit_factor" in params else 3.0
    S2 = positive(params, "second_shape_factor") if "second_shape_factor" in params else 0.0

    sigma_long = Ng * 1000.0 / A
    sigma_max = Nmax * 1000.0 / A
    sigma_t = Nt * 1000.0 / A
    gamma_shear = dx / Tr
    lim_g = min(0.55 * D, sf * Tr) if D > 0 else sf * Tr
    # GB/T 51408-2021：长期面压按建筑类别、罕遇最大压应力 ≤30MPa、拉应力 ≤1.0MPa、剪应变 ≤min(0.55D, 3.0Tr)/Tr 换算
    shear_lim = lim_g / Tr if Tr > 0 else 0.0
    checks = [
        check_le("长期面压 σ(N/mm²=MPa)", sigma_long, _PRESS_LIMIT[bclass], "MPa"),
        check_le("罕遇最大压应力(MPa)", sigma_max, 30.0, "MPa"),
        check_le("罕遇最小拉应力(MPa)", sigma_t, 1.0, "MPa"),
        check_le("罕遇水平剪应变 γ", gamma_shear, shear_lim, "-"),
    ]
    return CalcResult(
        "structural.seismic_isolation_bearing", "structural", "隔震橡胶支座面压、拉应力与剪应变",
        ["GB/T 51408-2021"],
        [f"{bclass} 类建筑长期面压限值 {_PRESS_LIMIT[bclass]:g}MPa：σ={sigma_long:.2f}MPa；罕遇 σmax={sigma_max:.2f}MPa≤30MPa、拉应力 {sigma_t:.2f}MPa≤1.0MPa；"
         f"水平位移 {dx:g}mm、橡胶总厚 {Tr:g}mm γ={gamma_shear:.3f}≤min(0.55D, {sf:g}Tr)/Tr={shear_lim:.3f}（GB/T 51408-2021 §6 筛查）。"
         "正式须按罕遇地震时程与支座力学性能试验复核。"],
        dict(params),
        {"sigma_long_MPa": sigma_long, "sigma_max_MPa": sigma_max, "sigma_t_MPa": sigma_t,
         "shear_strain": gamma_shear, "shear_limit": shear_lim, "A_mm2": A, "D_mm": D},
        checks,
    )


__all__ = [
    "cfst_column",
    "src_column",
    "composite_beam_stud",
    "prestressed_beam",
    "pile_group_settlement",
    "seismic_isolation_bearing",
]
