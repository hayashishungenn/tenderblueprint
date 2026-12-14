"""22G101 平法钢筋算量、翻样与定尺下料优化（C15）。

依据 22G101-1（柱/梁/板/墙）、22G101-2（楼梯）、22G101-3（基础）与
GB/T 1499.2 理论重量。锚固/搭接长度直接复用 C12
``structural_tssd.rebar_anchorage_lap``（lab/labE/la/laE/ll/llE 口径），
本模块不重复硬编码锚固系数。纯标准库，严格走 base.py 有限数/整数/bool 校验。

统一口径（各计算器 assumptions 同步声明）：
- 理论线重 w = 0.00617 * d^2 kg/m（d 为标准公称直径，见 STANDARD_DIAMETERS_MM）；
- 135 度抗震箍筋/拉筋弯钩单端 1.9d + max(10d, 75mm)，180 度弯钩单端 6.25d；
- 90 度弯折按中心线净长口径（外包尺寸扣保护层近似），弯曲调整值不另扣。
"""
from __future__ import annotations

import math

from ..materials import get_concrete_grade
from .base import (
    CalcResult,
    CheckItem,
    EngineeringCalcError,
    check_ge,
    check_le,
    non_negative,
    opt_finite,
    positive,
    reject_unknown,
    req_finite,
)
from .structural_tssd import rebar_anchorage_lap as _c12_anchorage

STANDARD_DIAMETERS_MM = (6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32, 36, 40)
_DIAMETER_SET = set(STANDARD_DIAMETERS_MM)
_GRADES = {"HPB300": 270.0, "HRB400": 360.0, "HRB500": 435.0}
_WEIGHT_COEFF = 0.00617


# ---------------------------------------------------------------- 通用校验/工具
def _weight_per_m(d_mm: float) -> float:
    return _WEIGHT_COEFF * float(d_mm) * float(d_mm)


def _req_diameter(params: dict, name: str) -> int:
    v = positive(params, name)
    if int(v) != v or int(v) not in _DIAMETER_SET:
        raise EngineeringCalcError(
            "param_out_of_range",
            f"参数 {name} 须为标准公称直径 {list(STANDARD_DIAMETERS_MM)} 之一，实际 {v:g}",
            {"param": name},
        )
    return int(v)


def _opt_diameter(params: dict, name: str, default: int) -> int:
    if name not in params:
        return int(default)
    return _req_diameter(params, name)


def _grade(params: dict, name: str, default: str) -> str:
    raw = params.get(name, default)
    if not isinstance(raw, str) or raw.strip() not in _GRADES:
        raise EngineeringCalcError(
            "param_out_of_range",
            f"参数 {name} 须为 {sorted(_GRADES)} 之一",
            {"param": name},
        )
    return raw.strip()


def _concrete(params: dict) -> tuple[str, float]:
    name = params.get("concrete_grade", "C30")
    if not isinstance(name, str) or not name.strip():
        raise EngineeringCalcError("missing_param", "concrete_grade 必须为非空字符串", {"param": "concrete_grade"})
    try:
        entry = get_concrete_grade(name.strip())
    except (KeyError, ValueError) as exc:
        raise EngineeringCalcError("concrete_grade_not_found", f"混凝土等级查无此项: {name}", {"param": "concrete_grade"}) from exc
    return name.strip(), float(entry["ft_MPa"])


def _seismic(params: dict) -> int:
    v = req_finite(params, "seismic_grade") if "seismic_grade" in params else 2.0
    if int(v) != v or int(v) not in (1, 2, 3, 4):
        raise EngineeringCalcError("param_out_of_range", "seismic_grade 须为 1/2/3/4 整数", {"param": "seismic_grade"})
    return int(v)


def _cover(params: dict, default: float) -> float:
    return non_negative(params, "cover_mm") if "cover_mm" in params else float(default)


def _int_param(params: dict, name: str, default: int, minv: int) -> int:
    v = req_finite(params, name) if name in params else float(default)
    if int(v) != v or v < minv:
        raise EngineeringCalcError("param_out_of_range", f"{name} 须为 ≥{minv} 整数，实际 {v:g}", {"param": name})
    return int(v)


def _bool_param(params: dict, name: str, default: bool) -> bool:
    raw = params.get(name, default)
    if not isinstance(raw, bool):
        raise EngineeringCalcError("invalid_param", f"{name} 须为 bool", {"param": name})
    return bool(raw)


def _enum_param(params: dict, name: str, default: str, allowed: tuple[str, ...]) -> str:
    raw = params.get(name, default)
    if not isinstance(raw, str) or raw.strip() not in allowed:
        raise EngineeringCalcError("param_out_of_range", f"{name} 须为 {list(allowed)} 之一", {"param": name})
    return raw.strip()


def _lap_percent(params: dict) -> float:
    v = req_finite(params, "lap_percent") if "lap_percent" in params else 25.0
    if v not in (25.0, 50.0, 100.0):
        raise EngineeringCalcError("param_out_of_range", "lap_percent 须为 25/50/100", {"param": "lap_percent"})
    return float(v)


def _opt_positive(params: dict, name: str, default: float) -> float:
    v = opt_finite(params, name, default)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正", {"param": name})
    return v


def _anchorage(d_mm: float, grade: str, concrete: str, cover: float, seismic: int, lap_percent: float = 25.0) -> dict:
    """复用 C12 锚固/搭接函数，返回其 results（lab/labE/la/laE/ll/llE，单位 mm）。"""
    r = _c12_anchorage({
        "rebar_grade": grade,
        "concrete_grade": concrete,
        "bar_diameter_mm": float(d_mm),
        "cover_mm": float(cover),
        "seismic_grade": int(seismic),
        "lap_percent": float(lap_percent),
    })
    return r.results


def _rho_min(ft: float, fy: float) -> float:
    return max(0.002, 0.45 * ft / fy)


_COLUMN_RHO_MIN = {1: 0.009, 2: 0.007, 3: 0.006, 4: 0.005}


def _column_rho_min(seismic: int, grade: str) -> float:
    """GB 50011 表 6.3.7-1 全截面纵向钢筋最小率（HRB400 基准；HRB500 −0.001，HPB300 +0.001）。"""
    base = _COLUMN_RHO_MIN[seismic]
    if grade == "HRB500":
        base -= 0.001
    elif grade == "HPB300":
        base += 0.001
    return max(base, 0.001)


def _hook135_end(d_mm: float) -> float:
    return 1.9 * d_mm + max(10.0 * d_mm, 75.0)


def _hook180_end(d_mm: float) -> float:
    return 6.25 * d_mm


def _hook_pair(d_mm: float, kind: str) -> float:
    return 2.0 * (_hook135_end(d_mm) if kind == "135" else _hook180_end(d_mm))


def _item(d_mm: int, grade: str, name: str, single_mm: float, count: int) -> dict:
    if single_mm <= 0 or count < 1:
        raise EngineeringCalcError("param_out_of_range", f"配料项 {name} 单长/根数须为正", {"item": name})
    total_m = float(single_mm) * int(count) / 1000.0
    return {
        "diameter_mm": int(d_mm),
        "grade": grade,
        "item_name": name,
        "single_length_mm": float(single_mm),
        "count": int(count),
        "total_length_m": total_m,
        "weight_kg": total_m * _weight_per_m(d_mm),
    }


