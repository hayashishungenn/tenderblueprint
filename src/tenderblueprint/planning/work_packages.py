"""工作包—流水—进度—资源确定性衔接（S05）。

把招标/清单条件、施工段/作业面、班组与生产率来源、合同节点与日历
编译为同源的四件套输出：

- ``analysis/work-packages.json``：WBS/活动、工程量、班组、工日、工期、
  机械、材料、假设/未知与输入哈希；
- ``plans/flow.json``：流水节拍/步距/工作面释放/搭接/段移交、日期、
  关键路径、里程碑，以及喂给 ``graphics.schedule`` 的 draw 数据
  （``draw_data.schedule`` 与 ``plans/schedule.json`` 同形）；
- ``plans/handover.json``：工序交接边（完成条件/检查点/双方/时间）与
  施工段移交；
- ``plans/labor.json``：日/周/月人数与工日、机械台班、材料到货、峰值。

算法边界（不重做已有算法）：

- 网络与日期复用 ``cpm.compute_cpm``、单日历日期映射
  （``work_calendar.WorkCalendar``）与多日历
  ``multi_calendar.compute_multi_calendar``；资源峰值/限额复用
  ``resources.build_resource_plan`` 与多日历版
  ``build_multi_resource_plan``。
- RCPSP 仅按支持域可选调用（单日历整数索引）：多日历与 RCPSP 联合
  显式 ``blocked``（``unsupported_combination``），不可用/未知状态如实
  传递，不强行组合、不把 UNKNOWN 当可行排程。
- 工日口径：生产率 ``basis="person_day"`` 时
  ``man_days = Q / p``（p 为量/人·工日）；``basis="crew_day"`` 时先算
  班组工日 ``Q / p``，再乘每工作日班组人次（人数×班次）得工日。
  工期 ``ceil(man_days / (每工作日人次))``（crew_day 口径即
  ``ceil(班组工日)``）。取整的差额以
  ``scheduled_person_days - man_days_nominal``（slack）显式留痕，
  不偷偷摊薄人数。班次/轮班中同一自然工作日的多班人次计入工日，
  头数按班次人数单列（本模块案例均为 1 班）。
- 流水类型按节拍矩阵判定（等节拍/成倍节拍/无节奏滚动对齐）；
  唯一工作面、长周期设备运输等只出现在单个施工段的过程脱离
  节拍矩阵，作为特殊活动单排（见 ``flow.special_activities``）。

失败语义：纯函数 ``compile_work_package_plan`` 对领域失败返回
``status`` 为 ``blocked``/``infeasible``/``unknown`` 的结果与定位到
活动的问题清单，四个文档均为 ``None``（不生成虚假承诺）；
写文件入口 ``write_work_package_plans`` 在非 ``ok`` 时删除四件套
旧产物并抛 ``WorkPackageError``，不写半套结果。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path

from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)
from .cpm import Activity, CPMError, Dependency, compute_cpm
from .multi_calendar import (
    MultiCalendarError,
    build_multi_resource_plan,
    compute_multi_calendar,
    ordinal_before,
    snap_on_or_after,
    workday_dates_between,
    workdays_between,
)
from .resources import build_resource_plan
from .work_calendar import CalendarError, WorkCalendar, parse_iso_date

__all__ = [
    "NOT_IMPLEMENTED",
    "WorkPackageError",
    "compile_work_package_plan",
    "write_work_package_plans",
    "OUTPUT_FILES",
]

NOT_IMPLEMENTED = (
    "shift_and_timezone_calendars",
    "multi_calendar_rcpsp_combination",
    "resource_leveling_in_work_package_compiler",
    "crashing_in_work_package_compiler",
    "automatic_productivity_estimation",
    "drawing_quantity_measurement",
)

OUTPUT_FILES = (
    "analysis/work-packages.json",
    "plans/flow.json",
    "plans/handover.json",
    "plans/labor.json",
)

STATUSES = ("ok", "blocked", "infeasible", "unknown")

_PRODUCTIVITY_SOURCES = ("enterprise_actual", "quota", "vendor", "assumption")
_DEP_TYPES = ("FS", "SS", "FF", "SF")
_ONE_DAY = timedelta(days=1)

# 问题代码 -> 状态桶。warning 级问题不进任何桶。
_BLOCKED_CODES = {
    "invalid_quantity",
    "quantity_mismatch",
    "invalid_productivity",
    "invalid_productivity_unit",
    "invalid_productivity_source",
    "unit_mismatch",
    "unknown_unit",
    "invalid_crew",
    "invalid_work_package",
    "duplicate_work_package",
    "duplicate_boq_item",
    "invalid_boq_item",
    "unknown_boq_item",
    "unknown_segment",
    "invalid_segment",
    "invalid_predecessor",
    "unknown_predecessor",
    "self_dependency",
    "duplicate_dependency",
    "inconsistent_gap",
    "forbidden_overlap",
    "crew_overlap",
    "cycle_detected",
    "invalid_network",
    "negative_float",
    "invalid_calendar",
    "duplicate_calendar",
    "calendar_not_found",
    "invalid_contract",
    "invalid_material",
    "invalid_machinery",
    "invalid_resource_limit",
    "invalid_payload",
    "unsupported_combination",
    "rcpsp_invalid_input",
}
_INFEASIBLE_CODES = {
    "deadline_exceeded",
    "milestone_deadline_exceeded",
    "resource_limit_exceeded",
    "machine_bottleneck",
    "material_arrival_late",
    "rcpsp_infeasible",
}
_UNKNOWN_CODES = {
    "unknown_productivity",
    "productivity_assumption_unregistered",
    "rcpsp_not_available",
    "rcpsp_unknown",
}


class WorkPackageError(RuntimeError):
    """工作包编译非 ok 或写文件失败（带稳定 code 与完整结果诊断）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _json_number(value: Decimal) -> int | float:
    if value == 0:
        return 0
    normalized = value.normalize()
    if normalized == normalized.to_integral_value():
        return int(normalized)
    return round(float(normalized), 4)


def _round4(value: Decimal) -> float:
    return round(float(value), 4)


def _ceil_int(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_CEILING))


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _int_value(value: object) -> int | None:
    dec = _decimal(value)
    if dec is None or dec != dec.to_integral_value():
        return None
    return int(dec)


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _payload_sha256(payload: object) -> str:
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class _Issues:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(
        self,
        code: str,
        message: str,
        *,
        severity: str = "error",
        work_package_id: str | None = None,
        activity_id: str | None = None,
        **extra: object,
    ) -> dict:
        issue: dict = {"severity": severity, "code": code, "message": message}
        if work_package_id:
            issue["work_package_id"] = work_package_id
            issue.setdefault("activity_id", activity_id or work_package_id)
        elif activity_id:
            issue["activity_id"] = activity_id
        issue.update(extra)
        self.items.append(issue)
        return issue

    def buckets(self) -> set[str]:
        found: set[str] = set()
        for issue in self.items:
            if issue.get("severity") != "error":
                continue
            code = str(issue.get("code") or "")
            if code in _BLOCKED_CODES:
                found.add("blocked")
            elif code in _INFEASIBLE_CODES:
                found.add("infeasible")
            elif code in _UNKNOWN_CODES:
                found.add("unknown")
            else:
                found.add("blocked")
        return found

    def status(self) -> str:
        buckets = self.buckets()
        for status in ("blocked", "infeasible", "unknown"):
            if status in buckets:
                return status
        return "ok"

    def has_structural_errors(self) -> bool:
        """存在使网络不可构建的错误（结构/量/生产率/单位/班组/前置）。"""
        return any(
            issue.get("severity") == "error"
            and issue.get("code")
            in (
                _BLOCKED_CODES
                | _UNKNOWN_CODES
                | {"invalid_quantity", "unknown_productivity"}
            )
            for issue in self.items
        )


# ---------------------------------------------------------------------------
# 输入解析
# ---------------------------------------------------------------------------


def _unit_factor(raw) -> Decimal | None:
    """解析 ``factor_to_base`` 为正数 Decimal；无效/缺失返回 None。"""
    if raw is None:
        return None
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not value.is_finite() or value <= 0:
        return None
    return value


def _unit_index(units: list) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for unit in units:
        if not isinstance(unit, dict):
            continue
        symbol = unit.get("symbol")
        if not isinstance(symbol, str) or not symbol.strip():
            continue
        record = {
            "symbol": symbol.strip(),
            "dimension": _text(unit.get("dimension")),
            "base_unit": _text(unit.get("base_unit")) or symbol.strip(),
            # R1.5：保留换算因子供后续 qty×(qty_factor/exp_factor) 使用；
            # 缺失/无效因子同样记录为 None，下游按规则拒绝跨符号相除。
            "factor_to_base": _unit_factor(unit.get("factor_to_base")),
        }
        tokens = [symbol]
        aliases = unit.get("aliases")
        if isinstance(aliases, list):
            tokens.extend(a for a in aliases if isinstance(a, str))
        for token in tokens:
            key = token.strip()
            if key and key not in index:
                index[key] = record
    return index


def _unit_conversion_factor(
    from_unit: str, to_unit: str, index: dict[str, dict] | None
) -> Decimal | None:
    """返回把 from_unit 口径数量换算到 to_unit 口径的乘数。

    先按 ``value × factor(from)`` 归一到基准单位，再除以
    ``factor(to)`` 得到目标口径数值。例如 2 km（factor 1000）
    换算到 m（factor 1）：2×1000/1 = 2000。

    - 符号完全一致：返回 1（无需登记表，亦不依赖 factor）。
    - 两单位均在登记表且 dimension/base_unit 一致、factor 有效：
      返回 from_factor / to_factor。
    - 其余情形（未登记、缺因子、量纲不一致）：返回 None，
      调用方须报 ``unit_mismatch``/``unknown_unit`` 而非直接相除。
    """
    if from_unit == to_unit:
        return Decimal(1)
    if not index:
        return None
    rec_from = index.get(from_unit)
    rec_to = index.get(to_unit)
    if rec_from is None or rec_to is None:
        return None
    if rec_from["dimension"] != rec_to["dimension"] or (
        rec_from["base_unit"] != rec_to["base_unit"]
    ):
        return None
    from_factor = rec_from.get("factor_to_base")
    to_factor = rec_to.get("factor_to_base")
    if from_factor is None or to_factor is None:
        return None
    return from_factor / to_factor


def _parse_productivity_unit(raw: str) -> tuple[str, str] | None:
    """返回 (量单位, basis) 或 None。basis 由后缀确定。"""
    match = re.fullmatch(r"\s*(.+?)\s*/\s*(工日·人|人·工日|工日)\s*", raw or "")
    if not match:
        return None
    qty_unit, suffix = match.group(1).strip(), match.group(2)
    basis = "crew_day" if suffix == "工日" else "person_day"
    return qty_unit, basis


def _unit_consistent(
    qty_unit: str,
    expected_unit: str,
    index: dict[str, dict] | None,
    issues: _Issues,
    wp_id: str,
    context: str,
) -> bool:
    """量纲一致且可换算时返回 True；km 与 m 须有有效 factor 才可换算。

    R1.5：仅同量纲/同基准不足以相除（km 量除 m/工日偏差千倍）；
    缺有效 ``factor_to_base`` 且符号不一致时报 ``unit_mismatch``。
    """
    if qty_unit == expected_unit:
        return True
    if index:
        rec_qty = index.get(qty_unit)
        rec_exp = index.get(expected_unit)
        if rec_qty is None or rec_exp is None:
            issues.add(
                "unknown_unit",
                f"{context}：单位 {qty_unit or '(空)'}/{expected_unit or '(空)'}"
                " 未在 payload.units 登记，无法核对量纲",
                work_package_id=wp_id,
                expected_unit=expected_unit,
                productivity_unit=qty_unit,
            )
            return False
        if rec_qty["dimension"] != rec_exp["dimension"] or (
            rec_qty["base_unit"] != rec_exp["base_unit"]
        ):
            issues.add(
                "unit_mismatch",
                f"{context}：生产率量单位 {qty_unit}（量纲 {rec_qty['dimension']}"
                f"、基准 {rec_qty['base_unit']}）与工程量单位 {expected_unit}"
                f"（量纲 {rec_exp['dimension']}、基准 {rec_exp['base_unit']}）不一致",
                work_package_id=wp_id,
                expected_unit=expected_unit,
                productivity_unit=qty_unit,
            )
            return False
        if rec_qty.get("factor_to_base") is None or rec_exp.get("factor_to_base") is None:
            issues.add(
                "unit_mismatch",
                f"{context}：单位 {qty_unit} 与 {expected_unit} 符号不同且缺有效 "
                "factor_to_base，无法换算后相除",
                work_package_id=wp_id,
                expected_unit=expected_unit,
                productivity_unit=qty_unit,
            )
            return False
        return True
    issues.add(
        "unit_mismatch",
        f"{context}：生产率量单位 {qty_unit or '(空)'} 与工程量单位 "
        f"{expected_unit or '(空)'} 不一致（字符串口径，无 units 登记可换算）",
        work_package_id=wp_id,
        expected_unit=expected_unit,
        productivity_unit=qty_unit,
    )
    return False


