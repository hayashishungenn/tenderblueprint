"""项目快照（S43）：地区、工程类型、基准日期等编制前置事实。

快照是有效要求（effective.py）与组稿请求（composition_request.py）的
共同前置输入。缺数据一律输出待核（``pending_review``），基准日期缺失
时保留 ``None``，绝不用本机日期代填——本模块从不以 ``utc_now()`` 填充
业务日期字段；``generated_at`` 只是报告生成时刻，不是基准日期。

状态字符串只取 ``tenderblueprint.contracts.REVIEW_STATUSES``；报告格式
版本取 ``FORMAT_VERSIONS["project_snapshot"]``。不新增 schema 文件：
结构校验在本模块内完成（见 ``validate_snapshot``），字段与现有
project-state（``project_id``/``name``）及 Source 登记（``version`` 等）
对接复用，不改共享 schema。
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from ..contracts import FORMAT_VERSIONS, REVIEW_STATUSES, is_known
from ..schema import RegistryError, load_registry_data
from ..workflow.state import ProjectLock, atomic_write_json, load_state, utc_now

SNAPSHOT_FIELDS = (
    "region",
    "engineering_type",
    "construction_nature",
    "purpose",
    "baseline_date",
    "transition_clause",
    "tender_version",
    "mode",
    "page_limit",
)

_VALID_MODES = ("document", "visual", "both")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SNAPSHOT_REL = "analysis/project-snapshot.json"


class SnapshotError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _issue(code: str, severity: str, message: str, field: str | None = None) -> dict:
    item = {"code": code, "severity": severity, "message": message}
    if field:
        item["field"] = field
    return item


def _normalize_field(raw: object, field: str) -> dict:
    """归一单个字段为 {value, source_id, evidence_id, review_status, note}。

    输入可为标量（仅值）、``None``、数组（多取值，先登记待核不擅自合并）
    或 ``{value, source_id/source, evidence_id, review_status, note}``。
    值存在但来源/审核不齐时状态为 ``pending_review``；只有来源齐且
    审核状态为 ``verified`` 才记 ``verified``。
    """
    if raw is None:
        return {
            "value": None,
            "source_id": "",
            "evidence_id": "",
            "review_status": "pending_review",
            "note": f"待核：{field} 未登记，不代填",
        }
    if isinstance(raw, list):
        return {
            "value": None,
            "source_id": "",
            "evidence_id": "",
            "review_status": "pending_review",
            "note": f"待核：{field} 给出多个取值 {raw!r}，需人工裁决，不自动合并",
            "candidates": list(raw),
        }
    if isinstance(raw, dict):
        value = raw.get("value")
        source_id = str(raw.get("source_id") or raw.get("source") or "").strip()
        evidence_id = str(raw.get("evidence_id") or "").strip()
        status = str(raw.get("review_status") or "").strip()
        note = str(raw.get("note") or "").strip()
        if value is None:
            return {
                "value": None,
                "source_id": source_id,
                "evidence_id": evidence_id,
                "review_status": "pending_review",
                "note": note or f"待核：{field} 未登记，不代填",
            }
        if not is_known(status, REVIEW_STATUSES):
            status = "pending_review"
        elif status == "verified" and not source_id:
            status = "pending_review"
            note = note or "待核：已无来源登记，不能记已核"
        elif status not in ("verified",) and status != "pending_review":
            # unreviewed/rejected/expired 等原样保留在审核语义上，但
            # 快照待核口径统一：未核字段不冒充已确定值。
            status = "pending_review"
        return {
            "value": value,
            "source_id": source_id,
            "evidence_id": evidence_id,
            "review_status": status,
            "note": note,
        }
    # 标量：有值但无来源登记，待核。
    return {
        "value": raw,
        "source_id": "",
        "evidence_id": "",
        "review_status": "pending_review",
        "note": "待核：仅有值、无来源登记",
    }


def _validate_field_values(fields: dict) -> list[dict]:
    issues: list[dict] = []
    baseline = fields.get("baseline_date") or {}
    value = baseline.get("value")
    if value is not None and not (isinstance(value, str) and _DATE_RE.match(value)):
        issues.append(_issue(
            "baseline_date_invalid", "error",
            f"基准日期必须为 YYYY-MM-DD 或留空待核: {value!r}", "baseline_date",
        ))
    mode = (fields.get("mode") or {}).get("value")
    if mode is not None and mode not in _VALID_MODES:
        issues.append(_issue(
            "mode_invalid", "error",
            f"模式无效: {mode!r}（支持 document/visual/both）", "mode",
        ))
    limit = (fields.get("page_limit") or {}).get("value")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            issues.append(_issue(
                "page_limit_invalid", "error",
                f"页限必须为正整数或留空待核: {limit!r}", "page_limit",
            ))
    nature = (fields.get("construction_nature") or {}).get("value")
    if nature is not None and nature not in ("新建", "改造", "new", "renovation"):
        issues.append(_issue(
            "construction_nature_invalid", "warning",
            f"新建/改造取值不规范（期望 新建/改造）: {nature!r}",
            "construction_nature",
        ))
    return issues


def build_snapshot(
    *,
    project_id: str = "",
    project_name: str = "",
    facts: dict | None = None,
    sources: list[dict] | None = None,
) -> dict:
    """纯构建项目快照（无文件 I/O）。

    ``facts`` 为字段名 -> 值/包装 dict；``sources`` 为 Source 登记项，
    用于派生 ``tender_version``：优先取显式 facts，其次来源中唯一的
    非空 version；多来源版本不一致时登记候选待核，不擅自选版。
    """
    facts = dict(facts or {})
    fields: dict[str, dict] = {}
    for name in SNAPSHOT_FIELDS:
        if name == "tender_version":
            continue
        fields[name] = _normalize_field(facts.get(name), name)

    if "tender_version" in facts and facts.get("tender_version") is not None:
        fields["tender_version"] = _normalize_field(
            facts.get("tender_version"), "tender_version"
        )
    else:
        versions: list[tuple[str, str]] = []
        for src in sources or []:
            ver = str(src.get("version") or "").strip()
            sid = str(src.get("source_id") or "").strip()
            if ver:
                versions.append((sid, ver))
        distinct = sorted({v for _, v in versions})
        if len(distinct) == 1:
            fields["tender_version"] = {
                "value": distinct[0],
                "source_id": versions[0][0],
                "evidence_id": "",
                "review_status": "pending_review",
                "note": "招标版本由来源登记派生，待核对是否为现行版",
            }
        elif len(distinct) > 1:
            fields["tender_version"] = {
                "value": None,
                "source_id": "",
                "evidence_id": "",
                "review_status": "pending_review",
                "note": f"待核：多个来源版本不一致 {distinct!r}，需指定现行招标版本",
                "candidates": distinct,
            }
        else:
            fields["tender_version"] = _normalize_field(None, "tender_version")
    # 保持字段声明顺序输出，便于人读与测试比对
    ordered = {name: fields[name] for name in SNAPSHOT_FIELDS}
    pending = [
        name for name in SNAPSHOT_FIELDS
        if ordered[name].get("review_status") != "verified"
        or ordered[name].get("value") is None
    ]
    return {
        "format": "tenderblueprint-project-snapshot",
        "format_version": FORMAT_VERSIONS["project_snapshot"],
        "project_id": project_id or "",
        "project_name": project_name or "",
        "generated_at": utc_now(),
        "fields": ordered,
        "pending_fields": pending,
        "issues": _validate_field_values(ordered),
    }


def validate_snapshot(snapshot: object) -> list[dict]:
    """快照结构与取值校验；返回 issues（空表示结构通过，待核不算错误）。"""
    if not isinstance(snapshot, dict):
        return [_issue("snapshot_not_object", "error", "项目快照必须是 JSON 对象")]
    issues: list[dict] = []
    if snapshot.get("format_version") != FORMAT_VERSIONS["project_snapshot"]:
        issues.append(_issue(
            "snapshot_format_version_mismatch", "error",
            f"快照格式版本须为 {FORMAT_VERSIONS['project_snapshot']!r}: "
            f"{snapshot.get('format_version')!r}",
        ))
    fields = snapshot.get("fields")
    if not isinstance(fields, dict):
        return issues + [
            _issue("snapshot_fields_missing", "error", "项目快照缺少 fields 对象")
        ]
    for name in SNAPSHOT_FIELDS:
        entry = fields.get(name)
        if not isinstance(entry, dict) or "value" not in entry:
            issues.append(_issue(
                "snapshot_field_missing", "error",
                f"快照字段缺失或结构无效: {name}", name,
            ))
            continue
        status = entry.get("review_status")
        if not is_known(str(status or ""), REVIEW_STATUSES):
            issues.append(_issue(
                "snapshot_status_invalid", "error",
                f"{name} 审核状态不在 contracts.REVIEW_STATUSES 内: {status!r}", name,
            ))
        if entry.get("value") is None and entry.get("review_status") == "verified":
            issues.append(_issue(
                "snapshot_pending_marked_verified", "error",
                f"{name} 无值却标 verified，缺数据必须待核", name,
            ))
    issues.extend(_validate_field_values(fields))
    return issues


def field_value(snapshot: dict, name: str, *, verified_only: bool = False):
    """读取快照字段值；缺失/待核无值返回 None，不代填。

    ``verified_only=True`` 时仅返回已核字段；未核值不得作为硬条件或
    权威页限进入下游。
    """
    entry = ((snapshot or {}).get("fields") or {}).get(name) or {}
    if verified_only and entry.get("review_status") != "verified":
        return None
    return entry.get("value")


def _load_json_list(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        data = data["items"]
    if not isinstance(data, list):
        raise SnapshotError("registry_invalid", f"登记文件必须是数组或 items 数组: {path}")
    return [item for item in data if isinstance(item, dict)]


def _facts_from_registry(project_dir: Path) -> dict:
    """从 engineering_facts 登记读取同名 fact_id 作为快照事实来源。

    只认显式 fact_id（region/engineering_type/...），不从正文猜测；
    事实包装带来源/证据时透传，其余按标量待核处理。
    """
    path = project_dir / "data" / "engineering_facts.json"
    try:
        items = _load_json_list(path)
    except (json.JSONDecodeError, OSError) as exc:
        raise SnapshotError("facts_invalid", f"工程事实登记不可读: {path}: {exc}") from exc
    facts: dict = {}
    for item in items:
        fid = str(item.get("fact_id") or "")
        if fid in SNAPSHOT_FIELDS and item.get("value") is not None:
            facts[fid] = {
                "value": item.get("value"),
                "source_id": (item.get("source_ids") or [""])[0]
                if item.get("source_ids") else "",
                "evidence_id": (item.get("evidence_ids") or [""])[0]
                if item.get("evidence_ids") else "",
                "review_status": (
                    "verified" if item.get("status") == "confirmed" else "pending_review"
                ),
            }
    return facts


def build_snapshot_from_project(project_dir: Path, facts: dict | None = None) -> dict:
    """读取 project-state + Source/工程事实登记构建快照（不写文件）。"""
    root = Path(project_dir).expanduser().resolve()
    try:
        state = load_state(root)
    except Exception:
        # 无项目状态时仍可由显式 facts 构建纯快照，project_id 留待核空值。
        state = {}
    try:
        sources = load_registry_data(
            root / "data" / "sources.json", "source"
        )["items"]
    except RegistryError as exc:
        raise SnapshotError(exc.code, str(exc), exc.details) from exc
    merged_facts = _facts_from_registry(root)
    merged_facts.update(dict(facts or {}))  # 显式入参优先于登记派生
    return build_snapshot(
        project_id=str(state.get("project_id") or ""),
        project_name=str(state.get("name") or ""),
        facts=merged_facts,
        sources=sources,
    )


def write_snapshot(project_dir: Path, snapshot: dict) -> Path:
    """校验后原子写入 analysis/project-snapshot.json（项目锁内）。"""
    issues = [i for i in validate_snapshot(snapshot) if i["severity"] == "error"]
    if issues:
        raise SnapshotError(
            "snapshot_invalid", "项目快照未通过结构校验，未写入",
            {"issues": issues},
        )
    root = Path(project_dir).expanduser().resolve()
    path = root / SNAPSHOT_REL
    with ProjectLock(root, purpose="project-snapshot"):
        atomic_write_json(path, copy.deepcopy(snapshot))
    return path


def load_snapshot(project_dir: Path) -> dict | None:
    """读取已写快照；文件缺失返回 None，结构坏直接报错不静默当空。"""
    root = Path(project_dir).expanduser().resolve()
    path = root / SNAPSHOT_REL
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SnapshotError("snapshot_invalid_json", f"快照解析失败: {exc}") from exc
    return data


__all__ = [
    "SNAPSHOT_FIELDS",
    "SNAPSHOT_REL",
    "SnapshotError",
    "build_snapshot",
    "build_snapshot_from_project",
    "field_value",
    "load_snapshot",
    "validate_snapshot",
    "write_snapshot",
]
