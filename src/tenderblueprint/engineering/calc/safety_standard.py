"""施工安全计算标准口径辅助（2026-12-24，S2）。

只提供：
- JGJ/T 231-2021 附录 C Q355 稳定系数表查表/插值（已核原 PDF 页 39）；
- 风荷载标准值、荷载组合、规范最低施工荷载等小函数；
- 统一复查元数据（筛查级、须专业复核、待核项）。

默认 legacy 路径不改变既有 190 例断言；仅在调用方显式 ``standard_mode=True``
时使用本模块的严格口径。所有结果仍为计算辅助，不构成正式设计或签章依据。
"""
from __future__ import annotations

import math

from .base import EngineeringCalcError

STANDARD_BASIS_VERSION = "2026-12-24"

REVIEW_STATUS = "screening_only_pending_professional_review"
REVIEW_NOTICE = "本结果为筛查级计算辅助，不构成正式设计、专项施工方案或签章依据，须由注册专业人员按现行规范与项目资料复核。"

# JGJ/T 231-2021 附录 C 表 C.0.2 Q355 钢管轴心受压构件稳定系数 φ（λ=0..250，步长 1）
# 来源：原 PDF 第 47 页（印刷页 39），已人工核对页图/文字层。
_Q355_ROWS = [
    "1.000 0.997 0.994 0.991 0.988 0.985 0.982 0.979 0.976 0.973",
    "0.971 0.968 0.965 0.962 0.959 0.956 0.952 0.949 0.946 0.943",
    "0.940 0.937 0.934 0.930 0.927 0.924 0.920 0.917 0.913 0.909",
    "0.906 0.902 0.898 0.894 0.890 0.886 0.882 0.878 0.874 0.870",
    "0.867 0.864 0.860 0.857 0.853 0.849 0.845 0.841 0.837 0.833",
    "0.829 0.824 0.819 0.815 0.810 0.805 0.800 0.794 0.789 0.783",
    "0.777 0.771 0.765 0.759 0.752 0.746 0.739 0.732 0.725 0.718",
    "0.710 0.703 0.695 0.688 0.680 0.672 0.664 0.656 0.648 0.640",
    "0.632 0.623 0.615 0.607 0.599 0.591 0.583 0.574 0.566 0.558",
    "0.550 0.542 0.535 0.527 0.519 0.512 0.504 0.497 0.489 0.482",
    "0.475 0.467 0.460 0.452 0.445 0.438 0.431 0.424 0.418 0.411",
    "0.405 0.398 0.392 0.386 0.380 0.375 0.369 0.363 0.358 0.352",
    "0.347 0.342 0.337 0.332 0.327 0.322 0.318 0.313 0.309 0.304",
    "0.300 0.296 0.292 0.288 0.284 0.280 0.276 0.272 0.269 0.265",
    "0.261 0.258 0.255 0.251 0.248 0.245 0.242 0.238 0.235 0.232",
    "0.229 0.227 0.224 0.221 0.218 0.216 0.213 0.210 0.208 0.205",
    "0.203 0.201 0.198 0.196 0.194 0.191 0.189 0.187 0.185 0.183",
    "0.181 0.179 0.177 0.175 0.173 0.171 0.169 0.167 0.165 0.163",
    "0.162 0.160 0.158 0.157 0.155 0.153 0.152 0.150 0.149 0.147",
    "0.146 0.144 0.143 0.141 0.140 0.138 0.137 0.136 0.134 0.133",
    "0.132 0.130 0.129 0.128 0.127 0.126 0.124 0.123 0.122 0.121",
    "0.120 0.119 0.118 0.116 0.115 0.114 0.113 0.112 0.111 0.110",
    "0.109 0.108 0.107 0.106 0.106 0.105 0.104 0.103 0.101 0.101",
    "0.100 0.099 0.098 0.098 0.097 0.096 0.095 0.094 0.094 0.093",
    "0.092 0.091 0.091 0.090 0.089 0.088 0.088 0.087 0.086 0.086",
    "0.085",
]
_PHI_VALUES = tuple(float(x) for row in _Q355_ROWS for x in row.split())
if (len(_PHI_VALUES) != 251 or not all(map(math.isfinite, _PHI_VALUES))
        or any(b > a + 1e-12 for a, b in zip(_PHI_VALUES, _PHI_VALUES[1:]))):
    raise RuntimeError("Q355_PHI_TABLE 结构非法：须 251 项且非递增")
# 只读导出：防止调用方原地修改表值污染后续查表
Q355_PHI_TABLE: tuple[float, ...] = _PHI_VALUES
# 审计发现 λ=228 行值疑似与相邻步长不一致；仅登记待核，不擅自改表值
PHI_TABLE_REVIEW_NOTES: tuple[str, ...] = ("lambda_228_phi_value_source_recheck_pending",)