def _schedule_weight(schedule: list[dict]) -> float:
    return sum(it["weight_kg"] for it in schedule)


def _bar_count(span_mm: float, spacing_mm: float, start_mm: float) -> int:
    """布筋根数：ceil((span - 2*start)/spacing) + 1；净距 <=0 报错。"""
    net = float(span_mm) - 2.0 * float(start_mm)
    if net <= 0:
        raise EngineeringCalcError("param_out_of_range", "布筋净距(span-2*start) 须为正", {"span_mm": span_mm})
    return math.ceil(net / float(spacing_mm)) + 1


def _start_offset(spacing_mm: float) -> float:
    return min(float(spacing_mm) / 2.0, 50.0)


def _check_inner(size_mm: float, cover: float, name: str) -> None:
    if float(size_mm) - 2.0 * float(cover) <= 0:
        raise EngineeringCalcError("param_out_of_range", f"{name} 须大于 2*cover_mm", {"param": name})


_WEIGHT_NOTE = "理论线重 w=0.00617*d^2 kg/m（GB/T 1499.2 常用表值口径）；直径须为标准公称直径。"


# ---------------------------------------------------------------- 1. 框架柱
def column_takeoff(params: dict) -> CalcResult:
    reject_unknown(params, {
        "column_width_mm", "column_depth_mm", "clear_height_mm",
        "longitudinal_diameter_mm", "longitudinal_count", "longitudinal_grade",
        "stirrup_diameter_mm", "stirrup_grade", "stirrup_spacing_dense_mm", "stirrup_spacing_sparse_mm",
        "inner_tie_count", "column_position", "connection_type", "foundation_depth_mm",
        "stirrup_hook", "cover_mm", "concrete_grade", "seismic_grade", "lap_percent",
        "max_steel_content_kg_m3",
    })
    bw = positive(params, "column_width_mm")
    bd = positive(params, "column_depth_mm")
    hn = positive(params, "clear_height_mm")
    d_long = _req_diameter(params, "longitudinal_diameter_mm")
    n_long = _int_param(params, "longitudinal_count", 4, 1)
    g_long = _grade(params, "longitudinal_grade", "HRB400")
    d_sv = _req_diameter(params, "stirrup_diameter_mm")
    g_sv = _grade(params, "stirrup_grade", "HPB300")
    s_enc = positive(params, "stirrup_spacing_dense_mm")
    s_sparse = positive(params, "stirrup_spacing_sparse_mm")
    n_tie = _int_param(params, "inner_tie_count", 0, 0)
    position = _enum_param(params, "column_position", "middle", ("bottom", "middle", "top"))
    conn = _enum_param(params, "connection_type", "lap", ("lap", "mechanical"))
    hook = _enum_param(params, "stirrup_hook", "135", ("135", "180"))
    conc_name, ft = _concrete(params)
    seismic = _seismic(params)
    cover = _cover(params, 25.0)
    lap_pct = _lap_percent(params)
    max_steel = _opt_positive(params, "max_steel_content_kg_m3", 300.0)
    _check_inner(bw, cover, "column_width_mm")
    _check_inner(bd, cover, "column_depth_mm")

    anch = _anchorage(d_long, g_long, conc_name, cover, seismic, lap_pct)
    lae_long = float(anch["laE_mm"])
    lle_long = float(anch["llE_mm"])

    # 加密区（22G101-1）：上下两端均加密；bottom 下端 max(Hn/3,hc,500)、上端与 middle/top 两端 max(Hn/6,hc,500)
    hc = max(bw, bd)
    l_enc_top = max(hn / 6.0, hc, 500.0)
    l_enc_bot = max(hn / 3.0, hc, 500.0) if position == "bottom" else l_enc_top
    l_enc = l_enc_top
    sparse_len = hn - l_enc_bot - l_enc_top
    if sparse_len < 0:
        raise EngineeringCalcError("param_out_of_range", "非加密区长度(Hn-两端加密区总长) 不得为负，加密区已重叠", {"param": "clear_height_mm"})
    n_enc = (math.ceil(l_enc_bot / s_enc) + 1) + (math.ceil(l_enc_top / s_enc) + 1)
    n_sparse = max(0, math.ceil(sparse_len / s_sparse) - 1)
    levels = n_enc + n_sparse

    fd = positive(params, "foundation_depth_mm") if "foundation_depth_mm" in params else None
    # 纵筋单长：净高 + 底层插筋(直锚/弯锚判别) + 顶层弯折 12d + 搭接连接 llE（机械连接不计搭接）
    bottom_ext = 0.0
    bottom_mode = "none"
    if position == "bottom":
        if fd is not None:
            if fd >= lae_long:
                bottom_ext = lae_long
                bottom_mode = "straight"
            elif fd >= 0.6 * lae_long:
                bottom_ext = fd + max(6.0 * d_long, 150.0)
                bottom_mode = "bent"
            else:
                bottom_ext = fd + 15.0 * d_long
                bottom_mode = "bent15"
        else:
            bottom_ext = lae_long
            bottom_mode = "straight"
    top_ext = 12.0 * d_long if position == "top" else 0.0
    lap_allow = lle_long if conn == "lap" else 0.0
    single_long = hn + bottom_ext + top_ext + lap_allow

    hook_pair = _hook_pair(d_sv, hook)
    outer_single = 2.0 * ((bw - 2.0 * cover) + (bd - 2.0 * cover)) + hook_pair
    tie_single = (min(bw, bd) - 2.0 * cover) + hook_pair

    schedule = [_item(d_long, g_long, "纵筋（框架柱）", single_long, n_long),
                _item(d_sv, g_sv, "箍筋（外箍）", outer_single, levels)]
    if n_tie > 0:
        schedule.append(_item(d_sv, g_sv, "拉筋（内箍）", tie_single, n_tie * levels))
    total_w = _schedule_weight(schedule)
    a_long = n_long * math.pi * d_long * d_long / 4.0
    rho = a_long / (bw * bd)
    rho_min = _column_rho_min(seismic, g_long)
    steel = total_w / (bw * bd * hn / 1e9)

    checks = [
        check_ge("全截面纵筋配筋率(≥ρmin 表6.3.7-1)", rho, rho_min, "-"),
        check_le("柱含钢量上限(kg/m3)", steel, max_steel, "kg/m3"),
        check_le("加密区箍筋间距≤非加密(mm)", s_enc, s_sparse, "mm"),
        check_ge("加密区长度下限(mm)", l_enc, 500.0, "mm"),
        check_ge("顶端加密区长度下限(mm)", l_enc_top, 500.0, "mm"),
        check_ge("底端加密区长度下限(mm)", l_enc_bot, 500.0, "mm"),
    ]
    return CalcResult(
        "rebar.column_takeoff", "structural", "框架柱平法钢筋算量（22G101-1）",
        ["22G101-1", "GB 50010", "GB/T 1499.2"],
        [_WEIGHT_NOTE,
         f"加密区两端均加密（hc=max(b,h)={hc:g}mm）：bottom 下端=max(Hn/3,hc,500)={l_enc_bot:g}mm，middle/top 上下端=max(Hn/6,hc,500)={l_enc_top:g}mm；"
         f"非加密长 {sparse_len:g}mm；加密区根数=ceil(区长/s_enc)+1 两端求和，非加密根数=max(0,ceil(sparse/s_sparse)-1) 避免与加密区末根重叠。",
         f"纵筋单长=Hn+{bottom_mode}插筋{bottom_ext:g}+顶层弯折{top_ext:g}+搭接{conn}({lap_allow:g}mm)，"
         f"锚固/搭接复用 C12 rebar_anchorage_lap（laE={lae_long:.1f}mm，llE={lle_long:.1f}mm，{conc_name}，{seismic} 级抗震，搭接百分率 {lap_pct:g}%）；"
         f"foundation_depth_mm 为基础净埋深；底层：净深≥laE 直锚(l={lae_long:g})、净深≥0.6laE 弯锚(深+max(6d,150mm))、不足取深+15d；非法 position 时仍先校验该值有限正数。",
         f"全截面纵筋最小率按 GB 50011 表6.3.7-1（{g_long} {seismic} 级 ρmin={rho_min:g}）；"
         f"箍筋外箍单长=2*((b-2c)+(h-2c))+{hook}°弯钩2端({hook_pair:g}mm)，内拉筋沿短边 (min(b,h)-2c)+弯钩；90°弯折按中心线净长口径。含钢量按截面×净高混凝土体积。"],
        dict(params),
        {"rebar_schedule": schedule, "total_weight_kg": total_w,
         "steel_content_kg_m3": steel, "rho": rho, "rho_min": rho_min,
         "enc_len_mm": l_enc, "enc_len_top_mm": l_enc_top, "enc_len_bot_mm": l_enc_bot,
         "sparse_len_mm": sparse_len,
         "enc_stirrup_count": n_enc, "sparse_stirrup_count": n_sparse,
         "stirrup_levels": levels, "inner_tie_count": n_tie,
         "longitudinal_single_length_mm": single_long,
         "laE_mm": lae_long, "llE_mm": lle_long, "bottom_anchor_mode": bottom_mode,
         "foundation_depth_mm": (float(fd) if fd is not None else 0.0)},
        checks,
    )


