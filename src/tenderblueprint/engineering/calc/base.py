"""工程计算基础框架（C3）：错误码、有限数校验、CheckItem、CalcResult。

红线：所有数值输入严格拒绝 NaN/Inf/bool/非正（按参数语义），
抛出带稳定 code 的 EngineeringCalcError；结果必带 standard_refs/
assumptions/checks/passed，to_dict 可直接过 engineering-calc-result Schema。
状态判定由 canonical_status 单一实现，所有输出出口共用同一真值。
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field


class EngineeringCalcError(ValueError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _strict_float(v, name: str, *, code: str = "invalid_param") -> float:
    """把 int/float 转成有限 float；bool/非数/超大整数统一 EngineeringCalcError。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise EngineeringCalcError(code, f"参数 {name} 必须为数值，实际为 {type(v).__name__}", {"param": name})
    try:
        fv = float(v)
    except (OverflowError, ValueError) as exc:
        raise EngineeringCalcError("non_finite_param", f"参数 {name} 超出可表示范围", {"param": name}) from exc
    if not math.isfinite(fv):
        raise EngineeringCalcError("non_finite_param", f"参数 {name} 必须为有限数", {"param": name})
    return fv


def req_finite(params: dict, name: str) -> float:
    """取必填有限数：拒缺失/bool/非数/NaN/Inf/超大整数。返回 float。"""
    if name not in params:
        raise EngineeringCalcError("missing_param", f"缺少必填参数: {name}", {"param": name})
    return _strict_float(params[name], name)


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
    if v is None:
        return default
    if not isinstance(v, str):
        raise EngineeringCalcError("invalid_param", f"参数 {name} 必须为字符串，实际为 {type(v).__name__}", {"param": name})
    return v


def req_int(params: dict, name: str, lo: int | None = None, hi: int | None = None) -> int:
    """必填整数：拒缺失/bool/非数/NaN/Inf/非整数/越界/超大整数，统一 EngineeringCalcError。"""
    if name not in params:
        raise EngineeringCalcError("missing_param", f"缺少必填参数: {name}", {"param": name})
    raw = params[name]
    if isinstance(raw, int) and not isinstance(raw, bool) and abs(raw) > 2**53:
        raise EngineeringCalcError("param_out_of_range", f"参数 {name}={raw} 超过 2**53，整数精度不可保持", {"param": name})
    v = _strict_float(raw, name)
    if int(v) != v:
        raise EngineeringCalcError("param_not_integer", f"参数 {name} 须为整数，实际 {v!r}", {"param": name})
    iv = int(v)
    if (lo is not None and iv < lo) or (hi is not None and iv > hi):
        raise EngineeringCalcError("param_out_of_range", f"参数 {name}={iv} 超出允许范围 [{lo}, {hi}]", {"param": name})
    return iv


def req_bool(params: dict, name: str, default: bool | None = None) -> bool:
    """布尔参数：仅接受真正 bool；缺省有 default 时返回 default，否则报错。"""
    if name not in params or params[name] is None:
        if default is not None:
            return bool(default)
        raise EngineeringCalcError("missing_param", f"缺少必填参数: {name}", {"param": name})
    v = params[name]
    if not isinstance(v, bool):
        raise EngineeringCalcError("invalid_param", f"参数 {name} 必须为 bool，实际 {type(v).__name__}", {"param": name})
    return v


def req_enum(params: dict, name: str, allowed: set[str], default: str | None = None) -> str:
    """枚举字符串：缺省有 default 时返回 default；非字符串/未知枚举均报错。"""
    if name not in params or params[name] is None:
        if default is not None:
            return default
        raise EngineeringCalcError("missing_param", f"缺少必填参数: {name}", {"param": name})
    v = params.get(name)
    if not isinstance(v, str):
        raise EngineeringCalcError("invalid_param", f"参数 {name} 必须为字符串，实际 {type(v).__name__}", {"param": name})
    if not v.strip():
        raise EngineeringCalcError("missing_param", f"参数 {name} 必须为非空字符串", {"param": name})
    v = v.strip()
    if v not in allowed:
        raise EngineeringCalcError("param_out_of_range", f"参数 {name}={v!r} 须为 {sorted(allowed)} 之一", {"param": name})
    return v


def reject_unknown(params: dict, allowed: set[str]) -> None:
    extra = set(params) - allowed
    if extra:
        raise EngineeringCalcError("unknown_param", f"未识别参数: {sorted(extra)}", {"params": sorted(extra)})


