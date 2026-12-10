"""derive 统一派生入口（R3-07，ADR-0041）。

把已实现但无项目级入口的确定性切片接入 Agent 工作流，只提供一个
结构化命令 `tenderblueprint derive --project P --module {boq,sheets,
rcpsp,crashing}`，不为每个内部函数新增 CLI。已有 CLI 入口的切片
（ingest --tables/--drawings、plan 等）不在本模块重复包装。

统一结果信封（schemas/derive-result.schema.json）::

    {module, status, inputs[{path, sha256}], result, error,
     limitations, generated_at, tool_versions}

状态语义（status 只取六值）:

- ``ok``：模块对全部输入完成计算，``result`` 为模块原始完整结果；
- ``infeasible`` / ``unknown``：仅 RCPSP 求解器给出结论，
  ``result`` 为求解器原始结果，其中 starts/finishes/makespan 为
  null，不输出任何可执行排程承诺；
- ``blocked``：输入缺失、不满足前置条件或组合不支持
  （如多日历 × RCPSP，error.code=``unsupported``），不写文件；
- ``failed``：输入结构/JSON 错误，或模块计算不完整
  （sheets 部分抽取失败、crashing invalid_input、MODEL_INVALID），
  不写文件；
- ``not_available``：可选依赖缺失（openpyxl / ortools），不写文件。

``ok``/``infeasible``/``unknown`` 才原子写入
``analysis/derive/<module>.json``；其余状态不写文件，并删除同模块
旧结果文件，避免旧产物被误认为本次结果。输入文件只读，写入只
限定在项目 ``analysis/`` 内。

锁：boq/sheets 的内层函数自带 ``ProjectLock``，derive 不嵌套持锁
（先由内层持锁完成计算，再重新获锁原子写入统一结果）；
rcpsp/crashing 为纯计算，由 derive 全程持锁。项目被其他任务
锁定（``project_locked``）与项目状态错误直接向上抛出，不降级为
派生结果。
"""

from __future__ import annotations

import copy
import hashlib
import json
import platform
import re
from pathlib import Path

from .. import __version__
from ..engineering.boq_reconcile import (
    NOT_IMPLEMENTED as _BOQ_NOT_IMPLEMENTED,
)
from ..engineering.boq_reconcile import (
    BoQReconcileError,
    reconcile_boq,
)
from ..ingest.sheets import (
    NOT_IMPLEMENTED as _SHEETS_NOT_IMPLEMENTED,
)
from ..ingest.sheets import (
    SheetExtractionError,
    extract_sheets,
    sheet_backend_available,
)
from ..planning.crashing import CrashingError, analyze_crashing
from ..planning.rcpsp import NOT_IMPLEMENTED as _RCPSP_NOT_IMPLEMENTED
from ..planning.rcpsp import (
    RCPSPError,
    rcpsp_available,
    solve_rcpsp,
)
from ..schema import RegistryError, load_registry_data, validate_document
from .state import (
    ProjectError,
    ProjectLock,
    atomic_write_json,
    load_state,
    safe_project_path,
    utc_now,
)

__all__ = [
    "MODULES",
    "STATUSES",
    "WRITE_STATUSES",
    "DeriveError",
    "derive_capabilities",
    "derive_catalog",
    "derive_exit_code",
    "run_derive",
]

MODULES = ("boq", "sheets", "rcpsp", "crashing")
STATUSES = ("ok", "blocked", "failed", "not_available", "infeasible", "unknown")
WRITE_STATUSES = ("ok", "infeasible", "unknown")

_CRASHING_CONFIG_KEYS = {
    "options",
    "target_project_duration",
    "target_reduction_days",
    "max_cost",
}