# ---------------------------------------------------------------- 2. 框架梁
def _support_anchor(d_mm: int, grade: str, concrete: str, cover: float, seismic: int,
                    support_width: float) -> tuple[float, str, dict]:
    """支座锚固判别：可用直锚长 bc-c ≥ laE 直锚(取 laE)，否则弯锚 (bc-c)+15d，且直段须≥0.4laE。"""
    anch = _anchorage(d_mm, grade, concrete, cover, seismic)
    lae = float(anch["laE_mm"])
    avail = float(support_width) - float(cover)
    if avail <= 0:
        raise EngineeringCalcError("param_out_of_range", "support_width_mm 须大于 cover_mm", {"param": "support_width_mm"})
    if avail >= lae:
        return lae, "straight", anch
    if avail < 0.4 * lae:
        raise EngineeringCalcError(
            "param_out_of_range",
            f"支座直段长 bc-c={avail:g}mm 不足 0.4*laE={0.4 * lae:.1f}mm，弯锚不满足构造",
            {"param": "support_width_mm"},
        )
    return avail + 15.0 * d_mm, "bent", anch


def beam_takeoff(params: dict) -> CalcResult:
    reject_unknown(params, {
        "beam_width_mm", "beam_height_mm", "net_span_mm", "support_width_mm",
        "top_diameter_mm", "top_count", "top_grade",
        "first_row_count", "second_row_count",
        "bottom_diameter_mm", "bottom_count", "bottom_grade",
        "waist_diameter_mm", "waist_count_per_side", "waist_type", "waist_grade",
        "stirrup_diameter_mm", "stirrup_grade", "stirrup_spacing_dense_mm", "stirrup_spacing_sparse_mm",
        "stirrup_hook", "cover_mm", "concrete_grade", "seismic_grade", "max_steel_content_kg_m3",
    })
    bw = positive(params, "beam_width_mm")
    hb = positive(params, "beam_height_mm")
    ln = positive(params, "net_span_mm")
    bc = positive(params, "support_width_mm")
    d_top = _req_diameter(params, "top_diameter_mm")
    n_top = _int_param(params, "top_count", 2, 1)
    g_top = _grade(params, "top_grade", "HRB400")
    n_row1 = _int_param(params, "first_row_count", 0, 0)
    n_row2 = _int_param(params, "second_row_count", 0, 0)
    d_bot = _req_diameter(params, "bottom_diameter_mm")
    n_bot = _int_param(params, "bottom_count", 2, 1)
    g_bot = _grade(params, "bottom_grade", "HRB400")
    d_waist = _opt_diameter(params, "waist_diameter_mm", 12)
    n_waist_side = _int_param(params, "waist_count_per_side", 0, 0)
    waist_type = _enum_param(params, "waist_type", "construction", ("construction", "torsion"))
    g_waist = _grade(params, "waist_grade", "HRB400")
    d_sv = _req_diameter(params, "stirrup_diameter_mm")
    g_sv = _grade(params, "stirrup_grade", "HPB300")
    s_enc = positive(params, "stirrup_spacing_dense_mm")
    s_sparse = positive(params, "stirrup_spacing_sparse_mm")
    hook = _enum_param(params, "stirrup_hook", "135", ("135", "180"))
    conc_name, ft = _concrete(params)
    seismic = _seismic(params)
    cover = _cover(params, 25.0)
    max_steel = _opt_positive(params, "max_steel_content_kg_m3", 300.0)
    _check_inner(bw, cover, "beam_width_mm")
    _check_inner(hb, cover, "beam_height_mm")

    anch_top_len, mode_top, anch_top = _support_anchor(d_top, g_top, conc_name, cover, seismic, bc)
    anch_bot_len, mode_bot, anch_bot = _support_anchor(d_bot, g_bot, conc_name, cover, seismic, bc)

    # 纵筋单长（两端支座等宽口径声明）
    single_top = ln + 2.0 * anch_top_len
    single_bot = ln + 2.0 * anch_bot_len
    schedule = [_item(d_top, g_top, "上部通长筋", single_top, n_top)]
    if n_row1 > 0:
        schedule.append(_item(d_top, g_top, "支座负筋（第一排）", ln / 3.0 + anch_top_len, 2 * n_row1))
    if n_row2 > 0:
        schedule.append(_item(d_top, g_top, "支座负筋（第二排）", ln / 4.0 + anch_top_len, 2 * n_row2))
    schedule.append(_item(d_bot, g_bot, "下部纵筋", single_bot, n_bot))
    single_waist = 0.0
    if n_waist_side > 0:
        if waist_type == "construction":
            waist_anch = 15.0 * d_waist
        else:
            waist_anch, _waist_mode, _waist_anch = _support_anchor(d_waist, g_waist, conc_name, cover, seismic, bc)
        single_waist = ln + 2.0 * waist_anch
        schedule.append(_item(d_waist, g_waist, "腰筋（侧面）", single_waist, 2 * n_waist_side))

    # 箍筋：加密区一级 max(2hb,500)、其余 max(1.5hb,500)；两端起步 50mm，非加密根数避免与加密区末根重叠
    factor = 2.0 if seismic == 1 else 1.5
    l_enc = max(factor * hb, 500.0)
    sparse_len = ln - 2.0 * l_enc
    if sparse_len < 0:
        raise EngineeringCalcError("param_out_of_range", "非加密区长度(net_span-2*加密区长) 不得为负，加密区已重叠", {"param": "net_span_mm"})
    n_enc_one = math.ceil((l_enc - 50.0) / s_enc) + 1 if l_enc > 50.0 else 1
    n_sparse = max(0, math.ceil(sparse_len / s_sparse) - 1)
    n_stirrup = 2 * n_enc_one + n_sparse
    stirrup_single = 2.0 * ((bw - 2.0 * cover) + (hb - 2.0 * cover)) + _hook_pair(d_sv, hook)
    schedule.append(_item(d_sv, g_sv, "箍筋", stirrup_single, n_stirrup))

    total_w = _schedule_weight(schedule)
    a_top = n_top * math.pi * d_top * d_top / 4.0
    rho_top = a_top / (bw * hb)
    a_bot = n_bot * math.pi * d_bot * d_bot / 4.0
    rho_bot = a_bot / (bw * hb)
    rho_min = _rho_min(ft, _GRADES[g_top])
    rho_min_bot = _rho_min(ft, _GRADES[g_bot])
    steel = total_w / (bw * hb * ln / 1e9)
    checks = [
        check_ge("上部纵筋配筋率(≥ρmin)", rho_top, rho_min, "-"),
        check_ge("下部纵筋配筋率(≥ρmin)", rho_bot, rho_min_bot, "-"),
        check_le("梁含钢量上限(kg/m3)", steel, max_steel, "kg/m3"),
        check_le("加密区箍筋间距≤非加密(mm)", s_enc, s_sparse, "mm"),
    ]
    return CalcResult(
        "rebar.beam_takeoff", "structural", "框架梁平法钢筋算量（22G101-1）",
        ["22G101-1", "GB 50010", "GB/T 1499.2"],
        [_WEIGHT_NOTE,
         f"支座负筋一排延伸 Ln/3={ln / 3.0:g}mm、二排 Ln/4={ln / 4.0:g}mm（两端各一份，根数×2）；"
         "上下纵筋端锚复用 C12 laE 并按可用直锚长 bc-c 自动判别直锚/弯锚(+15d)，两端支座等宽口径。",
         f"腰筋 {waist_type}：单长=Ln+2*锚长（构造 15d / 抗扭复用支座锚固判别直锚 laE 或弯锚 (bc-c)+15d）={single_waist:g}mm；"
         f"箍筋加密区 max({factor:g}hb,500)={l_enc:g}mm（{seismic} 级抗震），两端起步 50mm：单端根数=ceil((Lenc-50)/s_enc)+1，非加密根数=max(0,ceil(sparse/s_sparse)-1) 避免重叠；"
         f"箍筋单长=2*((b-2c)+(hb-2c))+{hook}°弯钩两端，90°弯折按中心线净长口径；上下纵筋配筋率分别按各自牌号 ρmin 校核。"],
        dict(params),
        {"rebar_schedule": schedule, "total_weight_kg": total_w,
         "steel_content_kg_m3": steel, "rho_top": rho_top, "rho_bot": rho_bot, "rho_min": rho_min, "rho_min_bot": rho_min_bot,
         "enc_len_mm": l_enc, "sparse_len_mm": sparse_len,
         "enc_stirrup_count": 2 * n_enc_one, "sparse_stirrup_count": n_sparse,
         "stirrup_count": n_stirrup,
         "top_single_length_mm": single_top, "bottom_single_length_mm": single_bot,
         "waist_single_length_mm": single_waist,
         "anchor_mode_top": mode_top, "anchor_mode_bottom": mode_bot,
         "anchorage_top_mm": anch_top_len, "anchorage_bottom_mm": anch_bot_len,
         "laE_top_mm": float(anch_top["laE_mm"]), "laE_bottom_mm": float(anch_bot["laE_mm"])},
        checks,
    )


