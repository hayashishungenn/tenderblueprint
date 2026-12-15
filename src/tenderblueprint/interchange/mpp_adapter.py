"""MPP（Microsoft Project 二进制）只读适配层（Phase 12，可选依赖）。

能力边界（不得据此宣称原生兼容，见 ADR-0050 与 docs/commercial-formats.md）：

- 只读：``read_mpp`` 经 MPXJ 读取 MPP 并归一化为 JSON 安全的 IR
  （project/tasks/resources/assignments/calendars/links）；
- 写回恒不可用：MPXJ 不支持写出 MPP，写回需要 Aspose.Tasks 商业授权，
  ``write_mpp`` 恒抛 ``not_implemented``，不静默降级为 MSPDI/XML 输出；
- 工具缺失/依赖缺失显式失败（``not_implemented`` / ``tool_missing``），
  不返回空结果冒充成功；本机 MS Project 未安装、目标软件打开验证
  固定为 ``null`` / ``pending``，不伪造“已用 MS Project 验证”。

两条读取路径（二选一，由调用方显式指定，不互相静默降级）：

1. ``tool="mpxj"``（默认）：进程内 JPype 桥接 MPXJ（可选 extra ``mpp``：
   ``mpxj==16.12.0``（LGPL-2.0-or-later，仅可选依赖）+
   ``JPype1==1.8.1``（Apache-2.0），另需本机 JRE/JDK）。
   进程内 JVM 无法被 ``timeout_s`` 强制中断（该参数仅记录在 provenance），
   需要超时隔离时应使用 worker 路径。
2. ``tool="worker"``：外部子进程 worker（用户自备的 Java 程序/JAR 或脚本），
   子进程隔离、支持 ``timeout_s`` 超时。worker 契约：以输入文件路径为
   最后一个命令行参数运行，stdout 以 UTF-8 输出原始 payload 的 JSON（字段见
   ``normalize_mpp_payload`` 的 docstring）。本项目不捆绑、不自动下载
   任何第三方二进制。

失败码（``MppAdapterError.code``，稳定，便于测试断言）：

- ``not_implemented``：可选依赖 JPype1/mpxj 未安装，或写回未实现；
- ``tool_missing``：外部 worker / MPXJ jar 路径不存在，或 worker 无法启动；
- ``parse_failed``：输入不可读、worker 非零退出/输出非 JSON、payload 结构无效；
- ``unsupported_version``：MPXJ 阅读器报告文件版本不受支持；
- ``timeout``：外部 worker 超过 ``timeout_s``。
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import os
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

__all__ = [
    "MppAdapterError",
    "read_mpp",
    "write_mpp",
    "normalize_mpp_payload",
    "mpp_backend_available",
    "DEFAULT_TIMEOUT_S",
]

DEFAULT_TIMEOUT_S = 120.0

# 目标软件验证固定为未验（本切片无 MS Project 环境，不伪造验证结论）。
_TARGET_SOFTWARE_VALIDATION = {
    "ms_project_open_verified": None,
    "status": "pending",
}

# MPXJ RelationType 枚举名（org.mpxj）及已归一化短码到 FS/SS/FF/SF 的映射。
_RELATION_TYPE_MAP = {
    "FS": "FS",
    "SS": "SS",
    "FF": "FF",
    "SF": "SF",
    "FINISH_START": "FS",
    "START_START": "SS",
    "FINISH_FINISH": "FF",
    "START_FINISH": "SF",
}

_WORKER_TOOL_NAMES = ("worker", "java-worker", "java_worker", "external", "subprocess")
_MPXJ_TOOL_NAMES = ("mpxj", "jpype")


class MppAdapterError(RuntimeError):
    """MPP 读取/写回失败。code 稳定，便于测试断言（见模块 docstring）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------