def _round(x):
    if isinstance(x, float):
        if not math.isfinite(x):
            raise EngineeringCalcError("non_finite_result", f"计算结果非有限数: {x}")
        return round(x, 6)
    if isinstance(x, int) and not isinstance(x, bool):
        try:
            float(x)
        except OverflowError as exc:
            raise EngineeringCalcError("non_finite_result", "整数结果超出可表示范围") from exc
    return x


STATUS_SCREENING_PASS = "screening_pass"
STATUS_FAIL = "fail"
STATUS_BLOCKED = "blocked"
STATUS_PENDING = "pending"
STATUS_INVALID = "invalid"
VALID_STATUSES = (STATUS_SCREENING_PASS, STATUS_FAIL, STATUS_BLOCKED, STATUS_PENDING, STATUS_INVALID)
VALID_STATUS_SET = frozenset(VALID_STATUSES)

_BLOCKED_DELIVERY = {"blocked_unverified_model", "blocked", "unverified_blocked"}
_ALLOWED_REVIEW_STATUS = {
    "trial_only_pending_professional_review",
    "screening_only_pending_professional_review",
    "pending_professional_review",
    "blocked_unverified_model",
}
_REQUIRED_RESULT_FIELDS = (
    "calc_id", "discipline", "title", "standard_refs", "assumptions",
    "params", "results", "checks", "passed",
)