# ---------------------------------------------------------------- 3. 楼板
def slab_takeoff(params: dict) -> CalcResult:
    reject_unknown(params, {
        "slab_length_mm", "slab_width_mm", "slab_thickness_mm",
        "spacing_x_mm", "spacing_y_mm",
        "bottom_diameter_mm", "bottom_grade", "negative_diameter_mm", "negative_grade",
        "negative_extend_mm", "dist_diameter_mm", "dist_grade", "dist_spacing_mm",
        "cover_mm", "concrete_grade", "max_spacing_mm", "max_steel_kg_m2",
    })
    lx = positive(params, "slab_length_mm")
    ly = positive(params, "slab_width_mm")
    t = positive(params, "slab_thickness_mm")
    sx = positive(params, "spacing_x_mm")
    sy = positive(params, "spacing_y_mm")
    d_bot = _req_diameter(params, "bottom_diameter_mm")
    g_bot = _grade(params, "bottom_grade", "HRB400")
    d_neg = _opt_diameter(params, "negative_diameter_mm", d_bot)
    g_neg = _grade(params, "negative_grade", "HRB400")
    extend = non_negative(params, "negative_extend_mm") if "negative_extend_mm" in params else 0.0
    d_dist = _opt_diameter(params, "dist_diameter_mm", 8)
    g_dist = _grade(params, "dist_grade", "HPB300")
    s_dist = _opt_positive(params, "dist_spacing_mm", 200.0)
    conc_name, ft = _concrete(params)
    cover = _cover(params, 20.0)
    max_spacing = _opt_positive(params, "max_spacing_mm", 200.0)
    max_steel2 = _opt_positive(params, "max_steel_kg_m2", 150.0)
    _check_inner(lx, cover, "slab_length_mm")
    _check_inner(ly, cover, "slab_width_mm")
    _check_inner(t, cover, "slab_thickness_mm")
    # 负筋沿 Y 向两端（板边）向内延伸，兩端延伸帶不得重叠：require 2*extend <= ly（extend 须 < ly）
    if extend > 0 and not (2.0 * extend < ly):
        raise EngineeringCalcError("param_out_of_range", "negative_extend_mm 须满足 2*extend < slab_width_mm（两端延伸带不重叠）", {"param": "negative_extend_mm"})

    start_x = _start_offset(sx)
    start_y = _start_offset(sy)
    # X 向底筋(沿板长)按 Y 向间距布满板宽；Y 向底筋(沿板宽)按 X 向间距布满板长
    n_x = _bar_count(ly, sy, start_y)
    n_y = _bar_count(lx, sx, start_x)
    schedule = [
        _item(d_bot, g_bot, "底筋（X向）", lx - 2.0 * cover, n_x),
        _item(d_bot, g_bot, "底筋（Y向）", ly - 2.0 * cover, n_y),
    ]
    single_neg = 0.0
    n_dist_total = 0
    if extend > 0:
        # 支座负筋沿 Y 向两端布置：水平延伸 + 竖弯段(t-2c)，根数按 X 间距布满板长、两端×2
        single_neg = extend + (t - 2.0 * cover)
        if single_neg <= 0:
            raise EngineeringCalcError("param_out_of_range", "负筋单长(延伸+弯折高) 须为正", {"param": "negative_extend_mm"})
        schedule.append(_item(d_neg, g_neg, "支座负筋", single_neg, 2 * n_y))
        # 分布筋沿 X 向在负筋带内：单根沿板长，按 dist_spacing 布筋，根数=floor(extend/s_dist)+1 每端、两端×2
        n_dist_total = 2 * (int(math.floor(extend / s_dist)) + 1)
        schedule.append(_item(d_dist, g_dist, "分布筋", lx - 2.0 * cover, n_dist_total))

    total_w = _schedule_weight(schedule)
    a_bar = math.pi * d_bot * d_bot / 4.0
    rho_x = (a_bar * (1000.0 / sy)) / (1000.0 * t)
    rho_y = (a_bar * (1000.0 / sx)) / (1000.0 * t)
    rho_min = _rho_min(ft, _GRADES[g_bot])
    steel2 = total_w / (lx * ly / 1e6)
    checks = [
        check_ge("X向底筋配筋率(≥ρmin)", rho_x, rho_min, "-"),
        check_ge("Y向底筋配筋率(≥ρmin)", rho_y, rho_min, "-"),
        check_le("板含钢量上限(kg/m2)", steel2, max_steel2, "kg/m2"),
        check_le("X向间距上限(mm)", sx, max_spacing, "mm"),
        check_le("Y向间距上限(mm)", sy, max_spacing, "mm"),
    ]
    return CalcResult(
        "rebar.slab_takeoff", "structural", "现浇楼板平法钢筋算量（22G101-1）",
        ["22G101-1", "GB 50010", "GB/T 1499.2"],
        [_WEIGHT_NOTE,
         f"底筋根数按起步 start=min(s/2,50mm)（距板边）：X 向 count=ceil((Ly-2*start_y)/sy)+1={n_x}，Y 向 count=ceil((Lx-2*start_x)/sx)+1={n_y}（start_x={start_x:g}，start_y={start_y:g}）；"
         "底筋单长=边长-2c（中心线净长口径）。",
         f"支座负筋（extend={extend:g}mm>0 时计入）：沿 Y 向两端布置，单长=延伸+竖弯段(t-2c)={single_neg:g}mm（两端延伸带 2*extend<Ly 不重叠），根数按 X 间距布满板长×2端；"
         f"分布筋沿 X 向置于负筋带内，单长=Lx-2c，按 dist_spacing={s_dist:g}mm 布筋，根数=floor(extend/s_dist)+1 每端×2={n_dist_total}。含钢量 kg/m2=总重/板面积。"],
        dict(params),
        {"rebar_schedule": schedule, "total_weight_kg": total_w,
         "steel_content_kg_m2": steel2, "rho_x": rho_x, "rho_y": rho_y, "rho_min": rho_min,
         "bottom_x_count": n_x, "bottom_y_count": n_y,
         "negative_single_length_mm": single_neg, "dist_count": n_dist_total,
         "start_offset_mm": start_x, "start_x_mm": start_x, "start_y_mm": start_y,
         "dist_spacing_mm": s_dist},
        checks,
    )