def _normalize_assumptions(payload: dict, issues: _Issues) -> list[dict]:
    out: list[dict] = []
    raw = payload.get("assumptions") or []
    if not isinstance(raw, list):
        issues.add("invalid_payload", "assumptions 必须是数组")
        return out
    for entry in raw:
        if isinstance(entry, str):
            out.append({"id": "", "text": entry, "source": "payload"})
        elif isinstance(entry, dict):
            out.append(
                {
                    "id": _text(entry.get("assumption_id") or entry.get("id")),
                    "text": _text(entry.get("text") or entry.get("note")),
                    "source": "payload",
                }
            )
    return out


def _normalize_unknowns(payload: dict, issues: _Issues) -> list[dict]:
    out: list[dict] = []
    raw = payload.get("unknowns") or []
    if not isinstance(raw, list):
        issues.add("invalid_payload", "unknowns 必须是数组")
        return out
    for entry in raw:
        if isinstance(entry, str):
            out.append({"id": "", "text": entry, "source": "payload"})
        elif isinstance(entry, dict):
            out.append(
                {
                    "id": _text(entry.get("unknown_id") or entry.get("id")),
                    "text": _text(entry.get("text") or entry.get("note")),
                    "source": "payload",
                }
            )
    return out


def _parse_crew(wp: dict, wp_id: str, issues: _Issues) -> dict | None:
    crew = wp.get("crew")
    if not isinstance(crew, dict):
        issues.add(
            "invalid_crew", f"工作包 {wp_id} 缺少 crew（工种/班组/人数）",
            work_package_id=wp_id,
        )
        return None
    crew_id = _text(crew.get("crew_id"))
    members_raw = crew.get("members")
    members: list[dict] = []
    if isinstance(members_raw, list) and members_raw:
        for idx, member in enumerate(members_raw):
            if not isinstance(member, dict):
                issues.add(
                    "invalid_crew", f"工作包 {wp_id} crew.members[{idx}] 不是对象",
                    work_package_id=wp_id,
                )
                return None
            trade = _text(member.get("trade"))
            headcount = _int_value(
                member.get("headcount_per_shift", member.get("headcount"))
            )
            shifts_raw = member.get("shifts_per_day")
            shifts = _int_value(shifts_raw) if shifts_raw is not None else 1
            if not trade or headcount is None or headcount <= 0 or not shifts or shifts < 1:
                issues.add(
                    "invalid_crew",
                    f"工作包 {wp_id} crew.members[{idx}] 工种/人数/班次无效"
                    "（人数须为正整数、班次须为正整数）",
                    work_package_id=wp_id,
                )
                return None
            members.append(
                {"trade": trade, "headcount_per_shift": headcount, "shifts_per_day": shifts}
            )
    else:
        trade = _text(crew.get("trade"))
        headcount = _int_value(crew.get("headcount") or crew.get("headcount_per_shift"))
        shifts_raw = crew.get("shifts_per_day")
        shifts = _int_value(shifts_raw) if shifts_raw is not None else 1
        if not trade or headcount is None or headcount <= 0 or shifts is None or shifts < 1:
            issues.add(
                "invalid_crew",
                f"工作包 {wp_id} crew 工种/人数/班次无效（人数须为正整数、班次须为正整数）",
                work_package_id=wp_id,
            )
            return None
        members.append(
            {"trade": trade, "headcount_per_shift": headcount, "shifts_per_day": shifts}
        )
    divisor = sum(m["headcount_per_shift"] * m["shifts_per_day"] for m in members)
    return {
        "crew_id": crew_id,
        "members": members,
        "headcount_per_shift": sum(m["headcount_per_shift"] for m in members),
        "person_days_per_workday": divisor,
    }