def _finite_plain(v, name: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise EngineeringCalcError("invalid_param", f"{name} 必须为数值，实际为 {type(v).__name__}", {"param": name})
    try:
        fv = float(v)
    except (OverflowError, ValueError) as exc:
        raise EngineeringCalcError("non_finite_param", f"{name} 超出可表示范围", {"param": name}) from exc
    if not math.isfinite(fv):
        raise EngineeringCalcError("non_finite_param", f"{name} 必须为有限数", {"param": name})
    return fv


def phi_jgj231_q355(lam: float) -> float:
    """JGJ/T 231-2021 附录 C 表 C.0.2 Q355 φ 查表（线性插值；只读表值，域外拒绝）。"""
    fv = _finite_plain(lam, "lambda")
    if fv < 0 or fv > 250.0:
        raise EngineeringCalcError("param_out_of_range", f"lambda={fv} 超出 Q355 φ 表域 [0,250]", {"param": "lambda"})
    lo = int(math.floor(fv))
    hi = min(lo + 1, 250)
    t = fv - lo
    return Q355_PHI_TABLE[lo] * (1.0 - t) + Q355_PHI_TABLE[hi] * t


def wind_load_kPa(w0_kPa: float, mu_z: float = 1.0, mu_s: float = 1.3) -> float:
    """GB 50009/JGJ 130 4.2.5 风荷载标准值 wk=μz·μs·w0（kPa）；非法输入 fail-closed。"""
    w0 = _finite_plain(w0_kPa, "w0_kPa")
    mz = _finite_plain(mu_z, "mu_z")
    ms = _finite_plain(mu_s, "mu_s")
    if w0 < 0 or mz <= 0 or ms <= 0:
        raise EngineeringCalcError("param_out_of_range", "风荷载参数须满足 w0>=0、mu_z>0、mu_s>0", {"param": "w0_kPa"})
    out = mz * ms * w0
    if not math.isfinite(out):
        raise EngineeringCalcError("non_finite_result", "风荷载标准值非有限")
    return out


# GB 55023-2022 表 4.2.4-1 作业脚手架施工荷载标准值下限（kN/m²）
_USAGE_MIN_LIVE = {
    "masonry": 3.0,
    "other_structure": 2.0,
    "decoration": 2.0,
    "protection": 1.0,
    # 中文别名
    "砌筑": 3.0,
    "其他主体结构": 2.0,
    "装饰装修": 2.0,
    "防护": 1.0,
}


def min_live_load_kPa(usage: str | None) -> float | None:
    if usage is None:
        return None
    if not isinstance(usage, str) or not usage.strip():
        raise EngineeringCalcError("invalid_param", f"usage 必须为非空字符串，实际 {usage!r}", {"param": "usage"})
    key = usage.strip().lower()
    if key not in _USAGE_MIN_LIVE:
        raise EngineeringCalcError("param_out_of_range", f"usage 未识别: {usage!r}", {"param": "usage"})
    return _USAGE_MIN_LIVE[key]


def record_check_groups(results, checks, assumptions, legacy_count: int, legacy_keys: tuple[str, ...]) -> None:
    standard_keys = [key for key in results if key not in legacy_keys]
    results["check_groups"] = {
        basis: {"names": [item.name for item in items], "result_keys": list(keys),
                "passed": all(item.passed for item in items)}
        for basis, items, keys in (("legacy", checks[:legacy_count], legacy_keys),
                                   ("standard", checks[legacy_count:], standard_keys))
    }
    assumptions.append("standard 为本次标准口径，legacy 为旧版对照。两组分项独立列示，任一失败均阻断通过，差异须复核。")


def review_fields(standard_mode: bool, pending: list[str] | None = None) -> dict:
    """写入 results 的统一复查元数据；不新增顶层字段，保持 Schema 兼容。"""
    out = {
        "review_status": REVIEW_STATUS,
        "professional_review_required": True,
        "final_conclusion_allowed": False,
        "review_notice": REVIEW_NOTICE,
        "standard_mode": bool(standard_mode),
        "standard_basis_version": STANDARD_BASIS_VERSION,
    }
    if pending is None:
        pending_all: list[str] = []
    elif isinstance(pending, (str, bytes)) or not isinstance(pending, (list, tuple)):
        raise EngineeringCalcError("invalid_param", "pending 必须为非空字符串数组或 None", {"param": "pending"})
    else:
        pending_all = []
        for x in pending:
            if not isinstance(x, str) or not x.strip():
                raise EngineeringCalcError("invalid_param", "pending 每项必须为非空字符串", {"param": "pending"})
            pending_all.append(x.strip())
    real_pending = [x for x in pending_all if x not in ("professional_review_required", "standard_mode_not_enabled")]
    if real_pending:
        out["pending_items"] = list(dict.fromkeys(real_pending))
    if not standard_mode:
        out["review_notes"] = ["standard_mode_not_enabled_screening_only"]
    return out


__all__ = [
    "STANDARD_BASIS_VERSION",
    "REVIEW_STATUS",
    "REVIEW_NOTICE",
    "Q355_PHI_TABLE",
    "PHI_TABLE_REVIEW_NOTES",
    "phi_jgj231_q355",
    "wind_load_kPa",
    "min_live_load_kPa",
    "review_fields",
]