# ---------------------------------------------------------------- 4. 剪力墙
def shear_wall_takeoff(params: dict) -> CalcResult:
    reject_unknown(params, {
        "wall_length_mm", "wall_height_mm", "wall_thickness_mm",
        "vertical_diameter_mm", "vertical_spacing_mm", "vertical_grade",
        "horizontal_diameter_mm", "horizontal_spacing_mm", "horizontal_grade",
        "tie_diameter_mm", "tie_spacing_mm", "tie_grade",
        "layout", "vertical_lap", "lap_percent", "cover_mm", "concrete_grade", "seismic_grade",
        "max_spacing_mm", "max_steel_content_kg_m3",
    })
    length = positive(params, "wall_length_mm")
    height = positive(params, "wall_height_mm")
    thick = positive(params, "wall_thickness_mm")
    d_v = _req_diameter(params, "vertical_diameter_mm")
    s_v = positive(params, "vertical_spacing_mm")
    g_v = _grade(params, "vertical_grade", "HRB400")
    d_h = _req_diameter(params, "horizontal_diameter_mm")
    s_h = positive(params, "horizontal_spacing_mm")
    g_h = _grade(params, "horizontal_grade", "HRB400")
    d_tie = _req_diameter(params, "tie_diameter_mm")
    s_tie = positive(params, "tie_spacing_mm")
    g_tie = _grade(params, "tie_grade", "HPB300")
    layout = _enum_param(params, "layout", "rectangular", ("rectangular", "plum_blossom"))
    v_lap = _bool_param(params, "vertical_lap", False)
    lap_pct = _lap_percent(params)
    conc_name, ft = _concrete(params)
    seismic = _seismic(params)
    cover = _cover(params, 20.0)
    max_spacing = _opt_positive(params, "max_spacing_mm", 300.0)
    max_steel = _opt_positive(params, "max_steel_content_kg_m3", 250.0)
    _check_inner(length, cover, "wall_length_mm")
    _check_inner(height, cover, "wall_height_mm")
    _check_inner(thick, cover, "wall_thickness_mm")

    start_v = _start_offset(s_v)
    start_h = _start_offset(s_h)
    n_v_one = _bar_count(length, s_v, start_v)
    n_h_one = _bar_count(height, s_h, start_h)
    single_v = height - 2.0 * cover
    lle_v = 0.0
    if v_lap:
        lle_v = float(_anchorage(d_v, g_v, conc_name, cover, seismic, lap_pct)["llE_mm"])
        single_v += lle_v
    single_h = length - 2.0 * cover

    cols = int(math.floor((length - 2.0 * cover) / s_tie)) + 1
    rows = int(math.floor((height - 2.0 * cover) / s_tie)) + 1
    n_tie_rect = cols * rows
    n_tie = 2 * n_tie_rect if layout == "plum_blossom" else n_tie_rect
    single_tie = (thick - 2.0 * cover) + _hook_pair(d_tie, "135")

    schedule = [
        _item(d_v, g_v, "竖向分布筋", single_v, 2 * n_v_one),
        _item(d_h, g_h, "水平分布筋", single_h, 2 * n_h_one),
        _item(d_tie, g_tie, "拉筋", single_tie, n_tie),
    ]
    total_w = _schedule_weight(schedule)
    rho_v = (2.0 * (math.pi * d_v * d_v / 4.0) * (1000.0 / s_v)) / (1000.0 * thick)
    rho_h = (2.0 * (math.pi * d_h * d_h / 4.0) * (1000.0 / s_h)) / (1000.0 * thick)
    rho_min_v = 0.0025 if seismic in (1, 2, 3) else 0.002
    rho_min_h = 0.0025 if seismic in (1, 2, 3) else 0.002
    steel = total_w / (length * height * thick / 1e9)
    checks = [
        check_ge("竖向分布筋配筋率(≥ρmin)", rho_v, rho_min_v, "-"),
        check_ge("水平分布筋配筋率(≥ρmin)", rho_h, rho_min_h, "-"),
        check_le("墙体含钢量上限(kg/m3)", steel, max_steel, "kg/m3"),
        check_le("竖向间距上限(mm)", s_v, max_spacing, "mm"),
        check_le("水平间距上限(mm)", s_h, max_spacing, "mm"),
    ]
    return CalcResult(
        "rebar.shear_wall_takeoff", "structural", "剪力墙平法钢筋算量（22G101-1）",
        ["22G101-1", "GB 50010", "GB/T 1499.2"],
        [_WEIGHT_NOTE,
         f"双排分布筋根数按起步 min(s/2,50) 公式后×2 面：竖向单面 {n_v_one} 根、水平单面 {n_h_one} 根；单长=对应边长-2c（中心线净长），"
         f"竖向搭接开关 vertical_lap={v_lap} 时加复用 C12 llE（{lle_v:g}mm）。",
         f"拉筋 {layout}：列=floor((L-2c)/s_tie)+1={cols}、行={rows}，矩形根数 {n_tie_rect}，"
         f"{'梅花布置根数为矩形 2 倍' if layout == 'plum_blossom' else '矩形布置'}，计 {n_tie} 根；单长=(t-2c)+135°弯钩两端。墙体含钢量按 L*H*t 体积。"],
        dict(params),
        {"rebar_schedule": schedule, "total_weight_kg": total_w,
         "steel_content_kg_m3": steel, "rho_v": rho_v, "rho_h": rho_h,
         "rho_min_v": rho_min_v, "rho_min_h": rho_min_h,
         "vertical_count": 2 * n_v_one, "horizontal_count": 2 * n_h_one,
         "tie_count": n_tie, "tie_count_rectangular": n_tie_rect,
         "vertical_single_length_mm": single_v, "horizontal_single_length_mm": single_h,
         "tie_single_length_mm": single_tie, "vertical_lap_mm": lle_v, "layout": layout},
        checks,
    )