MODULE_INFO: dict[str, dict] = {
    "boq": {
        "interface": "cli",
        "inputs": ["data/boq_items.json", "data/units.json"],
        "dependencies": [],
        "support_domain": [
            "同编码跨单位换算到基准单位并汇总（Decimal 运算）",
            "量纲/基准冲突阻断求和、未知单位与缺因子显式报告",
            "重复录入与多区域拆分的确定性判定",
        ],
        "limitations": [
            f"未实现：{name}" for name in _BOQ_NOT_IMPLEMENTED
        ]
        + ["只消费已登记的 data/boq_items.json 与 data/units.json，不解析清单表结构"],
    },
    "sheets": {
        "interface": "cli",
        "inputs": [
            "data/sources.json",
            "analysis/index.json",
            "登记的 .xlsx/.xlsm 源文件（path 见 data/sources.json）",
        ],
        "dependencies": ["openpyxl"],
        "support_domain": [
            "工作表结构抽取：单元格/坐标、公式与缓存值分离、合并区域与被覆盖格、表头候选行",
            "前置：须先运行 ingest 生成 data/sources.json 与 analysis/index.json",
        ],
        "limitations": [f"未实现：{name}" for name in _SHEETS_NOT_IMPLEMENTED]
        + ["只做结构抽取，不做语义列映射与 BoQ 入库"],
    },
    "rcpsp": {
        "interface": "cli",
        "inputs": [
            "data/activities.json",
            "data/resource_assignments.json",
            "data/resource_limits.json",
        ],
        "dependencies": ["ortools"],
        "support_domain": [
            "OR-Tools CP-SAT 资源受限排程（FS/SS/FF/SF + 整数时距，含负时距），最小化 makespan",
            "相对项目开始的整数工作日索引，单日历口径，不做日期映射",
        ],
        "limitations": [f"未实现：{name}" for name in _RCPSP_NOT_IMPLEMENTED]
        + [
            "多日历与 RCPSP 联合不支持：活动引用多个日历（或登记多个日历且活动已标注日历）时显式拒绝（unsupported）"
        ],
    },
    "crashing": {
        "interface": "cli",
        "inputs": ["data/activities.json", "data/crashing.json"],
        "dependencies": [],
        "support_domain": [
            "在整数工作日 CPM 上逐日贪婪压缩关键活动（成本斜率最低优先）",
            "data/crashing.json 提供 options 与 target_project_duration/target_reduction_days（二选一）、可选 max_cost",
        ],
        "limitations": [
            "贪婪启发式非最优解（not_optimal=true）",
            "单日历整数工作日口径，不处理资源联合优化与多日历日期映射",
        ],
    },
}