def _parse_one_work_package(
    raw: object,
    *,
    index: int,
    boq_by_id: dict[str, dict],
    segments_by_id: dict[str, dict],
    unit_index: dict[str, dict] | None,
    assumptions: list[dict],
    issues: _Issues,
) -> dict | None:
    if not isinstance(raw, dict):
        issues.add("invalid_work_package", f"work_packages[{index}] 不是对象")
        return None
    wp_id = _text(raw.get("work_package_id") or raw.get("wbs_id") or raw.get("id"))
    if not wp_id:
        issues.add("invalid_work_package", f"work_packages[{index}] 缺少 work_package_id")
        return None
    name = _text(raw.get("name")) or wp_id
    milestone = bool(raw.get("milestone"))
    segment_id = _text(raw.get("segment_id"))
    segment = segments_by_id.get(segment_id)
    if segment_id and segment is None:
        issues.add(
            "unknown_segment", f"工作包 {wp_id} 引用未登记施工段: {segment_id}",
            work_package_id=wp_id, segment_id=segment_id,
        )
    location = _text(raw.get("location")) or (
        _text(segment.get("location")) if segment else ""
    )
    calendar_id = _text(raw.get("calendar_id")) or None

    boq_ref = _text(raw.get("boq_item_id"))
    boq_item = boq_by_id.get(boq_ref) if boq_ref else None
    if boq_ref and boq_item is None:
        issues.add(
            "unknown_boq_item", f"工作包 {wp_id} 引用未登记清单项: {boq_ref}",
            work_package_id=wp_id, boq_item_id=boq_ref,
        )

    parsed: dict = {
        "work_package_id": wp_id,
        "wbs_id": wp_id,
        "name": name,
        "discipline": _text(raw.get("discipline")),
        "segment_id": segment_id,
        "location": location,
        "process_id": _text(raw.get("process_id")),
        "flow_excluded": bool(raw.get("flow_excluded")),
        "calendar_id": calendar_id,
        "milestone": milestone,
        "boq_item_id": boq_ref,
        "boq_code": _text(boq_item.get("code")) if boq_item else "",
        "duration_days": 0,
        "quantity": None,
        "unit": "",
        "crew": None,
        "productivity": None,
        "man_days_nominal": None,
        "nominal_duration_days": None,
        "rounding_slack_person_days": None,
        "machinery": [],
        "materials": [],
        "predecessors_raw": raw.get("predecessors") or [],
        "predecessors": [],
        "parallel_with": raw.get("parallel_with") or [],
        "deliverable": _text(raw.get("deliverable")),
        "completion_condition": _text(raw.get("completion_condition")),
        "check_point": _text(raw.get("check_point")),
        "deadline_date": _text(raw.get("deadline_date")) or None,
        "_raw": raw,
    }
    if milestone:
        return parsed

    # --- 工程量：wp.quantity 优先，其次 BoQ 项数量 ---
    quantity_dec: Decimal | None = None
    unit = ""
    if raw.get("quantity") is not None:
        quantity_dec = _decimal(raw.get("quantity"))
        unit = _text(raw.get("unit")) or (_text(boq_item.get("unit")) if boq_item else "")
    elif boq_item is not None:
        quantity_dec = _decimal(boq_item.get("quantity"))
        unit = _text(boq_item.get("unit"))
    if quantity_dec is None or quantity_dec <= 0:
        reason = (
            "数量缺失" if (raw.get("quantity") is None and not boq_item) else
            "数量无效或非正（零/负工程量不排程）"
        )
        issues.add(
            "invalid_quantity",
            f"工作包 {wp_id} 工程量{reason}: {raw.get('quantity', boq_item.get('quantity') if boq_item else None)!r}",
            work_package_id=wp_id, quantity=raw.get("quantity"),
        )
    elif not unit:
        issues.add(
            "invalid_quantity", f"工作包 {wp_id} 缺少工程量单位",
            work_package_id=wp_id,
        )
    else:
        parsed["quantity"] = _json_number(quantity_dec)
        parsed["_quantity_dec"] = quantity_dec
        parsed["unit"] = unit
        if (
            boq_item is not None
            and raw.get("quantity") is not None
            and _text(raw.get("unit"))
            and _text(boq_item.get("unit"))
            and _text(raw.get("unit")) != _text(boq_item.get("unit"))
        ):
            issues.add(
                "unit_mismatch",
                f"工作包 {wp_id} 单位 {raw.get('unit')} 与清单项 {boq_ref} 单位 "
                f"{boq_item.get('unit')} 不一致",
                work_package_id=wp_id,
            )

    # --- 班组 ---
    crew = _parse_crew(raw, wp_id, issues)
    parsed["crew"] = crew

    # --- 生产率 ---
    prod = raw.get("productivity")
    if not isinstance(prod, dict) or prod.get("value") is None:
        issues.add(
            "unknown_productivity",
            f"工作包 {wp_id} 缺少生产率（值未知）：不以经验值或规范名猜工期，"
            "须补企业实绩/定额/厂家依据或登记显式假设",
            work_package_id=wp_id,
        )
    else:
        value_dec = _decimal(prod.get("value"))
        source_type = _text(prod.get("source_type") or prod.get("source"))
        prod_unit_raw = _text(prod.get("unit"))
        if value_dec is None or value_dec <= 0:
            issues.add(
                "invalid_productivity",
                f"工作包 {wp_id} 生产率值无效或非正: {prod.get('value')!r}",
                work_package_id=wp_id,
            )
        elif source_type not in _PRODUCTIVITY_SOURCES:
            issues.add(
                "invalid_productivity_source",
                f"工作包 {wp_id} 生产率来源类别无效: {source_type or '(空)'}"
                f"（须为 {'/'.join(_PRODUCTIVITY_SOURCES)}）",
                work_package_id=wp_id, source_type=source_type,
            )
        else:
            parsed_unit = _parse_productivity_unit(prod_unit_raw)
            if parsed_unit is None:
                issues.add(
                    "invalid_productivity_unit",
                    f"工作包 {wp_id} 生产率单位无效: {prod_unit_raw or '(空)'}"
                    "（须形如「量/工日·人」或「量/工日」）",
                    work_package_id=wp_id, productivity_unit=prod_unit_raw,
                )
            else:
                qty_unit, inferred_basis = parsed_unit
                declared_basis = _text(prod.get("basis")) or inferred_basis
                if declared_basis not in ("person_day", "crew_day"):
                    issues.add(
                        "invalid_productivity_unit",
                        f"工作包 {wp_id} 生产率口径无效: {declared_basis}",
                        work_package_id=wp_id,
                    )
                elif declared_basis != inferred_basis:
                    issues.add(
                        "invalid_productivity_unit",
                        f"工作包 {wp_id} 生产率口径 {declared_basis} 与单位后缀 "
                        f"{prod_unit_raw}（{inferred_basis}）矛盾",
                        work_package_id=wp_id,
                    )
                else:
                    if parsed["unit"] and not _unit_consistent(
                        qty_unit, parsed["unit"], unit_index, issues, wp_id,
                        f"工作包 {wp_id} 生产率单位",
                    ):
                        pass  # 已登记 unit_mismatch/unknown_unit
                    assumption_id = _text(
                        prod.get("assumption_id") or prod.get("assumption_ref")
                    )
                    source_ref = _text(prod.get("source_ref") or prod.get("note"))
                    registered = assumption_id and any(
                        a.get("id") == assumption_id for a in assumptions
                    )
                    if source_type == "assumption" and not (registered or source_ref):
                        issues.add(
                            "productivity_assumption_unregistered",
                            f"工作包 {wp_id} 生产率为估算假设但未登记假设"
                            "（须给 assumptions.assumption_id 或 source_ref 说明与风险）",
                            work_package_id=wp_id,
                        )
                    interval: dict = {}
                    for key in ("optimistic_value", "conservative_value"):
                        if prod.get(key) is not None:
                            dec = _decimal(prod.get(key))
                            if dec is None or dec <= 0:
                                issues.add(
                                    "invalid_productivity",
                                    f"工作包 {wp_id} 生产率区间 {key} 无效: {prod.get(key)!r}",
                                    work_package_id=wp_id,
                                )
                            else:
                                interval[key] = _json_number(dec)
                    parsed["productivity"] = {
                        "value": _json_number(value_dec),
                        "unit": prod_unit_raw,
                        "quantity_unit": qty_unit,
                        "basis": declared_basis,
                        "source_type": source_type,
                        "source_ref": source_ref,
                        "assumption_id": assumption_id,
                        "source_registered": bool(registered),
                        **({"interval_values": interval} if interval else {}),
                    }
                    parsed["_prod_dec"] = value_dec
                    parsed["_interval_dec"] = {
                        k: _decimal(v) for k, v in interval.items()
                    }

    # --- 工日与工期（量、生产率、班组齐备时才计算）---
    if (
        parsed.get("_quantity_dec") is not None
        and parsed.get("_prod_dec") is not None
        and crew is not None
    ):
        qty_raw: Decimal = parsed["_quantity_dec"]
        prod_dec: Decimal = parsed["_prod_dec"]
        divisor = Decimal(crew["person_days_per_workday"])
        basis = parsed["productivity"]["basis"]
        prod_qty_unit = parsed["productivity"].get("quantity_unit") or parsed["unit"]
        # R1.5：工程量先换算到生产率量单位再相除。如 qty=2 km、
        # p=100 m/人·工日 → qty_conv = 2 km × (1000/1) = 2000 m。
        # from=工程量单位，to=生产率量单位，故乘数 = qty_factor/exp_factor。
        convert = _unit_conversion_factor(parsed["unit"], prod_qty_unit, unit_index)
        if convert is None:
            issues.add(
                "unit_mismatch",
                f"工作包 {wp_id} 生产率量单位 {prod_qty_unit} 与工程量单位 "
                f"{parsed['unit']} 不可换算，拒绝直接相除",
                work_package_id=wp_id,
                expected_unit=parsed["unit"],
                productivity_unit=prod_qty_unit,
            )
        else:
            qty = qty_raw * convert
            parsed["_quantity_converted_dec"] = qty
            if convert != 1:
                parsed["quantity_converted"] = _json_number(qty)
                parsed["quantity_converted_unit"] = prod_qty_unit
                parsed["unit_conversion_factor"] = _json_number(convert)
            if basis == "person_day":
                man_days = qty / prod_dec
                nominal = man_days / divisor
            else:  # crew_day
                crew_days = qty / prod_dec
                man_days = crew_days * divisor
                nominal = crew_days
            duration = max(1, _ceil_int(nominal))
            scheduled = Decimal(duration) * divisor
            parsed["man_days_nominal"] = _round4(man_days)
            parsed["nominal_duration_days"] = _round4(nominal)
            parsed["duration_days"] = duration
            parsed["scheduled_person_days"] = _json_number(scheduled)
            parsed["rounding_slack_person_days"] = _round4(scheduled - man_days)
            parsed["duration_calc"] = {
                "formula": (
                    f"man_days={_json_number(qty)}/{_json_number(prod_dec)}="
                    f"{_round4(man_days)}（{'单人' if basis == 'person_day' else '班组'}口径）"
                    if basis == "person_day"
                    else f"crew_days={_json_number(qty)}/{_json_number(prod_dec)}="
                    f"{_round4(qty / prod_dec)}; man_days=crew_days×{_json_number(divisor)}"
                    f"={_round4(man_days)}"
                ),
                "rounding": f"ceil({_round4(nominal)})={duration} 工作日",
            }
            # D 类假设区间 -> 工期区间（乐观=高生产率、保守=低生产率）
            interval_dec = parsed.get("_interval_dec") or {}
            if interval_dec:
                def _dur(p: Decimal, _qty: Decimal = qty) -> int:
                    if basis == "person_day":
                        return max(1, _ceil_int((_qty / p) / divisor))
                    return max(1, _ceil_int(_qty / p))

                lo = _dur(interval_dec.get("optimistic_value", prod_dec))
                hi = _dur(interval_dec.get("conservative_value", prod_dec))
                parsed["duration_range_workdays"] = [lo, hi]

    # --- 机械 ---
    machinery_out: list[dict] = []
    for idx, entry in enumerate(raw.get("machinery") or []):
        if not isinstance(entry, dict):
            issues.add("invalid_machinery", f"工作包 {wp_id} machinery[{idx}] 不是对象", work_package_id=wp_id)
            continue
        mname = _text(entry.get("name") or entry.get("trade"))
        mqty = _decimal(entry.get("quantity"))
        munit = _text(entry.get("unit")) or "台"
        if not mname or mqty is None or mqty <= 0:
            issues.add(
                "invalid_machinery",
                f"工作包 {wp_id} machinery[{idx}] 名称/数量无效（数量须为正）",
                work_package_id=wp_id,
            )
            continue
        item: dict = {
            "name": mname,
            "trade": mname,
            "quantity": _json_number(mqty),
            "unit": munit,
            "source_ref": _text(entry.get("source_ref")),
        }
        out_dec = _decimal(entry.get("output_per_shift")) if entry.get("output_per_shift") is not None else None
        out_unit = _text(entry.get("output_unit"))
        if entry.get("output_per_shift") is not None:
            if out_dec is None or out_dec <= 0 or not out_unit:
                issues.add(
                    "invalid_machinery",
                    f"工作包 {wp_id} machinery[{idx}] 台班产量无效（须给正数 output_per_shift 与 output_unit）",
                    work_package_id=wp_id,
                )
            else:
                mm = re.fullmatch(r"\s*(.+?)\s*/\s*台班\s*", out_unit)
                if not mm:
                    issues.add(
                        "invalid_machinery",
                        f"工作包 {wp_id} machinery[{idx}] 台班产量单位无效: {out_unit}",
                        work_package_id=wp_id,
                    )
                else:
                    item["output_per_shift"] = _json_number(out_dec)
                    item["output_unit"] = out_unit
                    item["_output_qty_unit"] = mm.group(1).strip()
                    if parsed["unit"]:
                        _unit_consistent(
                            mm.group(1).strip(), parsed["unit"], unit_index,
                            issues, wp_id, f"工作包 {wp_id} 机械台班产量单位",
                        )
        machinery_out.append(item)
    parsed["machinery"] = machinery_out

    # --- 材料 ---
    materials_out: list[dict] = []
    for idx, entry in enumerate(raw.get("materials") or []):
        if not isinstance(entry, dict):
            issues.add("invalid_material", f"工作包 {wp_id} materials[{idx}] 不是对象", work_package_id=wp_id)
            continue
        mname = _text(entry.get("name"))
        mqty = _decimal(entry.get("quantity"))
        munit = _text(entry.get("unit"))
        arrival = _text(entry.get("arrival_date")) or None
        if not mname or mqty is None or mqty <= 0 or not munit:
            issues.add(
                "invalid_material",
                f"工作包 {wp_id} materials[{idx}] 名称/数量/单位无效（数量须为正）",
                work_package_id=wp_id,
            )
            continue
        if arrival and _parse_date(arrival) is None:
            issues.add(
                "invalid_material",
                f"工作包 {wp_id} materials[{idx}] arrival_date 无效: {arrival}",
                work_package_id=wp_id,
            )
            arrival = None
        materials_out.append(
            {
                "name": mname,
                "quantity": _json_number(mqty),
                "unit": munit,
                "arrival_date": arrival,
                "source_ref": _text(entry.get("source_ref")),
                "needed_work_package_id": _text(entry.get("needed_work_package_id")) or wp_id,
            }
        )
    parsed["materials"] = materials_out
    return parsed


def _parse_predecessors(
    parsed_list: list[dict],
    *,
    segment_order: list[str],
    process_order: list[str],
    auto_flow_links: bool,
    issues: _Issues,
) -> None:
    by_id = {p["work_package_id"]: p for p in parsed_list}
    edges_by_pair: set[tuple[str, str]] = set()
    for wp in parsed_list:
        wp_id = wp["work_package_id"]
        raw_preds = wp.get("predecessors_raw") or []
        if not isinstance(raw_preds, list):
            issues.add("invalid_predecessor", f"工作包 {wp_id} predecessors 必须是数组", work_package_id=wp_id)
            continue
        seen: set[tuple[str, str]] = set()
        edges: list[dict] = []
        for idx, entry in enumerate(raw_preds):
            if isinstance(entry, str):
                entry = {"work_package_id": entry}
            if not isinstance(entry, dict):
                issues.add("invalid_predecessor", f"工作包 {wp_id} predecessors[{idx}] 不是对象", work_package_id=wp_id)
                continue
            pred_id = _text(
                entry.get("work_package_id") or entry.get("id") or entry.get("predecessor_id")
            )
            dep_type = _text(entry.get("type") or "FS").upper()
            lag_dec = _int_value(entry.get("lag_days")) if entry.get("lag_days") is not None else None
            gap_dec = (
                _int_value(entry.get("technical_gap_days"))
                if entry.get("technical_gap_days") is not None
                else None
            )
            if not pred_id:
                issues.add("invalid_predecessor", f"工作包 {wp_id} predecessors[{idx}] 缺少前置工作包 ID", work_package_id=wp_id)
                continue
            if dep_type not in _DEP_TYPES:
                issues.add("invalid_predecessor", f"工作包 {wp_id} 前置 {pred_id} 关系类型无效: {dep_type}", work_package_id=wp_id, predecessor_id=pred_id)
                continue
            if entry.get("lag_days") is not None and lag_dec is None:
                issues.add("invalid_predecessor", f"工作包 {wp_id} 前置 {pred_id} lag_days 须为整数", work_package_id=wp_id, predecessor_id=pred_id)
                continue
            if entry.get("technical_gap_days") is not None and gap_dec is None:
                issues.add("invalid_predecessor", f"工作包 {wp_id} 前置 {pred_id} technical_gap_days 须为整数", work_package_id=wp_id, predecessor_id=pred_id)
                continue
            lag = lag_dec if lag_dec is not None else (gap_dec or 0)
            if lag_dec is not None and gap_dec is not None and gap_dec > lag_dec:
                issues.add(
                    "inconsistent_gap",
                    f"工作包 {wp_id} 前置 {pred_id} 技术间歇 {gap_dec} 大于总时距 {lag_dec}，口径矛盾",
                    work_package_id=wp_id, predecessor_id=pred_id,
                )
            if pred_id == wp_id:
                issues.add("self_dependency", f"工作包 {wp_id} 不能依赖自身", work_package_id=wp_id)
                continue
            if pred_id not in by_id:
                issues.add("unknown_predecessor", f"工作包 {wp_id} 前置工作包不存在: {pred_id}", work_package_id=wp_id, predecessor_id=pred_id)
                continue
            key = (pred_id, dep_type)
            if key in seen:
                issues.add("duplicate_dependency", f"工作包 {wp_id} 存在重复前置关系: {pred_id} {dep_type}", work_package_id=wp_id, predecessor_id=pred_id)
                continue
            seen.add(key)
            overlap_policy = _text(entry.get("overlap_policy") or entry.get("overlap"))
            if overlap_policy == "forbidden" and not (dep_type == "FS" and lag >= 0):
                issues.add(
                    "forbidden_overlap",
                    f"工作包 {wp_id} 声明禁止与前置 {pred_id} 搭接，但关系为 "
                    f"{dep_type} lag={lag}（禁止搭接须 FS 且 lag>=0）",
                    work_package_id=wp_id, predecessor_id=pred_id,
                    overlap_policy=overlap_policy,
                )
            edges.append(
                {
                    "from_work_package_id": pred_id,
                    "to_work_package_id": wp_id,
                    "type": dep_type,
                    "lag_days": lag,
                    "technical_gap_days": gap_dec if gap_dec is not None else lag,
                    "gap_reason": _text(entry.get("gap_reason") or entry.get("gap_note")),
                    "handover_condition": _text(
                        entry.get("handover_condition") or entry.get("completion_condition")
                    ),
                    "check_point": _text(entry.get("check_point")),
                    "overlap_policy": overlap_policy,
                    "auto": False,
                }
            )
            edges_by_pair.add((pred_id, wp_id))
        wp["predecessors"] = edges

    if auto_flow_links:
        # 同过程相邻施工段 + 同段相邻过程 的 FS0 自动链（已有显式边则不重复）
        def _add_edge(frm: str, to: str) -> None:
            if frm == to or (frm, to) in edges_by_pair:
                return
            target = by_id[to]
            target["predecessors"].append(
                {
                    "from_work_package_id": frm,
                    "to_work_package_id": to,
                    "type": "FS",
                    "lag_days": 0,
                    "technical_gap_days": 0,
                    "gap_reason": "自动流水链（同过程相邻段/同段相邻过程）",
                    "handover_condition": "",
                    "check_point": "",
                    "overlap_policy": "",
                    "auto": True,
                }
            )
            edges_by_pair.add((frm, to))

        def _find(segment_id: str, process_id: str) -> str | None:
            for p in parsed_list:
                if p["segment_id"] == segment_id and p["process_id"] == process_id and not p["milestone"]:
                    return p["work_package_id"]
            return None

        for proc in process_order:
            prev_seg_wp: str | None = None
            for seg in segment_order:
                cur = _find(seg, proc)
                if cur and prev_seg_wp:
                    _add_edge(prev_seg_wp, cur)
                if cur:
                    prev_seg_wp = cur
        for pi in range(len(process_order) - 1):
            for seg in segment_order:
                a = _find(seg, process_order[pi])
                b = _find(seg, process_order[pi + 1])
                if a and b:
                    _add_edge(a, b)