# ---------------------------------------------------------------- 5. 基础
def foundation_takeoff(params: dict) -> CalcResult:
    reject_unknown(params, {
        "foundation_length_mm", "foundation_width_mm", "thickness_mm", "foundation_type",
        "bottom_x_diameter_mm", "bottom_x_spacing_mm", "bottom_x_grade",
        "bottom_y_diameter_mm", "bottom_y_spacing_mm", "bottom_y_grade",
        "include_top", "top_diameter_x_mm", "top_diameter_y_mm", "top_grade",
        "apply_09_rule", "cover_mm", "concrete_grade", "max_steel_content_kg_m3",
    })
    bx = positive(params, "foundation_length_mm")
    by = positive(params, "foundation_width_mm")
    th = positive(params, "thickness_mm")
    ftype = _enum_param(params, "foundation_type", "independent", ("independent", "raft", "pile_cap"))
    d_bx = _req_diameter(params, "bottom_x_diameter_mm")
    s_bx = positive(params, "bottom_x_spacing_mm")
    g_bx = _grade(params, "bottom_x_grade", "HRB400")
    d_by = _req_diameter(params, "bottom_y_diameter_mm")
    s_by = positive(params, "bottom_y_spacing_mm")
    g_by = _grade(params, "bottom_y_grade", "HRB400")
    include_top = _bool_param(params, "include_top", False)
    d_tx = _opt_diameter(params, "top_diameter_x_mm", d_bx)
    d_ty = _opt_diameter(params, "top_diameter_y_mm", d_by)
    g_top = _grade(params, "top_grade", "HRB400")
    apply09 = _bool_param(params, "apply_09_rule", True)
    conc_name, ft = _concrete(params)
    cover = _cover(params, 40.0)
    max_steel = _opt_positive(params, "max_steel_content_kg_m3", 200.0)
    _check_inner(bx, cover, "foundation_length_mm")
    _check_inner(by, cover, "foundation_width_mm")
    _check_inner(th, cover, "thickness_mm")

    start_x = _start_offset(s_bx)
    start_y = _start_offset(s_by)
    # X 向底筋(沿 Bx)按 X 间距布满 By；Y 向底筋(沿 By)按 Y 间距布满 Bx
    n_x = _bar_count(by, s_bx, start_x)
    n_y = _bar_count(bx, s_by, start_y)
    len_x = bx - 2.0 * cover
    len_y = by - 2.0 * cover
    use09_x = apply09 and ftype == "independent" and bx >= 2500.0
    use09_y = apply09 and ftype == "independent" and by >= 2500.0

    def _direction(prefix, d_mm, grade, full_len, count, use09, side_mm):
        items = []
        if use09 and count >= 1:
            n_full = min(2, count)
            items.append(_item(d_mm, grade, f"{prefix}（满长最外侧）", full_len, n_full))
            n_red = max(0, count - n_full)
            if n_red > 0:
                items.append(_item(d_mm, grade, f"{prefix}（0.9边长缩减）", 0.9 * side_mm, n_red))
        else:
            items.append(_item(d_mm, grade, prefix, full_len, count))
        return items

    schedule: list[dict] = []
    schedule += _direction("底板筋（X向）", d_bx, g_bx, len_x, n_x, use09_x, bx)
    schedule += _direction("底板筋（Y向）", d_by, g_by, len_y, n_y, use09_y, by)
    if include_top:
        schedule += _direction("顶板筋（X向）", d_tx, g_top, len_x, n_x, False, bx)
        schedule += _direction("顶板筋（Y向）", d_ty, g_top, len_y, n_y, False, by)

    total_w = _schedule_weight(schedule)
    rho_x = ((math.pi * d_bx * d_bx / 4.0) * (1000.0 / s_bx)) / (1000.0 * th)
    rho_y = ((math.pi * d_by * d_by / 4.0) * (1000.0 / s_by)) / (1000.0 * th)
    rho_min = _rho_min(ft, _GRADES[g_bx])
    rho_min_y = _rho_min(ft, _GRADES[g_by])
    steel = total_w / (bx * by * th / 1e9)
    checks = [
        check_ge("X向底筋配筋率(≥ρmin)", rho_x, rho_min, "-"),
        check_ge("Y向底筋配筋率(≥ρmin)", rho_y, rho_min_y, "-"),
        check_le("基础含钢量上限(kg/m3)", steel, max_steel, "kg/m3"),
    ]
    return CalcResult(
        "rebar.foundation_takeoff", "structural", "独立基础/承台/筏板平法钢筋算量（22G101-3）",
        ["22G101-3", "GB 50010", "GB/T 1499.2"],
        [_WEIGHT_NOTE,
         f"底筋根数按起步 min(s/2,50) 公式：X 向 {n_x} 根（沿 Bx，单长 {len_x:g}mm）、Y 向 {n_y} 根（沿 By，单长 {len_y:g}mm），单长=边长-2c；"
         f"include_top={include_top} 时顶板同根数同单长（直径可另设）。",
         f"22G101-3 独立基础 0.9 规则（仅底板）：apply_09_rule={apply09} 且类型={ftype} 时，X 向边长 {bx:g}mm/Y 向 {by:g}mm ≥2500mm 的方向两侧最外侧 min(2,count) 根满长、其余取 0.9*全边长；"
         f"顶板筋固定 use09=False 全满长；筏板/承台或关规则时全部满长。含钢量按 Bx*By*厚 体积。"],
        dict(params),
        {"rebar_schedule": schedule, "total_weight_kg": total_w,
         "steel_content_kg_m3": steel, "rho_x": rho_x, "rho_y": rho_y, "rho_min": rho_min, "rho_min_y": rho_min_y,
         "bottom_x_count": n_x, "bottom_y_count": n_y,
         "bottom_x_single_length_mm": len_x, "bottom_y_single_length_mm": len_y,
         "apply_09_x": use09_x, "apply_09_y": use09_y, "include_top": include_top},
        checks,
    )


