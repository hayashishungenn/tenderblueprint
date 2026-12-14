"""MSPDI（Microsoft Project XML）最小交换切片。

只支持本项目内部结构与 MSPDI 的子集互转：

- 活动：UID/Name/Duration/Milestone/PredecessorLink（Type、LinkLag）
- 资源：由资源分配的 (resource_kind, trade) 派生，种类与单位编码在 Notes 中保留往返
- 分配：TaskUID/ResourceUID/Units

明确边界（未实现即显式报错，不承诺商业格式互通）：

- 依赖只支持 FS/SS/FF/SF，时距与工期只支持整数工作日（1 工作日 = 8 小时 = 480 分钟）
- 不支持日历、实际日期、基线、约束、Start/Finish 日期、成本与工时细分字段
- 不支持 .mpp（二进制商业格式）、P6 XER、DWG 等任何其他格式

LinkLag 单位为十分之一分钟（Microsoft Learn LinkLag 元素页原文：
"The amount of lag in tenths of a minute."），1 工作日 = 480 分钟 = 4800
（十分之一分钟）；LagFormat=7 表示“天”（LagFormat 元素页只说明它是
LinkLag 的格式、未给枚举表，交叉验证见常量注释）。Type 数值码按 MSPDI
字段约定写入；未以真实 MS Project 打开复验，验证边界见
docs/adr/0027-mspdi-interchange.md。
"""

from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from ..schema import validate_document

MSPDI_NAMESPACE = "http://schemas.microsoft.com/project"

WORK_MINUTES_PER_DAY = 480

# MSPDI LinkLag 的单位是十分之一分钟：Microsoft Learn LinkLag 元素页原文
# "The amount of lag in tenths of a minute."
# （https://learn.microsoft.com/en-us/office-project/xml-data-interchange/linklag-element?view=project-client-2016，
# 官方源码仓：https://github.com/MicrosoftDocs/office-developer-msproject-xml-docs/blob/main/project-xml-data-interchange/linklag-element.md）。
# 故 1 工作日 = 480 分钟 = 4800（十分之一分钟）。交叉验证：MPXJ 的
# MSPDIWriter 以 10.0 * 分钟数写入 LinkLag
# （https://github.com/joniles/mpxj 源码 MSPDIWriter 第 1948 行一带）。
LINKLAG_TENTHS_PER_DAY = WORK_MINUTES_PER_DAY * 10  # 4800

# LagFormat 表示 LinkLag 的时间格式：Microsoft LagFormat 元素页只说明
# "The format for the amount of lag specified in LinkLag."，未给出数值枚举表。
# 交叉验证 MPXJ DatatypeConverter（第 1384-1388 行一带）将 TimeUnit.DAYS
# 映射为 7，故导出 LagFormat=7 表示“天”、LinkLag 按十分之一分钟写入，
# 两者自洽；现有 7 的含义正确，无需修正。
LAG_FORMAT_DAYS = 7

SUPPORTED_DEPENDENCY_TYPES = ("FS", "SS", "FF", "SF")

# MSPDI PredecessorLink/Type 数值码：0=FF，1=FS，2=SF，3=SS。
# 裁决记录（Phase 11，见 docs/adr/0049-native-editable-formats.md）：
# 原实现写为 SS=2、SF=3，与以下两路证据冲突，本批已修正为 SF=2、SS=3：
# 1) MPXJ（github.com/joniles/mpxj）的 RelationType 枚举数值码
#    （FF=0、FS=1、SF=2、SS=3），该库按 MSPDI 规范读写 Type 字段；
# 2) kindoflost/mspdi（MIT，github.com/kindoflost/mspdi）的依赖类型映射
#    同样为 SF=2、SS=3（仅复用设计与取值语义，不引入其运行时代码）。
# 兼容影响：以旧映射导出的文件，其 SS/SF 关系在真实 MS Project 中会被
# 读反（SS 读成 SF、SF 读成 SS）；FS/FF 码未变不受影响。本模块自往返
# （写方读方共用同一映射）不受影响，外部互通以新码为准。
# 边界：真实 MS Project 打开复验仍为 pending（target_software_verification），
# 本裁决只保证与上述公开实现一致，不宣称目标软件互通已验证。
DEPENDENCY_TYPE_CODES: dict[str, int] = {"FF": 0, "FS": 1, "SF": 2, "SS": 3}
_CODE_TO_DEPENDENCY_TYPE = {code: name for name, code in DEPENDENCY_TYPE_CODES.items()}