# ---------------------------------------------------------------------------
# 主编译
# ---------------------------------------------------------------------------


def compile_work_package_plan(
    payload: dict,
    *,
    input_sha256: str | None = None,
    input_label: str | None = None,
) -> dict:
    """纯计算：payload -> {status, issues, documents|None, ...}。

    四个文档键：``work_packages`` / ``flow`` / ``handover`` / ``labor``
    （仅 status=="ok" 时非 None）。
    """
    issues = _Issues()
    if not isinstance(payload, dict):
        issues.add("invalid_payload", "输入必须是 JSON 对象")
        return {
            "status": "blocked",
            "issues": issues.items,
            "work_packages": None,
            "flow": None,
            "handover": None,
            "labor": None,
            "input_sha256": input_sha256 or _payload_sha256(payload),
        }

    input_hash = input_sha256 or _payload_sha256(payload)
    assumptions = _normalize_assumptions(payload, issues)
    unknowns = _normalize_unknowns(payload, issues)
    contract = payload.get("contract") if isinstance(payload.get("contract"), dict) else {}
    if payload.get("contract") is not None and not isinstance(payload.get("contract"), dict):
        issues.add("invalid_contract", "contract 必须是对象")

    # --- 日历 ---
    calendars: dict[str, WorkCalendar] = {}
    for idx, cal_raw in enumerate(payload.get("calendars") or []):
        if not isinstance(cal_raw, dict):
            issues.add("invalid_calendar", f"calendars[{idx}] 不是对象")
            continue
        for message in validate_document(cal_raw, "calendar"):
            issues.add("invalid_calendar", f"calendars[{idx}] schema: {message}")
        try:
            cal = WorkCalendar.from_dict(cal_raw)
        except CalendarError as exc:
            issues.add("invalid_calendar", f"calendars[{idx}]: {exc}", calendar_id=_text(cal_raw.get("calendar_id")))
            continue
        if cal.calendar_id in calendars:
            issues.add("duplicate_calendar", f"日历 ID 重复: {cal.calendar_id}", calendar_id=cal.calendar_id)
            continue
        calendars[cal.calendar_id] = cal

    default_calendar_id = _text(payload.get("default_calendar_id"))
    if not default_calendar_id:
        if "default" in calendars:
            default_calendar_id = "default"
        elif len(calendars) == 1:
            default_calendar_id = next(iter(calendars))
    start_date = _parse_date(contract.get("start_date")) if contract.get("start_date") else None
    if contract.get("start_date") and start_date is None:
        issues.add("invalid_contract", f"contract.start_date 无效: {contract.get('start_date')!r}")
    deadline_date = _parse_date(contract.get("deadline_date")) if contract.get("deadline_date") else None
    if contract.get("deadline_date") and deadline_date is None:
        issues.add("invalid_contract", f"contract.deadline_date 无效: {contract.get('deadline_date')!r}")
    max_duration = (
        _int_value(contract.get("max_duration_workdays"))
        if contract.get("max_duration_workdays") is not None
        else None
    )
    if contract.get("max_duration_workdays") is not None and (max_duration is None or max_duration <= 0):
        issues.add("invalid_contract", "contract.max_duration_workdays 须为正整数")

    # --- 施工段 ---
    segments_by_id: dict[str, dict] = {}
    segment_order: list[str] = []
    for idx, seg in enumerate(payload.get("segments") or []):
        if not isinstance(seg, dict) or not _text(seg.get("segment_id")):
            issues.add("invalid_segment", f"segments[{idx}] 缺少 segment_id 或不是对象")
            continue
        sid = _text(seg.get("segment_id"))
        if sid in segments_by_id:
            issues.add("invalid_segment", f"施工段 ID 重复: {sid}", segment_id=sid)
            continue
        segments_by_id[sid] = {
            "segment_id": sid,
            "name": _text(seg.get("name")) or sid,
            "location": _text(seg.get("location")),
        }
        segment_order.append(sid)

    # --- 单位登记 ---
    units_raw = payload.get("units")
    unit_index: dict[str, dict] | None = None
    if units_raw is not None:
        if not isinstance(units_raw, list):
            issues.add("invalid_payload", "units 必须是数组")
            units_raw = []
        for idx, unit_raw in enumerate(units_raw):
            if isinstance(unit_raw, dict):
                for message in validate_document(unit_raw, "unit"):
                    issues.add("invalid_payload", f"units[{idx}] schema: {message}")
        unit_index = _unit_index(units_raw)

    # --- BoQ ---
    boq_by_id: dict[str, dict] = {}
    for idx, item in enumerate(payload.get("boq_items") or []):
        if not isinstance(item, dict):
            issues.add("invalid_boq_item", f"boq_items[{idx}] 不是对象")
            continue
        item_id = _text(item.get("item_id"))
        if not item_id:
            issues.add("invalid_boq_item", f"boq_items[{idx}] 缺少 item_id")
            continue
        if item_id in boq_by_id:
            issues.add("duplicate_boq_item", f"清单项 ID 重复: {item_id}", boq_item_id=item_id)
            continue
        for message in validate_document(item, "boq_item"):
            issues.add("invalid_boq_item", f"boq_items[{idx}] ({item_id}) schema: {message}", boq_item_id=item_id)
        boq_by_id[item_id] = item

    # --- 工作包 ---
    raw_wps = payload.get("work_packages")
    if not isinstance(raw_wps, list) or not raw_wps:
        issues.add("invalid_work_package", "work_packages 必须是非空数组")
        raw_wps = []
    parsed_list: list[dict] = []
    seen_wp: set[str] = set()
    for idx, raw in enumerate(raw_wps):
        parsed = _parse_one_work_package(
            raw,
            index=idx,
            boq_by_id=boq_by_id,
            segments_by_id=segments_by_id,
            unit_index=unit_index,
            assumptions=assumptions,
            issues=issues,
        )
        if parsed is None:
            continue
        if parsed["work_package_id"] in seen_wp:
            issues.add(
                "duplicate_work_package",
                f"工作包 ID 重复: {parsed['work_package_id']}",
                work_package_id=parsed["work_package_id"],
            )
            continue
        seen_wp.add(parsed["work_package_id"])
        parsed_list.append(parsed)

    # 流程顺序：payload.flow_processes 优先，否则首次出现顺序
    flow_processes_raw = payload.get("flow_processes") or []
    process_order: list[str] = []
    process_names: dict[str, str] = {}
    for entry in flow_processes_raw:
        if isinstance(entry, dict) and _text(entry.get("process_id")):
            pid = _text(entry.get("process_id"))
            if pid not in process_order:
                process_order.append(pid)
                process_names[pid] = _text(entry.get("name")) or pid
        elif isinstance(entry, str) and entry.strip():
            if entry.strip() not in process_order:
                process_order.append(entry.strip())
                process_names[entry.strip()] = entry.strip()
    for wp in parsed_list:
        pid = wp["process_id"]
        if pid and pid not in process_order and not wp["milestone"] and not wp.get("flow_excluded"):
            process_order.append(pid)
            process_names.setdefault(pid, pid)

    auto_flow = bool(payload.get("auto_flow_links"))
    _parse_predecessors(
        parsed_list,
        segment_order=segment_order,
        process_order=process_order,
        auto_flow_links=auto_flow,
        issues=issues,
    )
    # 后继表
    successors: dict[str, list[dict]] = {p["work_package_id"]: [] for p in parsed_list}
    for wp in parsed_list:
        for edge in wp["predecessors"]:
            successors[edge["from_work_package_id"]].append(edge)

    # --- 资源限额 ---
    limits: list[dict] = []
    for idx, item in enumerate(payload.get("resource_limits") or []):
        if not isinstance(item, dict):
            issues.add("invalid_resource_limit", f"resource_limits[{idx}] 不是对象")
            continue
        for message in validate_document(item, "resource_limit"):
            issues.add("invalid_resource_limit", f"resource_limits[{idx}] schema: {message}")
        limits.append(item)

    def _result(status: str, docs: dict | None = None) -> dict:
        out: dict = {
            "status": status,
            "issues": issues.items,
            "case_id": _text(payload.get("case_id")),
            "title": _text(payload.get("title")),
            "input_sha256": input_hash,
            "inputs": [
                {
                    "path": input_label or "<payload>",
                    "sha256": input_hash,
                }
            ],
            "assumptions": assumptions,
            "unknowns": unknowns,
            "generated_at": utc_now(),
        }
        if docs is None:
            out.update({"work_packages": None, "flow": None, "handover": None, "labor": None})
        else:
            out.update(docs)
        return out

    if issues.has_structural_errors() or not parsed_list:
        return _result(issues.status() if issues.items else "blocked")

    # --- 活动网络（CPM 对象）---
    # 解析默认日历：活动标注的日历须已登记；未标注者用默认日历。
    if not default_calendar_id and not calendars:
        default_calendar_id = "default"
        calendars["default"] = WorkCalendar.default()
    if default_calendar_id and default_calendar_id not in calendars and calendars:
        issues.add("calendar_not_found", f"默认日历未登记: {default_calendar_id}", calendar_id=default_calendar_id)
        return _result("blocked")
    calendar_by_wp: dict[str, str] = {}
    for wp in parsed_list:
        cid = wp["calendar_id"] or default_calendar_id
        if cid not in calendars:
            if not calendars and start_date is None:
                calendars[cid] = WorkCalendar.default(cid)
            else:
                issues.add(
                    "calendar_not_found",
                    f"工作包 {wp['work_package_id']} 引用未登记日历: {cid}",
                    work_package_id=wp["work_package_id"], calendar_id=cid,
                )
        calendar_by_wp[wp["work_package_id"]] = cid
    if issues.has_structural_errors():
        return _result(issues.status())

    activities: list[Activity] = []
    for wp in parsed_list:
        deps = tuple(
            Dependency(
                predecessor_id=e["from_work_package_id"],
                type=e["type"],
                lag=int(e["lag_days"]),
            )
            for e in wp["predecessors"]
        )
        activities.append(
            Activity(
                id=wp["work_package_id"],
                duration=int(wp["duration_days"]),
                name=wp["name"],
                predecessors=deps,
                milestone=bool(wp["milestone"]),
                calendar_id=calendar_by_wp[wp["work_package_id"]],
            )
        )
    act_by_id = {a.id: a for a in activities}
    wp_by_id = {p["work_package_id"]: p for p in parsed_list}

    # --- 资源分配（同源生成）---
    assignments: list[dict] = []
    for wp in parsed_list:
        if wp["milestone"]:
            continue
        crew = wp["crew"]
        for m_idx, member in enumerate(crew["members"]):
            quantity = member["headcount_per_shift"] * member["shifts_per_day"]
            assignments.append(
                {
                    "assignment_id": f"{wp['work_package_id']}-labor-{m_idx}",
                    "activity_id": wp["work_package_id"],
                    "work_package_id": wp["work_package_id"],
                    "resource_kind": "labor",
                    "trade": member["trade"],
                    "quantity": quantity,
                    "unit": "人",
                    "headcount_per_shift": member["headcount_per_shift"],
                    "shifts_per_day": member["shifts_per_day"],
                }
            )
        for m_idx, mach in enumerate(wp["machinery"]):
            assignments.append(
                {
                    "assignment_id": f"{wp['work_package_id']}-equip-{m_idx}",
                    "activity_id": wp["work_package_id"],
                    "work_package_id": wp["work_package_id"],
                    "resource_kind": "equipment",
                    "trade": mach["name"],
                    "quantity": mach["quantity"],
                    "unit": mach["unit"],
                }
            )

    distinct_calendars = sorted(set(calendar_by_wp.values()))
    use_multi = len(distinct_calendars) > 1 and start_date is not None
    if len(distinct_calendars) > 1 and start_date is None:
        issues.add(
            "calendar_not_applied",
            "活动引用多个日历但未提供 contract.start_date；本次只输出工作日索引、无日期",
            severity="warning",
        )

    # --- CPM 基线（单日历/无日期口径；多日历时作对照与索引）---
    try:
        cpm = compute_cpm(activities)
    except CPMError as exc:
        if exc.code == "cycle_detected":
            issues.add(
                "cycle_detected", str(exc),
                activities=sorted(exc.details.get("activities") or []),
            )
        else:
            issues.add("invalid_network", str(exc), original_code=exc.code, details=exc.details)
        return _result("blocked")

    schedule_rows: list[dict] = []
    critical_activities: list[str] = list(cpm.critical_activities)
    project_finish_date: str | None = None
    project_start_date: str | None = None
    project_duration_check = int(cpm.project_duration)
    resource: dict | None = None
    multi_result = None
    single_calendar: WorkCalendar | None = None
    date_resolver = None

    if use_multi:
        assert start_date is not None
        default_cal = calendars[default_calendar_id]
        try:
            multi_result = compute_multi_calendar(
                activities,
                calendars,
                start_date,
                default_calendar_id,
                calendar_by_wp,
            )
        except (MultiCalendarError, CalendarError) as exc:
            code = getattr(exc, "code", "invalid_network")
            if code == "cycle_detected":
                issues.add("cycle_detected", str(exc), activities=sorted((getattr(exc, "details", {}) or {}).get("activities") or []))
                return _result("blocked")
            issues.add("invalid_network", str(exc), original_code=code)
            return _result("blocked")
        # R2.4.19：默认日历未被任何工作包引用时，adjusted_start 可能
        # 仍为合同 start_date 原值（非工作日）；项目锚点须 snap 到
        # 默认日历工作日，避免索引基准落在非工作日。
        _default_referenced = default_calendar_id in set(calendar_by_wp.values())
        if _default_referenced:
            anchor = multi_result.adjusted_start_by_calendar[default_calendar_id]
        else:
            anchor = snap_on_or_after(default_cal, start_date)
        project_start_date = anchor.isoformat()
        project_finish_date = multi_result.project_finish_date.isoformat()
        critical_activities = list(multi_result.critical_activities)
        for aid in act_by_id:
            mt = multi_result.activities[aid]
            es_idx = ordinal_before(default_cal, anchor, mt.start_date)
            ef_idx = (
                es_idx
                if mt.duration == 0
                else ordinal_before(default_cal, anchor, mt.finish_date + _ONE_DAY)
            )
            ls_idx = ordinal_before(default_cal, anchor, mt.late_start_date)
            lf_idx = (
                ls_idx
                if mt.duration == 0
                else ordinal_before(default_cal, anchor, mt.late_finish_date + _ONE_DAY)
            )
            free_idx = ordinal_before(default_cal, anchor, mt.free_latest_start_date) - es_idx
            schedule_rows.append(
                {
                    "id": aid,
                    "name": mt.name,
                    "duration": mt.duration,
                    "es": es_idx,
                    "ef": ef_idx,
                    "ls": ls_idx,
                    "lf": lf_idx,
                    "total_float": ls_idx - es_idx,
                    "free_float": free_idx,
                    "critical": mt.critical,
                    "calendar_id": mt.calendar_id,
                    "start_date": mt.start_date.isoformat(),
                    "finish_date": mt.finish_date.isoformat(),
                    "late_start_date": mt.late_start_date.isoformat(),
                    "late_finish_date": mt.late_finish_date.isoformat(),
                    "total_float_days": mt.total_float_days,
                    "free_float_days": mt.free_float_days,
                    "work_package_id": aid,
                }
            )
        schedule_rows.sort(key=lambda r: (r["start_date"], r["id"]))
        project_duration_check = max((row["ef"] for row in schedule_rows), default=0)
        if any(row["duration"] > 0 for row in schedule_rows):
            project_duration_check = max(project_duration_check, 1)
        resource = build_multi_resource_plan(multi_result, calendars, assignments, limits)
        for warning in multi_result.warnings:
            issues.items.append({**warning, "severity": "warning"})
        for issue in multi_result.issues:
            if issue.get("severity") == "error":
                issues.add("negative_float", str(issue.get("message")), activity_id=issue.get("activity_id"))
    else:
        single_id = distinct_calendars[0] if distinct_calendars else default_calendar_id
        single_calendar = calendars.get(single_id)
        if start_date is not None and single_calendar is not None:
            project_start = single_calendar.start_on_or_after(start_date)
            project_start_date = project_start.isoformat()

            def _resolve(day_index: int, _cal: WorkCalendar = single_calendar, _start: date = project_start) -> str:
                return _cal.date_at(_start, day_index).isoformat()

            date_resolver = _resolve
            if cpm.project_duration > 0:
                project_finish_date = _resolve(max(cpm.project_duration - 1, 0))
            if project_start != start_date:
                issues.add(
                    "start_date_adjusted",
                    f"开始日期 {start_date.isoformat()} 不是工作日，已顺延到 {project_start_date}",
                    severity="warning",
                )
        for item_id in act_by_id:
            t = cpm.activities[item_id]
            row: dict = {
                "id": item_id,
                "name": t.name,
                "duration": t.duration,
                "es": t.es,
                "ef": t.ef,
                "ls": t.ls,
                "lf": t.lf,
                "total_float": t.total_float,
                "free_float": t.free_float,
                "critical": t.critical,
                "calendar_id": calendar_by_wp[item_id],
                "work_package_id": item_id,
            }
            if date_resolver is not None:
                if t.duration > 0:
                    s_idx, f_idx = t.es, t.ef - 1
                else:
                    s_idx = t.es
                    if cpm.project_duration > 0 and s_idx >= cpm.project_duration:
                        s_idx = cpm.project_duration - 1
                    f_idx = s_idx
                row["start_date"] = date_resolver(s_idx)
                row["finish_date"] = date_resolver(f_idx)
            schedule_rows.append(row)
        schedule_rows.sort(key=lambda r: (r["es"], r["id"]))
        resource = build_resource_plan(
            cpm.activities, assignments, limits, date_resolver=date_resolver
        )
        for issue in cpm.issues:
            if issue.get("severity") == "error":
                issues.add("negative_float", str(issue.get("message")), activity_id=issue.get("activity_id"))

    assert resource is not None
    row_by_id = {r["id"]: r for r in schedule_rows}

    def _interval(wp_id: str) -> tuple[float, float]:
        row = row_by_id[wp_id]
        return float(row["es"]), float(row["ef"])

    def _overlaps(a: str, b: str) -> bool:
        # R2.4.19：多日历下按实际工作日交集判定——整数索引在默认
        # 日历口径下交叠不代表两活动在各自日历上同一自然日重叠。
        if use_multi:
            ra, rb = row_by_id[a], row_by_id[b]
            sa, fa = _parse_date(ra.get("start_date")), _parse_date(ra.get("finish_date"))
            sb, fb = _parse_date(rb.get("start_date")), _parse_date(rb.get("finish_date"))
            if not all([sa, fa, sb, fb]):
                return False
            lo, hi = max(sa, sb), min(fa, fb)
            if lo > hi:
                return False
            cal_a = calendars[ra["calendar_id"]]
            days_a = set(workday_dates_between(cal_a, sa, fa))
            cal_b = calendars[rb["calendar_id"]]
            days_b = set(workday_dates_between(cal_b, sb, fb))
            return bool(days_a & days_b)
        a0, a1 = _interval(a)
        b0, b1 = _interval(b)
        if a1 <= a0 or b1 <= b0:
            return False
        return a0 < b1 and b0 < a1

    # --- 班组双重占用（同一 crew_id 时间重叠）---
    crew_groups: dict[str, list[str]] = {}
    for wp in parsed_list:
        if wp["milestone"] or not wp.get("crew"):
            continue
        cid = wp["crew"].get("crew_id")
        if cid:
            crew_groups.setdefault(cid, []).append(wp["work_package_id"])
    for cid, members in sorted(crew_groups.items()):
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                if _overlaps(members[i], members[j]):
                    issues.add(
                        "crew_overlap",
                        f"班组 {cid} 的工作包 {members[i]} 与 {members[j]} 时间重叠（双重占用）",
                        activity_id=members[j],
                        work_package_id=members[j],
                        crew_id=cid,
                        activities=[members[i], members[j]],
                    )

    # --- 禁止搭接的并行声明复核 ---
    for wp in parsed_list:
        for entry in wp.get("parallel_with") or []:
            if not isinstance(entry, dict):
                continue
            other = _text(entry.get("work_package_id") or entry.get("id"))
            if not other or other not in wp_by_id:
                continue
            allowed = entry.get("overlap_allowed")
            if allowed is False and _overlaps(wp["work_package_id"], other):
                issues.add(
                    "forbidden_overlap",
                    f"工作包 {wp['work_package_id']} 与 {other} 声明禁止搭接，但排程时间重叠",
                    work_package_id=wp["work_package_id"],
                    other_work_package_id=other,
                )

    # --- 机械瓶颈：台班产量不足以在工期内完成工程量 ---
    for wp in parsed_list:
        if wp["milestone"]:
            continue
        qty_dec = wp.get("_quantity_dec")
        for mach in wp["machinery"]:
            out_dec = _decimal(mach.get("output_per_shift")) if mach.get("output_per_shift") is not None else None
            if out_dec is None or qty_dec is None:
                continue
            # R1.5：台班产量量单位与工程量单位不同时先换算（如 km 配
            # m/台班：2 km → 2000 后再除以 m/台班）；不可换算时跳过
            # 瓶颈判定，单位问题已由上文 _unit_consistent 登记。
            out_qty_unit = mach.get("_output_qty_unit")
            if out_qty_unit and wp.get("unit"):
                mach_convert = _unit_conversion_factor(wp["unit"], out_qty_unit, unit_index)
                if mach_convert is None:
                    continue
                qty_for_mach = qty_dec * mach_convert
            else:
                qty_for_mach = qty_dec
            nominal_shifts = qty_for_mach / out_dec
            scheduled_shifts = _decimal(mach["quantity"]) * Decimal(wp["duration_days"])
            if nominal_shifts > scheduled_shifts + Decimal("1e-9"):
                issues.add(
                    "machine_bottleneck",
                    f"工作包 {wp['work_package_id']} 机械 {mach['name']} 台班产量不足："
                    f"需 {_round4(nominal_shifts)} 台班，工期内仅 {_json_number(scheduled_shifts)} 台班",
                    work_package_id=wp["work_package_id"],
                    machinery=mach["name"],
                )

    # --- 材料到货晚于开工 ---
    for wp in parsed_list:
        start_s = row_by_id[wp["work_package_id"]].get("start_date")
        for mat in wp["materials"]:
            arr = mat.get("arrival_date")
            if arr and start_s and arr > start_s:
                issues.add(
                    "material_arrival_late",
                    f"工作包 {wp['work_package_id']} 材料 {mat['name']} 到货 {arr} "
                    f"晚于活动开始 {start_s}",
                    work_package_id=wp["work_package_id"],
                    material=mat["name"],
                    arrival_date=arr,
                    activity_start_date=start_s,
                )

    # --- 合同/里程碑工期可行性 ---
    terminal_ids = [
        r["id"]
        for r in schedule_rows
        if r["ef"] == max((x["ef"] for x in schedule_rows), default=0)
    ]
    if deadline_date is not None and project_finish_date is not None:
        if project_finish_date > deadline_date.isoformat():
            over_days = (
                workdays_between(
                    calendars[default_calendar_id],
                    deadline_date,
                    _parse_date(project_finish_date),  # type: ignore[arg-type]
                )
                if default_calendar_id in calendars
                else None
            )
            issues.add(
                "deadline_exceeded",
                f"项目完成日 {project_finish_date} 晚于合同截止日 "
                f"{deadline_date.isoformat()}（超 {over_days} 个默认日历工作日）",
                activities=terminal_ids,
                critical_activities=list(critical_activities),
                finish_date=project_finish_date,
                deadline_date=deadline_date.isoformat(),
                overrun_workdays=over_days,
            )
    if max_duration is not None and project_duration_check > max_duration:
        issues.add(
            "deadline_exceeded",
            f"项目工期 {project_duration_check} 工作日超过合同上限 {max_duration} 工作日",
            activities=terminal_ids,
            critical_activities=list(critical_activities),
            project_duration_workdays=project_duration_check,
            max_duration_workdays=max_duration,
        )
    for wp in parsed_list:
        if wp["deadline_date"]:
            dl = _parse_date(wp["deadline_date"])
            finish_s = row_by_id[wp["work_package_id"]].get("finish_date")
            if dl is None:
                issues.add("invalid_contract", f"工作包 {wp['work_package_id']} deadline_date 无效: {wp['deadline_date']}", work_package_id=wp["work_package_id"])
            elif finish_s and finish_s > dl.isoformat():
                issues.add(
                    "milestone_deadline_exceeded",
                    f"工作包 {wp['work_package_id']} 完成日 {finish_s} 晚于其截止日 {dl.isoformat()}",
                    work_package_id=wp["work_package_id"],
                    finish_date=finish_s,
                    deadline_date=dl.isoformat(),
                )

    # --- 资源限额超限（指出重叠活动）---
    # R2.4.19：分工种限额归因须读取 by_trade[v_trade] 峰值并校验当日
    # 为该活动工作日（旧口径用大类峰值 + 自然日区间包含，误报跨日历
    # 非工作日活动为贡献者）。
    peaks = resource.get("peaks") or {}
    _resource_by_trade = resource.get("by_trade") or {}
    for violation in resource.get("violations") or []:
        # 由 limits 反查 kind/trade（violations 不带 kind 字段）
        lim = next(
            (x for x in limits if str(x.get("limit_id")) == str(violation.get("limit_id"))),
            {},
        )
        v_kind = _text(lim.get("resource_kind"))
        v_trade = _text(lim.get("trade")) or None
        if v_trade:
            peak_info = _resource_by_trade.get(v_trade, {}) if isinstance(_resource_by_trade, dict) else {}
        else:
            peak_info = peaks.get(v_kind, {}) if v_kind else {}
        contributors: list[str] = []
        for assignment in assignments:
            if v_kind and assignment["resource_kind"] != v_kind:
                continue
            if v_trade and assignment.get("trade") != v_trade:
                continue
            aid = assignment["activity_id"]
            row = row_by_id[aid]
            if use_multi:
                peak_date = peak_info.get("peak_date")
                if peak_date and row.get("start_date") and row.get("finish_date"):
                    pd = _parse_date(peak_date)
                    cal = calendars.get(row.get("calendar_id") or default_calendar_id)
                    if pd is not None and cal is not None and cal.is_workday(pd):
                        if row["start_date"] <= peak_date <= row["finish_date"]:
                            contributors.append(aid)
            else:
                peak_day = peak_info.get("peak_day")
                if peak_day is not None and row["es"] <= peak_day - 1 < row["ef"]:
                    contributors.append(aid)
        issues.add(
            "resource_limit_exceeded",
            str(violation.get("message") or "资源峰值超过限额"),
            activities=sorted(set(contributors)),
            scope=violation.get("scope"),
            peak=violation.get("peak"),
            limit=violation.get("limit"),
            peak_day=peak_info.get("peak_day"),
            peak_date=peak_info.get("peak_date"),
        )

    # --- RCPSP 可选求解（按支持域）---
    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    rcpsp_section: dict | None = None
    if options.get("solve_rcpsp"):
        if len(distinct_calendars) > 1:
            issues.add(
                "unsupported_combination",
                "多日历与 RCPSP 联合不支持：RCPSP 只在单日历整数工作日索引上求解，"
                "多日历日期请用多日历排程（不强行组合）",
                calendar_refs=distinct_calendars,
            )
        elif not assignments or not limits:
            issues.add(
                "unsupported_combination",
                "RCPSP 须同时登记资源分配与资源限额，未提供时不假装求解",
            )
        else:
            from .rcpsp import RCPSPError, rcpsp_available, solve_rcpsp

            available, reason = rcpsp_available()
            if not available:
                issues.add(
                    "rcpsp_not_available",
                    f"OR-Tools 不可用，RCPSP 未求解（{reason}）；CPM 基线不受影响但不声称资源可行",
                )
            else:
                try:
                    solved = solve_rcpsp(activities, assignments, limits)
                except RCPSPError as exc:
                    issues.add("rcpsp_invalid_input", str(exc), original_code=exc.code)
                else:
                    rcpsp_section = {
                        "status": solved.get("status"),
                        "makespan_workdays": solved.get("makespan"),
                        "starts": solved.get("starts"),
                        "finishes": solved.get("finishes"),
                        "conflict_hint": solved.get("conflict_hint"),
                        "scope": "single_calendar_integer_workdays",
                    }
                    if solved.get("status") == "INFEASIBLE":
                        issues.add(
                            "rcpsp_infeasible",
                            "RCPSP 判定无可行排程（资源/依赖不能同时满足）",
                            conflict_hint=solved.get("conflict_hint"),
                        )
                    elif solved.get("status") == "UNKNOWN":
                        issues.add(
                            "rcpsp_unknown",
                            "RCPSP 时间上限内未判定可行性（UNKNOWN），不声称可排程",
                        )
                    elif solved.get("status") not in ("OPTIMAL", "FEASIBLE"):
                        issues.add(
                            "rcpsp_invalid_input",
                            f"RCPSP 求解器返回不可用状态: {solved.get('status')}",
                        )

    status = issues.status()
    if status != "ok":
        return _result(status)

    # =====================================================================
    # 四件套文档（仅 ok 时构建）
    # =====================================================================
    # R2.4.19：draw_data.schedule 补齐 predecessors 序列化字段
    # （graphics.schedule.network_svg 靠 "id:类型:lag" 字符串画箭头，
    # 此前 schedule_rows 无此字段 → 网络图无边）。
    _pred_str_by_id: dict[str, str] = {}
    for _wp in parsed_list:
        _parts = [
            f"{e['from_work_package_id']}:{e['type']}:{int(e['lag_days'])}"
            for e in _wp.get("predecessors") or []
        ]
        _pred_str_by_id[_wp["work_package_id"]] = ";".join(_parts)
    for _row in schedule_rows:
        _row.setdefault("predecessors", _pred_str_by_id.get(str(_row.get("id")), ""))
    # 甘特/网络用的 schedule 同形对象（与 plans/schedule.json 同形）
    schedule_doc: dict = {
        "project_duration_workdays": schedule_rows and max(r["ef"] for r in schedule_rows) or 0,
        "activities": schedule_rows,
        "critical_activities": list(critical_activities),
        "multi_calendar": bool(use_multi),
    }
    if use_multi:
        schedule_doc["project_start_date"] = project_start_date
        schedule_doc["project_finish_date"] = project_finish_date
        schedule_doc["index_calendar_id"] = default_calendar_id
        schedule_doc["index_scope"] = "project_default_calendar"
    elif project_start_date:
        schedule_doc["project_start_date"] = project_start_date
        schedule_doc["project_finish_date"] = project_finish_date

    # --- 流水：节拍矩阵、类型、步距、段时间线 ---
    def _wp_at(segment_id: str, process_id: str) -> dict | None:
        for p in parsed_list:
            if p["segment_id"] == segment_id and p["process_id"] == process_id and not p["milestone"]:
                return p
        return None

    matrix_processes = [
        pid
        for pid in process_order
        if all(_wp_at(seg, pid) is not None for seg in segment_order)
    ]
    special_ids = [
        p["work_package_id"]
        for p in parsed_list
        if not p["milestone"]
        and (p.get("flow_excluded") or (p["process_id"] and p["process_id"] not in matrix_processes))
    ]
    beats_all: list[int] = []
    per_process_beats: dict[str, list[int]] = {}
    for pid in matrix_processes:
        beats = [int(_wp_at(seg, pid)["duration_days"]) for seg in segment_order]
        per_process_beats[pid] = beats
        beats_all.extend(beats)
    if not matrix_processes or not beats_all:
        flow_type = "not_applicable"
    elif len(set(beats_all)) == 1:
        flow_type = "equal_beat"
    elif all(len(set(b)) == 1 for b in per_process_beats.values()) and all(
        b % min(beats_all) == 0 for b in beats_all
    ):
        flow_type = "multiple_beat"
    else:
        flow_type = "irregular_beat"

    def _first_segment_wp(process_id: str) -> dict | None:
        for seg in segment_order:
            wp = _wp_at(seg, process_id)
            if wp:
                return wp
        return None

    steps: list[dict] = []
    for i in range(len(matrix_processes) - 1):
        a_pid, b_pid = matrix_processes[i], matrix_processes[i + 1]
        a_wp, b_wp = _first_segment_wp(a_pid), _first_segment_wp(b_pid)
        assert a_wp and b_wp
        step = int(row_by_id[b_wp["work_package_id"]]["es"] - row_by_id[a_wp["work_package_id"]]["es"])
        steps.append(
            {
                "from_process": a_pid,
                "to_process": b_pid,
                "first_segment_id": a_wp["segment_id"] or b_wp["segment_id"],
                "step_days": step,
                "basis": "scheduled_first_segment_start_difference",
            }
        )

    processes_doc: list[dict] = []
    for pid in process_order:
        entries = []
        for seg in segment_order:
            wp = _wp_at(seg, pid)
            if wp:
                entries.append(
                    {
                        "segment_id": seg,
                        "work_package_id": wp["work_package_id"],
                        "beat_days": int(wp["duration_days"]),
                        "quantity": wp["quantity"],
                        "unit": wp["unit"],
                        "crew_trades": [m["trade"] for m in (wp["crew"] or {}).get("members", [])],
                    }
                )
        if entries:
            processes_doc.append(
                {
                    "process_id": pid,
                    "name": process_names.get(pid, pid),
                    "in_flow_matrix": pid in matrix_processes,
                    "segment_beats": entries,
                }
            )

    segments_doc: list[dict] = []
    for seg in segment_order:
        seg_wps = [p for p in parsed_list if p["segment_id"] == seg and not p["milestone"]]
        seg_wps_sorted = sorted(
            seg_wps,
            key=lambda p: (row_by_id[p["work_package_id"]]["es"], p["work_package_id"]),
        )
        timeline = [
            {
                "work_package_id": p["work_package_id"],
                "process_id": p["process_id"],
                "name": p["name"],
                "es": row_by_id[p["work_package_id"]]["es"],
                "ef": row_by_id[p["work_package_id"]]["ef"],
                "start_date": row_by_id[p["work_package_id"]].get("start_date"),
                "finish_date": row_by_id[p["work_package_id"]].get("finish_date"),
            }
            for p in seg_wps_sorted
        ]
        # 段内过程链间隙（按流程顺序，只含矩阵内过程）
        chain = [
            _wp_at(seg, pid)
            for pid in matrix_processes
            if _wp_at(seg, pid) is not None
        ]
        gaps: list[dict] = []
        for a, b in zip(chain, chain[1:]):
            gap = int(
                row_by_id[b["work_package_id"]]["es"] - row_by_id[a["work_package_id"]]["ef"]
            )
            edge = next(
                (
                    e
                    for e in b["predecessors"]
                    if e["from_work_package_id"] == a["work_package_id"]
                ),
                None,
            )
            gaps.append(
                {
                    "from_work_package_id": a["work_package_id"],
                    "to_work_package_id": b["work_package_id"],
                    "gap_days": gap,
                    "technical_gap_days": edge["technical_gap_days"] if edge else None,
                    "gap_reason": edge["gap_reason"] if edge else "",
                    "kind": "overlap" if gap < 0 else ("idle_or_technical" if gap > 0 else "continuous"),
                }
            )
        transfer_date = None
        if chain:
            last = chain[-1]
            transfer_date = row_by_id[last["work_package_id"]].get("finish_date")
        segments_doc.append(
            {
                "segment_id": seg,
                "name": segments_by_id[seg]["name"],
                "location": segments_by_id[seg]["location"],
                "timeline": timeline,
                "process_chain_gaps": gaps,
                "transfer_finish_date": transfer_date,
                "workface_release": {
                    "basis": "first_process_start_after_predecessor_finish_plus_lag",
                    "first_work_package_id": chain[0]["work_package_id"] if chain else None,
                    "first_start_date": (
                        row_by_id[chain[0]["work_package_id"]].get("start_date") if chain else None
                    ),
                },
            }
        )

    milestones_doc = [
        {
            "id": p["work_package_id"],
            "name": p["name"],
            "date": row_by_id[p["work_package_id"]].get("finish_date") or row_by_id[p["work_package_id"]].get("start_date"),
            "es": row_by_id[p["work_package_id"]]["es"],
            "deadline_date": p["deadline_date"],
            "critical": bool(row_by_id[p["work_package_id"]]["critical"]),
        }
        for p in parsed_list
        if p["milestone"]
    ]

    network_edges = sorted(
        (
            {
                "from": e["from_work_package_id"],
                "to": e["to_work_package_id"],
                "type": e["type"],
                "lag_days": e["lag_days"],
            }
            for p in parsed_list
            for e in p["predecessors"]
        ),
        key=lambda x: (x["to"], x["from"], x["type"]),
    )

    # --- 劳动力日/周/月汇总（同源于资源分配与排程）---
    daily_map: dict[tuple, dict] = {}

    def _daily_add(key_day, key_date, trade: str, quantity: float, headcount: float) -> None:
        key = (key_day, key_date, trade)
        slot = daily_map.setdefault(
            key,
            {
                "day": key_day,
                "date": key_date,
                "trade": trade,
                "quantity_person_days": 0.0,
                "headcount_per_shift": 0.0,
            },
        )
        slot["quantity_person_days"] += quantity
        slot["headcount_per_shift"] += headcount

    for assignment in assignments:
        if assignment["resource_kind"] != "labor":
            continue
        wp = wp_by_id[assignment["activity_id"]]
        members = wp["crew"]["members"]
        member = next(
            (m for m in members if m["trade"] == assignment["trade"]),
            members[0],
        )
        row = row_by_id[assignment["activity_id"]]
        if use_multi:
            cal = calendars[row["calendar_id"]]
            start_d = _parse_date(row["start_date"])
            finish_d = _parse_date(row["finish_date"])
            assert start_d and finish_d
            anchor_req = start_date
            assert anchor_req
            for d in workday_dates_between(cal, start_d, finish_d):
                _daily_add(
                    (d - anchor_req).days + 1,
                    d.isoformat(),
                    assignment["trade"],
                    float(assignment["quantity"]),
                    float(member["headcount_per_shift"]),
                )
        else:
            for day_idx in range(int(row["es"]), int(row["ef"])):
                dstr = date_resolver(day_idx) if date_resolver else None
                _daily_add(
                    day_idx + 1,
                    dstr,
                    assignment["trade"],
                    float(assignment["quantity"]),
                    float(member["headcount_per_shift"]),
                )
    daily_rows = sorted(
        daily_map.values(), key=lambda r: (r["date"] or "", r["day"], r["trade"])
    )
    for r in daily_rows:
        r["quantity_person_days"] = round(r["quantity_person_days"], 4)
        r["headcount_per_shift"] = round(r["headcount_per_shift"], 4)

    daily_totals_map: dict[tuple, float] = {}
    daily_totals_head: dict[tuple, float] = {}
    for r in daily_rows:
        key = (r["day"], r["date"])
        daily_totals_map[key] = daily_totals_map.get(key, 0.0) + float(r["quantity_person_days"])
        daily_totals_head[key] = daily_totals_head.get(key, 0.0) + float(r["headcount_per_shift"])
    daily_totals = [
        {
            "day": day,
            "date": dstr,
            "person_days": round(qty, 4),
            "headcount_per_shift": round(daily_totals_head[(day, dstr)], 4),
        }
        for (day, dstr), qty in sorted(
            daily_totals_map.items(), key=lambda kv: (kv[0][1] or "", kv[0][0])
        )
    ]

    anchor_date = _parse_date(project_start_date) if project_start_date else None

    def _week_key(row: dict) -> int:
        if row["date"] and anchor_date:
            d = _parse_date(row["date"])
            assert d
            return (d - anchor_date).days // 7 + 1
        return (int(row["day"]) - 1) // 7 + 1

    def _month_key(row: dict) -> str:
        if row["date"]:
            return row["date"][:7]
        return f"M{(int(row['day']) - 1) // 30 + 1}"

    def _aggregate(key_fn, key_name: str) -> list[dict]:
        groups: dict = {}
        for row in daily_totals:
            key = key_fn(row)
            slot = groups.setdefault(key, {"person_days": 0.0, "peak_daily": 0.0, "days": 0})
            slot["person_days"] += float(row["person_days"])
            slot["peak_daily"] = max(slot["peak_daily"], float(row["person_days"]))
            slot["days"] += 1
        out = []
        # R2.4.19：周/月汇总按数值顺序排序（旧口径 str 排序使 week 10
        # 排在 week 2 之前）。
        def _sort_key(k):
            if isinstance(k, (int, float)):
                return (0, float(k), "")
            return (1, 0.0, str(k))

        for key in sorted(groups, key=_sort_key):
            slot = groups[key]
            out.append(
                {
                    key_name: key,
                    "person_days": round(slot["person_days"], 4),
                    "peak_daily_person_days": round(slot["peak_daily"], 4),
                    "active_days": slot["days"],
                }
            )
        return out

    weekly_rows = _aggregate(_week_key, "week_index")
    monthly_rows = _aggregate(_month_key, "month")

    man_days_total = sum(
        float(p["man_days_nominal"] or 0) for p in parsed_list if not p["milestone"]
    )
    scheduled_total = sum(
        float(r["person_days"]) for r in daily_totals
    )
    by_trade: dict[str, dict] = {}
    for wp in parsed_list:
        if wp["milestone"]:
            continue
        for member in wp["crew"]["members"]:
            slot = by_trade.setdefault(
                member["trade"],
                {"man_days_nominal": 0.0, "scheduled_person_days": 0.0},
            )
            # 成员名义工日按班组构成比例分摊（单工种工作包即全额）
            total_div = wp["crew"]["person_days_per_workday"]
            share = (
                member["headcount_per_shift"] * member["shifts_per_day"] / total_div
                if total_div
                else 0
            )
            slot["man_days_nominal"] += float(wp["man_days_nominal"] or 0) * share
            slot["scheduled_person_days"] += (
                member["headcount_per_shift"]
                * member["shifts_per_day"]
                * int(wp["duration_days"])
            )
    for slot in by_trade.values():
        slot["man_days_nominal"] = round(slot["man_days_nominal"], 4)
        slot["scheduled_person_days"] = round(slot["scheduled_person_days"], 4)

    machinery_rows: list[dict] = []
    for wp in parsed_list:
        for mach in wp["machinery"]:
            scheduled_shifts = _decimal(mach["quantity"]) * Decimal(wp["duration_days"])
            entry = {
                "work_package_id": wp["work_package_id"],
                "name": mach["name"],
                "quantity": mach["quantity"],
                "unit": mach["unit"],
                "duration_days": int(wp["duration_days"]),
                "scheduled_machine_shifts": _json_number(scheduled_shifts),
                "basis": "deployed_per_workday",
            }
            if mach.get("output_per_shift") is not None and wp.get("_quantity_dec") is not None:
                entry["nominal_machine_shifts"] = _round4(
                    wp["_quantity_dec"] / _decimal(mach["output_per_shift"])  # type: ignore[arg-type]
                )
                entry["basis"] = "output_per_shift"
            machinery_rows.append(entry)

    labor_peaks = peaks.get("labor") or {}
    materials_rows: list[dict] = []
    mat_unknowns: list[dict] = []
    for wp in parsed_list:
        start_s = row_by_id[wp["work_package_id"]].get("start_date")
        for mat in wp["materials"]:
            if mat.get("arrival_date"):
                mstatus = "scheduled_on_or_before_start"
            else:
                mstatus = "arrival_unknown"
                mat_unknowns.append(
                    {
                        "id": "",
                        "text": f"工作包 {wp['work_package_id']} 材料 {mat['name']} 未登记到货日期",
                        "source": "materials",
                    }
                )
            materials_rows.append(
                {
                    **{k: v for k, v in mat.items() if not k.startswith("_")},
                    "activity_start_date": start_s,
                    "status": mstatus,
                }
            )

    all_unknowns = unknowns + mat_unknowns

    # --- 工作包文档 ---
    work_packages_out: list[dict] = []
    for wp in parsed_list:
        row = row_by_id[wp["work_package_id"]]
        crew_doc = None
        if wp.get("crew"):
            crew_doc = {
                "crew_id": wp["crew"]["crew_id"],
                "members": wp["crew"]["members"],
                "headcount_per_shift": wp["crew"]["headcount_per_shift"],
                "person_days_per_workday": wp["crew"]["person_days_per_workday"],
            }
        mach_doc = [
            {
                **{k: v for k, v in m.items() if not k.startswith("_")},
                "scheduled_machine_shifts": _json_number(
                    _decimal(m["quantity"]) * Decimal(wp["duration_days"])  # type: ignore[arg-type]
                ),
            }
            for m in wp["machinery"]
        ]
        doc_wp: dict = {
            "wbs_id": wp["work_package_id"],
            "work_package_id": wp["work_package_id"],
            "name": wp["name"],
            "discipline": wp["discipline"],
            "segment_id": wp["segment_id"],
            "location": wp["location"],
            "process_id": wp["process_id"],
            "flow_excluded": bool(wp.get("flow_excluded")),
            "boq_item_id": wp["boq_item_id"],
            "boq_code": wp["boq_code"],
            "quantity": wp["quantity"],
            "unit": wp["unit"],
            "crew": crew_doc,
            "productivity": wp["productivity"],
            "man_days_nominal": wp["man_days_nominal"],
            "duration_days": int(wp["duration_days"]),
            "nominal_duration_days": wp["nominal_duration_days"],
            "scheduled_person_days": wp.get("scheduled_person_days"),
            "rounding_slack_person_days": wp["rounding_slack_person_days"],
            "calendar_id": calendar_by_wp[wp["work_package_id"]],
            "milestone": bool(wp["milestone"]),
            "machinery": mach_doc,
            "materials": wp["materials"],
            "predecessors": [
                {
                    "id": e["from_work_package_id"],
                    "type": e["type"],
                    "lag_days": e["lag_days"],
                }
                for e in wp["predecessors"]
            ],
            "successors": [
                {"id": e["to_work_package_id"], "type": e["type"], "lag_days": e["lag_days"]}
                for e in sorted(successors[wp["work_package_id"]], key=lambda x: x["to_work_package_id"])
            ],
            "deliverable": wp["deliverable"],
            "completion_condition": wp["completion_condition"],
            "check_point": wp["check_point"],
            "schedule": {
                "es": row["es"],
                "ef": row["ef"],
                "ls": row["ls"],
                "lf": row["lf"],
                "total_float": row["total_float"],
                "free_float": row["free_float"],
                "critical": bool(row["critical"]),
                "start_date": row.get("start_date"),
                "finish_date": row.get("finish_date"),
            },
        }
        if wp.get("duration_calc"):
            doc_wp["duration_calc"] = wp["duration_calc"]
        if wp.get("duration_range_workdays"):
            doc_wp["duration_range_workdays"] = wp["duration_range_workdays"]
        if wp["deadline_date"]:
            doc_wp["deadline_date"] = wp["deadline_date"]
        work_packages_out.append(doc_wp)

    activities_out = [
        {
            "id": wp["work_package_id"],
            "name": wp["name"],
            "duration_days": int(wp["duration_days"]),
            "work_package_id": wp["work_package_id"],
            "segment_id": wp["segment_id"],
            "location": wp["location"],
            "calendar_id": calendar_by_wp[wp["work_package_id"]],
            "milestone": bool(wp["milestone"]),
            "predecessors": [
                {
                    "id": e["from_work_package_id"],
                    "type": e["type"],
                    "lag_days": e["lag_days"],
                }
                for e in wp["predecessors"]
            ],
        }
        for wp in parsed_list
    ]

    # schema 校验（生成物须过登记 schema）
    schema_problems: list[str] = []
    for doc_wp in work_packages_out:
        schema_problems.extend(
            f"work_package {doc_wp['wbs_id']}: {m}"
            for m in validate_document(doc_wp, "work_package")
        )
    for act in activities_out:
        schema_problems.extend(
            f"activity {act['id']}: {m}" for m in validate_document(act, "activity")
        )
    for assignment in assignments:
        clean = {k: v for k, v in assignment.items() if k not in ("headcount_per_shift", "shifts_per_day")}
        schema_problems.extend(
            f"assignment {assignment['assignment_id']}: {m}"
            for m in validate_document(clean, "resource_assignment")
        )
    if schema_problems:
        for problem in schema_problems[:20]:
            issues.add("invalid_work_package", f"生成物未通过 schema 校验: {problem}")
        return _result("blocked")

    common = {
        "generated_at": utc_now(),
        "case_id": _text(payload.get("case_id")),
        "title": _text(payload.get("title")),
        "status": "ok",
        "input_sha256": input_hash,
        "inputs": [{"path": input_label or "<payload>", "sha256": input_hash}],
        "assumptions": assumptions,
        "unknowns": all_unknowns,
        "issues": [i for i in issues.items if i.get("severity") != "error"],
        "limitations": [f"未实现：{name}" for name in NOT_IMPLEMENTED],
    }

    work_packages_doc = {
        **common,
        "contract": {
            "start_date": contract.get("start_date"),
            "deadline_date": contract.get("deadline_date"),
            "max_duration_workdays": max_duration,
            "project_start_date": project_start_date,
            "project_finish_date": project_finish_date,
            "project_duration_workdays": project_duration_check,
            "deadline_met": (
                None
                if (deadline_date is None or project_finish_date is None)
                else project_finish_date <= deadline_date.isoformat()
            ),
        },
        "calendars": [
            {
                "calendar_id": cid,
                "name": cal.name,
                "workweek": sorted(cal.workweek),
                "holiday_count": len(cal.holidays),
                "extra_workday_count": len(cal.extra_workdays),
            }
            for cid, cal in sorted(calendars.items())
        ],
        "default_calendar_id": default_calendar_id,
        "segments": [segments_by_id[s] for s in segment_order],
        "work_packages": work_packages_out,
        "activities": activities_out,
        "resource_assignments": [
            {k: v for k, v in a.items() if k not in ("headcount_per_shift", "shifts_per_day")}
            for a in assignments
        ],
        "resource_limits": limits,
        "critical_activities": list(critical_activities),
        "milestones": milestones_doc,
    }
    if rcpsp_section:
        work_packages_doc["rcpsp"] = rcpsp_section

    flow_doc = {
        **common,
        "flow_type": flow_type,
        "flow_type_labels": {
            "equal_beat": "等节拍流水",
            "multiple_beat": "成倍节拍流水（异节拍特例）",
            "irregular_beat": "无节奏流水（滚动对齐）",
            "not_applicable": "无可成矩阵的流水过程",
        },
        "processes": processes_doc,
        "steps": steps,
        "special_activities": [
            {
                "work_package_id": wp_id,
                "name": wp_by_id[wp_id]["name"],
                "process_id": wp_by_id[wp_id]["process_id"],
                "segment_id": wp_by_id[wp_id]["segment_id"],
                "reason": "仅出现在单个施工段的关键/唯一活动，脱离流水节拍矩阵按网络单排",
                "duration_days": int(wp_by_id[wp_id]["duration_days"]),
            }
            for wp_id in special_ids
        ],
        "segments": segments_doc,
        "schedule": schedule_doc,
        "milestones": milestones_doc,
        "deadline_check": work_packages_doc["contract"],
        "draw_data": {
            "schedule": schedule_doc,
            "network_edges": network_edges,
            "labor_daily": daily_totals,
            "note": "draw_data.schedule 与 plans/schedule.json 同形，可直接喂 graphics.schedule.gantt_svg/network_svg",
        },
    }
    if rcpsp_section:
        flow_doc["rcpsp"] = rcpsp_section

    # --- 交接表 ---
    handover_edges: list[dict] = []
    for wp in parsed_list:
        for e in wp["predecessors"]:
            pred = wp_by_id[e["from_work_package_id"]]
            pred_row = row_by_id[e["from_work_package_id"]]
            succ_row = row_by_id[wp["work_package_id"]]
            handover_edges.append(
                {
                    "from_work_package_id": e["from_work_package_id"],
                    "to_work_package_id": wp["work_package_id"],
                    "from_segment_id": pred["segment_id"],
                    "to_segment_id": wp["segment_id"],
                    "type": e["type"],
                    "lag_days": e["lag_days"],
                    "technical_gap_days": e["technical_gap_days"],
                    "gap_reason": e["gap_reason"],
                    "handover_object": pred["deliverable"] or pred["name"],
                    "completion_condition": (
                        e["handover_condition"] or pred["completion_condition"] or ""
                    ),
                    "check_point": e["check_point"] or pred["check_point"] or "",
                    "from_crew": (
                        "、".join(m["trade"] for m in pred["crew"]["members"])
                        if pred.get("crew")
                        else ""
                    ),
                    "to_crew": (
                        "、".join(m["trade"] for m in wp["crew"]["members"])
                        if wp.get("crew")
                        else ""
                    ),
                    "predecessor_finish_date": pred_row.get("finish_date"),
                    "scheduled_start_date": succ_row.get("start_date"),
                    "predecessor_ef": pred_row["ef"],
                    "successor_es": succ_row["es"],
                    "overlap_policy": e["overlap_policy"],
                    "auto_flow_link": bool(e["auto"]),
                    "signed": False,
                    "note": "排程交接时间已由网络计算；正式签认栏位保留，未签认不冒充已交接",
                }
            )
    handover_edges.sort(
        key=lambda x: (x["to_work_package_id"], x["from_work_package_id"])
    )
    segment_transfers: list[dict] = []
    for seg_doc in segments_doc:
        segment_transfers.append(
            {
                "segment_id": seg_doc["segment_id"],
                "transfer_finish_date": seg_doc["transfer_finish_date"],
                "segment_complete_work_package_id": (
                    seg_doc["timeline"][-1]["work_package_id"] if seg_doc["timeline"] else None
                ),
            }
        )
    handover_doc = {
        **common,
        "edges": handover_edges,
        "segment_transfers": segment_transfers,
    }

    labor_doc = {
        **common,
        "daily": daily_rows,
        "daily_totals": daily_totals,
        "weekly": weekly_rows,
        "monthly": monthly_rows,
        "by_trade": by_trade,
        "by_work_package": [
            {
                "work_package_id": wp["work_package_id"],
                "trade": (
                    "、".join(m["trade"] for m in wp["crew"]["members"])
                    if wp.get("crew")
                    else ""
                ),
                "man_days_nominal": wp["man_days_nominal"],
                "scheduled_person_days": wp.get("scheduled_person_days"),
                "duration_days": int(wp["duration_days"]),
                "quantity": wp["quantity"],
                "unit": wp["unit"],
            }
            for wp in parsed_list
            if not wp["milestone"]
        ],
        "machinery": machinery_rows,
        "materials": materials_rows,
        "peaks": peaks,
        "totals": {
            "man_days_nominal": round(man_days_total, 4),
            "scheduled_person_days": round(scheduled_total, 4),
            "scheduled_minus_nominal": round(scheduled_total - man_days_total, 4),
            "labor_peak": labor_peaks.get("peak"),
            "labor_peak_day": labor_peaks.get("peak_day"),
            "labor_peak_date": labor_peaks.get("peak_date"),
        },
        "resource_limits": limits,
        "resource_violations": resource.get("violations") or [],
        "aggregation_note": (
            "日序列为母本；周=自项目开始日起 7 天区块（日期口径按自然日差），"
            "月=自然月（无日期时按 30 天区块 M1/M2…）；"
            "Σ日（person_days）与资源计划 quantity_days 同源（班次>1 时为含班次的人日）"
        ),
    }

    return _result(
        "ok",
        {
            "work_packages": work_packages_doc,
            "flow": flow_doc,
            "handover": handover_doc,
            "labor": labor_doc,
        },
    )


