"""基坑围护结构与支撑体系筛查计算（S87–S88，JGJ 120-2012 / GB 50017-2017 / GB 50010）。

定位：以外部分析给定的设计作用（土压力、弯矩、剪力、轴力）为输入，只做
截面承载力、嵌固稳定与构造筛查；弹性地基梁内力求解、有限元分析等需专项
分析的情形一律显式阻断（pending_verification / not_applicable），不自求内力、
不硬编未核系数、不自动判安全。全部输出为筛查级结果。

水土口径：深度自地表向下为正（m）；静水压与有效土压力分开叠加，禁止
饱和重度与水压双计；总应力不排水口径与有效应力口径不得混用（由 water_mode
显式声明，缺参阻断）。限值（抗倾覆 1.20、长细比上限等）为筛查口径，
条文号待核者已在 assumptions 与 docs/engineering/pit/support.md 明示。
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
    phi_stability,
    positive,
    ranged,
    reject_unknown,
    req_finite,
    req_int,
    ratio_or_fail,
    req_str,
)
from .safety_standard import review_fields

_E_MPa = 206000.0
_ES_MPa = 200000.0
_GAMMA_W = 9.81  # kN/m3，静水重度（筛查口径）
_FY_YIELD = {"Q235B": 235.0, "Q235": 235.0, "Q355B": 355.0, "Q355": 355.0}
_REBAR_FY = {"HPB300": 270.0, "HRB400": 360.0, "HRB500": 435.0}
_REFS_STEEL = ["JGJ 120-2012", "GB 50017-2017"]
_REFS_RC = ["JGJ 120-2012", "GB 50010-2010"]


# ------------------------------------------------------------------ 工具
def _err(code: str, msg: str, param: str | None = None):
    return EngineeringCalcError(code, msg, {"param": param} if param else {})


def _opt_positive(params: dict, name: str, default: float) -> float:
    v = req_finite(params, name) if name in params else default
    if v <= 0:
        raise _err("param_not_positive", f"参数 {name} 必须为正，实际 {v}", name)
    return v


def _ranged(params: dict, name: str, lo: float, hi: float) -> float:
    return ranged(params, name, lo, hi)


def _enum(params: dict, name: str, allowed: set[str]) -> str:
    v = req_str(params, name)
    if v not in allowed:
        raise _err("param_out_of_range", f"参数 {name}={v!r} 须为 {sorted(allowed)} 之一", name)
    return v


def _req_int(params: dict, name: str, lo: int, hi: int) -> int:
    v = req_finite(params, name)
    if int(v) != v or not (lo <= int(v) <= hi):
        raise _err("param_out_of_range", f"参数 {name} 须为 [{lo}, {hi}] 的整数，实际 {v}", name)
    return int(v)


def _section(spec: str) -> dict:
    try:
        return get_section(spec)
    except (KeyError, ValueError) as exc:
        raise _err("section_not_found", f"截面规格查无此项: {spec}", "section_spec") from exc


def _steel(sec_t_mm: float, params: dict, grade_name: str = "steel_grade", default: str = "Q235B") -> tuple[str, float, float]:
    """返回 (grade, f_MPa, fy_MPa)。牌号须在材料库登记，厚度分组查表。"""
    grade = params.get(grade_name, default)
    if not isinstance(grade, str) or grade.strip() not in _FY_YIELD:
        raise _err("param_out_of_range", f"{grade_name} 须为 {sorted(_FY_YIELD)} 之一", grade_name)
    grade = grade.strip()
    if isinstance(sec_t_mm, bool) or not isinstance(sec_t_mm, (int, float)) or not math.isfinite(float(sec_t_mm)) or float(sec_t_mm) <= 0:
        raise _err("section_not_found", f"截面板厚 tw_mm 缺失/非正/非有限，禁止默认按 16mm 分组: {sec_t_mm!r}", grade_name)
    t = float(sec_t_mm)
    try:
        info = get_steel_grade(grade, t)
    except (KeyError, ValueError) as exc:
        raise _err("steel_grade_not_found", f"钢材牌号/厚度分组查无: {grade} t={t}", grade_name) from exc
    return grade, float(info["f_MPa"]), _FY_YIELD[grade]


def _sec_num(sec: dict, key: str, spec: str) -> float:
    v = sec.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
        raise _err("section_not_found", f"截面 {spec} 属性 {key} 缺失/非正/非有限: {v!r}", "section_spec")
    return float(v)


def _sec_tw(sec: dict, spec: str) -> float:
    return _sec_num(sec, "tw_mm", spec)


def _concrete(params: dict, default: str = "C30") -> dict:
    name = params.get("concrete_grade", default)
    if not isinstance(name, str) or not name.strip():
        raise _err("missing_param", "concrete_grade 必须为非空字符串", "concrete_grade")
    try:
        rec = get_concrete_grade(name.strip())
    except (KeyError, ValueError) as exc:
        raise _err("concrete_grade_not_found", f"混凝土等级查无此项: {name}", "concrete_grade") from exc
    for key in ("fc_MPa", "ft_MPa"):
        v = rec.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
            raise _err("concrete_grade_not_found", f"混凝土等级 {name} 的 {key} 缺失/非正/非有限", "concrete_grade")
    return rec


def _rebar_fy(params: dict, name: str = "rebar_grade", default: str = "HRB400") -> float:
    g = params.get(name, default)
    if not isinstance(g, str) or g.strip() not in _REBAR_FY:
        raise _err("param_out_of_range", f"{name} 须为 {sorted(_REBAR_FY)} 之一", name)
    return _REBAR_FY[g.strip()]


def _alpha_beta1(fc: float) -> tuple[float, float]:
    if fc <= 23.1:
        return 1.0, 0.8
    if fc <= 25.3:
        return 0.99, 0.79
    return 0.98, 0.78


def _rc_capacity(b_mm: float, h_mm: float, cover_mm: float, fc: float, ft: float, fy: float, As_mm2: float) -> dict:
    """矩形截面单筋受弯承载力（GB 50010 等效矩形应力图筛查）。

    Mcap 按实际配筋力平衡：x=fy*As/(α1*fc*b)，M=fy*As*(h0-x/2)；
    超筋（x>ξb*h0）时承载力按 ξb 封顶并置 over_reinforced=True。
    """
    if b_mm <= 0 or h_mm <= 0 or fc <= 0 or ft < 0 or fy <= 0 or As_mm2 <= 0:
        raise _err("param_out_of_range", "截面/材料参数必须为正有限数（b/h/fc/fy/As>0, ft>=0）", "provided_As_mm2")
    alpha1, beta1 = _alpha_beta1(fc)
    h0 = h_mm - cover_mm
    if h0 <= 0:
        raise _err("param_out_of_range", "cover_mm 须小于截面高度 height_mm", "cover_mm")
    xi_b = beta1 / (1.0 + fy / (_ES_MPa * 0.0033))
    x = fy * As_mm2 / (alpha1 * fc * b_mm)
    over = x > xi_b * h0
    if over:
        mcap = alpha1 * fc * b_mm * h0 * h0 * xi_b * (1.0 - 0.5 * xi_b) / 1e6
        lever = h0 * (1.0 - 0.5 * xi_b)
    else:
        mcap = fy * As_mm2 * (h0 - x / 2.0) / 1e6
        lever = h0 - x / 2.0
    for nm, vv in (("x", x), ("xi_b", xi_b), ("lever", lever), ("Mcap", mcap)):
        if not math.isfinite(float(vv)) or float(vv) <= 0:
            raise _err("non_finite_result", f"受弯承载力中间量 {nm}={vv!r} 非正/非有限（fail-closed）", "provided_As_mm2")
    rho_min = max(0.002, 0.45 * ft / fy)
    return {
        "h0_mm": h0, "x_mm": x, "xi_b": xi_b, "over_reinforced": over,
        "Mcap_kNm": mcap, "lever_mm": lever,
        "As_min_mm2": rho_min * b_mm * h_mm, "rho_min": rho_min,
        "alpha1": alpha1,
    }


def _layer_float(lay: dict, idx: int, name: str) -> float:
    if name not in lay:
        raise _err("missing_param", f"soil_layers[{idx}] 缺少字段 {name}", "soil_layers")
    v = lay[name]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise _err("invalid_param", f"soil_layers[{idx}].{name} 必须为数值，实际 {type(v).__name__}", "soil_layers")
    fv = float(v)
    if not math.isfinite(fv):
        raise _err("non_finite_param", f"soil_layers[{idx}].{name} 必须为有限数", "soil_layers")
    return fv


def _parse_layers(params: dict, need: set[str]) -> list[dict]:
    layers = params.get("soil_layers")
    if layers is None:
        raise _err("missing_param", "缺少必填参数: soil_layers（有序层表）", "soil_layers")
    if not isinstance(layers, list) or not layers:
        raise _err("invalid_param", "soil_layers 必须为非空数组", "soil_layers")
    out = []
    top = 0.0
    for idx, lay in enumerate(layers):
        if not isinstance(lay, dict):
            raise _err("invalid_param", f"soil_layers[{idx}] 必须为对象", "soil_layers")
        unknown = set(lay) - {"thickness_m", "unit_weight_kN_m3", "saturated_unit_weight_kN_m3",
                              "friction_deg", "cohesion_kPa", "undrained_shear_strength_kPa"}
        if unknown:
            raise _err("unknown_param", f"soil_layers[{idx}] 未识别字段: {sorted(unknown)}", "soil_layers")
        for nm in need:
            if nm not in lay:
                raise _err("missing_param", f"soil_layers[{idx}] 缺少字段 {nm}", "soil_layers")
        th = _layer_float(lay, idx, "thickness_m")
        gamma = _layer_float(lay, idx, "unit_weight_kN_m3")
        if th <= 0:
            raise _err("param_not_positive", f"soil_layers[{idx}].thickness_m 必须为正", "soil_layers")
        if not (1.0 <= gamma <= 40.0):
            raise _err("param_out_of_range", f"soil_layers[{idx}].unit_weight_kN_m3={gamma} 超出合理重度范围 [1, 40] kN/m3（量纲错位嫌疑）", "soil_layers")
        entry = {"thickness_m": th, "unit_weight_kN_m3": gamma, "top_m": top, "bottom_m": top + th}
        if "friction_deg" in need or "friction_deg" in lay:
            phi = _layer_float(lay, idx, "friction_deg")
            if not (0.0 <= phi <= 60.0):
                raise _err("param_out_of_range", f"soil_layers[{idx}].friction_deg={phi} 超出 [0, 60]", "soil_layers")
            entry["friction_deg"] = phi
        if "cohesion_kPa" in need or "cohesion_kPa" in lay:
            c = _layer_float(lay, idx, "cohesion_kPa")
            if c < 0:
                raise _err("param_negative", f"soil_layers[{idx}].cohesion_kPa 不得为负", "soil_layers")
            entry["cohesion_kPa"] = c
        if "saturated_unit_weight_kN_m3" in lay:
            gs = _layer_float(lay, idx, "saturated_unit_weight_kN_m3")
            if not (1.0 <= gs <= 40.0):
                raise _err("param_out_of_range", f"soil_layers[{idx}].saturated_unit_weight_kN_m3={gs} 超出 [1, 40]", "soil_layers")
            entry["saturated_unit_weight_kN_m3"] = gs
        if "undrained_shear_strength_kPa" in lay:
            cu = _layer_float(lay, idx, "undrained_shear_strength_kPa")
            if cu < 0:
                raise _err("param_negative", f"soil_layers[{idx}].undrained_shear_strength_kPa 不得为负", "soil_layers")
            entry["undrained_shear_strength_kPa"] = cu
        top += th
        out.append(entry)
    return out


# ------------------------------------------------------------------ 1 截面
def section_capacity(params: dict) -> CalcResult:
    standard_mode = params.get("standard_mode", False)
    if not isinstance(standard_mode, bool):
        raise _err("invalid_param", "standard_mode 必须为 bool", "standard_mode")
    rc = {"width_mm", "height_mm", "cover_mm", "concrete_grade", "provided_As_mm2", "rebar_grade"}
    branches = {
        "sheet_pile_per_m": {"section_modulus_cm3_per_m", "design_moment_kNm_m", "allowable_stress_MPa",
                             "steel_grade", "plate_thickness_mm", "pile_spacing_m"},
        "steel_section": {"section_spec", "steel_grade", "design_moment_kNm"},
        "smw_wall": {"section_spec", "steel_grade", "pile_spacing_m", "design_moment_kNm_m"},
        "rc_pile": rc | {"design_moment_kNm", "pile_spacing_m"},
        "diaphragm_wall": rc | {"design_moment_kNm_m"},
    }
    stype = _enum(params, "support_type", set(branches))
    reject_unknown(params, {"support_type", "standard_mode"} | branches[stype])
    checks: list = []
    results: dict = {}
    assumptions: list[str] = []

    if stype == "sheet_pile_per_m":
        if "pile_spacing_m" in params:
            raise _err("param_conflict", "每延米口径（cm3/m）不得再乘桩距：pile_spacing_m 与 section_modulus_cm3_per_m 混用属量纲错位", "pile_spacing_m")
        Wpm = _ranged(params, "section_modulus_cm3_per_m", 1.0, 200000.0)
        if "allowable_stress_MPa" in params:
            if {"plate_thickness_mm", "steel_grade"}.intersection(params):
                raise _err("param_conflict", "外部容许应力与按牌号厚度查表重复", "allowable_stress_MPa")
            f = positive(params, "allowable_stress_MPa")
            f_src = "入参 allowable_stress_MPa（外部给定，待核牌号/厚度分组）"
        else:
            t = _opt_positive(params, "plate_thickness_mm", 16.0)
            grade, f, _fy = _steel(t, params)
            f_src = f"材料库 {grade}（板厚 {t:g}mm 分组）设计强度"
        M = positive(params, "design_moment_kNm_m")
        Mcap = Wpm * f / 1000.0  # cm3/m * MPa -> kN*m/m
        sigma = M * 1000.0 / Wpm  # MPa
        results = {"W_cm3_per_m": Wpm, "f_MPa": f, "Mcap_kNm_per_m": Mcap,
                   "sigma_MPa": sigma, "design_moment_kNm_per_m": M}
        checks = [check_le("截面弯曲应力(MPa)", sigma, f, "MPa")]
        assumptions = [
            f"拉森钢板桩每延米截面模量 W={Wpm:g} cm3/m，f={f:g} MPa（{f_src}）；Mcap=W*f/1000={Mcap:.3f} kN·m/m。",
            "仅校核正截面强度筛查；板桩嵌固、锁口抗剪、打桩裂损与腐蚀折减须另行核定（待核）。",
        ]
        refs = _REFS_STEEL
    elif stype == "steel_section":
        spec = req_str(params, "section_spec")
        sec = _section(spec)
        grade, f, fy = _steel(_sec_tw(sec, spec), params)
        W = _sec_num(sec, "Wx_cm3", spec)
        M = positive(params, "design_moment_kNm")
        Mcap = W * f / 1000.0
        sigma = M * 1000.0 / W
        results = {"section_spec": spec, "Wx_cm3": W, "f_MPa": f, "Mcap_kNm": Mcap,
                   "sigma_MPa": sigma, "design_moment_kNm": M}
        checks = [check_le("截面弯曲应力(MPa)", sigma, f, "MPa")]
        assumptions = [
            f"型钢 {spec}（{grade}，Wx={W:g} cm3，f={f:g} MPa）：Mcap=W*f/1000={Mcap:.3f} kN·m，为单根截面口径（不含间距折算）。",
            "整体稳定、局部稳定、拼接与下挠须另行按 GB 50017 复核；本项只做强度筛查。",
        ]
        refs = _REFS_STEEL
    elif stype == "smw_wall":
        spec = req_str(params, "section_spec")
        sec = _section(spec)
        grade, f, fy = _steel(_sec_tw(sec, spec), params)
        s = _ranged(params, "pile_spacing_m", 0.05, 5.0)
        W = _sec_num(sec, "Wx_cm3", spec)
        Wpm = W / s
        M = positive(params, "design_moment_kNm_m")
        Mcap = Wpm * f / 1000.0
        sigma = M * 1000.0 / Wpm
        results = {"section_spec": spec, "Wx_cm3_per_pile": W, "pile_spacing_m": s,
                   "W_cm3_per_m": Wpm, "f_MPa": f, "Mcap_kNm_per_m": Mcap,
                   "sigma_MPa": sigma, "design_moment_kNm_per_m": M}
        checks = [check_le("型钢弯曲应力(MPa)", sigma, f, "MPa")]
        assumptions = [
            f"SMW 墙：型钢 {spec} Wx={W:g} cm3/根，桩距 {s:g} m，折算 W={Wpm:.3f} cm3/m；强度只计型钢（水泥土抗弯贡献不计，偏安全筛查）。",
            "搅拌桩咬合/止水、水泥土强度与型钢插入率、墙体整体稳定须另行核定（待核）；不得以水泥土名义放大截面模量。",
        ]
        refs = _REFS_STEEL
    elif stype in ("rc_pile", "diaphragm_wall"):
        b = _ranged(params, "width_mm", 50.0, 5000.0)
        h = _ranged(params, "height_mm", 50.0, 5000.0)
        cover = opt_finite(params, "cover_mm", 50.0)
        if cover < 0 or cover >= 500.0:
            raise _err("param_out_of_range", "cover_mm 须在 [0, 500) 且小于 height_mm", "cover_mm")
        conc = _concrete(params)
        fc, ft = float(conc["fc_MPa"]), float(conc["ft_MPa"])
        fy = _rebar_fy(params)
        As = positive(params, "provided_As_mm2")
        cap = _rc_capacity(b, h, cover, fc, ft, fy, As)
        if stype == "rc_pile":
            M = positive(params, "design_moment_kNm")
            s = _ranged(params, "pile_spacing_m", 0.05, 5.0) if "pile_spacing_m" in params else None
            util = ratio_or_fail(M, cap["Mcap_kNm"], "桩截面受弯承载力 Mcap")
            results = {"b_mm": b, "h_mm": h, "h0_mm": cap["h0_mm"], "fc_MPa": fc, "fy_MPa": fy,
                       "As_provided_mm2": As, "As_min_mm2": cap["As_min_mm2"],
                       "x_mm": cap["x_mm"], "xi_b": cap["xi_b"],
                       "Mcap_kNm_per_pile": cap["Mcap_kNm"], "design_moment_kNm_per_pile": M,
                       "over_reinforced": bool(cap["over_reinforced"])}
            if s is not None:
                results["Mcap_kNm_per_m"] = cap["Mcap_kNm"] / s
                results["pile_spacing_m"] = s
            checks = [
                check_le("受弯承载力利用率", util, 1.0, "-"),
                check_ge("纵筋面积比最小配筋", As, cap["As_min_mm2"], "mm2"),
                check_le("相对受压区高度比 xi/xi_b", cap["x_mm"] / (cap["xi_b"] * cap["h0_mm"]), 1.0, "-"),
            ]
            assumptions = [
                f"灌注排桩（单桩口径）：b={b:g}mm h={h:g}mm h0={cap['h0_mm']:g}mm，{conc.get('grade')} fc={fc:g}MPa，fy={fy:g}MPa，As={As:g}mm2；" +
                (f"超筋：Mcap 按 ξb 封顶={cap['Mcap_kNm']:.3f} kN·m/桩（α1={cap['alpha1']:g}，ξb={cap['xi_b']:.4f}，x={cap['x_mm']:.2f}mm>ξb·h0）。"
                 if cap["over_reinforced"] else
                 f"Mcap=fy*As*(h0-x/2)={cap['Mcap_kNm']:.3f} kN·m/桩（α1={cap['alpha1']:g}，ξb={cap['xi_b']:.4f}）。"),
                "桩距折算仅在给出 pile_spacing_m 时列示（每延米承载力=单桩/桩距），不得反向混乘；桩身抗剪、裂缝与接头（桩顶冠梁）须另行复核。",
            ]
        else:
            Mpm = positive(params, "design_moment_kNm_m")
            seg_m = b / 1000.0
            Mseg = Mpm * seg_m
            util = ratio_or_fail(Mseg, cap["Mcap_kNm"], "地连墙槽段受弯承载力 Mcap")
            results = {"b_mm": b, "h_mm": h, "h0_mm": cap["h0_mm"], "fc_MPa": fc, "fy_MPa": fy,
                       "As_provided_mm2": As, "As_min_mm2": cap["As_min_mm2"],
                       "x_mm": cap["x_mm"], "xi_b": cap["xi_b"],
                       "Mcap_kNm_per_segment": cap["Mcap_kNm"],
                       "design_moment_kNm_per_m": Mpm, "design_moment_kNm_per_segment": Mseg,
                       "over_reinforced": bool(cap["over_reinforced"])}
            checks = [
                check_le("受弯承载力利用率", util, 1.0, "-"),
                check_ge("纵筋面积比最小配筋", As, cap["As_min_mm2"], "mm2"),
                check_le("相对受压区高度比 xi/xi_b", cap["x_mm"] / (cap["xi_b"] * cap["h0_mm"]), 1.0, "-"),
            ]
            assumptions = [
                f"地下连续墙以宽度 {b:g}mm 为一槽段口径：h0={cap['h0_mm']:g}mm，fc={fc:g}MPa，fy={fy:g}MPa，As={As:g}mm2（槽段纵筋）。"
                f"每槽段 Mcap={cap['Mcap_kNm']:.3f} kN·m，设计弯矩按每延米×槽宽折算为 {Mseg:.3f} kN·m/槽段。",
                "槽段接头止水与抗剪、成槽垂直度、墙底沉渣与注浆口均不计入本筛查（待核）。",
            ]
        refs = _REFS_RC
    else:  # pragma: no cover - enum 已拦截
        raise _err("param_out_of_range", "未知 support_type", "support_type")

    titles = {
        "sheet_pile_per_m": "拉森钢板桩每延米截面校核", "steel_section": "型钢截面弯曲强度筛查",
        "rc_pile": "灌注排桩截面受弯校核", "smw_wall": "SMW 型钢水泥土墙截面校核",
        "diaphragm_wall": "地下连续墙槽段截面校核",
    }
    pending_sc: list[str] = []
    if stype in ("rc_pile", "diaphragm_wall"):
        if standard_mode:
            # GB 55003-2021 7.2.4/7.2.5 强制构造要求：不得用缺省 C30/50mm 静默通过
            if "concrete_grade" not in params or not isinstance(params.get("concrete_grade"), str) or not params["concrete_grade"].strip():
                raise _err("missing_param", "standard_mode=True 时 concrete_grade 必须显式给出", "concrete_grade")
            if "cover_mm" not in params or params.get("cover_mm") is None:
                raise _err("missing_param", "standard_mode=True 时 cover_mm 必须显式给出", "cover_mm")
            grade_name = params.get("concrete_grade").strip().upper()
            rank = {"C15": 15, "C20": 20, "C25": 25, "C30": 30, "C35": 35, "C40": 40,
                    "C45": 45, "C50": 50, "C55": 55, "C60": 60}.get(grade_name, 0)
            if rank == 0:
                raise _err("concrete_grade_not_found", f"concrete_grade 无法识别强度等级: {grade_name!r}", "concrete_grade")
            if stype == "rc_pile":
                min_rank, min_cover = 25, 35.0
            else:
                min_rank, min_cover = 30, 70.0
            cover_val = float(params["cover_mm"])
            checks += [
                check_ge("混凝土强度等级(GB55003 7.2.4/7.2.5)", float(rank), float(min_rank), "C"),
                check_ge("纵向受力钢筋保护层(GB55003 7.2.4/7.2.5)", cover_val, min_cover, "mm"),
            ]
            results["gb55003_min_grade_rank"] = min_rank
            results["gb55003_min_cover_mm"] = min_cover
        else:
            pending_sc.append("gb55003_concrete_grade_cover_checks_not_enabled")
    else:
        if standard_mode:
            pending_sc.append("steel_section_stability_not_checked")
    results.update(review_fields(standard_mode, pending_sc + ["professional_review_required"]))
    return CalcResult(f"safety.pit_support_section_capacity", "safety", titles[stype], refs,
                      assumptions + (["standard_mode=True：附加 GB 55003-2021 7.2.4/7.2.5 混凝土强度等级与保护层强制检查。"] if standard_mode and stype in ("rc_pile", "diaphragm_wall") else []),
                      dict(params), results, checks)


# ------------------------------------------------------------------ 2 嵌固
def embedment(params: dict) -> CalcResult:
    reject_unknown(params, {
        "excavation_depth_m", "embed_depth_m", "soil_layers", "water_mode",
        "groundwater_depth_m", "pit_water_mode", "surcharge_kPa", "system_type",
        "required_overturn", "safety_level",
    })
    H = positive(params, "excavation_depth_m")
    D = positive(params, "embed_depth_m")
    q = non_negative(params, "surcharge_kPa") if "surcharge_kPa" in params else 0.0
    water_mode = _enum(params, "water_mode", {"dry", "hydrostatic", "undrained_total"})
    gw: float | None = None
    if water_mode == "hydrostatic":
        if "groundwater_depth_m" not in params:
            raise _err("missing_param", "hydrostatic 口径必须给出 groundwater_depth_m（自地表向下深度），缺失不得默认干土通过", "groundwater_depth_m")
        gw = req_finite(params, "groundwater_depth_m")
        if gw < 0 or gw > H + D:
            raise _err("param_out_of_range", f"groundwater_depth_m={gw} 须在 [0, H+D={H + D:g}] 内（深度与高程不得混填）", "groundwater_depth_m")
    elif "groundwater_depth_m" in params:
        raise _err("param_conflict", "water_mode!=hydrostatic 时不得给出 groundwater_depth_m（口径冲突）", "groundwater_depth_m")
    pitwm = _enum(params, "pit_water_mode", {"dewatered_below_pit_bottom", "not_dewatered"})
    if pitwm == "not_dewatered":
        raise _err("pending_verification",
                   "坑内未疏干/坑外承压水工况需坑内外水头与被动侧孔压模型（pit_water_mode=not_dewatered），"
                   "本筛查未实现该模型，阻断待核（见手册不适用清单）；不得按已疏干口径假通过", "pit_water_mode")
    system_type = params.get("system_type", "cantilever")
    if not isinstance(system_type, str) or system_type not in ("cantilever", "anchored", "strutted"):
        raise _err("param_out_of_range", "system_type 须为 cantilever/anchored/strutted", "system_type")
    safety_level = req_int(params, "safety_level", 1, 3) if "safety_level" in params else 2
    Kreq_level = {1: 1.25, 2: 1.20, 3: 1.15}[safety_level]
    Kreq_input = _opt_positive(params, "required_overturn", Kreq_level)
    # JGJ 120-2012 4.2.1/4.2.2：安全等级 1/2/3 的 Ke 下限 1.25/1.20/1.15；输入只能上调
    Kreq = max(Kreq_input, Kreq_level)

    need = {"thickness_m", "unit_weight_kN_m3"}
    if water_mode == "undrained_total":
        need |= {"friction_deg", "cohesion_kPa", "undrained_shear_strength_kPa"}
    else:
        need |= {"friction_deg", "cohesion_kPa"}
    layers = _parse_layers(params, need)
    for idx, layer in enumerate(layers):
        if water_mode == "undrained_total" and (layer["friction_deg"] or layer["cohesion_kPa"]):
            raise _err("param_conflict", f"soil_layers[{idx}] 总应力模式使用 cu，摩擦角和黏聚力须为零", "soil_layers")
        if water_mode != "undrained_total" and "undrained_shear_strength_kPa" in layer:
            raise _err("param_conflict", f"soil_layers[{idx}] 当前模式不使用 cu", "soil_layers")
        if "saturated_unit_weight_kN_m3" in layer and layer["saturated_unit_weight_kN_m3"] <= _GAMMA_W:
            raise _err("param_out_of_range", f"soil_layers[{idx}] 水下重度须为正", "soil_layers")
    total = layers[-1]["bottom_m"]
    if total < H + D - 1e-9:
        raise _err("pending_verification",
                   f"土层总厚 {total:.3f} m 未覆盖坑深+嵌固 H+D={H + D:.3f} m，不得外推地层参数", "soil_layers")
    if water_mode == "hydrostatic":
        for idx, lay in enumerate(layers):
            if lay["bottom_m"] > (gw or 0) and "saturated_unit_weight_kN_m3" not in lay:
                raise _err("pending_verification",
                           f"soil_layers[{idx}] 位于地下水位以下但缺 saturated_unit_weight_kN_m3，有效应力口径无法确定（待核）", "soil_layers")

    def gamma_eff_at(lay: dict, z: float) -> float:
        if water_mode != "hydrostatic" or gw is None:
            return lay["unit_weight_kN_m3"]
        return lay["unit_weight_kN_m3"] if z < gw else lay["saturated_unit_weight_kN_m3"] - _GAMMA_W

    def sigma(z: float) -> float:
        s = 0.0
        for lay in layers:
            lo, hi = lay["top_m"], min(lay["bottom_m"], z)
            if hi <= lo:
                continue
            if water_mode == "hydrostatic" and gw is not None and hi > gw and lay["top_m"] < gw:
                s += lay["unit_weight_kN_m3"] * (gw - lay["top_m"])
                s += (lay["saturated_unit_weight_kN_m3"] - _GAMMA_W) * (hi - gw)
            else:
                s += gamma_eff_at(lay, (lo + hi) / 2.0) * (hi - lo)
        return s

    def layer_at(z: float) -> dict:
        for lay in layers:
            if lay["top_m"] <= z < lay["bottom_m"]:
                return lay
        return layers[-1]

    def pore_pressure(z: float) -> float:
        if water_mode == "hydrostatic" and gw is not None:
            return _GAMMA_W * max(0.0, z - gw)
        return 0.0

    def raw_active(z: float, lay: dict) -> float:
        if water_mode == "undrained_total":
            cu = lay["undrained_shear_strength_kPa"]
            return sigma(z) + q - 2.0 * cu
        phi = lay["friction_deg"]
        c = lay["cohesion_kPa"]
        Ka = math.tan(math.radians(45.0 - phi / 2.0)) ** 2
        return Ka * (sigma(z) + q) - 2.0 * c * math.sqrt(Ka)

    def active_pressure(z: float, lay: dict) -> tuple[float, float]:
        eff = max(raw_active(z, lay), 0.0)
        u = pore_pressure(z)
        return eff + u, eff

    def passive_pressure(z: float, lay: dict) -> tuple[float, float]:
        """坑内侧（坑底以下）被动土压；坑内按已疏干至坑底假定，前侧孔压取 0 并明示。"""
        sig_front = sigma(z) - sigma(H)
        if sig_front < 0:
            sig_front = 0.0
        if water_mode == "undrained_total":
            cu = lay["undrained_shear_strength_kPa"]
            tot = sig_front + 2.0 * cu
            return max(tot, 0.0), max(tot, 0.0)
        phi = lay["friction_deg"]
        c = lay["cohesion_kPa"]
        Ka = math.tan(math.radians(45.0 - phi / 2.0)) ** 2
        Kp = ratio_or_fail(1.0, Ka, "被动土压系数 Kp（Ka）")
        eff = Kp * sig_front + 2.0 * c * math.sqrt(Kp)
        return eff, eff

    pts = {0.0, H, H + D}
    if gw is not None:
        pts.add(gw)
    for lay in layers:
        for bnd in (lay["top_m"], lay["bottom_m"]):
            if 0.0 < bnd < H + D:
                pts.add(bnd)
    boundaries = sorted(pts)
    for a, b in zip(boundaries, boundaries[1:]):
        layer = layer_at((a + b) / 2)
        left, right = raw_active(a, layer), raw_active(b, layer)
        if left < 0 < right:
            pts.add(a + (b - a) * (-left / (right - left)))
    zs = sorted(pts)
    Ea = Ep = Mov = Mp = 0.0
    pa_pit = pa_eff_pit = u_pit = 0.0
    for z1, z2 in zip(zs[:-1], zs[1:]):
        if z2 <= z1:
            continue
        lay = layer_at((z1 + z2) / 2.0)
        ln = z2 - z1
        pa1, _ = active_pressure(z1, lay)
        pa2, _ = active_pressure(z2, lay)
        seg_ea = (pa1 + pa2) / 2.0 * ln
        if pa1 + pa2 > 0:
            zbar = z1 + ln * (pa1 + 2.0 * pa2) / (3.0 * (pa1 + pa2))
        else:
            zbar = (z1 + z2) / 2.0
        Ea += seg_ea
        Mov += seg_ea * ((H + D) - zbar)
        if z1 == H:
            pa_pit = pa1
            _, pa_eff_pit = active_pressure(H, lay)
            u_pit = pore_pressure(H)
        if z1 >= H:
            pp1, _ = passive_pressure(z1, lay)
            pp2, _ = passive_pressure(z2, lay)
            seg_ep = (pp1 + pp2) / 2.0 * ln
            if pp1 + pp2 > 0:
                zbarp = z1 + ln * (pp1 + 2.0 * pp2) / (3.0 * (pp1 + pp2))
            else:
                zbarp = (z1 + z2) / 2.0
            Ep += seg_ep
            Mp += seg_ep * ((H + D) - zbarp)
    Kov = ratio_or_fail(Mp, Mov, "悬臂嵌固倾覆力矩 Mov")

    checks = [check_ge("抗倾覆安全系数(绕桩底支点)", Kov, Kreq, "-")]
    if system_type == "cantilever":
        checks.append(check_ge("嵌固深度比 D/H", D / H, 0.8, "-"))
    results = {
        "Ea_kN_m": Ea, "Ep_kN_m": Ep, "Mov_kNm_m": Mov, "Mp_kNm_m": Mp, "Kov": Kov,
        "pa_at_pit_bottom_kPa": pa_pit, "embed_ratio_D_over_H": D / H,
        "total_layer_thickness_m": total, "safety_level": safety_level,
        "Kreq_by_level": Kreq_level,
    }
    pending_emb = ["elastic_foundation_beam_not_modeled", "professional_review_required"]
    if system_type != "cantilever":
        pending_emb.append(f"{system_type}_system_uses_single_stage_4_2_2_equivalent_pending")
    if water_mode != "undrained_total":
        results["pa_eff_at_pit_bottom_kPa"] = pa_eff_pit
        results["u_at_pit_bottom_kPa"] = u_pit
    if water_mode == "dry":
        water_note = "dry 口径：明确无地下水（须由项目声明），pa=Ka*sigma_v+q*Ka-2c√Ka，u=0。"
    elif water_mode == "hydrostatic":
        water_note = (f"hydrostatic 有效应力口径：gw={gw:g} m（自地表向下）；水位以上 γ、以下 γ'=γsat-γw，"
                      f"pa_eff 与静水压 u 分开叠加（坑底 pa_eff={pa_eff_pit:.3f} kPa，u={u_pit:.3f} kPa），禁止饱和重度与 u 双计；"
                      "坑内按已疏干至坑底假定（pit_water_mode=dewatered_below_pit_bottom），前侧孔压取 0。")
    else:
        water_note = ("undrained_total 总应力不排水口径：pa=σv+q-2cu（σv 按层总重度积分），"
                      "φ/c 有效应力参数不参与计算，不得与有效应力口径混用；坑内按已疏干假定。")
    assumptions = [
        f"分层朗肯水土压力绕桩底支点取矩：H={H:g} m，D={D:g} m（候选嵌固深度），层表 {len(layers)} 层逐段积分，超载 q={q:g} kPa；水位口径={water_mode}。",
        water_note,
        f"抗倾覆限值 Kreq={Kreq:g}（悬臂筛查下限，条文待核，正式设计按 JGJ 120-2012 对应体系复核）；"
        + ("cantilever 体系另设 D/H≥0.8 构造筛查。" if system_type == "cantilever" else f"{system_type} 体系不设 D/H≥0.8（锚固/支撑另行校核）。"),
        "主动土压沿全桩长积分、被动土压仅计坑底以下嵌固段；弹性地基梁内力与桩身变形须专项分析，本项不求解。",
    ]
    results.update(review_fields(False, pending_emb))
    results["review_notes"] = pending_emb
    return CalcResult("safety.pit_support_embedment", "safety", "围护结构嵌固深度与抗倾覆校核",
                      ["JGJ 120-2012"], assumptions, dict(params), results, checks)


# ------------------------------------------------------------------ 3 锚索
def anchor(params: dict) -> CalcResult:
    reject_unknown(params, {
        "design_pressure_kPa", "horizontal_spacing_m", "vertical_spacing_m", "inclination_deg",
        "free_length_m", "bonded_length_m", "slip_surface_distance_m",
        "anchor_tensile_capacity_kN", "bonded_pullout_capacity_kN", "lock_off_force_kN",
    })
    e = positive(params, "design_pressure_kPa")
    sh = _ranged(params, "horizontal_spacing_m", 0.05, 20.0)
    sv = _ranged(params, "vertical_spacing_m", 0.05, 20.0)
    inc = _ranged(params, "inclination_deg", 0.0, 60.0)
    Lfree = positive(params, "free_length_m")
    Lbond = positive(params, "bonded_length_m")
    if "slip_surface_distance_m" not in params:
        raise _err("pending_verification",
                   "缺 slip_surface_distance_m（锚头至滑裂面沿轴线距离，须由外部稳定分析提供）；"
                   "自由段未穿滑裂面时锚固段无效，本计算不自行求解滑裂面（待核/需专项分析）", "slip_surface_distance_m")
    slip = positive(params, "slip_surface_distance_m")
    if Lfree <= slip:
        raise _err("not_applicable",
                   f"自由段未穿过滑裂面：Lfree={Lfree:g} m ≤ slip={slip:g} m，锚固段位于滑动体内，阻断", "free_length_m")
    cap_t = positive(params, "anchor_tensile_capacity_kN")
    Nh = e * sh * sv
    theta = math.radians(inc)
    T = ratio_or_fail(Nh, math.cos(theta), "锚索水平分力 Nh/cosθ")
    checks = [
        check_le("锚索轴力(kN)", T, cap_t, "kN"),
        check_le("自由段/滑裂面位置比 slip/Lfree", slip / Lfree, 1.0, "-"),
        check_ge("锚杆自由段长度(GB55003 7.2.8 ≥5.0m)", Lfree, 5.0, "m"),
        check_ge("锚固段穿滑面进入稳定土层(GB55003 7.2.8 ≥1.5m)", Lfree + Lbond - slip, 1.5, "m"),
    ]
    results = {"Nh_kN_per_anchor": Nh, "T_design_kN": T,
               "bonded_length_beyond_slip_m": Lfree + Lbond - slip,
               "free_length_m": Lfree, "slip_surface_distance_m": slip}
    notes = [
        f"设计作用透传：水平分力 Nh=e*sh*sv={e:g}×{sh:g}×{sv:g}={Nh:.3f} kN，轴力 T=Nh/cos({inc:g}°)={T:.3f} kN（倾角自水平面计）。",
        "滑裂面位置、土压力分布与锚索内力由外部分析提供；本项只校轴力与自由段穿面构造，不自算抗拔、不替代整体稳定分析。",
    ]
    if "bonded_pullout_capacity_kN" in params:
        cap_b = positive(params, "bonded_pullout_capacity_kN")
        checks.append(check_le("锚固段抗拔设计作用(kN)", T, cap_b, "kN"))
        results["bonded_pullout_capacity_kN"] = cap_b
        notes.append(f"锚固段抗拔承载力透传入参 {cap_b:g} kN（试验/规范取值待核），T≤该值方通过。")
    else:
        notes.append("未给 bonded_pullout_capacity_kN：抗拔承载力待核（须注浆体-土界面试验或规范表值核定后复核），本项不给出抗拔通过结论。")
        results["pending_items"] = ["bonded_pullout_capacity"]
    if "lock_off_force_kN" in params:
        lock = positive(params, "lock_off_force_kN")
        checks.append(check_le("锁定力不大于设计轴力(kN)", lock, T, "kN"))
        checks.append(check_le("锁定力不大于抗拉承载力(kN)", lock, cap_t, "kN"))
        results["lock_off_force_kN"] = lock
        notes.append("锁定力为透传设计值；预应力损失、张拉超张拉与持荷变形须按试验核定（待核）。")
    else:
        notes.append("未给 lock_off_force_kN：锁定力/预应力损失待核，不得以本项轴力冒充锁定力设计。")
        results.setdefault("pending_items", []).append("lock_off_force")
    pending = results.get("pending_items", [])
    results.update(review_fields(False, pending))
    results["review_notes"] = ["professional_review_required", "gb55003_free_length_bond_checked", *pending]
    return CalcResult("safety.pit_support_anchor", "safety", "桩锚体系锚索轴力与自由段校核",
                      _REFS_STEEL + ["GB 55003-2021"], notes, dict(params), results, checks)


# ------------------------------------------------------------------ 4 钢支撑
def steel_strut(params: dict) -> CalcResult:
    reject_unknown(params, {
        "design_pressure_kPa", "horizontal_spacing_m", "vertical_spacing_m", "section_spec",
        "steel_grade", "strut_length_m", "lateral_support_spacing_m",
        "temperature_change_C", "prestress_force_kN",
    })
    e = positive(params, "design_pressure_kPa")
    sh = _ranged(params, "horizontal_spacing_m", 0.05, 30.0)
    sv = _ranged(params, "vertical_spacing_m", 0.05, 20.0)
    spec = req_str(params, "section_spec")
    sec = _section(spec)
    grade, f, fy = _steel(_sec_tw(sec, spec), params)
    L = positive(params, "strut_length_m")
    L0 = positive(params, "lateral_support_spacing_m")
    if L0 > L:
        raise _err("param_out_of_range", "侧向支点间距超过支撑全长", "lateral_support_spacing_m")
    A_mm2 = float(sec["A_cm2"]) * 100.0
    iy_mm = float(sec["iy_cm"]) * 10.0
    lam = L0 * 1000.0 / iy_mm
    phi = phi_stability(lam, fy)
    N0 = e * sh * sv
    N = N0
    dT_note = "未给 temperature_change_C：温度轴力待核（温差与约束刚度须按工况核定），本项轴力未计温度作用。"
    if "temperature_change_C" in params:
        dT = req_finite(params, "temperature_change_C")
        dN_T = 1.2e-5 * _E_MPa * A_mm2 * dT / 1000.0  # kN，全约束筛查（α=1.2e-5/℃）
        N += dN_T
        dT_note = f"温度轴力全约束筛查：ΔN=αEAΔT={dN_T:.3f} kN（α=1.2e-5/℃，约束刚度待核）；升温增压、降温减压。"
    else:
        dN_T = 0.0
    pre_note = "未给 prestress_force_kN：预加力待核（须由设计文件给定轴力路径），本项未计预加力。"
    if "prestress_force_kN" in params:
        pre = req_finite(params, "prestress_force_kN")
        if pre < 0:
            raise _err("param_negative", "prestress_force_kN 不得为负（受压预加力取正）", "prestress_force_kN")
        N += pre
        pre_note = f"预加力透传 {pre:g} kN 计入设计轴力。"
    else:
        pre = 0.0
    if N <= 0:
        raise _err("param_out_of_range", f"设计轴力 N={N:.3f} kN 非正（降温/预加力组合导致受拉），钢支撑按受压校核不适用", "design_pressure_kPa")
    Ncap = phi * A_mm2 * f / 1000.0
    results = {"N_design_kN": N, "N_earth_kN": N0, "thermal_force_kN": dN_T,
               "prestress_kN": pre, "lambda": lam, "phi": phi, "Ncap_kN": Ncap,
               "L0_m": L0, "strut_length_m": L}
    _pending = []
    if "temperature_change_C" not in params:
        _pending.append("temperature_force")
    if "prestress_force_kN" not in params:
        _pending.append("prestress_force")
    if _pending:
        results["pending_items"] = _pending
    checks = [
        check_le("轴心受压稳定承载力(kN)", N, Ncap, "kN"),
        check_le("长细比(侧向支点间距口径)", lam, 150.0, "-"),
    ]
    notes = [
        f"型钢 {spec}（{grade}，A={sec['A_cm2']:g} cm2，iy={sec['iy_cm']:g} cm，f={f:g} MPa）：N0=e*sh*sv={N0:.3f} kN；"
        f"λ=L0/iy（L0={L0:g} m 为实际侧向支点间距，整跨长 {L:g} m 与系梁分段不得混用）={lam:.3f}，"
        f"稳定系数 φ 按 GB 50017 附录 D b 类曲线近似={phi:.4f}，Ncap={Ncap:.3f} kN。",
        dT_note, pre_note,
        "长细比限值 150 为筛查口径（待核）；φ 正式设计须查规范表格并计偏心与端部约束（待核）。土压力须由外部分析按工况给定，本项不自求土压力。",
    ]
    return CalcResult("safety.pit_support_steel_strut", "safety", "钢支撑轴心受压稳定校核",
                      _REFS_STEEL, notes, dict(params), results, checks)


# ------------------------------------------------------------------ 5 混凝土支撑
def brace_rc(params: dict) -> CalcResult:
    reject_unknown(params, {
        "width_mm", "height_mm", "cover_mm", "concrete_grade", "rebar_grade",
        "design_axial_force_kN", "design_moment_kNm", "support_spacing_m", "max_slenderness",
    })
    b = _ranged(params, "width_mm", 50.0, 5000.0)
    h = _ranged(params, "height_mm", 50.0, 5000.0)
    cover = opt_finite(params, "cover_mm", 50.0)
    if cover < 0 or cover >= 500.0:
        raise _err("param_out_of_range", "cover_mm 须在 [0, 500)", "cover_mm")
    conc = _concrete(params)
    fc, ft = float(conc["fc_MPa"]), float(conc["ft_MPa"])
    A_mm2 = b * h
    N = positive(params, "design_axial_force_kN")
    if "design_moment_kNm" not in params:
        raise _err("missing_param",
                   "缺少 design_moment_kNm：混凝土支撑偏心弯矩须由外部分析提供，缺项不得只按轴压假通过", "design_moment_kNm")
    M = req_finite(params, "design_moment_kNm")
    if M < 0:
        raise _err("param_negative", "design_moment_kNm 不得为负", "design_moment_kNm")
    s_sup = positive(params, "support_spacing_m")
    lam_lim = _opt_positive(params, "max_slenderness", 100.0)
    fy = _rebar_fy(params)
    alpha1, beta1 = _alpha_beta1(fc)
    h0 = h - cover
    if h0 <= 0:
        raise _err("param_out_of_range", "cover_mm 须小于 height_mm", "cover_mm")
    xi_b = beta1 / (1.0 + fy / (_ES_MPa * 0.0033))
    Mcap_flex = alpha1 * fc * b * h0 * h0 * xi_b * (1.0 - 0.5 * xi_b) / 1e6
    Ncap_squash = fc * A_mm2 / 1000.0
    i_mm = min(b, h) / math.sqrt(12.0)
    lam = s_sup * 1000.0 / i_mm
    results = {"A_mm2": A_mm2, "fc_MPa": fc, "Ncap_squash_kN": Ncap_squash,
               "Mcap_flex_kNm": Mcap_flex, "lambda": lam, "i_mm": i_mm,
               "util_axial": ratio_or_fail(N, Ncap_squash, "混凝土支撑轴压上限"),
               "util_flexure": ratio_or_fail(M, Mcap_flex, "混凝土支撑纯弯上限"),
               "pending_items": ["pm_interaction_curve"]}
    checks = [
        check_le("轴压上限(A*fc,kN)", N, Ncap_squash, "kN"),
        check_le("受弯承载力(kN·m)", M, Mcap_flex, "kN·m"),
        check_le("长细比", lam, lam_lim, "-"),
    ]
    notes = [
        f"混凝土支撑 {b:g}x{h:g}mm（{conc.get('grade')} fc={fc:g} MPa，fy={fy:g} MPa）：轴压上限 A*fc={Ncap_squash:.3f} kN 为纯压折减前上限（非承载力设计值）；"
        f"纯弯上限 Mcap={Mcap_flex:.3f} kN·m（ξb={xi_b:.4f}，未计轴力有利/不利影响）。",
        "压弯相关作用面未做复核（待核）：轴力与弯矩须按 GB 50010 偏心受压相关曲线复核，本项分项校核通过不等于压弯承载力通过。"
        f"长细比 λ={lam:.2f}（i=h/√12 口径取 min(b,h)），限值 {lam_lim:g} 为筛查口径（待核，可由 max_slenderness 覆盖）。温度、收缩与预加力待核。",
    ]
    return CalcResult("safety.pit_support_brace_rc", "safety", "混凝土支撑轴压与受弯筛查",
                      _REFS_RC, notes, dict(params), results, checks)


# ------------------------------------------------------------------ 6 角撑/斜撑
def corner_brace(params: dict) -> CalcResult:
    reject_unknown(params, {
        "design_component_force_kN", "plan_angle_deg", "vertical_inclination_deg",
        "section_spec", "steel_grade", "in_plane_length_m", "out_of_plane_length_m",
    })
    Fcomp = positive(params, "design_component_force_kN")
    plan = _ranged(params, "plan_angle_deg", 0.0, 60.0)
    vert = 0.0
    if "vertical_inclination_deg" in params:
        vert = _ranged(params, "vertical_inclination_deg", 0.0, 60.0)
    spec = req_str(params, "section_spec")
    sec = _section(spec)
    grade, f, fy = _steel(_sec_tw(sec, spec), params)
    Lin = positive(params, "in_plane_length_m")
    Lout = positive(params, "out_of_plane_length_m")
    A_mm2 = float(sec["A_cm2"]) * 100.0
    ix_mm = float(sec["ix_cm"]) * 10.0
    iy_mm = float(sec["iy_cm"]) * 10.0
    cos_p = math.cos(math.radians(plan))
    cos_v = math.cos(math.radians(vert))
    N = ratio_or_fail(Fcomp, cos_p * cos_v, "斜撑轴力 N（cos水平·cos竖向）")
    lam_in = Lin * 1000.0 / ix_mm
    lam_out = Lout * 1000.0 / iy_mm
    phi_in = phi_stability(lam_in, fy)
    phi_out = phi_stability(lam_out, fy)
    phi_gov = min(phi_in, phi_out)
    Ncap = phi_gov * A_mm2 * f / 1000.0
    lam_gov = lam_in if phi_in <= phi_out else lam_out
    results = {"N_design_kN": N, "component_kN": Fcomp,
               "lambda_in": lam_in, "lambda_out": lam_out, "lambda_governing": lam_gov,
               "phi_in": phi_in, "phi_out": phi_out, "phi_governing": phi_gov, "Ncap_kN": Ncap}
    checks = [
        check_le("轴心受压稳定承载力(kN)", N, Ncap, "kN"),
        check_le("平面内长细比", lam_in, 150.0, "-"),
        check_le("平面外长细比", lam_out, 150.0, "-"),
    ]
    notes = [
        f"斜/角撑对称模型：Fcomp={Fcomp:g} kN 为沿墙法向（两墙向对称分量各一份），平面角 {plan:g}°、竖向倾角 {vert:g}°，"
        f"N=Fcomp/(cos{plan:g}°·cos{vert:g}°)={N:.3f} kN（45° 时 N=1.414·Fcomp）；围檩角部扭转与弧形段无模型，待核。",
        f"双面稳定：λ_in={lam_in:.2f}（ix={sec['ix_cm']:g} cm）、λ_out={lam_out:.2f}（iy={sec['iy_cm']:g} cm），"
        f"控制 φ={phi_gov:.4f}，Ncap={Ncap:.3f} kN；仅取平面内长细比的模型被拒绝。型钢 {spec}（{grade}）。长细比限值 150 为筛查口径（待核）。",
    ]
    return CalcResult("safety.pit_support_corner_brace", "safety", "斜撑与角撑轴力及双面稳定校核",
                      _REFS_STEEL, notes, dict(params), results, checks)


# ------------------------------------------------------------------ 7 立柱/格构柱
def column(params: dict) -> CalcResult:
    reject_unknown(params, {
        "support_type", "design_axial_force_kN", "design_moment_kNm",
        "width_mm", "height_mm", "cover_mm", "concrete_grade", "rebar_grade",
        "steel_grade", "limb_count", "limb_area_mm2", "limb_inertia_mm4", "limb_spacing_mm",
        "support_spacing_m", "batten_spacing_mm", "max_slenderness", "limb_slenderness_limit",
        "batten_shear_force_kN", "batten_shear_capacity_kN",
        "base_eccentricity_mm", "base_moment_capacity_kNm",
    })
    stype = _enum(params, "support_type", {"rc_solid", "lattice_steel"})
    rc = {"width_mm", "height_mm", "cover_mm", "concrete_grade", "rebar_grade"}
    common = {"support_type", "design_axial_force_kN", "design_moment_kNm", "support_spacing_m", "max_slenderness"}
    if stype == "rc_solid":
        reject_unknown(params, common | rc)
    elif rc.intersection(params):
        raise _err("param_conflict", "格构柱输入混入混凝土立柱参数", sorted(rc.intersection(params))[0])
    if stype == "lattice_steel" and "design_moment_kNm" in params:
        raise _err("param_conflict", "lattice_steel 模式不接受 design_moment_kNm（格构柱按轴压稳定校核，偏心走柱脚偏心口径）", "design_moment_kNm")
    N = positive(params, "design_axial_force_kN")
    sup = positive(params, "support_spacing_m")
    lam_lim = _opt_positive(params, "max_slenderness", 150.0)
    checks: list = []
    notes: list[str] = []

    if stype == "rc_solid":
        b = _ranged(params, "width_mm", 50.0, 5000.0)
        h = _ranged(params, "height_mm", 50.0, 5000.0)
        cover = opt_finite(params, "cover_mm", 50.0)
        if cover < 0 or cover >= 500.0:
            raise _err("param_out_of_range", "cover_mm 须在 [0, 500)", "cover_mm")
        conc = _concrete(params)
        fc, ft = float(conc["fc_MPa"]), float(conc["ft_MPa"])
        fy = _rebar_fy(params)
        if "design_moment_kNm" not in params:
            raise _err("missing_param", "rc_solid 立柱缺少 design_moment_kNm（偏心轴力矩须外部提供）", "design_moment_kNm")
        M = req_finite(params, "design_moment_kNm")
        if M < 0:
            raise _err("param_negative", "design_moment_kNm 不得为负", "design_moment_kNm")
        A_mm2 = b * h
        Ncap = fc * A_mm2 / 1000.0
        alpha1, beta1 = _alpha_beta1(fc)
        h0 = h - cover
        if h0 <= 0:
            raise _err("param_out_of_range", "cover_mm 须小于 height_mm", "cover_mm")
        xi_b = beta1 / (1.0 + fy / (_ES_MPa * 0.0033))
        Mcap = alpha1 * fc * b * h0 * h0 * xi_b * (1.0 - 0.5 * xi_b) / 1e6
        i_mm = min(b, h) / math.sqrt(12.0)
        lam = sup * 1000.0 / i_mm
        results = {"A_mm2": A_mm2, "Ncap_squash_kN": Ncap, "Mcap_flex_kNm": Mcap,
                   "lambda": lam, "i_mm": i_mm}
        checks = [
            check_le("轴压上限(A*fc,kN)", N, Ncap, "kN"),
            check_le("受弯承载力(kN·m)", M, Mcap, "kN·m"),
            check_le("长细比", lam, lam_lim, "-"),
        ]
        notes = [
            f"实心混凝土立柱 {b:g}x{h:g}mm（{conc.get('grade')} fc={fc:g} MPa）：A*fc={Ncap:.3f} kN 为未折减上限、纯弯上限 Mcap={Mcap:.3f} kN·m，压弯相关作用面未复核（待核）；λ={lam:.2f}（限值 {lam_lim:g} 筛查口径，待核）。",
            "柱脚偏心、底板锚固与桩基（立柱桩）承载力须另行核定（待核）。",
        ]
        title = "混凝土立柱承载力筛查"
        refs = _REFS_RC
    else:
        n_limb = _req_int(params, "limb_count", 2, 4)
        if n_limb == 3:
            raise _err("param_out_of_range", "limb_count=3 不适用于方形格构柱（须 2 或 4 分肢）", "limb_count")
        A_each = positive(params, "limb_area_mm2")
        I_each = positive(params, "limb_inertia_mm4")
        s_mm = positive(params, "limb_spacing_mm")
        bat = positive(params, "batten_spacing_mm")
        grade, f, fy = _steel(16.0, params)
        A_tot = n_limb * A_each
        if n_limb == 4:
            # 方形布置分肢形心距两轴均为 s/2：I = Σ(Ii + A*(s/2)^2)
            I_tot = 4.0 * (I_each + A_each * (s_mm / 2.0) ** 2)
        else:
            I_tot = 2.0 * (I_each + A_each * (s_mm / 2.0) ** 2)
        i_tot = math.sqrt(I_tot / A_tot)
        i_each = math.sqrt(I_each / A_each)
        lam_all = sup * 1000.0 / i_tot
        lam_limb = bat / i_each
        phi = phi_stability(lam_all, fy)
        Ncap = phi * A_tot * f / 1000.0
        limb_lim = _opt_positive(params, "limb_slenderness_limit", 40.0)
        results = {"A_total_mm2": A_tot, "I_total_mm4": I_tot, "i_total_mm": i_tot,
                   "i_limb_mm": i_each, "lambda_overall": lam_all, "lambda_limb": lam_limb,
                   "phi": phi, "Ncap_kN": Ncap}
        checks = [
            check_le("整体稳定承载力(kN)", N, Ncap, "kN"),
            check_le("整体长细比", lam_all, lam_lim, "-"),
            check_le("分肢长细比", lam_limb, limb_lim, "-"),
        ]
        notes = [
            f"格构柱（{n_limb} 分肢，{grade} f={f:g} MPa）：组合回转半径 i=√(I/A)={i_tot:.2f} mm"
            f"（I={I_tot:.4g} mm4，A={A_tot:g} mm2；禁用单分肢 i={i_each:.2f} mm 代替整体）；"
            f"整体 λ={lam_all:.2f}（L0={sup:g} m）、分肢 λ1={lam_limb:.2f}（缀板间距 {bat:g} mm），双控。",
            f"整体长细比限值 {lam_lim:g}、分肢限值 {limb_lim:g} 为筛查口径（待核，正式按 GB 50017 格构式构件条文复核）；φ 按 b 类曲线近似。",
        ]
        if ("batten_shear_force_kN" in params) != ("batten_shear_capacity_kN" in params):
            raise _err("missing_param", "缀板/缀条抗剪须同时给出 batten_shear_force_kN 与 batten_shear_capacity_kN（外部提供）", "batten_shear_force_kN")
        if "batten_shear_force_kN" in params:
            Vf = positive(params, "batten_shear_force_kN")
            Vc = positive(params, "batten_shear_capacity_kN")
            checks.append(check_le("缀板抗剪设计作用(kN)", Vf, Vc, "kN"))
            results["batten_shear_force_kN"] = Vf
            notes.append("缀板抗剪为透传设计作用校核；缀板焊缝/螺栓与分肢间剪力分配待核。")
        else:
            notes.append("未给缀板剪力与承载力：缀板/缀条抗剪待核，本项整体稳定结论不覆盖缀板破坏模式。")
            results["pending_items"] = ["batten_shear"]
        if ("base_eccentricity_mm" in params) != ("base_moment_capacity_kNm" in params):
            raise _err("missing_param", "柱脚偏心校核须同时给出 base_eccentricity_mm 与 base_moment_capacity_kNm", "base_eccentricity_mm")
        if "base_eccentricity_mm" in params:
            ecc = non_negative(params, "base_eccentricity_mm")
            cap_b = positive(params, "base_moment_capacity_kNm")
            Mb = N * ecc / 1000.0
            checks.append(check_le("柱脚偏心弯矩(kN·m)", Mb, cap_b, "kN·m"))
            results["base_moment_kNm"] = Mb
            notes.append(f"柱脚偏心弯矩 Mb=N*e={Mb:.3f} kN·m（透传承载力 {cap_b:g} kN·m）；柱脚板、锚栓与承台冲切待核。")
        else:
            notes.append("未给柱脚偏心距：柱脚偏心待核（偏心弯矩缺项时不得视为柱脚已校核）。")
            results.setdefault("pending_items", []).append("base_eccentricity")
        title = "格构柱整体与分肢稳定校核"
        refs = _REFS_STEEL

    return CalcResult("safety.pit_support_column", "safety", title, refs, notes, dict(params), results, checks)


# ------------------------------------------------------------------ 8 围檩/冠梁与工况
def _parse_stages(params: dict) -> list[dict]:
    stages = params.get("stages")
    if stages is None:
        raise _err("missing_param", "缺少必填参数: stages（装拆支撑工况序列，逐步追溯）", "stages")
    if not isinstance(stages, list) or not stages:
        raise _err("invalid_param", "stages 必须为非空数组", "stages")
    out = []
    prev_depth = None
    prev_status_rank = -1  # not_installed(0) -> installed(1) -> removed(2) 单调
    rank = {"not_installed": 0, "installed": 1, "removed": 2}
    for idx, st in enumerate(stages):
        if not isinstance(st, dict):
            raise _err("invalid_param", f"stages[{idx}] 必须为对象", "stages")
        unknown = set(st) - {"excavation_depth_m", "strut_status", "bottom_slab_cast", "permanent_strength_reached"}
        if unknown:
            raise _err("unknown_param", f"stages[{idx}] 未识别字段: {sorted(unknown)}", "stages")
        for nm in ("excavation_depth_m", "strut_status", "bottom_slab_cast", "permanent_strength_reached"):
            if nm not in st:
                raise _err("missing_param", f"stages[{idx}] 缺少字段 {nm}（工况完备性必填）", "stages")
        depth = _layer_float(st, idx, "excavation_depth_m")
        if depth < 0:
            raise _err("param_negative", f"stages[{idx}].excavation_depth_m 不得为负", "stages")
        status = st["strut_status"]
        if not isinstance(status, str) or status not in rank:
            raise _err("param_out_of_range", f"stages[{idx}].strut_status 须为 {sorted(rank)} 之一", "stages")
        for nm in ("bottom_slab_cast", "permanent_strength_reached"):
            if not isinstance(st[nm], bool):
                raise _err("invalid_param", f"stages[{idx}].{nm} 必须为布尔值", "stages")
        if prev_depth is not None and depth <= prev_depth:
            raise _err("param_out_of_range",
                       f"stages 深度须严格单调递增（向下正）：stages[{idx}]={depth:g} ≤ 前序 {prev_depth:g}", "stages")
        if rank[status] < prev_status_rank:
            raise _err("invalid_param",
                       f"stages[{idx}] 支撑状态倒退（removed 后不得再 installed/not_installed），装拆顺序错误", "stages")
        prev_depth = depth
        prev_status_rank = max(prev_status_rank, rank[status])
        out.append({"excavation_depth_m": depth, "strut_status": status,
                    "bottom_slab_cast": st["bottom_slab_cast"],
                    "permanent_strength_reached": st["permanent_strength_reached"]})
    return out


def strut_assembly(params: dict) -> CalcResult:
    stype = _enum(params, "strut_type", {"steel_waler", "rc_waler"})
    steel_fields = {"section_spec", "steel_grade"}
    rc_fields = {"width_mm", "height_mm", "cover_mm", "concrete_grade", "provided_As_mm2", "rebar_grade"}
    reject_unknown(params, {"strut_type", "support_model", "span_m", "line_load_kN_m",
                            "support_moment_factor", "span_moment_factor", "stages", "support_level_depth_m"}
                   | (steel_fields if stype == "steel_waler" else rc_fields))
    model = _enum(params, "support_model", {"simply_supported", "continuous_beam"})
    L = positive(params, "span_m")
    w = positive(params, "line_load_kN_m")
    sup_depth = positive(params, "support_level_depth_m")
    if model == "continuous_beam":
        if "support_moment_factor" not in params or "span_moment_factor" not in params:
            raise _err("pending_verification",
                       "连续梁模型须由外部分析提供 support_moment_factor 与 span_moment_factor（弯矩系数乘 wL²），不得一律按简支冒充（待核）",
                       "support_moment_factor")
        fs = _ranged(params, "support_moment_factor", 0.0, 1.0)
        fm = _ranged(params, "span_moment_factor", 0.0, 1.0)
        if fs == 0 and fm == 0:
            raise _err("param_out_of_range", "弯矩系数不得同时为 0", "support_moment_factor")
        Msup = fs * w * L * L
        Mmid = fm * w * L * L
        model_note = (f"连续梁（外部系数）：支座 M={fs:g}·wL²={Msup:.3f} kN·m，跨中 M={fm:g}·wL²={Mmid:.3f} kN·m；"
                      "系数来源与等跨假定待核。")
    else:
        if "support_moment_factor" in params or "span_moment_factor" in params:
            raise _err("param_conflict", "simply_supported 模型不得给出弯矩系数（口径冲突）", "support_moment_factor")
        Msup = 0.0
        Mmid = w * L * L / 8.0
        model_note = f"简支模型下限基准：跨中 M=wL²/8={Mmid:.3f} kN·m（连续支座负弯矩未计，按简支校核偏不安全，正式须按实际支承复核）。"
    Mmax = max(Msup, Mmid)
    V = w * L / 2.0

    checks: list = []
    results: dict = {"Mmid_kNm": Mmid, "Msup_kNm": Msup, "Mmax_kNm": Mmax, "V_kN": V, "span_m": L}
    if stype == "steel_waler":
        spec = req_str(params, "section_spec")
        sec = _section(spec)
        grade, f, fy = _steel(_sec_tw(sec, spec), params)
        W = _sec_num(sec, "Wx_cm3", spec)
        Mcap = W * f / 1000.0
        Aw = _sec_num(sec, "h_mm", spec) * _sec_num(sec, "tw_mm", spec)
        fv = f * 0.577
        Vcap = fv * Aw / 1000.0
        results.update({"section_spec": spec, "Mcap_kNm": Mcap, "Vcap_kN": Vcap})
        checks = [
            check_le("围檩抗弯承载力(kN·m)", Mmax, Mcap, "kN·m"),
            check_le("围檩腹板抗剪(kN)", V, Vcap, "kN"),
        ]
        cap_note = f"型钢围檩 {spec}（{grade}，Wx={W:g} cm3，f={f:g} MPa）：Mcap={Mcap:.3f} kN·m，抗剪按腹板 h*tw 筛查 Vcap={Vcap:.3f} kN。"
    else:
        b = _ranged(params, "width_mm", 50.0, 5000.0)
        h = _ranged(params, "height_mm", 50.0, 5000.0)
        cover = non_negative(params, "cover_mm") if "cover_mm" in params else 60.0
        if cover < 0 or cover >= 500.0:
            raise _err("param_out_of_range", "cover_mm 须在 [0, 500)", "cover_mm")
        conc = _concrete(params)
        fc, ft = float(conc["fc_MPa"]), float(conc["ft_MPa"])
        fy_r = _rebar_fy(params)
        As = positive(params, "provided_As_mm2")
        cap = _rc_capacity(b, h, cover, fc, ft, fy_r, As)
        results.update({"Mcap_kNm": cap["Mcap_kNm"], "As_min_mm2": cap["As_min_mm2"]})
        checks = [
            check_le("围檩/冠梁抗弯承载力(kN·m)", Mmax, cap["Mcap_kNm"], "kN·m"),
            check_ge("纵筋面积比最小配筋", As, cap["As_min_mm2"], "mm2"),
        ]
        cap_note = (f"混凝土围檩/冠梁 {b:g}x{h:g}mm（{conc.get('grade')} fc={fc:g} MPa，As={As:g} mm2）："
                    f"Mcap={cap['Mcap_kNm']:.3f} kN·m（h0={cap['h0_mm']:g} mm）；抗剪与节点锚固待核。")

    stages = _parse_stages(params)
    details = []
    violations = 0
    for idx, st in enumerate(stages):
        reasons = []
        if st["permanent_strength_reached"] and not st["bottom_slab_cast"]:
            reasons.append("底板未浇筑却已标记永久结构强度达标")
        if idx:
            previous = stages[idx - 1]
            for field in ("bottom_slab_cast", "permanent_strength_reached"):
                if previous[field] and not st[field]:
                    reasons.append(f"{field} 状态倒退")
        if st["strut_status"] == "removed" and (not idx or stages[idx - 1]["strut_status"] == "not_installed"):
            reasons.append("拆撑前缺少安装记录")
        if st["excavation_depth_m"] > sup_depth and st["strut_status"] == "not_installed":
            reasons.append(f"开挖深度 {st['excavation_depth_m']:g} m 超过支撑安装控制深度 {sup_depth:g} m 且支撑未装（先挖后装）")
        if st["strut_status"] == "removed" and not st["bottom_slab_cast"]:
            reasons.append("未浇底板即拆撑（换撑前置条件不满足）")
        if st["strut_status"] == "removed" and st["bottom_slab_cast"] and not st["permanent_strength_reached"]:
            reasons.append("底板已浇但主体/换撑结构强度未达要求即拆撑")
        ok = not reasons
        if not ok:
            violations += 1
        details.append({"stage_index": idx, **st, "ok": ok, "reasons": reasons})
    # 违规计数以「显式零上限」表达：check_le 禁止 limit=0，故用 check_ge(通过数, 总步数) 等价且可读
    checks.append(check_ge("装拆工况通过步数", float(len(stages) - violations), float(len(stages)), "步"))
    results["stages"] = details
    results["stage_violation_count"] = violations
    notes = [
        f"线荷载透传 w={w:g} kN/m（由外部内力分析给定），跨度 {L:g} m。{model_note} {cap_note}",
        f"装拆工况 {len(stages)} 步逐项追溯（深度单调递增、状态单调：未装→已装→拆除）；控制深度 support_level_depth_m={sup_depth:g} m。违规 {violations} 步。",
        "本项只校荷载路径与工况完备、围檩/冠梁截面；支撑轴力与围檩内力分布须外部分析透传，不得以本项简支模型替代。",
    ]
    return CalcResult("safety.pit_support_strut_assembly", "safety", "围檩与冠梁截面及支撑装拆工况校核",
                      _REFS_STEEL if stype == "steel_waler" else _REFS_RC, notes, dict(params), results, checks)


# ------------------------------------------------------------------ 9 双排/咬合
def stacked(params: dict) -> CalcResult:
    stype = _enum(params, "system_type", {"double_row_piles", "secant_pile_wall"})
    reject_unknown(params, {
        "system_type", "row_spacing_m",
        "front_design_moment_kNm", "rear_design_moment_kNm",
        "front_moment_capacity_kNm", "rear_moment_capacity_kNm",
        "link_beam_design_moment_kNm", "link_beam_capacity_kNm",
    } if stype == "double_row_piles" else {
        "system_type", "pile_diameter_mm", "pile_spacing_m", "cover_mm",
        "concrete_grade", "provided_As_mm2", "rebar_grade", "design_moment_kNm",
        "joint_water_pressure_kPa", "joint_seal_capacity_kPa",
    })
    checks: list = []
    if stype == "double_row_piles":
        rs = _ranged(params, "row_spacing_m", 0.05, 50.0)
        for nm in ("front_design_moment_kNm", "rear_design_moment_kNm",
                   "front_moment_capacity_kNm", "rear_moment_capacity_kNm",
                   "link_beam_design_moment_kNm", "link_beam_capacity_kNm"):
            if nm not in params or params[nm] is None:
                raise _err("pending_verification",
                           f"双排桩为空间框架：缺少 {nm}（前后排设计弯矩/承载力与连梁设计作用须外部分析透传；前后排距与连梁刚度缺项不得叠加假通过）",
                           nm)
        Mf = positive(params, "front_design_moment_kNm")
        Mr = positive(params, "rear_design_moment_kNm")
        Cf = positive(params, "front_moment_capacity_kNm")
        Cr = positive(params, "rear_moment_capacity_kNm")
        Ml = positive(params, "link_beam_design_moment_kNm")
        Cl = positive(params, "link_beam_capacity_kNm")
        results = {"row_spacing_m": rs, "front_utilization": Mf / Cf, "rear_utilization": Mr / Cr,
                   "link_beam_utilization": Ml / Cl}
        checks = [
            check_le("前排桩设计弯矩", Mf, Cf, "kN·m"),
            check_le("后排桩设计弯矩", Mr, Cr, "kN·m"),
            check_le("连梁设计弯矩", Ml, Cl, "kN·m"),
        ]
        notes = [
            f"双排桩空间框架筛查（排距 {rs:g} m）：前排 M={Mf:g}/{Cf:g}、后排 M={Mr:g}/{Cr:g}、连梁 M={Ml:g}/{Cl:g} kN·m（设计作用与承载力均透传）。",
            "禁止将前后排悬臂承载力简单相加冒充整体抗倾覆；整体框架内力、连梁刚度与排距效应须空间分析（待核/需专项分析）。",
        ]
        refs = _REFS_RC
    else:
        d_mm = _ranged(params, "pile_diameter_mm", 50.0, 5000.0)
        s_m = _ranged(params, "pile_spacing_m", 0.05, 5.0)
        s_mm = s_m * 1000.0
        if s_mm >= d_mm:
            raise _err("not_applicable",
                       f"咬合桩不成立：桩距 {s_mm:g} mm ≥ 桩径 {d_mm:g} mm，无重叠咬合段（须 s<d）", "pile_spacing_m")
        overlap_mm = d_mm - s_mm
        cover = non_negative(params, "cover_mm") if "cover_mm" in params else 50.0
        if cover < 0 or cover >= 500.0:
            raise _err("param_out_of_range", "cover_mm 须在 [0, 500)", "cover_mm")
        conc = _concrete(params)
        fc, ft = float(conc["fc_MPa"]), float(conc["ft_MPa"])
        fy = _rebar_fy(params)
        As = positive(params, "provided_As_mm2")
        # 受力口径：单桩分摊宽度 = 桩距（tributary width），截面深度 = 桩径
        cap = _rc_capacity(s_mm, d_mm, cover, fc, ft, fy, As)
        M = positive(params, "design_moment_kNm")
        checks = [
            check_le("咬合桩单桩设计弯矩", M, cap["Mcap_kNm"], "kN·m"),
            check_ge("单桩纵筋最小配筋", As, cap["As_min_mm2"], "mm2"),
        ]
        results = {"pile_diameter_mm": d_mm, "pile_spacing_mm": s_mm, "overlap_mm": overlap_mm,
                   "tributary_width_mm": s_mm, "Mcap_kNm_per_pile": cap["Mcap_kNm"],
                   "design_moment_kNm_per_pile": M}
        notes = [
            f"咬合桩（d={d_mm:g} mm，距={s_mm:g} mm，重叠 {overlap_mm:g} mm）：受力按单桩分摊宽度=s 筛查（Mcap={cap['Mcap_kNm']:.3f} kN·m/桩）；"
            "实际重叠截面形心与接头刚度须按成桩记录复核（待核），未给止水/接头条件时不得套用整体墙刚度。",
        ]
        for field in ("joint_water_pressure_kPa", "joint_seal_capacity_kPa"):
            if params.get(field) is None:
                raise _err("pending_verification", f"咬合桩接头止水校核缺少 {field}", field)
        pw = positive(params, "joint_water_pressure_kPa")
        cw = positive(params, "joint_seal_capacity_kPa")
        checks.append(check_le("接头止水压力(kPa)", pw, cw, "kPa"))
        results["joint_water_pressure_kPa"] = pw
        results["joint_seal_capacity_kPa"] = cw
        notes.append("水止与受力分开：接头水压/止水承载为透传值，渗漏通道与注浆封堵待核。")
        refs = _REFS_RC
    return CalcResult("safety.pit_support_stacked", "safety",
                      "双排桩与咬合桩适用边界筛查", refs, notes, dict(params), results, checks)


PIT_CALCS = [
    ("safety.pit_support_section_capacity", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012", "GB 50017-2017", "GB 50010-2010"], "围护结构截面承载力校核",
     ["support_type"], section_capacity),
    ("safety.pit_support_embedment", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012"], "围护结构嵌固深度与抗倾覆校核",
     ["excavation_depth_m", "embed_depth_m", "soil_layers", "water_mode", "pit_water_mode"], embedment),
    ("safety.pit_support_anchor", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012", "GB 50017-2017"], "桩锚锚索轴力与自由段校核",
     ["design_pressure_kPa", "horizontal_spacing_m", "vertical_spacing_m", "inclination_deg",
      "free_length_m", "bonded_length_m", "slip_surface_distance_m", "anchor_tensile_capacity_kN"], anchor),
    ("safety.pit_support_steel_strut", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012", "GB 50017-2017"], "钢支撑轴心受压稳定校核",
     ["design_pressure_kPa", "horizontal_spacing_m", "vertical_spacing_m", "section_spec",
      "strut_length_m", "lateral_support_spacing_m"], steel_strut),
    ("safety.pit_support_brace_rc", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012", "GB 50010-2010"], "混凝土支撑轴压与受弯筛查",
     ["width_mm", "height_mm", "design_axial_force_kN", "design_moment_kNm", "support_spacing_m"], brace_rc),
    ("safety.pit_support_corner_brace", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012", "GB 50017-2017"], "斜撑与角撑轴力及双面稳定校核",
     ["design_component_force_kN", "plan_angle_deg", "section_spec",
      "in_plane_length_m", "out_of_plane_length_m"], corner_brace),
    ("safety.pit_support_column", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012", "GB 50017-2017", "GB 50010-2010"], "立柱与格构柱稳定校核",
     ["support_type", "design_axial_force_kN", "support_spacing_m"], column),
    ("safety.pit_support_strut_assembly", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012", "GB 50017-2017", "GB 50010-2010"], "围檩冠梁截面及支撑装拆工况校核",
     ["strut_type", "support_model", "span_m", "line_load_kN_m", "support_level_depth_m", "stages"], strut_assembly),
    ("safety.pit_support_stacked", "safety", ["WD-01", "GB50300-01"],
     ["JGJ 120-2012", "GB 50010-2010"], "双排桩与咬合桩适用边界筛查",
     ["system_type"], stacked),
]

__all__ = [
    "section_capacity", "embedment", "anchor", "steel_strut", "brace_rc",
    "corner_brace", "column", "strut_assembly", "stacked", "PIT_CALCS",
]
