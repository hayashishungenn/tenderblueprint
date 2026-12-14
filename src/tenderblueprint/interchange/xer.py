"""Primavera XER 最小交换切片。

只支持本项目内部结构与 XER 文本的子集互转（Python API，无新增 CLI）：

- 表：PROJECT、CALENDAR（默认 5x8）、TASK、TASKPRED、RSRC、TASKRSRC
- 活动：task_id/task_code/task_name/target_drtn_hr_cnt
- 依赖：pred_task_id/pred_type（PR_FS/PR_SS/PR_FF/PR_SF）/lag_hr_cnt
- 资源：rsrc_id/rsrc_name/rsrc_kind/unit_name；分配 target_qty_per_hr

口径与边界（未实现即显式报错，不承诺商业格式互通）：

- 1 工作日 = 8 小时；工期与时距只支持整数工作日（小时数必须为 8 的整数倍）；
- 依赖只支持 FS/SS/FF/SF；完整 XER 表、日历例外、WBS、成本、实际日期
  及 .mpp 等均不在本切片内；
- 编码策略：XER 为制表符分隔的纯文本，导出固定 UTF-8（无 BOM）、
  ``\\n`` 换行；字段值含 tab/CR/LF 即拒绝导出（不做转义），导入时
  字段数不符同样显式拒绝；
- 未以 Primavera P6 打开验证，验证边界见 docs/adr/0038-xer-minimal-interchange.md。
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..schema import validate_document

HOURS_PER_WORKDAY = 8
WEEK_HOURS = 40

SUPPORTED_TABLES = ("PROJECT", "CALENDAR", "TASK", "TASKPRED", "RSRC", "TASKRSRC")

PROJECT_FIELDS = ("proj_id", "proj_short_name")
CALENDAR_FIELDS = ("clndr_id", "clndr_name", "day_hr_cnt", "week_hr_cnt")
TASK_FIELDS = ("task_id", "task_code", "task_name", "target_drtn_hr_cnt")
TASKPRED_FIELDS = ("task_id", "pred_task_id", "pred_type", "lag_hr_cnt")
RSRC_FIELDS = ("rsrc_id", "rsrc_name", "rsrc_kind", "unit_name")
TASKRSRC_FIELDS = ("task_id", "rsrc_id", "target_qty_per_hr")

TABLE_FIELDS: dict[str, tuple[str, ...]] = {
    "PROJECT": PROJECT_FIELDS,
    "CALENDAR": CALENDAR_FIELDS,
    "TASK": TASK_FIELDS,
    "TASKPRED": TASKPRED_FIELDS,
    "RSRC": RSRC_FIELDS,
    "TASKRSRC": TASKRSRC_FIELDS,
}

DEPENDENCY_TYPE_MAP: dict[str, str] = {
    "FS": "PR_FS",
    "SS": "PR_SS",
    "FF": "PR_FF",
    "SF": "PR_SF",
}
_REVERSE_DEPENDENCY_TYPE = {code: name for name, code in DEPENDENCY_TYPE_MAP.items()}

RESOURCE_KINDS = ("labor", "equipment", "material", "management")

DEFAULT_PROJECT_NAME = "TenderBlueprint 项目"
DEFAULT_CALENDAR_NAME = "TenderBlueprint Default Calendar (5x8)"

# 导出时出现非空值即拒绝的内部字段（不在支持域内，与 MSPDI 切片一致）。
UNSUPPORTED_ACTIVITY_FIELDS = (
    "calendar_id",
    "work_package_id",
    "constraints",
    "source_assumptions",
)
UNSUPPORTED_ASSIGNMENT_FIELDS = (
    "start_day",
    "end_day",
    "efficiency",
    "efficiency_unit",
    "source",
    "assumption_note",
)

_ACTIVITY_EXPORT_FIELDS = frozenset(
    {"id", "name", "duration_days", "milestone", "predecessors"}
    | set(UNSUPPORTED_ACTIVITY_FIELDS)
)
_ASSIGNMENT_EXPORT_FIELDS = frozenset(
    {
        "assignment_id",
        "activity_id",
        "resource_kind",
        "trade",
        "quantity",
        "unit",
    }
    | set(UNSUPPORTED_ASSIGNMENT_FIELDS)
)

_FORBIDDEN_FIELD_CHARS = ("\t", "\n", "\r")


class XERError(RuntimeError):
    """XER 导出/导入输入无效或超出支持域。code 稳定，便于测试断言。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _invalid(message: str, details: dict | None = None) -> XERError:
    return XERError("invalid_xer", message, details)