def write_work_package_plans(
    project_dir: Path,
    payload: dict,
    *,
    input_path: Path | None = None,
) -> dict:
    """在项目目录内编译并原子写入四件套；非 ok 删除旧产物并抛错。

    ``input_path`` 若给出，仅用于计算文件哈希并记录其文件名
    （不记录绝对路径）。返回编译结果（status=="ok"）。
    """
    root = project_dir.expanduser().resolve()
    input_sha: str | None = None
    input_label: str | None = None
    if input_path is not None:
        input_sha = _file_sha256(Path(input_path))
        input_label = Path(input_path).name
    result = compile_work_package_plan(
        payload, input_sha256=input_sha, input_label=input_label
    )
    with ProjectLock(root, purpose="work-packages"):
        state = load_state(root)
        outputs = {
            "analysis/work-packages.json": result.get("work_packages"),
            "plans/flow.json": result.get("flow"),
            "plans/handover.json": result.get("handover"),
            "plans/labor.json": result.get("labor"),
        }
        if result["status"] != "ok":
            for rel in OUTPUT_FILES:
                stale = root / rel
                if stale.is_file():
                    stale.unlink()
            raise WorkPackageError(
                str(result["status"]),
                "工作包编译未通过（"
                + "；".join(
                    str(i.get("message") or i.get("code"))
                    for i in result.get("issues", [])
                    if i.get("severity") == "error"
                )[:500]
                + "），已删除旧四件套且不写半套结果",
                {
                    "status": result["status"],
                    "issues": result.get("issues", []),
                    "case_id": result.get("case_id"),
                },
            )
        for rel, doc in outputs.items():
            assert doc is not None
            atomic_write_json(root / rel, doc)
        stage = state.setdefault("stages", {}).setdefault(
            "planning",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        stage["artifacts"] = [
            {"artifact_id": "work-packages", "path": "analysis/work-packages.json"},
            {"artifact_id": "flow", "path": "plans/flow.json"},
            {"artifact_id": "handover", "path": "plans/handover.json"},
            {"artifact_id": "labor", "path": "plans/labor.json"},
        ]
        save_state(root, state)
    return result