# ---------------------------------------------------------------- 6. 楼梯
def stair_takeoff(params: dict) -> CalcResult:
    reject_unknown(params, {
        "horizontal_net_span_mm", "flight_rise_mm", "flight_width_mm", "slab_thickness_mm",
        "bottom_diameter_mm", "bottom_spacing_mm", "bottom_grade",
        "top_diameter_mm", "top_spacing_mm", "top_grade", "top_mode", "negative_extend_mm",
        "dist_diameter_mm", "dist_spacing_mm", "dist_grade",
        "cover_mm", "concrete_grade", "seismic_grade", "max_steel_content_kg_m3",
    })
    lx = positive(params, "horizontal_net_span_mm")
    rise = positive(params, "flight_rise_mm")
    width = positive(params, "flight_width_mm")
    t = positive(params, "slab_thickness_mm")
    d_bot = _req_diameter(params, "bottom_diameter_mm")
    s_bot = positive(params, "bottom_spacing_mm")
    g_bot = _grade(params, "bottom_grade", "HRB400")
    d_top = _req_diameter(params, "top_diameter_mm")
    s_top = positive(params, "top_spacing_mm")
    g_top = _grade(params, "top_grade", "HRB400")
    top_mode = _enum_param(params, "top_mode", "negative", ("negative", "through"))
    extend = _opt_positive(params, "negative_extend_mm", lx / 5.0) if "negative_extend_mm" in params else lx / 5.0
    d_dist = _req_diameter(params, "dist_diameter_mm")
    s_dist = positive(params, "dist_spacing_mm")
    g_dist = _grade(params, "dist_grade", "HPB300")
    conc_name, ft = _concrete(params)
    seismic = _seismic(params)
    cover = _cover(params, 20.0)
    max_steel = _opt_positive(params, "max_steel_content_kg_m3", 250.0)
    _check_inner(width, cover, "flight_width_mm")
    _check_inner(t, cover, "slab_thickness_mm")

    slope_len = math.sqrt(lx * lx + rise * rise)
    cos_a = lx / slope_len
    if cos_a <= 0:
        raise EngineeringCalcError("param_out_of_range", "斜板倾角余弦须为正", {"param": "horizontal_net_span_mm"})
    anch_bot = float(_anchorage(d_bot, g_bot, conc_name, cover, seismic)["laE_mm"])
    anch_top = float(_anchorage(d_top, g_top, conc_name, cover, seismic)["laE_mm"])

    n_bot = _bar_count(width, s_bot, _start_offset(s_bot))
    n_top = _bar_count(width, s_top, _start_offset(s_top))
    n_dist = _bar_count(slope_len, s_dist, _start_offset(s_dist))

    single_bot = slope_len + 2.0 * anch_bot
    if single_bot <= 0:
        raise EngineeringCalcError("param_out_of_range", "斜板下部受力筋单长须为正", {"param": "bottom_diameter_mm"})
    schedule = [_item(d_bot, g_bot, "下部受力筋（斜板）", single_bot, n_bot)]
    single_top = 0.0
    if top_mode == "through":
        single_top = slope_len + 2.0 * anch_top
        if single_top <= 0:
            raise EngineeringCalcError("param_out_of_range", "斜板上部通长筋单长须为正", {"param": "top_diameter_mm"})
        schedule.append(_item(d_top, g_top, "上部通长筋", single_top, n_top))
    else:
        single_top = extend / cos_a + (t - 2.0 * cover)
        if single_top <= 0:
            raise EngineeringCalcError("param_out_of_range", "支座负筋单长须为正", {"param": "negative_extend_mm"})
        schedule.append(_item(d_top, g_top, "支座负筋", single_top, 2 * n_top))
    single_dist = width - 2.0 * cover
    schedule.append(_item(d_dist, g_dist, "分布筋", single_dist, n_dist))

    total_w = _schedule_weight(schedule)
    rho_bot = ((math.pi * d_bot * d_bot / 4.0) * (1000.0 / s_bot)) / (1000.0 * t)
    rho_min = _rho_min(ft, _GRADES[g_bot])
    volume = width * slope_len * t / 1e9
    steel = total_w / volume
    checks = [
        check_ge("下部受力筋配筋率(≥ρmin)", rho_bot, rho_min, "-"),
        check_le("梯板含钢量上限(kg/m3)", steel, max_steel, "kg/m3"),
        check_ge("斜板倾角余弦 cosα 下限", cos_a, 0.3, "-"),
    ]
    return CalcResult(
        "rebar.stair_takeoff", "structural", "板式楼梯平法钢筋算量（22G101-2）",
        ["22G101-2", "GB 50010", "GB/T 1499.2"],
        [_WEIGHT_NOTE,
         f"斜长={slope_len:.1f}mm，cosα=Lx/slope={cos_a:.4f}（Lx={lx:g}mm，梯段高差={rise:g}mm）；"
         f"下部筋单长=slope+2*laE 两端直锚（不再多扣保护层，复用 C12，laE={anch_bot:.1f}mm），根数按起步 min(s/2,50) 布满梯宽。",
         f"上部 {top_mode}：{'单长同下部口径、laE=' + format(anch_top, '.1f') + 'mm' if top_mode == 'through' else '支座负筋单长=延伸/cosα+竖段(t-2c)，延伸 ' + format(extend, 'g') + 'mm(缺省水平净跨/5)，两端×2'}；"
         f"分布筋沿梯宽方向、单长=W-2c，根数沿斜长按 dist_spacing 布筋。混凝土体积按梯宽×斜长×板厚近似（不计踏步三角）。"],
        dict(params),
        {"rebar_schedule": schedule, "total_weight_kg": total_w,
         "steel_content_kg_m3": steel, "rho_bottom": rho_bot, "rho_min": rho_min,
         "slope_length_mm": slope_len, "cos_alpha": cos_a,
         "bottom_single_length_mm": single_bot, "top_single_length_mm": single_top,
         "dist_single_length_mm": single_dist,
         "bottom_count": n_bot, "top_count": (n_top if top_mode == "through" else 2 * n_top),
         "dist_count": n_dist, "anchorage_bottom_mm": anch_bot, "anchorage_top_mm": anch_top,
         "top_mode": top_mode},
        checks,
    )


# ---------------------------------------------------------------- 7. 定尺下料
def _pack(pieces: list[tuple[float, str]], stock: float, kerf: float, mode: str) -> list[dict]:
    bins: list[dict] = []
    for length, label in pieces:
        target = None
        if mode == "ffd":
            for b in bins:
                if b["sum_len"] + float(length) + b["count"] * kerf <= stock + 1e-9:
                    target = b
                    break
        else:  # bfd：余料最小的可行桶
            best_rem = None
            for b in bins:
                rem = stock - (b["sum_len"] + float(length) + b["count"] * kerf)
                if rem >= -1e-9 and (best_rem is None or rem < best_rem):
                    best_rem = rem
                    target = b
        if target is None:
            target = {"pieces": [], "sum_len": 0.0, "count": 0}
            bins.append(target)
        target["pieces"].append({"length_mm": float(length), "label": label})
        target["sum_len"] = float(target["sum_len"]) + float(length)
        target["count"] = int(target["count"]) + 1
    out = []
    for i, b in enumerate(bins, start=1):
        s = float(b["sum_len"])
        k = int(b["count"])
        used = s + k * kerf
        out.append({
            "index": i,
            "pieces": b["pieces"],
            "piece_count": k,
            "used_length_mm": float(used),
            "remainder_mm": float(max(0.0, stock - s - k * kerf)),
        })
    return out