def _truthy(value: object) -> bool:
    # 0/0.0 是合法偏移/数量，不能当空值（``0 in (..., False)`` 为真）
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return value != ""
    if isinstance(value, (list, dict, set, tuple)):
        return len(value) > 0
    return True


def _check_field_value(value: object, label: str) -> str:
    """字段值必须为字符串且不含 tab/CR/LF（XER 制表符分隔，不做转义）。"""
    if not isinstance(value, str):
        raise XERError("invalid_xer", f"{label} 必须为字符串: {value!r}")
    if any(char in value for char in _FORBIDDEN_FIELD_CHARS):
        raise _invalid(
            f"{label} 含 tab/换行字符，XER 最小切片拒绝导出（不做转义）: {value!r}",
            {"value": value},
        )
    return value


def _reject_unsupported_fields(
    item: dict, allowed: frozenset, unsupported: tuple[str, ...], label: str
) -> None:
    present = sorted(
        key for key, value in item.items() if key not in allowed and _truthy(value)
    )
    named = sorted(key for key in unsupported if _truthy(item.get(key)))
    bad = sorted(set(present) | set(named))
    if bad:
        raise XERError(
            "unsupported_field",
            f"{label} 含 XER 最小切片不支持的字段: {', '.join(bad)}",
            {"fields": bad},
        )


def _format_quantity(quantity: float) -> str:
    value = float(quantity)
    return str(int(value)) if value.is_integer() else str(value)


def _parse_int_field(text: str, label: str) -> int:
    stripped = text.strip()
    if not stripped:
        raise _invalid(f"{label} 缺失或为空", {"value": text})
    try:
        return int(stripped)
    except ValueError as exc:
        raise _invalid(f"{label} 必须为整数: {text!r}", {"value": text}) from exc


def _parse_quantity(text: str, label: str) -> int | float:
    stripped = text.strip()
    if not stripped:
        raise _invalid(f"{label} 缺失或为空", {"value": text})
    try:
        value = float(stripped)
    except ValueError as exc:
        raise _invalid(f"{label} 必须为数值: {text!r}", {"value": text}) from exc
    # R3.3：拒绝 NaN/Inf（float("nan") 可绕过 <0 检查污染下游）。
    if not math.isfinite(value):
        raise _invalid(f"{label} 必须为有限数值: {text!r}", {"value": text})
    if value < 0:
        raise _invalid(f"{label} 不能为负: {value}", {"quantity": value})
    return int(value) if value.is_integer() else value


def _hours_to_days(hours: int, label: str) -> int:
    if hours % HOURS_PER_WORKDAY != 0:
        raise _invalid(
            f"{label} 不是整数工作日（1 工作日 = {HOURS_PER_WORKDAY} 小时）: {hours} 小时",
            {"hours": hours},
        )
    return hours // HOURS_PER_WORKDAY


# ---------------------------------------------------------------------------
# 导出：内部结构 -> XER 文本
# ---------------------------------------------------------------------------