def _finite_float(value: object, default: float | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _json_safe(obj: object) -> object:
    """递归清洗为 JSON 安全结构：非有限浮点置 None，日期转 ISO 字符串。"""
    if obj is None or isinstance(obj, (str, int, bool)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(key): _json_safe(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(item) for item in obj]
    return str(obj)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _iso_or_none(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        text = value.strip()
        return text or None
    # java.util.Date 等桥接对象：能取毫秒时间戳时换算为 UTC ISO；
    # 其余对象（如 java.time 的 toString）退化为其字符串形式。
    get_time = getattr(value, "getTime", None)
    if callable(get_time):
        try:
            millis = float(get_time())
        except Exception:
            millis = None
        if millis is not None and math.isfinite(millis):
            return datetime.fromtimestamp(millis / 1000.0, tz=timezone.utc).isoformat()
    text = str(value).strip()
    return text or None


def _enum_name(value: object) -> str | None:
    """Java 枚举对象 -> 名称字符串（JPype 枚举的 .name() 或 str 形式）。"""
    if value is None:
        return None
    name_attr = getattr(value, "name", None)
    if callable(name_attr):
        try:
            return str(name_attr())
        except Exception:
            pass
    elif isinstance(name_attr, str) and name_attr:
        return name_attr
    text = str(value).strip()
    return text.rsplit(".", 1)[-1] if text else None


def _relation_type(value: object) -> str:
    raw = _enum_name(value) if not isinstance(value, str) else value
    key = str(raw or "FS").strip().upper()
    # 无法识别的类型不猜测：保留原始大写字符串，由调用方判断。
    return _RELATION_TYPE_MAP.get(key, key)


# ---------------------------------------------------------------------------
# JPype / MPXJ 路径
# ---------------------------------------------------------------------------


def mpp_backend_available() -> tuple[bool, str]:
    """检测 JPype1 + mpxj 是否可导入，返回 (可用, 版本或原因)。"""
    try:
        jpype_mod, mpxj_mod = _import_jpype_stack()
    except ImportError as exc:
        return False, f"未安装 JPype1/mpxj 可选依赖: {exc}"
    except Exception as exc:  # pragma: no cover - 导入期异常
        return False, f"JPype1/mpxj 导入失败: {exc}"
    _ = (jpype_mod, mpxj_mod)
    try:
        jpype_version = importlib.metadata.version("JPype1")
    except importlib.metadata.PackageNotFoundError:
        jpype_version = "unknown"
    try:
        mpxj_version = importlib.metadata.version("mpxj")
    except importlib.metadata.PackageNotFoundError:
        mpxj_version = "unknown"
    return True, f"JPype1 {jpype_version} / mpxj {mpxj_version}（另需 JRE/JDK）"


def _import_jpype_stack():
    """导入 (jpype, mpxj)；缺失时抛 ImportError，由调用方映射失败码。"""
    import jpype  # type: ignore[import-not-found]
    import mpxj  # type: ignore[import-not-found]  # noqa: F401 导入即登记 MPXJ classpath

    return jpype, mpxj


def _find_bundled_jar(mpxj_mod: object) -> Path | None:
    """在已安装 mpxj Python 包内查找自带 jar（供 JPype classpath 兜底）。"""
    module_file = getattr(mpxj_mod, "__file__", None)
    if not module_file:
        return None
    package_dir = Path(module_file).resolve().parent
    candidates = sorted(package_dir.rglob("*.jar"))
    return candidates[0] if candidates else None


def _call(obj: object, *names: str):
    """鸭子类型调用第一个存在且可调用的方法；全部不存在返回 None。"""
    if obj is None:
        return None
    for name in names:
        attr = getattr(obj, name, None)
        if callable(attr):
            try:
                return attr()
            except Exception:
                return None
    return None


def _java_duration_hours(duration: object) -> float | None:
    """MPXJ Duration -> 小时数。数值直接采用；Duration 对象换算为 HOURS。"""
    if duration is None or isinstance(duration, bool):
        return None
    if isinstance(duration, (int, float)):
        return _finite_float(duration)
    try:
        from org.mpxj import TimeUnit  # type: ignore[import-not-found]

        converted = duration.convertTo(TimeUnit.HOURS)  # type: ignore[attr-defined]
        return _finite_float(converted.getDuration())
    except Exception:
        return _finite_float(_call(duration, "getDuration"))


def _read_raw_via_jpype(path: Path, jar_path: Path | None) -> tuple[dict, dict]:
    """经 JPype 调用 MPXJ UniversalProjectReader，返回 (原始 payload, provenance 补充)。

    未以真实 .mpp 样本在本机实测（见 docs/commercial-formats.md 未验证项）；
    字段提取对 MPXJ 对象模型做鸭子类型读取，单字段失败置 None，
    整体结构异常（阅读器返回 None 等）显式抛 parse_failed。
    """
    try:
        jpype_mod, mpxj_mod = _import_jpype_stack()
    except ImportError as exc:
        raise MppAdapterError(
            "not_implemented",
            "缺少可选依赖 JPype1/mpxj，无法经 MPXJ 读取 MPP。"
            "请安装可选 extra（MPXJ 为 LGPL-2.0-or-later，仅可选依赖）："
            "uv sync --extra mpp（另需本机 JRE/JDK 21）",
            {"reason": str(exc), "install_hint": "uv sync --extra mpp"},
        ) from exc

    provenance_extra: dict = {
        "exit_code": None,
        "jpype_version": None,
        "mpxj_version": None,
        "mpxj_jar": None,
    }
    for dist, key in (("JPype1", "jpype_version"), ("mpxj", "mpxj_version")):
        try:
            provenance_extra[key] = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            provenance_extra[key] = None

    jar = Path(jar_path) if jar_path is not None else _find_bundled_jar(mpxj_mod)
    if jar is not None:
        provenance_extra["mpxj_jar"] = str(jar)

    try:
        if not jpype_mod.isJVMStarted():
            if jar is not None:
                jpype_mod.addClassPath(str(jar))
            jpype_mod.startJVM()
        from org.mpxj.reader import UniversalProjectReader  # type: ignore[import-not-found]

        project = UniversalProjectReader().read(str(path.resolve()))
        if project is None:
            raise ValueError("MPXJ UniversalProjectReader.read 返回 None")
    except MppAdapterError:
        raise
    except Exception as exc:
        message = str(exc)
        # 阅读器的版本不支持错误以消息文本识别（无稳定的结构化错误类型可依赖）。
        code = "unsupported_version" if "version" in message.lower() else "parse_failed"
        raise MppAdapterError(
            code,
            f"MPXJ/JPype 读取 MPP 失败: {message}",
            {"error": message},
        ) from exc

    try:
        tasks_raw: list[dict] = []
        for task in _call(project, "getTasks") or []:
            predecessors_raw: list[dict] = []
            for relation in _call(task, "getPredecessors") or []:
                # R3.2：优先 getPredecessorTask（本任务的前置任务），
                # 回退 getTargetTask；不得把 getSourceTask 放首位
                # （关系方向相反时会交换起止导致网络镜像）。
                source_task = _call(relation, "getPredecessorTask")
                if source_task is None:
                    source_task = _call(relation, "getTargetTask")
                predecessors_raw.append(
                    {
                        "id": _call(source_task, "getID", "getUniqueID"),
                        "type": _enum_name(_call(relation, "getType")),
                        "lag_hours": _java_duration_hours(_call(relation, "getLag")),
                    }
                )
            calendar = _call(task, "getCalendar", "getResourceCalendar")
            tasks_raw.append(
                {
                    "id": _call(task, "getID", "getUniqueID"),
                    "name": _call(task, "getName"),
                    "duration_hours": _java_duration_hours(
                        _call(task, "getDuration")
                    ),
                    "start": _iso_or_none(_call(task, "getStart")),
                    "finish": _iso_or_none(_call(task, "getFinish")),
                    "milestone": bool(_call(task, "getMilestone") or False),
                    "calendar_id": _call(calendar, "getUniqueID", "getID")
                    if calendar is not None
                    else None,
                    "predecessors": predecessors_raw,
                }
            )

        resources_raw: list[dict] = []
        for resource in _call(project, "getResources") or []:
            resources_raw.append(
                {
                    "id": _call(resource, "getUniqueID", "getID"),
                    "name": _call(resource, "getName"),
                    "type": _enum_name(_call(resource, "getType")),
                }
            )

        assignments_raw: list[dict] = []
        for assignment in _call(project, "getResourceAssignments") or []:
            task_obj = _call(assignment, "getTask")
            resource_obj = _call(assignment, "getResource")
            task_id = (
                _call(task_obj, "getID", "getUniqueID")
                if task_obj is not None
                else _call(assignment, "getTaskUniqueID", "getTaskID")
            )
            resource_id = (
                _call(resource_obj, "getUniqueID", "getID")
                if resource_obj is not None
                else _call(assignment, "getResourceUniqueID", "getResourceID")
            )
            assignments_raw.append(
                {
                    "id": _call(assignment, "getUniqueID", "getID"),
                    "task_id": task_id,
                    "resource_id": resource_id,
                    "units": _finite_float(_call(assignment, "getUnits")),
                }
            )

        calendars_raw: list[dict] = []
        calendar_objs = _call(project, "getCalendars", "getProjectCalendars") or []
        for calendar in calendar_objs:
            calendars_raw.append(
                {
                    "id": _call(calendar, "getUniqueID", "getID"),
                    "name": _call(calendar, "getName"),
                }
            )

        properties = _call(project, "getProjectProperties")
        project_raw = {
            "name": _call(properties, "getProjectTitle", "getName")
            or _call(project, "getName"),
            "start_date": _iso_or_none(
                _call(properties, "getStartDate", "getStart") if properties else None
            ),
            "file_version": _enum_name(_call(properties, "getFileVersion"))
            if properties is not None
            else None,
        }
    except MppAdapterError:
        raise
    except Exception as exc:
        raise MppAdapterError(
            "parse_failed",
            f"MPXJ 项目结构提取失败: {exc}",
            {"error": str(exc)},
        ) from exc

    raw = {
        "project": project_raw,
        "tasks": tasks_raw,
        "resources": resources_raw,
        "assignments": assignments_raw,
        "calendars": calendars_raw,
    }
    return raw, provenance_extra


# ---------------------------------------------------------------------------
# 外部 worker 子进程路径
# ---------------------------------------------------------------------------


def _worker_command(worker: Path, input_path: Path) -> list[str]:
    """按 worker 文件形态拼命令：.jar 经 java -jar，.py 经当前解释器，其余直调。"""
    suffix = worker.suffix.lower()
    if suffix == ".jar":
        java = shutil.which("java") or "java"
        return [java, "-jar", str(worker), str(input_path)]
    if suffix == ".py":
        return [sys.executable, str(worker), str(input_path)]
    return [str(worker), str(input_path)]


def _read_raw_via_worker(
    path: Path, worker_path: Path, timeout_s: float
) -> tuple[dict, dict]:
    """以子进程运行外部 worker，stdout 须为原始 payload 的 JSON。"""
    command = _worker_command(worker_path, path.resolve())
    started = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}
            if worker_path.suffix.lower() == ".py" else None,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise MppAdapterError(
            "timeout",
            f"外部 worker 超时（>{timeout_s} 秒）: {worker_path.name}",
            {"timeout_s": timeout_s, "worker": str(worker_path)},
        ) from exc
    except OSError as exc:
        raise MppAdapterError(
            "tool_missing",
            f"无法启动外部 worker {worker_path}: {exc}",
            {"worker": str(worker_path), "error": str(exc)},
        ) from exc
    elapsed = time.monotonic() - started
    provenance_extra = {
        "exit_code": completed.returncode,
        "worker_elapsed_s": round(elapsed, 3),
    }
    if completed.returncode != 0:
        raise MppAdapterError(
            "parse_failed",
            f"外部 worker 非零退出（{completed.returncode}）: {worker_path.name}",
            {
                **provenance_extra,
                "stderr_bytes": len(completed.stderr),
                "stdout_bytes": len(completed.stdout),
            },
        )
    try:
        raw = json.loads(completed.stdout.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise MppAdapterError(
            "parse_failed", "外部 worker 的 JSON 输出必须使用 UTF-8", provenance_extra
        ) from exc
    except json.JSONDecodeError as exc:
        raise MppAdapterError(
            "parse_failed",
            f"外部 worker 输出不是合法 JSON: {exc}",
            provenance_extra,
        ) from exc
    if not isinstance(raw, dict):
        raise MppAdapterError(
            "parse_failed",
            "外部 worker 输出 JSON 顶层必须为对象",
            provenance_extra,
        )
    return raw, provenance_extra


# ---------------------------------------------------------------------------
# 原始 payload -> 归一化 IR
# ---------------------------------------------------------------------------


def _required_id(container: dict, label: str, *, index: int) -> str:
    value = container.get("id")
    if value is None or (isinstance(value, str) and not value.strip()):
        raise MppAdapterError(
            "parse_failed",
            f"{label}[{index}] 缺少 id",
            {"index": index},
        )
    return str(value)


def _payload_duration_hours(item: dict, label: str) -> float | None:
    if item.get("duration_hours") is not None:
        return _finite_float(item.get("duration_hours"))
    duration = item.get("duration")
    if isinstance(duration, dict):
        if duration.get("hours") is not None:
            return _finite_float(duration.get("hours"))
        if duration.get("days") is not None:
            days = _finite_float(duration.get("days"))
            return days * 8.0 if days is not None else None
        return None
    if duration is not None:
        return _finite_float(duration)
    if item.get("duration_days") is not None:
        days = _finite_float(item.get("duration_days"))
        return days * 8.0 if days is not None else None
    _ = label
    return None


def _payload_lag_hours(item: dict) -> float:
    if item.get("lag_hours") is not None:
        value = _finite_float(item.get("lag_hours"))
        return value if value is not None else 0.0
    if item.get("lag_days") is not None:
        days = _finite_float(item.get("lag_days"))
        return days * 8.0 if days is not None else 0.0
    if item.get("lag") is not None:
        value = _finite_float(item.get("lag"))
        return value if value is not None else 0.0
    return 0.0


def normalize_mpp_payload(raw: object) -> dict:
    """把 MPXJ/worker 原始 payload 归一化为 IR（不含 provenance）。

    原始 payload 约定（worker stdout JSON / JPype 提取的中间结构）：

    - ``project``：``{"name", "start_date", "file_version"(可选)}``
    - ``tasks[]``：``{"id", "name", "duration_hours"|"duration"|"duration_days",
      "start", "finish", "milestone", "calendar_id",
      "predecessors": [{"id", "type"(FS/... 或 MPXJ 枚举名), "lag_hours"|"lag_days"|"lag"}]}``
    - ``resources[]``：``{"id", "name", "type"}``
    - ``assignments[]``：``{"id"(可选), "task_id", "resource_id", "units"}``
    - ``calendars[]``：``{"id", "name"}``

    归一结果补充：``duration_days_8h``（小时/8 的派生值，显式标注口径）、
    每任务的 ``resource_assignment_ids``、由前置关系展平的顶层 ``links``，
    以及每条记录中未被识别原始字段名清单 ``extra_fields``（转换损失可定位，
    不静默丢弃未知字段名；字段值本身不保留在 IR）。
    """
    if not isinstance(raw, dict):
        raise MppAdapterError(
            "parse_failed", f"MPP 原始 payload 顶层必须为对象: {type(raw).__name__}"
        )

    project_raw = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    project: dict = {
        "name": str(project_raw.get("name")) if project_raw.get("name") is not None else None,
        "start_date": _iso_or_none(project_raw.get("start_date")),
        "file_version": str(project_raw["file_version"])
        if project_raw.get("file_version") is not None
        else None,
    }

    calendars_raw = raw.get("calendars") or []
    if not isinstance(calendars_raw, list):
        raise MppAdapterError("parse_failed", "payload.calendars 必须为数组")
    calendars: list[dict] = []
    calendar_name_by_id: dict[str, str | None] = {}
    for index, item in enumerate(calendars_raw):
        if not isinstance(item, dict):
            raise MppAdapterError(
                "parse_failed", f"calendars[{index}] 必须为对象", {"index": index}
            )
        calendar_id = _required_id(item, "calendars", index=index)
        name = str(item["name"]) if item.get("name") is not None else None
        calendars.append({"id": calendar_id, "name": name})
        calendar_name_by_id[calendar_id] = name

    resources_raw = raw.get("resources") or []
    if not isinstance(resources_raw, list):
        raise MppAdapterError("parse_failed", "payload.resources 必须为数组")
    resources: list[dict] = []
    for index, item in enumerate(resources_raw):
        if not isinstance(item, dict):
            raise MppAdapterError(
                "parse_failed", f"resources[{index}] 必须为对象", {"index": index}
            )
        resources.append(
            {
                "id": _required_id(item, "resources", index=index),
                "name": str(item["name"]) if item.get("name") is not None else None,
                "type": _enum_name(item.get("type")),
            }
        )

    tasks_raw = raw.get("tasks")
    if not isinstance(tasks_raw, list):
        raise MppAdapterError(
            "parse_failed",
            "payload.tasks 必须为数组",
            {"reason": "tasks_missing_or_not_list"},
        )
    known_task_fields = {
        "id", "name", "duration_hours", "duration", "duration_days",
        "start", "finish", "milestone", "calendar_id", "predecessors",
    }
    tasks: list[dict] = []
    links: list[dict] = []
    for index, item in enumerate(tasks_raw):
        if not isinstance(item, dict):
            raise MppAdapterError(
                "parse_failed", f"tasks[{index}] 必须为对象", {"index": index}
            )
        task_id = _required_id(item, "tasks", index=index)
        duration_hours = _payload_duration_hours(item, f"tasks[{index}]")
        calendar_raw_id = item.get("calendar_id")
        calendar_id = str(calendar_raw_id) if calendar_raw_id is not None else None

        predecessors: list[dict] = []
        predecessors_raw = item.get("predecessors") or []
        if not isinstance(predecessors_raw, list):
            raise MppAdapterError(
                "parse_failed",
                f"任务 {task_id} 的 predecessors 必须为数组",
                {"task_id": task_id},
            )
        for pred_index, pred in enumerate(predecessors_raw):
            if not isinstance(pred, dict):
                raise MppAdapterError(
                    "parse_failed",
                    f"任务 {task_id} 的 predecessors[{pred_index}] 必须为对象",
                    {"task_id": task_id, "index": pred_index},
                )
            pred_id_value = None
            for key in ("id", "predecessor_id", "pred_id", "source_id", "target_id"):
                if pred.get(key) is not None:
                    pred_id_value = pred[key]
                    break
            if pred_id_value is None or (
                isinstance(pred_id_value, str) and not pred_id_value.strip()
            ):
                raise MppAdapterError(
                    "parse_failed",
                    f"任务 {task_id} 的 predecessors[{pred_index}] 缺少前置 id",
                    {"task_id": task_id, "index": pred_index},
                )
            lag_hours = _payload_lag_hours(pred)
            record = {
                "id": str(pred_id_value),
                "type": _relation_type(pred.get("type")),
                "lag_hours": lag_hours,
                "lag_days_8h": lag_hours / 8.0,
            }
            predecessors.append(record)
            links.append(
                {
                    "task_id": task_id,
                    "predecessor_id": record["id"],
                    "type": record["type"],
                    "lag_hours": lag_hours,
                    "lag_days_8h": lag_hours / 8.0,
                }
            )

        tasks.append(
            {
                "id": task_id,
                "name": str(item["name"]) if item.get("name") is not None else None,
                "duration_hours": duration_hours,
                "duration_days_8h": duration_hours / 8.0
                if duration_hours is not None
                else None,
                "start": _iso_or_none(item.get("start")),
                "finish": _iso_or_none(item.get("finish")),
                "milestone": bool(item.get("milestone") or False),
                "calendar_id": calendar_id,
                "calendar_name": calendar_name_by_id.get(calendar_id)
                if calendar_id is not None
                else None,
                "predecessors": predecessors,
                "resource_assignment_ids": [],
                "extra_fields": sorted(set(item) - known_task_fields),
            }
        )

    assignments_raw = raw.get("assignments") or []
    if not isinstance(assignments_raw, list):
        raise MppAdapterError("parse_failed", "payload.assignments 必须为数组")
    assignments: list[dict] = []
    skipped_assignments: list[dict] = []
    assignment_ids_by_task: dict[str, list[str]] = {}
    for index, item in enumerate(assignments_raw):
        if not isinstance(item, dict):
            raise MppAdapterError(
                "parse_failed", f"assignments[{index}] 必须为对象", {"index": index}
            )
        task_value = item.get("task_id", item.get("activity_id"))
        resource_value = item.get("resource_id", item.get("resource_uid"))
        # S57.3 真实探针：MPXJ 对材料类/未指派行返回空 resource（getResource 为 null），
        # 整表抛错会丢弃全部任务与资源。此类脏行显式跳过并计数，
        # 不静默丢弃：skipped_assignments 保留 index 与原因，调用方可核对。
        if task_value is None or (isinstance(task_value, str) and not task_value.strip()):
            skipped_assignments.append({"index": index, "reason": "missing_task_id"})
            continue
        if resource_value is None or (
            isinstance(resource_value, str) and not resource_value.strip()
        ):
            skipped_assignments.append({"index": index, "reason": "missing_resource_id"})
            continue
        assignment_id = (
            str(item["id"]) if item.get("id") is not None else f"mpp-{index + 1}"
        )
        record = {
            "id": assignment_id,
            "task_id": str(task_value),
            "resource_id": str(resource_value),
            "units": _finite_float(item.get("units")),
        }
        assignments.append(record)
        assignment_ids_by_task.setdefault(record["task_id"], []).append(assignment_id)
    for task in tasks:
        task["resource_assignment_ids"] = assignment_ids_by_task.get(task["id"], [])

    return {
        "format": "mpp",
        "project": project,
        "tasks": tasks,
        "resources": resources,
        "assignments": assignments,
        "skipped_assignments": skipped_assignments,
        "calendars": calendars,
        "links": links,
        "target_software_validation": dict(_TARGET_SOFTWARE_VALIDATION),
    }


# ---------------------------------------------------------------------------
# 公开入口
# ---------------------------------------------------------------------------


def read_mpp(
    path: str | Path,
    *,
    tool: str = "mpxj",
    tool_path: str | Path | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict:
    """读取 MPP 文件并返回归一化 IR（JSON 安全）。

    参数：
    - ``tool="mpxj"``：JPype 进程内路径；``tool_path`` 若给出，须为 MPXJ jar
      路径（加入 JPype classpath），不存在时 ``tool_missing``。
    - ``tool="worker"``：外部子进程路径；``tool_path`` 为用户自备 worker
      （可执行文件 / ``.jar``（经 ``java -jar``）/ ``.py``（经当前解释器）），
      必须给出，否则 ``tool_missing``。worker 契约见模块 docstring。
    - ``timeout_s``：仅 worker 路径强制执行；JPype 路径进程内无法强制中断，
      该值记录在 provenance 中（需要超时隔离请用 worker）。

    返回的 IR 含 ``provenance``（工具/版本/输入哈希/耗时/退出码）与固定的
    ``target_software_validation``（``null`` / ``pending``）。
    """
    if timeout_s is None or float(timeout_s) <= 0:
        raise ValueError(f"timeout_s 必须为正数: {timeout_s!r}")
    timeout_value = float(timeout_s)

    input_path = Path(path).expanduser()
    if not input_path.is_file():
        raise MppAdapterError(
            "parse_failed",
            f"MPP 输入文件不存在或不是普通文件: {input_path}",
            {"reason": "input_missing", "input": str(input_path)},
        )
    input_sha256 = _sha256_file(input_path)
    input_size = input_path.stat().st_size

    tool_key = str(tool or "").strip().lower()
    started = time.monotonic()
    if tool_key in _MPXJ_TOOL_NAMES:
        jar_path: Path | None = None
        if tool_path is not None:
            jar_path = Path(tool_path).expanduser()
            if not jar_path.is_file() or jar_path.suffix.lower() != ".jar":
                raise MppAdapterError(
                    "tool_missing",
                    f"tool_path 指向的 MPXJ jar 不存在或不是 .jar 文件: {jar_path}"
                    "（tool='mpxj' 时 tool_path 须为 jar；外部 worker 请用 tool='worker'）",
                    {"tool_path": str(jar_path)},
                )
        raw, provenance_extra = _read_raw_via_jpype(input_path, jar_path)
        tool_label = "mpxj-jpype"
        recorded_tool_path = str(jar_path) if jar_path is not None else None
    elif tool_key in _WORKER_TOOL_NAMES:
        if tool_path is None:
            raise MppAdapterError(
                "tool_missing",
                "tool='worker' 必须提供 tool_path（用户自备的 Java worker"
                "可执行文件/JAR/脚本）；本项目不捆绑、不自动下载第三方二进制",
                {"reason": "worker_path_required"},
            )
        worker_path = Path(tool_path).expanduser()
        if not worker_path.is_file():
            raise MppAdapterError(
                "tool_missing",
                f"外部 worker 不存在: {worker_path}",
                {"tool_path": str(worker_path)},
            )
        raw, provenance_extra = _read_raw_via_worker(
            input_path, worker_path, timeout_value
        )
        tool_label = "java-worker"
        recorded_tool_path = str(worker_path)
    else:
        raise MppAdapterError(
            "not_implemented",
            f"未知 tool={tool!r}（只支持 'mpxj' 与 'worker'，不静默降级）",
            {"tool": str(tool), "supported_tools": ["mpxj", "worker"]},
        )
    elapsed = time.monotonic() - started

    ir = normalize_mpp_payload(raw)
    provenance: dict = {
        "tool": tool_label,
        "tool_path": recorded_tool_path,
        "input_sha256": input_sha256,
        "input_size_bytes": input_size,
        "elapsed_s": round(elapsed, 3),
        "timeout_s": timeout_value,
    }
    provenance.update(provenance_extra)
    ir["provenance"] = provenance
    return _json_safe(ir)  # type: ignore[return-value]


def write_mpp(*args: object, **kwargs: object) -> None:
    """写回 MPP：恒不可用（MPXJ 不支持写出 MPP）。

    返回明确原因与所需授权，不静默降级为 MSPDI XML 或其他格式冒充写回；
    需要可编辑交换请用 ``interchange.mspdi``（MSPDI XML 最小切片）。
    """
    _ = (args, kwargs)
    raise MppAdapterError(
        "not_implemented",
        "不支持写回 MPP：MPXJ 仅支持读取 MPP，不支持写出 MPP；"
        "原生写回需要 Aspose.Tasks 商业授权（本项目无该授权）。"
        "可编辑交换替代：MSPDI XML（interchange.mspdi）或 XER 最小切片"
        "（interchange.xer），但不能冒充 MPP 写回结果。",
        {
            "reason": "mpxj_cannot_write_mpp",
            "required_license": "Aspose.Tasks commercial license",
            "alternative": "MSPDI XML (interchange.mspdi) / XER minimal slice (interchange.xer)",
        },
    )