class DeriveError(RuntimeError):
    """derive 入口参数/结果契约错误（带稳定 code）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# 能力目录（--list 与 doctor 共用）
# ---------------------------------------------------------------------------


def _availability(module: str) -> tuple[bool, str | None]:
    if module == "sheets":
        available, _reason = sheet_backend_available()
        return available, None if available else "openpyxl"
    if module == "rcpsp":
        available, _reason = rcpsp_available()
        return available, None if available else "ortools"
    return True, None


def derive_catalog() -> list[dict]:
    """返回各派生模块的目录条目：接口、输入、依赖、可用性与支持域。"""
    catalog: list[dict] = []
    for module in MODULES:
        info = MODULE_INFO[module]
        available, missing = _availability(module)
        catalog.append(
            {
                "module": module,
                "interface": info["interface"],
                "available": available,
                "missing_dependency": missing,
                "inputs": list(info["inputs"]),
                "dependencies": list(info["dependencies"]),
                "support_domain": list(info["support_domain"]),
                "limitations": list(info["limitations"]),
            }
        )
    return catalog


def derive_capabilities() -> dict:
    """doctor 的 capabilities 字段：derive 各模块 interface/available/缺失依赖/支持域。"""
    return {"derive": derive_catalog()}


# ---------------------------------------------------------------------------
# 信封与文件辅助
# ---------------------------------------------------------------------------


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _input_entries(root: Path, rel_paths: list[str]) -> list[dict]:
    """对存在的输入文件计算 sha256；缺失文件不在 inputs 中出现。"""
    entries: list[dict] = []
    for rel in rel_paths:
        path = root / rel
        if path.is_file():
            entries.append({"path": rel, "sha256": _file_sha256(path)})
    return entries


def _tool_versions(extra: dict[str, str] | None = None) -> dict[str, str]:
    versions = {
        "tenderblueprint": __version__,
        "python": platform.python_version(),
    }
    if extra:
        versions.update(extra)
    return versions


def _envelope(
    module: str,
    status: str,
    inputs: list[dict],
    result: object,
    limitations: list[str],
    tool_versions: dict[str, str],
    error: dict | None = None,
) -> dict:
    envelope = {
        "module": module,
        "status": status,
        "inputs": inputs,
        "result": result,
        "error": error,
        "limitations": limitations,
        "generated_at": utc_now(),
        "tool_versions": tool_versions,
    }
    errors = validate_document(envelope, "derive_result")
    if errors:
        raise DeriveError(
            "derive_result_schema",
            "derive 结果未通过 derive_result schema 校验，拒绝输出",
            {"errors": errors},
        )
    return envelope


def _error_info(code: str, message: str, details: dict | None = None) -> dict:
    info: dict = {"code": code, "message": message}
    if details is not None:
        info["details"] = details
    return info


def _output_path(root: Path, module: str) -> Path:
    return root / "analysis" / "derive" / f"{module}.json"


def _finalize(root: Path, module: str, envelope: dict) -> dict:
    """在已持有 ProjectLock 时原子写入或清理旧结果。"""
    if envelope["status"] in WRITE_STATUSES:
        atomic_write_json(_output_path(root, module), envelope)
    else:
        stale = _output_path(root, module)
        if stale.is_file():
            stale.unlink()
    return envelope


def _load_registry_items(
    root: Path, filename: str, schema_name: str
) -> tuple[str, list]:
    """登记读取：返回 (missing|ok, items)；结构错误抛 RegistryError。"""
    path = root / "data" / filename
    if not path.is_file():
        return "missing", []
    data = load_registry_data(path, schema_name, required=True)
    return data["status"], list(data["items"])


def _not_implemented_limitations(names, extra: list[str] | None = None) -> list[str]:
    items = [f"未实现：{name}" for name in names]
    if extra:
        items.extend(extra)
    return items


# ---------------------------------------------------------------------------
# 各模块计算（返回信封；ProjectError 中的锁定/状态错误向上抛出）
# ---------------------------------------------------------------------------


def _compute_boq(root: Path) -> dict:
    rels = ["data/boq_items.json", "data/units.json"]
    inputs = _input_entries(root, rels)
    limitations = _not_implemented_limitations(
        _BOQ_NOT_IMPLEMENTED,
        ["只消费已登记清单与单位，不解析清单表结构"],
    )
    missing = [rel for rel in rels if not (root / rel).is_file()]
    if missing:
        code = "boq_missing" if "data/boq_items.json" in missing else "units_missing"
        return _envelope(
            "boq",
            "blocked",
            inputs,
            None,
            limitations
            + ["请先登记清单与单位数据后重试（derive 不生成登记数据）"],
            _tool_versions(),
            _error_info(
                code,
                "缺少登记文件: " + "、".join(missing),
                {"missing": missing},
            ),
        )
    try:
        # write_report=False：统一结果由 derive 文件承载，不写内层旧报告。
        report = reconcile_boq(root, write_report=False)
    except BoQReconcileError as exc:
        status = "blocked" if exc.code in ("boq_missing", "units_missing") else "failed"
        return _envelope(
            "boq",
            status,
            inputs,
            None,
            limitations,
            _tool_versions(),
            _error_info(exc.code, str(exc), dict(exc.details) or None),
        )
    return _envelope("boq", "ok", inputs, report, limitations, _tool_versions())


def _sheets_detail_path(root: Path, source_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_.\-]", "_", source_id) or "source"
    return root / "analysis" / "sheets" / f"{safe_id}.json"


def _compute_sheets(root: Path) -> dict:
    limitations = _not_implemented_limitations(
        _SHEETS_NOT_IMPLEMENTED,
        [
            "只做结构抽取，不做语义列映射与 BoQ 入库",
            "前置：须先运行 ingest 生成 data/sources.json 与 analysis/index.json",
        ],
    )
    versions = _tool_versions({"openpyxl": "unknown"})

    sources_rel = "data/sources.json"
    sources_path = root / sources_rel
    if not sources_path.is_file():
        return _envelope(
            "sheets",
            "blocked",
            [],
            None,
            limitations + ["请先运行 ingest 生成资料索引"],
            versions,
            _error_info(
                "sources_missing",
                "缺少登记文件 data/sources.json，请先运行 ingest",
                {"missing": [sources_rel]},
            ),
        )
    try:
        sources_data = json.loads(sources_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return _envelope(
            "sheets",
            "failed",
            _input_entries(root, [sources_rel]),
            None,
            limitations,
            versions,
            _error_info(
                "invalid_json",
                f"data/sources.json 解析失败: {exc}",
                {"path": sources_rel},
            ),
        )
    if isinstance(sources_data, dict) and isinstance(sources_data.get("items"), list):
        source_items = sources_data["items"]
    elif isinstance(sources_data, list):
        source_items = sources_data
    else:
        return _envelope(
            "sheets",
            "failed",
            _input_entries(root, [sources_rel]),
            None,
            limitations,
            versions,
            _error_info(
                "invalid_structure",
                "data/sources.json 必须是数组或包含 items 数组的对象",
                {"path": sources_rel},
            ),
        )

    xlsx_entries: list[dict] = []
    for entry in source_items:
        if not isinstance(entry, dict):
            continue
        rel = entry.get("path")
        rel_text = rel if isinstance(rel, str) else ""
        if entry.get("type") == "xlsx" or rel_text.lower().endswith((".xlsx", ".xlsm")):
            xlsx_entries.append(entry)
    if not xlsx_entries:
        return _envelope(
            "sheets",
            "blocked",
            _input_entries(root, [sources_rel]),
            None,
            limitations + ["data/sources.json 中无 .xlsx/.xlsm 登记源"],
            versions,
            _error_info(
                "no_xlsx_source",
                "data/sources.json 中无 xlsx 登记源，无法抽取工作表",
                {"sources": sources_rel},
            ),
        )

    available, version_or_reason = sheet_backend_available()
    versions["openpyxl"] = version_or_reason if available else f"missing: {version_or_reason}"
    if not available:
        return _envelope(
            "sheets",
            "not_available",
            _input_entries(root, [sources_rel]),
            None,
            limitations + ["请安装：uv sync --extra ingest"],
            versions,
            _error_info(
                "backend_missing",
                f"缺少可选后端 openpyxl，无法抽取 XLSX 工作表（{version_or_reason}）",
                {"missing_dependency": "openpyxl", "reason": version_or_reason},
            ),
        )

    index_rel = "analysis/index.json"
    if not (root / index_rel).is_file():
        return _envelope(
            "sheets",
            "blocked",
            _input_entries(root, [sources_rel]),
            None,
            limitations + ["extract_sheets 以 ingest 索引为输入，索引缺失时不猜测源文件"],
            versions,
            _error_info(
                "index_missing",
                "缺少资料索引 analysis/index.json，请先运行 ingest",
                {"missing": [index_rel]},
            ),
        )

    # 输入哈希：登记、索引与每个 XLSX 源文件（路径必须在项目内）。
    input_rels = [sources_rel, index_rel]
    wanted: list[str] = []
    for entry in xlsx_entries:
        key = str(entry.get("source_id") or entry.get("path") or "")
        if key:
            wanted.append(key)
        rel = entry.get("path")
        if not isinstance(rel, str) or not rel.strip():
            continue
        try:
            abs_path = safe_project_path(root, rel)
        except ProjectError as exc:
            return _envelope(
                "sheets",
                "failed",
                _input_entries(root, input_rels),
                None,
                limitations,
                versions,
                _error_info(
                    exc.code,
                    f"登记源路径不安全，拒绝抽取: {rel}",
                    {"path": rel},
                ),
            )
        shown_rel = abs_path.relative_to(root).as_posix()
        if shown_rel not in input_rels:
            input_rels.append(shown_rel)
    inputs = _input_entries(root, input_rels)

    try:
        # extract_sheets 自带 ProjectLock 并写入 analysis/sheets/ 明细；
        # derive 结果嵌入明细（rows），统一交付一份文件。
        report = extract_sheets(root, sources=wanted or None, write_report=True)
    except SheetExtractionError as exc:
        if exc.code == "backend_missing":
            status = "not_available"
        elif exc.code in ("index_missing", "index_invalid", "unknown_source"):
            status = "blocked"
        else:
            status = "failed"
        return _envelope(
            "sheets",
            status,
            inputs,
            None,
            limitations,
            versions,
            _error_info(exc.code, str(exc), dict(exc.details) or None),
        )

    if report.get("status") != "ok":
        return _envelope(
            "sheets",
            "failed",
            inputs,
            None,
            limitations
            + ["工作表抽取部分失败，统一结果不写入；诊断明细见 analysis/sheets/"],
            versions,
            _error_info(
                "sheets_partial",
                "工作表抽取部分失败（partial），结果不完整，不写入统一结果",
                {"errors": report.get("errors", []), "summary": report.get("summary")},
            ),
        )

    result = copy.deepcopy(report)
    for source in result.get("sources", []):
        detail_path = _sheets_detail_path(root, str(source.get("source_id") or ""))
        if detail_path.is_file():
            try:
                detail = json.loads(detail_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            source.clear()
            source.update(detail)
    return _envelope(
        "sheets",
        "ok",
        inputs,
        result,
        limitations
        + ["逐格明细已嵌入 result.sources[].sheets[].rows，并由 extract_sheets 写入 analysis/sheets/<source_id>.json"],
        versions,
    )


def _compute_rcpsp(root: Path) -> dict:
    activity_rel = "data/activities.json"
    assignment_rel = "data/resource_assignments.json"
    limit_rel = "data/resource_limits.json"
    calendar_rel = "data/calendars.json"
    base_rels = [activity_rel, assignment_rel, limit_rel]
    limitations = _not_implemented_limitations(
        _RCPSP_NOT_IMPLEMENTED,
        ["时间口径为相对项目开始的整数工作日，不做日历日期映射"],
    )
    versions = _tool_versions({"ortools": "unknown"})

    def _failed(code: str, message: str, details: dict | None, inputs: list[dict]) -> dict:
        return _envelope(
            "rcpsp",
            "failed",
            inputs,
            None,
            limitations,
            versions,
            _error_info(code, message, details),
        )

    # ---- 活动 ----
    if not (root / activity_rel).is_file():
        return _envelope(
            "rcpsp",
            "blocked",
            _input_entries(root, base_rels),
            None,
            limitations + ["请先登记活动、资源分配与资源限额后重试"],
            versions,
            _error_info(
                "activities_missing",
                "缺少登记文件 data/activities.json",
                {"missing": [activity_rel]},
            ),
        )
    try:
        _status, activities = _load_registry_items(root, "activities.json", "activity")
    except RegistryError as exc:
        return _failed(exc.code, str(exc), dict(exc.details) or None, _input_entries(root, base_rels))
    if not activities:
        return _envelope(
            "rcpsp",
            "blocked",
            _input_entries(root, base_rels),
            None,
            limitations,
            versions,
            _error_info("empty_activities", "活动登记为空，无法求解 RCPSP", {"path": activity_rel}),
        )

    # ---- 多日历联合拒绝（在求解器可用性之前，属组合不支持）----
    input_rels = list(base_rels)
    registered_calendars: list[str] = []
    if (root / calendar_rel).is_file():
        input_rels.append(calendar_rel)
        try:
            cal_data = json.loads((root / calendar_rel).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            return _failed(
                "invalid_json",
                f"data/calendars.json 解析失败: {exc}",
                {"path": calendar_rel},
                _input_entries(root, input_rels),
            )
        cal_items = cal_data.get("items") if isinstance(cal_data, dict) else cal_data
        if not isinstance(cal_items, list):
            return _failed(
                "invalid_structure",
                "data/calendars.json 必须是数组或包含 items 数组的对象",
                {"path": calendar_rel},
                _input_entries(root, input_rels),
            )
        registered_calendars = sorted(
            {
                str(item.get("calendar_id")).strip()
                for item in cal_items
                if isinstance(item, dict) and str(item.get("calendar_id") or "").strip()
            }
        )
    refs = sorted(
        {
            str(item.get("calendar_id")).strip()
            for item in activities
            if isinstance(item, dict) and str(item.get("calendar_id") or "").strip()
        }
    )
    inputs = _input_entries(root, input_rels)
    if len(refs) > 1 or (refs and len(registered_calendars) > 1):
        return _envelope(
            "rcpsp",
            "blocked",
            inputs,
            None,
            limitations
            + [
                "多日历日期排程请用 plan（T21）；RCPSP 只在整数工作日索引上求解",
                "单一日历_id 标注且只登记一个日历时不拒绝，但结果仍为工作日索引、无日期映射",
            ],
            versions,
            _error_info(
                "unsupported",
                "多日历与 RCPSP 联合不支持：活动引用多个日历或登记了多个日历且活动已标注日历",
                {
                    "calendar_refs": refs,
                    "registered_calendar_ids": registered_calendars,
                },
            ),
        )

    # ---- 资源分配与限额 ----
    for rel, filename, schema_name, code in (
        (assignment_rel, "resource_assignments.json", "resource_assignment", "resource_assignments_missing"),
        (limit_rel, "resource_limits.json", "resource_limit", "resource_limits_missing"),
    ):
        if not (root / rel).is_file():
            return _envelope(
                "rcpsp",
                "blocked",
                inputs,
                None,
                limitations + ["RCPSP 必须同时登记资源分配与资源限额"],
                versions,
                _error_info(code, f"缺少登记文件 {rel}", {"missing": [rel]}),
            )
        try:
            _s, items = _load_registry_items(root, filename, schema_name)
        except RegistryError as exc:
            return _failed(exc.code, str(exc), dict(exc.details) or None, inputs)
        if filename == "resource_assignments.json":
            assignments = items
        else:
            limits = items
    if not assignments or not limits:
        return _envelope(
            "rcpsp",
            "blocked",
            inputs,
            None,
            limitations,
            versions,
            _error_info(
                "no_resource_constraints",
                "未提供资源分配或资源限额，无法求解 RCPSP（不假装求解）",
                {
                    "assignments": len(assignments),
                    "limits": len(limits),
                },
            ),
        )

    # ---- 求解器可用性 ----
    available, version_or_reason = rcpsp_available()
    versions["ortools"] = version_or_reason
    if not available:
        return _envelope(
            "rcpsp",
            "not_available",
            inputs,
            None,
            limitations + ["请安装：uv sync --extra solver"],
            versions,
            _error_info(
                "ortools_not_available",
                f"OR-Tools 不可用，无法求解 RCPSP（{version_or_reason}）",
                {"missing_dependency": "ortools", "reason": version_or_reason},
            ),
        )

    try:
        solved = solve_rcpsp(activities, assignments, limits)
    except RCPSPError as exc:
        if exc.code == "ortools_not_available":
            status = "not_available"
        elif exc.code == "no_resource_constraints":
            status = "blocked"
        else:
            status = "failed"
        return _envelope(
            "rcpsp",
            status,
            inputs,
            None,
            limitations,
            versions,
            _error_info(exc.code, str(exc), dict(exc.details) or None),
        )

    solver_status = str(solved.get("status") or "")
    if solver_status in ("OPTIMAL", "FEASIBLE"):
        return _envelope("rcpsp", "ok", inputs, solved, limitations, versions)
    if solver_status == "INFEASIBLE":
        return _envelope(
            "rcpsp",
            "infeasible",
            inputs,
            solved,
            limitations + ["求解器判定无可行排程：starts/finishes/makespan 为 null，未生成可执行计划"],
            versions,
            _error_info(
                "infeasible",
                "RCPSP 无可行解（INFEASIBLE）",
                {"solver_status": solver_status, "conflict_hint": solved.get("conflict_hint")},
            ),
        )
    if solver_status == "UNKNOWN":
        return _envelope(
            "rcpsp",
            "unknown",
            inputs,
            solved,
            limitations + ["求解器在时间上限内未判定可行性（UNKNOWN）：未生成可执行计划"],
            versions,
            _error_info(
                "unknown",
                "RCPSP 求解状态未知（UNKNOWN）",
                {"solver_status": solver_status, "conflict_hint": solved.get("conflict_hint")},
            ),
        )
    return _envelope(
        "rcpsp",
        "failed",
        inputs,
        None,
        limitations,
        versions,
        _error_info(
            "model_invalid",
            f"RCPSP 求解器返回不可用状态: {solver_status or '(空)'}",
            {"solver_status": solver_status, "conflict_hint": solved.get("conflict_hint")},
        ),
    )


def _compute_crashing(root: Path) -> dict:
    activity_rel = "data/activities.json"
    config_rel = "data/crashing.json"
    rels = [activity_rel, config_rel]
    limitations = [
        "贪婪成本斜率启发式，非最优解（not_optimal=true）",
        "单日历整数工作日口径，不处理资源联合优化与多日历日期映射",
    ]
    versions = _tool_versions()

    if not (root / activity_rel).is_file():
        return _envelope(
            "crashing",
            "blocked",
            _input_entries(root, rels),
            None,
            limitations + ["请先登记活动后重试"],
            versions,
            _error_info(
                "activities_missing",
                "缺少登记文件 data/activities.json",
                {"missing": [activity_rel]},
            ),
        )
    try:
        _status, activities = _load_registry_items(root, "activities.json", "activity")
    except RegistryError as exc:
        return _envelope(
            "crashing",
            "failed",
            _input_entries(root, rels),
            None,
            limitations,
            versions,
            _error_info(exc.code, str(exc), dict(exc.details) or None),
        )
    if not activities:
        return _envelope(
            "crashing",
            "blocked",
            _input_entries(root, rels),
            None,
            limitations,
            versions,
            _error_info("empty_activities", "活动登记为空，无法赶工分析", {"path": activity_rel}),
        )

    config_path = root / config_rel
    if not config_path.is_file():
        return _envelope(
            "crashing",
            "blocked",
            _input_entries(root, rels),
            None,
            limitations
            + [
                "赶工配置约定（data/crashing.json）：{\"options\": {\"活动ID\": {\"min_duration_days\": 最小工期, \"cost_per_day\": 每日成本}}, \"target_project_duration\": 目标总工期 或 \"target_reduction_days\": 削减天数, \"max_cost\": 可选成本上限}",
                "target_project_duration 与 target_reduction_days 二选一必填，derive 不自选目标",
            ],
            versions,
            _error_info(
                "crashing_config_missing",
                "缺少赶工配置 data/crashing.json（options 与压缩目标）",
                {"missing": [config_rel]},
            ),
        )
    inputs = _input_entries(root, rels)
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return _envelope(
            "crashing",
            "failed",
            inputs,
            None,
            limitations,
            versions,
            _error_info("invalid_json", f"data/crashing.json 解析失败: {exc}", {"path": config_rel}),
        )
    if not isinstance(config, dict):
        return _envelope(
            "crashing",
            "failed",
            inputs,
            None,
            limitations,
            versions,
            _error_info("invalid_crashing_config", "data/crashing.json 必须是 JSON 对象", {"path": config_rel}),
        )
    unknown_keys = sorted(set(config) - _CRASHING_CONFIG_KEYS)
    if unknown_keys:
        return _envelope(
            "crashing",
            "failed",
            inputs,
            None,
            limitations,
            versions,
            _error_info(
                "invalid_crashing_config",
                "data/crashing.json 含未知字段: " + "、".join(unknown_keys),
                {"unknown_keys": unknown_keys, "allowed_keys": sorted(_CRASHING_CONFIG_KEYS)},
            ),
        )

    try:
        result = analyze_crashing(
            activities,
            config.get("options", {}),
            target_project_duration=config.get("target_project_duration"),
            target_reduction_days=config.get("target_reduction_days"),
            max_cost=config.get("max_cost"),
        )
    except CrashingError as exc:
        return _envelope(
            "crashing",
            "failed",
            inputs,
            None,
            limitations,
            versions,
            _error_info(exc.code, str(exc), dict(exc.details) or None),
        )

    inner_status = str(result.get("status") or "")
    if inner_status == "invalid_input":
        return _envelope(
            "crashing",
            "failed",
            inputs,
            None,
            limitations,
            versions,
            _error_info(
                "crashing_invalid_input",
                "赶工分析输入无效",
                {"inner_status": inner_status, "errors": result.get("errors", [])},
            ),
        )
    extra: list[str] = []
    if inner_status == "cannot_meet":
        extra.append(
            "赶工目标不可达：已按贪婪斜率压到下限仍剩余缺口 "
            f"{result.get('remaining_gap')} 天，结论如实传递在 result.status"
        )
    elif inner_status == "cost_limit_reached":
        extra.append("赶工成本上限已达：下一步压缩将超限，未执行该步，结论如实传递在 result.status")
    elif inner_status != "target_met":
        return _envelope(
            "crashing",
            "failed",
            inputs,
            None,
            limitations,
            versions,
            _error_info(
                "crashing_unknown_status",
                f"赶工分析返回未知状态: {inner_status or '(空)'}",
                {"inner_status": inner_status},
            ),
        )
    return _envelope("crashing", "ok", inputs, result, limitations + extra, versions)


# ---------------------------------------------------------------------------
# 入口与退出码
# ---------------------------------------------------------------------------


def run_derive(project_dir: Path, module: str) -> dict:
    """在项目目录执行一个派生模块并返回统一结果信封。

    ``ok``/``infeasible``/``unknown`` 原子写入
    ``analysis/derive/<module>.json``；``blocked``/``failed``/
    ``not_available`` 不写文件并删除同模块旧结果。输入只读。
    """
    if module not in MODULES:
        raise DeriveError(
            "unknown_module",
            f"未知 derive 模块: {module}（可选: {', '.join(MODULES)}）",
            {"module": module, "modules": list(MODULES)},
        )
    root = project_dir.expanduser().resolve()
    load_state(root)

    if module == "boq":
        envelope = _compute_boq(root)
        with ProjectLock(root, purpose="derive:boq"):
            return _finalize(root, module, envelope)
    if module == "sheets":
        envelope = _compute_sheets(root)
        with ProjectLock(root, purpose="derive:sheets"):
            return _finalize(root, module, envelope)
    if module == "rcpsp":
        with ProjectLock(root, purpose="derive:rcpsp"):
            return _finalize(root, module, _compute_rcpsp(root))
    with ProjectLock(root, purpose="derive:crashing"):
        return _finalize(root, module, _compute_crashing(root))


def derive_exit_code(envelope: dict, strict: bool = False) -> int:
    """派生结果退出码：非 ok 一律 1；strict 时 ok 但含数据错误/目标未达也为 1。"""
    status = envelope.get("status")
    if status != "ok":
        return 1
    if not strict:
        return 0
    module = envelope.get("module")
    result = envelope.get("result") or {}
    if module == "boq":
        summary = result.get("summary") or {}
        return 1 if (summary.get("errors") or 0) > 0 else 0
    if module == "crashing":
        return 0 if result.get("status") == "target_met" else 1
    if module == "sheets":
        return 0 if result.get("status") == "ok" else 1
    if module == "rcpsp":
        return 0 if result.get("status") in ("OPTIMAL", "FEASIBLE") else 1
    return 0