def _validate_export_activities(activities: list[dict]) -> None:
    seen: set[str] = set()
    for index, item in enumerate(activities):
        if not isinstance(item, dict):
            raise XERError("invalid_activity", f"activities[{index}] 必须为对象")
        _reject_unsupported_fields(
            item,
            _ACTIVITY_EXPORT_FIELDS,
            UNSUPPORTED_ACTIVITY_FIELDS,
            f"活动 {item.get('id')}",
        )
        activity_id = item.get("id")
        if not isinstance(activity_id, str) or not activity_id.strip():
            raise XERError(
                "invalid_activity_id", f"activities[{index}] 的 id 不能为空"
            )
        _check_field_value(activity_id, f"activities[{index}] 的 id")
        if activity_id in seen:
            raise XERError(
                "duplicate_activity_id", f"活动 ID 重复: {activity_id}"
            )
        seen.add(activity_id)
        duration = item.get("duration_days")
        if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
            raise XERError(
                "invalid_duration",
                f"活动 {activity_id} 工期必须为非负整数工作日: {duration!r}",
            )
        if item.get("name") is not None:
            if not isinstance(item.get("name"), str):
                raise XERError(
                    "invalid_activity", f"活动 {activity_id} 的 name 必须为字符串"
                )
            _check_field_value(item["name"], f"活动 {activity_id} 的 name")
        if item.get("milestone") and duration != 0:
            raise XERError(
                "invalid_milestone", f"里程碑工期必须为 0: {activity_id}"
            )
        for dep in item.get("predecessors") or []:
            if not isinstance(dep, dict) or dep.get("id") is None:
                raise XERError(
                    "invalid_dependency", f"活动 {activity_id} 依赖缺 id"
                )
            _check_field_value(str(dep["id"]), f"活动 {activity_id} 的前置 id")
            dep_type = dep.get("type") or "FS"
            if dep_type not in DEPENDENCY_TYPE_MAP:
                raise XERError(
                    "unsupported_dependency_type",
                    f"活动 {activity_id} 依赖类型不受支持（只支持 FS/SS/FF/SF）: {dep_type!r}",
                    {"type": str(dep_type)},
                )
            lag = dep.get("lag_days", 0)
            if not isinstance(lag, int) or isinstance(lag, bool):
                raise XERError(
                    "invalid_lag",
                    f"活动 {activity_id} 时距必须为整数工作日: {lag!r}",
                )
    for item in activities:
        for dep in item.get("predecessors") or []:
            if str(dep.get("id")) not in seen:
                raise XERError(
                    "unknown_predecessor",
                    f"活动 {item.get('id')} 的前置活动不存在: {dep.get('id')}",
                    {
                        "activity_id": item.get("id"),
                        "predecessor_id": str(dep.get("id")),
                    },
                )


def _resource_keys(assignments: list[dict]) -> list[tuple[str, str, str]]:
    keys: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in assignments:
        key = (
            str(item.get("resource_kind") or "labor"),
            str(item.get("trade") or ""),
            str(item.get("unit") or ""),
        )
        if key not in seen:
            seen.add(key)
            keys.append(key)
    return keys


def _validate_export_assignments(
    assignments: list[dict], activity_ids: set[str]
) -> None:
    for index, item in enumerate(assignments):
        if not isinstance(item, dict):
            raise XERError("invalid_assignment", f"assignments[{index}] 必须为对象")
        _reject_unsupported_fields(
            item,
            _ASSIGNMENT_EXPORT_FIELDS,
            UNSUPPORTED_ASSIGNMENT_FIELDS,
            f"分配 {item.get('assignment_id')}",
        )
        assignment_id = item.get("assignment_id")
        if not isinstance(assignment_id, str) or not assignment_id.strip():
            raise XERError(
                "invalid_assignment_id",
                f"assignments[{index}] 的 assignment_id 不能为空",
            )
        activity_id = item.get("activity_id")
        if not isinstance(activity_id, str) or activity_id not in activity_ids:
            raise XERError(
                "unknown_activity",
                f"分配 {assignment_id} 引用了不存在的活动: {activity_id!r}",
                {"assignment_id": assignment_id, "activity_id": activity_id},
            )
        kind = item.get("resource_kind")
        if kind not in RESOURCE_KINDS:
            raise XERError(
                "unsupported_resource_kind",
                f"分配 {assignment_id} 资源种类不受支持: {kind!r}",
                {"resource_kind": kind},
            )
        quantity = item.get("quantity")
        if (
            not isinstance(quantity, (int, float))
            or isinstance(quantity, bool)
            or not math.isfinite(float(quantity))
            or float(quantity) < 0
        ):
            raise XERError(
                "invalid_quantity",
                f"分配 {assignment_id} 数量必须为非负有限数值: {quantity!r}",
            )
        for field in ("trade", "unit"):
            value = item.get(field)
            if value is not None:
                _check_field_value(str(value), f"分配 {assignment_id} 的 {field}")