def _nonempty_str(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _finite_number(v) -> bool:
    if type(v) not in (int, float):
        return False
    try:
        return math.isfinite(float(v))
    except (OverflowError, ValueError):
        return False


def _scan_nonfinite(v, path: str, out: list[str], _seen: set[int] | None = None) -> None:
    if _seen is None:
        _seen = set()
    if isinstance(v, float):
        if not math.isfinite(v):
            out.append(f"non_finite:{path}")
    elif isinstance(v, bool) or v is None or isinstance(v, str):
        return
    elif isinstance(v, int):
        try:
            float(v)
        except OverflowError:
            out.append(f"non_finite:{path}")
        return
    elif isinstance(v, dict):
        if id(v) in _seen:
            out.append(f"cyclic_structure:{path}")
            return
        _seen.add(id(v))
        try:
            for k, x in v.items():
                if not isinstance(k, (str, int)) or isinstance(k, bool):
                    out.append(f"non_string_key:{path}")
                else:
                    _scan_nonfinite(x, f"{path}.{k}", out, _seen)
        finally:
            _seen.discard(id(v))
    elif isinstance(v, (list, tuple)):
        if id(v) in _seen:
            out.append(f"cyclic_structure:{path}")
            return
        _seen.add(id(v))
        try:
            for i, x in enumerate(v):
                _scan_nonfinite(x, f"{path}[{i}]", out, _seen)
        finally:
            _seen.discard(id(v))
    else:
        out.append(f"unsupported_type:{path}:{type(v).__name__}")


def _base_status_dict(*, status: str, invalid: list[str] | None = None,
                      blocked: list[str] | None = None, pending: list[str] | None = None) -> dict:
    invalid = list(invalid or [])
    blocked = list(blocked or [])
    pending = list(pending or [])
    reasons = list(dict.fromkeys(blocked + pending + invalid))
    return {
        "status": status,
        "passed": status == STATUS_SCREENING_PASS,
        "reasons": reasons,
        "blocked_reasons": blocked,
        "pending_reasons": pending,
        "invalid_reasons": invalid,
        "blocked": bool(blocked),
        "pending": bool(pending),
    }


def canonical_status(payload) -> dict:
    """唯一结构化输出状态判定（strict bool/有限数/受控状态/矛盾门禁，fail-closed）。

    返回固定键 {"status", "passed", "reasons", "blocked_reasons",
    "pending_reasons", "invalid_reasons", "blocked", "pending"}。
    status 仅可为 screening_pass / fail / blocked / pending / invalid；
    只有无非法、无阻断、无待核且全部检查通过时才为 screening_pass。
    阻断声明（delivery/review/blocked_reasons）永不降级为 fail/pass；
    缺阻断原因时保留 blocked 并给出显式 fallback 原因。
    """
    invalid: list[str] = []
    blocked_reasons: list[str] = []
    pending_reasons: list[str] = []
    check_failed = False
    if not isinstance(payload, dict):
        return _base_status_dict(status=STATUS_INVALID, invalid=["result_not_object"])
    for key in _REQUIRED_RESULT_FIELDS:
        if key not in payload:
            invalid.append(f"missing_field:{key}")
    for key in ("calc_id", "discipline", "title"):
        if key in payload and not _nonempty_str(payload.get(key)):
            invalid.append(f"invalid_{key}")
    refs = payload.get("standard_refs")
    if "standard_refs" in payload and (not isinstance(refs, list) or not refs or any(not _nonempty_str(x) for x in refs)):
        invalid.append("invalid_standard_refs")
    assumptions = payload.get("assumptions")
    if "assumptions" in payload and (not isinstance(assumptions, list) or any(not isinstance(x, str) for x in assumptions)):
        invalid.append("invalid_assumptions")
    params = payload.get("params")
    results = payload.get("results")
    if "params" in payload and not isinstance(params, dict):
        invalid.append("invalid_params")
    if "results" in payload and not isinstance(results, dict):
        invalid.append("invalid_results")
    if isinstance(params, dict):
        _scan_nonfinite(params, "params", invalid)
    if isinstance(results, dict):
        _scan_nonfinite(results, "results", invalid)
    top_passed = payload.get("passed")
    if "passed" in payload and type(top_passed) is not bool:
        invalid.append("invalid_top_passed_type")
    delivery_blocked = False
    review_blocked = False
    declared_output_status = None
    if isinstance(results, dict):
        br_present = "blocked_reasons" in results
        br = results.get("blocked_reasons")
        if br_present:
            if not isinstance(br, list) or not br or any(not _nonempty_str(x) for x in br):
                invalid.append("invalid_blocked_reasons")
            else:
                blocked_reasons.extend(x.strip() for x in br)
        if "pending_items" in results:
            pi = results.get("pending_items")
            if not isinstance(pi, list) or any(not _nonempty_str(x) for x in pi):
                invalid.append("invalid_pending_items")
            elif pi:
                pending_reasons.extend(x.strip() for x in pi)
        if "review_notes" in results:
            val = results.get("review_notes")
            if not isinstance(val, list) or any(not _nonempty_str(x) for x in val):
                invalid.append("invalid_review_notes")
        for key in ("review_status", "delivery_status"):
            if key in results and not _nonempty_str(results.get(key)):
                invalid.append(f"invalid_{key}")
        ds = results.get("delivery_status")
        rs = results.get("review_status")
        ds_norm = ds.strip() if isinstance(ds, str) else None
        rs_norm = rs.strip() if isinstance(rs, str) else None
        if isinstance(ds, str):
            if ds_norm in _BLOCKED_DELIVERY:
                delivery_blocked = True
            elif ds not in _ALLOWED_REVIEW_STATUS:
                invalid.append("invalid_delivery_status")
        if isinstance(rs, str):
            if rs_norm in _BLOCKED_DELIVERY:
                review_blocked = True
            elif rs not in _ALLOWED_REVIEW_STATUS:
                invalid.append("invalid_review_status")
        if "pending_professional_review" in (ds, rs) and not pending_reasons:
            pending_reasons.append("pending_professional_review")
        if "output_status" in results:
            os_val = results.get("output_status")
            if not isinstance(os_val, str) or os_val not in VALID_STATUS_SET:
                invalid.append("invalid_output_status")
            else:
                declared_output_status = os_val
        for key in ("construction_use_allowed", "professional_review_required", "final_conclusion_allowed"):
            if key in results and type(results.get(key)) is not bool:
                invalid.append(f"invalid_{key}")
        if results.get("construction_use_allowed") is True:
            invalid.append("construction_use_allowed_must_be_false")
        if results.get("professional_review_required") is False:
            invalid.append("professional_review_required_must_be_true")
        if results.get("final_conclusion_allowed") is True:
            invalid.append("final_conclusion_allowed_must_be_false")
        if delivery_blocked or review_blocked:
            if not blocked_reasons:
                missing = "delivery_status" if delivery_blocked else "review_status"
                blocked_reasons.append(f"{missing}=blocked 但未提供阻断原因（fail-closed，保留阻断）")
    checks = payload.get("checks")
    no_checks = False
    if "checks" in payload:
        if not isinstance(checks, list):
            invalid.append("invalid_or_empty_checks")
        elif not checks:
            no_checks = True
            if top_passed is True:
                invalid.append("empty_checks_with_passed_true")
        else:
            seen_names: set[str] = set()
            for i, c in enumerate(checks):
                p = f"checks[{i}]"
                if not isinstance(c, dict):
                    invalid.append(f"{p}:not_object")
                    continue
                for key in ("name", "actual", "limit", "unit", "utilization", "passed"):
                    if key not in c:
                        invalid.append(f"{p}:missing:{key}")
                if "name" in c:
                    if not _nonempty_str(c.get("name")):
                        invalid.append(f"{p}:invalid_name")
                    elif c.get("name").strip() in seen_names:
                        invalid.append(f"{p}:duplicate_check_name")
                    else:
                        seen_names.add(c.get("name").strip())
                if "unit" in c and not isinstance(c.get("unit"), str):
                    invalid.append(f"{p}:invalid_unit")
                cp = c.get("passed")
                note = c.get("note")
                note_present = isinstance(note, str) and bool(note.strip())
                for key in ("actual", "limit"):
                    if key in c and not _finite_number(c.get(key)):
                        invalid.append(f"{p}:non_finite_or_invalid:{key}")
                if "utilization" in c:
                    uv = c.get("utilization")
                    if uv is None:
                        if not note_present:
                            invalid.append(f"{p}:null_utilization_without_note")
                    elif not _finite_number(uv):
                        invalid.append(f"{p}:non_finite_or_invalid:utilization")
                if "passed" in c and type(cp) is not bool:
                    invalid.append(f"{p}:invalid_passed_type")
                if "note" in c and not isinstance(note, str):
                    invalid.append(f"{p}:invalid_note")
                if note_present and cp is True:
                    invalid.append(f"{p}:note_with_passed_true")
                if cp is False:
                    check_failed = True
    if type(top_passed) is bool and top_passed is True and check_failed:
        invalid.append("top_passed_true_while_check_failed")
    if type(top_passed) is bool and top_passed is True and not isinstance(checks, list):
        invalid.append("top_passed_true_without_checks")
    invalid = list(dict.fromkeys(invalid))
    blocked_reasons = list(dict.fromkeys(blocked_reasons))
    pending_reasons = list(dict.fromkeys(pending_reasons))
    if invalid:
        status = STATUS_INVALID
    elif blocked_reasons:
        status = STATUS_BLOCKED
    elif pending_reasons:
        status = STATUS_PENDING
    elif check_failed or top_passed is False or no_checks:
        status = STATUS_FAIL
    elif top_passed is True:
        status = STATUS_SCREENING_PASS
    else:
        status = STATUS_INVALID
        invalid = ["status_undetermined"]
    if declared_output_status is not None and declared_output_status != status and not invalid:
        invalid = ["output_status_mismatch"]
        status = STATUS_INVALID
    elif declared_output_status is not None and declared_output_status != status and invalid:
        invalid.append("output_status_mismatch")
        invalid = list(dict.fromkeys(invalid))
        status = STATUS_INVALID
    reasons = list(dict.fromkeys(blocked_reasons + pending_reasons + (["no_checks"] if no_checks and not (blocked_reasons or pending_reasons or invalid) else []) + invalid))
    if status == STATUS_FAIL and not reasons:
        reasons = ["check_failed"]
    return _base_status_dict(status=status, invalid=invalid, blocked=blocked_reasons, pending=pending_reasons) | {"reasons": reasons}


def _round_value(v, path: str = "$", _seen: set[int] | None = None):
    if _seen is None:
        _seen = set()
    if isinstance(v, float):
        if not math.isfinite(v):
            raise EngineeringCalcError("non_finite_result", f"计算结果非有限数: {path}={v}", {"path": path})
        if v == 0.0:
            return 0.0
        return round(v, 6)
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, int):
        try:
            float(v)
        except OverflowError as exc:
            raise EngineeringCalcError("non_finite_result", f"整数结果超出可表示范围: {path}", {"path": path}) from exc
        return v
    if isinstance(v, dict):
        if id(v) in _seen:
            raise EngineeringCalcError("cyclic_structure", f"结果存在循环引用: {path}", {"path": path})
        _seen.add(id(v))
        try:
            return {k: _round_value(x, f"{path}.{k}", _seen) for k, x in v.items()}
        finally:
            _seen.discard(id(v))
    if isinstance(v, (list, tuple)):
        if id(v) in _seen:
            raise EngineeringCalcError("cyclic_structure", f"结果存在循环引用: {path}", {"path": path})
        _seen.add(id(v))
        try:
            return [_round_value(x, f"{path}[{i}]", _seen) for i, x in enumerate(v)]
        finally:
            _seen.discard(id(v))
    raise EngineeringCalcError("invalid_result_type", f"结果含非 JSON 类型: {path}:{type(v).__name__}", {"path": path})