RESOURCE_KINDS = ("labor", "equipment", "material", "management")

# 导出时出现非空值即拒绝的内部字段（不在支持域内）。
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

# 导入时出现带内容的即拒绝的 MSPDI 元素（不在支持域内）。
UNSUPPORTED_IMPORT_ELEMENTS = (
    "Calendars",
    "Calendar",
    "ActualStart",
    "ActualFinish",
    "BaselineStart",
    "BaselineFinish",
    "Constraint",
    "Deadline",
    "Start",
    "Finish",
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

_ACTIVITY_ID_NOTE_PREFIX = "tenderblueprint:id="
_RESOURCE_NOTE_MARKER = "tenderblueprint:"

_DURATION_RE = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")


class MspdiError(ValueError):
    """MSPDI 导出/导入输入无效或超出支持域。code 稳定，便于测试断言。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _truthy(value: object) -> bool:
    # 0/0.0 是合法偏移/数量，不能当空值（``0 in (..., False)`` 为真）
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return value != ""
    if isinstance(value, (list, dict, set, tuple)):
        return len(value) > 0
    return True


def _reject_unsupported_fields(item: dict, allowed: frozenset, label: str) -> None:
    present = sorted(
        key
        for key, value in item.items()
        if key not in allowed and _truthy(value)
    )
    named = sorted(
        key
        for key in (
            UNSUPPORTED_ACTIVITY_FIELDS
            if allowed is _ACTIVITY_EXPORT_FIELDS
            else UNSUPPORTED_ASSIGNMENT_FIELDS
        )
        if _truthy(item.get(key))
    )
    bad = sorted(set(present) | set(named))
    if bad:
        raise MspdiError(
            "unsupported_field",
            f"{label} 含 MSPDI 最小切片不支持的字段: {', '.join(bad)}",
            {"fields": bad},
        )


def _format_quantity(quantity: float) -> str:
    value = float(quantity)
    return str(int(value)) if value.is_integer() else str(value)


def _parse_int(text: str | None, *, code: str, label: str) -> int:
    if text is None or not text.strip():
        raise MspdiError(code, f"{label} 缺失或为空")
    try:
        return int(text.strip())
    except ValueError as exc:
        raise MspdiError(code, f"{label} 必须为整数: {text!r}") from exc


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _q(tag: str) -> str:
    return f"{{{MSPDI_NAMESPACE}}}{tag}"


def _children(elem: ET.Element, tag: str) -> list[ET.Element]:
    return [child for child in elem if _local(child.tag) == tag]


def _child(elem: ET.Element, tag: str) -> ET.Element | None:
    for child in elem:
        if _local(child.tag) == tag:
            return child
    return None


def _child_text(elem: ET.Element, tag: str) -> str | None:
    child = _child(elem, tag)
    if child is None:
        return None
    return child.text


def _check_unsupported_elements(elem: ET.Element, context: str) -> None:
    for child in elem.iter():
        if _local(child.tag) in UNSUPPORTED_IMPORT_ELEMENTS:
            has_content = bool(child.text and child.text.strip()) or len(child) > 0
            if has_content:
                raise MspdiError(
                    "unsupported_field",
                    f"{context} 含 MSPDI 最小切片不支持的元素: {_local(child.tag)}",
                    {"element": _local(child.tag)},
                )


# ---------------------------------------------------------------------------
# 导出：内部结构 -> MSPDI XML 文本
# ---------------------------------------------------------------------------


def _validate_export_activities(activities: list[dict]) -> None:
    seen: set[str] = set()
    for index, item in enumerate(activities):
        if not isinstance(item, dict):
            raise MspdiError("invalid_activity", f"activities[{index}] 必须为对象")
        _reject_unsupported_fields(item, _ACTIVITY_EXPORT_FIELDS, f"活动 {item.get('id')}")
        activity_id = item.get("id")
        if not isinstance(activity_id, str) or not activity_id.strip():
            raise MspdiError("invalid_activity_id", f"activities[{index}] 的 id 不能为空")
        if activity_id in seen:
            raise MspdiError("duplicate_activity_id", f"活动 ID 重复: {activity_id}")
        seen.add(activity_id)
        if "\n" in activity_id or "\r" in activity_id:
            raise MspdiError("invalid_activity_id", f"活动 ID 含换行，无法编码: {activity_id!r}")
        duration = item.get("duration_days")
        if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
            raise MspdiError(
                "invalid_duration",
                f"活动 {activity_id} 工期必须为非负整数工作日: {duration!r}",
            )
        if item.get("name") is not None and not isinstance(item.get("name"), str):
            raise MspdiError("invalid_activity", f"活动 {activity_id} 的 name 必须为字符串")
        if item.get("milestone") and duration != 0:
            raise MspdiError("invalid_milestone", f"里程碑工期必须为 0: {activity_id}")
        for dep in item.get("predecessors") or []:
            if not isinstance(dep, dict) or dep.get("id") is None:
                raise MspdiError("invalid_dependency", f"活动 {activity_id} 依赖缺 id")
            dep_type = dep.get("type") or "FS"
            if dep_type not in DEPENDENCY_TYPE_CODES:
                raise MspdiError(
                    "unsupported_dependency_type",
                    f"活动 {activity_id} 依赖类型不受支持（只支持 FS/SS/FF/SF）: {dep_type!r}",
                    {"type": str(dep_type)},
                )
            lag = dep.get("lag_days", 0)
            if not isinstance(lag, int) or isinstance(lag, bool):
                raise MspdiError(
                    "invalid_lag",
                    f"活动 {activity_id} 时距必须为整数工作日: {lag!r}",
                )
    for item in activities:
        for dep in item.get("predecessors") or []:
            if str(dep.get("id")) not in seen:
                raise MspdiError(
                    "unknown_predecessor",
                    f"活动 {item.get('id')} 的前置活动不存在: {dep.get('id')}",
                    {"activity_id": item.get("id"), "predecessor_id": str(dep.get("id"))},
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
            raise MspdiError("invalid_assignment", f"assignments[{index}] 必须为对象")
        _reject_unsupported_fields(
            item, _ASSIGNMENT_EXPORT_FIELDS, f"分配 {item.get('assignment_id')}"
        )
        assignment_id = item.get("assignment_id")
        if not isinstance(assignment_id, str) or not assignment_id.strip():
            raise MspdiError(
                "invalid_assignment_id", f"assignments[{index}] 的 assignment_id 不能为空"
            )
        activity_id = item.get("activity_id")
        if not isinstance(activity_id, str) or activity_id not in activity_ids:
            raise MspdiError(
                "unknown_activity",
                f"分配 {assignment_id} 引用了不存在的活动: {activity_id!r}",
                {"assignment_id": assignment_id, "activity_id": activity_id},
            )
        kind = item.get("resource_kind")
        if kind not in RESOURCE_KINDS:
            raise MspdiError(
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
            raise MspdiError(
                "invalid_quantity",
                f"分配 {assignment_id} 数量必须为非负有限数值: {quantity!r}",
            )
        for field in ("trade", "unit"):
            value = item.get(field)
            if value is not None and (
                not isinstance(value, str) or ";" in value or "=" in value or "\n" in value
            ):
                raise MspdiError(
                    "invalid_assignment",
                    f"分配 {assignment_id} 的 {field} 含 Notes 编码不支持的字符",
                )


def activities_to_mspdi(
    activities: list[dict],
    assignments: list[dict] | None = None,
    *,
    project_name: str = "TenderBlueprint 项目",
) -> str:
    """内部活动/分配导出为 MSPDI XML 文本（不写 Start/Finish 日期）。"""
    assignments = list(assignments or [])
    if not activities:
        raise MspdiError("empty_network", "活动列表为空")
    _validate_export_activities(activities)
    activity_ids = {str(item["id"]) for item in activities}
    _validate_export_assignments(assignments, activity_ids)

    ET.register_namespace("", MSPDI_NAMESPACE)
    root = ET.Element(_q("Project"))
    ET.SubElement(root, _q("Name")).text = project_name

    task_uid: dict[str, int] = {
        str(item["id"]): index + 1 for index, item in enumerate(activities)
    }
    tasks_elem = ET.SubElement(root, _q("Tasks"))
    for item in activities:
        task = ET.SubElement(tasks_elem, _q("Task"))
        uid = task_uid[str(item["id"])]
        ET.SubElement(task, _q("UID")).text = str(uid)
        ET.SubElement(task, _q("ID")).text = str(uid)
        ET.SubElement(task, _q("Name")).text = str(item.get("name") or item["id"])
        minutes = int(item["duration_days"]) * WORK_MINUTES_PER_DAY
        ET.SubElement(task, _q("Duration")).text = (
            f"PT{minutes // 60}H{minutes % 60:02d}M0S"
        )
        ET.SubElement(task, _q("Milestone")).text = "1" if item.get("milestone") else "0"
        ET.SubElement(task, _q("Notes")).text = f"{_ACTIVITY_ID_NOTE_PREFIX}{item['id']}"
        for dep in item.get("predecessors") or []:
            link = ET.SubElement(task, _q("PredecessorLink"))
            ET.SubElement(link, _q("PredecessorUID")).text = str(
                task_uid[str(dep["id"])]
            )
            ET.SubElement(link, _q("Type")).text = str(
                DEPENDENCY_TYPE_CODES[dep.get("type") or "FS"]
            )
            # LinkLag 以十分之一分钟计（MSPDI 约定，见常量注释）；
            # 1 工作日 = 480 分钟 = 4800（十分之一分钟）。LagFormat=7 表示“天”。
            ET.SubElement(link, _q("LinkLag")).text = str(
                int(dep.get("lag_days", 0)) * LINKLAG_TENTHS_PER_DAY
            )
            ET.SubElement(link, _q("LagFormat")).text = str(LAG_FORMAT_DAYS)

    resource_keys = _resource_keys(assignments)
    resource_uid: dict[tuple[str, str, str], int] = {
        key: index + 1 for index, key in enumerate(resource_keys)
    }
    resources_elem = ET.SubElement(root, _q("Resources"))
    for kind, trade, unit in resource_keys:
        resource = ET.SubElement(resources_elem, _q("Resource"))
        ET.SubElement(resource, _q("UID")).text = str(resource_uid[(kind, trade, unit)])
        ET.SubElement(resource, _q("ID")).text = str(resource_uid[(kind, trade, unit)])
        ET.SubElement(resource, _q("Name")).text = trade or kind
        # MSPDI Resource Type：0=材料，1=工作，2=成本。
        ET.SubElement(resource, _q("Type")).text = "0" if kind == "material" else "1"
        note_parts = [f"kind={kind}"]
        if unit:
            note_parts.append(f"unit={unit}")
        ET.SubElement(resource, _q("Notes")).text = _RESOURCE_NOTE_MARKER + ";".join(
            note_parts
        )

    assignments_elem = ET.SubElement(root, _q("Assignments"))
    for index, item in enumerate(assignments):
        assignment = ET.SubElement(assignments_elem, _q("Assignment"))
        ET.SubElement(assignment, _q("UID")).text = str(index + 1)
        ET.SubElement(assignment, _q("TaskUID")).text = str(
            task_uid[str(item["activity_id"])]
        )
        key = (
            str(item.get("resource_kind") or "labor"),
            str(item.get("trade") or ""),
            str(item.get("unit") or ""),
        )
        ET.SubElement(assignment, _q("ResourceUID")).text = str(resource_uid[key])
        ET.SubElement(assignment, _q("Units")).text = _format_quantity(item["quantity"])

    ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n{body}\n'


def _project_items(root: Path, filename: str) -> list[dict]:
    path = root / "data" / filename
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MspdiError("invalid_json", f"{filename} 解析失败: {exc}") from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return data if isinstance(data, list) else []


def export_project_mspdi(
    project_dir: Path, *, project_name: str = "TenderBlueprint 项目"
) -> str:
    """读取项目 data/activities.json 与 data/resource_assignments.json 后导出。"""
    root = Path(project_dir).expanduser().resolve()
    activities = _project_items(root, "activities.json")
    assignments = _project_items(root, "resource_assignments.json")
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
        raise MspdiError(
            "invalid_project_data", "项目数据未通过 schema 校验", {"errors": errors}
        )
    return activities_to_mspdi(activities, assignments, project_name=project_name)


# ---------------------------------------------------------------------------
# 导入：MSPDI XML 文本 -> 内部结构
# ---------------------------------------------------------------------------


def _parse_duration_minutes(text: str | None, activity_label: str) -> int:
    if text is None or not text.strip():
        raise MspdiError("missing_duration", f"{activity_label} 缺少 Duration")
    match = _DURATION_RE.match(text.strip())
    if match is None:
        raise MspdiError(
            "unsupported_duration_format",
            f"{activity_label} Duration 格式不受支持（只支持 PT#H#M#S）: {text!r}",
            {"duration": text.strip()},
        )
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    if seconds:
        raise MspdiError(
            "unsupported_duration_format",
            f"{activity_label} Duration 含秒数，不支持亚工作日精度: {text!r}",
        )
    total = hours * 60 + minutes
    if total % WORK_MINUTES_PER_DAY != 0:
        raise MspdiError(
            "non_integer_workday_duration",
            f"{activity_label} 工期不是整数工作日: {text!r}",
            {"duration": text.strip()},
        )
    return total // WORK_MINUTES_PER_DAY


def _parse_activity_id(task: ET.Element, uid: int) -> str:
    notes = _child_text(task, "Notes") or ""
    if notes.startswith(_ACTIVITY_ID_NOTE_PREFIX):
        activity_id = notes[len(_ACTIVITY_ID_NOTE_PREFIX) :].strip()
        if activity_id:
            return activity_id
    return str(uid)


def _parse_resource(
    elem: ET.Element,
) -> tuple[int, str, str, str]:
    uid = _parse_int(
        _child_text(elem, "UID"), code="missing_uid", label="Resource UID"
    )
    name = (_child_text(elem, "Name") or "").strip()
    notes = (_child_text(elem, "Notes") or "").strip()
    kind: str | None = None
    unit = ""
    if notes.startswith(_RESOURCE_NOTE_MARKER):
        for part in notes[len(_RESOURCE_NOTE_MARKER) :].split(";"):
            key, sep, value = part.partition("=")
            if sep and key == "kind":
                kind = value.strip()
            elif sep and key == "unit":
                unit = value.strip()
    if kind is None:
        type_text = (_child_text(elem, "Type") or "").strip()
        # 无 Notes 时按 MSPDI Type 近似：0=材料 -> material，其余 -> labor。
        kind = "material" if type_text == "0" else "labor"
        if type_text not in ("", "0", "1", "2"):
            raise MspdiError(
                "unsupported_resource_type",
                f"Resource {uid} 的 Type 不受支持: {type_text!r}",
                {"resource_uid": uid, "type": type_text},
            )
    if kind not in RESOURCE_KINDS:
        raise MspdiError(
            "unsupported_resource_kind",
            f"Resource {uid} 资源种类不受支持: {kind!r}",
            {"resource_uid": uid, "resource_kind": kind},
        )
    trade = name
    return uid, kind, trade, unit


def mspdi_to_internal(source: str | bytes) -> dict:
    """解析 MSPDI XML，返回 {"activities": [...], "assignments": [...], "resources": [...]}。

    assignment_id 在 MSPDI 中没有字符串位置，导入时按 Assignment UID
    重生成为 ``mspdi-<UID>``，原始字符串 ID 不保留（见 ADR-0027）。
    """
    raw = source.encode("utf-8") if isinstance(source, str) else source
    if not isinstance(raw, (str, bytes, bytearray)):
        raise MspdiError("invalid_xml", f"MSPDI 输入必须为文本或字节: {type(source).__name__}")
    # R3.3：解析 XML 前拒绝 DOCTYPE/ENTITY（XXE billion-laughs 防护），
    # 并捕获 ValueError/RecursionError（深层嵌套）转显式错误。
    _raw_text = bytes(raw).decode("utf-8", errors="ignore")[:8192]
    if "<!DOCTYPE" in _raw_text.upper() or "<!ENTITY" in _raw_text.upper():
        raise MspdiError("invalid_xml", "MSPDI 输入含 DOCTYPE/ENTITY，拒绝解析（XXE 防护）")
    try:
        root = ET.fromstring(bytes(raw))
    except ET.ParseError as exc:
        raise MspdiError("invalid_xml", f"XML 解析失败: {exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise MspdiError("invalid_xml", f"XML 解析失败: {exc}") from exc
    if _local(root.tag) != "Project":
        raise MspdiError(
            "invalid_root", f"根元素必须为 Project: {_local(root.tag)!r}"
        )
    _check_unsupported_elements(root, "Project")
    # Project.MinutesPerDay 可省略。工期和 LinkLag 均按固定日长换算。
    declarations = _children(root, "MinutesPerDay")
    if declarations:
        raw_minutes = (declarations[0].text or "").strip()
        if (
            len(declarations) != 1
            or len(declarations[0])
            or not re.fullmatch(r"[+-]?[0-9]+", raw_minutes)
        ):
            raise MspdiError("invalid_workday", "Project.MinutesPerDay 应为唯一的整数")
        minutes = _parse_int(raw_minutes, code="invalid_workday", label="Project.MinutesPerDay")
        if minutes != WORK_MINUTES_PER_DAY:
            raise MspdiError(
                "unsupported_workday",
                f"Project.MinutesPerDay 仅支持 {WORK_MINUTES_PER_DAY} 分钟，实际为 {minutes}",
                {"minutes_per_day": minutes},
            )

    tasks_elem = _child(root, "Tasks")
    task_elems = _children(tasks_elem, "Task") if tasks_elem is not None else []
    if not task_elems:
        raise MspdiError("no_tasks", "MSPDI 中没有 Task")

    uid_by_id: dict[str, int] = {}
    id_by_uid: dict[int, str] = {}
    raw_tasks: list[tuple[int, ET.Element]] = []
    for task in task_elems:
        uid = _parse_int(
            _child_text(task, "UID"), code="missing_uid", label="Task UID"
        )
        if uid in id_by_uid:
            raise MspdiError(
                "duplicate_uid", f"Task UID 重复: {uid}", {"task_uid": uid}
            )
        activity_id = _parse_activity_id(task, uid)
        if activity_id in uid_by_id:
            raise MspdiError(
                "duplicate_activity_id",
                f"活动 ID 重复: {activity_id}",
                {"activity_id": activity_id},
            )
        uid_by_id[activity_id] = uid
        id_by_uid[uid] = activity_id
        raw_tasks.append((uid, task))

    activities: list[dict] = []
    for uid, task in raw_tasks:
        activity_id = id_by_uid[uid]
        name = (_child_text(task, "Name") or "").strip()
        duration_days = _parse_duration_minutes(
            _child_text(task, "Duration"), f"活动 {activity_id}"
        )
        milestone_text = (_child_text(task, "Milestone") or "0").strip().lower()
        if milestone_text in ("1", "true"):
            milestone = True
        elif milestone_text in ("0", "false", ""):
            milestone = False
        else:
            raise MspdiError(
                "invalid_milestone",
                f"活动 {activity_id} Milestone 必须为 0/1: {milestone_text!r}",
            )
        if milestone and duration_days != 0:
            raise MspdiError(
                "invalid_milestone", f"里程碑工期必须为 0: {activity_id}"
            )
        predecessors: list[dict] = []
        seen_deps: set[tuple[int, str]] = set()
        for link in _children(task, "PredecessorLink"):
            pred_uid = _parse_int(
                _child_text(link, "PredecessorUID"),
                code="missing_uid",
                label=f"活动 {activity_id} 的 PredecessorUID",
            )
            if pred_uid not in id_by_uid:
                raise MspdiError(
                    "unknown_predecessor",
                    f"活动 {activity_id} 的前置 UID 不存在: {pred_uid}",
                    {"activity_id": activity_id, "predecessor_uid": pred_uid},
                )
            if pred_uid == uid:
                raise MspdiError(
                    "self_dependency", f"活动不能依赖自身: {activity_id}"
                )
            type_code = _parse_int(
                _child_text(link, "Type"),
                code="unsupported_dependency_type",
                label=f"活动 {activity_id} 的依赖 Type",
            )
            if type_code not in _CODE_TO_DEPENDENCY_TYPE:
                raise MspdiError(
                    "unsupported_dependency_type",
                    f"活动 {activity_id} 依赖 Type 数值码不受支持（只支持 FF/FS/SS/SF）: {type_code}",
                    {"type_code": type_code},
                )
            dep_type = _CODE_TO_DEPENDENCY_TYPE[type_code]
            if (pred_uid, dep_type) in seen_deps:
                raise MspdiError(
                    "duplicate_dependency",
                    f"活动 {activity_id} 存在重复前置关系: {id_by_uid[pred_uid]} {dep_type}",
                )
            seen_deps.add((pred_uid, dep_type))
            lag_format = (_child_text(link, "LagFormat") or "").strip()
            if lag_format and lag_format not in ("3", "7"):
                raise MspdiError(
                    "unsupported_lag_format",
                    f"活动 {activity_id} LagFormat 不受支持: {lag_format!r}",
                    {"lag_format": lag_format},
                )
            # LinkLag 以十分之一分钟计（Microsoft Learn LinkLag 元素页）：
            # lag_days = LinkLag / 4800（1 工作日 = 480 分钟 = 4800 十分之一分钟）。
            # LagFormat 仅为显示格式（7=“天”，见常量注释），不改变该单位；
            # 非 4800 倍数的时距不是整数工作日，继续显式拒绝。
            lag_tenths = _parse_int(
                _child_text(link, "LinkLag"),
                code="invalid_lag",
                label=f"活动 {activity_id} 的 LinkLag",
            )
            if lag_tenths % LINKLAG_TENTHS_PER_DAY != 0:
                raise MspdiError(
                    "non_integer_workday_lag",
                    f"活动 {activity_id} 时距不是整数工作日: {lag_tenths}（十分之一分钟）",
                    {"lag_tenths": lag_tenths},
                )
            predecessors.append(
                {
                    "id": id_by_uid[pred_uid],
                    "type": dep_type,
                    "lag_days": lag_tenths // LINKLAG_TENTHS_PER_DAY,
                }
            )
        activity: dict = {
            "id": activity_id,
            "name": name,
            "duration_days": duration_days,
        }
        if milestone:
            activity["milestone"] = True
        if predecessors:
            activity["predecessors"] = predecessors
        activities.append(activity)

    resources: list[dict] = []
    resource_by_uid: dict[int, dict] = {}
    resources_elem = _child(root, "Resources")
    if resources_elem is not None:
        for elem in _children(resources_elem, "Resource"):
            uid, kind, trade, unit = _parse_resource(elem)
            if uid in resource_by_uid:
                raise MspdiError(
                    "duplicate_uid", f"Resource UID 重复: {uid}", {"resource_uid": uid}
                )
            record = {
                "resource_uid": uid,
                "resource_kind": kind,
                "trade": trade,
            }
            if unit:
                record["unit"] = unit
            resource_by_uid[uid] = record
            resources.append(record)

    assignments: list[dict] = []
    assignments_elem = _child(root, "Assignments")
    if assignments_elem is not None:
        seen_assignment_uids: set[int] = set()
        for elem in _children(assignments_elem, "Assignment"):
            uid = _parse_int(
                _child_text(elem, "UID"), code="missing_uid", label="Assignment UID"
            )
            if uid in seen_assignment_uids:
                raise MspdiError(
                    "duplicate_uid",
                    f"Assignment UID 重复: {uid}",
                    {"assignment_uid": uid},
                )
            seen_assignment_uids.add(uid)
            task_uid_value = _parse_int(
                _child_text(elem, "TaskUID"),
                code="missing_uid",
                label=f"Assignment {uid} 的 TaskUID",
            )
            if task_uid_value not in id_by_uid:
                raise MspdiError(
                    "unknown_task",
                    f"Assignment {uid} 的 TaskUID 不存在: {task_uid_value}",
                    {"assignment_uid": uid, "task_uid": task_uid_value},
                )
            resource_uid_value = _parse_int(
                _child_text(elem, "ResourceUID"),
                code="missing_uid",
                label=f"Assignment {uid} 的 ResourceUID",
            )
            if resource_uid_value not in resource_by_uid:
                raise MspdiError(
                    "unknown_resource",
                    f"Assignment {uid} 的 ResourceUID 不存在: {resource_uid_value}",
                    {"assignment_uid": uid, "resource_uid": resource_uid_value},
                )
            units_text = _child_text(elem, "Units")
            if units_text is None or not units_text.strip():
                raise MspdiError("invalid_quantity", f"Assignment {uid} 缺少 Units")
            try:
                quantity = float(units_text.strip())
            except ValueError as exc:
                raise MspdiError(
                    "invalid_quantity",
                    f"Assignment {uid} Units 必须为数值: {units_text!r}",
                ) from exc
            if not math.isfinite(quantity):
                raise MspdiError(
                    "invalid_quantity", f"Assignment {uid} Units 必须为有限数值: {quantity}"
                )
            if quantity < 0:
                raise MspdiError(
                    "invalid_quantity", f"Assignment {uid} Units 不能为负: {quantity}"
                )
            resource = resource_by_uid[resource_uid_value]
            assignment: dict = {
                "assignment_id": f"mspdi-{uid}",
                "activity_id": id_by_uid[task_uid_value],
                "resource_kind": resource["resource_kind"],
                "trade": resource["trade"],
                "quantity": int(quantity) if quantity.is_integer() else quantity,
            }
            if resource.get("unit"):
                assignment["unit"] = resource["unit"]
            assignments.append(assignment)

    return {
        "activities": activities,
        "assignments": assignments,
        "resources": resources,
    }