def activities_to_xer(
    activities: list[dict],
    assignments: list[dict] | None = None,
    *,
    project_name: str = DEFAULT_PROJECT_NAME,
) -> str:
    """内部活动/分配导出为 XER 最小子集文本（PROJECT/CALENDAR/TASK/TASKPRED/RSRC/TASKRSRC）。"""
    assignments = list(assignments or [])
    if not activities:
        raise XERError("empty_network", "活动列表为空")
    _check_field_value(project_name, "项目名")
    _validate_export_activities(activities)
    activity_ids = {str(item["id"]) for item in activities}
    _validate_export_assignments(assignments, activity_ids)

    task_id_by_code: dict[str, int] = {
        str(item["id"]): index + 1 for index, item in enumerate(activities)
    }

    lines: list[str] = []

    lines.append("%T\tPROJECT")
    lines.append("%F\t" + "\t".join(PROJECT_FIELDS))
    lines.append(f"%R\t1\t{project_name}")

    lines.append("%T\tCALENDAR")
    lines.append("%F\t" + "\t".join(CALENDAR_FIELDS))
    lines.append(
        f"%R\t1\t{DEFAULT_CALENDAR_NAME}\t{HOURS_PER_WORKDAY}\t{WEEK_HOURS}"
    )

    lines.append("%T\tTASK")
    lines.append("%F\t" + "\t".join(TASK_FIELDS))
    for item in activities:
        task_id = task_id_by_code[str(item["id"])]
        name = item.get("name") or item["id"]
        hours = int(item["duration_days"]) * HOURS_PER_WORKDAY
        lines.append(f"%R\t{task_id}\t{item['id']}\t{name}\t{hours}")

    lines.append("%T\tTASKPRED")
    lines.append("%F\t" + "\t".join(TASKPRED_FIELDS))
    for item in activities:
        task_id = task_id_by_code[str(item["id"])]
        for dep in item.get("predecessors") or []:
            pred_id = task_id_by_code[str(dep["id"])]
            pred_type = DEPENDENCY_TYPE_MAP[dep.get("type") or "FS"]
            lag_hours = int(dep.get("lag_days", 0)) * HOURS_PER_WORKDAY
            lines.append(f"%R\t{task_id}\t{pred_id}\t{pred_type}\t{lag_hours}")

    resource_keys = _resource_keys(assignments)
    rsrc_id_by_key: dict[tuple[str, str, str], int] = {
        key: index + 1 for index, key in enumerate(resource_keys)
    }
    lines.append("%T\tRSRC")
    lines.append("%F\t" + "\t".join(RSRC_FIELDS))
    for kind, trade, unit in resource_keys:
        rsrc_id = rsrc_id_by_key[(kind, trade, unit)]
        lines.append(f"%R\t{rsrc_id}\t{trade or kind}\t{kind}\t{unit}")

    lines.append("%T\tTASKRSRC")
    lines.append("%F\t" + "\t".join(TASKRSRC_FIELDS))
    for item in assignments:
        key = (
            str(item.get("resource_kind") or "labor"),
            str(item.get("trade") or ""),
            str(item.get("unit") or ""),
        )
        lines.append(
            f"%R\t{task_id_by_code[str(item['activity_id'])]}\t"
            f"{rsrc_id_by_key[key]}\t{_format_quantity(item['quantity'])}"
        )

    lines.append("%E")
    return "\n".join(lines) + "\n"


def _project_items(root: Path, filename: str) -> list[dict]:
    path = root / "data" / filename
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise XERError(
            "invalid_json", f"{filename} 解析失败: {exc}"
        ) from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return data if isinstance(data, list) else []


def _validate_project_data(activities: list[dict], assignments: list[dict]) -> None:
    errors: list[dict] = []
    for index, item in enumerate(activities):
        for message in validate_document(item, "activity"):
            errors.append({"path": f"activities.json[{index}]", "message": message})
    for index, item in enumerate(assignments):
        for message in validate_document(item, "resource_assignment"):
            errors.append(
                {"path": f"resource_assignments.json[{index}]", "message": message}
            )
    if errors:
        raise XERError(
            "invalid_project_data", "项目数据未通过 schema 校验", {"errors": errors}
        )