@dataclass(frozen=True)
class CheckItem:
    name: str
    actual: float
    limit: float
    unit: str
    utilization: float | None
    passed: bool
    note: str = ""

    def to_dict(self) -> dict:
        if not _nonempty_str(self.name):
            raise EngineeringCalcError("invalid_check_item", "CheckItem.name 必须为非空字符串")
        if not isinstance(self.unit, str):
            raise EngineeringCalcError("invalid_check_item", "CheckItem.unit 必须为字符串")
        if type(self.passed) is not bool:
            raise EngineeringCalcError("invalid_check_item", "CheckItem.passed 必须为严格 bool")
        if not isinstance(self.note, str):
            raise EngineeringCalcError("invalid_check_item", "CheckItem.note 必须为字符串")
        if not _finite_number(self.actual) or not _finite_number(self.limit):
            raise EngineeringCalcError("non_finite_result", "CheckItem.actual/limit 必须为有限数")
        if self.utilization is None:
            if not self.note.strip():
                raise EngineeringCalcError("invalid_check_item", "CheckItem 利用率缺失须带 note 说明")
            util = None
        else:
            if not _finite_number(self.utilization):
                raise EngineeringCalcError("non_finite_result", "CheckItem.utilization 必须为有限数")
            util = _round(float(self.utilization))
        if self.note.strip() and self.passed is True:
            raise EngineeringCalcError("invalid_check_item", "CheckItem.note 非空时 passed 不得为 True")
        out = {
            "name": self.name,
            "actual": _round(float(self.actual)),
            "limit": _round(float(self.limit)),
            "unit": self.unit,
            "utilization": util,
            "passed": self.passed,
        }
        if self.note:
            out["note"] = self.note
        return out