def cutting_stock(params: dict) -> CalcResult:
    reject_unknown(params, {
        "demands", "diameter_mm", "grade", "stock_length_mm", "kerf_mm", "max_waste_percent",
    })
    d = _req_diameter(params, "diameter_mm")
    grade = _grade(params, "grade", "HRB400")
    stock = _opt_positive(params, "stock_length_mm", 12000.0)
    kerf = non_negative(params, "kerf_mm") if "kerf_mm" in params else 0.0
    if kerf >= stock:
        raise EngineeringCalcError("param_out_of_range", "kerf_mm 须小于 stock_length_mm", {"param": "kerf_mm"})
    max_waste = opt_finite(params, "max_waste_percent", 5.0)
    if not (0.0 <= max_waste <= 100.0):
        raise EngineeringCalcError("param_out_of_range", "max_waste_percent 须在 [0,100]", {"param": "max_waste_percent"})
    if "demands" not in params:
        raise EngineeringCalcError("missing_param", "缺少必填参数: demands", {"param": "demands"})
    demands = params["demands"]
    if not isinstance(demands, list) or not demands:
        raise EngineeringCalcError("invalid_param", "demands 必须为非空列表 [{length_mm, count, label?}]", {"param": "demands"})

    pieces: list[tuple[float, str]] = []
    schedule_map: dict[tuple[float, str], int] = {}
    total_pieces = 0
    for idx, dem in enumerate(demands):
        if not isinstance(dem, dict):
            raise EngineeringCalcError("invalid_param", f"demands[{idx}] 必须为对象", {"param": "demands"})
        extra = set(dem) - {"length_mm", "count", "label"}
        if extra:
            raise EngineeringCalcError("unknown_param", f"demands[{idx}] 未识别键: {sorted(extra)}", {"param": "demands"})
        if "length_mm" not in dem or "count" not in dem:
            raise EngineeringCalcError("missing_param", f"demands[{idx}] 缺 length_mm/count", {"param": "demands"})
        raw_len = req_finite(dem, "length_mm")
        if raw_len <= 0:
            raise EngineeringCalcError("param_not_positive", f"demands[{idx}].length_mm 必须为正，实际 {raw_len:g}", {"param": "demands"})
        raw_cnt = req_finite(dem, "count")
        if int(raw_cnt) != raw_cnt or raw_cnt < 1:
            raise EngineeringCalcError("param_out_of_range", f"demands[{idx}].count 须为 ≥1 整数，实际 {raw_cnt:g}", {"param": "demands"})
        label_raw = dem.get("label", "")
        if not isinstance(label_raw, str):
            raise EngineeringCalcError("invalid_param", f"demands[{idx}].label 须为字符串", {"param": "demands"})
        label = label_raw
        if raw_len > stock + 1e-9:
            raise EngineeringCalcError(
                "demand_exceeds_stock",
                f"demands[{idx}] 单段 length_mm={raw_len:g} 超过定尺 stock_length_mm={stock:g}，须接长或改定尺后重算",
                {"param": "demands", "index": idx},
            )
        cnt = int(raw_cnt)
        if total_pieces + cnt > 10000:
            raise EngineeringCalcError("param_out_of_range", "demands 总件数超过 10000 上限", {"param": "demands"})
        total_pieces += cnt
        name = label if label.strip() else f"定尺下料件 L{raw_len:g}"
        key = (float(raw_len), name)
        schedule_map[key] = schedule_map.get(key, 0) + cnt
        for _ in range(cnt):
            pieces.append((float(raw_len), name))

    # 确定性降序排样；同长保持输入序（Python 稳定排序）
    ordered = sorted(pieces, key=lambda p: -p[0])
    ffd_bins = _pack(ordered, stock, kerf, "ffd")
    bfd_bins = _pack(ordered, stock, kerf, "bfd")
    if len(bfd_bins) <= len(ffd_bins):
        chosen, strategy = bfd_bins, "bfd"
    else:
        chosen, strategy = ffd_bins, "ffd"

    net_len = sum(p[0] for p in pieces)
    stock_total = len(chosen) * stock
    waste = (1.0 - net_len / stock_total) * 100.0 if stock_total > 0 else 0.0
    w_m = _weight_per_m(d)
    net_w = net_len / 1000.0 * w_m
    gross_w = stock_total / 1000.0 * w_m
    schedule = [_item(d, grade, name, length, cnt) for (length, name), cnt in sorted(schedule_map.items(), key=lambda kv: (-kv[0][0], kv[0][1]))]
    checks: list = []
    if max_waste <= 0:
        checks.append(CheckItem("综合损耗率上限(%)", float(waste), 0.0, "%", 0.0 if waste <= 0 else 999.0, waste <= 0))
    else:
        checks.append(check_le("综合损耗率上限(%)", waste, max_waste, "%"))
    return CalcResult(
        "rebar.cutting_stock", "structural", "钢筋定尺优化下料排样（1D Cutting Stock）",
        ["GB/T 1499.2", "GB 50010"],
        [_WEIGHT_NOTE,
         f"双策略确定性排样：FFD {len(ffd_bins)} 根 vs BFD {len(bfd_bins)} 根，择优取 {strategy}（根数少优先，平手取 BFD）；"
         "件按长降序稳定排序；横切锯缝口径：k 件可行 Σlen+(k−1)*kerf≤stock，余料=max(0, stock−Σlen−k*kerf)，含尾料切口；单段 length>stock 报错拒绝，整根 length==stock 允许直用（尾料需横切时再扣 1 个 kerf）。",
         f"综合损耗率=(1-净长/原料总长)*100，校核 ≤max_waste_percent={max_waste:g}%；净重按净长、毛重按原料总长×线重（Φ{d}，{grade}）。"],
        dict(params),
        {"rebar_schedule": schedule, "total_weight_kg": net_w,
         "net_weight_kg": net_w, "gross_weight_kg": gross_w,
         "diameter_mm": d, "grade": grade,
         "chosen_strategy": strategy, "ffd_stock_count": len(ffd_bins), "bfd_stock_count": len(bfd_bins),
         "stock_bar_count": len(chosen), "bars": chosen,
         "total_net_length_mm": float(net_len), "total_stock_length_mm": float(stock_total),
         "waste_percent": waste, "max_waste_percent": float(max_waste),
         "stock_length_mm": float(stock), "kerf_mm": float(kerf), "piece_count": total_pieces},
        checks,
    )


__all__ = [
    "STANDARD_DIAMETERS_MM",
    "column_takeoff",
    "beam_takeoff",
    "slab_takeoff",
    "shear_wall_takeoff",
    "foundation_takeoff",
    "stair_takeoff",
    "cutting_stock",
]