def _resolve_source(
    source: object,
) -> tuple[list[dict], list[dict], str]:
    """解析 export_xer 的第一参数：项目目录 / 数据字典 / (activities, assignments) 元组 / 活动列表。"""
    if isinstance(source, (str, os.PathLike)):
        root = Path(source).expanduser().resolve()
        if not root.is_dir():
            raise XERError(
                "invalid_project_data", f"项目目录不存在或不是目录: {root}"
            )
        activities = _project_items(root, "activities.json")
        assignments = _project_items(root, "resource_assignments.json")
        _validate_project_data(activities, assignments)
        return activities, assignments, DEFAULT_PROJECT_NAME
    if isinstance(source, Mapping):
        mapping = dict(source)
        activities = mapping.get("activities")
        if activities is None:
            raise XERError(
                "invalid_project_data", "数据字典缺少 activities 列表"
            )
        assignments = (
            mapping.get("assignments")
            or mapping.get("resource_assignments")
            or []
        )
        project_name = str(
            mapping.get("project_name")
            or mapping.get("name")
            or DEFAULT_PROJECT_NAME
        )
        return list(activities), list(assignments), project_name
    if isinstance(source, (list, tuple)):
        items = list(source)
        if (
            len(items) == 2
            and isinstance(items[0], (list, tuple))
            and isinstance(items[1], (list, tuple))
        ):
            return list(items[0]), list(items[1]), DEFAULT_PROJECT_NAME
        return items, [], DEFAULT_PROJECT_NAME
    raise XERError(
        "invalid_project_data",
        f"不支持的 export_xer 数据来源类型: {type(source).__name__}",
    )


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def export_xer(
    project_dir_or_data: object,
    output_path: str | os.PathLike,
    *,
    project_name: str | None = None,
) -> Path:
    """导出 XER 最小子集到 output_path（原子写）；输入不做修改。

    project_dir_or_data 可为：
    - 项目目录路径（读取 data/activities.json 与 data/resource_assignments.json，
      经 schema 校验）；
    - 数据字典 {"activities": [...], "assignments"|"resource_assignments": [...],
      "project_name": 可选}；
    - (activities, assignments) 元组，或仅 activities 列表（无分配）。
    """
    activities, assignments, resolved_name = _resolve_source(project_dir_or_data)
    text = activities_to_xer(
        activities,
        assignments,
        project_name=project_name or resolved_name,
    )
    target = Path(output_path).expanduser()
    _atomic_write_text(target, text)
    return target


# ---------------------------------------------------------------------------
# 导入：XER 文本 -> 内部结构（仅本切片导出的最小子集）
# ---------------------------------------------------------------------------


def _parse_tables(text: str) -> dict[str, tuple[list[str], list[list[str]]]]:
    tables: dict[str, tuple[list[str], list[list[str]]]] = {}
    current_table: str | None = None
    current_fields: list[str] | None = None
    ended = False
    for line_number, line in enumerate(text.splitlines(), start=1):
        if ended:
            if line.strip():
                raise _invalid(f"第 {line_number} 行在 %E 结束后仍有内容")
            continue
        if not line.strip():
            continue
        if line == "%E" or line.startswith("%E\t"):
            ended = True
            continue
        if line.startswith("%T\t"):
            table_name = line[3:].strip()
            if table_name not in TABLE_FIELDS:
                raise _invalid(
                    f"第 {line_number} 行未知表（不在最小子集内）: {table_name!r}",
                    {"table": table_name},
                )
            if table_name in tables:
                raise _invalid(f"表重复定义: {table_name}", {"table": table_name})
            current_table = table_name
            current_fields = None
            tables[table_name] = ([], [])
            continue
        if line.startswith("%F\t"):
            if current_table is None:
                raise _invalid(f"第 {line_number} 行 %F 不在任何表内")
            if current_fields is not None:
                raise _invalid(
                    f"表 {current_table} 重复定义 %F 字段行",
                    {"table": current_table},
                )
            fields = line[3:].split("\t")
            supported = TABLE_FIELDS[current_table]
            unknown = [name for name in fields if name not in supported]
            if unknown:
                raise _invalid(
                    f"表 {current_table} 含未知字段: {', '.join(unknown)}",
                    {"table": current_table, "fields": unknown},
                )
            if len(set(fields)) != len(fields):
                raise _invalid(
                    f"表 {current_table} 字段重复: {fields}",
                    {"table": current_table, "fields": fields},
                )
            missing = [name for name in supported if name not in fields]
            if missing:
                raise _invalid(
                    f"表 {current_table} 缺少必填字段: {', '.join(missing)}",
                    {"table": current_table, "fields": missing},
                )
            current_fields = fields
            tables[current_table] = (fields, tables[current_table][1])
            continue
        if line.startswith("%R\t"):
            if current_table is None or current_fields is None:
                raise _invalid(f"第 {line_number} 行 %R 不在表字段行之后")
            record = line[3:].split("\t")
            if len(record) != len(current_fields):
                raise _invalid(
                    f"表 {current_table} 记录字段数不符: "
                    f"期望 {len(current_fields)}，实际 {len(record)}",
                    {
                        "table": current_table,
                        "expected": len(current_fields),
                        "actual": len(record),
                    },
                )
            tables[current_table][1].append(record)
            continue
        raise _invalid(f"第 {line_number} 行无法识别: {line!r}")
    if not ended:
        raise _invalid("缺少结束标记 %E")
    return tables