def ratio_or_fail(num: float, den: float, what: str) -> float:
    """计算比值/利用率；分母/承载力非正或非有限时 fail-closed 抛错，不返回 999 假数。"""
    if not (_finite_number(num) and _finite_number(den)) or float(den) <= 0:
        raise EngineeringCalcError("non_positive_denominator", f"{what} 非正或非有限，无法计算比值（fail-closed，不用999占位）")
    try:
        out = float(num) / float(den)
    except OverflowError as exc:
        raise EngineeringCalcError("non_finite_result", f"{what} 比值溢出", {"what": what}) from exc
    if not math.isfinite(out):
        raise EngineeringCalcError("non_finite_result", f"{what} 比值非有限（fail-closed）", {"what": what})
    return out


def check_le(name: str, actual: float, limit: float, unit: str) -> CheckItem:
    """actual <= limit 判定；limit 须为正有限数。"""
    if not (_finite_number(actual) and _finite_number(limit)):
        raise EngineeringCalcError("non_finite_check", f"校核 {name} 含非有限数")
    a, lim = float(actual), float(limit)
    if lim == 0:
        raise EngineeringCalcError("divide_by_zero_limit", f"校核 {name} 限值为 0")
    if lim < 0:
        raise EngineeringCalcError("negative_limit", f"校核 {name} 上限限值不得为负: {limit}")
    util = ratio_or_fail(a, lim, f"校核 {name} 利用率")
    eps = 1e-9 * max(1.0, abs(lim))
    return CheckItem(name, a, lim, unit, util, a <= lim + eps)


def check_ge(name: str, actual: float, limit: float, unit: str) -> CheckItem:
    """actual >= limit 判定（下限校核）。实际值为 0 或负数时利用率不可计算（None+note），
    永不生成虚假利用率/通过；limit 不得为负。"""
    if not (_finite_number(actual) and _finite_number(limit)):
        raise EngineeringCalcError("non_finite_check", f"校核 {name} 含非有限数")
    a, lim = float(actual), float(limit)
    if lim < 0:
        raise EngineeringCalcError("negative_limit", f"校核 {name} 下限限值不得为负: {limit}")
    if a == 0:
        return CheckItem(name, a, lim, unit, None, False,
                         "实际值为0，下限利用率不可计算（fail-closed，不用0/999占位）")
    if a < 0:
        return CheckItem(name, a, lim, unit, None, False,
                         "实际值为负，下限利用率不可计算（fail-closed，不用混淆符号的占位比值）")
    util = ratio_or_fail(lim, a, f"校核 {name} 限值/实际值")
    eps = 1e-9 * max(1.0, abs(lim))
    return CheckItem(name, a, lim, unit, util, a + eps >= lim)


