"""工程计算基础框架（C3）：错误码、有限数校验、CheckItem、CalcResult。

红线：所有数值输入严格拒绝 NaN/Inf/bool/非正（按参数语义），
抛出带稳定 code 的 EngineeringCalcError；结果必带 standard_refs/
assumptions/checks/passed，to_dict 可直接过 engineering-calc-result Schema。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


class EngineeringCalcError(ValueError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def req_finite(params: dict, name: str) -> float:
    """取必填有限数：拒缺失/bool/非数/NaN/Inf。返回 float。"""
    if name not in params:
        raise EngineeringCalcError("missing_param", f"缺少必填参数: {name}", {"param": name})
    v = params[name]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise EngineeringCalcError("invalid_param", f"参数 {name} 必须为数值，实际为 {type(v).__name__}", {"param": name})
    fv = float(v)
    if not math.isfinite(fv):
        raise EngineeringCalcError("non_finite_param", f"参数 {name} 必须为有限数", {"param": name})
    return fv


def opt_finite(params: dict, name: str, default: float) -> float:
    if name not in params or params[name] is None:
        return float(default)
    return req_finite(params, name)


def positive(params: dict, name: str) -> float:
    v = req_finite(params, name)
    if v <= 0:
        raise EngineeringCalcError("param_not_positive", f"参数 {name} 必须为正数，实际 {v}", {"param": name})
    return v


def non_negative(params: dict, name: str) -> float:
    v = req_finite(params, name)
    if v < 0:
        raise EngineeringCalcError("param_negative", f"参数 {name} 不得为负，实际 {v}", {"param": name})
    return v


def ranged(params: dict, name: str, lo: float, hi: float) -> float:
    v = req_finite(params, name)
    if not (lo <= v <= hi):
        raise EngineeringCalcError("param_out_of_range", f"参数 {name}={v} 超出允许范围 [{lo}, {hi}]", {"param": name})
    return v


def req_str(params: dict, name: str) -> str:
    v = params.get(name)
    if not isinstance(v, str) or not v.strip():
        raise EngineeringCalcError("missing_param", f"参数 {name} 必须为非空字符串", {"param": name})
    return v


def opt_str(params: dict, name: str, default: str = "") -> str:
    v = params.get(name, default)
    return v if isinstance(v, str) else default


def reject_unknown(params: dict, allowed: set[str]) -> None:
    extra = set(params) - allowed
    if extra:
        raise EngineeringCalcError("unknown_param", f"未识别参数: {sorted(extra)}", {"params": sorted(extra)})


def _round(x):
    if isinstance(x, float):
        if not math.isfinite(x):
            raise EngineeringCalcError("non_finite_result", f"计算结果非有限数: {x}")
        return round(x, 6)
    return x


@dataclass(frozen=True)
class CheckItem:
    name: str
    actual: float
    limit: float
    unit: str
    utilization: float
    passed: bool

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "actual": _round(float(self.actual)),
            "limit": _round(float(self.limit)),
            "unit": self.unit,
            "utilization": _round(float(self.utilization)),
            "passed": bool(self.passed),
        }


def check_le(name: str, actual: float, limit: float, unit: str) -> CheckItem:
    """actual <= limit 判定；limit 为除数时由调用方保证 limit>0。"""
    if not (math.isfinite(float(actual)) and math.isfinite(float(limit))):
        raise EngineeringCalcError("non_finite_check", f"校核 {name} 含非有限数")
    if float(limit) == 0:
        raise EngineeringCalcError("divide_by_zero_limit", f"校核 {name} 限值为 0")
    util = float(actual) / float(limit)
    eps = 1e-9 * max(1.0, abs(float(limit)))
    return CheckItem(name, float(actual), float(limit), unit, util, float(actual) <= float(limit) + eps)


def check_ge(name: str, actual: float, limit: float, unit: str) -> CheckItem:
    """actual >= limit 判定（下限校核）。actual/limit 字段语义与 check_le 一致：
    actual 为实测值、limit 为限值；utilization = limit/actual（limit=0 时以 999 标记不通过路径由调用方避免）。"""
    if not (math.isfinite(float(actual)) and math.isfinite(float(limit))):
        raise EngineeringCalcError("non_finite_check", f"校核 {name} 含非有限数")
    a, lim = float(actual), float(limit)
    if a == 0:
        util = 999.0 if lim > 0 else 0.0
        return CheckItem(name, a, lim, unit, util, lim <= 0)
    util = lim / a
    eps = 1e-9 * max(1.0, abs(lim))
    return CheckItem(name, a, lim, unit, util, a + eps >= lim)


def phi_stability(lam: float, fy_MPa: float = 235.0) -> float:
    """GB 50017-2017 附录 D 轴心受压稳定系数（b 类曲线，含 fy 解析式）。

    规范化长细比 lambda_n = lam / (pi*sqrt(E/fy)) = lam*sqrt(fy/E)/pi；
    Perry 型解析式（与附录 D b 类曲线吻合）：phi = 1/(Phi+sqrt(Phi^2-lambda_n^2))，
    Phi = 0.5*(1+alpha*(lambda_n-0.215)+lambda_n^2)，alpha=0.34（b 类缺陷系数），
    lambda_n<=0.215 时 phi=1。E=206000 MPa。正式设计须查附录 D 表格。"""
    E = 206000.0
    lam = max(float(lam), 0.0)
    if lam <= 0 or fy_MPa <= 0:
        return 1.0
    lam_n = lam * math.sqrt(fy_MPa / E) / math.pi
    if lam_n <= 0.215:
        return 1.0 - 0.41 * lam_n * lam_n
    alpha = 0.34
    Phi = 0.5 * (1.0 + alpha * (lam_n - 0.215) + lam_n ** 2)
    disc = max(Phi * Phi - lam_n ** 2, 0.0)
    phi = 1.0 / (Phi + math.sqrt(disc))
    return max(min(phi, 1.0), 0.001)


@dataclass
class CalcResult:
    calc_id: str
    discipline: str
    title: str
    standard_refs: list[str]
    assumptions: list[str]
    params: dict = field(default_factory=dict)
    results: dict = field(default_factory=dict)
    checks: list[CheckItem] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks) if self.checks else False

    def to_dict(self) -> dict:
        return {
            "calc_id": self.calc_id,
            "discipline": self.discipline,
            "title": self.title,
            "standard_refs": list(self.standard_refs),
            "assumptions": list(self.assumptions),
            "params": {k: _round(v) if isinstance(v, float) else v for k, v in self.params.items()},
            "results": {k: _round(v) if isinstance(v, float) else v for k, v in self.results.items()},
            "checks": [c.to_dict() for c in self.checks],
            "passed": self.passed,
        }


__all__ = [
    "EngineeringCalcError",
    "CheckItem",
    "CalcResult",
    "req_finite",
    "opt_finite",
    "positive",
    "non_negative",
    "ranged",
    "req_str",
    "opt_str",
    "reject_unknown",
    "check_le",
    "check_ge",
    "phi_stability",
]