def _rows(
    tables: dict[str, tuple[list[str], list[list[str]]]], table: str
) -> list[dict[str, str]]:
    if table not in tables:
        return []
    fields, records = tables[table]
    return [dict(zip(fields, record)) for record in records]


def xer_to_internal(source: str | bytes) -> dict:
    """解析 XER 最小子集文本，返回 {"activities": [...], "assignments": [...], "resources": [...]}。

    assignment_id 在 TASKRSRC 中没有字符串位置，导入时按行序重生成为
    ``xer-<n>``，原始字符串 ID 不保留（见 ADR-0038）。
    """
    if isinstance(source, (bytes, bytearray)):
        try:
            text = bytes(source).decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise _invalid(f"XER 输入不是 UTF-8 文本: {exc}") from exc
    elif isinstance(source, str):
        text = source[1:] if source.startswith("\ufeff") else source
    else:
        raise _invalid(f"XER 输入必须为文本或字节: {type(source).__name__}")
    tables = _parse_tables(text)

    if "TASK" not in tables:
        raise _invalid("缺少 TASK 表", {"table": "TASK"})
    if "TASKPRED" not in tables:
        raise _invalid("缺少 TASKPRED 表", {"table": "TASKPRED"})

    # TASK 子集没有日历引用，无法从异制日历中确定各活动的工期和时距。
    for calendar in _rows(tables, "CALENDAR"):
        raw_hours = calendar["day_hr_cnt"].strip()
        try:
            hours_per_day = Decimal(raw_hours)
        except InvalidOperation as exc:
            raise _invalid("CALENDAR.day_hr_cnt 必须为数值") from exc
        if not hours_per_day.is_finite() or "_" in raw_hours or hours_per_day != HOURS_PER_WORKDAY:
            raise _invalid(
                f"CALENDAR.day_hr_cnt 仅支持 {HOURS_PER_WORKDAY} 小时，实际为 {raw_hours}",
                {"clndr_id": calendar["clndr_id"], "day_hr_cnt": raw_hours},
            )

    task_rows = _rows(tables, "TASK")
    if not task_rows:
        raise _invalid("TASK 表没有记录", {"table": "TASK"})

    code_by_task_id: dict[int, str] = {}
    seen_codes: set[str] = set()
    activities: list[dict] = []
    for row in task_rows:
        task_id = _parse_int_field(row["task_id"], "TASK.task_id")
        if task_id in code_by_task_id:
            raise _invalid(
                f"TASK.task_id 重复: {task_id}", {"task_id": task_id}
            )
        task_code = row["task_code"]
        if not task_code.strip():
            raise _invalid("TASK.task_code 不能为空", {"task_id": task_id})
        if task_code in seen_codes:
            raise _invalid(
                f"TASK.task_code 重复: {task_code!r}", {"task_code": task_code}
            )
        seen_codes.add(task_code)
        code_by_task_id[task_id] = task_code
        hours = _parse_int_field(
            row["target_drtn_hr_cnt"], f"任务 {task_code} 的 target_drtn_hr_cnt"
        )
        if hours < 0:
            raise _invalid(
                f"任务 {task_code} 工期不能为负: {hours} 小时",
                {"task_code": task_code, "hours": hours},
            )
        duration_days = _hours_to_days(hours, f"任务 {task_code} 工期")
        activities.append(
            {
                "id": task_code,
                "name": row["task_name"] or task_code,
                "duration_days": duration_days,
            }
        )
    activity_by_id = {item["id"]: item for item in activities}

    seen_deps: set[tuple[int, int, str]] = set()
    for row in _rows(tables, "TASKPRED"):
        task_id = _parse_int_field(row["task_id"], "TASKPRED.task_id")
        pred_task_id = _parse_int_field(
            row["pred_task_id"], "TASKPRED.pred_task_id"
        )
        if task_id not in code_by_task_id:
            raise _invalid(
                f"TASKPRED.task_id 不存在: {task_id}", {"task_id": task_id}
            )
        if pred_task_id not in code_by_task_id:
            raise _invalid(
                f"TASKPRED.pred_task_id 不存在（悬空前置）: {pred_task_id}",
                {"pred_task_id": pred_task_id},
            )
        if pred_task_id == task_id:
            raise _invalid(
                f"活动不能依赖自身: {code_by_task_id[task_id]}"
            )
        pred_type_xer = row["pred_type"].strip()
        if pred_type_xer not in _REVERSE_DEPENDENCY_TYPE:
            raise _invalid(
                f"TASKPRED.pred_type 不受支持（只支持 PR_FS/PR_SS/PR_FF/PR_SF）: {pred_type_xer!r}",
                {"pred_type": pred_type_xer},
            )
        key = (task_id, pred_task_id, pred_type_xer)
        if key in seen_deps:
            raise _invalid(
                f"TASKPRED 存在重复前置关系: {code_by_task_id[task_id]} <- "
                f"{code_by_task_id[pred_task_id]} {pred_type_xer}"
            )
        seen_deps.add(key)
        lag_hours = _parse_int_field(
            row["lag_hr_cnt"],
            f"任务 {code_by_task_id[task_id]} 的 lag_hr_cnt",
        )
        lag_days = _hours_to_days(
            lag_hours, f"任务 {code_by_task_id[task_id]} 时距"
        )
        activity_by_id[code_by_task_id[task_id]].setdefault(
            "predecessors", []
        ).append(
            {
                "id": code_by_task_id[pred_task_id],
                "type": _REVERSE_DEPENDENCY_TYPE[pred_type_xer],
                "lag_days": lag_days,
            }
        )

    resources: list[dict] = []
    resource_by_id: dict[int, dict] = {}
    for row in _rows(tables, "RSRC"):
        rsrc_id = _parse_int_field(row["rsrc_id"], "RSRC.rsrc_id")
        if rsrc_id in resource_by_id:
            raise _invalid(f"RSRC.rsrc_id 重复: {rsrc_id}", {"rsrc_id": rsrc_id})
        kind = row["rsrc_kind"].strip()
        if kind not in RESOURCE_KINDS:
            raise _invalid(
                f"RSRC {rsrc_id} 资源种类不受支持: {kind!r}",
                {"rsrc_id": rsrc_id, "resource_kind": kind},
            )
        record: dict = {
            "rsrc_id": rsrc_id,
            "resource_kind": kind,
            "trade": row["rsrc_name"],
        }
        if row["unit_name"]:
            record["unit"] = row["unit_name"]
        resource_by_id[rsrc_id] = record
        resources.append(record)

    assignments: list[dict] = []
    for index, row in enumerate(_rows(tables, "TASKRSRC"), start=1):
        task_id = _parse_int_field(row["task_id"], "TASKRSRC.task_id")
        if task_id not in code_by_task_id:
            raise _invalid(
                f"TASKRSRC.task_id 不存在: {task_id}", {"task_id": task_id}
            )
        rsrc_id = _parse_int_field(row["rsrc_id"], "TASKRSRC.rsrc_id")
        if rsrc_id not in resource_by_id:
            raise _invalid(
                f"TASKRSRC.rsrc_id 不存在: {rsrc_id}", {"rsrc_id": rsrc_id}
            )
        quantity = _parse_quantity(
            row["target_qty_per_hr"], f"TASKRSRC 第 {index} 行 target_qty_per_hr"
        )
        resource = resource_by_id[rsrc_id]
        assignment: dict = {
            "assignment_id": f"xer-{index}",
            "activity_id": code_by_task_id[task_id],
            "resource_kind": resource["resource_kind"],
            "trade": resource["trade"],
            "quantity": quantity,
        }
        if resource.get("unit"):
            assignment["unit"] = resource["unit"]
        assignments.append(assignment)

    return {
        "activities": activities,
        "assignments": assignments,
        "resources": resources,
    }


def import_xer(path: str | os.PathLike) -> dict:
    """读取 XER 文件并解析为内部结构（仅本切片导出的最小子集）。"""
    target = Path(path).expanduser()
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise _invalid(f"无法读取 XER 文件 {target}: {exc}") from exc
    return xer_to_internal(raw)