def phi_stability(lam: float, fy_MPa: float = 235.0) -> float:
    """GB 50017-2017 附录 D 轴心受压稳定系数（b 类曲线，含 fy 解析式）。

    规范化长细比 lambda_n = lam / (pi*sqrt(E/fy)) = lam*sqrt(fy/E)/pi；
    Perry 型解析式（与附录 D b 类曲线吻合）：phi = 1/(Phi+sqrt(Phi^2-lambda_n^2))，
    Phi = 0.5*(1+alpha*(lambda_n-0.215)+lambda_n^2)，alpha=0.34（b 类缺陷系数），
    lambda_n<=0.215 时 phi=1。E=206000 MPa。正式设计须查附录 D 表格。
    """
    if isinstance(lam, bool) or isinstance(fy_MPa, bool):
        raise EngineeringCalcError("invalid_param", "phi_stability 参数不得为 bool")
    try:
        lam_f, fy_f = float(lam), float(fy_MPa)
    except (TypeError, ValueError, OverflowError) as exc:
        raise EngineeringCalcError("invalid_param", "phi_stability 参数必须为数值") from exc
    if not (math.isfinite(lam_f) and math.isfinite(fy_f)):
        raise EngineeringCalcError("non_finite_param", "phi_stability 参数必须为有限数")
    if lam_f < 0 or fy_f <= 0:
        raise EngineeringCalcError("param_out_of_range", "phi_stability 要求 lam>=0 且 fy_MPa>0")
    E = 206000.0
    lam = lam_f
    if lam == 0:
        return 1.0
    lam_n = lam * math.sqrt(fy_f / E) / math.pi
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
    blocked_reasons: list[str] = field(default_factory=list)

    def _validate_blocked(self) -> list[str]:
        if not isinstance(self.blocked_reasons, (list, tuple)):
            raise EngineeringCalcError("invalid_blocked_reasons", "blocked_reasons 须为非空字符串列表")
        out = []
        for x in self.blocked_reasons:
            if not isinstance(x, str) or not x.strip():
                raise EngineeringCalcError("invalid_blocked_reasons", "blocked_reasons 每项须为非空字符串")
            out.append(x.strip())
        return list(dict.fromkeys(out))

    def _build_payload(self) -> dict:
        if not isinstance(self.results, dict):
            raise EngineeringCalcError("invalid_results", "results 必须为对象")
        if not isinstance(self.params, dict):
            raise EngineeringCalcError("invalid_params", "params 必须为对象")
        try:
            res = copy.deepcopy(self.results)
            params = copy.deepcopy(self.params)
        except Exception as exc:  # noqa: BLE001 - uncopyable/cyclic input must fail closed
            raise EngineeringCalcError("invalid_results", f"results/params 无法安全复制: {type(exc).__name__}") from exc
        res = _round_value(res, "results")
        params = _round_value(params, "params")
        blocked = self._validate_blocked()
        caller_output_status = res.get("output_status")
        if "output_status" in res and (not isinstance(caller_output_status, str) or caller_output_status not in VALID_STATUS_SET):
            raise EngineeringCalcError("invalid_output_status", f"未知 output_status: {caller_output_status!r}")
        res.pop("output_status", None)
        # results 内阻断声明：非法类型立即拒绝，合法非空并入阻断，绝不静默丢弃
        if "blocked_reasons" in res:
            raw_br = res.pop("blocked_reasons")
            if not isinstance(raw_br, list) or not raw_br or any(not isinstance(x, str) or not x.strip() for x in raw_br):
                raise EngineeringCalcError("invalid_blocked_reasons", "results.blocked_reasons 须为非空字符串列表")
            blocked.extend(x.strip() for x in raw_br)
            blocked = list(dict.fromkeys(blocked))
        # pending_items 严格类型；任何非法类型/空串拒绝
        pending: list[str] = []
        if "pending_items" in res:
            pi = res["pending_items"]
            if not isinstance(pi, list) or any(not isinstance(x, str) or not x.strip() for x in pi):
                raise EngineeringCalcError("invalid_pending_items", "results.pending_items 须为非空字符串列表")
            pending = [x.strip() for x in pi]
        if "review_notes" in res:
            rn = res["review_notes"]
            if not isinstance(rn, list) or any(not isinstance(x, str) or not x.strip() for x in rn):
                raise EngineeringCalcError("invalid_review_notes", "results.review_notes 须为非空字符串列表")
        for key in ("construction_use_allowed", "professional_review_required", "final_conclusion_allowed"):
            if key in res and type(res[key]) is not bool:
                raise EngineeringCalcError(f"invalid_{key}", f"results.{key} 必须为严格 bool")
        # 受控 review/delivery 状态；阻断声明不可降级
        review_in = res.get("review_status")
        delivery_in = res.get("delivery_status")
        for key, val in (("review_status", review_in), ("delivery_status", delivery_in)):
            if key in res and not _nonempty_str(val):
                raise EngineeringCalcError(f"invalid_{key}", f"results.{key} 须为非空字符串")
        blocked_flag = False
        if isinstance(delivery_in, str) and delivery_in.strip() in _BLOCKED_DELIVERY:
            blocked_flag = True
        if isinstance(review_in, str) and review_in.strip() in _BLOCKED_DELIVERY:
            blocked_flag = True
        if not blocked_flag and not blocked:
            for key, expected in (("construction_use_allowed", False), ("professional_review_required", True),
                                  ("final_conclusion_allowed", False)):
                if key in res and res[key] is not expected:
                    raise EngineeringCalcError(f"invalid_{key}", f"results.{key} 必须为 {expected}")
            for key, val in (("review_status", review_in), ("delivery_status", delivery_in)):
                if val is not None and val not in _ALLOWED_REVIEW_STATUS:
                    raise EngineeringCalcError(f"invalid_{key}", f"未受控 {key}: {val!r}")
        if blocked_flag or blocked:
            if not blocked:
                blocked = ["review_status/delivery_status=blocked 但未提供阻断原因（保留阻断，fail-closed）"]
            res["review_status"] = "blocked_unverified_model"
            res["delivery_status"] = "blocked_unverified_model"
            res["blocked_reasons"] = blocked
        elif pending:
            res["pending_items"] = pending
            res["review_status"] = "screening_only_pending_professional_review"
            res["delivery_status"] = "pending_professional_review"
        else:
            # 未阻断/未待核：只接受受控非终态，unknown/approved/final 一律拒绝
            res.setdefault("review_status", "trial_only_pending_professional_review")
            res.setdefault("delivery_status", "trial_only_pending_professional_review")
        res["construction_use_allowed"] = False
        res["professional_review_required"] = True
        res["final_conclusion_allowed"] = False
        checks_payload = []
        raw_all_pass = bool(self.checks)
        for c in self.checks:
            if not isinstance(c, CheckItem):
                raise EngineeringCalcError("invalid_check_item", "checks 每项必须为 CheckItem")
            cd = c.to_dict()
            if cd["passed"] is not True:
                raw_all_pass = False
            checks_payload.append(cd)
        payload = {
            "calc_id": self.calc_id,
            "discipline": self.discipline,
            "title": self.title,
            "standard_refs": list(self.standard_refs),
            "assumptions": list(self.assumptions),
            "params": params,
            "results": res,
            "checks": checks_payload,
            "passed": raw_all_pass,
        }
        st = canonical_status(payload)
        if caller_output_status is not None and caller_output_status != st["status"]:
            raise EngineeringCalcError("invalid_output_status", f"output_status={caller_output_status!r} 与实际 {st['status']!r} 不一致")
        payload["passed"] = st["status"] == STATUS_SCREENING_PASS
        payload["results"]["output_status"] = st["status"]
        if st["reasons"]:
            payload["results"]["status_reasons"] = st["reasons"]
        return payload

    @property
    def passed(self) -> bool:
        try:
            return self._build_payload()["passed"] is True
        except EngineeringCalcError:
            return False

    def to_dict(self) -> dict:
        return self._build_payload()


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
    "req_int",
    "req_bool",
    "req_enum",
    "reject_unknown",
    "check_le",
    "check_ge",
    "ratio_or_fail",
    "phi_stability",
    "canonical_status",
    "STATUS_SCREENING_PASS",
    "STATUS_FAIL",
    "STATUS_BLOCKED",
    "STATUS_PENDING",
    "STATUS_INVALID",
    "VALID_STATUSES",
    "VALID_STATUS_SET",
]
